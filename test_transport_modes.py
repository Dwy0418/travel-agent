"""Cross-city and city transport mode behavior on a fixed itinerary."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from selftest import GOOD_PLAN
from travel_agent import config, long_haul, osm_map, tools


class TransportModeTests(unittest.TestCase):
    def test_all_cross_city_modes_show_return_fare_and_feasibility(self):
        for mode in long_haul.MODE_LABELS:
            with self.subTest(mode=mode):
                plan = deepcopy(GOOD_PLAN)
                info = long_haul.apply(
                    plan, {"origin": "北京市", "city": "上海市", "people": 2, "transport_mode": mode},
                    1000, (116.4, 39.9), (121.47, 31.23), realtime=False,
                )
                legs = [item for day in plan["days"] for item in day["items"] if item.get("long_haul")]
                self.assertEqual(len(legs), 2)
                self.assertTrue(legs[0]["name"].startswith("去程："))
                self.assertTrue(legs[1]["name"].startswith("返程："))
                self.assertEqual(info["source"], "estimate")
                self.assertGreater(info["total"], 0)
                self.assertEqual(info["mode"], long_haul.resolve_mode(mode, 1000))
                issues = long_haul.feasibility_issues(plan, info)
                if mode in ("train", "coach", "self_drive"):
                    self.assertTrue(issues)
                else:
                    self.assertFalse(issues)

    def test_local_modes_do_not_claim_osm_transit_route(self):
        with patch.object(config, "MAP_PROVIDER", "osm"), patch.object(
            osm_map, "plan_route", return_value={"success": True, "mode": "walking",
                                                 "duration_sec": 600, "distance_m": 800,
                                                 "cost_yuan": 0},
        ):
            walked = tools.plan_route(116.12, 24.29, 116.13, 24.30, "walking")
        self.assertEqual(walked["cost_yuan"], 0)
        with patch.object(config, "MAP_PROVIDER", "osm"), patch.object(
            osm_map, "plan_route", return_value={"success": True, "mode": "driving",
                                                 "duration_sec": 360, "distance_m": 2300,
                                                 "cost_yuan": 10, "cost_estimated": True},
        ):
            driven = tools.plan_route(116.12, 24.29, 116.13, 24.30, "driving")
        self.assertEqual(driven["cost_yuan"], 10)
        with patch.object(config, "MAP_PROVIDER", "osm"):
            transit = tools.plan_route(116.12, 24.29, 116.13, 24.30, "transit")
        self.assertFalse(transit["success"])
        self.assertIsNone(transit["cost_yuan"])


if __name__ == "__main__":
    unittest.main()
