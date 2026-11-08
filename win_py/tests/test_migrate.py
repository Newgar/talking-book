from __future__ import annotations

import copy
import json

from app import models
from app.models import DEFAULT_ART_STYLE, validate_book


def make_project(client, pages: int = 3) -> dict:
    response = client.post(
        "/projects",
        json={"title_cn": "占位", "page_count": pages},
    )
    assert response.status_code == 201, response.text
    return response.json()


def v1_content() -> dict:
    return {
        "book_project": {
            "title": "动物园 (Zoo)",
            "total_pages": 4,
            "pages": [
                {
                    "page_number": 1,
                    "character": "佩奇 (Peppa)",
                    "animal_cn": "大象",
                    "animal_en": "Elephant",
                    "visual_description": "佩奇看着大象",
                    "image_prompt": "Peppa looking at an elephant",
                    "point_reading_script": "大象的鼻子长长的",
                },
                {
                    "page_number": 2,
                    "character": "乔治 (George)",
                    "animal_cn": "猴子",
                    "animal_en": "Monkey",
                    "point_reading_script": "猴子在树上跳",
                },
                {
                    "page_number": 3,
                    "character": "佩奇 (Peppa)",
                    "animal_cn": "北极熊",
                    "animal_en": "Polar Bear",
                    "point_reading_script": "北极熊住在冰上",
                },
                {
                    "page_number": 4,
                    "character": "佩奇 (Peppa)",
                    "animal_cn": "火烈鸟",
                    "animal_en": "Flamingo",
                    "point_reading_script": "火烈鸟是粉色的",
                },
            ],
        }
    }


def test_migrate_v1(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.post(
        f"/projects/{project_id}/import",
        json={"content": v1_content()},
    )
    assert response.status_code == 200, response.text
    migrated = response.json()
    validate_book(migrated)

    assert migrated["schema_version"] == 4
    assert migrated["meta"]["page_count"] == 4
    assert migrated["meta"]["title_cn"] == "动物园"
    assert migrated["meta"]["title_en"] == "Zoo"
    assert migrated["meta"]["art_style"] == DEFAULT_ART_STYLE
    assert len(migrated["pages"]) == 4
    assert [page["number"] for page in migrated["pages"]] == [1, 2, 3, 4]
    assert migrated["pages"][0]["character_ids"] == ["peppa"]
    assert migrated["pages"][0]["word_cn"] == "大象"
    assert migrated["pages"][0]["word_en"] == "Elephant"
    assert migrated["pages"][0]["transcript_cn"] == "大象的鼻子长长的"
    assert migrated["pages"][0]["status"]["script"] == "done"
    assert "character_id" not in migrated["pages"][0]
    assert "animal_cn" not in migrated["pages"][0]
    assert "animal_en" not in migrated["pages"][0]
    assert "transcript_en" not in migrated["pages"][0]
    assert {person["id"] for person in migrated["characters"]} == {"peppa", "george"}
    assert migrated["cover"]["character_ids"] == ["peppa", "george"]

    on_disk = local_app.state.data_dir / "books" / project_id / "book.json"
    stored = json.loads(on_disk.read_text(encoding="utf-8"))
    assert stored["schema_version"] == 4
    assert stored["pages"][3]["transcript_cn"] == "火烈鸟是粉色的"


def test_migrate_from_project_file(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    project_dir = local_app.state.data_dir / "books" / project_id
    (project_dir / "content.json").write_text(
        json.dumps(v1_content(), ensure_ascii=False), encoding="utf-8"
    )

    response = client.post(
        f"/projects/{project_id}/import",
        json={"path": "content.json"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["meta"]["page_count"] == 4


def test_migrate_accepts_raw_content_json(client) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]

    response = client.post(f"/projects/{project_id}/import", json=v1_content())
    assert response.status_code == 200, response.text
    assert response.json()["meta"]["page_count"] == 4


def test_migrate_path_traversal_rejected(client, local_app) -> None:
    book = make_project(client, 3)
    project_id = book["meta"]["id"]
    outside = local_app.state.data_dir / "outside.json"
    outside.write_text(json.dumps(v1_content(), ensure_ascii=False), encoding="utf-8")

    response = client.post(
        f"/projects/{project_id}/import",
        json={"path": "../outside.json"},
    )
    assert response.status_code == 400


def v2_book() -> dict:
    return {
        "schema_version": 2,
        "meta": {
            "id": "v2book",
            "title_cn": "旧书",
            "title_en": "Old Book",
            "page_count": 3,
            "template_id": "peppa-zoo",
            "template_version": 1,
            "style_id": "default",
            "created_at": "2026-01-01T00:00:00Z",
        },
        "style": models.default_style(),
        "characters": [
            {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"},
            {"id": "george", "name_cn": "乔治", "name_en": "George"},
        ],
        "pages": [
            {
                "number": 1,
                "character_id": "george",
                "animal_cn": "大象",
                "animal_en": "Elephant",
                "visual_description": "佩奇看着大象",
                "image_prompt": "Peppa looking at an elephant",
                "transcript_cn": "大象的鼻子长长的",
                "transcript_en": "The elephant has a long trunk",
                "image": "pages/001.png",
                "audio": "audio/001.mp3",
                "status": {"script": "done", "image": "done", "audio": "done"},
            },
            {
                "number": 2,
                "animal_cn": "猴子",
                "animal_en": "Monkey",
                "visual_description": "",
                "image_prompt": "",
                "transcript_cn": "",
                "transcript_en": "",
                "image": "",
                "audio": "",
                "status": {"script": "pending", "image": "pending", "audio": "pending"},
            },
            {
                "number": 3,
                "character_id": "george",
                "animal_cn": "北极熊",
                "animal_en": "Polar Bear",
                "visual_description": "",
                "image_prompt": "",
                "transcript_cn": "北极熊住在冰上",
                "transcript_en": "",
                "image": "",
                "audio": "",
                "status": {"script": "done", "image": "pending", "audio": "pending"},
            },
        ],
    }


def test_migrate_v2_to_v3() -> None:
    book = v2_book()

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["schema_version"] == 4
    assert migrated["meta"]["art_style"] == DEFAULT_ART_STYLE
    assert migrated["meta"]["theme"] == "旧书"
    assert migrated["pages"][0]["character_ids"] == ["george"]
    assert migrated["pages"][0]["word_cn"] == "大象"
    assert migrated["pages"][0]["word_en"] == "Elephant"
    assert migrated["pages"][0]["transcript_cn"] == "大象的鼻子长长的"
    # 缺少 character_id 时回退到书里的第一个角色
    assert migrated["pages"][1]["character_ids"] == ["peppa"]
    assert migrated["cover"]["character_ids"] == ["peppa", "george"]
    for page in migrated["pages"]:
        for legacy in ("character_id", "animal_cn", "animal_en", "transcript_en"):
            assert legacy not in page
    validate_book(migrated)


def test_migrate_v2_to_v3_is_idempotent() -> None:
    book = models.migrate_v2_to_v3(v2_book())
    snapshot = copy.deepcopy(book)

    again = models.migrate_v2_to_v3(book)

    assert again is book
    assert again == snapshot


def test_migrate_v2_to_v3_clears_word_that_matches_character_name() -> None:
    book = v2_book()
    book["characters"] = [
        {"id": "niuniu-mama", "name_cn": "妞妞妈妈", "name_en": "Mom"},
    ]
    book["pages"][0]["animal_cn"] = "妞妞妈妈"
    book["pages"][0]["animal_en"] = "Mom"

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["pages"][0]["word_cn"] == "待填写"
    assert migrated["pages"][0]["word_en"] == "TBD"


def test_migrate_v2_to_v3_keeps_normal_word() -> None:
    book = v2_book()
    book["characters"] = [
        {"id": "niuniu-mama", "name_cn": "妞妞妈妈", "name_en": "Mom"},
    ]
    book["pages"][0]["animal_cn"] = "大象"
    book["pages"][0]["animal_en"] = "Elephant"

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["pages"][0]["word_cn"] == "大象"
    assert migrated["pages"][0]["word_en"] == "Elephant"


def test_v4_book_is_not_affected_by_character_name_cleanup() -> None:
    book = models.migrate_v2_to_v3(v2_book())
    book["pages"][0]["word_cn"] = "妞妞妈妈"
    book["pages"][0]["word_en"] = "Mom"
    # 已是 v4，迁移不应改动任何字段。
    snapshot = copy.deepcopy(book)

    migrated = models.migrate_v2_to_v3(book)

    assert migrated is book
    assert migrated == snapshot
    assert migrated["pages"][0]["word_cn"] == "妞妞妈妈"
    assert migrated["pages"][0]["word_en"] == "Mom"


def test_migrate_v3_to_v4_adds_cover() -> None:
    book = models.migrate_v2_to_v3(v2_book())
    book.pop("cover")
    book["schema_version"] = 3

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["schema_version"] == 4
    assert migrated["cover"] == {
        "character_ids": ["peppa", "george"],
        "visual_description": "",
        "image_prompt": "",
        "image": "",
        "status": {"image": "pending"},
    }
    validate_book(migrated)


def test_migrate_v4_without_cover_is_filled() -> None:
    book = models.migrate_v2_to_v3(v2_book())
    book.pop("cover")

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["schema_version"] == 4
    assert migrated["cover"]["character_ids"] == ["peppa", "george"]
    validate_book(migrated)


def test_cover_character_ids_use_first_four_characters() -> None:
    book = models.migrate_v2_to_v3(v2_book())
    book.pop("cover")
    book["schema_version"] = 3
    book["characters"] = [
        {"id": "a", "name_cn": "甲", "name_en": "A"},
        {"id": "b", "name_cn": "乙", "name_en": "B"},
        {"id": "c", "name_cn": "丙", "name_en": "C"},
        {"id": "d", "name_cn": "丁", "name_en": "D"},
        {"id": "e", "name_cn": "戊", "name_en": "E"},
    ]
    for page in book["pages"]:
        page["character_ids"] = ["a"]

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["cover"]["character_ids"] == ["a", "b", "c", "d"]
    validate_book(migrated)


def test_migrate_v3_truncates_page_character_ids_to_four() -> None:
    book = models.migrate_v2_to_v3(v2_book())
    book.pop("cover")
    book["schema_version"] = 3
    book["characters"] = [
        {"id": "a", "name_cn": "甲", "name_en": "A"},
        {"id": "b", "name_cn": "乙", "name_en": "B"},
        {"id": "c", "name_cn": "丙", "name_en": "C"},
        {"id": "d", "name_cn": "丁", "name_en": "D"},
        {"id": "e", "name_cn": "戊", "name_en": "E"},
    ]
    for page in book["pages"]:
        page["character_ids"] = ["a"]
    book["pages"][0]["character_ids"] = ["a", "b", "c", "d", "e"]

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["schema_version"] == 4
    assert migrated["pages"][0]["character_ids"] == ["a", "b", "c", "d"]
    validate_book(migrated)


def test_v3_book_without_theme_gets_title_cn() -> None:
    book = v2_book()
    book["schema_version"] = 3

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["schema_version"] == 4
    assert migrated["meta"]["theme"] == "旧书"


def test_existing_theme_is_kept() -> None:
    book = v2_book()
    book["meta"]["theme"] = "消防站的一天"

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["meta"]["theme"] == "消防站的一天"


def test_blank_theme_falls_back_to_title() -> None:
    book = v2_book()
    book["meta"]["theme"] = "   "

    migrated = models.migrate_v2_to_v3(book)

    assert migrated["meta"]["theme"] == "旧书"


def test_get_project_migrates_without_writing(client, local_app) -> None:
    created = make_project(client, 3)
    project_id = created["meta"]["id"]
    book_file = local_app.state.data_dir / "books" / project_id / "book.json"

    legacy = copy.deepcopy(created)
    legacy["schema_version"] = 2
    legacy["meta"].pop("art_style", None)
    legacy["pages"][0]["character_id"] = "peppa"
    legacy["pages"][0]["animal_cn"] = "大象"
    legacy["pages"][0]["animal_en"] = "Elephant"
    legacy["pages"][0]["transcript_en"] = ""
    for page in legacy["pages"]:
        page.pop("character_ids")
        page.pop("word_cn")
        page.pop("word_en")
    book_file.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")

    response = client.get(f"/projects/{project_id}")
    assert response.status_code == 200, response.text
    migrated = response.json()
    assert migrated["schema_version"] == 4
    assert migrated["meta"]["art_style"] == DEFAULT_ART_STYLE
    assert migrated["pages"][0]["character_ids"] == ["peppa"]
    assert migrated["pages"][0]["word_cn"] == "大象"

    # 读取只做内存迁移，不修改磁盘上的旧文件
    on_disk = json.loads(book_file.read_text(encoding="utf-8"))
    assert on_disk["schema_version"] == 2
