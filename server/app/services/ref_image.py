"""多角色参考图：合成一张带序号的参考图，以及参考图身份映射提示词。"""

from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont

#: 单格边长；1/2/3/4 张分别输出 512x512、1024x512、1536x512、1024x1024。
CELL_SIZE = 512
MAX_IMAGES = 4

_MARGIN = 16
_BADGE_FONT_SIZE = 52
_BADGE_PAD_X = 14
_BADGE_PAD_Y = 8


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """优先用系统粗体，找不到时退回 Pillow 内置字体。"""
    for name in ("arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - 旧版 Pillow 不支持 size 参数
        return ImageFont.load_default()


def _grid(count: int) -> tuple[int, int]:
    """返回 (行数, 列数)：1 张 1x1，2 张 1x2，3 张 1x3，4 张 2x2。"""
    if count <= 1:
        return 1, 1
    if count == 2:
        return 1, 2
    if count == 3:
        return 1, 3
    return 2, 2


def _badge_size(
    draw: ImageDraw.ImageDraw, font: ImageFont.ImageFont | ImageFont.FreeTypeFont, text: str
) -> tuple[int, int]:
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    return (
        (right - left) + _BADGE_PAD_X * 2,
        (bottom - top) + _BADGE_PAD_Y * 2,
    )


def _draw_badge(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
) -> None:
    """在 (x, y) 画黑底白字的序号，不覆盖人物主体。"""
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    text_w = right - left
    text_h = bottom - top
    box_w = text_w + _BADGE_PAD_X * 2
    box_h = text_h + _BADGE_PAD_Y * 2
    draw.rectangle([x, y, x + box_w, y + box_h], fill="black")
    draw.text(
        (x + _BADGE_PAD_X - left, y + _BADGE_PAD_Y - top),
        text,
        fill="white",
        font=font,
    )


def compose_character_refs(images: list[bytes], labels: list[str]) -> bytes:
    """把 1~4 张角色参考图合成一张白底 PNG，每格左上角标序号。"""
    if not images:
        raise ValueError("至少需要一张角色参考图")
    if len(images) > MAX_IMAGES:
        raise ValueError(f"最多支持 {MAX_IMAGES} 张角色参考图")

    rows, cols = _grid(len(images))
    canvas = Image.new("RGB", (cols * CELL_SIZE, rows * CELL_SIZE), "white")
    draw = ImageDraw.Draw(canvas)
    font = _load_font(_BADGE_FONT_SIZE)

    for index, raw in enumerate(images):
        try:
            source = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception as exc:  # noqa: BLE001 - 统一转成中文可展示错误
            raise ValueError(f"第 {index + 1} 张角色参考图无法识别") from exc

        number = str(index + 1)
        badge_w, badge_h = _badge_size(draw, font, number)
        row, col = divmod(index, cols)
        cell_left = col * CELL_SIZE
        cell_top = row * CELL_SIZE

        # 序号占住左上角，图片区域从序号下方开始，避免遮挡人物主体。
        area_left = cell_left + _MARGIN
        area_top = cell_top + badge_h + _MARGIN * 2
        area_w = CELL_SIZE - _MARGIN * 2
        area_h = CELL_SIZE - (badge_h + _MARGIN * 3)
        scale = min(area_w / source.width, area_h / source.height)
        target_w = max(1, int(source.width * scale))
        target_h = max(1, int(source.height * scale))
        resized = source.resize((target_w, target_h), Image.Resampling.LANCZOS)

        paste_x = cell_left + (CELL_SIZE - target_w) // 2
        paste_y = area_top + max(0, (area_h - target_h) // 2)
        canvas.paste(resized, (paste_x, paste_y))

        _draw_badge(draw, cell_left + _MARGIN, cell_top + _MARGIN, number, font)

    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


def reference_map_prompt(labels: list[str], *, composite: bool) -> str:
    """生成参考图身份映射提示词。

    ``composite=True`` 用于合成图，按格子序号对应角色；
    ``composite=False`` 用于多图渠道，按 Image N 对应角色。
    """
    names = [str(label) for label in labels]
    if composite:
        lines = [
            "REFERENCE IDENTITY MAP:",
            f"The attached composite image contains {len(names)} character references.",
            "The number at the top-left of each cell identifies the character:",
        ]
        lines.extend(
            f"{index} = {name}" for index, name in enumerate(names, start=1)
        )
        lines.append(
            "Use each cell only for that character's face/identity. Do not swap identities."
        )
    else:
        lines = ["REFERENCE IMAGE MAP:"]
        lines.extend(
            f"Image {index} = {name}" for index, name in enumerate(names, start=1)
        )
        lines.append(
            "Use each image only for that character's face/identity. Do not swap identities."
        )
    return "\n".join(lines)
