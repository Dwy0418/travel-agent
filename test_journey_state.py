from copy import deepcopy
import datetime
import os
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from travel_agent import store,config,digest
from test_execution import released,cross_city


class JourneyState(TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        env=patch.dict(os.environ,{"TRAVEL_AGENT_DATA":self.tmp.name});env.start();self.addCleanup(env.stop)

    def test_actual_recorded_providers_survive_saved_recent_and_legacy(self):
        r=released();r["map_sources"]=["amap","geoapify"];r["map_notice"]="实测来源"
        self.assertTrue(store.save_trip(r)[0]);self.assertTrue(store.push_history(r)[0])
        for row in (store.get_trip(r["_local_id"]),store.history_get(r["_local_id"])):
            restored=store.restore_result(row)
            self.assertEqual(restored["map_sources"],["amap","geoapify"])
            self.assertEqual(restored["map_notice"],"实测来源")
            self.assertTrue(restored["release_checked"])
        row=store.get_trip(r["_local_id"]);row["result_state"].pop("map_sources")
        with patch.object(config,"map_provider",return_value="tencent"):
            self.assertEqual(store.restore_result(row)["map_sources"],["amap"])

    def test_precise_history_identity_catches_end_venue_and_unrounded_cost(self):
        r=released();base=store.snapshot_fingerprint(r)
        for mutate in (
            lambda x:x["itinerary"]["days"][0]["items"][0].update(end="11:59"),
            lambda x:x["itinerary"]["days"][0]["items"][0].update(name="另一真实地点"),
            lambda x:x["itinerary"]["days"][0]["items"][1].update(locked=True),
            lambda x:x["budget"].update(total=x["budget"]["total"]+.1),
            lambda x:x.update(map_sources=["amap"]),
        ):
            new=deepcopy(r);mutate(new);self.assertNotEqual(store.snapshot_fingerprint(new),base)
        new=deepcopy(r);new.update(trace=[{"line":"工程日志"}],markdown="重渲染")
        self.assertEqual(store.snapshot_fingerprint(new),base)

    def test_history_space_retains_latest_without_touching_explicit_saved_original(self):
        r=released();r["_local_id"]="first";self.assertTrue(store.save_trip(r,"原方案")[0])
        self.assertTrue(store.push_history(r)[0])
        cap=(Path(self.tmp.name)/"history.json").stat().st_size+200
        new=deepcopy(r);new["_local_id"]="second"
        original=store.get_trip("first")
        with patch.object(store,"MAX_FILE_BYTES",cap):
            self.assertTrue(store.push_history(new)[0])
            self.assertEqual([row["id"] for row in store.history()],["second"])
        self.assertEqual(store.get_trip("first"),original)

    def test_actual_page_switch_and_return_prepopulation(self):
        r=cross_city();r["map_sources"]=["amap"]
        r["constraints"].update(return_time="19:00",station_buffer=0,transfer_minutes=0)
        self.assertTrue(store.save_trip(r,"测试正稿")[0])
        ident=r["_local_id"]
        with patch.multiple(config,AMAP_KEY="",ZHIPU_API_KEY=""),patch.object(digest,"cache_for",side_effect=lambda city:(city,None)),patch.object(digest,"fetch_digest",return_value={"status":"empty","items":[],"message":"离线界面测试"}):
            a=AppTest.from_file(str(Path(__file__).parent/"app.py"),default_timeout=20).run()
            a.button(key="top_recent").click().run()
            a.button(key="sopen_"+ident).click().run()
            self.assertFalse(a.exception)
            self.assertIn("每日行程",[t.label for t in a.tabs])
            self.assertEqual(a.session_state["result"]["map_sources"],["amap"])
            a.button(key="result_save").click().run()
            self.assertEqual(a.session_state["page"],"recent")
            self.assertEqual(a.text_input(key="save_name").value,"测试正稿")
            a.button(key="sopen_"+ident).click().run()
            a.button(key="revise_conditions").click().run()
            self.assertFalse(a.exception)
            self.assertTrue(a.session_state["f_has_return"])
            self.assertEqual(a.session_state["f_return_time"],datetime.time(19,0))
            self.assertEqual(a.session_state["f_station_buffer"],0)
            self.assertEqual(a.session_state["f_transfer_minutes"],0)
