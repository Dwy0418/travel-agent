"""Local opt-in trip-constraint defaults, not an inferred identity profile."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
import test_planner
import test_store
from travel_agent import agent,config,natural,profile,store


class SavedNeedsStore(TestCase):
    setUp=test_store.Store.setUp
    tearDown=test_store.Store.tearDown

    def test_opt_in_roundtrip_precedence_and_clear(self):
        ok,why=store.save_prefs({"enabled":True,"budget_style":"舒适优先",
                              "needs_enabled":True,"max_walk_km":3,"min_rest_minutes":60,"max_daily_hours":7,
                              "strict_accessibility":True,"unrequested_health_detail":"must not store"})
        self.assertTrue(ok,why)
        saved=store.prefs()
        self.assertTrue(saved["needs_enabled"])
        self.assertEqual(profile.normalize_needs(saved),dict(max_walk_km=3,min_rest_minutes=60,max_daily_hours=7,strict_accessibility=True))
        self.assertNotIn("unrequested_health_detail",store._read("prefs.json"))
        c=agent.build_constraints({"city":"乌鲁木齐市","request":"这次单日步行最多5公里，午休不作要求，不需要全程无障碍"})
        self.assertEqual((c["max_walk_km"],c["min_rest_minutes"],c["max_daily_hours"],c["strict_accessibility"]),(5,0,7,False))
        explicit=agent.build_constraints({"city":"乌鲁木齐市","request":"这次走慢一点","max_walk_km":0,"min_rest_minutes":45,"max_daily_hours":6,"strict_accessibility":False})
        self.assertEqual((explicit["max_walk_km"],explicit["min_rest_minutes"],explicit["max_daily_hours"],explicit["strict_accessibility"]),(0,45,6,False))
        self.assertTrue(store.prefs()["strict_accessibility"]) # one-off override didn't change archive
        self.assertTrue(store.clear_needs()[0])
        self.assertFalse(store.prefs()["needs_enabled"])
        self.assertFalse(store.prefs()["strict_accessibility"])
        self.assertEqual(store.prefs()["budget_style"],"舒适优先")
        off=agent.build_constraints({"city":"乌鲁木齐市"})
        self.assertEqual(profile.normalize_needs(off),profile.NEED_DEFAULTS)

    def test_accessibility_archive_remains_fail_closed_without_data(self):
        store.save_prefs({"needs_enabled":True,"strict_accessibility":True})
        a=agent.TravelAgent()
        with patch.object(a,"_prefetch") as prefetch:
            with self.assertRaisesRegex(agent.AgentError,"无障碍通行"):
                a.run("周末在梅州旅游",{"city":"梅州市","days":2})
            prefetch.assert_not_called()
        self.assertFalse(agent.build_constraints({"city":"梅州市","request":"这次不需要全程无障碍"})["strict_accessibility"])
        self.assertTrue(agent.build_constraints({"city":"梅州市","request":"不需要轮椅，但必须全程无台阶"})["strict_accessibility"])
        self.assertNotIn("需要无障碍设施",natural.extract_companions("这次不需要无障碍"))


class SavedNeedsInterface(TestCase):
    setUp=test_planner.Interface.setUp
    click=test_planner.Interface.click

    def test_explicit_save_fresh_form_load_override_submit_clear(self):
        a=self.a
        a.number_input(key="f_max_walk_km").set_value(2.5).run()
        a.number_input(key="f_min_rest_minutes").set_value(60).run()
        a.number_input(key="f_max_daily_hours").set_value(6.0).run()
        self.click("save_common_needs")
        saved=store.prefs()
        self.assertTrue(saved["needs_enabled"])
        self.assertFalse(saved["enabled"]) # separate from old identity/style preferences
        self.assertEqual(saved["max_walk_km"],2.5)
        # New browser session, same opt-in local data; genuine production page.
        self.a=AppTest.from_file(str(Path(__file__).parent/"app.py"),default_timeout=18).run()
        a=self.a
        self.assertFalse(a.exception)
        self.assertEqual((a.session_state["f_max_walk_km"],a.session_state["f_min_rest_minutes"],a.session_state["f_max_daily_hours"]),(2.5,60,6.0))
        a.text_area(key="f_idea").set_value("去乌鲁木齐市内玩1天，2个朋友，总预算1000元，每日活动不超过7小时").run()
        a.selectbox(key="f_origin").set_value("仅规划市内").run()
        self.assertEqual(a.session_state["f_max_daily_hours"],7)
        a.number_input(key="f_min_rest_minutes").set_value(0).run()
        self.click("fill_common_needs")
        self.assertEqual(a.session_state["f_min_rest_minutes"],0)
        with patch.object(config,"require_keys",return_value=[]),patch.object(agent.TravelAgent,"run_two_stage",side_effect=agent.AgentError("离线界面测试不调用正式修复")) as run:
            self.click("trip_go")
            payload=run.call_args.args[1]
            self.assertEqual((payload["max_walk_km"],payload["min_rest_minutes"],payload["max_daily_hours"]),(2.5,0,7))
        self.assertEqual(store.prefs()["min_rest_minutes"],60)
        # Clear archive without clearing already reviewed trip choices.
        self.a=AppTest.from_file(str(Path(__file__).parent/"app.py"),default_timeout=18).run()
        self.click("clear_common_needs")
        self.assertFalse(store.prefs()["needs_enabled"])

    def test_saved_strict_visible_and_blocks_until_explicit_current_override(self):
        store.save_prefs({"needs_enabled":True,"strict_accessibility":True})
        self.a=AppTest.from_file(str(Path(__file__).parent/"app.py"),default_timeout=18).run()
        a=self.a
        self.assertTrue(a.session_state["f_strict_accessibility"])
        a.text_area(key="f_idea").set_value("去乌鲁木齐市内玩1天，2人，预算1500元").run()
        a.selectbox(key="f_origin").set_value("仅规划市内").run()
        with patch.object(config,"require_keys",return_value=[]),patch.object(agent.TravelAgent,"run_two_stage") as run:
            self.click("trip_go")
            self.assertFalse(run.called)
            self.assertIn("无障碍",a.session_state["_form_hint"])
        a.checkbox(key="f_strict_accessibility").uncheck().run()
        self.click("fill_common_needs")
        self.assertFalse(a.session_state["f_strict_accessibility"])
        self.assertTrue(store.prefs()["strict_accessibility"])
