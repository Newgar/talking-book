#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把旧版点读书项目导入 win_py/data（schema v4）。

旧项目目录约定（M0 产物）::

    佩奇一家去动物园/
      content.json          # book_project + pages
      无字图/               # 1-大象.png … 20-海豚.png + 封面.png
      配音MP3/              # 1-大象.mp3 … 20-海豚.mp3 + 封面.mp3（忽略）
      参考图/               # 佩奇.png / 乔治.png / 猪妈妈.jpeg / 猪爸爸.jpeg

用法::

    python win_py\\scripts\\import_legacy_project.py ^
        --source "E:\\Media\\点读书\\佩奇一家去动物园" ^
        --data-dir win_py/data

导入只新增数据，不改动 win_py/data 里已有的书籍与角色：
书籍目录或任一角色目录已存在时直接报中文错误并放弃本次导入。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any

WIN_PY = Path(__file__).resolve().parents[1]
if str(WIN_PY) not in sys.path:
    sys.path.insert(0, str(WIN_PY))

from app import models  # noqa: E402
from app.errors import AppError, ConflictError, ValidationError  # noqa: E402
from app.services.store import (  # noqa: E402
    atomic_write_bytes,
    atomic_write_json,
    read_json,
)

CONTENT_FILE = "content.json"
IMAGE_DIR = "无字图"
AUDIO_DIR = "配音MP3"
REF_DIR = "参考图"
COVER_STEM = "封面"
IMAGE_SUFFIX = ".png"
AUDIO_SUFFIX = ".mp3"

MAX_PROJECT_ID = 64
PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
PAGE_PREFIX_RE = re.compile(r"^(\d+)")

#: 旧项目没有封面提示词，Peppa 动物园系列统一用这条（原文不得改动）。
COVER_PROMPT = (
    "A cute 2D flat cartoon pink pig family of four (two adults, two children) "
    "standing together and cheering happily in the center of the image. They are "
    "standing in front of a colorful cartoon zoo entrance gate. The family is not "
    "wearing any hats, their iconic pig snouts are fully visible. The zoo gate and "
    "the ground they stand on are the only colorful elements. IMPORTANT: The colorful "
    "elements are strictly centered. There are large pure white margins around the "
    "edges of the image, especially at the top and bottom, leaving empty white space "
    "at the top for text. Completely isolated on white at the borders, no background "
    "color spreading to the edges. Thick bold black outlines, flat colors, no text, "
    "no letters."
)

COVER_VISUAL_DESCRIPTION = "佩奇一家四口站在动物园门口，开心地欢呼。"

#: 旧项目 4 个角色的资料与参考图文件名。
CHARACTER_SPECS: tuple[dict[str, str], ...] = (
    {
        "id": "peppa",
        "name_cn": "佩奇",
        "name_en": "Peppa",
        "gender": "female",
        "age_group": "child",
        "personality": "活泼开朗，爱问为什么，喜欢跳泥坑",
        "appearance": "粉色小猪，穿红色连衣裙，圆脸，竖起的猪耳朵，脸上有雀斑",
        "ref": "佩奇.png",
    },
    {
        "id": "george",
        "name_cn": "乔治",
        "name_en": "George",
        "gender": "male",
        "age_group": "child",
        "personality": "安静可爱，最喜欢恐龙玩具，说话简短",
        "appearance": "粉色小猪，穿蓝色上衣，个子比佩奇矮，常抱着恐龙玩偶",
        "ref": "乔治.png",
    },
    {
        "id": "mummy-pig",
        "name_cn": "猪妈妈",
        "name_en": "Mummy Pig",
        "gender": "female",
        "age_group": "young_adult",
        "personality": "温柔耐心，做事有条理，总在照顾一家人",
        "appearance": "粉色小猪，身材高挑，穿橙色连衣裙，黑色的猪耳朵",
        "ref": "猪妈妈.jpeg",
    },
    {
        "id": "daddy-pig",
        "name_cn": "猪爸爸",
        "name_en": "Daddy Pig",
        "gender": "male",
        "age_group": "middle_aged",
        "personality": "憨厚幽默，爱讲笑话，偶尔有点小迷糊",
        "appearance": "粉色小猪，身材圆胖，戴眼镜，穿深色上衣",
        "ref": "猪爸爸.jpeg",
    },
)

FAMILY_IDS = ["peppa", "george", "mummy-pig", "daddy-pig"]
#: 旧 `character` 字段用中文名做包含判断（顺序不影响匹配结果）。
NAME_TO_ID: tuple[tuple[str, str], ...] = (
    ("佩奇", "peppa"),
    ("乔治", "george"),
    ("猪妈妈", "mummy-pig"),
    ("猪爸爸", "daddy-pig"),
)


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _title_parts(title: str) -> tuple[str, str]:
    """把 `小猪佩奇：动物园 (Peppa's Zoo Adventure)` 拆成中文名与英文名。"""
    return models.split_title(_text(title))


def map_character_ids(raw: Any) -> list[str]:
    """把旧 `character` 字段映射成角色 id 列表；`全家` 展开为 4 个角色。"""
    text = _text(raw)
    if not text:
        raise ValidationError("旧项目的页面缺少 character 字段")
    if "全家" in text:
        return list(FAMILY_IDS)
    ids: list[str] = []
    for name_cn, character_id in NAME_TO_ID:
        if name_cn in text and character_id not in ids:
            ids.append(character_id)
    if not ids:
        raise ValidationError(f"无法识别的角色：{text}")
    return ids


def _collect_numbered(directory: Path, suffix: str, label: str) -> dict[int, Path]:
    """按文件名前缀数字收集资源：`5企鹅.png` 视为第 5 页。"""
    if not directory.is_dir():
        raise ValidationError(f"缺少{label}目录：{directory}")
    files: dict[int, Path] = {}
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.suffix.lower() != suffix:
            continue
        match = PAGE_PREFIX_RE.match(path.stem)
        if not match:
            continue
        number = int(match.group(1))
        if number in files:
            raise ValidationError(
                f"{label}里第 {number} 页有多个文件：{files[number].name}、{path.name}"
            )
        files[number] = path
    return files


def _find_cover(directory: Path, suffix: str) -> Path | None:
    if not directory.is_dir():
        return None
    for path in sorted(directory.iterdir()):
        if (
            path.is_file()
            and path.suffix.lower() == suffix
            and path.stem.startswith(COVER_STEM)
        ):
            return path
    return None


def _missing_message(label: str, numbers: list[int]) -> str:
    listed = "、".join(str(number) for number in numbers)
    return f"{label}不完整，缺少第 {listed} 页"


def _load_project(source: Path) -> dict[str, Any]:
    content_path = source / CONTENT_FILE
    if not content_path.is_file():
        raise ValidationError(f"源目录里没有 {CONTENT_FILE}：{source}")
    content = read_json(content_path)
    project = content.get("book_project") if isinstance(content, dict) else None
    if not isinstance(project, dict):
        raise ValidationError("旧 content.json 结构不正确：缺少 book_project")
    return project


def _ordered_pages(project: dict[str, Any]) -> list[dict[str, Any]]:
    raw_pages = project.get("pages")
    if not isinstance(raw_pages, list) or not raw_pages:
        raise ValidationError("旧 content.json 里没有任何页面")
    if len(raw_pages) > 30:
        raise ValidationError(f"旧项目共 {len(raw_pages)} 页，超过上限 30 页")

    def sort_key(item: Any) -> float:
        try:
            return float(item.get("page_number") or item.get("number") or 0)
        except (TypeError, ValueError):
            return 0.0

    if any(not isinstance(item, dict) for item in raw_pages):
        raise ValidationError("旧 content.json 的 pages 里存在非对象条目")
    ordered = sorted(raw_pages, key=sort_key)

    legacy_numbers: list[int] = []
    for item in ordered:
        try:
            legacy_numbers.append(int(item.get("page_number") or item.get("number") or 0))
        except (TypeError, ValueError) as exc:
            raise ValidationError("旧项目的页码不是整数") from exc
    if len(set(legacy_numbers)) != len(legacy_numbers):
        raise ValidationError("旧项目的页码有重复")
    if len(ordered) < 3:
        raise ValidationError("旧项目少于 3 页，无法导入")
    return ordered


def _art_style(project: dict[str, Any]) -> dict[str, Any]:
    guide = project.get("style_guide")
    parts: list[str] = []
    if isinstance(guide, dict):
        for key in ("base_style", "background_rule", "character_rule"):
            text = _text(guide.get(key))
            if text:
                parts.append(text)
    prompt = " ".join(parts)
    if not prompt:
        prompt = models.default_art_style()["prompt"]
    return {"id": "legacy-2d", "name": "2D 卡通", "prompt": prompt[:1000]}


def _character_json(spec: dict[str, str], timestamp: str) -> dict[str, Any]:
    return {
        "id": spec["id"],
        "name_cn": spec["name_cn"],
        "name_en": spec["name_en"],
        "species_type": "humanoid_animal",
        "species_name": "猪",
        "gender": spec["gender"],
        "age_group": spec["age_group"],
        "personality": spec["personality"],
        "appearance": spec["appearance"],
        "voice_style": None,
        "origin_type": "existing",
        "art_style": "flat",
        "voice_file": "",
        "voice_id": "",
        "voice_preset": None,
        "voice_prompt": None,
        "voice_preview": None,
        "voice_seed": None,
        "avatar": f"avatar{Path(spec['ref']).suffix.lower()}",
        "ref_images": [f"ref/reference{Path(spec['ref']).suffix.lower()}"],
        "created_at": timestamp,
        "updated_at": timestamp,
    }


def _write_character(
    characters_root: Path, spec: dict[str, str], ref_source: Path, timestamp: str
) -> Path:
    directory = characters_root / spec["id"]
    directory.mkdir(parents=True, exist_ok=False)
    ref_dir = directory / "ref"
    ref_dir.mkdir()
    suffix = ref_source.suffix.lower()
    payload = ref_source.read_bytes()
    atomic_write_bytes(directory / f"avatar{suffix}", payload)
    atomic_write_bytes(ref_dir / f"reference{suffix}", payload)
    atomic_write_json(directory / "character.json", _character_json(spec, timestamp))
    return directory


def _preflight(source: Path, data_dir: Path, project_id: str) -> dict[str, Any]:
    """校验源数据与目标冲突；全部通过后才开始写盘。"""
    project = _load_project(source)
    ordered = _ordered_pages(project)

    total_pages = project.get("total_pages")
    if total_pages is not None:
        try:
            declared = int(total_pages)
        except (TypeError, ValueError) as exc:
            raise ValidationError("旧项目的 total_pages 不是整数") from exc
        if declared != len(ordered):
            raise ValidationError(
                f"旧项目页数不一致：total_pages={declared}，实际 {len(ordered)} 页"
            )

    images = _collect_numbered(source / IMAGE_DIR, IMAGE_SUFFIX, "无字图")
    audios = _collect_numbered(source / AUDIO_DIR, AUDIO_SUFFIX, "配音")
    numbers = list(range(1, len(ordered) + 1))
    missing_images = [number for number in numbers if number not in images]
    if missing_images:
        raise ValidationError(_missing_message("插图", missing_images))
    missing_audios = [number for number in numbers if number not in audios]
    if missing_audios:
        raise ValidationError(_missing_message("配音", missing_audios))

    for spec in CHARACTER_SPECS:
        ref_path = source / REF_DIR / spec["ref"]
        if not ref_path.is_file():
            raise ValidationError(f"缺少角色参考图：{REF_DIR}/{spec['ref']}")

    if not PROJECT_ID_RE.fullmatch(project_id) or len(project_id) > MAX_PROJECT_ID:
        raise ValidationError(f"书籍 ID 不合法：{project_id}")

    book_dir = data_dir / "books" / project_id
    if book_dir.exists():
        raise ConflictError(f"书籍已存在，无法导入：{project_id}")
    characters_root = data_dir / "characters"
    existing = [
        spec["id"]
        for spec in CHARACTER_SPECS
        if (characters_root / spec["id"]).exists()
    ]
    if existing:
        raise ConflictError(
            "角色已存在，无法导入（不会覆盖已有角色）：" + "、".join(existing)
        )

    return {
        "project": project,
        "ordered": ordered,
        "images": images,
        "audios": audios,
        "cover_image": _find_cover(source / IMAGE_DIR, IMAGE_SUFFIX),
        "title_cn": _title_parts(project.get("title") or "")[0],
        "title_en": _title_parts(project.get("title") or "")[1],
        "book_dir": book_dir,
        "characters_root": characters_root,
    }


def _build_book(
    *,
    project_id: str,
    project: dict[str, Any],
    ordered: list[dict[str, Any]],
    title_cn: str,
    title_en: str,
    theme: str,
    timestamp: str,
) -> dict[str, Any]:
    characters = [
        {"id": spec["id"], "name_cn": spec["name_cn"], "name_en": spec["name_en"]}
        for spec in CHARACTER_SPECS
    ]
    pages: list[dict[str, Any]] = []
    for number, raw in enumerate(ordered, start=1):
        pages.append(
            {
                "number": number,
                "character_ids": map_character_ids(raw.get("character")),
                "word_cn": _text(raw.get("animal_cn"))[:100],
                "word_en": _text(raw.get("animal_en"))[:100],
                "visual_description": _text(raw.get("visual_description"))[:2000],
                "image_prompt": _text(raw.get("image_prompt"))[:4000],
                "transcript_cn": _text(raw.get("point_reading_script"))[:1000],
                "image": f"pages/{number:03d}.png",
                "audio": f"audio/{number:03d}.mp3",
                "status": {"script": "done", "image": "done", "audio": "done"},
            }
        )

    book = {
        "schema_version": 4,
        "meta": {
            "id": project_id,
            "title_cn": title_cn[:200],
            "title_en": title_en[:200],
            "theme": theme[:500],
            "page_count": len(pages),
            "template_id": "peppa-zoo",
            "template_version": 1,
            "style_id": "default",
            "art_style": _art_style(project),
            "created_at": timestamp,
        },
        "style": models.default_style(),
        "characters": characters,
        "cover": {
            "character_ids": list(FAMILY_IDS),
            "visual_description": COVER_VISUAL_DESCRIPTION,
            "image_prompt": COVER_PROMPT,
            "image": "pages/000.png",
            "status": {"image": "done"},
        },
        "pages": pages,
    }
    models.validate_book(book)
    return book


def import_legacy_project(
    source: str | Path, data_dir: str | Path, book_id: str | None = None
) -> dict[str, Any]:
    """导入一个旧版项目，返回 `{book_id, pages, characters, images, audios}`。

    `images` 含封面，`audios` 只统计 20 页正文配音（v4 无封面音频）。
    """
    source_path = Path(source).expanduser().resolve()
    data_root = Path(data_dir).expanduser().resolve()
    if not source_path.is_dir():
        raise ValidationError(f"源目录不存在：{source_path}")

    project_id = _text(book_id) or str(uuid.uuid4())
    ctx = _preflight(source_path, data_root, project_id)
    project = ctx["project"]
    ordered = ctx["ordered"]
    images: dict[int, Path] = ctx["images"]
    audios: dict[int, Path] = ctx["audios"]
    cover_image: Path | None = ctx["cover_image"]
    book_dir: Path = ctx["book_dir"]
    characters_root: Path = ctx["characters_root"]

    if cover_image is None:
        raise ValidationError(f"缺少封面图：{IMAGE_DIR}/{COVER_STEM}{IMAGE_SUFFIX}")

    title_cn = ctx["title_cn"] or source_path.name
    title_en = ctx["title_en"]
    theme = _text(project.get("theme")) or source_path.name
    timestamp = models.now_iso()

    created_characters: list[Path] = []
    try:
        (book_dir / "pages").mkdir(parents=True, exist_ok=False)
        (book_dir / "audio").mkdir(exist_ok=False)

        # 图片按页码前缀匹配：封面 → 000，正文 → 001…0NN。
        atomic_write_bytes(book_dir / "pages" / "000.png", cover_image.read_bytes())
        for number, path in sorted(images.items()):
            if number > len(ordered):
                continue
            atomic_write_bytes(
                book_dir / "pages" / f"{number:03d}.png", path.read_bytes()
            )
        for number, path in sorted(audios.items()):
            if number > len(ordered):
                continue
            atomic_write_bytes(
                book_dir / "audio" / f"{number:03d}.mp3", path.read_bytes()
            )

        for spec in CHARACTER_SPECS:
            ref_source = source_path / REF_DIR / spec["ref"]
            created_characters.append(
                _write_character(characters_root, spec, ref_source, timestamp)
            )

        book = _build_book(
            project_id=project_id,
            project=project,
            ordered=ordered,
            title_cn=title_cn,
            title_en=title_en,
            theme=theme,
            timestamp=timestamp,
        )
        atomic_write_json(book_dir / "book.json", book)
    except BaseException:
        for directory in created_characters:
            shutil.rmtree(directory, ignore_errors=True)
        shutil.rmtree(book_dir, ignore_errors=True)
        raise

    page_numbers = range(1, len(ordered) + 1)
    return {
        "book_id": project_id,
        "pages": len(ordered),
        "characters": len(CHARACTER_SPECS),
        "images": sum(1 for number in page_numbers if number in images) + 1,
        "audios": sum(1 for number in page_numbers if number in audios),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="把旧版点读书项目导入 win_py/data（schema v4）"
    )
    parser.add_argument("--source", required=True, help="旧项目目录（含 content.json）")
    parser.add_argument("--data-dir", required=True, help="win_py/data 目录")
    parser.add_argument("--book-id", default=None, help="可选：指定书籍 ID，默认生成 uuid")
    args = parser.parse_args(argv)

    try:
        summary = import_legacy_project(
            args.source, args.data_dir, book_id=args.book_id
        )
    except AppError as exc:
        print(f"导入失败：{exc.message}", file=sys.stderr)
        return 1

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
