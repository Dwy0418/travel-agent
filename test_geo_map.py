import unittest
from unittest.mock import patch

from travel_agent import config, geo_map, tools


class GeoMapTests(unittest.TestCase):
    def test_school_and_non_public_facilities_not_offered_to_tourists(self):
        for name in ("广州培正中学", "培正中学食堂", "培正校史博物馆", "某公司职工食堂"):
            self.assertFalse(geo_map.visitor_candidate({"name": name}), name)
        self.assertFalse(geo_map.visitor_candidate({"name": "餐厅", "access": "private"}))
        self.assertTrue(geo_map.visitor_candidate({"name": "广州市博物馆"}))

    def test_named_sight_skips_transport_and_tries_next_provider(self):
        def fetch(url, params, **kwargs):
            if url == tools.AMAP_POI_TEXT:
                return {"status": "1", "pois": [{"name": "熊猫基地", "type": "交通设施;公交车站",
                                                 "location": "104.1,30.7"}]}
            self.assertIn("/geocode/search", url)
            self.assertEqual(params["text"], "成都市 熊猫基地")
            return {"features": [{"properties": {"name": name, "category": cat, "country_code": "cn",
                                                   "lon": 104.1, "lat": 30.7}} for name, cat in (
                ("熊猫基地", "public_transport.bus"), ("熊猫基地停车场", "parking"),
                ("成都大熊猫繁育研究基地", "entertainment.zoo"))]}
        with patch.object(config, "map_candidates", return_value=["amap", "geoapify"]), \
             patch.object(tools, "_get_json", side_effect=fetch):
            result = tools.search_poi("成都市", "熊猫基地", 2, (104.07, 30.65))
        self.assertEqual(result["map_provider"], "geoapify")
        self.assertEqual([p["name"] for p in result["pois"]], ["成都大熊猫繁育研究基地"])

    def test_overseas_route_uses_geoapify_then_osm_without_mutating_config(self):
        with patch.multiple(config, MAP_PROVIDER="auto", GEOAPIFY_API_KEY="test"), \
             patch.object(tools, "_get_json", return_value={"results": [{"distance": 1200, "time": 840}]}) as fetch, \
             patch.object(tools.osm_map, "plan_route", return_value={"success": True, "distance_m": 1500}) as osm:
            args = (2.3, 48.85, 2.31, 48.86, "walking", True)
            result = tools.plan_route(*args)
            self.assertEqual(result["map_provider"], "geoapify")
            self.assertEqual(result["duration_sec"], 840)
            self.assertEqual(fetch.call_args.args[1]["waypoints"], "48.85,2.3|48.86,2.31")
            osm.assert_not_called()
            fetch.return_value = {}
            self.assertEqual(tools.plan_route(*args)["map_provider"], "osm")
            self.assertEqual(config.MAP_PROVIDER, "auto")

    def test_cross_border_places_filtered(self):
        def fetch(url, params):
            return {"features": [{"properties": {"name": name, "country_code": code, "lon": 113.5, "lat": 22.2}}
                                 for name, code in (("澳门博物馆", "mo"), ("珠海博物馆", "cn"))]}
        result = geo_map.search_poi("珠海市", "博物馆", 1, "key", fetch, (113.5, 22.2))
        self.assertEqual(result["pois"][0]["name"], "珠海博物馆")

    def test_global_geocode_and_places_shape(self):
        def fetch(url, params):
            if "/geocode/" in url:
                return {"features": [{"properties": {"formatted": "Paris, France", "lon": 2.35, "lat": 48.85,
                                                        "city": "Paris", "country": "France"},
                                      "geometry": {"coordinates": [2.35, 48.85]}}]}
            return {"features": [{"properties": {"name": "Louvre Museum", "formatted": "Paris, France",
                                                   "lon": 2.336, "lat": 48.861, "categories": "entertainment.museum"},
                                  "geometry": {"coordinates": [2.336, 48.861]}}]}
        geo = geo_map.geocode("Paris", "key", fetch)
        poi = geo_map.search_poi("Paris", "博物馆", 1, "key", fetch, (2.35, 48.85))
        self.assertTrue(geo["success"])
        self.assertEqual(geo["coordinate_system"], "WGS-84")
        self.assertTrue(poi["success"])
        self.assertEqual(poi["pois"][0]["name"], "Louvre Museum")

    def test_auto_route_falls_from_osm_to_amap(self):
        with patch.object(config, "MAP_PROVIDER", "auto"), \
             patch.object(config, "MAP_PROVIDER_ORDER", ("osm", "amap")), \
             patch.object(config, "AMAP_KEY", "a-key"), \
             patch.object(config, "TENCENT_MAP_KEY", ""), \
             patch.object(config, "GEOAPIFY_API_KEY", ""), \
             patch.object(config, "map_candidates", return_value=["osm", "amap"]), \
             patch.object(tools.osm_map, "plan_route", return_value={"success": False, "error": "down"}), \
             patch.object(tools, "_get_json", return_value={
                 "status": "1", "route": {"paths": [{"distance": "1000", "duration": "600",
                                                    "cost": {"taxi_fee": "10"}}]}
             }):
            result = tools.plan_route(116.1, 39.9, 116.11, 39.91, "driving")
        self.assertTrue(result["success"])
        self.assertEqual(result["map_provider"], "amap")


if __name__ == "__main__":
    unittest.main()
