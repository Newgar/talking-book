"""角色音色预览、保存与绑定同步。"""

from __future__ import annotations

import base64

from app.services import generation, voice_sync

AUDIO = b"RIFF-test-voice"
PREVIEW_B64 = base64.b64encode(AUDIO).decode()

PROFILE = {
    "name_cn": "佩奇",
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "female",
    "age_group": "child",
    "personality": "爱笑、喜欢跳泥坑",
    "appearance": "穿红色连衣裙",
    "voice_style": None,
}


class FakeCloud:
    def __init__(self) -> None:
        self.preview_payloads: list[dict] = []
        self.synced: list[list[str]] = []
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def preview_voice(self, payload: dict) -> dict:
        self.preview_payloads.append(payload)
        return {
            "voice_key": "bv_1",
            "voice_prompt": "温柔知性的女性",
            "preview_text": "你好，很高兴认识你。",
            "seed": 123,
            "charged_points": 2,
            "preview_audio_b64": PREVIEW_B64,
        }

    def reroll_voice(self, voice_key: str, seed: int | None = None) -> dict:
        return {
            "voice_key": voice_key,
            "voice_prompt": None,
            "preview_text": "你好，很高兴认识你。",
            "seed": seed if seed is not None else 456,
            "charged_points": 10,
            "preview_audio_b64": PREVIEW_B64,
        }

    def sync_voices(self, keys: list[str]) -> dict:
        self.synced.append(list(keys))
        return {"bound": len(keys), "unbound": 0}


def use_fake(local_app) -> FakeCloud:
    fake = FakeCloud()
    local_app.state.cloud_client_factory = lambda: fake
    return fake


def test_preview_voice_saves_draft(client, local_app) -> None:
    fake = use_fake(local_app)

    response = client.post(
        "/characters/voice/preview",
        json={"character": PROFILE},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["voice_key"] == "bv_1"
    assert body["seed"] == 123
    assert body["audio_path"].startswith("characters/_drafts/voice/")
    draft = local_app.state.data_dir / body["audio_path"]
    assert draft.is_file()
    assert draft.read_bytes() == AUDIO
    assert fake.preview_payloads == [{"character": PROFILE}]


def test_preview_voice_passes_reference_audio(client, local_app) -> None:
    fake = use_fake(local_app)
    encoded = base64.b64encode(b"RIFF-ref").decode()

    response = client.post(
        "/characters/voice/preview",
        json={"character": PROFILE, "ref_audio_b64": encoded},
    )
    assert response.status_code == 200, response.text
    assert fake.preview_payloads[0]["ref_audio_b64"] == encoded


def test_reroll_voice_writes_new_draft(client, local_app) -> None:
    use_fake(local_app)
    response = client.post(
        "/characters/voice/reroll", json={"voice_key": "bv_1", "seed": 99}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["seed"] == 99
    assert (local_app.state.data_dir / body["audio_path"]).read_bytes() == AUDIO


def test_create_character_saves_voice_and_preview(client, local_app) -> None:
    fake = use_fake(local_app)
    preview = client.post(
        "/characters/voice/preview",
        json={"character": PROFILE},
    )
    draft = preview.json()

    response = client.post(
        "/characters",
        json={
            "id": "peppa-voice",
            **PROFILE,
            "origin_type": "original",
            "art_style": "3d",
            "voice_id": draft["voice_key"],
            "voice_prompt": draft["voice_prompt"],
            "voice_preview": draft["audio_path"],
            "voice_seed": draft["seed"],
        },
    )
    assert response.status_code == 201, response.text
    character = response.json()
    assert character["voice_id"] == "bv_1"
    assert character["voice_prompt"] == "温柔知性的女性"
    assert character["voice_preview"] == "voice/preview.wav"
    assert character["voice_seed"] == 123
    stored = (
        local_app.state.data_dir
        / "characters"
        / "peppa-voice"
        / "voice"
        / "preview.wav"
    )
    assert stored.is_file()
    assert stored.read_bytes() == AUDIO
    assert fake.synced[-1] == ["bv_1"]


def test_create_character_rejects_bad_voice_key(client, local_app) -> None:
    use_fake(local_app)
    response = client.post(
        "/characters",
        json={
            "id": "bad-voice",
            **PROFILE,
            "origin_type": "original",
            "art_style": "3d",
            "voice_id": "not-a-voice",
        },
    )
    assert response.status_code == 400
    assert "音色编号" in response.json()["detail"]


def test_create_character_accepts_bailian_voice_id(client, local_app) -> None:
    use_fake(local_app)
    response = client.post(
        "/characters",
        json={
            "id": "bailian-voice",
            **PROFILE,
            "origin_type": "original",
            "art_style": "3d",
            "voice_id": "cosyvoice-v2-test",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["voice_id"] == "cosyvoice-v2-test"


def test_voice_for_prefers_voice_id(local_app) -> None:
    library = local_app.state.characters
    library.create(
        **PROFILE,
        character_id="voice-priority",
        origin_type="original",
        art_style="3d",
        voice_id="bv_9",
        voice_preset="legacy-preset",
    )

    class State:
        characters = library

    assert generation._voice_for(State(), "voice-priority") == "bv_9"


def test_collect_voice_keys_filters_and_dedupes(local_app) -> None:
    library = local_app.state.characters
    library.create(
        **PROFILE,
        character_id="a",
        origin_type="original",
        art_style="3d",
        voice_id="bv_1",
    )
    library.create(
        **{**PROFILE, "name_cn": "乔治"},
        character_id="b",
        origin_type="original",
        art_style="3d",
    )

    assert voice_sync.collect_voice_keys(library) == ["bv_1"]


def test_sync_posts_current_voice_keys(local_app) -> None:
    fake = use_fake(local_app)
    library = local_app.state.characters
    library.create(
        **PROFILE,
        character_id="sync-a",
        origin_type="original",
        art_style="3d",
        voice_id="bv_3",
    )

    voice_sync.sync(local_app.state)

    assert fake.synced == [["bv_3"]]
