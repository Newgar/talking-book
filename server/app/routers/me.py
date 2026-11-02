"""当前用户信息。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ..models import User, user_public
from ..security import get_current_user

router = APIRouter(tags=["me"])


@router.get("/me")
def me(user: User = Depends(get_current_user)) -> dict:
    return user_public(user)
