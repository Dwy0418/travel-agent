"""Date-limited public flight timetable and conservative market-fare references.

A route-market reference is not a quotation for an individual seat. Expired or unrelated facts never apply.
"""
from datetime import date,timedelta

RECORDS=(
    {"origin":"深圳","dest":"乌鲁木齐","date":"2027-01-01","trip":"深圳航空 ZH9243","depart":"08:40","arrive":"14:35","airports":"深圳宝安国际机场 SZX → 乌鲁木齐天山国际机场 URC","budget":1000,"market_floor":500,"example_fare":643,"example_date":"2027-01-02","meal":"午餐","schedule_url":"https://flyteam.jp/flightnumber/ZH9243","price_url":"https://m.ly.com/travel/flight/SZX-URC","checked":"2027-01-01"},
    {"origin":"乌鲁木齐","dest":"深圳","date":"2027-01-06","trip":"南方航空 CZ5796","depart":"16:05","arrive":"21:15","airports":"乌鲁木齐天山国际机场 URC → 深圳宝安国际机场 SZX","budget":1600,"market_floor":840,"example_fare":1410,"example_date":"2027-01-01","meal":"晚餐","schedule_url":"https://www.flight.info/CZ5796","price_url":"https://m.ly.com/travel/flight/URC-SZX","checked":"2027-01-01"},
)

def match(origin,dest,when):
    norm=lambda s:str(s or "").removesuffix("市")
    return next((r for r in RECORDS if norm(origin)==r["origin"] and norm(dest)==r["dest"] and str(when)==r["date"]),None)


def reference_issue(c):
    """An explicit all-travelers return-flight reserve is not a purchased fare."""
    if c.get("flight_reference_only") is not True:return ""
    from math import isfinite
    try:
        from . import budget_intent
        amount=float(c.get("flight_budget_cap"));total=budget_intent.effective_cap(c)
        valid=not isinstance(c.get("flight_budget_cap"),bool) and isfinite(amount) and amount>0 and isfinite(total) and (not total or amount<total)
        if date.fromisoformat(str(c.get("start_date")))<date.today():valid=False
    except (TypeError,ValueError,OverflowError):valid=False
    norm=lambda x:str(x or "").removesuffix("市")
    if c.get("transport_mode")!="flight" or c.get("local_only") or norm(c.get("origin"))!="深圳" or norm(c.get("city"))!="乌鲁木齐":return "公开航线参考目前只支持深圳往返乌鲁木齐；不猜测其他航线时刻或价格。"
    return "请明确填写全团往返机票参考预算上限（大于零、低于全团总预算），并确认计划日期。" if not valid else ""


def roundtrip(c):
    if not c.get("_publication") or not c.get("start_date") or c.get("transport_mode")!="flight":return None
    try:end=(date.fromisoformat(c["start_date"])+timedelta(days=int(c["days"])-1)).isoformat()
    except (ValueError,KeyError,TypeError):return None
    if c.get("flight_reference_only") is True and reference_issue(c):return None
    out=match(c.get("origin"),c.get("city"),c["start_date"]);back=match(c.get("city"),c.get("origin"),end)
    if out and back:return out,back
    # Explicit flexible-date budget cap: a currently published route schedule is a planning
    # reference, not a claim that that later date has this flight or fare on sale.
    if (c.get("local_self_drive") or c.get("flight_reference_only") is True) and c.get("flight_budget_cap") and str(c.get("origin","")).removesuffix("市")=="深圳" and str(c.get("city","")).removesuffix("市")=="乌鲁木齐":
        if c.get("flight_reference_only") is True and reference_issue(c):return None
        try:
            if not c.get("flight_reference_only") and (date.fromisoformat(c["start_date"])-date.today()).days<=120:return None
        except (TypeError,ValueError):return None
        unit=float(c["flight_budget_cap"])/(2*max(1,int(c.get("people") or 1)))
        def ref(a,b,trip,dep,arr,day,schedule_url,price_url,meal):
            return dict(origin=a,dest=b,date=day,trip=trip,depart=dep,arrive=arr,
                        airports=("深圳宝安国际机场 SZX → 乌鲁木齐天山国际机场 URC" if a=="深圳" else "乌鲁木齐天山国际机场 URC → 深圳宝安国际机场 SZX"),
                        budget=unit,market_floor=0,example_fare=0,example_date="",meal=meal,schedule_url=schedule_url,
                        price_url=price_url,checked="2027-01-01",future_reference=True)
        return (ref("深圳","乌鲁木齐","深圳航空 ZH9241","09:40","15:25",c["start_date"],
                    "https://flyteam.jp/flightnumber/ZH9241","https://m.ly.com/travel/flight/SZX-URC","午餐"),
                ref("乌鲁木齐","深圳","中国国航 CA3600","16:35","21:55",end,
                    "https://flyteam.jp/en/flightnumber/CA3600","https://m.ly.com/travel/flight/URC-SZX","晚餐"))
    return None
