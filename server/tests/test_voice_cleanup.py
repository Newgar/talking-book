"""音色绑定同步与孤儿回收。"""

from __future__ import annotations

import uuid
from datetime import timedelta

from helpers import grant, headers, register

from app.db import SessionLocal
from app.models import BailianVoice, utcnow
from app.providers import bailian_voices


def _row(
    db,
    *,
    voice_id: str,
    user_id: int = 1,
    bound: bool = False,
    created_days: float = 2,
    used_days: float | None = 5,
    status: str = "ok",
) -> BailianVoice:
    now = utcnow()
    row = BailianVoice(
        user_id=user_id,
        fingerprint=uuid.uuid4().hex,
        target_model="qwen-audio-3.1-tts-flash",
        status=status,
        sample_sha256="s" * 64,
        voice_id=voice_id,
        bound=bound,
        created_at=now - timedelta(days=created_days),
        last_used_at=None if used_days is None else now - timedelta(days=used_days),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_sync_replaces_bindings(client) -> None:
    with SessionLocal() as db:
        first = _row(db, voice_id="v1")
        second = _row(db, voice_id="v2")

        result = bailian_voices.sync_bindings(
            db, 1, [f"bv_{first.id}", "unknown"]
        )
        assert result == {"bound": 1, "unbound": 1}
        assert first.bound is True
        assert first.bound_at is not None
        assert second.bound is False

        cleared = bailian_voices.sync_bindings(db, 1, [])
        assert cleared == {"bound": 0, "unbound": 2}
        assert first.bound is False


def test_cleanup_deletes_only_unbound_old_voices(client, monkeypatch) -> None:
    deleted: list[str] = []
    monkeypatch.setattr(
        bailian_voices, "delete_voice", lambda voice_id: deleted.append(voice_id)
    )

    with SessionLocal() as db:
        old = _row(db, voice_id="v-old", created_days=2, used_days=5)
        fresh = _row(db, voice_id="v-fresh", created_days=0.5, used_days=None)
        used = _row(db, voice_id="v-used", created_days=5, used_days=1)
        bound = _row(db, voice_id="v-bound", bound=True, created_days=5, used_days=5)
        gone = _row(
            db, voice_id="v-deleted", created_days=5, used_days=5, status="deleted"
        )

        result = bailian_voices.cleanup_orphans(db, dry_run=False)
        assert result == {
            "candidates": 1,
            "deleted": 1,
            "failed": 0,
            "dry_run": False,
        }
        deleted_ids = {row.voice_id for row in (old, fresh, used, bound, gone)}
        assert deleted == ["v-old"]
        assert old.status == "deleted"
        assert old.deleted_at is not None
        for row in (fresh, used, bound):
            assert row.status != "deleted"
        assert deleted_ids == {"v-old", "v-fresh", "v-used", "v-bound", "v-deleted"}


def test_cleanup_dry_run_keeps_voice(client, monkeypatch) -> None:
    deleted: list[str] = []
    monkeypatch.setattr(
        bailian_voices, "delete_voice", lambda voice_id: deleted.append(voice_id)
    )

    with SessionLocal() as db:
        row = _row(db, voice_id="v-old", created_days=2, used_days=5)
        result = bailian_voices.cleanup_orphans(db, dry_run=True)

    assert result["candidates"] == 1
    assert result["deleted"] == 0
    assert deleted == []
    with SessionLocal() as db:
        assert db.get(BailianVoice, row.id).status == "ok"


def test_cleanup_keeps_row_when_delete_fails(client, monkeypatch) -> None:
    def boom(_voice_id: str) -> None:
        raise bailian_voices.ProviderError("上游失败")

    monkeypatch.setattr(bailian_voices, "delete_voice", boom)
    with SessionLocal() as db:
        row = _row(db, voice_id="v-old", created_days=2, used_days=5)
        result = bailian_voices.cleanup_orphans(db, dry_run=False)

    assert result["failed"] == 1
    with SessionLocal() as db:
        assert db.get(BailianVoice, row.id).status == "ok"


def test_sync_endpoint_marks_bound(client) -> None:
    created = register(client)
    user_id = created["user"]["id"]
    grant(user_id, 10)
    auth = headers(created["token"])

    with SessionLocal() as db:
        row = _row(db, voice_id="v1", user_id=user_id)

    response = client.post(
        "/api/v1/voices/sync",
        headers=auth,
        json={"voice_keys": [f"bv_{row.id}"]},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"bound": 1, "unbound": 0}

    with SessionLocal() as db:
        assert db.get(BailianVoice, row.id).bound is True
