"""Simple, optional choices that turn a vague travel idea into usable constraints."""
from __future__ import annotations

import re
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


# 预设是用户自己选择的旅行需求，不是年龄、职业、收入或身体能力推断。
SCENARIOS = {
    "陪伴长辈 / 轻松出游": {"pace": "轻松慢游", "transport_priority": "少折腾", "hotel_style": "安静休息", "min_rest_minutes": 60},
    "学生 / 省钱旅行": {"budget_style": "省钱优先", "hotel_style": "省钱实用", "food_style": "省钱简餐"},
    "上班族 / 短假高效": {"transport_priority": "时间优先", "hotel_style": "交通方便"},
    "少走路 / 无障碍关注": {"pace": "轻松慢游", "max_walk_km": 3.0, "min_rest_minutes": 60, "transport_priority": "舒适优先"},
    "品质度假 / 私享体验": {"budget_style": "品质奢华", "hotel_style": "品质酒店", "food_style": "精致餐饮", "transport_priority": "舒适优先"},
    "亲子 / 全家出游": {"pace": "轻松慢游", "hotel_style": "安静休息", "min_rest_minutes": 60},
}
NEED_DEFAULTS = {"max_walk_km": 0.0, "min_rest_minutes": 0, "max_daily_hours": 0.0,
                 "strict_accessibility": False}


def scenarios_suggestions(scenarios: list[str]) -> dict[str, Any]:
    """各场景可组合；冲突维度不擅自决定，需用户自己选择。"""
    choices: dict[str, set] = {}
    for scenario in scenarios:
        for key, value in SCENARIOS.get(scenario, {}).items():
            choices.setdefault(key, set()).add(value)
    return {k: next(iter(v)) for k, v in choices.items() if len(v) == 1}


def infer_needs(text: str) -> dict[str, Any]:
    """只抽取明确的数字需求，供控件预填；不从身份猜测体力。"""
    patterns = {
        "max_walk_km": r"(?:每天|每日|单日)\s*(?:最多|不超过|控制在|步行不超过|步行最多|步行控制在|走路不超过|走路最多)\s*(?:走路?|步行)?\s*(\d+(?:\.\d+)?)\s*(?:公里|千米|km)",
        "min_rest_minutes": r"(?:中午|午间|午休)\s*(?:至少|最少)?\s*(?:休息|午休)?\s*(\d+(?:\.\d+)?)\s*(分钟|小时)",
        "max_daily_hours": r"(?:每天|每日|单日)\s*(?:活动|出游|游玩)\s*(?:最多|不超过|控制在)\s*(\d+(?:\.\d+)?)\s*小时",
    }
    found = {}
    for key, pattern in patterns.items():
        match = re.search(pattern, str(text or ""), re.I)
        if match:
            number = float(match.group(1))
            if key == "min_rest_minutes" and match.group(2) == "小时":
                number *= 60
            found[key] = number
    # Explicitly clearing a usual requirement is different from being silent.
    clear_patterns={
        "max_walk_km":r"(?:不限制|不限|不设上限)[的 ]*(?:每日|每天|单日)?(?:步行|走路)|(?:步行|走路)(?:不限|不设上限)",
        "min_rest_minutes":r"(?:不需要|不用|无需|不必)(?:午休|中午休息)|午休(?:不限|不作要求)",
        "max_daily_hours":r"(?:不限制|不限)(?:每日|每天|单日)?(?:活动|游玩)(?:时长|时间)|(?:活动|游玩)(?:时长|时间)(?:不限|不设上限)",
    }
    for key,pattern in clear_patterns.items():
        if key not in found and re.search(pattern,str(text or "")):found[key]=0
    from . import natural
    declared=natural.accessibility_intent(text)
    if declared is not None:found["strict_accessibility"]=declared
    valid = normalize_needs(found)
    return {key: value for key, value in valid.items() if key in found}


def normalize_needs(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = raw or {}
    result = dict(NEED_DEFAULTS)
    for key, cap in (("max_walk_km", 30), ("min_rest_minutes", 180), ("max_daily_hours", 12)):
        value = raw.get(key)
        try:
            value = float(value or 0)
            if 0 <= value <= cap:
                result[key] = int(value) if key == "min_rest_minutes" else value
        except (ValueError, TypeError):
            pass
    result["strict_accessibility"] = raw.get("strict_accessibility") is True
    return result


def resolve_needs(raw=None, text="", saved=None):
    """Explicit per-trip fields (including zero/False), then current text, then
    opt-in habitual requirements. Older preferences are never a hidden fallback
    when the traveler directly sets this trip's value.
    """
    raw=raw or {};saved=saved or {}
    defaults=normalize_needs(saved) if saved.get("needs_enabled") else dict(NEED_DEFAULTS)
    explicit=infer_needs(text)
    return normalize_needs({**defaults,**explicit,**{k:raw[k] for k in NEED_DEFAULTS if k in raw}})


def needs_summary(raw):
    v=normalize_needs(raw)
    parts=[]
    if v["max_walk_km"]:parts.append(f"每日步行参考上限 {v['max_walk_km']:g} 公里")
    if v["min_rest_minutes"]:parts.append(f"午休至少 {v['min_rest_minutes']} 分钟")
    if v["max_daily_hours"]:parts.append(f"每日活动不超过 {v['max_daily_hours']:g} 小时")
    if v["strict_accessibility"]:parts.append("全程无台阶 / 无障碍（硬需求）")
    return " · ".join(parts) if parts else "未设置常用限制"


def accessibility_blocker() -> str:
    return ("本次需要全程无台阶 / 无障碍通行。当前地图与酒店数据不能可靠证明入口、内部路线、"
            "无障碍卫生间、客房及接驳交通全部满足要求。为避免交付无法执行的路线，已停止正式规划；"
            "后续需逐项取得场馆、酒店与交通运营方的官方可达性资料。")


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

    from . import natural
    def positive(words):
        for word in words:
            for match in re.finditer(re.escape(word),t):
                # A negation in a finished previous clause (e.g. 不差钱，住最好的)
                # is not a negation of the newly stated hotel requirement.
                head=re.split(r"[，,。；;！!？?]",t[:match.start()])[-1][-4:]
                if not natural._negated(head+word,len(head)):return True
        return False
    if positive(("民宿", "客栈")):
        got["hotel_style"] = "特色民宿"
    elif positive(("酒店安静", "安静的酒店", "睡眠", "不吵", "安静休息")):
        got["hotel_style"] = "安静休息"
    elif positive(("品质酒店", "好酒店", "五星酒店", "豪华酒店", "住最好的")):
        got["hotel_style"] = "品质酒店"
    elif positive(("便宜酒店", "青旅", "住宿省钱", "省钱实用")):
        got["hotel_style"] = "省钱实用"

    if any(w in t for w in ("酒店","住宿","民宿","住处","客房")):
        details=[label for words,label in (
            (("新一点","新开业","新装修","近期翻新"),"较新或近期翻新"),
            (("干净","卫生好","卫生口碑"),"卫生干净"),
            (("环境好","环境舒适"),"环境舒适"),
            (("禁烟","无烟房","不吸烟房"),"禁烟房"),
            (("双床房","双床"),"双床房"),
            (("安静","不吵"),"安静"),
            (("停车方便","停车场"),"停车方便"),
            (("带电梯","有电梯"),"有电梯"),
        ) if positive(words)]
        if details:got["hotel_requirements"]="、".join(details)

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

    from . import food_safety
    diet = [word for word in ("素食", "清真", "不吃辣", "无麸质") if word in t]
    diet.extend(food_safety.identify(t))
    if diet:
        got["dietary"] = "、".join(diet)
    return got
