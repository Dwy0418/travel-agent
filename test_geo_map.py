import unittest
from unittest.mock import patch

from travel_agent import config, geo_map, tools


class GeoMapTests(unittest.TestCase):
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
