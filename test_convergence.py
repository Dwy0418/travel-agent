import os, unittest
from unittest.mock import patch
from travel_agent import config, schemas, http_clients, agent, place_sources, pdf_export

class ConvergenceTest(unittest.TestCase):
    def test_domestic_english_address_keeps_domestic_maps(self):
        with patch.object(config,"MAP_PROVIDER","auto"), patch.object(config,"MAP_PROVIDER_ORDER",("geoapify","osm","amap")), patch.object(config,"AMAP_KEY","test"), patch.object(config,"GEOAPIFY_API_KEY","test"), patch.object(config,"TENCENT_MAP_KEY",""):
            for label in ("乌鲁木齐市","Urumqi, Xinjiang, China","Shenzhen, Guangdong, China","吐鲁番市"):
                self.assertFalse(config.is_overseas(label))
                self.assertEqual(config.map_candidates(label)[0],"amap")
            self.assertEqual(config.map_candidates("巴黎")[0],"geoapify")
        with patch.object(config,"MAP_PROVIDER","osm"):
            self.assertEqual(config.map_candidates("乌鲁木齐市"),["osm"])

    def test_direct_client_only_when_not_explicit_proxy(self):
        with patch.object(config,"DOMESTIC_DIRECT",True), patch.dict(os.environ,{},clear=True):
            self.assertTrue(http_clients.direct_for("https://restapi.amap.com/v3/geocode/geo"))
            self.assertFalse(http_clients.direct_for("https://api.geoapify.com/v1"))
        with patch.object(config,"DOMESTIC_DIRECT",True), patch.dict(os.environ,{"HTTPS_PROXY":"http://example.invalid"},clear=True):
            self.assertFalse(http_clients.direct_for("https://restapi.amap.com/v3/geocode/geo"))

    def test_parser_normalizes_only_representation(self):
        text='{"days":[{"day_number":1,"activities":[{"place":"天池","type":"景点","start_time":"10:00","end_time":"12:00","note":null,"transport":"驾车"}]}],"tips":null}'
        r,e=schemas.parse_itinerary(text)
        self.assertIsNone(e);self.assertEqual(r["days"][0]["items"][0]["name"],"天池")
        self.assertEqual(r["days"][0]["items"][0]["type"],"attraction")
        self.assertEqual(r["days"][0]["items"][0]["transport"],"driving")
        r,e=schemas.parse_itinerary('{"days":[{"items":[{"name":"天池","start":"10:00"}]}]}')
        self.assertIsNone(r);self.assertIn("days.0.items.0.end",e)

    def test_publication_mode_no_tools_and_json(self):
        def chat(msg,**kwargs):
            self.assertTrue(kwargs["json_mode"]);self.assertNotIn("tools",kwargs)
            return {"content":"{}"},{"finish_reason":"stop"}
        a=agent.TravelAgent(chat=chat,publication=True)
        a.state={"publication_json":True}
        self.assertEqual(a._call_llm([])["content"],"{}")

    def test_source_fact_is_dated_and_region_matched(self):
        from datetime import date
        p={"name":"天山天池风景区","query_city":"阜康市","lng":88.1,"lat":43.9}
        fact=place_sources.price(p,"阜康市",date(2027,1,3))
        self.assertEqual(fact["price"],105)
        self.assertIsNone(place_sources.price(p,"阜康市",date(2027,7,1)))
        self.assertIsNone(place_sources.price(dict(p,query_city="北京"),"北京",date(2027,1,3)))
        image,meta=place_sources.image(p,"阜康市")
        self.assertTrue(pdf_export._fetch_photo(image))
        self.assertIn("CC BY",meta["credit"])


    def test_glm_chinese_day_labels(self):
        r,e=schemas.parse_itinerary('{"days":[{"day":"第一天","items":[]},{"day":"第2天","items":[]},{"day":"Day 3","items":[]}]}')
        self.assertIsNone(e);self.assertEqual([d["day"] for d in r["days"]],[1,2,3])

    def test_repair_keeps_verified_draft_and_omits_images(self):
        import json
        p={"days":[{"day":1,"items":[{"type":"hotel","name":"报价缺失门店","start":"19:00","end":"20:00","price_pending":True,"photos":["huge"]},{"type":"attraction","name":"天池","start":"11:00","end":"13:00","cost":210,"route_minutes":125,"_required_city_representative":True}]}]}
        r=json.loads(agent.TravelAgent._publication_repair_draft(p))["days"][0]["items"]
        self.assertEqual(r[0]["verified_price"],"unavailable");self.assertNotIn("photos",r[0]);self.assertEqual(r[1]["route_minutes"],125);self.assertTrue(r[1]["required"]);self.assertEqual(r[1]["verified_price"],210)
