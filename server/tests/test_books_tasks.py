"""大纲、任务执行与资源下载。"""

from __future__ import annotations

from helpers import grant, headers, ledger_rows, register, wait_task


def test_outline_mock(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 1100

    response = client.post(
        "/api/v1/books/outline",
        headers=headers(created["token"]),
        json={
            "theme": "森林运动会",
            "page_count": 5,
            "characters": [
                {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"},
            ],
            "style": {"name": "清新水彩"},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["page_count"] == 5
    assert len(body["pages"]) == 5
    assert body["balance"] == 1080
    assert body["title_cn"]
    assert body["title_en"]
    assert 4 <= len(body["title_cn"]) <= 10
    assert 2 <= len(body["title_en"].split()) <= 6
    assert len(body["title_en"]) <= 28

    cover = body["cover"]
    assert set(cover) == {
        "character_ids",
        "visual_description",
        "image_prompt",
        "image",
        "status",
    }
    assert not {"transcript_cn", "transcript_en", "audio"} & set(cover)
    assert 1 <= len(cover["character_ids"]) <= 4
    character_ids = {character["id"] for character in body["characters"]}
    assert set(cover["character_ids"]) <= character_ids
    assert cover["status"] == {"image": "pending"}
    for marker in (
        "ART STYLE",
        "PAGE SCENE",
        "CHARACTER CONSISTENCY",
        "FIXED CONSTRAINTS",
    ):
        assert marker in cover["image_prompt"], marker

    required = {
        "number",
        "character_ids",
        "word_cn",
        "word_en",
        "visual_description",
        "image_prompt",
        "transcript_cn",
        "image",
        "audio",
        "status",
    }
    removed = {"character_id", "animal_cn", "animal_en", "transcript_en"}
    for index, page in enumerate(body["pages"], start=1):
        assert required <= set(page)
        assert not removed & set(page)
        assert page["number"] == index
        assert page["character_ids"] == ["peppa"]
        assert page["status"] == {"script": "done", "image": "pending", "audio": "pending"}
        assert page["word_cn"] and page["word_cn"] != "佩奇"
        assert page["word_en"]
        assert page["word_cn"] not in {
            character["name_cn"] for character in body["characters"]
        }
        assert page["transcript_cn"]
        assert "ART STYLE / 画风:" in page["image_prompt"]
        assert "清新水彩" in page["image_prompt"]
        assert "PAGE SCENE:" in page["image_prompt"]
        assert "FIXED CONSTRAINTS:" in page["image_prompt"]
        assert "纯白色背景" in page["image_prompt"]
        assert "只出现以上角色和本页核心物体" in page["image_prompt"]
        assert page["image_prompt"].count("ART STYLE / 画风:") == 1
        assert page["image_prompt"].count("FIXED CONSTRAINTS:") == 1
    assert len({page["word_cn"] for page in body["pages"]}) == 5

    task = client.get(
        f"/api/v1/tasks/{body['task_id']}", headers=headers(created["token"])
    )
    assert task.status_code == 200
    assert task.json()["status"] == "done"
    assert task.json()["progress"] == 100
    assert len(task.json()["result"]["pages"]) == 5

    kinds = [row.kind for row in ledger_rows(user_id)]
    assert kinds == ["adjust", "reserve", "settle"]


def test_image_and_tts_tasks(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 1100
    auth = headers(created["token"])

    image_task = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "image",
            "payload": {
                "pages": [
                    {"number": 1, "prompt": "佩奇和大象在草地上"},
                    {"number": 2, "prompt": "佩奇和长颈鹿在树下"},
                ]
            },
        },
    )
    assert image_task.status_code == 200, image_task.text
    image_id = image_task.json()["task_id"]
    assert image_task.json()["reserved"] == 24

    finished = wait_task(client, created["token"], image_id)
    assert finished["status"] == "done", finished
    assert finished["progress"] == 100
    assert len(finished["result"]["assets"]) == 2
    assert finished["settled"] == 24

    asset = client.get(f"/api/v1/tasks/{image_id}/assets/001.png", headers=auth)
    assert asset.status_code == 200
    assert asset.headers["content-type"] == "image/png"
    assert asset.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert asset.content[16:20] == b"\x00\x00\x00\x40"  # 宽 64
    assert asset.content[20:24] == b"\x00\x00\x00\x40"  # 高 64

    tts_task = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={"type": "tts", "payload": {"texts": ["你好", "再见"]}},
    )
    assert tts_task.status_code == 200, tts_task.text
    tts_id = tts_task.json()["task_id"]
    finished_tts = wait_task(client, created["token"], tts_id)
    assert finished_tts["status"] == "done", finished_tts
    audio = client.get(f"/api/v1/tasks/{tts_id}/assets/001.wav", headers=auth)
    assert audio.status_code == 200
    assert audio.headers["content-type"] == "audio/wav"
    assert audio.content.startswith(b"RIFF")
    assert audio.content[8:12] == b"WAVE"
    assert len(audio.content) > 8000

    ledger = client.get("/api/v1/credits/ledger", headers=auth).json()
    kinds = [row["kind"] for row in ledger["ledger"]]
    assert kinds.count("reserve") == 2
    assert kinds.count("settle") == 2
    assert ledger["balance"] == 1100 - 24 - 20


def test_failed_task_refunds_in_full(client):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 1100
    auth = headers(created["token"])

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={"type": "image", "payload": {"pages": [{"number": 1, "prompt": ""}]}},
    )
    assert response.status_code == 200, response.text
    task_id = response.json()["task_id"]
    assert response.json()["reserved"] == 12

    finished = wait_task(client, created["token"], task_id)
    assert finished["status"] == "failed", finished
    assert finished["error"]
    assert finished["settled"] == 0
    assert client.get("/api/v1/me", headers=auth).json()["balance"] == 1100

    kinds = [row.kind for row in ledger_rows(user_id)]
    assert kinds == ["adjust", "reserve", "refund"]


def test_asset_size_and_ownership(client):
    created = register(client)
    assert grant(created["user"]["id"], 100) == 1100
    auth = headers(created["token"])
    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={"type": "image", "payload": {"prompt": "小猫", "count": 1}},
    )
    assert response.status_code == 200, response.text
    task_id = response.json()["task_id"]
    wait_task(client, created["token"], task_id)

    other = register(client)
    assert grant(other["user"]["id"], 100) == 1100
    stolen = client.get(
        f"/api/v1/tasks/{task_id}/assets/001.png", headers=headers(other["token"])
    )
    assert stolen.status_code == 404
    missing = client.get(
        f"/api/v1/tasks/{task_id}/assets/002.png", headers=auth
    )
    assert missing.status_code == 404
