"""账号：设备码自动开户与后台管理员种子。"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .models import User, WalletTxn, generate_user_id, utcnow
from .providers import newapi_admin
from .security import hash_password

logger = logging.getLogger(__name__)


def provision_user_token(user: User, db: Session) -> None:
    """为用户预建/迁移 new-api 令牌；失败只记日志，绝不影响开户。"""
    try:
        newapi_admin.ensure_user_token(user, db)
    except Exception as exc:  # noqa: BLE001 - 预建令牌不能阻塞账号创建
        logger.warning("为用户 %s 预建 new-api 令牌失败：%s", user.id, exc)


def admin_email() -> str:
    return f"{settings.admin_username.strip() or 'admin'}@admin.local"


def seed_admin(db: Session) -> User:
    """首次启动种子管理员；账号密码以环境变量为准，库里只留占位账号。"""
    email = admin_email()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            email=email,
            password_hash=hash_password(settings.admin_password or "admin123"),
            user_id=generate_user_id(),
            role="admin",
            label="管理员",
            points_balance=0,
            balance=0,
            is_disabled=False,
        )
        db.add(user)
        db.flush()
    elif user.role != "admin":
        user.role = "admin"
    return user


def find_admin(db: Session) -> User | None:
    return db.scalar(select(User).where(User.email == admin_email()))


def _device_email(device_id: str) -> str:
    # 老库 email/password_hash 可能仍是 NOT NULL，写入占位值保证兼容；不再用于登录。
    return f"device-{device_id}@device.local"


def get_or_create_device_user(
    db: Session, device_id: str, label: str | None = None
) -> tuple[User, bool]:
    """按 device_id 幂等开户；首次创建赠送 INITIAL_POINTS。"""
    existing = db.scalar(select(User).where(User.device_id == device_id))
    if existing is not None:
        if label and not existing.label:
            existing.label = label[:100]
            db.commit()
            db.refresh(existing)
        return existing, False

    user = User(
        email=_device_email(device_id),
        password_hash="",
        user_id=generate_user_id(),
        role="user",
        device_id=device_id,
        label=(label or "")[:100],
        points_balance=max(0, settings.initial_points),
        balance=max(0, settings.initial_points),
        is_disabled=False,
    )
    db.add(user)
    try:
        db.flush()
        if user.points_balance:
            db.add(
                WalletTxn(
                    user_id=user.id,
                    type="recharge",
                    amount_points=user.points_balance,
                    points_after=user.points_balance,
                    note="设备首次注册赠送",
                    ref_task_id=None,
                    created_at=utcnow(),
                )
            )
        db.commit()
        db.refresh(user)
        provision_user_token(user, db)
        return user, True
    except IntegrityError:
        # 并发开户：另一个请求已插入同一 device_id，回退为幂等读取。
        db.rollback()
        user = db.scalar(select(User).where(User.device_id == device_id))
        if user is None:
            raise
        return user, False
