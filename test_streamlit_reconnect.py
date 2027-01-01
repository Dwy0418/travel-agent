from threading import Event
from unittest import TestCase
from types import SimpleNamespace
from travel_agent.plan_sessions import LocalPlanRegistry


class LocalPlanSessions(TestCase):
    def setUp(self):
        self.now=100.0
        self.registry=LocalPlanRegistry(clock=lambda:self.now,watchdog=False)
        self.job=SimpleNamespace(cancelled=Event(),finished=Event())
        self.payload={"city":"梅州","days":2,"must_do":["合成测试地点"]}
        self.token=self.registry.register(self.job,self.payload,"old")

    def test_same_job_reconnect_owner_and_finished_result_claim(self):
        self.now+=29
        r=self.registry.resume(self.token,"new")
        self.assertIs(r["job"],self.job);self.assertEqual(r["payload"],self.payload)
        self.assertFalse(self.registry.touch(self.token,"old",self.job))
        self.assertFalse(self.registry.cancel(self.token,"old",self.job))
        self.assertFalse(self.job.cancelled.is_set())
        self.assertTrue(self.registry.touch(self.token,"new",self.job))
        self.job.finished.set();self.registry.sweep()
        self.assertFalse(self.registry.claim(self.token,"old",self.job))
        self.assertTrue(self.registry.claim(self.token,"new",self.job))
        self.assertEqual(self.registry.peek(self.token),"claimed")
        self.assertIs(self.registry.resume(self.token,"reload")["job"],self.job)

    def test_expiry_keeps_conditions_not_running_job(self):
        self.now+=30;self.registry.sweep()
        self.assertTrue(self.job.cancelled.is_set())
        r=self.registry.resume(self.token,"new")
        self.assertEqual(r["state"],"expired");self.assertNotIn("job",r)
        self.assertEqual(r["payload"],self.payload)
        self.now+=901;self.assertEqual(self.registry.peek(self.token),"missing")

    def test_cancel_and_foreign_token_do_not_relaunch(self):
        self.assertEqual(self.registry.resume("wrong","other")["state"],"missing")
        self.assertTrue(self.registry.cancel(self.token,"old",self.job))
        self.assertTrue(self.job.cancelled.is_set())
        self.assertEqual(self.registry.resume(self.token,"new")["state"],"cancelled")
        self.assertFalse(self.registry.touch(self.token,"old",self.job))

    def test_local_binding_gate(self):
        import app
        from unittest.mock import patch
        for address,host,expected in [("127.0.0.1","127.0.0.1:8501","suifeng_job_8501"),
                                      ("0.0.0.0","127.0.0.1:8501",""),
                                      ("127.0.0.1","remote.example.com","")]:
            with patch.object(app.st,"get_option",return_value=address),patch.object(type(app.st.context),"headers",new_callable=__import__("unittest.mock",fromlist=["PropertyMock"]).PropertyMock) as headers:
                headers.return_value={"Host":host}
                self.assertEqual(app._local_plan_cookie_name(),expected)


class FixtureStreamlitJob:
    """Visibly synthetic offline job for the real browser smoke only."""
    launches=0
    def __init__(self,request,payload,variants=1):
        import time,secrets
        self.payload=payload;self.run_id=secrets.token_hex(6);self.started=time.monotonic()
        self.finished=Event();self.cancelled=Event();self.done=set();self.live="合成测试规划正在执行"
        self.poi_total=0;self.poi_done=0;self.is_draft=False;self.outline=None;self.result=None;self.results=[]
        self.error=None;self.variant_report=None
    def elapsed(self):
        import time
        return time.monotonic()-self.started
    def start(self):
        import threading
        type(self).launches+=1
        def complete():
            if self.cancelled.is_set():return
            from test_verified_swap import base
            self.result=base();self.results=[self.result];self.finished.set()
        t=threading.Timer(60 if type(self).launches>=3 else 12,complete);t.daemon=True;t.start()
