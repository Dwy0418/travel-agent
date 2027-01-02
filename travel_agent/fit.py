"""Evidence card for a released trip: actual selected items, no invented fit score."""
from html import escape
from . import active_schedule,comparison,destinations,hotel_quality,journal,walk_evidence,zh_labels

TONE={"supported":"计划校验","reference":"参考依据","limited":"证据有限"}
NOTICE="仅列本份原件中可独立核对的需求，未列不等于满足；不是匹配百分比、实时库存、现场品质或实际消费保证。"


def build(result, *, profile=None):
    c=result.get("constraints") or {};it=result.get("itinerary") or {};days=it.get("days") or []
    p=profile if profile is not None else comparison.profile(result)
    if not result.get("release_checked") or result.get("example") or result.get("draft") or not p.get("formal"):
        return dict(available=False,rows=[],notice=NOTICE)
    rows=[]
    def add(label,primary,detail,tone="reference",links=()):
        rows.append(dict(label=label,primary=primary,detail=detail,tone=tone,links=list(links)))
    if p.get("days") and p.get("people"):
        add("出行范围",f'{p["days"]} 天 · {p["people"]} 人',
            f'已列出 {p["visit_count"]} 个游览安排，实际酒店、交通与日程另见对应章节。',"supported")
    if p.get("total") is not None and p.get("cap") and not p.get("pending"):
        amount=p["total"];cap=p["cap"];per=p.get("per_person")
        text=(f'人均参考 ¥{per:,.0f}；' if per is not None else "")+f'预算参考余量 ¥{max(0,cap-amount):,.0f}；实际预订和现场差价仍可能占用。'
        target=p.get("target")
        if target is not None and target>0 and target!=cap:
            text+=f' 目标金额 ¥{target:,.0f}，'+("本稿参考金额已在目标内。" if amount<=target else "本稿参考金额超过目标、仍按总上限判断。")
        add("预算上限",f'¥{amount:,.0f} / ¥{cap:,.0f}',text,"reference" if amount<=cap else "limited")
    targets=c.get("visit_targets") or []
    if not targets and c.get("must_do"):
        targets=destinations.extract("",str(c["must_do"]),str(c.get("city") or ""),explicit_only=True)
    matches=[];missing=[]
    for target in targets:
        if not isinstance(target,dict) or not target.get("name"):continue
        present=[str(i+1) for i,d in enumerate(days) if any(x.get("type")=="attraction" and destinations.matches(target,x) for x in d.get("items") or [])]
        if present:matches.append(str(target["name"])+"（第"+"、".join(present)+"天）")
        else:missing.append(str(target["name"]))
    if matches or missing:
        add("指定去处",f'{len(matches)} / {len(matches)+len(missing)} 已列入',
            "；".join(matches)+("；缺少："+ "、".join(missing) if missing else ""),
            "limited" if missing else "supported")
    elif c.get("must_do"):
        add("指定去处","未取得明确地点匹配","原始愿望尚不能拆成确切地图地点，不把自由文字当作完成。","limited")
    haul=(it.get("long_haul") or {}).get("mode");expected=c.get("transport_mode")
    origin=str(c.get("origin") or "").removesuffix("市");city=str(c.get("city") or "").removesuffix("市")
    if haul and origin and city and not c.get("local_only") and origin!=city:
        actual=zh_labels.transport(haul)
        expected_modes={"flight","train","high_speed","self_drive","coach"}
        mismatch=expected in expected_modes and expected!=haul
        add("往返交通",actual+" · 行程已列",("与原明确方式不一致："+zh_labels.transport(expected)+"；请按原需求重新规划。" if mismatch else
            "实际班次、车票及机场/车站手续以出发前官方办理确认，不是已出票。"),"limited" if mismatch else "reference")
    if c.get("local_self_drive") or expected=="self_drive":
        own=[]
        for d in days:
            for item in d.get("items") or []:
                route=walk_evidence.item_route(item)
                if route.get("self_drive") is True and route.get("mode")=="driving" and route.get("provider") and not route.get("estimated"):
                    dist=walk_evidence.finite(route.get("driving_distance_m") if route.get("scenic_shuttle") else route.get("distance_m"))
                    if dist is not None and dist>0:own.append(dist)
        if own:add("当地自驾",f'{len(own)} 段明确自驾 · {sum(own)/1000:,.1f} 公里',
            "仅汇总具有地图来源且明确标记自驾的路段，不含未单列的车辆、景区换乘或实际临时绕行。","reference")
        else:add("当地自驾","自驾距离证据不足","不能把普通打车/驾车的地图路线当作自行驾驶证据。","limited")
    cap=walk_evidence.finite(c.get("max_walk_km"))
    if cap is not None and cap>0:
        reference=walk_evidence.reference_summary(result)
        add("每日步行上限",f'{cap:g} 公里',reference or "本稿未留存完整的园内参考值及地图步行换乘证据，不能声称实测范围符合。",
            "reference" if reference else "limited")
    need_rest=active_schedule.number(c.get("min_rest_minutes"));need_active=active_schedule.number(c.get("max_daily_hours"))
    if need_rest>0 or need_active>0:
        values=[active_schedule.day_reference_metrics(d,c,i,len(days)) for i,d in enumerate(days)]
        audited=all(not active_schedule.audit_day(d,c,i,len(days)) for i,d in enumerate(days))
        measurable=all(v is not None for v in values)
        active=[v for v in values if v and v["active"]]
        if need_rest>0:
            minutes=min((v["midday_rest"] for v in active),default=None) if measurable else None
            add("独立午间休息",
                f'活动日最短 {minutes} 分钟 / 要求 {need_rest:g} 分钟' if minutes is not None else f'要求至少 {need_rest:g} 分钟',
                "11:30–14:30 内独立休息，不把餐食或接驳算作休息。" if minutes is not None else "缺少可独立计算的实际时间段。",
                "supported" if audited and minutes is not None and minutes>=need_rest else "limited")
        if need_active>0:
            span=max((v["activity_span"] for v in active),default=None) if measurable else None
            limit=active_schedule.limit_minutes(c)
            capacity=max((v["capacity"] for v in active),default=None) if measurable else None
            add("每日活动时长",f'最长 {comparison.duration_text(span)} / 上限 {comparison.duration_text(limit)}' if span is not None else f'上限 {need_active:g} 小时',
                ("含独立接驳与安排的最长累计："+comparison.duration_text(capacity)+"；按实际首末活动及固定时段校验，不含时间轴外自由活动。") if span is not None else "实际首末活动及接驳依据不完整。",
                "supported" if audited and span is not None and span<=limit else "limited")
    if c.get("hotel_requirements") and len(days)>1:
        stays={}
        for _,row in hotel_quality.rows(result):
            key=(str(row.get("name") or ""),str(row.get("address") or ""),row.get("lng"),row.get("lat"))
            if key not in stays:stays[key]=hotel_quality.public(row)
        known=[h for h in stays.values() if h["state"]=="verified"]
        total=len(stays)
        scores=[h["cleanliness"] for h in known if h.get("cleanliness") is not None]
        years=[h["year"] for h in known if h.get("year")]
        detail=[]
        if scores:detail.append(f'卫生评分来源覆盖 {len(scores)}/{total} 家，最低 {min(scores):.1f}/5')
        if years:detail.append(f'开业年份来源覆盖 {len(years)}/{total} 家，{min(years)}' +(f'–{max(years)}' if max(years)!=min(years) else "")+" 年")
        missing=total-len(known)
        if missing:detail.append(f'{missing} 家没有足够独立公开开业/卫生证据，不把软偏好当作已落实')
        if known and (len(scores)<total or len(years)<total):detail.append("部分门店卫生或开业字段证据不全，不能概括所有门店品质")
        if not total:detail.append("本稿未列确切门店")
        if known and hotel_quality.requirements(c) and not hotel_quality.audit(result):
            detail.append("已按公开来源核对明确数字硬要求")
        detail.append(hotel_quality.NOTICE)
        links=[dict(label="门店公开资料 "+k[0],url=h["url"]) for k,h in stays.items() if h["state"]=="verified" and h.get("url")]
        add("住宿品质",f'{len(known)} / {total} 家酒店有独立来源',"；".join(detail),"limited" if missing or not total or len(scores)<total or len(years)<total else "reference",links)
    return dict(available=bool(rows),rows=rows,notice=NOTICE)


def html(report):
    if not report.get("available"):return ""
    body=[]
    for row in report["rows"]:
        links=" · ".join(f'<a href="{escape(link["url"],quote=True)}" target="_blank" rel="noopener noreferrer">{escape(link["label"])} ↗</a>' for link in row["links"])
        body.append(f'<div class="j-fit-row"><small>{escape(row["label"])} · {escape(TONE.get(row["tone"],"参考依据"))}</small><strong>{escape(row["primary"])}</strong>'
                    f'<p>{escape(row["detail"])}</p>{("<p>"+links+"</p>") if links else ""}</div>')
    return '<div class="journal j-fit"><div class="journal-kicker">MADE FOR YOU / 需求落实证据</div><div class="j-fit-grid">'+''.join(body)+'</div><p class="journal-detail">'+escape(report["notice"])+'</p></div>'
