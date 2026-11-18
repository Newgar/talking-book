"""大纲与换页提示词规则：字段示例、单角色约定与纯台词。"""

from __future__ import annotations

import json

from app.orchestrator import outline, page
from app.providers.mock import MockChatProvider

_OUTLINE_FIELDS = (
    '"number"',
    '"character_ids"',
    '"word_cn"',
    '"word_en"',
    '"visual_description"',
    '"image_prompt"',
    '"transcript_cn"',
)


def test_outline_system_prompt_has_field_example() -> None:
    prompt = outline.SYSTEM_PROMPT
    assert '"title_cn"' in prompt
    assert '"title_en"' in prompt
    assert '"cover"' in prompt
    assert '"pages"' in prompt
    for key in _OUTLINE_FIELDS:
        assert key in prompt, key


def test_outline_system_prompt_has_title_cover_and_four_characters() -> None:
    prompt = outline.SYSTEM_PROMPT
    assert '"title_cn"' in prompt
    assert '"title_en"' in prompt
    assert '"cover"' in prompt
    assert "1 到 4 个" in prompt
    assert "封面" in prompt


def test_outline_system_prompt_has_single_speaker_rules() -> None:
    prompt = outline.SYSTEM_PROMPT
    assert "多数" in prompt
    assert "character_ids[0]" in prompt
    assert "说" in prompt
    assert "不要输出 transcript_en、animal_cn、animal_en、character_id 字段" not in prompt


def test_page_system_prompt_has_single_speaker_rules() -> None:
    prompt = page.PAGE_SYSTEM_PROMPT
    assert "多数" in prompt
    assert "1 到 4 个" in prompt
    assert "character_ids[0]" in prompt
    assert "只写说话角色说出口的话" in prompt
    assert "不能是角色名" in prompt


_CHARACTER_FIELD_NAMES = (
    "name_cn",
    "name_en",
    "species_type",
    "species_name",
    "gender",
    "age_group",
    "personality",
    "appearance",
    "voice_style",
)


def _has_character_fields(prompt: str) -> bool:
    """字段之间可能用中文或英文逗号，逐个检查字段名，避免被标点调整打断。"""
    return all(name in prompt for name in _CHARACTER_FIELD_NAMES)


def test_outline_system_prompt_describes_user_message_fields() -> None:
    prompt = outline.SYSTEM_PROMPT
    assert "用户消息（role=user）" in prompt
    for token in ("theme：", "page_count：", "characters：", "style："):
        assert token in prompt, token
    assert "character_ids 只能从这里" in prompt


def test_page_system_prompt_describes_user_message_fields() -> None:
    prompt = page.PAGE_SYSTEM_PROMPT
    assert "用户消息（role=user）" in prompt
    for token in (
        "theme：",
        "page_number：",
        "page_count：",
        "characters：",
        "style：",
        "current：",
        "replacement：",
        "mode=specified",
        "mode=random",
    ):
        assert token in prompt, token
    assert _has_character_fields(prompt)


def test_prompt_system_prompt_describes_user_message_fields() -> None:
    prompt = page.PROMPT_SYSTEM_PROMPT
    assert "用户消息（role=user）" in prompt
    for token in ("page：", "visual_description", "character_ids 决定画面里出现哪些角色"):
        assert token in prompt, token
    assert _has_character_fields(prompt)


def test_mock_transcript_is_speech_only() -> None:
    chat = MockChatProvider()
    raw = chat.complete(
        [
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "theme": "动物园的一天",
                        "page_count": 3,
                        "characters": [{"id": "peppa", "name_cn": "佩奇"}],
                    },
                    ensure_ascii=False,
                ),
            }
        ]
    )
    pages = json.loads(raw)["pages"]
    assert pages
    for item in pages:
        transcript = item["transcript_cn"]
        assert item["word_cn"] in transcript
        assert "发现" not in transcript
        assert "围着" not in transcript
        assert not transcript.startswith("哇，佩奇")
        assert len(item["character_ids"]) == 1


def test_mock_outline_has_title_and_cover() -> None:
    characters = [
        {"id": f"c{index}", "name_cn": f"角色{index}", "name_en": f"Character {index}"}
        for index in range(1, 6)
    ]
    raw = MockChatProvider().complete(
        [
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "theme": "森林运动会",
                        "page_count": 3,
                        "characters": characters,
                    },
                    ensure_ascii=False,
                ),
            }
        ]
    )
    payload = json.loads(raw)

    assert payload["title_cn"]
    assert payload["title_en"]
    cover = payload["cover"]
    assert cover["character_ids"] == [character["id"] for character in characters[:4]]
    assert "transcript_cn" not in cover
    assert "transcript_cn" not in cover.get("status", {})
    assert cover["image_prompt"].isascii()
    assert cover["visual_description"]
    for item in payload["pages"]:
        assert len(item["character_ids"]) == 1
