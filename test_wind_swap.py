from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
from travel_agent import journal,revisions,wind_execution
from test_verified_swap import base,call,POI

class CompanionSwap(TestCase):
    def setUp(self):
        data=TemporaryDirectory();self.addCleanup(data.cleanup)
        env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':data.name});env.start();self.addCleanup(env.stop)
        pending=patch.dict(wind_execution._swap_pending,{},clear=True);pending.start();self.addCleanup(pending.stop)
        self.r=base();self.ref=wind_execution.archive(self.r)
        self.req=dict(day=2,index=3,prefix_confirmed=True,confirm_progress=True,desired='替代馆')

    def test_token_exact_source_photo_and_original(self):
        p=call(self.r)
        # Supply a synthetic test provider result, not a real trip.
        with patch('travel_agent.verified_swap.candidates',return_value=p):
            response=wind_execution.swap_preview(self.ref,self.req)
        self.assertEqual(response['candidates'][0]['cost_delta'],20)
        token=response['token']
        with patch('travel_agent.pdf_export._fetch_photo',return_value=b'jpeg') as fetch:
            self.assertIsNone(wind_execution.swap_photo('fake',0))
            self.assertEqual(wind_execution.swap_photo(token,0),b'jpeg');fetch.assert_called_once_with(POI['photos'][0])
        with self.assertRaises(revisions.Conflict):wind_execution.swap_apply(self.ref,token,0)
        result,updated=wind_execution.swap_apply(self.ref,token,0,confirm_progress=True)
        self.assertNotEqual(updated,self.ref)
        self.assertEqual(wind_execution.source(self.ref)['itinerary'],self.r['itinerary'])
        self.assertEqual(result['itinerary']['days'][1]['items'][3]['journal_photo'],POI['photos'][0])
        self.assertFalse(journal.release_problems(result));self.assertIsNone(wind_execution.swap_photo(token,0))
        with self.assertRaises(revisions.Conflict):wind_execution.swap_apply(self.ref,token,0,confirm_progress=True)

    def test_budget_lock_and_progress(self):
        with patch('travel_agent.verified_swap.candidates',return_value=call(self.r)) as candidates:
            with self.assertRaises(revisions.Conflict):wind_execution.swap_preview(self.ref,{**self.req,'confirm_progress':False})
            candidates.assert_not_called()
            response=wind_execution.swap_preview(self.ref,{**self.req,'budget_locked':True})
            self.assertFalse(response['candidates']);self.assertNotIn('token',response)
            self.assertEqual(candidates.call_args.kwargs['desired_name'],'替代馆')
