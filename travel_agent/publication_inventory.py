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
    return " / ".join(f"{day[5:]} ¥{price:g}" for day,price in sorted(rates.get(key(p),{}).items()))
