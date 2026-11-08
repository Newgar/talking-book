from __future__ import annotations

import json
import pathlib
import shutil

from fastapi.testclient import TestClient

from app.models import DEFAULT_ART_STYLE, validate_book
from app.services import store as store_module


class FakeCloud:
    """只实现 page()，用于 capture 请求 payload。"""

    def __init__(self, result: dict) -> None:
        self.result = result
        self.payloads: list[dict] = []
        self.closed = False

    def page(self, payload: dict) -> dict:
        self.payloads.append(payload)
        return self.result

    def close(self) -> None:
        self.closed = True


def use_fake(local_app, fake: FakeCloud) -> FakeCloud:
    local_app.state.cloud_client_factory = lambda: fake
    return fake


def make_project(client, pages: int = 4) -> dict:
    response = client.post(
        "/projects",
        json={
            "title_cn": "佩奇去动物园",
            "title_en": "Peppa Goes to the Zoo",
            "page_count": pages,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_project(client, local_app) -> None:
    book = make_project(client, 5)

    assert book["schema_version"] == 3
    assert book["meta"]["title_cn"] == "佩奇去动物园"
    assert book["meta"]["page_count"] == 5
    assert book["meta"]["art_style"] == DEFAULT_ART_STYLE
    assert [page["number"] for page in book["pages"]] == [1, 2, 3, 4, 5]
    assert book["pages"][0]["character_ids"] == ["peppa"]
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
