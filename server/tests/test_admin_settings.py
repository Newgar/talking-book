"""后台系统设置与价格接口。"""

from __future__ import annotations

import pytest

from helpers import admin_login, headers


def _admin(client) -> dict[str, str]:
    return headers(admin_login(client)["token"])


def test_admin_settings_defaults(client) -> None:
    auth = _admin(client)
    response = client.get("/api/v1/admin/settings", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()["settings"]
    assert body["points_per_yuan"] == 100
    assert body["audio_concurrency"] == 5
    assert body["audio_min_seconds"] == 2
    assert body["audio_cost_yuan_per_second"] == pytest.approx(0.01667)


def test_admin_settings_rejects_zero_ratio(client) -> None:
    auth = _admin(client)
    response = client.put(
        "/api/v1/admin/settings", headers=auth, json={"points_per_yuan": 0}
    )
    assert response.status_code == 400
    assert "比例" in response.json()["detail"]


def test_admin_settings_partial_update(client) -> None:
    auth = _admin(client)

    changed = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={"points_per_yuan": 30, "audio_concurrency": 8},
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()["settings"]
    assert body["points_per_yuan"] == 30
    assert body["audio_concurrency"] == 8
    # 未提交的字段保持原值
    assert body["audio_min_seconds"] == 2

    reread = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert reread["points_per_yuan"] == 30


def test_admin_price_uses_yuan(client) -> None:
    auth = _admin(client)
    response = client.post(
        "/api/v1/admin/prices",
        headers=auth,
        json={"kind": "audio", "unit": "second", "unit_price_yuan": 0.08},
    )
    assert response.status_code == 200, response.text
    assert response.json()["unit_price_yuan"] == pytest.approx(0.08)

    listed = client.get("/api/v1/admin/prices", headers=auth).json()["prices"]
    row = next(item for item in listed if item["kind"] == "audio")
    assert row["unit_price_yuan"] == pytest.approx(0.08)


def test_admin_price_rejects_negative(client) -> None:
    auth = _admin(client)
    response = client.post(
        "/api/v1/admin/prices",
        headers=auth,
        json={"kind": "image", "unit": "image", "unit_price_yuan": -1},
    )
    assert response.status_code == 422
