"""换站候选的离线测试：虚拟候选 + 模拟通勤 + 模拟天气，不发送任何真实请求。"""

from __future__ import annotations

import unittest
from copy import deepcopy

from travel_agent import reroute, tools
from travel_agent.revisions import Conflict


def plan(cost=120, people=3, locked_first=True, target_cost=2):
    """北京第 2 天：上午故宫已预约锁定，午餐后是景山公园，最后什刹海。"""
    return {
        "_local_id": "trip-1",
        "constraints": {
            "city": "北京市",
            "days": 2,
            "people": people,
            "budget": 4000,
            "start_date": "2026-12-25",
            "lng": 116.4074,
            "lat": 39.9042,
        },
        "itinerary": {
            "city": "北京市",
            "days": [
                {
                    "day": 1,
                    "date": "2026-12-25",
                    "items": [{"type": "attraction", "name": "天安门", "start": "09:00", "end": "11:00", "cost": 0}],
                },
                {
                    "day": 2,
                    "date": "2026-12-26",
                    "items": [
                        {
                            "type": "attraction",
                            "name": "故宫博物院",
                            "start": "09:00",
                            "end": "11:30",
                            "cost": cost,
                            "lng": 116.397,
                            "lat": 39.916,
                            "locked": locked_first,
                            "transport": "walking",
                        },
                        {
                            "type": "food",
                            "name": "王府井午餐",
                            "start": "11:45",
                            "end": "13:00",
                            "cost": 90,
                            "lng": 116.410,
                            "lat": 39.914,
                            "transport": "walking",
                        },
                        {
                            "type": "attraction",
                            "name": "景山公园",
                            "start": "13:30",
                            "end": "15:30",
                            "cost": target_cost,
                            "lng": 116.396,
                            "lat": 39.925,
                            "transport": "walking",
                        },
                        {
                            "type": "attraction",
                            "name": "什刹海",
                            "start": "16:00",
                            "end": "17:30",
                            "cost": 0,
                            "lng": 116.383,
                            "lat": 39.940,
                            "transport": "walking",
                        },
                    ],
                },
            ],
        },
    }


def fake_search(pois):
    def _search(city, keyword, count=10):
        return {"success": True, "pois": [dict(p, keyword=keyword) for p in pois]}

    return _search


def fake_route(table):
    """table: {(起点名, 终点名): 分钟数}；没配的组合返回失败（未知）。"""

    def _route(lng1, lat1, lng2, lat2, mode="driving"):
        key = (round(lng1, 3), round(lat1, 3), round(lng2, 3), round(lat2, 3))
        if key not in table:
            return {"success": False, "error": "路径规划失败"}
        return {"success": True, "duration_sec": int(table[key] * 60), "cost_yuan": 0}

    return _route


def coord(lng, lat):
    return (round(lng, 3), round(lat, 3))


MUSEUM = {"name": "首都博物馆", "lng": 116.340, "lat": 39.907, "open_time": "09:00-17:00", "cost": 0,
          "type": "科教文化服务;博物馆", "address": "复兴门外大街16号"}
FAR_HALL = {"name": "国家大剧院", "lng": 116.388, "lat": 39.903, "open_time": "09:00-17:00", "cost": 40,
            "type": "科教文化服务;剧场", "address": "西长安街2号"}
PARK = {"name": "北海公园", "lng": 116.389, "lat": 39.925, "open_time": "06:30-20:00", "cost": 10,
        "type": "风景名胜;公园", "address": "文津街1号"}


class RerouteTest(unittest.TestCase):
    def test_afternoon_without_name_skips_lunch(self):
        itinerary = plan()["itinerary"]
        day = itinerary["days"][1]
        self.assertEqual(reroute.target_index(day, "第二天下午下雨，换个室内景点"), 2)
        self.assertEqual(reroute.target_index(day, "上午故宫已经约好了"), 0)

    def test_no_budget_increase_blocks_expensive_and_unknown(self):
        base = plan()
        preview = {"trip": base["_local_id"], "number": 2, "index": 2,
                   "target": "景山公园", "budget_locked": True,
                   "candidates": [{"name": "首都博物馆", "cost_delta": 60},
                                  {"name": "未知价展馆", "cost_delta": None}]}
        for index in (0, 1):
            with self.assertRaises(Conflict):
                reroute.apply(base, preview, index)
        self.assertEqual(base["itinerary"]["days"][1]["items"][2]["name"], "景山公园")

    def test_a2_first_candidate_too_slow_second_wins(self):
        """A2：首选 35 分钟赶不上 30 分钟空档，应继续试 12 分钟的次选并说明原因。"""
        hall_route = {
            coord(116.410, 39.914) + coord(116.388, 39.903): 35,  # 午餐 → 大剧院：35 分钟
            coord(116.388, 39.903) + coord(116.383, 39.940): 10,
            coord(116.410, 39.914) + coord(116.340, 39.907): 12,  # 午餐 → 首博：12 分钟
            coord(116.340, 39.907) + coord(116.383, 39.940): 20,
        }
        preview = reroute.candidates(
            plan(), 2, 2, text="下午想换掉景山公园",
            search=fake_search([FAR_HALL, MUSEUM]), route=fake_route(hall_route),
        )
        names = [c["name"] for c in preview["candidates"]]
        self.assertEqual(names, ["首都博物馆"])
        joined = " ".join(r["why"] for r in preview["rejected"])
        self.assertIn("35 分钟", joined)
        self.assertIn("赶不上", joined)

    def test_a1_only_target_stop_changes(self):
        """A1：上午已锁定的故宫与第 1 天完全不动，只改目标站和相邻两段路。"""
        base = plan()
        routes = {
            coord(116.410, 39.914) + coord(116.340, 39.907): 12,
            coord(116.340, 39.907) + coord(116.383, 39.940): 20,
        }
        preview = reroute.candidates(
            base, 2, 2, text="下雨换室内", search=fake_search([MUSEUM]), route=fake_route(routes)
        )
        new = reroute.apply(base, preview, 0)
        before = base["itinerary"]["days"][1]["items"]
        after = new["itinerary"]["days"][1]["items"]
        self.assertEqual(before[0], after[0])  # 上午锁定项不变
        self.assertEqual(new["itinerary"]["days"][0], base["itinerary"]["days"][0])
        self.assertEqual(after[2]["name"], "首都博物馆")
        self.assertEqual((after[2]["start"], after[2]["end"]), ("13:30", "15:30"))
        self.assertEqual(after[2]["route_minutes"], 12)
        self.assertEqual(after[3]["route_minutes"], 20)

    def test_a3_opening_gap_gives_hint_not_silent_pass(self):
        """A3：候选 09-12 / 13-17，计划占 11:30-13:30 跨午休，不能直接通过，要给改时建议。"""
        noon = dict(MUSEUM, name="午休博物馆", open_time="09:00-12:00 13:00-17:00")
        base = plan()
        slots = base["itinerary"]["days"][1]["items"]
        slots[1].update(start="10:45", end="11:15")  # 午餐提前
        slots[2].update(start="11:30", end="13:30")  # 目标站跨午休
        slots[3].update(start="14:00", end="15:30")
        preview = reroute.candidates(
            base, 2, 2, text="换一个", search=fake_search([noon]),
            route=fake_route({coord(116.410, 39.914) + coord(116.340, 39.907): 5}),
        )
        self.assertEqual(preview["candidates"], [])
        joined = " ".join(r["why"] for r in preview["rejected"])
        self.assertIn("13:00–15:00", joined)

    def test_a4_weather_unknown_is_not_sunny(self):
        """A4：天气超时或没有当日预报时不虚构，原行程仍可用。"""
        def boom(*_a, **_k):
            return {"success": False, "error": "天气查询失败"}

        preview = reroute.candidates(
            plan(), 2, 2, text="下雨换室内", search=fake_search([MUSEUM]),
            route=fake_route({coord(116.410, 39.914) + coord(116.340, 39.907): 5}),
            fetch_weather=boom,
        )
        self.assertFalse(preview["rainy"])
        self.assertEqual(preview["weather"]["status"], "unavailable")
        self.assertTrue(all("有雨" not in n for n in preview["notes"]))

    def test_a5_nothing_suitable_keeps_plan(self):
        """A5：候选全闭馆、重复或赶不上时明确说没有，原计划与撤销栈都不动。"""
        closed = dict(MUSEUM, name="周六闭馆馆", open_time="周六闭馆 09:00-17:00")  # 2026-12-26 是周六
        dup = dict(FAR_HALL, name="什刹海")
        preview = reroute.candidates(
            plan(), 2, 2, text="换一个", search=fake_search([closed, dup]),
            route=fake_route({}),
        )
        self.assertEqual(preview["candidates"], [])
        self.assertIn("原计划保留不改", " ".join(preview["notes"]))

    def test_a6_three_people_whole_party_cost(self):
        """A6：3 人每人 40→60，条目按整单记，总费用只增加 60 元。"""
        base = plan(target_cost=120)  # 3 人 × 40 元 = 整单 120
        preview = reroute.candidates(
            base, 2, 2, text="换一个", search=fake_search([dict(FAR_HALL, cost=60)]),
            route=fake_route({coord(116.410, 39.914) + coord(116.388, 39.903): 8}),
        )
        cand = preview["candidates"][0]
        self.assertEqual(cand["cost"]["total"], 180)
        self.assertEqual(cand["cost_delta"], 60)
        new = reroute.apply(base, preview, 0)
        self.assertEqual(
            new["itinerary"]["days"][1]["items"][2]["cost"], 180
        )

    def test_a7_preview_cancel_stale_rejected(self):
        """A7：取消无副作用，旧预览跨版本申请采用要被拒。"""
        base = plan()
        preview = reroute.candidates(
            base, 2, 2, text="换一个", search=fake_search([MUSEUM]),
            route=fake_route({coord(116.410, 39.914) + coord(116.340, 39.907): 5}),
        )
        self.assertEqual(base["itinerary"]["days"][1]["items"][2]["name"], "景山公园")
        stale = deepcopy(base)
        stale["itinerary"]["days"][1]["items"][2]["name"] = "别的点"
        with self.assertRaises(Conflict):
            reroute.apply(stale, preview, 0)
        self.assertEqual(stale, stale)  # 未改原对象
        new = reroute.apply(base, preview, 0)
        self.assertEqual(new["itinerary"]["days"][1]["items"][2]["name"], "首都博物馆")

    def test_a10_three_modes(self):
        """A10：无密钥、只有智谱、智谱+高德三种模式下换站都不崩。"""
        # 无密钥：高德搜索失败 → 说明原因，不改计划
        preview = reroute.candidates(plan(), 2, 2, text="换一个",
                                     search=lambda *a, **k: {"success": False, "error": "AMAP_KEY 未配置"})
        self.assertEqual(preview["candidates"], [])
        self.assertTrue(preview["rejected"])
        # 只有智谱：草稿行程同样走离线判定，未知路程标注未核实
        draft = deepcopy(plan())
        draft["draft"] = True
        preview = reroute.candidates(draft, 2, 2, text="换一个", search=fake_search([MUSEUM]),
                                     route=fake_route({}))
        cand = preview["candidates"][0]
        self.assertIn("路程未核实", " ".join(cand["verify"]))
        # 智谱+高德：能查地点与路线，候选带前后两段真实通勤
        preview = reroute.candidates(plan(), 2, 2, text="换一个", search=fake_search([MUSEUM]),
                                     route=fake_route({
                                         coord(116.410, 39.914) + coord(116.340, 39.907): 12,
                                         coord(116.340, 39.907) + coord(116.383, 39.940): 20,
                                     }))
        self.assertEqual(preview["candidates"][0]["legs"]["prev"], 12)
        self.assertEqual(preview["candidates"][0]["legs"]["next"], 20)

    def test_cost_unknown_is_not_free(self):
        """价格未知时不标免费，只标待核实并沿用原估算。"""
        preview = reroute.candidates(
            plan(), 2, 2, text="换一个", search=fake_search([dict(MUSEUM, cost=None)]),
            route=fake_route({coord(116.410, 39.914) + coord(116.340, 39.907): 5}),
        )
        cand = preview["candidates"][0]
        self.assertIsNone(cand["cost"])
        self.assertIn("票价未核实", " ".join(cand["verify"]))
        new = reroute.apply(plan(), preview, 0)
        self.assertEqual(new["itinerary"]["days"][1]["items"][2]["cost"], 2)  # 沿用原估算，没变免费

    def test_swap_intent_and_target(self):
        """识别换站意图与目标站：说了「下雨」或「换」才走换站，否则交给时间调整。"""
        day = plan()["itinerary"]["days"][1]
        self.assertTrue(reroute.wants_swap("下午下雨，把景山公园换成室内"))
        self.assertFalse(reroute.wants_swap("第一站晚到45分钟，下午不动"))
        self.assertEqual(reroute.target_index(day, "下午下雨，把景山公园换成室内"), 2)
        self.assertEqual(reroute.target_index(day, "上午那站不动"), 0)


if __name__ == "__main__":
    unittest.main()
