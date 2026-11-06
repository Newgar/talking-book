"""大纲编排：一次调用产出符合 book.schema.json 的 pages[]。"""

from __future__ import annotations

import json
import re

from ..providers.base import ChatProvider, ProviderError
from .prompt import rebuild_prompt

SYSTEM_PROMPT = (
    "你是儿童英语绘本的分页策划助手。根据用户给出的主题、页数、角色和样式，"
    "输出严格合法的 JSON，格式为 {\"pages\": [...]}。"
    "每页必须包含 number、character_id、animal_cn、animal_en、visual_description、"
    "transcript_cn、transcript_en；不要输出 markdown 代码块、注释或额外文字。"
    "要求：每页只出现一种动物，动作不得重复；角色 id 必须来自给定角色列表；"
    "英文台词使用简单句，中文台词与英文一一对应；visual_description 只描述画面主体。"
)

_FALLBACK_ANIMALS = [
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
    "name_en": "Peppa",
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


def build_messages(
    theme: str, page_count: int, characters: list[dict], style: dict | None
) -> list[dict]:
    request = {
        "task": "outline",
        "theme": theme,
        "page_count": page_count,
        "characters": characters,
        "style": style or {},
    }
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
    ]


def _normalize_pages(
    raw_pages, page_count: int, characters: list[dict], style: dict | None
) -> list[dict]:
    pages: list[dict] = []
    used_animals: set[str] = set()
    for index in range(page_count):
        source = raw_pages[index] if index < len(raw_pages) and isinstance(raw_pages[index], dict) else {}
        number = index + 1
        fallback_cn, fallback_en = _FALLBACK_ANIMALS[index % len(_FALLBACK_ANIMALS)]
        animal_cn = str(source.get("animal_cn") or fallback_cn).strip()[:100]
        animal_en = str(source.get("animal_en") or fallback_en).strip()[:100]
        if animal_cn in used_animals:
            animal_cn = f"{animal_cn}{number}"[:100]
            animal_en = f"{animal_en} {number}"[:100]
        used_animals.add(animal_cn)
        character_id = str(source.get("character_id") or characters[0]["id"]).strip()
        if character_id not in {c["id"] for c in characters}:
            character_id = characters[0]["id"]
        page = {
            "number": number,
            "character_id": character_id,
            "animal_cn": animal_cn,
            "animal_en": animal_en,
            "visual_description": str(source.get("visual_description") or "")[:2000],
            "image_prompt": "",
            "transcript_cn": str(source.get("transcript_cn") or "")[:1000],
            "transcript_en": str(source.get("transcript_en") or "")[:1000],
            "image": "",
            "audio": "",
            "status": {
                "script": "done",
                "image": "pending",
                "audio": "pending",
            },
        }
        character = next(c for c in characters if c["id"] == character_id)
        page["image_prompt"] = rebuild_prompt(page, style, character)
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
