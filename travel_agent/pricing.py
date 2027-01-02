"""按本次行程查询价格。未知价格不计入小计，禁止用模型生成的金额代替报价。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import math
import re
import unicodedata
from datetime import date, timedelta

from . import config, hotels, official, osm_map, tools, place_sources


def _positive(value):
    number = tools._to_float(value)
    return number if number and math.isfinite(number) and number > 0 else None


def _name(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(value or "")).casefold())


def _nearby(item, name, lng, lat):
    if not _name(name) or _name(name) != _name(item.get("name")):
        return False
    if None in (lng, lat, item.get("lng"), item.get("lat")):
        return False
    return tools.haversine_m(item["lng"], item["lat"], lng, lat) <= 250


def _official(item, city, poi, kind):
    found = official.lookup(poi, city, kind)
    if not found:
        return None
    unit, currency, url, is_menu_estimate = found
    item["price_url"] = url
    if unit == 0:
        return 0, "场馆官网标注免费，特展另计"
    label = "人均参考" if kind == "food" else "成人全价票参考"
    if is_menu_estimate:
        label = "菜单主菜参考价，每人一份，未含饮料及配菜"
        item["menu_estimate"] = True
    return _amount(f"{unit} {currency}", "官网", label)


def _amap_meal(item, city, poi):
    if poi.get("price_source") == "高德地点搜索" and _positive(poi.get("cost")):
        return _positive(poi["cost"]), "高德人均消费"
    if not config.AMAP_KEY:
        return None, "未取得该店人均消费"
    data = tools._get_json(tools.AMAP_BUSINESS, {
        "key": config.AMAP_KEY, "keywords": item["name"], "region": city, "city_limit": "true",
        "types": "050000", "show_fields": "business", "page_size": 5,
    }, timeout=5, retries=0)
    for place in data.get("pois") or []:
        point = tools._text(place.get("location")).split(",")
        if len(point) != 2 or not _nearby(item, place.get("name"), *map(tools._to_float, point)):
            continue
        price = _positive((place.get("business") or {}).get("cost"))
        if price:
            return price, "高德人均消费"
    return None, "未查到匹配门店的人均消费"


def _meal(item, city, poi):
    """官网优先，地图仅补充同店明确人均价。"""
    found = _official(item, city, poi, "food")
    if found:
        return found
    if not any(poi.get(k) for k in ("place_id", "price_source", "charge", "menu", "website", "type")):
        return None, "没有可核对的门店资料"
    if not config.is_overseas(city):
        try:
            price, label = _amap_meal(item, city, poi)
            if price is not None:
                return price, label
        except (tools.ToolError, TypeError, ValueError, AttributeError):
            pass
    charge = str(poi.get("charge") or "").strip()
    menu = poi.get("menu")
    if not charge and (poi.get("place_id") or not poi.get("price_source")) and config.GEOAPIFY_API_KEY and item.get("lng") is not None and item.get("lat") is not None:
        params = {"apiKey": config.GEOAPIFY_API_KEY}
        if poi.get("place_id"):
            params["id"] = poi["place_id"]
        else:
            lng, lat = item["lng"], item["lat"]
            if not config.is_overseas(city):
                lng, lat = osm_map.gcj_to_wgs(lng, lat)
            params.update(lon=lng, lat=lat)
        data = tools._get_json("https://api.geoapify.com/v2/place-details",
                               params, timeout=6, retries=0)
        for feature in data.get("features", []):
            props = feature.get("properties") or {}
            if poi.get("place_id") and props.get("place_id") != poi["place_id"]:
                continue
            raw = (props.get("datasource") or {}).get("raw") or {}
            if not poi.get("place_id"):
                lng, lat = tools._to_float(props.get("lon")), tools._to_float(props.get("lat"))
                if lng is not None and lat is not None and not config.is_overseas(city):
                    lng, lat = osm_map.wgs_to_gcj(lng, lat)
                name = raw.get("name:zh-Hans") or raw.get("name:zh") or props.get("name")
                if not _nearby(item, name, lng, lat):
                    continue
            charge = str(raw.get("charge") or "").strip()
            menu = raw.get("website:menu") or menu
            detail = dict(poi, website=props.get("website") or raw.get("website") or raw.get("contact:website"), menu=menu)
            if (detail["website"] or menu) and (detail["website"], menu) != (poi.get("website"), poi.get("menu")):
                found = _official(item, city, detail, "food")
                if found:
                    return found
            break
    if official.safe_url(menu):
        item["menu_url"] = official.safe_url(menu)
    if not re.fullmatch(r"\d+(?:\.\d+)?\s+[A-Z]{3}/person", charge):
        return None, "未查到该店明确的人均消费"
    return _amount(charge, "Geoapify / OpenStreetMap", "人均收费参考")


def _ticket(poi):
    source = poi.get("price_source") or "OpenStreetMap"
    fee = str(poi.get("fee") or "").lower()
    charge = str(poi.get("charge") or "").strip()
    if fee == "no" and not charge:
        return 0, f"{source} 标注免费，特殊展览另计"
    if fee == "no":
        return None, "未查到明确门票金额"
    return _amount(charge, source, "门票参考价")


def _amount(charge, source, label):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s+([A-Z]{3})(?:/person)?", charge)
    if not match:
        return None, "未查到明确金额"
    unit, currency = float(match[1]), match[2]
    if not math.isfinite(unit) or unit <= 0:
        return None, "票价无效"
    if currency == "CNY":
        return unit, f"{source} {label}"
    fx = tools._get_json("https://api.frankfurter.dev/v1/latest",
                         {"base": currency, "symbols": "CNY"}, timeout=5, retries=0)
    rate = _positive((fx.get("rates") or {}).get("CNY"))
    if fx.get("base") != currency or not rate or not fx.get("date"):
        return None, "未取得有效汇率"
    return unit * rate, f"{source} {label} {unit:g} {currency}/人，按 {fx['date']} 汇率换算"


def _quote(item, poi, city, kind, check_in, people, rooms):
    try:
        if kind == "hotel":
            offer = official.room_offer(poi, check_in, people, rooms)
            if offer:
                amount,currency,url = offer
                price = _amount(f"{amount} {currency}", "酒店官网", "每间每晚参考价")
                if price[0] is not None:
                    item["price_url"] = url
                    return price, {"price_url": url}
            price = hotels.quote(poi, check_in, people, rooms)
            if price[0] is not None and poi.get("hotel_url"):
                item["price_url"] = poi["hotel_url"]
        elif kind == "food":
            price = _meal(item, city, poi)
        else:
            fact=place_sources.price(poi or item,city,check_in)
            if fact:
                extra={"price_url":fact["price_url"]}
                if fact.get("hours"): extra["open_time"]=fact["hours"]
                if fact.get("booking"): extra["needs_booking"]=True
                for field in ("booking_url","booking_note","booking_required","opening_url","booking_source","official_address","official_location_url"):
                    if fact.get(field): extra[field]=fact[field]
                seasonal = " · 上季公开参考价" if str(check_in) > fact["valid_to"] else ""
                return (fact["price"]+(fact.get("vehicle_fee",0)/max(1,people) if item.get("local_self_drive") else 0),fact["source"]+seasonal),extra
            price = _official(item, city, poi, kind)
            if not price:
                page = official.price_page(poi, city)
                if page:
                    item["venue_url"] = page
                price = _ticket(poi)
                if price[0] is None and poi.get("place_id") and config.GEOAPIFY_API_KEY:
                    data = tools._get_json("https://api.geoapify.com/v2/place-details",
                        {"id":poi["place_id"], "apiKey":config.GEOAPIFY_API_KEY}, timeout=5,retries=0)
                    for feature in data.get("features", []):
                        props = feature.get("properties") or {}
                        if props.get("place_id") != poi["place_id"]:
                            continue
                        raw = (props.get("datasource") or {}).get("raw") or {}
                        price = _ticket(dict(poi,fee=raw.get("fee"),charge=raw.get("charge")))
                        if price[0] is not None:
                            break
        if not item.get("price_url") and not item.get("menu_url") and not item.get("venue_url"):
            item["venue_url"] = official.safe_url(poi.get("website"))
        return price, {k: item[k] for k in ("price_url", "menu_url", "menu_estimate", "venue_url") if item.get(k)}
    except (tools.ToolError, KeyError, ValueError, TypeError, OverflowError, AttributeError):
        return (None, "价格查询失败"), {k: item[k] for k in ("price_url", "menu_url", "venue_url") if item.get(k)}


def compare_hotels(candidates, ref, constraints, cache):
    """在路线计算前比较附近酒店的首晚报价，避免把其他酒店的价格套给原酒店。"""
    if not constraints.get("start_date") or ref.get("lng") is None or ref.get("lat") is None:
        return None
    def distance(p):
        return tools.haversine_m(ref["lng"], ref["lat"], p["lng"], p["lat"])

    max_distance=10000 if constraints.get("_publication") else 6000
    nearby = sorted((p for p in candidates if (p.get("hotel_key") or p.get("website")) and distance(p) <= max_distance), key=distance)[:6]
    if not nearby:
        return None
    items = [dict(name=p["name"], lng=p["lng"], lat=p["lat"], type="hotel",query_city=p.get("query_city")) for p in nearby]
    apply({"days": [{"items": items}]}, constraints, [("酒店", p) for p in nearby], cache)
    offers = [(p, it["cost"]) for p, it in zip(nearby, items) if not it.get("price_pending") and _positive(it.get("cost"))]
    if not offers:
        return None
    cap = constraints.get("hotel_per_night")
    if cap:
        offers = [(p, price) for p, price in offers if price <= cap * constraints["rooms"]]
        if not offers:
            return None
    if constraints.get("budget_style") == "省钱优先" or constraints.get("hotel_style") == "省钱实用":
        return min(offers, key=lambda offer: offer[1])[0]
    cheapest = min(price for _, price in offers)
    return min(offers, key=lambda offer: distance(offer[0]) / 1000 + offer[1] / cheapest)[0]


def apply(itinerary, constraints, candidates, cache=None):
    """并行查询同一批行程，重复地点和同条件重排共享本次查询结果。"""
    city = constraints["city"]
    people, rooms = constraints["people"], constraints["rooms"]
    if cache is None:
        cache = {}
    jobs, pending = {}, []
    for index, day, item in tools.iter_cost_items(itinerary):
        kind = item.get("type")
        if kind == "meal":
            kind = "food"
        if kind not in ("hotel", "food", "attraction"):
            continue
        name = item.get("name")
        poi = next((p for _, p in candidates if p.get("name") == name and p.get("lng") == item.get("lng")
                    and p.get("lat") == item.get("lat")), {})
        check_in = None
        if kind in ("hotel","attraction"):
            try:
                check_in = (date.fromisoformat(day["date"]) if day.get("date") else
                            date.fromisoformat(constraints["start_date"]) + timedelta(days=index))
            except (KeyError, ValueError, TypeError, OverflowError):
                pass
        if kind=="hotel" and constraints.get("confirmed_hotel"):
            from . import confirmed_stay
            poi=next((p for _,p in candidates if p.get("name")==name and p.get("lng")==item.get("lng") and p.get("lat")==item.get("lat") and p.get("confirmed_stay_map_provider") and confirmed_stay.matches(p,constraints)),{})
            proof=poi.get("confirmed_stay_map_provider")
            value=confirmed_stay.price(item,constraints,check_in)
            for field in ("price_url","booking_url","booking_note","unit_price","price_quantity","price_currency"):
                item.pop(field,None)
            valid=proof in ("amap","tencent","geoapify","osm") and value is not None
            item.update(cost=value if valid else None,cost_basis="user_confirmed" if valid else "unknown",
                        price_pending=not valid,priced_by_agent=True,budget_item="hotel",
                        user_confirmed_hotel=valid,confirmed_stay_map_provider=proof,locked=True,
                        price_note=confirmed_stay.NOTICE if valid else "已订住宿与确认日期/门店不匹配",
                        note=confirmed_stay.NOTICE if valid else "已订住宿与确认日期/门店不匹配")
            continue
        quote_city = poi.get("query_city") or item.get("query_city") or city
        key = (quote_city, kind, name, item.get("lng"), item.get("lat"), poi.get("hotel_key"), check_in, people, rooms)
        clean = {k: item.get(k) for k in ("name", "lng", "lat")}
        clean["local_self_drive"]=bool(constraints.get("local_self_drive"))
        if key not in cache:
            jobs[key] = (clean, poi, quote_city, kind, check_in, people, rooms)
        pending.append((item, key, rooms if kind == "hotel" else people))

    with ThreadPoolExecutor(max_workers=6) as workers:
        futures = {key: workers.submit(_quote, *args) for key, args in jobs.items()}
        for key, future in futures.items():
            cache[key] = future.result()

    for item, key, qty in pending:
        (value, label), links = cache[key]
        item.pop("reference_budget_cap",None)
        matched=[p for _,p in candidates if p.get("name")==item.get("name") and p.get("lng")==item.get("lng") and p.get("lat")==item.get("lat")]
        poi=next((p for p in matched if p.get("hotel_quality_evidence")),matched[0] if matched else {})
        if key[1]=="hotel":
            for field in ("hotel_quality_note","hotel_quality_url","hotel_quality_evidence"):item.pop(field,None)
        if key[1]=="hotel" and poi.get("hotel_quality_note"):
            item["hotel_quality_note"]=poi["hotel_quality_note"]
            item["hotel_quality_url"]=poi.get("hotel_quality_url")
            if poi.get("hotel_quality_evidence"):item["hotel_quality_evidence"]=dict(poi["hotel_quality_evidence"])
            when=key[-3]
            if value is None and constraints.get("local_self_drive") and when and (when-date.today()).days>120 and poi.get("reference_hotel_cap"):
                value=float(poi["reference_hotel_cap"])
                label="该远期日期采用每间房预订预算上限，非实际房价或库存，超上限改同品质备选"
                links=dict(links,price_url=poi["hotel_quality_url"])
                item["reference_budget_cap"]=True
        previous = str(item.get("price_note") or "")
        note = str(item.get("note") or "")
        if previous:
            note = note.removesuffix(previous).rstrip(" ·")
        for field in ("unit_price", "price_quantity", "price_currency", "price_url", "menu_url", "menu_estimate", "venue_url", "booking_url", "booking_note", "booking_required", "opening_url", "booking_source", "official_address", "official_location_url"):
            item.pop(field, None)
        item.update(priced_by_agent=True, cost=None, cost_basis="unknown", price_pending=True, **links)
        item["budget_item"] = key[1]
        if value is not None:
            item.update(cost=round(value * qty, 1), cost_basis="estimated" if value else "free",
                        price_pending=False, unit_price=value, price_quantity=qty, price_currency="CNY")
            if value:
                label += f" · ¥{value:.2f} × {qty}"
        item["price_note"] = label
        item["note"] = " · ".join(filter(None, (note, label)))

def priced_restaurants(candidates, constraints, cache):
    """Quote nearby eligible venues once per request, before route calculation."""
    from . import dining
    candidates = [p for p in candidates if dining.main_meal_venue(p)]
    if not candidates:
        return []
    items = [dict(name=p["name"],lng=p["lng"],lat=p["lat"],type="food") for p in candidates]
    apply({"days":[{"items":items}]}, constraints, [("美食",p) for p in candidates], cache)
    return [p for p,it in zip(candidates,items) if it.get("cost") and it["cost"] > 0]
