"""校验与自纠错层：6 项纯 Python 校验，问题以自然语言返回给模型重排。

校验项：天气 / 路程耗时 / 预算 / 营业时间 / 同行人约束 / 重复景点
（所有数字由代码计算，模型不参与算数）
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Callable

from . import config, tools

Router = Callable[[str, dict[str, Any]], dict[str, Any]]

INDOOR_KEYWORDS = ("博物馆", "美术馆", "展览馆", "纪念馆", "图书馆", "科技馆", "寺", "庙", "宫", "室内", "温泉", "商场", "影院")
CLOSED_WORDS = ("闭馆", "休息", "不开放", "暂停开放", "停止营业")
WEEKDAY_INDEX = {"周一": 0, "周二": 1, "周三": 2, "周四": 3, "周五": 4, "周六": 5, "周日": 6, "周天": 6}
ELDER_WORDS = ("老人", "长辈", "父母", "爷爷", "奶奶", "外公", "外婆", "腿脚")
CHILD_WORDS = ("小孩", "儿童", "孩子", "亲子", "宝宝", "婴儿")
#: 山类点位：「不想爬山」时一律不排
MOUNTAIN_WORDS = ("山", "岭", "峰", "登山", "索道", "长城")
#: 这些交通方式不可能免费，条目 cost 必须写实际金额，否则总价会被人为压低
PAID_TRANSPORT_WORDS = ("打车", "出租", "网约车", "自驾", "包车", "高铁", "动车", "机票", "地铁", "公交")
# 这些字眼代表确实不需要花钱的用餐安排，其余 food/meal 条目 cost=0 一律要求补金额。
FREE_MEAL_WORDS = ("免费", "自带", "干粮", "零食", "水果", "饮水")
# 可执行性补丁：这些是「没定餐厅」的占位说法，必须用 search_poi 的真实餐厅替换
PLACEHOLDER_MEAL_WORDS = (
    "待定", "待安排", "待定）", "敬请安排", "自行安排", "自理", "推荐餐厅",
    "特色餐厅", "当地餐厅", "当地特色", "美食街（", "美食广场", "小吃街（",
    "酌情", "灵活安排", "自由用餐", "自由觅食",
)
# 当天最后一个景点到当晚住宿的直线距离上限（公里）：超过就视为夜里折返过远
DAILY_CLOSING_MAX_KM = 25.0
#: 孕妇 / 无障碍硬需求时要避开的点位特征
ACCESS_BLOCK_WORDS = ("登山", "爬山", "长城", "陡坡", "长台阶", "索道", "山", "岭", "峰")


def default_router(name: str, args: dict[str, Any]) -> dict[str, Any]:
    return tools.execute_tool(name, args)


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #
def parse_hm(text: Any) -> int | None:
    """'09:30' / '9：30' -> 分钟数。"""
    if not isinstance(text, str):
        return None
    match = re.match(r"^\s*(\d{1,2})\s*[:：]\s*(\d{2})", text)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 24 and 0 <= minute < 60):
        return None
    return hour * 60 + minute


def fmt_hm(minutes: float) -> str:
    total = int(round(minutes))
    return f"{total // 60:02d}:{total % 60:02d}"


# 时间自愈：这些类型默认占用的分钟数，仅用于「缺时间 / 结束早于开始」兜底
AUTOFIX_MINUTES: dict[str, int] = {"attraction": 120, "food": 60, "hotel": 30, "transport": 30, "rest": 45}
DAY_OPEN_MIN = 9 * 60    # 与提示词口径一致：早 9 点开始
DAY_CLOSE_MIN = 18 * 60  # 晚 6 点收尾


def autofix_times(itinerary: dict[str, Any]) -> int:
    """把「结束不晚于开始」和「与上一项重叠」这两类纯时间问题按顺序平移开。

    只挪时间：不改点位、不改时长、也不替模型删景点。平移会越过 18:00 的就原样留着，
    交给模型重排（那种情况本来就要少排一个点，代码不该替用户做取舍）。返回修了几条。
    """
    fixed = 0
    for day in itinerary.get("days") or []:
        cursor = DAY_OPEN_MIN
        items = day.get("items") or []
        # 先看下一处不能移动的时间，避免将原本不冲突的条目移到车次或预约上。
        bounds = [DAY_CLOSE_MIN] * len(items)
        bound = DAY_CLOSE_MIN
        for i in reversed(range(len(items))):
            it = items[i]
            if it.get("long_haul") or it.get("locked"):
                t = parse_hm(it.get("start"))
                bound = min(bound, t if t is not None else 0)
            bounds[i] = bound
        for i, item in enumerate(items):
            start = parse_hm(item.get("start"))
            end = parse_hm(item.get("end"))
            if item.get("long_haul") or item.get("locked"):
                cursor = max(cursor, end if end is not None else DAY_CLOSE_MIN)
                continue
            if item.get("type") == "transport" and not item.get("start") and not item.get("end"):
                continue
            default = AUTOFIX_MINUTES.get(str(item.get("type") or ""), 60)
            begin = start if start is not None else cursor
            duration = end - begin if end is not None and end > begin else default
            proposed = max(begin, cursor)
            if (start, end) != (proposed, proposed + duration):
                windows = opening_windows(str(item.get("open_time") or ""))
                if windows:
                    possible = [max(a, proposed) for a,b in windows if max(a, proposed)+duration <= b]
                    if not possible:
                        cursor = max(cursor, end or begin)
                        continue
                    proposed = min(possible)
                if proposed + duration > bounds[i]:
                    cursor = max(cursor, end or begin)
                    continue
                item["start"], item["end"] = fmt_hm(proposed), fmt_hm(proposed+duration)
                fixed += 1
            cursor = proposed + duration
    return fixed


def to_date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str) and value.strip():
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
            try:
                return datetime.strptime(value.strip(), fmt).date()
            except ValueError:
                continue
    return None


def weekday_cn(value: date) -> str:
    return ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][value.weekday()]


def is_indoor(item: dict[str, Any]) -> bool:
    if item.get("indoor") is True:
        return True
    if item.get("indoor") is False:
        return False
    name = f"{item.get('name', '')}{item.get('note', '')}"
    return any(word in name for word in INDOOR_KEYWORDS)


TIME_RANGE = re.compile(r"(\d{1,2})\s*[:：]\s*(\d{2})\s*[-~～至到]\s*(\d{1,2})\s*[:：]\s*(\d{2})")


def opening_windows(text: str) -> list[tuple[int, int]]:
    """解析营业时间，支持分时段（如「10:00-12:00 13:00-20:00」午休闭馆）。"""
    if not text:
        return []
    if any(word in text for word in ("全天", "24小时", "24 小时")):
        return [(0, 24 * 60)]
    windows: list[tuple[int, int]] = []
    for hour1, minute1, hour2, minute2 in TIME_RANGE.findall(text):
        start = int(hour1) * 60 + int(minute1)
        end = int(hour2) * 60 + int(minute2)
        if end <= start:  # 跨夜营业（如 20:00-02:00）按到次日处理
            end += 24 * 60
        windows.append((start, end))
    return windows


def opening_window(text: str) -> tuple[int, int] | None:
    """兼容旧接口：返回最早的一段营业窗口。"""
    windows = opening_windows(text)
    return windows[0] if windows else None


def closed_weekdays(text: str) -> list[int]:
    if not text or not any(word in text for word in CLOSED_WORDS):
        return []
    if re.search(r"周一\s*[至到\-~]\s*周日", text) and not any(
        word in text for word in CLOSED_WORDS[:3]
    ):
        return []
    days: list[int] = []
    for label, index in WEEKDAY_INDEX.items():
        if label in text and index not in days:
            days.append(index)
    return days


def day_date(day: dict[str, Any], constraints: dict[str, Any], index: int) -> date | None:
    parsed = to_date(day.get("date"))
    if parsed:
        return parsed
    start = to_date(constraints.get("start_date")) or date.today()
    return start + timedelta(days=index)


def weather_query_days(constraints: dict[str, Any], day_count: int | None = None) -> int:
    """计算覆盖整个行程跨度需要查询的天数（预取与校验必须用同一算法，才能命中同一份缓存）。"""
    start = to_date(constraints.get("start_date")) or date.today()
    span = (start - date.today()).days + max(1, day_count or int(constraints.get("days") or 1))
    return max(1, min(span + 1, 16))


def weather_map(
    itinerary: dict[str, Any], constraints: dict[str, Any], router: Router
) -> dict[str, dict[str, Any]]:
    """一次查询覆盖整个行程跨度，按日期索引；查询失败返回空字典（跳过天气校验）。"""
    lng, lat = constraints.get("lng"), constraints.get("lat")
    if lng is None or lat is None:
        return {}
    days = weather_query_days(constraints, len(itinerary.get("days") or []))
    result = router("get_weather", {"lng": lng, "lat": lat, "days": days})
    if not result.get("success"):
        return {}
    return {item["date"]: item for item in result.get("days") or [] if item.get("date")}


# --------------------------------------------------------------------------- #
# 主校验入口
# --------------------------------------------------------------------------- #
def _item_cost(item: dict[str, Any]) -> float:
    try:
        return float(item.get("cost") or 0)
    except (TypeError, ValueError):
        return 0.0


def validate(
    itinerary: dict[str, Any],
    constraints: dict[str, Any],
    router: Router | None = None,
    extra_transport: float = 0.0,
) -> list[str]:
    """返回自然语言问题列表；空列表表示行程通过全部校验。

    extra_transport：点间交通费（由 Agent 按 plan_route 结果累加后传入），
    模型通常只在景点的 transport 字段写方式、不单独生成交通条目，这里补上避免预算漏算。
    """
    router = router or default_router
    issues: list[str] = []
    days = itinerary.get("days") or []
    expect = int(constraints.get("days") or 0)
    if not days:
        return ["行程没有任何内容，请按天输出结构化行程"]
    if expect and len(days) != expect:
        issues.append(f"行程共 {len(days)} 天，与用户要求的 {expect} 天不一致，请补齐或裁剪")

    # 同城不该有「大交通」：模型经常把「去程：北京市→北京市（高铁）」写成一条 ¥830 的交通，
    # 距离 0 被当成 800+ 公里的票价，预算直接被拉高一半。
    issues.extend(_same_city_transport_issues(itinerary, constraints))
    issues.extend(_daily_closing_issues(itinerary))
    weather = weather_map(itinerary, constraints, router)
    companion_text = " ".join(constraints.get("companions") or [])
    elder = any(word in companion_text for word in ELDER_WORDS)
    child = any(word in companion_text for word in CHILD_WORDS)
    relaxed = bool(constraints.get("relaxed"))
    slow_pace = elder or child or relaxed
    max_attr = int(constraints.get("max_attractions") or config.MAX_ATTRACTIONS_PER_DAY)
    dwell_hours = float(constraints.get("dwell_hours") or (4 if slow_pace else 5))
    seen: dict[str, list[str]] = {}

    for index, day in enumerate(days):
        day_no = day.get("day") or index + 1
        label = f"第{day_no}天"
        current = day_date(day, constraints, index)
        day_weather = weather.get(current.isoformat()) if current else None
        items = day.get("items") or []
        attractions = [item for item in items if item.get("type") == "attraction"]
        if not attractions:
            issues.append(f"{label}没有任何景点安排，请补充")

        # 时间格式与先后顺序
        prev_end: int | None = None
        for item in items:
            name = item.get("name") or "未命名项"
            start, end = parse_hm(item.get("start")), parse_hm(item.get("end"))
            if start is None or end is None:
                issues.append(f"{label}「{name}」的时间不是「时:分」格式，请修正")
                continue
            if end <= start:
                issues.append(
                    f"{label}「{name}」结束时间 {item.get('end')} 不晚于开始时间 {item.get('start')}，请修正"
                )
            if prev_end is not None and start < prev_end:
                issues.append(
                    f"{label}「{name}」与上一项时间重叠（上一项 {fmt_hm(prev_end)} 才结束），请调整顺序"
                )
            prev_end = max(prev_end or 0, end)

        # 坐标完整性（禁止编造地点）
        for item in attractions:
            if item.get("lng") is None or item.get("lat") is None:
                issues.append(
                    f"{label}「{item.get('name')}」缺少经纬度，请用「地点检索」返回的真实坐标补全，禁止编造"
                )

        # 天气校验：只有明确「不适合户外」才拦；数据缺失（None）不拦，也不当作晴天。
        if day_weather and day_weather.get("is_outdoor_ok") is False:
            rain = day_weather.get("rain_prob")
            for item in [i for i in attractions if not is_indoor(i)]:
                prob = f"降水概率 {rain:.0f}%" if isinstance(rain, (int, float)) else "预报有雨"
                issues.append(
                    f"{label}（{current}）安排了户外景点「{item.get('name')}」，但当天 {prob}，"
                    f"户外景点不适宜，请换到晴天或改成室内景点"
                    f"（室内候选不够时，先用「地点检索」搜「博物馆」「美术馆」「展览馆」「科技馆」"
                    f"「商场」等关键词补充；不要靠重复同一两个室内景点凑数）"
                )

        # 路程耗时校验
        dwell = 0
        for item in attractions:
            start, end = parse_hm(item.get("start")), parse_hm(item.get("end"))
            if start is not None and end is not None and end > start:
                dwell += end - start
        transport_min = 0.0
        legs: list[tuple[str, str, int]] = []
        for prev_item, cur_item in zip(attractions, attractions[1:]):
            if any(cur_item.get(k) is None for k in ("lng", "lat")) or any(
                prev_item.get(k) is None for k in ("lng", "lat")
            ):
                continue
            mode = cur_item.get("transport")
            mode = mode if mode in ("driving", "walking", "transit") else "driving"
            route = router(
                "plan_route",
                {
                    "origin_lng": prev_item["lng"],
                    "origin_lat": prev_item["lat"],
                    "dest_lng": cur_item["lng"],
                    "dest_lat": cur_item["lat"],
                    "mode": mode,
                },
            )
            seconds = route.get("duration_sec")
            if seconds is None:
                continue
            minutes = float(seconds) / 60
            transport_min += minutes
            legs.append((prev_item.get("name") or "?", cur_item.get("name") or "?", round(minutes)))
        total_min = dwell + transport_min + config.LUNCH_MINUTES
        dwell_cap = dwell_hours * 60  # 提示词里的软上限，只用于给配额建议，不作硬约束
        if attractions and total_min > config.DAILY_HOURS * 60:
            worst = max(legs, key=lambda leg: leg[2]) if legs else None
            detail = ""
            if worst:
                detail = f"其中最远一段「{worst[0]}→{worst[1]}」车程约 {worst[2]} 分钟；"
            gap = total_min - config.DAILY_HOURS * 60
            allowed_dwell = config.DAILY_HOURS * 60 - transport_min - config.LUNCH_MINUTES
            # 与提示词的「游览 ≤5h（慢节奏 ≤4h）」取更严者，并留 10 分钟缓冲，
            # 否则模型会贴着 8 小时上限反复微调（6.50h→6.17h 仍差 4 分钟）。
            dwell_cap = dwell_hours * 60
            target_dwell = max(0.0, min(allowed_dwell, dwell_cap) - 10)
            if worst:
                per_item = target_dwell / max(1, len(attractions))
                advice = (
                    f"请把游览总时长从当前 {dwell / 60:.2f} 小时（{dwell:.0f} 分钟）压到 "
                    f"≤ {target_dwell / 60:.2f} 小时（{target_dwell:.0f} 分钟）以内"
                    f"（交通 + 午休已占 {transport_min / 60 + config.LUNCH_MINUTES / 60:.2f} 小时，"
                    f"游览上限 {dwell_cap / 60:.0f} 小时）；"
                    f"即 {len(attractions)} 个景点平均每个不超过 {per_item:.0f} 分钟——"
                    f"只调顺序或换交通方式无效，必须真的改小每个景点的起止时间跨度"
                )
                if gap >= 30:
                    advice += f"；若压缩后仍排不下，就删掉最远的「{worst[1]}」，当天只保留 2 个景点"
            else:
                advice = "请减少景点"
            issues.append(
                f"{label}总耗时约 {total_min / 60:.2f} 小时（游览 {dwell / 60:.2f} 小时 + 交通 "
                f"{transport_min / 60:.2f} 小时 + 午休 1 小时），超过当日可用 {config.DAILY_HOURS:.0f} 小时；"
                f"{detail}超出 {gap:.0f} 分钟，{advice}"
            )

        # 营业时间校验
        for item in attractions:
            name = item.get("name") or ""
            text = f"{name} {item.get('open_time') or ''} {item.get('note') or ''}"
            closed = closed_weekdays(text)
            if closed and current and current.weekday() in closed:
                issues.append(
                    f"{label}（{current} {weekday_cn(current)}）安排了「{name}」，但该景点 "
                    f"{weekday_cn(current)} 闭馆/休息，请调整时间"
                )
                continue
            windows = opening_windows(item.get("open_time") or "")
            start = parse_hm(item.get("start"))
            if windows and start is not None:
                # 入场和离场都必须在同一开放区间内。
                finish = parse_hm(item.get("end"))
                ok = any(open_at <= start <= close_at - 30 and finish is not None and finish <= close_at
                         for open_at, close_at in windows)
                if not ok:
                    issues.append(
                        f"{label}「{name}」计划 {item.get('start')} 游览，但营业时间为 "
                        f"{item.get('open_time')}，不在开放时段内，请调整"
                    )

        # 同行人 / 慢节奏约束校验
        if slow_pace:
            who = "老人" if elder else ("小孩" if child else "慢节奏")
            if len(attractions) > max_attr:
                issues.append(
                    f"{label}安排了 {len(attractions)} 个景点，同行有{who}，单日不要超过 "
                    f"{max_attr} 个，请减少景点"
                )
            walk = sum(
                item.get("walk_km")
                if item.get("walk_km") is not None
                else config.WALK_KM_PER_ATTRACTION
                for item in attractions
            )
            if walk > config.ELDER_WALK_KM_LIMIT:
                issues.append(
                    f"{label}步行距离约 {walk:.1f} 公里，同行有{who}，单日步行不要超过 "
                    f"{config.ELDER_WALK_KM_LIMIT:.0f} 公里。注意「园内步行距离」指景区内部的步行距离"
                    f"（单个景点通常 0.5-2 公里），不是景点之间的路程（景点间路程属于「交通方式」）；"
                    f"请把各景点的园内步行距离改成实际值，并去掉步行量大的景点"
                )
            # 休息不是口头承诺：必须有落在 11:30-14:30 内、不少于 45 分钟的条目。
            rest_ok = False
            for item in items:
                kind = str(item.get("type") or "")
                if kind not in ("rest", "food", "meal"):
                    continue
                start_min, end_min = parse_hm(item.get("start")), parse_hm(item.get("end"))
                if start_min is None or end_min is None:
                    continue
                if end_min - start_min >= 45 and start_min <= 14 * 60 + 30 and end_min >= 11 * 60 + 30:
                    rest_ok = True
                    break
            if not rest_ok:
                issues.append(
                    f"{label}是带老人 / 慢节奏行程，但没有 12:00-14:00 的休息安排；"
                    "请加一条 type=rest 的条目（不少于 45 分钟），并相应减少景点或缩短停留"
                )

        for item in attractions:
            seen.setdefault(item.get("name") or "", []).append(label)

    # 花费明细必须完整：每天要有正餐花费，过夜要有住宿花费；
    # 否则逐项累加出来的总价会被人为压低，预算判断就失真了。
    if days:
        total_days = len(days)
        for idx, day in enumerate(days):
            label = f"第 {idx + 1} 天"
            items = day.get("items") or []
            if not any(
                str(item.get("type") or "") in ("food", "meal") and _item_cost(item) > 0
                for item in items
            ):
                issues.append(f"{label}没有任何餐饮花费，请补一条带 cost 的正餐（再便宜也要写实际金额）")
            elif constraints.get("complete_meals"):
                meals = [item for item in items
                         if str(item.get("type") or "") in ("food", "meal") and _item_cost(item) > 0]
                lunch = any((start := parse_hm(item.get("start"))) is not None
                            and 11 * 60 <= start <= 14 * 60 + 30 for item in meals)
                dinner = any((start := parse_hm(item.get("start"))) is not None
                             and start >= 16 * 60 for item in meals)
                if not lunch or not dinner:
                    issues.append(f"{label}缺少午餐或晚餐；请分别安排 11:00-14:30 的午餐与 16:00 后的晚餐，写明真实餐厅和花费")
            if idx < total_days - 1 and not any(
                str(item.get("type") or "") == "hotel" and _item_cost(item) > 0 for item in items
            ):
                issues.append(f"{label}需要过夜却没有住宿花费，请补一条带 cost 的住宿")
            paid_entry = False
            paid_mode = False
            zero_cost_paid = False
            stop_seen = 0
            for item in items:
                kind = str(item.get("type") or "")
                text = f"{item.get('name') or ''} {item.get('note') or ''}"
                if kind in ("food", "meal") and any(
                    word in text for word in PLACEHOLDER_MEAL_WORDS
                ):
                    issues.append(
                        f"{label}的「{item.get('name') or '用餐'}」是没有真实餐厅的占位安排，"
                        "拿着行程无法实际就餐；请用地点检索搜该城市真实餐厅（如关键词"
                        "「特色菜 餐厅」「美食」），换成带具体店名、地址、坐标和人均花费的条目，"
                        "不要写待定 / 自理 / 特色餐厅这类空泛名称"
                    )
                if kind == "transport":
                    if _item_cost(item) > 0:
                        paid_entry = True
                    elif any(word in text for word in PAID_TRANSPORT_WORDS):
                        zero_cost_paid = True
                    continue
                if (
                    kind in ("food", "meal")
                    and _item_cost(item) <= 0
                    and not any(word in text for word in FREE_MEAL_WORDS)
                ):
                    issues.append(
                        f"{label}的「{item.get('name') or '用餐'}」是正餐却标了免费；"
                        "请按人均 20-80 元补一个合理金额，只有确实免费/自带的餐食才写 0"
                    )
                # 第一个停靠点是当天起点，不产生市内车费；从第二个起才看「怎么到达」。
                if (
                    kind in ("attraction", "food", "hotel")
                    and item.get("lng") is not None
                    and item.get("lat") is not None
                ):
                    stop_seen += 1
                    if stop_seen > 1 and str(item.get("transport") or "") in ("driving", "transit"):
                        paid_mode = True
            if not paid_entry and (paid_mode or zero_cost_paid):
                issues.append(
                    f"{label}的交通方式包含付费出行（打车 / 公交 / 自驾等），但没有单独的交通花费条目；"
                    "请补一条 type=transport 且 cost 为正数的车费条目（金额取 plan_route 返回的车费）"
                )

    # 全维度约束校验：避雷 / 硬需求 / 美食，都是「说了就必须在点位上看得到」
    all_attrs = [
        item for day in days for item in (day.get("items") or []) if item.get("type") == "attraction"
    ]
    if constraints.get("no_mountain"):
        for item in all_attrs:
            text = f"{item.get('name') or ''} {item.get('note') or ''}"
            if any(word in text for word in MOUNTAIN_WORDS):
                issues.append(
                    f"用户明确「不想爬山」，但安排了「{item.get('name')}」（山 / 岭 / 峰 / 长城 / 索道类），"
                    "请换成平地、街区或室内景点"
                )
    if constraints.get("pet"):
        for item in all_attrs:
            if is_indoor(item):
                issues.append(
                    f"用户要带宠物，「{item.get('name')}」属于室内场馆，通常不允许宠物入内；"
                    "请全部换成公园、广场、街区等户外点位（室内馆不能靠备注绕过）"
                )
    if constraints.get("accessibility"):
        for item in all_attrs:
            text = f"{item.get('name') or ''} {item.get('note') or ''}"
            if any(word in text for word in ACCESS_BLOCK_WORDS):
                issues.append(
                    f"同行有孕妇 / 需要无障碍，「{item.get('name')}」涉及登山、长城、陡坡或长台阶，"
                    "请换成平缓、有无障碍通道的点位"
                )
    if constraints.get("foods"):
        meals = [
            item
            for day in days
            for item in (day.get("items") or [])
            if item.get("type") in ("food", "meal")
        ]
        meal_text = " ".join(f"{item.get('name') or ''} {item.get('note') or ''}" for item in meals)
        missing = [word for word in constraints["foods"] if word not in meal_text]
        if missing:
            issues.append(
                f"用户写了想吃「{'、'.join(missing)}」，但行程的餐饮安排里没有出现；"
                "请安排至少一顿相关餐厅（type 填 food 或 meal，name 或 note 写明菜名）"
            )

    # 室内偏好校验：偏好「室内为主」时，室内景点至少占一半
    if constraints.get("indoor"):
        indoor_count = sum(1 for item in all_attrs if is_indoor(item))
        if len(all_attrs) >= 2 and indoor_count * 2 < len(all_attrs):
            issues.append(
                f"用户偏好室内为主，但 {len(all_attrs)} 个景点里只有 {indoor_count} 个室内；"
                "请优先安排博物馆 / 美术馆 / 展馆（indoor 填 true），户外点位少排"
            )

    # 重复景点校验
    for name, labels in seen.items():
        if name and len(labels) > 1:
            issues.append(f"「{name}」在行程中出现 {len(labels)} 次（{'、'.join(labels)}），请删除重复项")

    # 预算校验（纯代码计算）
    budget_result = tools.estimate_budget(
        itinerary,
        days=int(constraints.get("days") or len(days)),
        people=int(constraints.get("people") or 1),
        rooms=constraints.get("rooms"),
        food_per_person_per_day=constraints.get("food_per_person_per_day"),
        hotel_per_night=constraints.get("hotel_per_night"),
    )
    budget = constraints.get("budget")
    if budget and budget_result.get("success"):
        total = budget_result["total"] + max(0.0, extra_transport)
        if total > float(budget):
            parts = budget_result["breakdown"]
            transport = float(parts.get("transport") or 0) + max(0.0, extra_transport)
            issues.append(
                f"当前行程总预算 {total:.0f} 元（门票 {float(parts.get('ticket') or 0):.0f} + 交通 "
                f"{transport:.0f} + 餐饮 {float(parts.get('food') or 0):.0f} + 住宿 {float(parts.get('hotel') or 0):.0f}），"
                f"超过用户设定的 {float(budget):.0f} 元预算，请减少收费景点或调整交通/住宿标准"
            )

    # 预约时段与到离时间：已确认的入场时段不许被排程挪开；末日不许赶不上返程。
    if constraints:
        from . import timeline  # 局部导入：timeline 复用本模块的 parse_hm / opening_windows

        issues.extend(timeline.reservation_issues(itinerary))
        if timeline.deadline(constraints).get("known") and days:
            check = timeline.check_day(days[-1], constraints)
            if check.get("status") == "late":
                issues.append(check["note"])
    return issues


def _daily_closing_issues(itinerary: dict[str, Any]) -> list[str]:
    """闭得住：当天最后一个景点到当晚住宿直线过远时提示就近收尾。

    只使用景点 / 住宿条目里已有的坐标，本地按直线距离估算（haversine），
    不调用路线接口、不增加网络请求。最后一天以返程为主，不做此校验。
    """
    issues: list[str] = []
    days = itinerary.get("days") or []
    total_days = len(days)
    for idx, day in enumerate(days):
        if idx >= total_days - 1:
            break
        label = f"第 {idx + 1} 天"
        day_items = day.get("items") or []
        hotel = next(
            (
                item for item in reversed(day_items)
                if str(item.get("type") or "") == "hotel"
                and item.get("lng") is not None and item.get("lat") is not None
            ),
            None,
        )
        if hotel is None:
            continue
        last_attr = next(
            (
                item for item in reversed(day_items)
                if str(item.get("type") or "") == "attraction"
                and item.get("lng") is not None and item.get("lat") is not None
            ),
            None,
        )
        if last_attr is None:
            continue
        distance_km = tools.haversine_m(
            float(last_attr["lng"]), float(last_attr["lat"]),
            float(hotel["lng"]), float(hotel["lat"]),
        ) / 1000.0
        if distance_km > DAILY_CLOSING_MAX_KM:
            issues.append(
                f"{label}最后一个景点「{last_attr.get('name') or '末个景点'}」到当晚住宿"
                f"「{hotel.get('name') or '住宿'}」直线约 {distance_km:.0f} 公里，夜里折返过远、"
                "当天动线闭不住；请把最后一个景点换成住宿附近的点位，或改订离该景点更近的住宿"
            )
    return issues


def _same_city_transport_issues(itinerary: dict[str, Any], constraints: dict[str, Any]) -> list[str]:
    """返回「同城大交通」相关问题；没有就返回空列表。

    判定两条：
    1. 交通条目名字里出现「A→B」且 A、B 是同一座城（去掉「市」再比），说明模型把市内交通
       当成了跨城高铁，票价与时长都会离谱；
    2. 名字里直接写「大交通」这类汇总条目，属于把多段并成一条，无法核对金额。
    """
    origin = str(constraints.get("origin") or "").strip()
    city = str(constraints.get("city") or "").strip()
    same_city = bool(origin) and bool(city) and origin == city
    issues: list[str] = []
    seen: set[str] = set()

    def norm(name: str) -> str:
        return str(name or "").replace("市", "").strip()

    for day in itinerary.get("days") or []:
        for item in day.get("items") or []:
            if item.get("type") != "transport":
                continue
            name = str(item.get("name") or "")
            if not name or name in seen:
                continue
            m = re.search(r"([\u4e00-\u9fa5]{2,10})\s*→\s*([\u4e00-\u9fa5]{2,10})", name)
            if m and norm(m.group(1)) == norm(m.group(2)):
                seen.add(name)
                issues.append(
                    f"交通条目「{name}」写的是同城（{m.group(1)}→{m.group(2)}），不是跨城大交通；"
                    "同城请删掉这条，只保留市内地铁/公交/打车，金额取 plan_route 结果。"
                )
            elif "大交通" in name:
                seen.add(name)
                issues.append(
                    f"交通条目「{name}」把多段并成了一条，无法核对金额；请拆成具体的去程/返程或市内交通条目。"
                )
    if same_city and not issues:
        for day in itinerary.get("days") or []:
            for item in day.get("items") or []:
                if item.get("type") == "transport" and float(item.get("cost") or 0) >= 300:
                    issues.append(
                        f"出发地与目的地都是 {city}，但交通条目「{item.get('name') or '未命名'}」"
                        f"花了 {float(item.get('cost') or 0):.0f} 元；同城不该有跨城票价，请改成市内交通。"
                    )
                    break
    return issues
