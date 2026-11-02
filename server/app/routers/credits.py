"""价目表与积分流水。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import CreditLedger, Price, User, ledger_public, price_public
from ..security import get_current_user

router = APIRouter(tags=["credits"])


@router.get("/prices")
def prices(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    rows = db.scalars(select(Price).where(Price.active.is_(True)).order_by(Price.id)).all()
    return {"prices": [price_public(row) for row in rows]}


@router.get("/credits/ledger")
def ledger(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    rows = db.scalars(
        select(CreditLedger)
        .where(CreditLedger.user_id == user.id)
        .order_by(CreditLedger.id.desc())
        .limit(50)
    ).all()
    return {
        "balance": user.points_balance,
        "points_balance": user.points_balance,
        "ledger": [ledger_public(row) for row in rows],
    }
