"""本地音色注册表与百炼 enrollment（不联网）。"""

from __future__ import annotations

import base64
import hashlib
import json

import pytest

from standalone import voices
from standalone.bookgen.base import ProviderError, TtsResult
from standalone.tasks import _tts_jobs

SAMPLE = b"RIFFfake-reference-wave-bytes"
VOICE_ID = "cosyvoice-v2-abc123"

BASE_CONFIG = {
    "provider": "bailian",
    "base_url": "https://dashscope.aliyuncs.com",
    "model": "qwen-audio-3.1-tts-flash",
    "voice": "Cherry",
    "timeout": 5,
    "api_key": "sk-test",
}


def _settings(**overrides):
    config = dict(BASE_CONFIG)
    config.update(overrides)

    class FakeSettings:
        def tts_config(self) -> dict:
            return dict(config)

    return FakeSettings()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


class FakeUpstream:
    """替换 ``voices._post`` / ``voices._query_voice``，记录调用。"""

    def __init__(
        self,
        *,
        create_status: int = 200,
        create_body: dict | None = None,
        query_outputs: list[dict] | None = None,
        query_raises: bool = False,
    ) -> None:
        self.create_status = create_status
        self.create_body = (
            create_body
            if create_body is not None
            else {"output": {"voice_id": VOICE_ID}, "request_id": "req-1"}
        )
        self.query_outputs = list(query_outputs or [{"status": "OK"}])
        self.query_raises = query_raises
        self.posts: list[tuple[str, dict, dict, float]] = []
        self.queries: list[str] = []

    def post(self, url, headers, payload, timeout):
        self.posts.append((url, headers, payload, timeout))
        return self.create_status, self.create_body

    def query(self, url, headers, voice_id, timeout):
        self.queries.append(voice_id)
        if self.query_raises:
            raise ProviderError("查询音色失败：上游错误")
        if len(self.query_outputs) > 1:
            return self.query_outputs.pop(0)
        return self.query_outputs[0]


def _install(monkeypatch, upstream: FakeUpstream) -> None:
    monkeypatch.setattr(voices, "_post", upstream.post)
    monkeypatch.setattr(voices, "_query_voice", upstream.query)
    monkeypatch.setattr(voices, "_sleep", lambda _seconds: None)


# --------------------------------------------------------------------- decode


def test_decode_sample_plain_base64():
    assert voices.decode_sample(_b64(SAMPLE)) == SAMPLE


def test_decode_sample_data_url():
    raw = f"data:audio/wav;base64,{_b64(SAMPLE)}"
    assert voices.decode_sample(raw) == SAMPLE


def test_decode_sample_rejects_empty():
    with pytest.raises(ProviderError) as info:
        voices.decode_sample("   ")
    assert "参考音频" in str(info.value)


def test_decode_sample_rejects_invalid_base64():
    with pytest.raises(ProviderError) as info:
        voices.decode_sample("!!!!not-base64!!!!")
    assert "解码失败" in str(info.value)


def test_decode_sample_rejects_oversized():
    huge = "A" * (10 * 1024 * 1024 * 4 // 3 + 64)
    with pytest.raises(ProviderError) as info:
        voices.decode_sample(huge)
    assert "10MB" in str(info.value)


# ---------------------------------------------------------------- ensure_voice


def test_ensure_voice_creates_and_saves(tmp_path, monkeypatch):
    upstream = FakeUpstream()
    _install(monkeypatch, upstream)

    voice_id = voices.ensure_voice(_settings(), tmp_path, SAMPLE)

    assert voice_id == VOICE_ID
    assert len(upstream.posts) == 1
    url, headers, payload, timeout = upstream.posts[0]
    assert url == "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization"
    assert headers["Authorization"] == "Bearer sk-test"
    assert payload["model"] == "voice-enrollment"
    assert payload["input"]["action"] == "create_voice"
    assert payload["input"]["target_model"] == "qwen-audio-3.1-tts-flash"
    assert payload["input"]["prefix"] == "d" + hashlib.sha256(SAMPLE).hexdigest()[:12]
    assert payload["input"]["audio"].startswith("data:audio/wav;base64,")
    assert payload["input"]["language_hints"] == ["zh"]
    assert timeout == 5
    assert upstream.queries == [VOICE_ID]

    stored = json.loads((tmp_path / "voices.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(SAMPLE).hexdigest()
    assert stored[digest]["voice_id"] == VOICE_ID
    assert stored[digest]["model"] == "qwen-audio-3.1-tts-flash"
    assert stored[digest]["created_at"]


def test_ensure_voice_is_idempotent_by_content(tmp_path, monkeypatch):
    upstream = FakeUpstream()
    _install(monkeypatch, upstream)
    assert voices.ensure_voice(_settings(), tmp_path, SAMPLE) == VOICE_ID

    again = voices.ensure_voice(_settings(), tmp_path, SAMPLE)

    assert again == VOICE_ID
    assert len(upstream.posts) == 1, "同一参考音频不应重复创建"
    assert len(upstream.queries) == 1


def test_ensure_voice_create_4xx_raises_chinese_error(tmp_path, monkeypatch):
    upstream = FakeUpstream(
        create_status=400,
        create_body={"code": "InvalidParameter", "message": "audio too short"},
    )
    _install(monkeypatch, upstream)

    with pytest.raises(ProviderError) as info:
        voices.ensure_voice(_settings(), tmp_path, SAMPLE)
    message = str(info.value)
    assert "音色创建失败" in message
    assert "audio too short" in message
    assert not (tmp_path / "voices.json").exists()


def test_ensure_voice_query_fail_raises(tmp_path, monkeypatch):
    upstream = FakeUpstream(query_outputs=[{"status": "FAIL"}])
    _install(monkeypatch, upstream)

    with pytest.raises(ProviderError) as info:
        voices.ensure_voice(_settings(), tmp_path, SAMPLE)
    assert "音色创建失败" in str(info.value)


def test_ensure_voice_poll_timeout_keeps_voice_id(tmp_path, monkeypatch):
    upstream = FakeUpstream(query_outputs=[{}])
    _install(monkeypatch, upstream)

    with pytest.raises(ProviderError) as info:
        voices.ensure_voice(_settings(), tmp_path, SAMPLE)
    assert "音色创建中" in str(info.value)
    assert len(upstream.queries) == voices.POLL_ATTEMPTS

    # 超时也保存 voice_id，下次直接命中，不再调用上游。
    assert voices.is_known(tmp_path, VOICE_ID)
    assert voices.ensure_voice(_settings(), tmp_path, SAMPLE) == VOICE_ID
    assert len(upstream.posts) == 1


def test_ensure_voice_requires_api_key(tmp_path, monkeypatch):
    upstream = FakeUpstream()
    _install(monkeypatch, upstream)

    with pytest.raises(ProviderError) as info:
        voices.ensure_voice(_settings(api_key=""), tmp_path, SAMPLE)
    assert "密钥" in str(info.value)
    assert upstream.posts == []


def test_is_known(tmp_path):
    assert voices.is_known(tmp_path, VOICE_ID) is False
    digest = hashlib.sha256(SAMPLE).hexdigest()
    (tmp_path / "voices.json").write_text(
        json.dumps({digest: {"voice_id": VOICE_ID}}), encoding="utf-8"
    )
    assert voices.is_known(tmp_path, VOICE_ID) is True
    assert voices.is_known(tmp_path, "other") is False
    assert voices.is_known(None, VOICE_ID) is False


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("", "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization"),
        (
            "https://dashscope.aliyuncs.com",
            "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization",
        ),
        (
            "https://dashscope.aliyuncs.com/api-ws/v1/inference",
            "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization",
        ),
        (
            "wss://dashscope.aliyuncs.com/api-ws/v1/inference",
            "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization",
        ),
        (
            "ws://127.0.0.1:9000/api-ws/v1/inference",
            "http://127.0.0.1:9000/api/v1/services/audio/tts/customization",
        ),
        (
            "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization",
            "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization",
        ),
    ],
)
def test_customization_url(base, expected):
    assert voices.customization_url(base) == expected


# ---------------------------------------------------------------- design_voice


def test_design_voice_payload_and_save(tmp_path, monkeypatch):
    preview_audio = b"RIFF-design-preview"
    upstream = FakeUpstream(
        create_body={
            "output": {
                "voice_id": "design-voice-1",
                "preview_audio": {"data": _b64(preview_audio)},
            }
        }
    )
    _install(monkeypatch, upstream)

    voice_id, audio = voices.design_voice(
        _settings(), tmp_path, "温柔的女声，语速稍慢", voices.PREVIEW_TEXT
    )

    assert voice_id == "design-voice-1"
    assert audio == preview_audio
    assert len(upstream.posts) == 1
    url, headers, payload, timeout = upstream.posts[0]
    assert url == "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization"
    assert headers["Authorization"] == "Bearer sk-test"
    assert payload["model"] == "voice-enrollment"
    assert payload["input"]["action"] == "create_voice"
    assert payload["input"]["target_model"] == "qwen-audio-3.1-tts-flash"
    assert payload["input"]["voice_prompt"] == "温柔的女声，语速稍慢"
    assert payload["input"]["preview_text"] == voices.PREVIEW_TEXT
    assert payload["input"]["language_hints"] == ["zh"]
    assert payload["input"]["prefix"].startswith("d")
    assert len(payload["input"]["prefix"]) == 13
    assert "audio" not in payload["input"], "音色设计不应携带参考音频"
    assert timeout == 5

    stored = json.loads((tmp_path / "voices.json").read_text(encoding="utf-8"))
    entry = next(iter(stored.values()))
    assert entry["voice_id"] == "design-voice-1"
    assert entry["model"] == "qwen-audio-3.1-tts-flash"
    assert entry["voice_prompt"] == "温柔的女声，语速稍慢"
    assert entry["created_at"]
    assert voices.is_known(tmp_path, "design-voice-1")


@pytest.mark.parametrize(
    ("body", "keyword"),
    [
        ({"output": {"preview_audio": {"data": _b64(b"x")}}}, "音色编号"),
        ({"output": {"voice_id": "design-voice-1"}}, "试音音频"),
        ({"output": {}}, "音色编号"),
    ],
)
def test_design_voice_missing_fields_raise(tmp_path, monkeypatch, body, keyword):
    upstream = FakeUpstream(create_body=body)
    _install(monkeypatch, upstream)

    with pytest.raises(ProviderError) as info:
        voices.design_voice(_settings(), tmp_path, "温柔女声", voices.PREVIEW_TEXT)
    assert "音色设计失败" in str(info.value)
    assert keyword in str(info.value)
    assert not (tmp_path / "voices.json").exists()


def test_design_voice_4xx_raises_chinese_error(tmp_path, monkeypatch):
    upstream = FakeUpstream(
        create_status=400,
        create_body={"code": "InvalidParameter", "message": "voice prompt too long"},
    )
    _install(monkeypatch, upstream)

    with pytest.raises(ProviderError) as info:
        voices.design_voice(_settings(), tmp_path, "温柔女声", voices.PREVIEW_TEXT)
    message = str(info.value)
    assert "音色设计失败" in message
    assert "voice prompt too long" in message


def test_design_voice_timeout_raises_chinese_error(tmp_path, monkeypatch):
    import httpx

    def boom(url, headers, payload, timeout):
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(voices, "_post", boom)

    with pytest.raises(ProviderError) as info:
        voices.design_voice(_settings(), tmp_path, "温柔女声", voices.PREVIEW_TEXT)
    message = str(info.value)
    assert "音色设计失败" in message
    assert "超时" in message
    assert not (tmp_path / "voices.json").exists()


@pytest.mark.parametrize(
    ("prompt", "text", "keyword"),
    [
        ("", voices.PREVIEW_TEXT, "音色描述"),
        ("温柔女声", "", "试音文本"),
    ],
)
def test_design_voice_requires_prompt_and_text(
    tmp_path, monkeypatch, prompt, text, keyword
):
    upstream = FakeUpstream()
    _install(monkeypatch, upstream)

    with pytest.raises(ProviderError) as info:
        voices.design_voice(_settings(), tmp_path, prompt, text)
    assert keyword in str(info.value)
    assert upstream.posts == []


# -------------------------------------------------------------------- _tts_jobs


def test_tts_jobs_use_known_voice(tmp_path):
    digest = hashlib.sha256(SAMPLE).hexdigest()
    (tmp_path / "voices.json").write_text(
        json.dumps({digest: {"voice_id": VOICE_ID}}), encoding="utf-8"
    )

    jobs = _tts_jobs(
        {"items": [{"number": 1, "text": "你好", "voice": VOICE_ID}]},
        "Cherry",
        tmp_path,
    )

    assert jobs == [(1, "你好", VOICE_ID)]


def test_tts_jobs_fallback_when_voice_unknown(tmp_path):
    jobs = _tts_jobs(
        {"items": [{"number": 1, "text": "你好", "voice": "peppa"}]},
        "Cherry",
        tmp_path,
    )

    assert jobs == [(1, "你好", "Cherry")]


# ---------------------------------------------------------------- local_client


class FakeTts:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None, int | None]] = []

    def synthesize(self, text, voice_ref=None, references=None, *, seed=None):
        self.calls.append((text, voice_ref, seed))
        return TtsResult(audio=b"RIFF-preview", duration_seconds=1.0)


class FakeChat:
    def complete(self, messages):
        return "{}"


def _client(tmp_path, monkeypatch, fake_tts):
    from standalone.local_client import LocalClient

    monkeypatch.setattr(LocalClient, "_tts", lambda self: fake_tts)
    return LocalClient(
        _settings(), data_dir=tmp_path, chat_factory=lambda: FakeChat()
    )


def test_preview_voice_enrolls_reference_audio(tmp_path, monkeypatch):
    upstream = FakeUpstream()
    _install(monkeypatch, upstream)
    fake_tts = FakeTts()
    client = _client(tmp_path, monkeypatch, fake_tts)

    result = client.preview_voice(
        {"character": {"name_cn": "佩奇"}, "ref_audio_b64": _b64(SAMPLE)}
    )

    assert result["voice_key"] == VOICE_ID
    assert result["voice_prompt"] == ""
    assert result["preview_text"] == voices.PREVIEW_TEXT
    assert base64.b64decode(result["preview_audio_b64"]) == b"RIFF-preview"
    assert 0 <= result["seed"] <= 65535
    assert fake_tts.calls[0][0] == voices.PREVIEW_TEXT
    assert fake_tts.calls[0][1] == VOICE_ID


def test_preview_voice_without_reference_uses_design(tmp_path, monkeypatch):
    monkeypatch.setattr(
        voices, "design_voice", lambda settings, data_dir, prompt, text: ("design-voice", b"RIFF-design")
    )
    fake_tts = FakeTts()
    client = _client(tmp_path, monkeypatch, fake_tts)

    result = client.preview_voice({"character": {"name_cn": "佩奇"}})

    assert result["voice_key"] == "design-voice"
    assert result["preview_text"] == voices.PREVIEW_TEXT
    assert result["voice_prompt"]
    assert base64.b64decode(result["preview_audio_b64"]) == b"RIFF-design"
    assert fake_tts.calls == []


def test_reroll_voice_uses_known_voice(tmp_path, monkeypatch):
    digest = hashlib.sha256(SAMPLE).hexdigest()
    (tmp_path / "voices.json").write_text(
        json.dumps({digest: {"voice_id": VOICE_ID}}), encoding="utf-8"
    )
    fake_tts = FakeTts()
    client = _client(tmp_path, monkeypatch, fake_tts)

    result = client.reroll_voice(VOICE_ID, 7)

    assert result["voice_key"] == VOICE_ID
    assert result["preview_text"] == voices.PREVIEW_TEXT
    assert result["seed"] == 7
    assert fake_tts.calls[0][1] == VOICE_ID


def test_reroll_voice_unknown_falls_back_to_default(tmp_path, monkeypatch):
    fake_tts = FakeTts()
    client = _client(tmp_path, monkeypatch, fake_tts)

    result = client.reroll_voice("peppa", 3)

    assert result["voice_key"] == "peppa"
    assert fake_tts.calls[0][1] == "Cherry"


# ----------------------------------------------------------------------- ws_url


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("", "wss://dashscope.aliyuncs.com/api-ws/v1/inference"),
        (
            "https://dashscope.aliyuncs.com",
            "wss://dashscope.aliyuncs.com/api-ws/v1/inference",
        ),
        (
            "http://dashscope.aliyuncs.com/",
            "ws://dashscope.aliyuncs.com/api-ws/v1/inference",
        ),
        (
            "wss://dashscope.aliyuncs.com/api-ws/v1/inference",
            "wss://dashscope.aliyuncs.com/api-ws/v1/inference",
        ),
        (
            "ws://127.0.0.1:9000/api-ws/v1/inference",
            "ws://127.0.0.1:9000/api-ws/v1/inference",
        ),
    ],
)
def test_ws_url(base, expected):
    from standalone.tts import ws_url

    assert ws_url({"base_url": base}) == expected
