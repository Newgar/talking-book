"""生成链路测试：全部使用假 CloudClient，不联网。"""

from __future__ import annotations

import base64
import json
import time

import pytest

from app.errors import CloudError
from app.services.jobs import JOB_VIEW_FIELDS

MAX_REF = 10 * 1024 * 1024
_REAL_MONOTONIC = time.monotonic


class _FakeTimeModule:
    """只实现 generation 用到的 sleep/monotonic，测试绝不真的等待。"""

    def __init__(self, sleeps: list[float]) -> None:
        self.sleeps = sleeps

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(float(seconds))

    def monotonic(self) -> float:
        return _REAL_MONOTONIC()


@pytest.fixture(autouse=True)
def retry_sleeps(monkeypatch) -> list[float]:
    """记录逐页重试之间的退避时长。"""
    from app.services import generation

    sleeps: list[float] = []
    monkeypatch.setattr(generation, "time", _FakeTimeModule(sleeps))
    return sleeps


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
        error = self._create_error_for(task_type, payload)
        if error is not None:
            raise error
        return {
            "task_id": f"{task_type}-{len(self.created)}",
            "status": "pending",
            "balance": 42,
        }

    def _create_error_for(self, task_type: str, payload: dict) -> Exception | None:
        return self.create_error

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


class FlakyCloud(FakeCloud):
    """按页号注入失败次数；每次 create_task 都计入 attempts。"""

    def __init__(self, failures: dict[int, int] | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.failures = dict(failures or {})
        self.attempts: dict[int, int] = {}

    def _create_error_for(self, task_type: str, payload: dict) -> Exception | None:
        number = payload_number(payload)
        self.attempts[number] = self.attempts.get(number, 0) + 1
        remaining = self.failures.get(number, 0)
        if remaining > 0:
            self.failures[number] = remaining - 1
            return CloudError("云端服务异常（HTTP 502）：上游超时", 502)
        return super()._create_error_for(task_type, payload)


def payload_number(payload: dict) -> int | None:
    """单页任务的页码：图片看 pages[0].number，音频看 items[0].number。"""
    for key in ("pages", "items"):
        raw = payload.get(key)
        if isinstance(raw, list) and raw and isinstance(raw[0], dict):
            number = raw[0].get("number")
            if isinstance(number, int):
                return number
    return None


def payloads_by_number(fake: FakeCloud) -> dict[int | None, dict]:
    return {payload_number(payload): payload for _kind, payload in fake.created}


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
    words = [("大象", "Elephant"), ("猴子", "Monkey"), ("狮子", "Lion"), ("斑马", "Zebra")]
    pages = []
    for number in range(1, count + 1):
        cn, en = words[(number - 1) % len(words)]
        pages.append(
            {
                "number": number,
                "character_ids": ["peppa", "george"],
                "word_cn": cn,
                "word_en": en,
                "visual_description": f"第 {number} 页画面",
                "image_prompt": f"prompt-{number}",
                "transcript_cn": f"中文台词 {number}",
            }
        )
    return pages


def create_character_with_avatar(
    client, character_id: str, name_cn: str, name_en: str, image_bytes: bytes
) -> dict:
    uploaded = client.post(
        "/characters/ref-temp",
        files={"file": ("avatar.png", image_bytes, "image/png")},
    )
    assert uploaded.status_code == 200, uploaded.text
    created = client.post(
        "/characters",
        json={
            "id": character_id,
            "name_cn": name_cn,
            "name_en": name_en,
            "species_type": "humanoid_animal",
            "species_name": "猪",
            "gender": "female",
            "age_group": "child",
            "personality": "活泼、爱跳",
            "appearance": "穿红色连衣裙",
            "origin_type": "original",
            "art_style": "3d",
            "draft_image": uploaded.json()["path"],
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["avatar"] == "avatar.png"
    return created.json()


# --------------------------------------------------------------------------- 大纲


def test_outline_writes_book(client, local_app) -> None:
    project = create_project(
        client,
        4,
        [
            {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"},
            {"id": "george", "name_cn": "乔治", "name_en": "George"},
            {"id": "suzy", "name_cn": "苏西", "name_en": "Suzy"},
            {"id": "daddy", "name_cn": "猪爸爸", "name_en": "Daddy Pig"},
        ],
    )
    project_id = project["meta"]["id"]
    # 第 1 页给 4 个角色（验证最多 4 个），第 2 页混入书中不存在的角色，
    # 第 3 页 character_ids 为空（回退 selected），第 4 页正常。
    pages = outline_pages(4)
    pages[0]["character_ids"] = ["peppa", "george", "suzy", "daddy"]
    pages[1]["character_ids"] = ["peppa", "unknown"]
    pages[1].pop("word_cn")
    pages[1].pop("word_en")
    pages[2]["character_ids"] = []
    fake = use_fake(
        local_app,
        FakeCloud(
            outline_result={
                "theme": "森林运动会",
                "page_count": 4,
                "title_cn": "森林运动会",
                "title_en": "Forest Games",
                "cover": {
                    "character_ids": ["george", "peppa", "unknown"],
                    "visual_description": "封面上的角色们",
                    "image_prompt": "ART STYLE cover prompt",
                    "image": "cover.png",
                    "status": {"image": "done"},
                },
                "pages": pages,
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
    assert book["meta"]["theme"] == "森林运动会"
    assert len(book["pages"]) == 4
    assert [page["number"] for page in book["pages"]] == [1, 2, 3, 4]
    assert [page["character_ids"] for page in book["pages"]] == [
        ["peppa", "george", "suzy", "daddy"],
        ["peppa"],
        ["george"],
        ["peppa", "george"],
    ]

    # 封面角色必须过滤到书内角色，并且新大纲一律重新生成封面图。
    assert book["cover"]["character_ids"] == ["george", "peppa"]
    assert book["cover"]["visual_description"] == "封面上的角色们"
    assert book["cover"]["image_prompt"] == "ART STYLE cover prompt"
    assert book["cover"]["image"] == ""
    assert book["cover"]["status"] == {"image": "pending"}

    first = book["pages"][0]
    assert first["word_cn"] == "大象"
    assert first["word_en"] == "Elephant"
    assert first["visual_description"] == "第 1 页画面"
    assert first["image_prompt"] == "prompt-1"
    assert first["transcript_cn"] == "中文台词 1"
    assert first["image"] == ""
    assert first["audio"] == ""
    assert first["status"] == {"script": "done", "image": "pending", "audio": "pending"}

    # 云端没给单词时使用通用词兜底。
    assert book["pages"][1]["word_cn"]
    assert book["pages"][1]["word_en"]

    for page in book["pages"]:
        for legacy in ("character_id", "animal_cn", "animal_en", "transcript_en"):
            assert legacy not in page

    on_disk = local_app.state.data_dir / "books" / project_id / "book.json"
    stored = json.loads(on_disk.read_text(encoding="utf-8"))
    assert stored["pages"][3]["character_ids"] == ["peppa", "george"]
    assert stored["pages"][0]["word_cn"] == "大象"
    assert "transcript_en" not in stored["pages"][0]
    assert stored["meta"]["theme"] == "森林运动会"


def test_outline_overwrites_theme(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]

    use_fake(local_app, FakeCloud(outline_result={"pages": outline_pages(3)}))
    first = client.post(
        f"/projects/{project_id}/generate/outline",
        json={"theme": "动物园的一天", "page_count": 3},
    )
    assert first.status_code == 200, first.text
    assert first.json()["meta"]["theme"] == "动物园的一天"

    use_fake(local_app, FakeCloud(outline_result={"pages": outline_pages(3)}))
    second = client.post(
        f"/projects/{project_id}/generate/outline",
        json={"theme": "消防站的一天", "page_count": 3},
    )
    assert second.status_code == 200, second.text
    assert second.json()["meta"]["theme"] == "消防站的一天"

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["meta"]["theme"] == "消防站的一天"


def test_outline_defaults_to_first_character(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(local_app, FakeCloud(outline_result={"pages": outline_pages(3)}))

    response = client.post(
        f"/projects/{project_id}/generate/outline",
        json={"theme": "动物园", "page_count": 3},
    )
    assert response.status_code == 200, response.text
    book = response.json()
    # 云端给了书里没有的角色时，只保留已有角色。
    assert [page["character_ids"] for page in book["pages"]] == [["peppa"]] * 3
    assert book["meta"]["title_cn"] == "生成测试"
    # 云端没有返回封面时，用书里的全部角色（最多 4 个）生成默认封面。
    assert book["cover"] == {
        "character_ids": ["peppa"],
        "visual_description": "",
        "image_prompt": "",
        "image": "",
        "status": {"image": "pending"},
    }
    # 请求没带 style 时回退到书的画风。
    assert fake.outline_payload is not None
    assert fake.outline_payload["style"] == project["meta"]["art_style"]


def test_outline_truncates_five_page_characters_to_four(client, local_app) -> None:
    project = create_project(
        client,
        3,
        [
            {"id": "a", "name_cn": "甲", "name_en": "A"},
            {"id": "b", "name_cn": "乙", "name_en": "B"},
            {"id": "c", "name_cn": "丙", "name_en": "C"},
            {"id": "d", "name_cn": "丁", "name_en": "D"},
            {"id": "e", "name_cn": "戊", "name_en": "E"},
        ],
    )
    project_id = project["meta"]["id"]
    pages = outline_pages(3)
    pages[0]["character_ids"] = ["a", "b", "c", "d", "e"]
    use_fake(local_app, FakeCloud(outline_result={"pages": pages}))

    response = client.post(
        f"/projects/{project_id}/generate/outline",
        json={"theme": "五个角色", "page_count": 3},
    )
    assert response.status_code == 200, response.text
    book = response.json()
    assert book["pages"][0]["character_ids"] == ["a", "b", "c", "d"]
    assert book["cover"]["character_ids"] == ["a", "b", "c", "d"]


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
    assert sorted(job["pages_done"]) == [1, 2]
    assert job["pages_failed"] == []
    assert "余额 42" in job["message"]

    task_types = {task_type for task_type, _payload in fake.created}
    assert task_types == {"image"}
    # 每页一个云端任务，payload 只带这一页。
    assert sorted(payload_number(payload) for _kind, payload in fake.created) == [1, 2]
    assert all(len(payload["pages"]) == 1 for _kind, payload in fake.created)
    assert all(
        payload["pages"][0]["size"] == "1024x1024"
        for _kind, payload in fake.created
    )
    # 默认角色（库里没有形象图）不带任何参考图。
    assert all("character_refs" not in payload["pages"][0] for _kind, payload in fake.created)
    assert all("ref_image_b64" not in payload["pages"][0] for _kind, payload in fake.created)

    project_dir = local_app.state.data_dir / "books" / project_id
    assert (project_dir / "pages" / "001.png").read_bytes() == b"fake-png-1"
    assert (project_dir / "pages" / "002.png").read_bytes() == b"fake-png-2"

    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][0]["image"] == "pages/001.png"
    assert book["pages"][1]["image"] == "pages/002.png"
    assert book["pages"][0]["status"]["image"] == "done"
    assert book["pages"][2]["image"] == ""
    assert book["pages"][2]["status"]["image"] == "pending"


def test_number_from_asset_supports_cover() -> None:
    from app.services.generation import _assets_for_numbers, _number_from_asset

    assert _number_from_asset("000.png") == 0
    assert _number_from_asset("001.png") == 1
    assert _assets_for_numbers(["000.png", "001.png"], [0, 1]) == ["000.png", "001.png"]


def test_image_job_includes_cover(client, local_app) -> None:
    peppa_bytes = b"\x89PNG-peppa-cover"
    george_bytes = b"\x89PNG-george-cover"
    create_character_with_avatar(client, "peppa", "佩奇", "Peppa", peppa_bytes)
    create_character_with_avatar(client, "george", "乔治", "George", george_bytes)

    project = create_project(
        client,
        3,
        [
            {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"},
            {"id": "george", "name_cn": "乔治", "name_en": "George"},
        ],
    )
    project_id = project["meta"]["id"]
    cover = client.put(
        f"/projects/{project_id}/cover",
        json={
            "character_ids": ["george", "peppa"],
            "visual_description": "封面画面",
            "image_prompt": "cover prompt",
        },
    )
    assert cover.status_code == 200, cover.text

    fake = use_fake(
        local_app,
        FakeCloud(assets={"000.png": b"cover", "001.png": b"1"}),
    )
    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1], "include_cover": True},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job
    assert sorted(job["pages_done"]) == [0, 1]
    assert "共 2 页" in job["message"]
    assert sorted(payload_number(payload) for _kind, payload in fake.created) == [0, 1]
    assert all(len(payload["pages"]) == 1 for _kind, payload in fake.created)

    payload = payloads_by_number(fake)[0]
    cover_item = payload["pages"][0]
    assert cover_item["number"] == 0
    assert cover_item["image_prompt"] == "cover prompt"
    assert cover_item["size"] == "1024x1024"
    assert [ref["id"] for ref in cover_item["character_refs"]] == ["george", "peppa"]
    assert cover_item["character_refs"][0]["name"] == "乔治"
    assert cover_item["character_refs"][0]["image_b64"] == base64.b64encode(
        george_bytes
    ).decode("ascii")

    project_dir = local_app.state.data_dir / "books" / project_id
    assert (project_dir / "pages" / "000.png").read_bytes() == b"cover"
    book = client.get(f"/projects/{project_id}").json()
    assert book["cover"]["image"] == "pages/000.png"
    assert book["cover"]["status"]["image"] == "done"
    assert book["pages"][0]["image"] == "pages/001.png"


def test_image_job_can_generate_cover_only(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    cover = client.put(
        f"/projects/{project_id}/cover",
        json={"image_prompt": "封面提示词"},
    )
    assert cover.status_code == 200, cover.text

    fake = use_fake(local_app, FakeCloud(assets={"000.png": b"cover-only"}))
    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [], "include_cover": True},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job
    assert job["pages_done"] == [0]

    task_type, payload = fake.created[0]
    assert task_type == "image"
    assert len(fake.created) == 1
    assert [page["number"] for page in payload["pages"]] == [0]
    assert payload["pages"][0]["image_prompt"] == "封面提示词"

    book = client.get(f"/projects/{project_id}").json()
    assert book["cover"]["image"] == "pages/000.png"
    assert book["cover"]["status"]["image"] == "done"
    assert all(page["image"] == "" for page in book["pages"])


def test_image_job_empty_numbers_without_cover_still_fails(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": []},
    )
    assert response.status_code == 400, response.text
    assert "numbers 不能为空" in response.json()["detail"]


def test_image_job_without_cover_keeps_pages_only(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(local_app, FakeCloud(assets={"001.png": b"1"}))

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job
    assert job["pages_done"] == [1]
    assert "共 1 页" in job["message"]

    task_type, payload = fake.created[0]
    assert task_type == "image"
    assert len(fake.created) == 1
    assert [page["number"] for page in payload["pages"]] == [1]


def test_image_job_without_numbers_uses_all_pages(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(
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
    assert sorted(job["pages_done"]) == [1, 2, 3]
    assert sorted(payload_number(payload) for _kind, payload in fake.created) == [1, 2, 3]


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
                "word_cn": "苹果",
                "word_en": "Apple",
                "transcript_cn": f"台词 {number}",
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
    assert sorted(job["pages_done"]) == [1, 2]

    assert {task_type for task_type, _payload in fake.created} == {"tts"}
    # 每页一个 TTS 任务。
    assert sorted(payload_number(payload) for _kind, payload in fake.created) == [1, 2]
    by_number = payloads_by_number(fake)
    # 朗读文本 = 中文单词，英文单词，中文台词。
    assert by_number[1]["items"][0]["text"] == "苹果，Apple，台词 1"
    assert by_number[1]["items"][0]["voice"] == "zh_female"
    assert by_number[2]["items"][0]["voice"] == "zh_female"
    assert by_number[1]["texts"] == ["苹果，Apple，台词 1"]
    assert by_number[2]["texts"] == ["苹果，Apple，台词 2"]

    project_dir = local_app.state.data_dir / "books" / project_id
    assert (project_dir / "audio" / "001.wav").read_bytes() == b"RIFF-1"
    assert (project_dir / "audio" / "002.wav").read_bytes() == b"RIFF-2"

    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][0]["audio"] == "audio/001.wav"
    assert book["pages"][1]["audio"] == "audio/002.wav"
    assert book["pages"][0]["status"]["audio"] == "done"
    assert book["pages"][2]["audio"] == ""


# --------------------------------------------------------------------------- 失败与重试


def test_job_failure_keeps_pages_untouched(client, local_app, retry_sleeps) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(
        local_app,
        FakeCloud(create_error=CloudError("积分不足，请充值后再试", 402)),
    )

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed", job
    assert "积分不足" in job["message"]
    assert job["pages_done"] == []
    assert job["pages_failed"] == [1]
    # 积分不足属于不可重试错误，只提交一次、不等待。
    assert len(fake.created) == 1
    assert retry_sleeps == []

    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][0]["image"] == ""
    assert book["pages"][0]["status"]["image"] == "pending"
    assert not (local_app.state.data_dir / "books" / project_id / "pages" / "001.png").exists()


def test_job_fails_when_cloud_task_fails(client, local_app, retry_sleeps) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(local_app, FakeCloud(fail_status=True))

    response = client.post(
        f"/projects/{project_id}/generate/audio",
        json={"numbers": [1]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed", job
    assert "上游生成失败" in job["message"]
    assert job["pages_failed"] == [1]
    # 云端任务失败可重试：首次 + 2 次重试。
    assert len(fake.created) == 3
    assert retry_sleeps == [1.5, 3.0]


def test_image_job_submits_one_task_per_page(client, local_app) -> None:
    project = create_project(client, 4)
    project_id = project["meta"]["id"]
    fake = use_fake(
        local_app,
        FakeCloud(
            assets={f"{number:03d}.png": f"img-{number}".encode() for number in (1, 2, 3, 4)}
        ),
    )

    response = client.post(f"/projects/{project_id}/generate/images")
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job
    assert sorted(job["pages_done"]) == [1, 2, 3, 4]

    assert sorted(payload_number(payload) for _kind, payload in fake.created) == [1, 2, 3, 4]
    assert all(len(payload["pages"]) == 1 for _kind, payload in fake.created)
    assert all(payload["pages"][0]["number"] in (1, 2, 3, 4) for _kind, payload in fake.created)


def test_image_job_retries_failed_page(client, local_app, retry_sleeps) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(
        local_app,
        FlakyCloud(
            failures={2: 1},
            assets={"001.png": b"1", "002.png": b"2", "003.png": b"3"},
        ),
    )

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1, 2, 3]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job
    assert job["pages_failed"] == []
    assert sorted(job["pages_done"]) == [1, 2, 3]
    # 第 2 页首次失败、第二次成功；其它页各只提交一次。
    assert fake.attempts[2] == 2
    assert fake.attempts[1] == 1
    assert fake.attempts[3] == 1
    assert retry_sleeps == [1.5]

    project_dir = local_app.state.data_dir / "books" / project_id
    assert (project_dir / "pages" / "002.png").read_bytes() == b"2"
    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][1]["image"] == "pages/002.png"
    assert book["pages"][1]["status"]["image"] == "done"


def test_image_job_isolates_final_page_failure(client, local_app, retry_sleeps) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(
        local_app,
        FlakyCloud(failures={2: 99}, assets={"001.png": b"1", "003.png": b"3"}),
    )

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1, 2, 3]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed", job
    assert job["pages_failed"] == [2]
    assert sorted(job["pages_done"]) == [1, 3]
    assert fake.attempts[2] == 3
    assert retry_sleeps == [1.5, 3.0]
    assert "第 2 页" in job["message"]

    project_dir = local_app.state.data_dir / "books" / project_id
    assert (project_dir / "pages" / "001.png").read_bytes() == b"1"
    assert (project_dir / "pages" / "003.png").read_bytes() == b"3"
    assert not (project_dir / "pages" / "002.png").exists()
    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][0]["image"] == "pages/001.png"
    assert book["pages"][1]["image"] == ""
    assert book["pages"][1]["status"]["image"] == "pending"
    assert book["pages"][2]["image"] == "pages/003.png"


def test_image_job_cover_failure_uses_cover_label(client, local_app) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    cover = client.put(
        f"/projects/{project_id}/cover",
        json={"image_prompt": "封面提示词"},
    )
    assert cover.status_code == 200, cover.text
    fake = use_fake(
        local_app,
        FlakyCloud(failures={0: 99}, assets={"001.png": b"1"}),
    )

    response = client.post(
        f"/projects/{project_id}/generate/images",
        json={"numbers": [1], "include_cover": True},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed", job
    assert job["pages_failed"] == [0]
    assert job["pages_done"] == [1]
    assert fake.attempts[0] == 3
    assert "封面" in job["message"]
    assert "第 0 页" not in job["message"]

    book = client.get(f"/projects/{project_id}").json()
    assert book["cover"]["image"] == ""
    assert book["pages"][0]["image"] == "pages/001.png"


def test_audio_job_retries_and_isolates_pages(client, local_app, retry_sleeps) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(
        local_app,
        FlakyCloud(
            failures={2: 1},
            assets={"001.wav": b"RIFF-1", "002.wav": b"RIFF-2", "003.wav": b"RIFF-3"},
        ),
    )

    response = client.post(
        f"/projects/{project_id}/generate/audio",
        json={"numbers": [1, 2, 3]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "done", job
    # 每页一个 TTS 任务；第 2 页重试一次后成功。
    assert sorted(payload_number(payload) for _kind, payload in fake.created) == [1, 2, 2, 3]
    assert all(len(payload["items"]) == 1 for _kind, payload in fake.created)
    assert all(len(payload["texts"]) == 1 for _kind, payload in fake.created)
    assert job["pages_failed"] == []
    assert sorted(job["pages_done"]) == [1, 2, 3]
    assert fake.attempts[2] == 2
    assert retry_sleeps == [1.5]

    project_dir = local_app.state.data_dir / "books" / project_id
    for number in (1, 2, 3):
        assert (project_dir / "audio" / f"{number:03d}.wav").exists()
    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][1]["audio"] == "audio/002.wav"


def test_audio_job_isolates_final_page_failure(client, local_app, retry_sleeps) -> None:
    project = create_project(client, 3)
    project_id = project["meta"]["id"]
    fake = use_fake(
        local_app,
        FlakyCloud(failures={2: 99}, assets={"001.wav": b"RIFF-1", "003.wav": b"RIFF-3"}),
    )

    response = client.post(
        f"/projects/{project_id}/generate/audio",
        json={"numbers": [1, 2, 3]},
    )
    assert response.status_code == 202, response.text
    job = wait_job(client, response.json()["job_id"])
    assert job["status"] == "failed", job
    assert job["pages_failed"] == [2]
    assert sorted(job["pages_done"]) == [1, 3]
    assert fake.attempts[2] == 3
    assert retry_sleeps == [1.5, 3.0]

    project_dir = local_app.state.data_dir / "books" / project_id
    assert (project_dir / "audio" / "001.wav").read_bytes() == b"RIFF-1"
    assert (project_dir / "audio" / "003.wav").read_bytes() == b"RIFF-3"
    assert not (project_dir / "audio" / "002.wav").exists()
    book = client.get(f"/projects/{project_id}").json()
    assert book["pages"][0]["audio"] == "audio/001.wav"
    assert book["pages"][1]["audio"] == ""
    assert book["pages"][2]["audio"] == "audio/003.wav"


# --------------------------------------------------------------------------- 角色参考图


def test_image_job_sends_character_refs(client, local_app) -> None:
    peppa_bytes = b"\x89PNG-peppa-avatar"
    george_bytes = b"\x89PNG-george-avatar"
    create_character_with_avatar(client, "peppa", "佩奇", "Peppa", peppa_bytes)
    create_character_with_avatar(client, "george", "乔治", "George", george_bytes)

    project = create_project(
        client,
        3,
        [
            {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"},
            {"id": "george", "name_cn": "乔治", "name_en": "George"},
        ],
    )
    project_id = project["meta"]["id"]
    for number in (1, 2):
        response = client.put(
            f"/projects/{project_id}/pages/{number}",
            json={"character_ids": ["peppa", "george"]},
        )
        assert response.status_code == 200, response.text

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

    task_types = {task_type for task_type, _payload in fake.created}
    assert task_types == {"image"}
    peppa_b64 = base64.b64encode(peppa_bytes).decode("ascii")
    george_b64 = base64.b64encode(george_bytes).decode("ascii")
    expected = [
        {"id": "peppa", "name": "佩奇", "image_b64": peppa_b64},
        {"id": "george", "name": "乔治", "image_b64": george_b64},
    ]
    by_number = payloads_by_number(fake)
    assert sorted(number for number in by_number if number is not None) == [1, 2]
    assert by_number[1]["pages"][0]["character_refs"] == expected
    assert by_number[2]["pages"][0]["character_refs"] == expected
    # 旧版单张参考图字段不再发送。
    assert all("ref_image_b64" not in payload["pages"][0] for _kind, payload in fake.created)


def test_character_ref_b64_returns_none_for_missing_character(local_app) -> None:
    from app.services.generation import _character_ref_b64

    assert _character_ref_b64(local_app.state, "nobody") is None


def test_character_ref_b64_falls_back_to_ref_images(client, local_app) -> None:
    created = client.post(
        "/characters",
        json={"id": "george", "name_cn": "乔治", "name_en": "George"},
    )
    assert created.status_code == 201, created.text
    ref_bytes = b"\x89PNG-george-ref"
    uploaded = client.post(
        "/characters/george/ref",
        files={"file": ("george.png", ref_bytes, "image/png")},
    )
    assert uploaded.status_code == 200, uploaded.text

    from app.services.generation import _character_ref_b64

    expected = base64.b64encode(ref_bytes).decode("ascii")
    assert _character_ref_b64(local_app.state, "george") == expected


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


# --------------------------------------------------------------------------- 任务查询


def test_job_snapshot_contains_total(client, local_app) -> None:
    job = local_app.state.jobs.create("image", project_id="proj-a", total=4)

    assert job["total"] == 4
    fetched = client.get(f"/jobs/{job['id']}").json()
    assert fetched["total"] == 4


def test_list_active_returns_only_pending_and_running_of_project(local_app) -> None:
    jobs = local_app.state.jobs
    pending = jobs.create("image", project_id="proj-a", total=2)
    running = jobs.create("audio", project_id="proj-a", total=3)
    jobs.start(running["id"])
    done = jobs.create("image", project_id="proj-a", total=1)
    jobs.finish(done["id"], "done", "生成完成")
    failed = jobs.create("image", project_id="proj-a", total=1)
    jobs.finish(failed["id"], "failed", "生成失败")
    cancelled = jobs.create("image", project_id="proj-a", total=1)
    jobs.finish(cancelled["id"], "cancelled", "任务已取消")
    other_project = jobs.create("image", project_id="proj-b", total=1)

    active = jobs.list_active("proj-a")

    # 只保留 pending/running，且保持创建顺序。
    assert [job["id"] for job in active] == [pending["id"], running["id"]]
    assert [job["status"] for job in active] == ["pending", "running"]
    assert [job["total"] for job in active] == [2, 3]
    # 不同项目互不串。
    assert other_project["id"] not in {job["id"] for job in active}
    assert jobs.list_active("proj-b") == [other_project]
    # 不存在的项目返回空列表。
    assert jobs.list_active("missing") == []
    # 只返回视图字段，不泄漏内部字段。
    for job in active:
        assert set(job) <= set(JOB_VIEW_FIELDS)
        assert "project_id" not in job
        assert "balance" not in job


def test_project_jobs_endpoint_lists_active_jobs(client, local_app) -> None:
    jobs = local_app.state.jobs
    waiting = jobs.create("image", project_id="proj-a", total=2)
    finished = jobs.create("audio", project_id="proj-a", total=3)
    jobs.finish(finished["id"], "done", "生成完成")
    other_project = jobs.create("image", project_id="proj-b", total=5)

    response = client.get("/projects/proj-a/jobs")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert set(payload) == {"jobs"}
    assert [job["id"] for job in payload["jobs"]] == [waiting["id"]]

    job = payload["jobs"][0]
    for field in (
        "id",
        "kind",
        "status",
        "progress",
        "message",
        "pages_done",
        "pages_failed",
        "total",
    ):
        assert field in job
    assert job["kind"] == "image"
    assert job["status"] == "pending"
    assert job["total"] == 2
    assert other_project["id"] not in {item["id"] for item in payload["jobs"]}

    # 项目不存在时也返回空列表。
    missing = client.get("/projects/not-a-project/jobs")
    assert missing.status_code == 200, missing.text
    assert missing.json() == {"jobs": []}


def test_generation_requires_token(local_app) -> None:
    from fastapi.testclient import TestClient

    with TestClient(local_app) as raw:
        response = raw.post("/projects/whatever/generate/images", json={})
        assert response.status_code == 401
        assert raw.get("/jobs/whatever").status_code == 401
        assert raw.get("/projects/whatever/jobs").status_code == 401
