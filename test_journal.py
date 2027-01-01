import unittest
from unittest.mock import patch
from travel_agent import journal, now, agent, pdf_export
import io
from PIL import Image, ImageDraw

class JournalTest(unittest.TestCase):
    def sample(self):
        return {"constraints":{"city":"乌鲁木齐","people":2,"budget":1000},
                "status":"max_iterations","issues":["返程时间待调整"],
                "itinerary":{"days":[{"day":1,"date":"2027-01-01","items":[
                    {"name":"天池","type":"attraction","start":"09:00","end":"11:00",
                     "cost":80,"price_pending":True,"photos":["https://example.com/photo.jpg"],
                     "needs_booking":True,"locked":True}]},
                    {"day":2,"date":"2027-01-02","items":[]}],"tips":["出发前核对天气"]}}

    def test_unknown_not_free(self):
        self.assertEqual(journal.price({"cost":0,"price_pending":True}),"待核实")
        self.assertEqual(journal.price({"cost":80,"price_pending":True}),"¥80 · 待核实")
        v=journal.overview(self.sample())
        self.assertEqual(v["missing_stays"],1)
        self.assertIn("需核对",v["status"])
        self.assertIn("住宿未列入",journal.budget_caption(v))

    def test_offline_embedded_photo_and_chapters(self):
        with patch("travel_agent.pdf_export.fetch_journal_photos",return_value={0:("天池",b"fake fixture")}):
            out=now.carry_on_html(self.sample())
        for value in ("data:image/jpeg;base64,", "天池", "住宿", "费用", "攻略", "天气待核实", "时间已锁定","返程时间待调整","本日暂无可用地点实拍"):
            self.assertIn(value,out)
        self.assertNotIn("https://example.com",out)
        self.assertNotIn("<script",out)
        self.assertIn("本日暂无可用地点实拍",now.carry_on_html(self.sample(),include_photos=False))
        self.assertEqual(out.count("data:image/jpeg;base64,"),1)


class PublicationTest(unittest.TestCase):
    def result(self):
        return {"status":"ok","constraints":{"city":"乌鲁木齐","days":1,"people":2,"budget":500},
                "itinerary":{"days":[{"day":1,"date":"2027-01-01","items":[
                    {"name":"地点甲","type":"attraction","start":"09:00","end":"11:00","open_time":"08:00-18:00","cost":80,"cost_basis":"estimated","photos":["https://example.test/a"]},
                    {"name":"地点乙","type":"food","start":"12:00","end":"13:00","open_time":"10:00-20:00","cost":60,"cost_basis":"estimated","photos":["https://example.test/b"]}]}]}}
    def img(self,flip=False):
        image=Image.new("RGB",(1200,800),"white")
        draw=ImageDraw.Draw(image)
        draw.rectangle((0,0,550,800),fill="black")
        if flip: image=image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        b=io.BytesIO();image.save(b,"JPEG");return b.getvalue()
    def test_release_rejects_over_budget_and_route_gap(self):
        r=self.result()
        r["constraints"]["budget"]=100
        r["itinerary"]["days"][0]["items"][1]["route_minutes"]=95
        faults=journal.release_problems(r)
        self.assertTrue(any("超出" in x for x in faults))
        self.assertTrue(any("接驳时间不足" in x for x in faults))
        with self.assertRaises(journal.ReleaseError): pdf_export.build_itinerary_pdf(r,strict=True)
    def test_content_dedup_and_strict_missing(self):
        r=self.result(); a=self.img()
        with patch("travel_agent.pdf_export._fetch_photo",return_value=a):
            photos,missing=pdf_export.fetch_place_photos(r["itinerary"]["days"])
            self.assertEqual(len(photos),1);self.assertEqual(missing,["地点乙"])
            with self.assertRaises(journal.ReleaseError): pdf_export.build_itinerary_pdf(r,strict=True)
    def test_distinct_images_export_and_offline_embedding(self):
        r=self.result();a,b=self.img(),self.img(True)
        with patch("travel_agent.pdf_export._fetch_photo",side_effect=lambda u:a if u.endswith("/a") else b):
            self.assertFalse(journal.release_problems(r))
            photos,missing=pdf_export.fetch_place_photos(r["itinerary"]["days"],enrich=True)
            self.assertEqual(len(photos),2);self.assertFalse(missing)
            self.assertTrue(pdf_export.build_itinerary_pdf(r,strict=True).startswith(b"%PDF"))
            html=now.carry_on_html(r,strict=True)
            self.assertEqual(html.count("data:image/jpeg;base64,"),2)
            # The embedded bytes are offline. Source/credit links are
            # deliberate user-clicked anchors, never external image requests.
            self.assertNotIn('src="https://example.test',html)
            self.assertIn('href="https://example.test/',html)

    def test_formal_portable_embeds_explicit_license_only_and_preserves_source(self):
        from copy import deepcopy
        r=self.result();a=self.img();r['release_checked']=True
        first,second=r['itinerary']['days'][0]['items']
        first.update(photo_checked=True,journal_photo='https://example.test/a',photo_credit='Photographer / CC BY 4.0',photo_source='https://example.test/license',lat=43.8,lng=87.5,coordinate_system='GCJ-02',query_city='乌鲁木齐')
        second.update(photo_checked=True,journal_photo='https://example.test/b',photo_credit='Merchant gallery / CC BY-NC 4.0',photo_source='https://example.test/merchant')
        before=deepcopy(r)
        with patch('travel_agent.pdf_export._fetch_photo',return_value=a) as fetch:
            html=now.carry_on_html(r,strict=True)
        self.assertEqual(r,before);self.assertEqual(html.count('data:image/jpeg;base64,'),1)
        self.assertIn('Photographer / CC BY 4.0',html);self.assertIn('https://example.test/license',html)
        self.assertIn('未取得明确再分发许可',html);self.assertIn('https://example.test/merchant',html)
        self.assertIn('87.500000, 43.800000 (GCJ-02)',html);self.assertNotIn('id="stays"',html)
        self.assertNotIn('<script',html);fetch.assert_called_once_with('https://example.test/a')

    def test_short_no_cover_photo_uses_inline_opening_and_no_empty_stay_page(self):
        import re
        r=self.result()
        photos={(0,0):("地点甲",self.img()),(0,1):("地点乙",self.img(True))}
        with patch("travel_agent.pdf_export.fetch_place_photos",return_value=(photos,[])), \
             patch("travel_agent.place_sources.editorial_cover",return_value=("重复封面",self.img(),"https://example.test/cover")), \
             patch("travel_agent.pdf_export._lodging",wraps=pdf_export._lodging) as stays, \
             patch("travel_agent.pdf_export._cover",wraps=pdf_export._cover) as cover:
            content=pdf_export.build_itinerary_pdf(r,strict=True)
        self.assertEqual(len(re.findall(rb"/Type /Page\b",content)),2)
        stays.assert_not_called();cover.assert_not_called()
        self.assertNotIn(b"https://example.test/cover",content)

    def test_preferred_duplicate_photo_cannot_misattribute_alternate(self):
        r=self.result();a,b=self.img(),self.img(True)
        first,second=r["itinerary"]["days"][0]["items"]
        second.update(photo_credit="Wrong credit",photo_source="https://example.test/wrong",journal_photo="https://example.test/rejected")
        source_meta={"credit":"Source author / CC BY 4.0","photo_url":"https://example.test/license"}
        def source(it,city):
            return ("https://example.test/rejected",source_meta) if it["name"]=="地点乙" else None
        with patch("travel_agent.place_sources.image",side_effect=source), \
             patch("travel_agent.pdf_export._fetch_photo",side_effect=lambda u:b if u.endswith("/b") else a):
            photos,missing=pdf_export.fetch_place_photos(r["itinerary"]["days"],enrich=True)
        self.assertFalse(missing);self.assertEqual(len(photos),2)
        self.assertNotIn("photo_credit",second)
        self.assertEqual(second["journal_photo"],"https://example.test/b")

    def test_revision_records_new_photo_without_replacing_prior_approved_image(self):
        r=self.result();a,b=self.img(),self.img(True)
        first,second=r['itinerary']['days'][0]['items']
        first.update(photo_checked=True,journal_photo='https://example.test/approved',photo_credit='Original author',photo_source='https://example.test/credit',photos=['https://example.test/alternate'])
        second.update(photos=['https://example.test/replacement'])
        def fetch(url):return b if url.endswith('replacement') else a
        with patch('travel_agent.place_sources.image',return_value=None),patch('travel_agent.pdf_export._fetch_photo',side_effect=fetch) as fetcher:
            photos,missing=pdf_export.fetch_place_photos(r['itinerary']['days'],annotate=True,record_selected=True)
        self.assertFalse(missing);self.assertEqual(len(photos),2)
        self.assertEqual(first['journal_photo'],'https://example.test/approved');self.assertEqual(first['photo_credit'],'Original author')
        self.assertEqual(second['journal_photo'],'https://example.test/replacement');self.assertTrue(second['photo_checked'])
        self.assertNotIn('https://example.test/alternate',[call.args[0] for call in fetcher.call_args_list])
        with patch('travel_agent.place_sources.image',return_value=None),patch('travel_agent.pdf_export._fetch_photo',side_effect=lambda url:None if url.endswith('approved') else b):
            _,missing=pdf_export.fetch_place_photos(r['itinerary']['days'],annotate=True,record_selected=True)
        self.assertIn('地点甲',missing)

    def test_roadtrip_atlas_requires_real_coordinates(self):
        r=self.result()
        r["constraints"]["local_self_drive"]=True
        r["itinerary"]["days"]=[{"day":i,"date":f"2027-01-0{i}","items":[
            {"type":"hotel","name":f"酒店{i}","lng":87-i,"lat":43+i}]} for i in (1,2,3)]
        # Bare numeric coordinates in an unreleased draft are not a verified map.
        pdf=pdf_export._ItineraryPDF("路线测试");pdf.add_page()
        pdf_export._route_atlas(pdf,journal.overview(r),r)
        self.assertEqual(pdf.page_no(),1)
        r["release_checked"]=True
        for d in r["itinerary"]["days"]:d["items"][0].update(coordinate_system="GCJ-02",query_city="乌鲁木齐")
        # Synthetic formal profile isolates rendering/coordinate semantics from
        # nightly price and other planning checks; it never represents live data.
        profile={"formal":True,"daily":[{"title":f"第{i}天","drive_km":None,"drive_minutes":None,"drive_partial":False} for i in (1,2,3)],
                 "drive_km":None,"known_drive_km":None,"drive_minutes":None,"known_drive_minutes":None,"mixed_segments":0}
        with patch("travel_agent.comparison.profile",return_value=profile):
            pdf=pdf_export._ItineraryPDF("路线测试");pdf.add_page()
            pdf_export._route_atlas(pdf,journal.overview(r),r)
            self.assertEqual(pdf.page_no(),2)
            self.assertTrue(bytes(pdf.output()).startswith(b"%PDF"))
            for d in r["itinerary"]["days"]:d["items"][0].pop("lng")
            pdf=pdf_export._ItineraryPDF("路线测试");pdf.add_page()
            pdf_export._route_atlas(pdf,journal.overview(r),r)
            self.assertEqual(pdf.page_no(),1)

    def test_guide_drops_stale_model_recap(self):
        r=self.result()
        r["itinerary"]["tips"]=["简短攻略：入住已经替换的酒店。","租车：检查轮胎。"]
        pdf=pdf_export._ItineraryPDF("攻略")
        pdf.add_page()
        with patch("travel_agent.pdf_export._text",wraps=pdf_export._text) as text:
            pdf_export._guide(pdf,r,journal.overview(r))
        strings=[str(c.args[1]) for c in text.call_args_list]
        self.assertTrue(any("检查轮胎" in t for t in strings))
        self.assertFalse(any("已经替换" in t for t in strings))

    def test_pdf_keeps_booking_and_photo_links_without_duplicate_annotations(self):
        r=self.result()
        first,second=r["itinerary"]["days"][0]["items"]
        first.update(price_url="https://example.test/ticket",photo_source="https://example.test/credit",photo_credit="Photographer / CC BY 2.0")
        second["price_url"]="https://example.test/ticket"
        r["itinerary"]["tips"]=["旅行前携带身份证","旅行前携带身份证","保存离线手册"]
        with patch("travel_agent.pdf_export.fetch_place_photos",return_value=({(0,0):("地点甲",self.img()),(0,1):("地点乙",self.img(True))},[])):
            content=pdf_export.build_itinerary_pdf(r,strict=True)
        self.assertEqual(content.count(b"https://example.test/ticket"),1)
        self.assertEqual(content.count(b"https://example.test/credit"),1)

if __name__=="__main__":
    unittest.main()
