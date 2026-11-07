"""钱包流水、AI 用量明细与后台统计。"""

from __future__ import annotations

import dataclasses
import time
from types import SimpleNamespace

import pytest

from app.billing import credits, usage
from app.config import settings
from app.providers import newapi_admin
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
    # 任务先落 done、随后才写用量账本，轮询等待结算事务完成。
    deadline = time.time() + 5.0
    while body["total"] < 2 and time.time() < deadline:
        time.sleep(0.02)
        body = client.get("/api/v1/usage", headers=auth).json()
    assert body["total"] == 2
    row = body["usage"][0]
    assert row["task_id"] == finished["task_id"]
    assert row["modality"] == "image"
    assert row["type"] == "image"
    assert row["type_label"] == "图片生成"
    assert row["qty"] == 1
    assert row["points"] == 12
    assert row["model"] == "mock"

    info = client.get("/api/v1/userinfo", headers=auth).json()
    assert info["usage"] == {
        "today_points": 24,
        "total_points": 24,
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
    assert items[0]["type"] == "image"
    assert items[0]["type_label"] == "图片生成"
    assert items[0]["calls"] == 2
    assert items[0]["points"] == 24

    listed = client.get("/api/v1/admin/users", headers=admin_auth).json()
    target = next(
        row for row in listed["users"] if row["id"] == created["user"]["id"]
    )
    assert target["usage_total_points"] == 24
    assert target["usage_total_calls"] == 2


def test_task_settlement_notes_use_usage_type(client):
    created = register(client)
    auth = headers(created["token"])
    user_id = created["user"]["id"]

    image = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "image",
            "payload": {"pages": [{"number": 1, "prompt": "第一页"}]},
        },
    )
    assert image.status_code == 200, image.text
    finished = wait_task(client, created["token"], image.json()["task_id"])
    assert finished["status"] == "done", finished

    outline = client.post(
        "/api/v1/books/outline",
        headers=auth,
        json={"theme": "森林运动会", "page_count": 3},
    )
    assert outline.status_code == 200, outline.text

    consume_notes = [
        row.note for row in wallet_rows(user_id) if row.type == "consume"
    ]
    deadline = time.time() + 5.0
    while len(consume_notes) < 2 and time.time() < deadline:
        time.sleep(0.02)
        consume_notes = [
            row.note for row in wallet_rows(user_id) if row.type == "consume"
        ]
    assert consume_notes == ["图片生成", "文本生成"]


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


def _real_usage_env(monkeypatch, *, points_per_yuan: int = 100) -> None:
    """真实模式：上游日志固定 60000 quota（= 0.12 元），不联网。"""
    monkeypatch.setattr(
        usage,
        "settings",
        SimpleNamespace(
            mock_providers=False,
            points_per_yuan=points_per_yuan,
            newapi_quota_per_unit=500000,
            newapi_price_per_unit=1,
        ),
    )
    monkeypatch.setattr(
        newapi_admin,
        "settings",
        dataclasses.replace(
            settings,
            mock_providers=False,
            points_per_yuan=points_per_yuan,
            newapi_quota_per_unit=500000.0,
            newapi_price_per_unit=1.0,
        ),
    )
    monkeypatch.setattr(newapi_admin, "get_quota_per_unit", lambda: 500000.0)
    # 真实模式的结算测试不得联网：默认没有牌价，成本记 0（不再回退 quota）。
    monkeypatch.setattr(newapi_admin, "get_pricing_items", lambda: [])
    monkeypatch.setattr(
        newapi_admin,
        "get_request_log",
        lambda request_id: {
            "quota": 60000,
            "prompt_tokens": 0,
            "completion_tokens": 0,
        },
    )


def _use_pricing(monkeypatch, items: list[dict]) -> None:
    monkeypatch.setattr(newapi_admin, "get_pricing_items", lambda: list(items))


def test_resolve_usage_real_mode_without_pricing_keeps_cost_zero(monkeypatch):
    _real_usage_env(monkeypatch)
    actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "gpt-image-x",
                "qty": 1,
                "request_id": "r1",
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=100,
    )
    assert actual == 12
    assert len(entries) == 1
    entry = entries[0]
    assert entry["points"] == 12
    # quota=60000 只影响积分，不再换算成上游成本。
    assert entry["cost_yuan"] == 0.0
    assert entry["cost_points"] == 0.0
    assert entry["upstream_quota"] == 60000


def test_resolve_usage_ratio_argument_overrides_settings(monkeypatch):
    # settings 仍是 100，但显式传 50，积分与成本积分必须按 50 计算。
    _real_usage_env(monkeypatch, points_per_yuan=100)
    actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "gpt-image-x",
                "qty": 1,
                "request_id": "r1",
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=50,
    )
    assert actual == 6
    entry = entries[0]
    assert entry["points"] == 6
    assert entry["cost_yuan"] == 0.0
    assert entry["cost_points"] == 0.0


def test_resolve_usage_fallback_keeps_cost_zero(monkeypatch):
    # 拿不到上游日志时按预扣额分摊，没有真实成本，成本保持 0。
    _real_usage_env(monkeypatch)
    monkeypatch.setattr(newapi_admin, "get_request_log", lambda request_id: None)
    actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "gpt-image-x",
                "qty": 1,
                "request_id": "r1",
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=100,
    )
    assert actual == 12
    entry = entries[0]
    assert entry["points"] == 12
    assert entry["cost_yuan"] == 0.0
    assert entry["cost_points"] == 0.0
    assert entry["upstream_quota"] is None


def test_settle_persists_upstream_cost(client, monkeypatch):
    created = register(client)
    user_id = created["user"]["id"]
    _real_usage_env(monkeypatch)
    _use_pricing(
        monkeypatch,
        [{"model_name": "gpt-image-x", "billing_expr": 'tier("base", fixed(1))'}],
    )
    _actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "gpt-image-x",
                "qty": 1,
                "request_id": "r1",
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=100,
    )
    credits.reserve(user_id, 12, "task-usage-cost")
    credits.settle(user_id, "task-usage-cost", 12, usage=entries)

    rows = usage_rows(user_id)
    assert len(rows) == 1
    assert rows[0].cost_yuan == pytest.approx(1.0)
    assert rows[0].cost_points == pytest.approx(100.0)
    assert rows[0].upstream_quota == pytest.approx(60000)


def test_resolve_usage_pricing_overrides_quota_cost(monkeypatch):
    # 牌价 fixed(1) = 1 元/次；扣费仍按 quota（60000 → 12 积分）。
    _real_usage_env(monkeypatch)
    _use_pricing(
        monkeypatch,
        [{"model_name": "img-priced", "billing_expr": 'tier("base", fixed(1))'}],
    )
    actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "img-priced",
                "qty": 1,
                "request_id": "r1",
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=100,
    )
    assert actual == 12
    entry = entries[0]
    assert entry["points"] == 12
    assert entry["cost_yuan"] == pytest.approx(1.0)
    assert entry["cost_points"] == pytest.approx(100.0)
    assert entry["upstream_quota"] == pytest.approx(60000)


@pytest.mark.parametrize("quota", [60000, 0])
def test_resolve_usage_cost_is_independent_of_quota(monkeypatch, quota):
    # 同样的牌价，quota 无论多少，上游成本都不变。
    _real_usage_env(monkeypatch)
    monkeypatch.setattr(
        newapi_admin,
        "get_request_log",
        lambda request_id: {
            "quota": quota,
            "prompt_tokens": 0,
            "completion_tokens": 0,
        },
    )
    _use_pricing(
        monkeypatch,
        [{"model_name": "img-priced", "billing_expr": 'tier("base", fixed(1))'}],
    )
    _actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "img-priced",
                "qty": 1,
                "request_id": "r1",
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=100,
    )
    assert entries[0]["cost_yuan"] == pytest.approx(1.0)
    assert entries[0]["upstream_quota"] == pytest.approx(quota)


def test_resolve_usage_text_pricing_uses_tokens(monkeypatch):
    # 文本按 p * 2 + c * 8 元/百万 token 计算，quota 扣费保持原逻辑。
    _real_usage_env(monkeypatch)
    monkeypatch.setattr(
        newapi_admin,
        "get_request_log",
        lambda request_id: {
            "quota": 60000,
            "prompt_tokens": 1000,
            "completion_tokens": 500,
        },
    )
    _use_pricing(
        monkeypatch,
        [{"model_name": "txt", "billing_expr": 'tier("base", p * 2 + c * 8)'}],
    )
    actual, entries = usage.resolve_usage(
        [{"modality": "text", "model": "txt", "qty": 1500, "request_id": "t1"}],
        task_type="text",
        units=1,
        unit_price=1,
        reserved=5,
        ratio=100,
    )
    assert actual == 12
    entry = entries[0]
    assert entry["points"] == 12
    assert entry["cost_yuan"] == pytest.approx(0.006)
    assert entry["cost_points"] == pytest.approx(0.6)


def test_resolve_usage_text_cost_ignores_quota(monkeypatch):
    # quota=0 时积分走预扣额回退，但文本成本仍严格按 token 计算。
    _real_usage_env(monkeypatch)
    monkeypatch.setattr(
        newapi_admin,
        "get_request_log",
        lambda request_id: {
            "quota": 0,
            "prompt_tokens": 1000,
            "completion_tokens": 500,
        },
    )
    _use_pricing(
        monkeypatch,
        [{"model_name": "txt", "billing_expr": 'tier("base", p * 2 + c * 8)'}],
    )
    _actual, entries = usage.resolve_usage(
        [{"modality": "text", "model": "txt", "qty": 1500, "request_id": "t1"}],
        task_type="text",
        units=1,
        unit_price=1,
        reserved=5,
        ratio=100,
    )
    assert entries[0]["cost_yuan"] == pytest.approx(0.006)
    assert entries[0]["cost_points"] == pytest.approx(0.6)


def test_resolve_usage_image_facts_feed_billing_expr(monkeypatch):
    # 图片档位由调用快照里的 facts 提供，1K 单图 = 0.12 元。
    _real_usage_env(monkeypatch)
    _use_pricing(
        monkeypatch,
        [
            {
                "model_name": "img-1k",
                "billing_expr": (
                    'tier("base", u("images_up_to_1_5k") * 0.12'
                    ' + u("images_above_1_5k") * 0.3'
                    ' + u("input_images") * 0)'
                ),
            }
        ],
    )
    _actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "img-1k",
                "qty": 1,
                "request_id": "r1",
                "facts": {
                    "images_up_to_1_5k": 1,
                    "images_above_1_5k": 0,
                    "input_images": 1,
                },
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=100,
    )
    assert entries[0]["cost_yuan"] == pytest.approx(0.12)
    assert entries[0]["cost_points"] == pytest.approx(12)


def test_resolve_usage_without_pricing_keeps_cost_zero(monkeypatch):
    _real_usage_env(monkeypatch)
    _use_pricing(monkeypatch, [])
    _actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "img-no-price",
                "qty": 1,
                "request_id": "r1",
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=100,
    )
    # 没有牌价时成本记 0，绝不拿 quota（60000）顶替成 0.12。
    assert entries[0]["cost_yuan"] == 0.0
    assert entries[0]["cost_points"] == 0.0


def test_resolve_usage_pricing_error_keeps_cost_zero(monkeypatch):
    _real_usage_env(monkeypatch)

    def _raise_pricing():
        raise newapi_admin.NewAPIError("价目表不可用")

    monkeypatch.setattr(newapi_admin, "get_pricing_items", _raise_pricing)
    _actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "img-no-price",
                "qty": 1,
                "request_id": "r1",
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=100,
    )
    assert entries[0]["cost_yuan"] == 0.0


def test_resolve_usage_model_not_in_pricing_keeps_cost_zero(monkeypatch):
    _real_usage_env(monkeypatch)
    _use_pricing(
        monkeypatch,
        [{"model_name": "other-model", "billing_expr": 'tier("base", fixed(1))'}],
    )
    _actual, entries = usage.resolve_usage(
        [
            {
                "modality": "image",
                "model": "img-no-price",
                "qty": 1,
                "request_id": "r1",
            }
        ],
        task_type="image",
        units=1,
        unit_price=0.12,
        reserved=12,
        ratio=100,
    )
    assert entries[0]["cost_yuan"] == 0.0
