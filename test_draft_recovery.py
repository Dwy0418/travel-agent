"""E04 未确认行程的离线端到端回归。只替换模型与外部数据源。"""
import json
import unittest
from datetime import date, timedelta
from unittest.mock import Mock, patch

from travel_agent import agent, config, hotels, llm, official, tools


SIGHTS = ("熊猫基地", "成都博物馆", "武侯祠", "杜甫草堂", "人民公园", "金沙遗址博物馆")
MEALS = ("陈麻婆豆腐", "钟水饺", "龙抄手", "赖汤圆", "夫妻肺片", "蜀九香")
HOTEL = "锦江宾馆"
BROKEN = ({"content": '{"days":[{"day":1,"items":['}, {"finish_reason": "length"})


def draft(*days):
    return {"content": json.dumps({"city": "成都市", "days": days}, ensure_ascii=False)}, {}


def day(number, sight):
    # 故意给出无来源金额，恢复流程必须重新通过地图核价。
    item = dict(type="attraction", name=sight, start="09:30", end="11:00", cost=999)
    return {"day": number, "items": [item]}


class DraftRecovery(unittest.TestCase):
    def setUp(self):
        self.dates = [(date.today() + timedelta(days=i)).isoformat() for i in (1, 2, 3)]
        self.constraints = dict(city="成都市", days=3, people=3, budget=4500,
                                companions="朋友同行", preferences="美食为主", start_date=self.dates[0])
        self.sights = SIGHTS
        self.chat = Mock()
        self.enterContext(patch.object(agent, "_prefs", return_value={}))
        self.enterContext(patch.multiple(config, AMAP_KEY="", TENCENT_MAP_KEY="", GEOAPIFY_API_KEY="",
                                         MAP_PROVIDER="auto", ZHIPU_API_KEY="offline"))
        self.enterContext(patch.object(hotels, "catalog", return_value=[]))
        self.enterContext(patch.object(hotels, "quote", return_value=(None, "缺少同日房价")))
        self.enterContext(patch.object(official, "_read", side_effect=AssertionError("禁止查询官网")))
        self.enterContext(patch.object(tools, "_get_json", side_effect=AssertionError("禁止网络请求")))
        self.execute = self.enterContext(patch.object(tools, "execute_tool", side_effect=self.fake_tool))

    def fake_tool(self, name, args, **kwargs):
        if name == "geocode":
            return dict(success=True, name="成都市", city="成都市", lng=104.06, lat=30.67)
        if name == "get_weather":
            return dict(success=True, days=[dict(date=d, is_outdoor_ok=True, rain_prob=0,
                                                  min_temp=16, max_temp=23) for d in self.dates])
        if name == "search_poi":
            keyword = args["keyword"]
            if keyword == "酒店":
                names, category, prices = [HOTEL], "酒店", {}
            elif keyword == "美食":
                names, category, prices = MEALS, "餐厅", {"charge": "31 CNY/person"}
            else:
                names, category, prices = self.sights, "景点", {"fee": "no"}
            lat = {"景点": 30.671, "餐厅": 30.672, "酒店": 30.673}[category]
            pois = [dict(name=n, type=category, address=f"锦江路{i}号", open_time="", cost=None,
                         lng=104.06 + i / 1000, lat=lat,
                         price_source="离线地图", **prices) for i, n in enumerate(names)]
            return dict(success=True, keyword=keyword, pois=pois, count=len(pois))
        if name == "plan_route":
            mode = args["mode"]
            return dict(success=True, distance_m=500, duration_sec=300, mode=mode,
                        cost_yuan=0 if mode == "walking" else 10)
        self.fail(f"未定义的工具调用 {name}")

    def plan(self):
        return agent.TravelAgent(chat=self.chat).run("美食 + 熊猫基地", self.constraints)

    def assert_complete(self, result):
        self.assertEqual(result["status"], "needs_adjustment", result["issues"])
        self.assertEqual(result["budget"]["budget_status"], "incomplete")
        self.assertTrue(all("费用尚有" in issue for issue in result["issues"]), result["issues"])
        self.assertFalse(result["constraints"]["pet"])
        days = result["itinerary"]["days"]
        self.assertEqual([d["day"] for d in days], [1, 2, 3])
        self.assertEqual([d["date"] for d in days], self.dates)
        self.assertIn("plan_route", [call.args[0] for call in self.execute.call_args_list])
        visits = []
        for number, current in enumerate(days, start=1):
            items = current["items"]
            attrs = [i for i in items if i["type"] == "attraction"]
            self.assertTrue(attrs, f"第 {number} 天缺景点")
            for item in attrs:
                self.assertIn(item["name"], self.sights)
                self.assertEqual(item["cost"], 0)
                visits.append(item["name"])
            meals = [i for i in items if i["type"] == "food"]
            self.assertTrue(meals)
            for meal in meals:
                self.assertIn(meal["name"], MEALS)
                self.assertEqual(meal["cost"], 31 * 3)
            if number < 3:
                rooms = [i for i in items if i["type"] == "hotel"]
                self.assertEqual([i["name"] for i in rooms], [HOTEL])
                self.assertIsNone(rooms[0]["cost"])
        self.assertEqual(len(visits), len(set(visits)))
        self.assertIn("熊猫基地", visits)
        self.assertNotIn("hotel", result["budget"]["breakdown"])
        self.assertIn(HOTEL, result["budget"]["unknown_items"])
        return days

    def test_complete_draft_needs_no_retry(self):
        self.chat.return_value = draft(*(dict(day(n, SIGHTS[n - 1]), date=d)
                                         for n, d in enumerate(self.dates, 1)))
        self.assert_complete(self.plan())
        self.assertEqual(self.chat.call_count, 1)

    def test_recovered_afternoon_window_is_preserved(self):
        self.constraints["confirmed"] = True
        self.sights = SIGHTS[:3]
        def afternoon_only(name, args, **kwargs):
            data = self.fake_tool(name, args, **kwargs)
            for poi in data.get("pois", []):
                if poi["name"] == SIGHTS[2]:
                    poi["open_time"] = "14:00-17:00"
            return data
        self.execute.side_effect = afternoon_only
        self.chat.return_value = draft(day(1, SIGHTS[0]), day(3, SIGHTS[1]))
        days = self.assert_complete(self.plan())
        visit = next(i for i in days[1]["items"] if i["type"] == "attraction")
        self.assertEqual((visit["name"], visit["start"]), (SIGHTS[2], "14:30"))

    def test_date_only_second_day_not_moved_to_first(self):
        second = day(2, SIGHTS[1])
        second.pop("day")
        second["date"] = self.dates[1]
        self.chat.return_value = draft(second, day(3, SIGHTS[2]))
        days = self.assert_complete(self.plan())
        self.assertIn(SIGHTS[1], [i["name"] for i in days[1]["items"]])

    def test_failed_route_queried_at_most_twice_per_plan(self):
        self.execute.return_value = {"success": False, "error": "路线超时"}
        self.execute.side_effect = None
        planner = agent.TravelAgent(chat=self.chat)
        location = dict(origin_lng=104.01, origin_lat=30.6, dest_lng=104.12, dest_lat=30.7, mode="driving")
        for _ in range(5):
            self.assertFalse(planner._validate_router("plan_route", location)["success"])
        self.assertEqual(self.execute.call_count, 2)

    def test_valid_mixed_days_are_kept_when_repairing_missing_day(self):
        self.constraints["confirmed"] = True
        first = day(1, SIGHTS[0])
        first["items"].append(dict(type="food", start="12:00", end="13:00", name=MEALS[2]))
        self.chat.return_value = draft(first, day(3, SIGHTS[1]))
        days = self.assert_complete(self.plan())
        self.assertIn(MEALS[2], [i["name"] for i in days[0]["items"]])

    def test_missing_middle_day_and_meal_only_day_keep_valid_visits(self):
        lunch = dict(type="food", name=MEALS[1], start="12:00", end="13:00", cost=900)
        for middle in ([], [{"day": 2, "items": [lunch]}]):
            with self.subTest(middle=middle):
                self.chat.reset_mock()
                self.chat.return_value = draft(day(1, SIGHTS[0]), *middle, day(3, SIGHTS[1]))
                days = self.assert_complete(self.plan())
                self.assertIn(SIGHTS[0], [i["name"] for i in days[0]["items"]])
                self.assertIn(SIGHTS[1], [i["name"] for i in days[2]["items"]])
                self.assertLessEqual(self.chat.call_count, 2)

    def test_repeated_truncation_uses_map_after_at_most_one_resend(self):
        self.chat.return_value = BROKEN
        for limit in (1, 10):
            with self.subTest(limit=limit), patch.object(config, "MAX_ITERATIONS", limit):
                self.chat.reset_mock()
                self.assert_complete(self.plan())
                self.assertLessEqual(self.chat.call_count, min(2, limit))

    def test_unavailable_immediately_uses_map(self):
        self.chat.side_effect = llm.LLMUnavailable("模型读取超时")
        result = self.plan()
        self.assert_complete(result)
        self.assertTrue(result["map_only_plan"])
        self.assertIn("地图候选自动排程", result["markdown"])
        self.assertTrue(any("地图结果" in line for line in result["code_changes"]["adjusted"]))
        self.assertEqual(self.chat.call_count, 1)

    def test_slow_pace_keeps_reserved_sight_and_avoids_extra_model_call(self):
        self.constraints["companions"] = "带老人"
        first = day(1, SIGHTS[0])
        first["items"].extend([
            dict(type="attraction", name=SIGHTS[4], start="12:00", end="13:00"),
            dict(type="attraction", name=SIGHTS[3], start="14:30", end="16:00", reserved="14:30-16:00"),
        ])
        self.chat.return_value = draft(first, day(2, SIGHTS[1]), day(3, SIGHTS[2]))
        days = self.assert_complete(self.plan())
        self.assertEqual([i["name"] for i in days[0]["items"] if i["type"] == "attraction"], [SIGHTS[0], SIGHTS[3]])
        self.assertEqual(self.chat.call_count, 1)

    def test_authentication_failure_propagates(self):
        self.chat.side_effect = llm.LLMError("鉴权失败")
        for confirmed in (False, True):
            with self.subTest(confirmed=confirmed):
                self.chat.reset_mock()
                self.constraints["confirmed"] = confirmed
                with self.assertRaises(agent.AgentError):
                    self.plan()
                self.assertEqual(self.chat.call_count, 1)

    def test_too_few_distinct_sights_never_reports_success(self):
        self.sights = SIGHTS[:2]
        self.chat.return_value = draft(day(1, self.sights[0]), day(3, self.sights[1]))
        result = self.plan()
        self.assertNotEqual(result["status"], "ok")
        self.assertTrue(result["issues"])


if __name__ == "__main__":
    unittest.main()
