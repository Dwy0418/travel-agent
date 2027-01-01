"""离线自检脚本：不需要任何 API Key，也不访问网络。

覆盖：
1. 预算计算（纯代码）
2. 校验层 6 条规则（天气 / 耗时 / 预算 / 营业时间 / 同行人 / 重复景点）
3. 坐标写反守卫、行程 JSON 解析容错
4. Agent 自纠错闭环（假 LLM 两轮：首轮出错 -> 校验 -> 重排 -> 通过）
5. Markdown 行程单渲染

运行：python selftest.py
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from travel_agent import agent, config, digest, long_haul, schemas, studio, tools, validator, zh_labels

TODAY = date.today()
START = (TODAY + timedelta(days=1)).isoformat()
D2 = (TODAY + timedelta(days=2)).isoformat()

RESULTS: list[tuple[str, bool, str]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((label, bool(ok), detail))


# --------------------------------------------------------------------------- #
# 假工具（离线替身高德 / Open-Meteo）
# --------------------------------------------------------------------------- #
REAL_ESTIMATE = tools.estimate_budget


def make_weather(rain_on: str = START):
    def weather(name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "get_weather":
            total = max(1, min(int(args.get("days") or 3), 16))
            days = []
            for offset in range(total):
                current = (TODAY + timedelta(days=offset)).isoformat()
                rain_prob = 70 if current == rain_on else 5
                rainy = rain_prob >= config.RAIN_PROB_THRESHOLD
                days.append(
                    {
                        "date": current,
                        "max_temp": 26,
                        "min_temp": 18,
                        "rain_prob": rain_prob,
                        "weathercode": 61 if rainy else 1,
                        "is_rainy": rainy,
                        "is_outdoor_ok": not rainy,
                    }
                )
            return {"success": True, "days": days, "timezone": "Asia/Shanghai"}
        if name == "plan_route":
            return {
                "success": True,
                "mode": args.get("mode", "driving"),
                "distance_m": 9000,
                "duration_sec": 1800,
                "cost_yuan": 30,
                "estimated": False,
            }
        return {"success": False, "error": f"未覆盖的工具：{name}"}

    return weather


def install_fakes(rain_on: str = START) -> None:
    """把 tools.execute_tool 换成离线版本（validator 与 agent 共用同一条通路）。"""
    weather = make_weather(rain_on)

    def fake_execute(name: str, args: dict[str, Any], draft: dict[str, Any] | None = None) -> dict[str, Any]:
        if name == "estimate_budget":
            payload = {k: v for k, v in (args or {}).items() if k != "itinerary"}
            return REAL_ESTIMATE(draft or {}, **payload)
        if name == "geocode":
            return {"success": True, "name": args.get("place_name"), "lng": 116.12, "lat": 24.29, "city": "梅州市"}
        if name == "search_poi":
            names = ("中国客家博物馆", "客家美术馆", "雁南飞茶田", "客家公园", "客家午餐", "客家酒店")
            pois = [{"name": place, "lng": 116.12, "lat": 24.29} for place in names]
            return {"success": True, "city": args.get("city"), "keyword": args.get("keyword"), "count": len(pois), "pois": pois}
        return weather(name, args)

    tools.execute_tool = fake_execute


# --------------------------------------------------------------------------- #
# 行程构造小工具
# --------------------------------------------------------------------------- #
def item(
    name: str,
    start: str,
    end: str,
    cost: float = 0.0,
    outdoor: bool = True,
    open_time: str = "08:00-18:00",
    kind: str = "attraction",
) -> dict[str, Any]:
    return {
        "start": start,
        "end": end,
        "type": kind,
        "name": name,
        "lng": 116.407,
        "lat": 24.276,
        "cost": cost,
        "indoor": not outdoor,
        "open_time": open_time,
        "transport": "driving",
        "walk_km": 1.5,
        "note": "",
    }


def day(no: int, date_str: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"day": no, "date": date_str, "weather_note": "", "items": items}


def itinerary(days: list[dict[str, Any]], city: str = "梅州市") -> dict[str, Any]:
    return {"city": city, "summary": "自检行程", "days": days, "tips": ["携带雨具"]}


def constraints(**overrides: Any) -> dict[str, Any]:
    raw = {
        "city": "梅州市",
        "days": 2,
        "people": 2,
        "budget": 1000,
        "start_date": START,
        "companions": "带老人",
        "preferences": "轻松一点",
        "request": "想去客家文化相关的地方",
    }
    raw.update(overrides)
    built = agent.build_constraints(raw)
    built["lng"], built["lat"] = 116.12, 24.29
    return built


def issues_of(plan: dict[str, Any], cons: dict[str, Any] | None = None) -> list[str]:
    return validator.validate(plan, cons or constraints(), router=tools.execute_tool)


def has_issue(issues: list[str], *keywords: str) -> bool:
    return any(all(word in issue for word in keywords) for issue in issues)


# --------------------------------------------------------------------------- #
# 行程样本
# --------------------------------------------------------------------------- #
BAD_PLAN = itinerary(
    [
        day(
            1,
            START,
            [
                item("雁南飞茶田", "09:00", "11:00", 300),
                item("客家公园", "11:30", "13:30", 200),
                item("千佛塔", "14:30", "16:30", 100),
            ],
        ),
        day(2, D2, [item("雁南飞茶田", "09:00", "11:00", 300)]),
    ]
)

GOOD_PLAN = itinerary(
    [
        day(
            1,
            START,
            [
                item("中国客家博物馆", "09:00", "11:00", 0, outdoor=False),
                item("打车去客家美术馆", "11:00", "11:20", 30, kind="transport"),
                item("客家午餐", "11:30", "12:30", 60, kind="food", outdoor=False),
                item("午间休息", "12:30", "13:15", 0, kind="rest", outdoor=False),
                item("客家美术馆", "13:30", "15:30", 20, outdoor=False),
                item("客家酒店", "16:00", "16:30", 200, kind="hotel", outdoor=False),
            ],
        ),
        day(
            2,
            D2,
            [
                item("雁南飞茶田", "09:00", "10:30", 60),
                item("打车去客家公园", "10:40", "11:00", 30, kind="transport"),
                item("客家午餐", "11:30", "12:30", 60, kind="food", outdoor=False),
                item("午间休息", "12:30", "13:15", 0, kind="rest", outdoor=False),
                item("客家公园", "13:30", "14:30", 0),
            ],
        ),
    ]
)


def as_text(plan: dict[str, Any], preamble: str = "好的，行程如下：") -> str:
    return f"{preamble}\n```json\n{json.dumps(plan, ensure_ascii=False, indent=2)}\n```\n希望有帮助。"


# --------------------------------------------------------------------------- #
# 1. 预算（纯代码）
# --------------------------------------------------------------------------- #
def test_budget() -> None:
    plan = itinerary(
        [
            day(
                1,
                "2026-01-01",
                [
                    item("A", "09:00", "11:00", 60),
                    item("B", "13:00", "15:00", 50),
                    item("打车", "15:00", "15:20", 30, kind="transport"),
                ],
            ),
            day(2, "2026-01-02", [item("C", "09:00", "11:00", 0)]),
        ]
    )
    budget = tools.estimate_budget(
        plan, days=2, people=2, rooms=1, food_per_person_per_day=150, hotel_per_night=200
    )
    breakdown = budget["breakdown"]
    check(
        "预算计算：门票/交通/餐饮/住宿",
        budget["success"]
        and budget["total"] == 940
        and breakdown == {"ticket": 110, "transport": 30, "food": 600, "hotel": 200},
        f"total={budget['total']} breakdown={breakdown}",
    )
    check("预算计算：2 天=1 晚住宿", budget["meta"]["nights"] == 1, f"nights={budget['meta']['nights']}")

    bad = tools.estimate_budget(plan, days=0, people="x")
    check("预算计算：非法入参不抛异常", bad["success"] is False and "error" in bad, str(bad.get("error"))[:60])


# --------------------------------------------------------------------------- #
# 2. 六条校验规则
# --------------------------------------------------------------------------- #
def test_weather_rule() -> None:
    plan = itinerary([day(1, START, [item("雁南飞茶田", "09:00", "11:00", 60)])])
    issues = issues_of(plan, constraints(days=1, budget=10000))
    check("校验-天气：雨天排户外景点被拦截", has_issue(issues, "降水概率", "户外景点"), "；".join(issues)[:120])

    indoor_plan = itinerary([day(1, START, [item("中国客家博物馆", "09:00", "11:00", 0, outdoor=False)])])
    indoor_issues = issues_of(indoor_plan, constraints(days=1, budget=10000))
    check("校验-天气：雨天排室内景点通过", not has_issue(indoor_issues, "降水概率"), "；".join(indoor_issues)[:120])


def test_duration_rule() -> None:
    plan = itinerary(
        [
            day(
                1,
                D2,
                [
                    item("景点1", "09:00", "11:00"),
                    item("景点2", "11:30", "13:30"),
                    item("景点3", "14:00", "16:00"),
                    item("景点4", "16:30", "18:30"),
                ],
            )
        ]
    )
    issues = issues_of(plan, constraints(days=1, budget=100000, companions=""))
    check("校验-耗时：4 个景点超过 8 小时被拦截", has_issue(issues, "总耗时", "超过当日可用"), "；".join(issues)[:120])


def test_dwell_target_advice() -> None:
    """超时反馈给出的压缩配额必须同时考虑「游览软上限」，不能只贴着 8 小时总时长。"""
    plan = itinerary(
        [
            day(
                1,
                D2,
                [
                    item("景点1", "09:00", "11:05"),
                    item("景点2", "11:40", "13:45"),
                    item("景点3", "14:20", "16:25"),
                ],
            )
        ]
    )
    issues = issues_of(plan, constraints(days=1, budget=100000, companions="带老人"))
    check(
        "校验-超时配额：带老人时目标压到 4 小时以内",
        has_issue(issues, "游览总时长", "游览上限 4 小时"),
        "；".join(issues)[:160],
    )


def test_budget_rule() -> None:
    plan = itinerary([day(1, D2, [item("收费景点", "09:00", "11:00", 500)])])
    issues = issues_of(plan, constraints(days=1, budget=300, companions=""))
    check("校验-预算：总预算超限被拦截", has_issue(issues, "超过用户设定的", "预算"), "；".join(issues)[:120])


def test_opening_rule() -> None:
    plan = itinerary(
        [day(1, D2, [item("开馆晚的馆", "09:00", "11:00", 0, outdoor=False, open_time="10:00-17:00")])]
    )
    issues = issues_of(plan, constraints(days=1, budget=10000, companions=""))
    check("校验-营业时间：早于开馆时间被拦截", has_issue(issues, "不在开放时段内"), "；".join(issues)[:120])

    monday = TODAY + timedelta(days=((7 - TODAY.weekday()) % 7) or 7)
    closed_plan = itinerary(
        [
            day(
                1,
                monday.isoformat(),
                [item("周一闭馆的馆", "10:00", "12:00", 0, outdoor=False, open_time="周一闭馆 10:00-17:00")],
            )
        ]
    )
    closed_issues = issues_of(
        closed_plan, constraints(days=1, budget=10000, companions="", start_date=monday.isoformat())
    )
    check("校验-营业时间：周一闭馆被拦截", has_issue(closed_issues, "闭馆"), "；".join(closed_issues)[:120])


def test_companion_rule() -> None:
    plan = itinerary(
        [
            day(
                1,
                D2,
                [
                    item("景点1", "09:00", "10:00"),
                    item("景点2", "10:30", "11:30"),
                    item("景点3", "13:00", "14:00"),
                    item("景点4", "14:30", "15:30"),
                ],
            )
        ]
    )
    issues = issues_of(plan, constraints(days=1, budget=100000))
    check("校验-同行人：老人同行单日景点数超限", has_issue(issues, "同行有老人"), "；".join(issues)[:120])
    check("校验-同行人：老人同行步行距离超限", has_issue(issues, "步行距离"), "；".join(issues)[:120])


def test_walk_limit_autofix() -> None:
    """带老人时单日园内步行超 5 公里必须由代码钳制，而不是只写进备注。"""
    def park_plan(walk: float, names: list[str]) -> dict[str, Any]:
        plan = itinerary([day(1, D2, [item(name, "09:00", "10:30") for name in names])])
        for index, entry in enumerate(plan["days"][0]["items"]):
            entry["start"], entry["end"] = f"{9 + index:02d}:00", f"{9 + index:02d}:30"
            entry["walk_km"] = walk
        return plan

    plan = park_plan(2.2, ["景点1", "景点2", "景点3", "景点4"])
    cons = constraints(days=1, budget=100000)
    notices = validator.autofix_walk_limit(plan, cons)
    left = plan["days"][0]["items"]
    total = round(sum(it["walk_km"] for it in left), 1)
    check(
        "同行人：园内步行超限时由代码钳制到 5 公里内",
        bool(notices) and total <= config.ELDER_WALK_KM_LIMIT,
        f"walk={total} notices={notices}",
    )
    check(
        "同行人：钳制后仍有景点可玩并给出文字提示",
        len(left) >= 1 and any("园内步行" in notice for notice in notices),
        f"items={len(left)} notices={notices}",
    )
    check(
        "同行人：钳制后校验不再报步行超限",
        not has_issue(issues_of(plan, cons), "步行距离"),
        "；".join(issues_of(plan, cons))[:140],
    )

    # 必去景点不能被钳制掉：只删非必去的那几个
    pinned = park_plan(2.5, ["普通甲", "必去景点", "普通乙"])
    cons_pinned = {**constraints(days=1, budget=100000), "must_do": "必去景点"}
    validator.autofix_walk_limit(pinned, cons_pinned)
    names_left = [it["name"] for it in pinned["days"][0]["items"]]
    check("同行人：钳制时保留用户必去的景点", names_left == ["普通甲", "必去景点"], str(names_left))

    # 单个景点自己就超过 5 公里：按上限折算，并写清折算原因
    solo = park_plan(6.4, ["超长园区"])
    solo_notices = validator.autofix_walk_limit(solo, cons)
    solo_item = solo["days"][0]["items"][0]
    check(
        "同行人：单景点超限时折算到上限并写明原因",
        solo_item["walk_km"] <= config.ELDER_WALK_KM_LIMIT
        and "折算" in str(solo_item.get("note") or "")
        and bool(solo_notices),
        f"walk={solo_item['walk_km']} note={solo_item.get('note')}",
    )


def test_hotel_closing_autofix() -> None:
    """末站到当晚住宿超过 25 公里时，就近换成检索到的真实酒店。"""
    hotel_poi = {"name": "近端酒店", "lng": 116.42, "lat": 24.28, "type": "hotel", "address": "近端路 1 号"}
    key = "search_poi:" + json.dumps({"city": "梅州市", "keyword": "酒店", "count": 4},
                                    sort_keys=True, ensure_ascii=False)
    engine = agent.TravelAgent(trace_callback=lambda entry: None, chat=lambda *a, **k: ({}, {}))
    engine.state = {"tool_results_cache": {key: {"success": True, "pois": [hotel_poi]}}, "trace_log": []}
    engine.round_no = 1

    plan = itinerary(
        [
            day(1, START, [item("远郊景区", "09:00", "11:00"), item("远郊酒店", "19:30", "20:00", 300, kind="hotel")]),
            day(2, D2, [item("城区景点", "09:00", "11:00")]),
        ]
    )
    far_hotel = plan["days"][0]["items"][1]
    far_hotel.update(lng=116.95, lat=24.295)  # 与末站相距约 80 公里
    notices = engine._swap_far_hotel(plan, {"city": "梅州市"})
    hotel = plan["days"][0]["items"][1]
    distance = tools.haversine_m(116.407, 24.276, hotel["lng"], hotel["lat"]) / 1000
    check(
        "住宿兜底：末站超 25 公里时就近换酒店",
        hotel["name"] == "近端酒店" and distance <= validator.DAILY_CLOSING_MAX_KM and bool(notices),
        f"name={hotel['name']} km={distance:.1f} notices={notices}",
    )
    check(
        "住宿兜底：换店后价格清零等待重新报价",
        hotel.get("cost") == 0 and hotel.get("cost_basis") == "unknown" and hotel.get("swapped_from") == "远郊酒店",
        str({k: hotel.get(k) for k in ("cost", "cost_basis", "swapped_from")}),
    )

    # 已经在 25 公里内的晚上不动
    nearby = itinerary(
        [
            day(1, START, [item("城区景点", "09:00", "11:00"), item("城区酒店", "19:30", "20:00", 300, kind="hotel")]),
            day(2, D2, [item("城区景点二", "09:00", "11:00")]),
        ]
    )
    check(
        "住宿兜底：25 公里内不换店",
        not engine._swap_far_hotel(nearby, {"city": "梅州市"}),
        str([it["name"] for it in nearby["days"][0]["items"]]),
    )


def test_route_anomaly_filter() -> None:
    """单段驾车 515 分钟这类跨城异常值按失败处理，不计入耗时与车费。"""
    real_provider = config.MAP_PROVIDER
    real_route = tools.osm_map.plan_route
    config.MAP_PROVIDER = "osm"
    try:
        tools.osm_map.plan_route = lambda *a, **k: {
            "success": True, "mode": "driving", "distance_m": 62000,
            "duration_sec": 515 * 60, "cost_yuan": 980.0,
        }
        broken = tools.plan_route(116.12, 24.29, 116.95, 24.30, "driving")
        tools.osm_map.plan_route = lambda *a, **k: {
            "success": True, "mode": "driving", "distance_m": 12000,
            "duration_sec": 1500, "cost_yuan": 36.0,
        }
        normal = tools.plan_route(116.12, 24.29, 116.18, 24.30, "driving")
    finally:
        config.MAP_PROVIDER = real_provider
        tools.osm_map.plan_route = real_route

    check(
        "路线体检：单段 515 分钟按失败处理",
        broken["success"] is False and broken.get("invalid") is True and "异常" in str(broken.get("error")),
        str(broken)[:160],
    )
    check(
        "路线体检：异常段不带耗时与车费（不污染单日总耗时和预算）",
        broken.get("duration_sec") is None and broken.get("cost_yuan") is None,
        str(broken)[:160],
    )
    check(
        "路线体检：正常车程照旧放行",
        normal["success"] is True and normal["duration_sec"] == 1500 and normal["cost_yuan"] == 36.0,
        str(normal)[:160],
    )


def test_duplicate_rule() -> None:
    plan = itinerary(
        [
            day(
                1,
                D2,
                [
                    item("某某古镇", "09:00", "11:00", 0, outdoor=False),
                    item("某某古镇", "13:00", "15:00", 0, outdoor=False),
                ],
            )
        ]
    )
    issues = issues_of(plan, constraints(days=1, budget=100000, companions=""))
    check("校验-重复景点：同名景点被拦截", has_issue(issues, "出现 2 次"), "；".join(issues)[:120])


def test_plan_level() -> None:
    good_issues = issues_of(GOOD_PLAN, constraints())
    check("校验-合规行程：0 个问题", good_issues == [], "；".join(good_issues)[:160])

    # 已知明细合计 900，单独验证超支，不依赖缺失的食宿价格。
    bad_issues = issues_of(BAD_PLAN, constraints(budget=850))
    hits = {
        "天气": has_issue(bad_issues, "降水概率"),
        "预算": has_issue(bad_issues, "超过用户设定的"),
        "重复": has_issue(bad_issues, "出现 2 次"),
    }
    check(
        "校验-问题行程：同时命中天气/预算/重复",
        all(hits.values()) and len(bad_issues) >= 5,
        f"{hits} issues={len(bad_issues)}",
    )


# --------------------------------------------------------------------------- #
# 3. 解析 / 参数防线 / 渲染
# --------------------------------------------------------------------------- #
def test_parsing() -> None:
    parsed, err = schemas.parse_itinerary(as_text(GOOD_PLAN))
    check("解析：带说明文字的 JSON 可解析", parsed is not None and len(parsed["days"]) == 2, str(err))

    parsed_raw, _ = schemas.parse_itinerary(json.dumps(GOOD_PLAN, ensure_ascii=False))
    check("解析：裸 JSON 可解析", parsed_raw is not None and parsed_raw["city"] == "梅州市")

    failed, err2 = schemas.parse_itinerary("我想想，大概去梅州吧，还没定。")
    check("解析：没有 JSON 时返回可读错误", failed is None and bool(err2), str(err2))

    odd = {
        "city": "梅州市",
        "days": [
            {
                "day": 1,
                "date": D2,
                "items": [{"start": "9：00", "end": "11:00", "type": "sight", "name": "某地", "cost": "60元"}],
            }
        ],
    }
    normalized, err3 = schemas.parse_itinerary(json.dumps(odd, ensure_ascii=False))
    first = normalized["days"][0]["items"][0] if normalized else {}
    check(
        "解析：中文冒号 / 非法 type / 带单位金额被归一",
        normalized is not None
        and first.get("start") == "9:00"
        and first.get("type") == "attraction"
        and first.get("cost") == 60.0,
        f"{first} {err3}",
    )


def test_coord_guard() -> None:
    args, err = schemas.validate_args("get_weather", {"lng": 24.29, "lat": 116.12, "days": 2})
    check("参数防线：天气接口经纬度写反被拒绝", args is None and "疑似" in (err or ""), str(err)[:100])

    args2, err2 = schemas.validate_args(
        "plan_route",
        {"origin_lng": 116.1, "origin_lat": 24.2, "dest_lng": 24.3, "dest_lat": 116.4, "mode": "driving"},
    )
    check("参数防线：路径规划经纬度写反被拒绝", args2 is None, str(err2)[:100])

    ok, err3 = schemas.validate_args("get_weather", {"lng": 116.12, "lat": 24.29, "days": 2})
    check("参数防线：正确坐标通过", ok is not None and ok["days"] == 2, str(err3))

    bad, err4 = schemas.validate_args("search_poi", {"city": "梅州", "keyword": "景点", "count": 99})
    check("参数防线：count 越界被拒绝", bad is None, str(err4)[:100])

    missing, err5 = schemas.validate_args("geocode", {})
    check("参数防线：缺必填参数被拒绝", missing is None, str(err5)[:100])


def test_markdown() -> None:
    cons = constraints()
    result = {
        "status": "ok",
        "constraints": cons,
        "itinerary": GOOD_PLAN,
        "budget": tools.estimate_budget(GOOD_PLAN, days=2, people=2, rooms=1),
        "issues": [],
        "iterations": 2,
        "tool_calls": 5,
        "cache_hits": 3,
        "elapsed": 1.2,
        "trace": [{"kind": "prepare", "line": "【准备】自检"}],
    }
    md = agent.render_markdown(result)
    check(
        "渲染：私人旅行杂志含每日时间线 / 住宿 / 预算 / 攻略，默认无技术过程",
        all(x in md for x in ("私人旅行杂志","## 每日行程","## 住宿","## 预算明细","## 出发攻略","第1天","总预算"))
        and "## 执行过程" not in md and "## 执行过程" in agent.render_markdown(result,include_diagnostics=True),
        md.splitlines()[0] if md else "空",
    )
    check(
        "渲染：类型 / 交通 / 预算项目全部中文",
        "·  景点" in md and "驾车" in md and "| 门票 |" in md and "attraction" not in md and "driving" not in md,
        "存在英文枚举值" if "attraction" in md or "driving" in md else "中文",
    )
    check(
        "渲染：执行过程不含原始坐标",
        "lng=" not in md and "lat=" not in md and "116.4" not in md,
        "含机器参数" if "lng=" in md or "lat=" in md else "干净",
    )


# --------------------------------------------------------------------------- #
# 4. Agent 自纠错闭环（假 LLM）
# --------------------------------------------------------------------------- #
def test_agent_self_correction() -> None:
    replies = [as_text(BAD_PLAN), as_text(GOOD_PLAN)]
    seen: list[list[dict[str, Any]]] = []
    counter = {"index": 0}

    def fake_chat(messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any):
        seen.append([dict(message) for message in messages])
        index = min(counter["index"], len(replies) - 1)
        counter["index"] += 1
        return {"role": "assistant", "content": replies[index]}, {"prompt_tokens": 900, "completion_tokens": 300}

    traces: list[dict[str, Any]] = []
    engine = agent.TravelAgent(trace_callback=traces.append, chat=fake_chat)
    result = engine.run(
        "想去客家文化相关的地方，行程轻松一点",
        {"city": "梅州市", "days": 2, "people": 2, "budget": 3000, "start_date": START, "companions": "带老人"},
    )

    check(
        "Agent：首轮失败后重排通过路线校验；价格待核实",
        result["status"] == "needs_adjustment" and result["budget"]["budget_status"] == "incomplete"
        and all("费用尚有" in issue for issue in result["issues"]),
        f"status={result['status']} issues={result['issues']}",
    )
    check("Agent：迭代 2 轮（一次重排）", result["iterations"] == 2, f"iterations={result['iterations']}")
    check(
        "Agent：问题以自然语言回灌给模型",
        len(seen) >= 2
        and any(
            message.get("role") == "user" and "行程有以下问题" in str(message.get("content"))
            for message in seen[1]
        ),
        f"第二轮消息数={len(seen[1]) if len(seen) > 1 else 0}",
    )
    check(
        "Agent：Trace 同时记录校验问题与工具调用",
        any(entry["kind"] == "issue" for entry in result["trace"])
        and any(entry["kind"] == "tool_call" for entry in result["trace"]),
        f"trace={len(result['trace'])}",
    )
    check("Agent：预算由代码计算且未超限", result["budget"]["total"] <= 3000, str(result["budget"].get("total")))
    check(
        "Agent：Trace 回调收到全部条目",
        len(traces) == len(result["trace"]) and len(traces) > 0,
        f"{len(traces)}",
    )
    check("Agent：返回的 Markdown 可导出", "## 预算明细" in result["markdown"], "缺少预算明细")
    check(
        "Agent：执行日志中文化且不含原始坐标",
        all(
            "lng=" not in entry["line"] and "lat=" not in entry["line"] and "命中缓存：" not in entry["line"]
            for entry in result["trace"]
        ),
        "；".join(e["line"] for e in result["trace"] if "lng=" in e["line"])[:120],
    )
    cache_lines = [entry["line"] for entry in result["trace"] if "命中缓存" in entry["line"]]
    check(
        "Agent：缓存命中只按轮汇总，不逐条打印",
        all("本轮命中缓存" in line for line in cache_lines),
        "；".join(cache_lines)[:120],
    )
    check(
        "Agent：执行过程不展示校验建议原文（完整建议仍回灌给模型）",
        all("室内候选不够时" not in entry["line"] for entry in result["trace"]),
        "；".join(entry["line"] for entry in result["trace"] if "室内候选不够时" in entry["line"])[:120],
    )


def test_zh_labels() -> None:
    """显示层：英文枚举必须全部有中文对照，日志必须是人话。"""
    enums = {
        "item_type": ["attraction", "rest", "transport", "hotel", "meal", "food", "shopping", "other"],
        "transport": ["driving", "walking", "transit", "riding", "taxi", "none"],
        "budget_item": ["ticket", "transport", "food", "hotel", "other"],
        "status": ["ok", "max_iterations", "failed"],
    }
    bad = [
        f"{name}({value})"
        for name, values in enums.items()
        for value in values
        if getattr(zh_labels, name)(value).isascii()
    ]
    check("显示层：英文枚举全部有中文对照", not bad, "、".join(bad))
    check(
        "显示层：工具调用改成人话",
        zh_labels.describe_tool_call("geocode", {"place_name": "梅州市"}) == "查询地名：梅州市"
        and zh_labels.describe_tool_call("search_poi", {"city": "梅州市", "keyword": "景点", "count": 8})
        == "搜索梅州市景点（取 8 个）"
        and zh_labels.describe_tool_call(
            "plan_route", {"mode": "driving"}, origin="中国客家博物馆", dest="嘉应古城"
        )
        == "规划路线：中国客家博物馆 → 嘉应古城（驾车）",
        zh_labels.describe_tool_call("plan_route", {"mode": "driving"}),
    )
    route_text = zh_labels.describe_tool_result(
        "plan_route",
        {"success": True, "distance_m": 2700, "duration_sec": 660, "cost_yuan": 9, "estimated": False},
    )
    check(
        "显示层：路线结果无坐标、带单位",
        route_text == "路线结果：2.7 公里 · 11 分钟 · 9 元",
        route_text,
    )
    check(
        "显示层：英文报错被翻成友好中文",
        "已跳过" in zh_labels.friendly_error("INVALID_USER_KEY")
        and zh_labels.friendly_error("接口超时 timeout") == "接口响应超时，已跳过该点",
        zh_labels.friendly_error("INVALID_USER_KEY"),
    )
    rows = zh_labels.plan_rows(GOOD_PLAN)
    kinds = {row["类型"] for row in rows}
    transports = {row["交通"] for row in rows}
    check(
        "显示层：行程表类型/交通列中文",
        bool(rows)
        and {"景点", "交通接驳"} <= kinds
        and all("attraction" not in kind and "transport" not in kind for kind in kinds)
        and all("driving" not in move and "transit" not in move for move in transports),
        str(rows[:3]),
    )
    budget_rows = zh_labels.budget_rows({"ticket": 110, "transport": 30, "food": 600, "hotel": 200})
    check(
        "显示层：预算表项目列中文",
        [row["项目"] for row in budget_rows] == ["门票", "交通", "餐饮", "住宿"],
        str(budget_rows),
    )
    check(
        "显示层：技术明细不含坐标与英文参数名",
        "坐标已记录到后台日志" in zh_labels.describe_technical(
            {"kind": "tool_call", "tool": "plan_route", "args": {"mode": "driving", "origin_lng": 116.1}}
        ),
        zh_labels.describe_technical({"kind": "tool_call", "tool": "plan_route", "args": {}}),
    )
    long_issue = (
        "第1天（2026-11-01）安排了户外景点「雁南飞茶田」，但当天降水概率 70%，户外景点不适宜，"
        "请换到晴天或改成室内景点（室内候选不够时，先用「地点检索」搜「博物馆」「美术馆」「展览馆」"
        "「科技馆」「商场」等关键词补充；不要靠重复同一两个室内景点凑数）"
    )
    short = zh_labels.short_issue(long_issue)
    check(
        "显示层：校验问题只显示结论（去长建议、保日期、超长截断）",
        "室内候选不够" not in short
        and "2026-11-01" in short
        and len(short) <= zh_labels.ISSUE_TEXT_LIMIT + 2
        and short.endswith("……"),
        short,
    )
    brief = "「雁南飞茶田」在行程中出现 2 次（第1天、第2天），请删除重复项"
    check("显示层：短问题原样显示", zh_labels.short_issue(brief) == brief, zh_labels.short_issue(brief))



def test_agent_max_iterations() -> None:
    """模型始终输出有问题的行程时，必须在 MAX_ITERATIONS 内停下，不能死循环。"""

    def stubborn_chat(messages: list[dict[str, Any]], tools: Any = None, **kwargs: Any):
        return {"role": "assistant", "content": as_text(BAD_PLAN)}, {}

    engine = agent.TravelAgent(chat=stubborn_chat)
    result = engine.run(
        "随便规划",
        {"city": "梅州市", "days": 2, "people": 2, "budget": 3000, "start_date": START, "companions": "带老人"},
    )
    check(
        "Agent：问题无法修复时不会死循环，并保留问题清单",
        result["status"] == "max_iterations"
        and 1 <= result["iterations"] <= config.MAX_ITERATIONS
        and len(result["issues"]) > 0,
        f"status={result['status']} iterations={result['iterations']} issues={len(result['issues'])}",
    )
    check(
        "Agent：同一组问题反复出现时提前止损",
        result["iterations"] < config.MAX_ITERATIONS,
        f"iterations={result['iterations']}（上限 {config.MAX_ITERATIONS}）",
    )


def test_ui_apptest() -> None:
    """界面冒烟只测页面，不触发干货网络；仍用真实后台加载和渲染逻辑。"""
    with patch.object(digest, "cache_for", side_effect=lambda city: (city, None)), \
            patch.object(digest, "fetch_digest", return_value={"status": "empty", "items": [], "message": "离线自检"}):
        _test_ui_apptest()


def _test_ui_apptest() -> None:
    """缺 Key 时应优雅报错而非白屏。"""
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:  # noqa: BLE001 - 未安装 streamlit 时跳过，不算失败
        check("界面：跳过（未安装 streamlit）", True)
        return

    page = str(Path(__file__).resolve().parent / "app.py")
    # 界面用例只验证「缺 Key 时的降级行为」，与本地 .env 是否已填 Key 无关：
    # 临时清空 Key，避免自检跑去真实调用（既慢又花钱）
    real_keys = (config.ZHIPU_API_KEY, config.AMAP_KEY)
    config.ZHIPU_API_KEY, config.AMAP_KEY = "", ""
    try:
        page_app = AppTest.from_file(page, default_timeout=90).run()
        check("界面：首屏无异常", not page_app.exception, str([e.value for e in page_app.exception]))
        check("界面：缺少 Key 时给出提示", any("缺少密钥" in w.value for w in page_app.warning))
        seed_md = " ".join(str(one.value) for one in page_app.markdown)
        check(
            "界面：标题与副标题已中文化",
            "旅游规划助手" in seed_md
            and all("DeepSeek" not in str(caption.value) for caption in page_app.caption),
            seed_md[:120],
        )

        check("界面：出发地首次需明确选择", page_app.session_state["f_origin"] is None and not page_app.session_state["f_origin_confirmed"])
        page_app.selectbox(key="f_origin").set_value("广州市").run()
        mode_boxes = [box for box in page_app.selectbox if str(box.label) == "往返大交通"]
        check(
            "界面：精确设置里有交通方式且默认高铁/动车",
            bool(mode_boxes) and str(mode_boxes[0].value) == "高铁/动车",
            str([(box.label, box.value) for box in page_app.selectbox]),
        )
        if mode_boxes:
            mode_boxes[0].set_value("飞机").run()
            check(
                "界面：交通方式切换后写入 session_state",
                str(page_app.session_state["f_transport_mode"]) == "飞机",
                str(page_app.session_state["f_transport_mode"]),
            )
            next(
                box for box in page_app.selectbox if str(box.label) == "往返大交通"
            ).set_value("高铁/动车").run()

        start = next((b for b in page_app.button if "开始规划" in str(b.label)), None)
        check("界面：首页保留「开始规划」按钮", start is not None, str([b.label for b in page_app.button])[:120])
        if start is not None:
            start.click().run()
        hint_md = " ".join(str(one.value) for one in page_app.markdown)
        # 前置校验在点按钮的这一轮直接画提示，不写 _run_now、不发请求，
        # 所以既不该有异常，也不该出现后端报错。
        check(
            "界面：缺必填项时只提示不白屏",
            not page_app.exception
            and not page_app.error
            and "还差" in hint_md
            and "目的地" in hint_md,
            f"exception={page_app.exception} error={[e.value for e in page_app.error]}",
        )
    finally:
        config.ZHIPU_API_KEY, config.AMAP_KEY = real_keys

    cons = constraints()
    result = {
        "status": "ok",
        "iterations": 2,
        "tool_calls": 5,
        "cache_hits": 3,
        "elapsed": 3.2,
        "issues": [],
        "constraints": cons,
        "itinerary": GOOD_PLAN,
        "budget": tools.apply_cap(tools.summarize_cost(GOOD_PLAN), float(cons["budget"])),
        "trace": [{"kind": "decision", "line": "【第 1 轮】模型决策：调用 1 个工具（地点检索）"}],
        # 结果页必须如实标出「程序兜底改了什么」：换掉的条目与估算金额分开说
        "code_changes": {
            "replaced": ["第 1 天「替换后的景点」替换了「原景点」"],
            "adjusted": ["第 1 天「压缩过的景点」：停留时长被压缩"],
            "estimated": ["第 1 天「客家餐馆」¥150（估算）"],
        },
    }
    result["markdown"] = agent.render_markdown(result)

    # 结果页单独开一个 AppTest：上一个实例点过卡片「看详情」，会留下 _open_detail；
    # 再注入 result 会让详情弹窗和结果页调整面板同时渲染出发地控件。生产路径在开跑时
    # 会清掉 _open_detail，结果页也没有打开详情的入口，所以这里不复用那个实例。
    result_app = AppTest.from_file(page, default_timeout=90).run()
    result_app.session_state["result"] = result
    result_app.run()
    check("界面：行程渲染无异常", not result_app.exception, str([e.value for e in result_app.exception]))

    md = " ".join(str(one.value) for one in result_app.markdown)
    cost_cells = re.findall(r"<td class='itn-cost'>(.*?)</td>", md, flags=re.S)
    table_sum = 0.0
    for cell in cost_cells:
        if "免费" in cell:
            continue
        digits = re.sub(r"[^\d.]", "", cell)
        if digits:
            table_sum += float(digits)
    check(
        "界面：表格逐行金额之和等于顶部总额",
        bool(cost_cells) and abs(round(table_sum, 1) - float(result["budget"]["total"])) < 0.01,
        f"table_sum={round(table_sum, 1)} total={result['budget']['total']} cells={len(cost_cells)}",
    )
    check(
        "界面：杂志时间轴及折叠中的完整价格明细均渲染",
        "itn-table" in md
        and all(head in md for head in ("时间", "安排", "交通方式", "花费", "贴心提示"))
        and "费用手账" in md and "journal-chapter" in md,
        md[:160],
    )
    check(
        "界面：封面及三个阅读指标，不展示工程信息",
        "journal-cover" in md and all(
            f'<span class="journal-label">{label}</span>' in md
            for label in ("目的地", "天气", "已计价小计")
        )
        and "耗时" not in md
        and not result_app.metric,
        str([m.label for m in result_app.metric]),
    )
    check(
        "界面：表格类型/交通列全中文",
        "attraction" not in md and "driving" not in md,
        "存在英文枚举值" if "attraction" in md or "driving" in md else "中文",
    )
    check(
        "界面：结果页提供 PDF 下载且不再展示英文折叠区",
        any("杂志 PDF" in str(button.label) for button in result_app.download_button)
        and "Trace" not in md
        and "结构化数据" not in md,
        str([button.label for button in result_app.download_button]),
    )
    visible = md + " " + " ".join(str(one.value) for one in result_app.caption)
    check(
        "界面：结果页说明哪些条目被代码替换、哪些金额是估算",
        any("程序兜底说明" in str(box.label) for box in result_app.expander)
        and "被程序替换的条目" in visible
        and "估算金额" in visible,
        " ".join(str(box.label) for box in result_app.expander),
    )


def test_route_v5_parsing() -> None:
    """回归：高德 V5 把 duration 放在 path.cost 里（driving/walking 用 paths，transit 用 transits）。

    之前按顶层 path["duration"] 取值，真实接口永远取不到 -> 静默降级成直线估算，
    耗时校验形同虚设。这里用真实响应结构的精简样本锁死解析逻辑。
    """

    def fake_get_json(url: str, params: dict[str, Any], *, retries=None) -> dict[str, Any]:
        payloads: dict[str, dict[str, Any]] = {
            tools.AMAP_REGEO: {"status": "1", "regeocode": {"addressComponent": {"citycode": "0753"}}},
            tools.ROUTE_URLS["driving"]: {
                "status": "1",
                "info": "OK",
                "route": {"taxi_cost": "23", "paths": [{"distance": "8620", "cost": {"duration": "1209"}}]},
            },
            tools.ROUTE_URLS["walking"]: {
                "status": "1",
                "route": {"paths": [{"distance": "7832", "cost": {"duration": "6266"}}]},
            },
            tools.ROUTE_URLS["transit"]: {
                "status": "1",
                "route": {"transits": [{"distance": "10717", "cost": {"duration": "5011", "transit_fee": "2.0"}}]},
            },
        }
        return payloads[url]

    real_get_json = tools._get_json
    real_key = config.AMAP_KEY
    real_provider = config.MAP_PROVIDER
    tools._get_json = fake_get_json
    config.AMAP_KEY = "test-key"
    config.MAP_PROVIDER = "amap"
    try:
        driving = tools.plan_route(116.12, 24.29, 116.18, 24.31, "driving")
        walking = tools.plan_route(116.12, 24.29, 116.18, 24.31, "walking")
        transit = tools.plan_route(116.12, 24.29, 116.18, 24.31, "transit")
    finally:
        tools._get_json = real_get_json
        config.AMAP_KEY = real_key
        config.MAP_PROVIDER = real_provider

    check(
        "路径解析：V5 driving 取 cost.duration 且不再降级",
        driving.get("success") is True and driving.get("duration_sec") == 1209 and driving.get("estimated") is False,
        str(driving),
    )
    check("路径解析：driving 优先用 route.taxi_cost 估费用", driving.get("cost_yuan") == 23, str(driving))
    check(
        "路径解析：V5 walking 免费且时长正确",
        walking.get("duration_sec") == 6266 and walking.get("cost_yuan") == 0,
        str(walking),
    )
    check(
        "路径解析：V5 transit 从 route.transits 取数",
        transit.get("distance_m") == 10717
        and transit.get("duration_sec") == 5011
        and transit.get("cost_yuan") == 2.0,
        str(transit),
    )


def test_leg_transport() -> None:
    """回归：模型只在景点写 transport 方式、不生成交通条目时，交通费必须由代码补进预算。"""
    engine = agent.TravelAgent(trace_callback=lambda e: None, chat=lambda *a, **k: ({}, {}))
    engine.state = {"tool_results_cache": {}, "trace_log": []}
    engine.round_no = 1

    plan = itinerary(
        [day(1, START, [item("中国客家博物馆", "09:00", "11:00", 0, outdoor=False), item("客家美术馆", "13:30", "15:30", 20, outdoor=False)])]
    )
    cost, notes = engine._leg_transport(plan)
    check("交通费补算：按相邻点位累加 plan_route 费用", cost == 30, f"cost={cost} notes={notes}")
    check("交通费补算：给出可追溯的明细", len(notes) == 1 and "元" in notes[0], str(notes))

    plan_with_item = itinerary(
        [
            day(
                1,
                START,
                [
                    item("中国客家博物馆", "09:00", "11:00", 0, outdoor=False),
                    item("打车去美术馆", "11:00", "11:20", 30, kind="transport"),
                    item("客家美术馆", "13:30", "15:30", 20, outdoor=False),
                ],
            )
        ]
    )
    engine.state = {"tool_results_cache": {}, "trace_log": []}
    cost2, notes2 = engine._leg_transport(plan_with_item)
    check("交通费补算：已有收费交通条目不重复累加", cost2 == 0 and not notes2, f"cost={cost2} notes={notes2}")
    check(
        "交通费补算：已有收费条目时兜底不再追加",
        agent._ensure_transport_items(plan_with_item, engine.state.get("leg_by_day") or {}) == 0,
        str(engine.state.get("leg_by_day")),
    )

    # 回归：模型只在景点行写 transport="driving"、金额完全没出现（¥3000 那单的真实形态）。
    missing_entry = itinerary(
        [
            day(
                1,
                START,
                [
                    item("中国客家博物馆", "09:00", "11:00", 0, outdoor=False),
                    item("客家美术馆", "13:30", "15:30", 20, outdoor=False),
                ],
            )
        ]
    )
    missing_entry["days"][0]["items"][1]["transport"] = "driving"
    issues_missing = issues_of(missing_entry, constraints(days=1, budget=10000))
    check(
        "交通费校验：景点行写了付费出行却没有车费条目，被要求补车费",
        has_issue(issues_missing, "没有单独的交通花费条目"),
        "；".join(issues_missing)[:160],
    )

    engine.state = {"tool_results_cache": {}, "trace_log": []}
    cost4, notes4 = engine._leg_transport(missing_entry)
    added = agent._ensure_transport_items(missing_entry, engine.state.get("leg_by_day") or {})
    summary = tools.summarize_cost(missing_entry)
    item_sum = round(
        sum(float(one.get("cost") or 0) for d in missing_entry["days"] for one in d["items"]), 1
    )
    check(
        "交通费兜底：没有交通条目时补出 transport 花费",
        cost4 > 0 and added == 1 and summary["breakdown"].get("transport", 0) > 0,
        f"cost={cost4} added={added} breakdown={summary['breakdown']}",
    )
    check(
        "交通费兜底：补条目后总额仍等于明细逐项累加",
        summary["total"] == item_sum,
        f"total={summary['total']} item_sum={item_sum}",
    )
    check(
        "交通费兜底：新增条目写回对应日期且带说明",
        any(
            one.get("type") == "transport" and one.get("cost") == 30 and "路线估算" in str(one.get("note"))
            for one in missing_entry["days"][0]["items"]
        ),
        str(missing_entry["days"][0]["items"][-1]),
    )

    engine.state = {"tool_results_cache": {}, "trace_log": []}
    walking_plan = itinerary(
        [
            day(
                1,
                START,
                [
                    item("中国客家博物馆", "09:00", "11:00", 0, outdoor=False),
                    {**item("客家美术馆", "13:30", "15:30", 20, outdoor=False), "transport": "walking"},
                ],
            )
        ]
    )
    cost3, _ = engine._leg_transport(walking_plan)
    check("交通费补算：步行段不计费", cost3 == 0, f"cost={cost3}")

    over = validator.validate(
        itinerary([day(1, START, [item("中国客家博物馆", "09:00", "11:00", 0, outdoor=False)])]),
        constraints(budget=100, days=1, people=1),
        router=tools.execute_tool,
        extra_transport=500,
    )
    check("预算校验：点间交通费计入总预算", has_issue(over, "超过用户设定的"), str(over)[:160])


def test_long_haul() -> None:
    """大交通：去程/回程必须写进首末日明细，首末日留半天，票价标注估算。"""
    base_days = [
        day(1, START, [
            item("首日景点A", "09:00", "11:00", 0, outdoor=False),
            item("首日景点B", "13:00", "15:00", 0, outdoor=False),
            item("首日景点C", "15:10", "17:30", 0, outdoor=False),
        ]),
        day(2, START, [
            item("中间日景点", "09:00", "11:00", 0, outdoor=False),
            item("中间日午餐", "12:00", "13:00", 40, kind="food", outdoor=False),
        ]),
        day(3, START, [
            item("末日景点A", "09:00", "11:00", 0, outdoor=False),
            item("末日景点B", "13:00", "15:00", 0, outdoor=False),
            item("末日景点C", "15:10", "17:30", 0, outdoor=False),
        ]),
    ]
    for mode in ("high_speed", "flight", "coach", "self_drive"):
        plan = itinerary(copy.deepcopy(base_days))
        cons = constraints(transport_mode=mode, days=3, people=2, budget=5000, origin="北京市")
        info = long_haul.apply(plan, cons, 1000, (116.4, 39.9), (121.47, 31.23), realtime=False)
        first = plan["days"][0]["items"][0]
        last = plan["days"][-1]["items"][-1]
        first_attr = [one for one in plan["days"][0]["items"] if one.get("type") == "attraction"]
        last_attr = [one for one in plan["days"][-1]["items"] if one.get("type") == "attraction"]
        summary = tools.summarize_cost(plan)
        item_sum = round(sum(float(one.get("cost") or 0) for d in plan["days"] for one in d["items"]), 1)
        check(
            f"大交通[{mode}]：首末条为去程/返程且标注估算",
            str(first.get("name", "")).startswith("去程：")
            and str(last.get("name", "")).startswith("返程：")
            and "估算" in str(first.get("name"))
            and "估算" in str(first.get("note")),
            f"{first.get('name')} / {last.get('name')}",
        )
        check(
            f"大交通[{mode}]：首末日各留半天（景点 <= 2）",
            len(first_attr) <= 2 and len(last_attr) <= 2,
            f"first={len(first_attr)} last={len(last_attr)}",
        )
        check(
            f"大交通[{mode}]：中间日不被裁剪",
            len(plan["days"][1]["items"]) == len(base_days[1]["items"]),
            str(len(plan["days"][1]["items"])),
        )
        check(
            f"大交通[{mode}]：往返票价计入 total 且等于明细和",
            info["total"] > 0 and summary["breakdown"].get("transport", 0) > 0
            and summary["total"] == item_sum,
            f"info={info['total']} summary={summary['total']} items={item_sum}",
        )
        long_haul_items = [
            one for d in plan["days"] for one in d["items"] if one.get("long_haul")
        ]
        check(f"大交通[{mode}]：只生成两条，不重复", len(long_haul_items) == 2, str(len(long_haul_items)))

    auto_near = itinerary(copy.deepcopy(base_days))
    long_haul.apply(auto_near, constraints(transport_mode="auto", days=3), 200, None, None)
    auto_far = itinerary(copy.deepcopy(base_days))
    long_haul.apply(auto_far, constraints(transport_mode="auto", days=3), 1500, None, None)
    check(
        "大交通：不限模式按距离选择（近途高铁/远途飞机）",
        long_haul.resolve_mode("auto", 200) == "coach"
        and long_haul.resolve_mode("auto", 800) == "high_speed"
        and long_haul.resolve_mode("auto", 1500) == "flight",
        "距离分流不正确",
    )
    check(
        "大交通：免费项目仍保持 0 元",
        all(float(one.get("cost") or 0) == 0 for one in auto_near["days"][1]["items"] if one.get("type") == "attraction"),
        str(auto_near["days"][1]["items"]),
    )


def test_fare_calibration() -> None:
    """分档估算必须贴近公开公布价（误差 <= 15%），且不再是单条线性公式。"""
    cases = [
        ("high_speed", 137, 54.5),
        ("high_speed", 308, 154.0),
        ("high_speed", 693, 309.0),
        ("high_speed", 1023, 443.5),
        ("high_speed", 2298, 862.0),
        ("train", 137, 21.5),
        ("train", 308, 50.5),
        ("train", 1318, 156.5),
        ("train", 2298, 251.0),
        ("flight", 1080, 800.0),
        ("flight", 1500, 950.0),
        ("flight", 2500, 1350.0),
        ("coach", 137, 40.0),
        ("coach", 690, 200.0),
        ("coach", 1000, 280.0),
    ]
    for mode, dist, real in cases:
        got = long_haul.estimate(mode, dist)["unit_price"]
        err = abs(got - real) / real
        check(f"分档估算[{mode} {dist}km] 误差 <= 15%", err <= 0.15,
              f"估算 {got} / 真实 {real} / 误差 {err * 100:.1f}%")

    short_rate = long_haul.estimate("high_speed", 137)["unit_price"] / 137
    long_rate = long_haul.estimate("high_speed", 2298)["unit_price"] / 2298
    check("高铁分档：长途单价低于短途", long_rate < short_rate * 0.95,
          f"{short_rate:.3f} -> {long_rate:.3f} 元/公里")
    anchors = sorted(long_haul.FARE_ANCHORS["high_speed"])
    first_slope = (anchors[1][1] - anchors[0][1]) / (anchors[1][0] - anchors[0][0])
    last_slope = (anchors[-1][1] - anchors[-2][1]) / (anchors[-1][0] - anchors[-2][0])
    check("高铁分档：长距离边际费率明显低于短途", last_slope < first_slope * 0.7,
          f"首段 {first_slope:.3f} 末段 {last_slope:.3f} 元/公里")

    flight_1080 = long_haul.estimate("flight", 1080)["unit_price"]
    flight_2160 = long_haul.estimate("flight", 2160)["unit_price"]
    check("飞机分档：不再是 400 + 0.9 元/公里无限线性", flight_2160 < 400 + 0.9 * 2160,
          f"1080={flight_1080} 2160={flight_2160} 线性值={400 + 0.9 * 2160:.0f}")

    drive = long_haul.estimate("self_drive", 1000)["unit_price"]
    check("自驾：保持油费+过路费口径（0.8-1.2 元/公里）", 0.8 * 1000 <= drive <= 1.2 * 1000, str(drive))


def test_long_haul_realtime() -> None:
    """模拟高德 V3 返回：解析 railway.spaces 真实票价；无对应车型回落估算。"""
    payload = {
        "status": "1",
        "route": {"transits": [
            {"duration": "22200", "segments": [
                {"railway": {"trip": "G5", "name": "G5(北京-上海)", "type": "G字头的高铁火车",
                             "departure_stop": {"name": "北京", "time": "0740"},
                             "arrival_stop": {"name": "上海", "time": "1232"},
                             "spaces": [{"code": "火车无座", "cost": "672.0"},
                                        {"code": "火车一等座", "cost": "1075.0"}]}},
            ]},
            {"duration": "58560", "segments": [
                {"railway": {"trip": "T109", "name": "T109(北京-上海)", "type": "T字头的特快火车",
                             "spaces": [{"code": "火车硬卧上铺", "cost": "304.5"}]}},
            ]},
        ]},
    }
    payload_train_only = {
        "status": "1",
        "route": {"transits": [
            {"duration": "58560", "segments": [
                {"railway": {"trip": "K341", "name": "K341(北京-天津)", "type": "K字头的快车火车",
                             "spaces": [{"code": "火车硬座", "cost": "21.5"}]}},
            ]},
        ]},
    }
    original_json = tools._get_json
    original_city = tools._citycode
    original_key = config.AMAP_KEY
    original_provider = config.MAP_PROVIDER
    try:
        config.AMAP_KEY = "selftest-key"
        config.MAP_PROVIDER = "amap"
        tools._citycode = lambda lng, lat: "010"
        tools._get_json = lambda *a, **k: copy.deepcopy(payload)
        live = long_haul.query_realtime("high_speed", (116.4, 39.9), (121.47, 31.23))
        tools._get_json = lambda *a, **k: copy.deepcopy(payload_train_only)
        miss = long_haul.query_realtime("high_speed", (116.4, 39.9), (117.2, 39.08))
        slow = long_haul.query_realtime("train", (116.4, 39.9), (117.2, 39.08))
    finally:
        tools._get_json = original_json
        tools._citycode = original_city
        config.AMAP_KEY = original_key
        config.MAP_PROVIDER = original_provider

    check("实时票价：G5 取最短耗时班次",
          live is not None and live["trips"] and live["trips"][0].startswith("G5"), str(live))
    check("实时票价：优先二等座，无座 672 兜底", live is not None and live["unit_price"] == 672.0,
          str(live and live.get("unit_price")))
    check("实时票价：标注来源与查询时间",
          live is not None and live.get("source") == "amap" and ":" in str(live.get("queried_at")),
          str(live and live.get("queried_at")))
    check("实时票价：无 G/D 时高铁返回 None（回落估算）", miss is None, str(miss))
    check("实时票价：普速模式命中 K 车硬座 21.5", slow is not None and slow["unit_price"] == 21.5,
          str(slow and slow.get("unit_price")))

    real = {
        "unit_price": 672.0, "duration_min": 292, "trips": ["G5"], "seats": ["火车无座"],
        "departure_stop": "北京", "arrival_stop": "上海", "departure_time": "0740",
        "arrival_time": "1232", "queried_at": "2026-11-19 10:00", "source": "amap",
    }
    days = [
        day(1, START, [item("首日景点A", "09:00", "11:00", 0, outdoor=False)]),
        day(2, START, [item("中间日景点", "09:00", "11:00", 0, outdoor=False)]),
        day(3, START, [item("末日景点A", "09:00", "11:00", 0, outdoor=False)]),
    ]
    plan = itinerary(copy.deepcopy(days))
    cons = constraints(transport_mode="high_speed", days=3, people=2, budget=6000, origin="北京市")
    original_query = long_haul.query_realtime
    try:
        long_haul.query_realtime = lambda mode, a, b: copy.deepcopy(real) if a == (116.4, 39.9) else None
        mixed = long_haul.apply(plan, cons, 1000, (116.4, 39.9), (121.47, 31.23), realtime=True)
    finally:
        long_haul.query_realtime = original_query

    first = plan["days"][0]["items"][0]
    last = plan["days"][-1]["items"][-1]
    check("实时接入：去程标注「实时」且写入车次", "实时" in str(first.get("name")) and "G5" in str(first.get("note")),
          f"{first.get('name')} / {first.get('note')}")
    check("实时接入：返程回落「估算」并标注非实时", "估算" in str(last.get("name")) and "非实时" in str(last.get("note")),
          f"{last.get('name')} / {last.get('note')}")
    check("实时接入：混合来源标记为 mixed", mixed.get("source") == "mixed", str(mixed.get("source")))
    check("实时接入：实时价按人数计价（672*2=1344）",
          mixed.get("outbound") == 1344 and mixed.get("total", 0) > 0,
          f"out={mixed.get('outbound')} total={mixed.get('total')}")


def test_truncated_json_fragment() -> None:
    """回归：输出被截断时，不能把某个「天」的片段当成整份行程。"""
    full = as_text(GOOD_PLAN)
    ok, err = schemas.parse_itinerary(full)
    check("解析：完整行程正常解析", ok is not None and len(ok.get("days") or []) == 2, str(err))

    truncated = full[: full.index('"days"') + 260]
    parsed, err = schemas.parse_itinerary(truncated)
    check("解析：截断输出不再被误判为合法行程", parsed is None, f"parsed={str(parsed)[:80]}")
    check("解析：截断时给出可操作提示", err is not None and "days" in err, str(err))
    check("解析：extract_json 仍然兼容非行程 JSON", (schemas.extract_json('{"a": 1}') or {}).get("a") == 1, "")


def test_split_opening_hours() -> None:
    """回归：分时段营业（午休闭馆）不能只按第一段判断。"""
    windows = validator.opening_windows("10:00-12:00 13:00-20:00")
    check("营业时间：午休分时段解析出两段", windows == [(600, 720), (780, 1200)], str(windows))

    plan = itinerary(
        [
            day(
                1,
                START,
                [{**item("道外巴洛克博物馆", "14:30", "16:00", 0, open_time="10:00-12:00 13:00-20:00")}],
            )
        ]
    )
    issues = issues_of(plan)
    check(
        "营业时间：下午时段进入分时段景点不再误判",
        not has_issue(issues, "不在开放时段内"),
        str(issues)[:160],
    )

    plan2 = itinerary(
        [
            day(
                1,
                START,
                [{**item("道外巴洛克博物馆", "12:30", "14:00", 0, open_time="10:00-12:00 13:00-20:00")}],
            )
        ]
    )
    issues2 = issues_of(plan2)
    check(
        "营业时间：午休时段仍会被拦下",
        has_issue(issues2, "不在开放时段内"),
        str(issues2)[:160],
    )


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# 配置：本地 .env 与云端 Streamlit Secrets 的取值顺序
# --------------------------------------------------------------------------- #
def test_config_secrets() -> None:
    # 没有 secrets.toml 时必须安静返回字符串（不能抛异常，否则 cli / evaluate 会崩）
    value = config._from_streamlit_secrets("AMAP_KEY")
    check("配置：Secrets 缺文件/缺键时不抛异常", isinstance(value, str), repr(value))

    probe = "SELFTEST_PROBE_ONLY"
    os.environ[probe] = "来自环境变量"
    try:
        check("配置：环境变量优先于 Secrets 与默认值", config._cfg(probe, "默认值") == "来自环境变量")
    finally:
        os.environ.pop(probe, None)

    # CLI / 评测环境没有 streamlit、也没有 secrets.toml 时，必须判定为"不在 Streamlit 里"，
    # 否则会为了取一个空 Secrets 白导入 streamlit。selftest 里前面的 AppTest 用例已经把
    # streamlit 载入 sys.modules，这里临时摘掉再还原，模拟真实的脚本环境。
    secrets_files = (
        Path.home() / ".streamlit" / "secrets.toml",
        config.BASE_DIR / ".streamlit" / "secrets.toml",
    )
    st_module = sys.modules.pop("streamlit", None)
    try:
        if not any(p.exists() for p in secrets_files):
            check("配置：非 Streamlit 环境不判定为线上", config._under_streamlit() is False)
            check("配置：非 Streamlit 环境返回值恒为空串", config._from_streamlit_secrets("AMAP_KEY") == "")
    finally:
        if st_module is not None:
            sys.modules["streamlit"] = st_module


def test_digest() -> None:
    """小红书干货：页面解析 / 目的地过滤 / 抓不到时的结构化降级。"""
    from tempfile import mkdtemp

    from travel_agent import digest

    html = (
        "<script>window.__INITIAL_STATE__={\"note\":{\"noteDetailMap\":{\"n1\":{\"note\":"
        "{\"title\":\"成都 3 天攻略\",\"desc\":\"第一天宽窄巷子\",\"imageList\":[{\"urlDefault\":\"https://img/1.jpg\"}],"
        "\"user\":{\"nickname\":\"博主\"},\"interactInfo\":{\"likedCount\":\"1.2w\"},\"type\":\"normal\","
        "\"pwaAddDesktopPrompt\":undefined,\"pendingNoteIds\":new Set([])}}}}}</script>"
    )
    state = digest._parse_state(html)
    note = state["note"]["noteDetailMap"]["n1"]["note"] if state else {}
    check("干货：笔记页 __INITIAL_STATE__ 可解析", note.get("title") == "成都 3 天攻略", str(state)[:80])
    check("干货：点赞 1.2w 转成 12000", digest._to_int("1.2w") == 12000)
    check("干货：点赞 1.2万 转成 12000", digest._to_int("1.2万") == 12000)

    tokens = digest._city_tokens("成都市")
    check("干货：成都市能拆出短地名", "成都" in tokens and digest._search_keyword("成都市") == "成都", str(tokens))
    good = {"title": "成都 3 天 2 夜攻略", "desc": "路线与美食" * 20, "images": ["https://img/1.jpg"], "likes": 300}
    bad = {"title": "西安 4 日游", "desc": "从成都出发去西安", "images": ["https://img/1.jpg"], "likes": 999}
    check("干货：标题含目的地才算匹配", digest._score(good, tokens) >= 0)
    check("干货：标题不含目的地直接淘汰", digest._score(bad, tokens) < 0)

    # 搜索为空/被拦截时必须返回结构化状态，不能抛异常
    original_dir = digest.CACHE_DIR
    original_search = digest._search_note_ids
    digest.CACHE_DIR = Path(mkdtemp())
    try:
        digest._search_note_ids = lambda session, queries: ([], {"requests": 2, "captcha": 1, "sources": []})
        result = digest.fetch_digest("测试城", force=True)
        check("干货：搜索被拦截时返回 blocked 而不是异常", result.get("status") == "blocked", str(result)[:80])
        digest._search_note_ids = lambda session, queries: ([], {"requests": 2, "captcha": 0, "sources": []})
        result = digest.fetch_digest("测试城", force=True)
        check("干货：无结果时返回 empty 并带提示", result.get("status") == "empty" and bool(result.get("message")))

        # 7 天缓存：命中不发请求；过期后只有允许刷新才重抓
        import time as _time

        now = _time.time()
        payload = {
            "version": digest.PAYLOAD_VERSION,
            "status": "ok",
            "message": "cached",
            "items": [{"id": "n1", "title": "成都 3 天攻略", "bucket": "热门", "images": [], "cover": None}],
            "stats": {"candidates": 3},
            "source": "test",
            "fetched_at": digest._fmt_ts(now - 3600),
            "fetched_ts": now - 3600,
            "expires_at": digest._fmt_ts(now + digest.CACHE_TTL - 3600),
            "expires_ts": now + digest.CACHE_TTL - 3600,
            "ttl_days": digest.CACHE_TTL_DAYS,
        }
        digest._write_cache(digest._cache_file("payloads", "缓存城"), payload)
        calls = {"n": 0}

        def fake_search(session, queries):
            calls["n"] += 1
            return ([], {"requests": 1, "captcha": 0, "sources": []})

        digest._search_note_ids = fake_search
        hit = digest.fetch_digest("缓存城")
        check("干货：7 天内命中缓存且零网络请求", bool(hit["stats"].get("cached")) and calls["n"] == 0)
        check("干货：缓存带抓取时间/下次更新时间", bool(hit.get("fetched_at")) and bool(hit.get("expires_at")))

        expired = dict(payload, expires_ts=now - 10, fetched_ts=now - 8 * 86400)
        digest._write_cache(digest._cache_file("payloads", "缓存城"), expired)
        no_refresh = digest.fetch_digest("缓存城", allow_refresh=False)
        check("干货：过期但未允许刷新时不发请求", bool(no_refresh.get("expired")) and calls["n"] == 0)
        refreshed = digest.fetch_digest("缓存城")
        check("干货：过期且允许刷新时会重新抓", calls["n"] == 1)
        check("干货：重抓失败时回退旧缓存并标注 stale", bool(refreshed["stats"].get("stale")) and len(refreshed["items"]) == 1)

        popular = {"id": "a", "title": "成都热门市集攻略", "desc": "路线" * 40, "images": ["https://img/1.jpg"], "likes": 800}
        niche = {"id": "b", "title": "成都小众冷门公园", "desc": "人少" * 40, "images": ["https://img/1.jpg"], "likes": 30}
        picked = digest._select_notes([popular, niche], tokens, 4)
        check("干货：热门与小众都会各取若干", {item.get("bucket") for item in picked} == {"热门", "小众"})

        # 正文：完整保留，不做 170 字截断；只清理表情占位符
        long_body = "成都攻略第一段\n\n[偷笑R]第二段" + "很长的正文" * 80
        cleaned = digest._clean_body(long_body)
        check(
            "干货：正文完整保留不截断",
            ("很长的正文" * 80) in cleaned and "[偷笑R]" not in cleaned and len(cleaned) > 400,
            str(len(cleaned)),
        )

        # 缩略图：整本图集每张都生成方形缩略图
        try:
            from PIL import Image as _Image

            sample = Path(mkdtemp()) / "shot.png"
            _Image.new("RGB", (400, 300), (200, 60, 60)).save(sample)
            thumb = digest._make_thumb(str(sample), "note1", 0)
            check("干货：缩略图生成成功且文件存在", bool(thumb) and Path(thumb).exists(), str(thumb))
        except ImportError:
            pass

        # B 站补位：只认标题含目的地的视频，同批不重复，无相关就留空
        original_bili = digest._bili_search
        digest._bili_search = lambda session, keyword: [
            {"bvid": "BV1xx", "title": "上海外滩夜景", "author": "up", "play": 9000, "tag": "上海", "description": ""},
            {"bvid": "BV2yy", "title": "成都美食攻略合集", "author": "up2", "play": 300, "tag": "成都 美食", "description": ""},
            {"bvid": "BV3zz", "title": "成都美食探店", "author": "up3", "play": 100, "tag": "美食", "description": ""},
        ]
        try:
            video_items = [
                {"id": "a", "title": "成都美食攻略", "body": "宽窄巷子"},
                {"id": "b", "title": "成都美食合集", "body": "火锅"},
                {"id": "c", "title": "成都住宿推荐", "body": "春熙路"},
            ]
            video_stats: dict[str, Any] = {}
            digest._attach_videos(None, "成都市", video_items, video_stats)
            check("干货：B 站视频按标题相关性挑选", video_items[0]["video"]["bvid"] == "BV2yy", str(video_items[0].get("video")))
            check("干货：同批不重复用同一条视频", video_items[1]["video"]["bvid"] == "BV3zz")
            check(
                "干货：无关视频不硬凑且写明原因",
                video_items[2]["video"] is None and "如实留空" in str(video_items[2].get("video_note")),
            )
            check("干货：补位数量写入 stats", video_stats.get("videos") == 2, str(video_stats))
        finally:
            digest._bili_search = original_bili

        # 旧版结构（v3 只存 2 张图、字段是 excerpt）缓存必须自动失效
        digest._write_cache(
            digest._cache_file("payloads", "缓存城"),
            dict(payload, version=digest.PAYLOAD_VERSION - 1),
        )
        check("干货：旧版本缓存自动失效", digest.peek_cache("缓存城") is None)

    finally:
        digest.CACHE_DIR = original_dir
        digest._search_note_ids = original_search

    # 页面层：不再出现「打开原笔记」外链，卡片用全文 + 缩略图 + 视频
    app_source = Path(__file__).with_name("app.py").read_text(encoding="utf-8")
    check(
        "干货：页面已移除原笔记跳转链接",
        "打开原笔记" not in app_source and "xhs-link" not in app_source,
    )
    check(
        "干货：卡片用全文与整本图集渲染",
        "xhs-body" in app_source and "_digest_gallery" in app_source and "_digest_video" in app_source,
    )


def main() -> int:
    # 测试必须与用户本机的已保存表单、偏好和行程完全隔离。
    with TemporaryDirectory(prefix="travel-agent-selftest-") as data, patch.dict(os.environ, {"TRAVEL_AGENT_DATA": data}):
        return _run_selftests()


def _run_selftests() -> int:
    install_fakes()
    tests = (
        test_budget,
        test_weather_rule,
        test_duration_rule,
        test_dwell_target_advice,
        test_budget_rule,
        test_opening_rule,
        test_companion_rule,
        test_walk_limit_autofix,
        test_hotel_closing_autofix,
        test_route_anomaly_filter,
        test_duplicate_rule,
        test_plan_level,
        test_parsing,
        test_coord_guard,
        test_markdown,
        test_route_v5_parsing,
        test_leg_transport,
        test_long_haul,
        test_fare_calibration,
        test_long_haul_realtime,
        test_truncated_json_fragment,
        test_split_opening_hours,
        test_agent_self_correction,
        test_zh_labels,
        test_agent_max_iterations,
        test_ui_apptest,
        test_config_secrets,
        test_digest,
    )
    for test in tests:
        try:
            test()
        except Exception as exc:  # noqa: BLE001 - 单个用例失败不影响其它用例
            check(f"{test.__name__} 抛出异常", False, f"{type(exc).__name__}: {exc}")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    for label, ok, detail in RESULTS:
        print(f"{'[OK]' if ok else '[FAIL]'} {label}" + (f" | {detail}" if not ok and detail else ""))
    print("-" * 68)
    print(f"自检结果：{passed}/{total} 通过")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
