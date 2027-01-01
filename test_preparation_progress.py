from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
from travel_agent import preparation_progress as progress,preparation,wind_execution,execution,journal,store
from test_verified_swap import base,call
from test_first_use_wind import companion

class SharedPreparation(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        self.ref=wind_execution.archive(base());self.r=wind_execution.source(self.ref)
        self.hotel=next(t['id'] for t in preparation.build(self.r)['tasks'] if t['category']=='hotel');self.opening=next(t['id'] for t in preparation.build(self.r)['tasks'] if t['category']=='opening')

    def test_source_immutable_cross_interface_mark_and_revoke(self):
        m=companion();before=deepcopy(self.r);self.assertFalse(progress._path().exists())
        q=m.handle('preparation_read',{'reference':self.ref});self.assertEqual(q['done'],0);self.assertFalse(q['initialized'])
        q=m.handle('preparation_mark',{'reference':self.ref,'task':self.hotel,'done':True});self.assertEqual(q['done'],1);self.assertTrue(q['initialized']);self.assertEqual(progress.read(self.r)['done'],1)
        self.assertEqual(self.r,before);self.assertEqual(execution.fingerprint(wind_execution.source(self.ref)),self.ref['fingerprint'])
        progress.mark(self.r,self.hotel,False);self.assertEqual(m.handle('preparation_read',{'reference':self.ref})['done'],0)
        self.assertIn('error',m.handle('preparation_mark',{'reference':self.ref,'task':'bogus','done':True}));self.assertIn('error',m.handle('preparation_read',{'reference':{**self.ref,'fingerprint':'x'*64}}))
        with self.assertRaises(progress.ProgressError):progress.migrate(self.r,[self.hotel],confirm=True)

    def test_legacy_explicit_migration_and_private_export(self):
        with self.assertRaises(progress.ProgressError):progress.migrate(self.r,[self.hotel])
        self.assertEqual(progress.migrate(self.r,[self.hotel],confirm=True)['done'],1)
        public=progress.snapshot(self.r);private=progress.snapshot(self.r,include_private=True)
        self.assertTrue(preparation.build(public)['private_hidden']);self.assertEqual(preparation.build(public)['done'],0);self.assertEqual(preparation.build(private)['done'],1)
        self.assertIn('未附私人状态',journal.preparation_html(public));self.assertNotIn('项已自行确认',journal.preparation_html(public));self.assertIn('项已自行确认',journal.preparation_html(private))
        with self.assertRaises(progress.ProgressError):progress.migrate(self.r,[self.hotel],confirm=True)
        progress.mark(self.r,self.hotel,False);self.assertEqual(preparation.build(progress.snapshot(self.r,include_private=True,legacy_ids=[self.hotel]))['done'],0)

    def test_exact_task_transfer_to_verified_revision_and_old_original(self):
        progress.mark(self.r,self.hotel,True);progress.mark(self.r,self.opening,True);p=call(self.r)
        with patch('travel_agent.verified_swap.candidates',return_value=p):q=wind_execution.swap_preview(self.ref,dict(day=2,index=3,prefix_confirmed=True,confirm_progress=True,desired='替代馆'))
        new,ref=wind_execution.swap_apply(self.ref,q['token'],0,confirm_progress=True);original=wind_execution.source(self.ref);revised=wind_execution.source(ref)
        self.assertEqual(progress.read(original)['done'],2);current=progress.read(revised);self.assertEqual(current['done'],1)
        self.assertTrue(next(t for t in current['tasks'] if t['id']==self.hotel)['done']);self.assertNotIn(self.opening,[t['id'] for t in current['tasks']]);self.assertFalse(next(t for t in current['tasks'] if t['category']=='opening')['done'])
        progress.mark(revised,self.hotel,False);self.assertEqual(progress.read(revised)['done'],0);self.assertEqual(progress.read(original)['done'],2)
        self.assertEqual(execution.fingerprint(original),self.ref['fingerprint']);self.assertEqual(execution.fingerprint(revised),ref['fingerprint'])

    def test_formal_streamlit_private_confirmation_does_not_change_source(self):
        from streamlit.testing.v1 import AppTest
        m=companion();m.handle('preparation_mark',{'reference':self.ref,'task':self.hotel,'done':True})
        a=AppTest.from_string("import app,streamlit as st\napp.render_preparation(st.session_state['result'])",default_timeout=20);a.session_state['result']=self.r;a.run();self.assertFalse(a.exception)
        key='prep_'+self.r['_local_id']+'_'+self.hotel;self.assertEqual(a.button(key=key).label,'撤销完成标记');a.button(key=key).click().run();self.assertFalse(a.exception)
        self.assertEqual(m.handle('preparation_read',{'reference':self.ref})['done'],0);self.assertEqual(execution.fingerprint(a.session_state['result']),self.ref['fingerprint'])

    def test_anonymous_group_assignment_is_independent_private_and_cross_interface(self):
        m=companion();before=deepcopy(self.r);q=m.handle('preparation_assign',{'reference':self.ref,'task':self.hotel,'member':2})
        self.assertEqual(q['member_count'],2);self.assertEqual(q['done'],0);self.assertFalse(q['initialized']);self.assertEqual(next(t for t in q['tasks'] if t['id']==self.hotel)['assignee'],2)
        for member in (True,3,-2,'1',None):
            self.assertIn('error',m.handle('preparation_assign',{'reference':self.ref,'task':self.hotel,'member':member}))
        self.assertIn('error',m.handle('preparation_assign',{'reference':self.ref,'task':'bogus','member':1}))
        self.assertIn('error',m.handle('preparation_assign',{'reference':{**self.ref,'fingerprint':'x'*64},'task':self.hotel,'member':1}))
        progress.mark(self.r,self.hotel,True);self.assertEqual(progress.read(self.r)['done'],1)
        from streamlit.testing.v1 import AppTest
        a=AppTest.from_string("import app,streamlit as st\napp.render_preparation(st.session_state['result'])",default_timeout=20);a.session_state['result']=self.r;a.run();self.assertFalse(a.exception)
        key='prep_role_'+self.r['_local_id']+'_'+self.hotel;self.assertEqual(a.selectbox(key=key).value,2)
        a.selectbox(key=key).set_value(-1).run();self.assertFalse(a.exception)
        current=m.handle('preparation_read',{'reference':self.ref});self.assertEqual(current['done'],1);self.assertEqual(next(t for t in current['tasks'] if t['id']==self.hotel)['assignee'],-1)
        progress.assign(self.r,self.hotel,0);a.run();self.assertEqual(a.selectbox(key=key).value,0)
        self.assertEqual(self.r,before);self.assertEqual(execution.fingerprint(wind_execution.source(self.ref)),self.ref['fingerprint'])
        for private in (False,True):
            exported=progress.snapshot(self.r,include_private=private);self.assertFalse(any('assignee' in t for t in preparation.build(exported)['tasks']));self.assertNotIn('同行者 2',preparation.export_text(exported))

    def test_group_assignment_only_transfers_unchanged_tasks_even_without_marks(self):
        progress.assign(self.r,self.hotel,2);progress.assign(self.r,self.opening,1);self.assertFalse(progress.read(self.r)['initialized'])
        p=call(self.r)
        with patch('travel_agent.verified_swap.candidates',return_value=p):q=wind_execution.swap_preview(self.ref,dict(day=2,index=3,prefix_confirmed=True,confirm_progress=True,desired='替代馆'))
        new,ref=wind_execution.swap_apply(self.ref,q['token'],0,confirm_progress=True);revised=wind_execution.source(ref)
        current=progress.read(revised);self.assertEqual(current['done'],0);self.assertFalse(current['initialized'])
        self.assertEqual(next(t for t in current['tasks'] if t['id']==self.hotel)['assignee'],2)
        self.assertEqual(next(t for t in current['tasks'] if t['category']=='opening')['assignee'],0)
        progress.assign(revised,self.hotel,0);progress.transfer(self.r,revised)
        self.assertEqual(next(t for t in progress.read(revised)['tasks'] if t['id']==self.hotel)['assignee'],0)
        self.assertEqual(next(t for t in progress.read(self.r)['tasks'] if t['id']==self.hotel)['assignee'],2)

    def test_same_task_id_changed_price_or_source_requires_fresh_confirmation(self):
        from travel_agent import tools
        progress.mark(self.r,self.hotel,True);changed=deepcopy(self.r)
        hotel=next(x for d in changed['itinerary']['days'] for x in d['items'] if x['type']=='hotel');hotel['cost']+=1
        changed['budget']=tools.summarize_cost(changed['itinerary']);self.assertFalse(journal.release_problems(changed))
        ref=wind_execution.archive(changed);revised=wind_execution.source(ref);self.assertIn(self.hotel,[t['id'] for t in preparation.build(revised)['tasks']]);progress.transfer(self.r,revised)
        self.assertEqual(progress.read(revised)['done'],0);self.assertEqual(progress.read(self.r)['done'],1)
