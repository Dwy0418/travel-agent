import unittest
from pathlib import Path
from travel_agent import northwest_evidence as evidence,roadtrip_sources,place_sources,destinations,pdf_export
class NorthwestSourcesTest(unittest.TestCase):
    def test_hotel_source_exact_branch_and_budget_status(self):
        for h in evidence.HOTELS:
            p={"name":h["name"],"address":h["address"]}
            self.assertEqual(roadtrip_sources.match(p),h)
            self.assertIsNone(roadtrip_sources.match({"name":h["name"],"address":"错误门牌"}))
            self.assertIsNone(roadtrip_sources.match({"name":h["name"]+"暂停营业","address":h["address"]}))
            self.assertIn("2027-01-01",roadtrip_sources.label(h))
            p=roadtrip_sources.enrich(p,h)
            self.assertIsInstance(p["reference_hotel_cap"],int)
            self.assertNotIn("price",p)
            self.assertTrue(p["hotel_quality_url"].startswith("https://"))
    def test_season_reference_and_precise_region(self):
        for r in evidence.RECORDS:
            p={"name":r["names"][0],"query_city":r["regions"][0],"lng":88,"lat":44}
            self.assertEqual(place_sources.price(p,"乌鲁木齐市","2027-09-05"),r)
            self.assertIsNone(place_sources.price(dict(p,query_city="深圳"),"深圳","2027-09-05"))
            self.assertTrue(r["source_checked_at"]=="2027-01-01")
            if r.get("file"):
                u,meta=place_sources.image(p,"乌鲁木齐市")
                self.assertTrue(pdf_export._fetch_photo(u))
                self.assertIn("CC",meta["credit"])
    def test_future_season_search_and_known_destination_alias(self):
        q=place_sources.search_names(["富蕴县","伊宁市","新源县","克拉玛依市"],"2027-09-05")
        self.assertIn(("富蕴县","可可托海景区"),q)
        self.assertIn(("伊宁市","汉家公主纪念馆"),q)
        self.assertIn(("新源县","那拉提草原"),q)
        self.assertIn(("克拉玛依市","独山子大峡谷"),q)
        for name,city in [("可可托海风景区","富蕴县"),("六星街","伊宁市"),("汉家公主纪念馆","伊宁市"),("可可苏里景区","富蕴县")]:
            self.assertEqual(destinations.extract("",name,"乌鲁木齐市")[0]["city"],city)
    def test_regional_model_label_must_be_exact_unambiguous(self):
        from travel_agent.agent import TravelAgent
        a=TravelAgent(publication=True)
        poi=dict(name="喀纳斯湖边观景台",type="景点",query_city="布尔津县",lng=87.031,lat=48.7)
        a._poi_candidates=lambda:[("景点",poi)]
        it={"type":"attraction","name":"布尔津县·喀纳斯湖边观景台"}
        plan={"days":[{"items":[it]}]}
        a._normalize_publication_venues(plan,{"city":"乌鲁木齐市"})
        self.assertEqual(it["name"],poi["name"])
        self.assertEqual(it["lng"],poi["lng"])
        it={"type":"attraction","name":"克拉玛依市·喀纳斯湖边观景台"}
        a._normalize_publication_venues({"days":[{"items":[it]}]},{"city":"乌鲁木齐市"})
        self.assertNotIn("lng",it)
        a._poi_candidates=lambda:[("景点",poi),("景点",dict(poi,lng=87.1))]
        it={"type":"attraction","name":"布尔津县·喀纳斯湖边观景台"}
        a._normalize_publication_venues({"days":[{"items":[it]}]},{"city":"乌鲁木齐市"})
        self.assertNotIn("lng",it)
    def test_negated_destination_does_not_leak(self):
        for req,expected in [
            ("想去天山天池，禁止硬塞城市公园",["天山天池"]),
            ("想去天山天池、不要去红山公园、再去吐鲁番",["天山天池","吐鲁番"]),
            ("想去天山天池、吐鲁番，不要去红山公园、人民公园",["天山天池","吐鲁番"]),
            ("想去红山公园，但是不要去红山公园",[])]:
            self.assertEqual([x["name"] for x in destinations.extract(req,"","乌鲁木齐市")],expected)
        self.assertEqual([x["name"] for x in destinations.extract("禁止去红山公园","天山天池、红山公园","乌鲁木齐市",explicit_only=True)],["天山天池"])
        from travel_agent import validator
        self.assertFalse(validator.required_place({"name":"红山公园","type":"attraction"},{"must_do":"天山天池、不要去红山公园"}))
    def test_new_affirmative_heading_ends_negative_context(self):
        must="可可托海景区、可可托海国家矿山公园、五彩滩、乌伦古湖黄金海岸景区"
        req="酒店干净，避免重复景点、同一照片、无可靠来源或价格的地点。必须景点："+must+"。出发当天只取车休息。"
        actual=destinations.extract(req,must,"乌鲁木齐市",explicit_only=True)
        self.assertEqual([x["name"] for x in actual],must.split("、"))
        self.assertEqual([x["name"] for x in destinations.extract("想去天池，禁止去红山公园；必须景点：五彩滩、喀纳斯","","乌鲁木齐市")],["天池","五彩滩","喀纳斯"])
    def test_roadtrip_hotel_must_not_use_distant_other_region(self):
        from travel_agent.agent import TravelAgent
        a=TravelAgent(publication=True)
        attr=dict(name="那拉提草原",type="景点",query_city="新源县",lng=84.0,lat=43.2)
        far=dict(name="奎屯酒店",type="酒店",query_city="奎屯市",lng=85,lat=44.4)
        near=dict(name="那拉提酒店",type="酒店",query_city="新源县",lng=84.01,lat=43.21)
        meal=dict(name="当地餐厅",type="餐厅",query_city="新源县",lng=84.02,lat=43.2)
        a._attraction_pool=lambda:[attr]
        c=dict(city="乌鲁木齐市",local_self_drive=True,hotel_requirements=["卫生"],
               start_date="2027-09-05",days=2,hotel_style="品质酒店")
        def plan():
            return dict(days=[dict(date="2027-09-05",items=[
                dict(attr,type="attraction",start="09:00",end="11:00"),
                dict(meal,type="food",start="12:00",end="13:00"),
                dict(far,type="hotel",start="19:30",end="20:00")]),
                dict(date="2027-09-06",items=[dict(meal,type="food",start="12:00",end="13:00")])])
        a._poi_candidates=lambda:[("景点",attr),("美食",meal),("酒店",far)]
        p=plan(); issues=a._select_venues(p,c)
        self.assertTrue(any("异地" in i for i in issues))
        self.assertNotIn("lng",p["days"][0]["items"][-1])
        a._poi_candidates=lambda:[("景点",attr),("美食",meal),("酒店",far),("酒店",near)]
        p=plan();a._select_venues(p,c)
        self.assertEqual(p["days"][0]["items"][-1]["name"],near["name"])
    def test_reference_cap_visible_to_traveler(self):
        from travel_agent import journal,preparation
        item=dict(cost=650,cost_basis="estimated",reference_budget_cap=True)
        self.assertEqual(journal.price(item),"¥650 · 预算上限")
        self.assertIn("非房价或库存",preparation._price([item]))
    def test_different_hotel_region_or_facility_rejected(self):
        h=evidence.HOTELS[0]
        for p in [dict(name=h["name"],address=h["address"],query_city="奎屯市"),
                  dict(name=h["name"]+"充电站",address=h["address"]),
                  dict(name=h["name"],address=h["address"],type="餐饮")]:
            self.assertIsNone(roadtrip_sources.match(p))
        from travel_agent import publication_inventory
        from datetime import date,timedelta
        when=(date.today()+timedelta(days=200)).isoformat()
        p=dict(name=h["name"],lng=81,lat=44,reference_hotel_cap=h["cap"])
        self.assertIn("参考预算/非库存",publication_inventory.quote_label(p,{publication_inventory.key(p):{when:500}}))
        self.assertEqual(place_sources.search_names(["富蕴县"],"invalid"),[])
if __name__=="__main__": unittest.main()
