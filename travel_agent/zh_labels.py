"""中文标签与文案映射：工具名、结果描述、校验问题、状态文案全中文。

所有用户可见的中文文案统一在这里维护，避免日志/界面出现英文术语。
"""
from __future__ import annotations

from typing import Any

# ---- 工具中文名 ----
TOOL_NAMES: dict[str, str] = {
    "geocode": "地名解析",
    "search_poi": "POI 搜索",
    "get_weather": "天气查询",
    "plan_route": "路线规划",
    "estimate_budget": "预算估算",
}


def tool_name(name: str | None) -> str:
    """工具英文名 -> 中文名。"""
    if not name:
        return "未知工具"
    return TOOL_NAMES.get(str(name), str(name))


# ---- 轮次标签 ----
def round_label(round_no: int) -> str:
    if round_no == 0:
        return "准备阶段｜"
    return f"第 {round_no} 轮｜"


# ---- 工具调用描述 ----
def describe_tool_call(
    name: str,
    args: dict[str, Any],
    city: str = "",
    origin: str = "",
    dest: str = "",
) -> str:
    """一句话描述「正在调用什么工具、参数是什么」（人话版，不含坐标）。"""
    tn = tool_name(name)
    if name == "geocode":
        place = str(args.get("place_name") or "")
        return f"正在解析地名「{place}」"
    if name == "search_poi":
        c = str(args.get("city") or city or "")
        kw = str(args.get("keyword") or "")
        cnt = int(args.get("count") or 5)
        return f"正在搜索{c}「{kw}」相关地点（Top {cnt}）"
    if name == "get_weather":
        days = int(args.get("days") or 3)
        return f"正在查询未来 {days} 天天气"
    if name == "plan_route":
        mode_map = {"driving": "驾车", "walking": "步行", "transit": "公交"}
        mode = mode_map.get(str(args.get("mode")), "交通")
        o = origin or "起点"
        d = dest or "终点"
        return f"正在查询{o}→{d}的{mode}路线与耗时"
    if name == "estimate_budget":
        d = int(args.get("days") or 1)
        p = int(args.get("people") or 1)
        return f"正在估算 {d} 天 {p} 人行程预算"
    return f"正在调用{tn}"


# ---- 工具结果描述 ----
def describe_tool_result(name: str, result: dict[str, Any]) -> str:
    """一句话描述工具返回结果（人话版，简洁）。"""
    if not result.get("success"):
        err = str(result.get("error") or "未知错误")
        # 错误太长截断
        if len(err) > 60:
            err = err[:57] + "..."
        return f"{tool_name(name)}失败：{err}"

    if name == "geocode":
        c = str(result.get("city") or result.get("name") or "")
        return f"定位成功：{c}"
    if name == "search_poi":
        pois = result.get("pois") or []
        kw = str(result.get("keyword") or "")
        return f"找到 {len(pois)} 个「{kw}」候选"
    if name == "get_weather":
        days = result.get("days") or []
        return f"查询到 {len(days)} 天天气数据"
    if name == "plan_route":
        dist_m = result.get("distance_m") or 0
        dur_s = result.get("duration_s") or 0
        cost = result.get("cost_yuan") or 0
        km = dist_m / 1000 if dist_m else 0
        minutes = dur_s / 60 if dur_s else 0
        parts = [f"{km:.1f}公里"]
        if minutes:
            parts.append(f"约{minutes:.0f}分钟")
        if cost:
            parts.append(f"约{cost:.0f}元")
        return "路线规划完成：" + "、".join(parts)
    if name == "estimate_budget":
        total = result.get("total") or 0
        return f"预算估算完成：总计约 {total:.0f} 元"
    return f"{tool_name(name)}调用成功"


# ---- 校验问题精简 ----
def short_issue(issue: str) -> str:
    """把长问题截成一句话，避免刷屏。"""
    text = str(issue or "").strip()
    if len(text) > 80:
        return text[:77] + "..."
    return text


# ---- 状态文案 ----
STATUS_LABELS: dict[str, str] = {
    "ok": "全部校验通过 ✅",
    "max_iterations": "达到迭代上限，输出最后可用版本 ⚠️",
    "failed": "规划失败 ❌",
}


def status(key: str) -> str:
    return STATUS_LABELS.get(str(key), str(key))


# ---- 交通方式中文名 ----
TRANSPORT_LABELS: dict[str, str] = {
    "driving": "打车/自驾",
    "walking": "步行",
    "transit": "公交/地铁",
    "plane": "飞机",
    "train": "高铁/动车",
    "bus": "长途大巴",
}


def transport_label(mode: str) -> str:
    return TRANSPORT_LABELS.get(str(mode), str(mode))
