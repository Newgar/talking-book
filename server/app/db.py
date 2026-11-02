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
    seed_defaults()


def seed_defaults() -> None:
    from .models import Price, SystemFlag, TemplateMeta

    default_prices = {
        "outline": ("page", 5),
        "image": ("page", 10),
        "tts": ("page", 8),
        "prompt": ("call", 2),
    }
    with SessionLocal() as db:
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
