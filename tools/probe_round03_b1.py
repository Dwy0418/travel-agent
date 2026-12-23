"""B1 界面探针：录入预约时段 → 起止时间被替换并锁定 → 锁定后不能顺延。

用虚拟地点与路线，不发真实请求。
"""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

from travel_agent import agent, tools  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail="") -> None:
    print(("[OK] " if ok else "[FAIL] ") + name + ((" | " + str(detail)) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def build_result():
    plan = {
        "city": "北京市",
        "days": [
            {"day": 1, "date": "2026-12-25", "items": [
                {"type": "attraction", "name": "天安门广场", "start": "09:00", "end": "11:00",
                 "cost": 0, "lng": 116.397, "lat": 39.903, "transport": "walking"}]},
            {"day": 2, "date": "2026-12-26", "items": [
                {"type": "attraction", "name": "故宫博物院", "start": "09:00", "end": "11:30",
                 "cost": 180, "lng": 116.397, "lat": 39.916, "locked": True, "transport": "walking"},
                {"type": "food", "name": "王府井午餐", "start": "11:45", "end": "13:00",
                 "cost": 90, "lng": 116.410, "lat": 39.914, "transport": "walking"},
                {"type": "attraction", "name": "陕西历史博物馆", "start": "13:30", "end": "15:30",
                 "cost": 120, "lng": 116.396, "lat": 39.925, "transport": "walking"}]},
        ],
    }
    cons = {"city": "北京市", "days": 2, "people": 2, "budget": 4000, "start_date": "2026-12-25",
            "origin": "深圳市", "lng": 116.4074, "lat": 39.9042, "transport_mode": "high_speed",
            "companions": [], "return_time": "17:00", "station_buffer": 60, "transfer_minutes": 40}
    result = {"status": "ok", "itinerary": plan, "constraints": cons,
              "budget": tools.apply_cap(tools.summarize_cost(plan), float(cons["budget"])),
              "trace": [], "issues": []}
    result["markdown"] = agent.render_markdown(result)
    return result


def main() -> int:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
    at.session_state["result"] = build_result()
    at.run()
    check("结果页无异常", not at.exception, [e.value for e in at.exception])

    at.selectbox(key="item_2").select(2).run()
    field = [t for t in at.text_input if t.key == "resv_2_2"]
    check("第 2 天有预约时段输入框", bool(field), [t.key for t in at.text_input][:20])
    if not field:
        return 1
    at.text_input(key="resv_2_2").input("14:00-15:00").run()
    at.button(key="resv_save_2_2").click().run()
    check("保存后无异常", not at.exception, [e.value for e in at.exception])

    item = at.session_state["result"]["itinerary"]["days"][1]["items"][2]
    check("起止时间按预约替换", (item["start"], item["end"]) == ("14:00", "15:00"), item)
    check("已写入 reserved", item.get("reserved") == "14:00-15:00", item.get("reserved"))
    check("已锁定", item.get("locked") is True, item.get("locked"))
    check("可撤销一次", len(at.session_state["_undo"]) == 1, len(at.session_state.get("_undo") or []))

    delay = [b for b in at.button if b.key == "delay_2"]
    check("锁定后顺延按钮不可用", bool(delay) and delay[0].disabled, [b.disabled for b in delay])

    note = " ".join(m.value for m in at.success)
    check("提示写明未查余票", "未查询余票" in note, note or "没有成功提示")

    at.button(key="undo_trip").click().run()
    back = at.session_state["result"]["itinerary"]["days"][1]["items"][2]
    check("撤销恢复原时段", (back["start"], back["end"]) == ("13:30", "15:30"), back)
    check("撤销后不再锁定", not back.get("locked"), back.get("locked"))

    print("B1 探针完成，失败", len(FAILS), "项")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
