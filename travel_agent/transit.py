"""海外市内公共交通：Transitous（MOTIS）公开接口，免 Key。

高德只覆盖国内，海外城市过去只能走 Geoapify / OSRM 的步行与驾车，公交地铁一律
返回「不支持」。Transitous 把各地公开的 GTFS / NeTEx / GTFS-RT 时刻表统一成
MOTIS 的 /api/v1/plan，返回真实班次、换乘次数与用时，可以补上海外公交这一块。

覆盖范围由各地是否公开时刻表决定（欧洲最全，日韩、东南亚、北美主要城市基本可用），
查不到班次时明确返回失败，由上层退回驾车并标注估算，不编造线路。

坐标一律 WGS-84（与海外行程一致）。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

import requests

from . import config

Fetch = Callable[..., Any]
HEADERS = {
    "User-Agent": "travel-agent/1.0 (+https://github.com/Dwy0418/travel-agent)",
    "Accept": "application/json",
}
#: 公共接口不做批量并发：同一进程内串行并留最小间隔，避免被限流
_LOCK = threading.Lock()
_LAST_CALL = 0.0
MIN_INTERVAL = 1.0
#: 步行段在 MOTIS 里带 distance，乘车段不带，用直线距离补齐整车里程
DETOUR = 1.2


def _summary(legs: list[dict[str, Any]]) -> str:
    """把 leg 列表压成「步行 3 分 → 地铁 E 2 分」这样的一行，供行程备注展示。"""
    words = []
    for leg in legs:
        minutes = max(1, round(float(leg.get("minutes") or 0)))
        mode = str(leg.get("mode") or "")
        if mode == "WALK":
            words.append(f"步行 {minutes} 分")
        elif mode == "BIKE":
            words.append(f"骑行 {minutes} 分")
        else:
            line = str(leg.get("line") or "").strip()
            label = {"SUBWAY": "地铁", "BUS": "公交", "TRAM": "有轨电车", "RAIL": "火车",
                     "REGIONAL_RAIL": "区域铁路", "FERRY": "轮渡", "FUNICULAR": "缆车",
                     "CABLE_CAR": "缆车", "GONDOLA": "索道", "COACH": "长途汽车"}.get(mode, "公共交通")
            words.append(f"{label}{(' ' + line) if line else ''} {minutes} 分")
    return " → ".join(words)


def _legs(itinerary: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for leg in itinerary.get("legs") or []:
        if not isinstance(leg, dict):
            continue
        route = leg.get("route") if isinstance(leg.get("route"), dict) else {}
        line = str(leg.get("routeShortName") or route.get("shortName")
                   or leg.get("tripShortName") or "")
        if line.isdigit() and len(line) > 4:
            # MOTIS 偶尔把内部车次 id 当线路名返回（如 19580464），对用户没意义
            line = ""
        out.append({
            "mode": str(leg.get("mode") or ""),
            "line": line,
            "minutes": round(float(leg.get("duration") or 0) / 60.0, 1),
            "distance_m": leg.get("distance"),
        })
    return out


def _distances(legs: list[dict[str, Any]]) -> float | None:
    walked = sum(float(leg["distance_m"]) for leg in legs
                 if leg.get("mode") == "WALK" and isinstance(leg.get("distance_m"), (int, float)))
    return walked or None


def plan(origin_lng: float, origin_lat: float, dest_lng: float, dest_lat: float,
         *, fetch: Fetch | None = None, timeout: int = 15) -> dict[str, Any]:
    """查一段公共交通：澳门/东京/巴黎这类有公开时刻表的城市才查得到班次。"""
    global _LAST_CALL
    url = config.TRANSITOS_BASE_URL
    params = {
        "fromPlace": f"{origin_lat:.6f},{origin_lng:.6f}",
        "toPlace": f"{dest_lat:.6f},{dest_lng:.6f}",
        "numItineraries": 3,
    }
    try:
        if fetch is None:
            with _LOCK:
                pause = MIN_INTERVAL - (time.monotonic() - _LAST_CALL)
                if pause > 0:
                    time.sleep(pause)
                _LAST_CALL = time.monotonic()
                response = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
                response.raise_for_status()
                data = response.json()
        else:
            data = fetch(url, params, HEADERS, timeout)
        itineraries = [it for it in (data.get("itineraries") or []) if isinstance(it, dict)]
        if not itineraries:
            return {"success": False, "mode": "transit", "unknown": True, "estimated": False,
                    "error": "当地没有可查的公共交通班次（可能未公开时刻表），已改按其他方式估算"}
        best = min(itineraries, key=lambda it: float(it.get("duration") or 1e9))
        duration = float(best.get("duration") or 0)
        if duration <= 0:
            raise ValueError("班次用时无效")
        legs = _legs(best)
        walked = _distances(legs)
        # MOTIS 只给步行段里程：乘车段按直线 × 绕行系数补齐，否则「1.2 公里走了 20 分钟」
        # 会在上层路线体检里被当成速度异常。
        straight = haversine_m(origin_lng, origin_lat, dest_lng, dest_lat)
        distance = max(walked or 0.0, straight * DETOUR)
        return {
            "success": True,
            "mode": "transit",
            "distance_m": round(distance),
            "duration_sec": round(duration),
            # 当地票价没有统一数据源：这里只给一个量级估算，页面上会标「车费待核」
            "cost_yuan": round(max(2.0, distance / 1000.0 * 0.6), 1),
            "estimated": False,
            "cost_estimated": True,
            "distance_estimated": walked is None,
            "provider": "transitous",
            "transfers": int(best.get("transfers") or 0),
            "legs": legs,
            "summary": _summary(legs),
        }
    except Exception as exc:  # noqa: BLE001 - 查不到就交回上层降级
        return {"success": False, "mode": "transit", "unknown": True, "estimated": False,
                "error": f"公共交通查询失败（{type(exc).__name__}）"}


def haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    import math

    radius = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))
