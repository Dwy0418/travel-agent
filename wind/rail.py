"""Date-specific French rail connections for the itinerary."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import requests
from travel_agent import config, transit, pricing, tools

STATIONS = {
    "里昂": ("Lyon Part Dieu", "lyon", "45.7606,4.859"),
    "巴黎": ("Paris Gare de Lyon", "paris", "48.8443,2.3739"),
}

def fare_for_trip(trip, people):
    # Use a published full-trip fare only when currency and per-passenger basis are explicit.
    fare = trip.get("fare")
    if not isinstance(fare, dict) or fare.get("currency") != "EUR" or fare.get("perPassenger") is not True:
        return {}
    amount = tools._to_float(fare.get("amount"))
    if not amount or amount <= 0:
        return {}
    value, label = pricing._amount(f"{amount} EUR", "Transitous", "单程参考价")
    if value is None:
        return {}
    return dict(cost=round(value*people, 1),price_pending=False,cost_basis="estimated",price_source=label)

def published_range(a, b, train, people):
    """SNCF publishes a fare band per route, not a quote for a particular departure."""
    operator = next((x for x in ("TGV INOUI","OUIGO") if train.startswith(x)), None)
    if not operator:
        return {}
    url = "https://ressources.data.sncf.com/api/explore/v2.1/catalog/datasets/tarifs-tgv-inoui-ouigo/records"
    where = (f"gare_origine='{a.upper()}' AND gare_destination='{b.upper()}' "
             f"AND transporteur='{operator}' AND classe='2' AND profil_tarifaire='Tarif Normal'")
    response = requests.get(url,params={"where":where,"limit":10},timeout=7)
    response.raise_for_status()
    rows = response.json().get("results", [])
    if len(rows) != 1:
        return {}
    row = rows[0]
    low,high = float(row["prix_minimum"]),float(row["prix_maximum"])
    if not 0 < low <= high:
        return {}
    note = f"SNCF {operator} 二等座普通票区间 · 每人 €{low:g}–{high:g} · {people}人 €{low*people:g}–{high*people:g} · 非当日成交价"
    return dict(price_source=note,price_url=response.url,rail_low=low*people,rail_high=high*people)

def connection(origin, dest, day, direction, earliest, people):
    a, slug_a, point_a = STATIONS[origin]
    b, slug_b, point_b = STATIONS[dest]
    url = f"https://www.sncf-connect.com/train/horaires/{slug_a}/{slug_b}"
    label = "去程" if direction == "outbound" else "返程"
    item = dict(type="transport", long_haul=direction, name=f"{label}：{a} → {b}（直达列车）",
                note="旅行日班次与票价待确认", cost_basis="unknown", price_pending=True, venue_url=url)
    try:
        local = ZoneInfo("Europe/Paris")
    except ZoneInfoNotFoundError:
        # Windows installations may not include IANA time zone data.
        local = timezone(timedelta(hours=1))
        if day[5:7] not in ("01","02","11","12"):
            return item
    when = datetime.fromisoformat(day+"T"+earliest).replace(tzinfo=local)
    params = dict(fromPlace=point_a, toPlace=point_b, time=when.astimezone(timezone.utc).isoformat(),
                  numItineraries=6, preTransitModes="WALK", postTransitModes="WALK")
    try:
        response = requests.get(config.TRANSITOS_BASE_URL, params=params, headers=transit.HEADERS, timeout=10)
        response.raise_for_status()
        choices = []
        for trip in response.json().get("itineraries", []):
            legs = [x for x in trip["legs"] if x["mode"] != "WALK"]
            if len(legs) != 1:
                continue
            leg = legs[0]
            if leg["mode"] not in ("HIGHSPEED_RAIL","LONG_DISTANCE","RAIL") or not leg.get("tripShortName"):
                continue
            if not leg["from"]["name"].startswith(a) or not leg["to"]["name"].startswith(b):
                continue
            start,end = [datetime.fromisoformat(leg[key].replace("Z","+00:00")).astimezone(local) for key in ("startTime","endTime")]
            if start >= when and end.date() == when.date():
                choices.append((start,end,leg["routeShortName"],trip))
        if choices:
            start,end,train,trip = min(choices,key=lambda row: row[0])
            item.update(name=f"{label}：{a} → {b} · {train}", start=start.strftime("%H:%M"), end=end.strftime("%H:%M"),
                        note="Transitous 当日时刻表 · 法国当地时间 · 票价及余票待核实")
            fare = fare_for_trip(trip, people)
            if not fare:
                item.update(published_range(a,b,train,people))
            if fare:
                item.update(fare)
                item["note"] = "Transitous 当日时刻表 · 法国当地时间 · 余票待核实"
    except (requests.RequestException, ValueError, KeyError, TypeError, tools.ToolError):
        pass
    return item

def add_rail(plan, payload):
    if {plan["origin"],plan["city"]} != set(STATIONS) or payload.get("transport_mode") not in ("auto","train","high_speed"):
        return
    days = plan["days"]
    first,last = days[0]["items"], days[-1]["items"]
    first_time = min((x["start"] for x in first if x.get("start")),default="10:00")
    last_time = max((x["end"] for x in last if x.get("end")),default="17:00")
    earliest = (datetime.fromisoformat(days[-1]["date"]+"T"+last_time)+timedelta(hours=1)).strftime("%H:%M")
    for index,direction,a,b,time in [(0,"outbound",plan["origin"],plan["city"],"06:00"),(-1,"inbound",plan["city"],plan["origin"],earliest)]:
        rows = days[index]["items"]
        if any(x.get("long_haul")==direction for x in rows):
            continue
        leg = connection(a,b,days[index]["date"],direction,time,plan["people"])
        if index == 0 and leg.get("end") and (datetime.fromisoformat(days[0]["date"]+"T"+leg["end"])+timedelta(hours=1)).strftime("%H:%M") > first_time:
            plan["issues"].append("去程抵达后到首站不足一小时，需提前出发或推迟首站")
        rows.insert(0 if index == 0 else len(rows),leg)

