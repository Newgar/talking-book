"""用户自定义音色注册（阿里云百炼）。

音色按「用户 + 参考音频内容」幂等创建；创建成功按系统设置里的单价收一次费。
"""

from __future__ import annotations

import base64
import math
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import voice_preview
from ..billing import credits, system_settings
from ..character_profile import AGE_GROUPS, GENDERS, SPECIES_TYPES
from ..config import settings
from ..db import get_db, get_price
from ..models import BailianVoice, User
from ..providers import bailian_voices, build_chat_provider, newapi_admin
from ..providers.base import ProviderError
from ..security import get_current_user

router = APIRouter(prefix="/voices", tags=["voices"])


class VoiceIn(BaseModel):
    sample: str = Field(min_length=1)
    provider: str = Field(default="bailian", max_length=32)


class RebuildIn(BaseModel):
    sample: str | None = None


class CharacterProfileIn(BaseModel):
    name_cn: str = Field(min_length=1, max_length=100)
    species_type: str = Field(max_length=20)
    species_name: str = Field(default="", max_length=100)
    gender: str = Field(max_length=20)
    age_group: str = Field(max_length=20)
    personality: str = Field(min_length=1, max_length=2000)
    appearance: str = Field(min_length=1, max_length=2000)
    voice_style: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _check(self) -> "CharacterProfileIn":
        if self.species_type not in SPECIES_TYPES:
            raise ValueError("角色类型不合法")
        if self.gender not in GENDERS:
            raise ValueError("性别不合法")
        if self.age_group not in AGE_GROUPS:
            raise ValueError("年龄段不合法")
        if self.species_type != "human" and not self.species_name.strip():
            raise ValueError("非人类角色需要填写具体物种")
        return self


class PreviewIn(BaseModel):
    character: CharacterProfileIn
    ref_audio_b64: str | None = None


class RerollIn(BaseModel):
    seed: int | None = Field(default=None, ge=0, le=65535)


class SyncIn(BaseModel):
    voice_keys: list[str] = Field(default_factory=list, max_length=5000)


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


def _points(db: Session, yuan: float) -> int:
    ratio = system_settings.points_per_yuan(db)
    return max(0, int(math.ceil(max(0.0, yuan) * ratio - 1e-9)))


def _preview_entry(
    modality: str,
    model: str,
    qty: float,
    unit: str,
    points: int,
    price_yuan: float,
    cost_yuan: float,
    ratio: int,
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
) -> dict:
    return {
        "modality": modality,
        "model": model,
        "qty": qty,
        "unit": unit,
        "points": points,
        "price_snapshot": price_yuan,
        "price_yuan": price_yuan,
        "ratio_snapshot": ratio,
        "cost_yuan": cost_yuan,
        "cost_points": cost_yuan * ratio,
        "upstream_quota": None,
        "prompt_tokens": int(prompt_tokens or 0),
        "completion_tokens": int(completion_tokens or 0),
        "request_id": None,
    }


def _synth_cost(db: Session, input_tokens: int, output_tokens: int) -> float:
    return (
        int(input_tokens) * system_settings.bailian_tts_input_yuan_per_mtoken(db)
        + int(output_tokens) * system_settings.bailian_tts_output_yuan_per_mtoken(db)
    ) / 1_000_000


def _chat_for(db: Session, user: User):
    """文本模型只在 server 侧构建；mock 模式直接用兜底描述。"""
    if settings.mock_providers:
        return None
    try:
        newapi_admin.ensure_user_token(user, db)
        return build_chat_provider(
            api_key=user.newapi_token_key,
            model=system_settings.text_model(db),
        )
    except Exception:  # noqa: BLE001 - 模型不可用不能阻断建音色
        return None


def _refund_quietly(user_id: int, reference: str, reason: str) -> None:
    try:
        credits.refund(user_id, reference, reason)
    except credits.CreditError:
        pass


@router.post("/preview")
def preview_voice(
    body: PreviewIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    ratio = system_settings.points_per_yuan(db)
    voice_cost = system_settings.voice_create_cost_yuan(db)
    _unit, audio_price = get_price(db, "audio")
    _text_unit, text_price = get_price(db, "text")
    min_seconds = system_settings.audio_min_seconds(db)
    est_seconds = max(min_seconds, len(voice_preview.PREVIEW_TEXT) / 4.5)

    reserved = (
        _points(db, voice_cost)
        + _points(db, est_seconds * audio_price)
        + _points(db, 0.001 * text_price)
    )
    reference = f"voicepreview:{uuid.uuid4().hex}"
    if reserved > 0:
        try:
            credits.reserve(user.id, reserved, reference, "音色预览")
        except credits.InsufficientCredits as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
        except credits.CreditError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    ref_audio = None
    if body.ref_audio_b64:
        try:
            ref_audio = bailian_voices.decode_sample(body.ref_audio_b64)
        except ProviderError as exc:
            if reserved > 0:
                _refund_quietly(user.id, reference, "音色预览参数错误退款")
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        outcome = voice_preview.generate(
            db,
            user.id,
            body.character.model_dump(),
            ref_audio,
            chat=_chat_for(db, user),
        )
    except ProviderError as exc:
        if reserved > 0:
            _refund_quietly(user.id, reference, "音色预览失败退款")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception:
        if reserved > 0:
            _refund_quietly(user.id, reference, "音色预览失败退款")
        raise

    voice_points = _points(db, voice_cost) if outcome["created"] else 0
    synth_points = (
        _points(db, max(float(outcome["seconds"]), min_seconds) * audio_price)
        if ref_audio
        else 0
    )
    text_prompt_tokens = int(outcome["chat_prompt_tokens"])
    text_completion_tokens = int(outcome["chat_completion_tokens"])
    text_cost = (text_prompt_tokens + text_completion_tokens) * text_price / 1_000_000
    text_points = _points(db, text_cost)
    actual = voice_points + synth_points + text_points

    usage: list[dict] = []
    if voice_points:
        usage.append(
            _preview_entry(
                "tts", "voice-enrollment", 1, "voice", voice_points,
                voice_cost, voice_cost, ratio,
            )
        )
    if synth_points:
        usage.append(
            _preview_entry(
                "tts", bailian_voices.current_model(), float(outcome["seconds"]),
                "second", synth_points, audio_price,
                _synth_cost(db, outcome["input_tokens"], outcome["output_tokens"]),
                ratio,
                prompt_tokens=outcome["input_tokens"],
                completion_tokens=outcome["output_tokens"],
            )
        )
    if text_points:
        usage.append(
            _preview_entry(
                "text", system_settings.text_model(db),
                (text_prompt_tokens + text_completion_tokens) / 1_000_000,
                "mtoken", text_points, text_price, text_cost, ratio,
                prompt_tokens=text_prompt_tokens,
                completion_tokens=text_completion_tokens,
            )
        )

    if reserved > 0:
        try:
            credits.settle(user.id, reference, actual, "音色预览", usage=usage)
        except credits.CreditError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "voice_key": outcome["voice_key"],
        "voice_prompt": outcome["voice_prompt"],
        "preview_text": voice_preview.PREVIEW_TEXT,
        "preview_audio_b64": base64.b64encode(outcome["audio"]).decode("ascii"),
        "seed": outcome["seed"],
        "charged_points": actual,
        "balance": credits.balance_of(user.id),
    }


@router.post("/{voice_key}/preview")
def reroll_voice(
    voice_key: str,
    body: RerollIn | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    row = bailian_voices.find_voice(db, user.id, voice_key)
    if row is None:
        raise HTTPException(status_code=404, detail="音色不存在或不属于当前用户")
    if row.status != "ok" or not row.voice_id:
        raise HTTPException(status_code=400, detail="音色尚未就绪或已失效，请重建")

    ratio = system_settings.points_per_yuan(db)
    _unit, audio_price = get_price(db, "audio")
    min_seconds = system_settings.audio_min_seconds(db)
    est_seconds = max(min_seconds, len(voice_preview.PREVIEW_TEXT) / 4.5)
    reserved = _points(db, est_seconds * audio_price)
    reference = f"voicepreview:{uuid.uuid4().hex}"
    if reserved > 0:
        try:
            credits.reserve(user.id, reserved, reference, "音色重抽")
        except credits.InsufficientCredits as exc:
            raise HTTPException(status_code=402, detail=str(exc)) from exc
        except credits.CreditError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        result = voice_preview.reroll(
            db, user.id, voice_key, seed=body.seed if body else None
        )
    except ProviderError as exc:
        if reserved > 0:
            _refund_quietly(user.id, reference, "音色重抽失败退款")
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    actual = _points(db, max(float(result["seconds"]), min_seconds) * audio_price)
    if reserved > 0:
        try:
            credits.settle(
                user.id,
                reference,
                actual,
                "音色重抽",
                usage=[
                    _preview_entry(
                        "tts", bailian_voices.current_model(), float(result["seconds"]),
                        "second", actual, audio_price,
                        _synth_cost(db, result["input_tokens"], result["output_tokens"]),
                        ratio,
                        prompt_tokens=result["input_tokens"],
                        completion_tokens=result["output_tokens"],
                    )
                ],
            )
        except credits.CreditError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "voice_key": voice_key,
        "voice_prompt": None,
        "preview_text": voice_preview.PREVIEW_TEXT,
        "preview_audio_b64": base64.b64encode(result["preview_audio"]).decode("ascii"),
        "seed": result["seed"],
        "charged_points": actual,
        "balance": credits.balance_of(user.id),
    }


@router.post("/sync")
def sync_voices(
    body: SyncIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    return bailian_voices.sync_bindings(db, user.id, body.voice_keys)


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
