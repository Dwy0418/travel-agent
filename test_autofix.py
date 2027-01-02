"""兜底规则单测：费用 / 游览时长 / 营业时段 / 交通方式 / 换点排序。

这些规则都是「模型反复写错、由代码直接兜底」的关键路径：
autofix_costs、autofix_dwell、autofix_hours、autofix_route_mode，
以及按 plan_route 真实路线耗时排序的换点 / 换酒店。
"""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from travel_agent import agent, tools, validator


class TravelDayDuplicateAutofix(unittest.TestCase):
    def test_last_flight_day_may_drop_its_only_duplicate_sight(self):
        plan = {"days": [
            {"day": 1, "items": [{"type": "attraction", "name": "国际大巴扎"}]},
            {"day": 2, "items": [{"type": "attraction", "name": "国际大巴扎"}]},
        ]}
        c = {"_publication": True, "origin": "深圳市", "city": "乌鲁木齐市"}
        self.assertEqual(validator.autofix_duplicates(plan, c), 1)
        self.assertEqual(plan["days"][1]["items"], [])


def _item(name, kind="attraction", start="09:00", end="10:30", **extra):
    item = {
        "name": name,
        "type": kind,
        "start": start,
        "end": end,
        "lng": 116.40,
        "lat": 24.27,
        "cost": 0,
        "transport": "driving",
        "open_time": "",
        "walk_km": 1.0,
        "note": "",
    }
    item.update(extra)
    return item


def _plan(days):
    return {"city": "梅州市", "days": days, "tips": []}


def _day(index, items, date_str="2026-12-29"):
    return {"day": index, "date": date_str, "weather_note": "", "items": items}


def _poi_key(keyword, count, city="梅州市"):
    return "search_poi:" + json.dumps(
        {"city": city, "keyword": keyword, "count": count}, sort_keys=True, ensure_ascii=False
    )


def _route_engine(cache=None, minutes=None):
    """造一个只读缓存的 Agent，并把 plan_route 换成按目的坐标给耗时的离线桩。"""
    engine = agent.TravelAgent()
    engine.state = {
        "user_constraints": {"city": "梅州市"},
        "tool_results_cache": dict(cache or {}),
        "trace_log": [],
        "place_names": {},
    }
    calls: list[tuple[float, float]] = []

    def fake_execute(name, args, draft=None):
        calls.append((args.get("origin_lng"), args.get("dest_lng")))
        duration = (minutes or {}).get(round(float(args["dest_lng"]), 3), 20)
        return {
            "success": True,
            "mode": args.get("mode", "driving"),
            "distance_m": 1000,
            "duration_sec": duration * 60,
            "cost_yuan": 10,
        }

    return engine, calls, fake_execute


class CostsAutofix(unittest.TestCase):
    """autofix_costs：漏写的房费 / 餐费按消费档次补估算，不编造店名。"""

    def setUp(self):
        self.cons = {"people": 2, "rooms": 2, "hotel_per_night": 300, "food_per_person_per_day": 150}

    def test_missing_hotel_and_meal_filled_as_estimated(self):
        plan = _plan([
            _day(1, [
                _item("客家博物馆"),
                _item("客家餐馆", "food", "12:00", "13:00"),
            ]),
            _day(2, [_item("雁南飞茶田"), _item("返程面馆", "food", "12:00", "13:00", cost=40)]),
        ])
        fixes = validator.autofix_costs(plan, self.cons)
        hotel = next(it for it in plan["days"][0]["items"] if it["type"] == "hotel")
        meal = next(it for it in plan["days"][0]["items"] if it["type"] == "food")
        self.assertEqual(hotel["cost"], 600.0)  # 300 元/晚 × 2 间
        self.assertEqual(hotel["cost_basis"], "estimated")
        self.assertTrue(hotel["auto_fixed"])
        self.assertEqual(meal["cost"], 150.0)  # 150 元/人/天 × 2 人 ÷ 2 餐
        self.assertEqual(meal["cost_basis"], "estimated")
        self.assertTrue(meal["auto_fixed"])
        self.assertEqual(len(fixes), 2)
        # 最后一天不过夜：不补房费
        self.assertFalse(any(it["type"] == "hotel" for it in plan["days"][1]["items"]))

    def test_existing_amounts_and_free_meals_untouched(self):
        plan = _plan([
            _day(1, [
                _item("客家博物馆"),
                _item("客家酒店", "hotel", "18:00", "18:30", cost=500),
                _item("自带干粮", "food", "12:00", "13:00"),
                _item("腌面馆", "food", "18:00", "19:00", cost=40),
            ]),
            _day(2, [
                _item("雁南飞茶田"),
                _item("酒店二", "hotel", "18:00", "18:30", cost=500),
                _item("茶田餐厅", "food", "12:00", "13:00", cost=60),
            ]),
        ])
        fixes = validator.autofix_costs(plan, self.cons)
        hotel = next(it for it in plan["days"][0]["items"] if it["type"] == "hotel")
        dry = next(it for it in plan["days"][0]["items"] if it["name"] == "自带干粮")
        self.assertEqual(hotel["cost"], 500)
        self.assertEqual(dry["cost"], 0)
        self.assertFalse(dry.get("auto_fixed"))
        self.assertEqual(fixes, [])

    def test_day_without_any_meal_gets_one_estimate(self):
        plan = _plan([
            _day(1, [_item("客家博物馆"), _item("客家酒店", "hotel", "18:00", "18:30", cost=500)]),
            _day(2, [
                _item("雁南飞茶田"),
                _item("酒店二", "hotel", "18:00", "18:30", cost=500),
                _item("茶田餐厅", "food", "12:00", "13:00", cost=60),
            ]),
        ])
        fixes = validator.autofix_costs(plan, self.cons)
        meals = [it for it in plan["days"][0]["items"] if it["type"] == "food"]
        self.assertEqual(len(meals), 1)
        self.assertEqual(meals[0]["cost"], 300.0)  # 150 × 2 人
        self.assertTrue(meals[0]["auto_fixed"])
        self.assertEqual(len(fixes), 1)


class DwellAutofix(unittest.TestCase):
    """autofix_dwell：单日游览 + 交通 + 午休超 8 小时时压缩停留，不删景点不改顺序。"""

    def setUp(self):
        self.cons = {"dwell_hours": 5, "companions": ""}

        def router(name, args):
            return {"success": True, "duration_sec": 600, "cost_yuan": 10}

        self.router = router

    def test_overlong_day_trimmed_in_place(self):
        plan = _plan([
            _day(1, [
                _item("甲", start="09:00", end="11:00"),
                _item("乙", start="11:20", end="13:20"),
                _item("丙", start="13:40", end="15:40"),
            ])
        ])
        trimmed = validator.autofix_dwell(plan, self.cons, router=self.router)
        items = plan["days"][0]["items"]
        self.assertEqual(trimmed, 3)
        self.assertEqual([it["name"] for it in items], ["甲", "乙", "丙"])
        self.assertEqual([it["end"] for it in items], ["10:36", "12:56", "15:16"])
        self.assertTrue(all(it.get("time_trimmed") for it in items))

    def test_short_day_untouched(self):
        plan = _plan([
            _day(1, [
                _item("甲", start="09:00", end="10:00"),
                _item("乙", start="10:30", end="11:30"),
            ])
        ])
        self.assertEqual(validator.autofix_dwell(plan, self.cons, router=self.router), 0)
        self.assertEqual([it["end"] for it in plan["days"][0]["items"]], ["10:00", "11:30"])


class HoursAutofix(unittest.TestCase):
    """autofix_hours：景点时段落在营业时间外时挪进最近开放窗口。"""

    def test_too_early_is_pushed_into_opening_window(self):
        plan = _plan([
            _day(1, [
                _item("博物馆", start="07:00", end="09:00", open_time="09:00-17:00"),
                _item("午餐", "food", "10:00", "11:00"),
            ])
        ])
        self.assertEqual(validator.autofix_hours(plan), 1)
        museum = plan["days"][0]["items"][0]
        self.assertEqual((museum["start"], museum["end"]), ("09:00", "10:00"))
        self.assertTrue(museum.get("time_fixed"))

    def test_unknown_opening_hours_untouched(self):
        plan = _plan([_day(1, [_item("街区", start="07:00", end="09:00")])])
        self.assertEqual(validator.autofix_hours(plan), 0)
        self.assertEqual(plan["days"][0]["items"][0]["start"], "07:00")

    def test_night_only_venue_moved_to_day_end(self):
        plan = _plan([
            _day(1, [
                _item("夜景", start="10:00", end="11:00", open_time="19:00-23:00"),
                _item("晚餐", "food", "17:00", "18:00"),
            ])
        ])
        self.assertEqual(validator.autofix_hours(plan), 1)
        items = plan["days"][0]["items"]
        self.assertEqual(items[-1]["name"], "夜景")
        self.assertEqual(items[-1]["start"], "19:00")


class RouteModeAutofix(unittest.TestCase):
    """autofix_route_mode：步行 / 公交单段超 2 小时改驾车，短途不动。"""

    def test_long_walk_switched_to_driving(self):
        def router(name, args):
            return {"success": True, "duration_sec": 150 * 60, "cost_yuan": 80}

        plan = _plan([
            _day(1, [_item("甲"), _item("乙", start="11:00", end="12:00", transport="walking")])
        ])
        self.assertEqual(validator.autofix_route_mode(plan, router=router), 1)
        second = plan["days"][0]["items"][1]
        self.assertEqual(second["transport"], "driving")
        self.assertTrue(second.get("mode_fixed"))
        self.assertIn("改为驾车", second["note"])

    def test_short_walk_untouched(self):
        def router(name, args):
            return {"success": True, "duration_sec": 12 * 60, "cost_yuan": 0}

        plan = _plan([
            _day(1, [_item("甲"), _item("乙", start="11:00", end="12:00", transport="walking")])
        ])
        self.assertEqual(validator.autofix_route_mode(plan, router=router), 0)
        self.assertEqual(plan["days"][0]["items"][1]["transport"], "walking")


class RouteRanking(unittest.TestCase):
    """换点 / 换酒店按 plan_route 真实路线耗时排序，并复用工具缓存。"""

    def test_pick_by_route_prefers_shorter_drive(self):
        engine, calls, fake = _route_engine(minutes={116.410: 45, 116.430: 12})
        candidates = [
            {"name": "直线更近", "lng": 116.410, "lat": 24.270},
            {"name": "车程更短", "lng": 116.430, "lat": 24.270},
        ]
        with patch.object(tools, "execute_tool", fake):
            poi = engine._pick_by_route((116.400, 24.270), candidates)
        self.assertEqual(poi["name"], "车程更短")
        self.assertEqual(len(calls), 2)  # 每个候选各查一次

    def test_route_result_is_cached(self):
        engine, calls, fake = _route_engine(minutes={116.410: 45, 116.430: 12})
        candidates = [
            {"name": "甲", "lng": 116.410, "lat": 24.270},
            {"name": "乙", "lng": 116.430, "lat": 24.270},
        ]
        with patch.object(tools, "execute_tool", fake):
            engine._pick_by_route((116.400, 24.270), candidates)
            engine._pick_by_route((116.400, 24.270), candidates)
        self.assertEqual(len(calls), 2)  # 第二轮全部命中缓存，不再发请求

    def test_placeholder_venue_replaced_by_route_time(self):
        pois = [
            {"name": "路口面馆", "lng": 116.410, "lat": 24.270, "type": "餐饮"},
            {"name": "湖边菜馆", "lng": 116.430, "lat": 24.270, "type": "餐饮"},
        ]
        engine, _calls, fake = _route_engine(
            cache={_poi_key("美食", 8): {"success": True, "pois": pois}},
            minutes={116.410: 40, 116.430: 8},
        )
        plan = _plan([_day(1, [_item("当地餐厅", "food", "12:00", "13:00")])])
        with patch.object(tools, "execute_tool", fake):
            replaced = engine._replace_placeholder_venues(plan)
        self.assertEqual(replaced, 1)
        self.assertEqual(plan["days"][0]["items"][0]["name"], "湖边菜馆")

    def test_far_hotel_swapped_by_route_time(self):
        hotels = [
            {"name": "直线近但绕路", "lng": 116.60, "lat": 24.30, "type": "住宿"},
            {"name": "车程短的酒店", "lng": 116.70, "lat": 24.30, "type": "住宿"},
        ]
        engine, _calls, fake = _route_engine(
            cache={_poi_key("酒店", 6): {"success": True, "pois": hotels}},
            minutes={116.600: 95, 116.700: 20, 116.950: 120},
        )
        plan = _plan([
            _day(1, [
                _item("远郊景区", start="09:00", end="11:00", lng=116.40, lat=24.27),
                _item("远郊酒店", "hotel", "19:30", "20:00", lng=116.95, lat=24.295, cost=300),
            ]),
            _day(2, [_item("城区景点", start="09:00", end="11:00")]),
        ])
        with patch.object(tools, "execute_tool", fake):
            notices = engine._swap_far_hotel(plan, {"city": "梅州市"})
        hotel = plan["days"][0]["items"][1]
        self.assertEqual(hotel["name"], "车程短的酒店")
        self.assertEqual(hotel["cost"], 0)
        self.assertEqual(hotel["cost_basis"], "unknown")
        self.assertEqual(hotel["swapped_from"], "远郊酒店")
        self.assertTrue(notices)
        self.assertIn("车程约", notices[0])

    def test_far_hotel_kept_when_no_route_gain(self):
        hotels = [{"name": "更远且更慢", "lng": 117.20, "lat": 24.30, "type": "住宿"}]
        engine, _calls, fake = _route_engine(
            cache={_poi_key("酒店", 6): {"success": True, "pois": hotels}},
            minutes={117.200: 150, 116.950: 60},
        )
        plan = _plan([
            _day(1, [
                _item("远郊景区", start="09:00", end="11:00", lng=116.40, lat=24.27),
                _item("远郊酒店", "hotel", "19:30", "20:00", lng=116.95, lat=24.295, cost=300),
            ]),
            _day(2, [_item("城区景点", start="09:00", end="11:00")]),
        ])
        with patch.object(tools, "execute_tool", fake):
            notices = engine._swap_far_hotel(plan, {"city": "梅州市"})
        self.assertEqual(notices, [])
        self.assertEqual(plan["days"][0]["items"][1]["name"], "远郊酒店")


class PrefetchRetry(unittest.TestCase):
    """预取失败时串行补查：E01 的「室内占比」死循环就是博物馆整组候选丢失造成的。"""

    def test_missing_keyword_group_is_retried(self):
        engine = agent.TravelAgent(chat=lambda *a, **k: ({}, {}))
        engine.state = {"tool_results_cache": {}, "trace_log": [], "place_names": {}}
        attempts = {"博物馆": 0}

        def fake_execute(name, args, draft=None):
            if name == "get_weather":
                return {"success": True, "days": []}
            keyword = str(args.get("keyword") or "")
            if keyword == "博物馆":
                attempts["博物馆"] += 1
                if attempts["博物馆"] == 1:
                    return {"success": False, "error": "接口限流"}
                return {"success": True, "pois": [
                    {"name": "中国客家博物馆", "lng": 116.12, "lat": 24.29},
                    {"name": "梅州市华侨博物馆", "lng": 116.13, "lat": 24.28},
                ]}
            return {"success": True, "pois": [{"name": f"{keyword}候选", "lng": 116.12, "lat": 24.29}]}

        cons = {
            "city": "梅州市", "lng": 116.12, "lat": 24.29, "days": 2,
            "start_date": "2026-12-30", "indoor": True,
        }
        with patch.object(tools, "execute_tool", fake_execute):
            engine._prefetch(cons)
        pois = engine.state["prefetch"]["pois"]
        self.assertEqual(len(pois.get("博物馆") or []), 2)
        self.assertTrue(
            any("补查" in str(entry.get("line")) for entry in engine.state["trace_log"]),
            [entry.get("line") for entry in engine.state["trace_log"]],
        )


class IndoorShortfall(unittest.TestCase):
    """室内候选不够时不再把行程打回重排，而是明确告知用户。"""

    def _engine(self, extra_indoor: int):
        pois = [{"name": "中国客家博物馆", "lng": 116.12, "lat": 24.29, "type": "风景名胜;博物馆"}]
        pois += [
            {"name": f"梅州市华侨博物馆{index}", "lng": 116.13 + index / 100, "lat": 24.28}
            for index in range(extra_indoor)
        ]
        engine = agent.TravelAgent(chat=lambda *a, **k: ({}, {}))
        engine.state = {
            "tool_results_cache": {_poi_key("博物馆", 6): {"success": True, "pois": pois}},
            "trace_log": [],
            "place_names": {},
        }
        return engine

    def _plan(self):
        return _plan([
            _day(1, [_item("中国客家博物馆"), _item("嘉应古城")]),
            _day(2, [_item("剑英公园"), _item("梅州千佛塔")]),
        ])

    def test_short_list_explained_not_replanned(self):
        note = self._engine(0)._indoor_shortfall(self._plan(), {"indoor": True})
        self.assertIsNotNone(note)
        self.assertIn("室内点位", note)

    def test_enough_spare_candidates_still_replanned(self):
        self.assertIsNone(self._engine(1)._indoor_shortfall(self._plan(), {"indoor": True}))

    def test_without_indoor_preference_no_note(self):
        self.assertIsNone(self._engine(0)._indoor_shortfall(self._plan(), {}))


class CodeChangeReport(unittest.TestCase):
    """collect_code_changes：结果页要能说清哪些条目被换、哪些金额是估算。"""

    def test_reports_replaced_adjusted_and_estimated(self):
        plan = _plan([
            _day(1, [
                _item("替换后的景点", swapped_from="原景点"),
                _item("压缩过的景点", time_trimmed=True),
                _item("客家餐馆", "food", cost=150, cost_basis="estimated", auto_fixed=True),
                _item("免费公园", cost=0, cost_basis="free"),
            ])
        ])
        changes = agent.collect_code_changes(plan)
        self.assertEqual(changes["replaced"], ["第 1 天「替换后的景点」替换了「原景点」"])
        self.assertTrue(any("停留时长被压缩" in line for line in changes["adjusted"]))
        self.assertTrue(any("金额为程序估算" in line for line in changes["adjusted"]))
        self.assertEqual(changes["estimated"], ["第 1 天「客家餐馆」¥150（估算）"])

    def test_clean_itinerary_reports_nothing(self):
        plan = _plan([_day(1, [_item("客家博物馆", cost=60, cost_basis="confirmed")])])
        self.assertEqual(
            agent.collect_code_changes(plan), {"replaced": [], "adjusted": [], "estimated": []}
        )


if __name__ == "__main__":
    unittest.main()
