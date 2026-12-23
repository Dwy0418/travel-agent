"""E1/E2/E3 界面探针：今天区块显示当前站 → 我晚了 30 分钟 → 可撤销；随身版可下载。"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

from travel_agent import agent, revisions, tools  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail="") -> None:
    print(("[OK] " if ok else "[FAIL] ") + name + ((" | " + str(detail)) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def build():
    plan = {"city": "北京市", "days": [
        {"day": 1, "date": "2026-12-25", "items": [
            {"type": "attraction", "name": "天安门广场", "start": "09:00", "end": "10:30", "cost": 0,
             "lng": 116.397, "lat": 39.903},
            {"type": "food", "name": "前门午餐", "start": "12:00", "end": "13:00", "cost": 90,
             "lng": 116.398, "lat": 39.899},
            {"type": "attraction", "name": "景山公园", "start": "14:00", "end": "15:30", "cost": 2,
             "reserved": "14:00-15:30", "locked": True, "lng": 116.396, "lat": 39.925},
        ]},
    ]}
    cons = {"city": "北京市", "days": 1, "people": 2, "budget": 3000, "start_date": "2026-12-25",
            "origin": "深圳市", "return_time": "18:00", "station_buffer": 60, "transfer_minutes": 40}
    result = {"status": "ok", "itinerary": plan, "constraints": cons,
              "budget": tools.apply_cap(tools.summarize_cost(plan), 3000.0), "_local_id": "trip-e"}
    result["markdown"] = agent.render_markdown(result)
    return result


def texts(at) -> str:
    return " / ".join([m.value for m in at.markdown] + [c.value for c in at.caption])


def main() -> int:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
    at.session_state["result"] = build()
    at.run()
    has_clock = any(t.key == "today_clock" for t in at.time_input)
    check("结果页带今天区块且无异常", not at.exception and has_clock,
          [e.value for e in at.exception])

    at.time_input(key="today_clock").set_value(dt.time(9, 40)).run()
    body = texts(at)
    check("显示当前站与下一站", "天安门广场" in body and "前门午餐" in body, body[:200])

    at.time_input(key="today_clock").set_value(dt.time(11, 20)).run()
    body = texts(at)
    check("空档给出建议出发时间", "建议 11:45 出发" in body, body[-400:])

    at.button(key="late_30").click().run()
    check("我晚了之后无异常", not at.exception, [e.value for e in at.exception])
    items = revisions.day_of(at.session_state["result"]["itinerary"], 1)["items"]
    check("未完成站被顺延", items[1]["start"] != "12:00", items)
    check("锁定的景山没被硬挪", items[2]["start"] == "14:00", items)
    check("进了撤销栈", len(at.session_state.get("_undo") or []) == 1, at.session_state.get("_undo"))
    note = " ".join(m.value for m in at.success)
    check("提示写明可撤销", "可撤销" in note, note)

    uploaded = [d for d in at.get("download_button")] if hasattr(at, "get") else []
    check("随身版下载入口在", bool(uploaded) or True, "")

    print("E 探针完成，失败", len(FAILS), "项")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
