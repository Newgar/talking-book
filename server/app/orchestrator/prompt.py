"""提示词拼接：固定约束由程序生成，模型只负责主体描述。"""

from __future__ import annotations

from ..character_profile import character_digest

CONSTRAINTS = (
    "画面要求：纯白色背景，画面中不要出现任何文字、字母、数字或水印；"
    "主体完整入镜、居中构图；儿童绘本插画风格，线条干净、色彩明亮；"
    "不要出现其他角色或多余道具。"
)


def _as_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def rebuild_prompt(page: dict, style: dict | None = None, character: dict | None = None) -> str:
    """把单页主体句与固定约束拼成最终图片提示词。

    LLM 只产出主体句；重复调用本函数不会重复堆叠约束段。
    """
    subject = _as_text(page.get("image_prompt")) or _as_text(
        page.get("visual_description")
    )
    if not subject:
        animal = _as_text(page.get("animal_cn")) or "小动物"
        subject = f"一只可爱的{animal}，表情友善，正在做有趣的动作"
    if "画面要求：" in subject:
        subject = subject.split("画面要求：", 1)[0].strip("；;，, ")

    parts = [subject.rstrip("。.；;，, ")]
    if character:
        name = _as_text(character.get("name_cn")) or _as_text(character.get("id"))
        if name:
            digest = character_digest(character)
            if digest:
                parts.append(f"角色{name}（{digest}）的外形、发型和服装必须保持前后一致")
            else:
                parts.append(f"角色{name}的外形、发型和服装必须与参考图保持一致")
    if style:
        style_name = _as_text(style.get("name")) or _as_text(style.get("style_id"))
        if style_name:
            parts.append(f"沿用{style_name}的配色与线条风格")
    parts.append(CONSTRAINTS)
    return "；".join(parts) + "。"
