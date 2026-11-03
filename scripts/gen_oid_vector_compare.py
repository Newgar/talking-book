#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""位图 vs 矢量 对比页：同一个码、同一参数，只换绘制方式。

用途：判断“打印糊成一团”到底是打印机/墨的问题，还是 PDF 里码点用位图、
被驱动重采样/平滑造成的。原参考 PDF 的码点是矢量矩形，本套是 1-bit 位图。

用法：
    python scripts/gen_oid_vector_compare.py -o output/oid_vector_vs_bitmap.pdf
"""

from __future__ import annotations

import argparse
import io
import math
import sys
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oid3  # noqa: E402
from gen_oid_test_matrix import (  # noqa: E402
    CAP1, CAP2, CAP3, GREY, HAIR, INK, MARGIN, MM, PAGE_H, PAGE_W, Sheet,
    png_bytes,
)

PX = 25.4 / 1200.0   # 1 个 1200dpi 像素的边长（mm）
BLOCK = 28.0
ROW_H = 47.0
GRID_TOP = 50.0


def raster_block(code: int, dot_px: int, size_mm: float = BLOCK) -> Image.Image:
    """1-bit 位图（和主测读包里的完全一样）。"""
    px = round(size_mm / 25.4 * 1200)
    image = Image.new("1", (px, px), 1)
    draw = ImageDraw.Draw(image)
    dots = oid3.cell_dots(oid3.code_to_symbols(code))
    half = dot_px / 2.0

    for ty in range(math.ceil(px / 65.0)):
        for tx in range(math.ceil(px / 64.0)):
            for dx, dy in dots:
                cx, cy = tx * 64 + dx + 1, ty * 65 + dy + 1
                x0, x1 = math.floor(cx - half + 0.5), math.floor(cx + half + 0.5)
                y0, y1 = math.floor(cy - half + 0.5), math.floor(cy + half + 0.5)
                if x1 > x0 and y1 > y0:
                    draw.rectangle([x0, y0, x1 - 1, y1 - 1], fill=0)
    return image


def vector_block(page, code: int, dot_px: int, x_mm: float, y_mm: float,
                 size_mm: float = BLOCK) -> None:
    """矢量矩形（和原参考 PDF 一样的画法）。"""
    dots = oid3.cell_dots(oid3.code_to_symbols(code))
    side = dot_px * PX
    n_cells_x = math.ceil(size_mm / (64 * PX))
    n_cells_y = math.ceil(size_mm / (65 * PX))

    cmds = ["q", "0 0 0 rg"]
    for ty in range(n_cells_y):
        for tx in range(n_cells_x):
            for dx, dy in dots:
                x0 = (tx * 64 + dx) * PX
                y0 = (ty * 65 + dy) * PX
                if x0 + side <= size_mm and y0 + side <= size_mm:
                    px = (x_mm + x0) / 25.4 * 72
                    py = (PAGE_H - (y_mm + y0 + side)) / 25.4 * 72
                    cmds.append(f"{px:.3f} {py:.3f} {side/25.4*72:.3f} {side/25.4*72:.3f} re")
    cmds.append("f")
    cmds.append("Q")

    page.wrap_contents()
    xref = page.get_contents()[-1]
    data = page.parent.xref_stream(xref)
    page.parent.update_stream(xref, data + ("\n".join(cmds)).encode("ascii"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--out", type=Path, default=Path("output/oid_vector_vs_bitmap.pdf"))
    parser.add_argument("--codes", default="92005230-92005235")
    args = parser.parse_args()

    if "-" in args.codes:
        a, b = (int(v) for v in args.codes.split("-", 1))
        codes = list(range(a, b + 1))
    else:
        codes = [int(v) for v in args.codes.replace(",", " ").split()]

    sheet = Sheet()
    sheet.total = 1
    page = sheet.new_page()

    sheet.text(page, MARGIN, 16, "位图 vs 矢量 · 同一码同一参数", 15, bold=True)
    sheet.text(page, MARGIN, 23,
               "四行只有一处不同：码点是用 1-bit 位图贴上去，还是用矢量矩形画出来。"
               "原参考 PDF 用的是矢量矩形。", 7.2, GREY)

    rows = [
        ("A", "1-bit 位图　1200 dpi　点宽 0.0423 mm（标准）  ← 与主测读包完全相同"),
        ("B", "矢量矩形　点宽 0.0423 mm（标准）  ← 与原参考 PDF 相同的画法"),
        ("C", "1-bit 位图　1200 dpi　点宽 0.1270 mm（3 倍）"),
        ("D", "矢量矩形　点宽 0.1270 mm（3 倍）"),
    ]
    y = 30.0
    for tag, desc in rows:
        sheet.text(page, MARGIN, y, tag, 7.4, bold=True)
        sheet.text(page, MARGIN + 6.5, y, desc, 6.9)
        y += 4.2

    col_w = (PAGE_W - 2 * MARGIN) / len(codes)
    specs = [(2, False), (2, True), (6, False), (6, True)]

    for r, ((tag, _desc), (dot_px, is_vector)) in enumerate(zip(rows, specs)):
        cy = GRID_TOP + r * ROW_H
        for c, code in enumerate(codes):
            x = MARGIN + c * col_w + (col_w - BLOCK) / 2
            if is_vector:
                vector_block(page, code, dot_px, x, cy)
            else:
                img = raster_block(code, dot_px)
                page.insert_image(
                    pymupdf.Rect(x * MM, cy * MM, (x + BLOCK) * MM, (cy + BLOCK) * MM),
                    stream=png_bytes(img))
            page.draw_rect(
                pymupdf.Rect((x - 1.0) * MM, (cy - 1.0) * MM,
                             (x + BLOCK + 1.0) * MM, (cy + BLOCK + 1.0) * MM),
                color=HAIR, width=0.3)
            sheet.text(page, x, cy + BLOCK + CAP1, f"{tag} · {code}", 7.2, bold=True)
            sheet.text(page, x, cy + BLOCK + CAP2, "笔读数 ________", 6.2)
            sheet.text(page, x, cy + BLOCK + CAP3, "○    ×    △    ~", 5.9, GREY)

    sheet.footer(page, 1,
                 "判读：A 糊而 B 清楚 → 打印机驱动处理位图有问题，码点必须用矢量；"
                 "A、B 都糊、C、D 都清楚 → 点太小；四行都糊 → 打印机 / 墨 / 质量档问题。")
    sheet.doc.set_metadata({"title": "位图 vs 矢量对比"})
    sheet.doc.subset_fonts()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    sheet.doc.save(args.out, deflate=True, garbage=4)
    sheet.doc.close()
    print(f"{args.out}  {args.out.stat().st_size/1e6:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
