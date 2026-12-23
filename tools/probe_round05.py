"""D1–D3 界面探针：保存 → 重启（新建会话）仍在 → 复制 → 改名 → 删除。

全程用临时数据目录与虚拟行程，不写用户真实存档。
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

from travel_agent import agent, store, tools  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail="") -> None:
    print(("[OK] " if ok else "[FAIL] ") + name + ((" | " + str(detail)) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def build_result():
    plan = {"city": "北京市", "days": [{"day": 1, "date": "2026-12-25", "items": [
        {"type": "attraction", "name": "故宫博物院", "start": "09:00", "end": "11:30",
         "cost": 180, "locked": True, "reserved": "09:00-11:30", "lng": 116.397, "lat": 39.916},
    ]}]}
    cons = {"city": "北京市", "days": 1, "people": 2, "budget": 3000, "start_date": "2026-12-25",
            "origin": "深圳市"}
    result = {"status": "ok", "itinerary": plan, "constraints": cons,
              "budget": tools.apply_cap(tools.summarize_cost(plan), 3000.0),
              "trace": [], "issues": [], "_local_id": "trip-a"}
    result["markdown"] = agent.render_markdown(result)
    return result


def open_page(at):
    at.session_state["result"] = build_result()
    at.session_state["page"] = "recent"
    at.run()


def main() -> int:
    tmp = tempfile.TemporaryDirectory()
    old = os.environ.get("TRAVEL_AGENT_DATA")
    os.environ["TRAVEL_AGENT_DATA"] = tmp.name
    try:
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
        open_page(at)
        check("我的行程页无异常", not at.exception, [e.value for e in at.exception])
        check("页面上有保存按钮", any(b.key == "save_trip" for b in at.button),
              [b.key for b in at.button][:12])

        at.text_input(key="save_name").input("春节北京").run()
        at.button(key="save_trip").click().run()
        rows = store.list_trips()
        check("保存后本机有一份存档", len(rows) == 1, rows)
        check("存档记录锁定与预约", rows and rows[0]["locked"] == 1 and rows[0]["reserved"] == 1, rows)

        # 重启：新建一个会话，只共享同一份数据目录
        at2 = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
        at2.session_state["page"] = "recent"
        at2.run()
        check("重启后仍能看到存档", "春节北京" in " ".join(m.value for m in at2.markdown), "")
        check("重启后页面无异常", not at2.exception, [e.value for e in at2.exception])

        first = rows[0]["id"]
        at2.button(key=f"scopy_{first}").click().run()
        check("复制后有两份", len(store.list_trips()) == 2, len(store.list_trips()))

        at2.text_input(key=f"sname_{first}").input("春节北京 · 改").run()
        at2.button(key=f"srename_{first}").click().run()
        names = [r["name"] for r in store.list_trips()]
        check("改名只影响这一份", "春节北京 · 改" in names, names)

        at3 = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
        at3.session_state["page"] = "recent"
        at3.run()
        check("删除按钮默认不可点", any(b.key == f"sdel_{first}" and b.disabled for b in at3.button),
              [(b.key, b.disabled) for b in at3.button if b.key and b.key.startswith("sdel")])
        at3.checkbox(key=f"sdel_ok_{first}").check().run()
        at3.button(key=f"sdel_{first}").click().run()
        left = [r["name"] for r in store.list_trips()]
        check("确认后才删除", "春节北京 · 改" not in left, left)

        # 打开存档：恢复成结果页，且日期、金额、锁定一致
        rest = store.list_trips()
        if rest:
            at4 = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
            at4.session_state["page"] = "recent"
            at4.run()
            at4.button(key=f"sopen_{rest[0]['id']}").click().run()
            got = at4.session_state.get("result") or {}
            item = ((got.get("itinerary") or {}).get("days") or [{}])[0].get("items", [{}])[0]
            check("打开存档回到结果页", bool(got.get("itinerary")) and not at4.exception,
                  [e.value for e in at4.exception])
            check("打开后时间金额锁定一致",
                  (item.get("start"), item.get("cost"), item.get("locked")) == ("09:00", 180, True), item)
    finally:
        if old is None:
            os.environ.pop("TRAVEL_AGENT_DATA", None)
        else:
            os.environ["TRAVEL_AGENT_DATA"] = old
        tmp.cleanup()

    print("D1–D3 探针完成，失败", len(FAILS), "项")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
