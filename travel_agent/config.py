"""全局配置：密钥只从环境变量 / .env / Streamlit Secrets 读取，源码中禁止出现任何密钥。

读取优先级：环境变量（本地 .env） > Streamlit Secrets（线上部署） > 代码默认值。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _under_streamlit() -> bool:
    """当前是否真的跑在 Streamlit 进程里。

    两种情况都要算：streamlit 已被主程序导入（app.py 必然如此），
    或 secrets.toml 已经落盘（本地手动放 secrets 时）。这样 CLI / evaluate /
    selftest 在没有 streamlit 的环境下依然零额外开销、零报错。
    """
    import sys

    if "streamlit" in sys.modules:
        return True
    candidates = (
        Path.home() / ".streamlit" / "secrets.toml",
        BASE_DIR / ".streamlit" / "secrets.toml",
    )
    return any(path.exists() for path in candidates)


def _from_streamlit_secrets(name: str) -> str:
    """线上兜底：Streamlit Community Cloud 把密钥放在 Secrets 面板（落盘成 secrets.toml）。

    不硬编码 secrets.toml 的绝对位置（Cloud 各版本挂载路径会变），
    只要在 Streamlit 里运行就直接问 ``st.secrets``，取不到再安静降级为空串。
    """
    if not _under_streamlit():
        return ""
    try:
        import streamlit as st

        return str(st.secrets.get(name, "")).strip()
    except Exception:  # noqa: BLE001 - Secrets 缺失/格式错误时安静降级，由界面提示缺 Key
        return ""


def _cfg(name: str, default: str = "") -> str:
    """按「环境变量 -> Streamlit Secrets -> 默认值」的顺序取值。"""
    return _env(name) or _from_streamlit_secrets(name) or default


AMAP_KEY = _cfg("AMAP_KEY")
TENCENT_MAP_KEY = _cfg("TENCENT_MAP_KEY")
MAP_PROVIDER = _cfg("MAP_PROVIDER", "auto").lower()
DOMESTIC_DIRECT = _cfg("DOMESTIC_DIRECT", "true").lower() not in ("0", "false", "no")
MAP_PROVIDER_ORDER = tuple(
    item.strip().lower() for item in _cfg(
        "MAP_PROVIDER_ORDER", "amap,tencent,geoapify,osm"
    ).split(",") if item.strip()
)
# 海外城市：中文名 → 全球地图认得的英文检索词（高德会把「东京」匹配成国内同名村镇，海外不能走高德）
OVERSEAS_QUERY = {
    "东京": "Tokyo Japan", "东京都": "Tokyo Japan", "大阪": "Osaka Japan", "京都": "Kyoto Japan",
    "北海道": "Hokkaido Japan", "曼谷": "Bangkok Thailand", "清迈": "Chiang Mai Thailand",
    "普吉岛": "Phuket Thailand", "普吉": "Phuket Thailand", "新加坡": "Singapore",
    "首尔": "Seoul South Korea", "釜山": "Busan South Korea", "巴黎": "Paris France",
    "伦敦": "London United Kingdom", "纽约": "New York USA", "悉尼": "Sydney Australia",
    "罗马": "Rome Italy", "巴塞罗那": "Barcelona Spain",
}


def overseas_query(name: str) -> str:
    """海外目的地返回英文检索词；国内地点返回空串。"""
    text = str(name or "").strip()
    if not text:
        return ""
    if text in OVERSEAS_QUERY:
        return OVERSEAS_QUERY[text]
    # A global provider may return a domestic Chinese address in English.
    normalized=text.casefold()
    if ("中国" in text or "新疆" in text or "广东" in text
        or re.search(r"\b(?:china|xinjiang|urumqi|urümqi|shenzhen|guangdong|turpan|tulufan|fukang|beijing|shanghai|guangzhou|chengdu|hangzhou|xian)\b",normalized)):
        return ""
    if any("\u4e00" <= ch <= "\u9fff" for ch in text): return ""
    return text if any(ch.isascii() and ch.isalpha() for ch in text) else ""


def is_overseas(name: str) -> bool:
    return bool(overseas_query(name))
GEOAPIFY_API_KEY = _cfg("GEOAPIFY_API_KEY")
GEOAPIFY_BASE_URL = _cfg("GEOAPIFY_BASE_URL", "https://api.geoapify.com")
# 海外公共交通：Transitous（MOTIS）公开接口，免 Key；覆盖取决于当地是否公开时刻表
TRANSITOS_BASE_URL = _cfg("TRANSITOS_BASE_URL", "https://api.transitous.org/api/v1/plan")
AMAP_JS_KEY = _cfg("AMAP_JS_KEY")
AMAP_JS_SECURITY = _cfg("AMAP_JS_SECURITY")
LLM_LABEL = "智谱 GLM"
ZHIPU_API_KEY = _cfg("ZHIPU_API_KEY")
ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
ZHIPU_MODEL = _cfg("ZHIPU_MODEL", "glm-4-flash")
ZHIPU_REASONING = _cfg("ZHIPU_REASONING", "low").lower()
if ZHIPU_REASONING not in ("low", "high", "max"):
    ZHIPU_REASONING = "low"
STRICT_TOOLS = False

def llm_candidates() -> list[tuple[str, str, str, str]]:
    if not ZHIPU_API_KEY:
        return []
    return [("zhipu", LLM_LABEL, ZHIPU_API_KEY, ZHIPU_BASE_URL)]

HTTP_TIMEOUT = 10
HTTP_RETRIES = 2
WEATHER_TIMEOUT = 6
WEATHER_RETRIES = 0
LLM_TIMEOUT = int(_cfg("LLM_TIMEOUT", "90"))
LLM_RETRIES = 2
MAX_OUTPUT_TOKENS = int(_cfg("MAX_OUTPUT_TOKENS", "8192"))

# ---- 硬性流程规则 ----
MAX_ITERATIONS = 6         # 迭代上限，禁止死循环；兜底已能收尾，多跑的轮次只耗时不出稿

# ---- 业务默认值（可被用户约束覆盖）----
DAILY_HOURS = 8.0          # 早 9 到晚 6
LUNCH_MINUTES = 60
DEFAULT_DWELL_HOURS = 2.0  # 每景点默认游览 2 小时
WALK_KM_PER_ATTRACTION = 1.5
RAIN_PROB_THRESHOLD = 30   # 降水概率 >= 30% 视为不宜户外
MAX_ATTRACTIONS_PER_DAY = 3
ELDER_WALK_KM_LIMIT = 5.0


def require_keys(need_llm: bool = True) -> list[str]:
    """返回缺失的 Key 名称列表；不抛异常，由上层决定如何提示。"""
    missing: list[str] = []
    if need_llm and not llm_candidates():
        missing.append("ZHIPU_API_KEY")
    if not map_ready():
        missing.append("TENCENT_MAP_KEY 或 AMAP_KEY")
    return missing


def draft_only() -> bool:
    return bool(llm_candidates() and not map_ready())


def map_provider() -> str:
    """Return the explicitly selected provider, or the first automatic candidate."""
    if MAP_PROVIDER in ("geoapify", "tencent", "amap", "osm"):
        return MAP_PROVIDER
    return next((name for name in MAP_PROVIDER_ORDER
                 if name == "osm" or (name == "geoapify" and GEOAPIFY_API_KEY)
                 or (name == "amap" and AMAP_KEY) or (name == "tencent" and TENCENT_MAP_KEY)), "osm")


def map_candidates(name: str = "", overseas: bool = False) -> list[str]:
    """按目的地排序要尝试的地图服务：国内先高德/腾讯，海外只走全球服务；显式 MAP_PROVIDER 时只走它。"""
    if MAP_PROVIDER in ("geoapify", "tencent", "amap", "osm"):
        ready = (MAP_PROVIDER == "osm" or (MAP_PROVIDER == "geoapify" and GEOAPIFY_API_KEY)
                 or (MAP_PROVIDER == "amap" and AMAP_KEY) or (MAP_PROVIDER == "tencent" and TENCENT_MAP_KEY))
        return [MAP_PROVIDER] if ready else []
    order = ("geoapify", "osm") if (overseas or is_overseas(name)) else tuple(dict.fromkeys(
        [n for n in MAP_PROVIDER_ORDER if n in ("amap","tencent")]+
        ["amap","tencent"]+[n for n in MAP_PROVIDER_ORDER if n in ("geoapify","osm")]))
    result = [n for n in order
              if n == "osm" or (n == "geoapify" and GEOAPIFY_API_KEY)
              or (n == "amap" and AMAP_KEY) or (n == "tencent" and TENCENT_MAP_KEY)]
    return result or ["osm"]


def map_ready() -> bool:
    return bool(map_candidates())


def map_js_ready() -> bool:
    """3D 片头要两把都齐才起得来：JS Key 缺了 SDK 报错，安全密钥缺了地图空白。

    这两把是可选功能，不进 require_keys——片头当前跑打包内置的 3D 场景，
    等真实高德瓦片接进来才读它们；缺了不影响规划本身。
    """
    return bool(AMAP_JS_KEY and AMAP_JS_SECURITY)
