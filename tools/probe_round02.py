"""A8/A9 复验：第一站晚到 45 / 120 分钟且「下午不动」时的真实表现。

只跑本地代码，不联网；输出用于人工核对，不作为测试断言。
"""

from __future__ import annotations

from travel_agent import adjust, agent, revisions as rev

CONSTRAINTS = {
    "city": "北京",
    "start_date": "2026-12-26",
    "days": 1,
    "people": 2,
    "budget": 1000,
    "lng": 116.407,
    "lat": 39.904,
    "preferences": "",
}


def itinerary():
    return {
        "city": "北京",
        "summary": "A8/A9 复验用样例",
        "days": [
            {
                "day": 1,
                "date": "2026-12-26",
                "items": [
                    {"name": "故宫博物院", "type": "attraction", "start": "09:30", "end": "11:30",
                     "cost": 120, "open_time": "08:30-17:00", "transport": "driving",
                     "lng": 116.397, "lat": 39.916, "route_minutes": 20},
                    {"name": "午餐与休息", "type": "food", "start": "12:00", "end": "13:30",
                     "cost": 110, "transport": "", "lng": 116.40, "lat": 39.92, "route_minutes": 15},
                    {"name": "景山公园", "type": "attraction", "start": "14:30", "end": "16:00",
                     "cost": 4, "open_time": "06:30-21:00", "transport": "walking",
                     "lng": 116.396, "lat": 39.925, "route_minutes": 30},
                ],
            }
        ],
    }


def result():
    it = itinerary()
    return {
        "status": "ok",
        "_local_id": "probe-a8",
        "constraints": CONSTRAINTS,
        "itinerary": it,
        "example": True,
        "issues": [],
        "iterations": 0,
        "tool_calls": 0,
        "elapsed": 0,
        "trace": [],
        "budget": {},
        "markdown": "",
    }


def show(title, fn):
    print(f"== {title} ==")
    try:
        draft = fn()
    except rev.Conflict as exc:
        print("  拒绝：", exc)
        return
    for i, option in enumerate(draft["options"], 1):
        print(f"  方案{i}（{option['label']}）：")
        for change in option["changes"]:
            print(f"    {change['name']}：{change['before']} → {change['after']}（压缩 {change['cut']} 分钟）")
        print("    待核实：", option["unknown"] or "无")
    day = draft["options"][0]["day"]["items"]
    print("  首站结束：", day[0]["end"], "｜午餐：", day[1]["start"], "-", day[1]["end"],
          "｜下午：", day[2]["start"], "-", day[2]["end"])


if __name__ == "__main__":
    show("A8 第一站晚到 45 分钟，下午不动", lambda: adjust.proposals(result(), 1, "第一站晚到45分钟，下午不动"))
    show("A9 第一站晚到 120 分钟，下午不动", lambda: adjust.proposals(result(), 1, "第一站晚到120分钟，下午不动"))
    show("对照 午餐多留 30 分钟", lambda: adjust.proposals(result(), 1, "午餐多留30分钟"))
