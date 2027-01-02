"""「今天」模式：按当地日期与时间判断出发前 / 进行中 / 当天结束 / 整趟结束。

只读手册参考时刻，不表示实时交通或乘机状态；正式改时间仍需按实际进度预览并确认。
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


def stops_of(day: dict, *, include_long_haul=False) -> list[tuple[int, dict]]:
    """按计划时间查看；只有可读状态可以包含固定跨城班次。"""
    rows = []
    for index, item in enumerate(day.get("items") or []):
        if revisions.accounting(item) or (item.get("long_haul") and not include_long_haul):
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

    rows = stops_of(day,include_long_haul=True)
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
    leave_basis=""
    if current is None and upcoming:
        nxt=upcoming[0]
        route=nxt.get("route") or {}
        start=_minutes(nxt.get("start")) or 0
        if nxt.get("gateway_route"):
            leave=start;leave_basis="gateway"
        elif nxt.get("gateway_action") or nxt.get("long_haul"):
            leave=None
        elif route.get("provider") and route.get("from") and isinstance(nxt.get("route_minutes"),(int,float)) and nxt["route_minutes"]>0 and not any(x in str(route["provider"]).lower() for x in ("estimated","fallback","straight_line")):
            recorded=_minutes(route.get("depart_at"))
            leave=recorded if recorded is not None and recorded<=start else start-int(nxt["route_minutes"]);leave_basis="measured"
        else:
            leave=start-WALK_BUFFER;leave_basis="reminder"
        if leave is not None and leave <= now:leave=None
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
        "leave_basis":leave_basis,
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



def carry_on_html(result: dict, *, today: dt.date | None = None, include_photos: bool = True, strict: bool = False) -> str:
    """Self-contained editorial travel booklet. Photos embed only at download time; no live calls when opened."""
    from html import escape
    from base64 import b64encode
    from pathlib import Path
    from . import journal,navigation
    from .pdf_export import fetch_journal_photos, fetch_place_photos, photo_locations
    if strict:
        from copy import deepcopy
        result=deepcopy(result)
    v=journal.overview(result)
    def licensed_photo(item):
        credit=str(item.get("photo_credit") or "")
        source=str(item.get("photo_source") or "")
        # A portable HTML is easily forwarded. Only explicitly reusable sources
        # may be copied into it. Map reviews and property galleries remain links
        # to the exact previously checked source, not claimed CC photographs.
        import re
        return bool(source.startswith("https://") and re.search(r"\b(?:CC0(?:\s+\d+(?:\.\d+)?)?|CC BY(?:-SA)?\s+\d+(?:\.\d+)?|Public Domain)(?=\s|$|[（(])",credit,re.I))
    if strict:
        journal.require_release(result)
        if result.get("release_checked") and any(x.get("photo_checked") is not True or not journal.image_url(x.get("journal_photo")) for _,_,x in photo_locations(v["days"])):
            raise journal.ReleaseError("原手册缺少可复用的已验照片，请重新生成正式手册")
        photo_days=deepcopy(v["days"])
        if result.get("release_checked"):
            for day in photo_days:
                for item in day.get("items") or []:
                    if item.get("type") in ("attraction","food","meal","restaurant","hotel","accommodation") and not licensed_photo(item):item["type"]="other"
        place_photos, missing=fetch_place_photos(photo_days,v["city"],record_selected=True) if include_photos else ({},["图片"])
        if missing: raise journal.ReleaseError("已获许可的地点照片未达到出稿标准")
        photos={}
    else:
        place_photos=None
        photos=fetch_journal_photos(v["days"]) if include_photos else {}
    def embedded(p):
        return "data:image/jpeg;base64,"+b64encode(p[1]).decode("ascii") if p else ""
    def feature(p):
        return (p[0],"") if p else None
    from . import pdf_export
    cover=pdf_export.editorial_feature(result) if strict and include_photos else None
    parts=[journal.cover_html(result,editorial=(cover[0],cover[2]) if cover else None,embedded=embedded(cover))]
    if result.get("release_checked"):
        from . import fit
        report=fit.build(result)
        if report["available"]:
            parts.append('<details id="fit"><summary>你的要求，如何落实</summary>'+fit.html(report)+'</details>')

    has_stay=v["count"]>1 or any(True for _ in journal.stays(v["days"]))
    day_links="".join(f'<a href="#travel-day-{int(day.get("day") or i+1)}">第 {int(day.get("day") or i+1)} 天</a>' for i,day in enumerate(v["days"]))
    from . import road_atlas,safety_card
    safety=safety_card.offline_index(result) if strict and result.get("release_checked") else ""
    atlas=road_atlas.html(result) if strict else ''
    parts.append('<nav class="mag-nav">'+day_links+('<a href="#route-atlas">沿途一览</a>' if atlas else '')+'<a href="#preparation">行前准备</a>'+('<a href="#stays">住宿</a>' if has_stay else '')+'<a href="#expenses">费用</a><a href="#guide">攻略</a>'+('<a href="#safety-index">应急索引</a>' if safety else '')+'</nav>')
    if atlas:parts.append(atlas)
    for i,d in enumerate(v["days"]):
        photo=photos.get(i)
        images={j:embedded(p) for (n,j),p in place_photos.items() if n==i} if place_photos is not None else None
        ids={id(item):j for j,item in enumerate(d.get("items") or [])}
        def map_handoff(item):
            if not strict:return ""
            n=navigation.links_for(result,i,ids[id(item)])
            point=n.get("point") or {};links=n.get("links") or []
            coordinate=(f'{point["lng"]:.6f}, {point["lat"]:.6f} ({point["coordinate_system"]})' if point else '')
            detail=' · '.join(filter(None,(coordinate,n.get("note"))))
            anchors=''.join(f'<a href="{escape(link["url"],quote=True)}" rel="noreferrer noopener" target="_blank">{escape(link["label"])}</a>' for link in links)
            maps='<div class="offline-map"><small>'+escape(detail)+'</small><div>'+anchors+'</div><small>地图链接需联网，地址与坐标已随文件保存。</small></div>' if links else ''
            source=str(item.get("photo_source") or item.get("journal_photo") or "")
            credit=str(item.get("photo_credit") or "")
            photo_note=''
            if item.get("photo_checked") and source.startswith("https://"):
                embedded_photo=ids[id(item)] in images if images is not None else False
                text=(credit or '已验照片来源') if embedded_photo else '地点照片原来源 · 未取得明确再分发许可，仅链接'
                photo_note=f'<small class="offline-credit">{escape(text)} <a href="{escape(source,quote=True)}" target="_blank" rel="noreferrer noopener">原图与许可／来源</a></small>'
            return photo_note+maps
        parts.append(journal.chapter_html(d,featured=feature(photo),embedded=embedded(photo),place_images=images,published=strict,extra=map_handoff))
    parts.append('<section id="preparation">'+journal.preparation_html(result)+'</section>')
    if has_stay:parts.append('<section id="stays">'+journal.lodging_html(result)+'</section>')
    parts.extend(('<section id="expenses">'+journal.expense_html(result)+'</section>',
                  '<section id="guide">'+journal.guide_html(result)+'</section>'))
    if safety:parts.append(safety)
    title=v["city"]+" · 私人旅行杂志"
    css=(Path(__file__).parent/"assets"/"journal.css").read_text(encoding="utf-8")
    css+="""body{margin:0;background:#f2eee5;color:#232b26;font-family:system-ui,"Microsoft YaHei",sans-serif}main{max-width:1050px;margin:auto;padding:22px 16px}.mag-nav{display:flex;gap:12px;flex-wrap:wrap;margin:14px 0 25px}.offline-credit{display:block;font-size:12px;color:#64675f;margin:5px 0}.offline-credit a{color:#a24431}.offline-map{margin-top:8px;border-left:2px solid #a24431;padding-left:8px}.offline-map small{display:block;font-size:12px;color:#64675f;line-height:1.5}.offline-map a{display:inline-block;margin:5px 12px 4px 0;color:#a24431;font-size:13px}.mag-nav a{color:#a24431;text-decoration:none;border-bottom:1px solid #a2443160;padding:4px 0;font-size:13px}.journal-chapter{scroll-margin-top:15px}.mag-foot{font-size:12px;color:#68695f;line-height:1.7;margin:15px 0 35px}@media print{body{background:white}main{max-width:none;padding:0}.mag-nav{display:none}.journal-chapter,.journal-panel{break-inside:auto}.journal-stop{break-inside:avoid}.journal-cover{break-after:auto}.journal-hero{-webkit-print-color-adjust:exact;print-color-adjust:exact}}"""
    css+=".safety-card{padding:14px 16px;border:1px solid #ded8cc;margin:15px 0;background:#fff}.safety-card details{margin:5px 0}.safety-card small,.safety-anchor small{color:#64675f}.safety-sources{font-size:12px}.safety-anchor{padding:8px 0;border-bottom:1px solid #ded8cc}.safety-anchor span,.safety-anchor b,.safety-anchor small{display:block;overflow-wrap:anywhere}.safety-card a{color:#a24431}"
    return ("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(title)}</title><style>{css}</style></head><body><main>"
            +"".join(parts)+f"<p class='mag-foot'>随风 · 私人旅行杂志 / 离线保存版 · {escape(today.isoformat() if today else '')}。不联网也能看时间、地点、住宿、费用及攻略。便携版只内嵌有明确再使用许可的地点照片；商家/地图实拍保留已验来源链接，不冒称获得分发许可。营业、天气、票价与路况须在出发前核实。离线文件不可直接修改线上行程，请在助手里调整后重新导出。</p></main></body></html>")
