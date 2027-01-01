"""Exact task lifetime and 30-second reconnect tests use a fake clock/job."""
from datetime import date,timedelta
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from test_first_use_wind import companion


class FakeJob:
    def __init__(self,*args,**kwargs):
        self.finished=Event();self.cancelled=Event();self.done=set();self.live='合成规划进度'
        self.variant_done=0;self.outline=None;self.results=[];self.result=None;self.error=None
        self.starts=0
    def start(self):self.starts+=1


class Reconnect(TestCase):
    def setUp(self):
        self.w=companion();self.now=1000
        names=('jobs','owners','cancelled_clients','last_seen','job_requests','attachments','finished_seen','detached_clients')
        for name in names:
            p=patch.dict(getattr(self.w,name),{},clear=True);p.start();self.addCleanup(p.stop)
        p=patch.object(self.w.time,'monotonic',side_effect=lambda:self.now);p.start();self.addCleanup(p.stop)
        p=patch.object(self.w.config,'llm_candidates',return_value=[True]);p.start();self.addCleanup(p.stop)
        p=patch.object(self.w.base,'_PlanJob',side_effect=FakeJob);self.launch=p.start();self.addCleanup(p.stop)
        self.form=dict(idea='梅州当地两天',city='梅州',local_only=True,origin='梅州',transport_mode='auto',
                       days=2,people=2,rooms=1,budget=3000,start_date=str(date.today()+timedelta(days=3)),client='client-a',attachment='page-a')
    def start(self):
        result=self.w.handle('plan',self.form);self.assertIn('job',result)
        key=result['job'];return key,self.w.jobs[key][0]
    def request(self,key,attachment='page-a'):
        return dict(client='client-a',job=key,attachment=attachment)
    def test_reload_reconnect_exact_task_no_new_launch_and_stale_beacon(self):
        key,job=self.start();q=self.request(key)
        self.assertEqual(self.w.handle('poll',q)['progress'],'合成规划进度')
        self.assertEqual(self.w.handle('detach',q)['grace_seconds'],30)
        self.now+=25;self.w._sweep_jobs();self.assertFalse(job.cancelled.is_set())
        self.assertEqual(self.w.handle('poll',q)['code'],'JOB_DETACHED')
        self.assertEqual(self.w.handle('resume',dict(q,client='other'))['code'],'JOB_EXPIRED')
        fresh=self.request(key,'page-b');self.assertEqual(self.w.handle('resume',fresh)['job'],key)
        self.assertFalse(self.w.handle('detach',q)['detached'])
        self.assertEqual(self.w.handle('poll',q)['code'],'JOB_SUPERSEDED')
        self.assertEqual(self.w.handle('cancel',q)['code'],'JOB_SUPERSEDED');self.assertFalse(job.cancelled.is_set())
        self.assertIn('progress',self.w.handle('poll',fresh))
        self.assertEqual(self.w.handle('plan',self.form)['job'],key)
        self.assertIn('另一组条件',self.w.handle('plan',{**self.form,'budget':5000})['error'])
        self.launch.assert_called_once();self.assertEqual(job.starts,1)
    def test_exact_lease_expires_without_wait_for_watchdog(self):
        key,job=self.start();q=self.request(key)
        self.w.handle('detach',q);self.now+=30
        self.assertEqual(self.w.handle('resume',self.request(key,'page-b'))['code'],'JOB_EXPIRED')
        self.assertTrue(job.cancelled.is_set());self.assertNotIn(key,self.w.jobs)
        self.assertEqual(self.w.handle('plan',self.form)['code'],'JOB_EXPIRED')
        self.launch.assert_called_once()
    def test_explicit_cancel_even_during_grace_and_late_duplicate(self):
        key,job=self.start();q=self.request(key)
        self.w.handle('detach',q);self.now+=1
        self.assertTrue(self.w.handle('cancel',q)['cancelled']);self.assertTrue(job.cancelled.is_set())
        self.assertEqual(self.w.handle('resume',self.request(key,'page-b'))['code'],'JOB_EXPIRED')
        self.assertEqual(self.w.handle('plan',self.form)['code'],'JOB_EXPIRED')
        self.launch.assert_called_once()
    def test_detach_before_plan_response_and_pending_expiry(self):
        q=dict(client='client-a',attachment='page-a',job='')
        self.assertTrue(self.w.handle('detach',q)['detached'])
        self.assertTrue(self.w.handle('resume',dict(q,attachment='page-b'))['pending']);self.launch.assert_not_called()
        self.now+=5;key,job=self.start();self.now+=20
        self.assertEqual(self.w.handle('resume',self.request(key,'page-b'))['job'],key)
        self.assertFalse(job.cancelled.is_set());self.launch.assert_called_once()
        other=dict(client='client-z',attachment='page-z',job='')
        self.w.handle('detach',other);self.now+=31
        self.assertEqual(self.w.handle('plan',{**self.form,'client':'client-z'})['code'],'JOB_EXPIRED')
        self.launch.assert_called_once()
    def test_finished_result_retained_without_live_work(self):
        key,job=self.start();self.w.handle('detach',self.request(key));self.now+=5;job.finished.set()
        self.now+=40;self.w._sweep_jobs();self.assertFalse(job.cancelled.is_set())
        q=self.w.handle('resume',self.request(key,'page-b'))
        self.assertEqual(q['job'],key);self.assertTrue(q['finished']);self.launch.assert_called_once()
