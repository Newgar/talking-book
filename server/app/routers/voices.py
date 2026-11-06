"""用户自定义音色注册（阿里云百炼）。

音色按「用户 + 参考音频内容」幂等创建；创建成功按系统设置里的单价收一次费。
"""

from __future__ import annotations

import math

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..billing import credits, system_settings
from ..db import get_db
from ..models import BailianVoice, User
from ..providers import bailian_voices
from ..providers.base import ProviderError
from ..security import get_current_user

router = APIRouter(prefix="/voices", tags=["voices"])


class VoiceIn(BaseModel):
    sample: str = Field(min_length=1)
    provider: str = Field(default="bailian", max_length=32)


class RebuildIn(BaseModel):
    sample: str | None = None


def _existing(
    db: Session, user_id: int, digest: str, target_model: str
) -> BailianVoice | None:
    return db.scalar(
        select(BailianVoice).where(
            BailianVoice.user_id == user_id,
            BailianVoice.fingerprint == digest,
            BailianVoice.target_model == target_model,
        )
    )


def _needs_charge(row: BailianVoice | None) -> bool:
    """只有真正会触发上游创建时才预扣。"""
    if row is None:
        return True
    if row.status == "failed":
        return int(row.attempt or 0) < bailian_voices.MAX_ATTEMPTS
    # 占位行存在但没拿到 voice_id（例如进程中途崩溃）需要重建。
    return row.status == "creating" and not row.voice_id


def _usage_entry(points: int, cost_yuan: float, ratio: int) -> dict:
    return {
        "modality": "tts",
        "model": "voice-enrollment",
        "qty": 1,
        "unit": "voice",
        "points": points,
        "price_snapshot": cost_yuan,
        "price_yuan": cost_yuan,
        "ratio_snapshot": ratio,
        "cost_yuan": cost_yuan,
        "cost_points": cost_yuan * ratio,
        "upstream_quota": None,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "request_id": None,
    }


@router.post("")
def create_voice(
    body: VoiceIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    provider = body.provider.strip().lower()
    if provider != "bailian":
        raise HTTPException(
            status_code=400, detail="目前仅支持百炼（bailian）音色注册"
        )

    try:
        sample = bailian_voices.decode_sample(body.sample)
    except ProviderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    digest = bailian_voices.fingerprint(user.id, sample)
    target_model = bailian_voices.current_model()
    existing = _existing(db, user.id, digest, target_model)
    attempt = int(existing.attempt or 0) if existing is not None else 0
    reference = f"voice:{digest[:16]}:{attempt}"

    cost_yuan = system_settings.voice_create_cost_yuan(db)
    ratio = system_settings.points_per_yuan(db)
    points = max(0, int(math.ceil(cost_yuan * ratio - 1e-9)))

    reserved = False
    if _needs_charge(existing) and points > 0:
        try:
            outcome = credits.reserve(user.id, points, reference, "音色创建")
        except credits.InsufficientCredits as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
        except credits.CreditError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # 并发请求可能拿到同一个预扣记录：只有真正扣到钱的那次才能结算/退款，
        # 否则后到的请求会把前一次的预扣退掉，音色就白送了。
        reserved = not bool(outcome.get("idempotent"))

    try:
        row, created = bailian_voices.ensure_voice(
            db, user.id, sample, target_model
        )
    except ProviderError as exc:
        if reserved:
            try:
                credits.refund(user.id, reference, "音色创建失败退款")
            except credits.CreditError:
                pass
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        if reserved:
            try:
                credits.refund(user.id, reference, "音色创建失败退款")
            except credits.CreditError:
                pass
        raise

    charged = 0
    if reserved:
        if created:
            try:
                credits.settle(
                    user.id,
                    reference,
                    points,
                    "音色创建",
                    usage=[_usage_entry(points, cost_yuan, ratio)],
                )
            except credits.CreditError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            charged = points
        else:
            try:
                credits.refund(user.id, reference, "音色已存在，退还预扣")
            except credits.CreditError:
                pass

    return {
        "voice": bailian_voices.voice_public(row),
        "charged": charged,
        "balance": credits.balance_of(user.id),
    }


@router.post("/{voice_key}/rebuild")
def rebuild_voice(
    voice_key: str,
    body: RebuildIn | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    row = bailian_voices.find_voice(db, user.id, voice_key)
    if row is None:
        raise HTTPException(status_code=404, detail="音色不存在或不属于当前用户")

    sample = None
    if body is not None and body.sample:
        try:
            sample = bailian_voices.decode_sample(body.sample)
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    cost_yuan = system_settings.voice_create_cost_yuan(db)
    ratio = system_settings.points_per_yuan(db)
    points = max(0, int(math.ceil(cost_yuan * ratio - 1e-9)))
    holder: dict[str, str] = {}

    def charge(target_row: BailianVoice) -> None:
        if points <= 0:
            return
        reference = f"voice:{target_row.id}:{target_row.create_seq}"
        try:
            credits.reserve(user.id, points, reference, "音色重建")
        except credits.InsufficientCredits as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
        except credits.CreditError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        holder["reference"] = reference

    try:
        row, created = bailian_voices.rebuild_voice(
            db, user.id, voice_key, sample, before_create=charge
        )
    except ProviderError as exc:
        if holder.get("reference"):
            try:
                credits.refund(user.id, holder["reference"], "音色重建失败退款")
            except credits.CreditError:
                pass
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    charged = 0
    if created and holder.get("reference"):
        try:
            credits.settle(
                user.id,
                holder["reference"],
                points,
                "音色重建",
                usage=[_usage_entry(points, cost_yuan, ratio)],
            )
        except credits.CreditError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        charged = points

    return {
        "voice": bailian_voices.voice_public(row),
        "charged": charged,
        "balance": credits.balance_of(user.id),
    }


@router.get("")
def list_voices(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    rows = db.scalars(
        select(BailianVoice)
        .where(BailianVoice.user_id == user.id)
        .order_by(BailianVoice.id)
    ).all()
    return {"items": [bailian_voices.voice_public(row) for row in rows]}
