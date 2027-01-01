from copy import deepcopy
from datetime import datetime,timezone
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import os
from travel_agent import opening_refresh as o,execution,wind_execution
from test_weather_refresh import prepared,NOW
from test_first_use_wind import companion

def target(r):
    return next((i,x) for i,x in enumerate(r['itinerary']['days'][0]['items']) if x['type']=='attraction')
def candidate(r,hours='08:00-22:00',**changes):
    i,x=target(r)
    return {'name':x['name'],'lng':x['lng'],'lat':x['lat'],'query_city':x['query_city'],'address':x.get('address','原地址'),'open_time':hours,'type':'博物馆',**changes}
def response(*pois):return {'success':True,'map_provider':'amap','pois':list(pois)}

class OpeningRefresh(TestCase):
    def test_exact_current_reference_does_not_claim_open_or_change_plan(self):
        r=prepared();idx,x=target(r);before=deepcopy(r)
        with patch('travel_agent.tools.search_poi',return_value=response(candidate(r))) as fetch:
            q=o.refresh(r,1,idx,now=NOW);fetch.assert_called_once()
        self.assertEqual(q['status'],'matches');self.assertEqual(q['match_meters'],0);self.assertIn('不等于',q['message']);self.assertEqual(q['timezone'],'Asia/Shanghai');self.assertEqual(q['provider'],'高德地图');self.assertEqual(r,before)
        for raw,expected in [('01:00-02:00','conflict'),('周一闭馆 08:00-22:00','matches'),('周三闭馆 08:00-22:00','conflict'),('','no_hours'),('暂停开放','notice'),('周一09:00-12:00 周二14:00-16:00','complex'),('09:99-18:00','no_hours')]:
            q=o.refresh(r,1,idx,search=lambda *a,**kw:response(candidate(r,raw)),now=NOW);self.assertEqual(q['status'],expected,(raw,q))
        self.assertEqual(r,before)

    def test_rejects_different_place_ambiguous_hours_and_timeout(self):
        r=prepared();idx,x=target(r)
        for pois in [(candidate(r,name='邻馆'),),(candidate(r,lng=x['lng']+.01),),(candidate(r,'09:00-18:00'),candidate(r,'08:30-17:30'))]:
            self.assertEqual(o.refresh(r,1,idx,search=lambda *a,**kw:response(*pois),now=NOW)['status'],'ambiguous')
        q=o.refresh(r,1,idx,search=lambda *a,**kw:{'success':False},now=NOW);self.assertEqual(q['status'],'unavailable')
        with self.assertRaises(o.OpeningIssue):o.refresh({**r,'release_checked':False},1,idx,now=NOW)

    def test_far_past_and_bad_point_do_not_make_request(self):
        r=prepared();idx,x=target(r)
        with patch('travel_agent.tools.search_poi') as fetch:
            self.assertEqual(o.refresh(r,1,idx,now=datetime(2026,11,1,tzinfo=timezone.utc))['status'],'future')
            self.assertEqual(o.refresh(r,1,idx,now=datetime(2027,2,1,tzinfo=timezone.utc))['status'],'past')
            x.pop('coordinate_system');x.pop('query_city')
            with self.assertRaises(o.OpeningIssue):o.refresh(r,1,idx,now=NOW)
            fetch.assert_not_called()

    def test_source_api_and_streamlit_explicit_action(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        r=prepared();idx,x=target(r);ref=wind_execution.archive(r);actual=wind_execution.source(ref)
        w=companion();q=o.refresh(actual,1,idx,search=lambda *a,**kw:response(candidate(r)),now=NOW)
        with patch.object(o,'refresh',return_value=q) as fetch:
            res=w.handle('opening_refresh',{'reference':ref,'day':1,'index':idx});self.assertEqual(res,q);fetch.assert_called_once()
            from streamlit.testing.v1 import AppTest
            fetch.reset_mock()
            t=AppTest.from_string("import streamlit as st\nfrom travel_agent import opening_refresh_ui\nopening_refresh_ui.render(st.session_state['result'],1,"+str(idx)+")",default_timeout=20)
            t.session_state['result']=actual;t.run();self.assertFalse(t.exception);fetch.assert_not_called()
            t.button[0].click().run();self.assertFalse(t.exception);fetch.assert_called_once();self.assertTrue(any('不等于' in v.value for v in t.info))
        self.assertEqual(execution.fingerprint(wind_execution.source(ref)),ref['fingerprint'])

    def test_booking_channel_announcement_is_not_direct_ticket_link(self):
        from travel_agent import preparation,journal
        r=prepared();idx,x=target(r)
        x.update(needs_booking=True,booking_required=True,booking_note='官方同名微信公众号预约，未查名额。')
        before=preparation.build(r);old=next(t for t in before['tasks'] if t['category']=='ticket' and t['title']==x['name'])
        x.update(booking_source='https://example.test/official-announcement',official_address='官方机构公开地址',official_location_url='https://example.test/institution')
        after=preparation.build(r);new=next(t for t in after['tasks'] if t['category']=='ticket' and t['title']==x['name'])
        self.assertNotEqual(old['id'],new['id']);self.assertIn('微信公众号',new['detail'])
        self.assertTrue(any(l['label']=='预约渠道公告' and l['url']==x['booking_source'] for l in new['links']))
        self.assertFalse(any(l['label']=='预约说明' and l['url']==x['booking_source'] for l in new['links']))
        self.assertIn('需按官方渠道预约',journal.item_notes(x));self.assertIn('机构公开地址',journal.item_notes(x))

    def test_provider_attempts_do_not_expose_private_error_strings(self):
        r=prepared();idx,x=target(r)
        data=response(candidate(r));data['map_provider']='geoapify';data['map_attempts']=[{'provider':'amap','ok':False,'reason':'DO_NOT_EXPOSE_API_KEY'},{'provider':'geoapify','ok':True}]
        q=o.refresh(r,1,idx,search=lambda *a,**kw:data,now=NOW)
        self.assertEqual(q['map_attempts'],[{'provider':'高德地图','ok':False},{'provider':'Geoapify','ok':True}])
        self.assertNotIn('DO_NOT_EXPOSE',str(q))

    def test_verified_government_address_and_official_channel_flow_into_new_price_evidence(self):
        from datetime import date
        from travel_agent import pricing
        poi={'name':'新疆维吾尔自治区博物馆','type':'attraction','query_city':'乌鲁木齐市','lng':87.584246,'lat':43.819603}
        value,extra=pricing._quote(dict(poi),poi,'乌鲁木齐市','attraction',date(2027,1,7),2,1)
        self.assertEqual(value[0],0);self.assertTrue(extra['booking_required'])
        self.assertIn('581号',extra['official_address']);self.assertIn('wlt.xinjiang.gov.cn',extra['official_location_url'])
        self.assertIn('sina.cn',extra['booking_source']);self.assertNotIn('booking_url',extra)
        self.assertIn('微信公众号',extra['booking_note'])
