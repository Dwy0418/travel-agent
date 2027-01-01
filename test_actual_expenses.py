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
