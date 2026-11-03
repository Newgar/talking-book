#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 OID3 试印测读表（A4 / PDF），用于打印后用点读笔实测。

每个码图都是**按目标 dpi 原生栅格重绘**的，不是把 1200 dpi 位图缩放过去——
缩放会让 42 µm 的码点糊掉，测出来的结果就没意义了。

用法：
    python scripts/gen_oid_test_sheet.py -o output/oid_test_sheet.pdf
    python scripts/gen_oid_test_sheet.py --codes 92005230-92005245 --dpis 600 1200
"""

from __future__ import annotations

import argparse
import io
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oid3  # noqa: E402

MM = 72.0 / 25.4
PAGE_W, PAGE_H = 210.0, 297.0

CELL_MM_W = 25.4 * 64 / 1200  # 1.3547 mm
CELL_MM_H = 25.4 * 65 / 1200  # 1.3758 mm

FONT_TITLE = r"C:\Windows\Fonts\simhei.ttf"
FONT_BODY = r"C:\Windows\Fonts\Deng.ttf"

INK = (0, 0, 0)
GREY = (0.45, 0.45, 0.45)
HAIR = (0.72, 0.72, 0.72)

# 版面（mm）
MARGIN = 14.0
BLOCK = 34.0
BLOCK_GAP = 1.2
GRID_TOP = 50.5
ROW_H = 50.0
COLS = 4
COL_W = (PAGE_W - 2 * MARGIN) / COLS


@dataclass
class Variant:
    label: str          # 列/页标题里用
    dpi: int
    scale: float        # 单元放大倍数
    note: str

    @property
    def cell_w(self) -> float:
        return CELL_MM_W * self.scale

    @property
    def cell_h(self) -> float:
        return CELL_MM_H * self.scale


def parse_range(text: str) -> list[int]:
    if "-" in text:
        a, b = (int(v) for v in text.split("-", 1))
        return list(range(a, b + 1))
    return [int(v) for v in text.replace(",", " ").split()]


def raster_block(code: int, variant: Variant, size_mm: float) -> Image.Image:
    """按目标 dpi 原生栅格绘制一个 size_mm 见方的码图。"""
    k = variant.scale * variant.dpi / 1200.0  # 目标像素 / 1200dpi 像素
    px_w = round(size_mm / 25.4 * variant.dpi)
    px_h = px_w
    image = Image.new("1", (px_w, px_h), 1)
    draw = ImageDraw.Draw(image)

    dots = oid3.cell_dots(oid3.code_to_symbols(code))
    cell_w = 64.0 * k
    cell_h = 65.0 * k
    tiles_x = math.ceil(px_w / cell_w)
    tiles_y = math.ceil(px_h / cell_h)

    for ty in range(tiles_y):
        for tx in range(tiles_x):
            for dx, dy in dots:
                cx = (tx * 64 + dx + 1) * k
                cy = (ty * 65 + dy + 1) * k
                x0 = math.floor(cx - k + 0.5)
                x1 = math.floor(cx + k + 0.5)
                y0 = math.floor(cy - k + 0.5)
                y1 = math.floor(cy + k + 0.5)
                if x1 <= x0 or y1 <= y0:
                    continue
                draw.rectangle([x0, y0, x1 - 1, y1 - 1], fill=0)
    return image


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", dpi=(1200, 1200), optimize=True)
    return buffer.getvalue()


def put(page, font_body, font_title, x_mm, y_mm, text, size=7.0,
        color=INK, kind="body", align="left", width_mm=None):
    font = font_title if kind == "title" else font_body
    x = x_mm * MM
    if align == "center" and width_mm is not None:
        x = (x_mm + width_mm / 2) * MM - font.text_length(text, size) / 2
    elif align == "right" and width_mm is not None:
        x = (x_mm + width_mm) * MM - font.text_length(text, size)
    page.insert_text((x, y_mm * MM), text, fontname="F0" if kind == "title" else "F1",
                     fontsize=size, color=color)


def build_page(doc, variant: Variant, codes: list[int], page_no: int, total: int,
               font_body, font_title):
    page = doc.new_page(width=PAGE_W * MM, height=PAGE_H * MM)
    page.insert_font(fontname="F0", fontfile=FONT_TITLE)
    page.insert_font(fontname="F1", fontfile=FONT_BODY)

    # ---- 页眉 ----
    put(page, font_body, font_title, MARGIN, 17, "OID3 码点试印测读表", 16, kind="title")
    put(page, font_body, font_title, MARGIN, 24.0,
        f"码号 {codes[0]} – {codes[-1]}　·　输出 {variant.dpi} dpi　·　"
        f"单元 {variant.cell_w:.4f} × {variant.cell_h:.4f} mm　·　码点 42 µm", 7.6, GREY)

    lines = [
        f"{len(codes)} 个码号各一张 {BLOCK:g} × {BLOCK:g} mm 连续码图；每行 {COLS} 格。"
        "格内是同一码无限铺满，边缘半格是正常的。",
        "打印：A4 竖向 ／ 实际大小 100% ／ 关闭“适合纸张/缩放” ／ 关闭省墨、灰度优化、图像增强 ／ 优先黑白激光。",
        "用法：先点一张已知能读的原贴确认笔正常，再逐格点中央；每格至少点 3 次（中央、偏左、偏右各一）。",
        "记录：○ 正确读出（数值与格内一致）／ × 无反应 ／ △ 读成别的码 ／ ~ 偶尔可读。",
    ]
    y = 29.5
    for line in lines:
        put(page, font_body, font_title, MARGIN, y, line, 6.9)
        y += 4.1

    # ---- 本节说明 ----
    put(page, font_body, font_title, MARGIN, 46.4, "本页", 7.4, kind="title")
    put(page, font_body, font_title, MARGIN + 9, 46.4, variant.note, 6.9)

    # ---- 码图网格 ----
    for index, code in enumerate(codes):
        row, col = divmod(index, COLS)
        x_mm = MARGIN + col * COL_W + (COL_W - BLOCK) / 2
        y_mm = GRID_TOP + row * ROW_H

        image = raster_block(code, variant, BLOCK)
        rect = pymupdf.Rect(
            x_mm * MM, y_mm * MM,
            (x_mm + image.width * 25.4 / variant.dpi) * MM,
            (y_mm + image.height * 25.4 / variant.dpi) * MM,
        )
        page.insert_image(rect, stream=png_bytes(image))

        # 目标框（在码图外 1.2 mm，避免压到码点）
        page.draw_rect(
            pymupdf.Rect((x_mm - BLOCK_GAP) * MM, (y_mm - BLOCK_GAP) * MM,
                         (x_mm + BLOCK + BLOCK_GAP) * MM, (y_mm + BLOCK + BLOCK_GAP) * MM),
            color=HAIR, width=0.3,
        )

        cap_x = x_mm
        put(page, font_body, font_title, cap_x, y_mm + BLOCK + 4.8, str(code), 8.2, kind="title")
        put(page, font_body, font_title, cap_x, y_mm + BLOCK + 9.4, "笔读数 ____________", 6.8)
        put(page, font_body, font_title, cap_x, y_mm + BLOCK + 13.4, "○    ×    △    ~", 6.6, GREY)

    # ---- 页脚 ----
    foot = [
        "周期：横 1.3547 mm（64 px @1200 dpi）／纵 1.3758 mm（65 px @1200 dpi）。1200 dpi 只是坐标基准，不代表打印机实际精度。",
        "油墨：码点必须含碳。黑白激光（K 墨）可直接测；普通彩色喷墨的彩色墨不含碳，多半读不出。",
        "校验：下方刻线应为 100 mm。打印后用尺量，偏差 > 0.5 mm 说明被缩放，本页结果作废。",
    ]
    y = 255.0
    for line in foot:
        put(page, font_body, font_title, MARGIN, y, line, 6.7, GREY)
        y += 4.6

    ruler_y = 272.0
    x0, x1 = 55.0, 155.0
    page.draw_line((x0 * MM, ruler_y * MM), (x1 * MM, ruler_y * MM), color=INK, width=0.5)
    for offset in range(0, 101, 5):
        major = offset % 50 == 0
        length = 2.6 if major else (1.5 if offset % 10 == 0 else 0.9)
        page.draw_line(((x0 + offset) * MM, ruler_y * MM),
                       ((x0 + offset) * MM, (ruler_y - length) * MM),
                       color=INK, width=0.4)
    put(page, font_body, font_title, x0, ruler_y + 5.0,
        "校验线应为 100 mm，请用尺量两端刻线", 6.8, INK, align="center", width_mm=100)

    put(page, font_body, font_title, MARGIN, 289,
        f"2026-11-03　／　OID3 试印测读 v1　／　{page_no} / {total}", 6.5, GREY)
    put(page, font_body, font_title, MARGIN, 289,
        f"{variant.label}", 6.5, GREY, align="right", width_mm=PAGE_W - 2 * MARGIN)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 OID3 试印测读表 PDF")
    parser.add_argument("-o", "--out", type=Path, default=Path("output/oid_test_sheet.pdf"))
    parser.add_argument("--codes", default="92005230-92005245")
    parser.add_argument("--dpis", default=[1200, 600], type=int, nargs="+")
    parser.add_argument("--no-2x", action="store_true", help="不生成 2 倍单元的诊断页")
    args = parser.parse_args()

    codes = parse_range(args.codes)
    variants: list[Variant] = []
    for dpi in args.dpis:
        variants.append(Variant(
            label=f"{dpi} dpi",
            dpi=dpi,
            scale=1.0,
            note=f"输出 {dpi} dpi，单元 {CELL_MM_W:.4f} × {CELL_MM_H:.4f} mm，"
                 f"码点 {'2×2 px / 42 µm' if dpi == 1200 else f'{max(1, round(2 * dpi / 1200))}×{max(1, round(2 * dpi / 1200))} px'}。"
                 + ("这是工具原生栅格，最接近规范。" if dpi == 1200 else "同尺寸、更粗的栅格，用来对比低分辨率输出。"),
        ))
    if not args.no_2x:
        variants.append(Variant(
            label="1200 dpi ×2",
            dpi=1200,
            scale=2.0,
            note="输出 1200 dpi，但单元放大 2 倍（2.7094 × 2.7516 mm）。"
                 "仅用于判断“读不出是不是因为尺寸太小”，不是正式尺寸，不要用于铺码。",
        ))

    doc = pymupdf.open()
    font_body = pymupdf.Font(fontfile=FONT_BODY)
    font_title = pymupdf.Font(fontfile=FONT_TITLE)

    for page_no, variant in enumerate(variants, 1):
        build_page(doc, variant, codes, page_no, len(variants), font_body, font_title)

    doc.set_metadata({"title": "OID3 码点试印测读表", "subject": "92005230-92005245"})
    doc.subset_fonts()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(args.out, deflate=True, garbage=4)
    doc.close()

    size_mb = args.out.stat().st_size / 1e6
    print(f"{args.out}  {len(variants)} 页  {size_mb:.2f} MB  "
          f"码号 {codes[0]}-{codes[-1]}  " + " / ".join(v.label for v in variants))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
