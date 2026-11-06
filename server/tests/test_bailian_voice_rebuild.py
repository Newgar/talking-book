"""音色重建：用已落盘样本换一个新 voice_id，音色正常时是空操作。"""

from __future__ import annotations

import base64

import pytest
from helpers import grant, headers, register
from sqlalchemy import select

from app.billing import credits
from app.db import SessionLocal
from app.models import BailianVoice
from app.providers import bailian_voices
from app.providers.base import ProviderError

SAMPLE = b"RIFF-rebuild-wav-sample"


def _scripted_post(voice_ids: list[str]):
    calls: list[dict] = []
    remaining = list(voice_ids)

    def post(url, request_headers, payload, timeout):
        calls.append(payload)
        action = payload["input"]["action"]
        if action == "create_voice":
            voice_id = remaining.pop(0) if remaining else "voice-extra"
            return 200, {"output": {"voice_id": voice_id}, "usage": {"count": 1}}
        if action == "query_voice":
            return 200, {"output": {"status": "OK"}}
        raise AssertionError(f"未预期的 action：{action}")

    return post, calls


def _actions(calls: list[dict]) -> list[str]:
    return [call["input"]["action"] for call in calls]


def test_rebuild_uses_stored_sample(client, monkeypatch) -> None:
    post, calls = _scripted_post(["voice-1", "voice-2"])
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        row, _created = bailian_voices.ensure_voice(db, 1, SAMPLE)
        key = f"bv_{row.id}"
        bailian_voices.mark_voice_missing(db, 1, key)

        rebuilt, created = bailian_voices.rebuild_voice(db, 1, key)

    assert created is True
    assert rebuilt.voice_id == "voice-2"
    assert rebuilt.status == "ok"
    assert _actions(calls).count("create_voice") == 2


def test_rebuild_is_noop_when_voice_is_ok(client, monkeypatch) -> None:
    post, calls = _scripted_post(["voice-1"])
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        row, _created = bailian_voices.ensure_voice(db, 1, SAMPLE)
        key = f"bv_{row.id}"
        again, created = bailian_voices.rebuild_voice(db, 1, key)

    assert created is False
    assert again.voice_id == "voice-1"
    assert _actions(calls).count("create_voice") == 1


def test_rebuild_without_sample_raises(client, monkeypatch) -> None:
    with SessionLocal() as db:
        row = BailianVoice(
            user_id=1,
            fingerprint="f" * 64,
            target_model=bailian_voices.current_model(),
            status="failed",
            sample_sha256="s" * 64,
            attempt=0,
            create_cost_yuan=0.0,
        )
        db.add(row)
        db.commit()
        key = f"bv_{row.id}"

    with SessionLocal() as db:
        with pytest.raises(ProviderError) as error:
            bailian_voices.rebuild_voice(db, 1, key)

    assert "参考音频" in str(error.value)


def test_rebuild_rejects_other_users_voice(client, monkeypatch) -> None:
    post, _calls = _scripted_post(["voice-1"])
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        row, _created = bailian_voices.ensure_voice(db, 1, SAMPLE)
        key = f"bv_{row.id}"
        with pytest.raises(ProviderError):
            bailian_voices.rebuild_voice(db, 2, key)


def test_rebuild_moves_voice_to_current_model(client, monkeypatch) -> None:
    post, calls = _scripted_post(["voice-1", "voice-2"])
    monkeypatch.setattr(bailian_voices, "_post", post)

    with SessionLocal() as db:
        row, _created = bailian_voices.ensure_voice(db, 1, SAMPLE)
        key = f"bv_{row.id}"
        bailian_voices.mark_voice_missing(db, 1, key)

    monkeypatch.setattr(
        bailian_voices, "current_model", lambda: "qwen-audio-3.1-tts-plus"
    )
    with SessionLocal() as db:
        rebuilt, created = bailian_voices.rebuild_voice(db, 1, key)

    assert created is True
    assert rebuilt.target_model == "qwen-audio-3.1-tts-plus"
    create_calls = [
        call for call in calls if call["input"]["action"] == "create_voice"
    ]
    assert create_calls[-1]["input"]["target_model"] == "qwen-audio-3.1-tts-plus"


def test_rebuild_endpoint_charges_once(client, monkeypatch) -> None:
    post, calls = _scripted_post(["voice-1", "voice-2"])
    monkeypatch.setattr(bailian_voices, "_post", post)

    created = register(client)
    token = created["token"]
    user_id = created["user"]["id"]
    auth = headers(token)
    grant(user_id, 100)

    sample = base64.b64encode(SAMPLE).decode()
    first = client.post("/api/v1/voices", headers=auth, json={"sample": sample})
    assert first.status_code == 200, first.text
    key = first.json()["voice"]["voice_key"]
    before = credits.balance_of(user_id)

    with SessionLocal() as db:
        bailian_voices.mark_voice_missing(db, user_id, key)

    rebuilt = client.post(f"/api/v1/voices/{key}/rebuild", headers=auth)
    assert rebuilt.status_code == 200, rebuilt.text
    assert rebuilt.json()["charged"] == 1
    assert rebuilt.json()["voice"]["voice_id"] == "voice-2"
    assert credits.balance_of(user_id) == before - 1

    # 已经正常了，再点一次不能重复扣费
    again = client.post(f"/api/v1/voices/{key}/rebuild", headers=auth)
    assert again.status_code == 200, again.text
    assert again.json()["charged"] == 0
    assert credits.balance_of(user_id) == before - 1
    assert _actions(calls).count("create_voice") == 2


def test_rebuild_endpoint_rejects_other_users_voice(client, monkeypatch) -> None:
    post, _calls = _scripted_post(["voice-1"])
    monkeypatch.setattr(bailian_voices, "_post", post)

    owner = register(client)
    grant(owner["user"]["id"], 100)
    first = client.post(
        "/api/v1/voices",
        headers=headers(owner["token"]),
        json={"sample": base64.b64encode(SAMPLE).decode()},
    )
    key = first.json()["voice"]["voice_key"]

    other = register(client)
    response = client.post(
        f"/api/v1/voices/{key}/rebuild", headers=headers(other["token"])
    )
    assert response.status_code == 404

    with SessionLocal() as db:
        rows = db.scalars(select(BailianVoice)).all()
    assert len(rows) == 1


def test_concurrent_rebuild_creates_once(client, monkeypatch) -> None:
    import threading
    import time

    post, calls = _scripted_post(["voice-1", "voice-2"])
    original = post

    def slow_post(url, request_headers, payload, timeout):
        if payload["input"]["action"] == "create_voice":
            time.sleep(0.05)
        return original(url, request_headers, payload, timeout)

    monkeypatch.setattr(bailian_voices, "_post", slow_post)

    with SessionLocal() as db:
        row, _created = bailian_voices.ensure_voice(db, 1, SAMPLE)
        key = f"bv_{row.id}"
        bailian_voices.mark_voice_missing(db, 1, key)

    results: list[bool] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            with SessionLocal() as db:
                _row, created = bailian_voices.rebuild_voice(db, 1, key)
                results.append(created)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors, errors
    assert sorted(results) == [False, True]
    assert _actions(calls).count("create_voice") == 2
