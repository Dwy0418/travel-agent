"""智谱 GLM 接口调用与重试。"""

from __future__ import annotations

import copy
import time
from typing import Any

import requests

from . import config, http_clients


class LLMError(RuntimeError):
    """连接、鉴权、额度或响应格式异常。"""


class LLMUnavailable(LLMError):
    """服务暂不可用或未返回有效消息，规划器可改用已查到的地图候选。"""


def _usable_message(message: Any) -> bool:
    """接受文字回复，也接受正文为空的工具调用。"""
    if not isinstance(message, dict):
        return False
    calls = message.get("tool_calls")
    if not calls:
        text = message.get("content")
        return isinstance(text, str) and bool(text.strip())
    if not isinstance(calls, list):
        return False
    for call in calls:
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict) or not isinstance(function.get("name"), str):
            return False
        if not function["name"].strip() or not isinstance(function.get("arguments"), (str, dict)):
            return False
    return True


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
            resp = http_clients.post(base_url.rstrip("/") + "/chat/completions", json=payload,
                                 timeout=(8, config.LLM_TIMEOUT), allow_redirects=False,
                                 headers=headers)
        except requests.Timeout:
            # 一次读超时已耗尽本轮等待时间，直接交给规划器处理。
            raise LLMUnavailable(f"{label}请求超时。") from None
        except (requests.exceptions.InvalidURL, requests.exceptions.InvalidHeader,
                requests.exceptions.InvalidJSONError, requests.exceptions.InvalidSchema,
                requests.exceptions.MissingSchema):
            raise LLMError(f"{label}请求参数无效，请检查配置。") from None
        except requests.RequestException:
            # 读取响应体超时也可能由 requests 包装为 ConnectionError。
            raise LLMUnavailable(f"{label}网络不可用，请检查连接。") from None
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
            if code == 408:
                raise LLMUnavailable(f"{label}请求超时。")
            if code == 429:
                failure = f"{label}请求受限或额度用尽。"
            elif code >= 500:
                failure = f"{label}服务暂时不可用。"
            elif code != 200 or err:
                raise LLMError(f"{label}请求未被接受（HTTP {code}），请核对模型名称和权限。")
            else:
                choices = data.get("choices")
                first = choices[0] if isinstance(choices, list) and choices else None
                if not isinstance(first, dict) or not _usable_message(first.get("message")):
                    raise LLMUnavailable(f"{label}没有返回可用内容，请重试。")
                usage = data.get("usage")
                return first["message"], {
                    **(usage if isinstance(usage, dict) else {}),
                    "provider": provider,
                    "provider_label": label,
                    "finish_reason": first.get("finish_reason", ""),
                }
        if attempt < config.LLM_RETRIES:
            time.sleep(2**attempt)
    raise LLMUnavailable(failure)
