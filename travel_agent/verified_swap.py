"""Strict swap for a released travel guide: same-city optional sight only.

Use fresh mapped venue/legs, source-backed price and hours, distinct photo,
whole-plan budget and hard constraints. Preserve every unaffected stop/time.
"""
from copy import deepcopy
from math import ceil,isfinite
import re

from . import active_schedule as sch, config, execution, journal, pdf_export, place_sources, pricing, revisions as rev, tools, validator as v, visit_progress


def _reject(msg):
    raise rev.Conflict(str(msg)+"，已保留原行程。")


def _context(result,day_no,index):
    if not result.get("release_checked") or journal.release_problems(result):
        _reject("原行程未通过正式校验")
    if any(it.get("photo_checked") is not True or not journal.image_url(it.get("journal_photo")) for _,_,it in pdf_export.photo_locations(result["itinerary"]["days"])):
        _reject("原手册缺少可保留的已验实景图，请重新生成正式原件")
    c=result["constraints"];day=rev.day_of(result["itinerary"],day_no);items=day["items"]
    if not 0<=index<len(items):_reject("找不到所选景点")
    visit_progress.require_uncompleted(result,day_no,index)
    old=items[index]
    if old.get("type")!="attraction" or rev.fixed(old) or v.required_place(old,c):
        _reject("只能替换尚未游览、未锁定、非必去的景点")
    if c.get("local_self_drive") or c.get("strict_accessibility") or c.get("accessibility") or c.get("pregnant"):
        _reject("自驾景区、无障碍或孕妇专属路线需重新核对完整交通与可达性，暂不提供自动换站")
    if (journal.number(old.get("cost")) or 0)>0 or old.get("needs_booking") or old.get("reserved"):
        _reject("原站涉及收费或预约，需先确认实际订单/退款；本次不自动替换")
    timed=[(i,it) for i,it in enumerate(items) if not sch._accounting(it)]
    physical=[(i,it) for i,it in timed if sch._venue(it)]
    pos=next((j for j,(i,_) in enumerate(physical) if i==index),None)
    if pos is None or pos==0 or pos==len(physical)-1:
        _reject("首末站缺乏两边实测接驳依据，需重查全天路线")
    pi,prev=physical[pos-1];ni,nxt=physical[pos+1]
    if any(p.get("roadtrip_anchor") or (p.get("route") or {}).get("cross_city_access") or (p.get("route") or {}).get("scenic_shuttle") for p in (old,nxt)):
        _reject("所选点涉及跨城或景区换乘，不能只换一站")
    city=str(old.get("query_city") or c.get("city") or "")
    def normalized(x):return str(x or "").removesuffix("市").removesuffix("县")
    if not city or any(normalized(p.get("query_city") or c.get("city"))!=normalized(city) for p in (prev,nxt)):
        _reject("前后站不在同一地区，不能只换一站")
    before=max(v.parse_hm(it["end"]) for i,it in timed if pi<=i<index)
    # Any independent rest between this stop and next physical venue must retain
    # its whole duration; do not count it as available travel time.
    after=min(v.parse_hm(it["start"]) for i,it in timed if index<i<=ni)
    between=[it for i,it in timed if index<i<ni]
    return c,day,items,old,prev,nxt,ni,city,before,after,between


def _leg(a,b,mode,route):
    try:
        res=route(float(a["lng"]),float(a["lat"]),float(b["lng"]),float(b["lat"]),mode)
        minutes=ceil(float(res.get("duration_sec") or 0)/60)
        distance=float(res.get("distance_m") or 0);amount=float(res.get("cost_yuan"))
    except (KeyError,ValueError,TypeError,OverflowError,tools.ToolError):return None
    if not (res.get("success") and res.get("map_provider") and not res.get("estimated")
            and minutes>0 and distance>0 and isfinite(distance) and isfinite(amount) and amount>=0):
        return None
    actual_mode=res.get("mode") or mode
    if actual_mode not in ("walking","driving","transit"):return None
    if actual_mode!="walking" and amount<=0:return None
    return {"from":a["name"],"mode":actual_mode,"minutes":minutes,"distance_m":distance,
            "provider":res["map_provider"],"cost_yuan":round(amount,2)}


def _eligible(item,c,indoor,indoor_requested):
    if indoor_requested and indoor is not True:return "未确认室内"
    if c.get("pet") and indoor is not False:return "宠物进入条件未核实"
    if c.get("no_mountain") and any(w in item["name"] for w in v.MOUNTAIN_WORDS):return "不符合不爬山条件"
    return ""


def _apply_verified(result,day_no,index,cand,*,budget_locked=False,preflight=False):
    c,day,items,old,prev,nxt,ni,city,before,after,between=_context(result,day_no,index)
    new=deepcopy(result);changed=rev.day_of(new["itinerary"],day_no);rows=changed["items"]
    replacement=deepcopy(cand["replacement"])
    if not preflight and (replacement.get("photo_checked") is not True or not journal.image_url(replacement.get("journal_photo"))):
        _reject("候选没有可复用的正式已验图片，请重新预览")
    incoming=deepcopy(cand["incoming"]);outgoing=deepcopy(cand["outgoing"])
    if incoming["from"]!=prev["name"] or outgoing["from"]!=replacement["name"] or replacement["query_city"]!=city:
        _reject("新接驳身份与所选站不匹配")
    for leg in (incoming,outgoing):
        if not leg.get("provider") or leg.get("estimated") or sch.number(leg.get("minutes"))<=0 or sch.number(leg.get("distance_m"))<=0 or sch.number(leg.get("cost_yuan"),-1)<0:
            _reject("实际地图接驳证据不完整")
    if replacement.get("price_pending") or replacement.get("cost") is None or not replacement.get("price_note") or not (replacement.get("photo_checked") or preflight):
        _reject("新地点图价证据不完整")
    begin,end=v.parse_hm(replacement["start"]),v.parse_hm(replacement["end"])
    if end-begin!=v.parse_hm(old["end"])-v.parse_hm(old["start"]):
        _reject("不能擅自缩短原游览时长")
    boundary=v.parse_hm(between[-1]["end"]) if between else end
    if begin<before+incoming["minutes"] or end>after or boundary+outgoing["minutes"]>v.parse_hm(nxt["start"]):
        _reject("前后真实接驳放不进时段")
    rows[index]=replacement
    rows[ni]["route"]=outgoing
    rows[ni]["route_minutes"]=outgoing["minutes"]
    rows[ni]["transport"]=outgoing["mode"]
    # Derived editorial prose must not retain a superseded place or apply its
    # venue-specific advice to an unrelated replacement.
    itinerary=new["itinerary"]
    old_name=str(old["name"])
    if old_name and old_name in str(itinerary.get("summary") or ""):
        itinerary["summary"]="；".join(f"第{d.get('day')}天："+ "、".join(str(it["name"]) for it in d["items"] if it.get("type")=="attraction") for d in itinerary["days"])
    if old_name:
        itinerary["tips"]=[tip for tip in itinerary.get("tips") or [] if old_name not in str(tip)]
        if new.get("guide_tips"):new["guide_tips"]=[tip for tip in new["guide_tips"] if old_name not in str(tip)]
    new["map_sources"]=list(dict.fromkeys([*(new.get("map_sources") or []),incoming["provider"],outgoing["provider"]]))
    # Historical released results do not store per-leg fares. Do not subtract
    # invented old fares: keep the original allowance and reserve both rerouted
    # legs. New receipt/refund reconciliations require actual user evidence.
    reserve=round(incoming["cost_yuan"]+outgoing["cost_yuan"],2)
    if reserve:
        rows.append(dict(type="transport",name="换站新增交通预留",cost=reserve,cost_basis="estimated",
                         budget_item="transport",auto_fixed=True,start="",end="",
                         note="两段新实测路线的参考车费；原日交通预算未扣减，不代表实际已消费"))
    walk=sum(v._park_walk_km(it) for it in rows if it.get("type")=="attraction")+sum(
        sch.number((it.get("route") or {}).get("distance_m"))/1000 for it in rows if (it.get("route") or {}).get("mode")=="walking")
    walk_cap=sch.number(c.get("max_walk_km")) or (config.ELDER_WALK_KM_LIMIT if c.get("elder") or c.get("child") else 0)
    if walk_cap and walk>walk_cap+1e-6:_reject(f"步行参考合计 {walk:.1f} 公里超过 {walk_cap:g} 公里")
    if c.get("indoor"):
        attrs=[it for d in new["itinerary"]["days"] for it in d["items"] if it.get("type")=="attraction"]
        if len(attrs)>=2 and sum(v.is_indoor(it) for it in attrs)*2<len(attrs):_reject("换站会降低已要求的室内景点比例")
    from . import budget_intent
    new["budget"]=tools.apply_cap(tools.summarize_cost(new["itinerary"]),budget_intent.effective_cap(c))
    prior_note=str((result.get("budget") or {}).get("route_note") or "").strip()
    new["budget"]["route_note"]="；".join(dict.fromkeys(filter(None,(prior_note,"换站新增交通参考预留，原交通费用未扣减"))))
    if budget_locked and new["budget"]["total"]>journal.overview(result)["total"]+1e-6:_reject("换站会增加预算")
    faults=journal.release_problems(new)
    if faults:_reject("换站仍未通过正式校验："+"；".join(faults[:2]))
    visit_progress.preserve(result,new)
    return new


def candidates(result,day_no,index,*,text="",search=None,route=None,fetch_weather=None,limit=3,desired_name=None):
    from . import reroute
    c,day,items,old,prev,nxt,ni,city,before,after,between=_context(result,day_no,index)
    search=search or tools.search_poi;route=route or (lambda a,b,x,y,mode:tools.plan_route(a,b,x,y,mode=mode))
    weather=reroute.weather_for(c,day,len(result["itinerary"]["days"]),fetch_weather)
    indoor_requested=reroute.need_indoor(text) or bool(weather.get("rainy"))
    names={str(it.get("name") or "") for d in result["itinerary"]["days"] for it in d["items"]}
    named=re.search(r"(?:换成|改去|改成去|换去)\s*([\u4e00-\u9fff]{2,18})",text)
    desired=named.group(1).removesuffix("吧").removesuffix("就好") if named and not any(x in named.group(1) for x in ("室内","景点","一个","其他","更合适")) else None
    if desired_name is not None:desired=str(desired_name).strip() or None
    # Exact requested venue first. Otherwise source-backed names in this region
    # and neighborhood map candidates, never the original trip's city center.
    date=day.get("date") or c.get("start_date")
    queries=[desired] if desired else [n for _,n in place_sources.search_names([city],date) if n not in names][:6]+(["博物馆","美术馆"] if indoor_requested else ["景点"])
    found=[];rejected=[];seen=set();cache={}
    def reject(name,why):
        if len(rejected)<12:rejected.append({"name":name,"why":str(why)})
    for query in dict.fromkeys(queries):
        if len(found)>=limit:break
        try:r=search(city,query,6,center=(old["lng"],old["lat"]),exact_search=bool(desired))
        except (tools.ToolError,TypeError,ValueError):reject(query,"地图查询未成功");continue
        if not r.get("success") or not r.get("map_provider"):reject(query,"地图查询未成功");continue
        for raw in r.get("pois") or []:
            if len(found)>=limit:break
            name=str(raw.get("name") or "").strip()
            if not name or name in seen or name in names or desired and name!=desired:continue
            seen.add(name)
            if raw.get("query_city") and str(raw["query_city"]).removesuffix("市").removesuffix("县")!=city.removesuffix("市").removesuffix("县"):
                reject(name,"地图候选地区不一致");continue
            p=dict(raw,query_city=city)
            kind=str(p.get("type") or "").lower()
            if not place_sources.match(p,city) and not any(w in kind for w in ("风景","景点","公园","文化","博物馆","美术馆","attraction","museum","park","gallery","tourism")):
                reject(name,"未确认属于可游览景点");continue
            if p.get("lng") is None or p.get("lat") is None or not p.get("address"):reject(name,"没有确切地点信息");continue
            if any(w in name for w in ("暂停营业","永久关闭","建设中","售票处","停车场","游客服务中心","厕所")):reject(name,"不是可游览的实际地点");continue
            if sch.number(tools.haversine_m(old["lng"],old["lat"],p["lng"],p["lat"]))>12000:reject(name,"距离原区域过远");continue
            indoor=reroute._is_indoor_poi(p)
            why=_eligible(p,c,indoor,indoor_requested)
            if why:reject(name,why);continue
            a=_leg(prev,p,str((old.get("route") or {}).get("mode") or old.get("transport") or "driving"),route)
            b=_leg(p,nxt,str((nxt.get("route") or {}).get("mode") or nxt.get("transport") or "driving"),route)
            if not a or not b:reject(name,"前后两段真实地图路线或车费缺失");continue
            start=max(v.parse_hm(old["start"]),before+a["minutes"]);duration=v.parse_hm(old["end"])-v.parse_hm(old["start"]);end=start+duration
            if end>after or (v.parse_hm(between[-1]["end"]) if between else end)+b["minutes"]>v.parse_hm(nxt["start"]):
                reject(name,"保留休息和下一站的前提下，前后真实接驳时间不足");continue
            item=dict(type="attraction",name=name,lng=p["lng"],lat=p["lat"],query_city=city,address=p["address"],
                start=v.fmt_hm(start),end=v.fmt_hm(end),open_time=p.get("open_time") or "",indoor=indoor,
                coordinate_system=p.get("coordinate_system") or ("WGS-84" if config.is_overseas(city) else "GCJ-02"),
                route=a,route_minutes=a["minutes"],transport=a["mode"],walk_km=config.WALK_KM_PER_ATTRACTION,
                note="同区换站；园内步行按参考上限安排，实际以现场为准",photos=list(p.get("photos") or []))
            pricing.apply({"days":[{"date":date,"items":[item]}]},c,[("景点",p)],cache)
            if item.get("price_pending") or item.get("cost") is None or not item.get("price_note"):
                reject(name,"没有新地点可靠费用依据");continue
            if item.get("needs_booking") or item.get("booking_required"):
                reject(name,"新地点需预约且未确认余票");continue
            windows=v.opening_windows(item["open_time"]);when=v.day_date(day,c,int(day_no)-1)
            if not windows or not any(l<=start and end<=h for l,h in windows) or when and when.weekday() in v.closed_weekdays(item["open_time"]):
                reject(name,"营业时段缺失、闭馆或赶不上");continue
            cand={"name":name,"replacement":item,"incoming":a,"outgoing":b,"why":[f"实际地图 · {a['provider']} / {b['provider']}","公开营业 "+item["open_time"]],
                  "legs":{"prev":a["minutes"],"next":b["minutes"]},"verify":[],"cost":{"total":item["cost"],"label":journal.price(item)},
                  "ticket_delta":round(float(item["cost"])-float(old.get("cost") or 0),2),
                  "transport_reserve":round(a["cost_yuan"]+b["cost_yuan"],2),
                  "slot":(item["start"],item["end"]),"indoor":indoor}
            try:trial=_apply_verified(result,day_no,index,cand,preflight=True)
            except rev.Conflict as exc:reject(name,exc);continue
            # Exact fresh physical photo must survive the *whole* guide's unique-photo gate.
            photos,missing=pdf_export.fetch_place_photos(trial["itinerary"]["days"],c["city"],annotate=True,record_selected=True)
            if missing:reject(name,"真实照片缺失或重复，不能更新正式手册");continue
            selected=rev.day_of(trial["itinerary"],day_no)["items"][index]
            url=journal.image_url(selected.get("journal_photo"))
            if not selected.get("photo_checked") or not url:
                reject(name,"没有可保存的唯一已验地点照片");continue
            for key in ("photo_credit","photo_source"):
                if selected.get(key):cand["replacement"][key]=selected[key]
            cand["replacement"]["photo_checked"]=True
            cand["replacement"]["journal_photo"]=url
            cand["replacement"]["photos"]=[url]
            cand["cost_delta"]=round(trial["budget"]["total"]-journal.overview(result)["total"],2)
            cand["result_total"]=trial["budget"]["total"]
            found.append(cand)
    notes=["原时长、已完成/其他站、住宿及返程保留；可在前后空档内调整所选景点。原交通预算保留，两段新路线参考车费额外预留，不代表已消费。"]
    if weather.get("note"):notes.append(weather["note"])
    if not found:notes.append("暂无满足全部条件的替代点，原行程保留。")
    return {"verified_swap":True,"fingerprint":execution.fingerprint(result),"number":day_no,"index":index,
            "target":old["name"],"start":old["start"],"end":old["end"],"indoor_wanted":indoor_requested,"rainy":bool(weather.get("rainy")),"weather":weather,
            "people":c.get("people") or 1,"candidates":found,"rejected":rejected,"notes":notes,"trip":result.get("_local_id")}


def apply(result,preview,index,*,confirm_progress=False):
    if not confirm_progress:_reject("请确认所选景点尚未游览，且能从原上一站依计划出发")
    if not preview.get("verified_swap") or preview.get("fingerprint")!=execution.fingerprint(result):
        _reject("行程或预览依据已经改变，请重新预览")
    if not 0<=int(index)<len(preview.get("candidates") or []):_reject("候选已无效")
    return _apply_verified(result,int(preview["number"]),int(preview["index"]),preview["candidates"][int(index)],budget_locked=bool(preview.get("budget_locked")))
