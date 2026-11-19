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
    # 导出文件名用书籍中文名，而不是项目 id
    assert output.name == "导出测试.docx"
    assert output.parent.name == "export"
    assert output.parent.parent.name == project["meta"]["id"]
    assert result["pages"] == 4
    assert validate_docx(output) == []

    with zipfile.ZipFile(output) as archive:
        media = [name for name in archive.namelist() if name.startswith("word/media/")]
        document_xml = archive.read("word/document.xml").decode("utf-8")
    assert len(media) >= 1
    assert "Elephant" in document_xml
    assert "大象" in document_xml


def test_export_filename_replaces_illegal_characters(client, local_app) -> None:
    project = make_project(client, 3)
    project_id = project["meta"]["id"]
    response = client.put(
        f"/projects/{project_id}",
        json={"title_cn": '动物/世界: 第1册?'},
    )
    assert response.status_code == 200, response.text

    response = client.post(f"/projects/{project_id}/export", json={})
    assert response.status_code == 200, response.text
    name = Path(response.json()["path"]).name
    assert name == "动物_世界_ 第1册_.docx"


def test_export_filename_falls_back_to_project_id(client, local_app) -> None:
    project = make_project(client, 3)
    project_id = project["meta"]["id"]
    response = client.put(f"/projects/{project_id}", json={"title_cn": "  "})
    assert response.status_code == 200, response.text

    response = client.post(f"/projects/{project_id}/export", json={})
    assert response.status_code == 200, response.text
    assert Path(response.json()["path"]).name == f"{project_id}.docx"


def test_safe_export_filename_rules() -> None:
    from app.services.render import safe_export_filename

    assert (
        safe_export_filename(
            {"meta": {"id": "abc-123", "title_cn": '  动物:世界?  '}}, "abc-123"
        )
        == "动物_世界_.docx"
    )
    # 结尾的点和空格要去掉
    assert (
        safe_export_filename(
            {"meta": {"id": "abc-123", "title_cn": "My Book...  "}}, "abc-123"
        )
        == "My Book.docx"
    )
    # 空标题回退项目 id
    assert (
        safe_export_filename({"meta": {"id": "abc-123", "title_cn": ""}}, "abc-123")
        == "abc-123.docx"
    )
    # 只有非法字符也算空
    assert (
        safe_export_filename({"meta": {"id": "abc-123", "title_cn": ' : / '}}, "abc-123")
        == "abc-123.docx"
    )
    # 超长标题截断到 120 字符（不含 .docx）
    name = safe_export_filename(
        {"meta": {"id": "abc-123", "title_cn": "标" * 200}}, "abc-123"
    )
    assert len(name) == 120 + len(".docx")
    assert name == "标" * 120 + ".docx"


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
    assert peppa["name"] == "中英单词绘本"
    assert len(peppa["sha256"]) == 64
    assert peppa["page_template"].endswith(".docx")
    assert "border" in peppa["style"]


def test_cover_image_prefers_book_cover(client, local_app) -> None:
    from app.services.render import _cover_image

    project = make_project(client, 3)
    project_dir = local_app.state.data_dir / "books" / project["meta"]["id"]
    pages_dir = project_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    custom = pages_dir / "custom-cover.png"
    Image.new("RGB", (120, 120), "blue").save(custom, "PNG")
    legacy = pages_dir / "cover.png"
    Image.new("RGB", (120, 120), "green").save(legacy, "PNG")

    response = client.put(
        f"/projects/{project['meta']['id']}/cover",
        json={"image": "pages/custom-cover.png"},
    )
    assert response.status_code == 200, response.text

    book = client.get(f"/projects/{project['meta']['id']}").json()
    assert book["cover"]["image"] == "pages/custom-cover.png"
    assert _cover_image(project_dir, book) == custom.resolve()


def test_cover_image_falls_back_to_legacy_rules(client, local_app) -> None:
    from app.services.render import _cover_image

    project = make_project(client, 3)
    project_dir = local_app.state.data_dir / "books" / project["meta"]["id"]
    pages_dir = project_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    legacy = pages_dir / "cover.png"
    Image.new("RGB", (120, 120), "green").save(legacy, "PNG")

    book = client.get(f"/projects/{project['meta']['id']}").json()
    assert book["cover"]["image"] == ""
    assert _cover_image(project_dir, book) == legacy.resolve()


def test_export_uses_book_cover_image(client, local_app) -> None:
    project = make_project(client, 3)
    project_id = project["meta"]["id"]
    project_dir = local_app.state.data_dir / "books" / project_id
    pages_dir = project_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    cover_bytes = b"\x89PNG-custom-cover"
    (pages_dir / "custom-cover.png").write_bytes(cover_bytes)
    Image.new("RGB", (120, 120), "white").save(pages_dir / "001.png", "PNG")

    response = client.put(
        f"/projects/{project_id}/pages/1",
        json={"image": "pages/001.png"},
    )
    assert response.status_code == 200, response.text
    response = client.put(
        f"/projects/{project_id}/cover",
        json={"image": "pages/custom-cover.png"},
    )
    assert response.status_code == 200, response.text

    response = client.post(f"/projects/{project_id}/export", json={})
    assert response.status_code == 200, response.text
    output = Path(response.json()["path"])
    with zipfile.ZipFile(output) as archive:
        media = [
            archive.read(name)
            for name in archive.namelist()
            if name.startswith("word/media/")
        ]
    assert cover_bytes in media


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
