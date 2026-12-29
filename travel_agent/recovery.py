"""保留可用日程，仅用本次已查到的真实景点修复日期和游览空缺。"""
from __future__ import annotations

from datetime import date, timedelta
import re

from . import validator


def fill_days(plan, c, candidates, weather):
    """按日序保留有效安排，预留后续日期的景点。无法补全时交给正常校验。"""
    if c.get("edit_day"):
        return []
    start = date.fromisoformat(c["start_date"])
    dates = [(start + timedelta(days=i)).isoformat() for i in range(c["days"])]
    slots = {}
    for pos, day in enumerate(plan.get("days") or [], 1):
        number = day.get("day", pos)
        # 未提供日序时 Pydantic 默认为 1，此时优先使用匹配的日期。
        if number == 1 and day.get("date") in dates:
            number = dates.index(day["date"]) + 1
        if number in slots or number not in range(1, len(dates) + 1):
            number = dates.index(day["date"]) + 1 if day.get("date") in dates else pos
        if number not in slots and 1 <= number <= len(dates):
            slots[number] = day
    days = []
    for n, when in enumerate(dates, 1):
        day = slots.get(n, {"items": [], "weather_note": ""})
        day.update(day=n, date=when)
        days.append(day)
    plan.update(days=days, city=c["city"])
    empty = [day for day in days if not any(i.get("type") == "attraction" for i in day["items"])]
    if not empty:
        return []

    used = {i.get("name") for d in days for i in d["items"] if i.get("type") == "attraction"}
    used.update(p["name"] for p in candidates if p.get("requested") in used)
    pool = {p["name"]: p for p in candidates if p["name"] not in used}
    rain = {r["date"] for r in weather if r.get("date") and r.get("is_outdoor_ok") is False}
    must = [p.strip() for p in re.split(r"[、，,；;\n]", c.get("must_do") or "") if p.strip()]
    cross = c.get("origin") and c["origin"].removesuffix("市") != c["city"].removesuffix("市")
    choices = {}
    for day in empty:
        number = day["day"]
        options = []
        weekday = date.fromisoformat(day["date"]).weekday()
        for name, poi in pool.items():
            hours = poi.get("open_time") or ""
            indoor = validator.is_indoor(poi)
            if (weekday in validator.closed_weekdays(hours)
                    or (c.get("pet") and indoor)
                    or (c.get("no_mountain") and any(w in name for w in validator.MOUNTAIN_WORDS))):
                continue
            for begin, end in (("09:30", "11:00"), ("14:30", "16:00")):
                a, b = validator.parse_hm(begin), validator.parse_hm(end)
                if number == 1 and (a < (validator.parse_hm(c.get("arrive_time")) or 0)
                                    or (cross and len(days) > 1 and a < 720)):
                    continue
                if number == len(days) and (b > (validator.parse_hm(c.get("return_time")) or 1440)
                                            or (cross and len(days) > 1 and b > 720)):
                    continue
                windows = validator.opening_windows(hours)
                if windows and not any(x <= a and b <= y for x, y in windows):
                    continue
                if any((validator.parse_hm(i.get("start")) or 0) < b + 15 and
                       (validator.parse_hm(i.get("end")) or 0) > a - 15 for i in day["items"]):
                    continue
                score = (day["date"] in rain and not indoor,
                         not any(q in name or name in q for q in must),
                         name not in c.get("request", "") and not poi.get("requested"),
                         bool(c.get("indoor") and not indoor))
                options.append((score, name, begin, end))
                break
        choices[number] = sorted(options, key=lambda v: v[0])
    # 先给开放选择少的日期分配，避免前一天占用后一天唯一可用的场馆。
    filled = []
    for day in sorted(empty, key=lambda d: len(choices[d["day"]])):
        for _, name, begin, end in choices[day["day"]]:
            if name in used:
                continue
            poi = pool[name]
            day["items"].append(dict(type="attraction", name=name, start=begin, end=end,
                                     lng=poi["lng"], lat=poi["lat"], transport="driving",
                                     indoor=validator.is_indoor(poi), open_time=poi.get("open_time") or "",
                                     cost=None, cost_basis="unknown", recovered_sight=True,
                                     note="从当日可用的地图候选中补充"))
            day["items"].sort(key=lambda i: validator.parse_hm(i.get("start")) or 0)
            used.add(name)
            filled.append(day["day"])
            break
    return sorted(filled)


def limit_visits(plan, constraints, candidates):
    """慢节奏行程删减超量的可选景点，保留预约、点名景点和用餐住宿。"""
    limit = constraints.get("max_attractions")
    if not limit or constraints.get("edit_day"):
        return []
    named = {p["name"] for p in candidates if p.get("requested")}
    removed = []
    for day in plan["days"]:
        visits = [it for it in day["items"] if it.get("type") == "attraction"]
        excess = len(visits) - limit
        for item in reversed(visits):
            if excess <= 0:
                break
            if (validator.required_place(item, constraints) or item.get("locked")
                    or item.get("name") in named or item.get("name") in constraints.get("request", "")):
                continue
            day["items"].remove(item)
            removed.append(item["name"])
            excess -= 1
    return removed
