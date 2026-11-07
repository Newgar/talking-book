"""当前用户信息、用量明细与钱包流水。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    AiUsageLedger,
    User,
    WalletTxn,
    usage_public,
    user_public,
    utcnow,
    wallet_txn_public,
)
from ..security import get_current_user

router = APIRouter(tags=["me"])


def _usage_stats(db: Session, user_id: int, since: datetime | None = None) -> dict:
    query = select(
        func.coalesce(func.sum(AiUsageLedger.points), 0),
        func.count(AiUsageLedger.id),
    ).where(AiUsageLedger.user_id == user_id)
    if since is not None:
        query = query.where(AiUsageLedger.created_at >= since)
    points, calls = db.execute(query).one()
    return {"points": int(points or 0), "calls": int(calls or 0)}


def _today_start() -> datetime:
    now = utcnow()
    return datetime(now.year, now.month, now.day)


@router.get("/me")
def me(user: User = Depends(get_current_user)) -> dict:
    return user_public(user)


@router.get("/userinfo")
def userinfo(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    today = _usage_stats(db, user.id, _today_start())
    total = _usage_stats(db, user.id)
    recent = db.scalars(
        select(AiUsageLedger)
        .where(AiUsageLedger.user_id == user.id)
        .order_by(AiUsageLedger.id.desc())
        .limit(10)
    ).all()
    return {
        "id": user.id,
        "user_id": user.user_id,
        "nickname": user_public(user)["nickname"],
        "role": user.role,
        "device_id_masked": user_public(user)["device_id_masked"],
        "points_balance": user.points_balance,
        "newapi_token_id": user.newapi_token_id,
        "created_at": user.created_at.isoformat(timespec="seconds") + "Z",
        "usage": {
            "today_points": today["points"],
            "total_points": total["points"],
            "today_calls": today["calls"],
            "total_calls": total["calls"],
        },
        "recent_usage": [usage_public(row) for row in recent],
    }


@router.get("/usage")
def usage(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    base = select(AiUsageLedger).where(AiUsageLedger.user_id == user.id)
    total = db.scalar(
        select(func.count()).select_from(AiUsageLedger).where(
            AiUsageLedger.user_id == user.id
        )
    )
    rows = db.scalars(
        base.order_by(AiUsageLedger.id.desc()).offset(offset).limit(limit)
    ).all()
    items = [usage_public(row) for row in rows]
    return {"total": int(total or 0), "usage": items, "items": items}


@router.get("/wallet/ledger")
def wallet_ledger(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    total = db.scalar(
        select(func.count()).select_from(WalletTxn).where(
            WalletTxn.user_id == user.id
        )
    )
    rows = db.scalars(
        select(WalletTxn)
        .where(WalletTxn.user_id == user.id)
        .order_by(WalletTxn.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    items = [wallet_txn_public(row) for row in rows]
    return {
        "balance": user.points_balance,
        "points_balance": user.points_balance,
        "total": int(total or 0),
        "ledger": items,
        "items": items,
    }
