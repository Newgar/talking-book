"""数据库引擎、会话与初始化。"""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def _sqlite_path(url: str) -> Path | None:
    """从 sqlite URL 中取出文件路径，便于提前建目录。"""
    match = re.match(r"^sqlite:///(.+)$", url)
    if not match:
        return None
    raw = match.group(1)
    if raw in {":memory:", ""}:
        return None
    return Path(raw)


def _make_engine():
    url = settings.database_url
    connect_args = {}
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False, "timeout": 30}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - 由 sqlite 驱动触发
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
        finally:
            cursor.close()


def ensure_storage() -> None:
    path = _sqlite_path(settings.database_url)
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
    settings.asset_dir.mkdir(parents=True, exist_ok=True)


def init_db() -> None:
    from . import models  # noqa: F401  确保模型已注册

    ensure_storage()
    Base.metadata.create_all(bind=engine)
    migrate_sqlite()
    seed_defaults()


def _sqlite_columns(conn, table: str) -> set[str]:
    try:
        rows = conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
    except Exception:  # noqa: BLE001 - 表不存在时由 create_all 负责
        return set()
    return {str(row[1]) for row in rows}


def migrate_sqlite() -> None:
    """SQLite 轻量迁移：缺列则 ALTER TABLE，不引入 Alembic。

    老库的 users 表只有 balance，没有设备码 / newapi 令牌 / points_balance；
    新库由 create_all 直接建全列，这里只补齐存量库。
    """
    if not settings.database_url.startswith("sqlite"):
        return
    additions = {
        "device_id": "VARCHAR(128)",
        "label": "VARCHAR(100) NOT NULL DEFAULT ''",
        "newapi_token_id": "INTEGER",
        "newapi_token_key": "VARCHAR(255)",
        "points_balance": "INTEGER NOT NULL DEFAULT 0",
        "pending_points": "NUMERIC(18, 6) NOT NULL DEFAULT 0",
        "is_disabled": "BOOLEAN NOT NULL DEFAULT 0",
    }
    with engine.begin() as conn:
        columns = _sqlite_columns(conn, "users")
        if not columns:
            return
        added_points = "points_balance" not in columns
        for name, ddl in additions.items():
            if name not in columns:
                conn.exec_driver_sql(f"ALTER TABLE users ADD COLUMN {name} {ddl}")
        conn.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_device_id "
            "ON users (device_id)"
        )
        if added_points and "balance" in columns:
            conn.exec_driver_sql(
                "UPDATE users SET points_balance = balance WHERE points_balance = 0"
            )


def seed_defaults() -> None:
    from .accounts import seed_admin
    from .models import ArtStyle, Price, SystemFlag, TemplateMeta

    default_styles = [
        ("3d", "3D", "3D cartoon character, soft shading, clean render", 0),
        (
            "modern",
            "现代",
            "modern flat illustration, clean shapes, subtle gradients",
            1,
        ),
        ("flat", "平面", "flat 2D vector illustration, bold outlines, solid colors", 2),
    ]
    default_prices = {
        "outline": ("page", 5),
        "image": ("page", 10),
        "tts": ("page", 8),
        "prompt": ("call", 2),
    }
    with SessionLocal() as db:
        for style_id, name, prompt, sort in default_styles:
            if db.get(ArtStyle, style_id) is None:
                db.add(
                    ArtStyle(
                        id=style_id,
                        name=name,
                        prompt=prompt,
                        active=True,
                        sort=sort,
                    )
                )
        existing = {p.kind for p in db.scalars(select(Price)).all()}
        for kind, (unit, unit_price) in default_prices.items():
            if kind not in existing:
                db.add(Price(kind=kind, unit=unit, unit_price=unit_price, active=True))
        if db.get(TemplateMeta, "peppa-zoo") is None:
            db.add(
                TemplateMeta(
                    id="peppa-zoo",
                    name="小猪佩奇·动物园",
                    version=1,
                    sha256="0" * 64,
                    kind="book",
                    active=True,
                )
            )
        if db.get(SystemFlag, "bootstrap_admin") is None:
            db.add(SystemFlag(name="bootstrap_admin", value=""))
        seed_admin(db)
        db.commit()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_price(db: Session, kind: str) -> tuple[str, int]:
    """返回 (单位, 单价)；未配置时回退到内置默认值。"""
    from .models import Price

    price = db.scalar(select(Price).where(Price.kind == kind, Price.active.is_(True)))
    if price is not None:
        return price.unit, price.unit_price
    fallback = {"outline": ("page", 5), "image": ("page", 10), "tts": ("page", 8), "prompt": ("call", 2)}
    return fallback.get(kind, ("call", 1))
