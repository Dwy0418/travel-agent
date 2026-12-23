"""A4：天气的空值、失败、超范围与「只有日预报」四种情况，未知不得当晴天。

全部离线：_get_json 被打桩，不发出任何网络请求。
"""

from __future__ import annotations

import unittest
from unittest import mock

from travel_agent import reroute, tools, validator


def _payload(dates, probs, codes, max_t=None):
    """构造 Open-Meteo 风格的 daily 响应；传 None 的地方就是接口缺字段。"""
    daily = {"time": dates}
    if probs is not None:
        daily["precipitation_probability_max"] = probs
    if codes is not None:
        daily["weathercode"] = codes
    if max_t is not None:
        daily["temperature_2m_max"] = max_t
    return {"timezone": "Asia/Shanghai", "daily": daily}


def _fake_fetch(rows):
    return lambda lng, lat, days=3: {"success": True, "status": "ok", "days": rows}


class WeatherParsing(unittest.TestCase):
    def test_timeout_is_unavailable_not_sunny(self):
        with mock.patch.object(tools, "_get_json", side_effect=TimeoutError("timeout")):
            res = tools.get_weather(116.4, 39.9, 3)
        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "unavailable")
        self.assertIn("不等于晴天", res["error"])
        self.assertNotIn("默认按晴天", res["error"])

    def test_null_precipitation_is_unknown(self):
        data = _payload(["2026-12-26"], [None], [None])
        with mock.patch.object(tools, "_get_json", return_value=data):
            res = tools.get_weather(116.4, 39.9, 1)
        row = res["days"][0]
        self.assertIsNone(row["rain_prob"])
        self.assertIsNone(row["weathercode"])
        self.assertIsNone(row["is_rainy"])
        self.assertIsNone(row["is_outdoor_ok"], "缺数据不能报「适合户外」")
        self.assertFalse(row["known"])

    def test_short_arrays_do_not_crash(self):
        data = _payload(["2026-12-26", "2026-12-27"], [40], [1])  # 第二天的值缺失
        with mock.patch.object(tools, "_get_json", return_value=data):
            res = tools.get_weather(116.4, 39.9, 2)
        self.assertTrue(res["success"])
        self.assertEqual(len(res["days"]), 2)
        self.assertTrue(res["days"][0]["known"])
        self.assertIsNone(res["days"][1]["is_outdoor_ok"])

    def test_daily_only_forecast_says_hour_unknown(self):
        data = _payload(["2026-12-26"], [73], [61])
        with mock.patch.object(tools, "_get_json", return_value=data):
            res = tools.get_weather(116.4, 39.9, 1)
        row = res["days"][0]
        self.assertTrue(row["is_rainy"])
        self.assertFalse(row["is_outdoor_ok"])
        day = {"day": 1, "date": "2026-12-26", "items": []}
        got = reroute.weather_for({"start_date": "2026-12-26", "lng": 116.4, "lat": 39.9}, day, 1, fetch=_fake_fetch(res["days"]))
        self.assertTrue(got["rainy"])
        self.assertIn("具体时段未核实", got["note"])

    def test_out_of_range_has_no_forecast(self):
        rows = [{"date": "2026-12-26", "rain_prob": 10.0, "is_rainy": False, "known": True}]
        got = reroute.weather_for(
            {"start_date": "2027-01-20", "lng": 116.4, "lat": 39.9},
            {"day": 1, "items": []},
            1,
            fetch=_fake_fetch(rows),
        )
        self.assertEqual(got["status"], "out_of_range")
        self.assertIn("没有", got["note"])

    def test_unknown_day_is_not_called_dry(self):
        rows = [{"date": "2026-12-26", "rain_prob": None, "is_rainy": None, "known": False}]
        got = reroute.weather_for(
            {"start_date": "2026-12-26", "lng": 116.4, "lat": 39.9},
            {"day": 1, "items": []},
            1,
            fetch=_fake_fetch(rows),
        )
        self.assertEqual(got["status"], "unknown")
        self.assertNotIn("无雨", got["note"])


class WeatherValidation(unittest.TestCase):
    """校验层：缺数据既不能拦，也不能被当成「适宜户外」。"""

    def _itinerary(self):
        return {
            "days": [
                {
                    "day": 1,
                    "date": "2026-12-26",
                    "items": [
                        {
                            "type": "attraction",
                            "name": "景山公园",
                            "start": "14:00",
                            "end": "16:00",
                            "lng": 116.396,
                            "lat": 39.925,
                            "cost": 2,
                        }
                    ],
                }
            ]
        }

    def _validate(self, row):
        def router(name, args):
            if name == "get_weather":
                return {"success": True, "status": "ok", "days": [row]}
            return {"success": True, "distance_m": 800, "duration_sec": 600, "estimated": False}

        return validator.validate(
            self._itinerary(),
            {"start_date": "2026-12-26", "days": 1, "lng": 116.4, "lat": 39.9, "budget": 500},
            router=router,
        )

    def test_unknown_weather_does_not_block(self):
        issues = self._validate({"date": "2026-12-26", "rain_prob": None, "is_outdoor_ok": None, "known": False})
        self.assertFalse([x for x in issues if "降水概率" in x or "不适宜" in x])

    def test_rainy_blocks_outdoor(self):
        issues = self._validate({"date": "2026-12-26", "rain_prob": 80.0, "is_outdoor_ok": False, "known": True})
        self.assertTrue(any("降水概率 80%" in x for x in issues))


if __name__ == "__main__":
    unittest.main()
