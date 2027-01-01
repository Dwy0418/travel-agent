from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from datetime import date
from travel_agent import airport_gateway as g,journal,preparation,tools,long_haul
from travel_agent import pdf_export


def evidence():
    fact=g.TERMINALS["乌鲁木齐"]
    return dict(arrival={"name":fact["arrival_name"],"lng":87.480323,"lat":43.918238,"type":"交通设施服务;机场相关;机场出发/到达","provider":"amap"},
                departure={"name":fact["departure_name"],"lng":87.480219,"lat":43.918036,"type":"交通设施服务;机场相关;机场出发/到达","provider":"amap"},
                terminal_url=fact["terminal_url"],move_url=fact["move_url"],checkin_url=fact["checkin_url"],queried_at="2027-01-01",reference_terminal=True)


def fixture():
    c=dict(city="乌鲁木齐市",origin="深圳市",days=3,people=2,rental_daily_cap=275,local_self_drive=True,transport_mode="flight",start_date="2027-09-05",budget=16000)
    hotel=dict(type="hotel",name="实际酒店",lng=87.526912,lat=43.937515,start="19:20",end="19:50",cost=400,cost_basis="estimated")
    flight1=dict(type="transport",name="去程：深圳→乌鲁木齐（飞机 · 航班参考）",long_haul="outbound",transport="transit",start="09:40",end="15:25",cost=2600,cost_basis="estimated")
    flight2=dict(type="transport",name="返程：乌鲁木齐→深圳（飞机 · 航班参考）",long_haul="inbound",transport="transit",start="16:35",end="21:55",cost=2600,cost_basis="estimated")
    airport=dict(type="transport",name="乌鲁木齐天山国际机场",lng=87.481092,lat=43.917012,start="12:00",end="12:30",cost=0,cost_basis="free",roadtrip_anchor=True)
    lunch=dict(type="rest",name="轻食与休息",start="12:40",end="13:20",cost=80,cost_basis="estimated",budget_item="food")
    rent=dict(type="transport",name="全程租车及基础保险预算",cost=825,cost_basis="estimated",roadtrip_rental=True)
    plan=dict(long_haul={"mode":"flight","future_reference":True},days=[dict(day=1,date="2027-09-05",items=[flight1,deepcopy(hotel),rent]),
        dict(day=2,date="2027-09-06",items=[dict(type="attraction",name="风景区甲",start="10:00",end="11:00",cost=0,cost_basis="free"),deepcopy(hotel)]),
        dict(day=3,date="2027-09-07",items=[airport,lunch,flight2])])
    return plan,c

def measure(a,b):
    return dict(success=True,map_provider="amap",distance_m=5500,duration_sec=575,mode="driving")


class AirportGateway(TestCase):
    def test_exact_active_terminal_rejects_old_building_gate_and_shop(self):
        e=evidence();fact=g.TERMINALS["乌鲁木齐"]
        pois=[dict(name="乌鲁木齐天山国际机场T1航站楼(暂停营业)",lng=1,lat=2,type="机场"),
              dict(name="T4咖啡店",lng=1,lat=2,type="餐饮")]
        c=fixture()[1]
        with self.assertRaises(g.GatewayConflict):g.resolve_terminal(c,lambda *_:dict(success=True,map_provider="amap",pois=pois))
        actual=g.resolve_terminal(c,lambda *_:dict(success=True,map_provider="amap",pois=pois+[e["arrival"],e["departure"]]))
        self.assertEqual(actual["arrival"]["name"],fact["arrival_name"])
        self.assertEqual(actual["departure"]["lng"],e["departure"]["lng"])

    def test_gateway_windows_cost_and_distinct_modes_no_original_mutation(self):
        plan,c=fixture();before=deepcopy(plan)
        self.assertTrue(g.audit(plan,c))
        out=g.install(plan,c,measure,evidence())
        self.assertEqual(plan,before)
        self.assertFalse(g.audit(out,c))
        self.assertEqual(out["days"][1],plan["days"][1])
        rows={x["gateway_action"]:x for d in out["days"] for x in d["items"] if x.get("gateway_action")}
        self.assertEqual((rows["pickup"]["start"],rows["pickup"]["end"]),("16:00","17:00"))
        self.assertEqual((rows["drive_to_stay"]["start"],rows["drive_to_stay"]["end"]),("17:00","17:25"))
        self.assertEqual((rows["return"]["start"],rows["return"]["end"]),("12:00","13:00"))
        self.assertEqual((rows["checkin"]["start"],rows["checkin"]["end"]),("13:40","16:05"))
        self.assertEqual(tools.summarize_cost(out)["total"],tools.summarize_cost(plan)["total"]+11.0)
        self.assertEqual(journal.item_mode(out["days"][0]["items"][0]),"飞机")
        self.assertEqual(journal.item_mode(out["days"][-1]["items"][-1]),"飞机")
        self.assertEqual(g.install(out,c,lambda *_:self.fail("idempotent install should not measure again"),evidence()),out)
        r=dict(status="ok",constraints=c,itinerary=out,budget=tools.summarize_cost(out))
        self.assertFalse(journal.release_problems(r))
        rental=next(x for x in preparation.build(r)["tasks"] if x["category"]=="rental")
        self.assertIn("16:00–17:00",rental["when"])
        self.assertIn("参考窗口",rental["when"])
        self.assertTrue(any("航司官方" in x["label"] for x in rental["links"]))

    def test_measured_or_time_failures_never_pass(self):
        plan,c=fixture();before=deepcopy(plan)
        with self.assertRaises(g.GatewayConflict):g.install(plan,c,lambda *_:dict(success=True,map_provider="geoapify",distance_m=5000,duration_sec=600),evidence())
        too_early=deepcopy(plan);too_early["days"][0]["items"][1]["start"]="16:10"
        with self.assertRaises(g.GatewayConflict):g.install(too_early,c,measure,evidence())
        out=g.install(plan,c,measure,evidence())
        for change in ("provider","missing_action","late_checkin","fake_booked","cost"):
            altered=deepcopy(out)
            rows={x["gateway_action"]:x for d in altered["days"] for x in d["items"] if x.get("gateway_action")}
            if change=="provider":rows["drive_to_stay"]["gateway_route"]["provider"]="estimated"
            elif change=="missing_action":rows["pickup"].pop("gateway_action")
            elif change=="late_checkin":rows["checkin"]["start"]="15:00"
            elif change=="fake_booked":rows["return"]["reserved"]="12:00-13:00"
            else:rows["drive_to_airport"]["cost"]=0
            self.assertTrue(g.audit(altered,c),change)
        self.assertEqual(plan,before)

    def test_book_editions_use_actual_route_and_reference_date(self):
        p,c=fixture();r=dict(status="ok",itinerary=p,constraints=c)
        second=deepcopy(r);second["itinerary"]["days"][1]["items"][0]["name"]="风景区乙"
        self.assertNotEqual(journal.route_title(r),journal.route_title(second))
        self.assertNotEqual(journal.edition_id(r),journal.edition_id(second))
        self.assertEqual(journal.edition_id(r),journal.edition_id(deepcopy(r)))
        self.assertEqual(journal.reference_date_label(r),"参考出发日期")
        self.assertEqual(journal.item_mode(long_haul._item("outbound","甲","乙",600,100,100,"flight","",(1,2))),"飞机")
        self.assertEqual(journal.item_mode(long_haul._item("outbound","甲","乙",600,100,100,"high_speed","",(1,2))),"高铁")

    def test_only_same_day_exact_domestic_success_is_cached_and_one_retry(self):
        import os,tempfile
        from travel_agent import config,tools,store
        a=(87.480323,43.918238);b=(87.526912,43.937515)
        verified=dict(success=True,map_provider="amap",distance_m=5563,duration_sec=576,mode="driving",map_attempts=[{"provider":"amap","ok":True}])
        fallback=dict(success=True,map_provider="geoapify",distance_m=9800,duration_sec=540)
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"TRAVEL_AGENT_DATA":tmp}):
            self.assertFalse(g.remember_measured_route(a,b,fallback))
            self.assertFalse(g.remember_measured_route(a,b,dict(verified,map_attempts=[])))
            self.assertTrue(g.remember_measured_route(a,b,verified))
            got=g.measure_domestic(a,b,lambda *_:self.fail("same-day exact source should be reused"))
            self.assertTrue(got["cached_reference"])
            self.assertEqual(got["distance_m"],5563)
            saved=store._read("airport_gateway_routes.json")
            for x in saved["routes"].values():x["gateway_reference_date"]="2020-01-01"
            store._write("airport_gateway_routes.json",saved)
            with patch.object(config,"map_candidates",return_value=["amap","geoapify"]),patch.object(tools,"_route_by_provider",return_value=dict(verified,map_provider=None,map_attempts=[])) as retry:
                got=g.measure_domestic(a,b,lambda *_:fallback)
                retry.assert_called_once();self.assertEqual(got["map_provider"],"amap")
            with patch.object(config,"map_candidates",return_value=["geoapify"]),patch.object(tools,"_route_by_provider") as retry:
                self.assertEqual(g.measure_domestic(a,(87.55,43.95),lambda *_:fallback),fallback)
                retry.assert_not_called()

    def test_today_shows_planned_gateway_and_flight_not_15_minute_guess(self):
        from travel_agent import now
        p,c=fixture();p=g.install(p,c,measure,evidence())
        got=now.status(p,c,today=date(2027,9,7),now=11*60,day_no=3)
        self.assertEqual(got["leave"],11*60+35)
        self.assertEqual(got["leave_basis"],"gateway")
        got=now.status(p,c,today=date(2027,9,7),now=16*60+10,day_no=3)
        self.assertEqual(got["phase"],"day")
        self.assertEqual(got["next"]["long_haul"],"inbound")
        self.assertIsNone(got["leave"])
        self.assertNotIn("long_haul",now.stops_of(p["days"][-1])[-1][1])

    def test_gateway_official_source_links_survive_pdf_timeline(self):
        plan,c=fixture();out=g.install(plan,c,measure,evidence())
        rows={i["gateway_action"]:i for d in out["days"] for i in d["items"] if i.get("gateway_action")}
        seen=set()
        self.assertEqual(pdf_export._item_links(rows["arrival_luggage"],seen),[("航站区指南",evidence()["terminal_url"])])
        self.assertEqual(pdf_export._item_links(rows["pickup"],seen),[])
        self.assertEqual(pdf_export._item_links(rows["checkin"],seen),[("乘机须知",evidence()["checkin_url"])])
