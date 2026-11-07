"""运营后台：管理员登录、用户、积分、用量与价目表。"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import String, and_, cast, func, literal, or_, select
from sqlalchemy.orm import Session

from ..accounts import find_admin, provision_user_token, seed_admin
from ..billing import credits, system_settings
from ..config import settings
from ..db import get_db
from ..models import (
    USAGE_TYPE_LABELS,
    VOICE_ENROLLMENT_PREFIX,
    AiUsageLedger,
    ArtStyle,
    CreditLedger,
    Price,
    TemplateMeta,
    User,
    WalletTxn,
    generate_user_id,
    ledger_public,
    price_public,
    usage_public,
    usage_type,
    user_public,
    utcnow,
    wallet_txn_public,
)
from ..providers import newapi_admin
from ..security import create_token, hash_password, require_admin

# 登录接口不挂管理员依赖；其余管理接口统一走 protected。
router = APIRouter(prefix="/admin", tags=["admin"])
protected = APIRouter(
    prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)]
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_USER_ROLES = ("user", "admin")
_WALLET_TYPES = ("recharge", "consume", "adjust")
_USAGE_TYPES = tuple(USAGE_TYPE_LABELS)


def _usage_type_condition(value: str):
    """把展示类型映射成 SQL 条件；voice 与 audio 共用 modality=tts。"""
    if value == "text":
        return AiUsageLedger.modality == "text"
    if value == "image":
        return AiUsageLedger.modality == "image"
    is_voice = AiUsageLedger.model.startswith(VOICE_ENROLLMENT_PREFIX)
    if value == "voice":
        return and_(AiUsageLedger.modality == "tts", is_voice)
    # audio：tts 且不是 voice-enrollment（model 为空也算音频）。
    return and_(
        AiUsageLedger.modality == "tts",
        or_(AiUsageLedger.model.is_(None), ~is_voice),
    )


class AdminLoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class AdminUserIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=6, max_length=128)
    role: str = Field(default="user", pattern="^(user|admin)$")
    initial_credits: int = Field(default=0, ge=0, le=1_000_000)


class PointsIn(BaseModel):
    amount: int = Field(ge=-1_000_000, le=1_000_000)
    note: str = Field(default="管理员调整", max_length=200)


class CreditAdjustIn(BaseModel):
    amount: int = Field(ge=-1_000_000, le=1_000_000)
    reason: str = Field(default="管理员调整", max_length=200)


class PriceIn(BaseModel):
    kind: str = Field(min_length=1, max_length=32)
    unit: str = Field(default="image", max_length=20)
    unit_price_yuan: float = Field(ge=0, le=100_000)
    active: bool = True


class SettingsIn(BaseModel):
    points_per_yuan: int | None = Field(default=None, ge=0, le=1_000_000)
    audio_cost_yuan_per_second: float | None = Field(default=None, ge=0, le=100)
    audio_concurrency: int | None = Field(default=None, ge=0)
    audio_min_seconds: float | None = Field(default=None, ge=0, le=120)
    image_concurrency: int | None = Field(default=None, ge=0)
    voice_create_cost_yuan: float | None = Field(default=None, ge=0, le=100)
    bailian_tts_input_yuan_per_mtoken: float | None = Field(
        default=None, ge=0, le=100_000
    )
    bailian_tts_output_yuan_per_mtoken: float | None = Field(
        default=None, ge=0, le=100_000
    )
    tts_provider: str | None = None
    # None/缺省 = 不修改；"" = 清除；其它 = 覆盖
    doubao_api_key: str | None = None
    bailian_api_key: str | None = None
    bailian_workspace_id: str | None = None
    bailian_region: str | None = None
    # None/缺省 = 不修改；"" = 清除；非空 = 覆盖并做 http(s) 校验
    newapi_base_url: str | None = Field(default=None, max_length=500)
    # None/缺省 = 保留；"" = 清除；非空 = 覆盖
    newapi_admin_token: str | None = None
    newapi_admin_user_id: int | None = Field(
        default=None, ge=1, le=2_147_483_647
    )
    # None/缺省 = 不修改；"" = 清除；非空 = 覆盖并到 new-api 校验存在性
    text_model: str | None = Field(default=None, max_length=200)
    image_model: str | None = Field(default=None, max_length=200)


class TemplateIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    version: int = Field(default=1, ge=1)
    sha256: str = Field(default="", max_length=64)
    kind: str = Field(default="book", max_length=20)
    active: bool = True


_STYLE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class StyleIn(BaseModel):
    """画风 upsert 参数；所有校验错误统一为中文 422 提示。"""

    id: str | None = None
    name: str = ""
    prompt: str = ""
    active: bool = True
    sort: int = 0

    @model_validator(mode="before")
    @classmethod
    def _validate_fields(cls, values):
        if not isinstance(values, dict):
            raise ValueError("参数格式错误")

        raw_name = values.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError("画风名称不能为空")
        name = raw_name.strip()
        if len(name) > 100:
            raise ValueError("画风名称不能超过 100 个字符")

        raw_prompt = values.get("prompt")
        if not isinstance(raw_prompt, str) or not raw_prompt.strip():
            raise ValueError("画风提示词不能为空")
        prompt = raw_prompt.strip()
        if len(prompt) > 4000:
            raise ValueError("画风提示词不能超过 4000 个字符")

        raw_id = values.get("id")
        if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
            style_id = None
        elif not isinstance(raw_id, str):
            raise ValueError("画风编号必须为字符串")
        else:
            style_id = raw_id.strip().lower()
            if not _STYLE_ID_RE.match(style_id):
                raise ValueError(
                    "画风编号只能包含小写字母、数字、下划线和连字符，且以字母或数字开头"
                )

        raw_active = values.get("active", True)
        if not isinstance(raw_active, bool):
            raise ValueError("active 必须为布尔值")

        raw_sort = values.get("sort", 0)
        if isinstance(raw_sort, bool):
            raise ValueError("排序值必须为整数")
        if isinstance(raw_sort, float) and not raw_sort.is_integer():
            raise ValueError("排序值必须为整数")
        try:
            sort_value = int(raw_sort)
        except (TypeError, ValueError) as exc:
            raise ValueError("排序值必须为整数") from exc
        if sort_value < 0:
            raise ValueError("排序值不能小于 0")

        return {
            **values,
            "id": style_id,
            "name": name,
            "prompt": prompt,
            "active": raw_active,
            "sort": sort_value,
        }


def _style_slug(name: str) -> str:
    """由名称生成稳定 slug；中文名没有 ASCII 时回退为哈希后缀。"""
    text = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not text:
        text = f"style-{hashlib.sha1(name.strip().encode('utf-8')).hexdigest()[:8]}"
    return text[:64].strip("-")


def _style_public(style: ArtStyle) -> dict:
    return {
        "id": style.id,
        "name": style.name,
        "prompt": style.prompt,
        "active": style.active,
        "sort": style.sort,
    }


def _parse_dt(raw: str | None, *, end: bool = False) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    try:
        if len(text) == 10:
            parsed = datetime.fromisoformat(text)
            if end:
                parsed = parsed + timedelta(days=1, microseconds=-1)
            return parsed
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="时间格式不正确") from exc


def _choice(raw: str | None, allowed: tuple[str, ...], name: str) -> str | None:
    """校验枚举类筛选参数；非法值返回 422，提示保持中文。"""
    if raw is None:
        return None
    value = raw.strip()
    if value not in allowed:
        raise HTTPException(
            status_code=422,
            detail=f"{name} 参数不合法，仅支持：{'、'.join(allowed)}",
        )
    return value


def _user_conditions(keyword: str | None, role: str | None) -> list:
    conditions = []
    if role:
        conditions.append(User.role == role)
    text = (keyword or "").strip()
    if text:
        pattern = f"%{text}%"
        # nickname 优先取 label，为空时回退为「点读书用户{id}」，与 user_public 一致。
        nickname = func.coalesce(
            func.nullif(func.trim(User.label), ""),
            literal("点读书用户") + cast(User.id, String),
        )
        conditions.append(
            or_(
                nickname.ilike(pattern),
                User.device_id.ilike(pattern),
                User.email.ilike(pattern),
            )
        )
    return conditions


@router.post("/login")
def admin_login(body: AdminLoginIn, db: Session = Depends(get_db)) -> dict:
    username_ok = hmac.compare_digest(
        body.username.strip().encode("utf-8"),
        settings.admin_username.strip().encode("utf-8"),
    )
    password_ok = hmac.compare_digest(
        body.password.encode("utf-8"), settings.admin_password.encode("utf-8")
    )
    if not (username_ok and password_ok):
        raise HTTPException(status_code=401, detail="管理员用户名或密码不正确")
    user = find_admin(db)
    if user is None:
        user = seed_admin(db)
        db.commit()
        db.refresh(user)
    if user.is_disabled:
        raise HTTPException(status_code=403, detail="账号已被禁用")
    return {
        "token": create_token(user),
        "token_type": "bearer",
        "user": user_public(user),
    }


@protected.get("/users")
def list_users(
    keyword: str | None = Query(default=None, max_length=100),
    role: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    role = _choice(role, _USER_ROLES, "role")
    conditions = _user_conditions(keyword, role)
    count_query = select(func.count()).select_from(User)
    query = select(User)
    for condition in conditions:
        count_query = count_query.where(condition)
        query = query.where(condition)
    total = db.scalar(count_query)
    rows = db.scalars(
        query.order_by(User.id).offset(offset).limit(limit)
    ).all()
    usage_rows = db.execute(
        select(
            AiUsageLedger.user_id,
            func.coalesce(func.sum(AiUsageLedger.points), 0),
            func.count(AiUsageLedger.id),
        ).group_by(AiUsageLedger.user_id)
    ).all()
    usage = {
        int(user_id): (int(points or 0), int(calls or 0))
        for user_id, points, calls in usage_rows
    }
    users = []
    for row in rows:
        item = user_public(row)
        points, calls = usage.get(row.id, (0, 0))
        item["usage_total_points"] = points
        item["usage_total_calls"] = calls
        users.append(item)
    return {"total": total, "users": users}


@protected.post("/users", status_code=201)
def create_user(body: AdminUserIn, db: Session = Depends(get_db)) -> dict:
    email = body.email.strip().lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="邮箱格式不正确")
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="该邮箱已注册")
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        user_id=generate_user_id(),
        role=body.role,
        points_balance=0,
        balance=0,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    if body.initial_credits:
        credits.recharge(user.id, body.initial_credits, "管理员开通赠送")
        db.refresh(user)
    provision_user_token(user, db)
    return user_public(user)


@protected.get("/users/{user_id}/credits")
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
        "balance": user.points_balance,
        "ledger": [ledger_public(row) for row in rows],
    }


@protected.post("/users/{user_id}/points")
def adjust_user_points(
    user_id: int,
    body: PointsIn,
    db: Session = Depends(get_db),
) -> dict:
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    try:
        result = credits.adjust(user_id, body.amount, body.note)
    except credits.CreditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "user_id": user_id,
        "amount": result["amount"],
        "points_balance": result["balance_after"],
        "balance": result["balance_after"],
    }


@protected.post("/users/{user_id}/credits")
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
        "points_balance": result["balance_after"],
    }


@protected.get("/usage")
def list_usage(
    user_id: int | None = Query(default=None),
    modality: str | None = Query(default=None, max_length=8),
    type: str | None = Query(default=None, max_length=16),
    from_: str | None = Query(default=None, alias="from"),
    to_: str | None = Query(default=None, alias="to"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    usage_type_value = _choice(type, _USAGE_TYPES, "type")
    query = select(AiUsageLedger)
    count_query = select(func.count()).select_from(AiUsageLedger)
    conditions = []
    if user_id is not None:
        conditions.append(AiUsageLedger.user_id == user_id)
    if modality:
        conditions.append(AiUsageLedger.modality == modality)
    if usage_type_value:
        conditions.append(_usage_type_condition(usage_type_value))
    start = _parse_dt(from_)
    end = _parse_dt(to_, end=True)
    if start is not None:
        conditions.append(AiUsageLedger.created_at >= start)
    if end is not None:
        conditions.append(AiUsageLedger.created_at <= end)
    for condition in conditions:
        query = query.where(condition)
        count_query = count_query.where(condition)
    total = db.scalar(count_query)
    rows = db.scalars(
        query.order_by(AiUsageLedger.id.desc()).offset(offset).limit(limit)
    ).all()
    items = [usage_public(row) for row in rows]

    # 汇总按当前筛选条件统计，不受分页影响。
    summary_query = select(
        func.count(AiUsageLedger.id),
        func.coalesce(func.sum(AiUsageLedger.points), 0),
        func.coalesce(func.sum(AiUsageLedger.cost_yuan), 0.0),
        func.coalesce(func.sum(AiUsageLedger.cost_points), 0.0),
        func.coalesce(func.sum(AiUsageLedger.prompt_tokens), 0),
        func.coalesce(func.sum(AiUsageLedger.completion_tokens), 0),
    )
    for condition in conditions:
        summary_query = summary_query.where(condition)
    (
        calls,
        points,
        cost_yuan,
        cost_points,
        prompt_tokens,
        completion_tokens,
    ) = db.execute(summary_query).one()
    summary = {
        "calls": int(calls or 0),
        "points": int(points or 0),
        "cost_yuan": float(cost_yuan or 0.0),
        "cost_points": float(cost_points or 0.0),
        "prompt_tokens": int(prompt_tokens or 0),
        "completion_tokens": int(completion_tokens or 0),
    }
    return {
        "total": int(total or 0),
        "usage": items,
        "items": items,
        "summary": summary,
    }


@protected.get("/wallet")
def list_wallet(
    user_id: int | None = Query(default=None),
    type: str | None = Query(default=None, max_length=20),
    from_: str | None = Query(default=None, alias="from"),
    to_: str | None = Query(default=None, alias="to"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    txn_type = _choice(type, _WALLET_TYPES, "type")
    conditions = []
    if user_id is not None:
        conditions.append(WalletTxn.user_id == user_id)
    if txn_type:
        conditions.append(WalletTxn.type == txn_type)
    start = _parse_dt(from_)
    end = _parse_dt(to_, end=True)
    if start is not None:
        conditions.append(WalletTxn.created_at >= start)
    if end is not None:
        conditions.append(WalletTxn.created_at <= end)
    query = select(WalletTxn)
    count_query = select(func.count()).select_from(WalletTxn)
    for condition in conditions:
        query = query.where(condition)
        count_query = count_query.where(condition)
    total = db.scalar(count_query)
    rows = db.scalars(
        query.order_by(WalletTxn.id.desc()).offset(offset).limit(limit)
    ).all()
    items = [wallet_txn_public(row) for row in rows]
    return {
        "total": int(total or 0),
        "ledger": items,
        "items": items,
    }


@protected.get("/usage/stats")
def usage_stats(
    days: int = Query(default=7, ge=1, le=90),
    db: Session = Depends(get_db),
) -> dict:
    start = utcnow() - timedelta(days=days)
    rows = db.scalars(
        select(AiUsageLedger).where(AiUsageLedger.created_at >= start)
    ).all()
    grouped: dict[tuple[str, str], dict] = {}
    for row in rows:
        entry_type = usage_type(row)
        key = (row.created_at.date().isoformat(), entry_type)
        item = grouped.setdefault(
            key,
            {
                "date": key[0],
                "type": entry_type,
                "type_label": USAGE_TYPE_LABELS.get(entry_type, entry_type),
                # 旧字段保留原始 modality，避免破坏旧前端。
                "modality": row.modality,
                "calls": 0,
                "points": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "upstream_quota": 0.0,
            },
        )
        item["calls"] += 1
        item["points"] += int(row.points or 0)
        item["prompt_tokens"] += int(row.prompt_tokens or 0)
        item["completion_tokens"] += int(row.completion_tokens or 0)
        item["upstream_quota"] += float(row.upstream_quota or 0)
    items = [grouped[key] for key in sorted(grouped)]
    return {"days": days, "items": items, "stats": items}


@protected.get("/prices")
def list_prices(db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(Price).order_by(Price.id)).all()
    return {"prices": [price_public(row) for row in rows]}


@protected.post("/prices")
def upsert_price(body: PriceIn, db: Session = Depends(get_db)) -> dict:
    if body.unit.strip().lower() in {"page", "call"}:
        raise HTTPException(
            status_code=400,
            detail="按 page / call 计价已废弃，请使用 image / ktoken / second",
        )
    price = db.scalar(select(Price).where(Price.kind == body.kind))
    if price is None:
        price = Price(
            kind=body.kind,
            unit=body.unit,
            unit_price_yuan=body.unit_price_yuan,
            active=body.active,
        )
        db.add(price)
    else:
        price.unit = body.unit
        price.unit_price_yuan = body.unit_price_yuan
        price.active = body.active
    db.commit()
    db.refresh(price)
    return price_public(price)


@protected.get("/settings")
def get_system_settings(db: Session = Depends(get_db)) -> dict:
    return {"settings": system_settings.snapshot(db)}


@protected.put("/settings")
def update_system_settings(body: SettingsIn, db: Session = Depends(get_db)) -> dict:
    # 先规范化/校验地址：格式错误时不进入模型校验，也不写任何字段。
    try:
        submitted_base_url: str | None = None
        if body.newapi_base_url is not None:
            submitted_base_url = system_settings.normalize_newapi_base_url(
                body.newapi_base_url
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # 本次提交后的生效地址：提交了用提交值，否则用当前生效值。
    effective_base_url = (
        submitted_base_url
        if body.newapi_base_url is not None
        else system_settings.newapi_base_url(db)
    )

    # 模型名校验必须在此之前完成：任一模型不存在，整次保存都不写入任何字段。
    pending_models: list[str] = []
    text_model: str | None = None
    image_model: str | None = None
    if body.text_model is not None:
        value = body.text_model.strip()
        if value != system_settings.text_model(db):
            text_model = value
            if value:
                pending_models.append(value)
    if body.image_model is not None:
        value = body.image_model.strip()
        if value != system_settings.image_model(db):
            image_model = value
            if value:
                pending_models.append(value)
    if pending_models:
        if not effective_base_url:
            raise HTTPException(
                status_code=400,
                detail="未配置 new-api 地址：请在后台「系统设置」中填写后再保存模型名",
            )
        try:
            newapi_admin.ensure_models_available(
                pending_models, base_url=effective_base_url
            )
        except newapi_admin.ModelsNotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except newapi_admin.NewAPIError as exc:
            raise HTTPException(
                status_code=502, detail=f"模型名称校验失败：{exc}"
            ) from exc

    try:
        if body.points_per_yuan is not None:
            system_settings.set_points_per_yuan(db, body.points_per_yuan)
        if body.audio_cost_yuan_per_second is not None:
            system_settings.set_audio_cost_yuan_per_second(
                db, body.audio_cost_yuan_per_second
            )
        if body.audio_concurrency is not None:
            system_settings.set_audio_concurrency(db, body.audio_concurrency)
        if body.audio_min_seconds is not None:
            system_settings.set_audio_min_seconds(db, body.audio_min_seconds)
        if body.image_concurrency is not None:
            system_settings.set_image_concurrency(db, body.image_concurrency)
        if body.voice_create_cost_yuan is not None:
            system_settings.set_voice_create_cost_yuan(
                db, body.voice_create_cost_yuan
            )
        if body.bailian_tts_input_yuan_per_mtoken is not None:
            system_settings.set_bailian_tts_input_yuan_per_mtoken(
                db, body.bailian_tts_input_yuan_per_mtoken
            )
        if body.bailian_tts_output_yuan_per_mtoken is not None:
            system_settings.set_bailian_tts_output_yuan_per_mtoken(
                db, body.bailian_tts_output_yuan_per_mtoken
            )
        if body.tts_provider is not None:
            system_settings.set_tts_provider(db, body.tts_provider)
        # 密钥区分「未提交」与「提交空串」：前者保留，后者清除。
        if "doubao_api_key" in body.model_fields_set:
            system_settings.set_doubao_api_key(db, body.doubao_api_key or "")
        if "bailian_api_key" in body.model_fields_set:
            system_settings.set_bailian_api_key(db, body.bailian_api_key or "")
        if body.bailian_workspace_id is not None:
            system_settings.set_bailian_workspace_id(db, body.bailian_workspace_id)
        if body.bailian_region is not None:
            system_settings.set_bailian_region(db, body.bailian_region)
        if body.newapi_base_url is not None:
            system_settings.set_newapi_base_url(db, submitted_base_url or "")
        # 令牌区分「未提交」与「提交空串」：前者保留，后者清除。
        if "newapi_admin_token" in body.model_fields_set:
            system_settings.set_newapi_admin_token(db, body.newapi_admin_token or "")
        if body.newapi_admin_user_id is not None:
            system_settings.set_newapi_admin_user_id(
                db, body.newapi_admin_user_id
            )
        if text_model is not None:
            system_settings.set_text_model(db, text_model)
        if image_model is not None:
            system_settings.set_image_model(db, image_model)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"settings": system_settings.snapshot(db)}


@protected.get("/templates")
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


@protected.post("/templates")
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


@protected.get("/styles")
def list_styles(db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(
        select(ArtStyle).order_by(ArtStyle.sort, ArtStyle.id)
    ).all()
    return {"styles": [_style_public(row) for row in rows]}


@protected.post("/styles")
def upsert_style(body: StyleIn, db: Session = Depends(get_db)) -> dict:
    style_id = body.id or _style_slug(body.name)
    style = db.get(ArtStyle, style_id)
    if style is None:
        style = ArtStyle(
            id=style_id,
            name=body.name,
            prompt=body.prompt,
            active=body.active,
            sort=body.sort,
        )
        db.add(style)
    else:
        style.name = body.name
        style.prompt = body.prompt
        style.active = body.active
        style.sort = body.sort
    db.commit()
    db.refresh(style)
    return _style_public(style)


@protected.delete("/styles/{style_id}")
def delete_style(style_id: str, db: Session = Depends(get_db)) -> dict:
    """软删除：置为停用，保留历史任务引用。

    已在任务载荷或历史大纲中使用的画风不会被物理删除，避免旧数据失去名称。
    """
    if not _STYLE_ID_RE.match(style_id or ""):
        raise HTTPException(status_code=400, detail="画风编号不合法")
    style = db.get(ArtStyle, style_id)
    if style is None:
        raise HTTPException(status_code=404, detail="画风不存在")
    style.active = False
    db.commit()
    return {
        "id": style.id,
        "active": style.active,
        "deleted": False,
        "message": "已停用该画风（保留历史引用），公共列表不再展示",
    }


@protected.get("/ledger")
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


@protected.post("/ledger")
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
    return {
        "user_id": user_id,
        "amount": body.amount,
        "balance": result["balance_after"],
        "points_balance": result["balance_after"],
    }
