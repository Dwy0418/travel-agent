"""Worldwide Geoapify adapter.

Geoapify uses OpenStreetMap data and provides one API surface for geocoding,
places and walking/driving routes. Coordinates are WGS-84 (lon, lat).
"""
from __future__ import annotations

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


def search_poi(city: str, keyword: str, count: int, key: str, fetch: Fetch,
               center: tuple[float, float] | None = None) -> dict[str, Any]:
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
            name = _text(props.get("name"))
            if point is None or not name or any(p["name"] == name for p in pois):
                continue
            if country and props.get("country") and props["country"] != country:
                continue
            if city.endswith("市") and props.get("country_code") not in (None, "cn"):
                continue
            if keyword == "博物馆" and "旧址" in name:
                continue
            raw = (props.get("datasource") or {}).get("raw") or {}
            pois.append({
                "name": name, "address": _text(props.get("formatted")),
                "lng": point[0], "lat": point[1], "tel": _text(props.get("contact")),
                "open_time": _text(props.get("opening_hours")), "cost": None,
                "type": _text(props.get("categories")), "photos": [],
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
    if mode == "transit":
        return {"success": False, "mode": mode, "error": "Geoapify 暂不提供公交路线", "unknown": True}
    profile = {"walking": "walk", "driving": "drive"}.get(mode, "drive")
    try:
        data = fetch(f"{BASE}/v1/routing", {
            "waypoints": f"{origin_lat},{origin_lng}|{dest_lat},{dest_lng}",
            "mode": profile, "format": "json", "apiKey": key,
        })
        result = (data.get("results") or [None])[0]
        if not isinstance(result, dict):
            raise ValueError("没有可用路径")
        distance = float(result.get("distance"))
        duration = float(result.get("time"))
        if distance <= 0 or duration <= 0:
            raise ValueError("路线长度或用时无效")
        cost = 0.0 if mode == "walking" else round(max(10.0, distance / 1000 * 2.5), 1)
        return {"success": True, "mode": mode, "distance_m": round(distance),
                "duration_sec": round(duration), "cost_yuan": cost,
                "estimated": False, "cost_estimated": mode == "driving"}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "mode": mode, "error": f"Geoapify 路线失败：{type(exc).__name__}"}
