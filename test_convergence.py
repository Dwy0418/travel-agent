import os, unittest
from unittest.mock import patch
from travel_agent import config, schemas, http_clients, agent, place_sources, pdf_export

class ConvergenceTest(unittest.TestCase):
    def test_domestic_english_address_keeps_domestic_maps(self):
        with patch.object(config,"MAP_PROVIDER","auto"), patch.object(config,"MAP_PROVIDER_ORDER",("geoapify","osm","amap")), patch.object(config,"AMAP_KEY","test"), patch.object(config,"GEOAPIFY_API_KEY","test"), patch.object(config,"TENCENT_MAP_KEY",""):
            for label in ("乌鲁木齐市","Urumqi, Xinjiang, China","Shenzhen, Guangdong, China","吐鲁番市"):
                self.assertFalse(config.is_overseas(label))
                self.assertEqual(config.map_candidates(label)[0],"amap")
            self.assertEqual(config.map_candidates("巴黎")[0],"geoapify")
        with patch.object(config,"MAP_PROVIDER","osm"):
            self.assertEqual(config.map_candidates("乌鲁木齐市"),["osm"])

    def test_direct_client_only_when_not_explicit_proxy(self):
        with patch.object(config,"DOMESTIC_DIRECT",True), patch.dict(os.environ,{},clear=True):
            self.assertTrue(http_clients.direct_for("https://restapi.amap.com/v3/geocode/geo"))
            self.assertFalse(http_clients.direct_for("https://api.geoapify.com/v1"))
        with patch.object(config,"DOMESTIC_DIRECT",True), patch.dict(os.environ,{"HTTPS_PROXY":"http://example.invalid"},clear=True):
            self.assertFalse(http_clients.direct_for("https://restapi.amap.com/v3/geocode/geo"))

    def test_parser_normalizes_only_representation(self):
        text='{"days":[{"day_number":1,"activities":[{"place":"天池","type":"景点","start_time":"10:00","end_time":"12:00","note":null,"transport":"驾车"}]}],"tips":null}'
        r,e=schemas.parse_itinerary(text)
        self.assertIsNone(e);self.assertEqual(r["days"][0]["items"][0]["name"],"天池")
        self.assertEqual(r["days"][0]["items"][0]["type"],"attraction")
        self.assertEqual(r["days"][0]["items"][0]["transport"],"driving")
        r,e=schemas.parse_itinerary('{"days":[{"items":[{"name":"天池","start":"10:00"}]}]}')
        self.assertIsNone(r);self.assertIn("days.0.items.0.end",e)

    def test_publication_mode_no_tools_and_json(self):
        def chat(msg,**kwargs):
            self.assertTrue(kwargs["json_mode"]);self.assertNotIn("tools",kwargs)
            return {"content":"{}"},{"finish_reason":"stop"}
        a=agent.TravelAgent(chat=chat,publication=True)
        a.state={"publication_json":True}
        self.assertEqual(a._call_llm([])["content"],"{}")

    def test_source_fact_is_dated_and_region_matched(self):
        from datetime import date
        p={"name":"天山天池风景区","query_city":"阜康市","lng":88.1,"lat":43.9}
        fact=place_sources.price(p,"阜康市",date(2027,1,3))
        self.assertEqual(fact["price"],105)
        self.assertIsNone(place_sources.price(p,"阜康市",date(2027,7,1)))
        self.assertIsNone(place_sources.price(dict(p,query_city="北京"),"北京",date(2027,1,3)))
        image,meta=place_sources.image(p,"阜康市")
        self.assertTrue(pdf_export._fetch_photo(image))
        self.assertIn("CC BY",meta["credit"])


    def test_glm_chinese_day_labels(self):
        r,e=schemas.parse_itinerary('{"days":[{"day":"第一天","items":[]},{"day":"第2天","items":[]},{"day":"Day 3","items":[]}]}')
        self.assertIsNone(e);self.assertEqual([d["day"] for d in r["days"]],[1,2,3])

    def test_repair_keeps_verified_draft_and_omits_images(self):
        import json
        p={"days":[{"day":1,"items":[{"type":"hotel","name":"报价缺失门店","start":"19:00","end":"20:00","price_pending":True,"photos":["huge"]},{"type":"attraction","name":"天池","start":"11:00","end":"13:00","cost":210,"route_minutes":125,"_required_city_representative":True}]}]}
        r=json.loads(agent.TravelAgent._publication_repair_draft(p))["days"][0]["items"]
        self.assertEqual(r[0]["verified_price"],"unavailable");self.assertNotIn("photos",r[0]);self.assertEqual(r[1]["route_minutes"],125);self.assertTrue(r[1]["required"]);self.assertEqual(r[1]["verified_price"],210)

    def test_priced_candidate_pool_excludes_optional_unknown_when_sufficient(self):
        a=agent.TravelAgent(publication=True)
        a.state={"user_constraints":{"city":"乌鲁木齐市","start_date":"2027-01-02","days":2,"visit_targets":[]}}
        candidates=[("景点",{"name":n,"lng":87.6,"lat":43.8,"query_city":"乌鲁木齐市","type":"景点"}) for n in ("红山公园","新疆国际大巴扎","未报价景点")]
        with patch.object(a,"_poi_candidates",return_value=candidates):
            self.assertEqual({x["name"] for x in a._attraction_pool()},{"红山公园","新疆国际大巴扎"})
        self.assertIn(("乌鲁木齐市","红山公园"),place_sources.search_names(["乌鲁木齐市"],"2027-01-02"))
        self.assertFalse(place_sources.search_names(["北京市"],"2027-01-02"))

    def test_verified_leg_reflow_respects_opening_and_fixed_slots(self):
        from travel_agent import recovery
        c={"_publication":True}
        def plan(hours="10:00-19:00"):
            return {"days":[{"items":[{"type":"attraction","start":"09:00","end":"10:00","route":{"cross_city_access":True},"route_minutes":180},{"type":"food","start":"10:30","end":"11:30","route_minutes":45,"open_time":hours}]}]}
        p=plan();self.assertEqual(recovery.fit_verified_route_gaps(p,c),2)
        self.assertEqual(p["days"][0]["items"][0]["start"],"10:00");self.assertEqual(p["days"][0]["items"][1]["start"],"11:45")
        p=plan("10:00-12:00");self.assertEqual(recovery.fit_verified_route_gaps(p,c),0);self.assertEqual(p["days"][0]["items"][0]["start"],"09:00")

    def test_complete_nested_json_is_accepted_but_not_day_fragment(self):
        text='{"itinerary":{"days":[{"day":1,"items":[{"type":"attraction","name":"天池","start":"10:00","end":"12:00"}]}]}}'
        r,e=schemas.parse_itinerary(text);self.assertIsNone(e);self.assertEqual(r["days"][0]["items"][0]["name"],"天池")
        r,e=schemas.parse_itinerary('{"day":1,"items":[]}');self.assertIsNone(r);self.assertIsNotNone(e)
    def test_required_parent_replaces_unrequested_subsite(self):
        from travel_agent import recovery
        c={"city":"乌鲁木齐市","start_date":"2027-01-02","request":"想去天山天池","visit_targets":[{"kind":"sight","name":"天山天池","city":"阜康市"}]}
        p={"days":[{"items":[{"type":"attraction","name":"天山天池风景区-福寿观"}]}]}
        candidates=[{"name":"天山天池风景区","lng":88.1,"lat":43.9,"query_city":"阜康市"}]
        self.assertEqual(recovery.canonical_required_sights(p,c,candidates),1);self.assertEqual(p["days"][0]["items"][0]["name"],"天山天池风景区")

    def test_hotel_inventory_uses_exact_night_and_no_unknown(self):
        from travel_agent import publication_inventory as inv
        a={"name":"A","lng":80,"lat":40,"hotel_key":"key-a"};b={"name":"B","lng":81,"lat":41}
        def apply(plan,c,ps,cache):
            for day in plan["days"]:
                for it in day["items"]:
                    it.update(cost=100 if day["date"]=="2027-01-01" else None,price_pending=day["date"]!="2027-01-01")
        with patch.object(inv.pricing,"apply",side_effect=apply):
            rates=inv.hotel_calendar([a,b],{"start_date":"2027-01-01","days":3},{})
        self.assertEqual(inv.dated_hotels([a,b],rates,"2027-01-01"),[a]);self.assertEqual(inv.dated_hotels([a,b],rates,"2027-01-02"),[])

    def test_verified_return_is_not_arbitrary_distance_rejection(self):
        from travel_agent import validator
        a={"name":"景区","type":"attraction","lng":87,"lat":43,"end":"16:00"}
        h={"name":"酒店","type":"hotel","lng":88,"lat":43,"start":"18:00","end":"18:30","route":{"from":"景区","minutes":110,"provider":"amap"}}
        p={"days":[{"items":[a,h]},{}]}
        self.assertEqual(validator._daily_closing_issues(p,{"_publication":True}),[])
        h["route"]["minutes"]=130;self.assertTrue(validator._daily_closing_issues(p,{"_publication":True}))

    def test_hotel_alias_merge_requires_exact_name_and_address(self):
        from travel_agent import publication_inventory as inv
        directory={"name":"Jinxiu Jinhua Hotel","lng":89.1,"lat":42.9,"query_city":"吐鲁番市","hotel_key":"g1-d2"}
        wrong={"name":"吐鲁番锦绣金华酒店","lng":89.2,"lat":42.9,"query_city":"吐鲁番市","address":"其他路10号","photos":[]}
        right=dict(wrong,address="高昌中路712号",photos=["https://example.com/real.jpg"])
        a=agent.TravelAgent(publication=True)
        with patch.object(a,"_hotel_pool",return_value=[directory,wrong]),patch.object(inv.tools if hasattr(inv,"tools") else __import__("travel_agent.tools",fromlist=["search_poi"]),"search_poi",return_value={"success":True,"pois":[right]}):
            self.assertEqual(inv.localize_hotels(a,{"city":"乌鲁木齐市"}),1)
        self.assertEqual(directory["name"],"吐鲁番锦绣金华酒店");self.assertEqual(directory["hotel_key"],"g1-d2");self.assertEqual(directory["address"],"高昌中路712号")

    def test_photo_preflight_keeps_only_actual_verified_images(self):
        from travel_agent import publication_inventory as inv,pdf_export
        a=agent.TravelAgent(publication=True);a.state={}
        p={"name":"真实景点","lng":1,"lat":2,"photos":["https://example.com/valid.jpg"],"type":"景点"};q=dict(p,name="缺图景点",lng=2,photos=[])
        with patch.object(a,"_attraction_pool",return_value=[p,q]),patch.object(a,"_poi_candidates",return_value=[("景点",p),("景点",q)]),patch.object(pdf_export,"_fetch_photo",return_value=b"valid"),patch.object(pdf_export,"_photo_signature",return_value=123),patch.object(inv.pricing,"apply"):
            photos,meal=inv.venue_inventory(a,{"city":"测试市"},{})
        self.assertIn(inv.key(p),photos);self.assertNotIn(inv.key(q),photos);self.assertFalse(meal)

    def test_actual_local_route_options_reduce_group_fare_without_losing_time(self):
        from travel_agent import publication_routes as r
        pair=(0,{"end":"10:00"},{"start":"10:40"},"driving",(87.5,43.8),(87.51,43.81))
        a={"success":True,"map_provider":"amap","duration_sec":600,"cost_yuan":25}
        b={"success":True,"map_provider":"amap","duration_sec":1800,"cost_yuan":3}
        self.assertTrue(r.choose_option(pair,a,b,"transit",2));self.assertFalse(r.choose_option(pair,a,dict(b,duration_sec=5000),"transit",2));self.assertFalse(r.choose_option(pair,a,dict(b,cost_yuan=None),"transit",2))

    def test_regional_compiler_uses_one_region_per_slow_day_and_returns_to_base(self):
        from travel_agent import recovery,publication_inventory as inv
        c={"_publication":True,"slow_pace":True,"origin":"深圳市","city":"乌鲁木齐市","start_date":"2027-01-02","days":6,"max_attractions":2,"visit_targets":[{"kind":"sight","name":"天山天池","city":"阜康市"},{"kind":"city","name":"吐鲁番","city":"吐鲁番市"}],"request":"天山天池、吐鲁番"}
        ps=[{"name":n,"query_city":r,"lng":x,"lat":43} for n,r,x in (("天山天池风景区","阜康市",88),("交河故城","吐鲁番市",89),("红山公园","乌鲁木齐市",87.6),("新疆国际大巴扎","乌鲁木齐市",87.61),("人民公园","乌鲁木齐市",87.62))]
        hs=[{"name":n,"query_city":r,"lng":x,"lat":43} for n,r,x in (("基础酒店","乌鲁木齐市",87.6),("远城酒店","吐鲁番市",89))]
        rates={inv.key(h):{f"2027-01-0{i}":100 for i in range(2,7)} for h in hs}
        p={"days":[]};self.assertTrue(recovery.compile_slow_regional_plan(p,c,ps,rates,hs))
        visits=[x for d in p["days"] for x in d["items"] if x["type"]=="attraction"]
        self.assertEqual(len({v["name"] for v in visits}),len(visits));self.assertEqual(p["days"][-2]["_publication_stay_region"],"乌鲁木齐")
        self.assertEqual([d["_publication_region"] for d in p["days"]].count("阜康"),1)

    def test_amap_remote_anchor_uses_around_endpoint_and_distance_filter(self):
        from travel_agent import tools
        mock={"status":"1","pois":[{"name":"附近餐厅","location":"88.001,43.001","type":"餐饮服务","cityname":"阜康市"},{"name":"远处餐厅","location":"89,44","type":"餐饮服务","cityname":"阜康市"}]}
        with patch.object(config,"map_candidates",return_value=["amap"]),patch.object(tools,"_get_json",return_value=mock) as get:
            r=tools.search_poi("阜康市","美食",2,center=(88.,43.),radius_m=5000)
        self.assertEqual(get.call_args.args[0],tools.AMAP_POI_AROUND);self.assertEqual(get.call_args.args[1]["radius"],5000);self.assertEqual([x["name"] for x in r["pois"]],["附近餐厅"])

    def test_dated_flight_reference_is_conservative_and_time_consistent(self):
        from travel_agent import flight_sources,long_haul
        c={"_publication":True,"origin":"深圳市","city":"乌鲁木齐市","start_date":"2027-01-01","days":6,"people":2,"transport_mode":"flight"}
        self.assertEqual(agent.TravelAgent(publication=True)._longhaul_budget(c),5200)
        self.assertIsNone(flight_sources.roundtrip(dict(c,start_date="2027-01-02")))
        p={"days":[{"items":[]} for _ in range(6)]};info=long_haul.apply(p,c,3393)
        self.assertEqual(info["total"],5200);self.assertEqual(info["source"],"published_reference");self.assertEqual(p["days"][0]["items"][0]["start"],"08:40");self.assertEqual(p["days"][-1]["items"][-1]["start"],"16:05")

    def test_editorial_cover_is_real_separate_winter_photo(self):
        r={"constraints":{"start_date":"2027-01-01"},"itinerary":{"days":[{"items":[{"name":"天山天池风景区","type":"attraction","query_city":"阜康市"}]}]}}
        cover=place_sources.editorial_cover(r);self.assertIsNotNone(cover);self.assertIn("Jacy Mao",cover[0]);self.assertTrue(cover[1].startswith(b"\xff\xd8"));r["constraints"]["start_date"]="2027-07-01";self.assertIsNone(place_sources.editorial_cover(r))

    def test_slow_local_transit_switches_to_measured_taxi(self):
        from travel_agent import publication_routes as r
        pair=(0,{"end":"13:00"},{"start":"13:00"},"transit",(89.1,42.9),(89.2,42.9))
        a={"success":True,"map_provider":"amap","duration_sec":127*60,"cost_yuan":4,"mode":"transit"}
        b={"success":True,"map_provider":"amap","duration_sec":24*60,"cost_yuan":35,"mode":"driving"}
        self.assertEqual(r.option_mode(pair,a),"driving");self.assertTrue(r.choose_option(pair,a,b,"driving",2))

    def test_cross_city_duration_is_trimmed_from_verified_dwell_not_route(self):
        from travel_agent import recovery
        c={"_publication":True,"visit_targets":[{"kind":"city","name":"吐鲁番","city":"吐鲁番市"}]}
        route=[{"type":"food","route_minutes":184,"route":{"cross_city_access":True}},
               {"type":"attraction","name":"交河故城","query_city":"吐鲁番市","_required_city_representative":True,"start":"13:28","end":"15:58","route_minutes":28},
               {"type":"food","route_minutes":34},{"type":"hotel","route_minutes":35}]
        p={"days":[{"items":route}]}
        self.assertEqual(recovery.fit_cross_city_capacity(p,c),1)
        self.assertEqual(route[1]["end"],"15:43");self.assertEqual(route[1]["route_minutes"],28)

    def test_source_address_geocode_fallback_only_uses_exact_branch(self):
        from travel_agent import publication_inventory as inv,tools
        directory={"name":"Holiday Inn Express Urumqi Station","lng":87.6,"lat":43.8,"query_city":"乌鲁木齐市","hotel_key":"g1-d2"}
        a=agent.TravelAgent(publication=True)
        with patch.object(a,"_hotel_pool",return_value=[directory]),patch.object(tools,"search_poi",return_value={"success":False}),patch.object(tools,"geocode",return_value={"success":True,"name":"新疆乌鲁木齐市高铁南四路99号","lng":87.5,"lat":43.85,"map_provider":"amap"}):
            self.assertEqual(inv.localize_hotels(a,{"city":"乌鲁木齐市"}),1)
        self.assertEqual(directory["name"],"乌鲁木齐站智选假日酒店");self.assertEqual(directory["lng"],87.5);self.assertEqual(directory["hotel_key"],"g1-d2")

    def test_cheap_transit_cannot_reintroduce_excessive_cross_city_day_time(self):
        from travel_agent import publication_routes as r
        pair=(0,{"end":"15:45"},{"start":"18:00"},"driving",(89.1,42.9),(89.2,42.9))
        a={"success":True,"map_provider":"amap","duration_sec":34*60,"cost_yuan":30,"mode":"driving"}
        b={"success":True,"map_provider":"amap","duration_sec":123*60,"cost_yuan":4,"mode":"transit"}
        self.assertFalse(r.choose_option(pair,a,b,"transit",2))

    def test_primary_city_catalog_recovery_retains_exact_map_source(self):
        from travel_agent import publication_inventory as inv,hotels,tools
        a=agent.TravelAgent(publication=True);a.state={"prefetch":{"pois":{}},"tool_results_cache":{}}
        p={"name":"真实酒店","lng":87.6,"lat":43.8,"type":"hotel","hotel_key":"g1-d1"}
        with patch.object(a,"_hotel_pool",return_value=[]),patch.object(tools,"geocode",return_value={"success":True,"lng":87.6,"lat":43.8,"map_provider":"amap"}),patch.object(hotels,"catalog",return_value=[p]):
            self.assertEqual(inv.ensure_primary_catalog(a,{"city":"乌鲁木齐市"}),1)
        self.assertEqual(a.state["prefetch"]["pois"]["酒店"][0]["query_city"],"乌鲁木齐市")
        self.assertTrue(inv.has_base_quotes({inv.key(p):{"2027-01-01":100}},[p],{"city":"乌鲁木齐市"}))

    def test_hotel_rate_network_cache_matches_exact_dates_and_party_only(self):
        from travel_agent import hotels,tools
        from datetime import date
        import tempfile
        p={"hotel_key":"g1-d2"};day=date(2027,1,1)
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{"TRAVEL_AGENT_DATA":root,"CI":""}):
            with patch.object(hotels,"_quote_live",return_value=(123,"dated source")):self.assertEqual(hotels.quote(p,day,2,1)[0],123)
            with patch.object(hotels,"_quote_live",side_effect=tools.ToolError("network")):
                val,label=hotels.quote(p,day,2,1);self.assertEqual(val,123);self.assertIn("30分钟",label)
                with self.assertRaises(tools.ToolError):hotels.quote(p,date(2027,1,2),2,1)
            with patch.object(hotels,"_quote_live",return_value=(None,"sold out")):self.assertEqual(hotels.quote(p,day,2,1)[0],None)

    def test_cross_city_day_prefers_faster_verified_last_mile_under_one_hour(self):
        from travel_agent import publication_routes as r
        pair=(3,{"end":"13:00"},{"start":"13:00"},"transit",(89.1,42.9),(89.15,42.9))
        public={"success":True,"map_provider":"amap","duration_sec":59*60,"cost_yuan":2,"mode":"transit"}
        car={"success":True,"map_provider":"amap","duration_sec":15*60,"cost_yuan":18,"mode":"driving"}
        self.assertIsNone(r.option_mode(pair,public));self.assertEqual(r.option_mode(pair,public,prefer_fast=True),"driving")
        self.assertTrue(r.choose_option(pair,public,car,"driving",2,prefer_fast=True))
