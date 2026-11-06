"""百炼音色注册：幂等、并发、超时认领、配额错误。

音色按用户 + 参考音频内容寻址；创建一次 0.01 元，不删除。
"""

from __future__ import annotations

import threading

import httpx
import pytest

from sqlalchemy import select

from app.db import SessionLocal
from app.models import BailianVoice
from app.providers import bailian_voices
from app.providers.base import ProviderError

SAMPLE = b"RIFF-fake-wav-sample"


def _scripted_post(routes):
    """按 action 返回预置响应，并记录调用顺序。"""
    calls: list[dict] = []

    def _post(url, headers, payload, timeout):
        calls.append(payload)
        action = payload["input"]["action"]
        result = routes[action]
        if callable(result):
            return result(payload)
        return result

    return _post, calls


def _actions(calls: list[dict]) -> list[str]:
    return [call["input"]["action"] for call in calls]


def test_same_sample_creates_only_once(client, monkeypatch) -> None:
    post, calls = _scripted_post(
        {
            "create_voice": (
                200,
                {"output": {"voice_id": "voice-1"}, "usage": {"count": 1}},
            ),
            "query_voice": (200, {"output": {"status": "OK"}}),
        }
    )
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        first, created_first = bailian_voices.ensure_voice(db, 1, SAMPLE)
        second, created_second = bailian_voices.ensure_voice(db, 1, SAMPLE)

    assert created_first is True
    assert created_second is False
    assert first.voice_id == "voice-1"
    assert second.voice_id == "voice-1"
    assert first.status == "ok"
    assert _actions(calls).count("create_voice") == 1


def test_concurrent_creation_only_calls_upstream_once(client, monkeypatch) -> None:
    lock = threading.Lock()
    create_count = 0

    def create(_payload):
        nonlocal create_count
        with lock:
            create_count += 1
        return 200, {"output": {"voice_id": "voice-1"}, "usage": {"count": 1}}

    post, _calls = _scripted_post(
        {
            "create_voice": create,
            "query_voice": (200, {"output": {"status": "OK"}}),
        }
    )
    monkeypatch.setattr(bailian_voices, "_post", post)

    results: list[str] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            with SessionLocal() as db:
                row, _created = bailian_voices.ensure_voice(db, 1, SAMPLE)
                results.append(row.voice_id or "")
        except BaseException as exc:  # noqa: BLE001 - 线程里必须带出异常
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors, errors
    assert create_count == 1
    assert results == ["voice-1", "voice-1"]


def test_query_timeout_keeps_voice_and_never_recreates(client, monkeypatch) -> None:
    monkeypatch.setattr(bailian_voices, "POLL_ATTEMPTS", 2)
    monkeypatch.setattr(bailian_voices, "_sleep", lambda _seconds: None)

    post, calls = _scripted_post(
        {
            "create_voice": (
                200,
                {"output": {"voice_id": "voice-1"}, "usage": {"count": 1}},
            ),
            # 一直部署中，模拟“建好了但还没 ready”
            "query_voice": (200, {"output": {"status": "DEPLOYING"}}),
        }
    )
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        row, created = bailian_voices.ensure_voice(db, 1, SAMPLE)
        assert created is True
        assert row.voice_id == "voice-1"
        assert row.status == "creating"

        again, created_again = bailian_voices.ensure_voice(db, 1, SAMPLE)

    assert created_again is False
    assert again.voice_id == "voice-1"
    # 超时只能继续查，绝不能重建，否则会再扣 0.01
    assert _actions(calls).count("create_voice") == 1
    assert _actions(calls).count("query_voice") >= 2


def test_create_timeout_adopts_orphan_voice(client, monkeypatch) -> None:
    monkeypatch.setattr(bailian_voices, "POLL_ATTEMPTS", 2)
    monkeypatch.setattr(bailian_voices, "_sleep", lambda _seconds: None)

    def create(_payload):
        raise httpx.ReadTimeout("create timed out")

    post, calls = _scripted_post(
        {
            "create_voice": create,
            "list_voice": (
                200,
                {
                    "output": {
                        "voice_list": [
                            {"voice_id": "voice-orphan", "status": "OK"}
                        ]
                    }
                },
            ),
            "query_voice": (200, {"output": {"status": "OK"}}),
        }
    )
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        row, created = bailian_voices.ensure_voice(db, 1, SAMPLE)

    # 已经扣过钱但响应丢了：靠 prefix 把孤儿音色认领回来，不重复创建
    assert created is True
    assert row.voice_id == "voice-orphan"
    assert row.status == "ok"
    assert _actions(calls).count("create_voice") == 1
    assert "list_voice" in _actions(calls)


def test_upstream_limit_message_is_not_treated_as_hard_cap(client, monkeypatch) -> None:
    """音色数量没有硬上限：上游返回限额文案也只是普通失败，可重试。"""
    post, calls = _scripted_post(
        {
            "create_voice": (
                400,
                {"code": "LimitExceeded", "message": "自定义音色数量已达上限"},
            ),
        }
    )
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        with pytest.raises(ProviderError) as error:
            bailian_voices.ensure_voice(db, 1, SAMPLE)
        row = db.scalar(
            select(BailianVoice).where(BailianVoice.user_id == 1)
        )

    assert row is not None
    assert row.status == "failed"
    # 普通失败：累计次数，允许用户换音频或稍后重试
    assert row.attempt == 1
    assert "1000" not in str(error.value)
    assert _actions(calls).count("create_voice") == 1


def test_failed_voice_stops_at_max_attempts(client, monkeypatch) -> None:
    """连续失败达到上限后不再调上游，避免无限扣费。"""
    monkeypatch.setattr(bailian_voices, "MAX_ATTEMPTS", 2)
    post, calls = _scripted_post(
        {"create_voice": (400, {"message": "参考音频质量不合格"})}
    )
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        for _ in range(2):
            with pytest.raises(ProviderError):
                bailian_voices.ensure_voice(db, 1, SAMPLE)
        with pytest.raises(ProviderError) as error:
            bailian_voices.ensure_voice(db, 1, SAMPLE)

    assert "次数过多" in str(error.value)
    assert _actions(calls).count("create_voice") == 2


def test_fingerprint_isolated_per_user(client, monkeypatch) -> None:
    post, calls = _scripted_post(
        {
            "create_voice": (
                200,
                {"output": {"voice_id": "voice-1"}, "usage": {"count": 1}},
            ),
            "query_voice": (200, {"output": {"status": "OK"}}),
        }
    )
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        bailian_voices.ensure_voice(db, 1, SAMPLE)

    post2, calls2 = _scripted_post(
        {
            "create_voice": (
                200,
                {"output": {"voice_id": "voice-2"}, "usage": {"count": 1}},
            ),
            "query_voice": (200, {"output": {"status": "OK"}}),
        }
    )
    monkeypatch.setattr(bailian_voices, "_post", post2)

    with SessionLocal() as db:
        row, created = bailian_voices.ensure_voice(db, 2, SAMPLE)

    assert created is True
    assert row.voice_id == "voice-2"
    assert _actions(calls2).count("create_voice") == 1


def test_create_payload_uses_detected_audio_mime() -> None:
    wav = bailian_voices._create_payload(
        b"RIFF\x00\x00\x00\x00WAVEfmt ", "d1", "qwen-audio-3.1-tts-flash"
    )
    assert wav["input"]["audio"].startswith("data:audio/wav;base64,")

    mp3 = bailian_voices._create_payload(
        b"ID3\x04\x00\x00\x00", "d1", "qwen-audio-3.1-tts-flash"
    )
    assert mp3["input"]["audio"].startswith("data:audio/mpeg;base64,")

    m4a = bailian_voices._create_payload(
        b"\x00\x00\x00\x18ftypM4A ", "d1", "qwen-audio-3.1-tts-flash"
    )
    assert m4a["input"]["audio"].startswith("data:audio/mp4;base64,")


def test_successful_create_persists_sample(client, monkeypatch) -> None:
    post, _calls = _scripted_post(
        {
            "create_voice": (
                200,
                {"output": {"voice_id": "voice-1"}, "usage": {"count": 1}},
            ),
            "query_voice": (200, {"output": {"status": "OK"}}),
        }
    )
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        row, created = bailian_voices.ensure_voice(db, 1, SAMPLE)
        relative = row.sample_path

    assert created is True
    assert relative, "创建成功后必须记录样本路径"
    from app import voice_store

    assert voice_store.read(relative) == SAMPLE


def test_resolve_rejects_model_mismatch(client, monkeypatch) -> None:
    post, _calls = _scripted_post(
        {
            "create_voice": (
                200,
                {"output": {"voice_id": "voice-1"}, "usage": {"count": 1}},
            ),
            "query_voice": (200, {"output": {"status": "OK"}}),
        }
    )
    monkeypatch.setattr(bailian_voices, "_post", post)
    with SessionLocal() as db:
        bailian_voices.ensure_voice(db, 1, SAMPLE)

    monkeypatch.setattr(
        bailian_voices, "current_model", lambda: "qwen-audio-3.1-tts-plus"
    )
    with SessionLocal() as db:
        with pytest.raises(ProviderError) as error:
            bailian_voices.resolve_voice_id(db, 1, "bv_1")

    assert "模型" in str(error.value)
