"""公共画风字典：角色生成时选择配色与线条风格。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ArtStyle, User
from ..security import get_current_user

router = APIRouter(prefix="/styles", tags=["styles"])


@router.get("")
def list_styles(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    rows = db.scalars(
        select(ArtStyle)
        .where(ArtStyle.active.is_(True))
        .order_by(ArtStyle.sort, ArtStyle.id)
    ).all()
    return {
        "styles": [
            {"id": row.id, "name": row.name, "prompt": row.prompt} for row in rows
        ]
    }
