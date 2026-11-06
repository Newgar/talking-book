"""角色资料的枚举、校验与生图短语。"""

from __future__ import annotations

from typing import Any

from ..errors import ValidationError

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


def validate_profile(data: dict[str, Any] | None) -> dict[str, Any]:
    """校验必填与枚举；返回收敛后的资料。"""
    source = data if isinstance(data, dict) else {}
    if not _text(source.get("name_cn")):
        raise ValidationError("角色中文名不能为空")

    species = _text(source.get("species_type"))
    if species not in SPECIES_TYPES:
        raise ValidationError("角色类型不合法")
    species_name = _text(source.get("species_name"), 100)
    if species != "human" and not species_name:
        raise ValidationError("非人类角色需要填写具体物种")

    gender = _text(source.get("gender")) or "unspecified"
    if gender not in GENDERS:
        raise ValidationError("性别不合法")
    age = _text(source.get("age_group")) or "unspecified"
    if age not in AGE_GROUPS:
        raise ValidationError("年龄段不合法")

    personality = _text(source.get("personality"), 2000)
    if not personality:
        raise ValidationError("角色性格/特点不能为空")
    appearance = _text(source.get("appearance"), 2000)
    if not appearance:
        raise ValidationError("角色外形描述不能为空")

    return {
        "species_type": species,
        "species_name": species_name,
        "gender": gender,
        "age_group": age,
        "personality": personality,
        "appearance": appearance,
        "voice_style": _text(source.get("voice_style"), 500) or None,
    }


def image_phrases(profile: dict[str, Any]) -> list[str]:
    """把资料拆成生图提示词短语。"""
    data = normalize_profile(profile)
    parts: list[str] = []
    species = data["species_type"]
    if species == "human":
        parts.append("人类")
    else:
        label = SPECIES_LABELS.get(species, "其他角色")
        parts.append(
            f"{label}·{data['species_name']}" if data["species_name"] else label
        )
    if data["gender"] != "unspecified":
        parts.append(GENDER_LABELS[data["gender"]])
    if data["age_group"] != "unspecified":
        parts.append(AGE_LABELS[data["age_group"]])
    if data["appearance"]:
        parts.append(data["appearance"])
    if data["personality"]:
        parts.append(data["personality"])
    return parts
