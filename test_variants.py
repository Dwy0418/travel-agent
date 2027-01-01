from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
from travel_agent import variants,execution,journal,validator,revisions,agent
from test_verified_swap import base,call

class SubstantiveVariants(TestCase):
    def test_title_duplicate_small_time_shift_and_failure_not_counted(self):
        r=base();title=deepcopy(r);title['variant']={'label':'另一种颜色'};small=execution.apply(r,execution.preview(r,1,1,validator.fmt_hm(validator.parse_hm(r['itinerary']['days'][0]['items'][1]['start'])+5),allow_shorten=True));self.assertFalse(journal.release_problems(small))
        unqualified=deepcopy(r);unqualified['release_checked']=False
        out,q=variants.select([{'label':'原件','result':r},{'label':'只换标题','result':title},{'label':'微调5分','result':small},{'label':'未验','result':unqualified}],requested=4)
        self.assertEqual(len(out),1);self.assertEqual(q['shortfall'],3);self.assertEqual([x['kind'] for x in q['rejected']],['duplicate','duplicate','unqualified']);self.assertIn('未额外自动调用模型',q['message'])

    def test_verified_place_change_preserved_core_drift_rejected(self):
        from travel_agent import reroute
        r=base();q=call(r);new=reroute.apply(r,q,0,confirm_progress=True);self.assertFalse(journal.release_problems(new));drift=deepcopy(r);drift['constraints']['budget']+=100
        out,report=variants.select([{'label':'原件','result':r},{'label':'实质新站','result':new},{'label':'改预算','result':drift},{'label':'失败','error':'未通过路程验证'}],requested=4)
        self.assertEqual(len(out),2);self.assertEqual([x['kind'] for x in report['rejected']],['conditions','failed']);self.assertIn('预算',report['rejected'][0]['reason']);self.assertIn('地点',report['accepted_details'][1]['difference'])

    def test_same_core_local_origin_and_malformed_candidate(self):
        r=base();payload=dict(city='梅州',origin='',local_only=True,days=2,people=2,rooms=1,budget=r['constraints']['budget'],transport_mode='auto',start_date=r['constraints']['start_date'])
        out,q=variants.select([{'label':'正式','result':r},{'label':'格式无效','result':'bad'}],requested=2,payload=payload)
        self.assertEqual(len(out),1);self.assertEqual(q['rejected'][0]['kind'],'unqualified')
        payload['people']=3;self.assertEqual(variants.select([{'label':'人数变更','result':r}],requested=2,payload=payload)[1]['accepted'],0)

    def test_parallel_count_exact_no_retries_for_duplicates(self):
        import app
        r=base();calls=[];job=app._PlanJob('同一原条件',r['constraints'],variants=4)
        class FakeAgent:
            def __init__(self,**kw):pass
            def run_two_stage(self,request,payload):calls.append(request);return deepcopy(r)
        with patch.object(app.agent,'TravelAgent',FakeAgent),patch.object(job,'_qualify',side_effect=lambda result,*a,**kw:result):job._run_variants()
        self.assertEqual(len(calls),4);self.assertEqual(job.variant_done,4);self.assertEqual(len(job.results),1);self.assertIs(job.result,job.results[0]);self.assertEqual(job.variant_report['shortfall'],3);self.assertIsNone(job.error)

    def test_single_surviving_result_real_finish_state(self):
        import app
        from streamlit.testing.v1 import AppTest
        r=base();report={'accepted':1,'requested':4,'shortfall':3,'message':'你选择4套，获得1套','accepted_details':[{'edition':journal.edition_id(r)}],'rejected':[{'label':'重复','reason':'不重复发行'}]}
        a=AppTest.from_string("import streamlit as st,app\njob=st.session_state.get('_agent_job')\nif job:app._finish_plan_job(job)\nif st.session_state.get('result'):app._variant_quality_notice()",default_timeout=20);a.session_state['_agent_job']=SimpleNamespace(result=None,results=[r],error=None,payload={},outline=None,variant_report=report);a.run();self.assertFalse(a.exception);self.assertEqual(journal.edition_id(a.session_state['result']),journal.edition_id(r));self.assertIn('获得1套',' '.join(x.value for x in a.info))

    def test_wind_count_preflight_has_no_side_effect_and_exact_requested(self):
        import threading,time
        from test_first_use_wind import companion,WindFirstUse
        w=companion();t=WindFirstUse();t.setUp();candidate={**t.form,'multi':True}
        old=SimpleNamespace(finished=threading.Event(),cancelled=threading.Event())
        with patch.dict(w.jobs,{'older':(old,time.monotonic())},clear=True),patch.dict(w.owners,{},clear=True),patch.dict(w.last_seen,{},clear=True),patch.object(w.config,'llm_candidates',return_value=[True]),patch.object(w.base,'_PlanJob') as launch:
            for invalid in (1,5,True,'4'):
                self.assertIn('请选择',w.handle('plan',{**candidate,'variant_count':invalid})['error'])
            self.assertFalse(old.cancelled.is_set());launch.assert_not_called()
            self.assertIn('job',w.handle('plan',{**candidate,'variant_count':4}))
            self.assertEqual(launch.call_args.kwargs['variants'],4);launch.return_value.start.assert_called_once()
