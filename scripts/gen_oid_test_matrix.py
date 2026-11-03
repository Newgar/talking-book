#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 OID3 详细试印测读包（A4 / PDF，多页）。

设计原则：每一页只变一个维度，其余固定，这样出问题时能定位到具体参数。
所有码图都是按目标 dpi **原生栅格重绘**，不是缩放位图。

用法：
    python scripts/gen_oid_test_matrix.py -o output/oid_matrix.pdf
    python scripts/gen_oid_test_matrix.py --codes 92005230-92005235
"""

from __future__ import annotations

import argparse
import io
import math
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oid3  # noqa: E402

MM = 72.0 / 25.4
PAGE_W, PAGE_H = 210.0, 297.0

CELL_MM_W = 25.4 * 64 / 1200  # 1.3547 mm
CELL_MM_H = 25.4 * 65 / 1200  # 1.3758 mm
DOT_MM = 2 * 25.4 / 1200      # 0.0423 mm（标准点宽）

FONT_TITLE = r"C:\Windows\Fonts\simhei.ttf"
FONT_BODY = r"C:\Windows\Fonts\Deng.ttf"

INK = (0, 0, 0)
GREY = (0.42, 0.42, 0.42)
HAIR = (0.75, 0.75, 0.75)

MARGIN = 12.0
BLOCK = 24.0
GRID_TOP = 52.0
CAP1, CAP2, CAP3 = 3.4, 7.4, 11.0   # 相对于码图底边的说明行偏移
ROW_GAP = 2.6

TODAY = "2026-11-03"


@dataclass(frozen=True)
class Spec:
    """一格的渲染参数。"""
    tag: str = ""
    dpi: int = 1200
    scale: float = 1.0     # 单元放大倍数（物理尺寸）
    dot_px: int = 2        # 点宽，以 1200 dpi 像素为单位（2 = 42 µm 标准）
    rotate: int = 0        # 0/90/180/270
    size_mm: float = BLOCK

    @property
    def cell_w(self) -> float:
        return CELL_MM_W * self.scale

    @property
    def cell_h(self) -> float:
        return CELL_MM_H * self.scale

    @property
    def dot_mm(self) -> float:
        return DOT_MM * self.dot_px / 2


@dataclass
class Page:
    title: str
    subtitle: str
    rows: list[tuple[Spec, str]] = field(default_factory=list)
    kind: str = "grid"


# ---------------------------------------------------------------- 栅格化

def raster_block(code: int, spec: Spec) -> Image.Image:
    k = spec.scale * spec.dpi / 1200.0
    px = round(spec.size_mm / 25.4 * spec.dpi)
    image = Image.new("1", (px, px), 1)
    draw = ImageDraw.Draw(image)

    dots = oid3.cell_dots(oid3.code_to_symbols(code))
    cell_w, cell_h = 64.0 * k, 65.0 * k
    half = spec.dot_px * k / 2.0

    for ty in range(math.ceil(px / cell_h)):
        for tx in range(math.ceil(px / cell_w)):
            for dx, dy in dots:
                cx = (tx * 64 + dx + 1) * k
                cy = (ty * 65 + dy + 1) * k
                x0, x1 = math.floor(cx - half + 0.5), math.floor(cx + half + 0.5)
                y0, y1 = math.floor(cy - half + 0.5), math.floor(cy + half + 0.5)
                if x1 > x0 and y1 > y0:
                    draw.rectangle([x0, y0, x1 - 1, y1 - 1], fill=0)

    if spec.rotate == 90:
        image = image.transpose(Image.ROTATE_90)
    elif spec.rotate == 180:
        image = image.transpose(Image.ROTATE_180)
    elif spec.rotate == 270:
        image = image.transpose(Image.ROTATE_270)
    return image


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


# ---------------------------------------------------------------- 排版

class Sheet:
    def __init__(self):
        self.doc = pymupdf.open()
        self.f_title = pymupdf.Font(fontfile=FONT_TITLE)
        self.f_body = pymupdf.Font(fontfile=FONT_BODY)
        self.total = 1

    def new_page(self) -> pymupdf.Page:
        page = self.doc.new_page(width=PAGE_W * MM, height=PAGE_H * MM)
        page.insert_font(fontname="F0", fontfile=FONT_TITLE)
        page.insert_font(fontname="F1", fontfile=FONT_BODY)
        return page

    def text(self, page, x_mm, y_mm, s, size=7.0, color=INK, bold=False,
             align="left", width_mm=None):
        font = self.f_title if bold else self.f_body
        x = x_mm * MM
        if align == "center" and width_mm is not None:
            x = (x_mm + width_mm / 2) * MM - font.text_length(s, size) / 2
        elif align == "right" and width_mm is not None:
            x = (x_mm + width_mm) * MM - font.text_length(s, size)
        page.insert_text((x, y_mm * MM), s, fontname="F0" if bold else "F1",
                         fontsize=size, color=color)

    def ruler(self, page, y_mm=275.0, x0=55.0):
        page.draw_line((x0 * MM, y_mm * MM), ((x0 + 100) * MM, y_mm * MM),
                       color=INK, width=0.5)
        for offset in range(0, 101, 5):
            major = offset % 50 == 0
            length = 2.6 if major else (1.5 if offset % 10 == 0 else 0.9)
            page.draw_line(((x0 + offset) * MM, y_mm * MM),
                           ((x0 + offset) * MM, (y_mm - length) * MM),
                           color=INK, width=0.4)
        self.text(page, x0, y_mm + 5.0, "校验线应为 100 mm，打印后用尺量两端刻线",
                  6.8, INK, align="center", width_mm=100)

    def footer(self, page, page_no, note):
        lines = [
            note,
            "记录：○ 正确读出（与格内码号一致）／ × 无反应 ／ △ 读成别的码 ／ ~ 偶尔可读。每格至少点 3 次。",
        ]
        y = 258.0
        for line in lines:
            self.text(page, MARGIN, y, line, 6.6, GREY)
            y += 4.4
        self.ruler(page)
        self.text(page, MARGIN, 289,
                  f"{TODAY}　／　OID3 详细测读 v2　／　{page_no} / {self.total}", 6.4, GREY)
        self.text(page, MARGIN, 289,
                  f"{PAGE_W - 2 * MARGIN:.0f} mm", 0.1, (1, 1, 1))  # 占位，保持对齐稳定

    def block(self, page, image, x_mm, y_mm, dpi, label_lines, box=True):
        w_mm = image.width * 25.4 / dpi
        h_mm = image.height * 25.4 / dpi
        page.insert_image(
            pymupdf.Rect(x_mm * MM, y_mm * MM, (x_mm + w_mm) * MM, (y_mm + h_mm) * MM),
            stream=png_bytes(image))
        if box:
            page.draw_rect(
                pymupdf.Rect((x_mm - 1.2) * MM, (y_mm - 1.2) * MM,
                             (x_mm + w_mm + 1.2) * MM, (y_mm + h_mm + 1.2) * MM),
                color=HAIR, width=0.3)
        return w_mm, h_mm


# ---------------------------------------------------------------- 页面

def build_grid_page(sheet: Sheet, spec_page: Page, codes, page_no):
    page = sheet.new_page()
    sheet.text(page, MARGIN, 16, spec_page.title, 15, bold=True)
    sheet.text(page, MARGIN, 23, spec_page.subtitle, 7.2, GREY)

    y = 30.0
    step = min(4.2, 17.0 / max(len(spec_page.rows) - 1, 1))
    for spec, desc in spec_page.rows:
        sheet.text(page, MARGIN, y, f"{spec.tag}", 7.4, bold=True)
        sheet.text(page, MARGIN + 6.5, y, desc, 6.9)
        y += step

    ncols = len(codes)
    col_w = (PAGE_W - 2 * MARGIN) / ncols

    heights = [spec.size_mm + CAP3 + 1.8 for spec, _ in spec_page.rows]
    total = sum(heights) + ROW_GAP * (len(heights) - 1)
    avail = 250.0 - GRID_TOP
    gap = ROW_GAP
    if len(heights) > 1 and total < avail:
        gap = ROW_GAP + (avail - total) / (len(heights) - 1)

    cursor = GRID_TOP
    for (spec, desc), h in zip(spec_page.rows, heights):
        size = spec.size_mm
        for c, code in enumerate(codes):
            x = MARGIN + c * col_w + (col_w - size) / 2
            sheet.block(page, raster_block(code, spec), x, cursor, spec.dpi, [])
            sheet.text(page, x, cursor + size + CAP1, str(code), 7.6, bold=True)
            sheet.text(page, x, cursor + size + CAP2, f"{spec.tag} 笔读数 ________", 6.2)
            sheet.text(page, x, cursor + size + CAP3, "○    ×    △    ~", 5.9, GREY)
        cursor += h + gap

    sheet.footer(page, page_no,
                 "本页每行只变一个参数，其余固定。行标记（A/B/C…）与封面表格对应。")
    return page


def build_boundary_page(sheet: Sheet, codes, page_no):
    page = sheet.new_page()
    sheet.text(page, MARGIN, 16, "第 7 页 · 相邻码边界", 15, bold=True)
    sheet.text(page, MARGIN, 23,
               "不同码紧贴在一起时会不会互相干扰。两块码图之间没有任何间隙，直接对接。",
               7.2, GREY)

    spec = Spec(size_mm=18.0)
    cells = [
        ("h", codes[0], codes[1], 0.0),
        ("h", codes[1], codes[2], 0.0),
        ("h", codes[2], codes[3], 0.0),
        ("h", codes[3], codes[4], 0.0),
        ("h", codes[0], codes[-1], 0.0),
        ("h", codes[0], codes[1], 2.0),   # 对照：中间留 2 mm 白边
        ("v", codes[0], codes[-1], 0.0),
    ]

    col_w = (PAGE_W - 2 * MARGIN) / 3
    positions = [(44.0, 0), (44.0, 1), (44.0, 2),
                 (96.0, 0), (96.0, 1), (96.0, 2),
                 (150.0, 1)]

    for (kind, a, b, gap), (cy, col) in zip(cells, positions):
        cx = MARGIN + col * col_w

        if kind == "h":
            w_total = 2 * spec.size_mm + gap
            x = cx + (col_w - w_total) / 2
            sheet.block(page, raster_block(a, spec), x, cy, 1200, [])
            sheet.block(page, raster_block(b, spec), x + spec.size_mm + gap, cy, 1200, [],
                        box=False)
            page.draw_rect(
                pymupdf.Rect((x - 1.2) * MM, (cy - 1.2) * MM,
                             (x + w_total + 1.2) * MM, (cy + spec.size_mm + 1.2) * MM),
                color=HAIR, width=0.3)
            cap = f"{a} │ {b}" + (f"（留 {gap:g} mm）" if gap else "（零间隙）")
            note = "左 / 右　笔读数 ______"
            y_end = cy + spec.size_mm
        else:
            h_total = 2 * spec.size_mm + gap
            x = cx + (col_w - spec.size_mm) / 2
            sheet.block(page, raster_block(a, spec), x, cy, 1200, [])
            sheet.block(page, raster_block(b, spec), x, cy + spec.size_mm + gap, 1200, [],
                        box=False)
            page.draw_rect(
                pymupdf.Rect((x - 1.2) * MM, (cy - 1.2) * MM,
                             (x + spec.size_mm + 1.2) * MM, (cy + h_total + 1.2) * MM),
                color=HAIR, width=0.3)
            cap = f"{a} 上 / {b} 下（零间隙）"
            note = "上 / 下　笔读数 ______"
            y_end = cy + h_total

        sheet.text(page, x, y_end + CAP1, cap, 7.4, bold=True)
        sheet.text(page, x, y_end + CAP2, note, 6.2)
        sheet.text(page, x, y_end + CAP3, "○ × △ ~　　○ × △ ~", 5.9, GREY)

    sheet.text(page, MARGIN, 232,
               "前 5 块：相邻码号 30│31、31│32、32│33、33│34，以及远端码 30│35，全部零间隙。"
               "第 6 块为对照：中间留 2 mm 白边。", 6.8, GREY)
    sheet.footer(page, page_no,
                 "判读：能分别读出左右（或上下）两个码号 → 相邻无干扰；读成乱码 → 区域之间必须留白。")
    return page


def build_cover(sheet: Sheet, codes, plan, page_no):
    page = sheet.new_page()
    sheet.text(page, MARGIN, 17, "OID3 详细试印测读包", 18, bold=True)
    sheet.text(page, MARGIN, 25,
               f"码号 {codes[0]} – {codes[-1]}（{len(codes)} 个）　·　A4 竖向　·　"
               f"每页只变一个维度", 7.6, GREY)

    intro = [
        f"每个色块是一张连续铺满的码图，边缘出现半格是正常的。码号 {codes[0]}–{codes[-1]} 覆盖 "
        "6 个连续码，用来同时检查“能不能读”和“读得对不对”。",
        "所有码图都按目标 dpi 原生重绘（不是缩放位图），因此纸上看到的点宽就是参数里的点宽。",
        "每格下方有“笔读数”空栏，直接把笔显示的数字写进去；读不出就写符号。",
        "先在第 2 页（基准页）确认笔和打印机正常情况下能读，再看后面各页的差异。",
    ]
    y = 33.0
    for line in intro:
        sheet.text(page, MARGIN, y, line, 6.9)
        y += 4.5

    y = 55.0
    sheet.text(page, MARGIN, y, "测试计划", 9, bold=True)
    y += 6.5
    for no, title, desc in plan:
        sheet.text(page, MARGIN, y, f"第 {no} 页", 7.0, bold=True)
        sheet.text(page, MARGIN + 14, y, title, 7.0, bold=True)
        sheet.text(page, MARGIN + 40, y, desc, 6.8)
        page.draw_line((MARGIN * MM, (y + 1.9) * MM),
                       ((PAGE_W - MARGIN) * MM, (y + 1.9) * MM), color=HAIR, width=0.25)
        y += 6.0

    y += 3
    sheet.text(page, MARGIN, y, "怎么判定", 9, bold=True)
    y += 6.5
    rules = [
        ("第 2 页：", "1200 能读、600 或 2400 读不出 → 打印/RIP 不忠实，必须给 1200 dpi 原图。"),
        ("第 3 页：", "1.00× 读不出、1.50×/2.00× 能读出 → 单元尺寸不够，要放大单元（不是放大点）。"),
        ("第 4 页：", "2px 读不出、4px/5px 能读出 → 点太细，被打印机网点扩大吃掉或丢失。"),
        ("第 5 页：", "某个角度读不出 → 码图不能随意旋转，版面必须先转正。"),
        ("第 6 页：", "最小能读的尺寸就是可用的最小点击区，小于它不能只铺这么小块。"),
        ("第 7 页：", "能分辨左右两个码 → 不同码可直接相邻；读成乱码 → 区域间必须留白。"),
        ("全都读不出：", "先查 100 mm 校验线、油墨是否含碳、是否被缩放，再怀疑编码。"),
    ]
    for head, body in rules:
        sheet.text(page, MARGIN, y, head, 6.9, bold=True)
        sheet.text(page, MARGIN + 22, y, body, 6.8)
        y += 4.9

    y += 3
    sheet.text(page, MARGIN, y, "打印要求", 9, bold=True)
    y += 6.5
    prints = [
        "A4 竖向 ／ 实际大小 100% ／ 关闭“适合纸张、缩放、自动旋转” ／ 关闭省墨、灰度优化、图像增强。",
        "优先黑白激光（K 墨含碳）。彩色喷墨用彩色墨印的点不含碳，多半读不出，必须换黑色或颜料墨。",
        "先量 100 mm 校验线，偏差 > 0.5 mm 说明被缩放，本套结果作废，重新打印。",
        "标准参数：单元 1.3547 × 1.3758 mm（64 × 65 px @1200 dpi），点宽 0.0423 mm（2 × 2 px），"
        "点中心最近距离 0.1693 mm。",
    ]
    for line in prints:
        sheet.text(page, MARGIN, y, line, 6.8)
        y += 4.6

    y = 186.0
    sheet.text(page, MARGIN, y, "结果汇总（测完填）", 9, bold=True)
    y += 5.0
    cols = [MARGIN, 58.0, 96.0, 150.0, PAGE_W - MARGIN]
    heads = ["测试项", "结论 ○/×", "可用参数", "备注"]
    row_h = 8.0
    table_top = y
    table_bottom = table_top + row_h * (len(plan) + 1)
    for r in range(len(plan) + 2):
        yy = table_top + r * row_h
        page.draw_line((cols[0] * MM, yy * MM), (cols[-1] * MM, yy * MM),
                       color=HAIR, width=0.3)
    for cx in cols:
        page.draw_line((cx * MM, table_top * MM), (cx * MM, table_bottom * MM),
                       color=HAIR, width=0.3)
    for i, head in enumerate(heads):
        sheet.text(page, cols[i] + 1.5, table_top + 5.4, head, 6.8, bold=True)
    for r, (no, title, _desc) in enumerate(plan, start=1):
        sheet.text(page, cols[0] + 1.5, table_top + r * row_h + 5.4,
                   f"第 {no} 页  {title}", 6.8)

    sheet.footer(page, page_no, "建议先打第 2、3、4 页；有结论后再打第 6、7 页。")
    return page


# ---------------------------------------------------------------- main

def main() -> int:
    parser = argparse.ArgumentParser(description="生成 OID3 详细试印测读包")
    parser.add_argument("-o", "--out", type=Path, default=Path("output/oid_matrix.pdf"))
    parser.add_argument("--codes", default="92005230-92005235")
    args = parser.parse_args()

    if "-" in args.codes:
        a, b = (int(v) for v in args.codes.split("-", 1))
        codes = list(range(a, b + 1))
    else:
        codes = [int(v) for v in args.codes.replace(",", " ").split()]

    pages: list[Page] = []

    pages.append(Page(
        title="第 2 页 · 基准（标准参数）",
        subtitle="单元 1.3547 × 1.3758 mm　·　点宽 2 px = 0.0423 mm　·　输出 1200 dpi。"
                 "这一页必须能读；读不出，后面所有页的对比都没有意义。",
        rows=[
            (replace(Spec(), tag="A"), "标准 1200 dpi（第 1 遍）—— 单元 1.3547 × 1.3758 mm，点宽 0.0423 mm"),
            (replace(Spec(), tag="B"), "标准 1200 dpi（第 2 遍）—— 与 A 完全相同，只换页面位置"),
            (replace(Spec(), tag="C"), "标准 1200 dpi（第 3 遍）—— 三遍一致说明纸张 / 走纸 / 墨粉均匀"),
            (replace(Spec(), tag="D", dpi=600), "600 dpi 对照：同尺寸同点宽，坐标精度减半"),
            (replace(Spec(), tag="E", dpi=2400), "2400 dpi 对照：点变成 4 × 4 px，物理尺寸不变"),
        ],
    ))

    size_rows = [(0.75, "单元 ×0.75 ＝ 1.0160 × 1.0319 mm"),
                 (1.00, "单元 ×1.00 ＝ 1.3547 × 1.3758 mm（标准）"),
                 (1.25, "单元 ×1.25 ＝ 1.6934 × 1.7198 mm"),
                 (1.50, "单元 ×1.50 ＝ 2.0321 × 2.0637 mm"),
                 (2.00, "单元 ×2.00 ＝ 2.7094 × 2.7516 mm")]
    pages.append(Page(
        title="第 3 页 · 单元尺寸扫描",
        subtitle="只改单元间距，点宽固定 0.0423 mm（放大单元时点不跟着变大，呈“稀疏”状）。",
        rows=[(Spec(tag=chr(65 + i), scale=s), d) for i, (s, d) in enumerate(size_rows)],
    ))

    dot_rows = [(2, "点宽 2 px ＝ 0.0423 mm（标准）"),
                (3, "点宽 3 px ＝ 0.0635 mm（×1.5）"),
                (4, "点宽 4 px ＝ 0.0847 mm（×2.0）"),
                (5, "点宽 5 px ＝ 0.1058 mm（×2.5）"),
                (6, "点宽 6 px ＝ 0.1270 mm（×3.0，净空仅 0.0423 mm）")]
    pages.append(Page(
        title="第 4 页 · 点宽扫描",
        subtitle="只改点的大小，单元和点间距固定。用来补偿打印机网点扩大 / 最小点限制。",
        rows=[(Spec(tag=chr(65 + i), dot_px=w), d) for i, (w, d) in enumerate(dot_rows)],
    ))

    pages.append(Page(
        title="第 5 页 · 方向",
        subtitle="码图整体旋转，其余参数全为标准值。用来确认笔对方向是否敏感，以及版面能不能随意转。",
        rows=[
            (Spec(tag="A", rotate=0), "0°（对照，与第 2 页 A 相同）"),
            (Spec(tag="B", rotate=90), "顺时针旋转 90°"),
            (Spec(tag="C", rotate=180), "旋转 180°（倒置）"),
            (Spec(tag="D", rotate=270), "顺时针旋转 270°"),
        ],
    ))

    area_rows = [(4.0, "码图 4 × 4 mm（约 3 × 3 个单元）"),
                 (6.0, "码图 6 × 6 mm（约 4.4 × 4.4 个单元）"),
                 (9.0, "码图 9 × 9 mm（约 6.6 × 6.5 个单元）"),
                 (13.0, "码图 13 × 13 mm（约 9.6 × 9.4 个单元）"),
                 (19.0, "码图 19 × 19 mm（约 14.0 × 13.8 个单元）"),
                 (26.0, "码图 26 × 26 mm（约 19.2 × 18.9 个单元）")]
    pages.append(Page(
        title="第 6 页 · 最小可读面积",
        subtitle="参数全是标准值，只改码图面积。最小的能读出面积 = 可用的最小点击区 / 最小贴纸。",
        rows=[(Spec(tag=chr(65 + i), size_mm=s), d) for i, (s, d) in enumerate(area_rows)],
    ))

    pages.append(Page(title="", subtitle="", kind="boundary"))

    sheet = Sheet()
    sheet.total = len(pages) + 1
    plan = [
        (2, "基准", "标准参数 ×3 个位置 + 600 / 2400 dpi 对照。必须能读。"),
        (3, "单元尺寸", "0.75 / 1.00 / 1.25 / 1.50 / 2.00 倍，5 行。"),
        (4, "点宽", "2 / 3 / 4 / 5 / 6 px（42 – 127 µm），5 行。"),
        (5, "方向", "0° / 90° / 180° / 270°，4 行。"),
        (6, "最小可读面积", "4 / 6 / 9 / 13 / 19 / 26 mm，6 行。"),
        (7, "相邻码边界", "不同码零间隙拼接，测区域之间要不要留白。"),
    ]

    build_cover(sheet, codes, plan, 1)
    page_no = 2
    for spec_page in pages:
        if spec_page.kind == "boundary":
            build_boundary_page(sheet, codes, page_no)
        else:
            build_grid_page(sheet, spec_page, codes, page_no)
        page_no += 1

    sheet.doc.set_metadata({"title": "OID3 详细试印测读包",
                            "subject": f"{codes[0]}-{codes[-1]}"})
    sheet.doc.subset_fonts()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    sheet.doc.save(args.out, deflate=True, garbage=4)
    sheet.doc.close()
    print(f"{args.out}  {sheet.total} 页  {args.out.stat().st_size/1e6:.2f} MB  "
          f"码号 {codes[0]}-{codes[-1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
