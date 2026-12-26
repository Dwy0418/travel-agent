"""Tencent map adapter contract tests; no external key or network required."""
import unittest
from unittest.mock import patch

from travel_agent import config, tools


class TencentMapTests(unittest.TestCase):
    def setUp(self):
        self.provider = patch.object(config, "MAP_PROVIDER", "tencent")
        self.key = patch.object(config, "TENCENT_MAP_KEY", "test-key")
        self.provider.start()
        self.key.start()
        self.addCleanup(self.provider.stop)
        self.addCleanup(self.key.stop)

    def test_geocode_and_city(self):
        with patch.object(tools, "_get_json", return_value={
            "status": 0, "result": {"title": "广州塔", "location": {"lng": 113.3245, "lat": 23.109},
                                  "address_components": {"city": "广州市"},
                                  "ad_info": {"adcode": "440105"}}}) as fetch:
            got = tools.geocode("广州塔")
        self.assertEqual((got["lng"], got["lat"], got["city"]), (113.3245, 23.109, "广州市"))
        self.assertEqual(fetch.call_args.args[1]["address"], "广州塔")

    def test_poi_search_shape(self):
        with patch.object(tools, "_get_json", return_value={"status": 0, "data": [
            {"title": "广州塔", "location": {"lng": 113.3245, "lat": 23.109},
             "address": "阅江西路", "category": "旅游景点"}]}) as fetch:
            got = tools.search_poi("广州", "广州塔")
        self.assertTrue(got["success"])
        self.assertEqual(got["pois"][0]["photos"], [])
        self.assertEqual(fetch.call_args.args[1]["boundary"], "region(广州,0)")

    def test_route_coordinate_order_and_minutes(self):
        with patch.object(tools, "_get_json", return_value={"status": 0, "result": {
            "routes": [{"distance": 12000, "duration": 25, "taxi_fare": {"fare": 36}}]}}) as fetch:
            got = tools.plan_route(113.3245, 23.109, 113.5, 23.2)
        self.assertEqual((got["distance_m"], got["duration_sec"], got["cost_yuan"]),
                         (12000, 1500, 36.0))
        self.assertEqual(fetch.call_args.args[1]["from"], "23.109000,113.324500")

    def test_error_degrades_without_leaking_key(self):
        with patch.object(tools, "_get_json", side_effect=RuntimeError("network failed")):
            got = tools.plan_route(113.3245, 23.109, 113.5, 23.2, "transit")
        self.assertFalse(got["success"])
        self.assertTrue(got["estimated"])
        self.assertGreater(got["duration_sec"], 0)
        self.assertNotIn("test-key", got["error"])

    def test_missing_selected_key_does_not_use_amap(self):
        with patch.object(config, "TENCENT_MAP_KEY", ""), patch.object(config, "AMAP_KEY", "amap-key"):
            self.assertFalse(config.map_ready())
            self.assertFalse(tools.geocode("广州")["success"])


if __name__ == "__main__":
    unittest.main()
