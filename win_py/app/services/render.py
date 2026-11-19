"""导出层：只调用 M0 的 core.docx_writer.render，不复制/改写排版逻辑。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any

WIN_PY = Path(__file__).resolve().parents[2]
SCRIPTS = WIN_PY / "scripts"
for _path in (WIN_PY, SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from core.docx_template import TemplateError, load_template  # noqa: E402
from core.docx_writer import BuildError, Slot, render as render_docx  # noqa: E402
from core.style import StyleError, style_from_dict  # noqa: E402
from validate_docx import validate as validate_docx  # noqa: E402

from .. import models  # noqa: E402
from ..errors import NotFoundError, ValidationError  # noqa: E402
from .store import resolve_in_root  # noqa: E402

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
COVER_STEMS = ("cover", "封面", "000")
TEMPLATE_DISPLAY_NAMES = {"peppa-zoo": "中英单词绘本"}
# Windows 文件名非法字符 + 控制字符
ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
MAX_FILENAME_STEM = 120


def _clean_filename_stem(value: str) -> str:
    """替换非法字符，去掉首尾空格和结尾的点，并限制长度。"""
    name = ILLEGAL_FILENAME_CHARS.sub("_", value)
    name = name.strip().rstrip(".").strip()
    name = name[:MAX_FILENAME_STEM].rstrip(" .")
    return name


def safe_export_filename(book: dict[str, Any], fallback_id: str) -> str:
    """导出文件名：优先用书籍中文名，清洗后为空时回退项目 id。"""
    meta = book.get("meta") if isinstance(book, dict) else None
    if not isinstance(meta, dict):
        meta = {}
    fallback = _clean_filename_stem(str(meta.get("id") or fallback_id))
    title = meta.get("title_cn")
    stem = _clean_filename_stem(title) if isinstance(title, str) else ""
    # 只剩非法字符替换出的下划线时也算空，回退项目 id
    if not stem.strip("_ "):
        stem = ""
    return f"{stem or fallback}.docx"



def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def template_dir(template_root: Path, template_id: str) -> Path:
    if not template_id or not re.fullmatch(models.SLUG_PATTERN, template_id):
        raise ValidationError(f"模板 ID 不合法：{template_id}")
    root = Path(template_root).resolve()
    directory = (root / template_id).resolve()
    if directory.parent != root:
        raise ValidationError("模板路径越出了模板目录")
    if not directory.is_dir():
        raise NotFoundError(f"模板不存在：{template_id}")
    return directory


def find_template_docx(template_root: Path, template_id: str) -> Path:
    directory = template_dir(template_root, template_id)
    preferred = [directory / "template_clean.docx", directory / "template.docx"]
    for path in preferred:
        if path.is_file():
            return path
    matches = sorted(directory.glob("template*.docx"))
    if not matches:
        raise NotFoundError(f"模板目录里没有 template*.docx：{directory}")
    return matches[0]


def _read_style(directory: Path) -> dict[str, Any]:
    path = directory / "style.json"
    if not path.is_file():
        return models.default_style()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return models.default_style()
    return data if isinstance(data, dict) else models.default_style()


def list_templates(template_root: Path) -> list[dict[str, Any]]:
    root = Path(template_root).resolve()
    if not root.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir():
            continue
        docx_files = sorted(directory.glob("template*.docx"))
        if not docx_files:
            continue
        primary = directory / "template_clean.docx"
        if not primary.is_file():
            primary = docx_files[0]
        style = _read_style(directory)
        items.append(
            {
                "id": directory.name,
                "name": TEMPLATE_DISPLAY_NAMES.get(directory.name, directory.name),
                "version": 1,
                "sha256": sha256_file(primary),
                "page_template": primary.name,
                "cover_templates": [primary.name],
                "style_id": "default",
                "style": style,
                "path": str(directory),
            }
        )
    return items


def _cover_image(project_dir: Path, book: dict[str, Any]) -> Path | None:
    # v4 起封面图有明确落点：优先用 book.cover.image。
    cover = book.get("cover")
    if isinstance(cover, dict):
        value = cover.get("image")
        if isinstance(value, str) and value.strip():
            try:
                path = resolve_in_root(project_dir, value, "封面图片")
            except ValidationError:
                path = None
            if path is not None and path.is_file():
                return path

    pages_dir = project_dir / "pages"
    if pages_dir.is_dir():
        for stem in COVER_STEMS:
            for ext in IMAGE_EXTS:
                candidate = pages_dir / f"{stem}{ext}"
                if candidate.is_file():
                    return candidate
        for candidate in sorted(pages_dir.iterdir()):
            if candidate.is_file() and candidate.suffix.lower() in IMAGE_EXTS:
                if candidate.stem.lower().startswith(("cover", "封面", "000")):
                    return candidate

    for page in book.get("pages") or []:
        value = page.get("image")
        if not value:
            continue
        path = resolve_in_root(project_dir, value, f"第 {page.get('number', '?')} 页图片")
        if path.is_file():
            return path
    return None


def export_book(
    book: dict[str, Any],
    project_dir: Path,
    template_root: Path,
    template_id: str | None = None,
    output: Path | None = None,
) -> dict[str, Any]:
    """渲染 docx，自检通过后再原子替换到最终路径。"""
    models.validate_book(book)
    project_dir = Path(project_dir).resolve()
    meta = book["meta"]
    chosen_template = template_id or meta.get("template_id") or "peppa-zoo"

    template_path = find_template_docx(Path(template_root), str(chosen_template))

    try:
        template = load_template(template_path)
    except TemplateError as exc:
        raise ValidationError(f"模板不可用：{exc}") from exc

    try:
        style = style_from_dict(book.get("style") or models.default_style())
    except StyleError as exc:
        raise ValidationError(f"样式配置不合法：{exc}") from exc

    slots: list[Slot] = []
    for page in book["pages"]:
        image_path = None
        value = page.get("image")
        if value:
            candidate = resolve_in_root(
                project_dir, value, f"第 {page.get('number', '?')} 页图片"
            )
            if candidate.is_file():
                image_path = candidate
        slots.append(
            Slot(
                image=image_path,
                en=str(page.get("word_en") or page.get("animal_en") or ""),
                cn=str(page.get("word_cn") or page.get("animal_cn") or ""),
                label=f"第{page.get('number', '?')}页",
            )
        )

    cover = Slot(
        image=_cover_image(project_dir, book),
        en=str(meta.get("title_en") or ""),
        cn=str(meta.get("title_cn") or ""),
        label="封面",
    )

    if output is None:
        output = project_dir / "export" / safe_export_filename(book, str(meta["id"]))
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.parent / f".{output.stem}.{uuid.uuid4().hex}.tmp.docx"

    try:
        try:
            report = render_docx(template, temp, cover, slots, style=style)
        except (TemplateError, BuildError, StyleError, OSError) as exc:
            raise ValidationError(f"导出失败：{exc}") from exc

        problems = validate_docx(temp)
        if problems:
            raise ValidationError("导出文件自检失败：" + "；".join(problems[:5]))
        os.replace(temp, output)
    finally:
        temp.unlink(missing_ok=True)

    return {
        "path": str(output),
        "pages": len(slots),
        "sheets": report.sheets,
        "slots": report.slots,
        "media": report.media,
        "warnings": list(report.warnings),
    }
