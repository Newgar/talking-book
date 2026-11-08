"""数据契约与请求模型。

`book.json` 的唯一事实来源是 `shared/schema/book.schema.json`：
这里用 pydantic 校验 API 入参，用 jsonschema 校验落盘/导出的整本书。
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field
from referencing import Registry, Resource

from .errors import ValidationError

TaskStatus = Literal["pending", "running", "done", "failed"]

PROGRAM_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = PROGRAM_ROOT / "shared" / "schema"

SLUG_PATTERN = r"^[a-z0-9][a-z0-9-]*$"

DEFAULT_STYLE: dict[str, Any] = {
    "border": {"color": None, "dash": "sysDot", "width_pt": 6.0},
    "page": {
        "en": {
            "family": "Ranchers",
            "size_pt": 36.0,
            "color": None,
            "letter_spacing_pt": None,
            "line_spacing": None,
        },
        "cn": {
            "family": "纳挼崩音黑",
            "size_pt": 24.0,
            "color": None,
            "letter_spacing_pt": None,
            "line_spacing": None,
        },
    },
    "cover": {
        "en": {
            "family": "Ranchers",
            "size_pt": 26.0,
            "color": None,
            "letter_spacing_pt": None,
            "line_spacing": None,
        },
        "cn": {
            "family": "纳挼崩音黑",
            "size_pt": 26.0,
            "color": None,
            "letter_spacing_pt": None,
            "line_spacing": None,
        },
    },
}

DEFAULT_ART_STYLE: dict[str, Any] = {
    "id": "3d",
    "name": "3D",
    "prompt": "3D cartoon character, soft shading, clean render",
}


# --------------------------------------------------------------------------- pydantic


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CharacterProfileIn(ApiModel):
    name_cn: str = Field(min_length=1, max_length=100)
    species_type: str = Field(default="other", max_length=20)
    species_name: str = Field(default="", max_length=100)
    gender: str = Field(default="unspecified", max_length=20)
    age_group: str = Field(default="unspecified", max_length=20)
    personality: str = Field(default="", max_length=2000)
    appearance: str = Field(default="", max_length=2000)
    voice_style: str | None = Field(default=None, max_length=500)


class CharacterIn(CharacterProfileIn):
    id: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)
    name_en: str = Field(default="", max_length=100)
    origin_type: str | None = Field(default=None, max_length=20)
    art_style: str | None = Field(default=None, max_length=64)
    voice_preset: str | None = Field(default=None, max_length=100)
    voice_id: str | None = Field(default=None, max_length=100)
    voice_prompt: str | None = Field(default=None, max_length=500)
    voice_preview: str | None = Field(default=None, max_length=260)
    voice_seed: int | None = Field(default=None, ge=0, le=65535)
    avatar: str = Field(default="", max_length=260)
    ref_images: list[str] | None = Field(default=None, max_length=30)
    draft_image: str | None = Field(default=None, max_length=260)


class CharacterUpdate(ApiModel):
    name_cn: str | None = Field(default=None, min_length=1, max_length=100)
    name_en: str | None = Field(default=None, max_length=100)
    species_type: str | None = Field(default=None, max_length=20)
    species_name: str | None = Field(default=None, max_length=100)
    gender: str | None = Field(default=None, max_length=20)
    age_group: str | None = Field(default=None, max_length=20)
    personality: str | None = Field(default=None, max_length=2000)
    appearance: str | None = Field(default=None, max_length=2000)
    voice_style: str | None = Field(default=None, max_length=500)
    art_style: str | None = Field(default=None, max_length=64)
    voice_id: str | None = Field(default=None, max_length=100)
    voice_preset: str | None = Field(default=None, max_length=100)
    ref_images: list[str] | None = Field(default=None, max_length=30)
    draft_image: str | None = Field(default=None, max_length=260)


class CharacterPreviewIn(CharacterProfileIn):
    origin_type: str = Field(default="original", max_length=20)
    art_style: str | None = Field(default=None, max_length=64)
    ref_image_path: str | None = Field(default=None, max_length=500)
    ref_image: str | None = Field(default=None, max_length=2_000_000)


class VoicePreviewIn(ApiModel):
    character: CharacterProfileIn
    ref_audio_b64: str | None = Field(default=None, max_length=30_000_000)


class VoiceRerollIn(ApiModel):
    voice_key: str = Field(min_length=1, max_length=100)
    seed: int | None = Field(default=None, ge=0, le=65535)


class ArtStyleIn(ApiModel):
    id: str = Field(pattern=SLUG_PATTERN, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    prompt: str = Field(default="", max_length=1000)


class ProjectCreate(ApiModel):
    title_cn: str = Field(default="", max_length=200)
    title_en: str = Field(default="", max_length=200)
    theme: str = Field(default="", max_length=500)
    page_count: int = Field(default=20, ge=3, le=30)
    template_id: str = Field(default="peppa-zoo", pattern=SLUG_PATTERN, max_length=64)
    template_version: int = Field(default=1, ge=1)
    style_id: str = Field(default="default", pattern=SLUG_PATTERN, max_length=64)
    art_style: ArtStyleIn | None = None
    characters: list[CharacterIn] | None = None


class ProjectUpdate(ApiModel):
    title_cn: str | None = Field(default=None, max_length=200)
    title_en: str | None = Field(default=None, max_length=200)
    page_count: int | None = Field(default=None, ge=3, le=30)
    template_id: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)
    template_version: int | None = Field(default=None, ge=1)
    style_id: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)


class StatusPatch(ApiModel):
    script: TaskStatus | None = None
    image: TaskStatus | None = None
    audio: TaskStatus | None = None


class PageUpdate(ApiModel):
    character_ids: list[str] | None = Field(default=None, max_length=4)
    word_cn: str | None = Field(default=None, max_length=100)
    word_en: str | None = Field(default=None, max_length=100)
    visual_description: str | None = Field(default=None, max_length=2000)
    image_prompt: str | None = Field(default=None, max_length=4000)
    transcript_cn: str | None = Field(default=None, max_length=1000)
    image: str | None = Field(default=None, max_length=260)
    audio: str | None = Field(default=None, max_length=260)
    status: StatusPatch | None = None


class CoverUpdate(ApiModel):
    title_cn: str | None = Field(default=None, max_length=200)
    title_en: str | None = Field(default=None, max_length=200)
    character_ids: list[str] | None = None
    visual_description: str | None = Field(default=None, max_length=2000)
    image_prompt: str | None = Field(default=None, max_length=4000)
    image: str | None = None
    status: dict | None = None


class PageRegenerateIn(ApiModel):
    mode: Literal["specified", "random"] = "random"
    word_cn: str | None = Field(default=None, max_length=100)


class PageVisualIn(ApiModel):
    """重画插图前准备画面：留空表示由云端生成新描述，填写则作为自定义描述。"""

    visual_description: str | None = Field(default=None, max_length=2000)


class ExportRequest(ApiModel):
    template_id: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)


class TaskCreate(ApiModel):
    type: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


class OutlineGenerateRequest(ApiModel):
    theme: str = Field(min_length=1, max_length=500)
    page_count: int = Field(ge=3, le=30)
    character_ids: list[str] | None = Field(default=None, max_length=10)
    style: dict[str, Any] | None = None


class GenerationRequest(ApiModel):
    # 保留 Any 以便对非法页码（含 ../）统一返回中文 400，而不是框架级 422。
    numbers: list[Any] | None = Field(default=None, max_length=30)
    include_cover: bool = False


class SettingsUpdate(ApiModel):
    cloud_base_url: str | None = Field(default=None, max_length=500)
    concurrency: int | None = Field(default=None, ge=1, le=16)
    default_template: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)


# --------------------------------------------------------------------------- schema


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


@lru_cache(maxsize=1)
def book_validator() -> Draft202012Validator:
    book = _read_json(SCHEMA_DIR / "book.schema.json")
    style = _read_json(SCHEMA_DIR / "style.schema.json")
    registry = Registry().with_resources(
        [
            (
                "https://schemas.diandushu.local/book.schema.json",
                Resource.from_contents(book),
            ),
            (
                "https://schemas.diandushu.local/style.schema.json",
                Resource.from_contents(style),
            ),
            ("style.schema.json", Resource.from_contents(style)),
        ]
    )
    return Draft202012Validator(book, registry=registry)


def validate_book(book: dict[str, Any]) -> dict[str, Any]:
    """校验整本 book.json（schema + 应用层页数/编号/角色一致性）。"""
    errors = sorted(book_validator().iter_errors(book), key=lambda item: list(item.path))
    if errors:
        first = errors[0]
        where = "/".join(str(part) for part in first.path) or "根节点"
        raise ValidationError(f"book.json 不符合契约（{where}）：{first.message}")

    meta = book["meta"]
    pages = book["pages"]
    if len(pages) != meta["page_count"]:
        raise ValidationError(
            f"页数不一致：meta.page_count={meta['page_count']}，实际 {len(pages)} 页"
        )
    for index, page in enumerate(pages, start=1):
        if page["number"] != index:
            raise ValidationError(f"页码必须从 1 连续递增，第 {index} 页写成了 {page['number']}")
    character_ids = {item["id"] for item in book["characters"]}
    unknown = sorted(
        {cid for page in pages for cid in page.get("character_ids", [])} - character_ids
    )
    if unknown:
        raise ValidationError(f"页面引用了不存在的角色：{', '.join(unknown)}")

    cover_ids = (book.get("cover") or {}).get("character_ids") or []
    if not cover_ids:
        raise ValidationError("封面至少需要 1 个角色")
    unknown_cover = sorted(set(cover_ids) - character_ids)
    if unknown_cover:
        raise ValidationError(f"封面引用了不存在的角色：{', '.join(unknown_cover)}")
    return book


# --------------------------------------------------------------------------- helpers


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def slugify(value: str, fallback: str = "character") -> str:
    text = (value or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = text[:64].strip("-")
    return text or fallback


def default_characters() -> list[dict[str, str]]:
    return [{"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"}]


def default_style() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_STYLE)


def default_art_style() -> dict[str, Any]:
    return copy.deepcopy(DEFAULT_ART_STYLE)


def normalize_art_style(value: Any) -> dict[str, Any]:
    """合并到默认画风，保证 id/name/prompt 都符合 schema。"""
    result = default_art_style()
    if isinstance(value, dict):
        for key in ("id", "name", "prompt"):
            raw = value.get(key)
            if raw is None:
                continue
            text = str(raw).strip()
            if text:
                result[key] = text
    return result


def new_page(number: int, character_ids: list[str] | str) -> dict[str, Any]:
    ids = [character_ids] if isinstance(character_ids, str) else list(character_ids)
    ids = [str(item).strip() for item in ids if str(item).strip()][:4]
    if not ids:
        raise ValidationError("页面至少需要 1 个角色")
    return {
        "number": number,
        "character_ids": ids,
        "word_cn": "待填写",
        "word_en": "TBD",
        "visual_description": "",
        "image_prompt": "",
        "transcript_cn": "",
        "image": "",
        "audio": "",
        "status": {"script": "pending", "image": "pending", "audio": "pending"},
    }


def build_book(
    *,
    project_id: str,
    title_cn: str,
    title_en: str,
    theme: str = "",
    page_count: int,
    template_id: str,
    template_version: int,
    style_id: str,
    style: dict[str, Any] | None = None,
    characters: list[dict[str, str]] | None = None,
    art_style: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not 3 <= int(page_count) <= 30:
        raise ValidationError("页数必须在 3–30 之间")
    people = [dict(item) for item in (characters or default_characters())]
    if not people:
        people = default_characters()
    character_id = people[0]["id"]
    cover_ids = [str(item["id"]) for item in people if item.get("id")][:4]
    book = {
        "schema_version": 4,
        "meta": {
            "id": project_id,
            "title_cn": title_cn,
            "title_en": title_en,
            "theme": (theme or "").strip()[:500],
            "page_count": int(page_count),
            "template_id": template_id,
            "template_version": int(template_version),
            "style_id": style_id,
            "art_style": normalize_art_style(art_style),
            "created_at": now_iso(),
        },
        "style": copy.deepcopy(style or default_style()),
        "characters": people,
        "cover": {
            "character_ids": cover_ids,
            "visual_description": "",
            "image_prompt": "",
            "image": "",
            "status": {"image": "pending"},
        },
        "pages": [
            new_page(number, [character_id]) for number in range(1, int(page_count) + 1)
        ],
    }
    return validate_book(book)


def split_title(title: str) -> tuple[str, str]:
    text = (title or "").strip()
    match = re.match(r"^(.*?)[（(]([^()（）]*)[）)]\s*$", text)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    return text, ""


def _parse_character(raw: Any, existing: list[dict[str, str]]) -> dict[str, str]:
    """把 v1 的 `佩奇 (Peppa)` / `peppa` 解析成角色对象。"""
    if isinstance(raw, dict):
        name_cn = str(raw.get("name_cn") or raw.get("name") or "").strip()
        name_en = str(raw.get("name_en") or "").strip()
        raw_id = raw.get("id") or raw.get("character_id")
    else:
        text = str(raw or "").strip()
        name_cn, name_en, raw_id = "", "", None
        match = re.match(r"^(.*?)[（(]([^()（）]*)[）)]\s*$", text)
        if match:
            name_cn, name_en = match.group(1).strip(), match.group(2).strip()
        elif text:
            if re.fullmatch(r"[A-Za-z0-9._ -]+", text):
                name_en = text
            else:
                name_cn = text

    if raw_id:
        candidate = slugify(str(raw_id), fallback="")
        if candidate and re.fullmatch(SLUG_PATTERN, candidate):
            character_id = candidate
        else:
            character_id = slugify(name_en or name_cn)
    else:
        character_id = slugify(name_en or name_cn)

    if not name_cn:
        name_cn = name_en or character_id
    if not name_en:
        name_en = name_cn

    for person in existing:
        if person["id"] == character_id:
            return person

    person = {
        "id": character_id,
        "name_cn": name_cn[:100],
        "name_en": name_en[:100],
    }
    existing.append(person)
    return person


def _status(value: str) -> TaskStatus:
    return value if value in {"pending", "running", "done", "failed"} else "pending"  # type: ignore[return-value]


def _fill_theme(meta: dict[str, Any]) -> None:
    """补齐 meta.theme：已有非空主题保持原样，否则回退 book 标题。"""
    theme = meta.get("theme")
    if isinstance(theme, str) and theme.strip():
        meta["theme"] = theme.strip()[:500]
        return
    for key in ("title_cn", "title_en"):
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            meta["theme"] = value.strip()[:500]
            return
    meta["theme"] = ""


def migrate_v2_to_v3(book: dict[str, Any]) -> dict[str, Any]:
    """把旧书迁移到 v4：v2→v3 的字段升级 + v3→v4 的封面补全。

    函数名保留以兼容外部调用；迁移在内存中完成，调用方（store.save_book）
    决定是否落盘。已经是 v4 的书只在缺封面时补齐，保证幂等。
    """
    if not isinstance(book, dict):
        return book
    try:
        version = int(book.get("schema_version") or 0)
    except (TypeError, ValueError):
        version = 0

    meta = book.get("meta")
    if not isinstance(meta, dict):
        meta = {}
        book["meta"] = meta
    # theme/art_style 属于同一 schema 版本内的补全，旧版本也要补。
    _fill_theme(meta)
    meta["art_style"] = normalize_art_style(meta.get("art_style"))

    characters = book.get("characters") if isinstance(book.get("characters"), list) else []
    first = characters[0] if characters and isinstance(characters[0], dict) else {}
    fallback_id = str(first.get("id") or "peppa")

    if version < 3:
        character_name_cn: set[str] = set()
        character_name_en: set[str] = set()
        for person in characters:
            if not isinstance(person, dict):
                continue
            name_cn = str(person.get("name_cn") or "").strip()
            name_en = str(person.get("name_en") or "").strip()
            if name_cn:
                character_name_cn.add(name_cn)
            if name_en:
                character_name_en.add(name_en)

        pages = book.get("pages") if isinstance(book.get("pages"), list) else []
        for page in pages:
            if not isinstance(page, dict):
                continue
            raw_ids = page.get("character_ids")
            if isinstance(raw_ids, list) and raw_ids:
                character_ids = [str(item) for item in raw_ids if str(item).strip()]
            else:
                character_ids = [str(page.get("character_id") or fallback_id)]
            page["character_ids"] = character_ids[:4] or [fallback_id]

            word_cn = str(page.get("word_cn") or page.get("animal_cn") or "").strip()
            word_en = str(page.get("word_en") or page.get("animal_en") or "").strip()
            # 旧书里 animal_cn/animal_en 常被误填成角色名，不能当成单词迁过去。
            if word_cn in character_name_cn:
                word_cn = ""
            if word_en in character_name_en:
                word_en = ""
            page["word_cn"] = word_cn[:100] or "待填写"
            page["word_en"] = word_en[:100] or "TBD"

            for legacy in ("character_id", "animal_cn", "animal_en", "transcript_en"):
                page.pop(legacy, None)

    # v4 起每页最多 4 个角色：旧 v3/v4 书统一截断。
    pages = book.get("pages") if isinstance(book.get("pages"), list) else []
    for page in pages:
        if not isinstance(page, dict):
            continue
        raw_ids = page.get("character_ids")
        if isinstance(raw_ids, list):
            page["character_ids"] = [str(item).strip() for item in raw_ids if str(item).strip()][:4]

    # v2 及更早版本没有封面对象；即使残留 cover 也按全书角色重新生成。
    if version < 3:
        book.pop("cover", None)

    # v3→v4：补封面；已是 v4 但缺封面时同样补齐。
    all_ids = [
        str(person.get("id"))
        for person in characters
        if isinstance(person, dict) and person.get("id")
    ][:4]
    cover = book.get("cover")
    if not isinstance(cover, dict):
        cover = {}
        book["cover"] = cover
    raw_cover_ids = cover.get("character_ids")
    cover_ids = (
        [str(item).strip() for item in raw_cover_ids if str(item).strip()]
        if isinstance(raw_cover_ids, list)
        else []
    )
    cover["character_ids"] = cover_ids[:4] or all_ids
    cover.setdefault("visual_description", "")
    cover.setdefault("image_prompt", "")
    cover.setdefault("image", "")
    status = cover.get("status")
    if not isinstance(status, dict):
        status = {}
        cover["status"] = status
    status.setdefault("image", "pending")

    book["schema_version"] = 4
    return book


def migrate_v1(book: dict[str, Any], content: dict[str, Any]) -> dict[str, Any]:
    """把 M0 的 content.json（book_project + pages）迁移为 schema v2。"""
    project = content.get("book_project") if isinstance(content, dict) else None
    if project is None:
        project = content
    if not isinstance(project, dict):
        raise ValidationError("旧 content.json 结构不正确：缺少 book_project")

    raw_pages = project.get("pages") or []
    if not isinstance(raw_pages, list) or not raw_pages:
        raise ValidationError("旧 content.json 里没有任何页面")
    if not 3 <= len(raw_pages) <= 30:
        raise ValidationError(f"旧项目页数为 {len(raw_pages)}，迁移后必须在 3–30 页之间")

    def sort_key(item: Any) -> float:
        try:
            return float(item.get("page_number") or item.get("number") or 0)
        except (TypeError, ValueError):
            return 0.0

    ordered = sorted((item for item in raw_pages if isinstance(item, dict)), key=sort_key)
    if len(ordered) != len(raw_pages):
        raise ValidationError("旧 content.json 的 pages 里存在非对象条目")

    existing = [dict(item) for item in (book.get("characters") or [])]
    if not existing:
        existing = default_characters()
    character_id = existing[0]["id"]

    pages: list[dict[str, Any]] = []
    for index, raw in enumerate(ordered, start=1):
        raw_character = (
            raw.get("character_id")
            or raw.get("character")
            or raw.get("角色")
            or character_id
        )
        person = _parse_character(raw_character, existing)

        transcript_cn = str(
            raw.get("transcript_cn")
            or raw.get("point_reading_script")
            or raw.get("script_cn")
            or ""
        )
        transcript_en = str(raw.get("transcript_en") or raw.get("script_en") or "")
        image = str(raw.get("image") or "")
        audio = str(raw.get("audio") or "")

        pages.append(
            {
                "number": index,
                "character_id": person["id"],
                "animal_cn": str(raw.get("animal_cn") or ""),
                "animal_en": str(raw.get("animal_en") or ""),
                "visual_description": str(raw.get("visual_description") or ""),
                "image_prompt": str(raw.get("image_prompt") or ""),
                "transcript_cn": transcript_cn,
                "transcript_en": transcript_en,
                "image": image,
                "audio": audio,
                "status": {
                    "script": "done" if (transcript_cn or transcript_en) else "pending",
                    "image": _status(raw.get("status", {}).get("image", "pending"))
                    if isinstance(raw.get("status"), dict)
                    else ("done" if image else "pending"),
                    "audio": _status(raw.get("status", {}).get("audio", "pending"))
                    if isinstance(raw.get("status"), dict)
                    else ("done" if audio else "pending"),
                },
            }
        )

    title_cn, title_en = split_title(str(project.get("title") or ""))
    title_cn = str(project.get("title_cn") or title_cn)
    title_en = str(project.get("title_en") or title_en)

    book["meta"]["title_cn"] = title_cn[:200]
    book["meta"]["title_en"] = title_en[:200]
    book["meta"]["page_count"] = len(pages)
    book["characters"] = existing
    book["pages"] = pages
    book["schema_version"] = 2
    # 这里仍产出 v2 结构，由 store.save_book 统一走 v2→v3 迁移与校验。
    return book


def project_id() -> str:
    return str(uuid.uuid4())
