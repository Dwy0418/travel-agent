from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
from travel_agent import visit_progress as v,wind_execution,execution,journal,revisions,preparation_progress
from test_verified_swap import base,call
from test_first_use_wind import companion

class SharedVisit(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        self.ref=wind_execution.archive(base());self.r=wind_execution.source(self.ref)
        self.rows=v.read(self.r)['stops']
    def test_cross_interfaces_explicit_marks_and_revoke_no_archive_mutation(self):
        w=companion();row=self.rows[0];before=deepcopy(self.r)
        q=w.handle('visit_read',{'reference':self.ref});self.assertEqual(q['completed'],0)
        self.assertEqual(w.handle('visit_mark',{'reference':self.ref,'stop':row['id'],'done':True})['completed'],1)
        self.assertTrue(v.completed(self.r,row['day'],row['index']))
        self.assertEqual(self.r,before);self.assertEqual(execution.fingerprint(wind_execution.source(self.ref)),self.ref['fingerprint'])
        v.mark(self.r,row['id'],False);self.assertEqual(w.handle('visit_read',{'reference':self.ref})['completed'],0)
        self.assertIn('error',w.handle('visit_mark',{'reference':self.ref,'stop':'bogus','done':True}))
        self.assertIn('error',w.handle('visit_mark',{'reference':self.ref,'stop':row['id'],'done':'true'}))
        self.assertIn('error',w.handle('visit_read',{'reference':{**self.ref,'fingerprint':'x'*64}}))
    def test_completed_target_and_stale_preview_refused(self):
        row=next(x for x in self.rows if x['day']==2 and x['index']==3);p=call(self.r)
        with patch('travel_agent.verified_swap.candidates',return_value=p):q=wind_execution.swap_preview(self.ref,dict(day=2,index=3,prefix_confirmed=True,confirm_progress=True,desired='替代馆'))
        v.mark(self.r,row['id'],True)
        with self.assertRaisesRegex(revisions.Conflict,'完成'):wind_execution.swap_apply(self.ref,q['token'],0,confirm_progress=True)
        with self.assertRaisesRegex(revisions.Conflict,'完成'):execution.preview(self.r,row['day'],row['index'],row['start'])
        changed=deepcopy(self.r);changed['itinerary']['days'][1]['items'][3]['name']='别的景点'
        with self.assertRaisesRegex(revisions.Conflict,'完成'):v.preserve(self.r,changed)
        v.mark(self.r,row['id'],False)
        self.assertFalse(v.completed(self.r,2,3))
    def test_unchanged_completed_transfer_and_independent_revoke(self):
        row=self.rows[0];v.mark(self.r,row['id'],True);p=call(self.r)
        with patch('travel_agent.verified_swap.candidates',return_value=p):q=wind_execution.swap_preview(self.ref,dict(day=2,index=3,prefix_confirmed=True,confirm_progress=True,desired='替代馆'))
        r,ref=wind_execution.swap_apply(self.ref,q['token'],0,confirm_progress=True)
        self.assertTrue(v.completed(r,row['day'],row['index']));self.assertEqual(v.read(r)['completed'],1)
        self.assertFalse(v.completed(r,2,3));v.mark(r,row['id'],False);self.assertEqual(v.read(r)['completed'],0);self.assertEqual(v.read(self.r)['completed'],1)
        self.assertEqual(execution.fingerprint(wind_execution.source(ref)),ref['fingerprint'])
        self.assertNotIn('done',preparation_progress.snapshot(self.r)['itinerary']['days'][0]['items'][0]);self.assertNotIn('done',self.r['itinerary']['days'][0]['items'][0])
    def test_streamlit_real_ui_mark_and_revoke(self):
        from streamlit.testing.v1 import AppTest
        row=self.rows[0];a=AppTest.from_string("import streamlit as st\nfrom travel_agent import visit_ui\nvisit_ui.render(st.session_state['result'],1)",default_timeout=20);a.session_state['result']=self.r;a.run();self.assertFalse(a.exception)
        key='visit_'+journal.edition_id(self.r)+'_'+row['id'];a.button(key=key).click().run();self.assertFalse(a.exception);self.assertEqual(v.read(self.r)['completed'],1);self.assertEqual(a.button(key=key).label,'撤销完成')
        a.button(key=key).click().run();self.assertFalse(a.exception);self.assertEqual(v.read(self.r)['completed'],0)
        self.assertEqual(execution.fingerprint(a.session_state['result']),self.ref['fingerprint'])

    def test_execution_ui_excludes_completed_and_resets_stale_selection(self):
        from streamlit.testing.v1 import AppTest
        row=self.rows[0];v.mark(self.r,row['id'],True)
        script="import streamlit as st\nfrom datetime import time\nfrom travel_agent import execution_ui\nexecution_ui.render(st.session_state['result'],1,time(9,0),lambda *a:None,lambda:None)"
        a=AppTest.from_string(script,default_timeout=20);a.session_state['result']=self.r;a.session_state['execution_first_1']=row['index'];a.run()
        self.assertFalse(a.exception);select=a.selectbox(key='execution_first_1');self.assertNotIn(row['name'],' '.join(select.options))
        self.assertNotEqual(select.value,row['index'])
