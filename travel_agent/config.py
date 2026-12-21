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


DEEPSEEK_API_KEY = _cfg("DEEPSEEK_API_KEY")
AMAP_KEY = _cfg("AMAP_KEY")
# 3D 片头用的是高德「Web端(JS API)」类型，和上面那个「Web服务」类型不通用；
# 安全密钥（jscode）是 2.0 SDK 强制的第二把，缺它地图直接不初始化。
AMAP_JS_KEY = _cfg("AMAP_JS_KEY")
AMAP_JS_SECURITY = _cfg("AMAP_JS_SECURITY")
DEEPSEEK_BASE_URL = _cfg("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
# 注意：deepseek-chat / deepseek-reasoner 已于 2026-07-24 弃用。
# 现在用 deepseek-v4-flash（对应旧的 deepseek-chat，快而省）或 deepseek-v4-pro（增强版）。
DEEPSEEK_MODEL = _cfg("DEEPSEEK_MODEL", "deepseek-v4-flash")
# V4 系列默认开启「思考模式」；本项目是多轮工具调用，一旦开启思考，就必须把模型
# 每一轮的 reasoning_content 原样回传，否则接口直接报 400。默认关闭。
# 需要更强推理时设 DEEPSEEK_THINKING=1（注意：开启后需自行处理 reasoning_content 回传）。
DEEPSEEK_THINKING = _cfg("DEEPSEEK_THINKING", "0").strip().lower() not in ("0", "false", "no", "")
# strict 工具模式；置 0 可关闭（兼容不支持 strict 的账号）
STRICT_TOOLS = _cfg("STRICT_TOOLS", "1") != "0"

# ---- 智谱 GLM（OpenAI 兼容端点）----
ZHIPU_API_KEY = _cfg("ZHIPU_API_KEY")
ZHIPU_BASE_URL = _cfg("ZHIPU_BASE_URL", "https://open.bigmodel.cn/api/paas/v4").rstrip("/")
ZHIPU_MODEL = _cfg("ZHIPU_MODEL", "glm-5.3")
# GLM-5 系列「始终思考」，关不掉，只能限档：low / high / max。
# 实测默认档一次 2 天行程要 27 秒还把输出额度全吃光，low 档 7 秒出完整行程。
ZHIPU_REASONING = _cfg("ZHIPU_REASONING", "low").strip().lower()

# ---- 大模型后端切换：云端 DeepSeek / 智谱 GLM / 本机 Ollama ----
# LLM_PROVIDER：deepseek / zhipu（别名 glm）/ ollama；auto=默认，
# 按「配了哪家 Key」自动选，都没有就落到本机 Ollama。
# 切换后其余模块无需改动：下面会把 DEEPSEEK_* 变量重定向到实际选中的后端。
LLM_PROVIDER = _cfg("LLM_PROVIDER", "auto").strip().lower()
if LLM_PROVIDER in ("glm", "zhipuai", "bigmodel"):
    LLM_PROVIDER = "zhipu"
if LLM_PROVIDER not in ("deepseek", "zhipu", "ollama"):
    LLM_PROVIDER = "deepseek" if DEEPSEEK_API_KEY else ("zhipu" if ZHIPU_API_KEY else "ollama")

OLLAMA_BASE_URL = _cfg("OLLAMA_BASE_URL", "http://localhost:11434/v1").rstrip("/")
OLLAMA_MODEL = _cfg("OLLAMA_MODEL", "qwen3.5:9b")

if LLM_PROVIDER == "ollama":
    # 本机 Ollama 的 OpenAI 兼容端点：密钥只是占位值，保证请求头非空即可。
    DEEPSEEK_API_KEY = _cfg("OLLAMA_API_KEY", "ollama")
    DEEPSEEK_BASE_URL = OLLAMA_BASE_URL
    DEEPSEEK_MODEL = OLLAMA_MODEL
    STRICT_TOOLS = False        # 本机模型不认 strict 工具模式，直接关掉
    DEEPSEEK_THINKING = False   # 不发 DeepSeek 专有的 thinking 字段
elif LLM_PROVIDER == "zhipu":
    # 智谱走 OpenAI 兼容端点，工具调用实测可用；strict 未验证，先按关闭处理。
    DEEPSEEK_API_KEY = ZHIPU_API_KEY
    DEEPSEEK_BASE_URL = ZHIPU_BASE_URL
    DEEPSEEK_MODEL = ZHIPU_MODEL
    STRICT_TOOLS = False
    DEEPSEEK_THINKING = False   # GLM 用 reasoning_effort 限档，不发 DeepSeek 的 thinking 字段

# ---- 硬性网络规则 ----
HTTP_TIMEOUT = 10          # 所有接口 10 秒超时
HTTP_RETRIES = 2           # 失败重试 2 次：1s -> 2s
# 天气是可选增强：查不到就按晴天规划，不值得让一次规划等 30 秒。
WEATHER_TIMEOUT = 6
WEATHER_RETRIES = 0
# 云端保持短超时快速失败；本机 Ollama 上 9B 模型首次生成长大纲/行程可能要 5-15 分钟，
# 单独放宽（可用环境变量 OLLAMA_TIMEOUT 覆盖，默认 1800 秒）。本地服务几乎不会抖动，
# 重试只留 1 次，避免一次超时干等四轮。
OLLAMA_TIMEOUT = int(_cfg("OLLAMA_TIMEOUT", "1800"))
OLLAMA_THINKING = _cfg("OLLAMA_THINKING", "0").strip().lower() in ("1", "true", "yes")
if LLM_PROVIDER == "ollama":
    LLM_TIMEOUT = OLLAMA_TIMEOUT
    LLM_RETRIES = int(_cfg("OLLAMA_RETRIES", "1"))
else:
    LLM_TIMEOUT = int(_cfg("LLM_TIMEOUT", "90"))
    LLM_RETRIES = 3        # 云端重试 3 次：2s -> 4s -> 8s（服务端 5xx/限流较常见）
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
    """返回缺失的 Key 名称列表；不抛异常，由上层决定如何提示。"""
    missing: list[str] = []
    if need_llm and not DEEPSEEK_API_KEY:
        missing.append("DEEPSEEK_API_KEY")
    if not AMAP_KEY:
        missing.append("AMAP_KEY")
    return missing


# 界面和报错里显示的后端名：一处定义，避免各处硬编码「DeepSeek」
LLM_LABEL = {"zhipu": "智谱 GLM", "ollama": "本机 Ollama"}.get(LLM_PROVIDER, "DeepSeek")


def map_js_ready() -> bool:
    """3D 片头要两把都齐才起得来：JS Key 缺了 SDK 报错，安全密钥缺了地图空白。

    这两把是可选功能，不进 require_keys——片头当前跑打包内置的 3D 场景，
    等真实高德瓦片接进来才读它们；缺了不影响规划本身。
    """
    return bool(AMAP_JS_KEY and AMAP_JS_SECURITY)
