"""钱包流水、AI 用量明细与后台统计。"""

from __future__ import annotations

from app.billing import credits
from app.providers.newapi_admin import quota_to_points
from helpers import (
    INITIAL_POINTS,
    admin_login,
    balance_of,
    headers,
    register,
    usage_rows,
    wait_task,
    wallet_rows,
)


def test_wallet_ledger_and_admin_adjustments(client):
    created = register(client)
    user_id = created["user"]["id"]
    admin = admin_login(client)
    auth = headers(admin["token"])

    plus = client.post(
        f"/api/v1/admin/users/{user_id}/points",
        headers=auth,
        json={"amount": 250, "note": "活动充值"},
    )
    assert plus.status_code == 200, plus.text
    minus = client.post(
        f"/api/v1/admin/users/{user_id}/points",
        headers=auth,
        json={"amount": -50, "note": "人工扣减"},
    )
    assert minus.status_code == 200, minus.text
    assert minus.json()["points_balance"] == INITIAL_POINTS + 200
    assert balance_of(client, created["token"]) == INITIAL_POINTS + 200

    ledger = client.get(
        "/api/v1/wallet/ledger", headers=headers(created["token"])
    )
    assert ledger.status_code == 200, ledger.text
    body = ledger.json()
    assert body["balance"] == INITIAL_POINTS + 200
    assert [row["type"] for row in body["ledger"]] == [
        "adjust",
        "recharge",
        "recharge",
    ]
    assert body["ledger"][0]["amount_points"] == -50

    rows = wallet_rows(user_id)
    assert [row.amount_points for row in rows] == [INITIAL_POINTS, 250, -50]


def test_usage_ledger_written_after_task(client):
    created = register(client)
    auth = headers(created["token"])
    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "image",
            "payload": {
                "pages": [
                    {"number": 1, "prompt": "第一页"},
                    {"number": 2, "prompt": "第二页"},
                ]
            },
        },
    )
    assert response.status_code == 200, response.text
    finished = wait_task(client, created["token"], response.json()["task_id"])
    assert finished["status"] == "done", finished

    detail = client.get("/api/v1/usage", headers=auth)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["total"] == 2
    row = body["usage"][0]
    assert row["task_id"] == finished["task_id"]
    assert row["modality"] == "image"
    assert row["qty"] == 1
    assert row["points"] == 10
    assert row["model"] == "mock"

    info = client.get("/api/v1/userinfo", headers=auth).json()
    assert info["usage"] == {
        "today_points": 20,
        "total_points": 20,
        "today_calls": 2,
        "total_calls": 2,
    }
    assert info["recent_usage"][0]["id"] == row["id"]

    admin = admin_login(client)
    admin_auth = headers(admin["token"])
    admin_usage = client.get(
        "/api/v1/admin/usage",
        headers=admin_auth,
        params={"user_id": created["user"]["id"], "modality": "image"},
    )
    assert admin_usage.status_code == 200
    assert admin_usage.json()["total"] == 2

    stats = client.get(
        "/api/v1/admin/usage/stats", headers=admin_auth, params={"days": 7}
    )
    assert stats.status_code == 200
    items = stats.json()["items"]
    assert len(items) == 1
    assert items[0]["modality"] == "image"
    assert items[0]["calls"] == 2
    assert items[0]["points"] == 20

    listed = client.get("/api/v1/admin/users", headers=admin_auth).json()
    target = next(
        row for row in listed["users"] if row["id"] == created["user"]["id"]
    )
    assert target["usage_total_points"] == 20
    assert target["usage_total_calls"] == 2


def test_settle_writes_each_usage_row(client):
    created = register(client)
    user_id = created["user"]["id"]
    credits.reserve(user_id, 10, "task-usage-real")
    result = credits.settle(
        user_id,
        "task-usage-real",
        8,
        usage=[
            {
                "modality": "text",
                "model": "gpt-test",
                "qty": 120,
                "points": 5,
                "price_snapshot": 0.05,
                "upstream_quota": 25000,
                "prompt_tokens": 80,
                "completion_tokens": 40,
                "request_id": "req-1",
            },
            {
                "modality": "text",
                "model": "gpt-test",
                "qty": 60,
                "points": 3,
                "price_snapshot": 0.05,
                "upstream_quota": 15000,
                "prompt_tokens": 50,
                "completion_tokens": 10,
                "request_id": "req-2",
            },
        ],
    )
    assert result["actual"] == 8
    rows = usage_rows(user_id)
    assert len(rows) == 2
    assert [row.request_id for row in rows] == ["req-1", "req-2"]
    assert sum(row.points for row in rows) == 8
    assert rows[0].prompt_tokens == 80
    assert rows[1].completion_tokens == 10


def test_quota_to_points_formula():
    assert quota_to_points(500000, 500000) == 100
    assert quota_to_points(250000, 500000) == 50
    assert quota_to_points(0, 500000) == 0
