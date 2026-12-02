"""大模型调用（OpenAI 兼容格式）：DeepSeek 云端 / 本地 Ollama 可切换。

- DeepSeek：strict 工具模式（/beta 端点），服务端拒绝结构化参数时自动降级重试。
- Ollama  ：本地 /v1 兼容端点，自动剥离 strict，不需要密钥。

后端由 config.LLM_PROVIDER 决定，取值 deepseek / ollama / auto（见 config.py）。
"""
from __future__ import annotations

import copy
import time
from typing import Any

import requests

from . import config


class LLMError(RuntimeError):
    """模型调用失败（网络 / 配额 / 密钥缺失 / 本地服务未启动）。"""


# strict 模式的真实生效情况：账号不支持时会被自动降级，预检脚本据此提示
STRICT_STATUS: dict[str, Any] = {"downgraded": False, "reason": ""}


def _has_strict(tools: list[dict[str, Any]] | None) -> bool:
    """判断当前 tools 里是否还带着 strict 字段。"""
    return any("strict" in (tool.get("function") or {}) for tool in (tools or []))


def _strip_strict(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """去掉 tools 里的 strict 字段：账号不支持或换本地 Ollama 时降级用。"""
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
    """返回 (assistant message, usage)。失败重试若干次，最终抛 LLMError。"""
    name = config.LLM_DISPLAY
    if config.LLM_NEEDS_KEY and not config.LLM_API_KEY:
        raise LLMError(f"{config.LLM_KEY_ENV} 未配置：请在项目根目录 .env 中填写后重试")

    url = f"{config.LLM_BASE_URL}/chat/completions"
    payload: dict[str, Any] = {
        "model": config.LLM_MODEL,
        "messages": messages,
        "temperature": temperature,  # 规划任务要稳
        "max_tokens": max_tokens or config.MAX_OUTPUT_TOKENS,
        "stream": False,
    }
    if tools:
        # Ollama 不支持 strict，直接剥掉；DeepSeek 保留 strict（strict 模式）
        payload["tools"] = tools if config.LLM_SUPPORTS_STRICT else _strip_strict(tools)
        payload["tool_choice"] = "auto"

    headers = {
        "Authorization": f"Bearer {config.LLM_API_KEY or 'ollama'}",
        "Content-Type": "application/json",
    }

    last_error: Exception | None = None
    for attempt in range(config.LLM_RETRIES + 1):
        try:
            resp = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=config.LLM_TIMEOUT,
            )
            # 结构化参数被服务端拒绝：首次就把 strict 去掉，再重试一次
            if resp.status_code == 400 and attempt == 0 and _has_strict(payload.get("tools")):
                STRICT_STATUS["downgraded"] = True
                STRICT_STATUS["reason"] = (resp.text or "")[:200]
                payload["tools"] = _strip_strict(payload["tools"])
                continue
            if resp.status_code == 400:
                raise LLMError(f"{name} 参数错误：{(resp.text or '')[:300]}")
            if resp.status_code in (401, 403):
                raise LLMError(f"{name} 鉴权失败，请检查密钥配置")
            if resp.status_code == 402:
                raise LLMError(f"{name} 账户余额不足，请充值后重试")
            if resp.status_code == 404:
                raise LLMError(
                    f"{name} 接口不存在（404）：请检查模型名 {config.LLM_MODEL} "
                    f"与地址 {config.LLM_BASE_URL}"
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                # 服务端抖动/限流：指数退避重试，别把外部故障算成规划失败
                last_error = LLMError(f"{name} 服务端暂时不可用（HTTP {resp.status_code}）")
                if attempt < config.LLM_RETRIES:
                    time.sleep(2 ** (attempt + 1))
                    continue
                raise last_error
            resp.raise_for_status()
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                raise LLMError(f"{name} 返回内容为空")
            return choices[0].get("message") or {}, {
                **(data.get("usage") or {}),
                "finish_reason": choices[0].get("finish_reason") or "",
            }
        except LLMError:
            raise
        except requests.exceptions.ConnectionError as exc:
            # 本地 Ollama 没启动时最常见的就是这个
            last_error = LLMError(
                f"无法连接 {name}（{config.LLM_BASE_URL}）：请确认服务已启动、端口未被占用"
            )
            if attempt < config.LLM_RETRIES:
                time.sleep(2 ** (attempt + 1))
                continue
            raise last_error from exc
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < config.LLM_RETRIES:
                time.sleep(2 ** (attempt + 1))
    raise LLMError(f"{name} 调用失败：{last_error}")
