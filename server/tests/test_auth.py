"""注册、登录与机器绑定。"""

from __future__ import annotations

from app.security import machine_hash
from helpers import login, register, unique_email


def test_register_login(client):
    created = register(client)
    assert created["token"]
    assert created["user"]["email"] == created["email"]

    response = login(client, created["email"], created["password"], "machine-a")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user"]["id"] == created["user"]["id"]
    assert body["token"]

    me = client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {body['token']}"}
    )
    assert me.status_code == 200
    assert me.json()["balance"] == 0


def test_duplicate_email_rejected(client):
    created = register(client)
    response = client.post(
        "/api/v1/auth/register",
        json={"email": created["email"], "password": "secret123"},
    )
    assert response.status_code == 409
    assert "已注册" in response.json()["detail"]


def test_machine_binding(client):
    created = register(client)
    first = login(client, created["email"], created["password"], "machine-a")
    assert first.status_code == 200

    second = login(client, created["email"], created["password"], "machine-b")
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert "设备" in detail or "机器" in detail
    # 不得泄露机器哈希或原始机器码
    assert machine_hash("machine-a") not in second.text
    assert "machine-a" not in second.text

    again = login(client, created["email"], created["password"], "machine-a")
    assert again.status_code == 200


def test_wrong_password(client):
    created = register(client)
    response = login(client, created["email"], "wrong-password", "machine-a")
    assert response.status_code == 401
