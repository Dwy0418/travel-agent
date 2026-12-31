"""Compare actual map route options for time and group fare; never invent a distance or cost."""
from . import tools,validator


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
