import time
from unittest import TestCase
from unittest.mock import patch
from travel_agent import agent, publication_inventory as inv, tools, roadtrip_sources


class ZeroNight(TestCase):
    def test_preflight_does_not_search_hotels_in_primary_or_extra_city(self):
        for days in (1,2):
            a=agent.TravelAgent(publication=False)
            a.state={'tool_results_cache':{},'trace':[]}
            c={'city':'乌鲁木齐市','days':days,'start_date':'2027-09-01','visit_targets':[],
               'route_regions':['吐鲁番市'],'hotel_requirements':'干净、停车方便',
               'local_self_drive':days==1,'request':''}
            recorded=[]
            def results(tasks,**kw):
                for name,args in tasks:
                    recorded.append((name,args['city'],args['keyword']))
                    yield name,args,{'success':True,'pois':[]}
            with patch.object(a,'_prefetch_results',side_effect=results),patch.object(roadtrip_sources,'requested') as request,patch.object(tools,'search_poi') as external:
                a._prefetch(c)
                request.assert_not_called();external.assert_not_called()
            hotels={(city,word) for _,city,word in recorded if word=='酒店'}
            self.assertEqual(hotels,set() if days==1 else {('乌鲁木齐市','酒店'),('吐鲁番市','酒店')})
            self.assertTrue(any(word=='美食' for _,_,word in recorded))
            self.assertTrue(any(word=='景点' for _,_,word in recorded))

    def test_formal_evidence_phase_skips_only_zero_night_hotel_services(self):
        for days in (1,2):
            a=agent.TravelAgent(publication=True);a.state={'trace':[],'tool_results_cache':{},'user_constraints':{'days':days}}
            c={'city':'乌鲁木齐市','days':days,'start_date':'2027-09-01'}
            rates={('真实酒店',1,2):{'2027-09-01':300}}
            with patch.object(inv,'ensure_primary_catalog',return_value=1) as catalog,patch.object(inv,'localize_hotels',return_value=1) as localize,patch.object(inv,'hotel_calendar',return_value=rates) as quote,patch.object(inv,'has_base_quotes',return_value=True),patch.object(inv,'venue_inventory',return_value=({},{})) as meals,patch.object(inv,'recover_meal_inventory',return_value=({},{})),patch.object(inv,'meal_evidence_blocker',return_value='验收前的测试边界'),patch.object(a,'_call_llm') as model:
                with self.assertRaisesRegex(agent.AgentError,'验收前的测试边界'):a._plan_loop(c,time.time())
                model.assert_not_called()
                self.assertEqual(catalog.call_count,days-1);self.assertEqual(localize.call_count,days-1);self.assertEqual(quote.call_count,days-1)
                meals.assert_called_once_with(a,c,{} if days==1 else rates)
            self.assertEqual(a.state['publication_hotel_rates'],{} if days==1 else rates)

    def test_empty_calendar_never_prices_and_prompt_keeps_fixed_place(self):
        with patch.object(inv.pricing,'apply') as quote:
            self.assertEqual(inv.hotel_calendar([dict(name='酒店',hotel_key='123',lng=1,lat=2)],{'days':1,'start_date':'2027-09-01'},{}),{})
            quote.assert_not_called()
        c=agent.build_constraints(dict(city='乌鲁木齐市',origin='乌鲁木齐市',days=1,confirmed=True,hotel_requirements='干净',budget=600,people=1))
        text=agent.constraint_lines(c)
        self.assertIn('没有过夜住宿',text)
        self.assertIn('已经固定的地点或预约仍需保留',text)
        self.assertNotIn('住宿硬要求',text)
        c['days']=2;self.assertIn('住宿硬要求',agent.constraint_lines(c))

    def test_single_day_removes_only_unrequested_room_night(self):
        a=agent.TravelAgent(publication=False);a.state={}
        c=agent.build_constraints(dict(city="乌鲁木齐市",origin="乌鲁木齐市",days=1,confirmed=True,budget=600,people=1,must_do="指定酒店"))
        c["complete_meals"]=False
        items=[dict(type="food",name="午餐",start="12:00",end="13:00"),dict(type="hotel",name="虚构过夜酒店",start="19:00",end="19:30"),
               dict(type="hotel",name="固定预约酒店",start="15:00",end="15:30",reserved=True),dict(type="hotel",name="指定酒店",start="16:00",end="16:30")]
        with patch.object(a,"_poi_candidates",return_value=[]),patch.object(a,"_attraction_pool",return_value=[]):
            a._select_venues({"days":[{"items":items}]},c)
        self.assertEqual({x["name"] for x in items if x["type"]=="hotel"},{"固定预约酒店","指定酒店"})
