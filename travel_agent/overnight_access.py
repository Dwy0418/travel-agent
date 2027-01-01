"""Evidence gate for known previous-night hotel to same-city first visit.

No guessed first-day location; older editions retain their original evidence.
"""
from . import config,validator as v
from math import isfinite

HOTELS={"hotel","accommodation"}
PROVIDERS={"amap","tencent","geoapify","osm","transitous"}
VENUES=HOTELS|{"attraction","food","meal","restaurant","shopping"}


def _num(x):
    try:y=float(x);return y if isfinite(y) and not isinstance(x,bool) else None
    except (TypeError,ValueError):return None


def _city(item,c):return str(item.get("query_city") or c.get("city") or "").removesuffix("市").removesuffix("县")


def _coords(item):
    x,y=_num(item.get("lng")),_num(item.get("lat"))
    return (x,y) if x is not None and y is not None and -180<=x<=180 and -90<=y<=90 and (x or y) else None


def anchors(previous,day,c):
    if not previous or c.get("local_self_drive") or config.is_overseas(c.get("city") or ""):return None
    hotel=next((x for x in reversed(previous.get("items") or []) if x.get("type") in HOTELS),None)
    first=next((x for x in day.get("items") or [] if x.get("type") in VENUES),None)
    if not hotel or not first or _city(hotel,c)!=_city(first,c):return None
    a,b=_coords(hotel),_coords(first)
    if not a or not b:return hotel,first
    if a==b and hotel.get("name")==first.get("name") and str(hotel.get("address") or "")==str(first.get("address") or ""):return None
    return hotel,first


def audit(result):
    c=result.get("constraints") or {};days=(result.get("itinerary") or {}).get("days") or []
    if not c.get("_overnight_access_v1"):return []
    faults=[]
    for i,d in enumerate(days[1:],1):
        pair=anchors(days[i-1],d,c)
        if not pair:continue
        a,b=pair;route=b.get("route") or {};p,q=_coords(a),_coords(b);label=f"第{i+1}天前夜住宿→首站"
        minutes=_num(route.get("minutes"));meters=_num(route.get("distance_m"));depart=v.parse_hm(route.get("depart_at"));start=v.parse_hm(b.get("start"))
        if not p or not q or route.get("overnight_access") is not True or route.get("from_previous_night") is not True or route.get("from")!=a.get("name") or route.get("provider") not in PROVIDERS or route.get("mode") not in ("walking","driving","transit") or route.get("estimated") or [route.get("origin_lng"),route.get("origin_lat")]!=list(p) or [route.get("dest_lng"),route.get("dest_lat")]!=list(q) or minutes is None or minutes<=0 or _num(b.get("route_minutes"))!=minutes or meters is None or meters<=0 or depart is None or start is None or depart<0 or start-depart<minutes:
            faults.append(label+"缺少一致的实际酒店出发点、实测接驳或可执行出发时刻")
    return faults
