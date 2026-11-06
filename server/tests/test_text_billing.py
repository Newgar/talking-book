"""文本按 M token 计费。"""

from __future__ import annotations

import pytest

from helpers import grant, headers, register, wait_task

from app.db import SessionLocal, seed_defaults
from app.models import AiUsageLedger, Price


def test_text_default_price_is_per_mtoken(client) -> None:
    with SessionLocal() as db:
        row = db.query(Price).filter(Price.kind == "text").one()

    assert row.unit == "mtoken"
    assert row.unit_price_yuan == pytest.approx(50.0)


def test_ktoken_prices_are_migrated(client) -> None:
    with SessionLocal() as db:
        row = db.query(Price).filter(Price.kind == "text").one()
        row.unit = "ktoken"
        row.unit_price_yuan = 0.05
        db.commit()

    seed_defaults()

    with SessionLocal() as db:
        row = db.query(Price).filter(Price.kind == "text").one()
    assert row.unit == "mtoken"
    # 0.05 元/千 token = 50 元/百万 token
    assert row.unit_price_yuan == pytest.approx(50.0)


def test_outline_ledger_uses_mtoken(client) -> None:
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 1100
    auth = headers(created["token"])

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={"type": "outline", "payload": {"theme": "动物园", "page_count": 5}},
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, created["token"], response.json()["task_id"])
    assert task["status"] == "done", task

    with SessionLocal() as db:
        rows = db.query(AiUsageLedger).all()

    assert len(rows) == 1
    row = rows[0]
    assert row.unit == "mtoken"
    # 5 页 × 0.8 千 token = 4 千 token = 0.004 M token
    assert float(row.qty) == pytest.approx(0.004)
    assert float(row.price_yuan) == pytest.approx(50.0)
    assert row.points == 20
