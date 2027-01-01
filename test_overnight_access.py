from copy import deepcopy
from unittest import TestCase
from travel_agent import overnight_access,journal,active_schedule,navigation,execution,validator,tools
from test_verified_swap import base


class OvernightAccess(TestCase):
    def result(self):
        r=base();r['constraints'].update(_overnight_access_v1=True,max_daily_hours=8,daily_hours=8,coordinate_system='GCJ-02');days=r['itinerary']['days']
        for d in days:
            for x in d['items']:
                if x.get('lng') is not None:x['coordinate_system']='GCJ-02';x['address']=x.get('address') or '合成地址'
        a=next(x for x in days[0]['items'] if x['type']=='hotel');b=days[1]['items'][0];b['lng']=a['lng']+.01;b['lat']=a['lat']
        return r

    def attach(self,r):
        ds=r['itinerary']['days'];a,b=overnight_access.anchors(ds[0],ds[1],r['constraints']);self.assertNotEqual((a['lng'],a['lat']),(b['lng'],b['lat']))
        b['route']=dict(mode='driving',minutes=10,distance_m=1000,provider='amap',overnight_access=True,from_previous_night=True,depart_at='09:50',origin_lng=a['lng'],origin_lat=a['lat'],dest_lng=b['lng'],dest_lat=b['lat']);b['route']['from']=a['name'];b['route_minutes']=10;b['transport']='driving';return a,b

    def test_new_plan_requires_exact_hotel_route_legacy_keeps_old_original(self):
        r=self.result();r['constraints'].pop('_overnight_access_v1');self.assertFalse(journal.release_problems(r));r['constraints']['_overnight_access_v1']=True;self.assertTrue(any('前夜住宿→首站缺少' in x for x in journal.release_problems(r)))
        a,b=self.attach(r);self.assertFalse(journal.release_problems(r));self.assertFalse(overnight_access.audit(r));self.assertTrue(any(x['kind']=='route' for x in navigation.links_for(r,1,0)['links']))
        before=deepcopy(r);b['route']['origin_lng']+=.001;self.assertTrue(overnight_access.audit(r));r=deepcopy(before);r['itinerary']['days'][1]['items'][0]['route']['from']='错误酒店';self.assertTrue(overnight_access.audit(r))
        r=deepcopy(before);r['itinerary']['days'][1]['items'][0]['route']['depart_at']='09:55';self.assertTrue(overnight_access.audit(r));self.assertNotIn('overnight_access',r['itinerary']['days'][0]['items'][0].get('route',{}))

    def test_daily_span_includes_actual_hotel_departure_and_retime(self):
        r=self.result();self.attach(r);c=r['constraints'];d=r['itinerary']['days'][1];self.assertFalse(active_schedule.audit_day(d,c,1,2));c['max_daily_hours']=7
        self.assertTrue(any('实际跨度' in x for x in active_schedule.audit_day(d,c,1,2)))
        c['max_daily_hours']=8
        p=execution.preview(r,2,0,'09:40',from_previous=True,prefer_early=True);new=execution.apply(r,p);nextday=new['itinerary']['days'][1];first=nextday['items'][0];self.assertEqual(first['route']['depart_at'],validator.fmt_hm(validator.parse_hm(first['start'])-10));self.assertFalse(overnight_access.audit(new));self.assertFalse(journal.release_problems(new));self.assertEqual(new['itinerary']['days'][0],r['itinerary']['days'][0])

    def test_no_guessed_route_for_non_same_city_or_same_exact_place(self):
        r=self.result();a,b=self.attach(r);b['query_city']='深圳市';self.assertIsNone(overnight_access.anchors(r['itinerary']['days'][0],r['itinerary']['days'][1],r['constraints']));b['query_city']=a.get('query_city') or r['constraints']['city'];b['lng']=a['lng'];b['lat']=a['lat'];self.assertIsNotNone(overnight_access.anchors(r['itinerary']['days'][0],r['itinerary']['days'][1],r['constraints']));b['name']=a['name'];b['address']=a['address'];self.assertIsNone(overnight_access.anchors(r['itinerary']['days'][0],r['itinerary']['days'][1],r['constraints']))

    def test_required_exact_model_duplicates_keep_one_per_day(self):
        a={'type':'attraction','name':'必去馆甲','lng':116.1,'lat':24.1,'query_city':'梅州市'};b={'type':'attraction','name':'必去馆乙','lng':116.2,'lat':24.2,'query_city':'梅州市'}
        c={'_publication':True,'city':'梅州市','must_do':'必去馆甲、必去馆乙','request':'两日轻松游览，必去两馆'}
        plan={'days':[{'day':1,'items':[deepcopy(a),deepcopy(b)]},{'day':2,'items':[deepcopy(a),deepcopy(b)]}]}
        self.assertEqual(validator.autofix_duplicates(plan,c),2);self.assertEqual([len(d['items']) for d in plan['days']],[1,1]);self.assertEqual({x['name'] for d in plan['days'] for x in d['items']},{'必去馆甲','必去馆乙'})
        for c2 in ({**c,'request':'第1天和第2天都要去必去馆甲'},{**c,'request':'两个馆重复参观两次'},{**c,'min_attractions_per_day':2}):
            plan={'days':[{'items':[deepcopy(a),deepcopy(b)]},{'items':[deepcopy(a),deepcopy(b)]}]};self.assertEqual(validator.autofix_duplicates(plan,c2),0)
        plan={'days':[{'items':[deepcopy(a),deepcopy(b)]},{'items':[dict(a,locked=True),dict(b,reserved=True)]}]};self.assertEqual(validator.autofix_duplicates(plan,c),0)
        plan={'days':[{'items':[deepcopy(a),deepcopy(b)]},{'items':[dict(a,lng=116.3),dict(b,lng=116.4)]}]};self.assertEqual(validator.autofix_duplicates(plan,c),0)

    def test_exact_required_parent_canonicalizes_unrequested_subsite_only(self):
        from travel_agent import recovery
        c={'city':'乌鲁木齐市','must_do':'新疆维吾尔自治区博物馆、新疆国际大巴扎','request':'两日必去博物馆和大巴扎'}
        p={'name':'新疆维吾尔自治区博物馆','lng':87.58,'lat':43.8,'query_city':'乌鲁木齐市','address':'合成地址','open_time':'10:00-18:30'}
        x={'type':'attraction','name':'新疆维吾尔自治区博物馆-故宫厅','lng':87.59,'lat':43.81};plan={'days':[{'items':[x]}]}
        self.assertEqual(recovery.canonical_required_sights(plan,c,[p]),1);self.assertEqual(x['name'],p['name']);self.assertEqual(x['lng'],p['lng'])
        x['name']='新疆维吾尔自治区博物馆-故宫厅';c['request']='指定新疆维吾尔自治区博物馆-故宫厅';self.assertEqual(recovery.canonical_required_sights(plan,c,[p]),0)
