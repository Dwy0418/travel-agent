"""Live price inventory for publication. Only dated provider offers may enter the hotel shortlist."""
from datetime import date,timedelta
from . import pricing, dining


def key(p):
    return (str(p.get("name") or ""),p.get("lng"),p.get("lat"))


def hotel_calendar(candidates,c,cache):
    if int(c.get("days") or 0)<=1:return {}
    unique={key(p):p for p in candidates if p.get("hotel_key") or p.get("website")}
    if not unique or not c.get("start_date") or not c.get("days"): return {}
    start=date.fromisoformat(c["start_date"])
    nights=max(0,int(c["days"])-1)
    days=[{"date":(start+timedelta(days=i)).isoformat(),"items":[dict(type="hotel",name=p["name"],lng=p["lng"],lat=p["lat"],query_city=p.get("query_city")) for p in unique.values()]} for i in range(nights)]
    pricing.apply({"days":days},c,[("酒店",p) for p in unique.values()],cache)
    rates={}
    for day in days:
        for item in day["items"]:
            if not item.get("price_pending") and isinstance(item.get("cost"),(int,float)) and item["cost"]>0:
                rates.setdefault(key(item),{})[day["date"]]=item["cost"]
    return rates


def dated_hotels(pool,rates,when):
    return [p for p in pool if when in rates.get(key(p),{})]


def quote_label(p,rates):
    def label(day,price):
        far=(date.fromisoformat(day)-date.today()).days>120
        # The numerical calendar stores total allowances too; never call an
        # eligible far-date cap a confirmed quote, even when a live rate exists.
        basis="参考预算/非库存 " if far and p.get("reference_hotel_cap") else ""
        return f"{day[5:]} {basis}¥{price:g}"
    return " / ".join(label(day,price) for day,price in sorted(rates.get(key(p),{}).items()))


def localize_hotels(engine,c):
    """Join the public directory offer to the exact local-map branch, never a similar hotel.

    Source-verified aliases provide identity; coordinates and gallery still come from the map.
    """
    from . import place_sources,tools
    from concurrent.futures import ThreadPoolExecutor
    candidates=engine._hotel_pool(); jobs=[]
    for p in candidates:
        if not p.get("hotel_key"):continue
        city=p.get("query_city") or c["city"];r=place_sources.match(p,city)
        if r and r.get("local_name") and (not r.get("catalog_key") or p.get("hotel_key")==r["catalog_key"]) and (p.get("name")!=r["local_name"] or (r.get("catalog_key") and not all(t in str(p.get("address") or "") for t in r["address_tokens"]))):jobs.append((p,city,r))
    def verified(p,city,r):
        if p.get("name") not in r["names"]:return False
        if r.get("catalog_key") and p.get("hotel_key") not in (None,"",r["catalog_key"]):return False
        address=str(p.get("address") or "")
        return bool(p.get("lng") is not None and p.get("lat") is not None and all(t in address for t in r["address_tokens"]))
    def locate(job):
        p,city,r=job
        found=next((q for q in candidates if verified(q,city,r)),None)
        if found is None:
            try:
                result=tools.search_poi(city,r["local_name"],3,exact_search=True)
                found=next((q for q in result.get("pois") or [] if verified(q,city,r)),None)
            except Exception: pass
        if found is None and r.get("address_full"):
            # The published branch address is authoritative; accept a geocoded address only if all street/house-number tokens match.
            try:
                geo=tools.geocode(r["address_full"])
                resolved=str(geo.get("name") or "")
                if geo.get("success") and geo.get("lng") is not None and geo.get("lat") is not None and all(t in resolved for t in r["address_tokens"]):
                    found=dict(name=r["local_name"],address=r["address_full"],lng=geo["lng"],lat=geo["lat"],type="酒店",query_city=city,photos=[r["remote_image"]] if r.get("remote_image") else [],map_provider=geo.get("map_provider"))
            except Exception:pass
        return p,city,r,found
    if not jobs:return 0
    count=0
    with ThreadPoolExecutor(max_workers=min(4,len(jobs))) as pool:
        for p,city,r,found in pool.map(locate,jobs):
            if found is None:continue
            merged=dict(found,query_city=city,hotel_key=p["hotel_key"],hotel_url=p.get("hotel_url"),identity_url=r["identity_url"])
            if not merged.get("photos"):merged["photos"]=[r["remote_image"]] if r.get("remote_image") else []
            # Both the map and directory views of this same branch must carry the same quote key.
            found.update(merged);p.update(merged);count+=1
    return count


def venue_inventory(engine,c,rates):
    """Prequalify exact-place images and meal quotes before the model picks venues."""
    from . import pdf_export,place_sources,journal
    from concurrent.futures import ThreadPoolExecutor
    from urllib.parse import urlsplit
    food={};selected={}
    attractions={key(p):p for p in engine._attraction_pool()}
    for kw,p in engine._poi_candidates():
        kind=str(p.get("type") or "").lower()
        if kw=="美食" or any(w in kind for w in ("餐饮","餐厅","restaurant","catering")):
            if not c.get("self_arranged_meals") and dining.main_meal_venue(p):food[key(p)]=p
        elif key(p) in rates or key(p) in attractions:selected[key(p)]=p
    items=[dict(type="food",name=p["name"],lng=p["lng"],lat=p["lat"],query_city=p.get("query_city")) for p in food.values()]
    pricing.apply({"days":[{"items":items}]},c,[("美食",p) for p in food.values()],engine.state.setdefault("price_cache",{}))
    meal_rates={key(it):it["cost"] for it in items if not it.get("price_pending") and isinstance(it.get("cost"),(int,float)) and it["cost"]>0}
    selected.update({k:p for k,p in food.items() if k in meal_rates})
    def check(row):
        k,p=row
        known=place_sources.image(p,c["city"])
        urls=[journal.image_url(u) for u in p.get("photos") or []]
        urls=[u for u in urls if u]
        urls.sort(key=lambda u:urlsplit(u).hostname!="aos-comment.amap.com")
        # Source landscape photos are primary; for commercial hotels use exact map gallery first.
        if known:
            if known[0].startswith("data:") or k in attractions:urls.insert(0,known[0])
            else:urls.append(known[0])
        for u in pdf_export.prefer_cached_photos(urls)[:4]:
            data=pdf_export._fetch_photo(u)
            if data:return k,u,pdf_export._photo_signature(data)
        return k,"",None
    photos={};seen=set()
    with ThreadPoolExecutor(max_workers=8) as pool:
        for k,u,sig in pool.map(check,selected.items()):
            if u and sig is not None and not any((sig^other).bit_count()<=5 for other in seen):
                photos[k]=u;seen.add(sig)
    for _,p in engine._poi_candidates():
        if key(p) in photos:p["photos"]=[photos[key(p)],*list(dict.fromkeys(p.get("photos") or []))]
    return photos,meal_rates


def ensure_primary_catalog(engine,c,force=False):
    """A required base city cannot disappear because one directory request timed out."""
    from . import tools,hotels
    import json
    city=c["city"];base=city.removesuffix("市")
    existing=[p for p in engine._hotel_pool() if str(p.get("query_city") or city).removesuffix("市")==base]
    if not force and any(p.get("hotel_key") for p in existing):return 0
    try:
        geo=tools.geocode(city)
        center=(geo["lng"],geo["lat"]) if geo.get("success") else (c.get("lng"),c.get("lat"))
        if None in center:return 0
        extra=hotels.catalog(city,center,existing)
    except Exception:return 0
    for p in extra:p["query_city"]=city
    unique={key(p):p for p in [*existing,*extra]}
    if not any(p.get("hotel_key") for p in unique.values()):return 0
    rows=list(unique.values());cache_key="search_poi:"+json.dumps({"city":city,"keyword":"酒店","source":"primary_catalog_retry"},sort_keys=True,ensure_ascii=False)
    engine.state.setdefault("tool_results_cache",{})[cache_key]={"success":True,"pois":rows,"map_provider":geo.get("map_provider") or "catalog"}
    engine.state.setdefault("prefetch",{}).setdefault("pois",{})["酒店"]=rows
    engine._remember_places({"pois":rows})
    return sum(bool(p.get("hotel_key")) for p in rows)


def has_base_quotes(rates,hotels,c):
    base=c["city"].removesuffix("市")
    available=set().union(*(set(rates.get(key(p),{})) for p in hotels if str(p.get("query_city") or c["city"]).removesuffix("市")==base))
    if c.get("start_date") and c.get("days",0)>1:
        start=date.fromisoformat(c["start_date"])
        required={(start+timedelta(days=i)).isoformat() for i in range(int(c["days"])-1)}
        return required<=available
    return bool(available)


def qualified_meal_count(photos, food_rates):
    """A venue needs both its own verified photo and a positive priced reference."""
    return sum(1 for k,amount in food_rates.items() if photos.get(k) and isinstance(amount,(int,float)) and amount>0)


def recover_meal_inventory(engine,c,hotel_rates,photos,food_rates):
    """One bounded fresh-source pass for ordinary travel, near real attractions.

    Existing prices/photos are reused by their normal caches. No estimated
    restaurant quotation, generic photo or fabricated map location is admitted.
    """
    from concurrent.futures import ThreadPoolExecutor
    from . import destinations,tools
    import json
    before=qualified_meal_count(photos,food_rates)
    need=min(4,max(1,int(c.get("days") or 1)*(2 if c.get("complete_meals") else 1)))
    short_spatial=bool((c.get("max_daily_hours") or c.get("max_walk_km")) and int(c.get("days") or 1)<=2)
    if (before>=need and not short_spatial) or c.get("local_self_drive") or c.get("edit_day") or engine.state.get("meal_recovery_attempted"):
        return photos,food_rates
    targets=c.get("visit_targets") or []
    def priority(p):
        return not bool(p.get("requested") or any(destinations.matches(t,p) for t in targets))
    anchors=[]
    for p in sorted(engine._attraction_pool(),key=priority):
        if p.get("lng") is None or p.get("lat") is None:continue
        city=p.get("query_city") or c["city"]
        point=(p["lng"],p["lat"])
        if any(city==a[0] and tools.haversine_m(*point,*a[1])<900 for a in anchors):continue
        anchors.append((city,point,p.get("name") or city))
        if len(anchors)>=3:break
    if not anchors and c.get("lng") is not None and c.get("lat") is not None:
        anchors=[(c["city"],(c["lng"],c["lat"]),c["city"])]
    if before>=need:
        # A city-wide stock of priced restaurants does not help a short day if
        # all of them require a long detour away from the actual visits.
        complete=[k for k in food_rates if photos.get(k) and food_rates[k]>0]
        anchors=[a for a in anchors if sum(tools.haversine_m(*a[1],k[1],k[2])<=1800 for k in complete if k[1] is not None and k[2] is not None)<2]
        if not anchors:return photos,food_rates
    engine.state["meal_recovery_attempted"]=True
    report={"anchors":len(anchors),"mapped":0,"retained":0,"before":before,"after":before}
    engine.state["meal_recovery_report"]=report
    if not anchors:return photos,food_rates
    engine._trace("餐厅价证、实景图或近距离覆盖不足，正在实际景点周边补查餐厅（最多三处、约1.8公里）","prepare")
    def lookup(anchor):
        city,point,label=anchor
        try:
            result=tools.search_poi(city,"美食",10,center=point,radius_m=1800)
        except Exception:return anchor,{}
        return anchor,result
    seen={key(p) for _,p in engine._poi_candidates()}
    retained=set()
    cache=engine.state.setdefault("price_cache",{})
    with ThreadPoolExecutor(max_workers=2) as pool:
        for (city,point,label),result in pool.map(lookup,anchors):
            raw=result.get("pois") or [] if result.get("success") else []
            report["mapped"]+=len(raw)
            fresh=[]
            for p in raw:
                if not dining.main_meal_venue(p) or p.get("lng") is None or p.get("lat") is None:continue
                if str(p.get("query_city") or city).removesuffix("市")!=str(city).removesuffix("市"):continue
                # A fallback provider may ignore the radius: enforce it ourselves.
                if tools.haversine_m(*point,p["lng"],p["lat"])>1800:continue
                if key(p) in retained:continue
                if key(p) in seen:
                    # Same exact POI may now have a usable map price/photo.
                    if key(p) in food_rates and key(p) in photos:continue
                    if not (p.get("price_source")=="高德地点搜索" and p.get("cost") and p.get("photos")):continue
                fresh.append(dict(p,query_city=city,nearby_anchor=label,nearby_distance_m=round(tools.haversine_m(*point,p["lng"],p["lat"]))))
            fresh.sort(key=lambda p:(not bool(p.get("price_source")=="高德地点搜索" and p.get("cost")),not bool(p.get("photos")),tools.haversine_m(*point,p["lng"],p["lat"])))
            fresh=list({key(p):p for p in fresh}.values())[:5]
            if not fresh:continue
            report["retained"]+=len(fresh)
            for p in fresh:
                seen.add(key(p));retained.add(key(p))
                for k,value in list(cache.items()):
                    if len(k)>=5 and k[:5]==(city,"food",p["name"],p["lng"],p["lat"]) and value[0][0] is None:
                        cache.pop(k,None)
            # Merge exact new/updated evidence into real previous candidates; avoid
            # duplicate names in the model prompt and stale first-cache selection.
            for _,prior in engine._poi_candidates():
                fresh_p=next((p for p in fresh if key(p)==key(prior)),None)
                if fresh_p:prior.update(fresh_p)
            lookup_key="search_poi:"+json.dumps({"city":city,"keyword":"美食","source":"nearby_meal_recovery","center":list(point)},ensure_ascii=False,sort_keys=True)
            engine.state.setdefault("tool_results_cache",{})[lookup_key]={"success":True,"pois":fresh,"map_provider":result.get("map_provider")}
            label_key="美食" if city==c["city"] else city+"·美食"
            prefetch=engine.state.setdefault("prefetch",{}).setdefault("pois",{})
            prefetch[label_key]=list({key(p):p for p in [*prefetch.get(label_key,[]),*fresh]}.values())
            engine._remember_places({"pois":fresh})
    if report["retained"]:
        photos,food_rates=venue_inventory(engine,c,hotel_rates)
    report["after"]=qualified_meal_count(photos,food_rates)
    engine._trace(f"周边餐厅补查：{report['mapped']}家地图结果，{report['retained']}家可核对候选；价格及实景图均通过 {report['before']}→{report['after']} 家","prepare")
    return photos,food_rates


def meal_evidence_blocker(engine,c):
    """No complete named meal evidence means a regular guide cannot be released."""
    if c.get("local_self_drive") or c.get("edit_day") or not engine.state.get("meal_recovery_attempted"):
        return ""
    if qualified_meal_count(engine.state.get("publication_photos",{}),engine.state.get("publication_food_rates",{})):
        return ""
    report=engine.state.get("meal_recovery_report") or {}
    return (f"本次已补查{report.get('anchors',0)}处景点周边餐厅，仍未找到同时具备可靠参考价与真实地点图的正餐。"
            "这不代表当地没有餐厅；为免输出无法执行的计划，已停止重复模型重排。"
            "请稍后重新联网，或在设置中切换另一个已配置的地图服务后重试。")
