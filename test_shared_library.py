from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
from travel_agent import wind_execution,store,execution,journal,preparation_progress,preparation,revisions,validator
from test_verified_swap import base,call
from test_first_use_wind import companion

class SharedLibrary(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        self.ref=wind_execution.archive(base());self.r=wind_execution.source(self.ref)

    def test_explicit_save_only_and_exact_source_open_no_new_history(self):
        self.assertFalse(wind_execution.saved_library()['saved']);self.assertTrue(store.history())
        with self.assertRaises(revisions.Conflict):wind_execution.open_saved(self.ref)
        wind_execution.keep(self.ref);wind_execution.keep(self.ref);q=wind_execution.saved_library();self.assertEqual(len(q['saved']),1);card=q['saved'][0];self.assertEqual(card['reference'],self.ref);self.assertEqual(card['edition'],journal.edition_id(self.r))
        before=deepcopy(store.history());opened=wind_execution.open_saved(self.ref);self.assertEqual(execution.fingerprint(opened),self.ref['fingerprint']);self.assertEqual(store.history(),before)
        m=companion();self.assertEqual(m.handle('library_open',{'reference':self.ref})['plan']['source_ref'],self.ref)
        self.assertEqual(len(store.list_trips()),1)

    def test_parent_lineage_and_removal_confirmation(self):
        wind_execution.keep(self.ref)
        hotel=next(t['id'] for t in preparation.build(self.r)['tasks'] if t['category']=='hotel');preparation_progress.mark(self.r,hotel,True)
        with patch('travel_agent.verified_swap.candidates',return_value=call(self.r)):
            q=wind_execution.swap_preview(self.ref,dict(day=2,index=3,prefix_confirmed=True,confirm_progress=True,desired='替代馆'))
        result,ref=wind_execution.swap_apply(self.ref,q['token'],0,confirm_progress=True);wind_execution.keep(ref)
        saved=wind_execution.saved_library()['saved'];self.assertEqual(len(saved),2);card=next(x for x in saved if x['reference']==ref);self.assertEqual(card['parent_id'],self.ref['id']);self.assertEqual(card['parent_edition'],journal.edition_id(self.r));self.assertTrue(card['parent_saved']);self.assertIn('替代馆',card['route_excerpt']);self.assertEqual(store.get_trip(ref['id'])['version_of'],self.ref['id']);self.assertEqual(preparation_progress.read(wind_execution.open_saved(ref))['done'],1)
        with self.assertRaises(revisions.Conflict):wind_execution.remove_saved(ref)
        self.assertTrue(wind_execution.remove_saved(ref,confirm=True)['removed']);self.assertEqual(len(wind_execution.saved_library()['saved']),1);self.assertTrue(store.history_get(ref['id']));self.assertEqual(preparation_progress.read(wind_execution.source(ref))['done'],1)
        with self.assertRaises(revisions.Conflict):wind_execution.open_saved(ref)

    def test_stale_saved_ref_and_record_guard(self):
        wind_execution.keep(self.ref);card=store.list_trips()[0];self.assertEqual(card['edition'],journal.edition_id(self.r))
        store.rename_trip(self.ref['id'],'明确更名');self.assertFalse(store.delete_trip(self.ref['id'],expected_record=card['record_fingerprint'])[0])
        changed=wind_execution.source(self.ref);changed['itinerary']['days'][0]['items'][0]['note']='另一入口保存的修改';self.assertTrue(store.save_trip(changed)[0])
        with self.assertRaisesRegex(revisions.Conflict,'刷新书架'):wind_execution.open_saved(self.ref)
        with self.assertRaises(revisions.Conflict):wind_execution.remove_saved(self.ref,confirm=True)
        self.assertTrue(store.get_trip(self.ref['id']));self.assertEqual(wind_execution.saved_library()['saved'][0]['reference']['id'],self.ref['id']);self.assertNotEqual(wind_execution.saved_library()['saved'][0]['reference'],self.ref)

    def test_drafts_and_untrusted_import_not_listed(self):
        draft=deepcopy(self.r);draft['_local_id']='draft-test';draft['release_checked']=False;draft['draft']=True;self.assertTrue(store.save_trip(draft)[0]);q=wind_execution.saved_library();self.assertEqual(q['omitted'],1);self.assertFalse(q['saved'])

    def test_malformed_record_omitted_and_left_untouched(self):
        self.assertTrue(store._write('trips.json',{'version':store.VERSION,'trips':['broken record',{'id':'missing state'},{'id':'bad-formal','result_state':{'release_checked':True},'constraints':['broken data']}]})[0])
        self.assertFalse(wind_execution.saved_library()['saved']);self.assertEqual(wind_execution.saved_library()['omitted'],3);self.assertEqual(store.saved_records()[0],'broken record')
