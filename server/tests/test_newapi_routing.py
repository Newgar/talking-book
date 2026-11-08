"""new-api 适配器：根据有无参考图选择 generations / edits。"""

from __future__ import annotations

import base64
import logging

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


def test_chat_logs_input_prompt(monkeypatch, caplog) -> None:
    """发出文本请求时，日志要能看到完整的 system/user 提示词。"""
    monkeypatch.setattr(newapi, "_post", lambda path, **kwargs: _ChatResponse())
    messages = [
        {"role": "system", "content": "SYSTEM-PROMPT-MARKER"},
        {"role": "user", "content": '{"theme":"动物园的一天"}'},
    ]

    with caplog.at_level(logging.INFO, logger=newapi.logger.name):
        newapi.NewApiChatProvider(model="gpt-4o-mini").complete(messages)

    assert "gpt-4o-mini" in caplog.text
    assert "SYSTEM-PROMPT-MARKER" in caplog.text
    assert "动物园的一天" in caplog.text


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


class _FakeHttpResponse:
    """极简 httpx.Response 替身：只需要状态码、JSON 与文本。"""

    def __init__(
        self,
        status_code: int = 200,
        *,
        body=None,
        text: str = "",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self._body = body
        self._text = text
        self.headers = headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body

    @property
    def text(self) -> str:
        return self._text


class _FakeHttpClient:
    def __init__(self, response: _FakeHttpResponse) -> None:
        self._response = response

    def __enter__(self) -> "_FakeHttpClient":
        return self

    def __exit__(self, *exc_info) -> bool:
        return False

    def post(self, url: str, **kwargs) -> _FakeHttpResponse:
        return self._response


def _use_fake_http(monkeypatch, response: _FakeHttpResponse) -> None:
    monkeypatch.setenv("NEWAPI_BASE_URL", "http://127.0.0.1:3000")
    monkeypatch.setattr(newapi.httpx, "Client", lambda *a, **k: _FakeHttpClient(response))


def test_post_http_error_includes_upstream_message_and_request_id(monkeypatch, caplog) -> None:
    response = _FakeHttpResponse(
        500,
        body={"error": {"message": "do request failed", "type": "upstream_error"}},
        headers={"x-oneapi-request-id": "req-abc-123"},
    )
    _use_fake_http(monkeypatch, response)

    with caplog.at_level("WARNING", logger=newapi.logger.name):
        with pytest.raises(ProviderError) as excinfo:
            newapi._post("/v1/images/generations", api_key="test-key", json={})

    message = str(excinfo.value)
    assert "HTTP 500" in message
    assert "do request failed" in message
    assert "request_id=req-abc-123" in message
    assert "do request failed" in caplog.text
    assert "HTTP 500" in caplog.text


def test_post_http_error_non_json_text_is_truncated(monkeypatch) -> None:
    long_text = "upstream boom " * 100
    response = _FakeHttpResponse(502, text=long_text)
    _use_fake_http(monkeypatch, response)

    detail = newapi._response_detail(response)
    assert len(detail) <= 500
    assert detail.startswith("upstream boom")

    with pytest.raises(ProviderError) as excinfo:
        newapi._post("/v1/images/edits", api_key="test-key", data={})

    message = str(excinfo.value)
    assert "HTTP 502" in message
    assert "upstream boom" in message


def test_post_http_error_without_detail_uses_fallback(monkeypatch) -> None:
    response = _FakeHttpResponse(503, text="")
    _use_fake_http(monkeypatch, response)

    with pytest.raises(ProviderError) as excinfo:
        newapi._post("/v1/audio/speech", api_key="test-key", json={})

    assert "上游未返回错误信息" in str(excinfo.value)


def test_response_detail_prefers_error_message_and_whitespace_is_collapsed() -> None:
    response = _FakeHttpResponse(
        500,
        body={"error": {"message": "  do request\n\tfailed  ", "type": "upstream"}},
    )
    assert newapi._response_detail(response) == "do request failed"


def test_post_success_response_is_returned_unchanged(monkeypatch) -> None:
    payload = {"data": [{"b64_json": "x"}]}
    response = _FakeHttpResponse(200, body=payload)
    _use_fake_http(monkeypatch, response)

    result = newapi._post("/v1/images/generations", api_key="test-key", json={})

    assert result is response
    assert result.json() == payload


def test_image_edit_records_1k_reference_facts(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi, "_post", lambda path, **kwargs: _FakeResponse(b"PNG-BYTES")
    )
    sink = newapi.start_usage_collection()

    newapi.NewApiImageProvider(model="gpt-image-1").edit(
        b"reference", "same character", "1024x1024"
    )

    assert len(sink) == 1
    facts = sink[0]["facts"]
    assert facts["image_count"] == 1
    assert facts["images_up_to_1_5k"] == 1
    assert facts["images_above_1_5k"] == 0
    assert facts["input_images"] == 1


def test_image_edit_records_2k_generation_facts(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi, "_post", lambda path, **kwargs: _FakeResponse(b"PNG-BYTES")
    )
    sink = newapi.start_usage_collection()

    newapi.NewApiImageProvider(model="gpt-image-1").edit(
        b"", "a pink pig", "2048x2048"
    )

    facts = sink[0]["facts"]
    assert facts["images_up_to_1_5k"] == 0
    assert facts["images_above_1_5k"] == 1
    assert facts["input_images"] == 0


def test_image_edit_invalid_size_defaults_to_1k(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi, "_post", lambda path, **kwargs: _FakeResponse(b"PNG-BYTES")
    )
    sink = newapi.start_usage_collection()

    newapi.NewApiImageProvider(model="gpt-image-1").edit(b"", "a pink pig", "auto")

    facts = sink[0]["facts"]
    assert facts["images_up_to_1_5k"] == 1
    assert facts["images_above_1_5k"] == 0


class _ChatCacheResponse:
    headers: dict = {}

    def json(self) -> dict:
        return {
            "choices": [{"message": {"content": "好的"}}],
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 20,
                "prompt_tokens_details": {"cached_tokens": 400},
            },
        }


def test_chat_records_cache_tokens_and_empty_facts(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi, "_post", lambda path, **kwargs: _ChatCacheResponse()
    )
    sink = newapi.start_usage_collection()

    newapi.NewApiChatProvider(model="gpt-4o-mini").complete(
        [{"role": "user", "content": "你好"}]
    )

    assert sink[0]["cache_tokens"] == 400
    assert sink[0]["facts"] == {}


def test_tts_records_empty_facts(monkeypatch) -> None:
    class _Audio:
        content = b"RIFF....WAVE"
        headers: dict = {}

    monkeypatch.setattr(newapi, "_post", lambda path, **kwargs: _Audio())
    sink = newapi.start_usage_collection()

    newapi.NewApiTtsProvider().synthesize("你好", "peppa")

    assert sink[0]["cache_tokens"] == 0
    assert sink[0]["facts"] == {}
