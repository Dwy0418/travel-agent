from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import agent, publication_inventory as inv, tools

def place(name,x=87.6,y=43.8,city="乌鲁木齐市",kind="景点",**extra):
    return dict(name=name,lng=x,lat=y,query_city=city,type=kind,address="实际道路",**extra)

class NearbyMealRecovery(TestCase):
    def setup_agent(self):
        a=agent.TravelAgent(publication=True); a.state={"tool_results_cache":{},"prefetch":{"pois":{}}}
        return a

    def test_support_needs_price_and_photo(self):
        self.assertEqual(inv.qualified_meal_count({("a",1,1):"photo"},{("a",2,2):20}),0)
        self.assertEqual(inv.qualified_meal_count({("a",1,1):"photo"},{("a",1,1):20}),1)

    def test_one_bounded_search_per_distinct_actual_anchor_and_radius_guard(self):
        a=self.setup_agent()
        c={"city":"乌鲁木齐市","days":2,"complete_meals":True,"visit_targets":[]}
        near=place("抓饭",87.601,kind="餐饮服务;快餐厅",cost=30,price_source="高德地点搜索",photos=["photo"])
        tea=place("霸王茶姬",87.601,kind="餐饮服务",cost=15)
        cheese=place("新疆鲜奶酪店",87.601,kind="餐饮服务",cost=20)
        far=place("远方餐厅",87.8,kind="餐饮服务",cost=12)
        wrong=place("异地餐厅",87.601,city="吐鲁番市",kind="餐饮服务",cost=12)
        anchors=[place("博物馆"),place("博物馆西门",87.6002),place("红山公园",87.65)]
        unknown=("乌鲁木齐市","food",near["name"],near["lng"],near["lat"],None,None,2,1)
        a.state["price_cache"]={unknown:((None,"未查得"),{})}
        calls=[]
        def search(city,keyword,count,center=None,radius_m=None):
            calls.append((city,keyword,count,center,radius_m))
            return dict(success=True,map_provider="amap",pois=[near,tea,far,wrong,cheese])
        def inventory(engine,cons,hotel_rates):
            self.assertEqual([p["name"] for _,p in engine._poi_candidates()],["抓饭"])
            self.assertNotIn(unknown,engine.state["price_cache"])
            return {inv.key(near):"photo"},{inv.key(near):60}
        with patch.object(a,"_attraction_pool",return_value=anchors),patch.object(tools,"search_poi",side_effect=search),patch.object(inv,"venue_inventory",side_effect=inventory):
            photos,rates=inv.recover_meal_inventory(a,c,{},{},{})
            self.assertEqual(inv.qualified_meal_count(photos,rates),1)
            self.assertEqual(len(calls),2)
            self.assertEqual({x[-1] for x in calls},{1800})
            self.assertEqual(a.state["meal_recovery_report"]["before"],0)
            self.assertEqual(a.state["meal_recovery_report"]["after"],1)
            saved=a.state["prefetch"]["pois"]["美食"][0]
            self.assertEqual(saved["nearby_anchor"],"博物馆")
            self.assertLess(saved["nearby_distance_m"],1800)
            inv.recover_meal_inventory(a,c,{},photos,rates)
            self.assertEqual(len(calls),2)
        a.state["publication_photos"]=photos; a.state["publication_food_rates"]=rates
        self.assertEqual(inv.meal_evidence_blocker(a,c),"")

    def test_no_inventory_after_bounded_recovery_blocks_before_model(self):
        a=self.setup_agent()
        c={"city":"乌鲁木齐市","days":1,"complete_meals":True,"request":"本地旅行"}
        a.state["user_constraints"]=c
        with patch.object(a,"_attraction_pool",return_value=[place("博物馆")]),patch.object(a,"_hotel_pool",return_value=[]),patch.object(inv,"ensure_primary_catalog",return_value=0),patch.object(inv,"localize_hotels",return_value=0),patch.object(inv,"hotel_calendar",return_value={}),patch.object(inv,"venue_inventory",return_value=({},{})),patch.object(tools,"search_poi",return_value={"success":False}),patch.object(a,"_call_llm") as model:
            with self.assertRaisesRegex(agent.AgentError,"仍未找到同时具备"):
                a._plan_loop(c,0)
            model.assert_not_called()
        self.assertEqual(a.state["meal_recovery_report"]["anchors"],1)
        self.assertEqual(a.state["meal_recovery_report"]["after"],0)

    def test_roadtrip_or_complete_evidence_unchanged(self):
        a=self.setup_agent()
        p={("餐厅",1,2):"photo"};r={("餐厅",1,2):50}
        with patch.object(tools,"search_poi") as query:
            self.assertEqual(inv.recover_meal_inventory(a,{"days":1}, {},p,r),(p,r))
            self.assertEqual(inv.recover_meal_inventory(a,{"days":8,"local_self_drive":True},{},{},{}),({},{}) )
            query.assert_not_called()
        self.assertEqual(inv.meal_evidence_blocker(a,{"local_self_drive":True}),"")

    def test_short_geographic_coverage_recovers_even_with_citywide_stock(self):
        a=self.setup_agent()
        c={"city":"乌鲁木齐市","days":1,"complete_meals":True,"max_daily_hours":7,"visit_targets":[]}
        near=place("附近正餐",87.601,kind="餐饮服务",cost=50,photos=["photo"],price_source="高德地点搜索")
        first=("远区一",87.65,43.8);second=("远区二",87.651,43.8)
        photos={first:"x",second:"y"};rates={first:50,second:50}
        with patch.object(a,"_attraction_pool",return_value=[place("必游馆")]),patch.object(tools,"search_poi",return_value={"success":True,"pois":[near]}) as query,patch.object(inv,"venue_inventory",return_value=({**photos,inv.key(near):"image"},{**rates,inv.key(near):100})):
            p,r=inv.recover_meal_inventory(a,c,{},photos,rates)
        query.assert_called_once()
        self.assertEqual(inv.qualified_meal_count(p,r),3)
        self.assertEqual(a.state["meal_recovery_report"]["before"],2)
