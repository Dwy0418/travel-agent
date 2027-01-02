"""Measured airport gateway planning for a flight + local rental-car itinerary.

A verified terminal-area reference is NOT a rental supplier's counter or booking.
Time windows are conservative planning reservations, not operator processing times.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from math import ceil, isfinite
from . import validator as v

LUGGAGE_MIN=35
PICKUP_MIN=60
RETURN_MIN=60
POSITION_BUFFER_MIN=15
CHECKIN_BUFFER_MIN=120
GATE_BUFFER_MIN=30
ACTIONS=("arrival_luggage","pickup","drive_to_stay","drive_to_airport","return","checkin")
# This is an airport evidence catalog, not a road-trip preset. All route endpoints
# are obtained from actual map responses; the official source identifies the active terminal.
TERMINALS={
    "乌鲁木齐":dict(
        query="乌鲁木齐天山国际机场北航站楼",
        arrival_name="乌鲁木齐天山国际机场北航站楼(国内到达)",
        departure_name="乌鲁木齐天山国际机场北航站楼(国内出发)",
        terminal_url="https://m.airchina.com.cn/c/invoke/bdgl/urc%40pgzhcn",
        move_url="https://globalpage.shenzhenair.com/zhair/cms/static/pages/wcm/static-news/Detail/25-04-07/25-04-07_zh?language_id=105",
        checkin_url="https://globalpage.shenzhenair.com/zhair/cms/static/pages/wcm/static-navigation/Itinerary/BoadingServices/CheckInInstructions/CheckInInstructions_zh?language_id=105",
    )
}


class GatewayConflict(ValueError):
    pass


def required(plan,c):
    mode=(plan.get("long_haul") or {}).get("mode") or c.get("transport_mode")
    rented=c.get("rental_daily_cap") or any(it.get("roadtrip_rental") for d in plan.get("days") or [] for it in d.get("items") or [])
    return bool(c.get("local_self_drive") and mode=="flight" and rented)


def _terminal_type(p):
    kind=str(p.get("type") or "")
    return "机场" in kind and not any(word in kind for word in ("停车场","餐饮","商铺")) and "暂停营业" not in str(p.get("name") or "")


def _cached_terminal(c):
    from . import store
    city=str(c.get("city") or "").removesuffix("市")
    saved=store._read("airport_gateway_terminals.json").get(city)
    return deepcopy(saved) if isinstance(saved,dict) and saved.get("queried_at")==date.today().isoformat() and _terminal_ok(saved,c) else None


def remember_terminal(c,evidence):
    from . import store
    if not _terminal_ok(evidence,c) or evidence.get("queried_at")!=date.today().isoformat():return False
    city=str(c.get("city") or "").removesuffix("市")
    cache=store._read("airport_gateway_terminals.json")
    cache[city]=deepcopy(evidence)
    return store._write("airport_gateway_terminals.json",cache)[0]


def _domestic_measured(result):
    if not isinstance(result,dict) or not result.get("success") or result.get("estimated") or result.get("map_provider") not in ("amap","tencent"):return False
    try:
        meters=float(result.get("distance_m"));seconds=float(result.get("duration_sec"))
        return isfinite(meters) and isfinite(seconds) and meters>0 and seconds>0
    except (TypeError,ValueError):return False


def _route_key(a,b):
    import json
    return json.dumps([list(a),list(b),"driving"],separators=(",",":"))


def remember_measured_route(a,b,result):
    """Persist only an actual successful domestic provider response, exact endpoints and date."""
    from . import store
    if not _domestic_measured(result) or not any(x.get("ok") and x.get("provider")==result.get("map_provider") for x in result.get("map_attempts") or [] if isinstance(x,dict)):
        return False
    today=date.today().isoformat()
    rows=store._read("airport_gateway_routes.json").get("routes") or {}
    if not isinstance(rows,dict):rows={}
    rows={k:v for k,v in rows.items() if isinstance(v,dict) and v.get("gateway_reference_date")==today}
    record={k:result.get(k) for k in ("success","map_provider","distance_m","duration_sec","mode","cost_yuan","estimated","cost_estimated")}
    record.update(gateway_reference_date=today,map_attempts=[{"provider":result["map_provider"],"ok":True}])
    key=_route_key(a,b);rows.pop(key,None);rows[key]=record
    return store._write("airport_gateway_routes.json",{"routes":dict(list(rows.items())[-32:])})[0]


def measure_domestic(a,b,query,*,require_fare=False):
    """Use verified same-day exact map reference or at most one direct domestic retry."""
    from . import store,config,tools
    def usable(row):
        if not _domestic_measured(row):return False
        if not require_fare:return True
        try:
            fare=float(row.get("cost_yuan"))
            return isfinite(fare) and fare>0
        except (TypeError,ValueError):return False
    routes=store._read("airport_gateway_routes.json").get("routes") or {}
    cached=routes.get(_route_key(a,b)) if isinstance(routes,dict) else None
    if isinstance(cached,dict) and cached.get("gateway_reference_date")==date.today().isoformat() and usable(cached) and any(x.get("ok") and x.get("provider")==cached.get("map_provider") for x in cached.get("map_attempts") or [] if isinstance(x,dict)):
        return dict(cached,cached_reference=True)
    result=query(a,b)
    if usable(result):
        remember_measured_route(a,b,result)
        return result
    # Normal map fallback may produce a real global route, but the gateway
    # itinerary explicitly requires a domestic measured reference.
    provider=next((p for p in config.map_candidates(overseas=False) if p in ("amap","tencent")),None)
    if not provider:return result
    try:
        retry=tools._route_by_provider(provider,*a,*b,"driving",False)
        if retry.get("success") and not tools._route_anomaly("driving",retry.get("distance_m"),retry.get("duration_sec"),False,True):
            retry=dict(retry,map_provider=provider,map_attempts=[{"provider":provider,"ok":True}])
            if usable(retry):
                remember_measured_route(a,b,retry)
                return retry
    except Exception:
        pass
    return result


def resolve_terminal(c,search=None):
    """Identify actual domestic arrivals/departures, not old terminals/gates/shops."""
    from . import tools
    city=str(c.get("city") or "").removesuffix("市")
    fact=TERMINALS.get(city)
    if not fact:
        raise GatewayConflict("目标机场缺少已核实的在用航站区及出发/到达地点证据")
    if search is None:
        cached=_cached_terminal(c)
        if cached:return cached
    result=(search or tools.search_poi)(c["city"],fact["query"],8)
    provider=result.get("map_provider")
    if not result.get("success") or provider not in ("amap","tencent"):
        raise GatewayConflict("未取得国内地图可核对的现役机场航站区")
    found={}
    for part in ("arrival","departure"):
        name=fact[part+"_name"]
        p=next((p for p in result.get("pois") or [] if p.get("name")==name
                and _terminal_type(p) and p.get("lng") is not None and p.get("lat") is not None),None)
        if not p:
            raise GatewayConflict("现役机场出发/到达区未在地图精确匹配："+name)
        found[part]=dict(name=p["name"],lng=p["lng"],lat=p["lat"],address=p.get("address") or "",
                         provider=provider,coordinate_system="GCJ-02",type=p["type"])
    evidence=dict(**found,terminal_url=fact["terminal_url"],move_url=fact["move_url"],checkin_url=fact["checkin_url"],queried_at=date.today().isoformat(),reference_terminal=True)
    if search is None:remember_terminal(c,evidence)
    return evidence


def _point(item):
    a,b=item.get("lng"),item.get("lat")
    try:
        a,b=float(a),float(b)
        if isfinite(a) and isfinite(b) and -180<=a<=180 and -90<=b<=90:return (a,b)
    except (TypeError,ValueError):
        pass
    raise GatewayConflict("实际机场或酒店/餐厅缺少坐标")


def _clock(value):
    t=v.parse_hm(value)
    if t is None or not 0<=t<1440:raise GatewayConflict("参考航班或网关安排没有同日有效时刻")
    return t


def _leg(plan,direction):
    rows=[it for d in plan.get("days") or [] for it in d.get("items") or [] if it.get("long_haul")==direction]
    if len(rows)!=1:raise GatewayConflict("缺少唯一的去返程飞机参考时段")
    return rows[0]


def _measure(a,b,measure):
    result=measure(_point(a),_point(b))
    if not isinstance(result,dict) or not result.get("success") or result.get("estimated") or result.get("map_provider") not in ("amap","tencent"):
        raise GatewayConflict("机场参考接驳未取得有效的国内地图驾车路线")
    try:
        secs=float(result.get("duration_sec"));distance=float(result.get("distance_m"))
        if not isfinite(secs) or not isfinite(distance) or secs<=0 or distance<=0:raise ValueError
    except (TypeError,ValueError):raise GatewayConflict("机场参考驾车距离或时长无效")
    return dict(origin={k:a.get(k) for k in ("name","lng","lat")},destination={k:b.get(k) for k in ("name","lng","lat")},
                provider=result["map_provider"],distance_m=round(distance),minutes=ceil(secs/60),buffer_minutes=POSITION_BUFFER_MIN,
                source="国内地图路线参考",queried_at=result.get("gateway_reference_date") or date.today().isoformat(),cached_reference=bool(result.get("cached_reference")))


def _slot(action,name,start,end,note,**extra):
    if not 0<=start<end<1440:raise GatewayConflict("机场取还车参考安排跨日或时间不足")
    return dict(type="transport",name=name,start=v.fmt_hm(start),end=v.fmt_hm(end),transport="none",
                cost=0,cost_basis="free",gateway_action=action,note=note,**extra)


def _movement(action,start,route,destination):
    end=start+route["minutes"]+route["buffer_minutes"]
    provider={"amap":"高德","tencent":"腾讯地图"}.get(route.get("provider"),"国内地图")
    note=(f"{route['origin']['name']} → {destination}；{provider}路线参考 {route['distance_m']/1000:.1f} 公里、{route['minutes']} 分钟；"
          f"另预留 {route['buffer_minutes']} 分钟找车或航站区接驳。实际租车地点按确认订单重查路线。"
          "车费为既有每公里约1元的燃油/路桥规划口径，不是出租车报价。")
    item=_slot(action,"机场至首站 · 驾车接驳" if action=="drive_to_stay" else "住宿至机场 · 驾车接驳",start,end,note,gateway_route=route)
    item.update(transport="driving",cost=round(route["distance_m"]/1000,1),cost_basis="estimated")
    return item,end


def _terminal_ok(evidence,c):
    if not isinstance(evidence,dict) or not evidence.get("reference_terminal") or not all(str(evidence.get(k) or "").startswith("https://") for k in ("terminal_url","checkin_url","move_url")):
        return False
    fact=TERMINALS.get(str(c.get("city") or "").removesuffix("市"))
    if not fact or any(evidence.get(key)!=fact.get(key) for key in ("terminal_url","move_url","checkin_url")):return False
    parts=[evidence.get("arrival"),evidence.get("departure")]
    if any(not isinstance(part,dict) or part.get("name")!=fact[key+"_name"] for part,key in zip(parts,("arrival","departure"))):return False
    try:
        date.fromisoformat(str(evidence.get("queried_at") or ""))
        return all(isinstance(p,dict) and p.get("provider") in ("amap","tencent")
                   and _terminal_type(p) and p.get("name") and _point(p)
                   for p in parts)
    except (GatewayConflict,ValueError,TypeError):return False


def install(plan,c,measure,terminal=None):
    """Return a checked new itinerary; never mutate a valid prior plan."""
    if not required(plan,c):return deepcopy(plan)
    if plan.get("airport_gateway"):
        faults=audit(plan,c)
        if faults:raise GatewayConflict("已有机场网关不完整，需原Agent重排："+faults[0])
        return deepcopy(plan)
    evidence=terminal or resolve_terminal(c)
    if not _terminal_ok(evidence,c):raise GatewayConflict("机场航站区来源不完整")
    out=deepcopy(plan);days=out.get("days") or []
    if len(days)<2:raise GatewayConflict("当地飞抵租车环线没有可安排的前夜住宿")
    go,back=_leg(out,"outbound"),_leg(out,"inbound")
    first,last=days[0],days[-1]
    arrive=_clock(go["end"]);depart=_clock(back["start"])
    if any(i.get("gateway_action") for d in days for i in d.get("items") or []):
        raise GatewayConflict("机场操作记录不完整，请重排以避免重复")
    first_stops=[i for i in first.get("items") or [] if i.get("type") in ("attraction","food","meal","restaurant","hotel","accommodation") and not i.get("long_haul")]
    if not first_stops:raise GatewayConflict("到达日缺少可测的实际第一站")
    first_stop=min(first_stops,key=lambda i:_clock(i["start"]))
    hotels=[i for i in days[-2].get("items") or [] if i.get("type") in ("hotel","accommodation")]
    if not hotels:raise GatewayConflict("返程前一晚缺少准确酒店地点")
    last_hotel=hotels[-1]
    airport_refs=[i for i in last.get("items") or [] if i.get("roadtrip_anchor") and "机场" in str(i.get("name") or "")]
    if len(airport_refs)>1:raise GatewayConflict("返程有多个机场锚点")
    old_anchor=airport_refs[0] if airport_refs else None
    if old_anchor and ((old_anchor.get("route") or {}).get("provider") or old_anchor.get("route_minutes")):
        raise GatewayConflict("已有机场接驳路线或计费，请在正式Agent清除旧接驳后重测")
    stay_route=_measure(evidence["arrival"],first_stop,measure)
    return_route=_measure(last_hotel,evidence["departure"],measure)
    bag_end=arrive+LUGGAGE_MIN; pickup_end=bag_end+PICKUP_MIN
    bag=_slot("arrival_luggage","落地与行李提取（参考）",arrive,bag_end,
              "按真实航班核对国内到达区，预留35分钟取行李；不是行李到达承诺。",venue_url=evidence["terminal_url"])
    pickup=_slot("pickup",evidence["arrival"]["name"]+" · 取车验车",bag_end,pickup_end,
                 "预留60分钟办理签约、验车、检查保险；实际租车门店及交接点以确认订单为准，尚未代订。",venue_url=evidence["terminal_url"])
    drive,arrival_end=_movement("drive_to_stay",pickup_end,stay_route,first_stop["name"])
    original=[i for i in first.get("items") or [] if i is not go and not i.get("long_haul")]
    if any(i.get("start") and _clock(i["start"])<arrival_end for i in original):
        raise GatewayConflict("参考航班落地、取车和实际机场接驳挤占已选首日安排")
    first_stop["transport"]="none" # this actual movement has its own timed route row
    first["items"]=[go,bag,pickup,drive]+original
    other=[i for i in last.get("items") or [] if i is not back and not i.get("long_haul") and i is not old_anchor]
    timed=[i for i in other if i.get("start") or i.get("end")]
    if any(i.get("type")!="rest" or i.get("locked") or i.get("reserved") for i in timed):
        raise GatewayConflict("末日另有固定安排，不能自动替换其时间")
    rest_duration=sum(_clock(i["end"])-_clock(i["start"]) for i in timed)
    desired=_clock(old_anchor["start"]) if old_anchor and old_anchor.get("start") else depart-CHECKIN_BUFFER_MIN-RETURN_MIN-rest_duration
    arrival_airport=min(desired,depart-CHECKIN_BUFFER_MIN-RETURN_MIN-rest_duration)
    drive_start=arrival_airport-return_route["minutes"]-POSITION_BUFFER_MIN
    go_airport,return_start=_movement("drive_to_airport",drive_start,return_route,evidence["departure"]["name"])
    drop_end=return_start+RETURN_MIN
    drop=_slot("return",evidence["departure"]["name"]+" · 还车验车",return_start,drop_end,
               "预留60分钟结算、验车与前往航站楼；实际还车门店与交接地点以订单为准。",venue_url=evidence["terminal_url"])
    cursor=drop_end
    for item in sorted(timed,key=lambda i:_clock(i["start"])):
        duration=_clock(item["end"])-_clock(item["start"])
        if duration<=0:raise GatewayConflict("末日原餐休时长不完整")
        item.update(start=v.fmt_hm(cursor),end=v.fmt_hm(cursor+duration));cursor+=duration
    if cursor>depart-CHECKIN_BUFFER_MIN:raise GatewayConflict("还车和正餐后不足120分钟办理值机与安检")
    check=_slot("checkin","值机、安检、候机（参考）",cursor,depart-GATE_BUFFER_MIN,
                 "国内航班按起飞前至少120分钟进入航站楼规划，提前30分钟在登机口附近等候；实际航司截止时限及航站楼以出票确认。",venue_url=evidence["checkin_url"])
    last["items"]=[go_airport,drop]+sorted(timed,key=lambda i:_clock(i["start"]))+[check,back]+[i for i in other if not i.get("start") and not i.get("end")]
    out["airport_gateway"]=evidence
    for leg in (go,back):
        leg.update(long_haul_mode="flight",transport="flight")
    faults=audit(out,c)
    if faults:raise GatewayConflict(faults[0])
    return out


def audit(plan,c):
    if not required(plan,c):return []
    evidence=plan.get("airport_gateway")
    if not _terminal_ok(evidence,c):return ["租车自驾的飞机去返程缺少已核实机场航站区和取还车时间表"]
    rows={}
    for d in plan.get("days") or []:
        for i in d.get("items") or []:
            action=i.get("gateway_action")
            if action:rows.setdefault(action,[]).append((d.get("day"),i))
    if any(len(rows.get(a,[]))!=1 for a in ACTIONS):return ["机场取行李、取车、双向实际接驳、还车或值机预留未完整列出"]
    try:
        n=len(plan["days"]);go,back=_leg(plan,"outbound"),_leg(plan,"inbound")
        bag,pick,drive,ret,drop,check=[rows[k][0][1] for k in ACTIONS]
        if any(leg.get("long_haul_mode")!="flight" or leg.get("transport")!="flight" for leg in (go,back)):
            raise GatewayConflict("飞机去返程交通方式标签不一致")
        if any(rows[k][0][0] not in (1,) for k in ACTIONS[:3]) or any(rows[k][0][0]!=n for k in ACTIONS[3:]):
            raise GatewayConflict("机场取还车流程未分别安排在抵达日和返程日")
        def interval(item):return _clock(item["start"]),_clock(item["end"])
        gb,ge=interval(go);bb,be=interval(bag);pb,pe=interval(pick);db,de=interval(drive)
        rb,re=interval(ret);cb,ce=interval(drop);sb,se=interval(check);fb,fe=interval(back)
        if not ge<=bb<be<=pb<pe<=db<de or be-bb<LUGGAGE_MIN or pe-pb<PICKUP_MIN:
            raise GatewayConflict("落地取行李、取车或接驳的参考时序/缓冲不足")
        if not rb<re<=cb<ce<=sb<se<fb or ce-cb<RETURN_MIN or fb-sb<CHECKIN_BUFFER_MIN or fb-se<GATE_BUFFER_MIN:
            raise GatewayConflict("还车、值机、安检或登机参考缓冲不足")
        first_stops=[i for i in plan["days"][0]["items"] if i.get("type") in ("attraction","food","meal","restaurant","hotel","accommodation")]
        hotel=[i for i in plan["days"][-2]["items"] if i.get("type") in ("hotel","accommodation")]
        if not first_stops or not hotel:raise GatewayConflict("网关接驳缺少真实首站或前夜酒店")
        first_stop=min(first_stops,key=lambda i:_clock(i["start"]))
        if de>_clock(first_stop["start"]):raise GatewayConflict("取车后实测接驳来不及到达首站")
        for leg,a,b in ((drive,evidence["arrival"],first_stop),(ret,hotel[-1],evidence["departure"])):
            route=leg.get("gateway_route") or {}
            route_minutes=float(route.get("minutes") or 0);buffer=float(route.get("buffer_minutes") or 0);distance=float(route.get("distance_m") or 0)
            start,end=interval(leg)
            date.fromisoformat(str(route.get("queried_at") or ""))
            if not (all(isfinite(x) for x in (route_minutes,buffer,distance)) and route_minutes>0 and buffer>=POSITION_BUFFER_MIN and distance>0 and route.get("provider") in ("amap","tencent")
                    and _point(route.get("origin") or {})==_point(a) and _point(route.get("destination") or {})==_point(b)
                    and route["origin"].get("name")==a.get("name") and route["destination"].get("name")==b.get("name")
                    and end-start>=route_minutes+buffer):
                raise GatewayConflict("取还车机场接驳没有匹配首站/酒店的完整实测路线及预留")
            if leg.get("cost_basis")!="estimated" or abs(float(leg.get("cost") or 0)-round(distance/1000,1))>.01:
                raise GatewayConflict("机场接驳费用没有按实际里程参考独立计入")
        cap=float(c.get("max_daily_hours") or 0)*60
        if cap:
            final_day_end=max(_clock(i["end"]) for i in plan["days"][0]["items"] if i.get("end") and not i.get("long_haul"))
            if final_day_end-bb>cap or se-rb>cap:raise GatewayConflict("机场当日接驳、取还车和候机超出明确的单日时长上限")
        if any(i.get("reserved") for group in rows.values() for _,i in group):
            raise GatewayConflict("机场取还车时段是规划参考，不代表已预约")
    except (GatewayConflict,ValueError,TypeError,KeyError,IndexError) as exc:
        return [str(exc) or "机场取还车流程资料不完整"]
    return []


def qualify_saved_snapshot(result,measure,terminal=None):
    """Apply this same planner step to a prior verified snapshot, then requalify.

    This is a deterministic source update, not a fabricated new model result.
    """
    from . import tools,journal,pdf_export,agent
    if result.get("release_checked") is not True or not required(result.get("itinerary") or {},result.get("constraints") or {}):
        raise GatewayConflict("仅更新先前正式且确属飞抵租车的本机参考方案")
    updated=deepcopy(result)
    updated["release_checked"]=False
    c=updated["constraints"]
    updated["itinerary"]=install(updated["itinerary"],c,measure,terminal)
    previous=updated.get("budget") or {}
    budget=tools.summarize_cost(updated["itinerary"])
    if previous.get("route_note"):budget["route_note"]=previous["route_note"]
    from . import budget_intent
    updated["budget"]=tools.apply_cap(budget,budget_intent.effective_cap(c))
    sources=list(updated.get("map_sources") or [])
    for day in updated["itinerary"]["days"]:
        for item in day.get("items") or []:
            provider=(item.get("gateway_route") or {}).get("provider")
            if provider and provider not in sources:sources.append(provider)
    updated["map_sources"]=sources
    updated["trace"]=[*(updated.get("trace") or []),dict(kind="validation",line="机场网关已用实际国内地图重测并核验取还车与航站区参考时间窗口；原路线、酒店、航班参考及其他费用保留。")]
    journal.require_release(updated)
    _,missing=pdf_export.fetch_place_photos(updated["itinerary"]["days"],c["city"],enrich=True)
    if missing:raise journal.ReleaseError("机场修订后图片完整性未通过："+ "、".join(missing))
    updated["release_checked"]=True
    updated["markdown"]=agent.render_markdown(updated)
    return updated
