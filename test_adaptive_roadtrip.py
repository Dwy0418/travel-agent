import unittest
from unittest.mock import patch
from datetime import date,timedelta
from travel_agent import adaptive_roadtrip as ar,publication_inventory as inv,roadtrip_sources as rs
class Dummy:
 def __init__(self,sights,hotels,available=True):
  self.rows=[("景点",p) for p in sights]+[("酒店",p) for p in hotels]
  nights=[(date(2027,9,5)+timedelta(days=i)).isoformat() for i in range(7)]
  self.state={"publication_photos":{inv.key(p):"verified_photo" for _,p in self.rows},"publication_hotel_rates":{inv.key(p):{d:250 for d in nights} for p in hotels}}
  self.lines=[]
 def _poi_candidates(self):return self.rows
 def _trace(self,*args):self.lines.append(args)
class DynamicRoadtripTest(unittest.TestCase):
 def setUp(self):
  self.hs=[]
  for q,c,x,y in [("全季酒店 阳光恒昌","乌鲁木齐市",80,40),("赛湖天泉酒店","博乐市",82,40),("美居酒店","奎屯市",81,40),("伊宁希尔顿欢朋酒店","伊宁市",82.1,40.1),("那臻小楼","新源县",83,40.1)]:
   h=next(x for x in rs.HOTELS if x["query"]==q)
   self.hs.append({"name":h["name"],"query_city":c,"lng":x,"lat":y,"address":h["address"],"type":"酒店"})
  self.a=dict(name="赛里木湖",query_city="博乐市",lng=82,lat=40)
  self.b=dict(name="那拉提草原",query_city="新源县",lng=83,lat=40.1)
  self.air=dict(name="乌鲁木齐天山国际机场",query_city="乌鲁木齐市",lng=80,lat=40)
 def call(self,order,bad=False,missing_photo=False,extra=None):
  c={"local_self_drive":True,"origin":"深圳市","transport_mode":"flight","route_regions":["奎屯市","博乐市","伊宁市","新源县"],"visit_targets":[{"name":p["name"],"kind":"sight","city":p["query_city"]} for p in order],"city":"乌鲁木齐市","days":8,"start_date":"2027-09-05","daily_hours":10}
  c.update(extra or {})
  e=Dummy([self.a,self.b],self.hs)
  if missing_photo:e.state["publication_photos"].pop(inv.key(order[0]))
  def route(a,b,c,d,**kw):
   if bad:return {"success":True,"map_provider":"amap","estimated":True,"duration_sec":1800}
   return {"success":True,"map_provider":"amap","estimated":False,"duration_sec":max(5, int(abs(c-a)*90+abs(d-b)*90))*60}
  with patch.object(ar.tools,"search_poi",return_value={"success":True,"map_provider":"amap","pois":[self.air]}),patch.object(ar.tools,"plan_route",side_effect=route):
   return ar.synthesize(e,c,{"days":[]})
 def test_two_orders_preserved_and_overnight_verified(self):
  for order in [(self.a,self.b),(self.b,self.a)]:
   specs=self.call(order)
   self.assertIsNotNone(specs)
   self.assertEqual(len(specs),8)
   self.assertEqual([s["sight"] for s in specs if "sight" in s],[p["name"] for p in order])
   self.assertTrue(all(s.get("hotel") for s in specs[:-1]))
   self.assertTrue(any(s.get("transfer") for s in specs[1:-1]))
   self.assertTrue(all(s["hotel"]!=specs[0]["hotel"] for s in specs[1:-2]))
   for d,prev in zip(specs[1:-1],specs[:-2]):
    if d.get("transfer") and d["hotel"]==prev["hotel"]:
     self.assertTrue(any("连住" in event[-1] for event in d["events"]))
 def test_rejects_unknown_route_or_photo(self):
  self.assertIsNone(self.call([self.a,self.b],bad=True))
  self.assertIsNone(self.call([self.a,self.b],missing_photo=True))
 def test_does_not_override_strict_rest_or_nonflight(self):
  for extra in ({"min_rest_minutes":45},{"max_daily_hours":7},{"max_walk_km":3},{"transport_mode":"train"},{"accessibility":True},{"elder":True},{"child":True},{"dietary":"忌乳制品"}):
   self.assertIsNone(self.call([self.a,self.b],extra=extra),extra)
 def test_main_meal_rejects_drinks_bakery_and_nonvenue(self):
  for row in ({"name":"霸王茶姬"},{"name":"美味面包房"},{"name":"小馆","type":"餐饮服务;冷饮店"},{"name":"某景区服务中心"}):
   self.assertFalse(rs.meal_venue(row),row)
  for row in ({"name":"老字号大盘鸡"},{"name":"当地抓饭"},{"name":"汉堡店","type":"餐饮服务;快餐厅"}):
   self.assertTrue(rs.meal_venue(row),row)
if __name__=="__main__":unittest.main()
