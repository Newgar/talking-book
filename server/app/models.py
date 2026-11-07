"""SQLAlchemy 2.x 数据模型。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    """统一存 UTC 朴素时间，避免 SQLite 时区解析差异。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def generate_user_id() -> str:
    """生成对外的用户 ID：16 位十六进制，每 4 位用连字符分隔。"""
    raw = uuid.uuid4().hex[:16]
    return "-".join(raw[index : index + 4] for index in range(0, 16, 4))


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 对外用户 ID 与 new-api 令牌名；内部主键 id 保持不变。
    user_id: Mapped[str] = mapped_column(
        String(19), unique=True, index=True, nullable=False
    )
    # 旧字段保留为可空：设备码开户后不再使用邮箱密码登录。
    email: Mapped[str | None] = mapped_column(
        String(200), unique=True, index=True, nullable=True
    )
    password_hash: Mapped[str | None] = mapped_column(String(300), nullable=True)
    role: Mapped[str] = mapped_column(String(20), default="user", nullable=False)
    # balance 为旧版积分列，继续与 points_balance 同步写，避免存量数据割裂。
    balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    device_id: Mapped[str | None] = mapped_column(
        String(128), unique=True, index=True, nullable=True
    )
    label: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    newapi_token_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    newapi_token_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    points_balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pending_points: Mapped[float] = mapped_column(
        Numeric(18, 6), default=0, nullable=False
    )
    is_disabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    machine_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class WalletTxn(Base):
    """用户钱包流水：recharge|consume|adjust，金额单位为积分（带符号）。"""

    __tablename__ = "wallet_txns"
    __table_args__ = (Index("ix_wallet_txns_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_points: Mapped[int] = mapped_column(Integer, nullable=False)
    points_after: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    ref_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ratio_snapshot: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    amount_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class AiUsageLedger(Base):
    """AI 用量明细：每次模型调用一行，保留上游计费快照。"""

    __tablename__ = "ai_usage_ledger"
    __table_args__ = (Index("ix_ai_usage_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    modality: Mapped[str] = mapped_column(String(8), nullable=False)
    model: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    qty: Mapped[float] = mapped_column(Numeric(18, 4), default=0, nullable=False)
    points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    points_after: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    price_snapshot: Mapped[float] = mapped_column(
        Numeric(18, 6), default=0, nullable=False
    )
    upstream_quota: Mapped[float | None] = mapped_column(
        Numeric(18, 6), nullable=True
    )
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    unit: Mapped[str] = mapped_column(String(12), default="", nullable=False)
    price_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    ratio_snapshot: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    cost_points: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class SystemFlag(Base):
    """系统级单值标记（如首个管理员引导状态）。"""

    __tablename__ = "system_flags"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(200), default="", nullable=False)


class CreditLedger(Base):
    __tablename__ = "credit_ledger"
    __table_args__ = (
        UniqueConstraint("task_id", "kind", name="uq_ledger_task_kind"),
        Index("ix_ledger_user_created", "user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (Index("ix_tasks_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    reserved: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    settled: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )


class Price(Base):
    __tablename__ = "prices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), default="page", nullable=False)
    unit_price: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unit_price_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class TemplateMeta(Base):
    __tablename__ = "templates"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(20), default="book", nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ArtStyle(Base):
    """绘本书画风字典：公共接口只暴露 active 项。"""

    __tablename__ = "art_styles"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class BailianVoice(Base):
    """百炼自定义音色：按用户 + 参考音频内容寻址，创建后不删除。

    同一用户、同一参考音频、同一目标模型只创建一次；``status`` 取值
    ``creating`` / ``ok`` / ``failed``，只有 ``ok`` 可用于合成。
    """

    __tablename__ = "bailian_voices"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "fingerprint",
            "target_model",
            name="uq_bailian_voice_owner",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    target_model: Mapped[str] = mapped_column(String(64), nullable=False)
    prefix: Mapped[str | None] = mapped_column(String(10), nullable=True)
    voice_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    voice_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="creating", nullable=False)
    sample_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    sample_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # 每成功发起一次上游创建就 +1；重建时用作扣费幂等引用。
    create_seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    create_cost_yuan: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # 是否被角色引用；由 win_py 的全量同步维护。
    bound: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    bound_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TaskType:
    OUTLINE = "outline"
    IMAGE = "image"
    TTS = "tts"
    PROMPT = "prompt"

    ALL = (OUTLINE, IMAGE, TTS, PROMPT)


class TaskStatus:
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

    ALL = (PENDING, RUNNING, DONE, FAILED, CANCELLED)


def mask_device_id(device_id: str | None) -> str | None:
    """设备码脱敏：只保留首尾各 4 位，不回显完整设备码。"""
    if not device_id:
        return None
    if len(device_id) <= 8:
        return "*" * len(device_id)
    return f"{device_id[:4]}{'*' * (len(device_id) - 8)}{device_id[-4:]}"


def user_nickname(user: User) -> str:
    return (user.label or "").strip() or f"点读书用户{user.id}"


def user_public(user: User) -> dict:
    return {
        "id": user.id,
        "user_id": user.user_id,
        "nickname": user_nickname(user),
        "label": user.label,
        "role": user.role,
        "device_id_masked": mask_device_id(user.device_id),
        "points_balance": user.points_balance,
        "balance": user.points_balance,
        "newapi_token_id": user.newapi_token_id,
        "is_disabled": user.is_disabled,
        "created_at": user.created_at.isoformat(timespec="seconds") + "Z",
    }


def ledger_public(entry: CreditLedger) -> dict:
    return {
        "id": entry.id,
        "user_id": entry.user_id,
        "task_id": entry.task_id,
        "kind": entry.kind,
        "amount": entry.amount,
        "balance_after": entry.balance_after,
        "reason": entry.reason,
        "created_at": entry.created_at.isoformat(timespec="seconds") + "Z",
    }


def wallet_txn_public(txn: WalletTxn) -> dict:
    return {
        "id": txn.id,
        "user_id": txn.user_id,
        "type": txn.type,
        "amount_points": txn.amount_points,
        "points_after": txn.points_after,
        "amount_yuan": float(txn.amount_yuan or 0),
        "ratio_snapshot": int(txn.ratio_snapshot or 0),
        "note": txn.note,
        "ref_task_id": txn.ref_task_id,
        "created_at": txn.created_at.isoformat(timespec="seconds") + "Z",
    }


#: 百炼自定义音色（voice-enrollment）的模型名前缀，用于区分音色生成与普通语音合成。
VOICE_ENROLLMENT_PREFIX = "voice-enrollment"


def usage_type(entry) -> str:
    """把用量记录归类为后台展示用的四种类型。

    - ``image`` → 图片生成；
    - ``tts`` 且模型以 voice-enrollment 开头 → 音色生成，其余 → 音频生成；
    - 其它（含 ``text``）→ 文本生成。
    """
    modality = (getattr(entry, "modality", "") or "").strip().lower()
    model = (getattr(entry, "model", "") or "").strip()
    if modality == "image":
        return "image"
    if modality == "tts":
        if model.startswith(VOICE_ENROLLMENT_PREFIX):
            return "voice"
        return "audio"
    return "text"


USAGE_TYPE_LABELS = {
    "text": "文本生成",
    "image": "图片生成",
    "audio": "音频生成",
    "voice": "音色生成",
}


def usage_public(entry: AiUsageLedger) -> dict:
    points = entry.points
    cost_points = float(entry.cost_points or 0)
    entry_type = usage_type(entry)
    return {
        "id": entry.id,
        "user_id": entry.user_id,
        "task_id": entry.task_id,
        "modality": entry.modality,
        "model": entry.model,
        "type": entry_type,
        "type_label": USAGE_TYPE_LABELS[entry_type],
        "qty": float(entry.qty or 0),
        "unit": entry.unit or "",
        "points": points,
        "points_after": entry.points_after,
        "price_snapshot": float(entry.price_snapshot or 0),
        "price_yuan": float(entry.price_yuan or 0),
        "ratio_snapshot": int(entry.ratio_snapshot or 0),
        "cost_yuan": float(entry.cost_yuan or 0),
        "cost_points": cost_points,
        "margin_points": round(points - cost_points, 4),
        "margin_yuan": round(
            (points - cost_points) / entry.ratio_snapshot
            if (entry.ratio_snapshot or 0) > 0
            else 0.0,
            6,
        ),
        "upstream_quota": (
            float(entry.upstream_quota) if entry.upstream_quota is not None else None
        ),
        "prompt_tokens": entry.prompt_tokens,
        "completion_tokens": entry.completion_tokens,
        "request_id": entry.request_id,
        "created_at": entry.created_at.isoformat(timespec="seconds") + "Z",
    }


def task_public(task: Task, include_result: bool = True) -> dict:
    import json

    result = None
    if task.result_json:
        try:
            result = json.loads(task.result_json)
        except json.JSONDecodeError:
            result = None
    data = {
        "task_id": task.id,
        "type": task.type,
        "status": task.status,
        "progress": task.progress,
        "error": task.error,
        "reserved": task.reserved,
        "settled": task.settled,
        "created_at": task.created_at.isoformat(timespec="seconds") + "Z",
        "updated_at": task.updated_at.isoformat(timespec="seconds") + "Z",
    }
    if include_result:
        data["result"] = result
    else:
        assets = (result or {}).get("assets") if isinstance(result, dict) else None
        data["assets"] = assets or []
    return data


def price_public(price: Price) -> dict:
    return {
        "kind": price.kind,
        "unit": price.unit,
        "unit_price_yuan": float(price.unit_price_yuan or 0),
        "unit_price": price.unit_price,
        "active": price.active,
    }
