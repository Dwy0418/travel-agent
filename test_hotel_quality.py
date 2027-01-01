from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import hotel_quality as q,journal,pricing,roadtrip_sources
from test_execution import released
from test_first_use_wind import companion


def hotel_fixture(h,*,alternate=False):
    # Synthetic map coordinates for deterministic identity tests, not navigation.
    address=h['address'] if not alternate else '阿勒泰路62号'
    p=dict(name=h['name'],address=address,query_city=h['city'],lng=88.12,lat=47.8,type='hotel')
    if alternate:p['tel']=h['identity_phone']
    return roadtrip_sources.enrich(p,h)


class HotelQuality(TestCase):
    def test_explicit_thresholds_and_soft_or_unrelated_text(self):
        self.assertEqual(q.requirements({'hotel_requirements':'卫生评分至少4.8分，2024年以后开业'}),{'min_clean':4.8,'strict_clean':False,'min_year':2025})
        self.assertEqual(q.requirements({'request':'酒店卫生评分高于4.8，2024年以来开业'}),{'min_clean':4.8,'strict_clean':True,'min_year':2024})
        self.assertEqual(q.requirements({'hotel_requirements':'卫生评分4.8+'})['min_clean'],4.8)
        self.assertEqual(q.requirements({'hotel_requirements':'卫生评分低于4.8分不考虑'})['min_clean'],4.8)
        for c in ({'hotel_requirements':'优先2024年以来新开业，最好卫生评分4.8以上'},
                  {'request':'餐厅卫生评分≥4.8，参观2024年以后开业的新馆'},
                  {'hotel_requirements':'不要2024年以后开业，不要求卫生评分≥4.8'}):
            self.assertFalse(q.requirements(c),c)

    def test_catalog_exact_branch_source_and_alternate_proof(self):
        h=next(x for x in roadtrip_sources.HOTELS if '柏曼' in x['name'])
        p=hotel_fixture(h,alternate=True);p.pop('tel')
        self.assertEqual(q.record(p),h);self.assertEqual(q.public(p)['cleanliness'],4.8)
        missing=deepcopy(p);missing.pop('hotel_quality_evidence')
        self.assertEqual(q.public(missing)['state'],'recorded');self.assertIsNone(q.record(missing))
        for field,value in [('name',p['name']+'充电站'),('address','别处'),('query_city','深圳市'),('lat',0)]:
            self.assertIsNone(q.record(dict(p,**{field:value})),field)
        forged=deepcopy(p);forged['hotel_quality_evidence']['map_identity']['public_business_phone']='123'
        self.assertIsNone(q.record(forged))
        forged=deepcopy(p);forged['hotel_quality_evidence']['cleanliness_5']=5.0
        self.assertIsNone(q.record(forged))

    def test_primary_proof_cannot_be_reused_with_changed_coordinates_or_scale(self):
        h=next(x for x in roadtrip_sources.HOTELS if '阳光恒昌' in x['name'])
        p=hotel_fixture(h);self.assertEqual(q.record(p),h)
        changed=dict(p,lng=p['lng']+0.1);self.assertIsNone(q.record(changed))
        changed=deepcopy(p);changed['hotel_quality_evidence']['cleanliness_5']=5.0;self.assertIsNone(q.record(changed))
        legacy=deepcopy(p);legacy.pop('hotel_quality_evidence');self.assertEqual(q.record(legacy),h)
        self.assertEqual(q.requirements({'hotel_requirements':'卫生评分不能低于4.8/5'})['min_clean'],4.8)
        r=released();r['constraints']['hotel_requirements']='卫生评分至少8.0/10';r['itinerary']['days'][0]['items'][-1].update(p)
        self.assertTrue(any('10分制' in x for x in journal.release_problems(r)))
        self.assertFalse(q.satisfies(h,q.requirements(r['constraints'])))

    def test_hard_release_gate_never_accepts_model_claim_or_overstated_score(self):
        r=released();r['constraints']['hotel_requirements']='卫生评分至少4.8分，2024年以来开业'
        generic=r['itinerary']['days'][0]['items'][-1]
        generic.update(hotel_quality_note='2025年开业；卫生5.0/5',hotel_quality_url='https://example.test')
        self.assertTrue(any('住宿硬要求' in x for x in journal.release_problems(r)))
        h=next(x for x in roadtrip_sources.HOTELS if '阳光恒昌' in x['name'])
        generic.update(hotel_fixture(h));self.assertFalse(q.audit(r));self.assertFalse(journal.release_problems(r))
        r['constraints']['hotel_requirements']='卫生评分高于4.9'
        self.assertTrue(any('高于4.9' in x for x in q.audit(r)))
        r['constraints']['hotel_requirements']='2026年以来开业'
        self.assertTrue(any('2026年起' in x for x in q.audit(r)))

    def test_pricing_retains_verified_candidate_and_clears_stale_note(self):
        h=next(x for x in roadtrip_sources.HOTELS if '柏曼' in x['name'])
        p=hotel_fixture(h,alternate=True)
        item={k:v for k,v in p.items() if k not in ('tel','hotel_quality_evidence','hotel_quality_note','hotel_quality_url')};item.update(cost=200,cost_basis='estimated',start='19:00',end='19:30')
        c=dict(city=h['city'],people=2,rooms=1,start_date='2027-09-05')
        it={'days':[{'day':1,'date':c['start_date'],'items':[item]}]}
        generic={k:v for k,v in p.items() if k not in ('hotel_quality_evidence','hotel_quality_note','hotel_quality_url')}
        with patch('travel_agent.pricing._quote',return_value=((200,'测试房价'),{})):
            pricing.apply(it,c,[('酒店',generic),('酒店',p)])
            self.assertEqual(q.record(item),h)
            pricing.apply(it,c,[('酒店',generic)])
            self.assertNotIn('hotel_quality_evidence',item);self.assertNotIn('hotel_quality_note',item);self.assertIsNone(q.record(item))

    def test_cross_surface_only_public_evidence_never_identity_phone(self):
        r=released();h=next(x for x in roadtrip_sources.HOTELS if '柏曼' in x['name'])
        it=r['itinerary']['days'][0]['items'][-1];it.update(hotel_fixture(h,alternate=True));it.pop('tel')
        plan=companion().present(r)
        item=plan['days'][0]['items'][-1]
        self.assertEqual(item['hotel_quality']['state'],'verified')
        self.assertNotIn(h['identity_phone'],str(item))
        self.assertEqual(plan['hotel_quality']['verified'],1)
        markup=journal.lodging_html(r);self.assertIn(h['url'],markup);self.assertIn('4.8/5',markup);self.assertNotIn(h['identity_phone'],markup)
