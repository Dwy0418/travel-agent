"""Explicit calendar date provenance and zero-work formal preflight."""
from datetime import date,timedelta
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import agent,calendar_export,journal,preparation
from test_first_use_wind import companion
from test_calendar_export import booking_fixture


class DateIntent(TestCase):
    def test_missing_invalid_date_stays_reference_and_exact_date_is_preserved(self):
        before=date.today()
        payload=dict(city="梅州市",origin="梅州市",days=2,people=2,budget=3000)
        for raw in (None,"","6–9月","2027-02-30","2027-W01-1"):
            x=agent.build_constraints(dict(payload,start_date=raw))
            self.assertTrue(x["reference_date"])
            self.assertIn(date.fromisoformat(x["start_date"]),(before+timedelta(days=1),date.today()+timedelta(days=1)))
            self.assertIn("具体且有效",agent.date_issue(x))
        target=before+timedelta(days=20)
        for v in (target,target.isoformat()):
            x=agent.build_constraints(dict(payload,start_date=v))
            self.assertFalse(x["reference_date"])
            self.assertEqual(x["start_date"],target.isoformat())
            self.assertEqual(agent.date_issue(x),"")
        x=agent.build_constraints(dict(payload,start_date=target.isoformat(),reference_date=True))
        self.assertTrue(x["reference_date"])
        self.assertEqual(x["start_date"],target.isoformat())
        self.assertIn("具体且有效",agent.date_issue(x))
        self.assertIn("已经过去",agent.date_issue(dict(payload,start_date=(before-timedelta(days=1)).isoformat())))

    def test_publication_refuses_unconfirmed_date_before_network_or_llm(self):
        payload=dict(city="梅州市",origin="梅州市",local_only=True,days=2,people=2,budget=3000)
        for change in ({},{"start_date":"2027-02-30"},{"start_date":str(date.today()-timedelta(days=1))},
                       {"start_date":str(date.today()+timedelta(days=20)),"reference_date":True}):
            a=agent.TravelAgent(publication=True)
            with patch.object(a,"_seed_city") as seed,patch.object(a,"_prefetch") as prefetch,patch.object(a,"_call_llm") as llm:
                with self.assertRaisesRegex(agent.AgentError,"具体且有效|已经过去"):
                    a.run_two_stage("梅州两天，夏秋出游",dict(payload,**change))
                seed.assert_not_called();prefetch.assert_not_called();llm.assert_not_called()
        a=agent.TravelAgent(publication=True)
        def fake_prefetch(c):a.state["prefetch"]={"pois":{"景点":[{"name":"合成测试"}]}}
        with patch.object(a,"_seed_city") as seed,patch.object(a,"_prefetch",side_effect=fake_prefetch) as prefetch:
            c=a._setup("梅州两天",dict(payload,start_date=str(date.today()+timedelta(days=20))))
            self.assertFalse(c["reference_date"]);seed.assert_called_once();prefetch.assert_called_once()

    def test_reference_plan_blocks_formal_handbook_booking_actions_and_calendar(self):
        r=booking_fixture();r["constraints"]["reference_date"]=True
        self.assertEqual(journal.reference_date_label(r),"参考出发日期")
        self.assertEqual(journal.overview(r)["status"],"参考日期 · 尚未确认")
        self.assertTrue(any("实际出发日期尚未确认" in x for x in journal.release_problems(r)))
        q=preparation.build(r)
        self.assertTrue(q["demo"]);self.assertTrue(q["blockers"]);self.assertFalse(q["rights"])
        self.assertFalse(any(x["booking_window"] or x["due"] or x["done"] for x in q["tasks"]))
        self.assertTrue(all(t["when"].startswith("参考：") for t in q["tasks"]))
        self.assertFalse(preparation.mark(r,q["tasks"][0]["id"],True))
        with self.assertRaises(calendar_export.CalendarError):
            calendar_export.build_preparation_reminders(r)

    def test_wind_form_and_studio_start_never_launch_for_unconfirmed_date(self):
        w=companion()
        form=dict(idea="梅州两天，夏秋出行",city="梅州市",origin="梅州市",local_only=True,
                  transport_mode="auto",days=2,people=2,rooms=1,budget=3000)
        with patch.object(w.base,"_PlanJob") as job:
            for change in ({},{"start_date":"6–9月"},{"start_date":str(date.today()+timedelta(days=30)),"reference_date":True}):
                for op in ("validate","plan"):
                    q=w.handle(op,dict(form,**change));self.assertIn("具体且有效",q["error"])
            self.assertEqual(w.handle("validate",dict(form,start_date=str(date.today()+timedelta(days=30)))) ,{"ready":True})
            job.assert_not_called()
        import app
        from streamlit.testing.v1 import AppTest
        script="""import app,streamlit as st
p=dict(city='梅州市',origin='梅州市',local_only=True,days=2,people=2,rooms=1,budget=3000,request='梅州两天')
app._start_plan(p["request"],p)
st.write(st.session_state.get("_form_hint",""))
"""
        with patch.object(app.config,"require_keys",return_value=False),patch.object(app.config,"draft_only",return_value=False),patch.object(app,"_PlanJob") as job:
            a=AppTest.from_string(script,default_timeout=15).run()
            self.assertFalse(a.exception,[x.value for x in a.exception])
            self.assertIn("具体且有效",a.markdown[0].value)
            job.assert_not_called()
