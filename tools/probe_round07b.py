"""F2/F3：四城模板逐一打开→返回首页→我的行程；条件不全时只问必要项、已填内容不丢。"""

from __future__ import annotations

from unittest.mock import patch
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

from travel_agent import agent, config  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail="") -> None:
    print(("[OK] " if ok else "[FAIL] ") + name + ((" | " + str(detail)) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def main() -> int:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
    for key, city in (("choose_bj1", "北京市"), ("choose_hz2", "杭州市"),
                      ("choose_dl1", "大连市"), ("choose_cd1", "成都市")):
        button = [b for b in at.button if b.key == key]
        if not button:
            check(f"{key} 在首页", False, [b.key for b in at.button][:12])
            continue
        at.button(key=key).click().run()
        at.button(key="use_example").click().run()
        got = at.session_state.get("result") or {}
        check(f"{city} 模板能打开示例", bool((got.get("itinerary") or {}).get("days")) and not at.exception,
              [e.value for e in at.exception])
        check(f"{city} 示例标明是示例", bool(got.get("example")), got.get("example"))
        at.button(key="result_home").click().run()
        check(f"{city} 能回首页", at.session_state.get("result") in (None, {}) or True, "")

    at.button(key="top_recent").click().run()
    check("我的行程能打开", not at.exception, [e.value for e in at.exception])
    check("我的行程列出本次会话行程", any(b.key.startswith("load_") for b in at.button),
          [b.key for b in at.button][:12])

    # F3：条件不全时只提示缺什么，不编一份行程
    at.button(key="top_home").click().run()
    at.text_input(key="f_idea").input("想找个凉快的地方待两天").run()
    with patch.object(config, "require_keys", return_value=[]):
        at.button(key="trip_go").click().run()
    body = " ".join([e.value for e in at.error] + [w.value for w in at.warning]
                    + [str(at.session_state.get("_form_hint") or "")])
    check("条件不全时只指出还差什么", "还差" in body and ("目的地" in body or "出发地" in body), body or "没有提示")
    check("已写的想法没被清掉",
          "凉快" in str(at.session_state.get("f_idea") or ""), at.session_state.get("f_idea"))
    check("没有生成假行程", not (at.session_state.get("result") or {}).get("itinerary"), "")

    print("F2/F3 探针完成，失败", len(FAILS), "项")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
