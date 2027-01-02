"""Worldwide Geoapify adapter.

Geoapify uses OpenStreetMap data and provides one API surface for geocoding,
places and walking/driving/cycling routes (public transport only where GTFS is
published). Coordinates are WGS-84 (lon, lat).
"""
from __future__ import annotations

import re
from typing import Any, Callable

BASE = "https://api.geoapify.com"
Fetch = Callable[[str, dict[str, Any]], dict[str, Any]]


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _point(properties: dict[str, Any], geometry: dict[str, Any] | None = None) -> tuple[float, float] | None:
    try:
        if properties.get("lon") is not None and properties.get("lat") is not None:
            return round(float(properties["lon"]), 6), round(float(properties["lat"]), 6)
        coords = (geometry or {}).get("coordinates") or []
        return round(float(coords[0]), 6), round(float(coords[1]), 6)
    except (IndexError, TypeError, ValueError):
        return None


def geocode(place_name: str, key: str, fetch: Fetch) -> dict[str, Any]:
    try:
        data = fetch(f"{BASE}/v1/geocode/search", {"text": place_name, "limit": 1, "apiKey": key})
        feature = (data.get("features") or [None])[0]
        if not isinstance(feature, dict):
            raise ValueError("没有找到地名")
        props = feature.get("properties") or {}
        point = _point(props, feature.get("geometry"))
        if point is None:
            raise ValueError("没有可用坐标")
        return {
            "success": True,
            "name": _text(props.get("formatted")) or place_name,
            "lng": point[0], "lat": point[1],
            "city": _text(props.get("city")) or _text(props.get("state")) or place_name,
            "country": _text(props.get("country")),
            "adcode": "",
            "coordinate_system": "WGS-84",
        }
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Geoapify 地名解析失败：{type(exc).__name__}"}


def _categories(keyword: str) -> str:
    return {
        "美食": "catering.restaurant",
        "酒店": "accommodation.hotel,accommodation.guest_house,accommodation.hostel",
        "公园": "leisure.park",
        "博物馆": "entertainment.museum",
        "景点": "tourism.sights,entertainment.culture,heritage",
    }.get(keyword, "tourism.sights,entertainment.culture,heritage")


def named_sight(keyword: str) -> bool:
    return bool(re.fullmatch(r"[\u4e00-\u9fff]{2,16}(?:基地|遗址|博物馆|博物院|公园|古镇|乐园|纪念馆|动物园|美术馆|景区|天池|峡谷|古城|湖|寺|塔|宫|陵|瀑布|草原|长城)", keyword))


def matches_sight(keyword: str, poi: dict[str, Any]) -> bool:
    title = _text(poi.get("name"))
    category = _text(poi.get("type")).lower()
    if any(w in title + category for w in ("公交", "地铁", "停车", "交通设施", "public_transport",
                                            "餐厅", "酒店", "住宿", "restaurant", "accommodation", "游客中心", "售票处", "售票点", "交通服务")):
        return False
    # A street named after a scenic place is not that attraction.
    if title!=keyword and re.search(r"(?:路|街|大道|巷|停车场|服务区)$",title) and not any(w in category for w in ("风景名胜","公园","旅游景点","tourism.attraction")):
        return False
    if any(w in category for w in ("道路","road","street","地名地址信息")) and title!=keyword:return False
    from . import poi_identity
    identity=poi_identity.match(keyword,poi)
    if identity is not None:return identity
    return keyword in title or (len(keyword) >= 4 and keyword[:-2] in title and title.endswith(keyword[-2:]))


def visitor_candidate(poi: dict[str, Any]) -> bool:
    """普通游客的候选仅保留非内部场所，排除同名站点和校内设施。"""
    if _text(poi.get("access")).lower() in {"private", "no", "permit", "employees", "members"}:
        return False
    name = _text(poi.get("name"))
    kind = _text(poi.get("type")).lower()
    # AP-HP 只在不同医院举办临展，没有可常年参观的固定馆址。
    # https://www.aphp.fr/musee-de-lap-hp
    if re.match(r"^https?://(?:www\.)?aphp\.fr/musee(?:-de-lap-hp)?/?(?:[?#].*)?$",
                _text(poi.get("website")), re.I):
        return False
    if _text(poi.get("open_time")).lower() in ("off", "closed", "暂停开放", "永久关闭"):
        return False
    if any(w in kind for w in ("public_transport", "交通设施", "education.school", "education.kindergarten")):
        return False
    return not re.search(r"(?:小学|中学|高中|幼儿园|校史馆|校史博物馆|职工食堂|员工餐厅|学生食堂|校内食堂|"
                         r"(?:大学|学院).*食堂|公交站|地铁站|停车场)$|(?:小学|中学|高中).*食堂|"
                         r"\b(?:high school|middle school|primary school|school cafeteria)\b", name, re.I)


def search_poi(city: str, keyword: str, count: int, key: str, fetch: Fetch,
               center: tuple[float, float] | None = None, exact_search: bool = False) -> dict[str, Any]:
    try:
        country = ""
        if center is None:
            geo = geocode(city, key, fetch)
            if not geo.get("success"):
                return geo
            center = (float(geo["lng"]), float(geo["lat"]))
            country = geo.get("country", "")
        lon, lat = center
        limit = max(1, min(int(count or 5), 10))
        named = exact_search or named_sight(keyword)
        if named:
            data = fetch(f"{BASE}/v1/geocode/search", {
                "text": f"{city} {keyword}", "lang": "zh", "limit": 8,
                "filter": f"circle:{lon},{lat},{150000 if exact_search else 80000}", "apiKey": key,
            })
        else:
            data = fetch(f"{BASE}/v2/places", {
                "categories": _categories(keyword),
                "filter": f"circle:{lon},{lat},20000",
                "bias": f"proximity:{lon},{lat}",
                "limit": min(30, limit * 3),
                "apiKey": key,
            })
        pois: list[dict[str, Any]] = []
        for feature in data.get("features") or []:
            if not isinstance(feature, dict):
                continue
            props = feature.get("properties") or {}
            point = _point(props, feature.get("geometry"))
            raw = (props.get("datasource") or {}).get("raw") or {}
            name = _text(raw.get("name:zh-Hans") or raw.get("name:zh") or props.get("name"))
            if point is None or not name or any(p["name"] == name for p in pois):
                continue
            if named:
                category = _text(props.get("category"))
                if not category.startswith(("entertainment.", "tourism.", "leisure.", "heritage.", "building.cultural", "natural.", "natural", "landmark")):
                    continue
                if not matches_sight(keyword, {"name": name, "type": category}):
                    continue
            if country and props.get("country") and props["country"] != country:
                continue
            if city.endswith("市") and props.get("country_code") not in (None, "cn"):
                continue
            if keyword == "博物馆" and "旧址" in name:
                continue
            if not visitor_candidate({"name": name, "type": props.get("categories") or props.get("category"),
                                      "access": raw.get("access")}):
                continue
            pois.append({
                "name": name, "address": _text(props.get("formatted")),
                "lng": point[0], "lat": point[1], "tel": _text(props.get("contact")),
                "open_time": _text(props.get("opening_hours") or raw.get("opening_hours")), "cost": None,
                "type": _text(props.get("categories") or props.get("category")), "photos": [],
                "indoor": True if keyword == "博物馆" else None,
                "cuisine": _text(props.get("cuisine")),
                "place_id": _text(props.get("place_id")),
                "fee": _text(raw.get("fee")), "charge": _text(raw.get("charge")),
                "menu": _text(raw.get("website:menu") or raw.get("contact:menu")),
                "website": _text(props.get("website") or raw.get("website") or raw.get("contact:website")),
                "wikidata": _text(raw.get("wikidata")),
                "name_en": _text(raw.get("name:en")),
                "price_source": "Geoapify / OpenStreetMap",
            })
            if len(pois) == limit:
                break
        if not pois:
            return {"success": False, "error": "Geoapify 没有找到地点"}
        return {"success": True, "city": city, "keyword": keyword,
                "count": len(pois), "pois": pois}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Geoapify POI 搜索失败：{type(exc).__name__}"}


def plan_route(origin_lng: float, origin_lat: float, dest_lng: float, dest_lat: float,
               mode: str, key: str, fetch: Fetch) -> dict[str, Any]:
    #: Geoapify 的 routing 一共这几种出行方式；transit 依赖当地 GTFS，没数据的城市会返回 400
    profile = {"walking": "walk", "driving": "drive", "bicycle": "bicycle",
               "transit": "transit"}.get(mode, "drive")
    try:
        data = fetch(f"{BASE}/v1/routing", {
            "waypoints": f"{origin_lat},{origin_lng}|{dest_lat},{dest_lng}",
            "mode": profile, "format": "json", "apiKey": key,
        })
        result = (data.get("results") or [None])[0]
        if not isinstance(result, dict):
            message = str(data.get("message") or "").strip()
            raise ValueError(message or "没有可用路径")
        distance = float(result.get("distance"))
        duration = float(result.get("time"))
        if distance <= 0 or duration <= 0:
            raise ValueError("路线长度或用时无效")
        cost = 0.0 if mode == "walking" else round(max(10.0, distance / 1000 * 2.5), 1)
        if mode == "transit":
            legs = [{"mode": str(leg.get("mode") or "")}
                    for leg in (result.get("legs") or []) if isinstance(leg, dict)]
            return {"success": True, "mode": mode, "distance_m": round(distance),
                    "duration_sec": round(duration), "cost_yuan": round(max(2.0, distance / 1000 * 0.6), 1),
                    "estimated": False, "cost_estimated": True, "provider": "geoapify",
                    "legs": legs}
        return {"success": True, "mode": mode, "distance_m": round(distance),
                "duration_sec": round(duration), "cost_yuan": cost,
                "estimated": False, "cost_estimated": mode != "walking"}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "mode": mode, "error": f"Geoapify 路线失败：{type(exc).__name__}"}
