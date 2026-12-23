"""C3/C4 界面探针：候选 → 说「第二个」→「确认采用」→ 只撤销刚才那步；换行程后不套旧候选。

全程用虚拟地点与路线，不发真实请求。
"""

from __future__ import annotations

from pathlib import Path
from copy import deepcopy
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


INDOORS = [
    {"name": "首都博物馆", "lng": 116.340, "lat": 39.907, "address": "复兴门外大街16号",
     "open_time": "09:00-17:00", "cost": 60, "type": "科教文化服务;博物馆", "photos": []},
    {"name": "中国美术馆", "lng": 116.409, "lat": 39.924, "address": "五四大街1号",
     "open_time": "09:00-17:00", "cost": 0, "type": "科教文化服务;美术馆", "photos": []},
    {"name": "北京天文馆", "lng": 116.335, "lat": 39.938, "address": "西直门外大街138号",
     "open_time": "09:00-16:30", "cost": 45, "type": "科教文化服务;科技馆", "photos": []},
]


def fake_search(city, keyword, count=10):
    return {"success": True, "city": city, "keyword": keyword, "count": len(INDOORS),
            "pois": [dict(x) for x in INDOORS]}


def fake_route(a, b, c, d, mode="driving"):
    return {"success": True, "mode": mode, "distance_m": 3000, "duration_sec": 12 * 60,
            "cost_yuan": 0, "estimated": False}


def fake_weather(lng, lat, days=3):
    return {"success": True, "timezone": "Asia/Shanghai", "days": [
        {"date": "2026-12-25", "rain_prob": 10, "is_rainy": False, "weathercode": 1},
        {"date": "2026-12-26", "rain_prob": 10, "is_rainy": False, "weathercode": 1},
    ]}


def build_result(tag="trip-a"):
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
                {"type": "attraction", "name": "景山公园", "start": "13:30", "end": "15:30",
                 "cost": 120, "lng": 116.396, "lat": 39.925, "transport": "walking"},
                {"type": "attraction", "name": "什刹海", "start": "16:00", "end": "17:30",
                 "cost": 0, "lng": 116.383, "lat": 39.940, "transport": "walking"}]},
        ],
    }
    cons = {"city": "北京市", "days": 2, "people": 3, "budget": 4000, "start_date": "2026-12-25",
            "origin": "深圳市", "lng": 116.4074, "lat": 39.9042, "transport_mode": "high_speed",
            "companions": []}
    result = {"status": "ok", "itinerary": plan, "constraints": cons,
              "budget": tools.apply_cap(tools.summarize_cost(plan), float(cons["budget"])),
              "trace": [], "issues": [], "_local_id": tag}
    result["markdown"] = agent.render_markdown(result)
    return result


def say(at, sentence: str) -> None:
    """把一句话打进「临时有变？」并按预览/发送。"""
    at.text_input(key="adjust_phrase").input(sentence).run()
    at.button(key="preview_change").click().run()


def notes(at) -> str:
    parts = [m.value for m in at.info] + [m.value for m in at.warning] + [m.value for m in at.success]
    return " / ".join(parts)


def main() -> int:
    tools.search_poi, tools.plan_route, tools.get_weather = fake_search, fake_route, fake_weather
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
    at.session_state["result"] = build_result()
    at.run()
    check("结果页无异常", not at.exception, [e.value for e in at.exception])

    # 句子说第 2 天、面板停在第 1 天：必须提醒切换，不能改错一天
    say(at, "第2天下午改室内")
    check("日期不符时只提醒切换", not at.session_state.get("_swap_preview")
          and "先把上面的日期切到第 2 天" in notes(at), notes(at))

    at.selectbox(key="adjust_day").select(2).run()
    say(at, "第2天下午改室内")
    preview = at.session_state.get("_swap_preview") or {}
    names = [c["name"] for c in preview.get("candidates") or []]
    check("给出至少两个室内候选", len(names) >= 2, names or notes(at))

    if len(names) >= 2:
        say(at, "第二个更合适")
        pick = (at.session_state.get("_swap_preview") or {}).get("pick")
        check("说「第二个」只记下选择，不改行程",
              pick == 1 and at.session_state["result"]["itinerary"]["days"][1]["items"][2]["name"] == "景山公园",
              pick)
        check("追问里点明已选哪个", "已选第 2 个" in notes(at), notes(at))

        say(at, "确认采用")
        now = at.session_state["result"]["itinerary"]["days"][1]["items"][2]["name"]
        check("再说「确认采用」才替换", now == names[1], (now, names))
        check("这一次改动进了撤销栈", len(at.session_state.get("_undo") or []) == 1,
              len(at.session_state.get("_undo") or []))

    # 第二步：午饭多留半小时，再确认；随后只撤销这一步
    say(at, "午餐多留30分钟")
    prop = at.session_state.get("_time_preview") or {}
    check("午饭调整给出方案", bool(prop.get("options")), notes(at))
    if prop.get("options"):
        if len(prop["options"]) > 1:
            say(at, "第一个")
            prop = at.session_state.get("_time_preview") or {}
        say(at, "确认采用")
        check("午饭改完无异常", not at.exception, [e.value for e in at.exception])
                                        for i in at.session_state["result"]["itinerary"]["days"][1]["items"]]))
        check("两处修改都在栈里", len(at.session_state.get("_undo") or []) == 2,
              len(at.session_state.get("_undo") or []))
        say(at, "只撤销刚才那步")
        check("只撤销一步后无异常", not at.exception, [e.value for e in at.exception])
        check("撤销后剩余一步历史", len(at.session_state.get("_undo") or []) == 1,
              len(at.session_state.get("_undo") or []))
        back = at.session_state["result"]["itinerary"]["days"][1]["items"][2]["name"]
        check("更早的换点仍在", back == names[1] if len(names) >= 2 else True, back)

    # C4：换了一份行程后说「就第二个」，只能追问，不能套旧候选
    at.session_state["_swap_preview"] = dict(
        preview or {}, trip="trip-a", candidates=[{"name": "旧候选", "why": [], "legs": {}}]
    )
    at.session_state["result"] = build_result("trip-b")
    at.run()
    before = deepcopy(at.session_state["result"]["itinerary"])
    say(at, "就第二个")
    check("换行程后旧候选不生效", at.session_state["result"]["itinerary"] == before)
    check("换行程后如实追问", "没有待确认的候选" in notes(at), notes(at))

    print("C3/C4 探针完成，失败", len(FAILS), "项")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
