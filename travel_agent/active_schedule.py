"""Deterministic repair for an explicit daily active-time cap.

Only use the selected, source-verified venues and measured route durations. Never
delete a stop, change a price or distance, move a fixed reservation/transport/
hotel check-in, invent new venue hours, or count travel as independent rest.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from math import ceil, isfinite

from . import config, validator as v

ACTIVE = {"attraction", "food", "meal", "restaurant", "rest"}
VENUES = {"attraction", "food", "meal", "restaurant", "hotel", "accommodation"}
MEALS = {"food", "meal", "restaurant"}
HOTELS = {"hotel", "accommodation"}
MIDDAY = (690, 870)


class ScheduleConflict(ValueError):
    pass


def number(value, default=0):
    try:
        n = float(value)
        return n if isfinite(n) else default
    except (ValueError, TypeError):
        return default


def limit_minutes(c):
    cap = number(c.get("max_daily_hours"))
    if cap <= 0 and c.get("self_arranged_meals"):
        cap=number(c.get("daily_hours"),config.DAILY_HOURS)
    if cap <= 0:
        return 0
    return int(min(cap, number(c.get("daily_hours"), cap) or cap)*60)


def _accounting(item):
    return (item.get("type") == "transport" and not item.get("start") and not item.get("end")
            and not item.get("long_haul") and not item.get("roadtrip_anchor") and not item.get("locked")
            and not item.get("reserved"))


def _venue(item):
    return item.get("type") in VENUES or bool(item.get("roadtrip_anchor"))


def _fixed(item):
    return bool(item.get("locked") or item.get("reserved") or item.get("long_haul")
                or item.get("roadtrip_anchor") or item.get("type") in HOTELS | {"transport"})


def _interval(item):
    a,b=v.parse_hm(item.get("start")),v.parse_hm(item.get("end"))
    if a is None or b is None or not 0 <= a < b <= 1440:
        raise ScheduleConflict(f"「{item.get('name','')}」没有同日有效起止时间")
    return a,b


def _duration(item):
    a,b=_interval(item)
    return b-a


def _route_minutes(item, prev):
    """Validate that the saved measurement belongs to the current physical pair."""
    route=item.get("route") or {}
    raw=number(item.get("route_minutes"))
    measured=number(route.get("minutes"))
    if not isinstance(route,dict) or raw<=0 or measured<=0 or raw!=measured:
        raise ScheduleConflict(f"「{item.get('name','')}」缺少完整的实测接驳时长")
    if prev is not None and route.get("from")!=prev.get("name"):
        raise ScheduleConflict(f"「{item.get('name','')}」接驳起点已变化，需重新测路")
    if not route.get("from"):
        raise ScheduleConflict(f"「{item.get('name','')}」接驳起点缺失")
    return ceil(max(raw,measured))


def _clamp(intervals, lo, hi):
    return [(max(a,lo), min(b,hi)) for a,b in intervals if max(a,lo)<=min(b,hi)]


def _earliest(dom, earliest, latest=1440):
    return min((max(lo,earliest) for lo,hi in dom if max(lo,earliest)<=min(hi,latest)), default=None)


def _latest(dom, latest):
    return max((min(hi,latest) for lo,hi in dom if lo<=min(hi,latest)), default=None)


def _closest(dom, target, earliest, latest):
    choices=[min(max(target,lo,earliest),hi,latest)
             for lo,hi in dom if max(lo,earliest)<=min(hi,latest)]
    return min(choices,key=lambda n:(abs(n-target),n)) if choices else None


@dataclass
class Slot:
    item: dict
    original: int
    duration: int
    domain: list
    gap: int
    active: bool


def _slots(items, day, c, index, total, rest_id=None, rest_minutes=0, durations=None):
    """Construct integer-minute domains and non-overlap precedence constraints."""
    slots=[]
    prior_phys=None
    interposed_transport=False
    current=v.day_date(day,c,index)
    arrive=v.parse_hm(c.get("arrive_time")) if index==0 else None
    leave=v.parse_hm(c.get("return_time")) if index==total-1 else None
    # Explicit long-haul buffers are separate from local route times.
    for item in items:
        if _accounting(item):
            continue
        a,b=_interval(item)
        kind=item.get("type")
        if item.get("long_haul")=="outbound" and arrive is not None and b!=arrive:
            raise ScheduleConflict("去程到达时间与用户已知时刻不一致，需以实际班次为准")
        if item.get("long_haul")=="inbound" and leave is not None and a!=leave:
            raise ScheduleConflict("返程出发时刻与用户已知班次不一致，需以实际班次为准")
        dur=(durations or {}).get(id(item),b-a)
        if not isinstance(dur,int) or dur<=0:
            raise ScheduleConflict("条目时长无效")
        active=kind in ACTIVE
        phys=_venue(item)
        fixed=_fixed(item)
        desc=str(item.get("open_time") or "")
        if kind in VENUES and (any(word in str(item.get("name") or "") for word in ("暂停营业","永久关闭","暂停开放","已关闭"))
                                or desc.strip() in {"暂停营业","永久关闭","暂停开放","暂时关闭","停止营业","闭馆"}):
            raise ScheduleConflict(f"「{item.get('name','')}」明确标记为暂停或关闭，不能按正常营业排期")
        hours=v.opening_windows(desc) if kind in VENUES else []
        if kind in VENUES and current and current.weekday() in v.closed_weekdays(desc):
            raise ScheduleConflict(f"「{item.get('name','')}」当日有闭馆/营业限制")
        if fixed and dur!=b-a:
            raise ScheduleConflict("不可改变锁定安排的停留时长")
        # Unknown opening hours are not permission to move a venue into a different time.
        if kind in VENUES and (not hours or (len(hours)>1 and any(word in desc for word in ("周","星期","Mo","Tu","We","Th","Fr","Sa","Su")))):
            fixed=True
        if kind not in ACTIVE and not phys:
            fixed=True
        if fixed:
            dom=[(a,a)]
            if hours and not any(lo<=a and a+dur<=min(hi,1440) for lo,hi in hours):
                raise ScheduleConflict(f"「{item.get('name','')}」固定时段超出已知营业时间")
        elif hours:
            dom=[(max(0,lo),min(hi,1440)-dur) for lo,hi in hours if max(0,lo)+dur<=min(hi,1440)]
            # Respect the local day rhythm; intentionally early/late original visits can retain it.
            dom=_clamp(dom,min(540,a),max(1260,b)-dur)
        else:
            dom=[(min(540,a),max(1260,b)-dur)]
        if kind in MEALS or item.get("self_arranged_meal"):
            if item.get("self_arranged_meal")=="lunch" or (not item.get("self_arranged_meal") and 660<=a<960):
                dom=_clamp(dom,660,930 if c.get("local_self_drive") else 870)
            elif item.get("self_arranged_meal")=="dinner" or a>=960:
                dom=_clamp(dom,960,1440-dur)
            else:
                dom=_clamp(dom,0,659)
        if rest_id==id(item):
            # Actual overlap with 11:30–14:30 must meet the independent rest requirement.
            if kind!="rest" or item.get("self_arranged_meal") or dur<rest_minutes:
                raise ScheduleConflict("午间独立休息时长不足")
            dom=_clamp(dom,MIDDAY[0]+rest_minutes-dur,MIDDAY[1]-rest_minutes)
        if (active or phys) and not item.get("long_haul"):
            if arrive is not None: dom=_clamp(dom,arrive,1440-dur)
            if leave is not None: dom=_clamp(dom,0,leave-dur)
        route=item.get("route") or {}
        gap=0
        if phys:
            if prior_phys is not None:
                if route.get("cross_city_access") or route.get("overnight_access"):
                    raise ScheduleConflict("前夜住宿/跨城首站接驳来源与当前顺序不一致")
                if interposed_transport:
                    raise ScheduleConflict("有独立定时交通条目，无法可靠拆分该段接驳")
                gap=_route_minutes(item,prior_phys)
            elif route.get("overnight_access"):
                gap=_route_minutes(item,None)
                dom=_clamp(dom,gap,1440-dur)
            elif route.get("cross_city_access"):
                gap=_route_minutes(item,None)
                depart=v.parse_hm(route.get("depart_at"))
                # The map estimate was anchored on a 07:00 previous-night/city departure.
                dom=_clamp(dom,max(420,depart or 420)+gap,1440-dur)
            elif route.get("minutes") or item.get("route_minutes"):
                # A time/distance inherited from a removed preceding stop is not fresh evidence.
                raise ScheduleConflict(f"「{item.get('name','')}」的首站接驳来源不明确")
            prior_phys=item
            interposed_transport=False
        elif kind=="transport" and prior_phys is not None and not item.get("long_haul"):
            interposed_transport=True
        if slots:
            previous=slots[-1].item
            if previous.get("long_haul")=="outbound" and item.get("gateway_action")!="arrival_luggage":
                gap+=int(number(previous.get("activity_buffer_after"),30))
            if item.get("long_haul")=="inbound" and previous.get("gateway_action")!="checkin":
                gap+=int(number(item.get("activity_buffer_before"),60))
        if not dom:
            raise ScheduleConflict(f"「{item.get('name','')}」在营业/到返程/休息约束下没有可用时段")
        slots.append(Slot(item,a,dur,dom,gap,active))
    return slots


def _route_capacity(slots):
    # Preserve the existing independently measured total-time guard (including
    # cross-city access and hotel access), not merely the first-last span.
    dwell=sum(s.duration for s in slots if s.item.get("type")=="attraction")
    transfer=sum(number(s.item.get("route_minutes")) for s in slots if _venue(s.item))
    return dwell+transfer+config.LUNCH_MINUTES if any(s.item.get("type")=="attraction" for s in slots) else 0


def _fit(slots, cap, prefer_early=False):
    """Find a minimum-change feasible schedule with the first activity start as a search axis.

    For each possible first active minute, propagate suffix latest starts backwards.
    The prefix is scheduled forward using closest feasible starts. No grid rounding:
    all route and appointment times are preserved to the minute.
    """
    if not slots:
        return []
    if _route_capacity(slots)>cap:
        return None
    active=[i for i,s in enumerate(slots) if s.active]
    anchors=active[:1] or [0]
    first=anchors[0]
    first_dom=slots[first].domain
    # When the first activity follows a known hotel transfer, its planned
    # departure is part of the explicit daily activity span.
    first_access=slots[first].gap if (slots[first].item.get("route") or {}).get("overnight_access") else 0
    candidates=sorted({n for a,b in first_dom for n in range(a,b+1)},
                      key=lambda n:(abs(n-slots[first].original),n))
    best=None
    for anchor in candidates:
        domains=[]
        for i,s in enumerate(slots):
            dom=s.domain
            if i==first:
                dom=[(anchor,anchor)]
            elif s.active and active:
                dom=_clamp(dom,anchor,anchor+cap-first_access-s.duration)
            if not dom:
                break
            # First active duration must itself fit.
            if s.active and i==first and s.duration+first_access>cap:
                break
            domains.append(dom)
        if len(domains)!=len(slots):
            continue
        latest=[0]*len(slots)
        bound=1440-slots[-1].duration
        ok=True
        for i in reversed(range(len(slots))):
            s=slots[i]
            if i+1<len(slots):
                bound=latest[i+1]-slots[i+1].gap-s.duration
            latest[i]=_latest(domains[i],bound)
            if latest[i] is None:
                ok=False;break
        if not ok:
            continue
        starts=[];tail=0
        for i,s in enumerate(slots):
            bound=tail+s.gap if i else 0
            chosen=(_earliest(domains[i],bound,latest[i]) if prefer_early else
                    _closest(domains[i],s.original,bound,latest[i]))
            if chosen is None:
                break
            starts.append(chosen);tail=chosen+s.duration
        if len(starts)!=len(slots):
            continue
        score=(sum(starts),tuple(starts)) if prefer_early else (sum(abs(t-s.original) for t,s in zip(starts,slots)),
               max((abs(t-s.original) for t,s in zip(starts,slots)),default=0),
               anchor,tuple(starts))
        if best is None or score<best[0]:
            best=(score,starts)
            if not prefer_early and score[0]==0:
                break
    return None if best is None else best[1]


def _rest_variants(items, need):
    if not need:
        yield items,None,{},False
        return
    # Prefer an existing independent rest, extending a flexible one if necessary.
    rests=[it for it in items if it.get("type")=="rest" and not it.get("self_arranged_meal")]
    for it in sorted(rests,key=lambda x:(not _fixed(x),-min(_duration(x),need))):
        duration=_duration(it)
        if duration>=need or not _fixed(it):
            yield items,id(it),({id(it):need} if duration<need else {}),False
    # If no existing rest can satisfy the clock window, add a separate, non-venue rest.
    # Preserve all existing rest items. Every placement is checked against actual legs.
    for i in range(1,len(items)+1):
        if i<len(items) and _accounting(items[i]):
            continue
        if items[i-1].get("long_haul")=="inbound" or (i<len(items) and items[i].get("long_haul")=="outbound"):
            continue
        new=dict(type="rest",name="午间独立休息",start="13:00",end=v.fmt_hm(780+need),cost=0,
                 cost_basis="free",transport="walking",note="在实际接驳之外留出的独立休息空档")
        yield items[:i]+[new]+items[i:],id(new),{},True


def day_reference_metrics(day,c,index=0,total=None):
    """Same slot semantics as the audit: independent midday rest and active span.

    Used for explanatory evidence only. Failure returns None, not an invented 0.
    """
    items=day.get("items") or [];required=ceil(number(c.get("min_rest_minutes")))
    midday=[];valid_rest=None
    for it in items:
        if it.get("type")!="rest" or it.get("self_arranged_meal"):continue
        a,b=v.parse_hm(it.get("start")),v.parse_hm(it.get("end"))
        if a is None or b is None or b<=a:continue
        available=max(0,min(b,MIDDAY[1])-max(a,MIDDAY[0]));midday.append(available)
        if required and available>=required and valid_rest is None:valid_rest=id(it)
    try:
        slots=_slots(items,day,c,index,total or int(c.get("days") or 1),valid_rest,required)
        active=[]
        for s in slots:
            a,b=_interval(s.item)
            if not s.active:continue
            route=s.item.get("route") or {}
            if route.get("overnight_access"):
                depart=v.parse_hm(route.get("depart_at"))
                a=min(a-s.gap,depart) if depart is not None else a-s.gap
            active.append((a,b))
        return dict(activity_span=max(b for a,b in active)-min(a for a,b in active) if active else None,
                    capacity=_route_capacity(slots),midday_rest=max(midday,default=0),
                    active=bool(active))
    except ScheduleConflict:
        return None


def audit_day(day,c,index=0,total=None):
    """Pure final gate, including isolated rest and walking (no network calls)."""
    cap=limit_minutes(c)
    rest=ceil(number(c.get("min_rest_minutes")))
    walk=number(c.get("max_walk_km"))
    from . import walk_evidence
    mode_faults=walk_evidence.mode_issues(day,c)
    if not cap and not rest and walk<=0:
        return mode_faults
    if total is None:
        total=int(c.get("days") or 1)
    items=day.get("items") or []
    valid_rest=None
    if rest:
        for it in items:
            if it.get("type")!="rest" or it.get("self_arranged_meal"):
                continue
            a,b=v.parse_hm(it.get("start")),v.parse_hm(it.get("end"))
            if a is not None and b is not None and min(b,870)-max(a,690)>=rest:
                valid_rest=id(it);break
    faults=list(mode_faults)
    if rest and not valid_rest and any(x.get("type") in ACTIVE for x in items):
        faults.append(f"未留出 {rest} 分钟独立午间休息")
    if cap or rest:
        try:
            slots=_slots(items,day,c,index,total,valid_rest,rest)
            actual=[_interval(s.item) for s in slots]
            if cap and _route_capacity(slots)>cap:
                faults.append(f"游览、实测接驳和预留午餐的合计耗时超过 {cap/60:g} 小时")
            active=[]
            for s,(a,b) in zip(slots,actual):
                if not s.active:continue
                route=s.item.get("route") or {}
                if route.get("overnight_access"):
                    depart=v.parse_hm(route.get("depart_at"))
                    a=min(a-s.gap,depart) if depart is not None else a-s.gap
                active.append((a,b))
            if cap and active and max(b for a,b in active)-min(a for a,b in active)>cap:
                faults.append(f"首末活动实际跨度超过 {cap/60:g} 小时")
            for i,(s,(a,b)) in enumerate(zip(slots,actual)):
                if not any(lo<=a<=hi for lo,hi in s.domain):
                    faults.append(f"「{s.item.get('name','')}」超出可用营业/到返程/休息时段")
                if i and a<actual[i-1][1]+s.gap:
                    faults.append(f"「{s.item.get('name','')}」之前实测接驳或固定安排时间不足（独立休息不得计入路程）")
        except ScheduleConflict as exc:
            faults.append(str(exc))
    if walk>0:
        used=sum(v._park_walk_km(it) for it in items if it.get("type")=="attraction")
        for it in items:
            route=it.get("route") or {}
            if route.get("mode")=="walking":
                distance=number(route.get("distance_m"))
                if distance<=0:
                    faults.append("点间步行距离尚未核实")
                used+=max(0,distance)/1000
            elif route.get("mode")=="transit":
                distance=walk_evidence.meters(route)
                if distance is None and c.get("_walk_evidence_v2"):faults.append(f"「{it.get('name','')}」公交接驳缺少实际步行距离，无法确认上限")
                elif distance is not None:used+=distance/1000
        if used>walk+1e-6:
            faults.append(f"园内与点间步行合计 {used:.1f} 公里超过 {walk:g} 公里")
    return list(dict.fromkeys(faults))


def repair(plan,c):
    """Try an atomic repair of each day; leave impossible days untouched.

    Prefer preserving every duration and location. If needed, shorten only
    flexible optional sightseeing in 15-minute increments, never below 60
    minutes, and never shorten the user's required sights or reserved stops.
    """
    cap=limit_minutes(c)
    if not cap or c.get("edit_day"):
        return dict(changed=0,solved=[],issues=[])
    days=plan.get("days") or []
    need=ceil(number(c.get("min_rest_minutes")))
    changed=0;solved=[];issues=[]
    for index,day in enumerate(days):
        items=day.get("items") or []
        if not any(x.get("type") in ACTIVE for x in items):
            # No active time to compress; existing validation checks required days.
            continue
        faults=audit_day(day,c,index,len(days))
        if not faults:
            solved.append(index+1)
            continue
        # Walking is a distance constraint, not repairable by moving time.
        if any("步行合计" in fault or "点间步行距离" in fault for fault in faults):
            issues.append(f"第{index+1}天："+ "；".join(faults))
            continue
        try:
            optional=[it for it in items if it.get("type")=="attraction"
                      and not _fixed(it)
                      and not v.required_place(it,c) and _duration(it)>60]
            optional.sort(key=lambda i:(-_duration(i),str(i.get("name"))))
            durations={}
            attempts=[{}]
            for it in optional:
                duration=_duration(it)
                while duration>60:
                    duration=max(60,duration-15);durations[id(it)]=duration
                    attempts.append(dict(durations))
            best=None
            for reduced in attempts:
                for candidate,rest_id,extra,inserted in _rest_variants(items,need):
                    try:
                        slots=_slots(candidate,day,c,index,len(days),rest_id,need,{**reduced,**extra})
                        starts=_fit(slots,cap)
                    except ScheduleConflict:
                        continue
                    if starts is None:
                        continue
                    # Rank rest alternatives by existing rest preservation and total movement.
                    score=(inserted,sum(abs(start-s.original) for start,s in zip(starts,slots)))
                    if best is None or score<best[0]:
                        best=(score,candidate,slots,starts,reduced)
                if best is not None:
                    break
            if best is None:
                raise ScheduleConflict("当前已选地点/时段无法同时满足活动上限、午休、实测接驳、锁定预约与入住，需重排可选项目；不会放宽用户条件")
            _,candidate,slots,starts,reduced=best
            # Build a fully checked copy before making *any* mutation.
            trial=deepcopy(day)
            trial_items=deepcopy(candidate)
            by_id={id(item):new for item,new in zip(candidate,trial_items)}
            edits=0
            for s,start in zip(slots,starts):
                item=by_id[id(s.item)]
                old=_interval(s.item)
                end=start+s.duration
                if old!=(start,end):
                    item.update(start=v.fmt_hm(start),end=v.fmt_hm(end));edits+=1
                if id(s.item) in reduced:
                    item["dwell_fixed"]=True
                    item["note"]=" · ".join(filter(None,(item.get("note"),f"可选景点停留缩至{s.duration}分钟，以满足每日活动上限")))
                if (item.get("route") or {}).get("cross_city_access") or (item.get("route") or {}).get("overnight_access"):
                    item["route"]["depart_at"]=v.fmt_hm(start-_route_minutes(item,None))
            trial["items"]=trial_items
            post=audit_day(trial,c,index,len(days))
            if post:
                raise ScheduleConflict("候选调整仍未通过："+ "；".join(post))
            day["items"]=trial_items
            changed+=edits+max(0,len(trial_items)-len(items))
            solved.append(index+1)
        except (ScheduleConflict,ValueError) as exc:
            issues.append(f"第{index+1}天活动时长未能修复：{exc}。原校验：{'；'.join(faults)}")
    return dict(changed=changed,solved=solved,issues=issues)


def remove_resolved_route_issues(route_issues, solved):
    """Only clear timing conflicts for completely re-audited days; preserve source/cost failures."""
    import re
    done=set(solved)
    result=[]
    for issue in route_issues:
        text=str(issue)
        match=re.match(r"第(\d+)天(?:「.*→.*」需要\d+分钟，(?:跨城接驳时间不足|交通时间不足)|计入跨城接驳后总耗时约[\d.]+小时，超过每日可用时间；请减少可选景点或改为合理过夜安排)$",text)
        if match and int(match.group(1)) in done:
            continue
        result.append(issue)
    return result
