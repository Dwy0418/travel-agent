"""Preference and price-trust checks for the travel planning workflow."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from travel_agent import agent, config, profile, schemas, tools, validator
from selftest import GOOD_PLAN, START


class ProfileTests(unittest.TestCase):
    def test_estimated_cost_never_verifies_venue(self):
        planner = agent.TravelAgent()
        plan = {"days": [{"items": [{"type": "hotel", "name": "虚构酒店", "auto_fixed": True},
                                     {"type": "food", "name": "虚构饭店", "auto_fixed": True}]}]}
        validator.autofix_costs(plan, {"people": 2})
        self.assertEqual(planner._unverified_venues(plan), ["虚构酒店", "虚构饭店"])

    def test_weather_preserves_required_stop_and_updates_replacement(self):
        planner = agent.TravelAgent()
        planner.state = {"tool_results_cache": {'search_poi:{"keyword":"博物馆"}': {
            "success": True, "pois": [{"name": "城市博物馆", "lng": 113, "lat": 22, "address": "新地址"}]}},
            "prefetch": {"weather": [{"date": "2026-12-28", "is_outdoor_ok": False}]}}
        items = [{"name": name, "type": "attraction", "note": "游览" + name, "address": "旧地址"}
                 for name in ("必去公园", "普通公园")]
        planner._swap_for_weather({"days": [{"date": "2026-12-28", "items": items}]}, {"must_do": "必去公园"})
        self.assertEqual(items[0]["name"], "必去公园")
        self.assertEqual(items[1]["address"], "新地址")
        self.assertNotIn("普通公园", items[1]["note"])

    def test_missing_meals_and_hotel_use_real_candidates(self):
        planner = agent.TravelAgent()
        planner.state = {"tool_results_cache": {
            'search_poi:{"keyword":"酒店"}': {"success": True, "pois": [
                {"name": "海湾酒店", "lng": 113, "lat": 22, "type": "hotel", "address": "海湾路"}]},
            'search_poi:{"keyword":"美食"}': {"success": True, "pois": [
                {"name": name, "lng": 113, "lat": 22, "type": "restaurant", "address": "街道"}
                for name in ("东店", "南店", "西店", "北店")]}}}
        plan = {"days": [{"items": [{"type": "food", "name": "海湾酒店", "start": "12:00", "end": "13:00"}]}, {"items": []}]}
        self.assertEqual(planner._select_venues(plan, {"complete_meals": True}), [])
        self.assertEqual(planner._unverified_venues(plan), [])
        items = [it for day in plan["days"] for it in day["items"]]
        self.assertEqual({it["name"] for it in items if it["type"] == "food"}, {"东店", "南店", "西店", "北店"})
        self.assertEqual([it["name"] for it in items if it["type"] == "hotel"], ["海湾酒店"])
        self.assertTrue(all(it["address"] for it in items))

    def test_natural_economy_and_luxury(self):
        economy = agent.build_constraints({"city": "梅州市", "days": 2, "people": 2,
                                           "request": "经济拮据，想省钱，吃饭简单一点"})
        luxury = agent.build_constraints({"city": "梅州市", "days": 2, "people": 2,
                                          "request": "不差钱，住最好的酒店，吃精致餐"})
        self.assertEqual(economy["budget_style"], "省钱优先")
        self.assertEqual(luxury["budget_style"], "品质奢华")
        self.assertLess(economy["budget"], luxury["budget"])
        self.assertIsNone(economy["hotel_per_night"])
        self.assertIsNone(luxury["hotel_per_night"])
        self.assertEqual(luxury["hotel_style"], "品质酒店")

    def test_explicit_cap_wins_and_conflict_is_visible(self):
        got = agent.build_constraints({"city": "梅州市", "days": 2, "people": 2,
                                       "budget": 2000, "budget_custom": True,
                                       "budget_style": "品质奢华", "confirmed": True})
        self.assertEqual(got["budget"], 2000)
        self.assertTrue(got["budget_conflict"])
        self.assertIn("预算上限优先", agent.constraint_lines(got))

    def test_diet_and_must_do_reach_constraints(self):
        got = agent.build_constraints({"city": "梅州市", "request": "带老人，花生过敏",
                                       "must_do": "吃火锅并看博物馆"})
        self.assertEqual(got["pace"], "轻松慢游")
        self.assertTrue(got["rest_required"])
        self.assertEqual(got["dietary"], "花生过敏")
        self.assertIn("火锅", got["foods"])
        self.assertIn("博物馆", got["styles"])

    def test_unknown_ticket_is_not_free(self):
        plan = {"days": [{"items": [{"type": "attraction", "name": "某馆", "cost": 0,
                                       "cost_basis": "unknown"}]}]}
        summary = tools.summarize_cost(plan)
        self.assertIn("某馆", summary["unknown_items"])
        self.assertNotIn("某馆", summary["free_items"])

    def test_price_basis_survives_model_parsing(self):
        raw = '{"city":"梅州市","days":[{"day":1,"items":[{"start":"09:00","end":"10:00","name":"某馆","type":"attraction","cost":0,"cost_basis":"unknown"}]}]}'
        plan, err = schemas.parse_itinerary(raw)
        self.assertIsNone(err)
        self.assertEqual(plan["days"][0]["items"][0]["cost_basis"], "unknown")

    def test_osm_cannot_promise_unverified_bus_route(self):
        got = agent.build_constraints({"city": "梅州市", "days": 2})
        with patch.object(config, "map_provider", return_value="osm"):
            self.assertIn("没有公交/地铁线路数据", agent.constraint_lines(got))
        plan = {"days": [{"items": [
            {"type": "transport", "name": "乘公交到博物馆", "transport": "transit"}
        ]}]}
        self.assertTrue(agent._unsupported_local_transit(plan))
        plan["days"][0]["items"][0] = {
            "type": "transport", "name": "步行到博物馆", "transport": "walking"
        }
        self.assertFalse(agent._unsupported_local_transit(plan))

    def test_itinerary_rejects_invented_restaurant_and_fake_attraction(self):
        planner = agent.TravelAgent()
        planner.state["tool_results_cache"] = {
            "pois": {"pois": [
                {"name": "中国客家博物馆"},
                {"name": "双馨园鱼鲜馆"},
                {"name": "金沙湾国际大酒店"},
            ]}
        }
        plan = {"days": [{"items": [
            {"type": "attraction", "name": "中国客家博物馆"},
            {"type": "food", "name": "双馨园鱼鲜馆（午餐）"},
            {"type": "hotel", "name": "金沙湾国际大酒店 办理入住"},
            {"type": "food", "name": "铁皮石斛养生餐"},
            {"type": "attraction", "name": "某酒店周边散步"},
        ]}]}
        self.assertEqual(planner._unverified_venues(plan), ["铁皮石斛养生餐", "某酒店周边散步"])

    def test_map_outage_stops_before_model_writes_fake_places(self):
        planner = agent.TravelAgent()
        def empty_search(_constraints):
            planner.state["prefetch"] = {"weather": [], "pois": {}}
        with patch.object(planner, "_seed_city"), patch.object(planner, "_prefetch", side_effect=empty_search):
            with self.assertRaisesRegex(agent.AgentError, "地图暂时没有返回"):
                planner.run("去梅州玩两天", {"city": "梅州市", "days": 2})

    def test_full_trip_requires_lunch_and_dinner_costs(self):
        plan = deepcopy(GOOD_PLAN)
        constraints = agent.build_constraints({"city": "梅州市", "days": 2, "people": 2,
                                               "budget": 3000, "start_date": START, "confirmed": True})
        def route(name, _args):
            if name == "plan_route":
                return {"success": True, "duration_sec": 300, "distance_m": 1000, "cost_yuan": 10}
            return {"success": False}
        problems = validator.validate(plan, constraints, router=route)
        self.assertEqual(sum("缺少午餐或晚餐" in problem for problem in problems), 2)


if __name__ == "__main__":
    unittest.main()
