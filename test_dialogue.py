"""C1/C2：人均与总预算、手动改动优先于原话，以及不爬山 / 少走路的落地。"""

from __future__ import annotations

import unittest

from travel_agent import agent


class Budget(unittest.TestCase):
    def test_c1_total_budget_then_manual_override(self):
        """原话 4000 → 用户改成 4600 后，原话不得再覆盖控件。"""
        first = agent.build_constraints({"city": "北京", "days": 2, "people": 2,
                                         "request": "深圳出发去北京，2 人 2 天，总预算 4000 元"})
        self.assertEqual(first["budget"], 4000)
        after = agent.build_constraints({
            "city": "北京", "days": 2, "people": 2, "budget": 4600, "confirmed": True,
            "request": "深圳出发去北京，2 人 2 天，总预算 4000 元",
        })
        self.assertEqual(after["budget"], 4600)
        self.assertEqual(after["origin"], "深圳")

    def test_c2_per_person_budget_times_people(self):
        got = agent.build_constraints({
            "city": "杭州", "request": "我和爸妈共 3 人去杭州 4 天，人均 2000 元，不爬山，少走路",
        })
        self.assertEqual(got["people"], 3)
        self.assertEqual(got["days"], 4)
        self.assertEqual(got["budget"], 6000)
        self.assertTrue(got["no_mountain"])
        self.assertTrue(got["relaxed"])
        self.assertEqual(got["max_attractions"], 2)

    def test_total_budget_word_wins_over_default(self):
        got = agent.build_constraints({"city": "成都", "request": "两个人去成都玩 3 天，预算一共 5000 元"})
        self.assertEqual(got["budget"], 5000)
        self.assertEqual(got["people"], 2)


class Conditions(unittest.TestCase):
    def test_days_and_nights_are_not_confused(self):
        """「4 天 3 晚」不能算成 3 天。"""
        got = agent.build_constraints({"city": "大理", "request": "去大理玩 4 天 3 晚，2 个人"})
        self.assertEqual(got["days"], 4)
        self.assertEqual(got["people"], 2)

    def test_origin_and_destination_are_split(self):
        got = agent.build_constraints({"city": "北京市", "request": "从广州出发去北京玩 3 天"})
        self.assertEqual(got["origin"], "广州")
        self.assertEqual(got["city"], "北京市")


if __name__ == "__main__":
    unittest.main()
