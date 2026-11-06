"""豆包 Seed-Audio 直连 provider：请求构造、响应解析、错误语义。"""

from __future__ import annotations

import base64

import pytest

from app.providers import doubao_audio
from app.providers.base import ProviderError
from app.providers.mock import silent_wav


class FakeResponse(tuple):
    """假的 _post 返回值：既能解包成 (status, body, headers)，也保留属性。"""

    def __new__(cls, status: int, body: dict, headers: dict | None = None):
        headers = headers or {"X-Tt-Logid": "log-1"}
        instance = super().__new__(cls, (status, body, headers))
        instance.status = status
        instance.body = body
        instance.headers = headers
        return instance


def _ok_body() -> dict:
    return {
        "code": 0,
        "message": "ok",
        "audio": base64.b64encode(silent_wav(0.1, 8000)).decode(),
        "original_duration": 3.25,
        "duration": 3.25,
    }


@pytest.fixture()
def calls(monkeypatch) -> list[dict]:
    recorded: list[dict] = []

    def fake_post(url, headers, payload, timeout):
        recorded.append(
            {"url": url, "headers": headers, "payload": payload, "timeout": timeout}
        )
        return FakeResponse(200, _ok_body())

    monkeypatch.setattr(doubao_audio, "_post", fake_post)
    return recorded


def _provider(**kwargs) -> doubao_audio.DoubaoAudioTtsProvider:
    options = {"api_key": "test-key"}
    options.update(kwargs)
    return doubao_audio.DoubaoAudioTtsProvider(**options)


def test_synthesize_returns_audio_and_duration(calls) -> None:
    result = _provider().synthesize("你好，世界")

    assert result.audio.startswith(b"RIFF")
    assert result.duration_seconds == pytest.approx(3.25)

    sent = calls[0]
    assert sent["url"].endswith("/api/v3/tts/create")
    assert sent["headers"]["X-Api-Key"] == "test-key"
    assert sent["headers"]["X-Api-Request-Id"]
    assert sent["payload"]["model"] == "seed-audio-1.0"
    assert sent["payload"]["text_prompt"] == "你好，世界"
    assert sent["payload"]["audio_config"]["format"] == "wav"


def test_voice_ref_becomes_speaker(calls) -> None:
    _provider().synthesize("台词", voice_ref="S_abc123")

    references = calls[0]["payload"]["references"]
    assert references == [{"speaker": "S_abc123"}]


def test_references_passthrough(calls) -> None:
    refs = [{"audio_url": "https://example.com/mom.wav"}]
    _provider().synthesize("@音频1 说：你好", references=refs)

    assert calls[0]["payload"]["references"] == refs
    assert calls[0]["payload"]["text_prompt"].startswith("@音频1")


def test_business_error_is_raised(monkeypatch) -> None:
    monkeypatch.setattr(
        doubao_audio,
        "_post",
        lambda *args, **kwargs: FakeResponse(
            200, {"code": 45001109, "message": "WERError"}
        ),
    )

    with pytest.raises(ProviderError) as exc:
        _provider().synthesize("你好")

    assert "WERError" in str(exc.value)


def test_http_error_is_raised(monkeypatch) -> None:
    monkeypatch.setattr(
        doubao_audio,
        "_post",
        lambda *args, **kwargs: FakeResponse(401, {"message": "unauthorized"}),
    )

    with pytest.raises(ProviderError):
        _provider().synthesize("你好")


def test_missing_api_key_is_rejected() -> None:
    with pytest.raises(ProviderError):
        doubao_audio.DoubaoAudioTtsProvider(api_key="").synthesize("你好")


def test_invalid_base64_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(
        doubao_audio,
        "_post",
        lambda *args, **kwargs: FakeResponse(
            200, {"code": 0, "audio": "not-base64!!", "original_duration": 1}
        ),
    )

    with pytest.raises(ProviderError):
        _provider().synthesize("你好")


def test_missing_audio_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(
        doubao_audio,
        "_post",
        lambda *args, **kwargs: FakeResponse(
            200, {"code": 0, "original_duration": 1}
        ),
    )

    with pytest.raises(ProviderError):
        _provider().synthesize("你好")


def test_factory_honours_tts_provider_env(monkeypatch) -> None:
    from app.providers import build_tts_provider

    monkeypatch.setenv("TTS_PROVIDER", "doubao")

    provider = build_tts_provider()

    assert isinstance(provider, doubao_audio.DoubaoAudioTtsProvider)
