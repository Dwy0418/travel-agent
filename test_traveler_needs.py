"""Optional traveler-needs presets and whole planner entrypoint regression."""
import unittest
from unittest.mock import patch
from travel_agent import agent, profile, validator, recovery, place_sources
import test_planner


class NeedsTest(unittest.TestCase):
    def test_composition_does_not_decide_conflicts(self):
        result = profile.scenarios_suggestions(["学生 / 省钱旅行", "品质度假 / 私享体验",
                                               "陪伴长辈 / 轻松出游"])
        self.assertNotIn("budget_style", result)
        self.assertNotIn("hotel_style", result)
        self.assertEqual(result["pace"], "轻松慢游")
        self.assertEqual(result["min_rest_minutes"], 60)

    def test_absolutely_stated_requirements_fill_defaults_but_confirmed_fields_win(self):
        text="每天最多走3公里，中午至少休息1小时，每天活动最多6小时"
        self.assertEqual(profile.infer_needs(text),{"max_walk_km":3,"min_rest_minutes":60,"max_daily_hours":6})
        c=agent.build_constraints(dict(city="梅州市",request=text,confirmed=True,max_walk_km=4))
        self.assertEqual(c["max_walk_km"],4)
        self.assertEqual(c["min_rest_minutes"],60)
        self.assertEqual(c["daily_hours"],6)

    def test_source_backed_city_free_admission_matches_only_real_poi(self):
        for name in ("嘉应古城","剑英公园","中国客家博物馆","亲水公园","梅州千佛塔"):
            poi=dict(name=name,lng=116.11,lat=24.29)
            fact=place_sources.price(poi,"梅州市","2027-01-04")
            self.assertEqual(fact["price"],0)
            self.assertTrue(fact["price_url"].startswith("https://"))
            self.assertIsNone(place_sources.price(poi,"其他城市","2027-01-04"))
            self.assertIsNone(place_sources.price({"name":name},"梅州市","2027-01-04"))
        self.assertIn("周一闭馆",place_sources.price(dict(name="中国客家博物馆",lng=116.1,lat=24.3),"梅州市","2027-01-04")["hours"])

    def test_structured_constraints_reach_prompt_and_keep_budget(self):
        c = agent.build_constraints(dict(city="梅州市", days=2, people=2, budget=2200,
             confirmed=True, budget_style="品质奢华", max_walk_km=2.5, min_rest_minutes=60, max_daily_hours=6))
        self.assertEqual(c["budget"], 2200)
        self.assertEqual(c["daily_hours"], 6)
        self.assertEqual(c["max_walk_km"], 2.5)
        self.assertEqual(c["min_rest_minutes"], 60)
        text = agent.constraint_lines(c)
        self.assertIn("2.5 公里", text)
        self.assertIn("60 分钟", text)
        self.assertIn("6 小时", text)

    def test_custom_walk_does_not_falsify_distances(self):
        plan = {"days": [{"items": [{"type": "attraction", "name": "必去", "walk_km": 4.5},
            {"type": "attraction", "name": "可选", "walk_km": 1.0}]}]}
        tips = validator.autofix_walk_limit(plan, {"max_walk_km": 2.0, "must_do": "必去"})
        self.assertEqual(len(plan["days"][0]["items"]), 1)
        self.assertEqual(plan["days"][0]["items"][0]["walk_km"], 4.5)
        self.assertIn("不篡改", tips[0])

    def test_validator_checks_walk_rest_and_actual_span(self):
        plan = {"days": [{"items": [
            {"type":"attraction", "name":"馆", "start":"09:00", "end":"10:00", "walk_km":2},
            {"type":"food", "name":"午餐", "start":"12:00", "end":"13:00", "route":{"mode":"walking","distance_m":800}},
            {"type":"rest", "name":"休息","start":"13:00","end":"13:20"},
            {"type":"attraction","name":"公园","start":"16:00","end":"17:00","walk_km":0.5}
        ]}]}
        c = dict(days=1, max_walk_km=2.5, min_rest_minutes=45, max_daily_hours=6, daily_hours=6)
        issues = validator.validate(plan,c,router=lambda *a,**k:{})
        self.assertTrue(any("超过用户明确的 2.5 公里" in i for i in issues),issues)
        self.assertTrue(any("独立休息" in i for i in issues),issues)
        self.assertTrue(any("实际日程" in i for i in issues),issues)

    def test_recovery_schedules_independent_rest_only_in_real_gap(self):
        items = [
            {"type":"attraction","name":"馆","start":"09:00","end":"11:30"},
            {"type":"food","name":"午餐","start":"12:00","end":"13:00",
             "route":{"minutes":30}},
            {"type":"attraction","name":"公园","start":"14:15","end":"16:30",
             "route":{"minutes":15}}
        ]
        plan={"days":[{"items":items}]}
        self.assertEqual(recovery.ensure_publication_rest(plan,{"min_rest_minutes":60}),1)
        rest=next(x for x in items if x["type"]=="rest")
        self.assertEqual((rest["start"],rest["end"]),("13:15","14:15"))
        self.assertEqual(recovery.ensure_publication_rest(plan,{"min_rest_minutes":60}),0)

    def test_strict_accessibility_stops_before_preflight(self):
        planner = agent.TravelAgent()
        for request,payload in [("", {"strict_accessibility":True}),("要全程无障碍",{})]:
            with patch.object(planner, "_prefetch") as prefetch:
                with self.assertRaisesRegex(agent.AgentError, "无障碍通行"):
                    planner.run(request, {"city":"梅州市",**payload})
                prefetch.assert_not_called()


class NeedsInterface(unittest.TestCase):
    # Borrow the production-page fixture without inheriting unrelated tests.
    setUp = test_planner.Interface.setUp
    click = test_planner.Interface.click
    def test_scenario_user_controls_and_payload(self):
        from travel_agent import config
        a = self.a
        a.text_area(key="f_idea").set_value("去梅州玩2天，2个人，预算4000元").run()
        a.selectbox(key="f_origin").set_value("仅规划市内").run()
        a.selectbox(key="f_hotel_style").set_value("特色民宿").run()
        a.multiselect(key="f_scenarios").select("少走路 / 无障碍关注").run()
        self.click("apply_scenarios")
        self.assertEqual(a.session_state["f_budget"],4000)
        self.assertEqual(a.session_state["f_hotel_style"],"特色民宿")
        self.assertEqual(a.session_state["f_pace"],"轻松慢游")
        self.assertEqual(a.session_state["f_max_walk_km"],3.0)
        self.assertEqual(a.session_state["f_min_rest_minutes"],60)
        a.number_input(key="f_max_walk_km").set_value(2.5).run()
        a.number_input(key="f_max_daily_hours").set_value(6.0).run()
        with patch.object(config,"require_keys",return_value=[]),patch.object(agent.TravelAgent,"run_two_stage",side_effect=agent.AgentError("离线界面测试不调用正式修复")) as run:
            self.click("trip_go")
            self.assertTrue(run.called)
            payload=run.call_args.args[1]
            self.assertEqual(payload["max_walk_km"],2.5)
            self.assertEqual(payload["min_rest_minutes"],60)
            self.assertEqual(payload["max_daily_hours"],6.0)
            self.assertEqual(payload["budget"],4000)
            self.assertNotIn("scenarios",payload)

    def test_strict_accessibility_blocks_frontend_submission(self):
        from travel_agent import config
        a=self.a
        a.text_area(key="f_idea").set_value("去梅州玩2天").run()
        a.selectbox(key="f_origin").set_value("仅规划市内").run()
        a.checkbox(key="f_strict_accessibility").check().run()
        with patch.object(config,"require_keys",return_value=[]),patch.object(agent.TravelAgent,"run_two_stage") as run:
            self.click("trip_go")
            run.assert_not_called()
        self.assertIn("无障碍",a.session_state["_form_hint"])
