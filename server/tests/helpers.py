"""测试辅助函数。"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from sqlalchemy import select

from app.billing import credits
from app.db import SessionLocal
from app.models import User


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}@example.com"


def register(client, email: str | None = None, password: str = "secret123") -> dict:
    email = email or unique_email()
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": password}
    )
    assert response.status_code == 201, response.text
    data = response.json()
    data["email"] = email
    data["password"] = password
    return data


def login(client, email: str, password: str, machine: str = "machine-a") -> dict:
    return client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password, "machine_code": machine},
    )


def headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_admin(user_id: int) -> None:
    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user is not None
        user.role = "admin"
        db.commit()


def grant(user_id: int, amount: int, reason: str = "测试充值") -> int:
    return credits.adjust(user_id, amount, reason)["balance_after"]


def balance_of(client, token: str) -> int:
    response = client.get("/api/v1/me", headers=headers(token))
    assert response.status_code == 200, response.text
    return response.json()["balance"]


def wait_task(client, token: str, task_id: str, timeout: float = 8.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        response = client.get(f"/api/v1/tasks/{task_id}", headers=headers(token))
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in {"done", "failed", "cancelled"}:
            return last
        time.sleep(0.02)
    raise AssertionError(f"任务未在 {timeout}s 内结束：{last}")


def ledger_rows(user_id: int):
    from app.models import CreditLedger

    with SessionLocal() as db:
        return db.scalars(
            select(CreditLedger)
            .where(CreditLedger.user_id == user_id)
            .order_by(CreditLedger.id)
        ).all()


def asset_dir(task_id: str) -> Path:
    from app.tasks import store

    return store.task_dir(task_id)
