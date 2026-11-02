#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M0：把 content.json + 图片目录 + 模板 docx 渲染成成品 docx。

示例：
    python win_py\\scripts\\export_docx.py ^
        --content  "E:\\Media\\点读书\\佩奇一家去动物园\\content.json" ^
        --images   "E:\\Media\\点读书\\佩奇一家去动物园\\无字图" ^
        --template "E:\\Media\\点读书\\佩奇一家去动物园\\final.docx" ^
        --out      "E:\\Media\\点读书\\program\\output\\final_m0.docx"
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

WIN_PY = Path(__file__).resolve().parents[1]
if str(WIN_PY) not in sys.path:
    sys.path.insert(0, str(WIN_PY))

from core.docx_template import TemplateError, load_template  # noqa: E402
from core.docx_writer import BuildError, Slot, render  # noqa: E402
from core.style import (  # noqa: E402
    BorderStyle,
    FontStyle,
    StyleError,
    TemplateStyle,
    load_style,
    style_from_dict,
)

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
COVER_NAMES = ("封面", "cover", "Cover", "COVER")


def load_book(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    project = data.get("book_project") or data
    if not isinstance(project, dict):
        raise ValueError("content.json 结构不对：缺少 book_project")
    return project


def find_page_image(directory: Path, page: dict) -> Path | None:
    number = str(page.get("page_number"))
    animal = page.get("animal_cn") or ""
    files = [
        item
        for item in directory.iterdir()
        if item.is_file() and item.suffix.lower() in IMAGE_EXTS
    ]

    if animal:
        for item in files:
            if item.stem == f"{number}-{animal}":
                return item

    # 前缀数字匹配：数字后面不能再接数字，避免 1 匹配到 10
    try:
        wanted = int(number)
    except ValueError:
        return None
    matched = []
    for item in files:
        prefix = re.match(r"(\d+)", item.stem)
        if prefix and int(prefix.group(1)) == wanted:
            matched.append(item)
    return sorted(matched)[0] if matched else None


def find_cover_image(directory: Path) -> Path | None:
    for name in COVER_NAMES:
        for ext in IMAGE_EXTS:
            candidate = directory / f"{name}{ext}"
            if candidate.is_file():
                return candidate
    for ext in IMAGE_EXTS:
        matches = sorted(directory.glob(f"封面*{ext}"))
        if matches:
            return matches[0]
    return None


def split_title(title: str) -> tuple[str, str]:
    title = (title or "").strip()
    if title.endswith(")") and "(" in title:
        cn, en = title.rsplit("(", 1)
        return cn.strip(), en[:-1].strip()
    return title, ""


def build_slots(project: dict, images: Path) -> tuple[Slot, list[Slot], list[str]]:
    warnings: list[str] = []
    pages = sorted(project.get("pages") or [], key=lambda p: p.get("page_number") or 0)
    if not pages:
        raise ValueError("content.json 里没有任何页面")

    cn_title, en_title = split_title(project.get("title") or "")
    cover_image = find_cover_image(images)
    if cover_image is None:
        warnings.append(f"{images} 下没有封面图，封面将输出为白页")
    cover = Slot(image=cover_image, en=en_title, cn=cn_title, label="封面")

    slots: list[Slot] = []
    for page in pages:
        number = page.get("page_number")
        image = find_page_image(images, page)
        if image is None:
            warnings.append(f"第 {number} 页找不到图片，将输出为白页")
        slots.append(
            Slot(
                image=image,
                en=(page.get("animal_en") or "").strip(),
                cn=(page.get("animal_cn") or "").strip(),
                label=f"第{number}页",
            )
        )
    return cover, slots, warnings


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="把绘本 JSON + 图片 + docx 模板渲染成成品 docx",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--content", required=True, type=Path, help="content.json 路径")
    parser.add_argument("--images", required=True, type=Path, help="页面图片目录")
    parser.add_argument("--template", required=True, type=Path, help="模板 docx 路径")
    parser.add_argument("--out", type=Path, default=Path("output/export.docx"))
    parser.add_argument("--title-cn", help="覆盖封面中文标题")
    parser.add_argument("--title-en", help="覆盖封面英文标题")
    parser.add_argument("--no-fit", action="store_true", help="关闭文字自适应")

    group = parser.add_argument_group("样式（可改边框与字体，不改版式）")
    group.add_argument("--style", type=Path, help="样式 JSON 文件")
    group.add_argument("--border-color", help="边框颜色，如 #1F4E79")
    group.add_argument("--border-dash", help="线型：solid/dot/sysDot/dash/sysDash/lgDash/dashDot…")
    group.add_argument("--border-width", type=float, help="线宽（pt）")
    group.add_argument("--font-en", help="内页英文（拉丁）字体")
    group.add_argument("--font-cn", help="内页中文字体")
    group.add_argument("--size-en", type=float, help="内页英文字号（pt）")
    group.add_argument("--size-cn", type=float, help="内页中文字号（pt）")
    group.add_argument("--spacing-en", type=float, help="内页英文字间距（pt，可负）")
    group.add_argument("--spacing-cn", type=float, help="内页中文字间距（pt，可负）")
    group.add_argument("--line-en", type=float, help="内页英文行间距倍数（1 = 单倍）")
    group.add_argument("--line-cn", type=float, help="内页中文行间距倍数（1 = 单倍）")
    group.add_argument("--title-font-en", help="封面英文字体")
    group.add_argument("--title-font-cn", help="封面中文字体")
    group.add_argument("--title-size-en", type=float, help="封面英文字号（pt）")
    group.add_argument("--title-size-cn", type=float, help="封面中文字号（pt）")
    group.add_argument("--title-spacing-en", type=float, help="封面英文字间距（pt）")
    group.add_argument("--title-spacing-cn", type=float, help="封面中文字间距（pt）")
    group.add_argument("--title-line-en", type=float, help="封面英文行间距倍数")
    group.add_argument("--title-line-cn", type=float, help="封面中文行间距倍数")
    return parser.parse_args(argv)


def build_style(args: argparse.Namespace) -> TemplateStyle | None:
    """样式文件 + 命令行覆盖 -> 最终样式；两者都没有则返回 None（保持模板原样）。"""
    base = load_style(args.style) if args.style else TemplateStyle()

    overrides = style_from_dict(
        {
            "border": {
                "color": args.border_color,
                "dash": args.border_dash,
                "width_pt": args.border_width,
            },
            "page": {
                "en": {
                    "family": args.font_en,
                    "size_pt": args.size_en,
                    "letter_spacing_pt": args.spacing_en,
                    "line_spacing": args.line_en,
                },
                "cn": {
                    "family": args.font_cn,
                    "size_pt": args.size_cn,
                    "letter_spacing_pt": args.spacing_cn,
                    "line_spacing": args.line_cn,
                },
            },
            "cover": {
                "en": {
                    "family": args.title_font_en,
                    "size_pt": args.title_size_en,
                    "letter_spacing_pt": args.title_spacing_en,
                    "line_spacing": args.title_line_en,
                },
                "cn": {
                    "family": args.title_font_cn,
                    "size_pt": args.title_size_cn,
                    "letter_spacing_pt": args.title_spacing_cn,
                    "line_spacing": args.title_line_cn,
                },
            },
        }
    )
    if args.style is None and overrides.is_empty():
        return None
    return base.merge(overrides)


def describe_style(style: TemplateStyle) -> str:
    border = style.border
    parts = []
    if not border.is_empty():
        parts.append(
            f"边框 {border.color or '原色'}/{border.dash or '原线型'}/"
            f"{('%.1f' % border.width_pt) if border.width_pt else '原宽度'}pt"
        )
    for label, font in (
        ("内页英文", style.page_en),
        ("内页中文", style.page_cn),
        ("封面英文", style.cover_en),
        ("封面中文", style.cover_cn),
    ):
        if font.is_empty():
            continue
        size = f"{font.size_pt:g}pt" if font.size_pt else "原字号"
        detail = f"{label} {font.family or '原字体'} {size}"
        if font.letter_spacing_pt is not None:
            detail += f" 字距{font.letter_spacing_pt:g}pt"
        if font.line_spacing is not None:
            detail += f" 行距{font.line_spacing:g}倍"
        parts.append(detail)
    return "; ".join(parts) if parts else "保持模板原样"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    for label, path in (("content", args.content), ("images", args.images), ("template", args.template)):
        if not path.exists():
            print(f"[失败] {label} 路径不存在：{path}", file=sys.stderr)
            return 2

    try:
        project = load_book(args.content)
        cover, slots, warnings = build_slots(project, args.images)
        if args.title_cn is not None:
            cover.cn = args.title_cn
        if args.title_en is not None:
            cover.en = args.title_en

        style = build_style(args)
        template = load_template(args.template)
        for note in template.notes:
            print(f"[提示] {note}")
        if style is not None:
            print(f"[样式] {describe_style(style)}")
        report = render(
            template, args.out, cover, slots, autofit=not args.no_fit, style=style
        )
    except (TemplateError, BuildError, StyleError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"[失败] {exc}", file=sys.stderr)
        return 1

    for message in warnings + report.warnings:
        print(f"[提示] {message}")

    print(
        f"[完成] {report.output}\n"
        f"       纸张 {report.sheets} 张 / 页面 {report.slots} 页 / 图片 {report.media} 个"
    )
    if template.stripped_gfxdata:
        print(f"       已清理 {template.stripped_gfxdata} 段冗余图形缓存")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
