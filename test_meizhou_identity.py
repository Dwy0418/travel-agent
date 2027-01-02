"""Offline regression for the observed Meizhou publication failure."""
from datetime import date
import unittest
from unittest.mock import patch
from travel_agent import geo_map, destinations, place_sources, hotels, recovery, pricing, publication_inventory as inv, tools, agent, validator

class MeizhouIdentity(unittest.TestCase):
    def setUp(self):
        self.main=dict(name="广东中国客家博物馆主馆",address="东山大道2号",lng=116.12,lat=24.31,type="attraction",query_city="梅州市")
        self.branch=dict(self.main,name="中国客家博物馆-恩元第",address="东山小溪唇")
        self.target=dict(kind="sight",name="中国客家博物馆",city="梅州市")

    def test_main_is_not_heritage_branch(self):
        self.assertTrue(destinations.matches(self.target,self.main))
        self.assertFalse(destinations.matches(self.target,self.branch))
        self.assertFalse(geo_map.matches_sight("中国客家博物馆",dict(self.main,address="东山大道22号")))
        self.assertFalse(geo_map.matches_sight("中国客家博物馆",dict(self.main,query_city="深圳市")))
        self.assertTrue(geo_map.matches_sight("恩元第",self.branch))
        self.assertIsNone(place_sources.price(self.branch,"梅州市","2027-01-09"))
        self.assertEqual(place_sources.price(self.main,"梅州市","2027-01-09")["price"],0)
        c=dict(city="梅州市",visit_targets=[self.target],must_do="中国客家博物馆",_publication=True)
        self.assertFalse(validator.required_place(self.branch,c))
        self.assertTrue(validator.required_place(self.main,c))

    def test_replace_wrong_branch_only_if_parent_returned_by_map(self):
        plan={"days":[{"items":[dict(self.branch,journal_photo="https://example.invalid/child.jpg")]}]}
        c=dict(city="梅州市",start_date="2027-01-09",visit_targets=[self.target],request="想去中国客家博物馆")
        self.assertEqual(recovery.canonical_required_sights(plan,c,[self.branch]),0)
        self.assertEqual(recovery.canonical_required_sights(plan,c,[self.main]),1)
        self.assertEqual(plan["days"][0]["items"][0]["name"],self.main["name"])
        self.assertNotIn("journal_photo",plan["days"][0]["items"][0])

    def test_meizhou_directory_known_branch_address_join(self):
        key="g635520-d5545786"; name="Howard Johnson Changsheng Plaza Meizhou"
        row=dict(key=key,name=name,geo=dict(longitude=116.1,latitude=24.3))
        wrong=dict(name=name,address="其他大街",lng=116.1,lat=24.3)
        right=dict(wrong,name="梅州昌盛豪生大酒店",address="府前大道8号")
        with patch.object(hotels,"_catalog_rows",return_value=[row]) as rows,patch.object(hotels.osm_map,"wgs_to_gcj",side_effect=lambda x,y:(x,y)),patch.object(hotels,"wikidata") as fallback:
            extra=hotels.catalog("梅州市",(116.1,24.3),[wrong])
            self.assertEqual(extra[0]["hotel_key"],key)
            self.assertNotIn("hotel_key",wrong)
            self.assertEqual(rows.call_args.args[0],"g635520")
            fallback.assert_not_called()
            self.assertEqual(hotels.catalog("梅州市",(116.1,24.3),[right]),[])
            self.assertEqual(right["hotel_key"],key)

    def test_dated_quote_not_fabricated(self):
        p=dict(name="Howard Johnson Changsheng Plaza Meizhou",hotel_key="g635520-d5545786")
        result=dict(result=dict(chk_in="2027-01-09",chk_out="2027-01-10",currency="CNY",hotel_key=p["hotel_key"],adults=2,rooms=1,rates=[dict(name="synthetic fixture",rate=432)]))
        with patch.object(tools,"_get_json",return_value=result) as fetch:
            price,_=hotels._quote_live(p,date(2027,1,9),2,1)
            self.assertEqual(price,432)
            self.assertEqual(fetch.call_args.args[1]["chk_in"],"2027-01-09")
            result["result"]["chk_out"]="2027-01-11"
            self.assertIsNone(hotels._quote_live(p,date(2027,1,9),2,1)[0])
            result["result"]["chk_out"]="2027-01-10"
            result["result"]["rates"]=[]
            self.assertIsNone(hotels._quote_live(p,date(2027,1,9),2,1)[0])

    def test_soft_hotel_preference_does_not_disable_quote_filter(self):
        a=agent.TravelAgent(publication=True)
        unknown=dict(name="未知旅店",type="酒店",lng=116.1,lat=24.3,query_city="梅州市")
        offered=dict(unknown,name="有逐晚报价酒店",lng=116.11,hotel_key="g635520-d5545786")
        a.state={"publication_hotel_rates":{inv.key(offered):{"2027-01-09":432}}}
        c=dict(city="梅州市",days=2,start_date="2027-01-09",people=2,rooms=1,
               hotel_requirements="优先干净、环境舒适",self_arranged_meals=False,request="")
        plan={"days":[{"date":"2027-01-09","items":[dict(unknown,type="hotel",start="19:30",end="20:00")]},{"date":"2027-01-10","items":[]}]}
        with patch.object(a,"_poi_candidates",return_value=[("酒店",unknown),("酒店",offered)]),patch.object(a,"_attraction_pool",return_value=[]):
            a._select_venues(plan,c)
        self.assertEqual(next(it for it in plan["days"][0]["items"] if it["type"]=="hotel")["name"],offered["name"])
