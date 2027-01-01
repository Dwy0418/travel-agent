from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import dining, agent, pricing, publication_inventory, journal, validator, tools
from test_execution import released

def poi(name, kind="餐饮服务;餐饮相关场所", x=87.6):
    return dict(name=name, type=kind,lng=x,lat=43.8,address="真实街道",cost=25,photos=["https://example.com/place.jpg"],open_time="10:00-22:00")

class Dining(TestCase):
    def test_classifies_main_meals_and_rejects_specific_snack_outlets(self):
        for p in [poi("霸王茶姬"),poi("招牌面包房"),poi("鲜奶酸奶"),poi("某景区服务中心"),poi("A","catering.cafe"),poi("Coffee Shop"),poi("Food Court","food_court")]:
            self.assertFalse(dining.main_meal_venue(p),p)
        for p in [poi("新疆汉堡","餐饮服务;快餐厅"),poi("正宗拌面"),poi("当地抓饭"),poi("Bistro 22","restaurant;bar"),poi("沙县小吃")]:
            self.assertTrue(dining.main_meal_venue(p),p)

    def test_inventory_never_requests_prices_for_non_meal_venues(self):
        from travel_agent import pdf_export
        a=agent.TravelAgent(publication=True); a.state={}
        meal=poi("当地抓饭"); tea=poi("霸王茶姬",x=87.601); bakery=poi("某面包房",x=87.602)
        def apply(plan,c,candidates,cache):
            self.assertEqual([p["name"] for _,p in candidates],["当地抓饭"])
            plan["days"][0]["items"][0].update(cost=25)
        with patch.object(a,"_attraction_pool",return_value=[]),patch.object(a,"_poi_candidates",return_value=[("美食",p) for p in [tea,bakery,meal]]),patch.object(pricing,"apply",side_effect=apply),patch.object(pdf_export,"_fetch_photo",return_value=b"real"),patch.object(pdf_export,"_photo_signature",return_value=123):
            photos,rates=publication_inventory.venue_inventory(a,{"city":"乌鲁木齐市"},{})
        self.assertEqual(set(rates),{publication_inventory.key(meal)})
        self.assertEqual(set(photos),{publication_inventory.key(meal)})

    def test_priced_restaurants_saves_unnecessary_queries(self):
        a=poi("咖啡店"); b=poi("汉堡店")
        def fake(plan,c,poi,cache):
            self.assertEqual(len(poi),1)
            plan["days"][0]["items"][0]["cost"]=30
        with patch.object(pricing,"apply",side_effect=fake):
            self.assertEqual(pricing.priced_restaurants([a,b],{},{}),[b])

    def test_released_guide_refuses_even_priced_and_timed_tea(self):
        r=released()
        item=next(x for x in r["itinerary"]["days"][0]["items"] if x.get("type")=="food")
        old=item["name"]; item["name"]="霸王茶姬"; item["venue_type"]="餐饮服务;餐饮相关场所"
        for day in r["itinerary"]["days"]:
            for it in day["items"]:
                if (it.get("route") or {}).get("from")==old:
                    it["route"]["from"]=item["name"]
        r["budget"]=tools.summarize_cost(r["itinerary"])
        self.assertTrue(any("不能作为正餐" in x for x in journal.release_problems(r)))
        r["constraints"]["_publication"]=True
        self.assertTrue(any("不能作为正餐" in x for x in validator.validate(r["itinerary"],r["constraints"],router=lambda *_: {"success":False})))

    def test_select_venues_replaces_nonmeal_and_keeps_explicit_preference(self):
        meal=poi("当地抓饭"); tea=poi("霸王茶姬",x=87.601)
        a=agent.TravelAgent(publication=True); a.state={}
        c=dict(city="乌鲁木齐市",days=1,start_date="2027-01-03",people=2,rooms=1,request="",complete_meals=False)
        def plan():
            return {"days":[{"day":1,"date":"2027-01-03","items":[dict(name=tea["name"],type="food",start="12:00",end="13:00",lng=tea["lng"],lat=tea["lat"],cost=1)]}]}
        with patch.object(a,"_poi_candidates",return_value=[("美食",tea),("美食",meal)]),patch.object(a,"_attraction_pool",return_value=[]):
            normal=plan()
            a._select_venues(normal,c)
            self.assertEqual(normal["days"][0]["items"][0]["name"],"当地抓饭")
            self.assertEqual(normal["days"][0]["items"][0]["venue_type"],meal["type"])
            explicit=plan()
            issues=a._select_venues(explicit,dict(c,request="必须去霸王茶姬"))
            self.assertTrue(any("指定" in x for x in issues),issues)
            self.assertEqual(explicit["days"][0]["items"][0]["name"],tea["name"])
