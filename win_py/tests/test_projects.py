from __future__ import annotations

import json
import pathlib
import shutil

import pytest
from fastapi.testclient import TestClient

from app.errors import CloudError, ValidationError
from app.models import DEFAULT_ART_STYLE, validate_book
from app.services import store as store_module


class FakeCloud:
    """只实现 page()，用于 capture 请求 payload。"""

    def __init__(self, result: dict, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.payloads: list[dict] = []
        self.closed = False

    def page(self, payload: dict) -> dict:
        self.payloads.append(payload)
        if self.error is not None:
            raise self.error
        return self.result

    def close(self) -> None:
        self.closed = True


def use_fake(local_app, fake: FakeCloud) -> FakeCloud:
    local_app.state.cloud_client_factory = lambda: fake
    return fake


def make_project(
    client,
    pages: int = 4,
    *,
    theme: str = "佩奇去动物园",
    characters: list[dict] | None = None,
) -> dict:
    body: dict = {
        "title_cn": "佩奇去动物园",
        "title_en": "Peppa Goes to the Zoo",
        "theme": theme,
        "page_count": pages,
    }
    if characters:
        body["characters"] = characters
    response = client.post("/projects", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_project(client, local_app) -> None:
    book = make_project(client, 5)

    assert book["schema_version"] == 4
    assert book["meta"]["title_cn"] == "佩奇去动物园"
    assert book["meta"]["theme"] == "佩奇去动物园"
    assert book["meta"]["page_count"] == 5
    assert book["meta"]["art_style"] == DEFAULT_ART_STYLE
    assert [page["number"] for page in book["pages"]] == [1, 2, 3, 4, 5]
    assert book["pages"][0]["character_ids"] == ["peppa"]
    assert book["cover"] == {
        "character_ids": ["peppa"],
        "visual_description": "",
        "image_prompt": "",
        "image": "",
        "status": {"image": "pending"},
    }
    assert "character_id" not in book["pages"][0]
    validate_book(book)

    project_dir = local_app.state.data_dir / "books" / book["meta"]["id"]
    book_file = project_dir / "book.json"
    assert book_file.is_file()
    assert (project_dir / "pages").is_dir()
    assert (project_dir / "audio").is_dir()
    assert json.loads(book_file.read_text(encoding="utf-8"))["meta"]["id"] == book["meta"]["id"]

    listing = client.get("/projects")
    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()] == [book["meta"]["id"]]
    assert listing.json()[0]["theme"] == "佩奇去动物园"


def test_create_project_with_art_style(client) -> None:
    art_style = {"id": "oil", "name": "油画", "prompt": "oil painting, thick brush strokes"}
    response = client.post(
        "/projects",
        json={
            "title_cn": "油画书",
            "page_count": 3,
            "art_style": art_style,
        },
    )
    assert response.status_code == 201, response.text
    book = response.json()
    assert book["meta"]["art_style"] == art_style
    validate_book(book)


def test_create_project_initial_cover_uses_first_four_characters(client) -> None:
    characters = [
        {"id": cid, "name_cn": name, "name_en": cid.title()}
        for cid, name in (
            ("peppa", "佩奇"),
            ("george", "乔治"),
            ("suzy", "苏西"),
            ("daddy", "猪爸爸"),
            ("mummy", "猪妈妈"),
        )
    ]
    book = make_project(client, 3, characters=characters)

    assert book["cover"]["character_ids"] == ["peppa", "george", "suzy", "daddy"]
    assert book["cover"]["visual_description"] == ""
    assert book["cover"]["image_prompt"] == ""
    assert book["cover"]["image"] == ""
    assert book["cover"]["status"] == {"image": "pending"}
    validate_book(book)


def test_update_cover(client) -> None:
    book = make_project(
        client,
        3,
        characters=[
            {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"},
            {"id": "george", "name_cn": "乔治", "name_en": "George"},
            {"id": "suzy", "name_cn": "苏西", "name_en": "Suzy"},
        ],
    )
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}/cover",
        json={
            "title_cn": "消防站的一天",
            "title_en": "A Day at the Fire Station",
            "character_ids": ["george", "peppa"],
            "visual_description": "佩奇和乔治站在消防站门口",
        },
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["meta"]["title_cn"] == "消防站的一天"
    assert updated["meta"]["title_en"] == "A Day at the Fire Station"
    assert updated["cover"]["character_ids"] == ["george", "peppa"]
    assert updated["cover"]["visual_description"] == "佩奇和乔治站在消防站门口"
    assert updated["cover"]["image"] == ""
    assert updated["cover"]["status"]["image"] == "pending"
    validate_book(updated)

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["cover"]["character_ids"] == ["george", "peppa"]


def test_update_cover_content_change_clears_image(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}/cover",
        json={
            "character_ids": ["peppa"],
            "visual_description": "佩奇在消防站门口",
            "image": "cover.png",
            "status": {"image": "done"},
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["cover"]["image"] == "cover.png"
    assert response.json()["cover"]["status"]["image"] == "done"

    response = client.put(
        f"/projects/{project_id}/cover",
        json={"visual_description": "佩奇在消防站里"},
    )
    assert response.status_code == 200, response.text
    cover = response.json()["cover"]
    assert cover["visual_description"] == "佩奇在消防站里"
    assert cover["image"] == ""
    assert cover["status"]["image"] == "pending"

    # 只改提示词、标题或图片路径时，不应该清掉已经生成的封面图。
    response = client.put(
        f"/projects/{project_id}/cover",
        json={"image": "cover.png", "status": {"image": "done"}},
    )
    assert response.status_code == 200, response.text
    response = client.put(
        f"/projects/{project_id}/cover",
        json={"image_prompt": "ART STYLE cover prompt", "title_cn": "新标题"},
    )
    assert response.status_code == 200, response.text
    cover = response.json()["cover"]
    assert cover["image_prompt"] == "ART STYLE cover prompt"
    assert cover["image"] == "cover.png"
    assert cover["status"]["image"] == "done"
    validate_book(response.json())


def test_update_cover_rejects_unknown_character(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}/cover",
        json={"character_ids": ["nobody"]},
    )
    assert response.status_code == 400, response.text
    assert "角色" in response.json()["detail"]


def test_cover_prompt_uses_cloud(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    client.put(
        f"/projects/{project_id}/cover",
        json={
            "character_ids": ["peppa"],
            "visual_description": "佩奇站在消防站门口",
            "image": "cover.png",
            "status": {"image": "done"},
        },
    )

    fake = use_fake(
        local_app,
        FakeCloud({"image_prompt": "ART STYLE, Peppa at the fire station"}),
    )

    response = client.post(f"/projects/{project_id}/cover/prompt")
    assert response.status_code == 200, response.text
    assert fake.closed is True
    payload = fake.payloads[0]
    assert payload["mode"] == "prompt"
    assert payload["current"]["character_ids"] == ["peppa"]
    assert payload["current"]["visual_description"] == "佩奇站在消防站门口"
    assert payload["current"]["word_cn"] == ""
    assert payload["current"]["word_en"] == ""
    assert payload["current"]["transcript_cn"] == ""
    assert payload["characters"][0]["id"] == "peppa"
    assert payload["style"] == DEFAULT_ART_STYLE

    updated = response.json()
    assert updated["cover"]["image_prompt"] == "ART STYLE, Peppa at the fire station"
    assert updated["cover"]["image"] == "cover.png"
    assert updated["cover"]["status"]["image"] == "done"
    validate_book(updated)


def test_page_allows_four_characters_but_not_five(client) -> None:
    characters = [
        {"id": cid, "name_cn": name, "name_en": cid.title()}
        for cid, name in (
            ("peppa", "佩奇"),
            ("george", "乔治"),
            ("suzy", "苏西"),
            ("daddy", "猪爸爸"),
            ("mummy", "猪妈妈"),
        )
    ]
    book = make_project(client, 3, characters=characters)
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}/pages/1",
        json={"character_ids": ["peppa", "george", "suzy", "daddy"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["character_ids"] == ["peppa", "george", "suzy", "daddy"]

    response = client.put(
        f"/projects/{project_id}/pages/1",
        json={"character_ids": ["peppa", "george", "suzy", "daddy", "mummy"]},
    )
    assert response.status_code == 422, response.text


def test_project_update_and_delete(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}",
        json={"title_en": "New Title", "page_count": 4},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    validate_book(updated)
    assert updated["meta"]["title_en"] == "New Title"
    assert len(updated["pages"]) == 4
    assert updated["pages"][-1]["number"] == 4

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "word_cn": "大象",
            "word_en": "Elephant",
            "transcript_cn": "大象喝水",
        },
    )
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["word_cn"] == "大象"
    assert page["word_en"] == "Elephant"
    assert page["transcript_cn"] == "大象喝水"

    assert client.delete(f"/projects/{project_id}").status_code == 200
    assert client.get(f"/projects/{project_id}").status_code == 404


def test_delete_project_locked_keeps_files_and_returns_409(
    client, local_app, monkeypatch
) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    project_dir = local_app.state.data_dir / "books" / project_id

    original_rename = pathlib.Path.rename

    def fake_rename(self, target):
        if store_module.TRASH_SUFFIX in pathlib.Path(target).name:
            raise PermissionError(32, "in use")
        return original_rename(self, target)

    monkeypatch.setattr(pathlib.Path, "rename", fake_rename)

    response = client.delete(f"/projects/{project_id}")
    assert response.status_code == 409, response.text
    assert "占用" in response.json()["detail"]

    # 改名失败时什么都不删：项目和 book.json 都还在。
    assert client.get(f"/projects/{project_id}").status_code == 200
    assert (project_dir / "book.json").is_file()


def test_delete_project_cleanup_failure_still_succeeds(
    client, local_app, monkeypatch
) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    project_dir = local_app.state.data_dir / "books" / project_id

    original_rmtree = shutil.rmtree
    rmtree_calls: list[pathlib.Path] = []

    def fake_rmtree(path, *args, **kwargs):
        target = pathlib.Path(path)
        if store_module.TRASH_SUFFIX in target.name:
            rmtree_calls.append(target)
            raise PermissionError(32, "in use")
        return original_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(store_module.shutil, "rmtree", fake_rmtree)

    response = client.delete(f"/projects/{project_id}")
    assert response.status_code == 200, response.text
    assert rmtree_calls, "应尝试清理回收站目录"

    assert client.get(f"/projects/{project_id}").status_code == 404
    listing = client.get("/projects").json()
    assert project_id not in [item["id"] for item in listing]
    # 回收站目录可能残留，这是允许的。
    assert not project_dir.is_dir()


def test_list_projects_ignores_trash_dirs(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    books_root = local_app.state.data_dir / "books"
    project_dir = books_root / project_id
    trash_dir = books_root / f"{project_id}{store_module.TRASH_SUFFIX}test"
    project_dir.rename(trash_dir)
    assert (trash_dir / "book.json").is_file()

    listing = client.get("/projects").json()
    assert project_id not in [item["id"] for item in listing]

    client.app.state.projects.cleanup_trash()
    assert not trash_dir.exists()


def test_update_page_v3_fields_resets_assets(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={"image": "pages/002.png", "audio": "audio/002.mp3"},
    )
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["image"] == "pages/002.png"
    assert page["audio"] == "audio/002.mp3"

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "character_ids": ["peppa"],
            "word_cn": "长颈鹿",
            "word_en": "Giraffe",
            "visual_description": "佩奇抬头看长颈鹿",
            "transcript_cn": "长颈鹿的脖子真长",
        },
    )
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["character_ids"] == ["peppa"]
    assert page["word_cn"] == "长颈鹿"
    assert page["word_en"] == "Giraffe"
    assert page["visual_description"] == "佩奇抬头看长颈鹿"
    assert page["transcript_cn"] == "长颈鹿的脖子真长"
    assert page["image"] == ""
    assert page["audio"] == ""
    assert page["status"]["image"] == "pending"
    assert page["status"]["audio"] == "pending"

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][1]["image"] == ""
    validate_book(saved)


def test_update_page_unchanged_content_keeps_assets(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "character_ids": ["peppa"],
            "word_cn": "长颈鹿",
            "word_en": "Giraffe",
            "visual_description": "佩奇抬头看长颈鹿",
            "transcript_cn": "长颈鹿的脖子真长",
        },
    )
    assert response.status_code == 200, response.text

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "image": "pages/002.png",
            "audio": "audio/002.mp3",
            "status": {"script": "done", "image": "done", "audio": "done"},
        },
    )
    assert response.status_code == 200, response.text

    # 前端每次保存都会提交全部内容字段；值没变时不能清掉旧图旧音。
    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "character_ids": ["peppa"],
            "word_cn": "长颈鹿",
            "word_en": "Giraffe",
            "visual_description": "佩奇抬头看长颈鹿",
            "transcript_cn": "长颈鹿的脖子真长",
        },
    )
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["image"] == "pages/002.png"
    assert page["audio"] == "audio/002.mp3"
    assert page["status"]["script"] == "done"
    assert page["status"]["image"] == "done"
    assert page["status"]["audio"] == "done"

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][1]["image"] == "pages/002.png"
    assert saved["pages"][1]["audio"] == "audio/002.mp3"
    validate_book(saved)


def test_update_page_changed_visual_description_resets_assets(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "character_ids": ["peppa"],
            "word_cn": "长颈鹿",
            "word_en": "Giraffe",
            "visual_description": "佩奇抬头看长颈鹿",
            "transcript_cn": "长颈鹿的脖子真长",
        },
    )
    assert response.status_code == 200, response.text

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "image": "pages/002.png",
            "audio": "audio/002.mp3",
            "status": {"script": "done", "image": "done", "audio": "done"},
        },
    )
    assert response.status_code == 200, response.text

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "character_ids": ["peppa"],
            "word_cn": "长颈鹿",
            "word_en": "Giraffe",
            "visual_description": "佩奇在树下给长颈鹿打招呼",
            "transcript_cn": "长颈鹿的脖子真长",
        },
    )
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["visual_description"] == "佩奇在树下给长颈鹿打招呼"
    assert page["image"] == ""
    assert page["audio"] == ""
    assert page["status"]["image"] == "pending"
    assert page["status"]["audio"] == "pending"

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][1]["image"] == ""
    assert saved["pages"][1]["audio"] == ""
    validate_book(saved)


def test_update_page_image_prompt_only_keeps_assets(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "image": "pages/002.png",
            "audio": "audio/002.mp3",
            "status": {"script": "done", "image": "done", "audio": "done"},
        },
    )
    assert response.status_code == 200, response.text

    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={"image_prompt": "Peppa looking at a giraffe"},
    )
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["image_prompt"] == "Peppa looking at a giraffe"
    assert page["image"] == "pages/002.png"
    assert page["audio"] == "audio/002.mp3"
    assert page["status"]["image"] == "done"
    assert page["status"]["audio"] == "done"


def test_update_page_rejects_old_fields(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.put(
        f"/projects/{project_id}/pages/1",
        json={"animal_cn": "大象"},
    )
    assert response.status_code == 422, response.text


def test_regenerate_page_uses_cloud(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    client.put(
        f"/projects/{project_id}/pages/2",
        json={"image": "pages/002.png", "audio": "audio/002.mp3"},
    )

    fake = use_fake(
        local_app,
        FakeCloud(
            {
                "page": {
                    "character_ids": ["peppa"],
                    "word_cn": "大象",
                    "word_en": "Elephant",
                    "visual_description": "佩奇看到大象",
                    "image_prompt": "Peppa looking at an elephant",
                    "transcript_cn": "大象的鼻子长长的",
                },
                "balance": 88,
            }
        ),
    )

    response = client.post(
        f"/projects/{project_id}/pages/2/regenerate",
        json={"mode": "random"},
    )
    assert response.status_code == 200, response.text
    assert fake.closed is True
    assert len(fake.payloads) == 1
    payload = fake.payloads[0]
    assert payload["mode"] == "content"
    assert payload["theme"] == "佩奇去动物园"
    assert payload["page_number"] == 2
    assert payload["page_count"] == 3
    assert payload["style"] == DEFAULT_ART_STYLE
    assert payload["characters"][0]["id"] == "peppa"
    assert payload["characters"][0]["name_cn"] == "佩奇"
    assert payload["current"]["number"] == 2
    assert payload["replacement"] == {"mode": "random", "word_cn": None}

    page = response.json()
    assert page["number"] == 2
    assert page["word_cn"] == "大象"
    assert page["word_en"] == "Elephant"
    assert page["visual_description"] == "佩奇看到大象"
    assert page["image_prompt"] == "Peppa looking at an elephant"
    assert page["transcript_cn"] == "大象的鼻子长长的"
    assert page["image"] == ""
    assert page["audio"] == ""
    assert page["status"]["image"] == "pending"
    assert page["status"]["audio"] == "pending"
    assert page["balance"] == 88

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][1]["word_cn"] == "大象"
    validate_book(saved)


def test_regenerate_page_prefers_meta_theme(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    book_file = local_app.state.data_dir / "books" / project_id / "book.json"
    stored = json.loads(book_file.read_text(encoding="utf-8"))
    stored["meta"]["theme"] = "消防站的一天"
    book_file.write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")

    fake = use_fake(
        local_app,
        FakeCloud(
            {
                "page": {
                    "character_ids": ["peppa"],
                    "word_cn": "消防车",
                    "word_en": "Fire Engine",
                    "visual_description": "佩奇看到消防车",
                    "image_prompt": "Peppa looking at a fire engine",
                    "transcript_cn": "哇，消防车来啦！",
                }
            }
        ),
    )

    response = client.post(
        f"/projects/{project_id}/pages/1/regenerate",
        json={"mode": "random"},
    )
    assert response.status_code == 200, response.text
    assert fake.payloads[0]["theme"] == "消防站的一天"

    listing = client.get("/projects").json()
    assert listing[0]["theme"] == "消防站的一天"


def test_regenerate_page_falls_back_to_title(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    book_file = local_app.state.data_dir / "books" / project_id / "book.json"
    stored = json.loads(book_file.read_text(encoding="utf-8"))
    stored["meta"].pop("theme", None)
    book_file.write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")

    fake = use_fake(local_app, FakeCloud({"page": {"word_cn": "狮子", "word_en": "Lion"}}))

    response = client.post(
        f"/projects/{project_id}/pages/1/regenerate",
        json={"mode": "random"},
    )
    assert response.status_code == 200, response.text
    # 旧书没有 theme 时回退到 title_cn。
    assert fake.payloads[0]["theme"] == "佩奇去动物园"


def _write_page_words(local_app, project_id: str, words: dict[int, str]) -> None:
    book_file = local_app.state.data_dir / "books" / project_id / "book.json"
    stored = json.loads(book_file.read_text(encoding="utf-8"))
    for page in stored["pages"]:
        page["word_cn"] = words[page["number"]]
    book_file.write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")


def test_regenerate_page_sends_existing_words(client, local_app) -> None:
    book = make_project(client, 8)
    project_id = book["meta"]["id"]
    _write_page_words(
        local_app,
        project_id,
        {
            1: " 大象 ",
            2: "长颈鹿",  # 当前页，不应出现在 existing_words 里
            3: "袋鼠",
            4: "待填写",
            5: "大象",  # 与第 1 页重复
            6: "TBD",
            7: "   ",  # 空白值（strip 后为空）
            8: "老虎",
        },
    )

    fake = use_fake(
        local_app,
        FakeCloud(
            {
                "page": {
                    "word_cn": "长颈鹿",
                    "word_en": "Giraffe",
                }
            }
        ),
    )

    response = client.post(
        f"/projects/{project_id}/pages/2/regenerate",
        json={"mode": "random"},
    )
    assert response.status_code == 200, response.text

    payload = fake.payloads[0]
    assert payload["existing_words"] == ["大象", "袋鼠", "老虎"]
    assert "长颈鹿" not in payload["existing_words"]
    assert "" not in payload["existing_words"]
    assert "待填写" not in payload["existing_words"]
    assert "TBD" not in payload["existing_words"]


def test_regenerate_page_existing_words_capped_at_twenty(client, local_app) -> None:
    book = make_project(client, 30)
    project_id = book["meta"]["id"]
    _write_page_words(
        local_app,
        project_id,
        {number: f"词{number:02d}" for number in range(1, 31)},
    )

    fake = use_fake(
        local_app,
        FakeCloud({"page": {"word_cn": "新词", "word_en": "New"}}),
    )

    response = client.post(
        f"/projects/{project_id}/pages/1/regenerate",
        json={"mode": "random"},
    )
    assert response.status_code == 200, response.text

    existing = fake.payloads[0]["existing_words"]
    # 排除当前页后按页序取前 20 个。
    assert existing == [f"词{number:02d}" for number in range(2, 22)]


def test_prompt_page_uses_cloud(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    client.put(
        f"/projects/{project_id}/pages/2",
        json={"image": "pages/002.png"},
    )

    fake = use_fake(local_app, FakeCloud({"image_prompt": "A giraffe under the tree"}))

    response = client.post(f"/projects/{project_id}/pages/2/prompt")
    assert response.status_code == 200, response.text
    assert fake.closed is True
    payload = fake.payloads[0]
    assert payload["mode"] == "prompt"
    assert payload["style"] == DEFAULT_ART_STYLE
    assert payload["characters"][0]["id"] == "peppa"
    assert payload["current"]["number"] == 2

    page = response.json()
    assert page["image_prompt"] == "A giraffe under the tree"
    assert page["image"] == "pages/002.png"

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][1]["image_prompt"] == "A giraffe under the tree"
    assert saved["pages"][1]["image"] == "pages/002.png"
    validate_book(saved)


def test_path_traversal_rejected(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    for bad_path in ("../../etc/passwd", "C:\\Windows\\win.ini", "pages/../../secret.png"):
        response = client.put(
            f"/projects/{project_id}/pages/1",
            json={"image": bad_path},
        )
        assert response.status_code == 400, response.text
        assert "路径" in response.json()["detail"]

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][0]["image"] == ""


def test_local_token_required(local_app) -> None:
    with TestClient(local_app) as raw:
        response = raw.get("/projects")
        assert response.status_code == 401
        assert "令牌" in response.json()["detail"]

        response = raw.get("/projects", headers={"X-Local-Token": "wrong"})
        assert response.status_code == 401

        assert raw.get("/health").status_code == 200


def test_system_info_reports_cloud(client) -> None:
    response = client.get("/system/info")
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "cloud"
    assert body["capabilities"] == {
        "account": True,
        "billing": True,
        "model_config": False,
        "cloud_settings": True,
    }


def _prepare_visual_page(client, project_id: str) -> None:
    """第 2 页写入完整的旧画面/配音/台词，供重画测试断言保留效果。"""
    response = client.put(
        f"/projects/{project_id}/pages/2",
        json={
            "character_ids": ["peppa"],
            "word_cn": "雨伞",
            "word_en": "Umbrella",
            "visual_description": "佩奇在门口看雨",
            "image_prompt": "Peppa watching the rain",
            "transcript_cn": "下雨啦，我们带伞吧",
            "image": "pages/002.png",
            "audio": "audio/002.mp3",
            "status": {"script": "done", "image": "done", "audio": "done"},
        },
    )
    assert response.status_code == 200, response.text


def test_page_visual_regenerates_description_and_keeps_audio(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    _prepare_visual_page(client, project_id)

    fake = use_fake(
        local_app,
        FakeCloud(
            {
                "mode": "visual",
                "visual_description": "佩奇撑着黄伞在雨里散步",
                "image_prompt": "Peppa walking in the rain with a yellow umbrella",
                "charged_points": 2,
                "balance": 66,
            }
        ),
    )

    response = client.post(f"/projects/{project_id}/pages/2/visual", json={})
    assert response.status_code == 200, response.text
    assert fake.closed is True
    assert len(fake.payloads) == 1
    payload = fake.payloads[0]
    assert payload["mode"] == "visual"
    assert payload["theme"] == "佩奇去动物园"
    assert payload["page_number"] == 2
    assert payload["page_count"] == 3
    assert payload["style"] == DEFAULT_ART_STYLE
    assert payload["characters"][0]["id"] == "peppa"
    assert payload["current"]["number"] == 2
    # 新画面描述模式必须把旧描述交给云端参考。
    assert payload["current"]["visual_description"] == "佩奇在门口看雨"
    assert set(payload["current"]) == {
        "number",
        "character_ids",
        "word_cn",
        "word_en",
        "visual_description",
        "image_prompt",
        "transcript_cn",
    }

    page = response.json()
    assert page["number"] == 2
    assert page["visual_description"] == "佩奇撑着黄伞在雨里散步"
    assert page["image_prompt"] == "Peppa walking in the rain with a yellow umbrella"
    # 只重置图片：旧图清空、图片状态回到 pending。
    assert page["image"] == ""
    assert page["status"]["image"] == "pending"
    # 配音和台词必须原样保留。
    assert page["audio"] == "audio/002.mp3"
    assert page["status"]["audio"] == "done"
    assert page["status"]["script"] == "done"
    assert page["transcript_cn"] == "下雨啦，我们带伞吧"
    assert page["word_cn"] == "雨伞"
    assert page["word_en"] == "Umbrella"
    assert page["character_ids"] == ["peppa"]
    assert page["balance"] == 66

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][1]["image"] == ""
    assert saved["pages"][1]["audio"] == "audio/002.mp3"
    assert saved["pages"][1]["status"]["audio"] == "done"
    validate_book(saved)


def test_page_visual_custom_description_uses_prompt_mode(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    _prepare_visual_page(client, project_id)

    fake = use_fake(
        local_app,
        FakeCloud(
            {
                "mode": "prompt",
                "image_prompt": "Peppa flying a kite on the green grass",
                "balance": 55,
            }
        ),
    )

    custom = "  佩奇在草地上放风筝  "
    response = client.post(
        f"/projects/{project_id}/pages/2/visual",
        json={"visual_description": custom},
    )
    assert response.status_code == 200, response.text
    assert fake.closed is True
    payload = fake.payloads[0]
    assert payload["mode"] == "prompt"
    assert payload["theme"] == "佩奇去动物园"
    assert payload["page_count"] == 3
    assert payload["style"] == DEFAULT_ART_STYLE
    # 自定义描述去掉首尾空白后传给云端。
    assert payload["current"]["visual_description"] == "佩奇在草地上放风筝"

    page = response.json()
    assert page["visual_description"] == "佩奇在草地上放风筝"
    assert page["image_prompt"] == "Peppa flying a kite on the green grass"
    assert page["image"] == ""
    assert page["status"]["image"] == "pending"
    assert page["audio"] == "audio/002.mp3"
    assert page["status"]["audio"] == "done"
    assert page["balance"] == 55

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][1]["visual_description"] == "佩奇在草地上放风筝"
    assert saved["pages"][1]["audio"] == "audio/002.mp3"


def test_page_visual_blank_description_falls_back_to_visual_mode(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    _prepare_visual_page(client, project_id)

    fake = use_fake(
        local_app,
        FakeCloud(
            {
                "visual_description": "佩奇在门口看雨",
                "image_prompt": "Peppa watching the rain from the door",
            }
        ),
    )

    response = client.post(
        f"/projects/{project_id}/pages/2/visual",
        json={"visual_description": "   "},
    )
    assert response.status_code == 200, response.text
    assert fake.payloads[0]["mode"] == "visual"
    assert fake.payloads[0]["current"]["visual_description"] == "佩奇在门口看雨"


def test_page_visual_missing_cloud_fields_returns_chinese(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    _prepare_visual_page(client, project_id)

    # 新画面描述模式缺少 visual_description。
    use_fake(local_app, FakeCloud({"image_prompt": "Peppa watching the rain"}))
    response = client.post(f"/projects/{project_id}/pages/2/visual", json={})
    assert response.status_code == 400, response.text
    assert "画面描述" in response.json()["detail"]

    # 缺少生图提示词。
    use_fake(local_app, FakeCloud({"visual_description": "新的画面"}))
    response = client.post(f"/projects/{project_id}/pages/2/visual", json={})
    assert response.status_code == 400, response.text
    assert "生图提示词" in response.json()["detail"]

    # 失败时不能改动页面。
    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][1]["visual_description"] == "佩奇在门口看雨"
    assert saved["pages"][1]["image"] == "pages/002.png"


def test_page_visual_cloud_error_returns_chinese(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    _prepare_visual_page(client, project_id)

    fake = use_fake(
        local_app,
        FakeCloud({}, error=CloudError("积分不足，请充值后再试", 402)),
    )

    response = client.post(f"/projects/{project_id}/pages/2/visual", json={})
    assert response.status_code == 402, response.text
    assert "积分不足" in response.json()["detail"]
    assert fake.closed is True

    saved = client.get(f"/projects/{project_id}").json()
    assert saved["pages"][1]["image"] == "pages/002.png"
    assert saved["pages"][1]["audio"] == "audio/002.mp3"


def test_page_visual_missing_page_returns_404(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.post(f"/projects/{project_id}/pages/9/visual", json={})
    assert response.status_code == 404, response.text
    assert "第 9 页不存在" in response.json()["detail"]


def test_update_page_visual_validates_length(local_app) -> None:
    store = local_app.state.projects
    book = store.create_project(
        title_cn="测试书",
        title_en="Test Book",
        theme="测试主题",
        page_count=3,
    )
    project_id = book["meta"]["id"]

    with pytest.raises(ValidationError):
        store.update_page_visual(project_id, 1, "画面", "x" * 4001)

    with pytest.raises(ValidationError):
        store.update_page_visual(project_id, 1, "x" * 2001, "prompt")

    with pytest.raises(ValidationError):
        store.update_page_visual(project_id, 1, "   ", "prompt")
