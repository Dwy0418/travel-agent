"""极限压缩花费：只按经济标准重算金额，不假装换店、不编造新地点。"""

from __future__ import annotations

from typing import Any

from . import tools

#: 经济标准单价（估算口径，不是实时查到的价格）
ECON_HOTEL_PER_PERSON_NIGHT = 60.0  # 青年旅舍 / 床位，每人每晚
ECON_FOOD_PER_PERSON_MEAL = 25.0    # 简餐 / 快餐，每人每餐

ECON_TAG = "（按经济标准估算，未替换商家）"


def mark(item: dict[str, Any]) -> None:
    """标注这条是经济标准估算价：金额是估算，商家和坐标都没换过。"""
    note = str(item.get("note") or "").strip()
    item["cost_basis"] = "estimated"
    if "经济标准" not in note:
        item["note"] = (note + " " if note else "") + ECON_TAG


def squeeze(result: dict[str, Any]) -> int:
    """就地压缩住宿与餐饮花费，返回被调整的条目数。

    商家名称与坐标保持原样 —— 没查过新店就改名，等于凭空造一个不存在的地点；
    只把金额标成估算并在备注写清「未替换商家」，总额交给 summarize_cost 重算。
    """
    constraints = result.get("constraints") or {}
    itinerary = result.get("itinerary") or {}
    people = max(1, int(constraints.get("people") or 1))
    changed = 0
    for _day_index, _day, item in tools.iter_cost_items(itinerary):
        kind = str(item.get("budget_item") or item.get("type") or "").strip().lower()
        if item.get("priced_by_agent"):
            continue
        if kind == "hotel":
            item["cost"] = round(ECON_HOTEL_PER_PERSON_NIGHT * people, 1)
        elif kind in ("food", "meal"):
            item["cost"] = round(ECON_FOOD_PER_PERSON_MEAL * people, 1)
        else:
            continue
        mark(item)
        changed += 1
    return changed
