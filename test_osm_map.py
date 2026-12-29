"""Checks for the local OpenStreetMap adapter without calling public servers."""
import unittest
from unittest.mock import patch
import requests

from travel_agent import config, osm_map, tools


class OsmMapTests(unittest.TestCase):
    def setUp(self):
        self.provider = patch.object(config, "MAP_PROVIDER", "osm")
        self.provider.start()
        self.addCleanup(self.provider.stop)

    def test_coordinate_roundtrip(self):
        source = (116.1171428, 24.2918414)
        gcj = osm_map.wgs_to_gcj(*source)
        restored = osm_map.gcj_to_wgs(*gcj)
        self.assertLess(abs(restored[0] - source[0]), 0.00001)
        self.assertLess(abs(restored[1] - source[1]), 0.00001)
        self.assertNotEqual(gcj, source)

    def test_geocode_reports_gcj_coordinates(self):
        osm_map._geocode.cache_clear()
        with patch.object(osm_map, "_json_get", return_value=[{
            "name": "梅州市", "lon": "116.1171428", "lat": "24.2918414",
            "address": {"city": "梅州市"}}]):
            got = tools.geocode("梅州市")
        self.assertTrue(got["success"])
        self.assertEqual(got["coordinate_system"], "GCJ-02")
        self.assertGreater(got["lng"], 116.1171428)

    def test_transit_is_explicitly_unavailable(self):
        got = tools.plan_route(116.12, 24.29, 116.15, 24.3, "transit")
        self.assertFalse(got["success"])
        self.assertIsNone(got["cost_yuan"])
        self.assertIsNone(got["duration_sec"])
        self.assertIn("公交", got["error"])

    def test_opening_hours_and_access_preserved_before_nearest_selection(self):
        osm_map._search_poi.cache_clear()
        self.addCleanup(osm_map._search_poi.cache_clear)
        places = {"elements": [
            {"lon": 2.39, "lat": 48.86, "tags": {"name": "远处"}},
            {"lon": 2.35, "lat": 48.86, "tags": {"name": "内部展厅", "access": "private"}},
            {"lon": 2.36, "lat": 48.86, "tags": {"name": "附近展厅", "opening_hours": "10:00-18:00"}},
        ]}
        with patch.object(osm_map, "_geocode", return_value={"wgs_lng": 2.35, "wgs_lat": 48.86}), \
             patch.object(osm_map, "_overpass_unavailable_until", 0.0), \
             patch.object(osm_map, "_json_get", return_value=places):
            poi = osm_map.search_poi("巴黎", "博物馆", 1)["pois"][0]
        self.assertEqual((poi["name"], poi["open_time"]), ("附近展厅", "10:00-18:00"))

    def test_failed_place_server_does_not_timeout_for_every_keyword(self):
        osm_map._search_poi.cache_clear()
        center = {"wgs_lat": 24.29, "wgs_lng": 116.12}
        with patch.object(osm_map, "_geocode", return_value=center), \
             patch.object(osm_map, "_overpass_unavailable_until", 0.0), \
             patch.object(osm_map, "_json_get", side_effect=requests.ConnectionError("offline")) as get:
            first = osm_map.search_poi("梅州市", "景点", 3)
            second = osm_map.search_poi("梅州市", "酒店", 3)
        self.assertFalse(first["success"])
        self.assertFalse(second["success"])
        self.assertEqual(get.call_count, 1)


if __name__ == "__main__":
    unittest.main()
