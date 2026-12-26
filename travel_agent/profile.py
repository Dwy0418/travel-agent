"""Simple, optional choices that turn a vague travel idea into usable constraints."""
from __future__ import annotations

from typing import Any

BUDGET_STYLES = ("省钱优先", "均衡性价比", "舒适优先", "品质奢华")
HOTEL_STYLES = ("交通方便", "省钱实用", "安静休息", "品质酒店", "特色民宿")
FOOD_STYLES = ("本地特色", "省钱简餐", "清淡健康", "精致餐饮")
TRANSPORT_PRIORITIES = ("少折腾", "省钱优先", "时间优先", "舒适优先")
PACES = ("适中", "轻松慢游", "多玩几处")

DEFAULTS = {
    "budget_style": "均衡性价比",
    "hotel_style": "交通方便",
    "food_style": "本地特色",
    "transport_priority": "少折腾",
    "pace": "适中",
}

# These are planning caps, not verified prices. 2 people × 2 days at the default
# balanced tier remains the existing ¥3,000 starting budget.
SUGGESTED_PER_PERSON_DAY = {
    "省钱优先": 350,
    "均衡性价比": 750,
    "舒适优先": 1500,
    "品质奢华": 3500,
}
FOOD_PER_PERSON_DAY = {
    "省钱优先": 70,
    "均衡性价比": 150,
    "舒适优先": 300,
    "品质奢华": 600,
}
HOTEL_PER_ROOM_NIGHT = {
    "省钱优先": 150,
    "均衡性价比": 300,
    "舒适优先": 650,
    "品质奢华": 1600,
}


def suggested_budget(style: str, people: int, days: int) -> int:
    rate = SUGGESTED_PER_PERSON_DAY.get(style, SUGGESTED_PER_PERSON_DAY[DEFAULTS["budget_style"]])
    return max(200, rate * max(1, int(people)) * max(1, int(days)))


def normalize(raw: dict[str, Any] | None = None, *, text: str = "") -> dict[str, str]:
    """Structured choices win; only infer dimensions that were not selected."""
    raw = raw or {}
    inferred = infer(text)
    choices = {
        "budget_style": BUDGET_STYLES,
        "hotel_style": HOTEL_STYLES,
        "food_style": FOOD_STYLES,
        "transport_priority": TRANSPORT_PRIORITIES,
        "pace": PACES,
    }
    result: dict[str, str] = {}
    for key, options in choices.items():
        value = raw.get(key) or inferred.get(key) or DEFAULTS[key]
        result[key] = str(value) if value in options else DEFAULTS[key]
    result["dietary"] = str(raw.get("dietary") or inferred.get("dietary") or "").strip()[:80]
    result["must_do"] = str(raw.get("must_do") or "").strip()[:120]
    return result


def infer(text: str) -> dict[str, str]:
    """Recognize strong intent only; an unmentioned choice keeps its default."""
    t = str(text or "").strip()
    got: dict[str, str] = {}
    if any(w in t for w in ("不差钱", "奢华", "豪华", "五星", "高端", "住最好的", "想住好点")):
        got["budget_style"] = "品质奢华"
    elif any(w in t for w in ("经济拮据", "预算紧", "穷游", "省钱", "手头紧", "低预算", "最便宜")):
        got["budget_style"] = "省钱优先"
    elif any(w in t for w in ("舒适", "品质游", "住舒服")):
        got["budget_style"] = "舒适优先"

    if any(w in t for w in ("民宿", "客栈")):
        got["hotel_style"] = "特色民宿"
    elif any(w in t for w in ("酒店安静", "安静的酒店", "睡眠", "不吵")):
        got["hotel_style"] = "安静休息"
    elif any(w in t for w in ("好酒店", "五星酒店", "豪华酒店", "住最好的")):
        got["hotel_style"] = "品质酒店"
    elif any(w in t for w in ("便宜酒店", "青旅", "住宿省钱")):
        got["hotel_style"] = "省钱实用"

    if any(w in t for w in ("精致餐", "米其林", "高级餐厅", "私房菜")):
        got["food_style"] = "精致餐饮"
    elif any(w in t for w in ("清淡", "健康餐")):
        got["food_style"] = "清淡健康"
    elif any(w in t for w in ("吃饭省钱", "吃得简单", "简单吃")):
        got["food_style"] = "省钱简餐"

    if any(w in t for w in ("少换乘", "不折腾", "少折腾")):
        got["transport_priority"] = "少折腾"
    elif any(w in t for w in ("交通省钱", "公交优先", "地铁优先")):
        got["transport_priority"] = "省钱优先"
    elif any(w in t for w in ("赶时间", "节省时间", "时间优先")):
        got["transport_priority"] = "时间优先"
    elif any(w in t for w in ("打车优先", "舒适出行", "不坐公交")):
        got["transport_priority"] = "舒适优先"

    if any(w in t for w in ("少走路", "不想太累", "慢游", "轻松", "带老人", "带小孩")):
        got["pace"] = "轻松慢游"
    elif any(w in t for w in ("特种兵", "多玩几个", "多逛几处")):
        got["pace"] = "多玩几处"

    diet = [word for word in ("素食", "清真", "不吃辣", "无麸质", "海鲜过敏", "花生过敏") if word in t]
    if diet:
        got["dietary"] = "、".join(diet)
    return got
