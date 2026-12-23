"""界面探针：换站候选 → 采用 → 撤销，全程用虚拟地点与路线，不发真实请求。"""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

from travel_agent import agent, config, tools  # noqa: E402

MUSEUM = {
    "name": "首都博物馆", "lng": 116.340, "lat": 39.907, "address": "复兴门外大街16号",
    "open_time": "09:00-17:00", "cost": 60, "type": "科教文化服务;博物馆", "photos": [],
}


def fake_search(city, keyword, count=10):
    return {"success": True, "city": city, "keyword": keyword, "count": 1, "pois": [dict(MUSEUM)]}


def fake_route(a, b, c, d, mode="driving"):
    return {"success": True, "mode": mode, "distance_m": 3000, "duration_sec": 12 * 60, "cost_yuan": 0,
            "estimated": False}


def fake_weather(lng, lat, days=3):
    return {"success": True, "timezone": "Asia/Shanghai", "days": [
        {"date": "2026-12-25", "rain_prob": 10, "is_rainy": False, "weathercode": 1},
        {"date": "2026-12-26", "rain_prob": 80, "is_rainy": True, "weathercode": 61},
    ]}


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
                {"type": "attraction", "name": "景山公园", "start": "13:30", "end": "15:30",
                 "cost": 120, "lng": 116.396, "lat": 39.925, "transport": "walking"},
                {"type": "attraction", "name": "什刹海", "start": "16:00", "end": "17:30",
                 "cost": 0, "lng": 116.383, "lat": 39.940, "transport": "walking"}]},
        ],
    }
    cons = {"city": "北京市", "days": 2, "people": 3, "budget": 4000, "start_date": "2026-12-25",
            "origin": "深圳市", "lng": 116.4074, "lat": 39.9042, "transport_mode": "high_speed", "companions": []}
    result = {"status": "ok", "itinerary": plan, "constraints": cons,
              "budget": tools.apply_cap(tools.summarize_cost(plan), float(cons["budget"])),
              "trace": [], "issues": []}
    result["markdown"] = agent.render_markdown(result)
    return result


def main() -> int:
    tools.search_poi, tools.plan_route, tools.get_weather = fake_search, fake_route, fake_weather
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
    at.session_state["result"] = build_result()
    at.run()
    fails = []

    def check(name, ok, detail=""):
        print(("[OK] " if ok else "[FAIL] ") + name + (" | " + str(detail) if detail and not ok else ""))
        if not ok:
            fails.append(name)

    check("结果页无异常", not at.exception, [e.value for e in at.exception])
    at.selectbox(key="item_2").select(2).run()  # 选到景山公园那一站
    swap = [b for b in at.button if b.key == "swap_2"]
    check("第 2 天有更换地点按钮", bool(swap), [b.key for b in at.button][:20])
    if not swap:
        return 1
    swap[0].click().run()
    preview = at.session_state["_swap_preview"]
    names = [c["name"] for c in preview["candidates"]]
    check("候选里出现首都博物馆", names == ["首都博物馆"], names)
    check("候选带天气提示", any("有雨" in n for n in preview["notes"]), preview["notes"])
    md = " ".join(str(m.value) for m in list(at.markdown) + list(at.caption))
    check("页面写明尚未修改原行程", "尚未修改原行程" in md)
    check("页面写明费用差", "总价多 ¥60" in md, [s for s in md.split("<") if "总价" in s][:3])

    use = [b for b in at.button if b.key == "swap_use_0"]
    check("候选有采用按钮", bool(use))
    if use:
        use[0].click().run()
    item = at.session_state["result"]["itinerary"]["days"][1]["items"][2]
    check("采用后目标站已替换", item["name"] == "首都博物馆", item["name"])
    check("采用后整单费用为 180", item["cost"] == 180, item["cost"])
    check("采用后写入撤销栈", len(at.session_state["_undo"]) == 1, len(at.session_state["_undo"]))
    check("采用后不再显示候选", at.session_state.get("_swap_preview") is None)

    undo = [b for b in at.button if b.key == "undo_trip"]
    check("页面有撤销按钮", bool(undo))
    if undo:
        undo[0].click().run()
    item = at.session_state["result"]["itinerary"]["days"][1]["items"][2]
    check("撤销后恢复原站点与费用", item["name"] == "景山公园" and item["cost"] == 120, item)
    print("FAILS:", fails)
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
