"""单页内容重写与生图提示词重写编排。"""

from __future__ import annotations

import json
import re

from .base import ChatProvider, ProviderError
from .outline import _FALLBACK_WORDS, _style_payload, normalize_characters
from .prompt import compose_image_prompt

PAGE_SYSTEM_PROMPT = """你是儿童英语绘本的分页策划。根据主题、页码、角色列表、插画风格和当前页内容，重写这一页。
只输出严格合法的 JSON，不要 markdown 代码块、注释或额外文字。
输出字段：number, character_ids, word_cn, word_en, visual_description, image_prompt, transcript_cn。

规则：
1. word_cn / word_en 是本页核心单词（物体、动物、交通工具等），不能是角色名。
2. replacement.mode=specified 时 word_cn 必须使用用户指定内容，并给出对应英文。
3. replacement.mode=random 时换一个同主题但不同于 current.word_cn 的核心单词。生成的核心单词不得出现在 existing_words 或 current.word_cn 中。
4. character_ids 从角色列表选 1 到 4 个；绝大多数页面只选 1 个，只有核心物体需要互动或情节需要时才选 2 到 4 个。多角色页面台词仍然只由 1 个角色说；character_ids[0] 是本页说话角色。
5. 【台词约束】系统最终会将 [word_cn]，[word_en] 和 [transcript_cn] 拼装成音频。因此 transcript_cn 中绝对不要重复 word_cn 的核心词，请直接使用代词（它/这辆）或直接描述动作来承接！
   - 只写说话角色说出口的话，不要叙述、动作或场景描写，不要加引号、冒号、角色名前缀。
   - 用孩子会说的口语，带情绪、疑问或请求，严禁平铺直叙（如“这是一辆[核心词]”）。
   - 长度严格控制在 10 到 30 个汉字，不要英文，并符合说话角色的身份、性格、年龄和物种。
6. 【生图约束】visual_description 是中文画面描述。必须明确角色与核心物体的空间位置关系（如：角色站在物品旁边/侧面），强调核心物体不被遮挡。
7. 【生图约束】image_prompt 是英文生图主体提示词，不要写画风、白底、无文字等固定约束（程序会注入）。必须遵循 "[主体] + [动作] + [客体] + [空间关系与景别]" 句式，并强制包含以下两类英文短语：
   - 防遮挡：使用 "standing next to", "interacting from the side", "character is not blocking the object"。
   - 完整入镜：使用 "full body view of both the character and the entire object", "wide shot", "centered composition", "nothing is cropped"。
   - 防特征污染：加入 "IMPORTANT: The animal/object must keep its normal natural face, do NOT apply the character's facial features to it."

用户消息（role=user）是一个 JSON 对象，字段如下：
- theme：整本绘本的主题；
- page_number：要重写的页码；page_count：整本页数；
- characters：可用角色数组，字段含义同大纲（id、name_cn、name_en、species_type、species_name、gender、age_group、personality、appearance、voice_style）；
- style：插画风格 {id, name, prompt}，只用来把握画面基调，不要写进 image_prompt；
- current：当前页的旧内容 {number, character_ids, word_cn, word_en, visual_description, image_prompt, transcript_cn}；
- replacement：换页要求 {mode, word_cn}；mode=specified 时必须使用 word_cn，mode=random 时不要沿用 current.word_cn；
- existing_words：本书其它页面已经用过的中文单词；random 模式不要再使用其中任何一个，也不要用 current.word_cn；specified 模式仍以 replacement.word_cn 为准。
"""

PROMPT_SYSTEM_PROMPT = (
 """
 你是儿童绘本生图提示词助手。根据用户提供的画面描述、角色资料和插画风格，输出英文生图提示词主体。
只输出 JSON：{"image_prompt":"..."}

要求：
1. 以 page.visual_description 为主要依据写画面主体；page.character_ids 决定画面里出现哪些角色。
2. image_prompt 遵循 "[主体] + [动作] + [客体] + [空间关系与景别]" 句式，不要写画风、白底、无文字等固定约束（程序会注入）。
3. 【构图强约束】无论用户的描述是否全面，你都必须在英文中补全以下短语以确保构图完美：
   - 防遮挡：使用 "standing next to", "interacting from the side", "character is not blocking the object"。
   - 完整入镜：使用 "full body view of both the character and the entire object", "wide shot", "centered composition", "nothing is cropped"。
4. 【防特征污染】如果画面中有动物或特定物体，必须加入防融合提示：例如 "IMPORTANT: The animal/object must keep its normal natural face, do NOT apply the character's facial features to it."

用户消息（role=user）是一个 JSON 对象，字段如下：
- page：当前页内容 {word_cn, word_en, visual_description, transcript_cn, character_ids}；
- characters：可用角色数组，每项包含 id、name_cn、name_en、species_type、species_name、gender, age_group, personality, appearance, voice_style；
- style：插画风格 {id, name, prompt}，只用来把握画面基调，不要写进 image_prompt。
"""
)


VISUAL_SYSTEM_PROMPT = (
 """
你是儿童绘本画面描述助手。根据主题、当前页内容和角色资料，写一段新的中文画面描述，并给出对应的英文生图提示词主体。
只输出 JSON：{"visual_description":"...","image_prompt":"..."}

要求：
1. visual_description：中文，60 到 150 字。必须与核心单词、台词和角色一致，但场景、动作或构图要与 current.visual_description 明显不同（如换一种互动方式）。必须明确角色与核心物体的空间位置关系（如：在侧边互动），强调不被遮挡。不要写画风、白底、无文字等约束。
2. image_prompt：英文画面提示词主体，遵循 "[主体] + [动作] + [客体] + [空间关系与景别]" 句式。
   - 必须包含防遮挡与完整入镜约束：使用类似 "standing next to", "interacting from the side", "character is not blocking the object", "full body view of both the character and the entire object", "wide shot", "centered composition", "nothing is cropped" 的英文短语。
   - 必须包含防特征污染约束：使用类似 "IMPORTANT: The animal/object must keep its normal natural face, do NOT apply the character's facial features to it."
   - 不要写画风、白底、无文字等固定约束，程序会注入。

用户消息（role=user）是一个 JSON 对象，字段如下：
- theme：整本绘本的主题；
- page_number：当前页码；page_count：整本页数；
- characters：可用角色数组，每项包含 id、name_cn、name_en、species_type、species_name、gender、age_group、personality、appearance、voice_style；
- current：当前页内容 {number, character_ids, word_cn, word_en, visual_description, image_prompt, transcript_cn}；
- style：插画风格 {id, name, prompt}，只用来把握画面基调，不要写进 image_prompt。
"""
)


def _text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _clean_json(text: str, label: str) -> str:
    stripped = _text(text)
    if stripped.startswith("```"):
        stripped = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ProviderError(f"{label}返回的内容不是合法 JSON")
    return stripped[start : end + 1]


def _parse_json(raw: str, label: str) -> dict:
    try:
        payload = json.loads(_clean_json(raw, label))
    except json.JSONDecodeError as exc:
        raise ProviderError(f"{label}返回的内容无法解析为 JSON") from exc
    if not isinstance(payload, dict):
        raise ProviderError(f"{label}返回的内容不是 JSON 对象")
    return payload


def _pick_character_ids(source: dict, characters: list[dict]) -> list[str]:
    known = {character["id"] for character in characters}
    picked: list[str] = []
    raw = source.get("character_ids")
    if isinstance(raw, list):
        for item in raw:
            character_id = _text(item).lower()
            if character_id in known and character_id not in picked:
                picked.append(character_id)
            if len(picked) >= 4:
                break
    if not picked and characters:
        picked = [characters[0]["id"]]
    return picked


def _normalize_words(words) -> list[str]:
    """规范化其它页已用单词：去空白、去空值、去重，单项 100 字符、最多 30 个。"""
    if not isinstance(words, (list, tuple)):
        return []
    result: list[str] = []
    for item in words:
        word = _text(item)[:100]
        if word and word not in result:
            result.append(word)
        if len(result) >= 30:
            break
    return result


def _fallback_word(
    current_cn: str, used: set[str] | None = None
) -> tuple[str, str]:
    blocked = set(used or ())
    if current_cn:
        blocked.add(current_cn)
    for word_cn, word_en in _FALLBACK_WORDS:
        if word_cn not in blocked:
            return word_cn, word_en
    base_cn, base_en = _FALLBACK_WORDS[0]
    suffix = 2
    while f"{base_cn}{suffix}" in blocked:
        suffix += 1
    return f"{base_cn}{suffix}", f"{base_en} {suffix}"


def _resolve_word(
    payload: dict,
    current: dict,
    replacement: dict,
    existing_words: list[str] | None = None,
) -> tuple[str, str]:
    """按换页模式收敛核心单词，保证内容与英文都可用。"""
    current_cn = _text(current.get("word_cn"))
    mode = _text(replacement.get("mode")).lower() or "random"
    llm_cn = _text(payload.get("word_cn"))[:100]
    llm_en = _text(payload.get("word_en"))[:100]

    if mode == "specified":
        specified = _text(replacement.get("word_cn"))[:100]
        if not specified:
            raise ValueError("指定内容不能为空")
        return specified, llm_en or _text(replacement.get("word_en"))[:100] or specified

    used = {word for word in _normalize_words(existing_words) if word}
    if current_cn:
        used.add(current_cn)

    if not llm_cn or llm_cn in used:
        word_cn, word_en = _fallback_word(current_cn, used)
        return word_cn, word_en
    return llm_cn, llm_en or llm_cn


def _visual_description(payload: dict, current: dict, word_cn: str) -> str:
    visual = _text(payload.get("visual_description"))[:2000]
    if visual:
        return visual
    visual = _text(current.get("visual_description"))[:2000]
    if visual:
        return visual
    return f"角色和{word_cn}在一起的温馨画面。"


def _transcript_cn(payload: dict, word_cn: str) -> str:
    transcript = _text(payload.get("transcript_cn"))[:1000]
    if transcript:
        return transcript
    return f"哇，是{word_cn}！我好想过去看一看！"


def generate_page(
    theme: str,
    page_number: int,
    page_count: int,
    characters,
    style: dict | None,
    current: dict | None,
    replacement: dict | None,
    chat: ChatProvider,
    existing_words: list[str] | None = None,
) -> dict:
    """让文本模型重写一整页，并用程序注入画风、角色与固定约束。"""
    if not 1 <= int(page_number) <= 30:
        raise ValueError("页码必须在 1 到 30 之间")
    if not 1 <= int(page_count) <= 30:
        raise ValueError("页数必须在 1 到 30 之间")

    clean_characters = normalize_characters(characters)
    current_page = current if isinstance(current, dict) else {}
    replacement_data = replacement if isinstance(replacement, dict) else {}
    clean_existing_words = _normalize_words(existing_words)

    request = {
        "theme": _text(theme),
        "page_number": int(page_number),
        "page_count": int(page_count),
        "characters": clean_characters,
        "style": _style_payload(style),
        "current": current_page,
        "replacement": replacement_data,
        "existing_words": clean_existing_words,
    }
    raw = chat.complete(
        [
            {"role": "system", "content": PAGE_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
        ]
    )
    payload = _parse_json(raw, "单页重写服务")

    word_cn, word_en = _resolve_word(
        payload, current_page, replacement_data, clean_existing_words
    )
    visual_description = _visual_description(payload, current_page, word_cn)
    transcript_cn = _transcript_cn(payload, word_cn)
    image_prompt_body = _text(payload.get("image_prompt"))[:4000] or visual_description

    return {
        "number": int(page_number),
        "character_ids": _pick_character_ids(payload, clean_characters),
        "word_cn": word_cn,
        "word_en": word_en,
        "visual_description": visual_description,
        "image_prompt": compose_image_prompt(
            image_prompt_body, style, clean_characters
        ),
        "transcript_cn": transcript_cn,
    }


def generate_image_prompt(
    page: dict | None,
    characters,
    style: dict | None,
    chat: ChatProvider,
) -> str:
    """根据画面描述重写生图主体，再由程序注入画风、角色与固定约束。"""
    source = page if isinstance(page, dict) else {}
    clean_characters = normalize_characters(characters)
    page_payload = {
        "word_cn": _text(source.get("word_cn"))[:100],
        "word_en": _text(source.get("word_en"))[:100],
        "visual_description": _text(source.get("visual_description"))[:2000],
        "transcript_cn": _text(source.get("transcript_cn"))[:1000],
        "character_ids": (
            source.get("character_ids")
            if isinstance(source.get("character_ids"), list)
            else []
        ),
    }
    request = {
        "page": page_payload,
        "characters": clean_characters,
        "style": _style_payload(style),
    }
    raw = chat.complete(
        [
            {"role": "system", "content": PROMPT_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
        ]
    )
    payload = _parse_json(raw, "生图提示词服务")

    body = (
        _text(payload.get("image_prompt"))[:4000]
        or _text(source.get("visual_description"))[:2000]
        or _text(source.get("image_prompt"))[:4000]
    )
    if not body:
        raise ProviderError("生图提示词服务没有返回 image_prompt")
    return compose_image_prompt(body, style, clean_characters)


def generate_visual_description(
    theme: str,
    page_number: int,
    page_count: int,
    characters,
    style: dict | None,
    current: dict | None,
    chat: ChatProvider,
) -> dict:
    """重写中文画面描述与生图主体，再由程序注入画风、角色与固定约束。"""
    clean_characters = normalize_characters(characters)
    current_page = current if isinstance(current, dict) else {}

    request = {
        "theme": _text(theme),
        "page_number": int(page_number),
        "page_count": int(page_count),
        "characters": clean_characters,
        "current": current_page,
        "style": _style_payload(style),
    }
    raw = chat.complete(
        [
            {"role": "system", "content": VISUAL_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
        ]
    )
    payload = _parse_json(raw, "画面描述服务")

    visual_description = _text(payload.get("visual_description"))[:2000]
    if not visual_description:
        raise ProviderError("画面描述服务没有返回画面描述")

    image_prompt_body = (
        _text(payload.get("image_prompt"))[:4000] or visual_description
    )
    selected_ids = _pick_character_ids(current_page, clean_characters)
    selected_characters = [
        character
        for character in clean_characters
        if character["id"] in selected_ids
    ]

    return {
        "number": int(page_number),
        "visual_description": visual_description,
        "image_prompt": compose_image_prompt(
            image_prompt_body, style, selected_characters
        ),
    }
