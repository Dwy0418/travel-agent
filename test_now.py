"""E1–E3：出发前 / 进行中 / 当天结束 / 整趟结束、迟到只动未完成项、离线随身版自包含。"""

from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from travel_agent import agent, now, revisions, tools


def build():
    plan = {"city": "北京市", "days": [
        {"day": 1, "date": "2026-12-25", "items": [
            {"type": "attraction", "name": "天安门广场", "start": "09:00", "end": "10:30", "cost": 0},
            {"type": "food", "name": "前门午餐", "start": "12:00", "end": "13:00", "cost": 90},
            {"type": "attraction", "name": "景山公园", "start": "14:00", "end": "15:30", "cost": 2,
             "reserved": "14:00-15:30", "locked": True, "needs_booking": True},
            {"type": "attraction", "name": "什刹海", "start": "16:00", "end": "17:30", "cost": 0},
        ]},
        {"day": 2, "date": "2026-12-26", "items": [
            {"type": "attraction", "name": "故宫博物院", "start": "09:00", "end": "11:30", "cost": 180},
        ]},
    ]}
    cons = {"city": "北京市", "days": 2, "people": 2, "budget": 3000, "start_date": "2026-12-25",
            "origin": "深圳市", "return_time": "18:00", "station_buffer": 60, "transfer_minutes": 40}
    result = {"status": "ok", "itinerary": plan, "constraints": cons,
              "budget": tools.apply_cap(tools.summarize_cost(plan), 3000.0)}
    result["markdown"] = agent.render_markdown(result)
    return result


class Phases(unittest.TestCase):
    def setUp(self):
        self.r = build()
        self.it = self.r["itinerary"]
        self.c = self.r["constraints"]

    def test_e1_before_trip(self):
        got = now.status(self.it, self.c, today=dt.date(2026, 12, 20), now=8 * 60)
        self.assertEqual(got["phase"], "before")
        self.assertEqual(got["day"], 1)

    def test_manual_future_day_ignores_today_clock(self):
        got = now.status(self.it, self.c, today=dt.date(2026, 12, 20), now=12 * 60,
                         day_no=1)
        self.assertEqual(got["phase"], "before")
        self.assertEqual(got["next"]["name"], "天安门广场")
        self.assertIsNone(got["current"])

    def test_e1_mid_day_current_and_next(self):
        got = now.status(self.it, self.c, today=dt.date(2026, 12, 25), now=9 * 60 + 30)
        self.assertEqual(got["phase"], "day")
        self.assertEqual(got["current"]["name"], "天安门广场")
        self.assertEqual(got["next"]["name"], "前门午餐")

    def test_e1_gap_before_next_stop_gives_leave_time(self):
        got = now.status(self.it, self.c, today=dt.date(2026, 12, 25), now=11 * 60)
        self.assertIsNone(got["current"])
        self.assertEqual(got["next"]["name"], "前门午餐")
        self.assertEqual(now.minutes_text(got["leave"]), "11:45")

    def test_actual_measured_route_not_default_fifteen_minutes(self):
        nxt=self.it["days"][0]["items"][1]
        nxt.update(route_minutes=40,route={"from":"天安门广场","mode":"transit","provider":"amap","minutes":40})
        got=now.status(self.it,self.c,today=dt.date(2026,12,25),now=11*60)
        self.assertEqual(now.minutes_text(got["leave"]),"11:20")
        self.assertEqual(got["leave_basis"],"measured")

    def test_e1_day_end_then_trip_over(self):
        late = now.status(self.it, self.c, today=dt.date(2026, 12, 25), now=22 * 60)
        self.assertEqual(late["phase"], "day_end")
        over = now.status(self.it, self.c, today=dt.date(2026, 12, 28), now=10 * 60)
        self.assertEqual(over["phase"], "after")

    def test_e1_no_date_is_reported_not_guessed(self):
        it = {"city": "北京市", "days": [{"day": 1, "items": [
            {"type": "attraction", "name": "某景点", "start": "09:00", "end": "10:00"}]}]}
        got = now.status(it, {}, today=dt.date(2026, 12, 25), now=600)
        self.assertEqual(got["phase"], "no_date")

    def test_e2_late_keeps_finished_and_locked(self):
        """11:00 晚了 30 分钟：已完成站不动，锁定的景山不受影响。"""
        with mock.patch("travel_agent.now.dt") as fake:
            fake.datetime.now.return_value = dt.datetime(2026, 12, 25, 11, 0)
            plan = now.late_plan(self.r, 1, 30)
        self.assertEqual(plan["index"], 1)  # 下一个未结束的是午餐
        new = revisions.delay(self.r, 1, plan["index"], 30)
        items = revisions.day_of(new["itinerary"], 1)["items"]
        self.assertEqual(items[0]["start"], "09:00")          # 已完成不动
        self.assertEqual(items[1]["start"], "12:30")          # 午餐顺延
        self.assertTrue(items[2]["locked"])                  # 预约锁定
        self.assertIn(items[2]["start"], ("14:00", "14:30"))  # 不被强行改点

    def test_e3_carry_on_is_self_contained(self):
        html = now.carry_on_html(self.r, today=dt.date(2026, 12, 25))
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<script", html)
        for text in ("天安门广场", "09:00", "预约 14:00-15:30", "可能需要预约（未查余票）", "故宫博物院"):
            self.assertIn(text, html)
        self.assertIn("不联网也能看", html)


if __name__ == "__main__":
    unittest.main()
