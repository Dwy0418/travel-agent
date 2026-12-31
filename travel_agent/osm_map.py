"""Small scale, keyless OpenStreetMap adapter for local trip planning.

Photon (Komoot) resolves place names; Nominatim is kept as a fallback.
Overpass and routing requests are serialized and cached so one itinerary does not
flood demo servers.
"""
from __future__ import annotations

import math
import re
import threading
import time
from functools import lru_cache
from typing import Any

import requests

from . import config, geo_map

NOMINATIM = "https://nominatim.openstreetmap.org/search"
PHOTON = "https://photon.komoot.io/api/"
OVERPASS = "https://overpass-api.de/api/interpreter"
ROUTING = "https://routing.openstreetmap.de/routed-{profile}/route/v1/driving/{points}"
#: OSRM 在 routing.openstreetmap.de 上按出行方式分实例：foot / bike / car
ROUTING_PROFILE = {"walking": "foot", "bicycle": "bike", "driving": "car"}
HEADERS = {"User-Agent": "travel-agent/1.0 (+https://github.com/Dwy0418/travel-agent)"}
_nominatim_lock = threading.Lock()
_overpass_lock = threading.Lock()
_routing_lock = threading.Lock()
_last_nominatim = 0.0
_last_routing = 0.0
_overpass_unavailable_until = 0.0
OVERPASS_RETRY_DELAY = 45.0


def _coordinate(lng: float, lat: float) -> bool:
    return -180 <= lng <= 180 and -90 <= lat <= 90


def _china(lng: float, lat: float) -> bool:
    return 72.004 <= lng <= 137.8347 and 0.8293 <= lat <= 55.8271


def wgs_to_gcj(lng: float, lat: float) -> tuple[float, float]:
    """Convert OSM WGS-84 coordinates for this app's GCJ-02 map links."""
    if not _china(lng, lat):
        return lng, lat
    x, y = lng - 105.0, lat - 35.0
    dlat = -100 + 2*x + 3*y + .2*y*y + .1*x*y + .2*math.sqrt(abs(x))
    dlat += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi))*2/3
    dlat += (20*math.sin(y*math.pi) + 40*math.sin(y/3*math.pi))*2/3
    dlat += (160*math.sin(y/12*math.pi) + 320*math.sin(y*math.pi/30))*2/3
    dlng = 300 + x + 2*y + .1*x*x + .1*x*y + .1*math.sqrt(abs(x))
    dlng += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi))*2/3
    dlng += (20*math.sin(x*math.pi) + 40*math.sin(x/3*math.pi))*2/3
    dlng += (150*math.sin(x/12*math.pi) + 300*math.sin(x/30*math.pi))*2/3
    rad = lat / 180 * math.pi
    magic = 1 - 0.00669342162296594323*math.sin(rad)**2
    sqrtmagic = math.sqrt(magic)
    dlat = dlat*180/((6335552.717000426/(magic*sqrtmagic))*math.pi)
    dlng = dlng*180/((6378245.0/sqrtmagic)*math.cos(rad)*math.pi)
    return lng + dlng, lat + dlat


def gcj_to_wgs(lng: float, lat: float) -> tuple[float, float]:
    if not _china(lng, lat):
        return lng, lat
    guess_lng, guess_lat = lng, lat
    for _ in range(3):
        mapped_lng, mapped_lat = wgs_to_gcj(guess_lng, guess_lat)
        guess_lng += lng - mapped_lng
        guess_lat += lat - mapped_lat
    return guess_lng, guess_lat


def _json_get(url: str, *, params: dict[str, Any], timeout: int = 15) -> Any:
    response = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
    response.raise_for_status()
    return response.json()


def _place_result(place_name: str, name: str, city: str, wgs_lng: float, wgs_lat: float,
                  gcj: bool) -> dict[str, Any]:
    if not _coordinate(wgs_lng, wgs_lat):
        raise ValueError("坐标无效")
    lng, lat = wgs_to_gcj(wgs_lng, wgs_lat) if gcj else (wgs_lng, wgs_lat)
    return {"success": True, "name": name or place_name,
            "lng": round(lng, 6), "lat": round(lat, 6),
            "wgs_lng": wgs_lng, "wgs_lat": wgs_lat,
            "city": city or place_name,
            "adcode": "", "coordinate_system": "GCJ-02" if gcj else "WGS-84"}


def _geocode_photon(place_name: str) -> dict[str, Any]:
    data = _json_get(PHOTON, params={"q": place_name, "limit": 1}, timeout=10)
    features = data.get("features") if isinstance(data, dict) else None
    if not features:
        raise ValueError("没有找到地名")
    top = features[0]
    prop = top.get("properties") or {}
    wgs_lng, wgs_lat = (float(v) for v in (top.get("geometry") or {}).get("coordinates", [])[:2])
    return _place_result(place_name, str(prop.get("name") or ""),
                         str(prop.get("city") or prop.get("state") or prop.get("country") or ""),
                         wgs_lng, wgs_lat,
                         gcj=str(prop.get("countrycode") or "").lower() == "cn")


@lru_cache(maxsize=128)
def _geocode(place_name: str) -> dict[str, Any]:
    # 海外（或已有英文名）：走可直连的 Photon，中文名先换成带国别的英文词，避免匹配到同名小地名
    query = config.overseas_query(place_name)
    if query:
        try:
            return _geocode_photon(query)
        except Exception:  # noqa: BLE001
            if not any(ch.isascii() and ch.isalpha() for ch in place_name):
                raise
    global _last_nominatim
    with _nominatim_lock:
        pause = 1.1 - (time.monotonic() - _last_nominatim)
        if pause > 0:
            time.sleep(pause)
        _last_nominatim = time.monotonic()
        data = _json_get(NOMINATIM, params={"q": query or place_name, "format": "jsonv2",
                                           "addressdetails": 1, "limit": 1,
                                           "accept-language": "zh-CN"})
    if not isinstance(data, list) or not data:
        raise ValueError("没有找到地名")
    raw = data[0]
    address = raw.get("address") or {}
    return _place_result(place_name, str(raw.get("name") or ""),
                         str(address.get("city") or address.get("town") or address.get("county") or ""),
                         float(raw["lon"]), float(raw["lat"]),
                         gcj=_china(float(raw["lon"]), float(raw["lat"])))


def geocode(place_name: str) -> dict[str, Any]:
    try:
        return {key: value for key, value in _geocode(place_name).items()
                if key not in ("wgs_lng", "wgs_lat")}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"OpenStreetMap 地名解析失败（{type(exc).__name__}）"}


def _selector(keyword: str) -> str:
    known = {
        "景点": '["tourism"~"attraction|museum|viewpoint"]',
        "公园": '["leisure"="park"]',
        "博物馆": '["tourism"="museum"]',
        "美食": '["amenity"="restaurant"]',
        "酒店": '["tourism"="hotel"]',
    }
    if keyword in known:
        return known[keyword]
    safe = re.escape(keyword[:20]).replace('"', '\\"')
    return f'["name"~"{safe}"]'


@lru_cache(maxsize=128)
def _search_poi(city: str, keyword: str, count: int, exact_search: bool = False) -> dict[str, Any]:
    global _overpass_unavailable_until
    center = _geocode(city)
    lat, lng = center["wgs_lat"], center["wgs_lng"]
    selector = _selector(keyword)
    # 边境城市必须限定行政区，不能把邻近城市的地点混进候选。
    area = ""
    if city.endswith("市") and re.fullmatch(r"[\u4e00-\u9fff]+市", city):
        area = f'area["boundary"="administrative"]["name"="{city}"]->.city;'
    scope = "(area.city)" if area else ""
    if exact_search:
        # 点名自然景区可能在郊县，也可能仅有 name:zh；仅扩大具体名称查询。
        safely = re.escape(keyword[:20]).replace('"', '\\"')
        query = (f'[out:json][timeout:15];(nwr(around:80000,{lat:.6f},{lng:.6f})["name"~"{safely}"];'
                 f'nwr(around:80000,{lat:.6f},{lng:.6f})["name:zh"~"{safely}"];);out center 40;')
    else:
        query = (f'[out:json][timeout:15];{area}nwr{scope}(around:12000,{lat:.6f},{lng:.6f})'
                 f'["name"]{selector};out center 40;')
    with _overpass_lock:
        if time.monotonic() < _overpass_unavailable_until:
            raise ConnectionError("地点服务刚才连接失败，请稍后重试")
        try:
            data = _json_get(OVERPASS, params={"data": query}, timeout=22)
            if not isinstance(data, dict) or data.get("remark"):
                raise ValueError("地点服务暂不可用")
            _overpass_unavailable_until = 0.0
        except (requests.RequestException, ValueError):
            _overpass_unavailable_until = time.monotonic() + OVERPASS_RETRY_DELAY
            raise
    pois: list[dict[str, Any]] = []
    for raw in data.get("elements") or []:
        point = raw.get("center") or raw
        try:
            wgs_lng, wgs_lat = float(point["lon"]), float(point["lat"])
        except (KeyError, TypeError, ValueError):
            continue
        if not _coordinate(wgs_lng, wgs_lat):
            continue
        tags = raw.get("tags") or {}
        name = str(tags.get("name:zh-Hans") or tags.get("name:zh") or tags.get("name") or "").strip()
        if not name:
            continue
        map_lng, map_lat = (wgs_to_gcj(wgs_lng, wgs_lat)
                            if center.get("coordinate_system") == "GCJ-02" else (wgs_lng, wgs_lat))
        address = tags.get("addr:full") or " ".join(str(tags.get(k) or "") for k in ("addr:street", "addr:housenumber")).strip()
        pois.append({"name": name, "address": address,
                     "lng": round(map_lng, 6), "lat": round(map_lat, 6),
                     "tel": str(tags.get("phone") or ""), "open_time": str(tags.get("opening_hours") or ""),
                     "access": str(tags.get("access") or ""), "cost": None,
                     "fee": str(tags.get("fee") or ""),
                     "charge": str(tags.get("charge") or ""), "price_source": "OpenStreetMap",
                     "menu": str(tags.get("website:menu") or tags.get("contact:menu") or ""),
                     "website": str(tags.get("website") or tags.get("contact:website") or ""),
                     "wikidata": str(tags.get("wikidata") or ""),
                     "name_en": str(tags.get("name:en") or ""),
                     "type": str(tags.get("tourism") or tags.get("amenity") or tags.get("leisure") or ""),
                     "photos": []})
    # Overpass 返回的是对象顺序，先排除非公众地点，再按市中心距离取候选。
    pois = [poi for poi in pois if geo_map.visitor_candidate(poi)]
    center_lng, center_lat = center.get("lng", lng), center.get("lat", lat)
    pois.sort(key=lambda p: ((p["lng"] - center_lng) * math.cos(math.radians(lat))) ** 2
                           + (p["lat"] - center_lat) ** 2)
    pois = pois[:count]
    if not pois:
        raise ValueError("没有找到地点")
    return {"success": True, "city": city, "keyword": keyword,
            "count": len(pois), "pois": pois}


def search_poi(city: str, keyword: str, count: int, exact_search: bool = False) -> dict[str, Any]:
    try:
        return _search_poi(city, keyword, max(1, min(int(count or 5), 10)), exact_search)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"OpenStreetMap 地点搜索失败（{type(exc).__name__}）"}


def plan_route(origin_lng: float, origin_lat: float, dest_lng: float,
               dest_lat: float, mode: str, gcj: bool = True) -> dict[str, Any]:
    """gcj=True 表示入参是国内 GCJ-02 坐标，需先转回 WGS-84 再交给 OSRM。"""
    global _last_routing
    if mode == "transit":
        return {"success": False, "error": "OpenStreetMap 公共路线服务不提供公交规划"}
    try:
        w1 = gcj_to_wgs(origin_lng, origin_lat) if gcj else (origin_lng, origin_lat)
        w2 = gcj_to_wgs(dest_lng, dest_lat) if gcj else (dest_lng, dest_lat)
        url = ROUTING.format(profile=ROUTING_PROFILE.get(mode, "car"),
                             points=f"{w1[0]:.6f},{w1[1]:.6f};{w2[0]:.6f},{w2[1]:.6f}")
        with _routing_lock:
            pause = 1.1 - (time.monotonic() - _last_routing)
            if pause > 0:
                time.sleep(pause)
            _last_routing = time.monotonic()
            data = _json_get(url, params={"overview": "false"}, timeout=18)
        if data.get("code") != "Ok" or not data.get("routes"):
            raise ValueError("没有可用路径")
        route = data["routes"][0]
        distance, duration = float(route["distance"]), float(route["duration"])
        if distance < 0 or duration < 0:
            raise ValueError("路线数据无效")
        cost = 0.0 if mode == "walking" else round(max(10.0, distance / 1000 * 2.5), 1)
        return {"success": True, "mode": mode, "distance_m": round(distance),
                "duration_sec": round(duration), "cost_yuan": cost,
                "estimated": False, "cost_estimated": mode != "walking",
                "provider": "osm"}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"OpenStreetMap 路线规划失败（{type(exc).__name__}）"}
