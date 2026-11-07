from __future__ import annotations

import zipfile
from pathlib import Path

from PIL import Image

from validate_docx import validate as validate_docx


def make_project(client, pages: int = 4) -> dict:
    response = client.post(
        "/projects",
        json={"title_cn": "导出测试", "title_en": "Export Test", "page_count": pages},
    )
    assert response.status_code == 201, response.text
    return response.json()


def attach_first_image(client, local_app, project: dict) -> None:
    project_dir = local_app.state.data_dir / "books" / project["meta"]["id"]
    image_path = project_dir / "pages" / "001.png"
    Image.new("RGB", (120, 120), "white").save(image_path, "PNG")
    # 先写 v3 文字字段，再单独挂图片：内容变更会主动清空已有图片/音频。
    response = client.put(
        f"/projects/{project['meta']['id']}/pages/1",
        json={"word_cn": "大象", "word_en": "Elephant", "transcript_cn": "大象的鼻子很长"},
    )
    assert response.status_code == 200, response.text
    response = client.put(
        f"/projects/{project['meta']['id']}/pages/1",
        json={"image": "pages/001.png"},
    )
    assert response.status_code == 200, response.text


def test_export_via_api(client, local_app) -> None:
    project = make_project(client, 4)
    attach_first_image(client, local_app, project)

    response = client.post(f"/projects/{project['meta']['id']}/export", json={})
    assert response.status_code == 200, response.text
    result = response.json()
    output = Path(result["path"])
    assert output.is_file()
    assert result["pages"] == 4
    assert validate_docx(output) == []

    with zipfile.ZipFile(output) as archive:
        media = [name for name in archive.namelist() if name.startswith("word/media/")]
        document_xml = archive.read("word/document.xml").decode("utf-8")
    assert len(media) >= 1
    assert "Elephant" in document_xml
    assert "大象" in document_xml


def test_offline_export(client, local_app) -> None:
    project = make_project(client, 3)
    session_file = local_app.state.data_dir / "session.json"
    assert not session_file.exists()

    response = client.post(f"/projects/{project['meta']['id']}/export", json={})
    assert response.status_code == 200, response.text
    assert validate_docx(Path(response.json()["path"])) == []

    login = client.post(
        "/cloud/login",
        json={"email": "user@example.com", "password": "secret"},
    )
    assert login.status_code == 404


def test_templates_list(client) -> None:
    response = client.get("/templates")
    assert response.status_code == 200, response.text
    templates = response.json()
    peppa = next(item for item in templates if item["id"] == "peppa-zoo")
    assert len(peppa["sha256"]) == 64
    assert peppa["page_template"].endswith(".docx")
    assert "border" in peppa["style"]


def test_settings_roundtrip(client) -> None:
    response = client.get("/settings")
    assert response.status_code == 200
    assert response.json()["cloud_base_url"].startswith("http://127.0.0.1:9")
    assert response.json()["cloud_logged_in"] is False

    response = client.put(
        "/settings",
        json={"concurrency": 4, "default_template": "peppa-zoo"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["concurrency"] == 4
    assert client.get("/settings").json()["concurrency"] == 4
