"""攻略干货模块：粘贴文本/公开链接 → 分类提炼成行程要点。

设计原则：
- 只处理公开可读内容；浏览器渲染取不到正文时降级为空，不报错、不编造。
- 规则分类，不依赖大模型；图片不抓取、不搬运，配图仍走高德 POI 实拍。
- 进程内缓存同一 URL，避免一次规划重复请求。
"""
from __future__ import annotations

import re
from typing import Any

from . import official

# 景点 / 美食 / 住宿 / 交通 / 贴士 五类关键词
_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "景点": ("湖", "草原", "山", "公园", "古城", "老街", "景区", "博物馆", "寺", "沟",
             "河", "森林", "峡谷", "打卡", "观景", "花海", "雪山", "日落", "夜景"),
    "美食": ("吃", "餐厅", "烤肉", "抓饭", "拌面", "小吃", "美食", "咖啡", "奶茶",
             "特产", "菜", "烤包子", "冰淇淋", "面"),
    "住宿": ("酒店", "民宿", "旅社", "宾馆", "营地", "房车", "入住", "住宿", "住"),
    "交通": ("车程", "自驾", "包车", "飞机", "火车", "公交", "停车", "公里", "路线", "距离"),
    "贴士": ("天气", "穿衣", "防晒", "早晚", "季节", "避坑", "注意", "提醒", "建议",
             "门票", "预约", "现金", "支付", "带", "温差", "海拔"),
}

_URL_RE = re.compile(r"https?://[^\s，。；、）)】\]]+")
_HTML_RE = re.compile(r"<[^>]+>")
_BLANK_RE = re.compile(r"\s+")
_MAX_PER_CATEGORY = 4
_MAX_TOTAL = 10

_CACHE: dict[str, dict[str, Any]] = {}


def extract_urls(text: str) -> list[str]:
    """从一段文本里提取去重后的链接。"""
    seen: list[str] = []
    for url in _URL_RE.findall(str(text or "")):
        url = url.rstrip(".,;，。；")
        if url not in seen:
            seen.append(url)
    return seen


def _classify(line: str) -> str:
    scores: dict[str, int] = {}
    for category, words in _CATEGORY_KEYWORDS.items():
        score = sum(line.count(w) for w in words)
        if score:
            scores[category] = score
    if not scores:
        return "贴士"
    return max(scores, key=lambda k: scores[k])


def _split_notes(text: str) -> list[str]:
    parts = re.split(r"[\n；;]+", str(text or ""))
    notes: list[str] = []
    for part in parts:
        line = _BLANK_RE.sub(" ", _HTML_RE.sub(" ", part)).strip(" ·•·-—\t")
        if not line:
            continue
        if len(line) > 120:
            # 长行按空格边界回切成小段，避免整段被长度上限丢弃
            buf = ""
            for chunk in line.split(" "):
                if buf and len(buf) + len(chunk) + 1 > 80:
                    notes.append(buf)
                    buf = chunk
                else:
                    buf = f"{buf} {chunk}".strip()
            if buf:
                notes.append(buf)
        else:
            notes.append(line)
    return [x for x in notes if 6 <= len(x) <= 120]


def parse_notes(text: str, source: str = "") -> list[dict[str, str]]:
    """把一段攻略/笔记文本拆成去重、分类的要点。"""
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in _split_notes(text):
        key = line.lower()
        if key in seen:
            continue
        seen.add(key)
        items.append({"category": _classify(line), "text": line, "source": source})
    # 按分类归拢，每类限量，避免一类把名额占满
    ordered: list[dict[str, str]] = []
    by_cat: dict[str, list[dict[str, str]]] = {}
    for item in items:
        by_cat.setdefault(item["category"], []).append(item)
    for category in ("景点", "美食", "住宿", "交通", "贴士"):
        for item in by_cat.get(category, [])[:_MAX_PER_CATEGORY]:
            ordered.append(item)
    return ordered[:_MAX_TOTAL]


def _requests_fetch(url: str) -> dict[str, Any] | None:
    """Read only a verified public HTTPS page through the shared safe reader."""
    try:
        safe = official.safe_url(url)
        if not safe:
            return None
        final, html = official._read(safe)
        if not final or not html:
            return None
        page = official.Page()
        page.feed(html)
        text = _BLANK_RE.sub(" ", " ".join(page.chunks)).strip()
        if len(text) < 80:
            return None
        title = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        return {"title": (title.group(1).strip() if title else ""), "text": text, "source": final}
    except Exception:  # noqa: BLE001 - failed/unsafe public pages are ignored
        return None


def _browser_fetch(url: str) -> dict[str, Any] | None:
    """Compatibility alias. The same public-page checks apply to every fetch."""
    return _requests_fetch(url)


def fetch_public(url: str) -> dict[str, Any] | None:
    """Fetch only a verified public HTTPS page, then cache its parsed text."""
    if url in _CACHE:
        return _CACHE[url]
    safe = official.safe_url(url)
    result = _requests_fetch(safe) if safe else None
    _CACHE[url] = result
    return result


def collect_from_text(text: str) -> list[dict[str, str]]:
    """从用户输入里的粘贴正文 + 链接页面，汇总攻略要点。"""
    notes = parse_notes(text, source="粘贴内容")
    for url in extract_urls(text)[:2]:
        page = fetch_public(url)
        if not page:
            continue
        notes.extend(parse_notes(page["text"], source=page["source"]))
    # 二次去重（跨来源）
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for item in notes:
        if item["text"].lower() in seen:
            continue
        seen.add(item["text"].lower())
        unique.append(item)
    return unique[:_MAX_TOTAL]
