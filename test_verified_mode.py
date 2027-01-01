from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
from travel_agent import verified_mode,wind_execution,journal,revisions,execution,visit_progress,tools
from test_verified_swap import base
from test_first_use_wind import companion


class VerifiedMode(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        r=base()
        for d in r['itinerary']['days']:
            for x in d['items']:
                if x.get('lng') is not None:x['coordinate_system']='GCJ-02'
        self.ref=wind_execution.archive(r);self.r=wind_execution.source(self.ref)
        self.walk=dict(success=True,mode='walking',distance_m=200,duration_sec=300,cost_yuan=0,estimated=False,map_provider='amap')

    def test_keeps_all_times_stops_and_rest_incoming_only(self):
        before=deepcopy(self.r);p=verified_mode.preview(self.r,1,3,'walking',lookup=lambda *a:self.walk,confirm_progress=True,budget_locked=True);s=p['summary'];self.assertEqual(s['earliest_depart'],'14:00');self.assertEqual(s['latest_depart'],'14:25');self.assertEqual(s['next_start'],'14:30');self.assertEqual(s['delta'],0)
        n=verified_mode.apply(self.r,p,confirm_progress=True);self.assertFalse(journal.release_problems(n));self.assertEqual(self.r,before)
        for i,(a,b) in enumerate(zip(self.r['itinerary']['days'][0]['items'],n['itinerary']['days'][0]['items'])):
            if i!=3:self.assertEqual(a,b)
            else:
                for k in ('name','start','end','cost','address'):self.assertEqual(a.get(k),b.get(k))
                self.assertEqual(b['route']['depart_at'],'14:25');self.assertEqual(b['route']['mode'],'walking')
        self.assertEqual(n['itinerary']['days'][1],self.r['itinerary']['days'][1]);self.assertNotEqual(execution.fingerprint(n),execution.fingerprint(self.r))

    def test_reject_timing_walk_limit_mode_fallback_stale_and_lock(self):
        for altered in ({'duration_sec':1860},{'distance_m':4000},{'mode':'driving'},{'estimated':True},{'map_provider':None}):
            with self.subTest(altered=altered),self.assertRaises(revisions.Conflict):verified_mode.preview(self.r,1,3,'walking',lookup=lambda *a:{**self.walk,**altered},confirm_progress=True)
        for field in ('locked','reserved'):
            r=deepcopy(self.r);r['itinerary']['days'][0]['items'][3][field]=True
            with self.assertRaises(revisions.Conflict):verified_mode.preview(r,1,3,'walking',lookup=lambda *a:self.walk,confirm_progress=True)
        with self.assertRaises(revisions.Conflict):verified_mode.preview(self.r,1,3,'walking',lookup=lambda *a:self.walk)
        p=verified_mode.preview(self.r,1,3,'walking',lookup=lambda *a:self.walk,confirm_progress=True);p['leg']['cost_yuan']=1
        with self.assertRaises(revisions.Conflict):verified_mode.apply(self.r,p,confirm_progress=True)

    def test_transit_requires_actual_lines_and_walk_explicit_cost_and_budget(self):
        q=dict(self.walk,mode='transit',duration_sec=600,cost_yuan=2,distance_m=1000,summary='合成公交测试线路',walking_distance_m=100)
        for k in ('summary','walking_distance_m'):
            bad={**q};bad.pop(k)
            with self.assertRaises(revisions.Conflict):verified_mode.preview(self.r,1,3,'transit',lookup=lambda *a:bad,confirm_progress=True)
        with self.assertRaises(revisions.Conflict):verified_mode.preview(self.r,1,3,'transit',lookup=lambda *a:{**q,'transit_booking_risk':True},confirm_progress=True)
        with self.assertRaises(revisions.Conflict):verified_mode.preview(self.r,1,3,'transit',lookup=lambda *a:q,confirm_progress=True,budget_locked=True)
        p=verified_mode.preview(self.r,1,3,'transit',lookup=lambda *a:q,confirm_progress=True);self.assertEqual(p['summary']['reserve'],4);self.assertEqual(p['summary']['delta'],4);self.assertEqual(p['leg']['walking_distance_m'],100)
        n=verified_mode.apply(self.r,p,confirm_progress=True);self.assertFalse(journal.release_problems(n))
        self.assertEqual(n['itinerary']['days'][0]['items'][3]['route']['summary'],'合成公交测试线路')

    def test_wind_formal_revision_one_time_token_and_progress_recheck(self):
        m=companion();req=dict(day=1,index=3,mode='walking',prefix_confirmed=True,confirm_progress=True,budget_locked=True)
        with patch('travel_agent.tools.plan_route',return_value=self.walk):q=m.handle('mode_preview',{'reference':self.ref,'request':req})
        self.assertIn('token',q,q);self.assertIn('error',m.handle('mode_apply',{'reference':self.ref,'token':q['token'],'confirm_progress':False}))
        r=m.handle('mode_apply',{'reference':self.ref,'token':q['token'],'confirm_progress':True});self.assertNotIn('error',r,r);new=r['plan']['source_ref'];self.assertNotEqual(new,self.ref);self.assertEqual(execution.fingerprint(wind_execution.source(self.ref)),self.ref['fingerprint']);self.assertEqual(wind_execution.source(new)['itinerary']['days'][0]['items'][3]['route']['mode'],'walking');self.assertIn('error',m.handle('mode_apply',{'reference':self.ref,'token':q['token'],'confirm_progress':True}))
