"""注册、登录与机器绑定。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.accounts import create_user
from app.db import SessionLocal
from app.models import User
from app.security import machine_hash
from helpers import headers, login, register, unique_email


def test_first_user_is_admin(client):
    first = register(client)
    assert first["user"]["role"] == "admin"
    second = register(client)
    assert second["user"]["role"] == "user"

    me = client.get("/api/v1/me", headers=headers(first["token"]))
    assert me.status_code == 200
    assert me.json()["role"] == "admin"

    admin_page = client.get("/api/v1/admin/users", headers=headers(first["token"]))
    assert admin_page.status_code == 200
    assert admin_page.json()["total"] == 2


def test_concurrent_registration_only_one_admin(client):
    emails = [unique_email("race") for _ in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        users = list(pool.map(lambda email: create_user(email, "secret123"), emails))

    roles = [user.role for user in users]
    assert roles.count("admin") == 1
    assert roles.count("user") == 7

    with SessionLocal() as db:
        admin_count = db.scalar(
            select(func.count()).select_from(User).where(User.role == "admin")
        )
    assert admin_count == 1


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
