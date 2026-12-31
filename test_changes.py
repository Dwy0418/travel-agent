"""智谱接口契约、无地图草稿和单日调整的离线测试。不会发送真实请求。"""

from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
import tempfile
from threading import Event
from unittest import TestCase
from unittest.mock import patch, Mock
from streamlit.testing.v1 import AppTest
from travel_agent import (
    config,
    adjust,
    draft,
    llm,
    revisions,
    agent,
    studio,
    pdf_export,
    digest,
)
import app

BASE = Path(__file__).parent
PAYLOAD = dict(
    city="北京市",
    origin="深圳市",
    people=2,
    days=1,
    budget=400,
    confirmed=True,
    start_date="2027-01-02",
    request="带父母去北京，偏好轻松",
)
ONE = dict(
    city="北京市",
    days=[
        dict(
            morning=["天坛公园", 35, "慢慢逛"],
            lunch=["京味家常菜", 50, "就近用餐"],
            afternoon=["前门大街", 0, "游览街区"],
        )
    ],
)


def reply(data):
    return {"content": json.dumps(data, ensure_ascii=False)}, {}


def sample():
    return studio.sample(app.find_card("北京市-2"), date(2027, 1, 1))


class API(TestCase):
    @patch.object(config, "ZHIPU_API_KEY", "local-mock")
    @patch.object(llm.http_clients, "post")
    def test_request(self, post):
        post.return_value = Mock(
            status_code=200,
            json=lambda: dict(choices=[dict(message={"content": "OK"})]),
        )
        schema = [{"type": "function", "function": {"name": "x", "strict": False}}]
        ret, _ = llm.chat([dict(role="user", content="测试")], tools=schema)
        self.assertEqual(ret["content"], "OK")
        url = post.call_args.args[0]
        self.assertEqual(url, "https://open.bigmodel.cn/api/paas/v4/chat/completions")
        kw = post.call_args.kwargs
        self.assertFalse(kw["allow_redirects"])
        self.assertEqual(kw["headers"]["Authorization"], "Bearer local-mock")
        self.assertEqual(kw["json"]["model"], config.ZHIPU_MODEL)
        self.assertNotIn("strict", kw["json"]["tools"][0]["function"])
        self.assertIn("strict", schema[0]["function"])

    @patch.object(config, "ZHIPU_API_KEY", "local-mock")
    @patch.object(llm.http_clients, "post")
    def test_error_no_echo(self, post):
        post.return_value = Mock(
            status_code=401,
            json=lambda: dict(error={"message": "sensitive-placeholder"}),
        )
        with self.assertRaises(llm.LLMError) as err:
            llm.chat([])
        self.assertNotIn("sensitive-placeholder", str(err.exception))
        self.assertNotIn("local-mock", str(err.exception))
        self.assertEqual(post.call_count, 1)

    @patch.object(config, "ZHIPU_API_KEY", "")
    @patch.object(llm.http_clients, "post")
    def test_missing_model_has_no_fallback(self, post):
        with self.assertRaises(llm.LLMError):
            llm.chat([])
        post.assert_not_called()
        self.assertIn("ZHIPU_API_KEY", config.require_keys())

    @patch.object(config, "ZHIPU_API_KEY", "local-mock")
    def test_optional_map(self):
        with patch.multiple(config, AMAP_KEY="", MAP_PROVIDER="amap"):
            self.assertTrue(config.draft_only())
        with patch.multiple(config, AMAP_KEY="other-mock", MAP_PROVIDER="amap"):
            self.assertFalse(config.draft_only())
            self.assertFalse(config.require_keys())


class Draft(TestCase):
    def test_copy_constraints_no_map(self):
        with patch.object(llm, "chat", return_value=reply(ONE)) as call:
            r = draft.generate(PAYLOAD)
        self.assertTrue(call.call_args.kwargs["json_mode"])
        self.assertEqual(r["budget"]["total"], 170)
        self.assertEqual(r["tool_calls"], 0)
        self.assertEqual(r["status"], "draft")
        self.assertNotIn("Open-Meteo", r["markdown"])
        self.assertEqual(r["itinerary"]["days"][0]["date"], "2027-01-02")
        self.assertTrue(pdf_export.build_itinerary_pdf(r).startswith(b"%PDF"))
        self.assertTrue(app.build_itinerary_ics(r))

    def test_repair_once(self):
        with patch.object(llm, "chat", side_effect=[reply({}), reply(ONE)]) as call:
            r = draft.generate(PAYLOAD)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(r["iterations"], 2)

    def test_reject_bad_days_and_fees(self):
        for bad in [
            dict(ONE, city="上海市"),
            dict(ONE, days=[]),
            {},
            dict(ONE, days=ONE["days"] * 2),
        ]:
            with self.assertRaises(ValueError):
                draft.parse(json.dumps(bad), PAYLOAD)
        for val in [-1, False, "免费", float("inf"), None]:
            bad = deepcopy(ONE)
            bad["days"][0]["lunch"][1] = val
            with self.assertRaises(ValueError):
                draft.parse(json.dumps(bad), PAYLOAD)

    def test_cancel_no_call(self):
        with patch.object(llm, "chat") as call:
            with self.assertRaises(agent.AgentError):
                draft.generate(PAYLOAD, lambda: True)
        call.assert_not_called()

    def test_wrong_city_twice(self):
        with patch.object(
            llm, "chat", return_value=reply(dict(ONE, city="上海市"))
        ) as call:
            with self.assertRaises(agent.AgentError):
                draft.generate(PAYLOAD)
        self.assertEqual(call.call_count, 2)


class Adjust(TestCase):
    def setUp(self):
        self.r = sample()
        self.items = self.r["itinerary"]["days"][0]["items"]

    def test_two_choices_no_mutation(self):
        before = deepcopy(self.r)
        proposal = adjust.proposals(self.r, 1, "第一站晚到45分钟，下午不动")
        self.assertEqual(len(proposal["options"]), 2)
        for i in [0, 1]:
            new = adjust.apply(self.r, proposal, i)
            day = new["itinerary"]["days"][0]["items"]
            self.assertEqual(day[0]["start"], "10:15")
            self.assertEqual(day[0]["end"], ("11:30", "12:15")[i])
            self.assertEqual(day[1]["start"], ("12:00", "12:45")[i])
            self.assertEqual(day[2], self.items[2])
            self.assertEqual(new["budget"], before["budget"])
            self.assertEqual(
                new["itinerary"]["days"][1:], before["itinerary"]["days"][1:]
            )
        self.assertEqual(before, self.r)

    def test_lock_and_train(self):
        for marker in ["locked", "long_haul"]:
            self.items[2][marker] = True
            for option in adjust.proposals(self.r, 1, "第一站晚到45分钟")["options"]:
                self.assertEqual(option["day"]["items"][2], self.items[2])
            del self.items[2][marker]

    def test_shortfall(self):
        with self.assertRaisesRegex(revisions.Conflict, "还差 15 分钟"):
            adjust.proposals(self.r, 1, "第一站晚到120分钟，下午不动")

    def test_extend_food(self):
        p = adjust.proposals(self.r, 1, "午饭多留半小时")
        end = p["options"][0]["day"]["items"]
        self.assertEqual(end[1]["end"], "14:00")
        self.assertEqual(end[2]["start"], "15:00")

    def test_closure(self):
        self.items[0].update(open_time="09:00-11:30 14:00-17:00")
        p = adjust.proposals(self.r, 1, "第一站晚到30分钟")
        self.assertEqual(p["options"][0]["day"]["items"][0]["end"], "11:30")
        with self.assertRaises(revisions.Conflict):
            adjust.proposals(self.r, 1, "第一站多留30分钟")

    def test_saved_route_minimum(self):
        self.items[2]["route_minutes"] = 90
        with self.assertRaises(revisions.Conflict):
            adjust.proposals(self.r, 1, "第一站晚到90分钟，下午不动")

    def test_stale_change(self):
        proposal = adjust.proposals(self.r, 1, "第一站推迟30分钟")
        self.items[0]["locked"] = True
        with self.assertRaises(revisions.Conflict):
            adjust.apply(self.r, proposal, 0)

    def test_explanation_and_no_online(self):
        with patch.object(llm, "chat") as call:
            for ask in [
                "改成下雨天",
                "第二天午餐多留30分钟",
                "第一站晚到190分钟",
                "第一站晚到0分钟",
            ]:
                with self.assertRaises(revisions.Conflict):
                    adjust.proposals(self.r, 1, ask)
        call.assert_not_called()

    def test_interpret_constrained_json(self):
        del self.r["example"]
        examples = [
            dict(kind="delay", index=0, minutes=35, protect=2),
            dict(kind="remove", index=0, minutes=30, protect=None),
        ]
        with patch.object(llm, "chat", side_effect=list(map(reply, examples))) as chat:
            p = adjust.proposals(self.r, 1, "路上耽搁了35分钟，下午的活动得准点开始")
            self.assertEqual(p["options"][0]["day"]["items"][0]["start"], "10:05")
            self.assertNotIn("budget", str(chat.call_args))
            with self.assertRaises(revisions.Conflict):
                adjust.proposals(self.r, 1, "帮我换掉一站")

    def test_every_minute(self):
        for n in range(1, 181):
            if n > 105:
                with self.assertRaises(revisions.Conflict):
                    adjust.proposals(self.r, 1, f"第一站晚到{n}分钟，下午不动")
                continue
            p = adjust.proposals(self.r, 1, f"第一站晚到{n}分钟，下午不动")
            for opt in p["options"]:
                items = opt["day"]["items"]
                self.assertEqual(items[2], self.items[2])
                self.assertEqual(sum(it["cut"] for it in opt["changes"]), n)
                self.assertFalse(
                    revisions.check_day(opt["day"], self.r["constraints"])[0]
                )


class UI(TestCase):
    def setUp(self):
        # 条件 / 偏好 / 历史会写进个人数据目录：测试用临时目录，避免读到上一次的存档
        data = patch.dict(os.environ, {"TRAVEL_AGENT_DATA": tempfile.mkdtemp()})
        data.start()
        self.addCleanup(data.stop)
        # UI is an offline logic test; an external site must not make it flaky.
        for p in (
            patch.object(digest, "cache_for", side_effect=lambda city: (city, None)),
            patch.object(digest, "fetch_digest", return_value={"status": "empty", "items": [], "message": "离线测试"}),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_timing_ui(self):
        started, release, finished = Event(), Event(), Event()

        def slow_fetch(*args, **kwargs):
            started.set()
            release.wait(25)  # exceeds the AppTest timeout; UI must not wait
            finished.set()
            return {"status": "empty", "items": [], "message": "离线测试"}

        with patch.object(digest, "fetch_digest", side_effect=slow_fetch):
            try:
                page = AppTest.from_file(str(BASE / "app.py"), default_timeout=18).run()
                # 首页卡片现在先进详情，再点「套用并修改」，跟真实用户路径一致
                page.button(key="choose_feat_0").click().run()
                fill = next(b.key for b in page.button if b.key and b.key.startswith("fill_"))
                page.button(key=fill).click().run()
                page.button(key="use_example").click().run()
                before = deepcopy(page.session_state["result"]["itinerary"])
                page.button(key="quick_0").click().run()
                self.assertEqual(page.session_state["result"]["itinerary"], before)
                page.button(key="discard_change").click().run()
                self.assertEqual(page.session_state["result"]["itinerary"], before)
                page.button(key="preview_change").click().run()
                page.button(key="accept_1").click().run()
                self.assertNotEqual(page.session_state["result"]["itinerary"], before)
                page.button(key="undo_trip").click().run()
                self.assertEqual(page.session_state["result"]["itinerary"], before)
                self.assertFalse(page.exception)
                self.assertTrue(started.wait(1), "详情或结果页应启动后台抓取")
                self.assertFalse(finished.is_set(), "导航和改时撤销不应等待小红书网络")
                result_city = page.session_state["result"]["constraints"]["city"]
                key = f"_xhs_digest::{result_city}"
                job = page.session_state[f"{key}::job"]
                release.set()
                job.result(timeout=3)
                page.run()
                self.assertNotIn(f"{key}::job", page.session_state)
                self.assertEqual(page.session_state[key]["status"], "empty")
                self.assertEqual(page.session_state["result"]["itinerary"], before)
                self.assertFalse(page.exception)
            finally:
                release.set()
                if started.is_set():
                    self.assertTrue(finished.wait(2))

    @patch.multiple(config, AMAP_KEY="", MAP_PROVIDER="amap", ZHIPU_API_KEY="test-only")
    def test_model_only_flow(self):
        with patch.object(llm, "chat", return_value=reply(ONE)) as chat, patch.object(
            agent.TravelAgent, "run_two_stage"
        ) as live:
            page = AppTest.from_file(str(BASE / "app.py"), default_timeout=20).run()
            page.text_input(key="f_idea").set_value(
                "深圳出发去北京，2个人玩1天，总预算400元"
            ).run()
            page.selectbox(key="f_origin").set_value(studio.LOCAL).run()
            page.selectbox(key="f_days").set_value(1).run()
            page.button(key="trip_go").click().run()
            if "_agent_job" in page.session_state:
                page.session_state["_agent_job"].finished.wait(5)
                page.run()
            self.assertFalse(page.exception)
            self.assertTrue(page.session_state["result"]["draft"])
            self.assertEqual(chat.call_count, 1)
            live.assert_not_called()
