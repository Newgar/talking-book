"""模板列表：隐藏内部排版用的 clean 模板，并且不把磁盘路径暴露给桌面端。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request

from ..services.render import list_templates, sha256_file

router = APIRouter(prefix="/templates", tags=["templates"])


def _is_clean(value: Any) -> bool:
    """文件名（含扩展名）里出现 clean 的一律视为内部模板。"""
    return "clean" in Path(str(value or "")).name.lower()


def _replacement(directory: Path) -> Path | None:
    """在模板目录里找一个非 clean 的 docx 作为对外展示的模板文件。"""
    if not directory.is_dir():
        return None
    try:
        candidates = sorted(directory.glob("template*.docx"))
    except OSError:
        return None
    for candidate in candidates:
        if candidate.is_file() and not _is_clean(candidate.name):
            return candidate
    return None


@router.get("")
def get_templates(request: Request) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in list_templates(request.app.state.template_root):
        if not isinstance(item, dict):
            continue
        # 模板 id / 名称本身就是内部命名时整条隐藏。
        if _is_clean(item.get("id")) or _is_clean(item.get("name")):
            continue

        directory = Path(str(item.get("path") or ""))
        page_template = str(item.get("page_template") or "")
        if _is_clean(page_template):
            replacement = _replacement(directory)
            if replacement is None:
                # 目录里只有 clean 模板，没有可对外展示的版式，直接跳过。
                continue
            item["page_template"] = replacement.name
            item["sha256"] = sha256_file(replacement)

        raw_covers = item.get("cover_templates")
        covers = [
            str(name)
            for name in (raw_covers if isinstance(raw_covers, list) else [])
            if not _is_clean(name)
        ]
        item["cover_templates"] = covers or [item["page_template"]]

        # 实际磁盘路径只在本地使用，响应里一律剔除。
        item.pop("path", None)
        items.append(item)
    return items
