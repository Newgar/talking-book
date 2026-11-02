"""首次启动自动开户：幂等、换硬件重注册、离线不阻塞。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.errors import CloudError
from app.main import create_app
from app.services import bootstrap

DEVICE_A = "a" * 64
DEVICE_B = "b" * 64


class FakeCloud:
    def __init__(self, token: str = "tok-1", error: Exception | None = None) -> None:
        self.token = token
        self.error = error
        self.registrations: list[tuple[str, str | None]] = []
        self.closed = False

    def device_register(self, device_id: str, label: str | None = None) -> dict:
        if self.error is not None:
            raise self.error
        self.registrations.append((device_id, label))
        return {
            "token": self.token,
            "user": {"id": 1, "nickname": "设备用户", "points_balance": 100},
        }

    def close(self) -> None:
        self.closed = True


def _patch_device(monkeypatch, value: str) -> None:
    monkeypatch.setattr(
        bootstrap.hardware,
        "device_id",
        lambda data_dir=None: value,
    )


def test_first_start_registers_and_saves_session(monkeypatch, tmp_path) -> None:
    _patch_device(monkeypatch, DEVICE_A)
    fake = FakeCloud()

    result = bootstrap.ensure_device_session(
        tmp_path, "http://cloud.test/api/v1", client_factory=lambda: fake
    )

    assert result["ok"] is True
    assert result["registered"] is True
    assert result["device_id"] == DEVICE_A
    assert fake.registrations and fake.registrations[0][0] == DEVICE_A

    session = json.loads((tmp_path / "session.json").read_text(encoding="utf-8"))
    assert session["device_id"] == DEVICE_A
    assert session["token"] == "tok-1"
    assert session["user"]["nickname"] == "设备用户"
    assert session["registered_at"]


def test_repeated_start_reuses_session_without_network(monkeypatch, tmp_path) -> None:
    _patch_device(monkeypatch, DEVICE_A)
    first = FakeCloud(token="tok-1")
    bootstrap.ensure_device_session(tmp_path, "http://cloud.test", client_factory=lambda: first)

    second = FakeCloud(token="tok-2")
    result = bootstrap.ensure_device_session(
        tmp_path, "http://cloud.test", client_factory=lambda: second
    )

    assert result["ok"] is True
    assert result["token"] == "tok-1"
    assert second.registrations == []


def test_device_change_triggers_register(monkeypatch, tmp_path) -> None:
    _patch_device(monkeypatch, DEVICE_A)
    bootstrap.ensure_device_session(
        tmp_path, "http://cloud.test", client_factory=lambda: FakeCloud("tok-1")
    )

    _patch_device(monkeypatch, DEVICE_B)
    changed = FakeCloud("tok-2")
    result = bootstrap.ensure_device_session(
        tmp_path, "http://cloud.test", client_factory=lambda: changed
    )

    assert result["ok"] is True
    assert result["device_id"] == DEVICE_B
    assert [item[0] for item in changed.registrations] == [DEVICE_B]
    session = json.loads((tmp_path / "session.json").read_text(encoding="utf-8"))
    assert session["device_id"] == DEVICE_B
    assert session["token"] == "tok-2"


def test_cloud_failure_does_not_write_session(monkeypatch, tmp_path) -> None:
    _patch_device(monkeypatch, DEVICE_A)
    fake = FakeCloud(error=CloudError("云端不可达，请检查网络", 502))

    result = bootstrap.ensure_device_session(
        tmp_path, "http://cloud.test", client_factory=lambda: fake
    )

    assert result["ok"] is False
    assert "云端开户失败" in result["error"]
    assert not (tmp_path / "session.json").exists()


def test_startup_keeps_local_features_offline(monkeypatch, tmp_path) -> None:
    _patch_device(monkeypatch, DEVICE_A)
    data_dir = tmp_path / "data"
    app = create_app(
        data_dir=data_dir,
        token="startup-token",
        cloud_base_url="http://127.0.0.1:9/api/v1",
    )
    headers = {"X-Local-Token": "startup-token"}

    with TestClient(app) as client:
        assert client.get("/projects", headers=headers).status_code == 200
        created = client.post(
            "/projects",
            headers=headers,
            json={"title_cn": "离线启动", "page_count": 3},
        )
        assert created.status_code == 201, created.text
        project_id = created.json()["meta"]["id"]
        exported = client.post(
            f"/projects/{project_id}/export", headers=headers, json={}
        )
        assert exported.status_code == 200, exported.text

    assert not (data_dir / "session.json").exists()
