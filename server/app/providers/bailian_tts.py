"""阿里云百炼 ``qwen-audio-3.1-tts-flash`` 流式合成。

百炼只提供 WebSocket 流式接口：run-task → task-started → continue-task(s)
→ finish-task → 二进制音频帧 → task-finished（含 token 用量）。
"""

from __future__ import annotations

import io
import json
import os
import struct
import uuid
import wave
from typing import Any

from ..config import settings
from . import bailian_voices
from .base import ProviderError, TtsProvider, TtsResult

MAX_TEXT_CHARS = 20000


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
    """从 WAV 头解析时长；解析失败返回 0.0，由调用方按文本估算。

    百炼返回的是流式 WAV：RIFF 和 data 的长度字段是占位值，直接
    ``wave.getnframes()`` 会把十几秒算成四万多秒，因此优先按真实字节数计算。
    """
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
    return [text[index : index + MAX_TEXT_CHARS] for index in range(0, len(text), MAX_TEXT_CHARS)]


def _header(action: str, task_id: str) -> dict[str, Any]:
    return {"action": action, "task_id": task_id, "streaming": "duplex"}


class BailianTtsProvider(TtsProvider):
    """qwen-audio-3.1-tts-flash 直连；``voice_ref`` 必须是已就绪的 voice_id。"""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.api_key = (
            api_key
            if api_key is not None
            else (os.getenv("BAILIAN_API_KEY") or settings.bailian_api_key)
        ).strip()
        self.model = model or bailian_voices.current_model()
        self.timeout = float(timeout or settings.bailian_ws_timeout_seconds)

    def synthesize(
        self,
        text: str,
        voice_ref: str | None = None,
        references: list[dict[str, Any]] | None = None,
        *,
        seed: int | None = None,
    ) -> TtsResult:
        prompt = (text or "").strip()
        if not prompt:
            raise ProviderError("语音文本不能为空")
        voice = (voice_ref or "").strip()
        if not voice:
            raise ProviderError("百炼语音必须指定音色")

        try:
            socket = _connect(
                bailian_voices.ws_url(),
                {"Authorization": f"bearer {self.api_key}"},
                self.timeout,
            )
        except TimeoutError as exc:
            raise ProviderError("语音合成超时") from exc
        except OSError as exc:
            raise ProviderError("无法连接百炼语音服务") from exc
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
