"""大纲编排：一次调用产出符合 book.schema.json（v3）的 pages[]。"""

from __future__ import annotations

import json
import re

from ..providers.base import ChatProvider, ProviderError
from .prompt import compose_image_prompt

SYSTEM_PROMPT = """你是儿童英语点读书的分页策划助手。根据用户给出的主题、页数、角色列表和插画风格，输出严格合法的 JSON，不要输出 markdown 代码块、注释或额外文字。

输出格式为 {"pages": [...]}。pages 中每一项必须按下面的字段填写（示例中的值是对该字段的要求，输出时替换成实际内容）：
{
  "number": "页码，从 1 开始",
  "character_ids": "从给定角色列表中选 1 到 3 个角色 id 组成的数组；绝大多数页面只选 1 个，数组第一个必须是本页说台词的角色",
  "word_cn": "本页核心单词的中文（动物、交通工具、食物、日常用品等）",
  "word_en": "本页核心单词的英文",
  "visual_description": "中文画面描述，写清角色在做什么、和核心物体怎样互动",
  "image_prompt": "英文画面提示词主体，只描述场景、角色动作与互动、核心物体和构图",
  "transcript_cn": "本页说话角色说出口的中文台词，只写说话内容本身"
}

规则：
1. 每页核心单词不得重复；word_cn / word_en 不能是角色名字。
2. 整本书大多数页面（至少三分之二）只选 1 个角色；只有核心物体需要互动或情节需要时，才选 2 到 3 个角色。
3. 多角色页面只是画面里有多个角色，台词仍然只由 1 个角色说。character_ids[0] 就是说话角色，其余角色只出现在画面里。
4. transcript_cn 只写说话角色说出口的话：不要写“XX说”“XX喊”“XX拉着YY……”这类叙述、动作或场景，不要加引号、冒号、角色名前缀；可以保留问号和感叹号。
5. transcript_cn 必须包含本页核心单词，用孩子会说的口语，带情绪、疑问、请求或小情节，不要平铺直叙地介绍画面或物品；长度 15 到 40 个汉字，不要英文。
6. transcript_cn 必须符合说话角色的身份、性格、年龄和物种，例如孩子用孩子的口吻，动物不会说人类的复杂句子。
7. image_prompt 不要写画风、纯白背景、无文字、无其他角色等固定约束，程序会自动注入。

用户消息（role=user）是一个 JSON 对象，字段如下：
- theme：故事主题，决定整本书的背景和场景；
- page_count：需要生成的页数，输出 pages 的长度必须等于它；
- characters：可用角色数组，每项包含 id、name_cn、name_en、species_type、species_name、gender、age_group、personality、appearance、voice_style；character_ids 只能从这里的 id 中选，台词和动作要符合对应角色的资料；
- style：插画风格，包含 id、name、prompt；只用来把握画面基调，不要写进 image_prompt。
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
            if len(picked) >= 3:
                break
    if not picked:
        picked = [characters[0]["id"]]
    return picked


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
    pages = _normalize_pages(raw_pages, page_count, clean_characters, style)
    return {
        "theme": theme,
        "page_count": page_count,
        "characters": clean_characters,
        "pages": pages,
    }
