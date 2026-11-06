"""百炼 qwen-audio-3.1-tts-flash 流式合成 provider。

用假 WebSocket 复现协议时序，不联网、不 sleep。
"""

from __future__ import annotations

import json
import struct

import pytest

from app.providers import bailian_tts
from app.providers.base import ProviderError
from app.providers.mock import silent_wav


def _event(name: str, payload: dict | None = None) -> str:
    # 百炼服务端事件字段是 header.event（客户端指令才是 header.action）。
    return json.dumps(
        {"header": {"event": name}, "payload": payload or {}},
        ensure_ascii=False,
    )


class FakeSocket:
    """按脚本弹出 recv 结果，并记录 send 的 JSON。"""

    def __init__(self, script: list[object]) -> None:
        self.script = list(script)
        self.sent: list[dict] = []
        self.closed = False

    def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    def recv(self, timeout: float | None = None) -> object:
        if not self.script:
            raise AssertionError("recv 脚本已耗尽")
        return self.script.pop(0)

    def close(self) -> None:
        self.closed = True


def _provider(monkeypatch, script: list[object]) -> tuple[bailian_tts.BailianTtsProvider, FakeSocket, list[dict]]:
    socket = FakeSocket(script)
    opened: list[dict] = []

    def fake_connect(url, headers, timeout):
        opened.append({"url": url, "headers": headers, "timeout": timeout})
        return socket

    monkeypatch.setattr(bailian_tts, "_connect", fake_connect)
    return bailian_tts.BailianTtsProvider(api_key="test-key"), socket, opened


def test_synthesize_streams_text_and_collects_audio(monkeypatch) -> None:
    wav = silent_wav(1.0, 24000)
    script = [
        _event("task-started"),
        wav,
        _event(
            "task-finished",
            {"usage": {"input_tokens": 10, "output_tokens": 2400}},
        ),
    ]
    provider, socket, opened = _provider(monkeypatch, script)

    result = provider.synthesize("你好，世界", voice_ref="voice-abc")

    assert result.audio == wav
    assert result.duration_seconds == pytest.approx(1.0)
    assert result.input_tokens == 10
    assert result.output_tokens == 2400

    actions = [item["header"]["action"] for item in socket.sent]
    assert actions == ["run-task", "continue-task", "finish-task"]

    run_payload = socket.sent[0]["payload"]
    assert run_payload["model"] == "qwen-audio-3.1-tts-flash"
    assert run_payload["parameters"]["voice"] == "voice-abc"
    assert run_payload["parameters"]["format"] == "wav"
    assert run_payload["parameters"]["sample_rate"] == 24000
    assert run_payload["parameters"]["language_hints"] == ["zh"]
    assert socket.sent[1]["payload"]["input"]["text"] == "你好，世界"
    assert socket.closed is True

    assert opened[0]["headers"]["Authorization"] == "bearer test-key"
    assert opened[0]["url"].startswith("wss://")


def test_task_failed_raises_provider_error(monkeypatch) -> None:
    failed = json.dumps(
        {
            "header": {
                "event": "task-failed",
                "error_code": "InvalidParameter",
                "error_message": "voice not found",
            },
            "payload": {},
        },
        ensure_ascii=False,
    )
    provider, socket, _opened = _provider(
        monkeypatch, [_event("task-started"), failed]
    )

    with pytest.raises(ProviderError) as error:
        provider.synthesize("你好", voice_ref="voice-abc")

    assert "voice not found" in str(error.value)
    assert socket.closed is True


def test_empty_text_is_rejected(monkeypatch) -> None:
    provider, _socket, opened = _provider(monkeypatch, [])

    with pytest.raises(ProviderError):
        provider.synthesize("   ", voice_ref="voice-abc")

    assert opened == []


def test_missing_voice_is_rejected(monkeypatch) -> None:
    provider, _socket, opened = _provider(monkeypatch, [])

    with pytest.raises(ProviderError):
        provider.synthesize("你好", voice_ref="")

    assert opened == []


def test_request_id_uses_upstream_request_uuid(monkeypatch) -> None:
    finished = json.dumps(
        {
            "header": {
                "event": "task-finished",
                "attributes": {"request_uuid": "req-upstream-1"},
            },
            "payload": {"usage": {"input_tokens": 1, "output_tokens": 2}},
        },
        ensure_ascii=False,
    )
    provider, _socket, _opened = _provider(
        monkeypatch,
        [_event("task-started"), silent_wav(0.5, 24000), finished],
    )

    result = provider.synthesize("你好", voice_ref="voice-abc")

    assert result.request_id == "req-upstream-1"


def test_wav_duration_handles_streaming_header() -> None:
    """百炼返回的 WAV 长度字段是占位值，不能直接信 wave.getnframes()。"""
    frames = b"\x00\x00" * 24000  # 1 秒 24kHz 16bit 单声道
    header = (
        b"RIFF"
        + struct.pack("<I", 0x7FFFFFBF)
        + b"WAVE"
        + b"fmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, 24000, 48000, 2, 16)
        + b"data"
        + struct.pack("<I", 0x7FFFFF9B)
    )

    assert bailian_tts.wav_duration(header + frames) == pytest.approx(1.0)


def test_wav_duration_still_reads_normal_header() -> None:
    assert bailian_tts.wav_duration(silent_wav(2.0, 16000)) == pytest.approx(2.0)
