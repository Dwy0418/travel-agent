"""智谱标准 API。请求失败时只展示可操作的错误，不记录响应正文或认证信息。"""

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
    if not config.ZHIPU_API_KEY:
        raise LLMError("未配置智谱密钥，请用本机启动器连接智谱。")
    payload = dict(
        model=config.ZHIPU_MODEL,
        messages=messages,
        temperature=temperature,
        stream=False,
        max_tokens=max_tokens or config.MAX_OUTPUT_TOKENS,
    )
    if config.ZHIPU_MODEL.lower().startswith("glm-5"):
        payload["reasoning_effort"] = config.ZHIPU_REASONING
    if tools:
        functions = copy.deepcopy(tools)
        for obj in functions:
            obj.get("function", {}).pop("strict", None)
        payload.update(tools=functions, tool_choice="auto")
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    failure = "智谱服务暂时不可用，请稍后重试。"
    for attempt in range(config.LLM_RETRIES + 1):
        try:
            resp = requests.post(
                config.ZHIPU_BASE_URL + "/chat/completions",
                json=payload,
                timeout=(8, config.LLM_TIMEOUT),
                allow_redirects=False,
                headers={
                    "Authorization": "Bearer " + config.ZHIPU_API_KEY,
                    "Content-Type": "application/json",
                },
            )
        except requests.RequestException:
            failure = "智谱请求超时或网络不可用，请检查连接后重试。"
        else:
            code = resp.status_code
            try:
                data = resp.json()
            except ValueError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            err = data.get("error")
            number = str(err.get("code", "")) if isinstance(err, dict) else ""
            if code == 402 or number == "1113":
                raise LLMError("智谱可用额度不足，请检查账户。")
            if code in (401, 403):
                raise LLMError("智谱鉴权失败，请检查本地密钥和模型权限。")
            if code == 429:
                failure = "智谱请求过于频繁，请稍后重试。"
            elif code >= 500:
                failure = "智谱服务暂时不可用，请稍后重试。"
            elif code != 200 or err:
                raise LLMError(
                    f"智谱请求未被接受（HTTP {code}），请核对模型名称和权限。"
                )
            else:
                choices = data.get("choices")
                first = choices[0] if isinstance(choices, list) and choices else None
                if not isinstance(first, dict) or not isinstance(
                    first.get("message"), dict
                ):
                    raise LLMError("智谱没有返回可用内容，请重试。")
                usage = data.get("usage")
                return first["message"], {
                    **(usage if isinstance(usage, dict) else {}),
                    "finish_reason": first.get("finish_reason", ""),
                }
        if attempt < config.LLM_RETRIES:
            time.sleep(2**attempt)
    raise LLMError(failure)
