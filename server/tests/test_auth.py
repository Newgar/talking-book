"""设备码开户、管理员登录与 mock 模式不联网。"""

from __future__ import annotations

import json
import re

from app.providers import newapi_admin
from helpers import (
    INITIAL_POINTS,
    admin_login,
    device_token,
    headers,
    register,
    unique_device_id,
    wait_task,
    wallet_rows,
)

USER_ID_RE = re.compile(r"^[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}$")


def test_device_register_creates_account_and_grants_points(client):
    device_id = unique_device_id()
    response = client.post(
        "/api/v1/device/register",
        json={"device_id": device_id, "label": "客厅平板"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] is True
    assert body["token"]
    user = body["user"]
    assert user["role"] == "user"
    assert user["points_balance"] == INITIAL_POINTS
    assert user["label"] == "客厅平板"
    assert USER_ID_RE.match(user["user_id"])
    assert user["device_id_masked"] != device_id
    assert device_id not in json.dumps(body, ensure_ascii=False)

    rows = wallet_rows(user["id"])
    assert len(rows) == 1
    assert rows[0].type == "recharge"
    assert rows[0].amount_points == INITIAL_POINTS

    info = client.get("/api/v1/userinfo", headers=headers(body["token"]))
    assert info.status_code == 200, info.text
    assert info.json()["points_balance"] == INITIAL_POINTS
    assert info.json()["usage"] == {
        "today_points": 0,
        "total_points": 0,
        "today_calls": 0,
        "total_calls": 0,
    }


def test_device_register_is_idempotent(client):
    device_id = unique_device_id()
    first = client.post("/api/v1/device/register", json={"device_id": device_id})
    second = client.post(
        "/api/v1/device/register",
        json={"device_id": device_id, "label": "重复注册"},
    )
    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert second.json()["created"] is False
    assert second.json()["user"]["id"] == first.json()["user"]["id"]
    assert second.json()["user"]["points_balance"] == INITIAL_POINTS
    assert len(wallet_rows(first.json()["user"]["id"])) == 1


def test_device_token_unknown_device_404(client):
    response = device_token(client, unique_device_id("unknown"))
    assert response.status_code == 404
    assert "未注册" in response.json()["detail"]


def test_device_token_returns_same_account(client):
    created = register(client)
    response = device_token(client, created["device_id"])
    assert response.status_code == 200, response.text
    assert response.json()["user"]["id"] == created["user"]["id"]
    assert response.json()["token"]


def test_userinfo_fields(client):
    created = register(client, label="测试设备")
    token = created["token"]
    info = client.get("/api/v1/userinfo", headers=headers(token)).json()

    required = {
        "id",
        "user_id",
        "nickname",
        "role",
        "device_id_masked",
        "points_balance",
        "newapi_token_id",
        "created_at",
        "usage",
        "recent_usage",
    }
    assert required <= set(info)
    assert info["id"] == created["user"]["id"]
    assert info["user_id"] == created["user"]["user_id"]
    assert USER_ID_RE.match(info["user_id"])
    assert info["nickname"] == "测试设备"
    assert info["newapi_token_id"] is None
    assert info["created_at"].endswith("Z")
    assert info["recent_usage"] == []
    assert info["device_id_masked"] not in (None, created["device_id"])


def test_old_auth_endpoints_removed(client):
    assert client.post("/api/v1/auth/register", json={}).status_code == 404
    assert client.post("/api/v1/auth/login", json={}).status_code == 404


def test_admin_login_and_permissions(client):
    wrong = client.post(
        "/api/v1/admin/login",
        json={"username": "admin", "password": "wrong"},
    )
    assert wrong.status_code == 401
    assert "密码" in wrong.json()["detail"]

    admin = admin_login(client)
    assert admin["user"]["role"] == "admin"
    assert USER_ID_RE.match(admin["user"]["user_id"])
    users = client.get("/api/v1/admin/users", headers=headers(admin["token"]))
    assert users.status_code == 200
    assert users.json()["total"] >= 1

    normal = register(client)
    denied = client.get("/api/v1/admin/users", headers=headers(normal["token"]))
    assert denied.status_code == 403
    assert "管理员" in denied.json()["detail"]

    anonymous = client.get("/api/v1/admin/users")
    assert anonymous.status_code == 401


def test_admin_create_user_has_user_id(client):
    admin = admin_login(client)
    response = client.post(
        "/api/v1/admin/users",
        headers=headers(admin["token"]),
        json={
            "email": "new-user@example.com",
            "password": "secret123",
            "role": "user",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert USER_ID_RE.match(body["user_id"])
    assert body["id"] > 0


def test_mock_mode_never_calls_newapi(client, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("mock 模式不应调用 new-api")

    monkeypatch.setattr(newapi_admin.httpx, "Client", boom)

    created = register(client)
    auth = headers(created["token"])
    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "image",
            "payload": {"pages": [{"number": 1, "prompt": "一只小猫"}]},
        },
    )
    assert response.status_code == 200, response.text
    finished = wait_task(client, created["token"], response.json()["task_id"])
    assert finished["status"] == "done", finished
