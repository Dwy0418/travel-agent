from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import reroute,journal,revisions
from test_execution import released


def base():
    r=released();r["constraints"].update(people=2,rooms=1)
    for i,it in enumerate(x for d in r["itinerary"]["days"] for x in d["items"] if x["type"] in ("attraction","food","hotel")):
        it.update(photo_checked=True,journal_photo=f"https://example.test/previous-{i}.jpg",photos=[f"https://example.test/previous-{i}.jpg"])
    return r
POI=dict(name="替代馆",lng=116.11,lat=24.31,address="真实门牌1号",type="博物馆",open_time="09:00-21:00",query_city="梅州市",photos=["https://example.test/valid.jpg"])


def photo(*args,**kwargs):return {},[]
def quote(plan,*args,**kwargs):
    it=plan["days"][0]["items"][0]
    it.update(cost=0,cost_basis="free",price_pending=False,price_note="单元测试明确免费依据")


def call(r,poi=None,*,estimated=False,missing_price=False,missing_photo=False):
    p=poi or POI
    def search(city,keyword,n,**kw):return {"success":True,"map_provider":"amap","pois":[p]}
    def route(a,b,c,d,mode):return {"success":True,"map_provider":"amap","mode":"driving","duration_sec":600,"distance_m":900,"cost_yuan":10,"estimated":estimated}
    def checked_test_photos(days,*args,**kwargs):
        if not missing_photo:
            for day in days:
                for row in day["items"]:
                    if row["name"]==p["name"]:row.update(journal_photo=p["photos"][0],photo_checked=True)
        return {},["替代馆"] if missing_photo else []
    with patch("travel_agent.pricing.apply",side_effect=(lambda *args,**kw:None) if missing_price else quote), patch("travel_agent.pdf_export.fetch_place_photos",side_effect=checked_test_photos):
        return reroute.candidates(r,2,3,text="换成替代馆",search=search,route=route,fetch_weather=lambda *args:{"success":False})


class VerifiedSwap(TestCase):
    def test_live_scope_uses_exact_two_legs_budget_and_protects_other_stops(self):
        r=base();r["itinerary"]["summary"]="第2天公园2";r["itinerary"]["tips"]=["公园2必须现场租车","其他提示"];original=deepcopy(r);p=call(r)
        self.assertEqual(len(p["candidates"]),1,p)
        self.assertEqual(r,original)
        self.assertEqual(p["candidates"][0]["cost_delta"],20)
        with self.assertRaises(revisions.Conflict):reroute.apply(r,p,0)
        new=reroute.apply(r,p,0,confirm_progress=True)
        self.assertFalse(journal.release_problems(new))
        self.assertEqual(new["itinerary"]["days"][0],original["itinerary"]["days"][0])
        old=r["itinerary"]["days"][1]["items"];items=new["itinerary"]["days"][1]["items"]
        self.assertEqual(items[:3],old[:3])
        self.assertEqual(items[3]["name"],"替代馆")
        self.assertEqual(items[3]["journal_photo"],POI["photos"][0])
        self.assertTrue(items[3]["photo_checked"])
        legacy=deepcopy(p);legacy["candidates"][0]["replacement"].pop("journal_photo")
        with self.assertRaisesRegex(revisions.Conflict,"重新预览"):reroute.apply(r,legacy,0,confirm_progress=True)
        self.assertEqual(items[4]["route"]["from"],"替代馆")
        self.assertEqual(items[4]["start"],old[4]["start"])
        self.assertEqual(items[-1]["cost"],20)
        self.assertEqual(new["budget"]["total"],r["budget"]["total"]+20)
        self.assertNotIn("公园2",new["itinerary"]["summary"])
        self.assertEqual(new["itinerary"]["tips"],["其他提示"])
        p["budget_locked"]=True
        with self.assertRaises(revisions.Conflict):reroute.apply(r,p,0,confirm_progress=True)

    def test_fail_closed_for_unverified_routes_price_photo_and_wrong_city(self):
        r=base()
        for kw in ({"estimated":True},{"missing_price":True},{"missing_photo":True},{"poi":dict(POI,query_city="深圳市")}):
            with self.subTest(kw=kw):
                p=call(r,**kw);self.assertFalse(p["candidates"],p)
                self.assertTrue(p["rejected"])
        p=call(r,poi=dict(POI,open_time="08:00-09:00"));self.assertFalse(p["candidates"])

    def test_required_reserved_paid_and_stale_refuse(self):
        r=base()
        for key,value in (("name","必去馆2"),("reserved","14:30-15:30"),("cost",20)):
            bad=deepcopy(r);bad["itinerary"]["days"][1]["items"][3][key]=value
            with self.assertRaises(revisions.Conflict):call(bad)
        p=call(r);r["itinerary"]["days"][0]["items"][0]["note"]="changed"
        with self.assertRaises(revisions.Conflict):reroute.apply(r,p,0,confirm_progress=True)

    def test_streamlit_confirm_progress_then_adopt_and_undo(self):
        from streamlit.testing.v1 import AppTest
        at=AppTest.from_string("""
import streamlit as st
import app
from travel_agent import changes_ui
from test_verified_swap import base,call
if "result" not in st.session_state:
    st.session_state["result"]=base()
    st.session_state["_swap_preview"]=call(st.session_state["result"])
changes_ui.render_swap(st.session_state["result"],st.session_state.get("_swap_preview"),app._commit_revision)
if st.session_state.get("_undo") and st.button("撤销",key="undo_fixture"):
    app._undo_one()
    st.rerun()
""",default_timeout=20).run()
        self.assertFalse(at.exception)
        self.assertTrue(at.button(key="swap_use_0").disabled)
        ck=next(x.key for x in at.checkbox if x.key.startswith("swap_progress_"))
        old=deepcopy(at.session_state["result"]["itinerary"])
        at.checkbox(key=ck).set_value(True).run()
        self.assertFalse(at.button(key="swap_use_0").disabled)
        at.button(key="swap_use_0").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["result"]["itinerary"]["days"][1]["items"][3]["name"],"替代馆")
        self.assertEqual(at.session_state["result"]["budget"]["total"],340)
        at.button(key="undo_fixture").click().run()
        self.assertEqual(at.session_state["result"]["itinerary"],old)
