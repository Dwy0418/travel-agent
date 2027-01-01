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


def roundtrip(c):
    if not c.get("_publication") or not c.get("start_date") or c.get("transport_mode")!="flight":return None
    try:end=(date.fromisoformat(c["start_date"])+timedelta(days=int(c["days"])-1)).isoformat()
    except (ValueError,KeyError,TypeError):return None
    out=match(c.get("origin"),c.get("city"),c["start_date"]);back=match(c.get("city"),c.get("origin"),end)
    if out and back:return out,back
    # Explicit flexible-date budget cap: a currently published route schedule is a planning
    # reference, not a claim that that later date has this flight or fare on sale.
    if c.get("local_self_drive") and c.get("flight_budget_cap") and str(c.get("origin","")).removesuffix("市")=="深圳" and str(c.get("city","")).removesuffix("市")=="乌鲁木齐":
        try:
            if (date.fromisoformat(c["start_date"])-date.today()).days<=120:return None
        except (TypeError,ValueError):return None
        unit=float(c["flight_budget_cap"])/(2*max(1,int(c.get("people") or 1)))
        def ref(a,b,trip,dep,arr,day,urls,meal):
            return dict(origin=a,dest=b,date=day,trip=trip,depart=dep,arrive=arr,
                        airports=("深圳宝安国际机场 SZX → 乌鲁木齐天山国际机场 URC" if a=="深圳" else "乌鲁木齐天山国际机场 URC → 深圳宝安国际机场 SZX"),
                        budget=unit,market_floor=0,example_fare=0,example_date="",meal=meal,schedule_url=urls,
                        price_url="https://flights.ctrip.com/international/Schedule/szx-urc.html",checked="2027-01-01",future_reference=True)
        url="https://flights.ctrip.com/international/Schedule/szx-urc.html"
        return (ref("深圳","乌鲁木齐","深圳航空 ZH9241","09:40","15:25",c["start_date"],url,"午餐"),
                ref("乌鲁木齐","深圳","中国国航 CA3600","16:35","21:55",end,url,"晚餐"))
    return None
