"""后台系统设置与价格接口。"""

from __future__ import annotations

import os

import pytest

from helpers import admin_login, grant, headers, register, wait_task

from app.db import SessionLocal
from app.models import SystemFlag
from app.providers import newapi_admin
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
    assert body["newapi_admin_user_id"] == 1
    assert body["doubao_api_key_configured"] is False
    assert body["bailian_api_key_configured"] is False
    # 模型不再作为可配置项暴露
    assert "bailian_tts_model" not in body
    # 文本 / 图片模型默认未配置，不读环境变量
    assert body["text_model"] == ""
    assert body["image_model"] == ""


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


def test_admin_settings_newapi_defaults(client) -> None:
    auth = _admin(client)
    body = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert body["newapi_base_url"] == ""
    assert body["newapi_admin_token_configured"] is False


def test_admin_saves_newapi_base_url(client) -> None:
    auth = _admin(client)
    saved = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={"newapi_base_url": "  http://127.0.0.1:3000/  "},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["settings"]["newapi_base_url"] == "http://127.0.0.1:3000"
    # 保存后立即同步到进程环境
    assert os.environ["NEWAPI_BASE_URL"] == "http://127.0.0.1:3000"

    reread = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert reread["newapi_base_url"] == "http://127.0.0.1:3000"


def test_admin_rejects_invalid_newapi_base_url(client) -> None:
    auth = _admin(client)
    assert (
        client.put(
            "/api/v1/admin/settings",
            headers=auth,
            json={"newapi_base_url": "http://127.0.0.1:3000"},
        ).status_code
        == 200
    )

    for bad in ("127.0.0.1:3000", "ftp://x", "http://"):
        response = client.put(
            "/api/v1/admin/settings",
            headers=auth,
            json={"newapi_base_url": bad},
        )
        assert response.status_code == 400, response.text
        assert "地址" in response.json()["detail"]

    body = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert body["newapi_base_url"] == "http://127.0.0.1:3000"


def test_admin_saves_and_clears_newapi_admin_token(client) -> None:
    auth = _admin(client)

    saved = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={"newapi_admin_token": "sk-newapi-admin"},
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()["settings"]
    assert body["newapi_admin_token_configured"] is True
    # 接口任何位置都不能回显明文令牌
    assert "sk-newapi-admin" not in saved.text
    assert os.environ["NEWAPI_ADMIN_TOKEN"] == "sk-newapi-admin"

    # 未提交该字段时保留原值
    omitted = client.put(
        "/api/v1/admin/settings", headers=auth, json={"tts_provider": "mock"}
    )
    assert omitted.json()["settings"]["newapi_admin_token_configured"] is True

    cleared = client.put(
        "/api/v1/admin/settings", headers=auth, json={"newapi_admin_token": ""}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["settings"]["newapi_admin_token_configured"] is False
    assert "NEWAPI_ADMIN_TOKEN" not in os.environ


def test_admin_saves_newapi_admin_user_id(client) -> None:
    auth = _admin(client)

    saved = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={"newapi_admin_user_id": 2},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["settings"]["newapi_admin_user_id"] == 2
    # 保存后立即同步到进程环境，管理请求无需重启即可带新 ID
    assert os.environ["NEWAPI_ADMIN_USER_ID"] == "2"

    reread = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert reread["newapi_admin_user_id"] == 2


def test_admin_rejects_invalid_newapi_admin_user_id(client) -> None:
    auth = _admin(client)
    for bad in (0, -1, 2_147_483_648):
        response = client.put(
            "/api/v1/admin/settings",
            headers=auth,
            json={"newapi_admin_user_id": bad},
        )
        assert response.status_code == 422, response.text

    body = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert body["newapi_admin_user_id"] == 1


def test_admin_model_validation_uses_submitted_base_url(client, monkeypatch) -> None:
    seen: dict[str, str | None] = {}

    def fake_list(base_url=None) -> list[str]:
        seen["base_url"] = base_url
        return ["gpt-4o-mini"]

    monkeypatch.setattr(
        "app.providers.newapi_admin.list_pricing_models", fake_list
    )
    auth = _admin(client)

    response = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={
            "newapi_base_url": "http://127.0.0.1:3000",
            "text_model": "gpt-4o-mini",
        },
    )
    assert response.status_code == 200, response.text
    assert seen["base_url"] == "http://127.0.0.1:3000"
    assert (
        response.json()["settings"]["newapi_base_url"] == "http://127.0.0.1:3000"
    )


def test_admin_model_without_base_url_is_rejected(client, monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise AssertionError("地址为空时不应联网校验")

    monkeypatch.setattr("app.providers.newapi_admin.list_pricing_models", boom)
    auth = _admin(client)

    response = client.put(
        "/api/v1/admin/settings", headers=auth, json={"text_model": "gpt-4o-mini"}
    )
    assert response.status_code == 400, response.text
    assert "未配置 new-api 地址" in response.json()["detail"]


def test_newapi_admin_requires_base_url(monkeypatch) -> None:
    monkeypatch.delenv("NEWAPI_BASE_URL", raising=False)
    with pytest.raises(newapi_admin.NewAPIError) as excinfo:
        newapi_admin.list_pricing_models()
    assert "未配置 new-api 地址" in str(excinfo.value)


def _mock_pricing(monkeypatch, names: list[str]) -> None:
    monkeypatch.setattr(
        "app.providers.newapi_admin.list_pricing_models",
        lambda base_url=None: list(names),
    )


def test_admin_saves_validated_models(client, monkeypatch) -> None:
    _mock_pricing(monkeypatch, ["gpt-4o-mini", "gpt-image-1"])
    # 环境变量不应参与模型名称的读写
    monkeypatch.setenv("NEWAPI_CHAT_MODEL", "env-should-not-win")
    monkeypatch.setenv("NEWAPI_IMAGE_MODEL", "env-should-not-win")
    auth = _admin(client)

    saved = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={
            "newapi_base_url": "http://127.0.0.1:3000",
            "text_model": " gpt-4o-mini ",
            "image_model": "gpt-image-1",
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()["settings"]
    assert body["text_model"] == "gpt-4o-mini"
    assert body["image_model"] == "gpt-image-1"

    reread = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert reread["text_model"] == "gpt-4o-mini"
    assert reread["image_model"] == "gpt-image-1"


def test_admin_rejects_unknown_model_without_writing_others(client, monkeypatch) -> None:
    _mock_pricing(monkeypatch, ["gpt-4o-mini"])
    auth = _admin(client)

    response = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={
            "newapi_base_url": "http://127.0.0.1:3000",
            "text_model": "missing-model",
            "points_per_yuan": 55,
        },
    )
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert "new-api 中找不到模型：missing-model" in detail

    body = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert body["text_model"] == ""
    # 校验失败时其它字段也不能落库
    assert body["points_per_yuan"] == 100


def test_admin_model_validation_reports_newapi_failure(client, monkeypatch) -> None:
    def boom(base_url=None) -> list[str]:
        raise newapi_admin.NewAPIError("连接被拒绝")

    monkeypatch.setattr("app.providers.newapi_admin.list_pricing_models", boom)
    auth = _admin(client)

    response = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={
            "newapi_base_url": "http://127.0.0.1:3000",
            "text_model": "gpt-4o-mini",
            "points_per_yuan": 55,
        },
    )
    assert response.status_code == 502, response.text
    detail = response.json()["detail"]
    assert detail.startswith("模型名称校验失败：")
    assert "连接被拒绝" in detail

    body = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert body["text_model"] == ""
    assert body["points_per_yuan"] == 100


def test_admin_skips_validation_for_unchanged_model(client, monkeypatch) -> None:
    _mock_pricing(monkeypatch, ["gpt-4o-mini"])
    auth = _admin(client)
    saved = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={
            "newapi_base_url": "http://127.0.0.1:3000",
            "text_model": "gpt-4o-mini",
        },
    )
    assert saved.status_code == 200, saved.text

    def boom(base_url=None) -> list[str]:
        raise newapi_admin.NewAPIError("new-api 已下线")

    monkeypatch.setattr("app.providers.newapi_admin.list_pricing_models", boom)
    response = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={"text_model": " gpt-4o-mini ", "audio_concurrency": 8},
    )
    assert response.status_code == 200, response.text
    assert response.json()["settings"]["audio_concurrency"] == 8


def test_admin_can_clear_model(client, monkeypatch) -> None:
    _mock_pricing(monkeypatch, ["gpt-4o-mini"])
    auth = _admin(client)
    saved = client.put(
        "/api/v1/admin/settings",
        headers=auth,
        json={
            "newapi_base_url": "http://127.0.0.1:3000",
            "text_model": "gpt-4o-mini",
        },
    )
    assert saved.status_code == 200, saved.text

    def boom(base_url=None) -> list[str]:
        raise newapi_admin.NewAPIError("清除配置不应联网")

    monkeypatch.setattr("app.providers.newapi_admin.list_pricing_models", boom)
    cleared = client.put(
        "/api/v1/admin/settings", headers=auth, json={"text_model": ""}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["settings"]["text_model"] == ""

    reread = client.get("/api/v1/admin/settings", headers=auth).json()["settings"]
    assert reread["text_model"] == ""


def test_list_pricing_models_parses_and_dedupes(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi_admin,
        "_get_public",
        lambda path, *, base_url=None: {
            "auto_groups": ["default"],
            "data": [
                {"model_name": "gpt-image-2.5", "supported_endpoint_types": ["image-generation"]},
                {"model_name": " gpt-4o-mini "},
                {"model_name": "gpt-4o-mini"},
                {"model_name": ""},
                {"model_name": None},
                {"other": "no-name"},
            ],
        },
    )
    assert newapi_admin.list_pricing_models() == ["gpt-image-2.5", "gpt-4o-mini"]


def test_list_pricing_models_rejects_bad_structure(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi_admin,
        "_get_public",
        lambda path, *, base_url=None: {"auto_groups": ["default"]},
    )
    with pytest.raises(newapi_admin.NewAPIError):
        newapi_admin.list_pricing_models()


def test_ensure_models_available_reports_all_missing(monkeypatch) -> None:
    _mock_pricing(monkeypatch, ["gpt-4o-mini"])
    with pytest.raises(newapi_admin.ModelsNotFoundError) as excinfo:
        newapi_admin.ensure_models_available(["missing-a", "gpt-4o-mini", "missing-b"])
    message = str(excinfo.value)
    assert "missing-a" in message
    assert "missing-b" in message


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
