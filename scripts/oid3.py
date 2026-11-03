#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OID3 码图生成（从「通用码印刷菲林生成工具.exe」反编译还原）。

用法：
    python scripts/oid3.py 92005235 -o out.bmp --tiles 16x11
    python scripts/oid3.py 92005235 -o out.png --tiles 16x11 --format png

结构：
    码号(32bit) -> 16 个符号(每个 0..7) -> 每个单元 64x65 像素
    单元内是 4x4 点阵：12 个数据点 + 8 个定位点，点位按符号做 ±2/±6 像素偏移。

已验证：与工具生成的 92005235 / 92005238 / 92005239 三张图逐像素 IoU = 1.0。
"""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

CELL_W = 64
CELL_H = 65

#: 符号 -> (dx, dy)，dy 以图片顶部为 0（与工具 BMP 的行序一致）
SYMBOL_OFFSET = {
    0: (2, 2),
    1: (-2, -2),
    2: (6, -2),
    3: (-6, 2),
    4: (-2, 2),
    5: (2, -2),
    6: (6, 2),
    7: (-6, -2),
}

#: 定位点（每个 2x2 像素），坐标为单元内左上角
ANCHORS = [
    (7, 5), (23, 5), (39, 5), (55, 5),
    (7, 57), (23, 44), (39, 27), (55, 18),
]

#: 不画数据点的网格位置（对应对角定位点）
SKIP_INDEXES = {3, 6, 9, 12}


def code_to_symbols(code: int) -> list[int]:
    """32 位码号 -> 16 个符号（低 3 位有效），含校验位。"""
    if not 0 <= code <= 0xFFFFFFFF:
        raise ValueError("码号必须是 32 位无符号整数")

    p = [0] * 16

    def setb(index: int, mask: int) -> None:
        p[index] |= mask

    # 低 16 位
    if code & 0x8000:
        setb(7, 1)
    if code & 0x4000:
        setb(15, 4)
    if code & 0x2000:
        setb(8, 2)
    if code & 0x1000:
        setb(7, 2)
    if code & 0x800:
        setb(8, 4)
    if code & 0x400:
        setb(13, 4)
    if not (code & 0x200):
        setb(10, 1)
    if code & 0x100:
        setb(10, 4)
    if code & 0x80:
        setb(5, 1)
    if code & 0x40:
        setb(13, 1)
    if code & 0x20:
        setb(10, 2)
    if code & 0x10:
        setb(14, 1)
    if code & 0x8:
        setb(15, 2)
    if code & 0x4:
        setb(14, 4)
    if code & 0x2:
        setb(15, 1)
    if code & 0x1:
        setb(4, 4)

    # 高 16 位
    hi = code >> 16
    if hi & 0x800:
        setb(0, 2)
    if hi & 0x400:
        setb(1, 4)
    if hi & 0x200:
        setb(1, 2)
    if hi & 0x100:
        setb(1, 1)
    if hi & 0x80:
        setb(0, 1)
    if hi & 0x40:
        setb(2, 2)
    if hi & 0x20:
        setb(2, 4)
    if hi & 0x10:
        setb(2, 1)
    if hi & 0x8:
        setb(4, 2)
    if code & 0x40000:  # 注意：位 18 单独判断
        setb(13, 2)
    if hi & 0x2:
        setb(4, 1)
    if hi & 0x1:
        setb(8, 1)

    # 校验/纠错位（还原自原程序）
    if p[4] & 1:
        p[5] ^= 4
    if not (p[10] & 4):
        p[11] ^= 1
    if p[4] & 4:
        p[7] ^= 4
    if p[15] & 4:
        p[11] ^= 1
    if p[8] & 4:
        p[11] ^= 4
    if bool(p[13] & 4) != bool(p[14] & 4):
        p[11] ^= 4
    p[11] ^= 1

    return p


def cell_dots(symbols: list[int]) -> list[tuple[int, int]]:
    """返回单元内 20 个码点的左上角坐标（1200 dpi 像素坐标系）。

    每个点占 2x2 像素，因此点中心在 (x + 1, y + 1)。

    坐标就是 1200 dpi 栅格下的真实位置；换成别的 dpi 时按比例换算，
    不要缩放位图（缩放会破坏 42 µm 的点）。
    """
    dots: list[tuple[int, int]] = []

    for ax, ay in ANCHORS:
        dots.append((ax, ay))

    for index in range(16):
        if index in SKIP_INDEXES:
            continue
        dx, dy = SYMBOL_OFFSET[symbols[index] & 7]
        dots.append((7 + 16 * (index % 4) + dx, 18 + 13 * (index // 4) + dy))

    return dots


def draw_cell(symbols: list[int]) -> list[list[int]]:
    """返回 65 行 x 64 列的 0/1 单元图（行 0 在顶部）。"""
    grid = [[0] * CELL_W for _ in range(CELL_H)]
    for x, y in cell_dots(symbols):
        for yy in (y, y + 1):
            if not 0 <= yy < CELL_H:
                continue
            for xx in (x, x + 1):
                if 0 <= xx < CELL_W:
                    grid[yy][xx] = 1
    return grid


def render(code: int, tiles_x: int, tiles_y: int) -> list[list[int]]:
    """把同一个码铺满 tiles_x * tiles_y 个单元，返回像素矩阵。"""
    if tiles_x < 1 or tiles_y < 1:
        raise ValueError("单元数必须 >= 1")
    cell = draw_cell(code_to_symbols(code))
    width = tiles_x * CELL_W
    rows = []
    for ty in range(tiles_y):
        for y in range(CELL_H):
            row = cell[y] * tiles_x
            rows.append(row)
    assert len(rows) == tiles_y * CELL_H and len(rows[0]) == width
    return rows


def save_bmp(rows: list[list[int]], path: Path) -> Path:
    """写 1 位 BMP（与工具输出一致：行自下而上、每行 4 字节对齐）。"""
    height = len(rows)
    width = len(rows[0]) if rows else 0
    stride = ((width + 31) // 32) * 4
    image_size = stride * height
    palette = struct.pack("<II", 0x000000, 0xFFFFFF)
    offset = 14 + 40 + len(palette)
    header = struct.pack("<2sIHHI", b"BM", offset + image_size, 0, 0, offset)
    info = struct.pack(
        "<IiiHHIIiiII",
        40, width, height, 1, 1, 0, image_size, 2835, 2835, 2, 2,
    )
    body = bytearray()
    for row in reversed(rows):  # BMP 自下而上
        line = bytearray(stride)
        for x, value in enumerate(row):
            if value:
                line[x >> 3] |= 1 << (7 - (x & 7))
        body += line
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + info + palette + bytes(body))
    return path


def save_png(rows: list[list[int]], path: Path) -> Path:
    from PIL import Image

    image = Image.new("1", (len(rows[0]), len(rows)), 1)
    pixels = image.load()
    for y, row in enumerate(rows):
        for x, value in enumerate(row):
            if value:
                pixels[x, y] = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 OID3 码图")
    parser.add_argument("code", type=int, help="8 位码号，例如 92005235")
    parser.add_argument("-o", "--out", type=Path, required=True, help="输出文件")
    parser.add_argument(
        "--tiles", default="16x11", help="单元数量，格式 宽x高（默认 16x11）"
    )
    parser.add_argument(
        "--format", choices=("bmp", "png"), help="输出格式（默认按扩展名）"
    )
    args = parser.parse_args()

    tiles_x, tiles_y = (int(v) for v in args.tiles.lower().split("x"))
    rows = render(args.code, tiles_x, tiles_y)
    fmt = args.format or args.out.suffix.lstrip(".").lower()
    if fmt == "png":
        save_png(rows, args.out)
    else:
        save_bmp(rows, args.out)
    print(
        f"code={args.code} size={len(rows[0])}x{len(rows)} 单元={tiles_x}x{tiles_y} -> {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
