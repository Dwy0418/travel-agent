"""全局配置：密钥只从环境变量 / .env / Streamlit Secrets 读取，源码中禁止出现任何密钥。

读取优先级：环境变量（本地 .env） > Streamlit Secrets（线上部署） > 代码默认值。
"""
from __future__ import annotations

import os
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
AMAP_JS_KEY = _cfg("AMAP_JS_KEY")
AMAP_JS_SECURITY = _cfg("AMAP_JS_SECURITY")
# 这个版本固定走智谱标准 API。旧项目的模型选择和旧密钥不会参与路由。
LLM_PROVIDER = "zhipu"
LLM_LABEL = "智谱 GLM"
ZHIPU_API_KEY = _cfg("ZHIPU_API_KEY")
ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
ZHIPU_MODEL = _cfg("ZHIPU_MODEL", "glm-5.3-flash")
ZHIPU_REASONING = _cfg("ZHIPU_REASONING", "low").lower()
if ZHIPU_REASONING not in ("low", "high", "max"):
    ZHIPU_REASONING = "low"
STRICT_TOOLS = False

HTTP_TIMEOUT = 10
HTTP_RETRIES = 2
WEATHER_TIMEOUT = 6
WEATHER_RETRIES = 0
LLM_TIMEOUT = int(_cfg("LLM_TIMEOUT", "90"))
LLM_RETRIES = 2
MAX_OUTPUT_TOKENS = int(_cfg("MAX_OUTPUT_TOKENS", "8192"))

# ---- 硬性流程规则 ----
MAX_ITERATIONS = 10        # 迭代上限，禁止死循环

# ---- 业务默认值（可被用户约束覆盖）----
DAILY_HOURS = 8.0          # 早 9 到晚 6
LUNCH_MINUTES = 60
DEFAULT_DWELL_HOURS = 2.0  # 每景点默认游览 2 小时
FOOD_PER_PERSON_PER_DAY = 150.0
HOTEL_PER_NIGHT = 200.0
WALK_KM_PER_ATTRACTION = 1.5
RAIN_PROB_THRESHOLD = 30   # 降水概率 >= 30% 视为不宜户外
MAX_ATTRACTIONS_PER_DAY = 3
ELDER_WALK_KM_LIMIT = 5.0


def require_keys(need_llm: bool = True) -> list[str]:
    """返回缺失的 Key 名称列表；不抛异常，由上层决定如何提示。"""
    missing: list[str] = []
    if need_llm and not ZHIPU_API_KEY:
        missing.append("ZHIPU_API_KEY")
    if not AMAP_KEY:
        missing.append("AMAP_KEY")
    return missing


def draft_only() -> bool:
    return bool(ZHIPU_API_KEY and not AMAP_KEY)


def map_js_ready() -> bool:
    """3D 片头要两把都齐才起得来：JS Key 缺了 SDK 报错，安全密钥缺了地图空白。

    这两把是可选功能，不进 require_keys——片头当前跑打包内置的 3D 场景，
    等真实高德瓦片接进来才读它们；缺了不影响规划本身。
    """
    return bool(AMAP_JS_KEY and AMAP_JS_SECURITY)
