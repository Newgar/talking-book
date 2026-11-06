"""原创角色「多视角角色参考表」提示词。

参考 ``LocalMiniDrama`` 的工业分栏参考表，但按绘本桌面端的要求收紧：

* 一张图、单画布、强制多分栏；禁止塌成单张白底人像 / 海报 / 漫画页 / 无边框拼贴。
* 左约 1/3 脸部特写，右约 2/3 从上到下 正面全身、侧面全身（90°）、背面全身，
  另加一个服装 / 材质细节小栏。
* 全表禁止出现任何标题、文字、标签、水印、logo、说明。
* 末尾中文护栏：弱化真人感，严禁照片级写实真人脸。

拼装顺序：``ART STYLE / 画风: {style_prompt}`` → 空行 → 版式 → ``---`` → 主体描述。
``style_prompt`` 为空时不加画风头。
"""

from __future__ import annotations

__all__ = [
    "ART_STYLE_PREFIX",
    "CHARACTER_SHEET_LAYOUT",
    "CHARACTER_SHEET_GUARD",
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


def build_character_sheet_prompt(subject: str, style_prompt: str = "") -> str:
    """拼装多视角角色参考表 prompt。"""
    style = str(style_prompt or "").strip()
    header = f"{ART_STYLE_PREFIX}: {style}\n\n" if style else ""
    body = str(subject or "").strip()
    return f"{header}{CHARACTER_SHEET_LAYOUT}\n\n---\n\n{body}\n\n{CHARACTER_SHEET_GUARD}"
