"""Live price inventory for publication. Only dated provider offers may enter the hotel shortlist."""
from datetime import date,timedelta
from . import pricing


def key(p):
    return (str(p.get("name") or ""),p.get("lng"),p.get("lat"))


def hotel_calendar(candidates,c,cache):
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
        if r and r.get("local_name") and p.get("name")!=r["local_name"]:jobs.append((p,city,r))
    def verified(p,city,r):
        if p.get("name") not in r["names"]:return False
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
            if not any(w in kind for w in ("咖啡","奶茶","cafe","bar","茶饮")):food[key(p)]=p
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
            if known[0].startswith("data:"):urls.insert(0,known[0])
            else:urls.append(known[0])
        for u in list(dict.fromkeys(urls))[:4]:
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
