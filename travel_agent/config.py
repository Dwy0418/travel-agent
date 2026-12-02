"""全局配置：密钥只从环境变量 / .env / Streamlit Secrets 读取，源码中禁止出现任何密钥。

读取优先级：环境变量（本地 .env） > Streamlit Secrets（线上部署） > 代码默认值。

大模型后端可在云端与本地之间切换：
- deepseek：DeepSeek 云端 API（OpenAI 兼容，strict 工具模式走 /beta 端点）
- ollama  ：本地 Ollama 服务（OpenAI 兼容端点 /v1，不需要密钥）
默认 auto：配了 DEEPSEEK_API_KEY 就走云端，否则自动回退本地 Ollama。
需要固定其一，设环境变量 LLM_PROVIDER=deepseek 或 LLM_PROVIDER=ollama 即可。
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


# ============================ 大模型后端 ============================ #
# 取值：deepseek（云端） / ollama（本地） / auto（默认，自动判断）
LLM_PROVIDER = _cfg("LLM_PROVIDER", "auto").strip().lower()

# ---- DeepSeek 云端（OpenAI 兼容）----
DEEPSEEK_API_KEY = _cfg("DEEPSEEK_API_KEY")
# strict 工具模式需要 beta 端点；置 0 可关闭（代码也会在 400 时自动降级）
DEEPSEEK_BASE_URL = _cfg("DEEPSEEK_BASE_URL", "https://api.deepseek.com/beta").rstrip("/")
DEEPSEEK_MODEL = _cfg("DEEPSEEK_MODEL", "deepseek-chat")

# ---- 本地 Ollama（OpenAI 兼容端点 /v1）----
# 默认地址即 Ollama 在本机监听的标准端口；模型名需与你 `ollama list` 里的保持一致。
OLLAMA_BASE_URL = _cfg("OLLAMA_BASE_URL", "http://localhost:11434/v1").rstrip("/")
OLLAMA_MODEL = _cfg("OLLAMA_MODEL", "qwen3.5:9b")
# Ollama 不校验密钥，但 OpenAI 兼容接口要求必填，占位值即可。
OLLAMA_API_KEY = _cfg("OLLAMA_API_KEY", "ollama")

if LLM_PROVIDER not in ("deepseek", "ollama"):
    # auto：配了云端 Key 就用云端，否则用本地 Ollama
    LLM_PROVIDER = "deepseek" if DEEPSEEK_API_KEY else "ollama"

if LLM_PROVIDER == "ollama":
    LLM_API_KEY = OLLAMA_API_KEY
    LLM_BASE_URL = OLLAMA_BASE_URL
    LLM_MODEL = OLLAMA_MODEL
    LLM_NEEDS_KEY = False        # 本地服务不需要密钥
    LLM_SUPPORTS_STRICT = False  # Ollama 不支持 strict 工具模式
    LLM_KEY_ENV = "OLLAMA_API_KEY"
    LLM_DISPLAY = "Ollama 本地模型"
else:
    LLM_API_KEY = DEEPSEEK_API_KEY
    LLM_BASE_URL = DEEPSEEK_BASE_URL
    LLM_MODEL = DEEPSEEK_MODEL
    LLM_NEEDS_KEY = True
    LLM_SUPPORTS_STRICT = True
    LLM_KEY_ENV = "DEEPSEEK_API_KEY"
    LLM_DISPLAY = "DeepSeek"

# strict 工具模式总开关：Ollama 强制关闭；DeepSeek 默认开启，可用 STRICT_TOOLS=0 关闭。
STRICT_TOOLS = LLM_SUPPORTS_STRICT and _cfg("STRICT_TOOLS", "1") != "0"

# ============================ 其他服务 ============================== #
AMAP_KEY = _cfg("AMAP_KEY")
# 3D 片头用的是高德「Web端(JS API)」类型，和上面那个「Web服务」类型不通用；
# 安全密钥（jscode）是 2.0 SDK 强制的第二把，缺它地图直接不初始化。
AMAP_JS_KEY = _cfg("AMAP_JS_KEY")
AMAP_JS_SECURITY = _cfg("AMAP_JS_SECURITY")

# ---- 硬性网络规则 ----
HTTP_TIMEOUT = 10          # 所有接口 10 秒超时
HTTP_RETRIES = 2           # 失败重试 2 次：1s -> 2s
# 天气是可选增强：查不到就按晴天规划，不值得让一次规划等 30 秒。
WEATHER_TIMEOUT = 6
WEATHER_RETRIES = 0
LLM_TIMEOUT = 90
LLM_RETRIES = 3            # LLM 重试 3 次：2s -> 4s -> 8s（服务端 5xx/限流较常见）
MAX_OUTPUT_TOKENS = int(_cfg("MAX_OUTPUT_TOKENS", "4096"))  # 多天行程 JSON 较长，2048 会被截断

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
    """返回缺失的 Key 名称列表；不抛异常，由上层决定如何提示。

    Ollama 本地模式不需要密钥，因此不会把大模型 Key 计入缺失项。
    """
    missing: list[str] = []
    if need_llm and LLM_NEEDS_KEY and not LLM_API_KEY:
        missing.append(LLM_KEY_ENV)
    if not AMAP_KEY:
        missing.append("AMAP_KEY")
    return missing


def map_js_ready() -> bool:
    """3D 片头要两把都齐才起得来：JS Key 缺了 SDK 报错，安全密钥缺了地图空白。

    这两把是可选功能，不进 require_keys——片头当前跑打包内置的 3D 场景，
    等真实高德瓦片接进来才读它们；缺了不影响规划本身。
    """
    return bool(AMAP_JS_KEY and AMAP_JS_SECURITY)
