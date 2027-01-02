"""离线回归用例。运行 python -m unittest -v test_planner。"""

from copy import deepcopy
from datetime import date, timedelta
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch, Mock

from streamlit.testing.v1 import AppTest
import app
from travel_agent import agent, config, digest, pdf_export, revisions, studio, tools, validator
from selftest import GOOD_PLAN, as_text, install_fakes, START

ROOT = Path(__file__).parent


def slot(start, end, name="景点", **kw):
    return dict(name=name, type="attraction", start=start, end=end) | kw


def trip(items):
    return {
        "itinerary": {"days": [{"day": 1, "items": items}]},
        "constraints": {"city": "北京市", "budget": 3000},
        "status": "ok",
        "budget": {"total": 0},
    }


def items_of(plan):
    return plan["itinerary"]["days"][0]["items"]


class Clock(TestCase):
    def fix(self, *items):
        return validator.autofix_times(trip(list(items))["itinerary"])

    def test_end_before_start_without_overlap(self):
        item = slot("12:30", "12:00", type="food")
        self.assertEqual(self.fix(item), 1)
        self.assertEqual(item["end"], "13:30")

    def test_bad_text_and_idempotence(self):
        item = slot("不详", "")
        self.assertEqual(self.fix(item), 1)
        self.assertEqual(item["start"], "09:00")
        self.assertEqual(self.fix(item), 0)

    def test_midday_window(self):
        item = slot("10:30", "11:30", open_time="09:00-12:00 13:00-17:00")
        self.fix(slot("09:00", "11:30"), item)
        self.assertEqual((item["start"], item["end"]), ("13:00", "14:00"))

    def test_cross_city_boundary(self):
        item = slot("16:00", "17:00")
        train = slot("17:30", "19:00", long_haul="return")
        self.fix(slot("14:00", "17:00"), item, train)
        self.assertEqual((item["start"], train["start"]), ("16:00", "17:30"))

    def test_earlier_reserved_transport(self):
        it = slot("09:00", "10:00")
        self.fix(slot("07:00", "10:00", long_haul="departure"), it)
        self.assertEqual(it["start"], "10:00")

    def test_never_spill_outside_day(self):
        it = slot("17:30", "16:00")
        self.assertEqual(self.fix(it), 0)

    def test_unknown_hours_not_certified(self):
        errors, pending = revisions.check_day({"day": 1, "items": [slot("09:00", "10:00")]}, {})
        self.assertFalse(errors)
        self.assertEqual(pending, ["景点"])


class Edits(TestCase):
    def setUp(self):
        self.plan = trip([slot("09:30", "11:00"), slot("12:00", "13:00", "午餐", type="food")])
        self.plan["itinerary"]["days"].append(dict(day=2, items=[slot("10:00", "12:00", "看展")]))

    def test_original_and_other_day_unchanged(self):
        before = deepcopy(self.plan)
        new = revisions.delay(self.plan, 1, 1, 60)
        self.assertEqual(self.plan, before)
        self.assertEqual(items_of(new)[1]["start"], "13:00")
        self.assertEqual(items_of(new)[0], items_of(self.plan)[0])
        self.assertEqual(new["itinerary"]["days"][1], before["itinerary"]["days"][1])

    def test_block_if_closed(self):
        items_of(self.plan)[1].update(open_time="10:00-13:00")
        with self.assertRaises(revisions.Conflict):
            revisions.delay(self.plan, 1, 0, 30)
        self.assertEqual(items_of(self.plan)[0]["start"], "09:30")

    def test_locked_activity(self):
        items_of(self.plan)[1]["locked"] = True
        self.assertEqual(items_of(revisions.delay(self.plan, 1, 0, 30))[1]["start"], "12:00")
        with self.assertRaises(revisions.Conflict):
            revisions.delay(self.plan, 1, 0, 90)
        with self.assertRaises(revisions.Conflict):
            revisions.delay(self.plan, 1, 1, 15)

    def test_protect_return(self):
        items_of(self.plan).append(slot("13:45", "16:00", "返程", long_haul="return"))
        with self.assertRaises(revisions.Conflict):
            revisions.delay(self.plan, 1, 0, 30)

    def test_replan_whitelist(self):
        candidate = deepcopy(self.plan)
        items_of(candidate)[0].update(name="新景点", cost=120)
        candidate["itinerary"]["days"][1]["items"][0]["name"] = "不应覆盖"
        new = revisions.merge_day(self.plan, candidate, 1)
        self.assertEqual(new["itinerary"]["days"][1], self.plan["itinerary"]["days"][1])
        self.assertEqual(new["budget"]["total"], 120)
        self.assertEqual(items_of(new)[0]["name"], "新景点")

    def test_reject_on_budget_or_failure(self):
        for case in ("budget", "status", "no_date", "dupe"):
            other = deepcopy(self.plan)
            if case == "budget":
                items_of(other)[0]["cost"] = 5000
            elif case == "status":
                other["status"] = "max_iterations"
            elif case == "no_date":
                other["itinerary"]["days"].pop(0)
            else:
                items_of(other)[0]["name"] = "看展"
            with self.assertRaises(revisions.Conflict):
                revisions.merge_day(self.plan, other, 1)


class Engine(TestCase):
    def test_prefer_manual_edits(self):
        data = agent.build_constraints(
            dict(city="杭州市", days=3, people=3, budget=2100, request="2人玩2天，人均500", confirmed=True)
        )
        self.assertEqual((data["days"], data["people"], data["budget"]), (3, 3, 2100))

    def test_preview_uses_only_attractions(self):
        engine = agent.TravelAgent()
        engine.state = {
            "prefetch": {
                "pois": {
                    "酒店": [dict(name="酒店", lng=121.0, lat=31.0)],
                    "景点": [
                        dict(name="展馆", lng=120.0, lat=30.0, open_time="13:00-17:00"),
                        dict(name="公园", lng=121.0, lat=31.0),
                    ],
                }
            }
        }
        days = engine._fallback_outline(dict(days=1, start_date=START))
        self.assertEqual([it["name"] for it in days[0]["items"]], ["公园", "展馆"])

    def test_preview_no_model_request_and_single_final(self):
        chat = Mock(return_value=({"role": "assistant", "content": as_text(GOOD_PLAN)}, {}))
        engine = agent.TravelAgent(chat=chat)
        with patch.object(tools, "execute_tool"):
            install_fakes()
            orig = tools.execute_tool

            def handle(name, args, *a, **kw):
                if name == "search_poi":
                    names = ["文化公园", "中国客家博物馆", "客家美术馆", "雁南飞茶田",
                             "客家公园", "客家午餐", "客家酒店"]
                    return dict(success=True, pois=[dict(name=n, lng=116.12, lat=24.29) for n in names])
                return orig(name, args, *a, **kw)

            tools.execute_tool = handle
            seen = []

            def preview(draft):
                seen.append(draft["status"])
                self.assertEqual(chat.call_count, 0)

            final = engine.run_two_stage(
                "", dict(city="梅州市", people=2, days=2, budget=3000, start_date=START), preview
            )
        self.assertEqual(seen, ["outline"])
        self.assertEqual(chat.call_count, 1)
        self.assertEqual(final["status"], "needs_adjustment")
        self.assertEqual(final["budget"]["budget_status"], "incomplete")
        self.assertTrue(all("费用尚有" in issue for issue in final["issues"]), final["issues"])


class Interface(TestCase):
    def setUp(self):
        p = patch.multiple(config, AMAP_KEY="", ZHIPU_API_KEY="")
        p.start()
        self.addCleanup(p.stop)
        # 条件、偏好、历史都会落到个人数据目录；测试必须用临时目录，否则会读到上一次的存档
        data = patch.dict(os.environ, {"TRAVEL_AGENT_DATA": tempfile.mkdtemp()})
        data.start()
        self.addCleanup(data.stop)
        for fixture in (
            patch.object(digest, "cache_for", side_effect=lambda city: (city, None)),
            patch.object(digest, "fetch_digest", return_value={"status": "empty", "items": [], "message": "离线测试"}),
        ):
            fixture.start()
            self.addCleanup(fixture.stop)
        self.a = AppTest.from_file(str(ROOT / "app.py"), default_timeout=18).run()

    def click(self, key):
        self.a.button(key=key).click().run()
        self.assertFalse(self.a.exception, [x.value for x in self.a.exception])

    def apply_featured(self, index=0):
        """首页卡片现在先进详情再「套用并修改」：按当前交互走一遍，别绕过后端逻辑。"""
        self.click(f"choose_feat_{index}")
        fills = [b.key for b in self.a.button if b.key and b.key.startswith("fill_")]
        self.assertTrue(fills, [b.key for b in self.a.button if b.key])
        self.click(fills[0])

    def test_plain_text_and_local_only(self):
        a = self.a
        a.text_area(key="f_idea").set_value("从深圳出发去北京，2个人玩2天，预算4000元").run()
        self.assertEqual(
            [a.session_state["f_" + x] for x in ("origin", "city", "days", "people", "budget")],
            ["深圳市", "北京市", 2, 2, 4000],
        )
        a.selectbox(key="f_origin").set_value(studio.LOCAL).run()
        a.number_input(key="f_budget").set_value(4600).run()
        self.assertFalse(a.exception)
        with patch.object(config, "require_keys", return_value=[]), patch.object(
            agent.TravelAgent, "run_two_stage", side_effect=agent.AgentError("离线界面测试不调用正式修复")
        ) as run:
            self.click("trip_go")
            self.assertTrue(run.called)
            payload = run.call_args.args[1]
            self.assertEqual(payload["budget"], 4600)
            self.assertEqual(payload["origin"], payload["city"])

    def test_explicit_flight_reference_only_reaches_agent(self):
        a=self.a
        a.text_area(key="f_idea").set_value("从深圳坐飞机往返乌鲁木齐，2个人玩4天，预算8000元").run()
        a.checkbox(key="f_flight_reference_only").set_value(True).run()
        a.number_input(key="f_flight_budget_cap").set_value(4000.0).run()
        with patch.object(config,"require_keys",return_value=[]),patch.object(agent.TravelAgent,"run_two_stage",side_effect=agent.AgentError("离线界面测试不调用正式修复")) as run:
            self.click("trip_go")
            self.assertTrue(run.called)
            payload=run.call_args.args[1]
            self.assertTrue(payload["flight_reference_only"])
            self.assertEqual(payload["flight_budget_cap"],4000)

    def test_explicit_self_arranged_meals_reach_agent(self):
        a = self.a
        a.text_area(key="f_idea").set_value("乌鲁木齐当地一日游，两个人预算1500元").run()
        a.selectbox(key="f_origin").set_value(studio.LOCAL).run()
        a.text_input(key="f_dietary").set_value("花生过敏").run()
        a.checkbox(key="f_self_arranged_meals").set_value(True).run()
        a.number_input(key="f_self_meal_budget_pp_day").set_value(80.0).run()
        with patch.object(config, "require_keys", return_value=[]), patch.object(
            agent.TravelAgent, "run_two_stage", side_effect=agent.AgentError("离线界面测试不调用正式修复")
        ) as run:
            self.click("trip_go")
            self.assertTrue(run.called)
            payload = run.call_args.args[1]
            self.assertTrue(payload["self_arranged_meals"])
            self.assertEqual(payload["self_meal_budget_pp_day"], 80)
            self.assertEqual(payload["origin"], payload["city"])

    def test_luxury_choices_and_manual_budget(self):
        a = self.a
        a.selectbox(key="f_budget_style").set_value("品质奢华").run()
        self.assertEqual(a.session_state["f_budget"], 14000)
        a.text_input(key="f_dietary").set_value("不吃辣").run()
        a.number_input(key="f_budget").set_value(5000).run()
        a.selectbox(key="f_hotel_style").set_value("品质酒店").run()
        self.assertEqual(a.session_state["f_budget"], 5000)
        self.assertTrue(a.session_state["f_budget_custom"])
        self.assertEqual(a.session_state["f_dietary"], "不吃辣")

    def test_hotel_room_count_and_requirements_reach_plan(self):
        a = self.a
        a.text_area(key="f_idea").set_value("去梅州玩两天").run()
        a.selectbox(key="f_origin").set_value(studio.LOCAL).run()
        a.number_input(key="f_people").set_value(4).run()
        self.assertEqual(a.session_state["f_rooms"], 2)
        a.number_input(key="f_rooms").set_value(3).run()
        a.text_input(key="f_hotel_requirements").set_value("电梯、禁烟、两张床").run()
        with patch.object(config, "require_keys", return_value=[]), patch.object(
            agent.TravelAgent, "run_two_stage", side_effect=agent.AgentError("离线界面测试不调用正式修复")
        ) as run:
            self.click("trip_go")
            self.assertTrue(run.called)
            payload = run.call_args.args[1]
            self.assertEqual(payload["rooms"], 3)
            self.assertEqual(payload["hotel_requirements"], "电梯、禁烟、两张床")
            self.assertEqual(payload["hotel_style"], "交通方便")
            self.assertEqual(payload["budget_style"], "均衡性价比")

    def test_one_sentence_picks_luxury_without_extra_form_work(self):
        a = self.a
        a.text_area(key="f_idea").set_value("去梅州玩两天，不差钱，住最好的酒店").run()
        self.assertEqual(a.session_state["f_budget_style"], "品质奢华")
        self.assertEqual(a.session_state["f_hotel_style"], "品质酒店")
        self.assertEqual(a.session_state["f_budget"], 14000)
        self.assertIsNone(a.session_state["f_origin"])

    def test_template_edit_roundtrip(self):
        a = self.a
        self.apply_featured()
        feat = app._monthly_featured(date.today().month)[0]["payload"]
        self.assertEqual(a.session_state["f_days"], feat["days"])
        self.assertEqual(a.session_state["f_budget"], feat["budget"])
        self.click("use_example")
        before = deepcopy(a.session_state["result"])
        self.click("pin_1")
        self.assertTrue(items_of(a.session_state["result"])[0]["locked"])
        self.click("undo_trip")
        self.click("delay_1")
        changed = deepcopy(a.session_state["result"])
        self.assertEqual(items_of(changed)[0]["start"], "10:00")
        self.assertEqual(changed["itinerary"]["days"][1:], before["itinerary"]["days"][1:])
        self.assertTrue(pdf_export.build_itinerary_pdf(changed).startswith(b"%PDF"))
        self.click("result_home")
        self.click("top_recent")
        self.click("load_0")
        self.assertEqual(items_of(a.session_state["result"])[0]["start"], "10:00")

    def test_routing(self):
        self.click("top_dest")
        self.click("top_home")
        self.click("top_dest")
        self.click("top_home")
        self.apply_featured()
        feat = app._monthly_featured(date.today().month)[0]["payload"]
        self.assertEqual(self.a.session_state["f_city"], feat["city"])

    def test_targeted_payload_and_error_recovery(self):
        a = self.a
        self.apply_featured()
        self.click("use_example")
        result = deepcopy(a.session_state["result"])
        result.pop("example")
        a.session_state["result"] = result
        a.run()
        with patch.object(config, "require_keys", return_value=[]), patch.object(
            agent.TravelAgent, "run", side_effect=agent.AgentError("模拟失败")
        ) as run:
            self.click("regen_day_2")
            self.assertTrue(run.called)
            self.assertEqual(run.call_args.args[1]["edit_day"], 2)
            day2_name = result["itinerary"]["days"][1]["items"][0]["name"]
            self.assertIn(day2_name, run.call_args.args[1]["edit_context"])
            if "_agent_job" in a.session_state:
                a.session_state["_agent_job"].finished.wait(3)
                a.run()
        self.assertEqual(a.session_state["result"]["itinerary"], result["itinerary"])
