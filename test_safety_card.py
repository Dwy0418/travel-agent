from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
from travel_agent import safety_card,journal,wind_execution,now,navigation
from test_verified_swap import base
from test_first_use_wind import companion


class SafetyCard(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        self.r=base()
        for d in self.r['itinerary']['days']:
            for x in d['items']:
                if x.get('type') in navigation.VENUES and x.get('lng') is not None:
                    x['coordinate_system']='GCJ-02';x['address']=x.get('address') or '合成测试地址'
        self.ref=wind_execution.archive(self.r);self.r=wind_execution.source(self.ref)

    def test_known_mainland_scope_uses_cited_conditional_numbers(self):
        r=self.r;before=deepcopy(r)
        self.assertFalse(journal.release_problems(r));q=safety_card.build(r,1)
        self.assertEqual([x['number'] for x in q['numbers']],['110','119','120','122']);self.assertEqual(len(q['sources']),3)
        self.assertIn('仅在中国大陆境内',q['scope_note']);self.assertIn('计划地点不是你的实际位置',q['location_note'])
        self.assertEqual(q['edition'],journal.edition_id(r));self.assertEqual(r,before)
        for x in q['anchors']:
            self.assertTrue(x['address'] and x['coordinates']);self.assertNotIn('租车',x['name'])
        w=companion();self.assertEqual(w.handle('safety_card',{'reference':self.ref,'day':1}),q)
        self.assertIn('error',w.handle('safety_card',{'reference':{**self.ref,'fingerprint':'x'*64},'day':1}))
        for d in (0,3,True,'1'):self.assertIn('error',w.handle('safety_card',{'reference':self.ref,'day':d}))

    def test_unknown_or_nonmainland_destinations_never_inherit_numbers(self):
        for city in ('东京','香港','澳门','台北市','未知地区'):
            changed=deepcopy(self.r);changed['constraints'].update(city=city,origin=city,local_only=True)
            self.assertFalse(safety_card.mainland_scope(changed),city)
        changed=deepcopy(self.r);changed['constraints']['route_regions']=['中国香港'];self.assertFalse(safety_card.mainland_scope(changed))
        changed=deepcopy(self.r);changed['constraints']['origin']='Tokyo';changed['constraints']['local_only']=False;self.assertFalse(safety_card.mainland_scope(changed))
        with self.assertRaises(ValueError):safety_card.build({**self.r,'release_checked':False},1)

    def test_exact_formal_address_only_no_map_or_network_fallback(self):
        with patch.object(navigation,'links_for',return_value={'links':[{'kind':'search','url':'https://example.com'}]}):
            q=safety_card.build(self.r,1);self.assertFalse(q['anchors']);self.assertIn('不要猜报位置',safety_card.anchors_html(q))
        q=safety_card.build(self.r,1);self.assertTrue(q['anchors'])
        with patch('requests.sessions.Session.request',side_effect=AssertionError('network forbidden')),patch('travel_agent.pdf_export.fetch_place_photos',return_value=({},[])):
            text=now.carry_on_html(self.r,strict=True)
        self.assertIn('href="#safety-index"',text);self.assertEqual(text.count("id='safety-index'"),1);self.assertIn('国家应急广播',text);self.assertIn('计划地点不是你的实际位置',text);self.assertNotIn('tel:',text)
        self.assertNotIn('safety-index',now.carry_on_html({**self.r,'release_checked':False},strict=False,include_photos=False))
