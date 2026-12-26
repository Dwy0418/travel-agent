"""智谱 GLM 接口调用与重试。"""

from __future__ import annotations

import copy
import time
from typing import Any

import requests

from . import config


class LLMError(RuntimeError):
    """连接、鉴权、额度或响应格式异常。"""


def chat(
    messages: list[dict[str, Any]],
    tools=None,
    temperature=0.2,
    max_tokens=None,
    *,
    json_mode=False,
):
    candidates = config.llm_candidates()
    if not candidates:
        raise LLMError("请配置智谱模型 Key（ZHIPU_API_KEY）。")
    provider, label, key, base_url = candidates[0]
    model = config.ZHIPU_MODEL
    payload = dict(model=model, messages=messages, temperature=temperature,
                   stream=False, max_tokens=max_tokens or config.MAX_OUTPUT_TOKENS)
    if model.lower().startswith("glm-5"):
        payload["reasoning_effort"] = config.ZHIPU_REASONING
    if tools:
        functions = copy.deepcopy(tools)
        for obj in functions:
            obj.get("function", {}).pop("strict", None)
        payload.update(tools=functions, tool_choice="auto")
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    failure = f"{label}服务暂时不可用，请稍后重试。"
    for attempt in range(config.LLM_RETRIES + 1):
        try:
            headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
            resp = requests.post(base_url.rstrip("/") + "/chat/completions", json=payload,
                                 timeout=(8, config.LLM_TIMEOUT), allow_redirects=False,
                                 headers=headers)
        except requests.RequestException:
            failure = f"{label}请求超时或网络不可用，请检查连接后重试。"
        else:
            code = resp.status_code
            try:
                data = resp.json()
            except ValueError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            err = data.get("error")
            if code in (401, 403):
                raise LLMError(f"{label}鉴权失败，请检查密钥和模型权限。")
            if code == 402:
                raise LLMError(f"{label}可用额度不足。")
            if code == 429:
                failure = f"{label}请求受限或额度用尽。"
            elif code >= 500:
                failure = f"{label}服务暂时不可用。"
            elif code != 200 or err:
                raise LLMError(f"{label}请求未被接受（HTTP {code}），请核对模型名称和权限。")
            else:
                choices = data.get("choices")
                first = choices[0] if isinstance(choices, list) and choices else None
                if not isinstance(first, dict) or not isinstance(first.get("message"), dict):
                    raise LLMError(f"{label}没有返回可用内容，请重试。")
                usage = data.get("usage")
                return first["message"], {
                    **(usage if isinstance(usage, dict) else {}),
                    "provider": provider,
                    "provider_label": label,
                    "finish_reason": first.get("finish_reason", ""),
                }
        if attempt < config.LLM_RETRIES:
            time.sleep(2**attempt)
    raise LLMError(failure)
