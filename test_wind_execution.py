from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
import time
from types import SimpleNamespace
from threading import Event

from travel_agent import journal, revisions, store, wind_execution
from test_execution import cross_city, released
from test_first_use_wind import companion


class FormalCompanionExecution(TestCase):
    def setUp(self):
        data=TemporaryDirectory();self.addCleanup(data.cleanup)
        env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':data.name});env.start();self.addCleanup(env.stop)
        pending=patch.dict(wind_execution._pending,{},clear=True);pending.start();self.addCleanup(pending.stop)

    def test_exact_reference_cross_city_preview_apply_original_stays(self):
        r=cross_city();before=deepcopy(r);ref=wind_execution.archive(r)
        request=dict(day=2,index=0,ready_at='09:00',from_previous=True,prefix_confirmed=True,
                     itinerary={'days':[]},budget={'total':0}) # untrusted client projection ignored
        p=wind_execution.preview(ref,request)
        self.assertTrue(p['token'])
        self.assertEqual(r,before)
        self.assertEqual(wind_execution.source(ref)['itinerary'],before['itinerary'])
        result,updated=wind_execution.apply(ref,p['token'])
        self.assertNotEqual(ref,updated)
        self.assertEqual(wind_execution.source(updated)['itinerary'],result['itinerary'])
        self.assertEqual(wind_execution.source(ref)['itinerary'],before['itinerary'])
        self.assertFalse(journal.release_problems(result))
        self.assertEqual(result['budget'],before['budget'])
        self.assertEqual(result['itinerary']['days'][1]['items'][0]['route']['depart_at'],'09:00')
        self.assertEqual(result['itinerary']['days'][1]['items'][-1],before['itinerary']['days'][1]['items'][-1])
        self.assertEqual(store.history_get(updated['id'])['params']['revision_of'],ref['id'])
        self.assertEqual(wind_execution.keep(updated),{'saved':True})
        self.assertEqual(wind_execution.keep(updated),{'saved':True})
        changed=wind_execution.source(updated);changed['itinerary']['days'][0]['items'][0]['note']='用户在其他页面的独立记录'
        self.assertTrue(store.save_trip(changed,'用户另行修改版本')[0])
        with self.assertRaisesRegex(revisions.Conflict,'不会覆盖'):wind_execution.keep(updated)
        self.assertEqual(store.get_trip(updated['id'])['name'],'用户另行修改版本')
        self.assertTrue(store.save_trip(result)[0])
        self.assertTrue(store.delete_history(updated['id'])[0])
        self.assertEqual(wind_execution.source(updated)['itinerary'],result['itinerary'])
        with self.assertRaises(revisions.Conflict):wind_execution.apply(ref,p['token'])

    def test_rejects_missing_source_stale_ref_uncertain_prefix_and_impossible(self):
        ref=wind_execution.archive(released())
        req=dict(day=1,index=1,ready_at='22:00',allow_shorten=True)
        with self.assertRaisesRegex(revisions.Conflict,'以前'):wind_execution.preview(ref,req)
        req['prefix_confirmed']=True
        with self.assertRaises(revisions.Conflict):wind_execution.preview(ref,req)
        with self.assertRaises(revisions.Conflict):wind_execution.preview({**ref,'fingerprint':'0'*64},req)
        with self.assertRaises(revisions.Conflict):wind_execution.preview(None,req)
        req['marks']=[{'index':1,'done':True}]
        with self.assertRaisesRegex(revisions.Conflict,'已标记完成'):wind_execution.preview(ref,req)
        self.assertEqual(len(store.history()),1)

    def test_real_poll_archives_and_returns_immutable_reference(self):
        wind=companion();finished=Event();finished.set();value=cross_city()
        job=SimpleNamespace(finished=finished,results=[],result=value,error=None)
        with patch.dict(wind.jobs,{'test-formal':(job,time.monotonic())}),patch.dict(wind.last_seen,{}):
            plan=wind.handle('poll',{'job':'test-formal'})['plans'][0]
            self.assertEqual(plan['days'][1]['items'][0]['source_index'],0)
            self.assertEqual(plan['source_ref'],wind.handle('poll',{'job':'test-formal'})['plans'][0]['source_ref'])
            self.assertEqual(len(store.history()),1)
            preview=wind.handle('execution_preview',{'reference':plan['source_ref'],'request':dict(day=2,index=0,ready_at='09:00',from_previous=True)})
            adopted=wind.handle('execution_apply',{'reference':plan['source_ref'],'token':preview['token']})['plan']
            self.assertNotEqual(adopted['source_ref'],plan['source_ref'])
            self.assertEqual(adopted['days'][1]['items'][0]['start'],'11:00')
            self.assertEqual(plan['days'][1]['items'][0]['start'],'10:30')
