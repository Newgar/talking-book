"""shared/ 跨端契约测试。

依赖：pytest + jsonschema（引用解析使用 jsonschema 自带的 referencing 依赖）。
运行：python -m pytest shared/tests -q
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"
REPO_ROOT = Path(__file__).resolve().parents[2]
PEPPA_STYLE = REPO_ROOT / "templates" / "peppa-zoo" / "style.json"

SCHEMA_FILES = {
    "book": "book.schema.json",
    "template": "template.schema.json",
    "style": "style.schema.json",
}


def _load(filename: str) -> dict:
    return json.loads((SCHEMA_DIR / filename).read_text(encoding="utf-8"))


SCHEMAS = {key: _load(name) for key, name in SCHEMA_FILES.items()}


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry().with_resources(
        (
            schema["$id"],
            Resource.from_contents(schema, default_specification=DRAFT202012),
        )
        for schema in SCHEMAS.values()
    )


@pytest.fixture(scope="module")
def book_validator(registry: Registry) -> Draft202012Validator:
    return Draft202012Validator(SCHEMAS["book"], registry=registry)


@pytest.fixture(scope="module")
def style_validator(registry: Registry) -> Draft202012Validator:
    return Draft202012Validator(SCHEMAS["style"], registry=registry)


@pytest.fixture(scope="module")
def template_validator(registry: Registry) -> Draft202012Validator:
    return Draft202012Validator(SCHEMAS["template"], registry=registry)


def make_book(page_count: int = 3) -> dict:
    pages = [
        {
            "number": number,
            "character_ids": ["peppa"],
            "word_cn": "大象",
            "word_en": "Elephant",
            "visual_description": "佩奇在草地上向大象挥手",
            "image_prompt": "Peppa waving to an elephant, white background",
            "transcript_cn": "你好，大象！",
            "image": f"pages/{number:03d}.png",
            "audio": f"audio/{number:03d}.mp3",
            "status": {"script": "done", "image": "done", "audio": "pending"},
        }
        for number in range(1, page_count + 1)
    ]
    return {
        "schema_version": 4,
        "meta": {
            "id": "0f5c3f8e-1f2a-4c3d-9e4f-5a6b7c8d9e0f",
            "title_cn": "佩奇逛动物园",
            "title_en": "Peppa Visits the Zoo",
            "theme": "动物园的一天",
            "page_count": page_count,
            "template_id": "peppa-zoo",
            "template_version": 1,
            "style_id": "default",
            "art_style": {
                "id": "peppa-watercolor",
                "name": "佩奇水彩",
                "prompt": "soft watercolor picture book illustration, clean lines",
            },
            "created_at": "2026-11-02T10:00:00Z",
        },
        "style": json.loads(PEPPA_STYLE.read_text(encoding="utf-8")),
        "characters": [{"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"}],
        "cover": {
            "character_ids": ["peppa"],
            "visual_description": "佩奇在草地上挥手",
            "image_prompt": "Peppa waves on a meadow",
            "image": "",
            "status": {"image": "pending"},
        },
        "pages": pages,
    }


def make_template() -> dict:
    return {
        "id": "peppa-zoo",
        "name": "佩奇动物园",
        "version": 1,
        "sha256": "a" * 64,
        "page_template": "template_clean.docx",
        "cover_templates": ["template.docx"],
        "style_id": "default",
    }


def _error_paths(validator: Draft202012Validator, document: dict) -> list[list[str]]:
    return [[str(part) for part in error.absolute_path] for error in validator.iter_errors(document)]


def _error_messages(validator: Draft202012Validator, document: dict) -> list[str]:
    return [error.message for error in validator.iter_errors(document)]


# --- schema 自身合法性 -------------------------------------------------------


def test_all_schemas_are_valid_draft_2020_12() -> None:
    for key, schema in SCHEMAS.items():
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema", key
        Draft202012Validator.check_schema(schema)


# --- book --------------------------------------------------------------------


def test_valid_book_passes(book_validator: Draft202012Validator) -> None:
    book_validator.validate(make_book())


def test_missing_schema_version_fails(book_validator: Draft202012Validator) -> None:
    book = make_book()
    del book["schema_version"]
    messages = _error_messages(book_validator, book)
    assert any("schema_version" in message for message in messages)


def test_schema_version_must_be_4(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["schema_version"] = 3
    errors = _error_paths(book_validator, book)
    assert ["schema_version"] in errors


def test_missing_art_style_fails(book_validator: Draft202012Validator) -> None:
    book = make_book()
    del book["meta"]["art_style"]
    errors = _error_paths(book_validator, book)
    assert ["meta"] in errors


def test_meta_theme_passes(book_validator: Draft202012Validator) -> None:
    book = make_book()
    assert book["meta"]["theme"] == "动物园的一天"
    book_validator.validate(book)


def test_meta_theme_must_be_string(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["meta"]["theme"] = 123
    errors = _error_paths(book_validator, book)
    assert ["meta", "theme"] in errors


def test_meta_theme_500_chars_passes(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["meta"]["theme"] = "动" * 500
    book_validator.validate(book)


def test_meta_theme_too_long_fails(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["meta"]["theme"] = "动" * 501
    errors = _error_paths(book_validator, book)
    assert ["meta", "theme"] in errors


def test_meta_theme_is_optional(book_validator: Draft202012Validator) -> None:
    book = make_book()
    del book["meta"]["theme"]
    book_validator.validate(book)


def test_multi_character_page_passes(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["characters"].append({"id": "george", "name_cn": "乔治", "name_en": "George"})
    book["pages"][0]["character_ids"] = ["peppa", "george"]
    book_validator.validate(book)


def test_page_with_four_characters_passes(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["pages"][0]["character_ids"] = ["peppa", "george", "daddy", "mommy"]
    book_validator.validate(book)


@pytest.mark.parametrize(
    "character_ids",
    [[], ["peppa", "george", "daddy", "mommy", "grandpa"]],
)
def test_character_ids_count_out_of_range_fails(
    book_validator: Draft202012Validator, character_ids: list[str]
) -> None:
    book = make_book()
    book["pages"][0]["character_ids"] = character_ids
    errors = _error_paths(book_validator, book)
    assert ["pages", "0", "character_ids"] in errors


def test_legacy_animal_field_rejected(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["pages"][0]["animal_cn"] = "大象"
    errors = _error_paths(book_validator, book)
    assert ["pages", "0"] in errors


@pytest.mark.parametrize("field", ["word_cn", "word_en"])
def test_empty_word_fails(book_validator: Draft202012Validator, field: str) -> None:
    book = make_book()
    book["pages"][0][field] = ""
    errors = _error_paths(book_validator, book)
    assert ["pages", "0", field] in errors


@pytest.mark.parametrize(
    "bad_path",
    [
        "/etc/passwd",
        "C:/Users/Administrator/001.png",
        "C:\\Users\\Administrator\\001.png",
        "../../etc/passwd",
        "pages/../../secret.png",
        "\\\\server\\share\\001.png",
        "pages\\..\\..\\secret.png",
    ],
)
def test_absolute_or_traversal_image_rejected(
    book_validator: Draft202012Validator, bad_path: str
) -> None:
    book = make_book()
    book["pages"][0]["image"] = bad_path
    errors = _error_paths(book_validator, book)
    assert ["pages", "0", "image"] in errors


def test_absolute_audio_rejected(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["pages"][0]["audio"] = "/var/audio/001.mp3"
    assert not book_validator.is_valid(book)


@pytest.mark.parametrize("page_count", [2, 31])
def test_page_count_out_of_range_fails(
    book_validator: Draft202012Validator, page_count: int
) -> None:
    book = make_book()
    book["meta"]["page_count"] = page_count
    errors = _error_paths(book_validator, book)
    assert ["meta", "page_count"] in errors


def test_page_number_must_start_at_1(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["pages"][0]["number"] = 0
    assert not book_validator.is_valid(book)


def test_unrendered_asset_placeholders_allowed(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["pages"][0]["image"] = ""
    book["pages"][0]["audio"] = None
    book_validator.validate(book)


def test_character_name_en_is_optional(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["characters"][0]["name_en"] = ""
    book_validator.validate(book)

    book = make_book()
    del book["characters"][0]["name_en"]
    book_validator.validate(book)


# --- cover -------------------------------------------------------------------


def test_missing_cover_fails(book_validator: Draft202012Validator) -> None:
    book = make_book()
    del book["cover"]
    messages = _error_messages(book_validator, book)
    assert any("cover" in message for message in messages)


@pytest.mark.parametrize(
    "character_ids",
    [
        [],
        ["peppa", "george", "daddy", "mommy", "grandpa"],
        ["peppa", "peppa"],
    ],
)
def test_cover_character_ids_invalid_fails(
    book_validator: Draft202012Validator, character_ids: list[str]
) -> None:
    book = make_book()
    book["cover"]["character_ids"] = character_ids
    errors = _error_paths(book_validator, book)
    assert ["cover", "character_ids"] in errors


def test_cover_with_four_characters_passes(book_validator: Draft202012Validator) -> None:
    book = make_book()
    book["cover"]["character_ids"] = ["peppa", "george", "daddy", "mommy"]
    book_validator.validate(book)


@pytest.mark.parametrize("field", ["transcript_cn", "audio"])
def test_cover_rejects_page_only_fields(
    book_validator: Draft202012Validator, field: str
) -> None:
    book = make_book()
    book["cover"][field] = "你好，大象！" if field == "transcript_cn" else "audio/000.mp3"
    errors = _error_paths(book_validator, book)
    assert ["cover"] in errors


def test_cover_status_requires_image(book_validator: Draft202012Validator) -> None:
    book = make_book()
    del book["cover"]["status"]["image"]
    errors = _error_paths(book_validator, book)
    assert ["cover", "status"] in errors


# --- style -------------------------------------------------------------------


def test_peppa_zoo_style_is_valid(style_validator: Draft202012Validator) -> None:
    style = json.loads(PEPPA_STYLE.read_text(encoding="utf-8"))
    style_validator.validate(style)


def test_style_requires_letter_spacing_and_line_spacing(
    style_validator: Draft202012Validator,
) -> None:
    style = copy.deepcopy(json.loads(PEPPA_STYLE.read_text(encoding="utf-8")))
    del style["page"]["en"]["letter_spacing_pt"]
    assert not style_validator.is_valid(style)

    style = copy.deepcopy(json.loads(PEPPA_STYLE.read_text(encoding="utf-8")))
    del style["cover"]["cn"]["line_spacing"]
    assert not style_validator.is_valid(style)


def test_style_rejects_unknown_top_level_key(style_validator: Draft202012Validator) -> None:
    style = json.loads(PEPPA_STYLE.read_text(encoding="utf-8"))
    style["header"] = {}
    assert not style_validator.is_valid(style)


# --- template ----------------------------------------------------------------


def test_valid_template_passes(template_validator: Draft202012Validator) -> None:
    template_validator.validate(make_template())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sha256", "not-a-sha256"),
        ("version", 0),
        ("page_template", "../escape.docx"),
        ("cover_templates", []),
    ],
)
def test_invalid_template_rejected(
    template_validator: Draft202012Validator, field: str, value: object
) -> None:
    template = make_template()
    template[field] = value
    assert not template_validator.is_valid(template)
