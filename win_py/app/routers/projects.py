from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Request

from .. import models
from ..errors import NotFoundError, ValidationError
from ..services.cloud import CloudClient, read_session
from ..services.store import read_json

router = APIRouter(prefix="/projects", tags=["projects"])


def _store(request: Request):
    return request.app.state.projects


def _cloud_client(request: Request):
    factory = getattr(request.app.state, "cloud_client_factory", None)
    if factory is not None:
        return factory() if callable(factory) else factory
    settings = request.app.state.settings.get()
    session = read_session(request.app.state.data_dir)
    return CloudClient(
        settings["cloud_base_url"],
        token=session.get("token") or "",
        data_dir=request.app.state.data_dir,
    )


def _close(client: Any) -> None:
    try:
        client.close()
    except Exception:  # noqa: BLE001 - 关闭失败不影响业务结果
        pass


def _page_or_404(book: dict[str, Any], number: int) -> dict[str, Any]:
    pages = book.get("pages") or []
    if not 1 <= number <= len(pages):
        raise NotFoundError(f"第 {number} 页不存在")
    return pages[number - 1]


def _current_page(page: dict[str, Any]) -> dict[str, Any]:
    return {
        "number": page.get("number"),
        "character_ids": list(page.get("character_ids") or []),
        "word_cn": page.get("word_cn", ""),
        "word_en": page.get("word_en", ""),
        "visual_description": page.get("visual_description", ""),
        "image_prompt": page.get("image_prompt", ""),
        "transcript_cn": page.get("transcript_cn", ""),
    }


def _characters_for_ids(
    request: Request, book: dict[str, Any], character_ids: list[Any]
) -> list[dict[str, Any]]:
    """优先取角色库完整资料；缺失时退回书里保存的最小字段。"""
    by_id = {
        str(item.get("id")): item
        for item in book.get("characters") or []
        if isinstance(item, dict)
    }
    result: list[dict[str, Any]] = []
    for raw_id in character_ids or []:
        cid = str(raw_id)
        try:
            result.append(request.app.state.characters.get(cid))
        except NotFoundError:
            person = by_id.get(cid) or {}
            result.append(
                {
                    "id": cid,
                    "name_cn": person.get("name_cn") or cid,
                    "name_en": person.get("name_en", ""),
                }
            )
    return result


def _page_characters(
    request: Request, book: dict[str, Any], page: dict[str, Any]
) -> list[dict[str, Any]]:
    return _characters_for_ids(request, book, list(page.get("character_ids") or []))


def _characters(payload: models.ProjectCreate) -> list[dict[str, str]] | None:
    if not payload.characters:
        return None
    items: list[dict[str, str]] = []
    used: set[str] = set()
    for person in payload.characters:
        cid = person.id or models.slugify(person.name_en, fallback="")
        if not cid or not re.fullmatch(models.SLUG_PATTERN, cid):
            raise ValidationError("角色 ID 只能包含小写字母、数字和连字符")
        if cid in used:
            raise ValidationError(f"角色 ID 重复：{cid}")
        used.add(cid)
        items.append({"id": cid, "name_cn": person.name_cn, "name_en": person.name_en})
    return items


@router.get("")
def list_projects(request: Request) -> list[dict[str, Any]]:
    return _store(request).list_projects()


@router.post("", status_code=201)
def create_project(payload: models.ProjectCreate, request: Request) -> dict[str, Any]:
    return _store(request).create_project(
        title_cn=payload.title_cn,
        title_en=payload.title_en,
        theme=payload.theme,
        page_count=payload.page_count,
        template_id=payload.template_id,
        template_version=payload.template_version,
        style_id=payload.style_id,
        characters=_characters(payload),
        art_style=payload.art_style.model_dump() if payload.art_style else None,
    )


@router.get("/{project_id}")
def get_project(project_id: str, request: Request) -> dict[str, Any]:
    return _store(request).get_project(project_id)


@router.put("/{project_id}")
def update_project(
    project_id: str,
    payload: models.ProjectUpdate,
    request: Request,
) -> dict[str, Any]:
    patch = payload.model_dump(exclude_unset=True)
    return _store(request).update_project(project_id, patch)


@router.delete("/{project_id}")
def delete_project(project_id: str, request: Request) -> dict[str, bool]:
    _store(request).delete_project(project_id)
    return {"ok": True}


@router.put("/{project_id}/cover")
def update_cover(
    project_id: str,
    payload: models.CoverUpdate,
    request: Request,
) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    title_cn = data.pop("title_cn", None)
    title_en = data.pop("title_en", None)
    return _store(request).update_cover(
        project_id,
        data,
        title_cn=title_cn,
        title_en=title_en,
    )


@router.post("/{project_id}/cover/prompt")
def rebuild_cover_prompt(project_id: str, request: Request) -> dict[str, Any]:
    store = _store(request)
    book = store.get_project(project_id)
    cover = book.get("cover") or {}
    meta = book.get("meta") or {}
    character_ids = list(cover.get("character_ids") or [])

    cloud_payload = {
        "mode": "prompt",
        "current": {
            "character_ids": character_ids,
            "visual_description": cover.get("visual_description", ""),
            "word_cn": "",
            "word_en": "",
            "transcript_cn": "",
        },
        "characters": _characters_for_ids(request, book, character_ids),
        "style": meta.get("art_style"),
    }

    client = _cloud_client(request)
    try:
        result = client.page(cloud_payload)
    finally:
        _close(client)

    image_prompt = result.get("image_prompt") if isinstance(result, dict) else None
    if not isinstance(image_prompt, str) or not image_prompt.strip():
        raise ValidationError("云端没有返回有效的封面生图提示词")
    return store.update_cover(project_id, {"image_prompt": image_prompt})


@router.put("/{project_id}/pages/{number}")
def update_page(
    project_id: str,
    number: int,
    payload: models.PageUpdate,
    request: Request,
) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    for key, value in payload.model_dump(exclude_unset=True).items():
        if key == "status":
            if value is None:
                continue
            patch["status"] = {k: v for k, v in dict(value).items() if v is not None}
        else:
            patch[key] = value
    return _store(request).update_page(project_id, number, patch)


def _existing_words(book: dict[str, Any], number: int) -> list[str]:
    """汇总其它页已用的中文单词，供云端 random 模式避免重复。"""
    words: list[str] = []
    seen: set[str] = set()
    for page in book.get("pages") or []:
        if not isinstance(page, dict) or page.get("number") == number:
            continue
        text = str(page.get("word_cn") or "").strip()
        if not text or text in {"待填写", "TBD"}:
            continue
        if text in seen:
            continue
        seen.add(text)
        words.append(text[:100])
        if len(words) >= 20:
            break
    return words


@router.post("/{project_id}/pages/{number}/regenerate")
def regenerate_page(
    project_id: str,
    number: int,
    payload: models.PageRegenerateIn,
    request: Request,
) -> dict[str, Any]:
    if payload.mode == "specified" and not (payload.word_cn or "").strip():
        raise ValidationError("指定模式需要提供核心单词")

    store = _store(request)
    book = store.get_project(project_id)
    page = _page_or_404(book, number)
    meta = book.get("meta") or {}

    cloud_payload = {
        "mode": "content",
        "theme": meta.get("theme") or meta.get("title_cn") or meta.get("title_en") or "",
        "page_number": page.get("number"),
        "page_count": meta.get("page_count"),
        "characters": _page_characters(request, book, page),
        "style": meta.get("art_style"),
        "current": _current_page(page),
        "replacement": {"mode": payload.mode, "word_cn": payload.word_cn},
        "existing_words": _existing_words(book, number),
    }

    client = _cloud_client(request)
    try:
        result = client.page(cloud_payload)
    finally:
        _close(client)

    remote = result.get("page") if isinstance(result, dict) else None
    if not isinstance(remote, dict):
        raise ValidationError("云端没有返回有效的页面内容")

    patch: dict[str, Any] = {}
    for key in (
        "character_ids",
        "word_cn",
        "word_en",
        "visual_description",
        "image_prompt",
        "transcript_cn",
    ):
        value = remote.get(key)
        if value is not None:
            patch[key] = value
    if not (
        {"character_ids", "word_cn", "word_en", "visual_description", "transcript_cn"}
        & set(patch)
    ):
        # 即使云端只返回部分字段，也强制走一次内容更新以清空旧图旧音。
        patch["visual_description"] = page.get("visual_description", "")

    saved = store.update_page(project_id, number, patch)
    response = dict(saved)
    if isinstance(result, dict) and result.get("balance") is not None:
        response["balance"] = result["balance"]
    return response


@router.post("/{project_id}/pages/{number}/prompt")
def rebuild_page_prompt(
    project_id: str,
    number: int,
    request: Request,
) -> dict[str, Any]:
    store = _store(request)
    book = store.get_project(project_id)
    page = _page_or_404(book, number)
    meta = book.get("meta") or {}

    cloud_payload = {
        "mode": "prompt",
        "current": _current_page(page),
        "characters": _page_characters(request, book, page),
        "style": meta.get("art_style"),
    }

    client = _cloud_client(request)
    try:
        result = client.page(cloud_payload)
    finally:
        _close(client)

    image_prompt = result.get("image_prompt") if isinstance(result, dict) else None
    if not isinstance(image_prompt, str) or not image_prompt.strip():
        raise ValidationError("云端没有返回有效的生图提示词")
    return store.update_page(project_id, number, {"image_prompt": image_prompt})


@router.post("/{project_id}/pages/{number}/visual")
def rebuild_page_visual(
    project_id: str,
    number: int,
    payload: models.PageVisualIn,
    request: Request,
) -> dict[str, Any]:
    """重画插图前准备画面。

    * 不传自定义描述：走云端 `mode=visual`，生成新的画面描述与提示词；
    * 传了自定义描述：走云端 `mode=prompt`，按用户描述重写提示词。

    两种方式都只重置图片，保留配音和台词。
    """
    store = _store(request)
    book = store.get_project(project_id)
    page = _page_or_404(book, number)
    meta = book.get("meta") or {}

    custom = (payload.visual_description or "").strip()
    current = _current_page(page)
    if custom:
        current["visual_description"] = custom
        mode = "prompt"
    else:
        mode = "visual"

    cloud_payload = {
        "mode": mode,
        "theme": meta.get("theme") or meta.get("title_cn") or meta.get("title_en") or "",
        "page_number": page.get("number"),
        "page_count": meta.get("page_count"),
        "characters": _page_characters(request, book, page),
        "style": meta.get("art_style"),
        "current": current,
    }

    client = _cloud_client(request)
    try:
        result = client.page(cloud_payload)
    finally:
        _close(client)

    if not isinstance(result, dict):
        raise ValidationError("云端没有返回有效的页面画面")

    image_prompt = result.get("image_prompt")
    if not isinstance(image_prompt, str) or not image_prompt.strip():
        raise ValidationError("云端没有返回有效的生图提示词")

    if custom:
        visual_description = custom
    else:
        remote_visual = result.get("visual_description")
        if not isinstance(remote_visual, str) or not remote_visual.strip():
            raise ValidationError("云端没有返回有效的画面描述")
        visual_description = remote_visual.strip()

    saved = store.update_page_visual(
        project_id,
        number,
        visual_description=visual_description,
        image_prompt=image_prompt,
    )
    response = dict(saved)
    if result.get("balance") is not None:
        response["balance"] = result["balance"]
    return response


@router.post("/{project_id}/import")
def import_v1(
    project_id: str,
    payload: dict[str, Any],
    request: Request,
) -> dict[str, Any]:
    """兼容两种请求体：

    * `{"content": {...}}` / `{"path": "content.json"}`（推荐）
    * 直接提交旧 `content.json` 原文（`{"book_project": {...}}`）
    """
    store = _store(request)
    if not isinstance(payload, dict):
        raise ValidationError("迁移请求必须是 JSON 对象")

    content: Any = None
    if "content" in payload:
        content = payload.get("content")
    if content is None and "path" in payload:
        relative = payload.get("path")
        if not isinstance(relative, str) or not relative.strip():
            raise ValidationError("迁移文件路径不能为空")
        target = store.resolve_project_path(project_id, relative, "迁移文件")
        if not target.is_file():
            raise NotFoundError(f"迁移文件不存在：{relative}")
        content = read_json(target)
    if content is None and "book_project" in payload:
        content = payload

    if not isinstance(content, dict):
        raise ValidationError("请提供旧 content.json 的内容或项目内路径")
    return store.import_v1(project_id, content)
