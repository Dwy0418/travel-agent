"""攻略干货模块单测：链接提取、分类、去重与裁剪（不发网络请求）。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from travel_agent import tips


class TipParsing(unittest.TestCase):
    def test_extract_urls_dedup(self):
        text = "参考 https://a.com/x 和 https://a.com/x，再看 https://b.com/y"
        self.assertEqual(
            tips.extract_urls(text), ["https://a.com/x", "https://b.com/y"]
        )

    def test_classify_keywords(self):
        self.assertEqual(tips._classify("赛里木湖一定要留半天环湖"), "景点")
        self.assertEqual(tips._classify("本地烤肉和手抓饭值得试"), "美食")
        self.assertEqual(tips._classify("住景区门口民宿方便赶早"), "住宿")
        self.assertEqual(tips._classify("包车一天约 300 公里"), "交通")
        self.assertEqual(tips._classify("早晚温差大记得带薄外套"), "贴士")

    def test_parse_notes_dedupe_and_cap(self):
        text = "\n".join(["赛里木湖环湖要趁早，光线最好"] * 3 + [f"不同要点编号 {i}，描述长度凑够六个字以上" for i in range(12)])
        notes = tips.parse_notes(text, source="粘贴内容")
        self.assertLessEqual(len(notes), tips._MAX_TOTAL)
        self.assertEqual(len({x["text"] for x in notes}), len(notes))

    def test_collect_from_text_no_network(self):
        # 没有可抓取链接时，只从粘贴正文提炼；空文本返回空列表
        notes = tips.collect_from_text("想去赛里木湖环湖，带薄外套，早晚温差大")
        self.assertTrue(all(x["text"] for x in notes))
        self.assertEqual(tips.collect_from_text(""), [])

    def test_public_fetch_rejects_local_and_unsafe_schemes(self):
        for url in ("http://127.0.0.1:8501/admin", "https://localhost/",
                    "https://169.254.169.254/latest/meta-data/",
                    "file:///C:/Windows/win.ini", "http://[::1]/"):
            with self.subTest(url=url), patch.object(tips.official, "_read") as fetch:
                self.assertIsNone(tips.fetch_public(url))
                fetch.assert_not_called()

    def test_public_fetch_uses_verified_page_reader(self):
        url = "https://guide.example/route"
        html = ("<html><head><title>周末攻略</title></head><body>"
                "<h1>赛里木湖环湖路线</h1><p>早点进景区看风景，停车场留意运营时间。建议提前了解当地天气，准备适合的鞋子，预留拍摄和休息时间。放慢节奏也能更好体验沿途景色，出门前再次确认预约和交通安排。</p></body></html>")
        with patch.object(tips.official, "_read", return_value=(url, html)) as fetch:
            result = tips.fetch_public(url)
        fetch.assert_called_once_with(url)
        self.assertEqual(result["title"], "周末攻略")
        self.assertIn("赛里木湖环湖路线", result["text"])

    def test_only_two_links_are_visited(self):
        text = "\n".join([
            "https://guide.example/one",
            "https://guide.example/two",
            "https://guide.example/three",
        ])
        with patch.object(tips, "fetch_public", return_value=None) as fetch:
            tips.collect_from_text(text)
        self.assertEqual(fetch.call_count, 2)


if __name__ == "__main__":
    unittest.main()
