"""Change one existing same-city transfer, preserving every visit and time.

Only newly measured exact endpoints. No traffic forecast, ticket, booking, or
refund. Never infer an available time window from independent rest.
"""
from copy import deepcopy
from datetime import datetime,timezone
from math import ceil,isfinite
import re
from . import active_schedule as sch,config,execution,journal,navigation,revisions as rev,tools,validator as v,visit_progress,walk_evidence
from .verified_swap import _reject

MODES=("walking","driving","transit")


def _context(result,day_no,index,mode):
    if not result.get("release_checked") or journal.release_problems(result):_reject("原行程未通过正式校验")
    c=result["constraints"];day=rev.day_of(result["itinerary"],day_no);rows=day["items"]
    if type(index) is not int or not 0<=index<len(rows):_reject("找不到所选接驳")
    if c.get("local_self_drive") or c.get("strict_accessibility") or c.get("accessibility") or c.get("pregnant") or config.is_overseas(c.get("city") or ""):_reject("自驾、境外或需要专项可达性核实的接驳暂不支持单段切换")
    x=rows[index];visit_progress.require_uncompleted(result,day_no,index)
    if not sch._venue(x) or x.get("locked") or x.get("reserved") or x.get("gateway_action") or x.get("long_haul"):_reject("只可调整未完成、未锁定或预约的实体地点接驳；不改变已固定安排")
    old=x.get("route") or {}
    if old.get("mode") not in MODES or mode not in MODES or mode==old.get("mode"):_reject("请选择与原接驳不同的步行、驾车或公共交通方式")
    if old.get("estimated") or old.get("cross_city_access") or old.get("scenic_shuttle") or x.get("roadtrip_anchor") or not old.get("provider"):_reject("原接驳属于跨城、景区换乘或缺少真实路线依据")
    prev_index=next((i for i in range(index-1,-1,-1) if sch._venue(rows[i])),None)
    if prev_index is None:_reject("首站无同日确切上一站，不推断出发地")
    prev=rows[prev_index]
    if prev.get("name")!=old.get("from") or prev.get("gateway_action") or prev.get("roadtrip_anchor"):_reject("原接驳起点与上一实体地点不一致")
    norm=lambda z:str(z or "").removesuffix("市").removesuffix("县")
    city=norm(x.get("query_city") or c.get("city"))
    if not city or norm(prev.get("query_city") or c.get("city"))!=city:_reject("不支持跨城单段切换")
    a=navigation.exact_point(prev,c,formal=True);b=navigation.exact_point(x,c,formal=True)
    if not a or not b or a["coordinate_system"]!="GCJ-02" or b["coordinate_system"]!="GCJ-02":_reject("缺少同坐标系的正式点位，不能猜测接驳")
    hard_text=str(c.get("request") or "")
    # Explicit travel prohibitions remain hard; positive preferences alone are
    # not treated as prohibitions. Match original text for negated modes.
    if mode=="driving" and walk_evidence.car_forbidden(c):_reject("与原明确交通限制冲突")
    if mode=="walking" and re.search(r"不步行|禁止步行|不要步行|不能步行|只坐公交|只打车|只坐车",hard_text):_reject("与原明确交通限制冲突")
    if mode=="transit" and (walk_evidence.walking_only(c) or re.search(r"不坐公交|不要公交|禁止公交|不乘公交|只打车",hard_text)):_reject("与原明确交通限制冲突")
    end=v.parse_hm(x.get("start"));boundaries=[v.parse_hm(t.get("end")) for t in rows[prev_index:index] if not sch._accounting(t)]
    if end is None or not boundaries or any(t is None for t in boundaries):_reject("原时刻不完整，不能猜测可用接驳空档")
    return c,day,rows,x,prev,a,b,max(boundaries),end


def _number(value):
    try:n=float(value);return n if isfinite(n) and not isinstance(value,bool) else None
    except (TypeError,ValueError):return None


def _measure(a,b,prev,mode,lookup):
    q=lookup(a["lng"],a["lat"],b["lng"],b["lat"],mode)
    if not isinstance(q,dict):_reject("没有真实路线返回")
    mins=_number(q.get("duration_sec"));distance=_number(q.get("distance_m"));cost=_number(q.get("cost_yuan"))
    if not q.get("success") or q.get("estimated") or q.get("mode")!=mode or q.get("map_provider") not in navigation.VERIFIED_PROVIDERS or mins is None or mins<=0 or distance is None or distance<=0 or cost is None or cost<0 or (mode!="walking" and cost<=0) or (mode=="walking" and cost!=0):_reject("没有可靠的选定交通方式实测路径及参考金额")
    leg=dict(from_=prev["name"],mode=mode,minutes=ceil(mins/60),distance_m=distance,cost_yuan=round(cost,2),provider=q["map_provider"],queried_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    leg["from"]=leg.pop("from_")
    if mode=="transit":
        summary=str(q.get("summary") or "").strip();walk=_number(q.get("walking_distance_m"))
        if q.get("transit_booking_risk") or not summary or walk is None or not 0<=walk<=distance:_reject("公交缺少可执行线路、总步行距离或涉及额外出租/铁路预订，不能切换为未经核实的接驳")
        leg.update(summary=summary,walking_distance_m=walk)
    return leg


def _apply(result,day_no,index,mode,leg,budget_locked):
    c,day,rows,x,prev,a,b,boundary,end=_context(result,day_no,index,mode)
    if leg.get("from")!=prev["name"] or leg.get("mode")!=mode or leg.get("provider") not in navigation.VERIFIED_PROVIDERS or not leg.get("queried_at") or sch.number(leg.get("minutes"))<=0 or sch.number(leg.get("distance_m"))<=0 or sch.number(leg.get("cost_yuan"),-1)<0:_reject("实测接驳预览缺少有效依据")
    if type(leg.get("minutes")) is not int or _number(leg.get("distance_m")) is None or _number(leg.get("cost_yuan")) is None or (mode=="walking" and leg["cost_yuan"]!=0) or (mode!="walking" and leg["cost_yuan"]<=0):_reject("实测接驳金额或路程异常")
    if mode=="transit" and (not str(leg.get("summary") or "").strip() or _number(leg.get("walking_distance_m")) is None or not 0<=leg["walking_distance_m"]<=leg["distance_m"]):_reject("公交实测线路或步行距离已变化，拒绝采用")
    if boundary+leg["minutes"]>end:_reject("保留独立休息、餐食与原下一站时间后，实测路线放不进空档")
    new=deepcopy(result);nd=rev.day_of(new["itinerary"],day_no);target=nd["items"][index];old=target["route"]
    target["route"]=deepcopy(leg);target["route"]["depart_at"]=v.fmt_hm(end-leg["minutes"]);target["route_minutes"]=leg["minutes"];target["transport"]=mode
    # Aggregate historical taxi/bus accounting is not a confirmed per-leg
    # purchase. Keep existing reserves rather than inventing a refund.
    cost=leg["cost_yuan"];people=int(c.get("people") or 1)
    reserve=round(cost*(people if mode=="transit" else ceil(people/4) if mode=="driving" else 0),2)
    if reserve:
        nd["items"].append(dict(type="transport",name="切换接驳交通预留",cost=reserve,cost_basis="estimated",budget_item="transport",auto_fixed=True,start="",end="",note="新增接驳参考预算；原交通预算不扣减，不代表实付、叫车或退票"))
    cap=sch.number(c.get("max_walk_km")) or (config.ELDER_WALK_KM_LIMIT if c.get("elder") or c.get("child") else 0)
    if cap:
        total=sum(v._park_walk_km(it) for it in nd["items"] if it.get("type")=="attraction")
        for it in nd["items"]:
            rt=it.get("route") or {}
            if rt.get("mode")=="walking":total+=sch.number(rt.get("distance_m"))/1000
            if rt.get("mode")=="transit":
                w=_number(rt.get("walking_distance_m"))
                if w is None or w<0:_reject("当天其他公交步行距离未核实，不能保证原步行上限")
                total+=w/1000
        if total>cap+1e-6:_reject(f"园内与接驳步行合计 {total:.2f} 公里超过原 {cap:g} 公里上限")
    new["map_sources"]=list(dict.fromkeys([*(new.get("map_sources") or []),leg["provider"]]))
    from . import budget_intent
    new["budget"]=tools.apply_cap(tools.summarize_cost(new["itinerary"]),budget_intent.effective_cap(c));prior=str((result.get("budget") or {}).get("route_note") or "")
    new["budget"]["route_note"]="；".join(dict.fromkeys(filter(None,(prior,"单段接驳改用实测路线；旧交通预算不扣减，新预留非已支付"))))
    delta=round(journal.overview(new)["total"]-journal.overview(result)["total"],2)
    if budget_locked and delta>0:_reject("这次切换会增加全程参考预算")
    faulty=journal.release_problems(new)
    if faulty:_reject("切换后未通过正式校验："+"；".join(faulty[:2]))
    visit_progress.preserve(result,new)
    return new,dict(from_=prev["name"],to=x["name"],old_mode=old["mode"],old_minutes=old.get("minutes") or x.get("route_minutes"),route=deepcopy(leg),earliest_depart=v.fmt_hm(boundary),latest_depart=v.fmt_hm(end-leg["minutes"]),next_start=x["start"],delta=delta,reserve=reserve,total=journal.overview(new)["total"])


def preview(result,day_no,index,mode,*,budget_locked=False,confirm_progress=False,lookup=None):
    if confirm_progress is not True:_reject("请确认尚未进行这段接驳，且可从原上一站出发")
    c,d,rows,x,prev,a,b,_,_=_context(result,day_no,index,mode)
    lookup=lookup or (lambda x,y,z,w,m:tools.plan_route(x,y,z,w,mode=m))
    try:leg=_measure(a,b,prev,mode,lookup)
    except (tools.ToolError,TypeError,ValueError,OverflowError):_reject("新的交通方式缺少可核对的路线")
    _,summary=_apply(result,day_no,index,mode,leg,bool(budget_locked))
    return dict(fingerprint=execution.fingerprint(result),day=day_no,index=index,mode=mode,leg=leg,budget_locked=bool(budget_locked),summary=summary)


def apply(result,proposal,*,confirm_progress=False):
    if confirm_progress is not True:_reject("请再次确认未从上一站启程")
    if proposal.get("fingerprint")!=execution.fingerprint(result):_reject("原件或预览依据已变化，请重新预览")
    return _apply(result,proposal["day"],proposal["index"],proposal["mode"],proposal["leg"],bool(proposal["budget_locked"]))[0]
