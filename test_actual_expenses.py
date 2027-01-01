from copy import deepcopy
from tempfile import TemporaryDirectory
import os,uuid,json
from unittest import TestCase
from unittest.mock import patch
from travel_agent import expenses,wind_execution,journal,store,execution,preparation,validator
from test_execution import released
from test_first_use_wind import companion

class ActualExpenses(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        self.ref=wind_execution.archive(released());self.r=wind_execution.source(self.ref)
        self.id=uuid.uuid4().hex
        self.input=dict(record_id=self.id,label='餐费',amount='19.95',day='2027-01-02',category='餐饮')

    def test_cents_idempotence_and_release_not_mutated(self):
        raw=deepcopy(self.r);q=expenses.read(self.r);self.assertFalse(q['entries']);self.assertFalse(expenses._db_path().exists())
        q=expenses.add(self.r,**self.input);self.assertEqual(q['recorded_total'],19.95)
        self.assertEqual(expenses.add(self.r,**self.input),q)
        self.assertEqual(self.r,raw);self.assertEqual(execution.fingerprint(wind_execution.source(self.ref)),self.ref['fingerprint'])
        self.assertFalse(journal.release_problems(self.r))
        self.assertEqual(q['reference_total'],journal.overview(self.r)['total'])
        self.assertNotIn('餐费',json.dumps(store.share_payload(store.history_get(self.ref['id'])),ensure_ascii=False))
        self.assertNotIn('actual_expenses',self.r)
        with self.assertRaises(expenses.ExpenseError):expenses.add(self.r,**{**self.input,'amount':'20'})
        with self.assertRaises(expenses.ExpenseError):expenses.delete(self.r,self.id)
        self.assertEqual(expenses.delete(self.r,self.id,confirm=True)['recorded_total'],0)

    def test_group_allocation_is_explicit_exact_cent_and_private(self):
        from test_verified_swap import base
        self.ref=wind_execution.archive(base());self.r=wind_execution.source(self.ref)
        m=companion();q=expenses.add(self.r,**{**self.input,'amount':'100.01'});group=q['group'];self.assertEqual(group['unallocated_cents'],10001);self.assertEqual(group['allocated_count'],0)
        q=m.handle('ledger_split',{'reference':self.ref,'record_id':self.id,'payer':2,'participants':[2,1]});g=q['group'];self.assertEqual(g['allocated_cents'],10001);self.assertEqual(g['unallocated_cents'],0)
        self.assertEqual(q['entries'][0]['split']['shares'],[{'member':1,'cents':5001},{'member':2,'cents':5000}]);self.assertEqual([t['net_cents'] for t in g['members']],[-5001,5001]);self.assertEqual(sum(t['net_cents'] for t in g['members']),0)
        second=uuid.uuid4().hex;expenses.add(self.r,**{**self.input,'record_id':second,'amount':'20.03'});q=expenses.split(self.r,second,payer=1,participants=[2]);self.assertEqual([t['net_cents'] for t in q['group']['members']],[-2998,2998]);self.assertEqual(q['group']['allocated_cents'],12004)
        self.assertEqual(q['recorded_total'],120.04);self.assertNotIn('net_cents',json.dumps(m.present(self.r,self.ref),ensure_ascii=False));self.assertEqual(execution.fingerprint(wind_execution.source(self.ref)),self.ref['fingerprint'])
        for payer,members in [(True,[1]),(3,[1]),(1,[]),(1,[1,1]),(1,[False]),(1,[3]),(0,[1]),(1,'1')]:
            self.assertIn('error',m.handle('ledger_split',{'reference':self.ref,'record_id':self.id,'payer':payer,'participants':members}))
        self.assertIn('error',m.handle('ledger_split',{'reference':self.ref,'record_id':uuid.uuid4().hex,'payer':1,'participants':[2]}))
        other=wind_execution.archive(self.r);self.assertIn('error',m.handle('ledger_split',{'reference':other,'record_id':self.id,'payer':1,'participants':[2]}))
        q=expenses.split(self.r,self.id,payer=0,participants=[]);self.assertEqual(q['group']['unallocated_cents'],10001);self.assertEqual(q['recorded_total'],120.04)
        q=expenses.delete(self.r,second,confirm=True);self.assertEqual(q['group']['allocated_count'],0);self.assertEqual(q['recorded_total'],100.01)
        q=expenses.add(self.r,**{**self.input,'record_id':second,'amount':'20.03'});self.assertIsNone(next(r for r in q['entries'] if r['id']==second)['split']);self.assertEqual(q['group']['unallocated_cents'],12004)

    def test_group_streamlit_matches_companion_and_explicit_clear(self):
        from test_verified_swap import base
        self.ref=wind_execution.archive(base());self.r=wind_execution.source(self.ref)
        from streamlit.testing.v1 import AppTest
        m=companion();expenses.add(self.r,**self.input);m.handle('ledger_split',{'reference':self.ref,'record_id':self.id,'payer':2,'participants':[1,2]})
        app=AppTest.from_string("from travel_agent import expenses_ui,wind_execution\nimport streamlit as st\nexpenses_ui.render(wind_execution.source(st.session_state['ref']))",default_timeout=20);app.session_state['ref']=self.ref;app.run();self.assertFalse(app.exception)
        payer=next(x for x in app.selectbox if x.label=='实际垫付人');self.assertEqual(payer.value,2);payer.set_value(1)
        next(x for x in app.multiselect if x.label=='这笔消费由哪些同行者均分').set_value([2]);next(x for x in app.button if x.label=='保存本笔分摊').click().run();self.assertFalse(app.exception)
        q=m.handle('ledger_read',{'reference':self.ref});self.assertEqual(q['entries'][0]['split']['payer'],1);self.assertEqual(q['entries'][0]['split']['participants'],[2]);self.assertEqual([v['net_cents'] for v in q['group']['members']],[1995,-1995])
        next(x for x in app.button if x.label=='清除分摊（保留消费）').click().run();self.assertFalse(app.exception);q=expenses.read(self.r);self.assertIsNone(q['entries'][0]['split']);self.assertEqual(q['group']['unallocated_cents'],1995)

    def test_exact_edition_and_progress_marked(self):
        expenses.add(self.r,**self.input)
        marked=deepcopy(self.r);marked['itinerary'][preparation.CHECKED_KEY]={'anything':True};marked['itinerary']['days'][0]['items'][0]['locked']=True
        self.assertEqual(expenses.read(marked)['recorded_total'],19.95)
        start=self.r['itinerary']['days'][0]['items'][1]['start'];revised=execution.apply(self.r,execution.preview(self.r,1,1,validator.fmt_hm(validator.parse_hm(start)+5),allow_shorten=True))
        self.assertFalse(journal.release_problems(revised));self.assertFalse(expenses.read(revised)['entries'])
        self.assertNotEqual(expenses._key(revised),expenses._key(self.r))
        same_route_new_ref=wind_execution.archive(self.r);new=wind_execution.source(same_route_new_ref)
        self.assertFalse(expenses.read(new)['entries'])
        expenses.delete(new,self.id,confirm=True);self.assertEqual(expenses.read(self.r)['recorded_total'],19.95)

    def test_invalid_fields_and_unverified_source(self):
        for change in ({'amount':'nan'},{'amount':'1e100000000000'},{'amount':'1.001'},{'amount':'-1'},{'amount':'1000000.01'},{'label':'卡号 1234 5678 9012 3456'},{'day':'bad'},{'category':'bank'}):
            with self.subTest(change=change),self.assertRaises(expenses.ExpenseError):expenses.add(self.r,**{**self.input,**change})
        with self.assertRaises(expenses.ExpenseError):expenses.read({**self.r,'release_checked':False})
        self.assertFalse(expenses.read(self.r)['entries'])

    def test_companion_api_source_and_private_data(self):
        m=companion()
        p=m.handle('ledger_add',{'reference':self.ref,'record_id':self.id,'label':'实际饭费','amount':'23.45','date':'2027-01-02','category':'餐饮','budget':0})
        self.assertEqual(p['recorded_total'],23.45);self.assertEqual(expenses.read(self.r),p)
        self.assertIn('error',m.handle('ledger_read',{'reference':{**self.ref,'fingerprint':'x'*64}}))
        projected=m.present(self.r,self.ref);self.assertNotIn('实际饭费',json.dumps(projected,ensure_ascii=False))
        self.assertIn('error',m.handle('ledger_delete',{'reference':self.ref,'record_id':self.id,'confirm':False}))
        self.assertEqual(m.handle('ledger_delete',{'reference':self.ref,'record_id':self.id,'confirm':True})['recorded_total'],0)

    def test_streamlit_reads_companion_record_and_adds_without_plan_edit(self):
        from streamlit.testing.v1 import AppTest
        m=companion();m.handle('ledger_add',{'reference':self.ref,'record_id':self.id,'label':'测试餐费','amount':'19.95','date':'2027-01-02','category':'餐饮'})
        app=AppTest.from_string("from travel_agent import expenses_ui,wind_execution\nimport streamlit as st\nexpenses_ui.render(wind_execution.source(st.session_state['ref']))")
        app.session_state['ref']=self.ref;app.run();self.assertFalse(app.exception)
        self.assertIn('¥19.95',[x.value for x in app.metric]);next(t for t in app.text_input if t.label=='消费用途').set_value('测试公交');next(t for t in app.number_input if t.label=='实际人民币金额').set_value(10.05)
        next(b for b in app.button if b.label=='记入实际消费').click();app.run();self.assertFalse(app.exception)
        self.assertEqual(m.handle('ledger_read',{'reference':self.ref})['recorded_total'],30.0)
        self.assertEqual(execution.fingerprint(wind_execution.source(self.ref)),self.ref['fingerprint'])
