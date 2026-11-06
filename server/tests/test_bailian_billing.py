"""百炼语音任务：用户按秒扣费，成本按 token 单价覆盖。"""

from __future__ import annotations

import base64

import pytest
from helpers import grant, headers, register, wait_task

from app.billing import credits
from app.db import SessionLocal
from app.models import AiUsageLedger, BailianVoice
from app.providers import bailian_voices
from app.providers.base import ProviderError, TtsResult
from app.providers.mock import silent_wav

SAMPLE = base64.b64encode(b"RIFF-billing-sample").decode()


class FakeBailianTts:
    def __init__(self) -> None:
        self.seen: list[dict] = []

    def synthesize(self, text, voice_ref=None, references=None) -> TtsResult:
        self.seen.append({"text": text, "voice": voice_ref})
        return TtsResult(
            audio=silent_wav(2.0, 24000),
            duration_seconds=2.0,
            input_tokens=10,
            output_tokens=2400,
            request_id="req-tts-1",
        )


def _patch_voice_upstream(monkeypatch) -> None:
    def post(url, request_headers, payload, timeout):
        action = payload["input"]["action"]
        if action == "create_voice":
            return 200, {"output": {"voice_id": "voice-billing-1"}}
        if action == "query_voice":
            return 200, {"output": {"status": "OK"}}
        raise AssertionError(f"未预期的 action：{action}")

    monkeypatch.setattr(bailian_voices, "_post", post)
    monkeypatch.setattr(bailian_voices, "_sleep", lambda _seconds: None)


def test_bailian_tts_settles_by_seconds_and_uses_token_cost(client, monkeypatch) -> None:
    _patch_voice_upstream(monkeypatch)
    created = register(client)
    token = created["token"]
    user_id = created["user"]["id"]
    auth = headers(token)
    grant(user_id, 100)

    voice = client.post("/api/v1/voices", headers=auth, json={"sample": SAMPLE})
    assert voice.status_code == 200, voice.text
    voice_key = voice.json()["voice"]["voice_key"]

    provider = FakeBailianTts()
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider", lambda api_key=None, choice=None: provider
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {
                "provider": "bailian",
                "voice_ref": voice_key,
                "items": [{"number": 1, "text": "测试一下"}],
            },
        },
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, token, response.json()["task_id"])
    assert task["status"] == "done", task

    # 用户侧仍按秒：2 秒 × 0.05 元/秒 × 100 = 10 积分
    assert task["settled"] == 10
    assert provider.seen == [{"text": "测试一下", "voice": "voice-billing-1"}]

    with SessionLocal() as db:
        rows = (
            db.query(AiUsageLedger)
            .filter(AiUsageLedger.task_id == task["task_id"])
            .all()
        )
    assert len(rows) == 1
    row = rows[0]
    assert row.unit == "second"
    assert row.points == 10
    assert float(row.qty) == pytest.approx(2.0)
    expected_cost = (10 * 1.5 + 2400 * 12) / 1_000_000
    assert float(row.cost_yuan) == pytest.approx(expected_cost, rel=1e-6)
    assert row.prompt_tokens == 10
    assert row.completion_tokens == 2400
    assert row.request_id == "req-tts-1"


class GoneTts:
    """模拟上游把音色删掉了。"""

    def synthesize(self, text, voice_ref=None, references=None) -> TtsResult:
        raise ProviderError("voice not found")


def test_voice_gone_fails_task_and_marks_voice(client, monkeypatch) -> None:
    _patch_voice_upstream(monkeypatch)
    created = register(client)
    token = created["token"]
    user_id = created["user"]["id"]
    auth = headers(token)
    grant(user_id, 100)

    voice = client.post("/api/v1/voices", headers=auth, json={"sample": SAMPLE})
    assert voice.status_code == 200, voice.text
    voice_key = voice.json()["voice"]["voice_key"]
    before = credits.balance_of(user_id)

    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider",
        lambda api_key=None, choice=None: GoneTts(),
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {
                "provider": "bailian",
                "voice_ref": voice_key,
                "texts": ["测试音色失效"],
            },
        },
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, token, response.json()["task_id"])

    assert task["status"] == "failed"
    assert "重建" in (task["error"] or "")

    with SessionLocal() as db:
        row = db.get(BailianVoice, int(voice_key[3:]))
    assert row is not None
    assert row.status == "failed"
    # 音色失效不是用户的音频问题，不能占用 3 次创建失败额度
    assert row.attempt == 0

    # 任务失败全额退款
    assert credits.balance_of(user_id) == before
