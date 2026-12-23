"""B1–B4：预约时段、最晚离开、信息缺失与顺序节约的判定。"""

from __future__ import annotations

import unittest

from travel_agent import timeline


def _day(items):
    return {"day": 3, "date": "2026-12-28", "items": items}


class LatestLeave(unittest.TestCase):
    def test_b2_shortage_twenty_minutes(self):
        """返程 17:00、提前 60 分钟到站、接驳 40 分钟 → 最晚 15:20。"""
        c = {"return_time": "17:00", "station_buffer": 60, "transfer_minutes": 40}
        day = _day(
            [
                {"name": "西湖", "type": "attraction", "start": "13:00", "end": "15:40"},
                {"name": "打车去车站", "type": "transport", "start": "15:40", "end": "16:20"},
            ]
        )
        got = timeline.check_day(day, c)
        self.assertEqual(got["latest"], "15:20")
        self.assertEqual(got["shortage"], 20)
        self.assertIn("差 20 分钟", got["note"])
        self.assertIn("返程班次不动", got["note"])

    def test_on_time_has_no_shortage(self):
        c = {"return_time": "17:00", "station_buffer": 60, "transfer_minutes": 40}
        day = _day([{"name": "西湖", "type": "attraction", "start": "13:00", "end": "15:00"}])
        self.assertEqual(timeline.check_day(day, c)["status"], "ok")

    def test_missing_transfer_is_unknown_not_pass(self):
        c = {"return_time": "17:00", "station_buffer": 60}
        got = timeline.check_day(_day([{"name": "西湖", "type": "attraction", "start": "13:00", "end": "16:30"}]), c)
        self.assertEqual(got["status"], "no_transfer")
        self.assertIsNone(got["shortage"])
        self.assertIn("接驳", got["note"])

    def test_no_return_time_is_unknown(self):
        got = timeline.check_day(_day([{"name": "西湖", "type": "attraction", "start": "13:00", "end": "16:30"}]), {})
        self.assertEqual(got["status"], "no_return")


class Reservation(unittest.TestCase):
    def test_b1_reserved_window_is_protected(self):
        itin = {
            "days": [
                {
                    "day": 1,
                    "items": [
                        {
                            "name": "陕西历史博物馆",
                            "type": "attraction",
                            "start": "09:00",
                            "end": "11:00",
                            "reserved": "10:00-10:30",
                        }
                    ],
                }
            ]
        }
        issues = timeline.reservation_issues(itin)
        self.assertEqual(len(issues), 1)
        self.assertIn("已确认入场时段 10:00-10:30", issues[0])
        self.assertIn("与之不符", issues[0])

    def test_b1_schedule_matching_reservation_passes(self):
        itin = {
            "days": [
                {
                    "day": 1,
                    "items": [
                        {
                            "name": "陕西历史博物馆",
                            "type": "attraction",
                            "start": "10:00",
                            "end": "10:30",
                            "reserved": "10:00-10:30",
                        }
                    ],
                }
            ]
        }
        self.assertEqual(timeline.reservation_issues(itin), [])

    def test_booking_flags_never_claim_tickets_left(self):
        booked = {"name": "A", "reserved": "10:00-10:30"}
        maybe = {"name": "B", "needs_booking": True}
        plain = {"name": "C"}
        self.assertEqual(timeline.booking_flags(booked), "已确认入场时段")
        self.assertIn("未核实余票", timeline.booking_flags(maybe))
        self.assertEqual(timeline.booking_flags(plain), "")
        self.assertNotIn("有票", timeline.booking_flags(maybe))

    def test_broken_reserved_format_is_reported(self):
        itin = {"days": [{"day": 1, "items": [{"name": "A", "start": "10:00", "end": "11:00", "reserved": "10:00"}]}]}
        issues = timeline.reservation_issues(itin)
        self.assertTrue(any("没写结束时间" in x for x in issues))


class UnknownHours(unittest.TestCase):
    def test_b3_missing_open_time_is_listed(self):
        day = _day(
            [
                {"name": "某小众展馆", "type": "attraction", "open_time": ""},
                {"name": "西湖", "type": "attraction", "open_time": "全天"},
                {"name": "面馆", "type": "food", "open_time": ""},
            ]
        )
        self.assertEqual(timeline.hours_unknown(day), ["某小众展馆"])


class OrderSaving(unittest.TestCase):
    LEGS = {
        ("A", "B"): (25, True),
        ("B", "C"): (35, True),
        ("A", "C"): (20, True),
        ("C", "B"): (15, True),
    }

    def test_b4_verified_legs_allow_claim(self):
        got = timeline.order_saving(["A", "B", "C"], ["A", "C", "B"], self.LEGS)
        self.assertTrue(got["claim"])
        self.assertEqual(got["saving"], 25)

    def test_b4_missing_leg_stops_claim(self):
        legs = {k: val for k, val in self.LEGS.items() if k != ("C", "B")}
        got = timeline.order_saving(["A", "B", "C"], ["A", "C", "B"], legs)
        self.assertFalse(got["claim"])
        self.assertIn("缺少「C→B」", got["note"])

    def test_b4_estimated_leg_stops_claim(self):
        legs = dict(self.LEGS)
        legs[("A", "C")] = (20, False)  # 直线估算，不是查实的
        got = timeline.order_saving(["A", "B", "C"], ["A", "C", "B"], legs)
        self.assertFalse(got["claim"])
        self.assertIn("只是估算路程", got["note"])

    def test_b4_slower_order_keeps_plan(self):
        legs = dict(self.LEGS)
        legs[("A", "C")] = (50, True)  # 换序后 50+15=65，比原来 60 更慢
        got = timeline.order_saving(["A", "B", "C"], ["A", "C", "B"], legs)
        self.assertFalse(got["claim"])
        self.assertEqual(got["saving"], 0)


if __name__ == "__main__":
    unittest.main()
