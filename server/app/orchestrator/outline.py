"""大纲编排：一次调用产出符合 book.schema.json（v3）的 pages[]。"""

from __future__ import annotations

import json
import logging
import re

from ..providers.base import ChatProvider, ProviderError
from .prompt import compose_image_prompt

logger = logging.getLogger("diandushu.outline")

TITLE_CN_MIN = 4
TITLE_CN_MAX = 10
TITLE_EN_MIN_WORDS = 2
TITLE_EN_MAX_WORDS = 6
TITLE_EN_MAX_CHARS = 28
TITLE_RETRY_ATTEMPTS = 2

SYSTEM_PROMPT = """
你是儿童英语点读书的分页策划助手。根据用户给出的主题、页数、角色列表和插画风格，输出严格合法的 JSON，不要输出 markdown 代码块、注释或额外文字。

输出格式为 {"title_cn": "...", "title_en": "...", "cover": {...}, "pages": [...]}。
title_cn：中文书名，4 到 10 个汉字，简短顺口，一行显示，适合封面排版。
  【核心原则】提取 theme 中的“核心主体词”，并用【童趣的修饰/语气/互动】进行包装。
  【绝对禁忌】严禁使用流水账命名，禁止使用“[角色名]+动作/场景”的句型（如禁止：XX去XX、XX逛XX）。
  【泛化组合公式】（挑选一种）：1. 情绪词 + 核心主体；2. 核心主体 + 互动动词；3. 拟声词 + 核心主体 + 状态；4. 核心主体 + 悬念提问。
title_en：英文书名，2 到 6 个英文单词，含空格最多 28 个字符，一行显示。需与中文标题对应，简短、有节奏感且拒绝流水账。
  中文标题与英文标题必须各占一行，并能在封面标题框内以最小 20pt 字号单行放下。
  标题超出限制会被退回重写。

cover 中每一项按下面的字段填写：
{
  "character_ids": "封面出现的角色，默认使用全部可用角色，最多 4 个",
  "visual_description": "封面中文画面描述，表现主题与角色。明确角色与核心物体的空间关系，强调不被遮挡。",
  "image_prompt": "封面英文画面提示词主体，只描述场景、角色动作与构图"
}

pages 中每一项【必须且只能】包含以下字段（绝对不可遗漏任何 key）：
{
  "number": "页码，从 1 开始",
  "character_ids": "选 1 到 4 个角色 id 组成数组；绝大多数只选 1 个，第一个是本页说话角色",
  "word_cn": "本页核心单词的中文",
  "word_en": "本页核心单词的英文",
  "visual_description": "中文画面描述。写清角色在做什么。必须明确角色与物体的空间关系（如站在旁边），强调不被遮挡。",
  "image_prompt": "英文生图提示词主体。",
  "transcript_cn": "【必须输出】本页说话角色说出口的中文台词，只写说话内容本身。"
}

【核心规则】：
1. 核心单词约束：每页核心单词不得重复，不能是角色名。必须严格匹配 theme 的层级（如果认识整车，严禁降级写后视镜等零件）。
2. 角色约束：多角色页面只是画面里有多个角色，台词仍只由 character_ids[0] 说。
3. 【台词生成约束】（极其重要）：
   - 系统会将 [word_cn]，[word_en] 和 [transcript_cn] 拼装成音频。
   - transcript_cn 必须自然地带出 word_cn 的语义。
   - 只写说出口的话：不要写“XX说”、动作叙述，不要加引号、冒号。
   - 必须符合角色身份，用口语，带情绪或小情节。严禁平铺直叙（如“这是[核心词]”）。
   - 长度严格控制在 10 到 30 个汉字，不要英文。
4. 【生图构图约束】（用于所有 image_prompt）：
   - 严禁写画风、背景。
   - 必须使用 "[主体] + [动作] + [客体] + [空间关系与景别]" 句式。
   - 必须包含无遮挡英文短语："standing next to", "interacting from the side", "character is not blocking the object"。
   - 必须包含完整入镜英文短语："full body view of both the character and the entire object", "wide shot", "centered composition", "nothing is cropped"。
5. 【防特征污染】：如果角色是人类或特定 IP，必须在 image_prompt 中加入："IMPORTANT: The animal/object must keep its normal natural face, do NOT apply the character's facial features to it."
6. 【封面专属约束】：封面不要台词。必须展现“全家福/群像”大场景。cover.image_prompt 句式需调整为："[All characters] + [Group action/Pose] + [Theme scenery or key prop] + [Framing]"，并包含 "full body view of all characters", "group shot", "nothing is cropped"。

用户消息（role=user）是一个 JSON 对象，字段如下：
- theme：故事主题，决定整本书的背景和场景；
- page_count：需要生成的页数，输出 pages 的长度必须等于它；
- characters：可用角色数组，字段含义同上；character_ids 只能从这里选；
- style：插画风格，只用来把握画面基调，不要写进 image_prompt。
"""

_FALLBACK_WORDS = [
    ("大象", "Elephant"),
    ("长颈鹿", "Giraffe"),
    ("狮子", "Lion"),
    ("斑马", "Zebra"),
    ("猴子", "Monkey"),
    ("河马", "Hippo"),
    ("企鹅", "Penguin"),
    ("熊猫", "Panda"),
    ("老虎", "Tiger"),
    ("兔子", "Rabbit"),
    ("狐狸", "Fox"),
    ("松鼠", "Squirrel"),
    ("猫头鹰", "Owl"),
    ("绵羊", "Sheep"),
    ("小马", "Pony"),
    ("鸭子", "Duck"),
    ("青蛙", "Frog"),
    ("蝴蝶", "Butterfly"),
    ("蜜蜂", "Bee"),
    ("海豚", "Dolphin"),
]


from ..character_profile import normalize_profile

TITLE_SYSTEM_PROMPT = """你是儿童绘本封面标题助手。根据主题、页数、角色和插画风格，写一行中文书名和一行英文书名。
只输出 JSON：{"title_cn":"...","title_en":"..."}
硬性限制：
- title_cn：4 到 10 个汉字，一行显示；
- title_en：2 到 6 个英文单词，含空格最多 28 个字符，一行显示；
- 两个标题必须能在封面标题框内以最小 20pt 字号单行放下；不要换行、不要引号、不要冒号。
用户消息（role=user）是一个 JSON 对象：theme、page_count、characters、style、previous、reason。
previous 是上次不合格的标题，reason 是具体原因；请据此改写。
"""

DEFAULT_CHARACTER = {
    "id": "peppa",
    "name_cn": "佩奇",
    "name_en": "",
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "female",
    "age_group": "child",
    "personality": "爱笑、喜欢跳泥坑",
    "appearance": "穿红色连衣裙",
    "voice_style": None,
}


def _clean_json(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ProviderError("大纲服务返回的内容不是合法 JSON")
    return stripped[start : end + 1]


def normalize_characters(characters) -> list[dict]:
    result: list[dict] = []
    seen: set[str] = set()
    for item in characters or []:
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get("id") or "").strip().lower()
        raw_id = re.sub(r"[^a-z0-9-]", "-", raw_id).strip("-")
        if not raw_id or raw_id in seen:
            continue
        name_cn = str(item.get("name_cn") or raw_id)[:100]
        name_en = str(item.get("name_en") or raw_id.title())[:100]
        seen.add(raw_id)
        result.append(
            {
                "id": raw_id,
                "name_cn": name_cn,
                "name_en": name_en,
                **normalize_profile(item),
            }
        )
    if not result:
        result = [dict(DEFAULT_CHARACTER)]
    return result[:10]


def _style_payload(style) -> dict:
    if not isinstance(style, dict):
        return {}
    payload: dict = {}
    raw_id = style.get("id") if style.get("id") is not None else style.get("style_id")
    for key, value in (
        ("id", raw_id),
        ("name", style.get("name")),
        ("prompt", style.get("prompt")),
    ):
        text = "" if value is None else str(value).strip()
        if text:
            payload[key] = text
    return payload


def build_messages(
    theme: str, page_count: int, characters: list[dict], style: dict | None
) -> list[dict]:
    request = {
        "task": "outline",
        "theme": theme,
        "page_count": page_count,
        "characters": characters,
        "style": _style_payload(style),
    }
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
    ]


def _pick_character_ids(source: dict, characters: list[dict]) -> list[str]:
    known = {character["id"] for character in characters}
    picked: list[str] = []
    raw = source.get("character_ids")
    if isinstance(raw, list):
        for item in raw:
            character_id = str(item or "").strip().lower()
            if character_id in known and character_id not in picked:
                picked.append(character_id)
            if len(picked) >= 4:
                break
    if not picked:
        picked = [characters[0]["id"]]
    return picked


def _title_problems(title_cn: str, title_en: str) -> list[str]:
    """返回封面标题不满足硬约束的原因，空列表表示合格。"""
    problems: list[str] = []
    cn = (title_cn or "").strip()
    en = (title_en or "").strip()
    if not TITLE_CN_MIN <= len(cn) <= TITLE_CN_MAX:
        problems.append(
            f"中文标题必须 {TITLE_CN_MIN} 到 {TITLE_CN_MAX} 个汉字（当前 {len(cn)} 个字符）"
        )
    words = en.split()
    if not TITLE_EN_MIN_WORDS <= len(words) <= TITLE_EN_MAX_WORDS:
        problems.append(
            f"英文标题必须 {TITLE_EN_MIN_WORDS} 到 {TITLE_EN_MAX_WORDS} 个单词（当前 {len(words)} 个）"
        )
    if len(en) > TITLE_EN_MAX_CHARS:
        problems.append(
            f"英文标题含空格最多 {TITLE_EN_MAX_CHARS} 个字符（当前 {len(en)} 个）"
        )
    return problems


def _retry_title(
    chat: ChatProvider,
    theme: str,
    page_count: int,
    characters: list[dict],
    style: dict | None,
    title_cn: str,
    title_en: str,
    problems: list[str],
) -> tuple[str, str]:
    """只重写标题：最多 TITLE_RETRY_ATTEMPTS 次，全部失败返回最后一次候选。"""
    candidate_cn = title_cn
    candidate_en = title_en
    reason = "；".join(problems)
    for _ in range(TITLE_RETRY_ATTEMPTS):
        request = {
            "theme": theme,
            "page_count": page_count,
            "characters": characters,
            "style": _style_payload(style),
            "previous": {"title_cn": candidate_cn, "title_en": candidate_en},
            "reason": reason,
        }
        messages = [
            {"role": "system", "content": TITLE_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
        ]
        raw = chat.complete(messages)
        try:
            payload = json.loads(_clean_json(raw))
        except (json.JSONDecodeError, ProviderError):
            continue
        if not isinstance(payload, dict):
            continue
        candidate_cn = str(payload.get("title_cn") or "").strip()
        candidate_en = str(payload.get("title_en") or "").strip()
        problems = _title_problems(candidate_cn, candidate_en)
        if not problems:
            return candidate_cn, candidate_en
        reason = "；".join(problems)
        logger.warning("封面标题重写后仍不合格：%s", reason)
    return candidate_cn, candidate_en


def _finalize_titles(title_cn: str, title_en: str, theme: str) -> tuple[str, str]:
    """长度兜底，确保最终标题一定满足 4–10 / 2–6 词 / 含空格 ≤28。"""
    cn = (title_cn or "").strip()[:TITLE_CN_MAX]
    if not cn:
        cn = str(theme or "").strip()[:TITLE_CN_MAX] or "我的绘本"
    en = (title_en or "").strip()[:TITLE_EN_MAX_CHARS] or "My Picture Book"
    if not TITLE_CN_MIN <= len(cn) <= TITLE_CN_MAX:
        cn = "我的绘本"
    if not (
        TITLE_EN_MIN_WORDS <= len(en.split()) <= TITLE_EN_MAX_WORDS
        and len(en) <= TITLE_EN_MAX_CHARS
    ):
        en = "My Picture Book"
    return cn, en


def _normalize_cover(
    source, characters: list[dict], style: dict | None, theme: str
) -> dict:
    """规范化封面：角色最多 4 个，缺省使用全部角色。"""
    source = source if isinstance(source, dict) else {}
    known = {character["id"] for character in characters}
    character_ids: list[str] = []
    raw = source.get("character_ids")
    if isinstance(raw, list):
        for item in raw:
            character_id = str(item or "").strip().lower()
            if character_id in known and character_id not in character_ids:
                character_ids.append(character_id)
            if len(character_ids) >= 4:
                break
    if not character_ids:
        character_ids = [character["id"] for character in characters][:4]

    title = str(theme or "").strip() or "我的绘本"
    visual_description = str(source.get("visual_description") or "").strip()[:2000]
    if not visual_description:
        visual_description = f"《{title}》封面：角色与主题元素的合影"
    image_prompt_body = str(source.get("image_prompt") or "").strip()[:4000]
    if not image_prompt_body:
        image_prompt_body = visual_description

    selected_characters = [
        character for character in characters if character["id"] in character_ids
    ]
    return {
        "character_ids": character_ids,
        "visual_description": visual_description,
        "image_prompt": compose_image_prompt(
            image_prompt_body, style, selected_characters
        ),
        "image": "",
        "status": {"image": "pending"},
    }


def _normalize_pages(
    raw_pages, page_count: int, characters: list[dict], style: dict | None
) -> list[dict]:
    pages: list[dict] = []
    used_words: set[str] = set()
    for index in range(page_count):
        source = raw_pages[index] if index < len(raw_pages) and isinstance(raw_pages[index], dict) else {}
        number = index + 1

        fallback_cn, fallback_en = _FALLBACK_WORDS[index % len(_FALLBACK_WORDS)]
        word_cn = str(source.get("word_cn") or fallback_cn).strip()[:100] or fallback_cn
        word_en = str(source.get("word_en") or fallback_en).strip()[:100] or fallback_en
        if word_cn in used_words:
            word_cn = f"{word_cn}{number}"[:100]
            word_en = f"{word_en} {number}"[:100]
        used_words.add(word_cn)

        character_ids = _pick_character_ids(source, characters)
        visual_description = str(source.get("visual_description") or "")[:2000]
        image_prompt_body = str(source.get("image_prompt") or "").strip()[:4000]
        if not image_prompt_body:
            image_prompt_body = visual_description
        transcript_cn = str(source.get("transcript_cn") or "")[:1000]

        selected_characters = [
            character for character in characters if character["id"] in character_ids
        ]
        page = {
            "number": number,
            "character_ids": character_ids,
            "word_cn": word_cn,
            "word_en": word_en,
            "visual_description": visual_description,
            "image_prompt": compose_image_prompt(
                image_prompt_body, style, selected_characters
            ),
            "transcript_cn": transcript_cn,
            "image": "",
            "audio": "",
            "status": {
                "script": "done",
                "image": "pending",
                "audio": "pending",
            },
        }
        pages.append(page)
    return pages


def generate_outline(
    theme: str,
    page_count: int,
    characters,
    style: dict | None,
    chat: ChatProvider,
) -> dict:
    """调用 chat provider，返回规范化后的 pages 与角色表。"""
    if not 3 <= page_count <= 30:
        raise ValueError("页数必须在 3 到 30 之间")
    clean_characters = normalize_characters(characters)
    messages = build_messages(theme, page_count, clean_characters, style)
    raw = chat.complete(messages)
    try:
        payload = json.loads(_clean_json(raw))
    except json.JSONDecodeError as exc:
        raise ProviderError("大纲服务返回的内容无法解析为 JSON") from exc
    raw_pages = payload.get("pages") if isinstance(payload, dict) else None
    if not isinstance(raw_pages, list) or not raw_pages:
        raise ProviderError("大纲服务没有返回 pages 数组")
    title_cn = str(payload.get("title_cn") or "").strip()
    title_en = str(payload.get("title_en") or "").strip()
    problems = _title_problems(title_cn, title_en)
    if problems:
        logger.warning("封面标题不合格，开始重写：%s", "；".join(problems))
        title_cn, title_en = _retry_title(
            chat,
            theme,
            page_count,
            clean_characters,
            style,
            title_cn,
            title_en,
            problems,
        )
    title_cn, title_en = _finalize_titles(title_cn, title_en, theme)
    cover = _normalize_cover(payload.get("cover"), clean_characters, style, theme)
    pages = _normalize_pages(raw_pages, page_count, clean_characters, style)
    return {
        "theme": theme,
        "page_count": page_count,
        "characters": clean_characters,
        "title_cn": title_cn,
        "title_en": title_en,
        "cover": cover,
        "pages": pages,
    }
