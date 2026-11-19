"""本地服务装配：健康检查、系统信息、模型配置与本地设置。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from standalone.app import create_app

TOKEN = "standalone-test-token"
TEMPLATES = Path(__file__).resolve().parents[2] / "templates"


@pytest.fixture
def local_app(tmp_path):
    return create_app(tmp_path / "data", token=TOKEN, template_root=TEMPLATES)


@pytest.fixture
def client(local_app):
    with TestClient(local_app) as test_client:
        test_client.headers.update({"X-Local-Token": TOKEN})
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "standalone"
    assert body["version"] == "1.0.0"


def test_system_info(client):
    response = client.get("/system/info")
    assert response.status_code == 200
    assert response.json() == {
        "mode": "local",
        "version": "1.0.0",
        "capabilities": {
            "account": False,
            "billing": False,
            "model_config": True,
            "cloud_settings": False,
        },
    }


def test_model_settings_defaults(client):
    response = client.get("/model-settings")
    assert response.status_code == 200
    body = response.json()
    assert body["chat"]["has_key"] is False
    assert body["chat"]["timeout"] == 120
    assert body["image"]["size"] == "1024x1024"
    assert body["tts"]["provider"] == "bailian"
    assert body["tts"]["voice"] == ""
    assert body["concurrency"] == 4
    assert "api_key" not in response.text


def test_model_settings_update_masks_key(client):
    response = client.put(
        "/model-settings",
        json={
            "chat": {
                "base_url": "https://api.example.com/v1",
                "model": "gpt-test",
                "api_key": "sk-should-not-leak",
            }
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["chat"]["has_key"] is True
    assert body["chat"]["model"] == "gpt-test"
    assert "sk-should-not-leak" not in response.text

    # 再次提交掩码，原 key 不变
    again = client.put("/model-settings", json={"chat": {"api_key": "****"}})
    assert again.status_code == 200
    assert again.json()["chat"]["has_key"] is True


def test_model_settings_test_incomplete_config(client):
    for kind in ("chat", "image", "tts"):
        response = client.post("/model-settings/test", json={"kind": kind})
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is False
        assert body["kind"] == kind
        assert body["message"]


def test_model_settings_accepts_get_roundtrip(client):
    current = client.get("/model-settings").json()
    response = client.put(
        "/model-settings",
        json={"chat": current["chat"], "image": current["image"], "tts": current["tts"]},
    )
    assert response.status_code == 200
    assert response.json()["chat"]["has_key"] is False


def test_model_settings_rejects_unknown_field(client):
    response = client.put("/model-settings", json={"chat": {"unknown": 1}})
    assert response.status_code == 400
    assert "不支持" in response.json()["detail"]


def test_local_settings(client, tmp_path):
    response = client.get("/settings")
    assert response.status_code == 200
    body = response.json()
    assert body["registered"] is True
    assert body["points_balance"] is None
    assert body["cloud_base_url"] == ""
    assert body["data_dir"]
    assert body["concurrency"] == 4
    assert body["default_template"] == "peppa-zoo"

    updated = client.put("/settings", json={"concurrency": 3})
    assert updated.status_code == 200
    assert updated.json()["concurrency"] == 3


def test_missing_token_is_401(local_app):
    with TestClient(local_app) as test_client:
        assert test_client.get("/system/info").status_code == 401
        assert test_client.get("/settings").status_code == 401
        assert test_client.get("/model-settings").status_code == 401


def test_styles_and_projects_are_available(client):
    styles = client.get("/styles")
    assert styles.status_code == 200
    assert len(styles.json()) == 9

    projects = client.get("/projects")
    assert projects.status_code == 200
    assert projects.json() == []
