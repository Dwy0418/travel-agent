"""「今天」模式：按当地日期与时间判断出发前 / 进行中 / 当天结束 / 整趟结束。

只读行程，不改行程；改时间仍走 revisions.delay，固定项与已完成项不动。
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from . import revisions, validator as v

WALK_BUFFER = 15  #: 没有分段路程时，建议提前 15 分钟动身

PHASE_LABELS = {    "before": "出发前",
    "day": "进行中",
    "day_end": "当天已结束",
    "after": "整趟已结束",
    "no_date": "缺少日期",
}


def _minutes(value: Any) -> int | None:
    return v.parse_hm(value)


def day_dates(itinerary: dict, constraints: dict) -> list[tuple[int, dt.date | None]]:
    """每天的日期：优先条目自带 date，其次按出发日顺延。"""
    out = []
    for day in itinerary.get("days") or []:
        number = int(day.get("day") or len(out) + 1)
        raw = day.get("date")
        when = None
        if raw:
            try:
                when = dt.date.fromisoformat(str(raw)[:10])
            except ValueError:
                when = None
        if when is None and constraints.get("start_date"):
            when = v.day_date(day, constraints, number - 1)
        out.append((number, when))
    return out


def pick_day(itinerary: dict, constraints: dict, today: dt.date) -> tuple[int, str]:
    """选中哪一天 + 处于哪个阶段；没有可用日期时如实说缺日期。"""
    pairs = day_dates(itinerary, constraints)
    if not pairs or all(when is None for _, when in pairs):
        return (pairs[0][0] if pairs else 1), "no_date"
    first = next(when for _, when in pairs if when is not None)
    last = next(when for _, when in reversed(pairs) if when is not None)
    if today < first:
        return pairs[0][0], "before"
    if today > last:
        return pairs[-1][0], "after"
    for number, when in pairs:
        if when == today:
            return number, "day"
    return pairs[0][0], "before"


def stops_of(day: dict) -> list[tuple[int, dict]]:
    """当天可执行的站点：去掉记账项与跨城班次，按开始时间排。"""
    rows = []
    for index, item in enumerate(day.get("items") or []):
        if revisions.accounting(item) or item.get("long_haul"):
            continue
        if _minutes(item.get("start")) is None:
            continue
        rows.append((index, item))
    return sorted(rows, key=lambda x: _minutes(x[1].get("start")) or 0)


def status(itinerary: dict, constraints: dict, *, today: dt.date, now: int | None = None,
           day_no: int | None = None) -> dict[str, Any]:
    """当前站 / 下一站 / 建议出发 / 是否已迟到；now 为当天分钟数，缺省按系统时间。"""
    if now is None:
        clock = dt.datetime.now()
        now = clock.hour * 60 + clock.minute
    if day_no is None:
        day_no, phase = pick_day(itinerary, constraints, today)
    else:
        selected = dict(day_dates(itinerary, constraints)).get(day_no)
        phase = ("no_date" if selected is None else
                 "before" if today < selected else
                 "after" if today > selected else "day")
    try:
        day = revisions.day_of(itinerary, day_no)
    except revisions.Conflict:
        return {"phase": "no_date", "label": PHASE_LABELS["no_date"], "day": day_no,
                "current": None, "next": None, "leave": None, "late_by": 0, "note": "这份行程找不到这一天。"}

    rows = stops_of(day)
    if not rows:
        return {"phase": phase, "label": PHASE_LABELS.get(phase, "进行中"), "day": day_no,
                "current": None, "next": None, "leave": None, "late_by": 0, "note": "这天没有可执行的安排。"}
    if phase in ("before", "after", "no_date"):
        note = ("这一天尚未开始，下面显示当天第一站。" if phase == "before" else
                "这一天已经结束。" if phase == "after" else
                "缺少这一天的出行日期，无法判断当前进度。")
        return {"phase": phase, "label": PHASE_LABELS[phase], "day": day_no,
                "now": now, "current": None, "next": rows[0][1] if phase == "before" else None,
                "leave": None, "finished": [], "late_by": 0, "note": note}

    finished = [it for _, it in rows if (_minutes(it.get("end")) or 0) <= now]
    current = None
    upcoming = []
    for _, item in rows:
        begin, end = _minutes(item.get("start")) or 0, _minutes(item.get("end")) or 0
        if begin <= now < end:
            current = item
        elif begin >= now:
            upcoming.append(item)
    if current is None and upcoming:
        nxt = upcoming[0]
        # 没有真实分段路程时只给「提前 15 分钟动身」的保守建议，不假装算出了通勤时间
        leave = (_minutes(nxt.get("start")) or 0) - WALK_BUFFER
        if leave <= now:
            leave = None
    elif current is not None:
        nxt = upcoming[0] if upcoming else None
        leave = None
    else:
        nxt = None
        leave = None
    if phase == "day" or phase == "before":
        real_phase = "day_end" if (phase == "day" and not current and not upcoming) else phase
    else:
        real_phase = phase
    late_by = 0
    if current is not None and (_minutes(current.get("start")) or 0) < now and now < (_minutes(current.get("end")) or 0):
        late_by = 0
    note = ""
    if real_phase == "day_end":
        note = "今天安排的站点都已过时间；如果被延误，用「我晚了」调整后面几天。"
    elif late_by:
        note = "按当前时间，这一站还在进行。"
    return {
        "phase": real_phase,
        "label": PHASE_LABELS.get(real_phase, "进行中"),
        "day": day_no,
        "now": now,
        "current": current,
        "next": nxt,
        "leave": leave,
        "finished": [it.get("name") for it in finished],
        "late_by": late_by,
        "note": note,
    }


def minutes_text(minutes: int) -> str:
    """把分钟数写回 HH:MM，供界面提示建议出发时刻。"""
    return v.fmt_hm(int(minutes) % (24 * 60))


def late_plan(result: dict, day_no: int, minutes: int, *, now_min: int | None = None) -> dict[str, Any]:
    """「我晚了 N 分钟」：从还没结束的那一站开始顺延，已锁定与跨城班次不动。"""
    day = revisions.day_of(result["itinerary"], day_no)
    rows = stops_of(day)
    if not rows:
        raise revisions.Conflict("这天没有可调整的站点。")
    if now_min is None:
        stamp = dt.datetime.now()
        now_min = stamp.hour * 60 + stamp.minute
    target = None
    for index, item in rows:
        if (_minutes(item.get("end")) or 0) > now_min:
            target = index
            break
    if target is None:
        target = rows[-1][0]
    if revisions.fixed(day["items"][target]):
        raise revisions.Conflict("「" + str(day["items"][target].get("name") or "这一站")
                                 + "」已锁定，今天后面的站都过了时间；请先解锁或改用「调整这一天」。")
    return {"index": target, "minutes": int(minutes)}


CARRY_CSS = """
:root{color-scheme:light}
body{margin:0;padding:18px 16px 40px;font:15px/1.65 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
color:#16302a;background:#f6fbf8}
h1{font-size:20px;margin:0 0 4px}
.sub{color:#5b7168;font-size:13px;margin-bottom:16px}
.day{margin:0 0 18px;padding:14px 14px 6px;border:1px solid #cfe3d9;border-radius:14px;background:#fff}
.day h2{font-size:16px;margin:0 0 10px;color:#087461}
.row{padding:9px 0;border-top:1px dashed #dbe8e1}
.row:first-of-type{border-top:0}
.t{font-variant-numeric:tabular-nums;color:#087461;font-weight:700;margin-right:8px}
.n{font-weight:600}
.meta{color:#5b7168;font-size:13px;margin-top:2px}
.warn{color:#a4560b}
.foot{margin-top:18px;color:#5b7168;font-size:12px}
"""


def carry_on_html(result: dict, *, today: dt.date | None = None) -> str:
    """离线随身版：单文件、全内联样式，断网也能看时间、地点、地址与待核实信息。"""
    from html import escape

    itinerary = result.get("itinerary") or {}
    c = result.get("constraints") or {}
    day_list = itinerary.get("days") or []
    parts = []
    for number, when in day_dates(itinerary, c):
        day = next((d for d in day_list if int(d.get("day") or 0) == number), None)
        if not day:
            continue
        rows = []
        for _, item in stops_of(day):
            flags = []
            if item.get("reserved"):
                flags.append("预约 " + str(item["reserved"]))
            if item.get("needs_booking"):
                flags.append("可能需要预约（未查余票）")
            if item.get("locked"):
                flags.append("时间已锁定")
            price = item.get("cost")
            meta = []
            if item.get("address"):
                meta.append(escape(str(item["address"])))
            if price is not None:
                meta.append(f"¥{price:g}")
            rows.append(
                "<div class='row'><div><span class='t'>"
                + escape(f"{item.get('start','')}–{item.get('end','')}")
                + "</span><span class='n'>" + escape(str(item.get("name") or "")) + "</span></div>"
                + (f"<div class='meta'>{' · '.join(meta)}</div>" if meta else "")
                + (f"<div class='meta warn'>{escape(' · '.join(flags))}</div>" if flags else "")
                + "</div>"
            )
        head = f"第 {number} 天" + (f" · {when.isoformat()}" if when else "")
        parts.append(f"<section class='day'><h2>{escape(head)}</h2>{''.join(rows)}</section>")

    title = f"{c.get('city','行程')} · {len(day_list)} 天随身版"
    when_text = today.isoformat() if today else "未指定"
    return (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{CARRY_CSS}</style></head><body>"
        f"<h1>{escape(title)}</h1>"
        f"<div class='sub'>{escape(str(c.get('start_date') or ''))} 出发 · {c.get('people','')} 人 · "
        f"{escape(str(c.get('origin') or '出发城市未知'))} → {escape(str(c.get('city') or ''))} · 生成于 {when_text}</div>"
        + "".join(parts)
        + "<div class='foot'>这是离线文件：不联网也能看时间与地点。导航、天气、余票都需要网络，"
          "未核实的内容已标出，别把它当购票凭证。地图坐标未包含，路线图仅作顺序示意。</div>"
        "</body></html>"
    )
