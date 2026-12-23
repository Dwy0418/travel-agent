"""G1–G2：本地改时不调模型、撤销不重生成；鉴权失败不重试、限流重试有限、不泄露密钥。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

from travel_agent import agent, config, llm, tools  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail="") -> None:
    print(("[OK] " if ok else "[FAIL] ") + name + ((" | " + str(detail)) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


class FakeResp:
    def __init__(self, code: int, body):
        self.status_code = code
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


def fake_post(code, body, counter):
    def post(*_a, **_k):
        counter.append(1)
        return FakeResp(code, body)
    return post


def main() -> int:
    key = getattr(config, "ZHIPU_API_KEY", "")

    # 鉴权失败：只发一次请求，提示里没有密钥
    hits: list[int] = []
    old_post, old_sleep = llm.requests.post, llm.time.sleep
    llm.time.sleep = lambda *_: None
    try:
        llm.requests.post = fake_post(401, {"error": {"code": "1000"}}, hits)
        try:
            llm.chat([{"role": "user", "content": "hi"}])
        except llm.LLMError as exc:
            msg = str(exc)
            check("401 立刻失败不重试", len(hits) == 1, len(hits))
            check("鉴权提示不含密钥", bool(key) and key not in msg or not key, msg)
            check("鉴权提示说明检查密钥", "密钥" in msg, msg)
        else:
            check("401 应抛错", False, "没有异常")

        # 限流：重试次数有限
        hits2: list[int] = []
        llm.requests.post = fake_post(429, {"error": {"code": "1302"}}, hits2)
        try:
            llm.chat([{"role": "user", "content": "hi"}])
        except llm.LLMError as exc:
            check("429 重试有限", len(hits2) == config.LLM_RETRIES + 1, (len(hits2), config.LLM_RETRIES))
            check("限流提示可读", "频繁" in str(exc), str(exc))

        # 200 但不是 JSON：给出可读错误
        hits3: list[int] = []
        llm.requests.post = fake_post(200, None, hits3)
        try:
            llm.chat([{"role": "user", "content": "hi"}])
        except llm.LLMError as exc:
            check("坏 JSON 有可读提示", "没有返回可用内容" in str(exc), str(exc))
        else:
            check("坏 JSON 应抛错", False, "没有异常")
    finally:
        llm.requests.post, llm.time.sleep = old_post, old_sleep

    # 本地改时：不碰模型、不碰地图
    calls = {"chat": 0, "route": 0}
    real_chat, real_route = agent.llm.chat, tools.plan_route

    def no_chat(*a, **k):
        calls["chat"] += 1
        raise AssertionError("本地改时不该调用模型")

    def count_route(*a, **k):
        calls["route"] += 1
        return real_route(*a, **k)

    agent.llm.chat = no_chat
    tools.plan_route = count_route
    try:
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
        at.session_state["result"] = None
        at.run()
        at.session_state["page"] = "home"
        at.run()
        at.button(key="choose_bj1").click().run()
        at.button(key="use_example").click().run()
        check("示例打开无异常", not at.exception, [e.value for e in at.exception])
        before = at.session_state["result"]["itinerary"]["days"][0]["items"][0]["start"]
        at.button(key="delay_1").click().run()
        after = at.session_state["result"]["itinerary"]["days"][0]["items"][0]["start"]
        check("顺延只改本地时间", before != after, (before, after))
        check("顺延不调模型", calls["chat"] == 0, calls)
        check("顺延不查地图", calls["route"] == 0, calls)
        at.button(key="undo_trip").click().run()
        back = at.session_state["result"]["itinerary"]["days"][0]["items"][0]["start"]
        check("撤销回到原时间", back == before, (before, back))
        check("撤销也不调模型", calls["chat"] == 0, calls)
    finally:
        agent.llm.chat, tools.plan_route = real_chat, real_route

    print("G 探针完成，失败", len(FAILS), "项")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
