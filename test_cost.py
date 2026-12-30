"""A6/A7 与费用口径：整单只算一次、未知价不算 0 元、压缩不假装换店。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from travel_agent import agent, budget, hotels, official, pricing, reroute, tools, validator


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


class SourcePrices(unittest.TestCase):
    def test_osm_open_days_and_hotel_source_rendering(self):
        self.assertEqual(validator.closed_weekdays("Mo-We,Fr,Sa 14:00-17:30"), [3, 6])
        self.assertEqual(validator.closed_weekdays("Mo-Fr 09:00-24:00, Sa 10:00-24:00"), [6])
        self.assertEqual(validator.closed_weekdays("Tu-Su 09:30-18:15"), [0])
        self.assertEqual(validator.closed_weekdays("PH off; hours unknown"), [])
        doc = agent.render_markdown({"map_sources": ["geoapify", "Xotelo"], "itinerary": {"days": []},
                                     "constraints": {"city": "巴黎", "people": 2, "days": 2}})
        self.assertIn("Xotelo", doc)

    def test_menu_estimate_separate_from_published_average(self):
        chunks = ["Entrées", "5€", "Plats", "Pâtes 16€", "20€", "33€", "Desserts", "8€"]
        self.assertEqual(official.menu_reference(chunks), (20, "EUR"))
        self.assertIsNone(official.menu_reference(["Plats", "16€", "Desserts"]))
        self.assertIsNone(official.menu_reference(["Plats", "16€", "20€", "80€", "pour 2", "Desserts"]))
        self.assertIsNone(official.extract("儿童门票免费", "attraction"))

    def test_numeric_wikidata_city_id(self):
        with patch.object(hotels, "wikidata", return_value="12345"), patch.object(tools, "_get_json", return_value={}) as fetch:
            hotels.catalog("示例市", (100, 25), [])
        self.assertEqual(fetch.call_args.args[1]["location_key"], "g12345")

    def test_comparison_uses_matching_offer_and_does_not_fetch_twice(self):
        places = [dict(name=n, lng=2.30, lat=48.8, hotel_key="g1-d"+n) for n in ("1", "2")]
        c = {"city": "巴黎", "people": 2, "rooms": 1, "start_date": "2027-02-01"}
        cache = {}
        with patch.object(hotels, "quote", side_effect=lambda p, *_: ({"1": 800, "2": 500}[p["name"]], "报价")) as query:
            chosen = pricing.compare_hotels(places, places[0], c, cache)
            self.assertEqual(chosen["name"], "2")
            item = dict(chosen, type="hotel")
            pricing.apply({"days": [{"items": [item]}]}, c, [("酒店", chosen)], cache)
        self.assertEqual(query.call_count, 2)
        self.assertEqual(item["cost"], 500)

    def test_amap_timeout_uses_exact_geoapify_branch(self):
        item = _item("小馆", "food", 0, lng=113.5, lat=22.2)
        details = {"features": [
            {"properties": {"place_id": "other", "datasource": {"raw": {"charge": "5 CNY/person"}}}},
            {"properties": {"place_id": "match", "datasource": {"raw": {"charge": "48 CNY/person"}}}},
        ]}
        with patch.multiple(pricing.config, AMAP_KEY="test", GEOAPIFY_API_KEY="test"), \
             patch.object(tools, "_get_json", side_effect=[tools.ToolError("timeout"), details]) as fetch:
            price, _ = pricing._meal(item, "珠海市", {"place_id": "match"})
        self.assertEqual(price, 48)
        self.assertIn("place-details", fetch.call_args.args[0])

    def test_overseas_price_tier_is_not_an_amount(self):
        item = _item("Bistro", "food", 0, lng=2.3, lat=48.8)
        with patch.object(pricing.config, "GEOAPIFY_API_KEY", "test"), \
             patch.object(tools, "_get_json", return_value={"features": [{"properties": {
                 "place_id": "branch", "datasource": {"raw": {"price:range": "high", "charge": "30 EUR"}}
             }}]}):
            self.assertIsNone(pricing._meal(item, "巴黎", {"place_id": "branch"})[0])

    def test_room_quote_matches_location_and_dates(self):
        hotel = _item("Hotel X", "hotel", 300, lng=2.3, lat=48.8)
        plan = {"days": [{"date": "2027-01-02", "items": [hotel]}]}
        c = {"city": "巴黎", "rooms": 1, "people": 2}
        quote = {"result": {"chk_in": "2027-01-02", "chk_out": "2027-01-03", "currency": "CNY",
                            "rates": [{"rate": 0}, {"rate": 910}, {"rate": 1110}]}}
        poi = dict(hotel, hotel_key="g123-d45")
        with patch.object(tools, "_get_json", return_value=quote) as fetch:
            pricing.apply(plan, c, [("酒店", poi)])
            params = fetch.call_args.args[1]
            self.assertEqual((params["chk_in"], params["chk_out"]), ("2027-01-02", "2027-01-03"))
            self.assertEqual((params["adults"], params["rooms"]), (2, 1))
            self.assertEqual(params["currency"], "CNY")
            self.assertEqual(hotel["cost"], 910)
            c.update(people=4, rooms=2)
            pricing.apply(plan, c, [("酒店", poi)])
            self.assertEqual(hotel["cost"], 1820)
            self.assertEqual(hotel["note"].count("Xotelo"), 1)
            quote["result"]["currency"] = "EUR"
            pricing.apply(plan, c, [("酒店", poi)])
            self.assertIsNone(hotel["cost"])
            self.assertNotIn("price_url", hotel)
            quote["result"].update(currency="CNY", chk_in="2027-01-03")
            pricing.apply(plan, c, [("酒店", poi)])
            self.assertIsNone(hotel["cost"])

    def test_hotel_catalog_matching(self):
        poi = dict(name="Hotel X", lng=2.3, lat=48.8)
        data = {"result": {"list": [
            {"name": "Hôtel X", "key": "g187147-d10", "geo": {"latitude": 48.84, "longitude": 2.3}},
            {"name": "Hôtel X", "key": "g187147-d20", "geo": {"latitude": 48.8001, "longitude": 2.3}},
            {"name": "Invalid", "key": "g666-d111", "geo": {"latitude": 48.8, "longitude": 2.3}},
        ]}}
        with patch.object(tools, "_get_json", return_value=data):
            extra = hotels.catalog("巴黎", (2.3, 48.8), [poi])
        self.assertEqual(poi["hotel_key"], "g187147-d20")
        self.assertEqual([row["hotel_key"] for row in extra], ["g187147-d10"])

    def test_official_tariffs_and_per_person_only(self):
        self.assertEqual(official.extract("Plein tarif : 14€ Tarif réduit : 12€", "attraction"), (14, "EUR"))
        self.assertEqual(official.extract("Tarif plein : 3€50", "attraction"), (3.5, "EUR"))
        self.assertEqual(official.extract("本馆所有展区免费向公众开放", "attraction"), (0, "CNY"))
        self.assertEqual(official.extract("门票  成人票：60元", "attraction"), (60, "CNY"))
        self.assertIsNone(official.extract("儿童免费参观，资料免费发放", "attraction"))
        self.assertIsNone(official.extract("Gratuit pour les - de 26 ans", "attraction"))
        self.assertEqual(official.extract("L’accès au Mémorial est gratuit sans réservation.", "attraction"), (0, "CNY"))
        self.assertIsNone(official.extract("L’accès au musée est gratuit pour les enfants.", "attraction"))
        self.assertIsNone(official.extract("Plat du jour 22€ dessert 6€", "food"))
        self.assertIsNone(official.extract("人均：50元起", "food"))
        self.assertIsNone(official.extract("人均：40元 人均：80元", "food"))
        self.assertEqual(official.extract("Formule 27,50 € par personne", "food"), (27.5, "EUR"))
        self.assertEqual(official.extract("人均消费：¥88", "food"), (88, "CNY"))

    def test_official_first_and_cache(self):
        meal = _item("小馆", "food", 5, lng=113, lat=22)
        plan = {"days": [{"items": [meal]}]}
        poi = dict(meal, website="https://restaurant.example", price_source="高德地点搜索", cost=12)
        page = '<script>人均消费：90元</script><a href="/menu">菜单</a>'
        with patch.object(official, "_read", side_effect=[(poi["website"], page),
                          (poi["website"] + "/menu", "<p>人均消费：75元</p>")]) as fetch:
            cache = {}
            for _ in range(2):
                pricing.apply(plan, {"city": "珠海市", "rooms": 1, "people": 2}, [("美食", poi)], cache)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(meal["cost"], 150)
        self.assertEqual(meal["price_url"], "https://restaurant.example/menu")

    def test_unsafe_urls_and_private_dns(self):
        for url in ("file:///etc/hosts", "https://x.example:8000/", "https://127.0.0.1/",
                    "https://name@private.example", "https://localhost", "https://[::1]/"):
            self.assertEqual(official.safe_url(url), "")
        with patch.object(official.socket, "getaddrinfo", return_value=[(None, None, None, None, ("10.1.2.3", 443))]), \
             patch.object(official.urllib3, "HTTPSConnectionPool") as connect:
            self.assertEqual(official._read("https://venue.example/"), ("", ""))
            connect.assert_not_called()

    def test_map_meal_and_unknown_ticket(self):
        meal = _item("小馆", "food", 90, lng=113, lat=22)
        plan = {"days": [{"items": [meal, _item("未定价景点", "attraction", 0)]}]}
        with patch.object(pricing.config, "AMAP_KEY", ""), patch.object(tools, "_get_json") as fetch:
            pricing.apply(plan, {"city": "珠海市", "rooms": 1, "people": 2},
                          [("美食", dict(meal, cost=38, price_source="高德地点搜索"))])
        fetch.assert_not_called()
        result = tools.summarize_cost(plan)
        self.assertEqual(result["breakdown"], {"food": 76})
        self.assertEqual(result["unknown_items"], ["未定价景点"])

    def test_unknown_prices_stay_unknown(self):
        plan = {"days": [{"items": [_item("酒店", "hotel", 100), _item("餐厅", "food", 60)]}, {"items": []}]}
        with patch.object(pricing.config, "GEOAPIFY_API_KEY", ""):
            pricing.apply(plan, {"city": "巴黎", "rooms": 1, "people": 2, "start_date": "2027-01-01"}, [])
        self.assertEqual(tools.summarize_cost(plan)["unknown_items"], ["酒店", "餐厅"])
        self.assertEqual(tools.estimate_budget(plan)["total"], 0)

    def test_ticket_fee_and_currency(self):
        with patch.object(tools, "_get_json", return_value={"base": "EUR", "date": "2026-12-24", "rates": {"CNY": 7}}):
            self.assertEqual(pricing._ticket({"charge": "12 EUR/person"})[0], 84)
        self.assertEqual(pricing._ticket({"fee": "no"})[0], 0)
        self.assertIsNone(pricing._ticket({"fee": "yes", "cost": 50})[0])
        self.assertIsNone(pricing._ticket({"charge": "12 EUR/hour"})[0])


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
