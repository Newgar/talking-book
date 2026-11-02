from __future__ import annotations

import json

from app.models import validate_book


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

    assert migrated["meta"]["page_count"] == 4
    assert migrated["meta"]["title_cn"] == "动物园"
    assert migrated["meta"]["title_en"] == "Zoo"
    assert len(migrated["pages"]) == 4
    assert [page["number"] for page in migrated["pages"]] == [1, 2, 3, 4]
    assert migrated["pages"][0]["animal_cn"] == "大象"
    assert migrated["pages"][0]["transcript_cn"] == "大象的鼻子长长的"
    assert migrated["pages"][0]["status"]["script"] == "done"
    assert {person["id"] for person in migrated["characters"]} == {"peppa", "george"}

    on_disk = local_app.state.data_dir / "books" / project_id / "book.json"
    stored = json.loads(on_disk.read_text(encoding="utf-8"))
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
