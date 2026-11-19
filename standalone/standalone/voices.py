"""本地音色注册表 + 百炼参考音频复刻（voice-enrollment）。

单用户本地运行，不需要账号 / 计费 / 清理：

* 参考音频按 ``sha256`` 内容寻址，同一段音频只创建一次；
* 创建结果写入 ``<data_dir>/voices.json``，重启后仍可复用；
* 上游密钥只从「模型配置」读取，不落盘到音色表。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from . import paths  # noqa: F401  # 必须在导入 app.* 之前执行
from .bookgen.base import ProviderError

from app.services.store import atomic_write_json

logger = logging.getLogger(__name__)

#: 标准试音文本，与 server ``voice_preview.PREVIEW_TEXT`` 保持一致。
PREVIEW_TEXT = "你好，很高兴认识你。希望我的声音，能陪你读完这个温暖的故事。"

VOICES_FILE = "voices.json"
MAX_SAMPLE_BYTES = 10 * 1024 * 1024
DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com"
CUSTOMIZATION_PATH = "/api/v1/services/audio/tts/customization"
DEFAULT_TARGET_MODEL = "qwen-audio-3.1-tts-flash"
DEFAULT_TIMEOUT = 120.0

ENROLLMENT_MODEL = "voice-enrollment"
POLL_ATTEMPTS = 60
POLL_INTERVAL = 0.5

_sleep = time.sleep
_LOCK = threading.RLock()


# --------------------------------------------------------------------------- 工具


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _mime_of(sample: bytes) -> str:
    """按文件头判断参考音频格式，识别不出时按 wav 声明。"""
    if sample[:4] == b"RIFF" and sample[8:12] == b"WAVE":
        return "audio/wav"
    if sample[:3] == b"ID3" or sample[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if sample[4:8] == b"ftyp":
        return "audio/mp4"
    return "audio/wav"


def decode_sample(raw: str) -> bytes:
    """解析参考音频 Base64，兼容 ``data:audio/...;base64,`` 前缀。"""
    if not isinstance(raw, str):
        raise ProviderError("参考音频必须为 Base64 字符串")
    text = raw.strip()
    if not text:
        raise ProviderError("参考音频不能为空")

    if text[:5].lower() == "data:":
        header, separator, payload = text.partition(",")
        if not separator or "base64" not in header.lower():
            raise ProviderError("参考音频 data URL 格式错误，仅支持 Base64 编码")
        text = payload.strip()

    compact = "".join(text.split())
    if not compact:
        raise ProviderError("参考音频 Base64 内容为空")

    limit = MAX_SAMPLE_BYTES
    # 先按编码长度粗筛，避免超限数据被完整解码占用内存。
    if len(compact) > limit * 4 // 3 + 8:
        raise ProviderError(f"参考音频超过 {limit // (1024 * 1024)}MB 限制")
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ProviderError("参考音频 Base64 解码失败，请检查音频数据") from exc
    if not data:
        raise ProviderError("参考音频解码后为空")
    if len(data) > limit:
        raise ProviderError(f"参考音频超过 {limit // (1024 * 1024)}MB 限制")
    return data


def customization_url(base_url: str) -> str:
    """把用户填写的 base/ws 地址归一化成音色复刻 HTTP 接口。"""
    raw = str(base_url or "").strip()
    if not raw:
        return DEFAULT_BASE_URL + CUSTOMIZATION_PATH
    if raw.startswith("wss://"):
        raw = "https://" + raw[len("wss://") :]
    elif raw.startswith("ws://"):
        raw = "http://" + raw[len("ws://") :]
    elif not raw.startswith(("http://", "https://")):
        raw = "https://" + raw

    raw = raw.rstrip("/")
    if raw.endswith(CUSTOMIZATION_PATH):
        return raw

    parts = urlsplit(raw)
    if not parts.netloc:
        raise ProviderError("语音服务地址格式不正确，请检查「模型配置」")
    return urlunsplit((parts.scheme, parts.netloc, CUSTOMIZATION_PATH, "", ""))


# --------------------------------------------------------------------------- 注册表


def _registry_path(data_dir: Path) -> Path:
    return Path(data_dir) / VOICES_FILE


def _read_registry(data_dir: Path) -> dict[str, Any]:
    path = _registry_path(data_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        logger.warning("音色注册表损坏，按空表处理：%s", path, exc_info=True)
        return {}
    return data if isinstance(data, dict) else {}


def _write_registry(data_dir: Path, data: dict[str, Any]) -> None:
    atomic_write_json(_registry_path(Path(data_dir)), data)


def is_known(data_dir: Path | None, voice_id: str) -> bool:
    """``voice_id`` 是否为本地复刻过的真实百炼音色。"""
    key = str(voice_id or "").strip()
    if not key or data_dir is None:
        return False
    registry = _read_registry(Path(data_dir))
    for entry in registry.values():
        if not isinstance(entry, dict):
            continue
        if str(entry.get("voice_id") or "").strip() == key:
            return True
    return False


# --------------------------------------------------------------------------- 上游


def _post(
    url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
) -> tuple[int, dict[str, Any]]:
    """发一次请求；测试会替换掉它，避免联网。"""
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, headers=headers, json=payload)
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    return response.status_code, body


def _query_voice(
    url: str, headers: dict[str, str], voice_id: str, timeout: float
) -> dict[str, Any]:
    status, body = _post(
        url,
        headers,
        {
            "model": ENROLLMENT_MODEL,
            "input": {"action": "query_voice", "voice_id": voice_id},
        },
        timeout,
    )
    if status >= 400:
        raise ProviderError(f"查询音色失败：{_message(body)}")
    output = body.get("output")
    return output if isinstance(output, dict) else {}


def _message(body: dict[str, Any]) -> str:
    for key in ("message", "code"):
        text = str(body.get(key) or "").strip()
        if text:
            return text
    output = body.get("output")
    if isinstance(output, dict):
        for key in ("message", "code"):
            text = str(output.get(key) or "").strip()
            if text:
                return text
    return "未知错误"


def _create_payload(sample: bytes, prefix: str, target_model: str) -> dict[str, Any]:
    encoded = base64.b64encode(sample).decode("ascii")
    return {
        "model": ENROLLMENT_MODEL,
        "input": {
            "action": "create_voice",
            "target_model": target_model,
            "prefix": prefix,
            "audio": f"data:{_mime_of(sample)};base64,{encoded}",
            "language_hints": ["zh"],
            "max_prompt_audio_length": 10.0,
            "enable_preprocess": False,
            "enable_volume_normalization": "false",
        },
    }


def _config(model_settings: Any) -> dict[str, Any]:
    getter = getattr(model_settings, "tts_config", None)
    if callable(getter):
        return dict(getter())
    return dict(model_settings or {})


def _poll_until_ready(
    url: str, headers: dict[str, str], voice_id: str, timeout: float
) -> None:
    """轮询音色状态；超时抛「创建中」，音色编号已在调用前落盘。"""
    for index in range(POLL_ATTEMPTS):
        try:
            output = _query_voice(url, headers, voice_id, timeout)
        except ProviderError as exc:
            logger.warning("查询音色状态失败：%s", exc)
            output = {}
        state = str(output.get("status") or "").strip().upper()
        if state == "OK":
            return
        if "FAIL" in state or "ERROR" in state:
            raise ProviderError("音色创建失败，请更换参考音频重试")
        if index < POLL_ATTEMPTS - 1:
            _sleep(POLL_INTERVAL)
    raise ProviderError("音色创建中，请稍后重试")


# --------------------------------------------------------------------------- 入口


def _enrollment_settings(model_settings: Any) -> tuple[dict[str, str], str, float, str]:
    """读取并校验音色接口配置，返回 ``(headers, model, timeout, url)``。"""
    config = _config(model_settings)
    provider = str(config.get("provider") or "bailian").strip().lower() or "bailian"
    if provider != "bailian":
        raise ProviderError("目前仅支持百炼（bailian）音色功能")
    api_key = str(config.get("api_key") or "").strip()
    if not api_key:
        raise ProviderError("尚未配置语音模型密钥，请在「模型配置」中填写")
    model = str(config.get("model") or "").strip() or DEFAULT_TARGET_MODEL
    try:
        timeout = float(config.get("timeout") or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    url = customization_url(str(config.get("base_url") or ""))
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    return headers, model, timeout, url


def design_voice(
    model_settings: Any,
    data_dir: Path,
    voice_prompt: str,
    preview_text: str,
) -> tuple[str, bytes]:
    """用文字描述创建音色，直接返回 ``(voice_id, 试音音频)``。"""
    prompt = str(voice_prompt or "").strip()
    text = str(preview_text or "").strip()
    if not prompt:
        raise ProviderError("音色描述不能为空")
    if not text:
        raise ProviderError("试音文本不能为空")

    headers, model, timeout, url = _enrollment_settings(model_settings)
    token = uuid.uuid4().hex
    payload = {
        "model": ENROLLMENT_MODEL,
        "input": {
            "action": "create_voice",
            "target_model": model,
            "prefix": "d" + token[:12],
            "voice_prompt": prompt,
            "preview_text": text,
            "language_hints": ["zh"],
        },
    }

    try:
        status, body = _post(url, headers, payload, timeout)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise ProviderError("音色设计失败：连接语音服务超时，请稍后重试") from exc

    if status >= 400:
        raise ProviderError(f"音色设计失败：{_message(body)}")

    output = body.get("output")
    output = output if isinstance(output, dict) else {}
    voice_id = str(output.get("voice_id") or "").strip()
    if not voice_id:
        raise ProviderError("音色设计失败：上游未返回音色编号")

    preview = output.get("preview_audio")
    encoded = str(preview.get("data") or "").strip() if isinstance(preview, dict) else ""
    if not encoded:
        raise ProviderError("音色设计失败：上游未返回试音音频")
    try:
        audio = base64.b64decode(encoded, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ProviderError("音色设计失败：上游返回的试音音频无效") from exc
    if not audio:
        raise ProviderError("音色设计失败：上游返回的试音音频为空")

    with _LOCK:
        registry = _read_registry(Path(data_dir))
        registry[f"design:{token}"] = {
            "voice_id": voice_id,
            "model": model,
            "voice_prompt": prompt,
            "created_at": _now(),
        }
        _write_registry(Path(data_dir), registry)
    return voice_id, audio


def ensure_voice(model_settings: Any, data_dir: Path, sample: bytes) -> str:
    """确保该参考音频对应的音色已创建，返回上游 ``voice_id``。"""
    if not sample:
        raise ProviderError("参考音频不能为空")

    digest = hashlib.sha256(sample).hexdigest()
    with _LOCK:
        registry = _read_registry(Path(data_dir))
        existing = registry.get(digest)
        if isinstance(existing, dict) and str(existing.get("voice_id") or "").strip():
            return str(existing["voice_id"]).strip()

        headers, model, timeout, url = _enrollment_settings(model_settings)

        payload = _create_payload(sample, "d" + digest[:12], model)
        try:
            status, body = _post(url, headers, payload, timeout)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderError("音色创建失败：连接语音服务超时，请稍后重试") from exc

        if status >= 400:
            raise ProviderError(f"音色创建失败：{_message(body)}")

        output = body.get("output")
        voice_id = ""
        if isinstance(output, dict):
            voice_id = str(output.get("voice_id") or "").strip()
        if not voice_id:
            raise ProviderError("音色创建失败：上游未返回音色编号")

        # 创建成功立即落盘：轮询超时或进程重启都能复用，不再重复创建。
        registry[digest] = {
            "voice_id": voice_id,
            "model": model,
            "created_at": _now(),
        }
        _write_registry(Path(data_dir), registry)

        _poll_until_ready(url, headers, voice_id, timeout)
        return voice_id
