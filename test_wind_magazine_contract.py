from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import os
from travel_agent import journal, tools, wind_execution, revisions, pdf_export
from test_execution import released,cross_city
from test_first_use_wind import companion


class WindMagazineContract(TestCase):
    def test_source_zero_nonspending_and_pending_are_not_mixed(self):
        wind=companion();r=released();rest=next(i for i in r['itinerary']['days'][0]['items'] if i['type']=='rest')
        rest.update(cost=0,cost_basis='',price_pending=False)
        r['budget']=tools.summarize_cost(r['itinerary'])
        self.assertFalse(journal.release_problems(r))
        p=wind.present(r);item=next(x for x in p['days'][0]['items'] if x['type']=='rest')
        self.assertEqual(item['source_price'],{'amount':0.0,'pending':False,'label':'¥0','display':'¥0'})
        self.assertEqual(item['display_mode'],'')
        self.assertEqual(p['formal_budget']['total'],journal.overview(r)['total'])
        self.assertEqual(p['formal_budget']['pending'],0)
        self.assertEqual(p['days'][0]['title'],journal.day_title(r['itinerary']['days'][0]))
        rest.update(price_pending=True)
        p=wind.present({**r,'release_checked':False});item=next(x for x in p['days'][0]['items'] if x['type']=='rest')
        self.assertTrue(item['source_price']['pending']);self.assertIsNone(p['formal_budget'])

    def test_reference_cap_flight_and_edition_are_derived_from_source(self):
        r=cross_city();r['constraints']['local_self_drive']=True
        flight=r['itinerary']['days'][1]['items'][-1];flight.update(long_haul_mode='flight',reference_budget_cap=True,transport='transit')
        r['itinerary']['long_haul']={'mode':'flight','future_reference':True}
        p=companion().present(r);leg=p['days'][1]['items'][-1]
        self.assertEqual(leg['display_mode'],'飞机')
        self.assertEqual(leg['source_price']['label'],'预算上限')
        self.assertEqual(p['date_label'],'参考出发日期')
        self.assertEqual(p['route_title'],journal.route_title(r));self.assertEqual(p['edition_id'],journal.edition_id(r))
        revised=deepcopy(r);revised['itinerary']['days'][1]['items'][0]['start']='10:35'
        self.assertNotEqual(companion().present(revised)['edition_id'],p['edition_id'])
        self.assertFalse(leg['accounting_only'])

    def test_photo_uses_verified_source_reference_not_client_url(self):
        r=released();it=r['itinerary']['days'][0]['items'][0];url='https://example.test/actual-place.jpg';it.update(photo_checked=True,journal_photo=url,photo_credit='摄影者 / CC BY 2.0',photo_source='https://example.test/credit')
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp}),patch.dict(wind_execution._photo_indexes,{},clear=True):
            ref=wind_execution.archive(r);p=companion().present(r,ref);item=p['days'][0]['items'][0]
            self.assertTrue(item['journal_photo'].startswith('/api/photo?reference='+ref['id']))
            self.assertIn('fingerprint='+ref['fingerprint'],item['journal_photo'])
            self.assertEqual(item['photo_credit'],it['photo_credit'])
            self.assertEqual(item['photo_key'],__import__('hashlib').sha256(url.encode()).hexdigest()[:32])
            with patch.object(pdf_export,'_fetch_photo',return_value=b'actual image') as fetch:
                self.assertEqual(wind_execution.photo(ref,1,0),b'actual image')
                fetch.assert_called_once_with(url)
                self.assertIsNone(wind_execution.photo(ref,1,99))
                with self.assertRaises(revisions.Conflict):wind_execution.photo({**ref,'fingerprint':'0'*64,'url':'https://other.test'},1,0)
                fetch.assert_called_once_with(url)
