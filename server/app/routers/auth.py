"""注册与登录（首登绑机）。"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User, user_public
from ..security import (
    create_token,
    hash_password,
    machine_hash,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=6, max_length=128)


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=128)
    machine_code: str = Field(min_length=1, max_length=256)


def _normalize_email(email: str) -> str:
    return email.strip().lower()


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterIn, db: Session = Depends(get_db)) -> dict:
    email = _normalize_email(body.email)
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="邮箱格式不正确")
    exists = db.scalar(select(User).where(User.email == email))
    if exists is not None:
        raise HTTPException(status_code=409, detail="该邮箱已注册")
    user = User(email=email, password_hash=hash_password(body.password), role="user")
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"token": create_token(user), "token_type": "bearer", "user": user_public(user)}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)) -> dict:
    email = _normalize_email(body.email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="邮箱或密码不正确")
    current_hash = machine_hash(body.machine_code.strip())
    if user.machine_hash is None:
        user.machine_hash = current_hash
        db.commit()
    elif user.machine_hash != current_hash:
        raise HTTPException(
            status_code=409,
            detail="该账号已绑定其他设备，每个账号仅限一台机器使用",
        )
    db.refresh(user)
    return {"token": create_token(user), "token_type": "bearer", "user": user_public(user)}
