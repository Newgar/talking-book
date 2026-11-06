"""后台系统设置与价格接口。"""

from __future__ import annotations

import os

import pytest

from helpers import admin_login, grant, headers, register, wait_task

from app.db import SessionLocal
from app.models import SystemFlag
from app.providers.base import TtsResult
from app.providers.mock import silent_wav


def _admin(client) -> dict[str, str]:
    return headers(admin_login(client)["token"])


def test_admin_settings_defaults(client) -> None:
    auth = _admin(client)
    response = client.get("/api/v1/admin/settings", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()["settings"]
    assert body["points_per_yuan"] == 100
    assert body["audio_concurrency"] == 5
    assert body["image_concurrency"] == 3
    assert body["audio_min_seconds"] == 2
    assert body["audio_cost_yuan_per_second"] == pytest.approx(0.01667)
    assert body["voice_create_cost_yuan"] == pytest.approx(0.01)
    assert body["bailian_tts_input_yuan_per_mtoken"] == pytest.approx(1.5)
    assert body["bailian_tts_output_yuan_per_mtoken"] == pytest.approx(12)
    assert body["tts_provider"] == "mock"
    assert body["doubao_api_key_configured"] is False
    assert body["bailian_api_key_configured"] is False
    # 模型不再作为可配置项暴露
    assert "bailian_tts_model" not in body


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


def test_admin_price_rejects_legacy_units(client) -> None:
    auth = _admin(client)
    for unit in ("page", "call"):
        response = client.post(
            "/api/v1/admin/prices",
            headers=auth,
            json={"kind": f"legacy-{unit}", "unit": unit, "unit_price_yuan": 1},
        )
        assert response.status_code == 400, response.text


def test_image_concurrency_bounds(client) -> None:
    auth = _admin(client)
    for value in (0, 65):
        response = client.put(
            "/api/v1/admin/settings",
            headers=auth,
            json={"image_concurrency": value},
        )
        assert response.status_code == 400, response.text


def test_admin_can_switch_tts_provider(client) -> None:
    auth = _admin(client)

    switched = client.put(
        "/api/v1/admin/settings", headers=auth, json={"tts_provider": "bailian"}
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["settings"]["tts_provider"] == "bailian"
    # 立即写入进程环境，任务线程无需重启就能读到
    assert os.environ["TTS_PROVIDER"] == "bailian"

    reread = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert reread["tts_provider"] == "bailian"


def test_admin_rejects_unknown_tts_provider(client) -> None:
    auth = _admin(client)
    response = client.put(
        "/api/v1/admin/settings", headers=auth, json={"tts_provider": "openai"}
    )
    assert response.status_code == 400
    assert "语音出口" in response.json()["detail"]


def test_bailian_model_is_fixed_to_flash(client, monkeypatch) -> None:
    """代码里固定 flash，环境和后台都不能改。"""
    from app.providers import bailian_voices

    monkeypatch.setenv("BAILIAN_TTS_MODEL", "qwen-audio-3.1-tts-plus")
    assert bailian_voices.current_model() == "qwen-audio-3.1-tts-flash"


def test_admin_api_key_is_persisted_and_masked(client) -> None:
    auth = _admin(client)
    saved = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={"doubao_api_key": "sk-secret-doubao"},
    )
    assert saved.status_code == 200, saved.text

    body = saved.json()["settings"]
    assert body["doubao_api_key_configured"] is True
    # 接口任何位置都不能回显明文 Key
    assert "sk-secret-doubao" not in saved.text

    with SessionLocal() as db:
        flag = db.get(SystemFlag, "doubao_api_key")
    assert flag is not None
    assert flag.value == "sk-secret-doubao"
    assert os.environ["DOUBAO_API_KEY"] == "sk-secret-doubao"


def test_admin_omitting_key_keeps_existing(client) -> None:
    auth = _admin(client)
    client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={"bailian_api_key": "sk-keep-me"},
    )
    # 只改 provider，未提交 key 字段
    client.put(
        "/api/v1/admin/settings", headers=auth, json={"tts_provider": "bailian"}
    )

    body = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert body["bailian_api_key_configured"] is True


def test_admin_empty_key_clears_it(client) -> None:
    auth = _admin(client)
    client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={"bailian_api_key": "sk-to-clear"},
    )
    assert os.environ["BAILIAN_API_KEY"] == "sk-to-clear"

    cleared = client.put(
        "/api/v1/admin/settings", headers=auth, json={"bailian_api_key": ""}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["settings"]["bailian_api_key_configured"] is False
    assert "BAILIAN_API_KEY" not in os.environ


def test_task_uses_tts_provider_from_database(client, monkeypatch) -> None:
    auth = _admin(client)
    assert (
        client.put(
            "/api/v1/admin/settings", headers=auth, json={"tts_provider": "bailian"}
        ).status_code
        == 200
    )

    class FakeTts:
        def synthesize(self, text, voice_ref=None, references=None) -> TtsResult:
            return TtsResult(audio=silent_wav(1.0, 8000), duration_seconds=1.0)

    seen: list[str] = []

    def fake_build(api_key=None, choice=None):
        seen.append(str(choice))
        return FakeTts()

    monkeypatch.setattr("app.tasks.queue.build_tts_provider", fake_build)

    created = register(client)
    grant(created["user"]["id"], 100)
    response = client.post(
        "/api/v1/tasks",
        headers=headers(created["token"]),
        json={"type": "tts", "payload": {"texts": ["按库里的出口"]}},
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, created["token"], response.json()["task_id"])
    assert task["status"] == "done", task
    # 任务没有显式传 provider，必须落到后台设置的 bailian
    assert seen == ["bailian"]
