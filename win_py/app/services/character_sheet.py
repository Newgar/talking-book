"""原创角色「多视角角色参考表」提示词。

参考 ``LocalMiniDrama`` 的工业分栏参考表，但按绘本桌面端的要求收紧：

* 一张图、单画布、强制多分栏；禁止塌成单张白底人像 / 海报 / 漫画页 / 无边框拼贴。
* 左约 1/3 脸部特写，右约 2/3 从上到下 正面全身、侧面全身（90°）、背面全身，
  另加一个服装 / 材质细节小栏。
* 全表禁止出现任何标题、文字、标签、水印、logo、说明。
* 末尾中文护栏：弱化真人感，严禁照片级写实真人脸。

拼装顺序：``ART STYLE / 画风: {style_prompt}`` → 空行 → 版式 →（有参考图时）参考图使用说明
（英文 + 中文护栏）→ ``---`` → 主体描述 → 中文总护栏。
``style_prompt`` 为空时不加画风头；无参考图时不加参考图说明。
"""

from __future__ import annotations

__all__ = [
    "ART_STYLE_PREFIX",
    "CHARACTER_SHEET_LAYOUT",
    "CHARACTER_SHEET_GUARD",
    "CHARACTER_REFERENCE_USAGE",
    "CHARACTER_REFERENCE_USAGE_ZH",
    "build_character_sheet_prompt",
]

ART_STYLE_PREFIX = "ART STYLE / 画风"

#: 多视角角色参考表版式（英文版式指令 + 硬约束）。
CHARACTER_SHEET_LAYOUT = (
    "Character reference sheet for a CHILDREN'S PICTURE-BOOK CHARACTER — image only, "
    "no text reply.\n"
    "\n"
    "This sheet keeps the SAME children's picture-book character consistent across every "
    "page illustration of one picture book.\n"
    "NOT a real-person photograph, NOT a fashion model, NOT a video-game character design "
    "sheet, NOT a comic book cover.\n"
    "\n"
    "ONE image, single canvas, MANDATORY multi-panel character reference sheet. "
    "NOT a single white-background portrait, NOT a single face photo, "
    "NOT a fashion poster, NOT a comic page, NOT a loose collage without panel borders.\n"
    "\n"
    "FIXED LAYOUT (must obey):\n"
    "- Thin light-gray dividers between every panel; solid pure white background only "
    "(RGB 255,255,255); no environment, no props beyond the character.\n"
    "- LEFT ~1/3 = FRONT FACE CLOSE-UP (tall vertical panel; maximize face scale, "
    "minimal empty margin).\n"
    "- RIGHT ~2/3 = stacked panels with thin light-gray dividers, top to bottom:\n"
    "  1) FRONT VIEW (full body, neutral standing head-to-toe, arms at sides).\n"
    "  2) SIDE VIEW (full body, exact 90-degree profile).\n"
    "  3) BACK VIEW (full body, same neutral stance).\n"
    "  4) COSTUME / MATERIAL DETAIL (small panel: fabric, trim and texture close-up only).\n"
    "\n"
    "CONTENT RULES:\n"
    "- Same identity, age, hairstyle, outfit, proportions, and lighting across all panels.\n"
    "- Neutral, friendly expression in every panel (eyes open, relaxed slight smile); "
    "no exaggerated emotion.\n"
    "- The outfit is defined by the subject description, not copied from any reference.\n"
    "- No action poses; no additional full-body profile panel beyond the required SIDE VIEW.\n"
    "- No titles, no text, no labels, no captions, no watermarks, no logos, "
    "no lettering anywhere on the sheet.\n"
    "- The subject description AFTER the --- line fills the panels only; do NOT output a "
    "single non-sheet portrait.\n"
    "- Follow ART STYLE / 画风 at the start of this prompt if present.\n"
)

#: 末尾中文护栏：强调 AI 绘制质感，禁止照片级写实真人脸。
CHARACTER_SHEET_GUARD = (
    "这是儿童绘本角色，不是真人照片、时尚模特或游戏角色设定图；"
    "整张参考表禁止出现任何标题、文字、标签、水印、logo 或说明；"
    "人脸弱化真人感，呈现 AI 绘制质感，严禁照片级写实真人脸。"
)

#: 有参考图时的英文约束：参考图只提供身份特征，不复制表情 / 服装 / 姿势 / 背景。
CHARACTER_REFERENCE_USAGE = (
    "REFERENCE IMAGE USAGE (identity only):\n"
    "- The attached image is an IDENTITY REFERENCE, not the final composition.\n"
    "- Use it ONLY for: face shape, facial features, skin tone, age impression and "
    "overall body proportions.\n"
    "- Do NOT copy: facial expression, pose, clothing, accessories, background, "
    "lighting, camera angle or photo composition.\n"
    "- Outfit, hairstyle and accessories MUST follow the character description AFTER "
    "the --- line. If that description is incomplete, design a simple, timeless, "
    "picture-book-appropriate outfit; never copy the reference outfit.\n"
    "- Use a calm, friendly, neutral expression in every panel (eyes open, relaxed "
    "slight smile). Do not carry over crying, angry, surprised or exaggerated "
    "expressions from the reference.\n"
    "- All panels must use the same redesigned outfit, hairstyle and neutral expression.\n"
    "- If the reference contains multiple people, use only the main person. If no "
    "clear face is visible, ignore the reference and follow the text description.\n"
    "- For non-human characters, use only identity cues from the face, then redraw in "
    "the requested species and art style; never keep realistic human skin/photo look."
)

#: 参考图使用的中文护栏，与英文段落同义，强化模型对文字资料的服从。
CHARACTER_REFERENCE_USAGE_ZH = (
    "【参考图使用｜仅身份】参考图只用于脸型、五官、肤色、年龄感和体型比例；"
    "不要复制参考图的表情、姿势、服装、配饰、背景、光线或构图。"
    "所有分栏统一使用平静友好的中性表情和站姿；服装、发型、配饰以文字资料为准，"
    "资料不足时设计简洁稳定的绘本造型。多人物只取主要人物；看不清脸则忽略参考图。"
)


def build_character_sheet_prompt(
    subject: str, style_prompt: str = "", has_reference: bool = False
) -> str:
    """拼装多视角角色参考表 prompt。"""
    style = str(style_prompt or "").strip()
    header = f"{ART_STYLE_PREFIX}: {style}\n\n" if style else ""
    reference = (
        f"{CHARACTER_REFERENCE_USAGE}\n\n{CHARACTER_REFERENCE_USAGE_ZH}\n\n"
        if has_reference
        else ""
    )
    body = str(subject or "").strip()
    return (
        f"{header}{CHARACTER_SHEET_LAYOUT}\n\n{reference}---\n\n{body}\n\n"
        f"{CHARACTER_SHEET_GUARD}"
    )
