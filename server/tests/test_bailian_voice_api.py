"""音色注册接口：独立计费、幂等、归属校验。"""

from __future__ import annotations

import base64

from helpers import grant, headers, register

from app.billing import credits
from app.providers import bailian_voices

RAW_SAMPLE = b"RIFF-fake-wav-sample"
SAMPLE = base64.b64encode(RAW_SAMPLE).decode()


def _patch_upstream(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    def post(url, request_headers, payload, timeout):
        calls.append(payload)
        action = payload["input"]["action"]
        if action == "create_voice":
            return 200, {
                "output": {"voice_id": "voice-bailian-1"},
                "usage": {"count": 1},
                "request_id": "req-1",
            }
        if action == "query_voice":
            return 200, {"output": {"status": "OK"}}
        raise AssertionError(f"未预期的 action：{action}")

    monkeypatch.setattr(bailian_voices, "_post", post)
    monkeypatch.setattr(bailian_voices, "_sleep", lambda _seconds: None)
    return calls


def _user(client) -> tuple[str, dict[str, str], int]:
    created = register(client)
    return created["token"], headers(created["token"]), created["user"]["id"]


def test_register_voice_charges_once(client, monkeypatch) -> None:
    _patch_upstream(monkeypatch)
    token, auth, user_id = _user(client)
    before = credits.balance_of(user_id)

    first = client.post("/api/v1/voices", headers=auth, json={"sample": SAMPLE})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["voice"]["voice_key"].startswith("bv_")
    assert body["voice"]["status"] == "ok"
    assert body["voice"]["voice_id"] == "voice-bailian-1"
    assert body["charged"] == 1
    assert credits.balance_of(user_id) == before - 1

    second = client.post("/api/v1/voices", headers=auth, json={"sample": SAMPLE})
    assert second.status_code == 200, second.text
    assert second.json()["charged"] == 0
    assert second.json()["voice"]["voice_key"] == body["voice"]["voice_key"]
    assert credits.balance_of(user_id) == before - 1


def test_list_voices_returns_own_items(client, monkeypatch) -> None:
    _patch_upstream(monkeypatch)
    _token, auth, _user_id = _user(client)

    created = client.post("/api/v1/voices", headers=auth, json={"sample": SAMPLE})
    assert created.status_code == 200, created.text

    listed = client.get("/api/v1/voices", headers=auth)
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1
    assert items[0]["voice_id"] == "voice-bailian-1"
    assert "sample_path" not in items[0]


def test_only_bailian_provider_is_supported(client, monkeypatch) -> None:
    _patch_upstream(monkeypatch)
    _token, auth, user_id = _user(client)

    response = client.post(
        "/api/v1/voices",
        headers=auth,
        json={"sample": SAMPLE, "provider": "doubao"},
    )
    assert response.status_code == 400
    assert "百炼" in response.json()["detail"]
    assert credits.balance_of(user_id) == 1000


def test_insufficient_balance_returns_402(client, monkeypatch) -> None:
    calls = _patch_upstream(monkeypatch)
    _token, auth, user_id = _user(client)
    grant(user_id, -credits.balance_of(user_id), "清空余额用于测试")
    assert credits.balance_of(user_id) == 0

    response = client.post("/api/v1/voices", headers=auth, json={"sample": SAMPLE})

    assert response.status_code == 402
    # 余额不足时不能真的去上游建音色
    assert calls == []
