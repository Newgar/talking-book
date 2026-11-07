"""积分账本：预扣、结算、退款、幂等与并发。"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

from app.billing import credits
from helpers import (
    INITIAL_POINTS,
    balance_of,
    grant,
    headers,
    ledger_rows,
    register,
    wallet_rows,
)


def _install_hook(monkeypatch, hook) -> list[int]:
    """装上假 hook 并收集收到的 user_id；monkeypatch 负责用例结束还原。"""
    calls: list[int] = []

    def recorder(user_id: int) -> None:
        calls.append(user_id)
        hook(user_id)

    monkeypatch.setattr(credits, "_balance_hook", recorder)
    return calls


def test_credits_reserve_settle(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100

    reserved = credits.reserve(user_id, 30, "task_settle_1")
    assert reserved["balance_after"] == INITIAL_POINTS + 70
    assert balance_of(client, created["token"]) == INITIAL_POINTS + 70

    settled = credits.settle(user_id, "task_settle_1", 20)
    assert settled["refund"] == 10
    assert settled["balance_after"] == INITIAL_POINTS + 80

    rows = ledger_rows(user_id)
    assert [row.kind for row in rows] == ["adjust", "reserve", "settle"]
    assert rows[1].amount == -30
    assert rows[2].amount == 10

    wallet = wallet_rows(user_id)
    assert [row.type for row in wallet] == ["recharge", "recharge", "consume"]
    assert wallet[-1].amount_points == -20
    assert wallet[-1].points_after == INITIAL_POINTS + 80


def test_task_idempotent(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100

    credits.reserve(user_id, 30, "task_idem_1")
    credits.reserve(user_id, 30, "task_idem_1")  # 重复预扣不生效
    first = credits.settle(user_id, "task_idem_1", 20)
    second = credits.settle(user_id, "task_idem_1", 20)
    assert first["balance_after"] == INITIAL_POINTS + 80
    assert second["idempotent"] is True
    assert balance_of(client, created["token"]) == INITIAL_POINTS + 80

    rows = ledger_rows(user_id)
    assert [row.kind for row in rows] == ["adjust", "reserve", "settle"]
    assert len(rows) == 3
    assert len([row for row in wallet_rows(user_id) if row.type == "consume"]) == 1


def test_credits_insufficient(client):
    created = register(client)
    auth = headers(created["token"])

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "image",
            "payload": {
                "pages": [
                    {"number": index, "prompt": f"page-{index}"}
                    for index in range(1, 102)
                ]
            },
        },
    )
    assert response.status_code == 402, response.text
    assert "积分不足" in response.json()["detail"]
    assert balance_of(client, created["token"]) == INITIAL_POINTS

    ledger = client.get("/api/v1/credits/ledger", headers=auth)
    assert ledger.status_code == 200
    assert ledger.json()["balance"] == INITIAL_POINTS
    assert ledger.json()["ledger"] == []


def test_concurrent_reserve_never_negative(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100

    task_ids = [f"concurrent-{uuid.uuid4()}" for _ in range(10)]

    def attempt(task_id: str) -> bool:
        try:
            credits.reserve(user_id, 360, task_id)
            return True
        except credits.InsufficientCredits:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(attempt, task_ids))

    assert sum(results) == 3
    final = credits.balance_of(user_id)
    assert final == 20
    assert final >= 0
    reserve_rows = [row for row in ledger_rows(user_id) if row.kind == "reserve"]
    assert len(reserve_rows) == 3


def test_refund_is_idempotent(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100

    credits.reserve(user_id, 30, "task_refund_1")
    first = credits.refund(user_id, "task_refund_1")
    second = credits.refund(user_id, "task_refund_1")
    assert first["balance_after"] == INITIAL_POINTS + 100
    assert second["idempotent"] is True
    assert credits.balance_of(user_id) == INITIAL_POINTS + 100
    assert [row.kind for row in ledger_rows(user_id)] == [
        "adjust",
        "reserve",
        "refund",
    ]
    assert wallet_rows(user_id)[-1].type == "adjust"


# ------------------------------------------------------------ 余额变动钩子


def test_balance_hook_fires_on_real_changes_only(client, monkeypatch):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100

    calls: list[int] = []
    monkeypatch.setattr(credits, "_balance_hook", calls.append)

    credits.reserve(user_id, 30, "task_hook_1")
    assert calls == [user_id]
    credits.reserve(user_id, 30, "task_hook_1")  # 幂等命中，不再触发
    assert calls == [user_id]

    credits.settle(user_id, "task_hook_1", 20)
    assert calls == [user_id, user_id]
    credits.settle(user_id, "task_hook_1", 20)  # 幂等命中，不再触发
    assert calls == [user_id, user_id]

    credits.reserve(user_id, 10, "task_hook_2")
    assert calls == [user_id, user_id, user_id]
    credits.refund(user_id, "task_hook_2")
    assert calls == [user_id, user_id, user_id, user_id]
    credits.refund(user_id, "task_hook_2")  # 幂等命中，不再触发
    assert calls == [user_id, user_id, user_id, user_id]

    credits.adjust(user_id, 5)
    assert calls == [user_id, user_id, user_id, user_id, user_id]


def test_recharge_triggers_balance_hook(client, monkeypatch):
    created = register(client)
    user_id = created["user"]["id"]

    calls: list[int] = []
    monkeypatch.setattr(credits, "_balance_hook", calls.append)

    result = credits.recharge(user_id, 50)
    assert result["balance_after"] == INITIAL_POINTS + 50
    assert calls == [user_id]


def test_balance_hook_failure_never_breaks_credits(client, monkeypatch):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100

    attempted: list[int] = []

    def boom(uid: int) -> None:
        attempted.append(uid)
        raise RuntimeError("模拟 new-api 同步失败")

    monkeypatch.setattr(credits, "_balance_hook", boom)

    reserved = credits.reserve(user_id, 30, "task_hook_fail")
    assert reserved["balance_after"] == INITIAL_POINTS + 70
    settled = credits.settle(user_id, "task_hook_fail", 20)
    assert settled["balance_after"] == INITIAL_POINTS + 80
    assert credits.balance_of(user_id) == INITIAL_POINTS + 80

    credits.reserve(user_id, 10, "task_hook_fail_refund")
    refunded = credits.refund(user_id, "task_hook_fail_refund")
    assert refunded["balance_after"] == INITIAL_POINTS + 80

    adjusted = credits.adjust(user_id, 5)
    assert adjusted["balance_after"] == INITIAL_POINTS + 85

    assert attempted == [user_id] * 5
    assert balance_of(client, created["token"]) == INITIAL_POINTS + 85
    assert [row.kind for row in ledger_rows(user_id)] == [
        "adjust",
        "reserve",
        "settle",
        "reserve",
        "refund",
        "adjust",
    ]
