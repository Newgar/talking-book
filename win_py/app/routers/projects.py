from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Request

from .. import models
from ..errors import NotFoundError, ValidationError
from ..services.store import read_json

router = APIRouter(prefix="/projects", tags=["projects"])


def _store(request: Request):
    return request.app.state.projects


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
        page_count=payload.page_count,
        template_id=payload.template_id,
        template_version=payload.template_version,
        style_id=payload.style_id,
        characters=_characters(payload),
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
