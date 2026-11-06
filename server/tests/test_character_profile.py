"""角色资料：统一描述、生图锚点、大纲透传。"""

from __future__ import annotations

from app.character_profile import character_digest, normalize_profile
from app.orchestrator.outline import normalize_characters
from app.orchestrator.prompt import rebuild_prompt

PROFILE = {
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "female",
    "age_group": "child",
    "personality": "爱笑、喜欢跳泥坑",
    "appearance": "穿红色连衣裙，粉色主色",
    "voice_style": "音调偏高、语速偏快",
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


def test_rebuild_prompt_uses_character_digest() -> None:
    prompt = rebuild_prompt(
        {"image_prompt": "佩奇在草地上"},
        None,
        {"name_cn": "佩奇", **PROFILE},
    )
    assert "佩奇" in prompt
    assert "人形动物·猪" in prompt
    assert "穿红色连衣裙" in prompt
    assert "保持前后一致" in prompt
