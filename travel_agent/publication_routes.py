"""Compare actual map route options for time and group fare; never invent a distance or cost."""
from . import tools,validator
import math
import re


def option_mode(pair,route,prefer_fast=False):
    _,prev,cur,mode,origin,dest=pair
    if not route or not route.get("success"):return None
    mode=route.get("mode") or mode
    try:dist=tools.haversine_m(*origin,*dest)
    except (TypeError,ValueError):return None
    old=float(route.get("duration_sec") or 0)/60
    if mode=="driving" and dist<=1200:return "walking"
    if mode=="driving" and dist<=25000:return "transit"
    if mode=="transit" and ((dist<=25000 and old>(30 if prefer_fast else 60)) or old>150):return "driving"
    return None


def choose_option(pair,original,alternative,mode,people,prefer_fast=False):
    if not alternative or not alternative.get("success") or not alternative.get("map_provider"):return False
    old=float(original.get("duration_sec") or 0)/60;new=float(alternative.get("duration_sec") or 0)/60
    if not (old>0 and new>0):return False
    _,prev,cur,old_mode,origin,dest=pair
    old_mode=original.get("mode") or old_mode
    a,b=validator.parse_hm(prev.get("end")),validator.parse_hm(cur.get("start"))
    gap=(b-a) if a is not None and b is not None else old
    def cost(route,m):
        value=route.get("cost_yuan")
        return 0 if m=="walking" else float(value)*people if m=="transit" and value is not None else float(value) if value is not None else None
    x,y=cost(original,old_mode),cost(alternative,mode)
    if mode=="driving" and old_mode=="transit":
        # Only materially faster verified routes are considered for very long transfers.
        dist=tools.haversine_m(*origin,*dest)
        gain=(15 if prefer_fast else 20) if dist<=25000 else 60
        return bool(old-new>=gain and new<=max(gap,old-gain) and y is not None and y>0)
    if x is None or y is None or (mode!="walking" and y<=0):return False
    if mode=="walking" and new>25:return False
    return bool(x-y>=3 and new<=max(gap,old+15) and new<=old+30)


def repair_walking_budget(pairs,routes,plan,constraints,lookup,skip=()):
    """Replace over-budget walking *legs* only with independently measured driving routes.

    Venue walking stays unmodified. No substitute if the traveler explicitly
    rules out car transport, the source/price/distance is missing, or a
    scenic-shuttle-only segment would require unsafe access assumptions.
    The real vehicle quote flows through the ordinary itinerary budget gate.
    """
    def number(x):
        try:
            n=float(x)
            return n if math.isfinite(n) else None
        except (ValueError,TypeError):
            return None
    cap=number(constraints.get("max_walk_km"))
    text=str(constraints.get("request") or "")
    no_car=bool(re.search(r"不打车|不要打车|禁止打车|不坐出租|不乘出租|不用出租|不坐车|不乘车|不坐网约车|"
                          r"全程步行|只步行|仅步行|只走路|全程公交|只坐公交|只乘公交|只坐地铁|仅公交|仅地铁",text))
    if not cap or cap<=0 or no_car:
        return set()
    skip=set(skip)
    changed=set()
    for di,day in enumerate(plan.get("days") or []):
        venue_walk=sum(validator._park_walk_km(it)*1000 for it in day.get("items") or []
                       if it.get("type")=="attraction")
        remaining=max(0,1000*cap-venue_walk)
        if venue_walk>1000*cap+1e-6:
            continue
        walking=[]
        for i,(pair,route) in enumerate(zip(pairs,routes)):
            if pair[0]!=di or not route or not route.get("success"):
                continue
            mode=route.get("mode") or pair[3]
            if mode=="walking":
                dist=number(route.get("distance_m"))
                walking.append((i,dist if dist and dist>0 else None))
        known=sum(m or 0 for i,m in walking)
        unknown=sum(m is None for i,m in walking)
        for i,dist in sorted(walking,key=lambda row:(row[1] is not None,-(row[1] or 0),row[0])):
            if not unknown and known<=remaining+1e-6:break
            if i in skip:continue
            try:
                alternate=lookup(pairs[i])
            except Exception:
                continue
            if (not alternate or not alternate.get("success") or not alternate.get("map_provider")
                    or alternate.get("estimated") or alternate.get("mode","driving")!="driving"):
                continue
            duration=number(alternate.get("duration_sec"))
            road_dist=number(alternate.get("distance_m"))
            price=number(alternate.get("cost_yuan"))
            if not duration or duration<=0 or not road_dist or road_dist<=0 or not price or price<=0:
                continue
            routes[i]=dict(alternate,mode="driving")
            changed.add(i)
            if dist is None: unknown-=1
            else:known-=dist
    return changed
