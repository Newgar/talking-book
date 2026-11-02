from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from ..services.render import list_templates

router = APIRouter(prefix="/templates", tags=["templates"])


@router.get("")
def get_templates(request: Request) -> list[dict[str, Any]]:
    return list_templates(request.app.state.template_root)
