"""小红书「干货」抓取：真实博主笔记 + 实拍图 + 相关视频，全部来自公开页面。

链路（2026-12 实测可用，未使用任何模型生成内容）：
1. 360 搜索 ``site:xiaohongshu.com <城市> 攻略`` 拿到真实笔记 URL；
2. 直接打开笔记详情页，解析页面内嵌的 ``window.__INITIAL_STATE__``，
   取标题 / 正文 / 作者 / 点赞 / 图集；
3. 正文完整保留（不截断），整本图集下载到 ``xhs_cache/images/<note_id>/``，
   另生成方形缩略图 ``t*.jpg``，页面用缩略图排格子、点击再看原图；
4. 小红书笔记本身没有可嵌入的视频，按「城市 + 笔记主题」在 B 站搜索公开接口
   找 *相关* 视频补位；匹配不上就如实留空，不用无关视频凑数。

为什么不用小红书站内搜索接口：
- 网页搜索接口必须带 x-s / x-t 签名和登录 Cookie，本机出口 IP 还会直接被
  风控拦截（300012「当前网络存在风险」），拿不到任何结果；
- 笔记详情页是服务端直出的公开页面，不需要登录即可读取上面的字段。

可选环境变量（只注入进程，不落盘、不进仓库）：
- ``XHS_COOKIE``：遇到登录墙时给笔记页带上浏览器 Cookie（形如 a1=...; web_session=...）；
- ``XHS_PROXY``：给搜索 / 笔记页 / 图片请求统一走代理。

设计原则：
- 抓不到就返回结构化状态（blocked / empty / error），由界面显式提示，绝不留空白板块；
- 6 小时结果缓存 + 笔记/图片本地缓存，重复查看不重复抓；
- 所有失败都在模块内收敛成字典，不向上抛异常。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import time
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from . import config

logger = logging.getLogger("travel_agent.digest")

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "xhs_cache"


def _env_float(name: str, default: float) -> float:
    try:
        value = float((os.getenv(name) or "").strip())
        return value if value > 0 else default
    except ValueError:
        return default


# 一批链接的有效期：默认 7 天。测试时可用 XHS_CACHE_TTL_DAYS 调小，不影响线上默认。
CACHE_TTL_DAYS = _env_float("XHS_CACHE_TTL_DAYS", 7)
CACHE_TTL = CACHE_TTL_DAYS * 86400
NOTE_CACHE_TTL = 7 * 24 * 3600
NOTE_CACHE_VERSION = 4  # 笔记缓存结构变化时递增（v3 只存了前 2 张图）
PAYLOAD_VERSION = 4  # 字段结构变化时递增，旧缓存自动失效

SEARCH_URL = "https://www.so.com/s"
SEARCH_URL_MOBILE = "https://m.so.com/s"
NOTE_URL = "https://www.xiaohongshu.com/explore/{note_id}"
BILI_SEARCH_URL = "https://api.bilibili.com/x/web-interface/search/type"
BILI_CACHE_TTL = 7 * 24 * 3600
BILI_VIDEO_URL = "https://www.bilibili.com/video/{bvid}"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
UA_MOBILE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
TIMEOUT = 8
MAX_CANDIDATES = 12
MAX_IMAGES_PER_NOTE = 18  # 小红书单篇图集最多 18 张，全量下载
THUMB_SIDE = 150
MAX_IMAGE_BYTES = 6 * 1024 * 1024

# 小红书正文里常见的「非干货」笔记，直接排除，避免拿到广告 / 招募 / 打卡水贴
_OFF_TOPIC = ("招聘", "招人", "兼职", "代理", "招商", "团购群", "互粉", "求关注")
_SCENE_WORDS = ("攻略", "避坑", "路线", "行程", "美食", "住宿", "交通", "门票", "打卡", "自由行")
# B 站补位的关键词：从笔记标题/正文里取一个主题词，再按「城市 主题」搜索
_TOPIC_WORDS = ("攻略", "避坑", "美食", "路线", "行程", "景点", "住宿", "交通", "打卡", "小众", "亲子", "夜游", "门票")
_CITY_SUFFIX = ("特别行政区", "自治区", "自治州", "地区", "市", "县", "区", "盟", "旗")


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        }
    )
    cookie = _env("XHS_COOKIE")
    if cookie:
        session.headers["Cookie"] = cookie
    proxy = _env("XHS_PROXY")
    if proxy:
        session.proxies.update({"http": proxy, "https": proxy})
    return session


def _cache_file(kind: str, key: str) -> Path:
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()[:16]
    folder = CACHE_DIR / kind
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{digest}.json"


def _read_cache(path: Path, ttl: int) -> dict[str, Any] | None:
    try:
        if not path.exists() or time.time() - path.stat().st_mtime > ttl:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 缓存坏了当没有
        return None


def _write_cache(path: Path, payload: dict[str, Any]) -> None:
    try:
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception:  # noqa: BLE001 - 缓存写失败不影响本次展示
        logger.warning("xhs_cache_write_failed", exc_info=True)


def _city_tokens(city: str) -> list[str]:
    """把「北京市 / 阿坝藏族羌族自治州」这类行政区名拆成笔记标题里可能出现的写法。"""
    name = re.sub(r"\s+", "", str(city or ""))
    ordered: list[str] = []
    for suffix in _CITY_SUFFIX:
        if name.endswith(suffix) and len(name) > len(suffix) + 1:
            ordered.append(name[: -len(suffix)])
            break
    ordered.append(name)
    if len(name) >= 4:
        ordered.extend([name[:3], name[:2]])
    return [token for token in dict.fromkeys(ordered) if len(token) >= 2]


def _search_note_ids(session: requests.Session, queries: list[str]) -> tuple[list[str], dict[str, Any]]:
    """360 搜索（移动版优先、桌面版兜底）取真实笔记 ID。

    2026-12 实测：同一出口 IP 短时间内连续请求会跳 ``qcaptcha`` 验证码，
    桌面版先被拦时移动版还能撑一阵；验证码持续期间两个入口都会拦，
    此时返回空列表交给上层走 blocked 降级提示。
    """
    ids: list[str] = []
    stats = {"requests": 0, "captcha": 0, "sources": []}

    def collect(text: str) -> None:
        for match in re.finditer(
            r"https?://www\.xiaohongshu\.com/(?:explore|discovery/item)/([0-9a-fA-F]{20,32})",
            text,
        ):
            note_id = match.group(1)
            if note_id not in ids:
                ids.append(note_id)

    sources = (("360移动版", SEARCH_URL_MOBILE, UA_MOBILE), ("360桌面版", SEARCH_URL, UA))
    for query in queries:
        for label, url, agent in sources:
            if len(ids) >= MAX_CANDIDATES:
                return ids[:MAX_CANDIDATES], stats
            try:
                resp = session.get(
                    url,
                    params={"q": f"site:xiaohongshu.com {query}", "pn": 1},
                    headers={"User-Agent": agent},
                    timeout=TIMEOUT,
                )
                stats["requests"] += 1
                if "qcaptcha" in resp.url or "访问异常页面" in resp.text:
                    stats["captcha"] += 1
                    continue
                if resp.status_code != 200:
                    continue
                collect(resp.text)
                if label not in stats["sources"]:
                    stats["sources"].append(label)
            except Exception as exc:  # noqa: BLE001 - 单个搜索源失败不影响其它查询
                logger.info("xhs_search_failed source=%s query=%s err=%s", label, query, exc)
            time.sleep(0.5)
    return ids[:MAX_CANDIDATES], stats


_INIT_MARK = "window.__INITIAL_STATE__"
_SET_LITERAL = re.compile(r"new Set\(\[(.*?)\]\)", re.S)


def _parse_state(html: str) -> dict[str, Any] | None:
    """从笔记页内嵌状态里取 noteDetailMap；页面结构变了就返回 None。"""
    index = html.find(_INIT_MARK)
    if index < 0:
        return None
    start = html.find("=", index) + 1
    raw = html[start:].lstrip()
    raw = raw.replace(":undefined", ":null").replace(",undefined", ",null")
    raw = raw.replace(":NaN", ":null").replace(",NaN", ",null")
    raw = raw.replace("new Set()", "[]")
    raw = _SET_LITERAL.sub(lambda m: f"[{m.group(1)}]", raw)
    try:
        state, _ = json.JSONDecoder().raw_decode(raw)
    except Exception:  # noqa: BLE001 - 非 JSON 片段（结构变更）
        return None
    return state if isinstance(state, dict) else None


def _fetch_note(session: requests.Session, note_id: str) -> dict[str, Any]:
    """打开一条笔记详情页，返回结构化笔记；失败返回 {"error": ...}。"""
    cache_path = _cache_file("notes", note_id)
    cached = _read_cache(cache_path, NOTE_CACHE_TTL)
    if cached and cached.get("title") and cached.get("v") == NOTE_CACHE_VERSION:
        return cached

    url = NOTE_URL.format(note_id=note_id)
    try:
        resp = session.get(url, timeout=TIMEOUT, allow_redirects=True)
    except Exception as exc:  # noqa: BLE001
        return {"error": "network", "detail": str(exc)[:120]}
    html = resp.text or ""
    if resp.status_code != 200 or "website-login/error" in resp.url or "安全限制" in html:
        return {"error": "blocked", "detail": f"HTTP {resp.status_code}"}
    state = _parse_state(html)
    if not state:
        return {"error": "parse", "detail": "页面结构变化，未找到笔记数据"}
    notes = (state.get("note") or {}).get("noteDetailMap") or {}
    for key, value in notes.items():
        note = (value or {}).get("note") or {}
        if not note:
            continue
        images = [
            image.get("urlDefault") or image.get("url")
            for image in (note.get("imageList") or [])
            if isinstance(image, dict)
        ]
        images = [src for src in images if isinstance(src, str) and src.startswith("http")]
        payload = {
            "v": NOTE_CACHE_VERSION,
            "id": key,
            "title": (note.get("title") or "").strip(),
            "desc": (note.get("desc") or "").strip(),
            "author": ((note.get("user") or {}).get("nickname") or "").strip(),
            "likes": _to_int((note.get("interactInfo") or {}).get("likedCount")),
            "images": images[:MAX_IMAGES_PER_NOTE],
            "image_total": len(images),
            "url": url,
            "note_type": note.get("type") or "normal",
        }
        if payload["title"]:
            _write_cache(cache_path, payload)
            return payload
    return {"error": "empty", "detail": "笔记正文为空或需要登录"}


def _to_int(value: Any) -> int:
    text = str(value or "").strip().lower().replace(",", "")
    if not text:
        return 0
    try:
        if text.endswith("w") or text.endswith("万"):
            return int(float(text[:-1]) * 10000)
        if text.endswith("k"):
            return int(float(text[:-1]) * 1000)
        return int(float(text))
    except (TypeError, ValueError):
        return 0


def _search_keyword(city: str) -> str:
    """搜索用短地名：北京市 -> 北京；长自治州名保持原样。"""
    for token in _city_tokens(city):
        if 2 <= len(token) <= 4:
            return token
    return city


def _score(note: dict[str, Any], tokens: list[str]) -> int:
    title = note["title"]
    desc = note.get("desc") or ""
    blob = f"{title} {desc}"
    # 目的地必须出现在标题里：只在正文提一句「从成都出发」的西安笔记不算成都干货
    if not any(token in title for token in tokens):
        return -1
    if any(word in blob for word in _OFF_TOPIC):
        return -1
    if len(desc) < 40 or not note.get("images"):
        return -1
    score = 5
    score += sum(1 for word in _SCENE_WORDS if word in title) * 2
    score += min(len(desc) // 120, 4)
    likes = note.get("likes") or 0
    if likes >= 1000:
        score += 3
    elif likes >= 200:
        score += 2
    elif likes >= 50:
        score += 1
    return score


def _download_image(
    session: requests.Session,
    note: dict[str, Any],
    index: int,
    url: str,
    overwrite: bool = False,
) -> str | None:
    folder = CACHE_DIR / "images" / note["id"]
    if overwrite and folder.exists():
        for old in folder.glob(f"{index}.*"):
            try:
                old.unlink()
            except OSError:
                pass
    for existing in folder.glob(f"{index}.*") if folder.exists() else []:
        if existing.stat().st_size > 4096:
            return str(existing)
    try:
        resp = session.get(
            url,
            timeout=TIMEOUT + 4,
            headers={"Referer": note["url"], "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"},
        )
        if resp.status_code != 200:
            return None
        content_type = (resp.headers.get("Content-Type") or "").lower()
        if not content_type.startswith("image/") or len(resp.content) > MAX_IMAGE_BYTES:
            return None
        if len(resp.content) < 4096:
            return None
        ext = ".webp" if "webp" in content_type else ".png" if "png" in content_type else ".jpg"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{index}{ext}"
        path.write_bytes(resp.content)
        return str(path)
    except Exception:  # noqa: BLE001 - 单张图失败不影响文字展示
        logger.info("xhs_image_failed note=%s err", note.get("id"), exc_info=True)
        return None


def _cover_of(note: dict[str, Any], refresh: bool = False) -> str | None:
    """把首图裁成 4:3 封面：竖图不把结果页拉长，也减小页面图片体积。"""
    first = (note.get("local_images") or [None])[0]
    if not first:
        return None
    target = CACHE_DIR / "images" / note["id"] / "cover.jpg"
    if refresh and target.exists():
        try:
            target.unlink()
        except OSError:
            pass
    if target.exists() and target.stat().st_size > 4096:
        return str(target)
    try:
        from PIL import Image

        with Image.open(first) as image:
            image = image.convert("RGB")
            width, height = image.size
            box_ratio = 4 / 3
            if width / height > box_ratio:
                new_width = int(height * box_ratio)
                left = (width - new_width) // 2
                image = image.crop((left, 0, left + new_width, height))
            else:
                new_height = int(width / box_ratio)
                top = (height - new_height) // 2
                image = image.crop((0, top, width, top + new_height))
            image = image.resize((720, 540))
            image.save(target, "JPEG", quality=82, optimize=True)
        return str(target)
    except Exception:  # noqa: BLE001 - 裁切失败就用原图，仍能带图展示
        logger.info("xhs_cover_failed note=%s", note.get("id"), exc_info=True)
        return first


def _download_images(session: requests.Session, notes: list[dict[str, Any]], refresh: bool = False) -> None:
    """并发下载每条笔记的配图；按原图顺序回填本地路径。refresh=True 时整目录换新图。"""
    collected: dict[str, list[tuple[int, str | None]]] = {note["id"]: [] for note in notes}
    if refresh:
        for note in notes:
            shutil.rmtree(CACHE_DIR / "images" / note["id"], ignore_errors=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {}
        for note in notes:
            for index, url in enumerate(note.get("images") or []):
                futures[pool.submit(_download_image, session, note, index, url, refresh)] = (note["id"], index)
        for future in as_completed(futures):
            note_id, index = futures[future]
            collected[note_id].append((index, future.result()))
    for note in notes:
        note["local_images"] = [path for _, path in sorted(collected[note["id"]]) if path]


def _thumb_file(note_id: str, index: int) -> Path:
    return CACHE_DIR / "images" / note_id / f"t{index}.jpg"


def _make_thumb(source: str, note_id: str, index: int) -> str:
    """方形缩略图：结果页按 74px 高排格子，点开才加载原图，页面不被 18 张大图拖慢。"""
    target = _thumb_file(note_id, index)
    if target.exists() and target.stat().st_size > 1024:
        return str(target)
    try:
        from PIL import Image

        with Image.open(source) as image:
            image = image.convert("RGB")
            width, height = image.size
            side = min(width, height)
            left = (width - side) // 2
            top = (height - side) // 2
            image = image.crop((left, top, left + side, top + side))
            image = image.resize((THUMB_SIDE, THUMB_SIDE))
            target.parent.mkdir(parents=True, exist_ok=True)
            image.save(target, "JPEG", quality=72, optimize=True)
        return str(target)
    except Exception:  # noqa: BLE001 - 缩略图失败不影响原图展示
        logger.info("xhs_thumb_failed note=%s", note_id, exc_info=True)
        return ""


def _make_thumbs(note: dict[str, Any]) -> None:
    note["thumbs"] = [
        _make_thumb(path, note["id"], index)
        for index, path in enumerate(note.get("local_images") or [])
    ]


def _clean_body(text: str) -> str:
    """正文完整保留，只去掉表情占位符 / 零宽字符 / 多余空行，不做任何截断。"""
    clean = str(text or "").replace("\r\n", "\n").replace("\u200b", "")
    clean = re.sub(r"\[[^\]]{1,12}R\]", "", clean)  # 小红书表情占位符，如 [偷笑R]
    clean = re.sub(r"[ \t]+\n", "\n", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return clean.strip()


def _topic_word(*texts: Any) -> str:
    blob = " ".join(str(text or "") for text in texts)
    for word in _TOPIC_WORDS:
        if word in blob:
            return word
    return ""


def _bili_search(session: requests.Session, keyword: str) -> list[dict[str, Any]]:
    """B 站公开搜索接口（免登录）；结果按关键词缓存 7 天，空结果也缓存。"""
    path = _cache_file("bili", keyword)
    cached = _read_cache(path, BILI_CACHE_TTL)
    if cached is not None and isinstance(cached.get("videos"), list):
        return cached["videos"]
    try:
        resp = session.get(
            BILI_SEARCH_URL,
            params={"search_type": "video", "keyword": keyword, "page": 1, "order": "totalrank"},
            headers={"User-Agent": UA, "Referer": "https://www.bilibili.com/"},
            timeout=TIMEOUT,
        )
        data = resp.json() if resp.status_code == 200 else {}
    except Exception:  # noqa: BLE001 - 搜索失败当作没有结果，页面上如实说明
        logger.info("bili_search_failed keyword=%s", keyword, exc_info=True)
        return []
    if not isinstance(data, dict) or data.get("code") != 0:
        return []
    videos: list[dict[str, Any]] = []
    for row in ((data.get("data") or {}).get("result") or []):
        if not isinstance(row, dict) or not row.get("bvid"):
            continue
        videos.append(
            {
                "bvid": str(row["bvid"]),
                "title": re.sub(r"<[^>]+>", "", str(row.get("title") or "")).strip(),
                "author": str(row.get("author") or "").strip(),
                "play": _to_int(row.get("play")),
                "tag": str(row.get("tag") or ""),
                "description": re.sub(r"<[^>]+>", "", str(row.get("description") or ""))[:200],
                "duration": str(row.get("duration") or ""),
            }
        )
    _write_cache(path, {"keyword": keyword, "videos": videos, "fetched_ts": time.time()})
    return videos


def _bili_match(video: dict[str, Any], city_short: str, topic: str) -> bool:
    """相关性：标题必须出现目的地，主题词出现在标题/标签/简介里；不相关的宁可不发。"""
    title = video.get("title") or ""
    if city_short not in title:
        return False
    if topic:
        blob = f"{title} {video.get('tag') or ''} {video.get('description') or ''}"
        if topic not in blob:
            return False
    return True


def _attach_videos(
    session: requests.Session,
    city: str,
    items: list[dict[str, Any]],
    stats: dict[str, Any],
) -> None:
    """小红书笔记没有可嵌入的视频：按城市 + 笔记主题在 B 站找相关视频补位。

    同一批里不重复用同一条视频；匹配不到就写清原因，绝不拿无关视频凑数。
    """
    city_short = _search_keyword(city)
    used: set[str] = set()
    requests_made = 0
    for item in items:
        topic = _topic_word(item.get("title"), item.get("body"))
        keywords = [f"{city_short} {topic}" if topic else f"{city_short} 旅游攻略"]
        fallback = f"{city_short} 旅游"
        if fallback not in keywords:
            keywords.append(fallback)
        picked: dict[str, Any] | None = None
        for keyword in keywords:
            videos = _bili_search(session, keyword)
            requests_made += 1
            candidates = [video for video in videos if _bili_match(video, city_short, topic)]
            candidates.sort(key=lambda video: video.get("play") or 0, reverse=True)
            for video in candidates:
                if video["bvid"] in used:
                    continue
                picked = dict(video)
                picked["url"] = BILI_VIDEO_URL.format(bvid=video["bvid"])
                picked["keyword"] = keyword
                break
            if picked:
                break
        if picked:
            used.add(picked["bvid"])
            item["video"] = picked
            item["video_note"] = (
                f"原笔记是图文、本身没有视频；按「{picked['keyword']}」在 B 站匹配到上面这条相关视频，"
                "版权归原作者。"
            )
        else:
            item["video"] = None
            item["video_note"] = (
                f"原笔记是图文、本身没有视频；B 站也没搜到标题同时包含「{city_short}」"
                f"和「{topic or '旅游'}」的相关视频，这里如实留空，不拿无关视频凑数。"
            )
    stats["bili_requests"] = requests_made
    stats["videos"] = sum(1 for item in items if item.get("video"))



def _dedupe_titles(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一篇笔记常被不同账号搬运，标题前 12 个字相同就只保留热度最高的一条。"""
    kept: list[dict[str, Any]] = []
    seen: set[str] = set()
    for note in notes:
        key = re.sub(r"[\s\W_]+", "", note["title"])[:12]
        if key and key in seen:
            continue
        seen.add(key)
        kept.append(note)
    return kept


def _queries(city: str) -> list[str]:
    """一次更新同时覆盖「最热门」和「最小众」两拨笔记。"""
    keyword = _search_keyword(city)
    return [
        f"{keyword} 旅游攻略 热门 必去",
        f"{keyword} 小众 冷门 私藏",
    ]


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


_NICHE_WORDS = ("小众", "冷门", "私藏", "人少", "避开人流", "不挤", "本地人")


def _select_notes(notes: list[dict[str, Any]], tokens: list[str], limit: int) -> list[dict[str, Any]]:
    """按「热门若干 + 小众若干」挑；两边都不硬凑，凑不满再用其余高相关笔记补位。"""
    matched = _dedupe_titles([note for note in notes if _score(note, tokens) >= 0])
    matched.sort(key=lambda note: (_score(note, tokens), note.get("likes") or 0), reverse=True)
    niche = [note for note in matched if any(word in f"{note['title']} {note.get('desc') or ''}" for word in _NICHE_WORDS)]
    niche_ids = {note["id"] for note in niche}
    popular = [note for note in matched if note["id"] not in niche_ids]

    half = max(1, limit // 2)
    picked: list[dict[str, Any]] = []
    for note in popular[: limit - min(len(niche), half)]:
        note["bucket"] = "热门"
        picked.append(note)
    for note in niche[:half]:
        note["bucket"] = "小众"
        picked.append(note)
    for note in matched:
        if len(picked) >= limit:
            break
        if note in picked:
            continue
        note["bucket"] = "小众" if (note.get("likes") or 0) < 500 else "热门"
        picked.append(note)
    return picked[:limit]


def peek_cache(city: str) -> dict[str, Any] | None:
    """只读本地缓存，不发任何网络请求；供页面判断「是否需要刷新」。"""
    city = re.sub(r"\s+", "", str(city or ""))
    if not city:
        return None
    cached = _read_cache(_cache_file("payloads", city), 5 * 365 * 86400)
    if not cached or cached.get("version") != PAYLOAD_VERSION or not cached.get("items"):
        return None
    cached = dict(cached)
    expires_ts = float(cached.get("expires_ts") or 0)
    cached["expired"] = expires_ts <= time.time()
    cached["stats"] = {**cached.get("stats", {}), "cached": True, "expired": cached["expired"]}
    return cached


def cache_for(city: str) -> tuple[str, dict[str, Any] | None]:
    """兼容「成都 / 成都市」两种写法：返回实际命中的缓存键和内容。"""
    city = re.sub(r"\s+", "", str(city or ""))
    seen: list[str] = []
    for name in (city, city if city.endswith("市") else city + "市", city.rstrip("市")):
        if name and name not in seen:
            seen.append(name)
    for name in seen:
        cached = peek_cache(name)
        if cached:
            return name, cached
    return city, None


def _empty(status: str, message: str, stats: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    return {
        "status": status,
        "message": message,
        "items": [],
        "stats": stats,
        "source": "360 搜索 + 小红书笔记公开页",
        "fetched_at": _fmt_ts(now),
        "fetched_ts": now,
        "expires_at": _fmt_ts(now + CACHE_TTL),
        "expires_ts": now + CACHE_TTL,
        "ttl_days": CACHE_TTL_DAYS,
    }


def _stale_payload(cached: dict[str, Any], stats: dict[str, Any], message: str) -> dict[str, Any]:
    cached = dict(cached)
    cached["stats"] = {**cached.get("stats", {}), **stats, "cached": True, "stale": True}
    cached["message"] = message
    return cached


def fetch_digest(
    city: str,
    *,
    limit: int = 4,
    allow_refresh: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    """读取/更新某目的地的小红书干货。

    - 缓存 7 天内：直接返回缓存，不发任何请求；
    - 缓存过期：只有调用方允许刷新（用户刷新网页/首次加载）时才重新抓，
      否则把旧缓存原样返回并标记 expired；
    - 抓取失败时优先回退旧缓存，并明确标注 stale，不编造内容。
    """
    city = re.sub(r"\s+", "", str(city or ""))
    if not city:
        return _empty("empty", "缺少目的地，无法抓取小红书干货。", {})

    cache_path = _cache_file("payloads", city)
    cached = peek_cache(city)
    if cached and not force:
        if not cached.get("expired") or not allow_refresh:
            if cached.get("expired"):
                cached["message"] = (
                    f"本批链接抓取于 {cached.get('fetched_at')}，已超过 {CACHE_TTL_DAYS:.0f} 天；"
                    "刷新网页后会自动更新。"
                )
            logger.info(
                "xhs_cache_hit city=%s fetched=%s expires=%s expired=%s",
                city, cached.get("fetched_at"), cached.get("expires_at"), cached.get("expired"),
            )
            return cached
        logger.info("xhs_cache_expired city=%s fetched=%s", city, cached.get("fetched_at"))

    started = time.time()
    session = _session()
    stats: dict[str, Any] = {"requests": 0, "candidates": 0, "parsed": 0, "matched": 0}

    try:
        note_ids, search_stats = _search_note_ids(session, _queries(city))
        stats.update(search_stats)
        stats["candidates"] = len(note_ids)
        if not note_ids:
            stats["elapsed"] = round(time.time() - started, 1)
            if cached:
                reason = "360 验证码拦截" if search_stats.get("captcha") else "本次没拿到新的笔记链接"
                return _stale_payload(cached, stats, f"{reason}，先展示上一批缓存；下次刷新页面再试。")
            if search_stats.get("captcha"):
                return _empty(
                    "blocked",
                    "360 搜索对本机出口 IP 弹出了验证码（短时间内请求过多），"
                    "这次没拿到小红书笔记链接，请过几分钟再试。",
                    stats,
                )
            return _empty(
                "empty",
                f"搜索源没有返回「{city}」相关的小红书笔记链接，可稍后重试或换个写法。",
                stats,
            )

        tokens = _city_tokens(city)
        parsed: list[dict[str, Any]] = []
        errors: dict[str, int] = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(_fetch_note, session, note_id) for note_id in note_ids]
            for future in as_completed(futures):
                note = future.result()
                if note.get("error"):
                    errors[note["error"]] = errors.get(note["error"], 0) + 1
                    continue
                parsed.append(note)
        stats["parsed"] = len(parsed)

        ranked = _select_notes(parsed, tokens, limit)
        stats["matched"] = len(ranked)

        if not ranked:
            stats["elapsed"] = round(time.time() - started, 1)
            if cached:
                return _stale_payload(
                    cached,
                    stats,
                    f"本次抓到 {len(parsed)} 篇但没有符合「{city} + 攻略」的带图笔记，先沿用上一批缓存。",
                )
            if errors.get("blocked") and not parsed:
                return _empty(
                    "blocked",
                    "小红书对当前出口网络触发风控（登录/安全限制），笔记页打不开。"
                    "可稍后重试，或在进程环境设置 XHS_COOKIE 后重试。",
                    stats,
                )
            if parsed:
                return _empty(
                    "empty",
                    f"抓到 {len(parsed)} 篇笔记，但没有一篇同时满足「{city} + 攻略/避坑」且带图，"
                    "本次不硬凑内容。",
                    stats,
                )
            return _empty(
                "error",
                "笔记页解析失败（页面结构可能已调整），这次没有可展示的干货。",
                stats,
            )

        _download_images(session, ranked, refresh=bool(cached))
        for note in ranked:
            note["cover"] = _cover_of(note, refresh=bool(cached))
            _make_thumbs(note)
        items = [
            {
                "id": note["id"],
                "title": note["title"],
                "body": _clean_body(note.get("desc") or ""),
                "author": note.get("author") or "小红书博主",
                "likes": note.get("likes") or 0,
                "images": note.get("local_images") or [],
                "thumbs": note.get("thumbs") or [],
                "cover": note.get("cover"),
                "image_count": note.get("image_total") or len(note.get("images") or []),
                "bucket": note.get("bucket") or "热门",
                "note_type": note.get("note_type") or "normal",
            }
            for note in ranked
            if note.get("local_images")
        ]
        _attach_videos(session, city, items, stats)
        stats["elapsed"] = round(time.time() - started, 1)
        if not items:
            if cached:
                return _stale_payload(cached, stats, "配图下载失败，先沿用上一批缓存。")
            return _empty(
                "error",
                "笔记文字抓到了，但配图下载失败（图床超时/防盗链），为避免展示无图内容本次先不显示。",
                stats,
            )

        now = time.time()
        payload = {
            "version": PAYLOAD_VERSION,
            "status": "ok",
            "message": (
                f"抓到 {len(items)} 篇带图的小红书笔记（正文全文 + 全部配图），"
                f"其中 {int(stats.get('videos') or 0)} 篇补上了 B 站相关视频。"
            ),
            "items": items,
            "stats": {**stats, "cached": False, "expired": False},
            "source": "360 搜索 + 小红书笔记公开页 + B 站相关视频补位",
            "fetched_at": _fmt_ts(now),
            "fetched_ts": now,
            "expires_at": _fmt_ts(now + CACHE_TTL),
            "expires_ts": now + CACHE_TTL,
            "ttl_days": CACHE_TTL_DAYS,
        }
        _write_cache(cache_path, payload)
        logger.info("xhs_digest_refreshed city=%s items=%s expires=%s", city, len(items), payload["expires_at"])
        return payload
    except Exception as exc:  # noqa: BLE001 - 兜底：绝不把异常抛给页面
        logger.exception("xhs_digest_failed")
        stats["elapsed"] = round(time.time() - started, 1)
        if cached:
            return _stale_payload(cached, stats, f"抓取异常（{type(exc).__name__}），先沿用上一批缓存。")
        return _empty("error", f"抓取过程异常：{type(exc).__name__}", stats)


# A page render must never wait for remote searches, note parsing or image/video downloads.
# A single city shares its running job across detail/result pages; cap concurrent cities
# so rapid navigation cannot create an unbounded set of requests.
_BACKGROUND_LOCK = threading.Lock()
_BACKGROUND_JOBS: dict[str, Future] = {}
_BACKGROUND_LIMIT = 2


def _background_error(key: str, message: str) -> dict[str, Any]:
    # Even a broken/read-only cache must not leave the Future unresolved.
    try:
        cached = peek_cache(key)
    except (OSError, ValueError):
        cached = None
    return _stale_payload(cached, {}, message) if cached else _empty("error", message, {})


def start_fetch(city: str, *, limit: int = 4, allow_refresh: bool = True) -> Future:
    """Start/attach to a bounded async digest fetch; callers may poll .done() without blocking."""
    key = re.sub(r"\s+", "", str(city or ""))
    identity = key.removesuffix("市")
    with _BACKGROUND_LOCK:
        existing = _BACKGROUND_JOBS.get(identity)
        if existing is not None and not existing.done():
            return existing
        job = Future()
        if not key:
            job.set_result(_empty("empty", "缺少目的地，无法加载干货。", {}))
            return job
        running = sum(not f.done() for f in _BACKGROUND_JOBS.values())
        if running >= _BACKGROUND_LIMIT:
            job.set_result(_background_error(key, "正在后台加载其他目的地的干货，请稍后重试。"))
            return job
        _BACKGROUND_JOBS[identity] = job

        def run():
            try:
                job.set_result(fetch_digest(key, limit=limit, allow_refresh=allow_refresh))
            except Exception as exc:  # worker failure stays a user-visible recoverable result
                job.set_result(_background_error(key, f"后台加载失败（{type(exc).__name__}），可稍后重试。"))
            finally:
                with _BACKGROUND_LOCK:
                    if _BACKGROUND_JOBS.get(identity) is job:
                        _BACKGROUND_JOBS.pop(identity, None)

        try:
            threading.Thread(target=run, name="travel-digest", daemon=True).start()
        except RuntimeError:
            _BACKGROUND_JOBS.pop(identity, None)
            job.set_result(_background_error(key, "后台加载暂不可用，请稍后重试。"))
        return job
