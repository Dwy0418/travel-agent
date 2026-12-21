"""DeepSeek 官方 API 调用（OpenAI 兼容格式），开启 strict 工具模式。"""
from __future__ import annotations

import copy
import time
from typing import Any

import requests

from . import config


class LLMError(RuntimeError):
    """模型调用失败（网络 / 配额 / Key 缺失）。"""


# strict 模式的真实生效情况：账号不支持时会被自动降级，预检脚本据此提示
STRICT_STATUS: dict[str, Any] = {"downgraded": False, "reason": ""}


def _backend() -> str:
    """当前实际使用的后端名，仅用于拼提示信息。"""
    return config.LLM_LABEL


def _strip_strict(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """账号不支持 strict 时自动降级为普通 tools 模式。"""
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
    """返回 (assistant message, usage)。失败重试 2 次，最终抛 LLMError。"""
    if config.LLM_PROVIDER == "deepseek" and not config.DEEPSEEK_API_KEY:
        raise LLMError("DEEPSEEK_API_KEY 未配置：请在项目根目录 .env 中填写后重试")

    url = f"{config.DEEPSEEK_BASE_URL}/chat/completions"
    payload: dict[str, Any] = {
        "model": config.DEEPSEEK_MODEL,
        "messages": messages,
        "temperature": temperature,  # 规划任务要稳
        "max_tokens": max_tokens or config.MAX_OUTPUT_TOKENS,
        "stream": False,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    # DeepSeek V4 默认开启思考模式，而本 Agent 是多轮工具调用：开启思考后每一轮都必须
    # 把 reasoning_content 原样回传，否则接口返回 400。默认关闭（config.DEEPSEEK_THINKING）。
    # 本机 Ollama 后端不发这个 DeepSeek 专有字段。
    if config.LLM_PROVIDER == "deepseek" and not config.DEEPSEEK_THINKING:
        payload["thinking"] = {"type": "disabled"}

    # 智谱 GLM-5 系列「始终思考」，关不掉，只能限档 low/high/max。默认档一次 2 天行程
    # 要 27 秒且把输出额度全烧在思维链上（返回空正文）；low 档实测 7 秒出完整行程。
    if config.LLM_PROVIDER == "zhipu":
        payload["reasoning_effort"] = config.ZHIPU_REASONING

    # 本机 Ollama + Qwen3 系列默认开启思考（thinking），9B 模型会先长篇推理再给结果，
    # 生成多天行程 JSON 时可能多花几分钟并挤占输出额度。默认经模板参数关闭，
    # 需要思考时在 .env 设 OLLAMA_THINKING=1。Ollama OpenAI 兼容端点会把该参数透传给模型模板。
    if config.LLM_PROVIDER == "ollama" and not config.OLLAMA_THINKING:
        # Qwen3/3.5 系默认开启思考，9B 模型会长篇推理再作答（实测可慢一个数量级，
        # 甚至耗尽输出额度返回空内容）。在 Ollama 的 /v1/chat/completions 上，
        # reasoning_effort="none" 是实测生效的开关（单独 think:false 会被静默忽略，
        # 见 ollama#14820）；chat_template_kwargs 在新版本透传给模板，两者一起发做双保险。
        payload["reasoning_effort"] = "none"
        payload["chat_template_kwargs"] = {"enable_thinking": False}

    last_error: Exception | None = None
    for attempt in range(config.LLM_RETRIES + 1):
        try:
            resp = requests.post(
                url,
                json=payload,
                headers={
                    "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
                    "Content-Type": "application/json",
                },
                timeout=config.LLM_TIMEOUT,
            )
            if resp.status_code == 400 and attempt == 0 and "tools" in payload:
                detail = resp.text or ""
                if "strict" in detail and config.STRICT_TOOLS:
                    payload["tools"] = _strip_strict(tools or [])
                    STRICT_STATUS["downgraded"] = True
                    STRICT_STATUS["reason"] = detail[:200]
                    continue
                raise LLMError(f"{_backend()} 参数错误：{detail[:300]}")
            if resp.status_code in (401, 403):
                raise LLMError(f"{_backend()} 鉴权失败，请检查密钥配置")
            if resp.status_code == 402:
                raise LLMError(f"{_backend()} 账户余额不足，请充值后重试")
            if resp.status_code == 429 or resp.status_code >= 500:
                # 服务端抖动/限流：指数退避重试，别把外部故障算成规划失败
                last_error = LLMError(f"{_backend()} 服务端暂时不可用（HTTP {resp.status_code}）")
                if attempt < config.LLM_RETRIES:
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise last_error
            resp.raise_for_status()
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                raise LLMError(f"{_backend()} 返回内容为空")
            return choices[0].get("message") or {}, {
                **(data.get("usage") or {}),
                "finish_reason": choices[0].get("finish_reason") or "",
            }
        except LLMError:
            raise
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < config.LLM_RETRIES:
                time.sleep(2 ** (attempt + 1))
    raise LLMError(f"{_backend()} 调用失败：{last_error}")
