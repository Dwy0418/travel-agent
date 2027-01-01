"""PDF refusal must be an ordinary UTF-8 HTTP response, never a broken socket."""
import http.client
import json
import os
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from test_first_use_wind import companion
from test_execution import released
from travel_agent import journal


class WindPdfFailures(TestCase):
    def test_localized_failure_has_real_http_status_and_utf8_json(self):
        wind=companion()
        original_host=getattr(wind,"host","127.0.0.1:8516")
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{"TRAVEL_AGENT_DATA":tmp.name});env.start();self.addCleanup(env.stop)
        server=wind.create_server(0)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(setattr,wind,'host',original_host)
        self.addCleanup(thread.join,5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        event=threading.Event();event.set()
        good=released()
        jobs={k:(SimpleNamespace(finished=event,results=[],result=r,error=None),time.monotonic())
              for k,r in [('formal',good),('draft',{'release_checked':False})]}

        def check(path,expected,fragment):
            conn=http.client.HTTPConnection('127.0.0.1',server.server_address[1],timeout=8)
            try:
                conn.request('GET',path)
                res=conn.getresponse();body=res.read()
                self.assertEqual(res.status,expected)
                self.assertIn('application/json',res.getheader('Content-Type'))
                self.assertIn('utf-8',res.getheader('Content-Type'))
                self.assertIn(fragment,json.loads(body.decode('utf-8'))['error'])
            finally:conn.close()

        with patch.dict(wind.jobs,jobs,clear=True):
            check('/api/pdf?job=absent',404,'不在本机内存')
            check('/api/pdf?job=draft',409,'通过验收')
            check('/api/pdf?reference=absent&fingerprint=bad',409,'精确本机原件')
            with patch('travel_agent.preparation_progress.snapshot',return_value=good),\
                    patch('travel_agent.pdf_export.build_itinerary_pdf',side_effect=journal.ReleaseError('图片清晰度或完整性未通过：示例景点')):
                check('/api/pdf?job=formal',409,'图片清晰度')
            with patch('travel_agent.preparation_progress.snapshot',return_value=good),\
                    patch('travel_agent.pdf_export.build_itinerary_pdf',side_effect=RuntimeError('private technical detail')):
                check('/api/pdf?job=formal',500,'PDF 生成失败')
