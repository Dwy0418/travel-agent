"""DeepSeek 官方 API 调用（OpenAI 兼容格式），开启 strict 工具模式。

【关键修复】
1. strict 工具模式必须显式设置 parallel_tool_calls=false（OpenAI/DeepSeek 规范要求），
   否则 API 会返回 400 错误："Missing parameter: parallel_tool_calls is required when strict mode is enabled"，
   导致所有工具调用失败、Agent永远无法完成规划。
2. 端点从 /beta 改为主端点（strict模式已在正式版支持，beta端点已废弃）。
3. 增加 session 连接复用、更稳的重试逻辑、超时放宽。
4. strict 模式不支持时优雅降级为普通模式。
"""
from __future__ import annotations

import copy
import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import config


class LLMError(RuntimeError):
    """模型调用失败（网络 / 配额 / Key 缺失）。"""


# strict 模式的真实生效情况：账号不支持时会被自动降级，预检脚本据此提示
STRICT_STATUS: dict[str, Any] = {"downgraded": False, "reason": ""}

# 全局复用 Session，开启连接池与 HTTP 层重试（只对连接超时/5xx生效，不覆盖业务重试）
_session: requests.Session | None = None


def _get_session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        retry = Retry(
            total=config.HTTP_RETRIES,
            connect=config.HTTP_RETRIES,
            read=0,  # 读超时不自动重试，避免重复发送大请求
            backoff_factor=1,
            status_forcelist=(500, 502, 503, 504, 429),
            allowed_methods=frozenset(["POST", "GET"]),
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=8)
        _session.mount("https://", adapter)
        _session.mount("http://", adapter)
    return _session


def _strip_strict(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """账号不支持 strict 时自动降级为普通 tools 模式（移除 strict 字段）。"""
    cloned = copy.deepcopy(tools)
    for tool in cloned:
        tool.get("function", {}).pop("strict", None)
    return cloned


def chat(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.2,
    max_tokens: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """返回 (assistant message, usage)。失败重试，最终抛 LLMError。"""
    if not config.DEEPSEEK_API_KEY:
        raise LLMError("DEEPSEEK_API_KEY 未配置：请在项目根目录 .env 或 Streamlit Secrets 中填写后重试")

    url = f"{config.DEEPSEEK_BASE_URL}/chat/completions"
    payload: dict[str, Any] = {
        "model": config.DEEPSEEK_MODEL,
        "messages": messages,
        "temperature": temperature,  # 规划任务要稳，0.2 减少幻觉
        "max_tokens": max_tokens or config.MAX_OUTPUT_TOKENS,
        "stream": False,
    }

    use_strict = config.STRICT_TOOLS
    tools_to_send = tools

    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
        # ========== 关键修复：strict 模式必须设置 parallel_tool_calls=false ==========
        # DeepSeek/OpenAI 规范：开启任何一个 function 的 strict=true 时，
        # 必须显式声明 parallel_tool_calls=false，否则直接 400 报错。
        if use_strict:
            payload["parallel_tool_calls"] = False
        else:
            payload["parallel_tool_calls"] = True

    last_error: Exception | None = None
    session = _get_session()

    for attempt in range(config.LLM_RETRIES + 1):
        try:
            resp = session.post(
                url,
                json=payload,
                headers={
                    "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                timeout=(10, config.LLM_TIMEOUT),  # (连接超时, 读取超时)
            )

            # strict 模式不支持时自动降级（只在第一次尝试时触发）
            if resp.status_code == 400 and attempt == 0 and tools and use_strict:
                detail = resp.text or ""
                if ("strict" in detail.lower()) or ("parallel_tool_calls" in detail.lower()):
                    STRICT_STATUS["downgraded"] = True
                    STRICT_STATUS["reason"] = detail[:300]
                    use_strict = False
                    payload["tools"] = _strip_strict(tools or [])
                    payload["parallel_tool_calls"] = True
                    tools_to_send = payload["tools"]
                    time.sleep(1)
                    continue
                raise LLMError(f"DeepSeek 参数错误：{detail[:500]}")

            if resp.status_code in (401, 403):
                raise LLMError("DeepSeek 鉴权失败，请检查 DEEPSEEK_API_KEY 是否正确")
            if resp.status_code == 402:
                raise LLMError("DeepSeek 账户余额不足，请充值后重试")
            if resp.status_code == 429:
                last_error = LLMError("DeepSeek 请求过于频繁，已重试多次仍被限流，请稍后再试")
                if attempt < config.LLM_RETRIES:
                    time.sleep(2 ** (attempt + 2))  # 4s -> 8s -> 16s
                    continue
                raise last_error
            if resp.status_code >= 500:
                last_error = LLMError(f"DeepSeek 服务端暂时不可用（HTTP {resp.status_code}）")
                if attempt < config.LLM_RETRIES:
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise last_error

            resp.raise_for_status()
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                raise LLMError("DeepSeek 返回内容为空，请重试")

            message = choices[0].get("message") or {}
            finish_reason = choices[0].get("finish_reason") or ""

            # 如果因为输出截断，自动把 max_tokens 加倍重试一次
            if finish_reason == "length" and attempt == 0 and max_tokens is None:
                payload["max_tokens"] = min(payload["max_tokens"] * 2, 16384)
                time.sleep(1)
                continue

            return message, {
                **(data.get("usage") or {}),
                "finish_reason": finish_reason,
            }

        except LLMError:
            raise
        except requests.exceptions.Timeout:
            last_error = LLMError(f"DeepSeek 调用超时（超过 {config.LLM_TIMEOUT} 秒）")
            if attempt < config.LLM_RETRIES:
                time.sleep(2 ** (attempt + 1))
                continue
        except requests.exceptions.ConnectionError as exc:
            last_error = LLMError(f"网络连接失败：{str(exc)[:200]}")
            if attempt < config.LLM_RETRIES:
                time.sleep(2 ** (attempt + 1))
                continue
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < config.LLM_RETRIES:
                time.sleep(2 ** (attempt + 1))
                continue

    raise LLMError(f"DeepSeek 调用失败：{last_error}")
