"""运营后台：用户、积分、价目表、模板与流水。"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..billing import credits
from ..db import get_db
from ..models import (
    CreditLedger,
    Price,
    TemplateMeta,
    User,
    ledger_public,
    price_public,
    user_public,
)
from ..security import hash_password, require_admin

router = APIRouter(
    prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AdminUserIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=6, max_length=128)
    role: str = Field(default="user", pattern="^(user|admin)$")
    initial_credits: int = Field(default=0, ge=0, le=1_000_000)


class CreditAdjustIn(BaseModel):
    amount: int = Field(ge=-1_000_000, le=1_000_000)
    reason: str = Field(default="管理员调整", max_length=200)


class PriceIn(BaseModel):
    kind: str = Field(min_length=1, max_length=32)
    unit: str = Field(default="page", max_length=20)
    unit_price: int = Field(ge=0, le=100_000)
    active: bool = True


class TemplateIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    version: int = Field(default=1, ge=1)
    sha256: str = Field(default="", max_length=64)
    kind: str = Field(default="book", max_length=20)
    active: bool = True


@router.get("/users")
def list_users(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    total = db.query(User).count()
    rows = db.scalars(
        select(User).order_by(User.id).offset(offset).limit(limit)
    ).all()
    return {"total": total, "users": [user_public(row) for row in rows]}


@router.post("/users", status_code=201)
def create_user(body: AdminUserIn, db: Session = Depends(get_db)) -> dict:
    email = body.email.strip().lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="邮箱格式不正确")
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="该邮箱已注册")
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        role=body.role,
        balance=0,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    if body.initial_credits:
        credits.adjust(user.id, body.initial_credits, "管理员开通赠送")
        db.refresh(user)
    return user_public(user)


@router.get("/users/{user_id}/credits")
def user_credits(
    user_id: int,
    db: Session = Depends(get_db),
) -> dict:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    rows = db.scalars(
        select(CreditLedger)
        .where(CreditLedger.user_id == user_id)
        .order_by(CreditLedger.id.desc())
        .limit(50)
    ).all()
    return {
        "user": user_public(user),
        "balance": user.balance,
        "ledger": [ledger_public(row) for row in rows],
    }


@router.post("/users/{user_id}/credits")
def adjust_user_credits(
    user_id: int,
    body: CreditAdjustIn,
    db: Session = Depends(get_db),
) -> dict:
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    try:
        result = credits.adjust(user_id, body.amount, body.reason)
    except credits.CreditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "user_id": user_id,
        "amount": result["amount"],
        "balance": result["balance_after"],
    }


@router.get("/prices")
def list_prices(db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(Price).order_by(Price.id)).all()
    return {"prices": [price_public(row) for row in rows]}


@router.post("/prices")
def upsert_price(body: PriceIn, db: Session = Depends(get_db)) -> dict:
    price = db.scalar(select(Price).where(Price.kind == body.kind))
    if price is None:
        price = Price(
            kind=body.kind,
            unit=body.unit,
            unit_price=body.unit_price,
            active=body.active,
        )
        db.add(price)
    else:
        price.unit = body.unit
        price.unit_price = body.unit_price
        price.active = body.active
    db.commit()
    db.refresh(price)
    return price_public(price)


@router.get("/templates")
def list_templates(db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(TemplateMeta).order_by(TemplateMeta.id)).all()
    return {
        "templates": [
            {
                "id": row.id,
                "name": row.name,
                "version": row.version,
                "sha256": row.sha256,
                "kind": row.kind,
                "active": row.active,
            }
            for row in rows
        ]
    }


@router.post("/templates")
def upsert_template(body: TemplateIn, db: Session = Depends(get_db)) -> dict:
    template = db.get(TemplateMeta, body.id)
    if template is None:
        template = TemplateMeta(
            id=body.id,
            name=body.name,
            version=body.version,
            sha256=body.sha256,
            kind=body.kind,
            active=body.active,
        )
        db.add(template)
    else:
        template.name = body.name
        template.version = body.version
        template.sha256 = body.sha256
        template.kind = body.kind
        template.active = body.active
    db.commit()
    return {
        "id": body.id,
        "name": body.name,
        "version": body.version,
        "sha256": body.sha256,
        "kind": body.kind,
        "active": body.active,
    }


@router.get("/ledger")
def list_ledger(
    user_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict:
    query = select(CreditLedger).order_by(CreditLedger.id.desc()).limit(limit)
    if user_id is not None:
        query = (
            select(CreditLedger)
            .where(CreditLedger.user_id == user_id)
            .order_by(CreditLedger.id.desc())
            .limit(limit)
        )
    rows = db.scalars(query).all()
    return {"ledger": [ledger_public(row) for row in rows]}


@router.post("/ledger")
def create_ledger_entry(
    user_id: int,
    body: CreditAdjustIn,
    db: Session = Depends(get_db),
) -> dict:
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    try:
        result = credits.adjust(user_id, body.amount, body.reason)
    except credits.CreditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"user_id": user_id, "amount": body.amount, "balance": result["balance_after"]}
