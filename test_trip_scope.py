"""No silent subtraction of long-haul travel or conflicting explicit modes."""
from datetime import date,timedelta
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import agent,calendar_export,journal,preparation,trip_scope
from test_first_use_wind import companion
from test_calendar_export import booking_fixture


class TripScope(TestCase):
    def setUp(self):
        self.base=dict(city="乌鲁木齐市",origin="深圳市",people=2,days=4,rooms=1,budget=8000,
                       start_date=str(date.today()+timedelta(days=20)))

    def test_direct_explicit_modes_and_no_city_scope_downgrade(self):
        b=self.base
        for mode,text in (("flight","深圳坐飞机往返乌鲁木齐"),("high_speed","坐高铁往返"),
                          ("train","坐普通火车来回"),("self_drive","开车往返")):
            c=agent.build_constraints(dict(b,request=text))
            self.assertEqual(c["transport_mode"],mode)
            self.assertFalse(c["local_only"]);self.assertFalse(c["scope_reference"])
            self.assertFalse(c["transport_reference"])
        c=agent.build_constraints(dict(b,request="深圳去乌鲁木齐，只玩市区"))
        self.assertEqual(c["origin"],"深圳市");self.assertFalse(c["local_only"])
        c=agent.build_constraints(dict(b,city="东京",request="从深圳飞东京"))
        self.assertTrue(c["scope_reference"]);self.assertFalse(c["local_only"])
        self.assertIn("仅规划当地",trip_scope.issue(dict(b,city="东京",request="从深圳飞东京")))
        # A previously normalized tentative scope must not become confirmed on replay.
        self.assertIn("仍是参考",trip_scope.issue(c))
        for case in (dict(city="梅州",request="梅州两天"),dict(city="梅州",request="只玩市区")):
            self.assertIn("实际出发地",trip_scope.issue(case))
        c=agent.build_constraints(dict(b,city="东京",local_only=True,request="仅规划当地"))
        self.assertTrue(c["local_only"]);self.assertEqual(c["origin"],"东京");self.assertFalse(c["scope_reference"])
        c=agent.build_constraints(dict(city="梅州",request="已经在目的地，梅州两天"))
        self.assertEqual(c["origin"],"梅州");self.assertTrue(c["local_only"])
        self.assertFalse(c["scope_reference"])

    def test_unknown_or_conflicting_mode_is_marked_reference_and_formal_stops_before_work(self):
        variants=[
            (dict(self.base,origin="",request="乌鲁木齐四天"),"出发地"),
            (dict(self.base,city="东京",request="从深圳飞东京",transport_mode="flight"),"境外目前"),
            (dict(self.base,request="去程高铁返程飞机",transport_mode="flight"),"统一去返方式"),
            (dict(self.base,request="坐飞机往返",transport_mode="high_speed"),"所选往返方式不同"),
            (dict(self.base,request="乌鲁木齐四天",transport_mode="飞船"),"支持的往返交通方式"),
        ]
        for raw,message in variants:
            a=agent.TravelAgent(publication=True)
            with patch.object(a,"_seed_city") as seed,patch.object(a,"_prefetch") as prefetch,patch.object(a,"_call_llm") as llm:
                with self.assertRaisesRegex(agent.AgentError,message):
                    a.run_two_stage(raw["request"],raw)
                seed.assert_not_called();prefetch.assert_not_called();llm.assert_not_called()
            c=agent.build_constraints(raw)
            self.assertTrue(c["scope_reference"] or c["transport_reference"])
        a=agent.TravelAgent(publication=True)
        def fake_prefetch(c):a.state["prefetch"]={"pois":{"景点":[{"name":"合成测试"}]}}
        with patch.object(a,"_seed_city") as seed,patch.object(a,"_prefetch",side_effect=fake_prefetch) as prefetch:
            c=a._setup("深圳坐高铁往返乌鲁木齐",self.base)
            self.assertEqual(c["transport_mode"],"high_speed");seed.assert_called_once();prefetch.assert_called_once()

    def test_reference_scope_and_transport_cannot_be_published_or_booked(self):
        for flag in ("scope_reference","transport_reference"):
            r=booking_fixture();r["constraints"][flag]=True
            self.assertTrue(journal.release_problems(r))
            self.assertEqual(journal.overview(r)["status"],"参考范围 · 尚未确认")
            q=preparation.build(r)
            self.assertTrue(q["demo"]);self.assertFalse(q["rights"])
            self.assertTrue(q["blockers"])
            self.assertFalse(any(x["due"] or x["booking_window"] for x in q["tasks"]))
            self.assertFalse(preparation.mark(r,q["tasks"][0]["id"],True))
            with self.assertRaises(calendar_export.CalendarError):calendar_export.build(r)

    def test_wind_and_studio_reference_scope_preflight_no_model_job(self):
        w=companion()
        p=dict(self.base,idea="深圳飞乌鲁木齐往返2人，4天",transport_mode="flight")
        with patch.object(w.base,"_PlanJob") as job:
            for changes in ({"scope_reference":True},{"transport_reference":True}):
                for op in ("validate","plan"):
                    self.assertIn("仍是参考",w.handle(op,dict(p,**changes))["error"])
            self.assertEqual(w.handle("validate",p),{"ready":True})
            job.assert_not_called()
        import app
        from streamlit.testing.v1 import AppTest
        script="""import app,streamlit as st
from datetime import date,timedelta
p=dict(city='东京',origin='深圳',transport_mode='flight',days=2,people=2,rooms=1,budget=8000,
       start_date=str(date.today()+timedelta(days=20)),request='从深圳飞东京')
app._start_plan(p["request"],p)
st.write(st.session_state.get("_form_hint",""))
"""
        with patch.object(app.config,"require_keys",return_value=False),patch.object(app.config,"draft_only",return_value=False),patch.object(app,"_PlanJob") as job:
            a=AppTest.from_string(script,default_timeout=15).run()
            self.assertFalse(a.exception,[x.value for x in a.exception])
            self.assertIn("境外目前仅支持当地",a.markdown[0].value)
            job.assert_not_called()
