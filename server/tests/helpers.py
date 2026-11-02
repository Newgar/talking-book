"""测试辅助函数。"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from sqlalchemy import select

from app.billing import credits
from app.db import SessionLocal
from app.models import AiUsageLedger, User, WalletTxn

INITIAL_POINTS = 1000


def unique_device_id(prefix: str = "test-device") -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def register(
    client,
    device_id: str | None = None,
    label: str | None = None,
) -> dict:
    device_id = device_id or unique_device_id()
    response = client.post(
        "/api/v1/device/register",
        json={"device_id": device_id, "label": label},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    data["device_id"] = device_id
    return data


def device_token(client, device_id: str):
    return client.post("/api/v1/device/token", json={"device_id": device_id})


def admin_login(client, username: str = "admin", password: str = "admin123") -> dict:
    response = client.post(
        "/api/v1/admin/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()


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
    response = client.get("/api/v1/userinfo", headers=headers(token))
    assert response.status_code == 200, response.text
    return response.json()["points_balance"]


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


def wallet_rows(user_id: int):
    with SessionLocal() as db:
        return db.scalars(
            select(WalletTxn)
            .where(WalletTxn.user_id == user_id)
            .order_by(WalletTxn.id)
        ).all()


def usage_rows(user_id: int):
    with SessionLocal() as db:
        return db.scalars(
            select(AiUsageLedger)
            .where(AiUsageLedger.user_id == user_id)
            .order_by(AiUsageLedger.id)
        ).all()


def asset_dir(task_id: str) -> Path:
    from app.tasks import store

    return store.task_dir(task_id)
