"""旧版点读书项目导入脚本的测试。

全部在 tmp_path 下构造迷你旧项目，绝不触碰真实 win_py/data。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import models
from app.errors import ConflictError, ValidationError
from import_legacy_project import COVER_PROMPT, import_legacy_project, main

#: 迷你旧项目里 4 个角色的参考图（源文件名 → 目标角色 id）。
REF_NAMES = {
    "peppa": "佩奇.png",
    "george": "乔治.png",
    "mummy-pig": "猪妈妈.jpeg",
    "daddy-pig": "猪爸爸.jpeg",
}


def _write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def build_legacy_project(root: Path) -> Path:
    """构造一个 3 页的迷你旧项目：4 个角色 + 全家 + 图/音占位文件。"""
    source = root / "迷你动物园"
    (source / "无字图").mkdir(parents=True)
    (source / "配音MP3").mkdir(parents=True)
    (source / "参考图").mkdir(parents=True)

    pages = [
        {
            "page_number": 1,
            "character": "佩奇 (Peppa)",
            "animal_cn": "大象",
            "animal_en": "Elephant",
            "visual_description": "佩奇给大象泼水",
            "image_prompt": "Peppa splashing water with an elephant",
            "point_reading_script": "佩奇和大象一起玩水",
        },
        {
            "page_number": 2,
            "character": "全家 (The Family)",
            "animal_cn": "猴子",
            "animal_en": "Monkey",
            "visual_description": "全家看猴子荡秋千",
            "image_prompt": "The pig family watching monkeys swing",
            "point_reading_script": "猴子在树上荡来荡去",
        },
        {
            "page_number": 3,
            "character": "乔治 (George)",
            "animal_cn": "海豚",
            "animal_en": "Dolphin",
            "visual_description": "乔治看海豚跳出海面",
            "image_prompt": "George watching a dolphin jump",
            "point_reading_script": "海豚跳出水面啦",
        },
    ]
    content = {
        "book_project": {
            "title": "迷你小猪 (Mini Peppa)",
            "total_pages": 3,
            "style_guide": {
                "base_style": "A cute 2D flat cartoon style, thick bold black outlines.",
                "background_rule": "Pure white background, isolated on white.",
                "character_rule": "The pig family are pink pigs with pig snouts.",
            },
            "pages": pages,
        }
    }
    (source / "content.json").write_text(
        json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    _write(source / "无字图" / "封面.png", b"cover-image")
    # 页码前缀后面不带分隔符也要能识别（模拟 `5企鹅.png`）。
    for number, name in ((1, "1-大象.png"), (2, "2猴子.png"), (3, "3海豚.png")):
        _write(source / "无字图" / name, f"image-{number}".encode("utf-8"))
    for number, name in ((1, "1-大象.mp3"), (2, "2-猴子.mp3"), (3, "3-海豚.mp3")):
        _write(source / "配音MP3" / name, f"audio-{number}".encode("utf-8"))
    _write(source / "配音MP3" / "封面.mp3", b"cover-audio")

    for index, (cid, name) in enumerate(REF_NAMES.items()):
        _write(source / "参考图" / name, f"ref-{cid}-{index}".encode("utf-8"))
    return source


def test_import_legacy_project_builds_v4_book(tmp_path: Path) -> None:
    source = build_legacy_project(tmp_path)
    data_dir = tmp_path / "data"

    summary = import_legacy_project(source, data_dir, book_id="mini-book")

    assert summary == {
        "book_id": "mini-book",
        "pages": 3,
        "characters": 4,
        "images": 4,  # 3 页插图 + 1 张封面
        "audios": 3,
    }

    book_dir = data_dir / "books" / "mini-book"
    book = json.loads((book_dir / "book.json").read_text(encoding="utf-8"))

    assert book["schema_version"] == 4
    meta = book["meta"]
    assert meta["id"] == "mini-book"
    assert meta["title_cn"] == "迷你小猪"
    assert meta["title_en"] == "Mini Peppa"
    assert meta["theme"] == "迷你动物园"
    assert meta["page_count"] == 3
    assert meta["template_id"] == "peppa-zoo"
    assert meta["template_version"] == 1
    assert meta["style_id"] == "default"
    assert meta["art_style"]["id"] == "legacy-2d"
    assert meta["art_style"]["name"] == "2D 卡通"
    expected_prompt = (
        "A cute 2D flat cartoon style, thick bold black outlines. "
        "Pure white background, isolated on white. "
        "The pig family are pink pigs with pig snouts."
    )
    assert meta["art_style"]["prompt"] == expected_prompt
    assert len(meta["art_style"]["prompt"]) <= 1000
    assert meta["created_at"]

    assert book["style"] == models.default_style()
    assert book["characters"] == [
        {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"},
        {"id": "george", "name_cn": "乔治", "name_en": "George"},
        {"id": "mummy-pig", "name_cn": "猪妈妈", "name_en": "Mummy Pig"},
        {"id": "daddy-pig", "name_cn": "猪爸爸", "name_en": "Daddy Pig"},
    ]

    cover = book["cover"]
    assert cover["character_ids"] == ["peppa", "george", "mummy-pig", "daddy-pig"]
    assert cover["visual_description"] == "佩奇一家四口站在动物园门口，开心地欢呼。"
    assert cover["image_prompt"] == COVER_PROMPT
    assert cover["image"] == "pages/000.png"
    assert cover["status"] == {"image": "done"}

    assert [page["number"] for page in book["pages"]] == [1, 2, 3]
    first, second, third = book["pages"]

    assert first["character_ids"] == ["peppa"]
    assert first["word_cn"] == "大象"
    assert first["word_en"] == "Elephant"
    assert first["visual_description"] == "佩奇给大象泼水"
    assert first["image_prompt"] == "Peppa splashing water with an elephant"
    assert first["transcript_cn"] == "佩奇和大象一起玩水"
    assert first["image"] == "pages/001.png"
    assert first["audio"] == "audio/001.mp3"
    assert first["status"] == {"script": "done", "image": "done", "audio": "done"}

    # 旧字段 `全家 (The Family)` 展开成 4 个角色，且不生成 the-family。
    assert second["character_ids"] == ["peppa", "george", "mummy-pig", "daddy-pig"]
    assert second["word_cn"] == "猴子"
    assert second["image_prompt"] == "The pig family watching monkeys swing"
    assert third["character_ids"] == ["george"]
    assert third["word_cn"] == "海豚"
    assert third["audio"] == "audio/003.mp3"

    models.validate_book(book)

    # 资源按字节复制。
    assert (book_dir / "pages" / "000.png").read_bytes() == b"cover-image"
    assert (book_dir / "pages" / "001.png").read_bytes() == b"image-1"
    assert (book_dir / "pages" / "002.png").read_bytes() == b"image-2"
    assert (book_dir / "pages" / "003.png").read_bytes() == b"image-3"
    assert (book_dir / "audio" / "001.mp3").read_bytes() == b"audio-1"
    assert (book_dir / "audio" / "002.mp3").read_bytes() == b"audio-2"
    assert (book_dir / "audio" / "003.mp3").read_bytes() == b"audio-3"
    # v4 不再有封面音频。
    assert not (book_dir / "audio" / "000.mp3").exists()


def test_import_legacy_project_creates_characters(tmp_path: Path) -> None:
    source = build_legacy_project(tmp_path)
    data_dir = tmp_path / "data"

    import_legacy_project(source, data_dir, book_id="mini-book")

    expected = {
        "peppa": ("佩奇", "Peppa", "female", "child", ".png"),
        "george": ("乔治", "George", "male", "child", ".png"),
        "mummy-pig": ("猪妈妈", "Mummy Pig", "female", ".", ".jpeg"),
        "daddy-pig": ("猪爸爸", "Daddy Pig", "male", ".", ".jpeg"),
    }
    for cid, (name_cn, name_en, gender, age_group, suffix) in expected.items():
        directory = data_dir / "characters" / cid
        assert directory.is_dir()
        data = json.loads((directory / "character.json").read_text(encoding="utf-8"))
        assert data["id"] == cid
        assert data["name_cn"] == name_cn
        assert data["name_en"] == name_en
        assert data["species_type"] == "humanoid_animal"
        assert data["species_name"] == "猪"
        assert data["gender"] == gender
        if age_group != ".":
            assert data["age_group"] == age_group
        assert data["personality"]
        assert data["appearance"]
        assert data["voice_style"] is None
        assert data["origin_type"] == "existing"
        assert data["art_style"] == "flat"
        assert data["voice_file"] == ""
        assert data["voice_id"] == ""
        assert data["voice_preset"] is None
        assert data["voice_prompt"] is None
        assert data["voice_preview"] is None
        assert data["voice_seed"] is None
        assert data["avatar"] == f"avatar{suffix}"
        assert data["ref_images"] == [f"ref/reference{suffix}"]
        assert data["created_at"] == data["updated_at"]
        assert data["created_at"]

        # 头像和参考图都是源参考图的字节副本。
        ref_bytes = (source / "参考图" / REF_NAMES[cid]).read_bytes()
        assert (directory / f"avatar{suffix}").read_bytes() == ref_bytes
        assert (directory / "ref" / f"reference{suffix}").read_bytes() == ref_bytes


def test_import_legacy_project_keeps_existing_data(tmp_path: Path) -> None:
    source = build_legacy_project(tmp_path)
    data_dir = tmp_path / "data"
    old_book = data_dir / "books" / "old-book" / "book.json"
    old_book.parent.mkdir(parents=True)
    old_book.write_text('{"schema_version": 4}', encoding="utf-8")
    old_character = data_dir / "characters" / "old-char" / "character.json"
    old_character.parent.mkdir(parents=True)
    old_character.write_text('{"id": "old-char"}', encoding="utf-8")

    import_legacy_project(source, data_dir, book_id="mini-book")

    assert old_book.read_text(encoding="utf-8") == '{"schema_version": 4}'
    assert old_character.read_text(encoding="utf-8") == '{"id": "old-char"}'
    assert sorted(path.name for path in (data_dir / "books").iterdir()) == [
        "mini-book",
        "old-book",
    ]


def test_import_legacy_project_rejects_existing_character(
    tmp_path: Path,
) -> None:
    source = build_legacy_project(tmp_path)
    data_dir = tmp_path / "data"
    existing = data_dir / "characters" / "peppa"
    existing.mkdir(parents=True)
    (existing / "character.json").write_text('{"id": "peppa"}', encoding="utf-8")

    with pytest.raises(ConflictError) as excinfo:
        import_legacy_project(source, data_dir, book_id="mini-book")

    assert "peppa" in excinfo.value.message
    assert "已存在" in excinfo.value.message
    # 冲突时不能留下半成品书籍目录。
    assert not (data_dir / "books" / "mini-book").exists()
    assert (existing / "character.json").read_text(encoding="utf-8") == '{"id": "peppa"}'
    assert not (data_dir / "characters" / "george").exists()


def test_import_legacy_project_reports_missing_audio(tmp_path: Path) -> None:
    source = build_legacy_project(tmp_path)
    (source / "配音MP3" / "2-猴子.mp3").unlink()

    with pytest.raises(ValidationError) as excinfo:
        import_legacy_project(source, tmp_path / "data", book_id="mini-book")

    message = excinfo.value.message
    assert "第 2 页" in message
    assert "配音" in message
    assert not (tmp_path / "data" / "books" / "mini-book").exists()


def test_import_legacy_project_reports_missing_image(tmp_path: Path) -> None:
    source = build_legacy_project(tmp_path)
    (source / "无字图" / "3海豚.png").unlink()

    with pytest.raises(ValidationError) as excinfo:
        import_legacy_project(source, tmp_path / "data", book_id="mini-book")

    message = excinfo.value.message
    assert "第 3 页" in message
    assert "插图" in message
    assert not (tmp_path / "data" / "books" / "mini-book").exists()


def test_import_legacy_project_generates_uuid(tmp_path: Path) -> None:
    source = build_legacy_project(tmp_path)
    data_dir = tmp_path / "data"

    summary = import_legacy_project(source, data_dir)

    book_id = summary["book_id"]
    assert len(book_id) == 36
    assert (data_dir / "books" / book_id / "book.json").is_file()


def test_cli_prints_json_summary(tmp_path: Path, capsys) -> None:
    source = build_legacy_project(tmp_path)
    data_dir = tmp_path / "data"

    code = main(
        [
            "--source",
            str(source),
            "--data-dir",
            str(data_dir),
            "--book-id",
            "cli-book",
        ]
    )
    assert code == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["book_id"] == "cli-book"
    assert payload["pages"] == 3
    assert payload["characters"] == 4
    assert payload["images"] == 4
    assert payload["audios"] == 3
