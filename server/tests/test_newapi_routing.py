"""new-api 适配器：根据有无参考图选择 generations / edits。"""

from __future__ import annotations

import base64

from app.providers import newapi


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
    result = newapi.NewApiImageProvider().edit(b"", "a pink pig", "1024x1024")

    assert result == b"PNG-BYTES"
    assert calls[0][0] == "/v1/images/generations"
    assert "files" not in calls[0][1]
    assert calls[0][1]["json"]["prompt"] == "a pink pig"


def test_edit_with_reference_image(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_post(path, **kwargs):
        calls.append((path, kwargs))
        return _FakeResponse(b"EDITED")

    monkeypatch.setattr(newapi, "_post", fake_post)
    result = newapi.NewApiImageProvider().edit(b"raw-image", "same character", "512x512")

    assert result == b"EDITED"
    assert calls[0][0] == "/v1/images/edits"
    assert calls[0][1]["files"]["image"][1] == b"raw-image"
    assert calls[0][1]["data"]["size"] == "512x512"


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
