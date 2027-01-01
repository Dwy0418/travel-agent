"""Shared main-meal qualification for mapped restaurants and final guide checks.

A price or a restaurant search keyword alone does not establish a main meal.
This is a conservative negative filter, not proof of opening, menu or price.
"""
from __future__ import annotations
import re
import unicodedata

# These names describe counters, streets or snack-only outlets, not a specific
# meal provider. Don't reject "小吃", "快餐" or "汉堡": they can be proper meals.
_ZH_NONMEAL = ("美食广场", "美食街", "小吃街", "茶百道", "蜜雪", "沪上阿姨",
               "茶饮", "奶茶", "冰淇淋", "甜品", "蛋糕", "面包店", "面包房",
               "烘焙", "茶姬", "茗茶", "茶馆", "饮品", "奶品", "果茶", "酸奶", "鲜奶酪", "油糕店", "奶酪店",
               "咖啡", "茶芭蕾", "旅拍", "服务中心", "冷饮店", "糕饼店",
               "瑞幸", "星巴克", "奈雪", "喜茶", "古茗", "书亦烧仙草")
_EN_TYPES = re.compile(r"\b(?:cafe|coffee shop|bakery|dessert shop|ice cream|bubble tea|tea shop|bar|pub|food court|pastry shop|beverage shop)\b", re.I)
_EN_NAMES = re.compile(r"\b(?:starbucks|luckin coffee|chagee|mixue|bubble tea|ice cream|dessert shop|bakery|pastry shop|tea shop|coffee shop)\b", re.I)
_FULL_SERVICE = re.compile(r"\b(?:restaurant|bistro|brasserie|diner|gastropub|full service restaurant)\b", re.I)


def _normalized(value):
    return unicodedata.normalize("NFKC", str(value or "")).casefold().replace("_", " ").replace("-", " ")


def main_meal_venue(p):
    """Reject positively identified non-meal venues; normal sourcing still required."""
    name = _normalized(p.get("name"))
    category = _normalized(p.get("venue_type") or p.get("poi_type") or p.get("type"))
    if not name:
        return False
    if any(word in name or word in category for word in _ZH_NONMEAL):
        # A generic dining label does not establish a full meal.
        return False
    if _EN_NAMES.search(name):
        return False
    if _EN_TYPES.search(category) and not _FULL_SERVICE.search(category):
        return False
    return True


def invalid_main_meals(itinerary):
    """The planner's food/meal/restaurant types denote planned meal stops."""
    return [(day.get("day"), item.get("name") or "未命名餐饮")
            for day in itinerary.get("days") or []
            for item in day.get("items") or []
            if item.get("type") in ("food", "meal", "restaurant") and not main_meal_venue(item)]
