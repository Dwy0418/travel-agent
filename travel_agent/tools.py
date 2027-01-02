"""工具层：5 个工具（geocode / search_poi / get_weather / plan_route / estimate_budget）。

硬规则：
- 地图服务按顺序切换，不在同一个失效的服务上反复等待
- 失败返回结构化错误 {"success": False, "error": "..."}，绝不抛异常崩溃
- 高德接口坐标一律 GCJ-02 且【经度在前、纬度在后】
"""
from __future__ import annotations

import math
import time
from typing import Any

import requests

from . import config, http_clients
from . import osm_map
from . import tencent_map
from . import geo_map
from . import transit

AMAP_GEOCODE = "https://restapi.amap.com/v3/geocode/geo"
AMAP_REGEO = "https://restapi.amap.com/v3/geocode/regeo"
AMAP_POI_TEXT = "https://restapi.amap.com/v3/place/text"
AMAP_POI_AROUND = "https://restapi.amap.com/v3/place/around"
AMAP_BUSINESS = "https://restapi.amap.com/v5/place/text"
ROUTE_URLS = {
    "driving": "https://restapi.amap.com/v5/direction/driving",
    "walking": "https://restapi.amap.com/v5/direction/walking",
    "transit": "https://restapi.amap.com/v5/direction/transit/integrated",
}
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
#: 支持的市内交通方式；bicycle 只走海外（Geoapify / OSRM 骑行路网），国内仍用步行/驾车
ROUTE_MODES = ("walking", "driving", "transit", "bicycle")
SPEED_KMH = {"driving": 40.0, "walking": 4.8, "transit": 20.0, "bicycle": 15.0}

_CITY_CACHE: dict[str, str] = {}


class ToolError(RuntimeError):
    """内部异常，仅用于工具内部流转，对外一律转成结构化错误。"""


# --------------------------------------------------------------------------- #
# 基础设施
# --------------------------------------------------------------------------- #
def _to_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "" or isinstance(value, (list, dict, bool)):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "".join(str(v) for v in value if isinstance(v, str)).strip()
    return ""


def _get_json(
    url: str,
    params: dict[str, Any],
    *,
    timeout: float | None = None,
    retries: int | None = None,
) -> dict[str, Any]:
    """默认 10 秒超时 + 2 次指数退避重试；天气这类可选项可单独调短。"""
    amap = url.startswith("https://restapi.amap.com/")
    geo = url.startswith("https://api.geoapify.com/")
    if timeout is None:
        timeout = (5,8) if amap and config.MAP_PROVIDER == "auto" else config.HTTP_TIMEOUT
    if retries is None:
        retries = 0 if amap or geo else config.HTTP_RETRIES
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = http_clients.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                raise ToolError("接口返回格式异常")
            return data
        except Exception as exc:  # noqa: BLE001 - 统一兜底
            last_error = exc
            if attempt < retries:
                time.sleep(2 ** attempt)  # 1s -> 2s
    raise ToolError(f"网络请求失败（{type(last_error).__name__}）")


def haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    radius = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def _citycode(lng: float, lat: float) -> str:
    """公交规划需要 citycode，用逆地理编码取（带缓存，一次行程只多 1-2 次调用）。"""
    key = f"{round(lng, 2)},{round(lat, 2)}"
    if key in _CITY_CACHE:
        return _CITY_CACHE[key]
    try:
        data = _get_json(AMAP_REGEO, {"key": config.AMAP_KEY, "location": f"{lng},{lat}"})
        component = (data.get("regeocode") or {}).get("addressComponent") or {}
        code = _text(component.get("citycode"))
    except Exception:  # noqa: BLE001 - 逆地理失败不阻塞主流程
        code = ""
    _CITY_CACHE[key] = code
    return code


# --------------------------------------------------------------------------- #
# 2.1 geocode
# --------------------------------------------------------------------------- #
def geocode(place_name: str) -> dict[str, Any]:
    """地名/地址 -> coordinates，国内先高德/腾讯、海外先全球服务。"""
    errors, attempts = [], []
    for provider in config.map_candidates(place_name):
        if provider == "geoapify":
            result = geo_map.geocode(config.overseas_query(place_name) or place_name, config.GEOAPIFY_API_KEY, _get_json)
            if result.get("success") and not config.is_overseas(place_name):
                result["lng"], result["lat"] = osm_map.wgs_to_gcj(result["lng"], result["lat"])
                result["coordinate_system"] = "GCJ-02"
        elif provider == "osm":
            result = osm_map.geocode(place_name)
        elif provider == "tencent":
            result = tencent_map.geocode(place_name, config.TENCENT_MAP_KEY, _get_json)
        else:
            try:
                data = _get_json(AMAP_GEOCODE, {"key": config.AMAP_KEY, "address": place_name}, retries=0)
                geocodes = data.get("geocodes") or []
                if data.get("status") != "1" or not geocodes:
                    result = {"success": False, "error": f"高德地名解析失败：{_text(data.get('info')) or '无结果'}"}
                else:
                    item = geocodes[0]
                    location = _text(item.get("location")).split(",")
                    result = {"success": len(location) == 2,
                              "name": _text(item.get("formatted_address")) or place_name,
                              "lng": round(float(location[0]), 6), "lat": round(float(location[1]), 6),
                              "city": _text(item.get("city")) or _text(item.get("province")),
                              "adcode": _text(item.get("adcode")), "coordinate_system": "GCJ-02"}
            except Exception as exc:  # noqa: BLE001
                result = {"success": False, "error": f"高德地名解析失败：{type(exc).__name__}"}
        if result.get("success"):
            result.update(map_provider=provider, map_attempts=attempts + [{"provider": provider, "ok": True}])
            return result
        error = str(result.get("error") or provider)
        attempts.append({"provider": provider, "ok": False, "reason": error[:120]})
        errors.append(error)
    return {"success": False, "error": "地图地名解析全部失败：" + "；".join(errors[:3]), "map_attempts": attempts}


# --------------------------------------------------------------------------- #
# 2.2 search_poi
# --------------------------------------------------------------------------- #
def search_poi(city: str, keyword: str, count: int = 5, center=None, prefer_geoapify=False, exact_search=False, radius_m=None) -> dict[str, Any]:
    """按关键词搜城市内景点/餐饮/住宿，国内先高德/腾讯、海外先全球服务。"""
    errors, attempts = [], []
    if radius_m is not None:
        if not center or len(center)!=2 or not all(isinstance(x,(int,float)) for x in center): return {"success":False,"error":"周边搜索需要真实中心坐标"}
        try:radius_m=max(500,min(50000,int(radius_m)))
        except (TypeError,ValueError):return {"success":False,"error":"周边半径无效"}
    providers = config.map_candidates(city)
    if prefer_geoapify and config.is_overseas(city) and "geoapify" in providers:
        providers = sorted(providers, key=lambda name: name != "geoapify")
    for provider in providers:
        if provider == "geoapify":
            overseas = config.is_overseas(city)
            point = center if overseas or not center else osm_map.gcj_to_wgs(*center)
            result = geo_map.search_poi(config.overseas_query(city) or city, keyword, count,
                                        config.GEOAPIFY_API_KEY, _get_json, point, **({"exact_search": True} if exact_search else {}))
            if not overseas:
                for poi in result.get("pois", []):
                    poi["lng"], poi["lat"] = osm_map.wgs_to_gcj(poi["lng"], poi["lat"])
        elif provider == "osm":
            result = osm_map.search_poi(city, keyword, count, **({"exact_search": True} if exact_search else {}))
        elif provider == "tencent":
            result = tencent_map.search_poi(city, keyword, count, config.TENCENT_MAP_KEY, _get_json)
        else:
            try:
                count = max(1, min(int(count or 5), 10))
                params = {"key": config.AMAP_KEY, "keywords": keyword, "city": city,
                          "citylimit": "true", "offset": count, "page": 1, "extensions": "all"}
                if keyword in ("美食", "酒店"):
                    params["types"] = "050000" if keyword == "美食" else "100000"
                endpoint=AMAP_POI_TEXT
                if radius_m is not None:
                    # Amap text search does not honor center. Use the documented around endpoint.
                    endpoint=AMAP_POI_AROUND;params.update(location=f"{center[0]:.6f},{center[1]:.6f}",radius=radius_m,sortrule="distance")
                    params.pop("citylimit",None)
                    if keyword in ("美食","酒店"):params.pop("keywords",None)
                data = _get_json(endpoint, params, retries=0)
                if data.get("status") != "1":
                    raise ToolError("高德 POI 返回：" + (_text(data.get("info")) or "无结果"))
                pois = []
                for raw in (data.get("pois") or [])[:count]:
                    location = _text(raw.get("location")).split(",")
                    cn = _text(raw.get("cityname"))
                    # citylimit=true 已限定城市；自治州/地区/盟下的县级市，高德返回地级 cityname，不按市名等值过滤
                    same_city = (not cn) or cn.rstrip("市") == city.rstrip("市")
                    if len(location) != 2 or (radius_m is None and cn.endswith("市") and not same_city):
                        continue
                    biz = raw.get("biz_ext") if isinstance(raw.get("biz_ext"), dict) else {}
                    pois.append({"name": _text(raw.get("name")), "address": _text(raw.get("address")),
                        "website": _text(raw.get("website")), "name_en": _text(raw.get("ename")), "query_city": city,
                        "price_source": "高德地点搜索" if keyword == "美食" else "",
                        "lng": round(float(location[0]), 6), "lat": round(float(location[1]), 6),
                        "tel": _text(raw.get("tel")), "open_time": _text(biz.get("open_time")),
                        "cost": _to_float(biz.get("cost")), "type": _text(raw.get("type")),
                        "photos": [_text(p.get("url")) for p in (raw.get("photos") or [])
                                   if isinstance(p, dict) and _text(p.get("url"))][:4]})
                result = {"success": bool(pois), "city": city, "keyword": keyword,
                          "count": len(pois), "pois": pois,
                          "error": "高德没有找到地点" if not pois else ""}
            except Exception as exc:  # noqa: BLE001
                result = {"success": False, "error": str(exc) if isinstance(exc, ToolError) else f"高德 POI 搜索失败：{type(exc).__name__}"}
        if result.get("success") and radius_m is not None:
            nearby=[p for p in result.get("pois") or [] if p.get("lng") is not None and p.get("lat") is not None and haversine_m(*center,p["lng"],p["lat"])<=radius_m]
            result.update(pois=nearby,count=len(nearby),success=bool(nearby),error="指定周边半径内没有真实地点" if not nearby else "")
        if result.get("success") and (exact_search or geo_map.named_sight(keyword)):
            hotel_lookup=exact_search and any(word in keyword for word in ("酒店","民宿","宾馆","客栈","公寓","别苑"))
            if hotel_lookup:
                from .roadtrip_sources import norm
                key=norm(keyword)
                matches=[p for p in result.get("pois") or [] if any(x in str(p.get("type") or "") for x in ("住宿","酒店","民宿","宾馆","旅馆")) and (key in norm(p.get("name")) or norm(p.get("name")) in key)]
            else:
                matches = [p for p in result.get("pois") or [] if geo_map.matches_sight(keyword, p)]
            if not matches:
                error = f"{provider} 没有匹配的景点"
                errors.append(error)
                attempts.append({"provider": provider, "ok": False, "reason": error})
                continue
            result.update(pois=matches, count=len(matches))
        if result.get("success"):
            for poi in result.get("pois") or []:
                poi.setdefault("query_city", city)
            result.update(map_provider=provider, map_attempts=attempts + [{"provider": provider, "ok": True}])
            return result
        error = str(result.get("error") or provider)
        attempts.append({"provider": provider, "ok": False, "reason": error[:120]})
        errors.append(error)
    return {"success": False, "error": "地图地点搜索全部失败：" + "；".join(errors[:3]), "map_attempts": attempts}


# --------------------------------------------------------------------------- #
# 2.3 get_weather（Open-Meteo，WGS-84 区域级数据，无需坐标转换）
# --------------------------------------------------------------------------- #
def _at(seq: Any, idx: int) -> Any:
    """数组取值；缺项或非列表一律给 None，绝不拿 0 冒充「没下雨」。"""
    return seq[idx] if isinstance(seq, list) and idx < len(seq) else None


def get_weather(lng: float, lat: float, days: int = 3, *, timezone_name: str = "auto") -> dict[str, Any]:
    """查坐标未来 N 天日预报。查不到就说查不到：未知天气一律 unknown，不许当晴天。

    单行字段含义：rain_prob / weathercode 缺失为 None；is_rainy、is_outdoor_ok 三态
    （True 有雨判断依据 / False / None 数据不足）。只有日预报，不能证明某个小时下雨。
    """
    try:
        days = max(1, min(int(days or 3), 16))
        data = _get_json(
            OPEN_METEO,
            {
                "latitude": lat,  # Open-Meteo 要求 latitude 在前
                "longitude": lng,
                "daily": "temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,weathercode",
                "timezone": timezone_name,
                "forecast_days": days,
            },
            timeout=config.WEATHER_TIMEOUT,
            retries=config.WEATHER_RETRIES,
        )
        daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}
        dates = daily.get("time") if isinstance(daily.get("time"), list) else []
        result: list[dict[str, Any]] = []
        for idx, day in enumerate(dates):
            if not day:
                continue
            code_f = _to_float(_at(daily.get("weathercode"), idx))
            prob_f = _to_float(_at(daily.get("precipitation_probability_max"), idx))
            if prob_f is not None:
                prob_f = max(0.0, min(100.0, prob_f))  # 越界值按边界收口，不放大成 120%
            known = code_f is not None or prob_f is not None
            wet = (code_f is not None and code_f >= 51) or (
                prob_f is not None and prob_f >= config.RAIN_PROB_THRESHOLD
            )
            result.append(
                {
                    "date": str(day),
                    "max_temp": _to_float(_at(daily.get("temperature_2m_max"), idx)),
                    "min_temp": _to_float(_at(daily.get("temperature_2m_min"), idx)),
                    "rain_prob": prob_f,
                    "weathercode": int(code_f) if code_f is not None else None,
                    "is_rainy": wet if known else None,
                    "is_outdoor_ok": (not wet) if known else None,
                    "known": known,
                }
            )
        if not result:
            raise ToolError("天气数据为空")
        return {
            "success": True,
            "status": "ok",
            "days": result,
            "timezone": data.get("timezone", "Asia/Shanghai"),
            "timezone_reported": bool(data.get("timezone")),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "success": False,
            "status": "unavailable",
            "error": f"天气未查到（{type(exc).__name__}）。这不等于晴天，出行前请自行确认。",
        }


# --------------------------------------------------------------------------- #
# 2.4 plan_route
# --------------------------------------------------------------------------- #
def _route_cost(mode: str, distance_m: float, path: dict[str, Any]) -> float:
    km = distance_m / 1000.0
    if mode in ("walking", "bicycle"):
        return 0.0
    cost = path.get("cost") if isinstance(path.get("cost"), dict) else {}
    if mode == "driving":
        taxi = _to_float(cost.get("taxi_fee"))
        return round(taxi if taxi is not None else max(10.0, km * 2.5), 1)
    fee = _to_float(cost.get("transit_fee")) or _to_float(cost.get("ticket_price")) or _to_float(path.get("cost"))
    return round(fee if fee is not None else max(2.0, km * 0.3), 1)


def _pick_path(data: dict[str, Any], mode: str) -> dict[str, Any]:
    """从高德 V5 响应里取第一条路径：driving/walking 在 route.paths，transit 在 route.transits。"""
    route = data.get("route") if isinstance(data.get("route"), dict) else {}
    items = route.get("transits") if mode == "transit" else route.get("paths")
    if not items:
        raise ToolError("无可用路径")
    first = items[0]
    if not isinstance(first, dict):
        raise ToolError("无可用路径")
    return first


def _path_duration(path: dict[str, Any]) -> float | None:
    """V5 把 duration 放在 path.cost 里（单位秒），同时兼容顶层写法。"""
    duration = _to_float(path.get("duration"))
    if duration is not None:
        return duration
    cost = path.get("cost") if isinstance(path.get("cost"), dict) else {}
    return _to_float(cost.get("duration"))


#: 单段路线体检阈值：超出的时长/里程是跨城或定位错误造成的异常值，不能计入当天耗时与车费
ROUTE_MAX_KM = 150.0
ROUTE_MAX_MINUTES = {"driving": 180.0, "walking": 480.0, "transit": 300.0, "bicycle": 300.0}
ROUTE_SPEED_RANGE = {"driving": (4.0, 130.0), "walking": (0.8, 8.0), "transit": (2.0, 90.0),
                     "bicycle": (4.0, 35.0)}
#: 太短的段速度受路口/堵车影响，没有参考意义，不做速度判定
ROUTE_SPEED_CHECK_KM = 5.0


def _route_anomaly(mode: str, distance_m: Any, duration_sec: Any, allow_intercity: bool = False, allow_roadtrip: bool = False) -> str:
    """单段路线体检：返回异常原因，空串表示数据可用。

    高德偶尔把跨城点位（或定位错的地点）算成一段市内车程，例如单段驾车 515 分钟。
    这类值一旦进预算，单日耗时会瞬间爆表、车费也会翻几倍，必须按失败处理。
    """
    distance, duration = _to_float(distance_m), _to_float(duration_sec)
    if distance is None or duration is None or distance <= 0 or duration <= 0:
        return ""  # 缺数据不在这里判死，由上层按「未核实」处理
    km, minutes = distance / 1000.0, duration / 60.0
    if km > (800.0 if allow_roadtrip and mode=="driving" else 350.0 if allow_intercity and mode in ("driving", "transit") else ROUTE_MAX_KM):
        return f"单段 {km:.0f} 公里，已超出市内行程范围（疑似跨城或定位错误）"
    if minutes > (540.0 if allow_roadtrip and mode=="driving" else 360.0 if allow_intercity and mode in ("driving", "transit") else ROUTE_MAX_MINUTES.get(mode, 240.0)):
        return f"单段 {minutes:.0f} 分钟，远超正常车程（疑似跨城或定位错误）"
    if km >= ROUTE_SPEED_CHECK_KM:
        low, high = ROUTE_SPEED_RANGE.get(mode, (0.0, 200.0))
        speed = km / (minutes / 60.0)
        if speed < low or speed > high:
            return f"{km:.1f} 公里却要 {minutes:.0f} 分钟（均速 {speed:.1f} 公里/小时）"
    return ""


def plan_route(
    origin_lng: float,
    origin_lat: float,
    dest_lng: float,
    dest_lat: float,
    mode: str = "driving",
    overseas: bool = False,
    prefer_geoapify: bool = False,
    allow_intercity: bool = False,
    allow_roadtrip: bool = False,
) -> dict[str, Any]:
    """Worldwide route with provider fallback; transit stays unknown when unsupported.

    海外使用 WGS-84，国内使用 GCJ-02。每次请求独立选择服务。
    海外公共交通先问 Transitous（真实班次，覆盖当地公开时刻表的城市），
    再退到 Geoapify 的 transit（同样依赖当地 GTFS），最后才按直线距离估算。
    """
    candidates = config.map_candidates(overseas=overseas)
    if prefer_geoapify and overseas and "geoapify" in candidates:
        candidates.remove("geoapify")
        candidates.insert(0, "geoapify")
    if mode == "transit" and overseas:
        candidates = ["transitous", *candidates]
    last = {"success": False, "mode": mode, "error": "没有可用地图服务"}
    attempts=[]
    for provider in candidates:
        if overseas and provider in ("amap", "tencent"):
            continue
        last = _route_by_provider(provider, origin_lng, origin_lat, dest_lng, dest_lat, mode, overseas)
        if not last.get("success"):
            attempts.append({"provider":provider,"ok":False,"reason":str(last.get("error") or "")[:120]})
            continue
        reason = _route_anomaly(str(last.get("mode") or mode), last.get("distance_m"), last.get("duration_sec"), allow_intercity, allow_roadtrip)
        if reason:
            # 跨城/定位错误造成的离谱时长：按失败处理，清空耗时与车费，避免污染单日总耗时和预算
            last = {
                **last,
                "map_provider": provider,
                "success": False,
                "invalid": True,
                "error": f"路线数据异常（{reason}），已按失败处理，不计入单日耗时与车费",
                "distance_m": None,
                "duration_sec": None,
                "cost_yuan": None,
            }
            continue
        last["map_provider"] = provider
        last["map_attempts"]=attempts+[{"provider":provider,"ok":True}]
        return last
    last["map_attempts"]=attempts
    return last


def _amap_segment_walk_m(value):
    """Explicit distance or complete walking steps; never subtract trip totals."""
    if value==[]:
        return 0.
    if not isinstance(value,dict):
        return None
    raw=value.get("distance")
    if raw not in (None,""):
        n=_to_float(raw)
        return n if n is not None and math.isfinite(n) and n>=0 else None
    steps=value.get("steps")
    if not isinstance(steps,list) or not steps:
        return None
    distances=[_to_float(step.get("distance")) if isinstance(step,dict) else None for step in steps]
    if any(n is None or not math.isfinite(n) or n<0 for n in distances):
        return None
    return sum(distances)


def _amap_transit_evidence(first):
    """Compact provider evidence shared by the first path and rail alternatives."""
    result={}
    # Amap V5 segments.walking (V3-compatible distances in metres).
    # Missing/ambiguous fields are unknown, never assumed zero.
    walking=0.;walk_known=bool(first.get("segments"))
    for seg in first.get("segments") or []:
        if not isinstance(seg,dict) or "walking" not in seg:walk_known=False;continue
        value=seg["walking"]
        if value==[]:continue
        meters=_amap_segment_walk_m(value)
        if meters is None:walk_known=False
        else:walking+=meters
    if walk_known:result["walking_distance_m"]=round(walking)
    # A multimodal result may include taxi or a reservation-sensitive train.
    # Such a result must not be offered as a simple public-transit switch.
    result["transit_booking_risk"]=any(isinstance(seg,dict) and (bool(seg.get("taxi")) or bool(seg.get("railway"))) for seg in first.get("segments") or [])
    # Preserve stricter evidence separately from the general fare estimate.
    # An airport rail transfer cannot use the generic distance-based fare
    # fallback, nor an ambiguous set of alternative bus lines.
    fare_parts = first.get("cost") if isinstance(first.get("cost"), dict) else {}
    for candidate in (fare_parts.get("transit_fee"), fare_parts.get("ticket_price"), first.get("cost")):
        amount = _to_float(candidate)
        if amount is not None and math.isfinite(amount) and amount > 0 and not isinstance(candidate, bool):
            result["transit_measured_fare_yuan"] = round(amount, 2)
            break
    rail_legs = []
    rail_known = bool(first.get("segments")) and result["transit_booking_risk"] is False
    for segment in first.get("segments") or []:
        if not isinstance(segment, dict):
            rail_known = False
            continue
        bus = segment.get("bus")
        if bus is None or bus == [] or bus == {}:
            continue
        if not isinstance(bus, dict):
            rail_known = False
            continue
        choices = bus.get("buslines")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
            rail_known = False
            continue
        leg = choices[0]
        depart_stop = leg.get("departure_stop")
        arrive_stop = leg.get("arrival_stop")
        if not isinstance(depart_stop, dict) or not isinstance(arrive_stop, dict):
            rail_known = False
            continue
        info = {
            "line": _text(leg.get("name")), "type": _text(leg.get("type")),
            "from": _text(depart_stop.get("name")), "to": _text(arrive_stop.get("name")),
        }
        if not all(info.values()) or info["type"] not in ("地铁线路", "地铁"):
            rail_known = False
            continue
        rail_legs.append(info)
    if rail_known and rail_legs:
        result["transit_rail_legs"] = rail_legs
    lines=[]
    for segment in first.get("segments") or []:
        if not isinstance(segment,dict): continue
        bus=segment.get("bus") or {}
        for line in bus.get("buslines") or []:
            if line.get("name"): lines.append(_text(line["name"]))
        railway=segment.get("railway") or {}
        if isinstance(railway,dict) and railway.get("name"): lines.append(_text(railway["name"]))
    if lines: result["summary"]=" → ".join(dict.fromkeys(lines))
    return result


def _route_by_provider(provider, origin_lng, origin_lat, dest_lng, dest_lat, mode, overseas):
    mode = mode if mode in ROUTE_MODES else "driving"
    straight = haversine_m(origin_lng, origin_lat, dest_lng, dest_lat)
    degraded_distance = straight * 1.3
    degraded_duration = degraded_distance / (SPEED_KMH[mode] * 1000 / 3600) + (900 if mode == "transit" else 0)
    if provider == "transitous":
        return transit.plan(origin_lng, origin_lat, dest_lng, dest_lat)
    if mode == "bicycle" and provider not in ("geoapify", "osm"):
        # 高德 / 腾讯没有骑行路线接口：国内骑行不在本次范围内，按失败交回上层估算
        return {"success": False, "mode": mode, "unknown": True, "estimated": False,
                "distance_m": None, "duration_sec": None, "cost_yuan": None,
                "error": f"{provider} 不提供骑行路线"}
    if provider == "geoapify":
        if not overseas:
            origin_lng, origin_lat = osm_map.gcj_to_wgs(origin_lng, origin_lat)
            dest_lng, dest_lat = osm_map.gcj_to_wgs(dest_lng, dest_lat)
        return geo_map.plan_route(origin_lng, origin_lat, dest_lng, dest_lat, mode,
                                  config.GEOAPIFY_API_KEY, _get_json)
    if provider == "osm":
        if mode == "transit":
            return {"success": False, "mode": mode,
                    "error": "OpenStreetMap 公共路线服务不提供公交规划",
                    "distance_m": None, "duration_sec": None, "cost_yuan": None,
                    "estimated": False, "unknown": True}
        result = osm_map.plan_route(origin_lng, origin_lat, dest_lng, dest_lat, mode, gcj=not overseas)
        if result.get("success"):
            return result
        return {"success": False, "mode": mode,
                "error": f"{result['error']}，已按直线距离估算",
                "distance_m": round(degraded_distance),
                "duration_sec": round(degraded_duration),
                "cost_yuan": _route_cost(mode, degraded_distance, {}),
                "estimated": True}
    if provider == "tencent":
        result = (tencent_map.plan_route(origin_lng, origin_lat, dest_lng, dest_lat,
                                         mode, config.TENCENT_MAP_KEY, _get_json)
                  if config.TENCENT_MAP_KEY else
                  {"success": False, "error": "TENCENT_MAP_KEY 未配置"})
        if result.get("success"):
            return result
        return {
            "success": False, "mode": mode,
            "error": f"{result['error']}，已按直线距离估算",
            "distance_m": round(degraded_distance),
            "duration_sec": round(degraded_duration),
            "cost_yuan": _route_cost(mode, degraded_distance, {}),
            "estimated": True,
        }
    if not config.AMAP_KEY:
        return {
            "success": False,
            "mode": mode,
            "error": "AMAP_KEY 未配置，已按直线距离估算",
            "distance_m": round(degraded_distance),
            "duration_sec": round(degraded_duration),
            "cost_yuan": _route_cost(mode, degraded_distance, {}),
            "estimated": True,
        }
    try:
        params: dict[str, Any] = {
            "key": config.AMAP_KEY,
            "origin": f"{origin_lng:.6f},{origin_lat:.6f}",  # 经度在前
            "destination": f"{dest_lng:.6f},{dest_lat:.6f}",
            "show_fields": "cost",
        }
        if mode == "transit":
            params["city1"] = _citycode(origin_lng, origin_lat)
            params["city2"] = _citycode(dest_lng, dest_lat)
            if not params["city1"] or not params["city2"]:
                raise ToolError("公交规划缺少城市信息")
        data = _get_json(ROUTE_URLS[mode], params, retries=0)
        if data.get("status") != "1":
            raise ToolError(_text(data.get("info")) or "路径规划失败")
        first = _pick_path(data, mode)
        distance = _to_float(first.get("distance"))
        duration = _path_duration(first)
        if distance is None or duration is None:
            raise ToolError("路径数据缺失")
        cost_yuan = _route_cost(mode, distance, first)
        if mode == "driving":
            # V5 在 route 顶层给了出租车预估，比自己按公里数估更准
            taxi_cost = _to_float((data.get("route") or {}).get("taxi_cost"))
            if taxi_cost is not None:
                cost_yuan = round(taxi_cost, 1)
        result={
            "success": True,
            "mode": mode,
            "distance_m": round(distance),
            "duration_sec": round(duration),
            "cost_yuan": cost_yuan,
            "estimated": False,
        }
        if mode=="transit":
            result.update(_amap_transit_evidence(first))
            rail_options=[]
            for candidate in ((data.get("route") or {}).get("transits") or [])[1:5]:
                if not isinstance(candidate,dict):
                    continue
                options=_amap_transit_evidence(candidate)
                distance=_to_float(candidate.get("distance"));duration=_path_duration(candidate)
                if (not options.get("transit_rail_legs") or options.get("transit_booking_risk") is not False
                        or options.get("walking_distance_m") is None or not options.get("transit_measured_fare_yuan")
                        or distance is None or duration is None
                        or not math.isfinite(distance) or not math.isfinite(duration)
                        or _route_anomaly("transit",distance,duration,False,False)
                        or not 0<=options["walking_distance_m"]<=distance):
                    continue
                rail_options.append(dict(options,success=True,estimated=False,mode="transit",distance_m=round(distance),
                                         duration_sec=round(duration),cost_yuan=options["transit_measured_fare_yuan"]))
            if rail_options:
                result["transit_rail_alternatives"]=rail_options
        return result
    except Exception as exc:  # noqa: BLE001 - 降级估算
        return {
            "success": False,
            "mode": mode,
            "error": f"路径规划失败，已按直线距离估算（{exc}）",
            "distance_m": round(degraded_distance),
            "duration_sec": round(degraded_duration),
            "cost_yuan": _route_cost(mode, degraded_distance, {}),
            "estimated": True,
        }


# --------------------------------------------------------------------------- #
# 2.5 estimate_budget（纯代码计算，模型只传参数、不做算术）
# --------------------------------------------------------------------------- #
#: 条目类型 -> 预算大类。模型只报每条的单次花费，合计一律由代码累加。
_COST_BUCKETS = {
    "attraction": "ticket",
    "transport": "transport",
    "food": "food",
    "meal": "food",
    "hotel": "hotel",
}


def iter_cost_items(itinerary: dict[str, Any]):
    """统计与渲染共用的唯一条目集合：逐条产出 (day_index, day, item)。

    预算合计、行程表格、PDF 都从这里取条目，不允许任何一处再自己写一遍
    `for day in days: for item in day["items"]`，否则统计集合与渲染集合会再次分叉。
    """
    for day_index, day in enumerate((itinerary or {}).get("days") or []):
        for item in day.get("items") or []:
            yield day_index, day, item


def summarize_cost(itinerary: dict[str, Any]) -> dict[str, Any]:
    """唯一的花费口径：遍历 itinerary.days 的条目，逐项累加 cost。

    顶部预算条、预算卡片、详情页、PDF 全都只读这个结果，不存在第二套数字。
    条目带了 budget_item 就按它归桶，否则按 type 归桶，无法归类的进 other。
    价格分四态：免费 / 已确认 / 估算 / 未核实；cost 为空或标注未核实的条目
    不并进合计（避免把未知价当 0 元），分别列在 free_items / estimated_items /
    verify_items / unknown_items，界面必须把「已知小计」和缺失项分开写。
    """
    sums = {"ticket": 0.0, "transport": 0.0, "food": 0.0, "hotel": 0.0, "other": 0.0}
    count = 0
    free_items: list[str] = []
    estimated_items: list[str] = []
    verify_items: list[str] = []
    unknown_items: list[str] = []
    for _day_index, _day, item in iter_cost_items(itinerary):
        name = str(item.get("name") or "未命名项")
        basis = str(item.get("cost_basis") or "").strip().lower()
        note = str(item.get("note") or "")
        cost = _to_float(item.get("cost"), None)
        unsure = basis in ("unknown", "未核实", "待核实") or any(
            word in note for word in ("票价未核实", "价格未核实", "价格未知")
        )
        if cost is None:
            unknown_items.append(name)
            continue
        if cost <= 0:
            if unsure:
                unknown_items.append(name)
                continue
            if basis in ("free", "免费") or "免费" in note or "免费" in name:
                free_items.append(name)
            continue
        kind = str(item.get("budget_item") or item.get("type") or "attraction").strip().lower()
        bucket = _COST_BUCKETS.get(kind, "other")
        sums[bucket] = round(sums[bucket] + cost, 1)
        count += 1
        if unsure or item.get("price_pending"):
            verify_items.append(name)
        elif basis in ("estimated", "估价", "估算") or any(
            word in note for word in ("经济标准", "估算", "参考价")
        ):
            estimated_items.append(name)
    total = round(sum(sums.values()), 1)
    return {
        "success": True,
        "total": total,
        "known_total": total,
        "breakdown": {key: value for key, value in sums.items() if value},
        "items_count": count,
        "source": "items",
        "free_items": free_items,
        "estimated_items": estimated_items,
        "verify_items": verify_items,
        "unknown_items": unknown_items,
        "missing_count": len(unknown_items) + len(verify_items),
    }


def apply_cap(summary: dict[str, Any], cap: float) -> dict[str, Any]:
    """给花费汇总盖上预算上限：over/over_by 供 UI 明确标出超预算。"""
    cap = float(cap or 0)
    total = float(summary.get("total") or 0)
    summary["cap"] = cap
    summary["over"] = bool(cap > 0 and total > cap)
    summary["over_by"] = round(max(0.0, total - cap), 1)
    return summary


def estimate_budget(
    itinerary: dict[str, Any],
    days: int | None = None,
    people: int | None = 1,
    rooms: int | None = None,
    food_per_person_per_day: float | None = None,
    hotel_per_night: float | None = None,
) -> dict[str, Any]:
    """按明细累加，缺项只允许使用调用方明确给出的预算标准。"""
    try:
        itinerary = itinerary or {}
        people = max(1, int(people or 1))
        day_list = itinerary.get("days") or []
        days = int(days or len(day_list) or 1)
        rooms = int(rooms or math.ceil(people / 2))
        food_rate = _to_float(food_per_person_per_day)
        hotel_rate = _to_float(hotel_per_night)

        summary = summarize_cost(itinerary)
        breakdown = dict(summary["breakdown"])
        fallback: list[str] = []
        if food_rate and food_rate > 0 and not any(it.get("type") in ("food", "meal") for _, _, it in iter_cost_items(itinerary)):
            breakdown["food"] = round(food_rate * people * days, 1)
            fallback.append("food")
        nights = max(days - 1, 0)
        if hotel_rate and hotel_rate > 0 and nights > 0 and not any(it.get("type") == "hotel" for _, _, it in iter_cost_items(itinerary)):
            breakdown["hotel"] = round(hotel_rate * rooms * nights, 1)
            fallback.append("hotel")
        return {
            "success": True,
            "total": round(sum(breakdown.values()), 1),
            "breakdown": breakdown,
            "estimated": bool(fallback),
            "estimated_categories": fallback,
            "source": "items+fallback" if fallback else "items",
            "meta": {
                "days": days,
                "people": people,
                "rooms": rooms,
                "nights": nights,
                "food_per_person_per_day": food_rate,
                "hotel_per_night": hotel_rate,
            },
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "success": False,
            "error": f"预算计算失败：{exc}",
            "total": 0,
            "breakdown": {"ticket": 0, "transport": 0, "food": 0, "hotel": 0},
        }


# --------------------------------------------------------------------------- #
# 统一入口
# --------------------------------------------------------------------------- #
_TOOL_FUNCS = {
    "geocode": geocode,
    "search_poi": search_poi,
    "get_weather": get_weather,
    "plan_route": plan_route,
}


def execute_tool(name: str, args: dict[str, Any], draft: dict[str, Any] | None = None) -> dict[str, Any]:
    """按名字执行工具（args 已过 pydantic 校验）；estimate_budget 自动注入当前行程草稿。"""
    try:
        if name == "estimate_budget":
            payload = dict(args or {})
            payload.pop("itinerary", None)
            return estimate_budget(draft or {}, **payload)
        func = _TOOL_FUNCS.get(name)
        if func is None:
            return {"success": False, "error": f"未知工具：{name}"}
        return func(**(args or {}))
    except TypeError as exc:
        return {"success": False, "error": f"工具参数错误：{exc}"}
    except Exception as exc:  # noqa: BLE001 - 任何异常都不许崩
        return {"success": False, "error": f"工具执行异常：{exc}"}
