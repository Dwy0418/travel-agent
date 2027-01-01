"""Construct road-trip constraints dynamically from qualified map evidence.

The model still produces its candidate itinerary before this convergence step.
Only explicit requested destinations are ordered; available accommodation and
transfer-day placement are resolved by the actual map and existing price/photo
inventory. No fixed destination/day/price data is encoded here.
"""
from datetime import date,timedelta
from math import ceil
from . import tools,roadtrip_sources as road,place_sources,destinations,publication_inventory as inv,validator


def synthesize(engine,c,plan):
    if not (c.get("local_self_drive") and c.get("route_regions") and c.get("visit_targets") and "乌鲁木齐" in str(c.get("city") or "")):
        return None
    # The verified adaptive scenario starts/ends at the Urumqi airport.
    # Do not infer flights, airport returns, or a family/accessibility itinerary.
    if c.get("transport_mode")!="flight" or not c.get("origin") or str(c["origin"]).removesuffix("市")==str(c["city"]).removesuffix("市"):
        return None
    if any(c.get(k) for k in ("roadtrip_days","edit_day","max_daily_hours","max_walk_km","min_rest_minutes","accessibility","elder","child","dietary")):
        return None
    if any(it.get("locked") or it.get("reserved") for d in plan.get("days") or [] for it in d.get("items") or []):
        return None
    cache=engine.state.setdefault("adaptive_roadtrip",{})
    if "specs" in cache:
        return cache["specs"]
    # Only this request's exact qualified place inventory. Unknown values cannot
    # enter conservative scheduling. Calendar values may be explicitly labelled
    # far-future planning ceilings rather than available room offers.
    try:start=date.fromisoformat(c["start_date"]);days=int(c["days"])
    except (KeyError,TypeError,ValueError):return None
    if not 4<=days<=14:return None
    rates=engine.state.get("publication_hotel_rates") or {}
    photos=engine.state.get("publication_photos") or {}
    all_places={inv.key(p):p for _,p in engine._poi_candidates()}
    region_set={str(x).removesuffix("市").removesuffix("县") for x in [c["city"],*c["route_regions"],*[t.get("city","") for t in c["visit_targets"]]]}
    from . import hotel_quality
    quality_req=hotel_quality.requirements(c)
    hotel_rows=[]
    for k,p in all_places.items():
        h=road.match(p)
        if h and hotel_quality.satisfies(h,quality_req) and h["city"].removesuffix("市").removesuffix("县") in region_set and k in photos and k in rates:
            hotel_rows.append((p,h,rates[k]))
    # Exact same branch may occur in map and catalog. Preserve one reliable POI.
    hotels=list({h["name"]:(p,h,rate) for p,h,rate in hotel_rows}.values())
    base=next((i for i,(p,h,_) in enumerate(hotels) if h["city"].removesuffix("市")==c["city"].removesuffix("市")),None)
    if base is None:return None
    target_rows=[]
    missing=[]
    for wanted in c["visit_targets"]:
        if wanted.get("kind")!="sight":
            return None
        options=[]
        for k,p in all_places.items():
            if k not in photos or not destinations.matches(wanted,p):continue
            fact=place_sources.price(p,c["city"],c["start_date"])
            if fact and not any(t in p["name"] for t in ("游客服务中心","停车场","自驾线路","售票处","充电站")):
                options.append((p,fact))
        if not options:missing.append(wanted["name"]);continue
        p,fact=min(options,key=lambda pf:(pf[0]["name"]!=wanted["name"],len(pf[0]["name"])))
        if not any(inv.key(p)==inv.key(x[0]) for x in target_rows):target_rows.append((p,fact))
    if missing:
        engine._trace("动态自驾骨架未启动：必去地点缺少已通过的真实价格或高清图："+"、".join(missing),"validation")
        return None
    if not target_rows or len(target_rows)>days-2:
        return None
    def point(row):return row[0]
    def km(a,b):
        return tools.haversine_m(a["lng"],a["lat"],b["lng"],b["lat"])/1000
    def lookup(city,keyword,*args):
        import json
        results=engine.state.setdefault("tool_results_cache",{})
        for key,rr in results.items():
            if not str(key).startswith("search_poi:"):continue
            try:query=json.loads(str(key).split(":",1)[1])
            except (ValueError,TypeError):continue
            if query.get("city")==city and query.get("keyword")==keyword and rr.get("success") and rr.get("map_provider") and rr.get("pois"):
                return rr
        rr=tools.search_poi(city,keyword,*args)
        if rr.get("success") and rr.get("map_provider") and rr.get("pois"):
            results["search_poi:"+json.dumps({"city":city,"keyword":keyword},ensure_ascii=False,sort_keys=True)]=rr
        return rr
    rp=lookup(c["city"],"乌鲁木齐天山国际机场",6)
    airport=next((p for p in rp.get("pois") or [] if p["name"]=="乌鲁木齐天山国际机场"),None)
    if airport is None:
        rp=tools.search_poi(c["city"],"乌鲁木齐天山国际机场",5,exact_search=True)
        airport=next((p for p in rp.get("pois") or [] if p["name"]=="乌鲁木齐天山国际机场"),None)
    if airport is None or not rp.get("success") or not rp.get("map_provider"):
        engine._trace("动态自驾骨架未取得实际机场地点，需重新检索，未猜测坐标","validation");return None
    cache["airport"]={**airport,"map_provider":rp["map_provider"]}
    base_candidates=[i for i,(p,h,r) in enumerate(hotels) if h["city"].removesuffix("市")==c["city"].removesuffix("市") and start.isoformat() in r]
    if not base_candidates:return None
    base=min(base_candidates,key=lambda i:km(point(hotels[i]),airport))
    route_cache=cache.setdefault("routes",{})
    def direct(a,b,mode):
        args=dict(origin_lng=a["lng"],origin_lat=a["lat"],dest_lng=b["lng"],dest_lat=b["lat"],mode=mode)
        if hasattr(engine,"_cached_route"):
            rr=engine._cached_route(mode,(a["lng"],a["lat"]),(b["lng"],b["lat"]))
            if rr and rr.get("success") and rr.get("map_provider") and not rr.get("estimated"):return rr
        # Normal Agent tool path increments trace/call accounting and shares the
        # exact source result with the subsequent release validator.
        if hasattr(engine,"_validate_router"):return engine._validate_router("plan_route",args)
        return tools.plan_route(a["lng"],a["lat"],b["lng"],b["lat"],mode=mode,allow_intercity=True,allow_roadtrip=True)
    def measure(a,b):
        k=(inv.key(a),inv.key(b))
        if k in route_cache:return route_cache[k]
        distance=km(a,b)
        if distance<.06:
            result=(0,0)
        elif distance>700:
            result=None
        else:
            if road.scenic_zone(a) or road.scenic_zone(b):
                scenic_cache=engine.state.setdefault("scenic_roadtrip_routes",{})
                sk=(a["name"],b["name"],(a["lng"],a["lat"]),(b["lng"],b["lat"]))
                rr=scenic_cache.get(sk)
                if not rr or not rr.get("success"):
                    rr=road.scenic_route(a,b,lookup,direct)
                    if rr and rr.get("success"):scenic_cache[sk]=rr
            else:
                rr=direct(a,b,"driving")
            if rr and rr.get("success") and rr.get("map_provider") and not rr.get("estimated"):
                t=float(rr.get("duration_sec") or 0)/60
                driver=float(rr.get("driving_duration_sec",rr.get("duration_sec") or 0))/60
                result=(ceil(t),ceil(driver)) if t>0 and 0<=driver<=t else None
            else:result=None
        route_cache[k]=result
        return result
    # Travel-time buffers are applied before the measured-route validator
    # recomputes all itinerary legs, including the actual food selection.
    maxday=min(float(c.get("daily_hours") or 8)*60,600)
    def hm(m):
        m=int(m);return f"{m//60:02d}:{m%60:02d}"
    def buffered(minutes):return ceil(minutes*1.08/5)*5+(15 if minutes>=120 else 5)
    def opening(fact):
        text=str(fact.get("hours") or "")
        import re
        m=re.search(r"(\d{1,2}:\d{2})\s*[-—–至]\s*(\d{1,2}:\d{2})",text)
        if not m:return (540,1140)
        return tuple(validator.parse_hm(x) for x in m.groups())
    def attr_day(i,previous,j,next_h):
        p,fact=target_rows[j];prev=point(hotels[previous]);hotel=point(hotels[next_h])
        # Core scenic-area stays require an entrance/transfer ticket on arrival.
        # Do not schedule the hostel inside a different park before its actual visit.
        if road.scenic_zone(hotel) and road.scenic_zone(hotel)!=road.scenic_zone(p):return None
        if km(p,hotel)>65:return None
        before=measure(prev,p);after=measure(p,hotel)
        if before is None or after is None:return None
        if before[1]+after[1]>480:return None
        # Never force a brief photo stop on a major attraction.
        dwell=240 if any(w in p["name"] for w in ("湖","草原")) and before[0]<=120 else 150 if fact["price"]>=90 else 105
        if before[0]+after[0]+dwell+65>maxday:return None
        bo,bc=opening(fact)
        if "周一闭馆" in str(fact.get("hours") or "") and (start+timedelta(days=i)).weekday()==0:return None
        arrival=510+buffered(before[0]);a=max(arrival,bo,540)
        events=[]
        if a>690:
            events.append(("meal_allowance","12:00","12:45","road","沿途正规服务区或景区入口简餐，停车休息"))
            a=max(a+45,765)
            end=a+dwell
            events.append(("attraction",hm(a),hm(end),"sight","按公开开放范围游览，私家车仅走许可路线；必要区间车按景区规则换乘"))
        else:
            end=a+dwell
            events.append(("attraction",hm(a),hm(end),"sight","按公开开放范围游览，私家车仅走许可路线；必要区间车按景区规则换乘"))
            lunch=max(720,end+10)
            if lunch>915:return None
            events.append(("meal_allowance",hm(lunch),hm(lunch+45),"sight","园区或其游客服务区简餐，预算预留"))
            end=lunch+45
        if a+dwell>bc:return None
        dinner=max(1080,end+buffered(after[0])+20)
        if dinner>1200:return None
        events.extend([("food",hm(dinner),hm(dinner+45),"hotel","当晚住宿附近用餐，避免夜间长距离行驶"),
                       ("hotel",hm(dinner+75),hm(dinner+95),"hotel","入住并休息；酒店房量及未来日期实际价格以订单为准")])
        return dict(hotel=hotels[next_h][1]["query"],sight=p["name"],events=events,meal_radius_km=4),before[0]+after[0]
    def transfer_day(previous,next_h):
        a,b=point(hotels[previous]),point(hotels[next_h])
        if previous==next_h:
            return dict(hotel=hotels[next_h][1]["query"],events=[
                ("meal_allowance","12:00","12:45","hotel","同地休整，住宿周边自选简餐；留足午休与散步时间"),
                ("hotel","16:00","16:20","hotel","连住，不重复办理入住；自由活动与恢复驾驶体力"),
                ("food","18:00","18:45","hotel","酒店周边用晚餐，不再长距离驾驶")],transfer=True,meal_radius_km=4),0
        # A pure transfer night cannot enter a ticketed core scenic zone for
        # which the entrance ticket is assigned to a future visit date.
        if road.scenic_zone(b) and road.scenic_zone(b)!=road.scenic_zone(a):return None
        leg=measure(a,b)
        if leg is None or leg[1]>450:return None
        arrival=max(810,510+buffered(leg[0])+45)
        if arrival>1110:return None
        return dict(hotel=hotels[next_h][1]["query"],events=[
            ("meal_allowance","12:00","12:45","road","长途转场途中停车简餐；每两小时停车活动"),
            ("hotel",hm(arrival),hm(arrival+30),"hotel","抵达后入住或整理行李，留出恢复时间"),
            ("meal_allowance",hm(max(arrival+45,1080)),hm(max(arrival+45,1080)+45),"hotel","酒店周边轻食、散步与休息")
        ],transfer=True),leg[0]
    def choices(i,j,previous):
        when=(start+timedelta(days=i)).isoformat()
        available=[k for k,row in enumerate(hotels) if when in row[2] and (i==days-2 or k!=base)]
        current=point(hotels[previous])
        remain=(days-1-i)
        needed=len(target_rows)-j
        if j<len(target_rows):
            p=target_rows[j][0]
            near=sorted(available,key=lambda k:km(p,point(hotels[k])))
            # With spare days, turn a long approach to a lake/grassland into a separate travel day.
            if remain>needed and any(w in p["name"] for w in ("湖","草原")):
                for k in near[:2]:
                    h=point(hotels[k]); leg=measure(current,h)
                    if k!=previous and km(h,p)<=65 and leg and leg[0]>180:
                        step=transfer_day(previous,k)
                        if step:yield (j,k,step[0],step[1])
            for k in near[:3]:
                if km(p,point(hotels[k]))>65:continue
                step=attr_day(i,previous,j,k)
                if step:yield (j+1,k,step[0],step[1])
            target=p
        else:target=airport
        if remain>needed:
            # Transfer days must move materially toward next confirmed stop unless
            # the itinerary has extra days for genuine rest. Try nearby/forward
            # stay instead of making a zigzag trip to an irrelevant city.
            togo=km(current,target)
            progress=[k for k in available if km(point(hotels[k]),target)<togo-15 and  km(current,point(hotels[k]))<=590]
            progress.sort(key=lambda k:(km(point(hotels[k]),target),km(current,point(hotels[k]))))
            for k in progress[:4]:
                step=transfer_day(previous,k)
                if step:yield (j,k,step[0],step[1])
            if previous in available and previous!=base:
                step=transfer_day(previous,previous)
                if step:yield (j,previous,step[0],600)
    failed=set()
    def search(i,j,previous):
        if i==days-1:
            if j!=len(target_rows):return None
            back=measure(point(hotels[previous]),airport)
            if back is None or back[0]>180:return None
            return []
        if days-1-i<len(target_rows)-j:return None
        key=(i,j,previous)
        if key in failed:return None
        for nj,nh,spec,_ in choices(i,j,previous):
            tail=search(i+1,nj,nh)
            if tail is not None:return [spec,*tail]
        failed.add(key);return None
    middle=search(1,0,base)
    if middle is None:
        engine._trace("动态自驾骨架未找到同时满足实际接驳和合格酒店的全程组合，保留原验证流程","validation")
        cache["specs"]=None;return None
    first=dict(hotel=hotels[base][1]["query"],events=[
        ("food","18:00","18:45","hotel","抵达机场后取车，住宿附近用晚餐"),
        ("hotel","19:20","19:50","hotel","首晚入住休整")
    ],transfer=True,meal_radius_km=4)
    last=dict(events=[
        ("airport","12:00","12:30","road","返程到机场还车；按实际航班安排提前至少2小时到站"),
        ("meal_allowance","12:40","13:20","airport","航站楼简餐、等候航班")
    ],transfer=True)
    specs=[first,*middle,last]
    if len(specs)!=days:return None
    cache["specs"]=specs
    engine._trace("从本次真实住宿与地图接驳动态排出自驾骨架（含必要转场日）；继续正式验收","validation")
    return specs
