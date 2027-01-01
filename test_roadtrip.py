import unittest
from datetime import date,timedelta
from travel_agent import agent,destinations,geo_map,tools,roadtrip_sources,place_sources
class RoadTripTests(unittest.TestCase):
    def test_local_rental_keeps_air_flight_and_regional_targets(self):
        c=agent.build_constraints(dict(city="乌鲁木齐市",origin="深圳市",transport_mode="flight",request="北疆8天，自驾游，2人，人均8000",must_do="喀纳斯湖边观景台、禾木风景区、五彩滩、赛里木湖",days=8,people=2,confirmed=True))
        self.assertTrue(c["local_self_drive"]);self.assertEqual(c["transport_mode"],"flight")
        self.assertEqual({t["city"] for t in c["visit_targets"]},{"布尔津县","博乐市"})
        self.assertEqual(c["daily_hours"],10)
    def test_north_loop_natural_language_default(self):
        c=agent.build_constraints(dict(city="乌鲁木齐市",origin="深圳市",transport_mode="flight",request="我想自驾游沿着北疆环线玩8天左右，2人，人均8000左右，酒店希望新一点环境好一点重点是要干净。",start_date="2027-09-05"))
        self.assertEqual(len(c["roadtrip_days"]),8)
        self.assertEqual(c["days"],8)
        self.assertEqual(len(c["visit_targets"]),5)
        self.assertTrue(c["hotel_requirements"])
        self.assertTrue(c["local_self_drive"])
    def test_roadtrip_range_keeps_ordinary_guard(self):
        self.assertTrue(tools._route_anomaly("driving",560000,25200))
        self.assertTrue(tools._route_anomaly("driving",560000,25200,True))
        self.assertFalse(tools._route_anomaly("driving",560000,25200,True,True))
        self.assertTrue(tools._route_anomaly("driving",1000000,25200,True,True))
    def test_false_poi_and_hotel_identity(self):
        self.assertFalse(geo_map.matches_sight("五彩滩",{"name":"五彩滩路","type":"地名地址信息;道路名"}))
        h=roadtrip_sources.match(dict(name="美居酒店(友好时尚购物中心奎屯站店)",address="团结东街12号"))
        self.assertEqual(h["clean"],4.8)
        self.assertIsNone(roadtrip_sources.match(dict(name="喀纳斯喀福酒店(暂停营业)",address="贾登峪三区45号楼")))
    def test_summer_scenic_shuttle_excludes_private_car_fee(self):
        prev=dict(name="喀纳斯湖边观景台",query_city="布尔津县",lng=87.0258,lat=48.712)
        cur=dict(name="崇野集",query_city="布尔津县",lng=87.0300,lat=48.692)
        def route(a,b,mode):
            return dict(success=True,estimated=False,distance_m=4000,duration_sec=600,map_provider="amap")
        result=roadtrip_sources.scenic_route(prev,cur,None,route)
        self.assertTrue(result["success"]);self.assertEqual(result["driving_distance_m"],0)
        self.assertIn("区间车",result["summary"]);self.assertGreaterEqual(result["duration_sec"],1800)
    def test_season_reference_not_winter_quote(self):
        p=dict(name="赛里木湖",query_city="博乐市",lng=81.2,lat=44.5)
        self.assertEqual(place_sources.price(p,"博乐市","2027-09-05")["vehicle_fee"],120)
        self.assertIsNone(place_sources.price(p,"博乐市","2027-01-05"))
if __name__=="__main__":unittest.main()