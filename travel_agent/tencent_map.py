"""Tencent Location Service WebService adapter. Public coordinates remain (lng, lat)."""
from __future__ import annotations

from typing import Any, Callable

BASE = "https://apis.map.qq.com"
Fetch = Callable[[str, dict[str, Any]], dict[str, Any]]


def _value(raw: Any) -> str:
    return str(raw).strip() if isinstance(raw, (str, int, float)) else ""


def _coordinate(raw: Any) -> tuple[float, float] | None:
    if not isinstance(raw, dict):
        return None
    try:
        lng, lat = float(raw["lng"]), float(raw["lat"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (-180 <= lng <= 180 and -90 <= lat <= 90):
        return None
    return round(lng, 6), round(lat, 6)


def _message(data: dict[str, Any]) -> str:
    return _value(data.get("message")) or "接口返回错误"


def geocode(place_name: str, key: str, fetch: Fetch) -> dict[str, Any]:
    try:
        data = fetch(f"{BASE}/ws/geocoder/v1/", {"key": key, "address": place_name})
        if data.get("status") != 0:
            raise ValueError(_message(data))
        result = data.get("result") or {}
        point = _coordinate(result.get("location"))
        if point is None:
            raise ValueError("没有可用坐标")
        address = result.get("address_components") or {}
        admin = result.get("ad_info") or {}
        return {
            "success": True,
            "name": _value(result.get("title")) or place_name,
            "lng": point[0],
            "lat": point[1],
            "city": _value(address.get("city")) or _value(address.get("province")),
            "adcode": _value(admin.get("adcode")),
            "coordinate_system": "GCJ-02",
        }
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"腾讯地名解析失败：{exc}"}


def search_poi(city: str, keyword: str, count: int, key: str, fetch: Fetch) -> dict[str, Any]:
    try:
        count = max(1, min(int(count or 5), 10))
        data = fetch(
            f"{BASE}/ws/place/v1/search",
            {"key": key, "keyword": keyword, "boundary": f"region({city},0)",
             "page_size": count, "page_index": 1},
        )
        if data.get("status") != 0:
            raise ValueError(_message(data))
        pois = []
        for raw in (data.get("data") or [])[:count]:
            if not isinstance(raw, dict):
                continue
            point = _coordinate(raw.get("location"))
            if point is None:
                continue
            pois.append({
                "name": _value(raw.get("title")),
                "address": _value(raw.get("address")),
                "lng": point[0], "lat": point[1],
                "tel": _value(raw.get("tel")),
                "open_time": "", "cost": None,
                "type": _value(raw.get("category")),
                "photos": [],
            })
        if not pois:
            raise ValueError("没有找到地点")
        return {"success": True, "city": city, "keyword": keyword,
                "count": len(pois), "pois": pois}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"腾讯POI搜索失败：{exc}"}


def plan_route(origin_lng: float, origin_lat: float, dest_lng: float, dest_lat: float,
               mode: str, key: str, fetch: Fetch) -> dict[str, Any]:
    try:
        data = fetch(
            f"{BASE}/ws/direction/v1/{mode}/",
            {"key": key, "from": f"{origin_lat:.6f},{origin_lng:.6f}",
             "to": f"{dest_lat:.6f},{dest_lng:.6f}"},
        )
        if data.get("status") != 0:
            raise ValueError(_message(data))
        routes = (data.get("result") or {}).get("routes") or []
        route = routes[0] if routes else None
        if not isinstance(route, dict):
            raise ValueError("没有可用路径")
        distance = float(route["distance"])
        duration = float(route["duration"])
        if distance < 0 or duration < 0:
            raise ValueError("路径数据异常")
        fare = route.get("taxi_fare") or {}
        if mode == "walking":
            cost = 0.0
        elif mode == "driving":
            cost = float(fare["fare"]) if isinstance(fare, dict) and fare.get("fare") is not None else round(max(10.0, distance / 1000 * 2.5), 1)
        else:
            price = route.get("price")
            cost = float(price) if price is not None else round(max(2.0, distance / 1000 * 0.3), 1)
        return {"success": True, "mode": mode, "distance_m": round(distance),
                "duration_sec": round(duration * 60), "cost_yuan": round(cost, 1),
                "estimated": False}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "mode": mode, "error": f"腾讯路径规划失败：{exc}"}
