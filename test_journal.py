import unittest
from unittest.mock import patch
from travel_agent import journal, now, agent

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
        self.assertIn("暂无地点实拍",now.carry_on_html(self.sample(),include_photos=False))

if __name__=="__main__":
    unittest.main()
