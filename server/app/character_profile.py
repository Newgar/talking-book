"""角色资料的枚举、标签与统一描述。"""

from __future__ import annotations

from typing import Any

SPECIES_TYPES = ("human", "humanoid_animal", "animal", "fantasy", "other")
GENDERS = ("female", "male", "neutral", "unspecified")
AGE_GROUPS = ("child", "teen", "young_adult", "middle_aged", "elderly", "unspecified")

SPECIES_LABELS = {
    "human": "人类",
    "humanoid_animal": "人形动物",
    "animal": "动物",
    "fantasy": "奇幻角色",
    "other": "其他角色",
}
GENDER_LABELS = {
    "female": "女性",
    "male": "男性",
    "neutral": "中性",
    "unspecified": "性别不确定",
}
AGE_LABELS = {
    "child": "儿童",
    "teen": "青少年",
    "young_adult": "青年",
    "middle_aged": "中年",
    "elderly": "老年",
    "unspecified": "年龄不确定",
}


def _text(value: Any, limit: int = 0) -> str:
    text = "" if value is None else str(value).strip()
    return text[:limit] if limit and len(text) > limit else text


def normalize_profile(data: dict[str, Any] | None) -> dict[str, Any]:
    """把角色资料收敛到合法枚举与长度，缺失项给默认值。"""
    source = data if isinstance(data, dict) else {}
    species = _text(source.get("species_type"))
    if species not in SPECIES_TYPES:
        species = "other"
    gender = _text(source.get("gender"))
    if gender not in GENDERS:
        gender = "unspecified"
    age = _text(source.get("age_group"))
    if age not in AGE_GROUPS:
        age = "unspecified"
    return {
        "species_type": species,
        "species_name": _text(source.get("species_name"), 100),
        "gender": gender,
        "age_group": age,
        "personality": _text(source.get("personality"), 2000),
        "appearance": _text(source.get("appearance"), 2000),
        "voice_style": _text(source.get("voice_style"), 500) or None,
    }


def character_digest(character: dict[str, Any] | None) -> str:
    """拼一段稳定的外形锚点，用于生图提示词。"""
    profile = normalize_profile(character)
    parts: list[str] = []
    species = profile["species_type"]
    species_name = profile["species_name"]
    if species == "human":
        parts.append("人类")
    else:
        label = SPECIES_LABELS.get(species, "其他角色")
        parts.append(f"{label}·{species_name}" if species_name else label)
    gender = profile["gender"]
    if gender != "unspecified":
        parts.append(GENDER_LABELS[gender])
    age = profile["age_group"]
    if age != "unspecified":
        parts.append(AGE_LABELS[age])
    if profile["appearance"]:
        parts.append(profile["appearance"])
    return "，".join(parts)


def describe_for_voice(character: dict[str, Any] | None) -> str:
    """给文本模型的角色资料，用于生成音色描述。"""
    profile = normalize_profile(character)
    name = _text((character or {}).get("name_cn") if isinstance(character, dict) else "")
    species = profile["species_type"]
    species_text = (
        f"{SPECIES_LABELS.get(species, '其他角色')}"
        f"{'·' + profile['species_name'] if profile['species_name'] else ''}"
    )
    lines = [
        f"名字：{name or '未命名'}",
        f"角色类型：{species_text}",
        f"性别：{GENDER_LABELS[profile['gender']]}",
        f"年龄：{AGE_LABELS[profile['age_group']]}",
        f"外形：{profile['appearance'] or '未填写'}",
        f"性格：{profile['personality'] or '未填写'}",
    ]
    if profile["voice_style"]:
        lines.append(f"音色补充：{profile['voice_style']}")
    return "\n".join(lines)
