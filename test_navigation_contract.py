from copy import deepcopy
from urllib.parse import parse_qs,urlparse
from unittest import TestCase

from travel_agent import navigation, airport_gateway
from test_airport_gateway import fixture,measure,evidence
from test_first_use_wind import companion
from app import _nav_anchor,_export_coord_points


def fields(u):return parse_qs(urlparse(u).query,keep_blank_values=True)


def leg_result():
    a=dict(type='attraction',name='准确博物馆',lng=87.58,lat=43.82,coordinate_system='GCJ-02',query_city='乌鲁木齐市',start='10:00',end='11:00',transport='driving')
    b=dict(type='food',name='实际门店',address='某路1号',lng=87.59,lat=43.825,coordinate_system='GCJ-02',query_city='乌鲁木齐市',start='12:00',end='13:00',transport='driving',route={'from':a['name'],'mode':'driving','minutes':6,'distance_m':842,'provider':'amap'})
    return dict(release_checked=True,constraints=dict(city='乌鲁木齐市',coordinate_system='GCJ-02'),itinerary={'days':[{'items':[a,b]}]})


class ExactMapContract(TestCase):
    def test_domestic_precise_marker_measured_leg_and_no_guessed_gps(self):
        r=leg_result();x=navigation.links_for(r,0,1);links={link['kind']:link for link in x['links']}
        marker=fields(links['marker']['url']);self.assertEqual(marker['position'],['87.590000,43.825000']);self.assertEqual(marker['coordinate'],['gaode'])
        route=fields(links['route']['url']);self.assertTrue(route['from'][0].startswith('87.580000,43.820000'));self.assertTrue(route['to'][0].startswith('87.590000,43.825000'));self.assertEqual(route['mode'],['car'])
        current=fields(links['current']['url']);self.assertEqual(current['from'],['']);self.assertIn('不代表实时交通',x['note']);self.assertIn('6 分钟',x['note'])
        first=navigation.links_for(r,0,0);self.assertNotIn('route',{v['kind'] for v in first['links']})
        row=companion().present(r)['days'][0]['items'][1];self.assertEqual(row['navigation'],x)

    def test_unknown_or_ambiguous_geometry_does_not_get_exact_or_route_links(self):
        r=leg_result();x=r['itinerary']['days'][0]['items'][1];x['coordinate_system']='UNKNOWN';links=navigation.links_for(r,0,1)['links']
        self.assertEqual([l['kind'] for l in links],['search']);self.assertIn('点位未确认',links[0]['label'])
        r=leg_result();r['itinerary']['days'][0]['items'][1]['route']['from']='其他商户';self.assertNotIn('route',{x['kind'] for x in navigation.links_for(r,0,1)['links']})
        r=leg_result();r['itinerary']['days'][0]['items'][1]['route']['estimated']=True;self.assertNotIn('route',{x['kind'] for x in navigation.links_for(r,0,1)['links']})
        r=leg_result();r['example']=True;self.assertEqual([x['kind'] for x in navigation.links_for(r,0,1)['links']],['search'])

    def test_overseas_wgs_and_domestic_context_legacy_have_correct_axes(self):
        r=leg_result();r['constraints'].update(city='东京',coordinate_system='WGS-84');a,b=r['itinerary']['days'][0]['items'];a.update(query_city='东京',coordinate_system='WGS-84',lng=139.7,lat=35.6);b.update(query_city='东京',coordinate_system='WGS-84',lng=139.8,lat=35.7);b['route'].update(provider='geoapify',mode='walking')
        links={x['kind']:x['url'] for x in navigation.links_for(r,0,1)['links']};self.assertEqual(fields(links['marker'])['query'],['35.700000,139.800000']);self.assertEqual(fields(links['route'])['travelmode'],['walking']);self.assertEqual(fields(links['route'])['origin'],['35.600000,139.700000'])
        self.assertEqual(_export_coord_points([a,b],r['constraints'],formal=True)[0][1:],(139.7,35.6))
        self.assertIn('www.google.com',_nav_anchor(a));self.assertNotIn('uri.amap',_nav_anchor(a))
        r=leg_result();x=r['itinerary']['days'][0]['items'][1];x.pop('coordinate_system');self.assertEqual(navigation.links_for(r,0,1)['point']['coordinate_system'],'GCJ-02')
        r['constraints'].pop('coordinate_system');self.assertNotIn('point',navigation.links_for(r,0,1))

    def test_airport_terminal_evidence_never_uses_flight_city_centroid(self):
        plan,c=fixture();out=airport_gateway.install(plan,c,measure,evidence());r={'release_checked':True,'constraints':c,'itinerary':out}
        first=out['days'][0]['items'];first[0].update(lng=87.616824,lat=43.825377,coordinate_system='GCJ-02')
        self.assertEqual(navigation.links_for(r,0,0),{})
        pick=next(i for i,x in enumerate(first) if x.get('gateway_action')=='pickup');g=navigation.links_for(r,0,pick)
        self.assertEqual(g['point']['lng'],87.480323);self.assertIn('交接地点以实际订单为准',g['note']);self.assertEqual(fields(g['links'][0]['url'])['position'],['87.480323,43.918238'])
        drive=next(i for i,x in enumerate(first) if x.get('gateway_action')=='drive_to_stay');links={x['kind']:x['url'] for x in navigation.links_for(r,0,drive)['links']};self.assertEqual(fields(links['route'])['from'][0].split(',')[:2],['87.480323','43.918238'])
        last=out['days'][-1]['items'];ret=next(i for i,x in enumerate(last) if x.get('gateway_action')=='return');self.assertEqual(navigation.links_for(r,2,ret)['point']['lng'],87.480219)
