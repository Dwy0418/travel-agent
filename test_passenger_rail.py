"""Synthetic map-boundary tests. No live map or model call."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import passenger_gateway as p, airport_gateway as g, tools, navigation, walk_evidence, validator
import test_passenger_gateway as passenger_fixture
from test_airport_gateway import evidence

class PassengerRail(TestCase):
    def fixture(self):
        plan,c=passenger_fixture.PassengerGateway().fixture()
        c.update(request="不打车，坐地铁和步行",people=2,_local_transport_evidence=True,_walk_evidence_v2=True)
        return plan,c

    def measure(self,a,b):
        incoming=a==g._point(evidence()["arrival"])
        legs=[
            {"line":"地铁机场捷运","type":"地铁线路","from":"国际机场北站","to":"国际机场站"},
            {"line":"地铁1号线","type":"地铁线路","from":"国际机场站","to":"植物园站"},
        ]
        if not incoming:legs=[dict(x,**{"from":x["to"],"to":x["from"]}) for x in legs[::-1]]
        return dict(success=True,mode="transit",map_provider="amap",estimated=False,distance_m=6500,duration_sec=1800,
                    cost_yuan=5,transit_measured_fare_yuan=5,walking_distance_m=550,transit_booking_risk=False,transit_rail_legs=legs)

    def test_two_rail_legs_no_taxi_exact_cost_and_walking(self):
        plan,c=self.fixture();before=deepcopy(plan)
        out=p.install(plan,c,self.measure,evidence())
        self.assertEqual(plan,before);self.assertEqual(p.audit(out,c),[])
        rows={x["gateway_action"]:x for d in out["days"] for x in d["items"] if x.get("gateway_action")}
        self.assertEqual(rows["drive_to_stay"]["transport"],"transit")
        self.assertEqual(rows["drive_to_stay"]["end"],"16:55")
        self.assertEqual(rows["drive_to_airport"]["end"],"14:35")
        self.assertEqual(rows["drive_to_stay"]["cost"],10)
        self.assertEqual(rows["drive_to_airport"]["cost"],10)
        self.assertEqual(walk_evidence.meters(walk_evidence.item_route(rows["drive_to_airport"])),550)
        result=dict(release_checked=True,itinerary=out,constraints={**c,"max_walk_km":4})
        self.assertIn("0.550/4公里",walk_evidence.reference_summary(result))
        section=out["days"][0]["items"];n=navigation.links_for(result,0,section.index(rows["drive_to_stay"]))
        self.assertTrue(any("公交" in x["label"] for x in n["links"]))
        self.assertIn("出行当天",n["note"])
        self.assertIn("非已查询指定日期班次",rows["drive_to_stay"]["note"])
        self.assertEqual(p.install(out,c,lambda *_:self.fail("idempotent must not query"),evidence()),out)

    def test_missing_ambiguous_or_uncertified_route_fails_closed(self):
        plan,c=self.fixture()
        for change in ("fare","walk","unknownrisk","taxi","bus","oldterminal","interchange","provider","estimate","direction"):
            def bad(a,b):
                r=self.measure(a,b)
                if change=="fare":r.pop("transit_measured_fare_yuan")
                if change=="walk":r["walking_distance_m"]=False
                if change=="unknownrisk":r.pop("transit_booking_risk")
                if change=="taxi":r["transit_booking_risk"]=True
                if change=="bus":r["transit_rail_legs"][0]["type"]="普通公交"
                if change=="oldterminal":r["transit_rail_legs"][0]["from"]="T1航站楼"
                if change=="interchange":r["transit_rail_legs"][1]["from"]="机场东"
                if change=="provider":r["map_provider"]="tencent"
                if change=="estimate":r["estimated"]=True
                if change=="direction":r["transit_rail_legs"].reverse()
                return r
            with self.subTest(change=change),self.assertRaises(g.GatewayConflict):p.install(plan,c,bad,evidence())
        with self.assertRaises(g.GatewayConflict):p.install(plan,{**c,"request":"不坐地铁，不打车"},lambda *_:self.fail("no query"),evidence())

    def test_late_reference_and_tampering_fail(self):
        plan,c=self.fixture();late=deepcopy(plan)
        late["days"][0]["items"][0]["end"]="21:00"
        with self.assertRaises(g.GatewayConflict):p.install(late,c,self.measure,evidence())
        out=p.install(plan,c,self.measure,evidence())
        for key,value in (("walking_distance_m",False),("passengers",1),("group_reserve",0),("rail_service_url","https://example.com/fake"),("rail_legs",[])):
            clone=deepcopy(out)
            row=next(x for x in clone["days"][0]["items"] if x.get("gateway_action")=="drive_to_stay")
            row["gateway_route"][key]=value
            self.assertTrue(p.audit(clone,c),key)
        self.assertTrue(p.audit(out,{**c,"request":""}))
        cap={**c,"max_walk_km":.5}
        valid=validator.validate(out,cap,router=lambda *a: {"success":False})
        self.assertTrue(any("步行估算" in issue and "超过" in issue for issue in valid),valid)

    def test_amap_parser_never_promotes_heuristics_or_bus_alternatives(self):
        def line(name,departure,arrival):
            return dict(name=name,type="地铁线路",departure_stop={"name":departure},arrival_stop={"name":arrival})
        legs=[line("地铁机场捷运","国际机场北","国际机场"),line("地铁1号线","国际机场","植物园")]
        segments=[{"walking":{"distance":"250"},"bus":{"buslines":[x]},"railway":[],"taxi":[]} for x in legs]
        raw={"status":"1","route":{"transits":[{"distance":"6500","cost":{"duration":"1800","transit_fee":"5"},"segments":segments}]}}
        def read(data):
            with patch.object(tools.config,"AMAP_KEY","synthetic"),patch.object(tools,"_citycode",return_value="0991"),patch.object(tools,"_get_json",return_value=data):
                return tools._route_by_provider("amap",87.48,43.918,87.52,43.93,"transit",False)
        good=read(raw)
        self.assertEqual(good["transit_measured_fare_yuan"],5);self.assertEqual(len(good["transit_rail_legs"]),2)
        self.assertEqual(good["walking_distance_m"],500)
        fake=deepcopy(raw);fake["route"]["transits"][0]["cost"].pop("transit_fee")
        self.assertNotIn("transit_measured_fare_yuan",read(fake))
        fake=deepcopy(raw);fake["route"]["transits"][0]["segments"][0]["bus"]["buslines"].append(legs[0])
        self.assertNotIn("transit_rail_legs",read(fake))
        fake=deepcopy(raw);fake["route"]["transits"][0]["segments"][0]["taxi"]={"price":"15"}
        self.assertNotIn("transit_rail_legs",read(fake))


    def test_actual_probe_missing_middle_walking_distance_stays_unknown(self):
        # 2027-01-02 one authorized map reference, north arrival to public
        # Home Inn Nanhu North: public route measurements only. Preserve the
        # observed gap (null), not a fictional complete provider response.
        legs=[
            dict(name="机场捷运(国际机场北--国际机场)",type="地铁线路",departure_stop={"name":"国际机场北"},arrival_stop={"name":"国际机场"}),
            dict(name="轨道交通1号线(国际机场--三屯碑)",type="地铁线路",departure_stop={"name":"国际机场"},arrival_stop={"name":"南湖北路"}),
        ]
        raw={"status":"1","route":{"transits":[dict(distance="25401",cost={"duration":"4300","transit_fee":"5.0"},segments=[
            {"walking":{"distance":"550"},"bus":{"buslines":[legs[0]]},"taxi":[],"railway":[]},
            {"walking":None,"bus":{"buslines":[legs[1]]},"taxi":[],"railway":[]},
            {"walking":{"distance":"496"},"bus":{},"taxi":[],"railway":[]},
        ])]}}
        with patch.object(tools.config,"AMAP_KEY","synthetic"),patch.object(tools,"_citycode",return_value="0991"),patch.object(tools,"_get_json",return_value=raw):
            reference=tools._route_by_provider("amap",87.480323,43.918238,87.612141,43.828994,"transit",False)
        reference["map_provider"]="amap"
        self.assertEqual(reference["transit_measured_fare_yuan"],5)
        self.assertEqual(len(reference["transit_rail_legs"]),2)
        self.assertNotIn("walking_distance_m",reference)
        plan,c=self.fixture()
        with self.assertRaisesRegex(g.GatewayConflict,"未返回实际步行距离"):
            p.install(plan,c,lambda *_:reference,evidence())


    def test_walk_steps_require_complete_explicit_distances(self):
        self.assertEqual(tools._amap_segment_walk_m({"steps":[{"distance":"30"},{"distance":"80"}]}),110)
        self.assertIsNone(tools._amap_segment_walk_m({"steps":[{"distance":"30"},{}]}))
        self.assertIsNone(tools._amap_segment_walk_m({"distance":False,"steps":[{"distance":"30"}]}))
        self.assertIsNone(tools._amap_segment_walk_m({"distance":"-3","steps":[{"distance":"20"}]}))
        self.assertIsNone(tools._amap_segment_walk_m(None))

    def test_one_map_response_can_select_complete_rail_option_without_second_query(self):
        plan,c=self.fixture()
        calls=[]
        def measure(a,b):
            calls.append((a,b))
            first=self.measure(a,b)
            option=dict(first,walking_distance_m=750,duration_sec=1860,transit_measured_fare_yuan=6)
            first.pop("walking_distance_m")
            bad=dict(option,transit_booking_risk=True)
            first["transit_rail_alternatives"]=[bad,option]
            return first
        out=p.install(plan,c,measure,evidence())
        self.assertEqual(len(calls),2)
        rows=[x for d in out["days"] for x in d["items"] if x.get("gateway_route")]
        self.assertTrue(all(x["gateway_route"]["selected_rail_alternative"] for x in rows))
        self.assertTrue(all(x["cost"]==12 and x["gateway_route"]["walking_distance_m"]==750 for x in rows))
        self.assertTrue(all("同一次高德查询" in x["note"] for x in rows))
        self.assertEqual(p.audit(out,c),[])

    def test_parser_preserves_first_route_and_compacts_only_verified_rail_alternatives(self):
        lines=[
            dict(name="机场捷运",type="地铁线路",departure_stop={"name":"国际机场北"},arrival_stop={"name":"国际机场"}),
            dict(name="地铁1号线",type="地铁线路",departure_stop={"name":"国际机场"},arrival_stop={"name":"南湖北路"}),
        ]
        eligible=dict(distance="18000",cost={"duration":"1500","transit_fee":"6"},segments=[
            {"walking":{"steps":[{"distance":"200"},{"distance":"100"}]},"bus":{"buslines":[lines[0]]},"taxi":[],"railway":[]},
            {"walking":{"distance":"50"},"bus":{"buslines":[lines[1]]},"taxi":[],"railway":[]},
            {"walking":{"distance":"300"},"bus":{},"taxi":[],"railway":[]},
        ])
        first=deepcopy(eligible);first["distance"]="17000";first["segments"][1]["walking"]=None
        taxi=deepcopy(eligible);taxi["segments"][0]["taxi"]={"price":"20"}
        bus=deepcopy(eligible);bus["segments"][0]["bus"]["buslines"][0]["type"]="普通公交线路"
        unknown=deepcopy(eligible);unknown["cost"].pop("transit_fee")
        raw={"status":"1","route":{"transits":[first,taxi,bus,unknown,eligible]}}
        with patch.object(tools.config,"AMAP_KEY","synthetic"),patch.object(tools,"_citycode",return_value="0991"),patch.object(tools,"_get_json",return_value=raw) as query:
            result=tools._route_by_provider("amap",87.48,43.918,87.61,43.82,"transit",False)
            self.assertEqual(query.call_count,1)
        self.assertEqual(result["distance_m"],17000)
        self.assertNotIn("walking_distance_m",result)
        self.assertEqual(len(result["transit_rail_alternatives"]),1)
        alt=result["transit_rail_alternatives"][0]
        self.assertEqual((alt["distance_m"],alt["walking_distance_m"],alt["transit_measured_fare_yuan"]),(18000,650,6))
        self.assertNotIn("segments",alt)
