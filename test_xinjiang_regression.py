"""Reported six-day Urumqi itinerary: offline synthetic providers, no API keys."""
import json
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from travel_agent import agent, config, destinations, geo_map, hotels, pricing, recovery, tools, validator

CITY = "乌鲁木齐市"
TIANCHI = {"name": "天山天池景区", "lng": 88.12, "lat": 43.89, "type": "tourism.sights", "query_city": "阜康市"}
TURPAN = {"name": "吐鲁番测试景点", "lng": 89.18, "lat": 42.94, "type": "tourism.sights", "query_city": "吐鲁番市"}
BASE = (87.63, 43.82)
START = "2027-04-01"


def sight(name, i=0):
    return {"name": name, "lng": BASE[0] + i*.002, "lat": BASE[1], "type": "tourism.sights", "query_city": CITY}


class XinjiangRegression(unittest.TestCase):
    def test_explicit_targets_and_negations(self):
        c = agent.build_constraints({"city": CITY, "request": "想去天山天池、吐鲁番，6天，预算10000"})
        self.assertEqual([(x["name"], x["city"]) for x in c["visit_targets"]],
                         [("天山天池", "阜康市"), ("吐鲁番", "吐鲁番市")])
        self.assertEqual(destinations.extract("不想去天山天池、吐鲁番", "", CITY), [])
        self.assertEqual(destinations.extract("想去客家文化相关的地方，行程轻松一点", "", "梅州市"), [])
        self.assertEqual(destinations.extract("想去天山天池和吐鲁番", "", CITY), c["visit_targets"])
        self.assertFalse(destinations.matches(c["visit_targets"][1], {"name": "吐鲁番餐厅", "query_city": CITY}))
        self.assertFalse(geo_map.matches_sight("天山天池", {"name": "天山天池游客中心"}))

    def test_independent_search_centers_and_priority(self):
        c = agent.build_constraints({"city": CITY, "request": "想去天山天池、吐鲁番", "days": 6})
        c.update(lng=BASE[0], lat=BASE[1])
        engine = agent.TravelAgent()
        engine.state = {"user_constraints": c, "tool_results_cache": {}, "city_provider": "geoapify", "trace_log": []}
        calls = []
        def fake(name, args, draft=None):
            calls.append((name, args))
            if name == "get_weather":
                return {"success": True, "days": []}
            if args["keyword"] == "天山天池":
                return {"success": True, "pois": [dict(TIANCHI)]}
            if args["city"] == "吐鲁番市" and args["keyword"] == "景点":
                return {"success": True, "pois": [dict(TURPAN)]}
            return {"success": True, "pois": [sight("本地" + args["keyword"])]}
        with patch.object(tools, "execute_tool", side_effect=fake):
            engine._prefetch(c)
        by_query = {(args["city"], args["keyword"]): args for name, args in calls if name == "search_poi"}
        self.assertTrue(by_query[("阜康市", "天山天池")]["exact_search"])
        self.assertNotIn("center", by_query[("阜康市", "天山天池")])
        self.assertNotIn("center", by_query[("吐鲁番市", "景点")])
        self.assertEqual(by_query[(CITY, "景点")]["center"], BASE)
        self.assertFalse(by_query[(CITY, "景点")].get("prefer_geoapify", False))
        self.assertTrue(any(p["name"] == TIANCHI["name"] for p in engine._attraction_pool()))
        outline = engine._fallback_outline(c)
        self.assertFalse(any("美食" in it["name"] or "酒店" in it["name"] for d in outline for it in d["items"]))

    def test_recover_omitted_targets_on_separate_days(self):
        c = agent.build_constraints({"city": CITY, "request": "想去天山天池、吐鲁番", "days": 6, "start_date": START})
        c.update(lng=BASE[0], lat=BASE[1])
        plan = {"days": [{"day": i+1, "date": (date.fromisoformat(START)+timedelta(days=i)).isoformat(),
                           "items": [dict(sight(f"测试市内景点{i}", i), type="attraction", start="09:30", end="11:30")]}
                          for i in range(6)]}
        plan["days"][0]["items"][0]["locked"] = True
        self.assertEqual(recovery.ensure_visit_targets(plan, c, [TIANCHI, TURPAN], []), ["天山天池", "吐鲁番"])
        self.assertTrue(plan["days"][0]["items"][0]["locked"])
        queried = {d["day"]: [i["name"] for i in d["items"]] for d in plan["days"]}
        self.assertTrue(any(TIANCHI["name"] in names for names in queried.values()))
        self.assertTrue(any(TURPAN["name"] in names for names in queried.values()))
        self.assertFalse(any(TIANCHI["name"] in names and TURPAN["name"] in names for names in queried.values()))

    def test_unavailable_required_stops_never_pass(self):
        c = agent.build_constraints({"city": CITY, "request": "想去天山天池、吐鲁番", "days": 1, "start_date": START})
        plan = {"days": [{"day": 1, "date": START, "items": [
            dict(sight("乌鲁木齐测试景点"), type="attraction", start="09:30", end="11:30", cost=20)]}]}
        issues = validator.validate(plan, c, router=lambda *a: {"success": False})
        self.assertTrue(any("必去地点「天山天池」" in issue for issue in issues))
        self.assertTrue(any("必去地点「吐鲁番」" in issue for issue in issues))

    def test_amap_attempted_after_geocode_fallback(self):
        def fetch(url, params, **kwargs):
            if url == tools.AMAP_POI_TEXT:
                return {"status": "1", "pois": [{"name":"天山天池景区", "location":"88.12,43.89", "type":"旅游景点", "cityname":"阜康市"}]}
            self.fail("Geoapify should not run when Amap succeeds")
        with patch.object(config, "map_candidates", return_value=["amap", "geoapify"]), patch.object(tools, "_get_json", side_effect=fetch):
            result = tools.search_poi("阜康市", "天山天池", 3, prefer_geoapify=True, exact_search=True)
        self.assertEqual(result["map_provider"], "amap")
        self.assertEqual(result["map_attempts"], [{"provider":"amap", "ok":True}])

    def test_fallback_reason_and_chinese_name(self):
        def fetch(url, params, **kwargs):
            if url == tools.AMAP_POI_TEXT:
                return {"status": "0", "info": "INVALID_USER_KEY"}
            return {"features":[{"properties":{"name":"Tianchi", "category":"tourism.sights",
                "lon":88.12,"lat":43.89,"country_code":"cn","datasource":{"raw":{"name:zh":"天山天池景区"}}}}]}
        with patch.object(config, "map_candidates", return_value=["amap","geoapify"]), patch.object(tools, "_get_json", side_effect=fetch):
            result = tools.search_poi("阜康市","天山天池",2,center=(88.1,44.1),exact_search=True)
        self.assertEqual(result["map_provider"], "geoapify")
        self.assertIn("INVALID_USER_KEY",result["map_attempts"][0]["reason"])
        self.assertEqual(result["pois"][0]["name"],"天山天池景区")

    def test_intercity_route_limit_only_opt_in(self):
        self.assertTrue(tools._route_anomaly("driving",190000,3*3600))
        self.assertEqual(tools._route_anomaly("driving",190000,3*3600,True),"")
        self.assertTrue(tools._route_anomaly("driving",900000,3*3600,True))

    def test_hotel_catalog_identifiers(self):
        with patch.object(hotels, "wikidata", side_effect=AssertionError("known directory should not need Wikidata")), \
             patch.object(tools,"_get_json",return_value={"result":{"list":[]}}) as fetch:
            hotels.catalog("乌鲁木齐市", BASE, [])
            self.assertEqual(fetch.call_args.args[1]["location_key"], "g297466")
            hotels.catalog("吐鲁番市", (89.18,42.94), [])
            self.assertEqual(fetch.call_args.args[1]["location_key"], "g303778")

    def test_quote_uses_actual_city(self):
        item = {"name": "异地餐厅", "type": "food", "lng": 89.18, "lat":42.94}
        poi = dict(item, query_city="吐鲁番市", price_source="高德地点搜索")
        with patch.object(pricing, "_quote", return_value=((25, "模拟人均"), {})) as quote:
            pricing.apply({"days":[{"items":[item]}]}, {"city":CITY,"people":2,"rooms":1}, [("美食",poi)])
        self.assertEqual(quote.call_args.args[2], "吐鲁番市")
        self.assertEqual(item["cost"], 50)

    def test_full_six_day_omission_price_and_tips(self):
        raw = {"city":CITY, "days":6, "people":2, "budget":10000, "start_date":START,
               "request":"想去天山天池、吐鲁番", "complete_meals":True}
        model_plan = {"city":CITY, "days":[{"day":i+1, "date":(date.fromisoformat(START)+timedelta(days=i)).isoformat(),
                      "items":[dict(sight(f"模拟市内景点{i}", i), type="attraction", start="09:30", end="11:00",
                                    cost=0,transport="driving")]} for i in range(6)],"tips":[]}
        def fake_tool(name, args, draft=None):
            if name == "geocode":
                return {"success":True,"lng":BASE[0],"lat":BASE[1],"city":CITY,"map_provider":"geoapify",
                        "map_attempts":[{"provider":"amap","ok":False,"reason":"模拟高德超时"},{"provider":"geoapify","ok":True}]}
            if name == "get_weather":
                return {"success":True,"days":[]}
            if name == "plan_route":
                meters=tools.haversine_m(args["origin_lng"],args["origin_lat"],args["dest_lng"],args["dest_lat"])
                return {"success":True,"distance_m":max(200,meters),"duration_sec":max(60,meters/15),"cost_yuan":max(10,meters/1000*2),"map_provider":"geoapify"}
            if name == "search_poi":
                city,kw=args["city"],args["keyword"]
                point = (89.18,42.94) if city=="吐鲁番市" else (88.12,43.89) if city=="阜康市" else BASE
                if kw=="天山天池": pois=[dict(TIANCHI)]
                elif kw=="景点" and city=="吐鲁番市": pois=[dict(TURPAN)]
                elif kw=="景点": pois=[sight(f"模拟市内景点{i}",i) for i in range(6)]
                elif kw in ("美食","酒店"):
                    pois=[dict(name=f"{city}模拟{kw}{i}",lng=point[0]+i*.0001,lat=point[1],type="restaurant" if kw=="美食" else "hotel") for i in range(8)]
                else: pois=[]
                return {"success":bool(pois),"pois":pois,"map_provider":"geoapify"}
            return {"success":False}
        chat=lambda *a,**k: ({"role":"assistant","content":json.dumps(model_plan,ensure_ascii=False)}, {})
        with patch.object(tools,"execute_tool",side_effect=fake_tool), \
             patch.object(tools,"search_poi",side_effect=lambda city,keyword,count=5,**kw: fake_tool("search_poi",{"city":city,"keyword":keyword,"count":count})), \
             patch.object(hotels,"catalog",return_value=[]), \
             patch.object(pricing,"_quote",return_value=((None,"模拟价格待核实"),{})), patch.object(config,"MAX_ITERATIONS",2):
            result=agent.TravelAgent(chat=chat).run(raw["request"],raw)
        items=[it for d in result["itinerary"]["days"] for it in d["items"]]
        self.assertTrue(any(it["name"]==TIANCHI["name"] for it in items))
        self.assertTrue(any(it["name"]==TURPAN["name"] for it in items))
        self.assertEqual(sum(it["type"]=="hotel" for it in items),5)
        self.assertEqual(result["budget"]["pending_by_category"]["住宿"],5)
        self.assertEqual(result["budget"]["budget_status"],"incomplete")
        self.assertFalse(result["budget"]["budget_verified"])
        self.assertTrue(any("无法确认符合预算" in issue for issue in result["issues"]))
        self.assertTrue(result["itinerary"]["tips"])
        self.assertIn("模拟高德超时",result["map_notice"])
        self.assertTrue(any((it.get("route") or {}).get("from_previous_night") for it in items))


if __name__ == "__main__":
    unittest.main()
