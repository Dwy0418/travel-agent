from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from importlib.metadata import version,PackageNotFoundError
import contextlib,io,json,socket,threading,urllib.request,sys
from types import SimpleNamespace
from travel_agent import local_runtime
import local_bootstrap,local_start
from test_first_use_wind import companion


class RuntimeIdentity(TestCase):
    def test_bundle_source_marker_is_canonical_and_rejects_stale(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);wind=root/'wind';wind.mkdir();(root/'travel_agent').mkdir();(root/'requirements.txt').write_text(f'requests=={version("requests")}\n',encoding='utf8');source=wind/'wind.js';source.write_bytes(b'const a=1;\n');(root/'app.py').write_bytes(b'pass\n')
            # Marker-like JS text is not a real meta element.
            ui='<html><head><script>document.querySelector(\'meta[name="suifeng-build"]\')</script></head><body></body></html>'
            bundle=local_runtime.stamp_bundle(ui,root,wind).encode();identity=local_runtime.manifest(root,wind,bundle);source.write_bytes(b'const a=1;\r\n');self.assertEqual(local_runtime.manifest(root,wind,bundle),identity)
            (root/'.env').write_text('LOCAL_TEST_SECRET=DO_NOT_DISCLOSE',encoding='utf8');config_changed=local_runtime.manifest(root,wind,bundle);self.assertEqual(config_changed['source_sha256'],identity['source_sha256']);self.assertNotEqual(config_changed['config_revision'],identity['config_revision']);self.assertNotIn('DO_NOT_DISCLOSE',json.dumps(config_changed))
            source.write_bytes(b'const a=2;\n');self.assertRaises(local_runtime.RuntimeMismatch,local_runtime.manifest,root,wind,bundle)
            self.assertRaises(local_runtime.RuntimeMismatch,local_runtime.manifest,root,wind,b'<html>wrong</html>')

    def test_dependencies_install_only_on_actual_mismatch(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);requirements=root/'requirements.txt';requirements.write_text('sample==1.0\n',encoding='utf8');stamp=root/'stamp.json';versions={};calls=[]
            def lookup(name):
                if name not in versions:raise PackageNotFoundError(name)
                return versions[name]
            def runner(argv,**kwargs):
                calls.append(argv);self.assertEqual(argv[0],sys.executable);self.assertIn('-r',argv);versions['sample']=requirements.read_text().strip().split('==')[1];return SimpleNamespace(returncode=0)
            self.assertTrue(local_bootstrap.ensure_dependencies(root,stamp=stamp,runner=runner,lookup=lookup)['installed']);mtime=stamp.stat().st_mtime_ns
            self.assertFalse(local_bootstrap.ensure_dependencies(root,stamp=stamp,runner=runner,lookup=lookup)['installed']);self.assertEqual(stamp.stat().st_mtime_ns,mtime);self.assertEqual(len(calls),1)
            requirements.write_text('sample==1.1\n',encoding='utf8');self.assertTrue(local_bootstrap.ensure_dependencies(root,stamp=stamp,runner=runner,lookup=lookup)['installed']);self.assertEqual(len(calls),2)
            requirements.write_text('sample>=1.0\n',encoding='utf8');self.assertRaises(local_runtime.RuntimeMismatch,local_bootstrap.ensure_dependencies,root,stamp=stamp,runner=runner,lookup=lookup);self.assertEqual(len(calls),2)

    def test_port_conflict_streamlit_does_not_open_or_query_credential(self):
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1',0));s.listen();port=s.getsockname()[1];self.assertFalse(local_runtime.port_available(port))
            with patch('local_start.getpass') as pw,patch('streamlit.web.cli.main') as run,contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(local_start.start(['--port',str(port),'--no-open']),2);pw.assert_not_called();run.assert_not_called()

    def test_running_server_frozen_bundle_exact_and_stale_handshake(self):
        wind=companion();original_host=getattr(wind,'host','127.0.0.1:8516');data=wind.SITE.read_bytes();identity=local_runtime.manifest(wind.ROOT,wind.HERE,data);server=wind.create_server(0);port=server.server_address[1];host=f'127.0.0.1:{port}';thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            self.assertEqual(server.server_address[0],'127.0.0.1');self.assertFalse(local_runtime.port_available(port));self.assertEqual(local_runtime.compare_service(host,identity),'exact')
            with TemporaryDirectory() as tmp:
                file=Path(tmp)/'changed.html';file.write_bytes(b'new incompatible file');opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with patch.object(wind,'SITE',file):
                    with opener.open('http://'+host+'/',timeout=5) as response:self.assertEqual(response.read(),data)
                with patch('wind.webbrowser.open') as open_browser,contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(wind.cli(['--check','--port',str(port)]),0);open_browser.assert_not_called()
                    self.assertEqual(wind.cli(['--open','--port',str(port)]),0);open_browser.assert_called_once()
                    # The production listener remains healthy, but current disk code and old loaded identity no longer match.
                    server.runtime_manifest={**identity,'source_sha256':'0'*64};open_browser.reset_mock()
                    self.assertEqual(wind.cli(['--open','--port',str(port)]),2);open_browser.assert_not_called();self.assertEqual(local_runtime.compare_service(host,identity),'stale')
        finally:
            server.shutdown();server.server_close();thread.join(timeout=3);wind.host=original_host
