from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.models import validate_book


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

    assert book["schema_version"] == 2
    assert book["meta"]["title_cn"] == "佩奇去动物园"
    assert book["meta"]["page_count"] == 5
    assert [page["number"] for page in book["pages"]] == [1, 2, 3, 4, 5]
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
        json={"animal_cn": "大象", "animal_en": "Elephant", "transcript_cn": "大象喝水"},
    )
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["animal_cn"] == "大象"
    assert page["transcript_cn"] == "大象喝水"

    assert client.delete(f"/projects/{project_id}").status_code == 200
    assert client.get(f"/projects/{project_id}").status_code == 404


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
