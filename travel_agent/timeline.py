"""到离时间、预约时段与全天串接：只做能算清的事，算不清就说算不清。

三个概念分开：
- 最晚离开（latest leave）= 返程时间 − 提前到站 − 上站到车站的接驳
- 预约时段（reserved）：用户已确认的入场窗口，不能被排程挪动或跨过
- 估算路线（estimated）：plan_route 降级给出的粗估，只能提示，不能当已核实
"""

from __future__ import annotations

from typing import Any

from . import validator as v

#: 默认提前到站分钟数（取不到用户设置时用）
DEFAULT_BUFFER = 60


def _hm(value: Any) -> int | None:
    return v.parse_hm(value)


def deadline(constraints: dict[str, Any] | None) -> dict[str, Any]:
    """把「返程 17:00 / 提前 60 分钟到站 / 接驳 40 分钟」算成最晚离开时刻。"""
    c = constraints or {}
    back = _hm(c.get("return_time"))
    if back is None:
        return {"known": False, "status": "no_return", "note": "没有填写返程时间，暂时算不出最晚离开时刻"}
    try:
        buffer = int(c.get("station_buffer") if c.get("station_buffer") is not None else DEFAULT_BUFFER)
    except (TypeError, ValueError):
        buffer = DEFAULT_BUFFER
    transfer = c.get("transfer_minutes")
    try:
        transfer = int(transfer) if transfer is not None else None
    except (TypeError, ValueError):
        transfer = None
    if transfer is None:
        return {
            "known": False,
            "status": "no_transfer",
            "return": back,
            "buffer": buffer,
            "note": "没有填写上一站到车站的接驳时间，算不出最晚离开时刻",
        }
    latest = back - buffer - transfer
    return {
        "known": True,
        "status": "ok",
        "return": back,
        "buffer": buffer,
        "transfer": transfer,
        "latest": latest,
        "label": v.fmt_hm(latest),
        "note": f"{v.fmt_hm(back)} 返程、提前 {buffer} 分钟到站、接驳 {transfer} 分钟，"
        f"最晚 {v.fmt_hm(latest)} 离开上一站",
    }


def _timed(day: dict[str, Any]) -> list[tuple[int, dict[str, Any]]]:
    """当天所有带有效起止时间的安排（排除只记账的汇总条目）。"""
    from . import revisions as rev

    out: list[tuple[int, dict[str, Any]]] = []
    for i, item in enumerate(day.get("items") or []):
        if rev.accounting(item):
            continue
        start, end = _hm(item.get("start")), _hm(item.get("end"))
        if start is None or end is None or end <= start:
            continue
        out.append((i, item))
    return out


def last_stop(day: dict[str, Any]) -> tuple[int, str, int] | None:
    """当天最后结束的一站：(下标, 名称, 结束分钟)。交通条目不算「活动」。"""
    rows = [(i, it) for i, it in _timed(day) if str(it.get("type") or "") != "transport"]
    if not rows:
        return None
    i, item = max(rows, key=lambda row: _hm(row[1].get("end")) or 0)
    return i, str(item.get("name") or "最后一站"), int(_hm(item.get("end")))


def check_day(day: dict[str, Any], constraints: dict[str, Any] | None) -> dict[str, Any]:
    """按返程时刻核对某天：够不够、差多少分钟。只给结论，不改行程。"""
    info = deadline(constraints)
    stop = last_stop(day)
    if not info["known"]:
        return {"status": info["status"], "note": info["note"], "shortage": None}
    if stop is None:
        return {"status": "empty", "note": "当天没有可核对的安排", "shortage": None}
    _i, name, end = stop
    shortage = end - int(info["latest"])
    if shortage <= 0:
        return {
            "status": "ok",
            "latest": info["label"],
            "last": name,
            "last_end": v.fmt_hm(end),
            "shortage": 0,
            "note": f"最晚 {info['label']} 离开，「{name}」{v.fmt_hm(end)} 结束，来得及",
        }
    return {
        "status": "late",
        "latest": info["label"],
        "last": name,
        "last_end": v.fmt_hm(end),
        "shortage": shortage,
        "note": f"最晚 {info['label']} 离开，但「{name}」{v.fmt_hm(end)} 才结束，"
        f"差 {shortage} 分钟；返程班次不动，需要少逛一站或缩短停留",
    }


def reserved_window(item: dict[str, Any]) -> tuple[int, int] | None:
    """用户已确认的入场时段，支持 "10:00-10:30" 或 {"start": "10:00", "end": "10:30"}。"""
    raw = item.get("reserved")
    if isinstance(raw, dict):
        start, end = _hm(raw.get("start")), _hm(raw.get("end"))
        return (start, end) if start is not None and end is not None and end > start else None
    if isinstance(raw, str) and raw.strip():
        windows = v.opening_windows(raw)
        return windows[0] if windows else (_hm(raw), None) if _hm(raw) is not None else None
    return None


def booking_flags(item: dict[str, Any]) -> str:
    """把「可能要预约 / 已预约 / 营业中 / 有余票」分清，没查过就不说有余票。"""
    if reserved_window(item):
        return "已确认入场时段"
    if item.get("needs_booking") or item.get("booking_required"):
        return "可能需要提前预约（未核实余票）"
    return ""


def reservation_issues(itinerary: dict[str, Any]) -> list[str]:
    """预约时段与当前安排冲突；没有任何预约信息的景点不拦，只由提示补充。"""
    issues: list[str] = []
    for index, day in enumerate(itinerary.get("days") or []):
        label = f"第{day.get('day') or index + 1}天"
        for item in day.get("items") or []:
            window = reserved_window(item)
            if not window:
                continue
            start, end = window
            name = item.get("name") or "未命名项"
            if end is None:
                issues.append(
                    f"{label}「{name}」写了预约入场时间 {v.fmt_hm(start)}，但没写结束时间，请补成「10:00-10:30」这种格式"
                )
                continue
            actual_start, actual_end = _hm(item.get("start")), _hm(item.get("end"))
            if actual_start is None or actual_end is None:
                issues.append(f"{label}「{name}」缺少起止时间，无法核对已确认的入场时段")
                continue
            if actual_start < start - 15 or actual_end > end + 15:
                issues.append(
                    f"{label}「{name}」已确认入场时段 {v.fmt_hm(start)}-{v.fmt_hm(end)}，"
                    f"当前安排 {item.get('start')}-{item.get('end')} 与之不符，请按预约时段重排，或先解除预约"
                )
    return issues


def hours_unknown(day: dict[str, Any]) -> list[str]:
    """没有开放时间的景点：只能提醒核实，不能默认它随时开门。"""
    names = []
    for item in day.get("items") or []:
        if str(item.get("type") or "") != "attraction":
            continue
        if not v.opening_windows(str(item.get("open_time") or "")):
            names.append(str(item.get("name") or "未命名景点"))
    return names


def order_saving(
    current: list[str],
    alternative: list[str],
    legs: dict[tuple[str, str], tuple[int | None, bool]],
) -> dict[str, Any]:
    """比较两种顺序的路程总时长；只有每一段都查实（verified）才允许宣称节约。"""

    def total(order: list[str]) -> tuple[int | None, str | None]:
        minutes = 0
        for a, b in zip(order, order[1:]):
            row = legs.get((a, b))
            if not row or row[0] is None:
                return None, f"缺少「{a}→{b}」的路程"
            if not row[1]:
                return None, f"「{a}→{b}」只是估算路程"
            minutes += int(row[0])
        return minutes, None

    now, why_now = total(current)
    alt, why_alt = total(alternative)
    reason = why_now or why_alt
    if now is None or alt is None:
        return {"saving": None, "claim": False, "note": f"{reason or '有路段未核实'}，不能宣称节约了多少分钟"}
    saving = now - alt
    if saving <= 0:
        return {"saving": 0, "claim": False, "now": now, "alt": alt, "note": "新顺序并不更快，维持原安排"}
    return {"saving": saving, "claim": True, "now": now, "alt": alt, "note": f"按已核实路程，可省 {saving} 分钟"}
