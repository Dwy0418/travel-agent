"""演示用启动壳：把高德查询换成本地虚拟数据，便于截图；不参与线上运行。

用法（仅本地截图）：
    $env:DEMO_MODE="ok"; streamlit run tools/_demo_app.py --server.port 8512
"""

from __future__ import annotations

import os
from pathlib import Path
import runpy
import sys

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from probe_swap_ui import build_result, fake_route, fake_weather  # noqa: E402
from travel_agent import tools  # noqa: E402

MODE = os.environ.get("DEMO_MODE", "ok")

MUSEUM = {
    "name": "首都博物馆", "lng": 116.340, "lat": 39.907, "address": "复兴门外大街16号",
    "open_time": "09:00-17:00", "cost": 60, "type": "科教文化服务;博物馆", "photos": [],
}
CLOSED = {
    "name": "周六闭馆的展馆", "lng": 116.350, "lat": 39.910, "address": "示例路 1 号",
    "open_time": "周六闭馆 09:00-17:00", "cost": 30, "type": "科教文化服务;展览馆", "photos": [],
}
FAR = {
    "name": "远到赶不上的馆", "lng": 116.520, "lat": 40.050, "address": "示例路 99 号",
    "open_time": "09:00-17:00", "cost": 20, "type": "科教文化服务;博物馆", "photos": [],
}


def demo_search(city, keyword, count=10):
    pois = [MUSEUM] if MODE == "ok" else [CLOSED, FAR, dict(MUSEUM, name="什刹海")]
    return {"success": True, "city": city, "keyword": keyword, "count": len(pois), "pois": [dict(p) for p in pois]}


def demo_route(a, b, c, d, mode="driving"):
    minutes = 12 if MODE == "ok" else 40  # 演示「赶不上」时统一给 40 分钟
    return {"success": True, "mode": mode, "distance_m": 5000, "duration_sec": minutes * 60,
            "cost_yuan": 0, "estimated": False}


tools.search_poi = demo_search
tools.plan_route = demo_route
tools.get_weather = fake_weather

if "result" not in st.session_state:
    st.session_state["result"] = build_result()

runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
