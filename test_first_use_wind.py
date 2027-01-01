import sys
import threading
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from travel_agent import config, journal, natural


def companion():
    directory=str(Path(__file__).parent/'wind')
    sys.path.insert(0,directory)
    try:
        with patch.multiple(config,HTTP_TIMEOUT=config.HTTP_TIMEOUT,HTTP_RETRIES=config.HTTP_RETRIES,LLM_RETRIES=config.LLM_RETRIES,MAX_ITERATIONS=config.MAX_ITERATIONS):
            import wind
            return wind
    finally:sys.path.remove(directory)


class WindFirstUse(unittest.TestCase):
    def setUp(self):
        self.wind=companion()
        self.form=dict(idea='深圳飞乌鲁木齐往返2人，8天7晚，人均8000元，当地租SUV自驾北疆环线',
                       city='乌鲁木齐市',origin='深圳市',transport_mode='flight',days=8,people=2,rooms=1,budget=16000,
                       start_date=str(date.today()+timedelta(days=20)))

    def test_parser_stays_consistent_with_streamlit(self):
        parsed=self.wind.handle('parse',self.form)
        self.assertEqual((parsed['origin'],parsed['city'],parsed['transport_mode']),('深圳市','乌鲁木齐市','flight'))
        self.assertTrue(parsed['local_self_drive'])
        self.assertFalse(parsed['local_only'])
        self.assertTrue(natural.local_scope_intent('已经在目的地，仅规划当地'))
        self.assertFalse(natural.local_scope_intent('不要只规划当地，深圳往返'))
        self.assertEqual(set(self.wind.handle('parse',{'idea':'深圳去北京，去程高铁返程飞机'})['transport_conflict']),{'flight','high_speed'})

    def test_explicit_scope_and_modes_stop_before_job(self):
        with patch.object(self.wind.base,'_PlanJob') as job:
            for changed,phrase in [({'origin':''},'还差出发地'),({'transport_mode':'auto'},'统一出行方式'),({'idea':'深圳去乌鲁木齐，去程高铁返程飞机'},'统一去返方式'),({'city':'东京','idea':'深圳去东京','transport_mode':'auto'},'不包含跨境往返'),({'idea':'深圳去乌鲁木齐，全程无障碍'},'无障碍')]:
                bad={**self.form,**changed}
                self.assertIn(phrase,self.wind.handle('validate',bad)['error'])
                self.assertIn(phrase,self.wind.handle('plan',bad)['error'])
            job.assert_not_called()
            local={**self.form,'origin':'','local_only':True}
            self.assertEqual(self.wind.handle('validate',local),{'ready':True})
            self.assertTrue(self.wind.payload(local)['local_only'])
            self.assertEqual(self.wind.payload(local)['origin'],local['city'])
            checked=self.wind.payload(self.form)
            self.assertEqual(checked['transport_mode'],'flight')
            self.assertEqual(checked['budget'],16000)
            self.assertTrue(checked['local_self_drive'])
            self.assertEqual(self.wind.handle('validate',self.form),{'ready':True})
            job.assert_not_called()

    def test_failed_formal_job_preserves_precise_reason(self):
        finished=threading.Event();finished.set()
        reason='未能生成正式手册：缺少实测接驳证据。'
        j=SimpleNamespace(finished=finished,results=[],result=None,error=journal.ReleaseError(reason))
        with patch.dict(self.wind.jobs,{'test-wind-first-use':(j,time.monotonic())}),patch.dict(self.wind.last_seen,{}):
            self.assertEqual(self.wind.handle('poll',{'job':'test-wind-first-use'}),{'error':reason})
