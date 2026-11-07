"""后台接口、价目表、取消退款与临时资源 TTL。"""

from __future__ import annotations

import os
import time
import uuid

import pytest

from app.billing import credits
from app.db import SessionLocal
from app.models import Task
from app.tasks import store
from helpers import (
    INITIAL_POINTS,
    admin_login,
    asset_dir,
    balance_of,
    grant,
    headers,
    ledger_rows,
    make_admin,
    register,
)


def test_admin_requires_role(client):
    admin = admin_login(client)
    assert admin["user"]["role"] == "admin"

    normal = register(client)
    assert normal["user"]["role"] == "user"
    denied = client.get("/api/v1/admin/users", headers=headers(normal["token"]))
    assert denied.status_code == 403
    assert "管理员" in denied.json()["detail"]

    make_admin(normal["user"]["id"])
    allowed = client.get("/api/v1/admin/users", headers=headers(normal["token"]))
    assert allowed.status_code == 200
    assert "users" in allowed.json()

    created = client.post(
        "/api/v1/admin/users",
        headers=headers(normal["token"]),
        json={
            "email": f"staff-{uuid.uuid4().hex[:8]}@example.com",
            "password": "secret123",
            "role": "user",
            "initial_credits": 66,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["points_balance"] == 66

    target = register(client)
    adjusted = client.post(
        f"/api/v1/admin/users/{target['user']['id']}/points",
        headers=headers(normal["token"]),
        json={"amount": 50, "note": "活动赠送"},
    )
    assert adjusted.status_code == 200, adjusted.text
    assert adjusted.json()["points_balance"] == INITIAL_POINTS + 50

    detail = client.get(
        f"/api/v1/admin/users/{target['user']['id']}/credits",
        headers=headers(normal["token"]),
    )
    assert detail.status_code == 200
    assert detail.json()["balance"] == INITIAL_POINTS + 50

    wallet = client.get(
        "/api/v1/admin/wallet",
        headers=headers(normal["token"]),
        params={"user_id": target["user"]["id"]},
    )
    assert wallet.status_code == 200
    assert wallet.json()["ledger"][0]["amount_points"] == 50
    assert wallet.json()["ledger"][0]["type"] == "recharge"

    ledger = client.get(
        "/api/v1/admin/ledger",
        headers=headers(normal["token"]),
        params={"user_id": target["user"]["id"]},
    )
    assert ledger.status_code == 200
    assert ledger.json()["ledger"][0]["amount"] == 50

    listed = client.get("/api/v1/admin/users", headers=headers(normal["token"]))
    assert listed.status_code == 200
    target_row = next(
        row for row in listed.json()["users"] if row["id"] == target["user"]["id"]
    )
    assert target_row["points_balance"] == INITIAL_POINTS + 50
    assert target_row["usage_total_points"] == 0
    assert target_row["usage_total_calls"] == 0

    custom_price = client.post(
        "/api/v1/admin/prices",
        headers=headers(normal["token"]),
        json={
            "kind": "custom-test",
            "unit": "image",
            "unit_price_yuan": 3,
            "active": True,
        },
    )
    assert custom_price.status_code == 200
    assert custom_price.json()["unit_price_yuan"] == 3

    template = client.post(
        "/api/v1/admin/templates",
        headers=headers(normal["token"]),
        json={
            "id": "test-template",
            "name": "测试模板",
            "version": 2,
            "sha256": "a" * 64,
        },
    )
    assert template.status_code == 200
    templates = client.get("/api/v1/admin/templates", headers=headers(normal["token"]))
    assert any(item["id"] == "test-template" for item in templates.json()["templates"])


def test_prices_visible_to_user(client):
    created = register(client)
    response = client.get("/api/v1/prices", headers=headers(created["token"]))
    assert response.status_code == 200
    kinds = {item["kind"] for item in response.json()["prices"]}
    assert {"image", "text", "audio"} <= kinds
    assert all(item["unit_price_yuan"] >= 0 for item in response.json()["prices"])


def test_cancel_refunds_reserved(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100

    task_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(
            Task(
                id=task_id,
                user_id=user_id,
                type="image",
                status="pending",
                payload_json='{"prompt": "未开始"}',
                reserved=30,
            )
        )
        db.commit()
    credits.reserve(user_id, 30, task_id)
    assert balance_of(client, created["token"]) == INITIAL_POINTS + 70

    cancelled = client.post(
        f"/api/v1/tasks/{task_id}/cancel", headers=headers(created["token"])
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["refunded"] == 30
    assert balance_of(client, created["token"]) == INITIAL_POINTS + 100

    again = client.post(
        f"/api/v1/tasks/{task_id}/cancel", headers=headers(created["token"])
    )
    assert again.status_code == 409

    kinds = [row.kind for row in ledger_rows(user_id)]
    assert kinds == ["adjust", "reserve", "refund"]


def test_asset_cache_ttl(client):
    task_id = f"ttl-{uuid.uuid4()}"
    target = store.write_asset(task_id, "001.png", b"payload")
    directory = asset_dir(task_id)
    old = time.time() - 25 * 3600
    os.utime(target, (old, old))
    os.utime(directory, (old, old))
    assert store.asset_path(task_id, "001.png").exists()

    removed = store.cleanup_expired(24)
    assert removed >= 1
    assert not directory.exists()
    with pytest.raises(store.AssetError):
        store.asset_path(task_id, "001.png")


def test_asset_path_traversal_rejected(client):
    task_id = f"safe-{uuid.uuid4()}"
    store.write_asset(task_id, "001.png", b"data")
    with pytest.raises(store.AssetError):
        store.asset_path(task_id, "../app.db")
    with pytest.raises(store.AssetError):
        store.asset_path(task_id, "..\\app.db")
    with pytest.raises(store.AssetError):
        store.asset_path("..", "001.png")
    with pytest.raises(store.AssetError):
        store.asset_path(task_id, "/etc/passwd")


def test_prompt_rebuild(client):
    created = register(client)
    response = client.post(
        "/api/v1/books/prompt",
        headers=headers(created["token"]),
        json={
            "page": {
                "word_cn": "大象",
                "word_en": "Elephant",
                "visual_description": "佩奇在河边给大象浇水",
            },
            "character": {"id": "peppa", "name_cn": "佩奇"},
        },
    )
    assert response.status_code == 200, response.text
    prompt = response.json()["image_prompt"]
    assert "PAGE SCENE:" in prompt
    assert "佩奇在河边给大象浇水" in prompt
    assert prompt.count("PAGE SCENE:") == 1
    assert prompt.count("FIXED CONSTRAINTS:") == 1
    assert "佩奇" in prompt
