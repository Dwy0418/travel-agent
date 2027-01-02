"""Pure evidence helpers for new plans with explicit local walking constraints."""
from math import isfinite
import re


def finite(value):
    try:
        n=float(value)
        return n if isfinite(n) and not isinstance(value,bool) else None
    except (ValueError,TypeError):return None


def walking_only(c):
    return bool(re.search(r"全程步行|只步行|仅步行|只走路",str(c.get("request") or "")))


def car_forbidden(c):
    return bool(c.get("no_car") or re.search(r"不打车|不要打车|禁止打车|不坐出租|不乘出租|不用出租|不坐车|不乘车|不坐网约车|全程步行|只步行|仅步行|只走路|全程公交|只坐公交|只乘公交|只坐地铁|仅公交|仅地铁",str(c.get("request") or "")))


def meters(route):
    """Mapped walking metres, including explicitly measured transit walks.

    Missing transit details are unknown, zero needs explicit source evidence.
    """
    mode=route.get("mode")
    if mode not in ("walking","transit"):return 0.
    if route.get("estimated") or (not route.get("provider") and not route.get("map_provider")):return None
    total=finite(route.get("distance_m"))
    if total is None or total<=0:return None
    if mode=="walking":return total
    distance=finite(route.get("walking_distance_m"))
    return distance if distance is not None and 0<=distance<=total else None


def item_route(item):
    # Airport gateway trips are represented as their own transport item,
    # rather than hidden inside the next venue route. Count once only.
    if item.get("gateway_action") and isinstance(item.get("gateway_route"), dict):
        return item["gateway_route"]
    return item.get("route") or {}


def mode_issues(day,c):
    if not c.get("_local_transport_evidence"):return []
    issues=[]
    for item in day.get("items") or []:
        route=item_route(item);mode=route.get("mode")
        if not mode or route.get("cross_city_access") or item.get("long_haul"):continue
        if (walking_only(c) and mode!="walking") or (car_forbidden(c) and mode=="driving"):
            issues.append(f"「{item.get('name','')}」实际市内接驳方式与原明确交通限制冲突")
    return issues


def reference_summary(result):
    """Only new proven-cap plans; park values remain planning estimates."""
    c=result.get("constraints") or {};cap=finite(c.get("max_walk_km"))
    if not c.get("_walk_evidence_v2") or not cap or cap<=0:return ""
    from . import validator
    rows=[]
    for day in (result.get("itinerary") or {}).get("days") or []:
        items=day.get("items") or [];park=sum(validator._park_walk_km(x) for x in items if x.get("type")=="attraction");measured=[meters(item_route(x)) for x in items]
        if any(v is None for v in measured):return ""
        transfer=sum(measured)/1000
        rows.append(f"第{day.get('day')}天{park+transfer:.3f}/{cap:g}公里")
    return "园内参考与实测接驳步行合计："+"、".join(rows)+"；仅行程内已安排地点，不含实际首站前或末站外的走路，并非实际步数。" if rows else ""
