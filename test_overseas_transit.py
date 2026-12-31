"""海外市内交通：Transitous 公共交通 + 骑行，覆盖与降级路径（全部离线打桩）。"""
import unittest
from unittest.mock import patch

from travel_agent import config, geo_map, osm_map, tools, transit

MOTIS = {
    "itineraries": [
        {
            "duration": 1320,
            "transfers": 1,
            "legs": [
                {"mode": "WALK", "duration": 180, "distance": 160},
                {"mode": "SUBWAY", "duration": 660, "routeShortName": "E"},
                {"mode": "WALK", "duration": 480, "distance": 620},
            ],
        }
    ]
}


def _fake_fetch(payload):
    def fetch(url, params, headers, timeout):
        return payload
    return fetch


class TransitAdapterTest(unittest.TestCase):
    def test_real_itinerary_is_parsed_into_legs(self):
        result = transit.plan(139.7671, 35.6812, 139.7454, 35.6586, fetch=_fake_fetch(MOTIS))
        self.assertTrue(result["success"], result)
        self.assertEqual(result["mode"], "transit")
        self.assertEqual(result["duration_sec"], 1320)
        self.assertEqual(result["transfers"], 1)
        # 步行段合计 780 米，但整车里程按直线补到 1 公里以上，不能只剩步行距离
        self.assertGreater(result["distance_m"], 780)
        self.assertIn("地铁 E", result["summary"])
        self.assertTrue(result["cost_estimated"])

    def test_no_service_returns_unknown_instead_of_fabricating(self):
        result = transit.plan(0, 0, 1, 1, fetch=_fake_fetch({"itineraries": []}))
        self.assertFalse(result["success"])
        self.assertTrue(result["unknown"])
        self.assertNotIn("summary", result)

    def test_http_error_is_reported(self):
        def boom(*_args):
            raise RuntimeError("429")

        result = transit.plan(0, 0, 1, 1, fetch=boom)
        self.assertFalse(result["success"])
        self.assertIn("公共交通查询失败", result["error"])


class OverseasRouteOrderTest(unittest.TestCase):
    def test_overseas_transit_asks_transitous_first(self):
        calls = []

        def fake_plan(*_args, **_kwargs):
            calls.append("transitous")
            return {"success": True, "mode": "transit", "distance_m": 2400,
                    "duration_sec": 900, "cost_yuan": 2.0, "summary": "地铁 E 8 分"}

        with patch.multiple(config, MAP_PROVIDER="auto", GEOAPIFY_API_KEY="k"), \
                patch.object(transit, "plan", side_effect=fake_plan), \
                patch.object(geo_map, "plan_route", side_effect=AssertionError("不该走到 Geoapify")):
            result = tools.plan_route(139.7671, 35.6812, 139.7454, 35.6586, "transit", overseas=True)
        self.assertEqual(calls, ["transitous"])
        self.assertTrue(result["success"])
        self.assertEqual(result["map_provider"], "transitous")
        self.assertEqual(result["summary"], "地铁 E 8 分")

    def test_overseas_transit_falls_back_to_geoapify(self):
        with patch.multiple(config, MAP_PROVIDER="auto", GEOAPIFY_API_KEY="k"), \
                patch.object(transit, "plan", return_value={"success": False, "mode": "transit",
                                                            "unknown": True, "error": "无班次"}), \
                patch.object(geo_map, "plan_route",
                             return_value={"success": True, "mode": "transit", "distance_m": 664,
                                           "duration_sec": 583, "cost_yuan": 2.0}):
            result = tools.plan_route(2.2945, 48.8584, 2.3376, 48.8606, "transit", overseas=True)
        self.assertTrue(result["success"])
        self.assertEqual(result["map_provider"], "geoapify")

    def test_domestic_transit_never_uses_transitous(self):
        with patch.object(config, "MAP_PROVIDER", "osm"), \
                patch.object(transit, "plan", side_effect=AssertionError("国内不该走 Transitous")):
            result = tools.plan_route(116.12, 24.29, 116.13, 24.30, "transit")
        self.assertFalse(result["success"])

    def test_overseas_bicycle_uses_cycle_routing(self):
        with patch.multiple(config, MAP_PROVIDER="auto", GEOAPIFY_API_KEY="k"), \
                patch.object(geo_map, "plan_route",
                             return_value={"success": True, "mode": "bicycle", "distance_m": 4868,
                                           "duration_sec": 1172, "cost_yuan": 0.0}) as fake:
            result = tools.plan_route(139.7671, 35.6812, 139.7454, 35.6586, "bicycle", overseas=True)
        self.assertTrue(result["success"])
        self.assertEqual(fake.call_args.args[4], "bicycle")
        self.assertEqual(result["cost_yuan"], 0.0)

    def test_bicycle_is_rejected_by_domestic_providers(self):
        with patch.object(config, "MAP_PROVIDER", "amap"), \
                patch.object(config, "AMAP_KEY", "key"):
            result = tools.plan_route(116.12, 24.29, 116.13, 24.30, "bicycle")
        self.assertFalse(result["success"])

    def test_explicit_osm_does_not_use_geoapify(self):
        with patch.multiple(config, MAP_PROVIDER="osm", GEOAPIFY_API_KEY="k"), \
                patch.object(transit, "plan", return_value={"success": False, "error": "无班次"}), \
                patch.object(geo_map, "plan_route", side_effect=AssertionError("显式 OSM 不得走 Geoapify")), \
                patch.object(osm_map, "plan_route", return_value={"success": True, "mode": "bicycle", "distance_m": 4868,
                                                                  "duration_sec": 1172, "cost_yuan": 0.0}):
            result = tools.plan_route(139.7671, 35.6812, 139.7454, 35.6586, "bicycle", overseas=True)
            self.assertEqual(result["map_provider"], "osm")
            result = tools.plan_route(139.7671, 35.6812, 139.7454, 35.6586, "transit", overseas=True)
            self.assertFalse(result["success"])

    def test_osm_keeps_refusing_transit(self):
        with patch.object(config, "MAP_PROVIDER", "osm"):
            result = osm_map.plan_route(116.12, 24.29, 116.13, 24.30, "transit")
        self.assertFalse(result["success"])


if __name__ == "__main__":
    unittest.main()
