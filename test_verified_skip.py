from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
from travel_agent import verified_skip as s,execution,journal,revisions,visit_progress,wind_execution
from test_verified_swap import base
from test_first_use_wind import companion

def leg(a,b,x,y,mode):
    return {'success':True,'map_provider':'amap','mode':mode,'duration_sec':600,'distance_m':900,'cost_yuan':0 if mode=='walking' else 10,'estimated':False}

class VerifiedSkip(TestCase):
    def test_free_optional_removal_preserves_remaining_items_and_exact_budget(self):
        r=base();before=deepcopy(r);q=s.preview(r,2,3,route=leg,confirm_progress=True);n=s.apply(r,q,confirm_progress=True)
        self.assertEqual(r,before);self.assertFalse(journal.release_problems(n));self.assertEqual(n['itinerary']['days'][0],r['itinerary']['days'][0])
        old=r['itinerary']['days'][1]['items'];new=n['itinerary']['days'][1]['items']
        self.assertNotIn(old[3]['name'],[x['name'] for x in new]);self.assertEqual(old[:3],new[:3])
        self.assertEqual(old[4]['start'],new[3]['start']);self.assertEqual(old[4]['end'],new[3]['end']);self.assertEqual(new[3]['route']['from'],old[1]['name'])
        self.assertEqual(q['summary']['delta'],10);self.assertEqual(q['summary']['route']['minutes'],10)
        self.assertNotEqual(journal.edition_id(r),journal.edition_id(n))
        with self.assertRaises(revisions.Conflict):s.apply(r,q) # explicit consent
        with self.assertRaises(revisions.Conflict):s.preview(r,2,3,route=leg,confirm_progress=True,budget_locked=True)

    def test_required_count_paid_appointment_or_timing_refused(self):
        for change in ('required','count','daily_exact','booking','paid'):
            r=base();item=r['itinerary']['days'][1]['items'][3]
            if change=='required':r['constraints']['must_do']=item['name']
            elif change=='count':r['constraints']['min_attractions']=4
            elif change=='daily_exact':r['constraints']['request']='每天安排2个景点'
            elif change=='booking':item['needs_booking']=True
            else:item['cost_basis']='estimated';item['cost']=5
            with patch('travel_agent.tools.plan_route') as route:
                with self.assertRaises(revisions.Conflict):s.preview(r,2,3,confirm_progress=True)
                route.assert_not_called()
        r=base()
        for data in ({'success':False},{'success':True,'map_provider':'estimated','estimated':True,'duration_sec':600,'distance_m':1000,'cost_yuan':10,'mode':'driving'}, {**leg(0,0,0,0,'driving'),'duration_sec':999999}):
            with self.assertRaises(revisions.Conflict):s.preview(r,2,3,route=lambda *a,d=data:d,confirm_progress=True)

    def test_exact_token_and_completed_mark_after_preview_block(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        r=base();ref=wind_execution.archive(r);original=wind_execution.source(ref);state=dict(day=2,index=3,choice='same',prefix_confirmed=True,confirm_progress=True)
        w=companion()
        with patch('travel_agent.tools.plan_route',side_effect=lambda a,b,x,y,mode='driving':leg(a,b,x,y,mode)):q=w.handle('skip_preview',{'reference':ref,'request':state})
        self.assertIn('token',q);target=next(x for x in visit_progress.read(original)['stops'] if x['day']==2 and x['index']==3);visit_progress.mark(original,target['id'],True)
        bad=w.handle('skip_apply',{'reference':ref,'token':q['token'],'confirm_progress':True});self.assertIn('完成',bad['error']);self.assertEqual(execution.fingerprint(wind_execution.source(ref)),ref['fingerprint'])
        visit_progress.mark(original,target['id'],False)
        with patch('travel_agent.tools.plan_route',side_effect=lambda a,b,x,y,mode='driving':leg(a,b,x,y,mode)):q=w.handle('skip_preview',{'reference':ref,'request':state})
        new=w.handle('skip_apply',{'reference':ref,'token':q['token'],'confirm_progress':True})['plan'];self.assertNotEqual(new['source_ref'],ref);self.assertNotEqual(new['edition_id'],journal.edition_id(original))
        self.assertIn('error',w.handle('skip_apply',{'reference':ref,'token':q['token'],'confirm_progress':True}))

    def test_streamlit_only_queries_after_explicit_preview(self):
        from streamlit.testing.v1 import AppTest
        r=base();scope=f"{execution.fingerprint(r)[:16]}_2_3"
        script="import streamlit as st\nfrom travel_agent import verified_skip_ui\ndef commit(n,msg):st.session_state['r']=n;return True\nverified_skip_ui.render(st.session_state['r'],2,3,commit)"
        with patch('travel_agent.tools.plan_route',side_effect=lambda a,b,x,y,mode='driving':leg(a,b,x,y,mode)) as route:
            t=AppTest.from_string(script,default_timeout=20);t.session_state['r']=r;t.run();self.assertFalse(t.exception);route.assert_not_called()
            t.checkbox(key='skip_enable_'+scope).check().run();t.checkbox(key='skip_confirm_'+scope).check().run();route.assert_not_called()
            t.button(key='skip_preview_'+scope).click().run();self.assertFalse(t.exception);route.assert_called_once()
            t.button(key='skip_apply_'+scope).click().run();self.assertFalse(t.exception);route.assert_called_once()
            self.assertNotEqual(journal.edition_id(t.session_state['r']),journal.edition_id(r))
