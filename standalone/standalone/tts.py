"""阿里云百炼 ``qwen-audio-3.1-tts-flash`` 流式合成（本地配置版）。

从 server 的 ``providers/bailian_tts.py`` 复制，去掉 ``settings`` /
``bailian_voices`` 依赖：base/ws URL、api key、model、timeout、voice 全部来自
``model_settings.tts``。

协议：run-task → task-started → continue-task(s) → finish-task → 二进制音频帧
→ task-finished（含 token 用量）。
"""

from __future__ import annotations

import io
import json
import struct
import uuid
import wave
from typing import Any

from .bookgen.base import ProviderError, TtsResult

MAX_TEXT_CHARS = 20000
DEFAULT_MODEL = "qwen-audio-3.1-tts-flash"
DEFAULT_WS_URL = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
DEFAULT_TIMEOUT = 120.0


def _connect(url: str, headers: dict[str, str], timeout: float):
    """打开 WebSocket；测试会替换掉它，避免联网。"""
    from websockets.sync.client import connect

    return connect(
        url,
        additional_headers=headers,
        open_timeout=timeout,
        max_size=None,
    )


def _chunk_duration(data: bytes) -> float:
    """按 RIFF 分块计算时长；data 块长度不可信时用真实文件长度。"""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return 0.0
    pos = 12
    channels = rate = bits = 0
    while pos + 8 <= len(data):
        tag = data[pos : pos + 4]
        size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        body = pos + 8
        if tag == b"fmt ":
            fmt = data[body : body + size]
            if len(fmt) < 16:
                return 0.0
            _fmt, channels, rate, _byte_rate, _align, bits = struct.unpack(
                "<HHIIHH", fmt[:16]
            )
        elif tag == b"data":
            available = len(data) - body
            # 流式 WAV 的 size 是 0x7FFFFFxx 占位值，超过真实字节数时按真实长度算。
            payload = size if 0 < size <= available else available
            block = channels * max(1, bits // 8)
            if rate <= 0 or block <= 0 or payload <= 0:
                return 0.0
            return payload / (rate * block)
        pos = body + size + (size & 1)
    return 0.0


def wav_duration(data: bytes) -> float:
    """从 WAV 头解析时长；解析失败返回 0.0，由调用方按文本估算。"""
    seconds = _chunk_duration(data)
    if seconds > 0:
        return round(seconds, 3)
    try:
        with wave.open(io.BytesIO(data), "rb") as handle:
            frames = handle.getnframes()
            rate = handle.getframerate()
    except (wave.Error, EOFError, ValueError, OSError):
        return 0.0
    if rate <= 0:
        return 0.0
    return round(frames / float(rate), 3)


def _chunks(text: str) -> list[str]:
    if len(text) <= MAX_TEXT_CHARS:
        return [text]
    return [
        text[index : index + MAX_TEXT_CHARS]
        for index in range(0, len(text), MAX_TEXT_CHARS)
    ]


def _header(action: str, task_id: str) -> dict[str, Any]:
    return {"action": action, "task_id": task_id, "streaming": "duplex"}


def _config(model_settings: Any) -> dict[str, Any]:
    getter = getattr(model_settings, "tts_config", None)
    if callable(getter):
        return dict(getter())
    data = dict(model_settings or {})
    data.setdefault("api_key", "")
    return data


def ws_url(config: dict[str, Any]) -> str:
    """把配置里的 base/ws URL 归一化成 WebSocket 地址。

    兼容用户填写 ``https://dashscope.aliyuncs.com`` / 完整 ``/api-ws`` 地址 /
    ``ws://`` 本地网关：只保留 host，路径统一补 ``/api-ws/v1/inference``。
    """
    raw = str(config.get("base_url") or "").strip()
    if not raw:
        return DEFAULT_WS_URL
    if raw.startswith(("ws://", "wss://")):
        return raw.rstrip("/")
    if raw.startswith("https://"):
        scheme, rest = "wss", raw[len("https://") :]
    elif raw.startswith("http://"):
        scheme, rest = "ws", raw[len("http://") :]
    else:
        scheme, rest = "wss", raw
    host = rest.split("/", 1)[0].strip()
    if not host:
        return DEFAULT_WS_URL
    return f"{scheme}://{host}/api-ws/v1/inference"


class LocalTtsProvider:
    """直连百炼流式 TTS；``voice_ref`` 为空时使用配置里的默认音色。"""

    def __init__(self, model_settings: Any) -> None:
        self.settings = model_settings
        config = _config(model_settings)
        self.provider = str(config.get("provider") or "bailian").strip().lower() or "bailian"
        self.api_key = str(config.get("api_key") or "").strip()
        self.model = str(config.get("model") or "").strip() or DEFAULT_MODEL
        self.voice = str(config.get("voice") or "").strip()
        self.timeout = float(config.get("timeout") or DEFAULT_TIMEOUT)
        self.ws_url = ws_url(config)

    def synthesize(
        self,
        text: str,
        voice_ref: str | None = None,
        references: list[dict[str, Any]] | None = None,
        *,
        seed: int | None = None,
    ) -> TtsResult:
        if self.provider != "bailian":
            raise ProviderError("目前仅支持百炼（bailian）语音合成")
        prompt = (text or "").strip()
        if not prompt:
            raise ProviderError("语音文本不能为空")
        if not self.api_key:
            raise ProviderError("尚未配置语音模型密钥，请在「模型配置」中填写")
        if not self.model:
            raise ProviderError("尚未配置语音模型，请在「模型配置」中填写")
        voice = (voice_ref or "").strip() or self.voice
        if not voice:
            raise ProviderError("尚未配置语音音色，请在「模型配置」中填写")

        try:
            socket = _connect(
                self.ws_url,
                {"Authorization": f"bearer {self.api_key}"},
                self.timeout,
            )
        except TimeoutError as exc:
            raise ProviderError("语音合成超时") from exc
        except OSError as exc:
            raise ProviderError("无法连接语音服务，请检查地址与网络") from exc

        task_id = str(uuid.uuid4())
        audio_parts: list[bytes] = []
        input_tokens = 0
        output_tokens = 0
        request_id: str | None = None

        try:
            parameters: dict[str, Any] = {
                "text_type": "PlainText",
                "voice": voice,
                "format": "wav",
                "sample_rate": 24000,
                "volume": 50,
                "rate": 1.0,
                "pitch": 1.0,
                "language_hints": ["zh"],
                "enable_ssml": False,
            }
            if seed is not None:
                parameters["seed"] = int(seed)
            self._send(
                socket,
                {
                    "header": _header("run-task", task_id),
                    "payload": {
                        "task_group": "audio",
                        "task": "tts",
                        "function": "SpeechSynthesizer",
                        "model": self.model,
                        "parameters": parameters,
                        "input": {},
                    },
                },
            )
            self._wait_started(socket)

            for chunk in _chunks(prompt):
                self._send(
                    socket,
                    {
                        "header": _header("continue-task", task_id),
                        "payload": {"input": {"text": chunk}},
                    },
                )
            self._send(
                socket,
                {
                    "header": _header("finish-task", task_id),
                    "payload": {"input": {}},
                },
            )

            finished = False
            while not finished:
                message = self._recv(socket)
                if isinstance(message, (bytes, bytearray)):
                    audio_parts.append(bytes(message))
                    continue

                event = self._decode(message)
                header = event.get("header")
                header = header if isinstance(header, dict) else {}
                action = str(header.get("event") or header.get("action") or "")
                if action == "task-failed":
                    reason = str(
                        header.get("error_message") or "上游返回任务失败"
                    ).strip()
                    raise ProviderError(f"语音合成失败：{reason}")
                if action == "task-finished":
                    payload = event.get("payload")
                    usage = payload.get("usage") if isinstance(payload, dict) else None
                    usage = usage if isinstance(usage, dict) else {}
                    input_tokens = int(usage.get("input_tokens") or 0)
                    output_tokens = int(usage.get("output_tokens") or 0)
                    # 上游真实请求号在 attributes.request_uuid；task_id 是我们自己的。
                    attributes = header.get("attributes")
                    attributes = attributes if isinstance(attributes, dict) else {}
                    request_id = (
                        str(attributes.get("request_uuid") or "").strip()
                        or str(event.get("request_id") or "").strip()
                        or None
                    )
                    finished = True
        finally:
            try:
                socket.close()
            except Exception:  # noqa: BLE001 - 关闭失败不影响结果
                pass

        audio = b"".join(audio_parts)
        if not audio:
            raise ProviderError("语音服务未返回音频")
        return TtsResult(
            audio=audio,
            duration_seconds=wav_duration(audio),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            request_id=request_id,
        )

    def _send(self, socket, payload: dict[str, Any]) -> None:
        try:
            socket.send(json.dumps(payload, ensure_ascii=False))
        except TimeoutError as exc:
            raise ProviderError("语音合成超时") from exc

    def _recv(self, socket) -> str | bytes:
        try:
            return socket.recv(timeout=self.timeout)
        except TimeoutError as exc:
            raise ProviderError("语音合成超时") from exc

    def _decode(self, message: object) -> dict[str, Any]:
        try:
            event = json.loads(message)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ProviderError("语音服务返回内容无法解析") from exc
        if not isinstance(event, dict):
            raise ProviderError("语音服务返回内容无法解析")
        return event

    def _wait_started(self, socket) -> None:
        while True:
            message = self._recv(socket)
            if isinstance(message, (bytes, bytearray)):
                # 理论上不会先于 task-started 收到音频，忽略并继续等待。
                continue
            event = self._decode(message)
            header = event.get("header")
            header = header if isinstance(header, dict) else {}
            action = str(header.get("event") or header.get("action") or "")
            if action == "task-started":
                return
            if action == "task-failed":
                reason = str(
                    header.get("error_message") or "上游返回任务失败"
                ).strip()
                raise ProviderError(f"语音合成失败：{reason}")
