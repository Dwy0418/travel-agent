from unittest import TestCase
from travel_agent import confirmed_stay as stay

class ConfirmedStay(TestCase):
    def setUp(self):
        self.c=dict(confirmed_hotel=True,confirmed_hotel_name="测试酒店（东山店）",
                    confirmed_hotel_address="东山大道8号",confirmed_hotel_nightly=480.5,
                    city="梅州市",origin="梅州市",local_only=True,days=3,start_date="2027-01-09",
                    budget=3000,people=2,rooms=1)
        self.p=dict(name="测试酒店(东山店)",address="梅州市梅江区东山大道8号",query_city="梅州市",type="住宿服务;宾馆酒店",lng=116.1,lat=24.3)

    def test_exact_branch_and_user_amount_only(self):
        self.assertEqual(stay.scope_issue(self.c),"")
        self.assertTrue(stay.matches(self.p,self.c))
        self.assertEqual(stay.price(self.p,self.c,"2027-01-09"),480.5)
        self.assertEqual(stay.price(self.p,self.c,"2027-01-10"),480.5)
        self.assertIsNone(stay.price(self.p,self.c,"2027-01-11"))
        for altered in (dict(address="东山大道18号"),dict(name="测试酒店(西山店)"),dict(query_city="深圳市"),dict(type="餐饮"),dict(lng=float("nan"))):
            self.assertFalse(stay.matches({**self.p,**altered},self.c))
        self.assertIsNone(stay.choose([self.p,dict(self.p,lng=116.3)],self.c))

    def test_scope_refuses_no_nights_cross_city_and_budget(self):
        for changes in (dict(days=1),dict(local_self_drive=True),dict(confirmed_hotel_nightly=0),
                        dict(confirmed_hotel_nightly=1500),dict(budget_hard_cap=900),
                        dict(confirmed_hotel_nightly=500.12),dict(confirmed_hotel_nightly=True),
                        dict(confirmed_hotel_address="梅州"),dict(route_regions=["深圳市"])):
            with self.subTest(changes=changes):self.assertTrue(stay.scope_issue({**self.c,**changes}))
        self.assertEqual(stay.scope_issue(dict(self.c,confirmed_hotel=False)),"")

    def test_pricing_uses_group_amount_once_per_night_without_provider(self):
        from unittest.mock import patch
        from travel_agent import pricing, journal, tools, agent
        poi=dict(self.p,confirmed_stay_map_provider="amap")
        fixed=dict(poi,type="hotel",locked=True,start="19:30",end="20:00")
        r={"constraints":dict(self.c,rooms=2),"itinerary":{"days":[{"date":"2027-01-09","items":[dict(fixed)]},{"date":"2027-01-10","items":[dict(fixed)]},{"date":"2027-01-11","items":[]}]}}
        with patch.object(pricing,"_quote") as provider:
            pricing.apply(r["itinerary"],r["constraints"],[("酒店",poi)])
            provider.assert_not_called()
        self.assertEqual(tools.summarize_cost(r["itinerary"])["total"],961)
        self.assertEqual(stay.audit(r),[])
        item=r["itinerary"]["days"][0]["items"][0]
        self.assertIn("本人确认房费",journal.price(item))
        item["cost"]=5
        self.assertTrue(stay.audit(r))

    def test_locked_map_hotel_replaces_model_suggestion(self):
        from unittest.mock import patch
        from travel_agent import agent,pricing
        a=agent.TravelAgent(publication=True)
        poi=dict(self.p,confirmed_stay_map_provider="amap");wrong=dict(poi,name="其他旅馆",lng=116.11)
        a.state={"confirmed_hotel_poi":poi,"publication_hotel_rates":{}}
        c=dict(self.c,request="",self_arranged_meals=False)
        plan={"days":[{"date":when,"items":[dict(wrong,type="hotel",start="19:30",end="20:00")]} for when in stay.nights(c)] + [{"date":"2027-01-11","items":[]}]}
        with patch.object(a,"_poi_candidates",return_value=[("酒店",wrong),("酒店",poi)]),patch.object(a,"_attraction_pool",return_value=[]),patch.object(pricing,"compare_hotels") as comparison:
            a._select_venues(plan,c)
            comparison.assert_not_called()
        for day in plan["days"][:-1]:
            item=next(x for x in day["items"] if x["type"]=="hotel")
            self.assertEqual(item["name"],poi["name"])
            self.assertTrue(item["locked"])
            self.assertEqual(item["confirmed_stay_map_provider"],"amap")

    def test_wind_payload_explicit_no_default_confirmation(self):
        from test_first_use_wind import companion
        wind=companion()
        from datetime import date,timedelta
        raw={**self.c,"idea":"梅州市同城休闲游","transport_mode":"auto","budget_custom":True,"start_date":str(date.today()+timedelta(days=20))}
        data=wind.payload(raw)
        self.assertTrue(data["confirmed_hotel"])
        self.assertEqual(data["confirmed_hotel_nightly"],480.5)
        with self.assertRaises(wind.FormIssue):
            wind.payload(dict(raw,confirmed_hotel_address=""))
        self.assertFalse(wind.payload(dict(raw,confirmed_hotel=False))["confirmed_hotel"])

    def test_certified_source_and_preparation_have_distinct_user_label(self):
        from test_verified_swap import base
        from travel_agent import journal,preparation
        from test_first_use_wind import companion
        r=base();c=r["constraints"]
        day=r["itinerary"]["days"][0]
        hotel=next(x for x in day["items"] if x["type"]=="hotel")
        hotel.update(address="东山大道8号",query_city=c["city"])
        c.update(confirmed_hotel=True,confirmed_hotel_name=hotel["name"],
                 confirmed_hotel_address=hotel["address"],confirmed_hotel_nightly=hotel["cost"],
                 local_only=True,origin=c["city"])
        hotel.update(user_confirmed_hotel=True,confirmed_stay_map_provider="amap",cost_basis="user_confirmed",locked=True,note=stay.NOTICE)
        self.assertEqual(stay.audit(r),[])
        self.assertIn("本人确认金额",preparation._price([hotel]))
        wind=companion();row=next(x for x in wind.present(r)["days"][0]["items"] if x["type"]=="hotel")
        self.assertEqual(row["source_price"]["label"],"本人确认房费")
        hotel["confirmed_stay_map_provider"]="estimated"
        self.assertTrue(any("本人确认金额" in s for s in journal.release_problems(r)))
