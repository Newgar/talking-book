"""账号接口：本地 token 保护、代理云端字段、刷新会话。"""

from __future__ import annotations

import json

from app.services import hardware

DEVICE = "c" * 64


class FakeAccountCloud:
    def __init__(self, token: str = "tok-account") -> None:
        self.token = token
        self.userinfo_calls = 0
        self.usage_calls: list[tuple[int, int]] = []
        self.ledger_calls: list[int] = []
        self.registrations: list[str] = []
        self.closed = False

    def userinfo(self) -> dict:
        self.userinfo_calls += 1
        return {
            "id": 7,
            "nickname": "小明",
            "points_balance": 88,
            "usage": {"today": 3, "total": 12},
            "recent_usage": [{"date": "2026-11-02", "count": 3}],
        }

    def usage(self, limit: int = 50, offset: int = 0) -> dict:
        self.usage_calls.append((limit, offset))
        return {"items": [], "limit": limit, "offset": offset}

    def wallet_ledger(self, limit: int = 50) -> dict:
        self.ledger_calls.append(limit)
        return {"items": [], "limit": limit}

    def device_register(self, device_id: str, label: str | None = None) -> dict:
        self.registrations.append(device_id)
        return {"token": self.token, "user": {"id": 7, "nickname": "小明"}}

    def close(self) -> None:
        self.closed = True


def _write_session(local_app, device_id: str = DEVICE, token: str = "tok-old") -> None:
    path = local_app.state.data_dir / "session.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "device_id": device_id,
                "token": token,
                "user": {"id": 7, "nickname": "小明", "points_balance": 88},
                "registered_at": "2026-11-02T00:00:00Z",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_account_requires_registration(client) -> None:
    response = client.get("/account")
    assert response.status_code == 401
    assert "尚未注册" in response.json()["detail"]


def test_account_passes_through_cloud_fields(client, local_app) -> None:
    _write_session(local_app)
    fake = FakeAccountCloud()
    local_app.state.cloud_client_factory = lambda: fake

    response = client.get("/account")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == 7
    assert body["nickname"] == "小明"
    assert body["points_balance"] == 88
    assert body["usage"] == {"today": 3, "total": 12}
    assert body["recent_usage"] == [{"date": "2026-11-02", "count": 3}]
    assert body["device_id_masked"] == hardware.device_summary(DEVICE)
    assert fake.userinfo_calls == 1


def test_account_usage_and_ledger_forward_paging(client, local_app) -> None:
    _write_session(local_app)
    fake = FakeAccountCloud()
    local_app.state.cloud_client_factory = lambda: fake

    usage = client.get("/account/usage?limit=5&offset=2")
    assert usage.status_code == 200, usage.text
    assert usage.json()["offset"] == 2
    assert fake.usage_calls == [(5, 2)]

    ledger = client.get("/account/ledger?limit=3")
    assert ledger.status_code == 200, ledger.text
    assert ledger.json()["limit"] == 3
    assert fake.ledger_calls == [3]


def test_account_refresh_reregisters_and_updates_session(client, local_app, monkeypatch) -> None:
    _write_session(local_app, device_id=DEVICE, token="tok-old")
    fake = FakeAccountCloud(token="tok-new")
    local_app.state.cloud_client_factory = lambda: fake
    monkeypatch.setattr(
        "app.services.bootstrap.hardware.device_id",
        lambda data_dir=None: DEVICE,
    )

    response = client.post("/account/refresh")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["registered"] is True
    assert fake.registrations == [DEVICE]

    session = json.loads((local_app.state.data_dir / "session.json").read_text("utf-8"))
    assert session["token"] == "tok-new"
    assert session["device_id"] == DEVICE


def test_settings_exposes_device_mask_and_registration(client, local_app) -> None:
    response = client.get("/settings")
    assert response.status_code == 200
    body = response.json()
    assert len(body["device_id_masked"]) >= 3
    assert body["registered"] is False
    assert body["cloud_logged_in"] is False

    _write_session(local_app)
    body = client.get("/settings").json()
    assert body["registered"] is True
    assert body["device_id_masked"] == hardware.device_summary(DEVICE)
    assert body["points_balance"] == 88


def test_cloud_login_route_removed(client) -> None:
    response = client.post(
        "/cloud/login",
        json={"email": "old@example.com", "password": "secret"},
    )
    assert response.status_code == 404
