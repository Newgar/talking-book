from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from .. import models
from ..services import render

router = APIRouter(prefix="/projects", tags=["export"])


@router.post("/{project_id}/export")
def export_project(
    project_id: str,
    request: Request,
    payload: models.ExportRequest | None = None,
) -> dict[str, Any]:
    store = request.app.state.projects
    book = store.get_project(project_id)
    template_id = payload.template_id if payload else None
    directory = store.project_dir(project_id)
    filename = render.safe_export_filename(book, project_id)
    return render.export_book(
        book,
        directory,
        request.app.state.template_root,
        template_id=template_id,
        output=directory / "export" / filename,
    )
