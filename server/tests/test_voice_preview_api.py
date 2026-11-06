"""音色预览接口：计费、鉴权、重抽。"""

from __future__ import annotations

import base64

import pytest
from helpers import grant, headers, register

from app import voice_preview
from app.billing import credits
from app.db import SessionLocal
from app.models import AiUsageLedger
from app.providers import bailian_voices
from app.providers.base import TtsResult
from app.providers.mock import silent_wav

PREVIEW = voice_preview.PREVIEW_TEXT

CHARACTER = {
    "name_cn": "佩奇",
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "female",
    "age_group": "child",
    "personality": "爱笑、喜欢跳泥坑",
    "appearance": "穿红色连衣裙",
    "voice_style": None,
}


def _payload(**overrides):
    return {"character": {**CHARACTER, **overrides}}


def _patch_design(monkeypatch) -> None:
    wav = silent_wav(2.0, 24000)

    def post(url, request_headers, payload, timeout):
        action = payload["input"]["action"]
        if action == "create_voice":
            return 200, {
                "output": {
                    "voice_id": "vd-1",
                    "preview_audio": {"data": base64.b64encode(wav).decode()},
                }
            }
        if action == "query_voice":
            return 200, {"output": {"status": "OK"}}
        if action == "delete_voice":
            return 200, {"output": {}}
        raise AssertionError(action)

    monkeypatch.setattr(bailian_voices, "_post", post)
    monkeypatch.setattr(bailian_voices, "_sleep", lambda _seconds: None)


def _patch_clone(monkeypatch) -> None:
    def post(url, request_headers, payload, timeout):
        action = payload["input"]["action"]
        if action == "create_voice":
            return 200, {"output": {"voice_id": "clone-1"}, "usage": {"count": 1}}
        if action == "query_voice":
            return 200, {"output": {"status": "OK"}}
        raise AssertionError(action)

    monkeypatch.setattr(bailian_voices, "_post", post)
    monkeypatch.setattr(bailian_voices, "_sleep", lambda _seconds: None)


class _FakeTts:
    def __init__(self) -> None:
        self.seeds: list[int | None] = []

    def synthesize(self, text, voice_ref=None, references=None, *, seed=None) -> TtsResult:
        self.seeds.append(seed)
        return TtsResult(
            audio=silent_wav(2.0, 24000),
            duration_seconds=2.0,
            input_tokens=10,
            output_tokens=240,
        )


def _user(client) -> tuple[dict[str, str], int]:
    created = register(client)
    grant(created["user"]["id"], 100)
    return headers(created["token"]), created["user"]["id"]


def test_preview_design_charges_voice_and_text(client, monkeypatch) -> None:
    _patch_design(monkeypatch)
    auth, user_id = _user(client)
    before = credits.balance_of(user_id)

    response = client.post(
        "/api/v1/voices/preview",
        headers=auth,
        json=_payload(),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["voice_key"].startswith("bv_")
    assert body["voice_prompt"] == voice_preview.FALLBACK_PROMPT
    assert body["preview_text"] == PREVIEW
    assert base64.b64decode(body["preview_audio_b64"]).startswith(b"RIFF")
    assert body["charged_points"] >= 1
    assert credits.balance_of(user_id) == before - body["charged_points"]

    with SessionLocal() as db:
        rows = db.query(AiUsageLedger).all()
    units = {row.unit for row in rows}
    assert "voice" in units
    assert "mtoken" in units
    assert "second" not in units  # 设计路径的试音是创建时附带的


def test_preview_clone_charges_voice_and_seconds(client, monkeypatch) -> None:
    _patch_clone(monkeypatch)
    tts = _FakeTts()
    monkeypatch.setattr(voice_preview, "tts_provider", lambda: tts)
    auth, user_id = _user(client)
    before = credits.balance_of(user_id)

    sample = base64.b64encode(silent_wav(1.0, 16000)).decode()
    response = client.post(
        "/api/v1/voices/preview",
        headers=auth,
        json={
            **_payload(),
            "ref_audio_b64": sample,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["voice_prompt"] is None
    assert tts.seeds and 0 <= int(tts.seeds[0]) <= 65535
    assert body["charged_points"] >= 10
    assert credits.balance_of(user_id) == before - body["charged_points"]

    with SessionLocal() as db:
        rows = db.query(AiUsageLedger).all()
    units = {row.unit for row in rows}
    assert {"voice", "second"} <= units


def test_reroll_charges_only_synthesis(client, monkeypatch) -> None:
    _patch_design(monkeypatch)
    tts = _FakeTts()
    monkeypatch.setattr(voice_preview, "tts_provider", lambda: tts)
    auth, user_id = _user(client)

    created = client.post(
        "/api/v1/voices/preview",
        headers=auth,
        json=_payload(),
    )
    assert created.status_code == 200, created.text
    key = created.json()["voice_key"]
    before = credits.balance_of(user_id)

    rerolled = client.post(f"/api/v1/voices/{key}/preview", headers=auth, json={})
    assert rerolled.status_code == 200, rerolled.text
    body = rerolled.json()
    assert body["voice_key"] == key
    # 2 秒 × 0.05 × 100 = 10 积分
    assert body["charged_points"] == 10
    assert credits.balance_of(user_id) == before - 10

    with SessionLocal() as db:
        rows = db.query(AiUsageLedger).order_by(AiUsageLedger.id).all()
    assert rows[-1].unit == "second"


def test_preview_requires_login(client) -> None:
    response = client.post(
        "/api/v1/voices/preview", json=_payload()
    )
    assert response.status_code == 401


def test_preview_rejects_empty_name(client) -> None:
    auth, _user_id = _user(client)
    response = client.post(
        "/api/v1/voices/preview",
        headers=auth,
        json=_payload(name_cn=""),
    )
    assert response.status_code == 422


def test_reroll_rejects_other_users_voice(client, monkeypatch) -> None:
    _patch_design(monkeypatch)
    auth, _user_id = _user(client)
    created = client.post(
        "/api/v1/voices/preview",
        headers=auth,
        json=_payload(),
    )
    key = created.json()["voice_key"]

    other = register(client)
    other_auth = headers(other["token"])
    response = client.post(f"/api/v1/voices/{key}/preview", headers=other_auth, json={})
    assert response.status_code == 404
