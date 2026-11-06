"""音色预览核心：声音设计、文本描述、重抽。"""

from __future__ import annotations

import base64

import pytest

from app import voice_preview
from app.db import SessionLocal
from app.providers import bailian_voices
from app.providers.base import TtsResult
from app.providers.mock import silent_wav

PREVIEW = voice_preview.PREVIEW_TEXT

CHARACTER = {
    "name_cn": "佩奇",
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "female",
    "age_group": "child",
    "personality": "爱笑、喜欢跳泥坑",
    "appearance": "穿红色连衣裙",
    "voice_style": None,
}


def _scripted_post(create: tuple[int, dict], queries: list[tuple[int, dict]] | None = None):
    calls: list[dict] = []
    queue = list(queries or [(200, {"output": {"status": "OK"}})])

    def post(url, headers, payload, timeout):
        calls.append(payload)
        action = payload["input"]["action"]
        if action == "create_voice":
            return create
        if action == "query_voice":
            return queue.pop(0) if queue else (200, {"output": {"status": "OK"}})
        if action == "delete_voice":
            return 200, {"output": {}}
        raise AssertionError(f"未预期的 action：{action}")

    return post, calls


def test_design_voice_sends_voice_prompt_and_returns_preview(client, monkeypatch) -> None:
    wav = silent_wav(2.0, 24000)
    encoded = base64.b64encode(wav).decode()
    post, calls = _scripted_post(
        (
            200,
            {
                "output": {
                    "voice_id": "qwen-audio-3.1-tts-flash-vd-1",
                    "preview_audio": {
                        "data": encoded,
                        "response_format": "wav",
                        "sample_rate": 24000,
                    },
                }
            },
        )
    )
    monkeypatch.setattr(bailian_voices, "_post", post)
    monkeypatch.setattr(bailian_voices, "_sleep", lambda _seconds: None)

    with SessionLocal() as db:
        row, audio = bailian_voices.design_voice(db, 1, "温柔知性的女性", PREVIEW)

    assert audio == wav
    assert row.voice_id == "qwen-audio-3.1-tts-flash-vd-1"
    assert row.voice_prompt == "温柔知性的女性"
    create = calls[0]["input"]
    assert create["voice_prompt"] == "温柔知性的女性"
    assert create["preview_text"] == PREVIEW
    assert create["target_model"] == "qwen-audio-3.1-tts-flash"
    assert "audio" not in create


def test_design_voice_rejects_missing_preview_audio(client, monkeypatch) -> None:
    post, _calls = _scripted_post(
        (200, {"output": {"voice_id": "vd-1"}})
    )
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        with pytest.raises(Exception) as error:
            bailian_voices.design_voice(db, 1, "温柔", PREVIEW)
    assert "试音" in str(error.value)


class _Chat:
    def __init__(self, text: str) -> None:
        self.text = text

    def complete(self, _messages) -> str:
        return self.text


class _BoomChat:
    def complete(self, _messages) -> str:
        raise RuntimeError("模型不可用")


def test_build_voice_prompt_truncates_to_500(client) -> None:
    prompt = voice_preview.build_voice_prompt(_Chat("声" * 800), CHARACTER)
    assert len(prompt) == 500


def test_build_voice_prompt_falls_back(client) -> None:
    assert (
        voice_preview.build_voice_prompt(_BoomChat(), CHARACTER)
        == voice_preview.FALLBACK_PROMPT
    )
    assert (
        voice_preview.build_voice_prompt(_Chat("   "), CHARACTER)
        == voice_preview.FALLBACK_PROMPT
    )


class _FakeTts:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None, int | None]] = []

    def synthesize(
        self, text, voice_ref=None, references=None, *, seed=None
    ) -> TtsResult:
        self.calls.append((text, voice_ref, seed))
        return TtsResult(audio=silent_wav(2.0, 24000), duration_seconds=2.0)


def test_reroll_reuses_voice_and_passes_seed(client, monkeypatch) -> None:
    wav = silent_wav(2.0, 24000)
    post, _calls = _scripted_post(
        (
            200,
            {
                "output": {
                    "voice_id": "vd-1",
                    "preview_audio": {"data": base64.b64encode(wav).decode()},
                }
            },
        )
    )
    monkeypatch.setattr(bailian_voices, "_post", post)
    monkeypatch.setattr(bailian_voices, "_sleep", lambda _seconds: None)

    with SessionLocal() as db:
        row, _audio = bailian_voices.design_voice(db, 1, "温柔", PREVIEW)
        key = f"bv_{row.id}"

    tts = _FakeTts()
    with SessionLocal() as db:
        result = voice_preview.reroll(db, 1, key, tts=tts, seed=4321)

    assert result["seed"] == 4321
    assert tts.calls == [(PREVIEW, "vd-1", 4321)]
    assert result["preview_audio"] == silent_wav(2.0, 24000)


def test_reroll_randomises_seed_when_absent(client, monkeypatch) -> None:
    wav = silent_wav(1.0, 24000)
    post, _calls = _scripted_post(
        (
            200,
            {
                "output": {
                    "voice_id": "vd-1",
                    "preview_audio": {"data": base64.b64encode(wav).decode()},
                }
            },
        )
    )
    monkeypatch.setattr(bailian_voices, "_post", post)
    monkeypatch.setattr(bailian_voices, "_sleep", lambda _seconds: None)

    with SessionLocal() as db:
        row, _audio = bailian_voices.design_voice(db, 1, "温柔", PREVIEW)
        key = f"bv_{row.id}"

    tts = _FakeTts()
    with SessionLocal() as db:
        result = voice_preview.reroll(db, 1, key, tts=tts)

    assert 0 <= int(result["seed"]) <= 65535
    assert tts.calls[0][2] == result["seed"]
