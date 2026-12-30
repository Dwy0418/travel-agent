"""语音输入：把一段录音转成文字，填进「旅行想法」。

两条路，按可用性降级，页面上会写明当前用的是哪条：

1. 智谱 GLM-ASR（glm-asr-2512）：识别质量最好，但要消耗账户额度。
   账户没有可用资源包时会返回 1113，这里直接判定为不可用，不重试。
2. 本地 Vosk 小模型：完全离线、零成本，识别质量一般（方言和长句容易串字），
   适合校园网 / 断网 / 没有额度的场景。模型放在 ~/.travel-agent/models，
   构建命令见 README 的「语音输入」一节。

两条都不可用时不伪造结果，明确返回失败原因。
"""
from __future__ import annotations

import io
import json
import os
import threading
import wave
from array import array
from pathlib import Path
from typing import Any

import requests

from . import config

VOSK_DIR = Path(os.environ.get("TRAVEL_AGENT_MODELS") or (Path.home() / ".travel-agent" / "models"))
VOSK_MODEL = "vosk-model-small-cn-0.22"
ASR_URL = "https://open.bigmodel.cn/api/paas/v4/audio/transcriptions"
ASR_MODEL = "glm-asr-2512"
ASR_MAX_BYTES = 25 * 1024 * 1024
ASR_MAX_SECONDS = 30
TARGET_RATE = 16000

_vosk_lock = threading.Lock()
_vosk_model: Any = None
_vosk_failed = False
#: 云端一旦明确不可用（没额度 / Key 失效），本次进程内不再每次都等它超时
_cloud_off = ""


def _pcm(data: bytes) -> tuple[bytes, int] | None:
    """解成单声道 16bit PCM 原采样率；Vosk 的识别器接受任意采样率，不必重采样。"""
    try:
        with wave.open(io.BytesIO(data)) as source:
            if source.getsampwidth() != 2:
                return None
            channels, rate = source.getnchannels(), source.getframerate()
            raw = source.readframes(source.getnframes())
    except (wave.Error, EOFError):
        return None
    if channels > 1:
        # 双声道取左声道就够用了，避免逐样本混合把 30 秒音频拖成几秒 CPU
        samples = array("h")
        samples.frombytes(raw[: len(raw) - (len(raw) % (2 * channels))])
        raw = samples[0::channels].tobytes()
    return raw, rate or TARGET_RATE


def _duration(data: bytes) -> float:
    try:
        with wave.open(io.BytesIO(data)) as source:
            return source.getnframes() / float(source.getframerate() or 1)
    except (wave.Error, EOFError):
        return 0.0


def _zhipu(data: bytes) -> dict[str, Any]:
    global _cloud_off
    key = config.ZHIPU_API_KEY
    if not key:
        return {"success": False, "error": "没有配置智谱 Key"}
    if _cloud_off:
        return {"success": False, "error": f"智谱语音识别已跳过：{_cloud_off}", "disabled": True}
    try:
        response = requests.post(
            ASR_URL,
            headers={"Authorization": f"Bearer {key}"},
            data={"model": ASR_MODEL, "stream": "false"},
            files={"file": ("voice.wav", data, "audio/wav")},
            timeout=45,
        )
        payload = response.json() if response.content else {}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"智谱语音识别请求失败（{type(exc).__name__}）"}
    if response.status_code == 200 and isinstance(payload, dict):
        text = str(payload.get("text") or "").strip()
        if text:
            return {"success": True, "text": text, "provider": "glm-asr"}
        return {"success": False, "error": "没有识别到语音内容"}
    error = payload.get("error") if isinstance(payload, dict) else {}
    message = str((error or {}).get("message") or response.text or "")[:120]
    code = str((error or {}).get("code") or "")
    if code == "1113" or "余额" in message or "资源包" in message:
        # 账户没有可用额度：记住这条，后面直接走本地模型，不再干等 15 秒
        _cloud_off = message or "余额不足"
    return {"success": False, "error": f"智谱语音识别不可用：{message or response.status_code}", "disabled": True}


def _vosk_model_ready() -> Any:
    global _vosk_model, _vosk_failed
    if _vosk_model is not None or _vosk_failed:
        return _vosk_model
    path = VOSK_DIR / VOSK_MODEL
    if not path.is_dir():
        _vosk_failed = True
        return None
    with _vosk_lock:
        if _vosk_model is None and not _vosk_failed:
            try:
                from vosk import Model, SetLogLevel

                SetLogLevel(-1)
                _vosk_model = Model(str(path))
            except Exception:  # noqa: BLE001 - 缺依赖或模型坏了都当作不可用
                _vosk_failed = True
    return _vosk_model


def _vosk(data: bytes) -> dict[str, Any]:
    model = _vosk_model_ready()
    if model is None:
        return {"success": False, "error": "本机没有安装离线语音模型"}
    decoded = _pcm(data)
    if not decoded:
        return {"success": False, "error": "录音格式不支持（需要 16bit WAV）"}
    pcm, rate = decoded
    try:
        from vosk import KaldiRecognizer

        recogniser = KaldiRecognizer(model, rate)
        chunks = []
        step = 8000
        for start in range(0, len(pcm), step):
            if recogniser.AcceptWaveform(pcm[start:start + step]):
                chunks.append(json.loads(recogniser.Result()).get("text", ""))
        chunks.append(json.loads(recogniser.FinalResult()).get("text", ""))
        text = "".join(chunks).replace(" ", "").strip()
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"离线识别失败（{type(exc).__name__}）"}
    if not text:
        return {"success": False, "error": "没有识别到语音内容，换个安静点的地方再说一次"}
    return {"success": True, "text": text, "provider": "vosk"}


def status() -> dict[str, Any]:
    """页面上要显示「现在能用哪条路」，别让用户点了才发现不可用。"""
    return {
        "cloud": bool(config.ZHIPU_API_KEY),
        "offline": (VOSK_DIR / VOSK_MODEL).is_dir(),
    }


def transcribe(data: bytes) -> dict[str, Any]:
    """录音 → 文字。云端优先，不可用则退回本地离线模型。"""
    if not data:
        return {"success": False, "error": "没有收到录音"}
    if len(data) > ASR_MAX_BYTES:
        return {"success": False, "error": "录音太大（上限 25MB）"}
    seconds = _duration(data)
    if seconds > ASR_MAX_SECONDS + 1:
        return {"success": False, "error": f"录音 {seconds:.0f} 秒，超过 {ASR_MAX_SECONDS} 秒上限，请分两句说"}
    errors = []
    if config.ZHIPU_API_KEY:
        result = _zhipu(data)
        if result.get("success"):
            result["seconds"] = round(seconds, 1)
            return result
        errors.append(str(result.get("error") or ""))
    result = _vosk(data)
    if result.get("success"):
        result["seconds"] = round(seconds, 1)
        return result
    errors.append(str(result.get("error") or ""))
    return {"success": False, "error": "；".join(part for part in errors if part) or "语音识别不可用"}
