"""Departure preparation: no implicit order confirmations; changes invalidate old tasks."""
from copy import deepcopy
from datetime import date
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from travel_agent import config, journal, now, pdf_export, preparation, store
import test_planner


def item(name, kind, cost=0, **kw):
    return dict(name=name,type=kind,cost=cost,cost_basis="confirmed" if cost else "free",
                start="09:00",end="10:00",open_time="08:00-21:00") | kw


def sample():
    hotel = item("山居酒店","hotel",320,address="真实酒店A店地址",lng=116.11,lat=24.3,
                 price_url="https://hotel.example/rate",price_source="门店报价",start="19:00",end="20:00")
    return dict(status="ok",_local_id="prep-test",constraints=dict(
        city="目的地市",origin="出发城市",start_date="2027-09-05",days=5,people=2,rooms=1,budget=9000,
        hotel_requirements="禁烟、干净",hotel_style="安静休息",dietary="不吃辣",max_walk_km=3.0,min_rest_minutes=60),
        itinerary=dict(long_haul={"mode":"flight"},days=[
        dict(day=1,date="2027-09-05",items=[
          item("去程：出发城市→目的地市（飞机）","transport",1200,long_haul="outbound",cost_basis="estimated",
               schedule_url="https://flight.example/schedule",price_url="https://flight.example/ticket"),
          item("餐厅甲","food",50,menu_url="https://restaurant.example/menu"),deepcopy(hotel),
          item("全程租车及基础保险预算","transport",900,cost_basis="estimated",roadtrip_rental=True,start="",end="")]),
        dict(day=2,date="2027-09-06",items=[
            item("博物馆","attraction",0,needs_booking=True,reserved="09:00-10:00",
                 venue_url="https://museum.example/visit",price_url="https://museum.example/visit"),deepcopy(hotel)]),
        dict(day=3,date="2027-09-07",items=[
            item("古城","attraction",100,price_url="https://city.example/ticket"),
            hotel|dict(name="另外酒店",address="另外地址",lng=116.2)]),
        dict(day=4,date="2027-09-08",items=[item("公园","attraction",0,price_url="https://park.example/open"),deepcopy(hotel)]),
        dict(day=5,date="2027-09-09",items=[
           item("返程：目的地市→出发城市（飞机）","transport",1300,long_haul="inbound",cost_basis="estimated")])]))


class Preparation(unittest.TestCase):
    def test_tasks_are_final_route_linked_and_never_imply_booking(self):
        result=sample()
        q=preparation.build(result,today=date(2027,9,1))
        self.assertFalse(q["blockers"])
        self.assertEqual(q["done"],0)
        self.assertEqual(q["total"],13)
        tasks=q["tasks"]
        trips=[t for t in tasks if t["category"]=="transport"]
        self.assertEqual(len(trips),2)
        self.assertIn("非订单",trips[0]["detail"])
        self.assertIn("建议日已过",trips[0]["due_label"])
        self.assertEqual(trips[0]["due"],"2027-08-29")
        self.assertEqual(len(trips[0]["links"]),2)
        hotels=[t for t in tasks if t["category"]=="hotel"]
        self.assertEqual(len(hotels),3)  # A two-night stay, another property, then A again.
        self.assertEqual(hotels[0]["when"],"2027-09-05 入住 → 2027-09-07 退房")
        self.assertIn("¥640",hotels[0]["detail"])
        self.assertIn("禁烟、干净",hotels[0]["detail"])
        self.assertEqual(len(hotels[0]["links"]),1)
        tickets=[t for t in tasks if t["category"]=="ticket"]
        self.assertEqual({t["title"] for t in tickets},{"博物馆","古城"})
        self.assertFalse(any(t["done"] for t in tickets))  # Model reserved is not proof.
        self.assertEqual(len(tickets[0]["links"]),1)
        self.assertIn("不吃辣",next(t for t in tasks if t["category"]=="dietary")["detail"])
        self.assertIn("3 公里",next(t for t in tasks if t["category"]=="comfort")["detail"])
        self.assertEqual(next(t for t in tasks if t["category"]=="last_check")["due"],"2027-09-05")

    def test_user_marks_invalidate_on_changed_visit_or_stay_but_not_other_task(self):
        r=sample()
        task=next(t for t in preparation.build(r)["tasks"] if t["title"]=="博物馆")
        hotel=next(t for t in preparation.build(r)["tasks"] if t["category"]=="hotel")
        self.assertTrue(preparation.mark(r,task["id"],True))
        self.assertTrue(preparation.mark(r,hotel["id"],True))
        self.assertEqual(preparation.build(r)["done"],2)
        r["itinerary"]["days"][1]["items"][0]["start"]="10:30"
        q=preparation.build(r)
        self.assertEqual(q["done"],1)
        self.assertFalse(preparation.mark(r,task["id"],True))
        r["itinerary"]["days"][1]["items"][1]["name"]="不同门店"
        self.assertEqual(preparation.build(r)["done"],0)
        self.assertFalse(preparation.mark(r,hotel["id"],True))

    def test_incomplete_sample_and_untrusted_links(self):
        r=sample()
        r["itinerary"]["days"][0]["items"].pop(0)
        r["itinerary"]["days"][2]["items"].pop()
        r["itinerary"]["days"][1]["items"][0]["price_url"]="javascript:alert(1)"
        r["itinerary"]["days"][1]["items"][0]["venue_url"]="https://user:pass@example.test/"
        q=preparation.build(r)
        self.assertIn("去程交通未列明", " ".join(q["blockers"]))
        self.assertIn("第 3 晚没有具体住宿",q["blockers"])
        self.assertFalse(next(t for t in q["tasks"] if t["title"]=="博物馆")["links"])
        r["draft"]=True
        q=preparation.build(r)
        self.assertFalse(preparation.mark(r,q["tasks"][0]["id"],True))
        self.assertEqual(preparation.build(r)["done"],0)

    def test_booking_policy_change_requires_new_mark_and_legacy_rooms_not_guessed(self):
        r=sample()
        t=next(t for t in preparation.build(r)["tasks"] if t["title"]=="博物馆")
        preparation.mark(r,t["id"],True)
        r["itinerary"]["days"][1]["items"][0]["booking_required"]=True
        self.assertEqual(preparation.build(r)["done"],0)
        r["constraints"].pop("rooms")
        self.assertIn("原行程未留存房间数",next(t for t in preparation.build(r)["tasks"] if t["category"]=="hotel")["detail"])

    def test_own_selfdrive_does_not_offer_inapplicable_ticket_order(self):
        r=sample()
        r["itinerary"]["long_haul"]["mode"]="self_drive"
        q=preparation.build(r)
        self.assertTrue(all(t["action"]=="已核对路线" for t in q["tasks"] if t["category"]=="transport"))

    def test_source_backed_booking_instructions_and_domestic_rail(self):
        from travel_agent import pricing,place_sources
        r=sample()
        r["constraints"].update(city="梅州市",origin="深圳市")
        r["itinerary"]["long_haul"]["mode"]="train"
        q=preparation.build(r)
        t=next(t for t in q["tasks"] if t["category"]=="transport")
        self.assertEqual(t["due"],"2027-08-22")
        self.assertIn("候补",t["detail"])
        self.assertEqual(t["links"][0]["url"],"https://kyfw.12306.cn/index/")
        museum=dict(name="中国客家博物馆",type="attraction",lng=116.13,lat=24.31,start="10:00",end="11:00",
                    query_city="梅州市")
        c=dict(city="梅州市",people=1,rooms=1,start_date="2027-01-06")
        itin=dict(days=[dict(day=1,date="2027-01-06",items=[museum])])
        pricing.apply(itin,c,[("景点",museum)])
        self.assertTrue(museum["booking_required"])
        self.assertTrue(museum["needs_booking"])
        self.assertEqual(museum["booking_url"],"https://www.kjbwg.cn/zwgk/fw/yyfw/index.htm")
        self.assertIn("微信公众号预约",museum["booking_note"])
        self.assertNotIn("上季公开参考价",museum["price_note"])
        q=preparation.build(dict(status="ok",constraints=c,itinerary=itin))
        t=next(t for t in q["tasks"] if t["category"]=="ticket")
        self.assertEqual(t["action"],"已确认实际预约 / 购票")
        self.assertFalse(t["done"])
        self.assertTrue(any(x["url"]==museum["booking_url"] for x in t["links"]))
        self.assertTrue(any(x["url"]==museum["opening_url"] for x in next(t for t in q["tasks"] if t["category"]=="opening")["links"]))
        self.assertIsNone(place_sources.price(dict(museum,query_city="北京市"),"北京市","2027-01-06"))

    def test_text_worklist_uses_same_tasks_and_omits_only_duplicate_boilerplate(self):
        from travel_agent import agent
        r=sample()
        r["constraints"]["local_only"]=True
        r["itinerary"]["tips"]=[
            "本次根据地图候选自动排程。详情请查看每日安排。",
            "博物馆：出发前核对景区开放、区间交通和跨城返程安排；实际车程变化时预留接驳余量。",
            "预约：博物馆，按照行程日期在官方购票或预约渠道实名办理，入场携带身份证。",
            "出行：保存离线旅行手册、酒店地址与电子票；跨城接驳日提前按时间轴出发。",
            "特色：古城夜间仍请以现场管理为准。"]
        q=preparation.build(r);t=q["tasks"][0]
        preparation.mark(r,t["id"],True)
        doc=agent.render_markdown(r)
        self.assertIn("## 行前准备",doc)
        self.assertIn("已自行确认 1 / 13 项",doc)
        self.assertIn("https://flight.example/schedule",doc)
        self.assertIn("本次根据地图候选自动排程",doc)
        self.assertIn("特色：古城夜间仍请以现场管理为准",doc)
        self.assertNotIn("跨城返程安排",doc)
        self.assertNotIn("预约：博物馆，按照行程日期",doc)

    def test_storage_and_export_are_private_and_explicit(self):
        r=sample()
        t=preparation.build(r)["tasks"][0]
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{"TRAVEL_AGENT_DATA":tmp}):
            self.assertTrue(store.save_trip(r,"测试")[0])
            preparation.mark(r,t["id"],True)
            self.assertTrue(store.update_preparation(r["_local_id"],r["itinerary"][preparation.CHECKED_KEY])[0])
            stored=store.get_trip(r["_local_id"])
            self.assertEqual(preparation.build(stored)["done"],1)
            self.assertNotIn(preparation.CHECKED_KEY,store.share_payload(stored)["trip"]["itinerary"])
        text=preparation.export_text(r)
        self.assertIn("已自行确认",text)
        self.assertIn("非订单",text)
        self.assertIn("https://flight.example/schedule",text)
        html=now.carry_on_html(r,include_photos=False)
        self.assertIn('id="preparation"',html)
        self.assertIn("2027-09-05 入住",html)
        self.assertIn("建议办理日",html)
        self.assertIn("href=\"https://flight.example/schedule\"",html)
        pdf=pdf_export._ItineraryPDF("旅行清单")
        pdf.add_page()
        with patch("travel_agent.pdf_export._text",wraps=pdf_export._text) as emit:
            pdf_export._guide(pdf,r,journal.overview(r))
        written=[str(call.args[1]) for call in emit.call_args_list]
        self.assertTrue(any("已自行确认 1 / 13" in s for s in written),written)
        self.assertTrue(any("山居酒店（2027-09-05 入住" in s for s in written))
        self.assertEqual(sum("向所选酒店逐一确认住宿条件：禁烟、干净" in s for s in written),1)
        self.assertTrue(bytes(pdf.output()).startswith(b"%PDF"))

    def test_live_companion_rebuild_from_current_plan(self):
        # Load the local companion with config patched so its import does not affect other tests.
        wind_dir=Path(__file__).parent/"wind"
        sys.path.insert(0,str(wind_dir))
        try:
            with patch.multiple(config,HTTP_TIMEOUT=config.HTTP_TIMEOUT,HTTP_RETRIES=config.HTTP_RETRIES,
                                LLM_RETRIES=config.LLM_RETRIES,MAX_ITERATIONS=config.MAX_ITERATIONS):
                import wind
        finally:
            sys.path.remove(str(wind_dir))
        r=sample()
        p=wind.present(r)
        payload=dict(context=p["prep_context"],city=p["city"],origin=p["origin"],start=p["start"],people=p["people"],
                     budget=p["budget"],long_haul_mode=p["long_haul_mode"],status=p["status"],issues=[],days=p["days"])
        q=wind.prepare_current_plan(payload)
        self.assertEqual(q["total"],p["preparation"]["total"])
        self.assertEqual([t["id"] for t in q["tasks"]],[t["id"] for t in p["preparation"]["tasks"]])
        t=next(x for x in q["tasks"] if x["title"]=="博物馆")
        payload["checked"]={t["id"]:True}
        self.assertEqual(wind.handle("prepare",payload)["done"],1)
        payload["days"][1]["items"][0]["end"]="11:00"
        payload["localEdited"]=True
        q=wind.handle("prepare",payload)
        self.assertEqual(q["done"],0)
        self.assertIn("行程尚未通过完整性校验",q["blockers"])


class PreparationInterface(unittest.TestCase):
    setUp=test_planner.Interface.setUp
    click=test_planner.Interface.click

    def test_result_tab_mark_and_revoke_survives_history(self):
        r=sample()
        self.a.session_state["result"]=r
        self.a.run()
        self.assertFalse(self.a.exception, [x.value for x in self.a.exception])
        self.assertIn("行前准备",[t.label for t in self.a.tabs])
        task=next(t for t in preparation.build(r)["tasks"] if t["category"]=="hotel")
        key="prep_"+r["_local_id"]+"_"+task["id"]
        self.click(key)
        self.assertEqual(preparation.build(self.a.session_state["result"])["done"],1)
        self.assertIn("已自行确认 1 / 13 项",self.a.session_state["result"]["markdown"])
        self.assertEqual(preparation.build(store.history_get(r["_local_id"]))["done"],1)
        self.click(key)
        self.assertEqual(preparation.build(self.a.session_state["result"])["done"],0)


if __name__=="__main__":
    unittest.main()
