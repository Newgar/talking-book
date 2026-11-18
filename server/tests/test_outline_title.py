"""封面标题硬约束：中英文各一行、长度受限、不合格只重试标题。"""

from __future__ import annotations

import json

import pytest

from app.orchestrator import outline
from app.orchestrator.outline import (
    TITLE_CN_MAX,
    TITLE_EN_MAX_CHARS,
    TITLE_RETRY_ATTEMPTS,
    _title_problems,
    generate_outline,
)
from app.providers.mock import MockChatProvider

CHARACTERS = [{"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"}]

PAGE = {
    "number": 1,
    "character_ids": ["peppa"],
    "word_cn": "兔子",
    "word_en": "Rabbit",
    "visual_description": "佩奇在草地上看着兔子",
    "image_prompt": "Peppa looking at a rabbit on the grass",
    "transcript_cn": "看，好可爱的兔子！",
}

VALID_CN = "草地上的朋友"
VALID_EN = "Friends on the Grass"


class ScriptedChat:
    """按顺序返回预设 JSON 的 fake provider，并记录每次调用。"""

    def __init__(self, replies: list[dict]) -> None:
        self.replies = list(replies)
        self.calls: list[list[dict]] = []

    def complete(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        index = len(self.calls) - 1
        reply = self.replies[index] if index < len(self.replies) else self.replies[-1]
        return json.dumps(reply, ensure_ascii=False)


def _payload(title_cn: str, title_en: str) -> dict:
    return {
        "title_cn": title_cn,
        "title_en": title_en,
        "cover": {
            "character_ids": ["peppa"],
            "visual_description": "佩奇在草地上和朋友们合影",
            "image_prompt": "Peppa standing with friends on the grass",
        },
        "pages": [PAGE],
    }


def _outline(chat: ScriptedChat, theme: str = "草地游戏") -> dict:
    return generate_outline(theme, 3, CHARACTERS, None, chat)


def _last_user_payload(chat: ScriptedChat) -> dict:
    messages = chat.calls[-1]
    user = [message for message in messages if message["role"] == "user"][-1]
    return json.loads(user["content"])


def _satisfies_titles(result: dict) -> bool:
    return (
        TITLE_CN_MAX >= len(result["title_cn"]) >= 4
        and 2 <= len(result["title_en"].split()) <= 6
        and len(result["title_en"]) <= TITLE_EN_MAX_CHARS
    )


def test_first_title_valid_calls_provider_once() -> None:
    chat = ScriptedChat([_payload(VALID_CN, VALID_EN)])

    result = _outline(chat)

    assert len(chat.calls) == 1
    assert result["title_cn"] == VALID_CN
    assert result["title_en"] == VALID_EN


def test_too_long_titles_retry_and_use_second_title() -> None:
    bad_cn = "一二三四五六七八九十一"
    bad_en = "Happy Little Bunny Adventures"
    assert len(bad_cn) == 11
    assert len(bad_en) == 29
    good_cn = "小兔找朋友"
    good_en = "Bunny Finds a Friend"
    chat = ScriptedChat([_payload(bad_cn, bad_en), _payload(good_cn, good_en)])

    result = _outline(chat)

    assert len(chat.calls) == 2
    assert result["title_cn"] == good_cn
    assert result["title_en"] == good_en

    retry_request = _last_user_payload(chat)
    assert retry_request["theme"] == "草地游戏"
    assert retry_request["page_count"] == 3
    assert retry_request["characters"][0]["id"] == "peppa"
    assert retry_request["previous"] == {"title_cn": bad_cn, "title_en": bad_en}
    assert retry_request["reason"] == (
        "中文标题必须 4 到 10 个汉字（当前 11 个字符）；"
        "英文标题含空格最多 28 个字符（当前 29 个）"
    )


def test_too_many_english_words_retry() -> None:
    bad_en = "A B C D E F G"
    assert len(bad_en.split()) == 7
    assert len(bad_en) <= TITLE_EN_MAX_CHARS
    good_en = "A Happy Little Day"
    chat = ScriptedChat([_payload(VALID_CN, bad_en), _payload(VALID_CN, good_en)])

    result = _outline(chat)

    assert len(chat.calls) == 2
    assert result["title_en"] == good_en
    retry_request = _last_user_payload(chat)
    assert retry_request["previous"] == {"title_cn": VALID_CN, "title_en": bad_en}
    assert retry_request["reason"] == (
        "英文标题必须 2 到 6 个单词（当前 7 个）"
    )


def test_retry_exhausted_falls_back_to_valid_titles() -> None:
    bad_cn = "小兔"
    bad_en = "Go"
    chat = ScriptedChat([_payload(bad_cn, bad_en)])

    result = _outline(chat)

    assert len(chat.calls) == 1 + TITLE_RETRY_ATTEMPTS
    assert result["title_cn"] == "我的绘本"
    assert result["title_en"] == "My Picture Book"
    assert _satisfies_titles(result)
    assert _title_problems(result["title_cn"], result["title_en"]) == []


@pytest.mark.parametrize(
    ("title_cn", "title_en", "expected"),
    [
        ("一二三四", "Happy Day", []),
        ("一二三四五六七八九十", "Happy Day", []),
        ("一二三", "Happy Day", ["中文标题必须 4 到 10 个汉字（当前 3 个字符）"]),
        (
            "一二三四五六七八九十一",
            "Happy Day",
            ["中文标题必须 4 到 10 个汉字（当前 11 个字符）"],
        ),
        (
            VALID_CN,
            "One Two Three Four Five Six",
            [],
        ),
        (
            VALID_CN,
            "A B C D E F G",
            ["英文标题必须 2 到 6 个单词（当前 7 个）"],
        ),
        (
            VALID_CN,
            "Go",
            ["英文标题必须 2 到 6 个单词（当前 1 个）"],
        ),
        (
            VALID_CN,
            "Happy Little Bunny Adventure",
            [],
        ),
        (
            VALID_CN,
            "Happy Little Bunny Adventures",
            ["英文标题含空格最多 28 个字符（当前 29 个）"],
        ),
    ],
)
def test_title_problems_boundaries(
    title_cn: str, title_en: str, expected: list[str]
) -> None:
    assert len("Happy Little Bunny Adventure") == 28
    assert len("Happy Little Bunny Adventures") == 29
    assert _title_problems(title_cn, title_en) == expected


def test_prompts_declare_title_hard_limits() -> None:
    assert "含空格最多 28 个字符" in outline.SYSTEM_PROMPT
    assert "标题超出限制会被退回重写" in outline.SYSTEM_PROMPT
    assert "4 到 10 个汉字" in outline.TITLE_SYSTEM_PROMPT
    assert "2 到 6 个英文单词" in outline.TITLE_SYSTEM_PROMPT
    assert "含空格最多 28 个字符" in outline.TITLE_SYSTEM_PROMPT
    assert "20pt" in outline.TITLE_SYSTEM_PROMPT
    assert "previous" in outline.TITLE_SYSTEM_PROMPT


def test_mock_titles_never_trigger_retry() -> None:
    chat = MockChatProvider()
    raw = chat.complete(
        [
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "theme": "森林运动会",
                        "page_count": 3,
                        "characters": CHARACTERS,
                    },
                    ensure_ascii=False,
                ),
            }
        ]
    )
    payload = json.loads(raw)

    assert payload["title_cn"] == "森林运动会"
    assert payload["title_en"] == "A Cheerful Day"
    assert outline._title_problems(payload["title_cn"], payload["title_en"]) == []
