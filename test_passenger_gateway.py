from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
import os
import tempfile
from travel_agent import passenger_gateway as p, airport_gateway as g,navigation,journal
from test_airport_gateway import fixture,evidence

class PassengerGateway(TestCase):
    def test_old_route_cache_without_fare_is_refreshed_once(self):
        a=(87.480323,43.918238);b=(87.526912,43.937515)
        route=dict(success=True,map_provider='amap',mode='driving',distance_m=5500,
                   duration_sec=600,cost_yuan=25,estimated=False,
                   map_attempts=[{'provider':'amap','ok':True}])
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp}):
            self.assertTrue(g.remember_measured_route(a,b,{k:v for k,v in route.items() if k!='cost_yuan'}))
            calls=[]
            def refresh(*_):
                calls.append(True);return route
            fresh=g.measure_domestic(a,b,refresh,require_fare=True)
            self.assertEqual(len(calls),1)
            self.assertEqual(fresh['cost_yuan'],25)
            cached=g.measure_domestic(a,b,lambda *_:self.fail('fresh fare should be cached'),require_fare=True)
            self.assertTrue(cached['cached_reference'])
            self.assertEqual(cached['cost_yuan'],25)

    def fixture(self):
        plan,c=fixture();c.update(local_self_drive=False,rental_daily_cap=0,_passenger_gateway_v1=True,max_daily_hours=8)
        for d in plan['days']:
            d['items']=[x for x in d['items'] if not x.get('roadtrip_rental') and not x.get('roadtrip_anchor')]
            for x in d['items']:
                if x.get('long_haul'):x.update(long_haul_mode='flight',transport='flight',price_url='https://example.com/reference-fare',schedule_url='https://example.com/reference-schedule')
        return plan,c
    def measure(self,a,b):return dict(success=True,mode='driving',distance_m=5500,duration_sec=600,cost_yuan=13,map_provider='amap',estimated=False)
    def test_ordinary_flight_buffers_exact_points_and_budget(self):
        plan,c=self.fixture();before=deepcopy(plan);result=p.install(plan,c,self.measure,evidence());self.assertEqual(plan,before);self.assertFalse(p.audit(result,c));self.assertFalse(g.audit(result,c));self.assertEqual(p.install(result,c,self.measure,evidence()),result)
        rows={x['gateway_action']:x for d in result['days'] for x in d['items'] if x.get('gateway_action')};self.assertEqual(set(rows),set(p.ACTIONS));self.assertEqual(rows['arrival_luggage']['end'],'16:00');self.assertEqual(rows['drive_to_stay']['end'],'16:25');self.assertEqual(rows['drive_to_airport']['end'],'14:35');self.assertEqual(rows['checkin']['end'],'16:05');self.assertEqual(sum(rows[k]['cost'] for k in ('drive_to_stay','drive_to_airport')),26);self.assertFalse(any(x.get('reserved') for x in rows.values()))
        self.assertTrue(result['airport_gateway']['passenger_reference']);self.assertNotIn('租车',rows['drive_to_stay']['note']);self.assertIn('不代叫车',rows['drive_to_stay']['note'])
        r={'release_checked':True,'constraints':c,'itinerary':result};d=result['days'][0]['items'];i=d.index(rows['drive_to_stay']);n=navigation.links_for(r,0,i);self.assertTrue(n['links']);self.assertNotIn('租车',n['note'])
    def test_missing_source_late_venue_and_prohibited_car_refuse(self):
        plan,c=self.fixture();invalid=deepcopy(plan);go=next(x for x in invalid['days'][0]['items'] if x.get('long_haul'));go.pop('schedule_url')
        with self.assertRaises(g.GatewayConflict):p.install(invalid,c,self.measure,evidence())
        invalid=deepcopy(plan);hotel=next(x for x in invalid['days'][0]['items'] if x['type']=='hotel');hotel['start']='16:10';hotel['end']='16:40'
        with self.assertRaises(g.GatewayConflict):p.install(invalid,c,self.measure,evidence())
        with self.assertRaises(g.GatewayConflict):p.install(plan,{**c,'request':'不打车'},self.measure,evidence())
        with self.assertRaises(g.GatewayConflict):p.install(plan,{**c,'request':'全程步行'},lambda *_:self.fail('should not query'),evidence())
        with self.assertRaises(g.GatewayConflict):p.install(plan,c,lambda *a:{**self.measure(*a),'cost_yuan':None},evidence())
    def test_flexible_first_venue_moves_after_measured_gateway_but_fixed_hotel_stays(self):
        plan,c=self.fixture();first=plan['days'][0]['items'];hotel=next(x for x in first if x['type']=='hotel')
        venue=dict(type='attraction',name='独立展馆',start='15:55',end='16:55',lng=87.52,lat=43.93,open_time='09:00-20:00',cost=0,cost_basis='free')
        hotel.update(route_minutes=10,route={'from':venue['name'],'minutes':10,'mode':'driving','distance_m':1000})
        first.insert(1,venue);c['must_do']=['独立展馆'];out=p.install(plan,c,self.measure,evidence());items=out['days'][0]['items'];new=next(x for x in items if x.get('name')==venue['name']);self.assertEqual(new['start'],'16:25');self.assertEqual(new['end'],'17:25');self.assertEqual(next(x for x in items if x['type']=='hotel')['start'],'19:20');self.assertFalse(p.audit(out,c));self.assertEqual(venue['start'],'15:55')

    def test_departure_day_meal_can_finish_early_for_measured_airport_access(self):
        plan,c=self.fixture()
        meal=dict(type='food',name='有地址的午餐店',start='12:00',end='14:00',lng=87.52,lat=43.93,cost=90)
        plan['days'][-1]['items'].insert(0,meal)
        def slow_route(a,b):
            return {**self.measure(a,b),'duration_sec':3000}
        out=p.install(plan,c,slow_route,evidence())
        dinner=next(x for x in out['days'][-1]['items'] if x.get('name')==meal['name'])
        self.assertEqual(dinner['start'],'12:00')
        self.assertEqual(dinner['end'],'13:30')
        self.assertEqual(meal['end'],'14:00')
        self.assertFalse(p.audit(out,c))

    def test_departure_day_rest_moves_earlier_without_losing_duration(self):
        plan,c=self.fixture()
        original=next(x for x in plan['days'][-1]['items'] if x['type']=='rest')
        original.update(start='12:00',end='14:00')
        def measured(a,b):return {**self.measure(a,b),'duration_sec':1880}
        out=p.install(plan,c,measured,evidence())
        rows={x['gateway_action']:x for d in out['days'] for x in d['items'] if x.get('gateway_action')}
        rest=next(x for x in out['days'][-1]['items'] if x['type']=='rest')
        self.assertEqual(rest['end'],rows['drive_to_airport']['start'])
        self.assertEqual(g._clock(rest['end'])-g._clock(rest['start']),120)
        self.assertGreaterEqual(g._clock(rest['start']),690)
        self.assertEqual(original['start'],'12:00')
        self.assertFalse(p.audit(out,c))

    def test_departure_day_repeated_lunch_keeps_one_open_restaurant(self):
        plan,c=self.fixture()
        items=plan['days'][-1]['items']
        for name,start,end,hours in (
            ('营业前的店','10:00','11:00','11:00-19:30'),
            ('第一家可用店','11:13','12:00','11:00-23:00'),
            ('返程前的店','12:22','13:00','11:00-23:00')):
            items.insert(0,dict(type='food',name=name,start=start,end=end,
                                open_time=hours,note='午餐',lng=87.52,lat=43.93,cost=90))
        out=p.install(plan,c,self.measure,evidence())
        lunches=[x for x in out['days'][-1]['items'] if x.get('type')=='food']
        self.assertEqual([x['name'] for x in lunches],['返程前的店'])
        self.assertEqual(len([x for x in plan['days'][-1]['items'] if x.get('type')=='food']),3)
        self.assertFalse(p.audit(out,c))

    def test_tampering_and_legacy_scope(self):
        plan,c=self.fixture();result=p.install(plan,c,self.measure,evidence())
        for change in ('cost','point','checkin','reserve'):
            x=deepcopy(result);rows={i['gateway_action']:i for d in x['days'] for i in d['items'] if i.get('gateway_action')}
            if change=='cost':rows['drive_to_airport']['cost']=0
            elif change=='point':rows['drive_to_stay']['gateway_route']['origin']['lng']+=.01
            elif change=='checkin':rows['checkin']['start']='15:05'
            else:rows['checkin']['reserved']=True
            self.assertTrue(p.audit(x,c),change)
        legacy={k:v for k,v in c.items() if k!='_passenger_gateway_v1'};self.assertEqual(p.audit(plan,legacy),[]);self.assertFalse(p.required(plan,{**c,'city':'北京'}));self.assertFalse(p.required(plan,{**c,'local_self_drive':True}))

    def test_explicit_reference_only_with_group_cap_and_route_scope(self):
        from datetime import date,timedelta
        from travel_agent import flight_sources
        from test_first_use_wind import companion
        c=dict(_publication=True,origin="深圳市",city="乌鲁木齐市",start_date=str(date.today()+timedelta(days=20)),days=4,people=2,budget=8000,transport_mode="flight",flight_reference_only=True,flight_budget_cap=4000,local_self_drive=False)
        self.assertFalse(flight_sources.reference_issue(c))
        from travel_agent import agent
        constraints=agent.build_constraints({**c,"confirmed":True});constraints["_publication"]=True
        prompt=agent.constraint_lines(constraints);self.assertIn("17:00",prompt);self.assertIn("13:35",prompt);self.assertIn("实际地图路线",prompt)
        legs=flight_sources.roundtrip(c);self.assertTrue(all(x["future_reference"] for x in legs));self.assertEqual(sum(x["budget"]*2 for x in legs),4000)
        self.assertIsNone(flight_sources.roundtrip({**c,"flight_reference_only":False}))
        self.assertIsNone(flight_sources.roundtrip({**c,"flight_budget_cap":8000}))
        self.assertIsNone(flight_sources.roundtrip({**c,"city":"北京市"}))
        w=companion();form={**c,"idea":"深圳往返乌鲁木齐四天两人普通飞机旅行","rooms":1}
        self.assertEqual(w.handle("validate",form),{"ready":True});self.assertTrue(w.payload(form)["flight_reference_only"]);self.assertEqual(w.payload(form)["flight_budget_cap"],4000)
        self.assertIn("预算",w.handle("validate",{**form,"flight_budget_cap":0})["error"])
        self.assertIn("航线",w.handle("validate",{**form,"city":"北京市","idea":"深圳往返北京四天两人飞机旅行"})["error"])
