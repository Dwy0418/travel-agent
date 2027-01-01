"""Travel-day recovery using the exact released stop order and measured legs.

No live traffic, availability, ticket, or booking claim. All time choices use
saved source-backed opening windows. Preview is pure and apply checks staleness.
"""
from copy import deepcopy
import hashlib
import json
import re
from math import ceil

from . import active_schedule as schedule, journal, revisions, validator as v, tools, visit_progress


def fingerprint(result):
    payload=(result.get("constraints"),result.get("itinerary"),result.get("budget"),result.get("release_checked"))
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":")).encode()).hexdigest()


def options(result,day_no):
    day=revisions.day_of(result["itinerary"],day_no)
    return [(i,it) for i,it in enumerate(day["items"]) if not schedule._accounting(it)]


def _fail(message):
    raise revisions.Conflict(message+"。未修改原行程。")


def _verified_legs(items, previous_day):
    """Only use a measured provider route for the unchanged physical sequence."""
    previous=None
    for it in items:
        if schedule._accounting(it) or not schedule._venue(it):
            continue
        route=it.get("route") or {}
        if previous is not None or route.get("cross_city_access") or route.get("overnight_access"):
            if not route.get("provider") or route.get("estimated") or route.get("provider") in ("estimate","estimated","fallback"):
                _fail(f"「{it.get('name')}」缺少可复用的真实地图接驳，需重新测路")
            try:schedule._route_minutes(it,previous)
            except schedule.ScheduleConflict as exc:_fail(str(exc))
            if schedule.number(route.get("distance_m"))<=0:
                _fail(f"「{it.get('name')}」接驳距离没有可靠记录")
            if route.get("from_previous_night") and (route.get("cross_city_access") or route.get("overnight_access")):
                prior_hotel=next((p for p in reversed((previous_day or {}).get("items") or []) if p.get("type") in schedule.HOTELS),None)
                if not prior_hotel or prior_hotel.get("name")!=route.get("from"):
                    _fail("接驳起点与原定前夜住宿不一致")
        previous=it


def preview(result,day_no,index,ready_at,*,from_previous=False,allow_shorten=False,prefer_early=False):
    """Re-time only the explicitly selected remaining suffix, preserving every stop.

    ready_at is the time at the selected venue, or departure from its *recorded*
    preceding location if from_previous=True. Earlier rows are user-confirmed
    complete or fixed; itinerary timestamps never imply real completion.
    """
    if prefer_early and allow_shorten:
        _fail("提前安排不缩短游览时长；请取消允许缩短选项")
    if not result.get("release_checked") or journal.release_problems(result):
        _fail("仅能重排已经正式通过校验的行程")
    day_no=int(day_no); index=int(index);ready=v.parse_hm(ready_at)
    if ready is None or not 0<=ready<1440:
        _fail("请选择当天有效时刻")
    candidate=deepcopy(result);c=candidate["constraints"];days=candidate["itinerary"]["days"]
    day=revisions.day_of(candidate["itinerary"],day_no);pos=days.index(day)
    items=day["items"]
    if not 0<=index<len(items) or schedule._accounting(items[index]):
        _fail("请选择第一个实际尚未完成的安排")
    visit_progress.require_uncompleted(result,day_no,index)
    target=items[index]
    if prefer_early and ready>schedule._interval(target)[0]:
        _fail("实际可开始时间晚于原时刻，请使用普通行中调整")
    finished_indices={mark["index"] for mark in visit_progress.active(result) if mark["day"]==day_no}
    prefix=[it for it in items[:index] if not schedule._accounting(it)]
    if prefix and ready<max(schedule._interval(it)[1] for it in prefix):
        _fail("可开始时间早于前面已完成/固定安排的结束时刻")
    _verified_legs(items,days[pos-1] if pos else None)
    route=target.get("route") or {}
    crossing=next((i for i,it in enumerate(items) if (it.get("route") or {}).get("cross_city_access")),None)
    if crossing is not None and index<crossing:
        _fail("尚在跨城接驳开始前或途中，不能用原整段时长猜测当前位置；抵达后再选择首个未完成景点")
    if from_previous:
        if not schedule._venue(target) or not route.get("from") or not route.get("provider"):
            _fail("所选安排没有记录的上一站及实测接驳；请抵达后填可开始时间")
        if route.get("cross_city_access") and prefix and any(it.get("type")=="rest" and it.get("budget_item")=="food" for it in prefix):
            _fail("跨城途中简餐已经列入前序，无法可靠估计剩余车程；抵达后再调整")
    cap=schedule.limit_minutes(c) or int(max(1,schedule.number(c.get("daily_hours"),10))*60)
    need=ceil(schedule.number(c.get("min_rest_minutes")))
    rest_ids=[id(it) for it in items if it.get("type")=="rest" and not it.get("self_arranged_meal") and schedule._duration(it)>=need] if need else [None]
    if not rest_ids:_fail("原安排没有可保留的独立午休")
    flexible=[it for it in items[index:] if allow_shorten and it.get("type")=="attraction"
              and not schedule._fixed(it) and not v.required_place(it,c) and schedule._duration(it)>60]
    durations={};attempts=[{}]
    for it in sorted(flexible,key=lambda x:-schedule._duration(x)):
        length=schedule._duration(it)
        while length>60:
            length=max(60,length-15);durations[id(it)]=length;attempts.append(dict(durations))
    by_id={id(it):i for i,it in enumerate(items)}
    best=None;reason=""
    for reduced in attempts:
        for rest_id in rest_ids:
            try:
                slots=schedule._slots(items,day,c,pos,len(days),rest_id,need,reduced)
                for slot in slots:
                    seq=by_id[id(slot.item)]
                    if seq<index or seq in finished_indices:
                        slot.domain=schedule._clamp(slot.domain,slot.original,slot.original)
                    else:
                        earliest=0 if prefer_early else slot.original
                        if seq==index:
                            extra=schedule._route_minutes(target,None) if from_previous else 0
                            earliest=max(earliest,ready+extra)
                        latest=slot.original if prefer_early else 1440-slot.duration
                        slot.domain=schedule._clamp(slot.domain,earliest,latest)
                    if not slot.domain:raise schedule.ScheduleConflict(f"「{slot.item.get('name')}」受营业、预约、返程或入住时间限制")
                starts=schedule._fit(slots,cap,prefer_early=prefer_early)
                if starts is not None:
                    score=(sum(starts),tuple(starts)) if prefer_early else sum(abs(start-slot.original) for slot,start in zip(slots,starts))
                    if best is None or score<best[0]:best=(score,slots,starts)
            except schedule.ScheduleConflict as exc:reason=str(exc)
        if best is not None:break
    if best is None:
        _fail((reason or "现有真实接驳、休息、营业和固定安排无法同时满足当日活动时长及此次延误")+
              ("；无法安全提前，保留原时间轴" if prefer_early else "；可尝试较早可开始时间，或先主动调整非必去项目"))
    _,slots,starts=best
    changes=[]
    for slot,start in zip(slots,starts):
        it=slot.item; seq=by_id[id(it)];old_start,old_end=schedule._interval(it);end=start+slot.duration
        if seq<index and (start,end)!=(old_start,old_end):_fail("前序事项会改变")
        if schedule._fixed(it) and (start,end)!=(old_start,old_end):_fail("固定安排会改变")
        if (start,end)!=(old_start,old_end):
            it.update(start=v.fmt_hm(start),end=v.fmt_hm(end))
            if slot.duration<old_end-old_start:
                # Replace an earlier duration annotation rather than accumulating
                # obsolete timing prose in the regenerated booklet.
                note=re.sub(r"(?:可选景点停留缩至\d+分钟，以满足每日活动上限|本次行中调整：可选停留缩短至\d+分钟|行中调整：可选停留\d+分钟)", "",str(it.get("note") or ""))
                parts=[part.strip() for part in note.split("·") if part.strip()]
                it["note"]=" · ".join([*parts,f"行中调整：可选停留{slot.duration}分钟"])
            changes.append({"name":it.get("name"),"old":f"{v.fmt_hm(old_start)}–{v.fmt_hm(old_end)}",
                            "new":f"{it['start']}–{it['end']}","shortened":old_end-old_start-slot.duration})
        if seq==index and from_previous and (route.get("cross_city_access") or route.get("overnight_access")):
            # Same physical route. Move its reference departure only when the
            # traveler explicitly reports not having departed yet.
            depart=v.fmt_hm(start-schedule._route_minutes(it,None))
            old_depart=route.get("depart_at")
            route["depart_at"]=depart
            if old_depart!=depart:changes.append({"name":f"{route['from']}出发","old":old_depart,"new":depart,"shortened":0})
    visit_progress.preserve(result,candidate)
    faults=journal.release_problems(candidate)
    if faults:_fail("调整后仍未通过："+ "；".join(faults[:2]))
    if tools.summarize_cost(candidate["itinerary"])["total"]!=tools.summarize_cost(result["itinerary"])["total"]:
        _fail("时间调整不应改变费用")
    return {"fingerprint":fingerprint(result),"day":day_no,"index":index,"ready_at":ready_at,
            "from_previous":bool(from_previous),"allow_shorten":bool(allow_shorten),"prefer_early":bool(prefer_early),
            "changes":changes,"result":candidate,"preserved":len(prefix)}


def apply(result,proposal):
    if proposal.get("fingerprint")!=fingerprint(result):
        _fail("行程已经更新，请重新预览")
    # Recompute from the original, rather than trusting a mutable stored copy.
    verified=preview(result,proposal["day"],proposal["index"],proposal["ready_at"],
                     from_previous=proposal["from_previous"],allow_shorten=proposal["allow_shorten"],prefer_early=proposal.get("prefer_early") is True)
    return verified["result"]
