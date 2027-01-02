"""Source-scoped airport ground transfers for ordinary domestic flight guests.

Initial terminal catalog is the existing official Urumqi arrivals/departures
source. No rental counter, ride order or actual flight/date confirmation.
"""
from copy import deepcopy
from datetime import date
from math import ceil,isfinite
import re
from . import airport_gateway as g,validator as v,walk_evidence,active_schedule

ACTIONS=("arrival_luggage","drive_to_stay","drive_to_airport","checkin")
VENUES={"attraction","food","meal","restaurant","hotel","accommodation"}
# Operator describes the airport shuttle as linked to Line 1. The published
# 2025-10-09 operating-hours notice is historical reference, not a guarantee
# for the actual travel date. Restrict to well inside that daytime window.
RAIL_SERVICE_URL="https://www.urumqimtr.com/lcskb"
RAIL_NOTICE_URL="https://www.btzx.com.cn/web/2025/9/29/ARTI1759134383951733.html"
RAIL_LINK_URL="https://www.urumqimtr.com/newsinfo/11266213.html"
RAIL_WINDOW=(8*60+30,22*60)
RAIL_BUFFER=25  # finding stations, carrying luggage and changing trains


def transfer_mode(c):
    if not walk_evidence.car_forbidden(c):
        return "driving"
    request=str(c.get("request") or "")
    if walk_evidence.walking_only(c):
        raise g.GatewayConflict("明确仅步行限制无法用现有机场轨道交通参考满足")
    if re.search(r"不坐地铁|不乘地铁|不用地铁|禁止地铁|全程公交车|只坐公交车|仅公交车|只乘公交车",request):
        raise g.GatewayConflict("明确排除地铁的机场公交车班次证据暂未完整支持")
    return "transit"


def _station(name):
    return re.sub(r"(地铁站|站)$","",str(name or "").strip()).strip()


def _rail_chain(legs,arrival):
    """Only an unambiguous Line 1 + airport shuttle rail chain is supported.

    Reject a bus/taxi/train alternative, missing interchange or old terminal.
    The 'T4航站楼' and '国际机场北' names are documented by the operator.
    """
    if not isinstance(legs,list) or len(legs)!=2:
        return False
    if any(not isinstance(x,dict) or x.get("type") not in ("地铁线路","地铁")
           or not all(isinstance(x.get(k),str) and x[k].strip() for k in ("line","from","to")) for x in legs):
        return False
    shuttle,main=(legs if arrival else legs[::-1])
    if "机场捷运" not in shuttle["line"] or not re.search(r"(?:地铁|轨道交通)?1号线",main["line"]):
        return False
    north={"国际机场北","T4航站楼"}
    interchange="国际机场"
    if arrival:
        return (_station(shuttle["from"]) in north and _station(shuttle["to"])==interchange
                and _station(main["from"])==interchange and _station(main["to"]) not in north|{interchange})
    return (_station(shuttle["to"]) in north and _station(shuttle["from"])==interchange
            and _station(main["to"])==interchange and _station(main["from"]) not in north|{interchange})


def _rail_slot_ok(start,end):
    return RAIL_WINDOW[0]<=start<end<=RAIL_WINDOW[1]


def required(plan,c):
    mode=(plan.get("long_haul") or {}).get("mode") or c.get("transport_mode")
    return bool(c.get("_passenger_gateway_v1") and mode=="flight" and not c.get("local_self_drive") and str(c.get("city") or "").removesuffix("市") in g.TERMINALS)


def _number(value):
    try:n=float(value);return n if isfinite(n) and not isinstance(value,bool) else None
    except (TypeError,ValueError):return None


def _route(a,b,measure,people,mode="driving",arrival=True):
    result=measure(g._point(a),g._point(b))
    if not isinstance(result,dict):raise g.GatewayConflict("机场接驳缺少真实国内地图路线")
    if mode=="transit" and result.get("success") is True and result.get("map_provider")=="amap" and result.get("mode")=="transit" and result.get("estimated") is False:
        # No second network request: the same exact map response can contain
        # several routes. If the first is incomplete, accept only a compact,
        # successfully parsed pure-rail candidate with all independent evidence.
        def admissible(candidate):
            walk=walk_evidence.meters(candidate);fare=_number(candidate.get("transit_measured_fare_yuan"))
            dist=_number(candidate.get("distance_m"));secs=_number(candidate.get("duration_sec"))
            return (candidate.get("success") is True and candidate.get("mode")=="transit" and candidate.get("estimated") is False
                    and candidate.get("map_provider")=="amap" and candidate.get("transit_booking_risk") is False
                    and _rail_chain(candidate.get("transit_rail_legs"),arrival) and walk is not None
                    and fare is not None and fare>0 and dist is not None and dist>0 and secs is not None and secs>0)
        options=result.get("transit_rail_alternatives")
        if not admissible(result) and isinstance(options,list):
            for position,candidate in enumerate(options[:4],start=1):
                if not isinstance(candidate,dict):continue
                option=dict(candidate,map_provider=result["map_provider"])
                if admissible(option):
                    result=dict(option,selected_rail_alternative=True)
                    break
    distance=_number(result.get("distance_m"));secs=_number(result.get("duration_sec"))
    if not result.get("success") or result.get("estimated") or result.get("mode")!=mode or result.get("map_provider") not in ("amap","tencent") or distance is None or distance<=0 or secs is None or secs<=0:
        raise g.GatewayConflict("机场接驳缺少真实国内地图路线及交通预算参考")
    common=dict(origin={k:a.get(k) for k in ("name","lng","lat","address")},destination={k:b.get(k) for k in ("name","lng","lat","address")},provider=result["map_provider"],mode=mode,distance_m=round(distance),minutes=ceil(secs/60),queried_at=date.today().isoformat())
    if mode=="transit":
        fare=_number(result.get("transit_measured_fare_yuan"));walk=walk_evidence.meters(result)
        if result.get("map_provider")!="amap" or result.get("transit_booking_risk") is not False or not _rail_chain(result.get("transit_rail_legs"),arrival):
            raise g.GatewayConflict("机场地铁接驳缺少高德明确的机场捷运/1号线换乘证据，不能以出租或公交车替代")
        if walk is None:
            raise g.GatewayConflict("机场地铁换乘中存在未返回实际步行距离的路段，不能按零计算；请选择可核实的接驳")
        if fare is None or fare<=0:
            raise g.GatewayConflict("机场地铁接驳缺少实际参考票价，不能以通用估价替代")
        return dict(**common,buffer_minutes=RAIL_BUFFER,reference_fare=round(fare,2),passengers=people,group_reserve=round(fare*people,2),walking_distance_m=round(walk),rail_legs=deepcopy(result["transit_rail_legs"]),rail_service_url=RAIL_SERVICE_URL,rail_notice_url=RAIL_NOTICE_URL,rail_link_url=RAIL_LINK_URL,selected_rail_alternative=result.get("selected_rail_alternative") is True,source="高德轨道交通与公开运营参考 / 非实际购票或确认班次")
    fare=_number(result.get("cost_yuan"))
    if fare is None or fare<=0:raise g.GatewayConflict("机场驾车接驳缺少实际交通预算参考")
    cars=ceil(people/4)
    return dict(**common,buffer_minutes=g.POSITION_BUFFER_MIN,reference_fare=round(fare,2),vehicles=cars,group_reserve=round(fare*cars,2),source="国内地图路线参考 / 非实际叫车报价")


def _movement(action,start,route):
    end=start+route["minutes"]+route["buffer_minutes"]
    name="机场到首站 · 城市接驳" if action=="drive_to_stay" else "末站或住宿到机场 · 城市接驳"
    mode=route["mode"]
    if mode=="transit":
        if not _rail_slot_ok(start,end):
            raise g.GatewayConflict("机场轨道交通接驳超出保守日间参考范围，缺少可核实的班次保证")
        moves=" → ".join(f"{x['line']}（{x['from']}至{x['to']}）" for x in route["rail_legs"])
        if route.get("selected_rail_alternative"):moves="同一次高德查询的完整备用路线："+moves
        detail=(f"{route['origin']['name']} → {route['destination']['name']}；{moves}；高德约 {route['distance_m']/1000:.1f} 公里 / {route['minutes']} 分钟，接驳步行约 {route['walking_distance_m']} 米；"
                f"额外留出 {route['buffer_minutes']} 分钟找站、携行李与换乘；{route['passengers']}人参考票价预留 ¥{route['group_reserve']:g}。按公开运营资料保守安排日间路线，非已查询指定日期班次或已购票；出行当天查运营方。")
        item=g._slot(action,name,start,end,detail,gateway_route=route,venue_url=RAIL_SERVICE_URL)
    else:
        detail=(f"{route['origin']['name']} → {route['destination']['name']}；国内地图约 {route['distance_m']/1000:.1f} 公里 / {route['minutes']} 分钟，"
                f"额外留出 {route['buffer_minutes']} 分钟寻找乘车点；参考地面交通预留 ¥{route['group_reserve']:g}（{route['vehicles']}辆普通车辆预算）。实际乘车点、路线、价格与车型以本人选择为准，不代叫车。")
        item=g._slot(action,name,start,end,detail,gateway_route=route)
    item.update(transport=mode,cost=route["group_reserve"],cost_basis="estimated",budget_item="transport")
    return item,end


def _boundary_items(plan):
    days=plan.get("days") or []
    if len(days)<2:raise g.GatewayConflict("同日往返缺少足够的独立机场接驳规划范围")
    go,back=g._leg(plan,"outbound"),g._leg(plan,"inbound")
    first=[i for i in days[0].get("items") or [] if i.get("type") in VENUES and not i.get("long_haul")]
    if not first:raise g.GatewayConflict("抵达日缺少已核实的实际市内首站")
    first_stop=min(first,key=lambda x:g._clock(x["start"]))
    final=[i for i in days[-1].get("items") or [] if i.get("type") in VENUES and not i.get("long_haul")]
    if final:last_stop=max(final,key=lambda x:g._clock(x["end"]))
    else:
        hotels=[i for i in days[-2].get("items") or [] if i.get("type") in ("hotel","accommodation")]
        if not hotels:raise g.GatewayConflict("返程日缺少实际出发地点或前夜住宿")
        last_stop=hotels[-1]
    return days,go,back,first_stop,last_stop


def _dedupe_departure_meals(day,c,departure):
    """Keep one usable venue per meal on a flight day, preserving fixed choices."""
    items=day.get("items") or []
    groups={}
    for item in items:
        if item.get("type") not in ("food","meal","restaurant") or not item.get("start") or not item.get("end"):
            continue
        note=str(item.get("note") or "")
        start=g._clock(item["start"])
        period=("breakfast" if "早餐" in note else "lunch" if "午餐" in note else
                "dinner" if "晚餐" in note else "breakfast" if start<660 else
                "lunch" if start<960 else "dinner")
        groups.setdefault(period,[]).append(item)
    removed=set()
    for group in groups.values():
        if len(group)<2:continue
        fixed=[x for x in group if any(x.get(k) for k in ("locked","reserved","needs_booking"))
               or v.required_place(x,c)]
        if fixed:
            keep={id(x) for x in fixed}
        else:
            def rank(item):
                a,b=g._clock(item["start"]),g._clock(item["end"])
                windows=v.opening_windows(str(item.get("open_time") or ""))
                hours_ok=not windows or any(lo<=a and b<=hi for lo,hi in windows)
                in_time=b<=departure-180
                return (hours_ok and in_time, in_time, hours_ok, bool(windows), b)
            keep={id(max(group,key=rank))}
        removed.update(id(x) for x in group if id(x) not in keep)
    if removed:
        day["items"]=[x for x in items if id(x) not in removed]
    return len(removed)


def install(plan,c,measure,terminal=None):
    if not required(plan,c):return deepcopy(plan)
    mode=transfer_mode(c)
    if plan.get("airport_gateway"):
        faults=audit(plan,c)
        if faults:raise g.GatewayConflict(faults[0])
        return deepcopy(plan)
    evidence=terminal or g.resolve_terminal(c)
    if not g._terminal_ok(evidence,c):raise g.GatewayConflict("目标机场现役航站区官方与国内地图证据不完整")
    out=deepcopy(plan)
    back=g._leg(out,"inbound")
    if _dedupe_departure_meals(out["days"][-1],c,g._clock(back["start"])):
        out["tips"]=list(out.get("tips") or [])+["返程日已精简重复餐次，保留符合营业时段的一家餐厅。"]
    days,go,back,first_stop,last_stop=_boundary_items(out)
    if any(x.get("gateway_action") for d in days for x in d.get("items") or []):raise g.GatewayConflict("已有部分机场操作，不能重复编排")
    if any(x.get("long_haul_mode")!="flight" or x.get("transport")!="flight" for x in (go,back)):raise g.GatewayConflict("未取得一致的去返程飞机参考")
    # Existing historic fare/market reference must be independently sourced,
    # not an ordinary distance-only estimate dressed up as a flight.
    if any(x.get("price_pending") or not x.get("price_url") or not x.get("schedule_url") for x in (go,back)):raise g.GatewayConflict("飞机参考价格或班次来源不完整，不能猜测落地时间")
    people=max(1,int(c.get("people") or 1));arrive=g._clock(go["end"]);depart=g._clock(back["start"])
    incoming=_route(evidence["arrival"],first_stop,measure,people,mode,True);outgoing=_route(last_stop,evidence["departure"],measure,people,mode,False)
    bag_end=arrive+g.LUGGAGE_MIN;bag=g._slot("arrival_luggage","落地、行李提取（参考）",arrive,bag_end,"预留35分钟取行李；不承诺实际落地或行李到达时间。",venue_url=evidence["terminal_url"])
    movement,end=_movement("drive_to_stay",bag_end,incoming)
    original=[i for i in days[0].get("items") or [] if i is not go]
    incoming_overlap=any(i.get("start") and g._clock(i["start"])<end for i in original)
    first_stop["transport"]="none";days[0]["items"]=[go,bag,movement]+original
    other=[i for i in days[-1].get("items") or [] if i is not back];timed=[i for i in other if i.get("start") and i.get("end")];account=[i for i in other if not (i.get("start") and i.get("end"))]
    check_start=depart-g.CHECKIN_BUFFER_MIN;drive_start=check_start-outgoing["minutes"]-outgoing["buffer_minutes"]
    # A flexible departure-day meal may finish earlier within its original
    # eating window. Keep its start, venue and a full hour; never move it to
    # an unverified opening hour or shorten a reservation.
    if (last_stop.get("type") in ("food","meal","restaurant")
            and not any(last_stop.get(k) for k in ("locked","reserved","needs_booking"))
            and g._clock(last_stop["start"])+60<=drive_start<g._clock(last_stop["end"])):
        last_stop["end"]=v.fmt_hm(drive_start)
        last_stop["note"]=" · ".join(filter(None,(last_stop.get("note"),"返程日按实测机场接驳时间结束用餐")))
    for rest in timed:
        if (rest.get("type") != "rest" or rest.get("locked") or rest.get("reserved")
                or g._clock(rest["end"]) <= drive_start):
            continue
        duration=g._clock(rest["end"])-g._clock(rest["start"])
        new_start=drive_start-duration
        if (duration>0 and 690<=new_start<=g._clock(rest["start"])
                and all(other is rest or g._clock(other["end"])<=new_start
                        or g._clock(other["start"])>=drive_start for other in timed)):
            rest.update(start=v.fmt_hm(new_start),end=v.fmt_hm(drive_start))
            rest["note"]=" · ".join(filter(None,(rest.get("note"),"返程日提前休息，保留原时长并留足进机场时间")))
    outgoing_overlap=any(g._clock(i["end"])>drive_start for i in timed)
    movement,arrival_airport=_movement("drive_to_airport",drive_start,outgoing)
    check=g._slot("checkin","值机、安检、候机（参考）",arrival_airport,depart-g.GATE_BUFFER_MIN,"国内航班按起飞前至少120分钟到航站楼、提前30分钟至登机口附近准备；实际时刻及航司要求以出票后确认。",venue_url=evidence["checkin_url"])
    days[-1]["items"]=sorted(timed,key=lambda x:g._clock(x["start"]))+[movement,check,back]+account
    go["activity_buffer_after"]=0;back["activity_buffer_before"]=0
    out["airport_gateway"]={**evidence,"passenger_reference":True}
    if incoming_overlap or outgoing_overlap:
        # Fix only source-verifiable flexible times through the existing atomic
        # hard-constraint solver. Hotels/transport/reservations stay fixed.
        if active_schedule.limit_minutes(c):
            active_schedule.repair(out,c)
        faults=audit(out,c)
        if faults:raise g.GatewayConflict("落地行李与实测接驳后赶不上已选首日安排" if incoming_overlap else "保留原末日安排后，实测机场接驳与值机缓冲不足")
    faults=audit(out,c)
    if faults:raise g.GatewayConflict(faults[0])
    return out


def audit(plan,c):
    if not required(plan,c):return []
    try:
        evidence=plan.get("airport_gateway")
        if not g._terminal_ok(evidence,c) or evidence.get("passenger_reference") is not True:raise g.GatewayConflict("缺少普通旅客真实航站区及双向接驳参考")
        days,go,back,first,last=_boundary_items(plan);rows={}
        mode=transfer_mode(c)
        if any(x.get("price_pending") or x.get("long_haul_mode")!="flight" or x.get("transport")!="flight" or not x.get("price_url") or not x.get("schedule_url") for x in (go,back)):raise g.GatewayConflict("飞机参考价格或班次来源不完整")
        for d in days:
            for x in d.get("items") or []:
                if x.get("gateway_action"):rows.setdefault(x["gateway_action"],[]).append((d["day"],x))
        if set(rows)!=set(ACTIONS) or any(len(rows[k])!=1 for k in ACTIONS):raise g.GatewayConflict("普通旅客落地、双向机场接驳及值机参考未完整列出")
        bag,move,ret,check=[rows[k][0][1] for k in ACTIONS]
        if any(rows[k][0][0]!=1 for k in ACTIONS[:2]) or any(rows[k][0][0]!=len(days) for k in ACTIONS[2:]):raise g.GatewayConflict("机场转场与去返程日期不一致")
        if g._clock(bag["start"])<g._clock(go["end"]) or g._clock(bag["end"])-g._clock(bag["start"])<g.LUGGAGE_MIN or g._clock(move["start"])<g._clock(bag["end"]) or g._clock(move["end"])>g._clock(first["start"]):raise g.GatewayConflict("落地、行李、接驳与首站时序不足")
        if g._clock(ret["end"])>g._clock(check["start"]) or g._clock(back["start"])-g._clock(check["start"])<g.CHECKIN_BUFFER_MIN or g._clock(back["start"])-g._clock(check["end"])<g.GATE_BUFFER_MIN:raise g.GatewayConflict("返程机场接驳与值机安检参考不足")
        if any(x.get("start") and x is not go and not x.get("gateway_action") and g._clock(x["start"])<g._clock(move["end"]) for x in days[0]["items"]):raise g.GatewayConflict("首日安排与机场进城接驳重叠")
        if any(x.get("end") and x is not back and not x.get("gateway_action") and g._clock(x["end"])>g._clock(ret["start"]) for x in days[-1]["items"]):raise g.GatewayConflict("末日安排与返程机场接驳重叠")
        for x,a,b,arrival in ((move,evidence["arrival"],first,True),(ret,last,evidence["departure"],False)):
            route=x.get("gateway_route") or {};fare=_number(route.get("reference_fare"));reserve=_number(route.get("group_reserve"));distance=_number(route.get("distance_m"));minutes=_number(route.get("minutes"));buffer=_number(route.get("buffer_minutes"))
            people=max(1,int(c.get("people") or 1))
            if route.get("provider") not in ("amap","tencent") or route.get("mode")!=mode or x.get("transport")!=mode or any(z is None or z<=0 for z in (fare,reserve,distance,minutes,buffer)) or abs((_number(x.get("cost")) or 0)-reserve)>.011 or x.get("cost_basis")!="estimated" or g._point(route.get("origin") or {})!=g._point(a) or g._point(route.get("destination") or {})!=g._point(b) or route["origin"].get("name")!=a.get("name") or route["destination"].get("name")!=b.get("name") or g._clock(x["end"])-g._clock(x["start"])<minutes+buffer:
                raise g.GatewayConflict("机场接驳缺少匹配原件的实际路线、交通参考预算或缓冲")
            if mode=="transit":
                if (route.get("provider")!="amap" or type(route.get("passengers")) is not int or route["passengers"]!=people or abs(reserve-fare*people)>.011 or buffer<RAIL_BUFFER
                    or walk_evidence.meters(route) is None or not _rail_chain(route.get("rail_legs"),arrival)
                    or not _rail_slot_ok(g._clock(x["start"]),g._clock(x["end"]))
                    or x.get("venue_url")!=RAIL_SERVICE_URL
                    or (route.get("rail_service_url"),route.get("rail_notice_url"),route.get("rail_link_url"))!=(RAIL_SERVICE_URL,RAIL_NOTICE_URL,RAIL_LINK_URL)):
                    raise g.GatewayConflict("机场轨道交通参考票价、步行、换乘或运营时段证据不完整")
            else:
                cars=route.get("vehicles")
                if buffer<g.POSITION_BUFFER_MIN or type(cars) is not int or cars!=ceil(people/4) or abs(reserve-fare*cars)>.011:
                    raise g.GatewayConflict("机场接驳车辆参考预算或缓冲不完整")
            date.fromisoformat(str(route.get("queried_at") or ""))
        cap=float(c.get("max_daily_hours") or 0)*60
        if cap:
            first_end=max(g._clock(i["end"]) for i in days[0]["items"] if i.get("end") and not i.get("long_haul"))
            last_start=min(g._clock(i["start"]) for i in days[-1]["items"] if i.get("start") and not i.get("long_haul"))
            if first_end-g._clock(bag["start"])>cap or g._clock(check["end"])-last_start>cap:raise g.GatewayConflict("机场接驳和候机后超出明确单日活动时长上限")
        if any(x.get("reserved") for group in rows.values() for _,x in group):raise g.GatewayConflict("地面交通与值机是参考安排，不代表预约")
    except (g.GatewayConflict,ValueError,TypeError,KeyError,IndexError) as exc:return [str(exc) or "普通旅客机场接驳资料不完整"]
    return []
