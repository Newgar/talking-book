"""生成链路测试：全部使用假 CloudClient，不联网。"""

from __future__ import annotations

import base64
import json
import time

from app.errors import CloudError

MAX_REF = 10 * 1024 * 1024


class FakeCloud:
    def __init__(
        self,
        *,
        outline_result: dict | None = None,
        assets: dict[str, bytes] | None = None,
        create_error: Exception | None = None,
        task_error: Exception | None = None,
        fail_status: bool = False,
    ) -> None:
        self.outline_result = outline_result or {}
        self.assets = assets or {}
        self.create_error = create_error
        self.task_error = task_error
        self.fail_status = fail_status
        self.outline_payload: dict | None = None
        self.created: list[tuple[str, dict]] = []
        self.downloaded: list[str] = []
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def outline(self, payload: dict) -> dict:
        self.outline_payload = payload
        return self.outline_result

    def create_task(self, task_type: str, payload: dict) -> dict:
        self.created.append((task_type, payload))
        if self.create_error is not None:
            raise self.create_error
        return {"task_id": f"{task_type}-1", "status": "pending", "balance": 42}

    def get_task(self, task_id: str) -> dict:
        if self.task_error is not None:
            raise self.task_error
        if self.fail_status:
            return {"task_id": task_id, "status": "failed", "error": "上游生成失败"}
        return {
            "task_id": task_id,
            "status": "done",
            "progress": 100,
            "result": {"assets": [{"name": name} for name in self.assets]},
        }

    def get_asset(self, task_id: str, name: str) -> tuple[bytes, str]:
        self.downloaded.append(name)
        return self.assets[name], "application/octet-stream"


def use_fake(local_app, fake: FakeCloud) -> FakeCloud:
    local_app.state.cloud_client_factory = lambda: fake
    return fake


def create_project(client, pages: int = 3, characters: list[dict] | None = None) -> dict:
    body: dict = {
        "title_cn": "生成测试",
        "title_en": "Generation Test",
        "page_count": pages,
    }
    if characters:
        body["characters"] = characters
    response = client.post("/projects", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def wait_job(client, job_id: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/jobs/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()
        if job["status"] in {"done", "failed", "cancelled"}:
            return job
        time.sleep(0.02)
    raise AssertionError(f"任务 {job_id} 在 {timeout}s 内没有结束")


def outline_pages(count: int) -> list[dict]:
    animals = [("大象", "Elephant"), ("猴子", "Monkey"), ("狮子", "Lion"), ("斑马", "Zebra")]
    pages = []
    for number in range(1, count + 1):
        cn, en = animals[(number - 1) % len(animals)]
        pages.append(
            {
                "number": number,
                "character_id": "peppa",
                "animal_cn": cn,
                "animal_en": en,
                "visual_description": f"第 {number} 页画面",
                "image_prompt": f"prompt-{number}",
                "transcript_cn": f"中文台词 {number}",
                "transcript_en": f"English line {number}",
            }
        )
    return pages


# --------------------------------------------------------------------------- 大纲


def test_outline_writes_book(client, local_app) -> None:
    project = create_project(
        client,
        4,
        [
            {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"},
            {"id": "george", "name_cn": "乔治", "name_en": "George"},
        ],
    )
    project_id = project["meta"]["id"]
    fake = use_fake(
        local_app,
        FakeCloud(
            outline_result={
                "theme": "森林运动会",
                "page_count": 4,
                "title_cn": "森林运动会",
                "title_en": "Forest Games",
                "pages": outline_pages(4),
                "balance": 70,
            }
        ),
    )

    response = client.post(
        f"/projects/{project_id}/generate/outline",
        json={
            "theme": "森林运动会",
            "page_count": 4,
            "character_ids": ["george", "peppa"],
            "style": {"name": "清新水彩"},
        },
    )
    assert response.status_code == 200, response.text
    book = response.json()

    assert fake.outline_payload is not None
    assert fake.outline_payload["theme"] == "森林运动会"
    assert fake.outline_payload["page_count"] == 4
    assert [item["id"] for item in fake.outline_payload["characters"]] == ["george", "peppa"]
    assert fake.outline_payload["style"] == {"name": "清新水彩"}

    assert book["meta"]["page_count"] == 4
    assert book["meta"]["title_cn"] == "森林运动会"
    assert book["meta"]["title_en"] == "Forest Games"
    assert len(book["pages"]) == 4
    assert [page["number"] for page in book["pages"]] == [1, 2, 3, 4]
    assert [page["character_id"] for page in book["pages"]] == [
        "george",
        "peppa",
        "george",
        "peppa",
    ]

    first = book["pages"][0]
    assert first["animal_cn"] == "大象"
    assert first["animal_en"] == "Elephant"
    assert first["visual_description"] == "第 1 页画面"
    assert first["image_prompt"] == "prompt-1"
    assert first["transcript_cn"] == "中文台词 1"
    assert first["transcript_en"] == "English line 1"
    assert first["status"] == {"script": "done", "image": "pending", "audio": "pending"}

    on_disk = local_app.state.data_dir / "books" / project_id / "book.json"
    stored = json.loads(on_disk.read_text(encoding="utf-8"))
    assert stored["pages"][3]["transcript_en"] == "English line 4"


def test_outline_defaults_to_first_character(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    use_fake(local_app, FakeCloud(outline_result={"pages": outline_pages(3)}))

    response = client.post(
        f"/projects/{project_id}/generate/outline",
        json={"theme": "动物园", "page_count": 3},
    )
    assert response.status_code == 200, response.text
    assert {page["character_id"] for page in response.json()["pages"]} == {"peppa"}
    assert response.json()["meta"]["title_cn"] == "生成测试"


# --------------------------------------------------------------------------- 图片


def test_image_job_lands_assets(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(
        local_app,
        FakeCloud(assets={"001.png": b"fake-png-1", "002.png": b"fake-png-2"}),
    )

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1, 2]},
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]

    job = wait_job(client, job_id)
    assert job["status"] == "done", job
    assert job["progress"] == 100
    assert job["pages_done"] == [1, 2]
    assert job["pages_failed"] == []
    assert "余额 42" in job["message"]

    task_type, payload = fake.created[0]
    assert task_type == "image"
    assert [page["number"] for page in payload["pages"]] == [1, 2]
    assert all(page["size"] == "1024x1024" for page in payload["pages"])
    # 默认角色（库里没有形象图）不带参考图。
    assert all("ref_image_b64" not in page for page in payload["pages"])

    project_dir = local_app.state.data_dir / "books" / project_id
    assert (project_dir / "pages" / "001.png").read_bytes() == b"fake-png-1"
    assert (project_dir / "pages" / "002.png").read_bytes() == b"fake-png-2"

    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][0]["image"] == "pages/001.png"
    assert book["pages"][1]["image"] == "pages/002.png"
    assert book["pages"][0]["status"]["image"] == "done"
    assert book["pages"][2]["image"] == ""
    assert book["pages"][2]["status"]["image"] == "pending"


def test_image_job_without_numbers_uses_all_pages(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    use_fake(
        local_app,
        FakeCloud(
            assets={
                "001.png": b"1",
                "002.png": b"2",
                "003.png": b"3",
            }
        ),
    )

    response = client.post(f"/projects/{project_id}/generate/images")
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job
    assert job["pages_done"] == [1, 2, 3]


# --------------------------------------------------------------------------- 音频


def test_audio_job_lands_assets(client, local_app) -> None:
    created = client.post(
        "/characters",
        json={
            "id": "peppa",
            "name_cn": "佩奇",
            "name_en": "Peppa",
            "voice_preset": "zh_female",
        },
    )
    assert created.status_code == 201, created.text
    project = create_project(client, 3)
    project_id = project["meta"]["id"]

    for number in (1, 2):
        response = client.put(
            f"/projects/{project_id}/pages/{number}",
            json={
                "transcript_cn": f"中文 {number}",
                "transcript_en": f"English {number}",
            },
        )
        assert response.status_code == 200, response.text

    fake = use_fake(
        local_app,
        FakeCloud(assets={"001.wav": b"RIFF-1", "002.wav": b"RIFF-2"}),
    )
    response = client.post(
        f"/projects/{project_id}/generate/audio",
        json={"numbers": [1, 2]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job
    assert job["pages_done"] == [1, 2]

    task_type, payload = fake.created[0]
    assert task_type == "tts"
    assert [item["number"] for item in payload["items"]] == [1, 2]
    assert payload["items"][0]["text"] == "中文 1English 1"
    assert payload["items"][0]["voice"] == "zh_female"
    assert payload["texts"] == ["中文 1English 1", "中文 2English 2"]

    project_dir = local_app.state.data_dir / "books" / project_id
    assert (project_dir / "audio" / "001.wav").read_bytes() == b"RIFF-1"
    assert (project_dir / "audio" / "002.wav").read_bytes() == b"RIFF-2"

    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][0]["audio"] == "audio/001.wav"
    assert book["pages"][1]["audio"] == "audio/002.wav"
    assert book["pages"][0]["status"]["audio"] == "done"
    assert book["pages"][2]["audio"] == ""


# --------------------------------------------------------------------------- 失败


def test_job_failure_keeps_pages_untouched(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    use_fake(local_app, FakeCloud(create_error=CloudError("积分不足，请充值后再试", 402)))

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed", job
    assert "积分不足" in job["message"]
    assert job["pages_done"] == []

    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][0]["image"] == ""
    assert book["pages"][0]["status"]["image"] == "pending"
    assert not (local_app.state.data_dir / "books" / project_id / "pages" / "001.png").exists()


def test_job_fails_when_cloud_task_fails(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    use_fake(local_app, FakeCloud(fail_status=True))

    response = client.post(
        f"/projects/{project_id}/generate/audio",
        json={"numbers": [1]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed", job
    assert "上游生成失败" in job["message"]


# --------------------------------------------------------------------------- 角色参考图


def test_image_job_sends_character_ref_image(client, local_app) -> None:
    image_bytes = b"\x89PNG-character-avatar"
    uploaded = client.post(
        "/characters/ref-temp",
        files={"file": ("avatar.png", image_bytes, "image/png")},
    )
    assert uploaded.status_code == 200, uploaded.text
    draft = uploaded.json()["path"]

    created = client.post(
        "/characters",
        json={
            "id": "peppa",
            "name_cn": "佩奇",
            "name_en": "Peppa",
            "species_type": "humanoid_animal",
            "species_name": "猪",
            "gender": "female",
            "age_group": "child",
            "personality": "活泼、爱跳",
            "appearance": "穿红色连衣裙",
            "origin_type": "original",
            "art_style": "3d",
            "draft_image": draft,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["avatar"] == "avatar.png"

    project = create_project(
        client,
        3,
        [{"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"}],
    )
    project_id = project["meta"]["id"]
    fake = use_fake(
        local_app,
        FakeCloud(assets={"001.png": b"1", "002.png": b"2"}),
    )

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1, 2]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job

    task_type, payload = fake.created[0]
    assert task_type == "image"
    expected = base64.b64encode(image_bytes).decode("ascii")
    assert [page["number"] for page in payload["pages"]] == [1, 2]
    # 每页按 character_id 带上角色唯一形象图。
    assert [page["ref_image_b64"] for page in payload["pages"]] == [expected, expected]


def test_character_ref_b64_returns_none_for_missing_character(local_app) -> None:
    from app.services.generation import _character_ref_b64

    assert _character_ref_b64(local_app.state, "nobody") is None


def test_character_ref_upload(client, local_app) -> None:
    created = client.post(
        "/characters",
        json={"id": "george", "name_cn": "乔治", "name_en": "George"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["voice_preset"] is None
    assert created.json()["ref_images"] == []

    response = client.post(
        "/characters/george/ref",
        files={"file": ("george.png", b"\x89PNG-fake", "image/png")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["ref_images"] == ["ref/george.png"]

    character_dir = local_app.state.data_dir / "characters" / "george"
    assert (character_dir / "ref" / "george.png").read_bytes() == b"\x89PNG-fake"
    stored = json.loads((character_dir / "character.json").read_text(encoding="utf-8"))
    assert stored["ref_images"] == ["ref/george.png"]

    second = client.post(
        "/characters/george/ref",
        files={"file": ("george.webp", b"RIFF-webp", "image/webp")},
    )
    assert second.status_code == 200, second.text
    assert second.json()["ref_images"] == ["ref/george.png", "ref/george.webp"]


def test_character_ref_rejects_bad_files(client, local_app) -> None:
    assert (
        client.post(
            "/characters",
            json={"id": "suzy", "name_cn": "苏西", "name_en": "Suzy"},
        ).status_code
        == 201
    )

    bad_type = client.post(
        "/characters/suzy/ref",
        files={"file": ("notes.txt", b"not an image", "text/plain")},
    )
    assert bad_type.status_code == 400, bad_type.text
    assert "png" in bad_type.json()["detail"]

    too_large = client.post(
        "/characters/suzy/ref",
        files={"file": ("big.png", b"x" * (MAX_REF + 1), "image/png")},
    )
    assert too_large.status_code == 400, too_large.text
    assert "10MB" in too_large.json()["detail"]

    traversal = client.post(
        "/characters/suzy/ref",
        files={"file": ("../escape.png", b"x", "image/png")},
    )
    assert traversal.status_code == 400, traversal.text
    assert not (local_app.state.data_dir / "characters" / "escape.png").exists()


def test_voice_preset_crud_and_legacy_file(client, local_app) -> None:
    response = client.post(
        "/characters",
        json={
            "id": "daddy",
            "name_cn": "猪爸爸",
            "name_en": "Daddy Pig",
            "voice_preset": "male_low",
            "species_type": "humanoid_animal",
            "species_name": "猪",
            "gender": "male",
            "age_group": "middle_aged",
            "personality": "温和、爱讲笑话",
            "appearance": "穿蓝色衬衫",
            "origin_type": "original",
            "art_style": "3d",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["voice_preset"] == "male_low"

    updated = client.put("/characters/daddy", json={"voice_preset": "male_high"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["voice_preset"] == "male_high"

    cleared = client.put("/characters/daddy", json={"voice_preset": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["voice_preset"] is None

    path = local_app.state.data_dir / "characters" / "daddy" / "character.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("voice_preset", None)
    data.pop("ref_images", None)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    legacy = client.get("/characters/daddy")
    assert legacy.status_code == 200, legacy.text
    assert legacy.json()["voice_preset"] is None
    assert legacy.json()["ref_images"] == []


# --------------------------------------------------------------------------- 路径穿越


def test_numbers_path_traversal_rejected(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1, "../escape"]},
    )
    assert response.status_code in {400, 422}, response.text

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [999]},
    )
    assert response.status_code == 400, response.text
    assert "页码" in response.json()["detail"]


def test_asset_filename_traversal_cannot_escape(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    use_fake(local_app, FakeCloud(assets={"../escape.png": b"evil"}))

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed", job
    assert job["pages_failed"] == [1]

    data_dir = local_app.state.data_dir
    assert not (data_dir / "escape.png").exists()
    assert not (data_dir / "books" / "escape.png").exists()
    assert not (data_dir / "books" / project_id / "escape.png").exists()
    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][0]["image"] == ""


def test_generation_requires_token(local_app) -> None:
    from fastapi.testclient import TestClient

    with TestClient(local_app) as raw:
        response = raw.post("/projects/whatever/generate/images", json={})
        assert response.status_code == 401
        assert raw.get("/jobs/whatever").status_code == 401
