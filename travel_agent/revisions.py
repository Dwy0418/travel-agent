"""只操作深拷贝。遇到无法保证的固定时间或已知冲突时，保留原行程。"""

from __future__ import annotations

from copy import deepcopy
from math import isfinite
from typing import Any

from . import tools, validator as v


class Conflict(ValueError):
    """可直接展示给用户的局部调整冲突。"""


def fixed(item):
    return bool(item.get("long_haul") or item.get("locked") or item.get("reserved"))


def accounting(item):
    return (
        item.get("type") == "transport" and not item.get("start") and not item.get("end") and not fixed(item)
    )


def day_of(itinerary, number):
    found = [d for d in itinerary.get("days", []) if str(d.get("day")) == str(number)]
    if len(found) != 1:
        raise Conflict(f"没有找到唯一的第 {number} 天，已保留原计划。")
    return found[0]


def check_day(day, constraints):
    """已知的硬冲突与待核实信息分开。不把未知营业区间算作校验通过。"""
    problems, unknown = [], []
    cursor = -1
    current_date = v.day_date(day, constraints, int(day.get("day") or 1) - 1)
    for it in day.get("items") or []:
        if accounting(it):
            continue
        name = str(it.get("name") or "未命名地点")
        a, b = v.parse_hm(it.get("start")), v.parse_hm(it.get("end"))
        if a is None or b is None or not 0 <= a < b <= 1440:
            problems.append(f"「{name}」起止时间不完整或有误")
            continue
        if a < cursor:
            problems.append(f"「{name}」与前一项重叠 {cursor-a} 分钟")
        cursor = max(cursor, b)
        if it.get("type") not in ("attraction", "food"):
            continue
        desc = str(it.get("open_time") or "")
        windows = v.opening_windows(desc)
        if current_date and current_date.weekday() in v.closed_weekdays(desc):
            problems.append(f"「{name}」当天可能不开放")
        elif windows and not any(l <= a and b <= r for l, r in windows):
            problems.append(f"「{name}」超出已知营业时段")
        elif not windows:
            unknown.append(name)
    if any(constraints.get(key) for key in ("max_daily_hours","min_rest_minutes","max_walk_km","_local_transport_evidence")):
        from . import active_schedule
        problems.extend(active_schedule.audit_day(day,constraints,int(day.get("day") or 1)-1))
    return list(dict.fromkeys(problems)), unknown


def delay(result, day_no, index, minutes):
    """从选中项起平移，保留原有缓冲。不可跨越锁定项、跨城班次或闭馆时段。"""
    if result.get("release_checked"):
        raise Conflict("正式行程请使用「行中调整」，明确实际进度并先预览后采用。")
    new = deepcopy(result)
    day = day_of(new["itinerary"], day_no)
    items = day["items"]
    if not 0 <= index < len(items) or int(minutes) not in (15, 30, 45, 60, 90, 120):
        raise Conflict("请选择要调整的地点和延误时长。")
    if fixed(items[index]) or accounting(items[index]):
        raise Conflict("已锁定的安排和交通费用不能顺延。")
    moved = []
    for item in items[index:]:
        if accounting(item):
            continue
        if fixed(item):
            # 一旦遇到固定安排，后面的时间不再需要调整。
            a = v.parse_hm(item.get("start"))
            tail = v.parse_hm(moved[-1]["end"])
            if a is None or a - tail < (30 if item.get("long_haul") else 0):
                raise Conflict(
                    "会挤占固定安排「"
                    + str(item.get("name", ""))
                    + "」的时间。请缩短延误时长或改选其他起点。"
                )
            break
        a, b = v.parse_hm(item.get("start")), v.parse_hm(item.get("end"))
        if a is None or b is None or b <= a or b + minutes >= 1440:
            raise Conflict("时间缺失或会跨到次日，已保留原计划。")
        item.update(start=v.fmt_hm(a + minutes), end=v.fmt_hm(b + minutes))
        moved.append(item)
    problems, _ = check_day(day, new["constraints"])
    if problems:
        raise Conflict(problems[0] + "，已保留原计划。")
    return new


def merge_day(original, generated, number):
    """模型只提供候选日。按 day 而非下标合并，不让模型改写其他日期或跨城车次。"""
    if original.get("release_checked"):
        raise Conflict("正式行程的整日重排暂未保证必去、住宿、交通及预算；原方案保留。")
    if generated.get("status") != "ok" or generated.get("issues"):
        raise Conflict("新方案没有通过校验，已保留原行程。")
    new = deepcopy(original)
    c = new["constraints"]
    incoming = generated.get("itinerary") or {}
    if incoming.get("city") and incoming["city"].removesuffix("市") != c["city"].removesuffix("市"):
        raise Conflict("新方案的城市不一致，已保留原行程。")
    old = day_of(new["itinerary"], number)
    proposal = deepcopy(day_of(incoming, number))
    if any(it.get("locked") for it in old["items"]):
        raise Conflict("当天有锁定的安排。请先解锁，再重排整天。")
    if old.get("date") and proposal.get("date") and str(old["date"]) != str(proposal["date"]):
        raise Conflict("候选日期和原日期不符，已保留原行程。")
    kept = [it for it in old["items"] if it.get("long_haul")]
    changes = [it for it in proposal.get("items", []) if not it.get("long_haul")]
    if not any(it.get("type") == "attraction" for it in changes):
        raise Conflict("新方案没有安排可游览的地点。")
    for it in changes:
        amount = float(it.get("cost") or 0)
        if not isfinite(amount) or amount < 0:
            raise Conflict("新方案的费用有误。")
    others = {
        it.get("name")
        for d in new["itinerary"]["days"]
        if d is not old
        for it in d["items"]
        if it.get("type") == "attraction"
    }
    if any(it.get("name") in others for it in changes if it.get("type") == "attraction"):
        raise Conflict("新方案与其他天的景点重复，已保留原行程。")
    old["items"] = sorted(
        kept + changes,
        key=lambda it: (v.parse_hm(it.get("start")) if v.parse_hm(it.get("start")) is not None else 1500),
    )
    if proposal.get("weather_note"):
        old["weather_note"] = proposal["weather_note"]
    errors, _ = check_day(old, c)
    if errors:
        raise Conflict(errors[0] + "，已保留原行程。")
    from . import budget_intent
    budget = tools.apply_cap(tools.summarize_cost(new["itinerary"]), budget_intent.effective_cap(c))
    hard=budget_intent._positive(c.get("budget_hard_cap"))
    if hard is not None and budget["total"]>hard+1e-6:
        raise Conflict("替换后总费用超出确认的预算硬上限，已保留原行程。")
    if budget.get("over") and budget["total"] > tools.summarize_cost(original["itinerary"])["total"]:
        raise Conflict("替换后总费用超出预算，已保留原行程。")
    new["budget"] = budget
    return new
