from unittest import TestCase
from travel_agent import preparation,journal,pdf_export,agent
import test_journal as fixtures
from unittest.mock import patch
import re


class GuideQuality(TestCase):
    def test_trace_stale_venue_and_guessed_rules_removed_across_outputs(self):
        r=fixtures.PublicationTest().result()
        r["constraints"].update(origin="乌鲁木齐",local_only=True)
        r["trace"]=[{"line":"按每日景点上限精简了 人民公园"}]
        r["itinerary"]["summary"]="参观地点甲、人民公园"
        self.assertEqual(journal.overview(r)["summary"],"")
        r["itinerary"]["tips"]=["建议穿着保暖衣物。博物馆内可能需要脱鞋。","人民公园环境优美。适合休闲散步。",
            "地点甲：建议确认是否寄存行李。","冬季户外：穿保暖分层衣物和防滑鞋，山地景区以开放区域为准；遇到冰雪封路时使用当日市内备选。"]
        tips=preparation.guide_tips(r)
        self.assertEqual(tips,["地点甲：建议确认是否寄存行李。","冬季户外：穿保暖分层衣物和防滑鞋。"])
        text=agent.render_markdown(r)
        self.assertNotIn("人民公园",text)
        self.assertNotIn("脱鞋",text)
        self.assertNotIn("山地景区",text)
        self.assertIn("确认是否寄存行李",text)

    def test_known_omitted_place_metadata_and_source_specific_route_guidance(self):
        r=fixtures.PublicationTest().result()
        r["itinerary"]["guide_excluded_places"]=["另一个景点"]
        r["itinerary"]["tips"]=["另一个景点适合拍照","喀纳斯与禾木：停车游客中心。","赛里木湖：预约自驾。","驾驶：注意休息。",
                                 "为了遵守你设定的单日活动时长，本版未安排可选的「另一个景点」。"]
        self.assertEqual(preparation.guide_tips(r),["驾驶：注意休息。","为了遵守你设定的单日活动时长，本版未安排可选的「另一个景点」。"])
        r["itinerary"]["days"][0]["items"][0]["name"]="禾木风景区"
        self.assertIn("禾木：停车游客中心。",preparation.guide_tips(r))

    def test_compact_source_link_fits_remaining_route_page(self):
        pdf=pdf_export._ItineraryPDF("来源测试");pdf.add_page();pdf.set_y(261)
        rows=[("博物馆 · Author / CC BY 2.0","https://example.com/license"),("地图与路线来源：amap",None)]
        self.assertFalse(pdf.will_page_break(pdf_export._source_height(pdf,rows,compact=True)))
        pdf_export._sources(pdf,rows,compact=True)
        self.assertEqual(pdf.page_no(),1)
        content=bytes(pdf.output())
        self.assertIn(b"https://example.com/license",content)

    def test_short_guide_retains_source_once_and_no_extra_page(self):
        fixture=fixtures.PublicationTest();r=fixture.result()
        r["map_sources"]=["amap"]
        r["itinerary"]["days"][0]["items"][0].update(photo_credit="Author / CC BY 2.0",photo_source="https://example.com/license")
        photos={(0,0):("地点甲",fixture.img()),(0,1):("地点乙",fixture.img(True))}
        with patch("travel_agent.pdf_export.fetch_place_photos",return_value=(photos,[])),patch("travel_agent.place_sources.editorial_cover",return_value=None):
            content=pdf_export.build_itinerary_pdf(r,strict=True)
        self.assertEqual(len(re.findall(rb"/Type /Page\b",content)),2)
        self.assertEqual(content.count(b"https://example.com/license"),1)

    def test_stationary_rest_does_not_show_fake_transport(self):
        self.assertEqual(journal.item_mode({"type":"rest","transport":"driving"}),"")
        self.assertEqual(journal.item_mode({"type":"food","transport":"driving","route":{"mode":"transit"},"route_minutes":10}),journal.item_mode({"type":"food","transport":"transit"}))
