"""User-confirmed hotel amount; never a provider quote, order or inventory claim.

Initial scope covers one same-city hotel for all overnight stays. The user's
confirmation is not a supplier verification; venue identity still comes from
a real map and must match both the exact supplied name and address.
"""
from decimal import Decimal, InvalidOperation
import math
import re
import unicodedata
from datetime import date,timedelta

NOTICE="该住宿及每晚全团房费由本人确认；随风没有代订，也未查询供应商实时房量、订单状态或退改条款。"


def enabled(c):
    return c.get("confirmed_hotel") is True


def _norm(value):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC",str(value or "")).casefold())


def _city(value):
    return str(value or "").strip().removesuffix("市").removesuffix("县")


def amount(c):
    raw=c.get("confirmed_hotel_nightly")
    if isinstance(raw,bool):return None
    try:
        value=Decimal(str(raw))
        if not value.is_finite() or value!=value.quantize(Decimal("0.01")) or not Decimal("1")<=value<=Decimal("100000"):
            return None
        # Current itinerary accounting uses one decimal yuan; avoid silently
        # rounding user-confirmed cents in an unrelated pricing service.
        if value!=value.quantize(Decimal("0.1")):return None
        return float(value)
    except (InvalidOperation,TypeError,ValueError):return None


def scope_issue(c):
    if not enabled(c):return ""
    if not (3<=len(_norm(c.get("confirmed_hotel_name")))<=100 and 5<=len(_norm(c.get("confirmed_hotel_address")))<=160):
        return "请确认已订酒店的准确门店名称与详细地址（不要填写订单号、住客姓名等个人信息）。"
    if amount(c) is None:
        return "请填写本人确认的每晚全部房间合计费用（1–100000元、精确到角；不当成新房源报价）。"
    try:days=int(c.get("days"));date.fromisoformat(str(c.get("start_date")))
    except (ValueError,TypeError,OverflowError):return "请先确认住宿和旅行的出发日期及天数。"
    if days<2:return "一日游没有过夜住宿，请关闭已订住宿选项。"
    city=_city(c.get("city"));origin=_city(c.get("origin"))
    if c.get("local_self_drive") or not(c.get("local_only") or origin in (city,"仅规划市内")) or c.get("edit_day") or c.get("arrive_time") or c.get("return_time"):
        return "已订住宿首版仅支持同城完整多日非自驾路线，跨城和固定抵达/返程时刻不自动更改原预订。"
    regions=[_city(x) for x in c.get("route_regions") or []]+[_city(t.get("city")) for t in c.get("visit_targets") or []]
    if any(x and x!=city for x in regions):return "存在跨城地点，不将同城已订酒店套给其他地区。"
    from . import budget_intent, hotel_quality
    if hotel_quality.requirements(c):return "已订酒店不能代替新增硬性住宿质量证据，请明确是否仍须核实该条件。"
    cap=budget_intent.effective_cap(c)
    if cap and amount(c)*(days-1)>=cap:
        return "已订住宿金额已达到或超过全程预算，无法为其余必要支出保留额度。"
    return ""


def matches(p,c):
    if not enabled(c):return False
    if _norm(p.get("name"))!=_norm(c.get("confirmed_hotel_name")):return False
    if _city(p.get("query_city"))!=_city(c.get("city")):return False
    if not any(w in str(p.get("type") or "").casefold() for w in ("酒店","住宿","宾馆","旅馆","民宿","hotel","accommodation")):return False
    actual=_norm(p.get("address"));expected=_norm(c.get("confirmed_hotel_address"))
    if len(actual)<5 or len(expected)<5 or not (actual.endswith(expected) or expected.endswith(actual)):return False
    try:return math.isfinite(float(p["lng"])) and math.isfinite(float(p["lat"])) and -180<=float(p["lng"])<=180 and -90<=float(p["lat"])<=90
    except (KeyError,ValueError,TypeError):return False


def choose(pois,c):
    """Reject ambiguous, far-apart same-named doors; no guessed geocode."""
    from . import tools
    valid=[p for p in pois if matches(p,c)]
    if not valid:return None
    first=valid[0]
    if any(tools.haversine_m(float(first["lng"]),float(first["lat"]),float(p["lng"]),float(p["lat"]))>200 for p in valid[1:]):return None
    return first


def nights(c):
    start=date.fromisoformat(str(c["start_date"]))
    return [(start+timedelta(days=i)).isoformat() for i in range(int(c["days"])-1)]


def price(item,c,when):
    if not enabled(c) or not matches(item,c) or str(when) not in nights(c):return None
    return amount(c)


def audit(result):
    c=result.get("constraints") or {}
    if not enabled(c):return []
    if issue:=scope_issue(c):return [issue]
    expected=nights(c);seen=[];first=None
    from . import tools
    for day in (result.get("itinerary") or {}).get("days") or []:
        when=str(day.get("date") or "")
        items=[i for i in day.get("items") or [] if i.get("type")=="hotel"]
        if when not in expected:
            if items:return ["已订住宿在未确认的日期出现额外房费。"]
            continue
        if len(items)!=1:return ["已订住宿当晚必须恰好保留一个酒店及本人确认金额。"]
        item=items[0];value=price(item,c,when)
        if value is None or item.get("cost")!=value or item.get("cost_basis")!="user_confirmed" or item.get("user_confirmed_hotel") is not True or item.get("price_pending") or item.get("locked") is not True or item.get("confirmed_stay_map_provider") not in ("amap","tencent","geoapify","osm"):
            return ["已订酒店的日期、准确门店、路线来源或本人确认金额未通过校验。"]
        if first and tools.haversine_m(float(first["lng"]),float(first["lat"]),float(item["lng"]),float(item["lat"]))>200:return ["已订酒店坐标在不同夜晚不一致。"]
        first=item;seen.append(when)
    if seen!=expected:return ["已订酒店的所有入住日期未完整保留。"]
    return []
