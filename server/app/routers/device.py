"""设备码自动开户与取令牌（取代注册/登录）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..accounts import get_or_create_device_user
from ..db import get_db
from ..models import User, user_public
from ..security import create_token

router = APIRouter(prefix="/device", tags=["device"])


class DeviceRegisterIn(BaseModel):
    device_id: str = Field(min_length=16, max_length=128)
    label: str | None = Field(default=None, max_length=100)


class DeviceTokenIn(BaseModel):
    device_id: str = Field(min_length=16, max_length=128)


def _clean_device_id(raw: str) -> str:
    device_id = raw.strip()
    if not 16 <= len(device_id) <= 128:
        raise HTTPException(status_code=400, detail="设备码长度必须在 16 到 128 之间")
    return device_id


@router.post("/register")
def device_register(body: DeviceRegisterIn, db: Session = Depends(get_db)) -> dict:
    device_id = _clean_device_id(body.device_id)
    label = body.label.strip() if body.label else None
    user, created = get_or_create_device_user(db, device_id, label)
    if user.is_disabled:
        raise HTTPException(status_code=403, detail="账号已被禁用")
    return {
        "created": created,
        "token": create_token(user),
        "token_type": "bearer",
        "user": user_public(user),
    }


@router.post("/token")
def device_token(body: DeviceTokenIn, db: Session = Depends(get_db)) -> dict:
    device_id = _clean_device_id(body.device_id)
    user = db.scalar(select(User).where(User.device_id == device_id))
    if user is None:
        raise HTTPException(status_code=404, detail="设备未注册")
    if user.is_disabled:
        raise HTTPException(status_code=403, detail="账号已被禁用")
    return {
        "token": create_token(user),
        "token_type": "bearer",
        "user": user_public(user),
    }
