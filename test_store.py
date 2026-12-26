"""D1–D4：本地存档、损坏回退、复制/改名/删除、脱敏导出与导入校验、偏好开关。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from travel_agent import agent, profile, store, tools


def trip(city="北京市", tag="trip-a"):
    plan = {"city": city, "days": [{"day": 1, "date": "2026-12-25", "items": [
        {"type": "attraction", "name": "故宫博物院", "start": "09:00", "end": "11:30",
         "cost": 180, "locked": True, "reserved": "09:00-11:30",
         "address": "景山前街4号", "lng": 116.397, "lat": 39.916, "note": "记得带身份证"},
        {"type": "food", "name": "王府井午餐", "start": "11:45", "end": "13:00",
         "cost": 90, "lng": 116.41, "lat": 39.914, "phone": "13800000000"},
    ]}]}
    cons = {"city": city, "days": 1, "people": 2, "budget": 3000, "start_date": "2026-12-25",
            "origin": "深圳市"}
    result = {"status": "ok", "itinerary": plan, "constraints": cons,
              "budget": tools.apply_cap(tools.summarize_cost(plan), 3000.0),
              "_local_id": tag}
    result["markdown"] = agent.render_markdown(result)
    return result


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("TRAVEL_AGENT_DATA")
        os.environ["TRAVEL_AGENT_DATA"] = self.tmp.name

    def tearDown(self):
        if self.old is None:
            os.environ.pop("TRAVEL_AGENT_DATA", None)
        else:
            os.environ["TRAVEL_AGENT_DATA"] = self.old
        self.tmp.cleanup()

    def test_d1_save_and_reload_keeps_time_cost_lock(self):
        ok, why = store.save_trip(trip(), "春节北京")
        self.assertTrue(ok, why)
        rows = store.list_trips()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "春节北京")
        self.assertEqual(rows[0]["locked"], 1)
        self.assertEqual(rows[0]["reserved"], 1)
        saved = store.get_trip(rows[0]["id"])
        item = saved["itinerary"]["days"][0]["items"][0]
        self.assertEqual((item["start"], item["end"], item["cost"]), ("09:00", "11:30", 180))
        self.assertTrue(item["locked"])
        self.assertEqual(saved["budget"]["total"], 270)
        self.assertEqual(store._read("trips.json")["version"], store.VERSION)

    def test_d1_draft_or_empty_is_not_saved(self):
        ok, why = store.save_trip({"itinerary": {"days": []}})
        self.assertFalse(ok)
        self.assertIn("还没有内容", why)
        self.assertEqual(store.list_trips(), [])

    def test_d1_corrupt_file_falls_back_without_crash(self):
        (Path(self.tmp.name) / "trips.json").write_text("{坏掉的", encoding="utf-8")
        self.assertEqual(store.list_trips(), [])
        ok, why = store.save_trip(trip(), "重写")
        self.assertTrue(ok, why)
        self.assertEqual(len(store.list_trips()), 1)
        self.assertTrue((Path(self.tmp.name) / "trips.json.bak").exists())

    def test_d2_duplicate_then_edit_copy_leaves_original(self):
        store.save_trip(trip(), "原件")
        first = store.list_trips()[0]["id"]
        ok, why = store.duplicate_trip(first, "同行版")
        self.assertTrue(ok, why)
        rows = store.list_trips()
        self.assertEqual(len(rows), 2)
        copy = next(r for r in rows if r["name"] == "同行版")
        self.assertNotEqual(copy["id"], first)
        ok, why = store.rename_trip(copy["id"], "同行版 v2")
        self.assertTrue(ok, why)
        self.assertEqual(store.get_trip(first)["name"], "原件")
        self.assertEqual(len(store.get_trip(first)["itinerary"]["days"][0]["items"]), 2)
        self.assertTrue(store.delete_trip(copy["id"])[0])
        self.assertEqual(len(store.list_trips()), 1)

    def test_d2_bad_import_keeps_archive_untouched(self):
        store.save_trip(trip(), "有效存档")
        before = (Path(self.tmp.name) / "trips.json").read_bytes()
        for bad in ("{不是 json", json.dumps({"version": 99, "trip": {}}),
                    json.dumps({"version": 1, "itinerary": {"days": [{"day": 1, "items": [{"start": "09:00"}]}]}})):
            ok, why, payload = store.import_payload(bad)
            self.assertFalse(ok)
            self.assertTrue(why)
            self.assertEqual(payload, {})
        self.assertEqual((Path(self.tmp.name) / "trips.json").read_bytes(), before)

    def test_d4_share_hides_private_fields(self):
        store.save_trip(trip(), "原件")
        saved = store.get_trip(store.list_trips()[0]["id"])
        shared = store.share_payload(saved)
        text = json.dumps(shared, ensure_ascii=False)
        for hidden in ("景山前街4号", "13800000000", "记得带身份证", "116.397"):
            self.assertNotIn(hidden, text)
        item = shared["trip"]["itinerary"]["days"][0]["items"][0]
        self.assertEqual((item["name"], item["start"], item["cost"]), ("故宫博物院", "09:00", 180))
        self.assertEqual(shared["version"], store.VERSION)

    def test_d4_import_valid_makes_new_id_not_overwrite(self):
        store.save_trip(trip(), "原件")
        saved = store.get_trip(store.list_trips()[0]["id"])
        text = json.dumps(store.share_payload(saved), ensure_ascii=False)
        ok, why, imported = store.import_payload(text)
        self.assertTrue(ok, why)
        self.assertNotEqual(imported["id"], saved["id"])
        ok, why = store.add_trip(imported)
        self.assertTrue(ok, why)
        self.assertEqual(len(store.list_trips()), 2)

    def test_d3_prefs_fill_only_what_was_not_said(self):
        """开启偏好只补没说过的项；这次说了多逛就按这次；关掉后不再生效。"""
        store.save_prefs({"enabled": True, "walk": True, "budget": 2500})
        silent = agent.build_constraints({"city": "杭州市", "request": "去杭州玩 2 天"})
        self.assertTrue(silent["relaxed"])
        self.assertEqual(silent["max_attractions"], 2)
        self.assertEqual(silent["budget"], 2500)
        said = agent.build_constraints({"city": "杭州市", "request": "去杭州玩 2 天，想多逛几个点"})
        self.assertFalse(said["relaxed"])
        store.save_prefs({"enabled": False})
        off = agent.build_constraints({"city": "杭州市", "request": "去杭州玩 2 天"})
        self.assertFalse(off["relaxed"])
        self.assertEqual(off["budget"], profile.suggested_budget(
            off["budget_style"], off.get("people", 2), off.get("days", 1)))

    def test_d3_prefs_roundtrip_and_clear(self):
        ok, why = store.save_prefs({"enabled": True, "walk": True, "food": "不吃辣", "budget": 3000})
        self.assertTrue(ok, why)
        got = store.prefs()
        self.assertTrue(got["enabled"] and got["walk"])
        self.assertEqual(got["food"], "不吃辣")
        self.assertEqual(got["budget"], 3000)
        store.clear_prefs()
        got = store.prefs()
        self.assertFalse(got["enabled"] or got["walk"])
        self.assertEqual((got["food"], got["budget"]), ("", None))


if __name__ == "__main__":
    unittest.main()
