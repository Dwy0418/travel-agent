"""Offline saved-place emergency index, not current location or rescue advice.

Only known mainland-China trip scope gets the cited official numbers. No
network calls, phone dialing, private contact details or guessed rescue sites.
"""
from html import escape
from . import config,journal,navigation,regions

SOURCES=(
    ("国家应急广播 · 应急指南","https://www.cneb.gov.cn/yjzn/"),
    ("北京市通信管理局 · 常用紧急救助号码（2022-08-29）","https://bjca.miit.gov.cn/zwgk/tzgg/art/2022/art_8d4eb93ee3424f30826c97ee400e8937.html"),
    ("海淀区红十字会 · 如何拨打急救电话（2022-09-23）","https://hdqw.bjhd.gov.cn/bmgz/qtgz/202209/t20220923_4556406.htm"),
)
NUMBERS=(("110","公安报警"),("119","消防救援"),("120","医疗急救"),("122","交通事故报警"))
SOURCE_CHECKED="2027-01-02"
LOCATION_NOTE="计划地点不是你的实际位置。紧急求助时报告真实所在地点、附近地标及现场情况，准确回答接线人员问题。不要将计划地址误报为当前位置。"
SCOPE_NOTE="下列号码仅在中国大陆境内时适用；如果实际身处其他地区，请使用当地官方公布的紧急号码。随风不会自动呼叫或判断救援条件。"
OUTSIDE_NOTE="该行程无法明确使用中国大陆紧急号码；请提前从当地官方渠道保存适用号码，本卡不猜测境外或其他地区的求助号码。"


def _norm(value):return str(value or "").strip().removesuffix("市")


_EXCLUDED={"台湾省","香港特别行政区","澳门特别行政区"}
_MAINLAND={_norm(c) for p,cs in regions.PROVINCE_CITIES.items() if p not in _EXCLUDED for c in [p,*cs]}
_OTHER={_norm(c) for p,cs in regions.PROVINCE_CITIES.items() if p in _EXCLUDED for c in [p,*cs]}|{"台湾","香港","澳门","台灣","澳門","臺北","台北","高雄"}


def mainland_scope(result):
    c=result.get("constraints") or {};city=_norm(c.get("city"));origin=_norm(c.get("origin"))
    if city not in _MAINLAND or (not c.get("local_only") and origin not in _MAINLAND):return False
    explicit=[c.get("city"),c.get("origin"),*(c.get("route_regions") or []),*(x.get("city") for x in c.get("visit_targets") or [] if isinstance(x,dict))]
    explicit.extend(x.get("query_city") for d in (result.get("itinerary") or {}).get("days") or [] for x in d.get("items") or [] if x.get("query_city"))
    return not any(_norm(v) in _OTHER or any(x in str(v).casefold() for x in ("香港","澳门","澳門","台湾","台灣","hong kong","macao","macau","taiwan")) or config.is_overseas(str(v or "")) for v in explicit if v and v!="仅规划市内")


def _anchors(result,day_index):
    days=(result.get("itinerary") or {}).get("days") or [];items=days[day_index].get("items") or [];rows=[];seen=set()
    for index,x in enumerate(items):
        if x.get("type") not in navigation.VENUES and not x.get("gateway_action"):continue
        # Never make a rental counter or self-meal/temporary stop from a generic
        # transfer. A map point must be an exact checked formal source.
        if x.get("self_arranged_meal") or x.get("gateway_action") in ("pickup","return","drive_to_stay","drive_to_airport"):continue
        handoff=navigation.links_for(result,day_index,index);point=handoff.get("point") or {}
        address=journal.text(point.get("address"))
        if not point or not address:continue
        name=journal.text(point.get("name"));key=(name,point.get("lng"),point.get("lat"))
        if key in seen:continue
        seen.add(key);stay=x.get("type") in ("hotel","accommodation")
        rows.append(dict(name=name,address=address,kind="计划住宿" if stay else "航站区参考" if x.get("gateway_action") else "计划地点",time=journal.text(x.get("start")),
                         coordinates=f"{point['lng']:.6f}, {point['lat']:.6f} ({point['coordinate_system']})"))
    return sorted(rows,key=lambda x:x['kind']!="计划住宿")


def build(result,day_no):
    if not result.get("release_checked") or journal.release_problems(result):raise ValueError("须使用本机正式行程原件，不使用草稿地址。")
    days=(result.get("itinerary") or {}).get("days") or []
    if type(day_no) is not int or not 1<=day_no<=len(days):raise ValueError("请选择正式行程中的一天。")
    scoped=mainland_scope(result);day=days[day_no-1]
    return dict(day=day_no,date=journal.text(day.get("date")),edition=journal.edition_id(result),mainland=scoped,
                numbers=[dict(number=n,label=l) for n,l in NUMBERS] if scoped else [],
                sources=[dict(label=l,url=u) for l,u in SOURCES] if scoped else [],source_checked=SOURCE_CHECKED if scoped else "",
                scope_note=SCOPE_NOTE if scoped else OUTSIDE_NOTE,location_note=LOCATION_NOTE,anchors=_anchors(result,day_no-1))


def anchors_html(card):
    h=escape
    anchors="".join(f"<div class='safety-anchor'><small>{h(x['kind'])} · {h(x['time'])}</small><b>{h(x['name'])}</b><span>{h(x['address'])}</span><small>{h(x['coordinates'])}</small></div>" for x in card['anchors'])
    return anchors or "<p>当日未保留可用的正式地址坐标；不要猜报位置。</p>"


def offline_index(result):
    """Compact optional appendix, numbers once and addresses in daily foldouts."""
    days=(result.get("itinerary") or {}).get("days") or []
    if not days or not result.get("release_checked"):return ""
    cards=[build(result,i+1) for i in range(len(days))]
    first=cards[0];h=escape
    phones="".join(f"<b>{h(x['number'])}</b> {h(x['label'])} · " for x in first['numbers']).removesuffix(" · ")
    links=" · ".join(f"<a href='{h(x['url'],quote=True)}' rel='noopener noreferrer' target='_blank'>{h(x['label'])}</a>" for x in first['sources'])
    head=(f"<section id='safety-index' class='safety-card'><small>TRAVEL SAFETY / 官方求助号码与计划地址</small><h2>随身应急索引</h2>"
          +(f"<p>{phones}</p>" if phones else "")+f"<p>{h(first['scope_note'])}</p><p>{h(first['location_note'])}</p>"
          +(f"<p class='safety-sources'>来源核对 {h(first['source_checked'])} · {links}</p>" if links else ""))
    return head+"".join(f"<details><summary>第 {q['day']} 天 · {h(q['date'])} · 已保存的计划地址</summary>"+anchors_html(q)+"</details>" for q in cards)+"</section>"
