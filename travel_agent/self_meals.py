"""Explicit self-arranged meal scope: time and allowance, not a food recommendation.

Initial supported scope is full-day, same-city, non-self-drive planning. No dining
venue, menu, navigation point, medical assurance or order is created.
"""
import math
import re
from . import validator as v

FOOD_TYPES={"food","meal","restaurant"}
MEAL_NAMES={"lunch":"午餐 · 自行安排","dinner":"晚餐 · 自行安排"}
NOTICE="本次餐食由你自行落实；随风仅保留用餐时段和预算额度，不推荐门店、菜品或保证过敏原/交叉接触安全。"


def enabled(c):return c.get("self_arranged_meals") is True


def amount(c):
    try:
        n=float(c.get("self_meal_budget_pp_day"))
        return n if math.isfinite(n) and 1<=n<=10000 else None
    except (TypeError,ValueError):return None


def _city(x):return str(x or "").strip().removesuffix("市").removesuffix("县")


def scope_issue(c):
    if not enabled(c):return ""
    if amount(c) is None:return "自主餐食请明确填写每日每人餐食预算预留（1–10000元）；不假设免费。"
    city=_city(c.get("city"));origin=_city(c.get("origin"))
    if (not c.get("local_only") and origin not in (city,"仅规划市内")) or c.get("local_self_drive"):
        return "自主餐食目前仅支持明确选择同城全日非自驾行程；跨城、自驾路线仍需单独核对餐食与接驳，不会自动更改您的范围。"
    if c.get("arrive_time") or c.get("return_time") or c.get("edit_day"):
        return "自主餐食目前支持完整当地天数；指定抵达返程时刻或单日重新生成需另行核对，不会擅自改动。"
    regions=[_city(x) for x in c.get("route_regions") or []]
    targets=[_city(x.get("city")) for x in c.get("visit_targets") or []]
    if any(x and x!=city for x in regions+targets):
        return "自主餐食目前仅支持同城范围，指定跨城地点需另行安排餐食与路线。"
    if re.search(r"餐厅|饭店|用餐|吃饭|必须吃|一定要吃",str(c.get("must_do") or "")):
        return "自主餐食与指定餐厅/用餐项目冲突；请明确本次由你自行安排餐食，或保留指定餐厅要求。"
    return ""


def _kind(x):
    if x.get("self_arranged_meal") in MEAL_NAMES:return x["self_arranged_meal"]
    if x.get("type") not in FOOD_TYPES and not (x.get("type")=="rest" and re.search(r"午餐|晚餐|早餐|自主用餐|自行安排餐食",str(x.get("name") or ""))):return None
    t=v.parse_hm(x.get("start"))
    name=str(x.get("name") or "")
    if "早餐" in name or t is not None and t<11*60:return "breakfast"
    if "晚餐" in name or t is not None and t>=16*60:return "dinner"
    return "lunch"


def ensure(plan,c):
    """Replace unselected meal destinations with nontourist timed allowances.

    Existing source route calculation must run afterwards; self-meals have no
    physical coordinates. Idempotent and deterministic across repair rounds.
    """
    if not enabled(c):return
    issue=scope_issue(c)
    if issue:raise ValueError(issue)
    daily=round(amount(c)*int(c.get("people") or 1),2)
    lunch=round(daily/2,2)
    for day in plan.get("days") or []:
        kept=[];slots={}
        for x in day.get("items") or []:
            meal=_kind(x)
            if meal is None:kept.append(x);continue
            if x.get("locked") or x.get("reserved") or (x.get("type") in FOOD_TYPES and v.required_place(x,c)):
                raise ValueError("已有指定或固定餐厅与自主餐食范围冲突，不会自动删除。")
            if meal not in MEAL_NAMES or meal in slots:continue
            a,b=v.parse_hm(x.get("start")),v.parse_hm(x.get("end"))
            if a is not None and b is not None and b-a>=45 and ((meal=="lunch" and 660<=a<=870) or (meal=="dinner" and a>=960)):
                slots[meal]=(x["start"],x["end"])
        dinner=("16:00","17:00") if float(c.get("daily_hours") or 0)<=7.5 else ("18:00","19:00")
        for meal,default,cost in (("lunch",("12:00","13:00"),lunch),("dinner",dinner,round(daily-lunch,2))):
            a,b=slots.get(meal,default)
            kept.append({"type":"rest","name":MEAL_NAMES[meal],"start":a,"end":b,
                         "self_arranged_meal":meal,"budget_item":"food","cost":cost,
                         "cost_basis":"estimated","reference_budget_cap":True,
                         "note":"用户自行落实餐食；本条金额为明确的全团餐食预算预留，非门店报价或已消费。"})
        kept.sort(key=lambda x:v.parse_hm(x.get("start")) if v.parse_hm(x.get("start")) is not None else 1440)
        day["items"]=kept
    # Unverified model tips must not offer specific restaurant/dish suggestions.
    plan["tips"]=[NOTICE,"按真实地点导航；用餐内容和地点由本人决定，预留时段不计入独立午休。"]


def audit(result):
    c=result.get("constraints") or {}
    if not enabled(c):return []
    faults=[];issue=scope_issue(c)
    if issue:return [issue]
    expected=round(amount(c)*int(c.get("people") or 1),2)
    for day in (result.get("itinerary") or {}).get("days") or []:
        label=f"第{day.get('day')}天"
        items=day.get("items") or []
        if any(x.get("type") in FOOD_TYPES or (x.get("type")=="attraction" and re.search(r"(餐厅|饭店|餐馆|咖啡店|奶茶店|烧烤店|小吃店)$",str(x.get("name") or ""))) for x in items):faults.append(label+"自主餐食范围内不应推荐具体餐厅")
        meals=[x for x in items if x.get("self_arranged_meal")]
        if {x.get("self_arranged_meal") for x in meals}!={"lunch","dinner"} or len(meals)!=2:
            faults.append(label+"自主餐食需包含独立午晚餐安排");continue
        total=0
        for x in meals:
            a,b=v.parse_hm(x.get("start")),v.parse_hm(x.get("end"));meal=x["self_arranged_meal"]
            if x.get("type")!="rest" or x.get("name")!=MEAL_NAMES[meal] or any(x.get(k) is not None for k in ("lng","lat")) or any(x.get(k) for k in ("address","route","route_minutes","photos","journal_photo","price_url","venue_url","menu","website")):
                faults.append(label+"自主餐食不得冒充实体地点或门店证据")
            if a is None or b is None or b-a<45 or not (660<=a<=870 if meal=="lunch" else a>=960):faults.append(label+"自主餐食时段不完整")
            try:
                cost=float(x.get("cost"))
                if not math.isfinite(cost) or cost<=0 or x.get("budget_item")!="food" or x.get("cost_basis")!="estimated" or x.get("price_pending") or x.get("reference_budget_cap") is not True:raise ValueError
                total+=cost
            except (TypeError,ValueError):faults.append(label+"自主餐食预算预留缺少明确依据")
        if abs(total-expected)>0.011:faults.append(label+"自主餐食预算预留与用户确认额度不一致")
    return faults
