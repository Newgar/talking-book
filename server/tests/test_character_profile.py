"""角色资料：统一描述、生图锚点、大纲透传与 v3 提示词组装。"""

from __future__ import annotations

import json

from app.character_profile import character_digest, normalize_profile, describe_for_voice
from app.orchestrator.outline import (
    _normalize_cover,
    _normalize_pages,
    generate_outline,
    normalize_characters,
)
from app.orchestrator.prompt import compose_image_prompt, rebuild_prompt

PROFILE = {
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "female",
    "age_group": "child",
    "personality": "爱笑、喜欢跳泥坑",
    "appearance": "穿红色连衣裙，粉色主色",
    "voice_style": "音调偏高、语速偏快",
}

STYLE = {
    "id": "watercolor",
    "name": "水彩",
    "prompt": "soft watercolor illustration, translucent washes, visible paper texture",
}

PEPPA = {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa", **PROFILE}
GEORGE = {
    "id": "george",
    "name_cn": "乔治",
    "name_en": "George",
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "male",
    "age_group": "child",
    "personality": "活泼、爱哭",
    "appearance": "穿蓝色上衣",
    "voice_style": None,
}


def _extra_character(index: int) -> dict:
    return {
        "id": f"friend{index}",
        "name_cn": f"朋友{index}",
        "name_en": f"Friend {index}",
        "species_type": "humanoid_animal",
        "species_name": "兔子",
        "gender": "unspecified",
        "age_group": "child",
        "personality": "好奇",
        "appearance": "戴黄色帽子",
        "voice_style": None,
    }


FIVE_CHARACTERS = [PEPPA, GEORGE] + [_extra_character(1), _extra_character(2), _extra_character(3)]

V3_PAGE = {
    "number": 9,
    "character_ids": ["peppa", "george", "not-exist"],
    "word_cn": "蝴蝶",
    "word_en": "Butterfly",
    "visual_description": "佩奇和乔治在草地上追逐一只蝴蝶",
    "image_prompt": "Peppa and George chase a butterfly across a sunny meadow",
    "transcript_cn": "佩奇拉着乔治追蝴蝶，乔治笑得直不起腰。",
}


def test_digest_includes_species_gender_age_appearance() -> None:
    digest = character_digest(PROFILE)
    assert "人形动物·猪" in digest
    assert "女性" in digest
    assert "儿童" in digest
    assert "穿红色连衣裙" in digest


def test_digest_omits_unspecified_gender_and_age() -> None:
    digest = character_digest(
        {**PROFILE, "gender": "unspecified", "age_group": "unspecified"}
    )
    assert "性别不确定" not in digest
    assert "年龄不确定" not in digest


def test_normalize_profile_defaults_invalid_enums() -> None:
    profile = normalize_profile({"species_type": "unknown", "gender": "x"})
    assert profile["species_type"] == "other"
    assert profile["gender"] == "unspecified"
    assert profile["age_group"] == "unspecified"


def test_outline_characters_keep_profile_fields() -> None:
    rows = normalize_characters(
        [{"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa", **PROFILE}]
    )
    assert rows[0]["species_type"] == "humanoid_animal"
    assert rows[0]["species_name"] == "猪"
    assert rows[0]["personality"] == "爱笑、喜欢跳泥坑"
    assert rows[0]["appearance"] == "穿红色连衣裙，粉色主色"


def test_describe_for_voice_keeps_profile() -> None:
    text = describe_for_voice({"id": "peppa", "name_cn": "佩奇", **PROFILE})
    assert "佩奇" in text
    assert "人形动物·猪" in text
    assert "穿红色连衣裙" in text


def test_compose_image_prompt_injects_style_and_all_characters() -> None:
    prompt = compose_image_prompt(
        "佩奇和乔治在草地上追蝴蝶", STYLE, [PEPPA, GEORGE]
    )
    assert prompt.startswith("ART STYLE / 画风:\nsoft watercolor illustration")
    assert "PAGE SCENE:\n佩奇和乔治在草地上追蝴蝶" in prompt
    assert "CHARACTER CONSISTENCY:" in prompt
    assert f"角色佩奇（{character_digest(PEPPA)}）" in prompt
    assert f"角色乔治（{character_digest(GEORGE)}）" in prompt
    assert "穿红色连衣裙" in prompt
    assert "穿蓝色上衣" in prompt
    assert "FIXED CONSTRAINTS:" in prompt
    assert "纯白色背景" in prompt
    assert "只出现以上角色和本页核心物体" in prompt
    assert "不要出现其他角色或多余道具" in prompt


def test_compose_image_prompt_omits_missing_sections() -> None:
    prompt = compose_image_prompt("一只小猫在窗边", None, [])
    assert "ART STYLE / 画风:" not in prompt
    assert "CHARACTER CONSISTENCY:" not in prompt
    assert "PAGE SCENE:\n一只小猫在窗边" in prompt
    assert "FIXED CONSTRAINTS:" in prompt


def test_compose_image_prompt_is_idempotent() -> None:
    first = compose_image_prompt("佩奇和乔治在草地上追蝴蝶", STYLE, [PEPPA, GEORGE])
    second = compose_image_prompt(first, STYLE, [PEPPA, GEORGE])
    assert second == first
    for marker in (
        "ART STYLE / 画风:",
        "PAGE SCENE:",
        "CHARACTER CONSISTENCY:",
        "FIXED CONSTRAINTS:",
    ):
        assert second.count(marker) == 1


def test_normalize_pages_v3_fields_and_multi_characters() -> None:
    pages = _normalize_pages([V3_PAGE], 1, [PEPPA, GEORGE], STYLE)
    page = pages[0]
    assert page["number"] == 1
    assert page["character_ids"] == ["peppa", "george"]
    assert page["word_cn"] == "蝴蝶"
    assert page["word_en"] == "Butterfly"
    assert page["visual_description"] == V3_PAGE["visual_description"]
    assert page["transcript_cn"] == V3_PAGE["transcript_cn"]
    assert "character_id" not in page
    assert "animal_cn" not in page
    assert "animal_en" not in page
    assert "transcript_en" not in page
    assert page["image"] == ""
    assert page["audio"] == ""
    assert page["status"] == {"script": "done", "image": "pending", "audio": "pending"}

    prompt = page["image_prompt"]
    assert "ART STYLE / 画风:" in prompt
    assert STYLE["prompt"] in prompt
    assert "PAGE SCENE:" in prompt
    assert V3_PAGE["image_prompt"] in prompt
    assert f"角色佩奇（{character_digest(PEPPA)}）" in prompt
    assert f"角色乔治（{character_digest(GEORGE)}）" in prompt
    assert "FIXED CONSTRAINTS:" in prompt


def test_normalize_pages_falls_back_to_first_character_and_visual_description() -> None:
    pages = _normalize_pages(
        [
            {
                "number": 1,
                "character_ids": [],
                "word_cn": "大象",
                "word_en": "Elephant",
                "visual_description": "佩奇在河边给大象浇水",
                "transcript_cn": "佩奇把水泼向大象，大象开心地甩起了长鼻子。",
            }
        ],
        1,
        [PEPPA, GEORGE],
        None,
    )
    page = pages[0]
    assert page["character_ids"] == ["peppa"]
    assert "PAGE SCENE:\n佩奇在河边给大象浇水" in page["image_prompt"]
    assert "ART STYLE / 画风:" not in page["image_prompt"]


def test_normalize_pages_uses_fallback_word_and_keeps_words_unique() -> None:
    pages = _normalize_pages(
        [
            {"number": 1, "character_ids": ["peppa"], "word_cn": "大象", "word_en": "Elephant"},
            {"number": 2, "character_ids": ["peppa"], "word_cn": "大象", "word_en": "Elephant"},
        ],
        2,
        [PEPPA],
        None,
    )
    assert pages[0]["word_cn"] == "大象"
    assert pages[1]["word_cn"] != pages[0]["word_cn"]
    assert pages[1]["word_en"] != pages[0]["word_en"]

    fallback = _normalize_pages([{}], 1, [PEPPA], None)[0]
    assert fallback["word_cn"]
    assert fallback["word_en"]


def test_normalize_pages_word_is_not_character_name() -> None:
    pages = _normalize_pages([V3_PAGE], 1, [PEPPA, GEORGE], STYLE)
    page = pages[0]
    names = {PEPPA["name_cn"], GEORGE["name_cn"]}
    assert page["word_cn"] not in names
    assert page["word_en"] not in {PEPPA["name_en"], GEORGE["name_en"]}


def test_generate_outline_keeps_llm_multi_characters() -> None:
    class FakeChat:
        def __init__(self, payload: dict) -> None:
            self.payload = payload
            self.messages: list[dict] | None = None

        def complete(self, messages: list[dict]) -> str:
            self.messages = messages
            return json.dumps(self.payload, ensure_ascii=False)

    raw_pages = []
    for index in range(3):
        raw_pages.append(
            {
                "number": index + 1,
                "character_ids": ["peppa", "george"],
                "word_cn": ["蝴蝶", "皮球", "风筝"][index],
                "word_en": ["Butterfly", "Ball", "Kite"][index],
                "visual_description": f"佩奇和乔治在草地上玩第 {index + 1} 个游戏",
                "image_prompt": f"Peppa and George play game {index + 1} on the grass",
                "transcript_cn": ["佩奇追着蝴蝶跑，乔治在后面拍手叫好。", "乔治把皮球滚给佩奇，两个人笑成一团。", "风筝飞上天，佩奇和乔治一起欢呼起来。"][index],
            }
        )
    chat = FakeChat({"pages": raw_pages})
    result = generate_outline("草地游戏", 3, [PEPPA, GEORGE], STYLE, chat)

    assert chat.messages is not None
    request = json.loads(chat.messages[-1]["content"])
    assert request["style"] == STYLE
    assert request["characters"][1]["appearance"] == "穿蓝色上衣"

    for page in result["pages"]:
        assert "character_id" not in page  # 单数旧字段必须消失
        assert page["character_ids"] == ["peppa", "george"]
        assert "ART STYLE / 画风:" in page["image_prompt"]
        assert "PAGE SCENE:" in page["image_prompt"]
        assert f"角色佩奇（{character_digest(PEPPA)}）" in page["image_prompt"]
        assert f"角色乔治（{character_digest(GEORGE)}）" in page["image_prompt"]
        assert "FIXED CONSTRAINTS:" in page["image_prompt"]


def test_rebuild_prompt_still_accepts_single_character() -> None:
    prompt = rebuild_prompt(
        {"image_prompt": "佩奇在草地上"},
        None,
        {"name_cn": "佩奇", **PROFILE},
    )
    assert "佩奇" in prompt
    assert "人形动物·猪" in prompt
    assert "穿红色连衣裙" in prompt
    assert "保持前后一致" in prompt
    assert "PAGE SCENE:\n佩奇在草地上" in prompt


# --------------------------------------------------------------------------- #
# v4：每页最多 4 个角色、封面与标题
# --------------------------------------------------------------------------- #


def test_normalize_pages_keeps_four_characters_and_truncates_five() -> None:
    four_ids = [character["id"] for character in FIVE_CHARACTERS[:4]]
    five_ids = [character["id"] for character in FIVE_CHARACTERS]

    page = _normalize_pages(
        [
            {
                "number": 1,
                "character_ids": four_ids,
                "word_cn": "蝴蝶",
                "word_en": "Butterfly",
                "visual_description": "五个角色一起在草地上玩",
                "transcript_cn": "快看，蝴蝶飞过来啦！",
            }
        ],
        1,
        FIVE_CHARACTERS,
        None,
    )[0]
    assert page["character_ids"] == four_ids

    page = _normalize_pages(
        [
            {
                "number": 1,
                "character_ids": five_ids,
                "word_cn": "蝴蝶",
                "word_en": "Butterfly",
                "visual_description": "五个角色一起在草地上玩",
                "transcript_cn": "快看，蝴蝶飞过来啦！",
            }
        ],
        1,
        FIVE_CHARACTERS,
        None,
    )[0]
    assert page["character_ids"] == five_ids[:4]


def test_normalize_cover_keeps_requested_characters() -> None:
    cover = _normalize_cover(
        {
            "character_ids": ["george"],
            "visual_description": "乔治在草地上挥手",
            "image_prompt": "George waves on the grass",
        },
        [PEPPA, GEORGE],
        STYLE,
        "草地游戏",
    )

    assert set(cover) == {
        "character_ids",
        "visual_description",
        "image_prompt",
        "image",
        "status",
    }
    assert cover["character_ids"] == ["george"]
    assert cover["visual_description"] == "乔治在草地上挥手"
    assert cover["image"] == ""
    assert cover["status"] == {"image": "pending"}
    assert "ART STYLE / 画风:" in cover["image_prompt"]
    assert STYLE["prompt"] in cover["image_prompt"]
    assert "PAGE SCENE:\nGeorge waves on the grass" in cover["image_prompt"]
    assert f"角色乔治（{character_digest(GEORGE)}）" in cover["image_prompt"]
    assert "角色佩奇" not in cover["image_prompt"]
    assert "FIXED CONSTRAINTS:" in cover["image_prompt"]


def test_normalize_cover_falls_back_to_all_characters_up_to_four() -> None:
    cover = _normalize_cover({}, FIVE_CHARACTERS, None, "草地游戏")

    assert cover["character_ids"] == [
        character["id"] for character in FIVE_CHARACTERS[:4]
    ]
    assert "封面" in cover["visual_description"]
    assert "草地游戏" in cover["visual_description"]
    assert "PAGE SCENE:" in cover["image_prompt"]

    empty = _normalize_cover({}, [PEPPA, GEORGE], None, "")
    assert empty["character_ids"] == ["peppa", "george"]
    assert "我的绘本" in empty["visual_description"]


def _outline_result(payload: dict, theme: str = "草地游戏", characters=None) -> dict:
    class FakeChat:
        def complete(self, messages: list[dict]) -> str:
            return json.dumps(payload, ensure_ascii=False)

    return generate_outline(
        theme, 3, characters or [PEPPA, GEORGE], STYLE, FakeChat()
    )


def test_generate_outline_returns_titles_cover_and_pages() -> None:
    result = _outline_result(
        {
            "title_cn": "草地上的朋友",
            "title_en": "Friends on the Grass",
            "cover": {
                "character_ids": ["peppa", "george"],
                "visual_description": "佩奇和乔治在草地上追蝴蝶",
                "image_prompt": "Peppa and George chase a butterfly",
            },
            "pages": [V3_PAGE],
        }
    )

    assert set(result) == {
        "theme",
        "page_count",
        "characters",
        "title_cn",
        "title_en",
        "cover",
        "pages",
    }
    assert result["title_cn"] == "草地上的朋友"
    assert result["title_en"] == "Friends on the Grass"
    assert result["cover"]["character_ids"] == ["peppa", "george"]
    assert "PAGE SCENE:\nPeppa and George chase a butterfly" in result["cover"][
        "image_prompt"
    ]
    assert len(result["pages"]) == 3


def test_generate_outline_truncates_titles() -> None:
    long_cn = "一二三四五六七八九十一二三四五六七八"
    long_en = "A Very Long English Title That Goes On And On For Way Too Many Words"
    assert len(long_cn) > 10
    assert len(long_en) > 28

    result = _outline_result(
        {"title_cn": long_cn, "title_en": long_en, "pages": [V3_PAGE]}
    )

    assert result["title_cn"] == long_cn[:10]
    assert result["title_en"] == long_en[:28]


def test_generate_outline_falls_back_for_missing_titles_and_cover() -> None:
    result = _outline_result({"pages": [V3_PAGE]}, theme="森林冒险")

    assert result["title_cn"] == "森林冒险"
    assert result["title_en"] == "My Picture Book"
    assert result["cover"]["character_ids"] == ["peppa", "george"]
    assert result["cover"]["status"] == {"image": "pending"}

    blank = _outline_result({"pages": [V3_PAGE]}, theme="")
    assert blank["title_cn"] == "我的绘本"
