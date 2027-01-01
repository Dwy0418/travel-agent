from copy import deepcopy
from unittest import TestCase

from travel_agent import active_schedule,execution,journal,revisions,tools,validator
from test_active_schedule import day,c,venue


def released():
    result=dict(status="ok",release_checked=True,issues=[],constraints=c(),itinerary={"days":[day(1),day(2,False)]})
    assert not active_schedule.repair(result["itinerary"],result["constraints"])["issues"]
    result["budget"]=tools.summarize_cost(result["itinerary"])
    assert not journal.release_problems(result),journal.release_problems(result)
    return result


def cross_city():
    hotel=venue("前夜住宿","hotel","19:00","19:30",cost=220)
    attr=venue("必须湖","attraction","10:30","12:10",open_time="09:00-18:30")
    attr.update(route_minutes=120,route={"from":hotel["name"],"mode":"driving","minutes":120,"distance_m":94000,
                "provider":"amap","from_previous_night":True,"cross_city_access":True,"depart_at":"08:30"})
    lunch=venue("真实餐厅","food","13:30","14:15",attr["name"],minutes=15)
    rest=dict(type="rest",name="独立休息",start="12:20",end="13:05",cost=0,cost_basis="free")
    back=dict(type="transport",name="固定返程",long_haul="inbound",start="19:00",end="21:00",cost=200,cost_basis="estimated",
              activity_buffer_before=120)
    plan=dict(status="ok",release_checked=True,issues=[],constraints=c(2,must_do="必须湖",local_self_drive=True,return_time="19:00"),
              itinerary={"days":[{"day":1,"date":"2027-01-06","items":[hotel]},
                                 {"day":2,"date":"2027-01-07","items":[attr,rest,lunch,back]}]})
    plan["budget"]=tools.summarize_cost(plan["itinerary"])
    assert not journal.release_problems(plan),journal.release_problems(plan)
    return plan


class Execution(TestCase):
    def test_preserves_completed_locked_required_and_other_day(self):
        r=released();before=deepcopy(r);it=r["itinerary"]["days"][0]["items"]
        # Optional stop is made long enough to absorb delay only when explicitly allowed.
        p=execution.preview(r,1,1,validator.fmt_hm(validator.parse_hm(it[1]["start"])+5),allow_shorten=True)
        self.assertEqual(r,before)
        new=execution.apply(r,p)
        self.assertEqual(new["itinerary"]["days"][1],before["itinerary"]["days"][1])
        self.assertEqual(new["itinerary"]["days"][0]["items"][0],it[0])
        self.assertEqual(new["itinerary"]["days"][0]["items"][-1],it[-1])
        self.assertEqual([x["name"] for x in new["itinerary"]["days"][0]["items"]],[x["name"] for x in it])
        self.assertFalse(journal.release_problems(new))
        self.assertEqual(tools.summarize_cost(new["itinerary"]),tools.summarize_cost(r["itinerary"]))

    def test_impossible_delay_does_not_commit_or_shorten_required(self):
        r=released();old=deepcopy(r)
        for allow in (False,True):
            with self.assertRaises(revisions.Conflict):
                execution.preview(r,1,1,"22:00",allow_shorten=allow)
            self.assertEqual(r,old)

    def test_cross_city_real_departure_retimes_measured_route_keeps_return(self):
        r=cross_city();old=deepcopy(r)
        p=execution.preview(r,2,0,"09:00",from_previous=True)
        new=execution.apply(r,p)
        rows=new["itinerary"]["days"][1]["items"]
        self.assertEqual(rows[0]["route"]["depart_at"],"09:00")
        self.assertEqual(rows[0]["start"],"11:00")
        self.assertEqual(rows[0]["route"]["minutes"],120)
        self.assertEqual(rows[0]["route"]["distance_m"],94000)
        self.assertEqual(rows[-1],old["itinerary"]["days"][1]["items"][-1])
        self.assertEqual(new["itinerary"]["days"][0],old["itinerary"]["days"][0])
        self.assertEqual(r,old)
        self.assertFalse(journal.release_problems(new))
        with self.assertRaises(revisions.Conflict):
            execution.preview(r,2,0,"16:30",from_previous=True)

    def test_explicit_early_advances_only_feasible_suffix_without_shortening(self):
        r=released();before=deepcopy(r);rows=r["itinerary"]["days"][0]["items"]
        p=execution.preview(r,1,3,"14:00",from_previous=True,prefer_early=True)
        self.assertTrue(p["changes"])
        n=execution.apply(r,p);new=n["itinerary"]["days"][0]["items"]
        self.assertEqual(r,before);self.assertEqual(new[:3],rows[:3]);self.assertEqual(new[-1],rows[-1])
        self.assertEqual(new[3]["start"],"14:15");self.assertEqual(new[3]["end"],"15:15")
        self.assertEqual(new[4]["start"],"16:00");self.assertEqual(n["budget"],r["budget"])
        self.assertEqual(n["itinerary"]["days"][1],r["itinerary"]["days"][1])
        self.assertFalse(journal.release_problems(n))
        for old,changed in zip(rows,new):
            self.assertLessEqual(validator.parse_hm(changed["start"]),validator.parse_hm(old["start"]))
            self.assertEqual(active_schedule._duration(old),active_schedule._duration(changed))
        self.assertFalse(execution.preview(r,1,3,"14:00",from_previous=False)["changes"])
        for kwargs in ({"ready_at":"14:31"},{"ready_at":"14:00","allow_shorten":True},{"ready_at":"13:59","from_previous":True}):
            with self.assertRaises(revisions.Conflict):execution.preview(r,1,3,prefer_early=True,**kwargs)

    def test_early_cross_city_keeps_measured_departure_and_locked_return(self):
        r=cross_city();row=r["itinerary"]["days"][1]["items"]
        p=execution.preview(r,2,0,"08:00",from_previous=True,prefer_early=True)
        n=execution.apply(r,p);new=n["itinerary"]["days"][1]["items"]
        self.assertEqual(new[0],row[0]);self.assertEqual(new[-1],row[-1])
        self.assertEqual(n["itinerary"]["days"][0],r["itinerary"]["days"][0]);self.assertFalse(journal.release_problems(n))
        r=released();r["itinerary"]["days"][0]["items"][3]["open_time"]=""
        p=execution.preview(r,1,3,"14:00",from_previous=True,prefer_early=True)
        self.assertFalse(p["changes"])

    def test_stale_or_unknown_route_refuses(self):
        r=cross_city();p=execution.preview(r,2,0,"09:00",from_previous=True)
        r["itinerary"]["days"][0]["items"][0]["note"]="changed"
        with self.assertRaises(revisions.Conflict):execution.apply(r,p)
        r=cross_city();r["itinerary"]["days"][1]["items"][0]["route"].pop("provider")
        with self.assertRaisesRegex(revisions.Conflict,"真实地图"):execution.preview(r,2,0,"09:00",from_previous=True)

    def test_prefix_confirmation_is_not_inferred_and_unknown_opening_not_shifted(self):
        r=released()
        # Earliest ready cannot be earlier than the deliberately preserved previous stop.
        with self.assertRaisesRegex(revisions.Conflict,"早于前面"):
            execution.preview(r,1,1,"06:00")
        r=cross_city();r["itinerary"]["days"][1]["items"][0]["open_time"]=""
        with self.assertRaises(revisions.Conflict):execution.preview(r,2,0,"11:30")


    def test_streamlit_preview_cancel_adopt_and_undo(self):
        from datetime import time
        from streamlit.testing.v1 import AppTest
        script="""
import streamlit as st
import app
from test_execution import released
if "result" not in st.session_state:
    st.session_state["result"]=released()
app.render_today(st.session_state["result"])
"""
        at=AppTest.from_string(script,default_timeout=20).run()
        self.assertFalse(at.exception)
        initial=deepcopy(at.session_state["result"]["itinerary"])
        at.selectbox(key="execution_first_1").set_value(1).run()
        self.assertTrue(at.button(key="execution_preview_1").disabled)
        at.checkbox(key="execution_prefix_1_1").set_value(True).run()
        at.time_input(key="execution_ready_1").set_value(time(22,0)).run()
        at.button(key="execution_preview_1").click().run()
        self.assertTrue(at.warning)
        self.assertEqual(at.session_state["result"]["itinerary"],initial)
        start=validator.parse_hm(initial["days"][0]["items"][1]["start"])+5
        at.time_input(key="execution_ready_1").set_value(time(start//60,start%60)).run()
        at.checkbox(key="execution_trim_1").set_value(True).run()
        at.button(key="execution_preview_1").click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.session_state["_execution_preview"]["changes"])
        self.assertEqual(at.session_state["result"]["itinerary"],initial)
        at.button(key="execution_cancel_1").click().run()
        self.assertEqual(at.session_state["result"]["itinerary"],initial)
        at.button(key="execution_preview_1").click().run()
        at.button(key="execution_apply_1").click().run()
        self.assertFalse(at.exception)
        self.assertNotEqual(at.session_state["result"]["itinerary"],initial)
        self.assertEqual(len(at.session_state["_undo"]),1)
        at.button(key="execution_undo_1").click().run()
        self.assertEqual(at.session_state["result"]["itinerary"],initial)
