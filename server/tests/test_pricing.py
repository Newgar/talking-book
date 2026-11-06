"""计量与计费：元单价、积分比例、按秒结算、成本快照。"""

from __future__ import annotations

import pytest

from app.billing import pricing, system_settings
from app.db import SessionLocal, get_price
from app.models import Price


def test_default_prices_use_yuan_and_real_units(client) -> None:
    with SessionLocal() as db:
        rows = {row.kind: row for row in db.query(Price).all()}

    assert {"image", "text", "audio"} <= set(rows)
    assert rows["image"].unit == "image"
    assert rows["text"].unit == "ktoken"
    assert rows["audio"].unit == "second"
    assert rows["audio"].active is True
    assert rows["audio"].unit_price_yuan == pytest.approx(0.05)


def test_legacy_page_and_call_prices_are_removed(client) -> None:
    from app.db import seed_defaults

    with SessionLocal() as db:
        db.add(
            Price(kind="legacy-page", unit="page", unit_price=5, unit_price_yuan=0.05, active=True)
        )
        db.add(
            Price(kind="legacy-call", unit="call", unit_price=2, unit_price_yuan=0.02, active=True)
        )
        db.commit()

    seed_defaults()

    with SessionLocal() as db:
        units = {row.unit for row in db.query(Price).all()}
    assert "page" not in units
    assert "call" not in units


def test_default_settings_seeded(client) -> None:
    with SessionLocal() as db:
        assert system_settings.points_per_yuan(db) == 100
        assert system_settings.audio_concurrency(db) == 5
        assert system_settings.audio_min_seconds(db) == 2.0
        assert system_settings.audio_cost_yuan_per_second(db) == pytest.approx(0.01667)


def test_get_price_returns_yuan(client) -> None:
    with SessionLocal() as db:
        unit, yuan = get_price(db, "audio")

    assert unit == "second"
    assert yuan == pytest.approx(0.05)


def test_quote_audio_by_seconds(client) -> None:
    with SessionLocal() as db:
        quote = pricing.quote(db, "audio", 20.0)

    # 20 秒 × 0.05 元/秒 × 20 积分/元 = 20 积分
    assert quote["unit"] == "second"
    assert quote["price_yuan"] == pytest.approx(0.05)
    assert quote["ratio"] == 20 or quote["ratio"] == 100
    assert quote["points"] == round(20 * 0.05 * quote["ratio"] + 0.4999)


def test_audio_respects_minimum_seconds(client) -> None:
    with SessionLocal() as db:
        short = pricing.quote(db, "audio", 0.3)

    ratio = short["ratio"]
    assert short["billed_qty"] == pytest.approx(2.0)
    assert short["points"] == round(2 * 0.05 * ratio + 0.4999)
    # 成本按实际秒数，不按最小计费
    assert short["cost_yuan"] == pytest.approx(0.3 * 0.01667, rel=1e-6)


def test_ratio_change_only_affects_new_charges(client) -> None:
    with SessionLocal() as db:
        system_settings.set_points_per_yuan(db, 20)
        first = pricing.quote(db, "audio", 20.0)  # 1 元
        system_settings.set_points_per_yuan(db, 30)
        second = pricing.quote(db, "audio", 20.0)  # 仍是 1 元

    assert first["points"] == 20
    assert second["points"] == 30
    assert first["price_yuan"] == pytest.approx(second["price_yuan"])


def test_points_per_yuan_rejects_zero(client) -> None:
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            system_settings.set_points_per_yuan(db, 0)


def test_audio_concurrency_bounds(client) -> None:
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            system_settings.set_audio_concurrency(db, 0)
        with pytest.raises(ValueError):
            system_settings.set_audio_concurrency(db, 65)
        assert system_settings.set_audio_concurrency(db, 8) == 8
        assert system_settings.audio_concurrency(db) == 8
