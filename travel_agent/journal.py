"""Shared editorial presentation for the travel journal. No invention of places, prices or weather."""
from __future__ import annotations
import math
from urllib.parse import urlsplit
from . import tools, zh_labels

BRAND = "随风 · 私人旅行杂志"
PAPER = "#FAF7F0"
INK = "#232B26"
MUTED = "#68695F"
ACCENT = "#A24431"
OLIVE = "#4D6653"
LINE = "#DDD6C8"

def text(value, default=""):
    return str(value).strip() if value not in (None, "") else default

def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None

def money(value):
    n = number(value)
    return ("¥"+f"{n:,.2f}".rstrip("0").rstrip(".")) if n is not None else "待核实"

def price(item):
    """Distinguish unknown, reference, pending positive amount and explicit free."""
    n = number(item.get("cost"))
    basis = text(item.get("cost_basis")).lower()
    pending = bool(item.get("price_pending") or item.get("draft_price") or basis in ("unknown","未核实","待核实"))
    if pending or n is None:
        return (money(n) + " · 待核实") if n is not None and n > 0 else "待核实"
    if n > 0 and item.get("user_confirmed_hotel") is True and basis=="user_confirmed":
        return money(n)+" · 本人确认房费"
    if n > 0 and item.get("reference_budget_cap"):
        return money(n)+" · 预算上限"
    if n > 0:
        return money(n) + (" · 估算" if basis in ("estimated","估价","估算") else "")
    if basis in ("free","免费") or "免费" in text(item.get("note")):
        return "免费"
    # Non-spending/explicit zero is not a claim that an unverified ticket is free.
    return "¥0"

def span(item):
    a,b=text(item.get("start")),text(item.get("end"))
    return f"{a}–{b}" if a and b else a or b or "未定时"

def accounting(item):
    return not item.get("start") and not item.get("end") and text(item.get("type")) in ("transport","other")

def day_title(day):
    if any(i.get("gateway_action")=="pickup" for i in day.get("items") or []):return "抵达 · 取车与休息"
    if any(i.get("gateway_action")=="return" for i in day.get("items") or []):return "归途 · 还车与返程"
    items=day.get("items") or []
    names=list(dict.fromkeys(text(it.get("name")) for it in items if it.get("type")=="attraction" and text(it.get("name"))))
    if names:
        return " · ".join(names[:2])
    region=text(day.get("_publication_region"))
    if region:
        return ("抵达 · "+region) if int(day.get("day") or 1)==1 else ("返程 · "+region) if not any(it.get("type")=="hotel" for it in items) else ("慢行 · "+region)
    names=list(dict.fromkeys(text(it.get("name")) for it in items if it.get("type") in ("food","meal","hotel") and text(it.get("name"))))
    return " · ".join(names[:2]) if names else "留白与出发"

def weather(day):
    return text(day.get("weather_note"),"天气待核实")

def image_url(value):
    value=text(value)
    if value.startswith("data:image/jpeg;base64,") and len(value)<2_000_000:
        return value
    try:
        u=urlsplit(text(value))
        return text(value) if u.scheme in ("https","http") and u.hostname and not u.username and not u.password else ""
    except ValueError:
        return ""

def day_photos(day, limit=2):
    photos=[]
    seen=set()
    for it in day.get("items") or []:
        if it.get("type")!="attraction": continue
        for url in it.get("photos") or []:
            url=image_url(url)
            if url and url not in seen:
                photos.append((text(it.get("name"),"景点"),url))
                seen.add(url)
                break
        if len(photos)>=limit: break
    return photos

def cover_photo(days):
    return next((photo for day in days for photo in day_photos(day,1)),None)

def stays(days):
    for d in days:
        for item in d.get("items") or []:
            if item.get("type") in ("hotel","accommodation"):
                yield d,item

def price_pending(item):
    return "待核实" in price(item)

def overview(result):
    from . import preparation,budget_intent
    c=result.get("constraints") or {}; it=result.get("itinerary") or {}
    days=it.get("days") or []; budget=tools.summarize_cost(it) if days else dict(result.get("budget") or {})
    prior=result.get("budget") or {}
    if prior.get("route_note"): budget["route_note"]=prior["route_note"]
    tools.apply_cap(budget,budget_intent.effective_cap(c))
    missing=int(budget.get("missing_count") or len(budget.get("unknown_items") or [])+len(budget.get("verify_items") or []))
    total=number(budget.get("total")) or 0
    cap=budget_intent.effective_cap(c)
    issues=list(dict.fromkeys(text(i) for i in result.get("issues") or [] if text(i)))
    missing_stays=sum(1 for i,d in enumerate(days) if i<len(days)-1 and not any(x.get("type") in ("hotel","accommodation") for x in d.get("items") or []))
    status=("离线样册 · 示例数据" if result.get("example") else "规划草稿 · 待核实" if result.get("draft")
            else "参考日期 · 尚未确认" if c.get("reference_date") is True
            else "参考范围 · 尚未确认" if c.get("scope_reference") or c.get("transport_reference")
            else "参考预算 · 尚未确认" if c.get("budget_reference") is True
            else "出发前需核对" if issues or missing or missing_stays or result.get("status") in ("max_iterations","needs_adjustment","failed") else "行程已整理")
    return {"city":text(it.get("city") or c.get("city"),"目的地"),"days":days,"count":len(days),
        "people":c.get("people") or 1,"start":text(c.get("start_date") or (days[0].get("date") if days else None),"日期待定"),"origin":text(c.get("origin")),
        "pace":text(c.get("pace") or c.get("preferences"),"随心而行"),"budget":budget,"total":total,"cap":cap,
        "pending":missing,"missing_stays":missing_stays,"status":status,"issues":issues,"summary":preparation.filter_execution_tip(result,it.get("summary")),
        "tips":preparation.guide_tips(result)}

def budget_caption(v):
    missing_stays=v.get("missing_stays") or 0
    tail=f"；另有 {missing_stays} 晚住宿未列入" if missing_stays else ""
    if v["cap"] and v["total"]>v["cap"]:
        return f"已计价费用超预算 {money(v['total']-v['cap'])}"+(f"；另有 {v['pending']} 项待核实" if v["pending"] else "；实际金额仍可能变化")+tail
    if v["pending"] or missing_stays:
        return f"{v['pending']} 项价格待核实"+tail+"；"+(f"剩余 {money(max(0,v['cap']-v['total']))} 需覆盖未核实费用" if v["cap"] else "小计不是最终总价")
    return "参考金额，实际消费以预订及现场价格为准"


def item_mode(item):
    """No vehicle label for a stationary break; actual route mode takes precedence."""
    route=item.get("route") or {}
    if item.get("long_haul"):
        mode=item.get("long_haul_mode")
        if mode:return zh_labels.transport(mode)
        name=str(item.get("name") or "")
        for label in ("飞机","高铁","火车","长途客车","自驾"):
            if "（"+label in name:return label
    if item.get("type")=="rest" and not item.get("route_minutes"):
        return ""
    mode=zh_labels.transport(route.get("mode") or item.get("transport"))
    return "" if mode=="无需移动" else mode


def item_notes(item, *, include_price=True, include_hotel_quality=False):
    note=[]
    if item.get("route_minutes"):
        route=item.get("route") or {}
        head=(f"从前夜住宿{route.get('from')} · " if route.get("overnight_access") else f"从{route.get('from')} · ") if route.get("from") else ""
        note.append(head+f"接驳约 {item['route_minutes']} 分钟"+(f" · 建议 {route['depart_at']} 出发" if route.get("depart_at") else ""))
        if route.get("driving_distance_m") is not None and route.get("driving_distance_m")>0:
            note.append(f"自驾约 {float(route['driving_distance_m'])/1000:.0f} 公里")
        elif route.get("self_drive") and route.get("distance_m"):
            note.append(f"自驾约 {float(route['distance_m'])/1000:.0f} 公里")
        if route.get("summary"):note.append(text(route["summary"]))
        if route.get("overnight_access"):note.append("酒店为参考出发点；实际退房、寄存和出发地点按本人安排")
        if route.get("mode")=="transit" and (meters:=number(route.get("walking_distance_m"))) is not None and meters>=0:
            note.append(f"公交接驳步行约 {meters:.0f} 米")
    if item.get("address"): note.append(text(item["address"]))
    if item.get("official_address") and image_url(item.get("official_location_url")) and (not item.get("address") or text(item.get("address")) not in text(item["official_address"])):
        note.append("机构公开地址 "+text(item["official_address"])+("（与地图门牌不同）" if item.get("address") else "（地图门牌未列）"))
    if item.get("open_time"): note.append("开放 "+text(item["open_time"]))
    if item.get("reserved"): note.append("预约 "+text(item["reserved"]))
    if item.get("booking_required"):note.append("需按官方渠道预约（未查余票）")
    elif item.get("needs_booking"): note.append("可能需要预约（未查余票）")
    if include_hotel_quality and item.get("type") in ("hotel","accommodation"):
        from . import hotel_quality
        q=hotel_quality.public(item)
        if q["state"]!="unavailable":note.append(q["note"])
    if item.get("locked"): note.append("时间已锁定")
    if item.get("note"):
        description=text(item["note"])
        if not include_price and item.get("price_note"):description=description.removesuffix(text(item["price_note"])).rstrip(" ·")
        if description:note.append(description)
    if include_price and item.get("price_note") and text(item["price_note"]) not in text(item.get("note")): note.append(text(item["price_note"]))
    return " · ".join(note)

# HTML components shared by live result and standalone booklet.
from html import escape

def hero_html(photo, *, src=None, empty="暂无地点实拍"):
    actual=photo is not None and bool(src or image_url(photo[1]))
    if not actual:
        return '<div class="journal-hero no-photo"><span class="journal-photo-cap">'+escape(empty)+'</span></div>'
    name,url=photo
    uri=src if src and src.startswith("data:image/jpeg;base64,") else image_url(url)
    return ('<div class="journal-hero"><img loading="lazy" referrerpolicy="no-referrer" alt="'+escape(name,quote=True)+
            '" src="'+escape(uri,quote=True)+'"><span class="journal-photo-cap">地点配图 · '+escape(name)+'</span></div>')

def route_title(result):
    """Distinct route edition from the actual ordered sights, not a marketing preset."""
    from . import destinations
    c=result.get("constraints") or {}
    if not c.get("local_self_drive"):return ""
    targets=[t for t in c.get("visit_targets") or [] if t.get("kind")=="sight"]
    labels=[]
    for day in (result.get("itinerary") or {}).get("days") or []:
        for it in day.get("items") or []:
            if it.get("type")!="attraction":continue
            matches=[t for t in targets if destinations.matches(t,it)]
            match=max(matches,key=lambda t:len(str(t.get("name") or ""))) if matches else None
            name=text((match or {}).get("name") or it.get("name"))
            for suffix in ("国家级风景名胜区","风景名胜区","风景区","景区"):
                if name.endswith(suffix) and len(name)>len(suffix):name=name[:-len(suffix)];break
            if name and name not in labels:labels.append(name)
    shown=[]
    for label in labels:
        if shown and len(" · ".join(shown+[label]))>42:break
        shown.append(label)
    return " · ".join(shown)+(" 等" if len(shown)<len(labels) else "") if shown else ""


def edition_id(result):
    """Stable per actual route/time edition; different options no longer share a family ID."""
    import hashlib,json
    c=result.get("constraints") or {}
    route=[(d.get("date"),[(it.get("type"),it.get("name"),it.get("start"),it.get("end"),it.get("gateway_action")) for it in d.get("items") or [] if not accounting(it)])
           for d in (result.get("itinerary") or {}).get("days") or []]
    raw=json.dumps((c.get("city"),c.get("origin"),c.get("start_date"),c.get("people"),c.get("pace"),route),ensure_ascii=False,separators=(",",":"),default=str)
    return "SF-"+hashlib.sha256(raw.encode("utf8")).hexdigest()[:8].upper()


def reference_date_label(result):
    return "参考出发日期" if (result.get("constraints") or {}).get("reference_date") is True or ((result.get("itinerary") or {}).get("long_haul") or {}).get("future_reference") else "计划出发日期"


def cover_title(result):
    c=result.get("constraints") or {}
    return "北疆" if c.get("local_self_drive") and "北疆" in str(c.get("request") or "") else overview(result)["city"].removesuffix("市")


def editorial_mark_uri(*,vector=False):
    """Original source mark; pre-rendered by Inkscape, no runtime dependency."""
    from pathlib import Path
    from base64 import b64encode
    name="editorial-seal.svg" if vector else "editorial-seal.png"
    mime="image/svg+xml" if vector else "image/png"
    path=Path(__file__).with_name("assets")/name
    return "data:"+mime+";base64,"+b64encode(path.read_bytes()).decode("ascii") if path.is_file() else ""


def cover_html(result, *, featured=None, embedded=None, editorial=None):
    v=overview(result)
    cover_weather=weather(v["days"][0]) if v["days"] else ""
    if result.get("release_checked") and cover_weather=="天气待核实": cover_weather="临行看预报"
    photo=featured if embedded is not None else None
    cover_art=""
    if editorial and embedded and embedded.startswith("data:image/jpeg;base64,"):
        caption,source=editorial
        cover_art=('<figure class="journal-editorial"><img loading="lazy" referrerpolicy="no-referrer" alt="'+escape(caption,quote=True)+'" src="'+escape(embedded,quote=True)+'"><figcaption>'+escape(caption)+' · <a href="'+escape(source,quote=True)+'" rel="noreferrer noopener" target="_blank">原图与许可</a></figcaption></figure>')
    elif photo:cover_art=hero_html(photo,src=embedded)

    meta=" · ".join('<span class="journal-meta-part">'+escape(part)+'</span>' for part in [reference_date_label(result)+" "+v["start"],f'{v["count"]} 天 / {v["people"]} 人',v["pace"]])
    route=escape(v["origin"]+" → "+v["city"]) if v["origin"] else escape(v["city"])
    title=cover_title(result)
    signature=route_title(result)
    if signature:route+= "<br>"+escape(signature+" · "+edition_id(result))
    elif result.get("release_checked"):route+="<br>"+escape(edition_id(result))
    return f"""<div class="journal"><article class="journal-cover"><div class="journal-cover-copy">
      <div class="journal-kicker journal-masthead"><img class="journal-edition-mark" src="{editorial_mark_uri(vector=True)}" alt="随风版记"> SUIFENG / PRIVATE TRAVEL JOURNAL</div><div class="journal-title">{escape(title)}</div>
      <div class="journal-sub">你的私人旅行杂志 · {meta}</div><div class="journal-summary">{route}</div>
      <span class="journal-status">{escape(v["status"])}</span>
      <div class="journal-metrics"><div><span class="journal-label">目的地</span><span class="journal-value">{escape(title)}</span></div>
      <div><span class="journal-label">天气</span><span class="journal-value">{escape(cover_weather)}</span></div>
      <div><span class="journal-label">已计价小计</span><span class="journal-value">{money(v["total"])}</span></div></div>
      <div class="journal-summary">{escape(budget_caption(v))}</div>
      </div>{cover_art}</article></div>"""

def chapter_html(day, *, featured=None, embedded=None, extra=None, place_images=None, published=False):
    n=int(day.get("day") or 1)
    photos=day_photos(day,1)
    photo=featured if embedded is not None else (photos[0] if photos else None)
    rows=[]
    for row,item in enumerate(day.get("items") or []):
        if accounting(item): continue
        label=zh_labels.item_kind(item); value=price(item)
        detail=item_notes(item)
        mode=item_mode(item)
        extras=extra(item) if extra else ""
        if place_images is not None:
            uri=place_images.get(row)
        elif embedded is not None:
            uri=""
        else:
            uri=image_url(item.get("journal_photo")) if item.get("photo_checked") else next((image_url(u) for u in item.get("photos") or [] if image_url(u)),"") if item.get("type") in ("attraction","food","meal","restaurant","hotel","accommodation") else ""
        photo_row=('<img class="journal-place-photo" alt="'+escape(text(item.get("name")),quote=True)+'" src="'+escape(uri,quote=True)+'" referrerpolicy="no-referrer" loading="lazy">') if uri else ""
        rows.append('<div class="journal-stop"><div class="journal-time">'+escape(span(item))+'</div>'
                    '<div class="journal-stop-main"><div class="journal-kicker">'+escape(label)+'</div>'
                    '<div class="journal-name">'+escape(text(item.get("name"),"未命名地点"))+'</div>'
                    '<div class="journal-detail">'+escape(" · ".join(filter(None,(mode,detail))))+'</div>'
                    '<div class="journal-price '+("pending" if price_pending(item) else "")+'">'+escape(value)+'</div>'+photo_row+extras+'</div></div>')
    photo_html=hero_html(photo,src=embedded,empty="本日暂无可用地点实拍") if embedded is not None and place_images is None else ""
    dc=tools.summarize_cost({"days":[day]})
    day_weather=weather(day)
    if (published or any(it.get("photo_checked") for it in day.get("items") or [])) and day_weather=="天气待核实": day_weather="临行看预报"
    day_head=f'<div class="journal-day-head"><div class="journal-day-number">{n:02d}</div><div><div class="journal-kicker">DAY {n:02d} / THE ROUTE</div><div class="journal-day-title">{escape(day_title(day))}</div><div class="journal-day-meta">{escape(text(day.get("date"),"日期待定"))} · {escape(day_weather)}</div></div></div>'
    return f'<div class="journal"><section class="journal-chapter" id="travel-day-{n}">{day_head}{photo_html}<div class="journal-timeline">{"".join(rows) or "<p>本日暂无可执行安排</p>"}<div class="journal-detail">当日小计 {money(dc.get("total",0))} · 详见费用手账</div></div></section></div>'

def lodging_html(result):
    v=overview(result)
    rows=[]
    for d in v["days"]:
        hotels=[i for i in d.get("items") or [] if i.get("type") in ("hotel","accommodation")]
        if hotels:
            for item in hotels:
                rows.append((text(d.get("date")),text(item.get("name"),"住宿安排"),item_notes(item,include_hotel_quality=True),price(item)))
        elif int(d.get("day") or 0)<v["count"]:
            rows.append((text(d.get("date")),"住宿待确认","该晚尚无住宿安排，房费和入住条件待核对。","待核实"))
    from . import hotel_quality
    summary=hotel_quality.summary(result);links={}
    for _,it in hotel_quality.rows(result):
        q=hotel_quality.public(it)
        if q["url"]:links.setdefault(q["url"],text(it.get("name")))
    source_links=" · ".join(f'<a href="{escape(url,quote=True)}" target="_blank" rel="noopener noreferrer">{escape(name)} 来源 ↗</a>' for url,name in links.items())
    sub="本人确认本次住宿与房费 · 随风未核订单或库存" if (result.get("constraints") or {}).get("confirmed_hotel") else "每晚单独查看 · 不代表已完成预订"
    if summary["total"]:
        sub+=f" · 门店公开资料可复核 {summary['verified']}/{summary['total']} 晚"
        if summary["recorded"]:sub+=f" · {summary['recorded']} 晚保存原稿来源记录"
    footer=(f'<p class="journal-detail">{escape(summary["notice"])}</p>'+(f'<p class="journal-detail">{source_links}</p>' if source_links else '')) if summary["total"] else ""
    return panel_html("02 / STAYS","住宿",sub,rows,footer=footer)

def expense_html(result):
    v=overview(result); rows=[]
    for code,amount in v["budget"].get("breakdown",{}).items():
        rows.append(("费用分类",zh_labels.budget_item(code),"",money(amount)))
    for _,day,it in tools.iter_cost_items({"days":v["days"]}):
        if not result.get("release_checked") or accounting(it): rows.append((f'第 {day.get("day")} 天',text(it.get("name"),"费用待核实"),text(it.get("price_note") or it.get("price_source")),price(it)))
    return panel_html("03 / EXPENSES","费用手账",f'已计价小计 {money(v["total"])} / 预算 {money(v["cap"])} · {budget_caption(v)}',rows)

def preparation_header_html(prep):
    from . import preparation
    done,total=prep["done"],prep["total"]
    ratio=round(100*done/total) if total else 0
    pending=next((task for task in prep["tasks"] if not task["done"]),None)
    if prep.get("private_hidden"):
        next_step="按建议办理日逐项安排，私人确认状态未随文件展示。"
    elif prep["blockers"]:
        next_step="先完成下面的规划问题，再按清单办理。"
    elif pending:
        next_step="下一件事 · "+pending["title"]+"（建议 "+pending["due_label"]+"）"
    else:
        next_step="已自行确认全部事项；实际行程仍以订单和公告为准。" if total else "尚无具体办理事项。"
    return (f'<div class="journal"><section class="journal-panel journal-preparation">'
            '<div class="journal-kicker">BEFORE YOU GO / READY TO TRAVEL</div>'
            '<h2>出发之前，一件一件准备好</h2>'
            +(f'<div class="journal-prep-progress"><strong>{total}</strong><span>项办理事项 · 未附私人状态</span></div>' if prep.get("private_hidden") else f'<div class="journal-prep-progress"><strong>{done}<span> / {total}</span></strong><span>项已自行确认</span></div><div class="journal-bar"><i style="width:{ratio}%"></i></div>')
            +
            f'<div class="journal-prep-next">{escape(next_step)}</div>'
            f'<p class="journal-detail">{escape(preparation.NOTICE)}</p></section></div>')


def preparation_task_html(task):
    links=" · ".join(f'<a href="{escape(link["url"],quote=True)}" target="_blank" rel="noopener noreferrer">'
                     f'{escape(link["label"])} ↗</a>' for link in task["links"])
    due=task["due_label"]
    return (f'<div class="journal"><div class="journal-prep-row">'
            f'<div class="journal-kicker">建议办理日 · {escape(due)}</div>'
            f'<div class="journal-name">{escape(task["title"])}</div>'
            f'<div class="journal-prep-when">{escape(task["when"])}</div>'
            f'<div class="journal-detail">{escape(task["detail"])}</div>'
            f'<div class="journal-prep-state">{"办理建议" if task.get("private_hidden") else "已自行确认" if task["done"] else "尚未标记完成"}'
            +("　"+links if links else "")+'</div></div></div>')


def preparation_html(result):
    """Read-only copy for the downloadable offline handbook."""
    from . import preparation
    prep=preparation.build(result)
    rows=[]
    for stage in preparation.STAGES:
        tasks=[t for t in prep["tasks"] if t["stage"]==stage]
        if tasks:
            rows.append('<div class="journal"><h3 class="journal-prep-heading">'+escape(stage)+'</h3></div>')
            rows.extend(preparation_task_html(t) for t in tasks)
    blockers=''.join('<div class="journal-note">'+escape(b)+'</div>' for b in prep["blockers"])
    return preparation_header_html(prep)+'<div class="journal">'+blockers+'</div>'+''.join(rows)


def guide_html(result):
    v=overview(result); rows=[]
    for i,issue in enumerate(v["issues"],1): rows.append((f"{i:02d}","待确认",issue,""))
    for i,tip in enumerate(v["tips"],1): rows.append((f"{i:02d}","行前提示",tip,""))
    if not rows: rows.append(("01","行前确认","核对开放时间、预约条件、实际天气及交通。",""))
    return panel_html("04 / BEFORE YOU GO","出发攻略","核实天气、预约与交通后再安心出发",rows)

def panel_html(kicker,title,sub,rows,*,footer=""):
    entries=[]
    for left,name,detail,value in rows:
        entries.append(f'<div class="journal-entry"><span class="journal-label">{escape(left)}</span><div><div class="journal-name">{escape(name)}</div><div class="journal-detail">{escape(detail)}</div><div class="journal-price">{escape(value)}</div></div></div>')
    return f'<div class="journal"><div class="journal-panel"><div class="journal-kicker">{escape(kicker)}</div><h2>{escape(title)}</h2><p class="journal-sub">{escape(sub)}</p>{"".join(entries)}{footer}</div></div>'

class ReleaseError(ValueError):
    """A failed quality gate is not a publishable itinerary."""

def release_problems(result):
    from . import destinations
    if result.get("example") or result.get("draft"):
        return ["示例或未连接地图的草稿不能作为真实成稿"]
    v=overview(result)
    problems=list(v["issues"])
    if result.get("status")!="ok": problems.append("规划校验未通过")
    if not v["days"]: problems.append("缺少完整日程")
    c=result.get("constraints") or {}
    if c.get("reference_date") is True:problems.append("实际出发日期尚未确认，当前日期仅是参考")
    if c.get("scope_reference") is True:problems.append("实际出发地或仅当地范围尚未确认，不默认省略往返")
    if c.get("transport_reference") is True:problems.append("实际往返交通方式尚未统一确认")
    if c.get("budget_reference") is True:problems.append("预算金额或口径尚未确认")
    if c.get("strict_accessibility") or "无障碍" in (c.get("hard") or []):
        from .profile import accessibility_blocker
        problems.append(accessibility_blocker())
    from . import food_safety,self_meals,confirmed_stay
    if (food_block:=food_safety.blocker(c)):problems.append(food_block)
    problems.extend(self_meals.audit(result))
    problems.extend(confirmed_stay.audit(result))
    if c.get("days") and len(v["days"])!=int(c["days"]): problems.append("日程天数不完整")
    if v["pending"]: problems.append(f"还有 {v['pending']} 项费用没有可靠金额")
    if v["missing_stays"]: problems.append(f"住宿缺少 {v['missing_stays']} 晚")
    from . import hotel_quality
    problems.extend(hotel_quality.audit(result))
    if v["cap"] and v["total"]>v["cap"]: problems.append("总预算超出上限")
    hard_cap=number(c.get("budget_hard_cap"))
    if hard_cap is not None and hard_cap>0 and v["total"]>hard_cap+0.000001:
        problems.append("已计价费用超过确认的预算硬上限")
    origin=text(c.get("origin")).removesuffix("市")
    city=text(c.get("city")).removesuffix("市")
    if origin and city and origin!=city and not c.get("local_only") and origin!="仅规划市内":
        all_items=[it for day in v["days"] for it in day.get("items") or []]
        for direction,label in (("outbound","去程"),("inbound","返程")):
            if not any(it.get("long_haul")==direction or (it.get("type")=="transport" and text(it.get("name")).startswith(label+"：")) for it in all_items):
                problems.append("缺少"+label+"交通安排")
    visits=[it for day in v["days"] for it in day.get("items") or [] if it.get("type")=="attraction"]
    for target in c.get("visit_targets") or []:
        if not any(destinations.matches(target, it) for it in visits):
            problems.append("缺少指定去处："+target["name"])
    from . import revisions, validator
    for day in v["days"]:
        faults,unknown=revisions.check_day(day,c)
        problems.extend(f"第{day.get('day','')}天："+fault for fault in faults)
        critical={it.get("name") for it in day.get("items") or [] if it.get("type")=="attraction" and (it.get("needs_booking") or (number(it.get("cost")) or 0)>0)}
        problems.extend("缺少付费/预约景点的营业时段："+name for name in unknown if name in critical)
        previous=None
        venues={}
        for it in day.get("items") or []:
            if accounting(it): continue
            route=it.get("route") or {};minutes=number(it.get("route_minutes") or route.get("minutes"))
            if minutes and route.get("cross_city_access"):
                depart=validator.parse_hm(route.get("depart_at"));start=validator.parse_hm(it.get("start"))
                if depart is None or start is None or start-depart<minutes:
                    problems.append(f"跨城接驳时间不足：{route.get('from')} → {it.get('name')}")
            elif minutes:
                origin=venues.get(route.get("from")) if route.get("from") else previous
                if origin:
                    end=validator.parse_hm(origin.get("end"));start=validator.parse_hm(it.get("start"))
                    if end is not None and start is not None and start-end<minutes:
                        problems.append(f"接驳时间不足：{origin.get('name')} → {it.get('name')}")
            if it.get("type") in ("attraction","food","meal","restaurant","hotel","accommodation"):
                venues[it.get("name")]=it
                previous=it
    from . import airport_gateway,dining,overnight_access,passenger_gateway
    problems.extend(overnight_access.audit(result))
    problems.extend(airport_gateway.audit(result.get("itinerary") or {},c))
    problems.extend(passenger_gateway.audit(result.get("itinerary") or {},c))
    problems.extend(f"第{day}天「{name}」不能作为正餐" for day,name in dining.invalid_main_meals({"days":v["days"]}))
    seen=set()
    restaurants=[it for day in v["days"] for it in day.get("items") or [] if it.get("type") in ("food","meal","restaurant")]
    for it in visits+restaurants:
        key=(text(it.get("name")).casefold(),it.get("lng"),it.get("lat"))
        if key in seen: problems.append("重复游览或餐厅："+text(it.get("name")))
        seen.add(key)
    return list(dict.fromkeys(problems))

def require_release(result):
    problems=release_problems(result)
    if problems:
        raise ReleaseError("本次未生成满足条件的完整旅行手册；已停止出稿。"+ "；".join(problems[:3]))
