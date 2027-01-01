"""换站候选：每个候选独立复制当天、重算前后两段真实路程，通过才交给用户确认。

只在内存里算候选，不改原行程；采用与否由 UI 决定（调用 apply）。
"""

from __future__ import annotations

from copy import deepcopy
import math
from typing import Any, Callable

from . import revisions as rev, tools, validator as v

RAIN_WORDS = ("下雨", "雨天", "暴雨", "阴雨", "雷阵雨", "小雨", "中雨", "大雨")
SWAP_WORDS = ("换成", "换掉", "换一个", "换站", "替换", "改去", "改成去", "室内")
INDOOR_KEYWORDS_SEARCH = ("博物馆", "展览馆", "美术馆")
KIND_KEYWORD = {"attraction": "景点", "food": "特色餐厅", "hotel": "酒店"}
MAX_CANDIDATES = 3


def timed(day: dict[str, Any]) -> list[tuple[int, dict[str, Any]]]:
    """当天真正占时间的站点（不含费用汇总条目）。"""
    return [(i, it) for i, it in enumerate(day.get("items") or []) if not rev.accounting(it)]


def wants_swap(text: str) -> bool:
    """一句话里说了「换 / 室内 / 下雨」才走换站，其余交给时间调整。"""
    t = text or ""
    return any(word in t for word in SWAP_WORDS) or need_indoor(t)


def need_indoor(text: str) -> bool:
    """提到下雨或室内时，优先只给室内候选。"""
    t = text or ""
    return "室内" in t or any(word in t for word in RAIN_WORDS)


def target_index(day: dict[str, Any], text: str) -> int | None:
    """从一句话里认出要换哪一站：先按名称最长匹配，再退回「上午 / 下午」。"""
    stops = timed(day)
    if not stops:
        return None
    t = text or ""
    best = None
    for i, it in stops:
        name = str(it.get("name") or "").strip()
        if name and name in t and (best is None or len(name) > len(str(day["items"][best].get("name") or ""))):
            best = i
    if best is not None:
        return best
    attractions = [(i, it) for i, it in stops if it.get("type") == "attraction"]
    if "上午" in t:
        morning = [(i, it) for i, it in attractions if (v.parse_hm(it.get("start")) or 0) < 12 * 60]
        return morning[0][0] if morning else None
    if "下午" in t:
        for i, it in attractions:
            if (v.parse_hm(it.get("start")) or 0) >= 12 * 60:
                return i
        return None
    return None


def money(cost: Any, people: Any) -> dict[str, Any] | None:
    """POI 写的是单人价，条目 cost 记的是整单：3 人 × 60 元 = 180 元。"""
    if cost is None or cost == "":
        return None
    try:
        per = float(cost)
    except (TypeError, ValueError):
        return None
    try:
        count = max(1, int(float(people or 1)))
    except (TypeError, ValueError):
        count = 1
    if per <= 0:
        return {"total": 0.0, "per": 0.0, "people": count, "label": "免费"}
    return {
        "total": round(per * count, 1),
        "per": round(per, 1),
        "people": count,
        "label": f"{count} 人 × {per:g} 元" if count > 1 else f"{per:g} 元",
    }


def weather_for(constraints, day, days_count: int, fetch: Callable | None = None) -> dict[str, Any]:
    """按出行日期取天气；只有日预报时只说「当天有雨」，不断言某个小时。"""
    date_ = v.day_date(day, constraints, int(day.get("day") or 1) - 1)
    if date_ is None:
        return {"status": "no_date"}
    lng, lat = constraints.get("lng"), constraints.get("lat")
    if lng is None or lat is None:
        return {"status": "no_place", "date": str(date_)}
    fetch = fetch or tools.get_weather
    try:
        res = fetch(float(lng), float(lat), v.weather_query_days(constraints, days_count))
    except Exception:  # noqa: BLE001 - 天气拿不到就不筛
        return {"status": "unavailable", "date": str(date_)}
    if not res.get("success"):
        return {"status": "unavailable", "date": str(date_)}
    for row in res.get("days") or []:
        if str(row.get("date")) != str(date_):
            continue
        prob = row.get("rain_prob")
        try:
            prob = float(prob) if prob is not None else None
        except (TypeError, ValueError):
            prob = None
        known = row.get("known")
        if known is None:
            known = prob is not None or row.get("is_rainy") is not None
        if not known:  # 有这一天但没有可用数值：说未核实，不替天气下结论
            return {
                "status": "unknown",
                "date": str(date_),
                "rainy": None,
                "rain_prob": None,
                "note": f"{date_} 的天气数据缺失，未核实是否下雨",
            }
        rainy = bool(row.get("is_rainy")) or (prob is not None and prob >= 60)
        note = (
            f"{date_} 日预报有雨（降水概率 {prob:.0f}%），具体时段未核实"
            if rainy and prob is not None
            else (f"{date_} 日预报有雨，具体时段未核实" if rainy else f"{date_} 日预报无雨")
        )
        return {"status": "day", "date": str(date_), "rainy": rainy, "rain_prob": prob, "note": note}
    return {"status": "out_of_range", "date": str(date_), "note": f"没有 {date_} 的预报"}


def _route(lng1, lat1, lng2, lat2, mode):
    return tools.plan_route(lng1, lat1, lng2, lat2, mode)


def _leg(a, b, mode, route) -> tuple[int | None, str]:
    """两点间耗时（分钟）与口径：真实 / 估算 / 未知。未知绝不当作 0 分钟。"""
    if not a or not b:
        return None, "none"
    try:
        res = route(float(a["lng"]), float(a["lat"]), float(b["lng"]), float(b["lat"]), mode or "driving")
    except (KeyError, TypeError, ValueError):
        return None, "unknown"
    if not isinstance(res, dict):
        return None, "unknown"
    try:
        minutes = math.ceil(float(res.get("duration_sec") or 0) / 60)
    except (TypeError, ValueError):
        minutes = 0
    if res.get("success"):
        return max(1, minutes), "real"
    if res.get("estimated") and minutes > 0:
        return max(1, minutes), "estimated"
    return None, "unknown"


def _is_indoor_poi(poi: dict[str, Any]) -> bool | None:
    """室内判定：名称/类型命中算室内，明确户外算户外，其余返回 None（待核实）。"""
    name = str(poi.get("name") or "")
    kind = str(poi.get("type") or "")
    text = name + kind
    if v.is_indoor({"name": name, "note": kind}):
        return True
    if any(word in text for word in ("公园", "广场", "山", "湖", "江", "沙滩", "长城", "步道", "街", "古镇")):
        return False
    return None


def _window_hint(name: str, desc: str, windows: list[tuple[int, int]], start: int, end: int) -> str:
    """营业时段对不上时给一句可执行的改时建议：优先挪到不早于原开始的那一段。"""
    if not windows:
        return ""
    need = max(30, end - start)
    fits = [(left, right) for left, right in windows if right - left >= need]
    if not fits:
        return f"「{name}」{desc}，当天放不下 {need} 分钟，建议换个点"
    later = [w for w in fits if w[0] >= start]
    left = (later or fits)[0][0]
    if later:
        return f"「{name}」{desc}，建议挪到 {v.fmt_hm(left)}–{v.fmt_hm(left + need)}"
    return f"「{name}」{desc}，只有 {v.fmt_hm(left)}–{v.fmt_hm(left + need)} 放得下，建议提前"


def candidates(
    result: dict[str, Any],
    day_no: int,
    index: int,
    *,
    text: str = "",
    search: Callable | None = None,
    route: Callable | None = None,
    fetch_weather: Callable | None = None,
    limit: int = MAX_CANDIDATES,
) -> dict[str, Any]:
    """给指定站点找 1–3 个真能赶上的替换点；一个都不合适时如实说没有。"""
    if result.get("release_checked"):
        from . import verified_swap
        return verified_swap.candidates(result,day_no,index,text=text,search=search,route=route,fetch_weather=fetch_weather,limit=limit)
    search = search or tools.search_poi
    route = route or _route
    itinerary = result.get("itinerary") or {}
    c = result.get("constraints") or {}
    day = rev.day_of(itinerary, day_no)
    items = day.get("items") or []
    if not 0 <= index < len(items):
        raise rev.Conflict("找不到要修改的条目。")
    old = items[index]
    if old.get("type") not in KIND_KEYWORD:
        raise rev.Conflict("这个条目不支持替换。")
    if rev.fixed(old):
        raise rev.Conflict("「" + str(old.get("name") or "这一站") + "」已锁定或是跨城班次，请先解锁。")

    kind = str(old.get("type") or "attraction")
    indoor_wanted = need_indoor(text)
    weather = weather_for(c, day, len(itinerary.get("days") or []), fetch_weather)
    people = c.get("people") or 1
    city = str(c.get("city") or itinerary.get("city") or "").strip()
    today = v.day_date(day, c, int(day.get("day") or 1) - 1)
    prev = items[index - 1] if index - 1 >= 0 else None
    nxt = items[index + 1] if index + 1 < len(items) else None
    start, end = v.parse_hm(old.get("start")), v.parse_hm(old.get("end"))
    prev_end = v.parse_hm(prev.get("end")) if prev else None
    next_start = v.parse_hm(nxt.get("start")) if nxt else None
    used = {
        str(it.get("name") or "")
        for d in itinerary.get("days") or []
        for it in d.get("items") or []
    }

    found: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()

    def reject(name: str, why: str) -> None:
        if len(rejected) < 8:
            rejected.append({"name": name, "why": why})

    keywords = [KIND_KEYWORD.get(kind, "景点")]
    if indoor_wanted:
        keywords += list(INDOOR_KEYWORDS_SEARCH)
    for keyword in keywords:
        if not city:
            break
        res = search(city, keyword, 10)
        if not res.get("success"):
            reject(keyword, str(res.get("error") or "搜索失败"))
            continue
        for poi in res.get("pois") or []:
            if len(found) >= limit:
                break
            name = str(poi.get("name") or "").strip()
            if not name or name in used or name in seen:
                continue
            seen.add(name)
            if poi.get("lng") is None or poi.get("lat") is None:
                reject(name, "缺少坐标，无法核对路程")
                continue
            indoor = _is_indoor_poi(poi)
            if indoor_wanted and indoor is False:
                reject(name, "是户外点，下雨天不合适")
                continue
            desc = str(poi.get("open_time") or "")
            if today is not None and today.weekday() in v.closed_weekdays(desc):
                reject(name, f"{v.weekday_cn(today)}闭馆/休息")
                continue
            windows = v.opening_windows(desc)
            if windows and start is not None and end is not None and not any(
                left <= start and end <= right for left, right in windows
            ):
                reject(name, _window_hint(name, desc, windows, start, end) or "不在开放时段内")
                continue
            if start is None or end is None or end <= start:
                raise rev.Conflict("原安排缺少有效的起止时间，请先检查原行程。")

            legs: dict[str, Any] = {"prev": None, "next": None}
            verify: list[str] = []
            why: list[str] = []
            if indoor:
                why.append("室内")
            if prev is not None:
                minutes, how = _leg(prev, poi, str(old.get("transport") or "driving"), route)
                legs["prev"] = minutes
                legs["prev_how"] = how
                if minutes is None:
                    verify.append("到上一站的路程未核实")
                elif prev_end is not None:
                    room = start - prev_end
                    if minutes > room:
                        reject(name, f"从上一站要 {minutes} 分钟，这里只有 {room} 分钟，赶不上")
                        continue
            if nxt is not None:
                minutes, how = _leg(poi, nxt, str(nxt.get("transport") or "driving"), route)
                legs["next"] = minutes
                legs["next_how"] = how
                if minutes is None:
                    verify.append("到下一站的路程未核实")
                elif next_start is not None and end + minutes > next_start:
                    reject(name, f"到下一站要 {minutes} 分钟，赶不上 {v.fmt_hm(next_start)} 的安排")
                    continue
            if windows:
                why.append("营业 " + desc)
            else:
                verify.append("营业时间未核实")

            price = money(poi.get("cost"), people) if kind == "attraction" else None
            old_cost = None
            try:
                old_cost = float(old.get("cost")) if old.get("cost") not in (None, "") else None
            except (TypeError, ValueError):
                old_cost = None
            delta = round(price["total"] - old_cost, 1) if price and old_cost is not None else None
            if price is None:
                verify.append("票价未核实，沿用原估算")

            found.append(
                {
                    "name": name,
                    "lng": poi.get("lng"),
                    "lat": poi.get("lat"),
                    "address": str(poi.get("address") or ""),
                    "open_time": desc,
                    "photos": list(poi.get("photos") or [])[:2],
                    "indoor": indoor,
                    "why": why,
                    "verify": verify,
                    "legs": legs,
                    "cost": price,
                    "cost_delta": delta,
                    "slot": (old.get("start"), old.get("end")),
                }
            )

    # 已知室内、能核实营业时间的排前面，其余保持接口返回顺序
    found.sort(key=lambda x: (x["indoor"] is not True, bool(x["verify"])))
    notes: list[str] = []
    if weather.get("note"):
        notes.append(str(weather["note"]))
    if indoor_wanted and not any(item["indoor"] for item in found):
        notes.append("没找到能确认是室内的替代点，下面的候选请按实际情况核实")
    if not found:
        notes.append("没有找到位置明确、时间也合适的替代点，原计划保留不改")
    return {
        "number": int(day_no),
        "index": int(index),
        "target": str(old.get("name") or ""),
        "start": old.get("start"),
        "end": old.get("end"),
        "indoor_wanted": indoor_wanted,
        "rainy": bool(weather.get("rainy")),
        "weather": weather,
        "people": people,
        "candidates": found,
        "rejected": rejected,
        "notes": notes,
        "trip": result.get("_local_id"),
    }


def apply(result: dict[str, Any], preview: dict[str, Any], index: int, *, confirm_progress=False) -> dict[str, Any]:
    """采用候选：只改这一条和前后两段路，其他日期、其他站点、锁定项都不动。"""
    if result.get("release_checked"):
        from . import verified_swap
        return verified_swap.apply(result,preview,index,confirm_progress=confirm_progress)
    new = deepcopy(result)
    day = rev.day_of(new["itinerary"], preview["number"])
    items = day.get("items") or []
    pos = int(preview["index"])
    if preview.get("trip") != new.get("_local_id") or not 0 <= pos < len(items):
        raise rev.Conflict("这份行程已经变化，请重新预览。")
    if str(items[pos].get("name") or "") != str(preview.get("target") or ""):
        raise rev.Conflict("这一站已经改动，请重新预览。")
    if rev.fixed(items[pos]):
        raise rev.Conflict("这一站已锁定，请先解锁。")
    cand = preview["candidates"][int(index)]
    if preview.get("budget_locked") and cand.get("cost_delta") is None:
        raise rev.Conflict("候选价格未核实，无法保证预算不增加，已保留原行程。")
    if preview.get("budget_locked") and float(cand.get("cost_delta") or 0) > 0:
        raise rev.Conflict("候选会增加预算，已保留原行程。")
    item = items[pos]
    item.update(name=cand["name"], lng=cand["lng"], lat=cand["lat"])
    for key in ("photos", "address"):
        if cand.get(key):
            item[key] = cand[key]
        else:
            item.pop(key, None)
    item["open_time"] = cand.get("open_time") or ""
    if cand.get("indoor") is not None:
        item["indoor"] = cand["indoor"]
    elif "indoor" in item:
        item.pop("indoor")
    if cand.get("cost"):
        item["cost"] = cand["cost"]["total"]
        item["cost_basis"] = cand["cost"]["label"]
    note = ["沿用原时间段"]
    if cand.get("legs", {}).get("prev_how") in ("estimated", "unknown") or cand.get(
        "legs", {}
    ).get("next_how") in ("estimated", "unknown"):
        note.append("站间路程未核实")
    if cand.get("verify"):
        note.append("待核实：" + "、".join(cand["verify"]))
    item["note"] = " · ".join(note)
    if cand.get("legs", {}).get("prev"):
        item["route_minutes"] = int(cand["legs"]["prev"])
    if pos + 1 < len(items) and cand.get("legs", {}).get("next"):
        items[pos + 1]["route_minutes"] = int(cand["legs"]["next"])
    problems, _unknown = rev.check_day(day, new["constraints"])
    if problems:
        raise rev.Conflict(problems[0] + "，已保留原行程。")
    return new


def reason_text(preview: dict[str, Any]) -> str:
    """把候选理由压成一句给用户看的话。"""
    bits = [f"把「{preview['target']}」换成室内或更合适的点" if preview["indoor_wanted"] else f"换掉「{preview['target']}」"]
    if preview.get("rainy"):
        bits.append("当天预报有雨")
    return "，".join(bits)
