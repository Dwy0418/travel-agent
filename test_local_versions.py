from copy import deepcopy
import json
import os
import tempfile
from unittest import TestCase
from unittest.mock import patch
from travel_agent import store, execution, adjust, revisions, journal, validator
from test_execution import released, cross_city


class LocalVersions(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {"TRAVEL_AGENT_DATA": self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_restore_checked_saved_and_recent(self):
        r = released()
        r["guide_tips"] = ["行前准备"]
        self.assertTrue(store.save_trip(r, "原方案")[0])
        self.assertTrue(store.push_history(r)[0])
        for row in [store.get_trip(r["_local_id"]), store.history_get(r["_local_id"])]:
            restored = store.restore_result(row)
            self.assertTrue(restored["release_checked"])
            self.assertFalse(restored["draft"])
            self.assertEqual(restored["guide_tips"], ["行前准备"])
            self.assertFalse(journal.release_problems(restored))
            self.assertEqual(restored["itinerary"], r["itinerary"])

    def test_explicit_fork_keeps_original_and_can_reopen_both(self):
        r = cross_city()
        self.assertTrue(store.save_trip(r, "原方案")[0])
        orig_id = r["_local_id"]
        original = store.get_trip(orig_id)
        self.assertFalse(store.save_revision(r)[0])
        new = execution.apply(r, execution.preview(r, 2, 0, "09:00", from_previous=True))
        self.assertTrue(store.save_revision(new)[0])
        self.assertNotEqual(new["_local_id"], orig_id)
        self.assertEqual(store.get_trip(orig_id), original)
        second = store.get_trip(new["_local_id"])
        self.assertEqual(second["version_of"], orig_id)
        self.assertEqual(len(store.list_trips()), 2)
        self.assertTrue(store.restore_result(second)["release_checked"])
        self.assertEqual(store.restore_result(second)["itinerary"]["days"][1]["items"][0]["start"], "11:00")
        self.assertEqual(store.restore_result(original)["itinerary"]["days"][1]["items"][0]["start"], "10:30")

    def test_import_legacy_or_failed_audit_never_reestablishes_release(self):
        r = released()
        self.assertTrue(store.save_trip(r)[0])
        row = store.get_trip(r["_local_id"])
        shared = store.share_payload(row)
        self.assertNotIn("result_state", shared["trip"])
        self.assertNotIn("version_of", shared["trip"])
        # Forged local state on a foreign payload must be ignored.
        shared["trip"]["result_state"] = row["result_state"]
        ok, _, incoming = store.import_payload(json.dumps(shared))
        self.assertTrue(ok)
        self.assertNotIn("result_state", incoming)
        self.assertFalse(store.restore_result(incoming)["release_checked"])
        legacy = deepcopy(row)
        legacy.pop("result_state")
        self.assertTrue(store.restore_result(legacy)["draft"])
        broken = deepcopy(row)
        broken["itinerary"]["days"].pop()
        self.assertFalse(store.restore_result(broken)["release_checked"])

    def test_formal_archives_do_not_enable_legacy_mutations(self):
        r = released()
        self.assertTrue(store.save_trip(r)[0])
        reopened = store.restore_result(store.get_trip(r["_local_id"]))
        with self.assertRaises(revisions.Conflict):
            adjust.proposals(reopened, 1, "第一站晚到30分钟")
        with self.assertRaises(revisions.Conflict):
            adjust.apply(reopened, {}, 0)
        with self.assertRaises(revisions.Conflict):
            revisions.merge_day(reopened, {}, 1)
        with self.assertRaises(revisions.Conflict):
            revisions.delay(reopened, 1, 0, 30)

    def test_oversized_fork_leaves_archive_readable(self):
        r = released()
        self.assertTrue(store.save_trip(r)[0])
        ident = r["_local_id"]
        before = store.get_trip(ident)
        r["itinerary"]["summary"] = "changed"
        with patch.object(store, "MAX_FILE_BYTES", 1024):
            self.assertFalse(store.save_revision(r)[0])
        self.assertEqual(r["_local_id"], ident)
        self.assertEqual(store.get_trip(ident), before)

    def test_revision_preparation_cannot_mutate_original_archive(self):
        r = cross_city()
        r["itinerary"]["_preparation_checked"] = {"old-task": True}
        self.assertTrue(store.save_trip(r)[0])
        original = store.get_trip(r["_local_id"])
        new = execution.apply(r, execution.preview(r, 2, 0, "09:00", from_previous=True))
        new["itinerary"]["_preparation_checked"] = {"new-task": True}
        ok, message = store.update_preparation(r["_local_id"], {"new-task": True}, current=new)
        self.assertTrue(ok)
        self.assertIn("不会改动原存档", message)
        self.assertEqual(store.get_trip(r["_local_id"]), original)
        self.assertTrue(store.save_revision(new)[0])
        self.assertEqual(store.get_trip(new["_local_id"])["itinerary"]["_preparation_checked"], {"new-task": True})
