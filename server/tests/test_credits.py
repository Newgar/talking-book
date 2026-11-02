"""积分账本：预扣、结算、退款、幂等与并发。"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

from app.billing import credits
from helpers import balance_of, grant, headers, ledger_rows, register


def test_credits_reserve_settle(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 100

    reserved = credits.reserve(user_id, 30, "task_settle_1")
    assert reserved["balance_after"] == 70
    assert balance_of(client, created["token"]) == 70

    settled = credits.settle(user_id, "task_settle_1", 20)
    assert settled["refund"] == 10
    assert settled["balance_after"] == 80

    rows = ledger_rows(user_id)
    assert [row.kind for row in rows] == ["adjust", "reserve", "settle"]
    assert rows[1].amount == -30
    assert rows[2].amount == 10


def test_task_idempotent(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 100

    credits.reserve(user_id, 30, "task_idem_1")
    credits.reserve(user_id, 30, "task_idem_1")  # 重复预扣不生效
    first = credits.settle(user_id, "task_idem_1", 20)
    second = credits.settle(user_id, "task_idem_1", 20)
    assert first["balance_after"] == 80
    assert second["idempotent"] is True
    assert balance_of(client, created["token"]) == 80

    rows = ledger_rows(user_id)
    assert [row.kind for row in rows] == ["adjust", "reserve", "settle"]
    assert len(rows) == 3


def test_credits_insufficient(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 10) == 10

    response = client.post(
        "/api/v1/tasks",
        headers=headers(created["token"]),
        json={
            "type": "image",
            "payload": {
                "pages": [
                    {"number": 1, "prompt": "a"},
                    {"number": 2, "prompt": "b"},
                    {"number": 3, "prompt": "c"},
                    {"number": 4, "prompt": "d"},
                ]
            },
        },
    )
    assert response.status_code == 402, response.text
    assert "积分不足" in response.json()["detail"]
    assert balance_of(client, created["token"]) == 10

    ledger = client.get("/api/v1/credits/ledger", headers=headers(created["token"]))
    assert ledger.status_code == 200
    assert ledger.json()["balance"] == 10
    assert [row["kind"] for row in ledger.json()["ledger"]] == ["adjust"]


def test_concurrent_reserve_never_negative(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 100

    task_ids = [f"concurrent-{uuid.uuid4()}" for _ in range(10)]

    def attempt(task_id: str) -> bool:
        try:
            credits.reserve(user_id, 30, task_id)
            return True
        except credits.InsufficientCredits:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(attempt, task_ids))

    assert sum(results) == 3
    final = credits.balance_of(user_id)
    assert final == 10
    assert final >= 0
    reserve_rows = [row for row in ledger_rows(user_id) if row.kind == "reserve"]
    assert len(reserve_rows) == 3


def test_refund_is_idempotent(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 100

    credits.reserve(user_id, 30, "task_refund_1")
    first = credits.refund(user_id, "task_refund_1")
    second = credits.refund(user_id, "task_refund_1")
    assert first["balance_after"] == 100
    assert second["idempotent"] is True
    assert credits.balance_of(user_id) == 100
    assert [row.kind for row in ledger_rows(user_id)] == ["adjust", "reserve", "refund"]
