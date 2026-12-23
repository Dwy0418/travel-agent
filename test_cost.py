"""A6/A7 与费用口径：整单只算一次、未知价不算 0 元、压缩不假装换店。"""

from __future__ import annotations

import unittest

from travel_agent import budget, reroute, tools


def _item(name, kind, cost, **extra):
    item = {"name": name, "type": kind, "cost": cost}
    item.update(extra)
    return item


class PartyCost(unittest.TestCase):
    """三个人、单人票 40→60、整单出租车 48、另有票价未知项。"""

    def _itinerary(self, per_person_ticket):
        whole = reroute.money(per_person_ticket, 3)["total"]
        return {
            "days": [
                {
                    "day": 1,
                    "items": [
                        _item("故宫博物院", "attraction", whole, cost_basis="whole"),
                        _item("打车去景山", "transport", 48),
                        _item("景山公园", "attraction", None, note="票价未核实"),
                    ]
                }
            ]
        }

    def test_a6_known_subtotal_grows_by_sixty(self):
        before = tools.summarize_cost(self._itinerary(40))
        after = tools.summarize_cost(self._itinerary(60))
        self.assertEqual(before["known_total"], 168.0)   # 3×40 + 48
        self.assertEqual(after["known_total"], 228.0)    # 3×60 + 48
        self.assertEqual(after["known_total"] - before["known_total"], 60.0)
        self.assertEqual(before["unknown_items"], ["景山公园"])
        self.assertEqual(before["breakdown"], {"ticket": 120.0, "transport": 48.0})

    def test_taxi_whole_car_charged_once(self):
        summary = tools.summarize_cost(self._itinerary(120))
        self.assertEqual(summary["breakdown"]["transport"], 48.0)  # 不是 48×3

    def test_unknown_price_is_not_free_and_not_zero(self):
        summary = tools.summarize_cost(self._itinerary(120))
        self.assertEqual(summary["missing_count"], 1)
        self.assertEqual(summary["free_items"], [])
        self.assertNotIn("景山公园", str(summary["breakdown"]))

    def test_zero_with_free_note_is_free(self):
        it = {"days": [{"day": 1, "items": [_item("城市公园", "attraction", 0, note="免费开放")]}]}
        summary = tools.summarize_cost(it)
        self.assertEqual(summary["free_items"], ["城市公园"])
        self.assertEqual(summary["unknown_items"], [])

    def test_estimated_price_listed_separately(self):
        it = {"days": [{"day": 1, "items": [_item("青旅床位", "hotel", 120, note="经济标准估算")]}]}
        summary = tools.summarize_cost(it)
        self.assertEqual(summary["estimated_items"], ["青旅床位"])
        self.assertEqual(summary["known_total"], 120.0)


class Squeeze(unittest.TestCase):
    """极限压缩只改金额与口径：商家名与坐标必须保持原样。"""

    def test_squeeze_keeps_store_and_coords(self):
        result = {
            "constraints": {"people": 2},
            "itinerary": {
                "days": [
                    {
                        "day": 1,
                        "items": [
                            _item("全聚德烤鸭店", "food", 300, lng=116.4, lat=39.9),
                            _item("王府井希尔顿酒店", "hotel", 1200, lng=116.41, lat=39.91),
                            _item("故宫博物院", "attraction", 120),
                        ],
                    }
                ]
            },
        }
        changed = budget.squeeze(result)
        food, hotel, ticket = result["itinerary"]["days"][0]["items"]
        self.assertEqual(changed, 2)
        self.assertEqual(food["name"], "全聚德烤鸭店")
        self.assertEqual((food["lng"], food["lat"]), (116.4, 39.9))
        self.assertEqual(food["cost"], 50.0)          # 25 × 2 人
        self.assertEqual(hotel["cost"], 120.0)        # 60 × 2 人
        self.assertEqual(ticket["cost"], 120)         # 门票不动
        self.assertEqual(food["cost_basis"], "estimated")
        self.assertIn("未替换商家", food["note"])
        summary = tools.summarize_cost(result["itinerary"])
        self.assertEqual(summary["known_total"], 290.0)

    def test_squeeze_is_idempotent(self):
        result = {
            "constraints": {"people": 1},
            "itinerary": {"days": [{"day": 1, "items": [_item("面馆", "food", 60)]}]},
        }
        budget.squeeze(result)
        once = result["itinerary"]["days"][0]["items"][0]["note"]
        budget.squeeze(result)
        twice = result["itinerary"]["days"][0]["items"][0]["note"]
        self.assertEqual(once, twice)


if __name__ == "__main__":
    unittest.main()
