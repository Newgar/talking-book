"""new-api 适配器：根据有无参考图选择 generations / edits。"""

from __future__ import annotations

import base64

import pytest

from app.providers import newapi
from app.providers.base import ProviderError


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._encoded = base64.b64encode(payload).decode()

    def json(self) -> dict:
        return {"data": [{"b64_json": self._encoded}]}


def test_generation_without_reference_image(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_post(path, **kwargs):
        calls.append((path, kwargs))
        return _FakeResponse(b"PNG-BYTES")

    monkeypatch.setattr(newapi, "_post", fake_post)
    result = newapi.NewApiImageProvider(model="gpt-image-1").edit(
        b"", "a pink pig", "1024x1024"
    )

    assert result == b"PNG-BYTES"
    assert calls[0][0] == "/v1/images/generations"
    assert "files" not in calls[0][1]
    assert calls[0][1]["json"]["prompt"] == "a pink pig"
    assert calls[0][1]["json"]["model"] == "gpt-image-1"


def test_edit_with_reference_image(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_post(path, **kwargs):
        calls.append((path, kwargs))
        return _FakeResponse(b"EDITED")

    monkeypatch.setattr(newapi, "_post", fake_post)
    result = newapi.NewApiImageProvider(model="gpt-image-1").edit(
        b"raw-image", "same character", "512x512"
    )

    assert result == b"EDITED"
    assert calls[0][0] == "/v1/images/edits"
    assert calls[0][1]["files"]["image"][1] == b"raw-image"
    assert calls[0][1]["data"]["size"] == "512x512"
    assert calls[0][1]["data"]["model"] == "gpt-image-1"


def test_tts_uses_configured_voice(monkeypatch) -> None:
    calls: list[dict] = []

    class _Audio:
        content = b"RIFF....WAVE"

    def fake_post(path, **kwargs):
        calls.append(kwargs)
        return _Audio()

    monkeypatch.setattr(newapi, "_post", fake_post)
    audio = newapi.NewApiTtsProvider().synthesize("你好", "peppa")

    assert audio.audio.startswith(b"RIFF")
    assert calls[0]["json"]["voice"] == "peppa"
    assert calls[0]["json"]["input"] == "你好"


class _ChatResponse:
    headers: dict = {}

    def json(self) -> dict:
        return {
            "choices": [{"message": {"content": "好的"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2},
        }


def test_chat_payload_uses_passed_model(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_post(path, **kwargs):
        calls.append((path, kwargs))
        return _ChatResponse()

    monkeypatch.setattr(newapi, "_post", fake_post)
    text = newapi.NewApiChatProvider(model="gpt-4o-mini").complete(
        [{"role": "user", "content": "你好"}]
    )

    assert text == "好的"
    assert calls[0][0] == "/v1/chat/completions"
    assert calls[0][1]["json"]["model"] == "gpt-4o-mini"


def test_image_payload_uses_passed_model(monkeypatch) -> None:
    calls: list[dict] = []

    def fake_post(path, **kwargs):
        calls.append(kwargs)
        return _FakeResponse(b"PNG-BYTES")

    monkeypatch.setattr(newapi, "_post", fake_post)
    newapi.NewApiImageProvider(model="gpt-image-1").edit(b"", "一只粉猪")

    assert calls[0]["json"]["model"] == "gpt-image-1"


def test_chat_without_model_raises(monkeypatch) -> None:
    def fake_post(*args, **kwargs):
        raise AssertionError("未配置模型时不应发起请求")

    monkeypatch.setattr(newapi, "_post", fake_post)
    with pytest.raises(ProviderError) as excinfo:
        newapi.NewApiChatProvider(model="").complete(
            [{"role": "user", "content": "你好"}]
        )
    assert "未配置" in str(excinfo.value)
    assert "文本模型" in str(excinfo.value)


def test_image_without_model_raises(monkeypatch) -> None:
    def fake_post(*args, **kwargs):
        raise AssertionError("未配置模型时不应发起请求")

    monkeypatch.setattr(newapi, "_post", fake_post)
    with pytest.raises(ProviderError) as excinfo:
        newapi.NewApiImageProvider(model="").edit(b"", "一只粉猪")
    assert "未配置" in str(excinfo.value)
    assert "图片模型" in str(excinfo.value)


def test_base_url_prefers_env(monkeypatch) -> None:
    monkeypatch.setenv("NEWAPI_BASE_URL", " http://127.0.0.1:3000/ ")
    assert newapi._base_url() == "http://127.0.0.1:3000"


def test_post_without_base_url_raises(monkeypatch) -> None:
    monkeypatch.delenv("NEWAPI_BASE_URL", raising=False)
    with pytest.raises(ProviderError) as excinfo:
        newapi._post("/v1/chat/completions", json={})
    assert "未配置 new-api 地址" in str(excinfo.value)
