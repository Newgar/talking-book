from __future__ import annotations

import json


def test_character_crud_and_voice(client, local_app) -> None:
    response = client.post(
        "/characters",
        json={
            "id": "peppa",
            "name_cn": "佩奇",
            "name_en": "Peppa",
            "species_type": "humanoid_animal",
            "species_name": "猪",
            "gender": "female",
            "age_group": "child",
            "personality": "爱笑、喜欢跳泥坑",
            "appearance": "穿红色连衣裙",
            "origin_type": "original",
            "art_style": "3d",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["id"] == "peppa"

    listing = client.get("/characters")
    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()] == ["peppa"]

    response = client.put("/characters/peppa", json={"name_cn": "小猪佩奇"})
    assert response.status_code == 200, response.text
    assert response.json()["name_cn"] == "小猪佩奇"

    response = client.post(
        "/characters/peppa/voice",
        files={"file": ("peppa.mp3", b"ID3-fake-reference-audio", "audio/mpeg")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["voice_file"] == "voice/reference.mp3"

    voice_file = local_app.state.data_dir / "characters" / "peppa" / "voice" / "reference.mp3"
    assert voice_file.is_file()
    assert voice_file.read_bytes() == b"ID3-fake-reference-audio"

    stored = json.loads(
        (local_app.state.data_dir / "characters" / "peppa" / "character.json").read_text(
            encoding="utf-8"
        )
    )
    assert stored["voice_file"] == "voice/reference.mp3"

    assert client.delete("/characters/peppa").status_code == 200
    assert client.get("/characters/peppa").status_code == 404


def test_voice_rejects_bad_type_and_oversize(client) -> None:
    assert (
        client.post(
            "/characters",
            json={"id": "george", "name_cn": "乔治", "name_en": "George"},
        ).status_code
        == 201
    )

    response = client.post(
        "/characters/george/voice",
        files={"file": ("notes.txt", b"not audio", "text/plain")},
    )
    assert response.status_code == 400, response.text
    assert "mp3" in response.json()["detail"]

    too_large = b"x" * (20 * 1024 * 1024 + 1)
    response = client.post(
        "/characters/george/voice",
        files={"file": ("big.wav", too_large, "audio/wav")},
    )
    assert response.status_code == 413, response.text
    assert "20MB" in response.json()["detail"]
