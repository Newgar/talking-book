"""提示词拼接：画风、角色一致性与固定约束由程序注入，模型只负责画面主体。"""

from __future__ import annotations

from ..character_profile import character_digest

ART_STYLE_HEADER = "ART STYLE / 画风:"
SCENE_HEADER = "PAGE SCENE:"
CHARACTER_HEADER = "CHARACTER CONSISTENCY:"
CONSTRAINTS_HEADER = "FIXED CONSTRAINTS:"

CONSTRAINTS = (
    "纯白色背景；画面中不要出现任何文字、字母、数字或水印；\n"
    "主体完整入镜、居中构图；儿童绘本插画风格，线条干净、色彩明亮；\n"
    "只出现以上角色和本页核心物体，不要出现其他角色或多余道具。"
)


def _as_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _extract_scene(body: str) -> str:
    """从可能已组装过的提示词里取出 PAGE SCENE 主体，保证幂等。"""
    text = _as_text(body)
    markers = (ART_STYLE_HEADER, SCENE_HEADER, CHARACTER_HEADER, CONSTRAINTS_HEADER)
    if not any(marker in text for marker in markers):
        return text
    if SCENE_HEADER in text:
        text = text.split(SCENE_HEADER, 1)[1]
    for marker in (ART_STYLE_HEADER, SCENE_HEADER, CHARACTER_HEADER, CONSTRAINTS_HEADER):
        index = text.find(marker)
        if index != -1:
            text = text[:index]
    return text.strip()


def _style_text(style: dict | None) -> str:
    if not isinstance(style, dict):
        return ""
    return _as_text(style.get("prompt")) or _as_text(style.get("name")) or _as_text(
        style.get("style_id")
    )


def _character_line(character: dict) -> str:
    name = _as_text(character.get("name_cn")) or _as_text(character.get("id"))
    digest = character_digest(character)
    if digest:
        return f"角色{name}（{digest}）的外形、发型和服装必须保持前后一致；"
    return f"角色{name}的外形、发型和服装必须与参考图保持一致；"


def compose_image_prompt(
    body: str, style: dict | None, characters: list[dict]
) -> str:
    """把模型产出的画面主体与画风、角色一致性、固定约束拼成最终提示词。

    对已组装过的提示词再次调用时只保留 PAGE SCENE 主体，不会重复堆叠。
    """
    scene = _extract_scene(body) or "一只可爱的动物，表情友善，正在做有趣的动作"

    segments: list[str] = []
    style_text = _style_text(style)
    if style_text:
        segments.append(f"{ART_STYLE_HEADER}\n{style_text}")
    segments.append(f"{SCENE_HEADER}\n{scene}")

    valid_characters = [
        character
        for character in (characters or [])
        if isinstance(character, dict) and (_as_text(character.get("name_cn")) or _as_text(character.get("id")))
    ]
    if valid_characters:
        lines = [CHARACTER_HEADER]
        lines.extend(_character_line(character) for character in valid_characters)
        segments.append("\n".join(lines))

    segments.append(f"{CONSTRAINTS_HEADER}\n{CONSTRAINTS}")
    return "\n\n".join(segments)


def rebuild_prompt(
    page: dict,
    style: dict | None = None,
    character: dict | None = None,
    characters: list[dict] | None = None,
) -> str:
    """把单页主体句与固定约束拼成最终图片提示词。

    兼容旧调用：传单个 ``character`` 时等价于只传一个角色的 ``characters``。
    """
    page = page if isinstance(page, dict) else {}
    subject = _as_text(page.get("image_prompt")) or _as_text(
        page.get("visual_description")
    )
    if not subject:
        word = _as_text(page.get("word_cn")) or "小动物"
        subject = f"一只可爱的{word}，表情友善，正在做有趣的动作"

    if characters:
        selected = [item for item in characters if isinstance(item, dict)]
    elif character:
        selected = [character]
    else:
        selected = []
    return compose_image_prompt(subject, style, selected)
