"""语音按秒结算：用量明细要写入秒数、元单价、比例与成本。"""

from __future__ import annotations

import time

import dataclasses

import pytest

from helpers import admin_login, grant, headers, register, wait_task, wallet_rows

from app.config import settings
from app.db import SessionLocal
from app.models import AiUsageLedger
from app.providers.base import TtsResult
from app.providers.mock import silent_wav


class FakeTts:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.calls = 0

    def synthesize(
        self, text: str, voice_ref: str | None = None, references: list | None = None
    ) -> TtsResult:
        self.calls += 1
        return TtsResult(audio=silent_wav(0.01, 8000), duration_seconds=self.seconds)


class LegacyBytesTts:
    """老契约：只返回 bytes，没有时长。"""

    def synthesize(
        self, text: str, voice_ref: str | None = None, references: list | None = None
    ) -> bytes:
        return silent_wav(0.01, 8000)


def _auth(client) -> tuple[str, dict[str, str], int]:
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 1100
    return created["token"], headers(created["token"]), user_id


def test_tts_settles_by_seconds(client, monkeypatch) -> None:
    token, auth, user_id = _auth(client)
    provider = FakeTts(3.0)
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider", lambda api_key=None, choice=None: provider
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {
                "items": [
                    {"number": 1, "text": "第一页"},
                    {"number": 2, "text": "第二页"},
                ]
            },
        },
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, token, response.json()["task_id"])
    assert task["status"] == "done", task

    # 2 段 × 3 秒 = 6 秒；6 × 0.05 元/秒 × 100 = 30 积分
    assert task["result"]["seconds"] == pytest.approx(6.0)
    assert task["settled"] == 30

    with SessionLocal() as db:
        rows = db.query(AiUsageLedger).order_by(AiUsageLedger.id).all()

    # 任务先落 done、随后才写用量账本，轮询等待结算事务完成，避免时序抖动。
    deadline = time.time() + 5.0
    while len(rows) < 2 and time.time() < deadline:
        time.sleep(0.02)
        with SessionLocal() as db:
            rows = db.query(AiUsageLedger).order_by(AiUsageLedger.id).all()

    assert len(rows) == 2
    row = rows[0]
    assert row.modality == "tts"
    assert row.unit == "second"
    assert float(row.qty) == pytest.approx(3.0)
    assert float(row.price_yuan) == pytest.approx(0.05)
    assert row.ratio_snapshot == 100
    assert row.points == 15
    assert float(row.cost_yuan) == pytest.approx(3.0 * 0.01667, rel=1e-6)
    assert float(row.cost_points) == pytest.approx(3.0 * 0.01667 * 100, rel=1e-6)

    # 钱包消费备注按用量类型区分，不再笼统写「任务结算」。
    notes = [
        txn.note for txn in wallet_rows(user_id) if txn.type == "consume"
    ]
    assert notes == ["音频生成"]


def test_tts_passes_references_to_provider(client, monkeypatch) -> None:
    token, auth, _user_id = _auth(client)

    class RefTts(FakeTts):
        def __init__(self) -> None:
            super().__init__(2.0)
            self.seen: list[object] = []

        def synthesize(self, text, voice_ref=None, references=None):
            self.seen.append(references)
            return super().synthesize(text, voice_ref)

    provider = RefTts()
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider", lambda api_key=None, choice=None: provider
    )

    refs = [{"audio_url": "https://example.com/mom.wav"}]
    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {"references": refs, "items": [{"text": "第一页"}]},
        },
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, token, response.json()["task_id"])
    assert task["status"] == "done", task
    assert provider.seen == [refs]


def test_tts_uses_configured_concurrency(client, monkeypatch) -> None:
    token, auth, _user_id = _auth(client)
    admin_auth = headers(admin_login(client)["token"])
    assert (
        client.put(
            "/api/v1/admin/settings", headers=admin_auth, json={"audio_concurrency": 3}
        ).status_code
        == 200
    )

    seen: list[int] = []

    def fake_run_many(fn, items, workers=5):
        seen.append(int(workers))
        return [fn(item) for item in items]

    monkeypatch.setattr("app.billing.concurrency.run_many", fake_run_many)
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider", lambda api_key=None, choice=None: FakeTts(2.0)
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {
                "items": [{"text": f"第{i}页"} for i in range(1, 5)],
            },
        },
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, token, response.json()["task_id"])
    assert task["status"] == "done", task
    assert seen == [3]


def test_legacy_bytes_provider_still_settles(client, monkeypatch) -> None:
    token, auth, _user_id = _auth(client)
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider", lambda api_key=None, choice=None: LegacyBytesTts()
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={"type": "tts", "payload": {"items": [{"text": "没有时长的老实现"}]}},
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, token, response.json()["task_id"])
    assert task["status"] == "done", task
    assert task["result"]["seconds"] > 0

    with SessionLocal() as db:
        rows = db.query(AiUsageLedger).all()
    assert len(rows) == 1
    assert rows[0].unit == "second"
    assert rows[0].points > 0


def test_ledger_records_the_selected_provider_model(client, monkeypatch) -> None:
    token, auth, _user_id = _auth(client)
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider",
        lambda api_key=None, choice=None: FakeTts(2.0),
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {"provider": "doubao", "items": [{"text": "豆包音色"}]},
        },
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, token, response.json()["task_id"])
    assert task["status"] == "done", task

    with SessionLocal() as db:
        row = db.query(AiUsageLedger).one()
    # 不能用 new-api 或 mock 的模型名冒充豆包
    assert row.model == settings.doubao_audio_model


def test_external_tts_does_not_require_a_newapi_token(client, monkeypatch) -> None:
    """只用豆包/百炼时，不应该因为没配 new-api 而失败。"""
    token, auth, _user_id = _auth(client)
    monkeypatch.setattr(
        "app.tasks.queue.settings",
        dataclasses.replace(settings, mock_providers=False),
    )
    called: list[int] = []

    def fail_ensure(user, db):
        called.append(user.id)
        raise AssertionError("直连语音不应初始化 new-api 令牌")

    monkeypatch.setattr(
        "app.tasks.queue.newapi_admin.ensure_user_token", fail_ensure
    )
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider",
        lambda api_key=None, choice=None: FakeTts(2.0),
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {"provider": "doubao", "items": [{"text": "直连语音"}]},
        },
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, token, response.json()["task_id"])
    assert task["status"] == "done", task
    assert called == []
