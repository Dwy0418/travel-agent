from copy import deepcopy
from unittest import TestCase
from tools.release_acceptance_matrix import review_case,read_override
from travel_agent import journal
from test_execution import released


def fixture_with_photo_metadata():
    r=released()
    for n,item in enumerate(x for d in r['itinerary']['days'] for x in d['items'] if x['type'] in ('attraction','food','hotel')):
        item.update(photo_checked=True,journal_photo=f'https://example.test/source-{n}.jpg')
    return r


class ReleaseAcceptanceMatrix(TestCase):
    def test_actual_style_reference_survives_local_roundtrip(self):
        r=fixture_with_photo_metadata();before=deepcopy(r);row=review_case('source',r,expect_accept=True)
        self.assertTrue(row['passed']);self.assertTrue(row['formal_ready']);self.assertTrue(row['roundtrip']);self.assertEqual(r,before)
        self.assertEqual(row['reference_total'],journal.overview(r)['total'])

    def test_each_independent_hard_constraint_still_blocks_publication(self):
        r=fixture_with_photo_metadata();original=deepcopy(r)
        for name,updates,wanted in [
            ('walk',{'max_daily_hours':0,'min_rest_minutes':0,'max_walk_km':.5},'步行'),
            ('rest',{'max_daily_hours':0,'max_walk_km':0,'min_rest_minutes':60},'独立午间休息'),
            ('accessible',{'strict_accessibility':True},'无障碍')]:
            with self.subTest(name=name):
                row=review_case(name,r,expect_accept=False,overrides=updates)
                self.assertTrue(row['passed'],row);self.assertFalse(row['formal_ready']);self.assertFalse(row['roundtrip']);self.assertIn(wanted,' '.join(row['issues']));self.assertEqual(r,original)
                modified=deepcopy(r);modified['constraints'].update(updates)
                with self.assertRaises(journal.ReleaseError):journal.require_release(modified)

    def test_absent_published_flag_and_false_expected_accept_never_pass(self):
        r=fixture_with_photo_metadata();r.pop('release_checked')
        a=review_case('legacy',r,expect_accept=True);self.assertFalse(a['passed']);self.assertFalse(a['formal_ready']);self.assertIn('无此前真实正式放行记录',a['issues'])
        self.assertEqual(read_override('work:max_daily_hours=5'),('work','max_daily_hours',5.0))

    def test_visual_metadata_gate_never_accepts_missing_or_duplicate_places(self):
        r=released();row=review_case('missing_photo',r,expect_accept=False)
        self.assertTrue(row['passed']);self.assertIn('缺少已验证实景图',' '.join(row['issues']))
        r=fixture_with_photo_metadata();rows=[x for d in r['itinerary']['days'] for x in d['items'] if x.get('journal_photo')];rows[1]['journal_photo']=rows[0]['journal_photo']
        row=review_case('duplicate',r,expect_accept=False);self.assertTrue(row['passed']);self.assertIn('复用了同一张',' '.join(row['issues']))
