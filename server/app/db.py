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
    settings.voice_dir.mkdir(parents=True, exist_ok=True)


def init_db() -> None:
    from . import models  # noqa: F401  确保模型已注册
    from .billing import system_settings

    ensure_storage()
    Base.metadata.create_all(bind=engine)
    migrate_sqlite()
    seed_defaults()
    # 后台存在库里的语音出口与密钥，启动时同步到进程环境。
    with SessionLocal() as db:
        system_settings.apply_to_env(db)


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
        "user_id": "VARCHAR(19)",
        "device_id": "VARCHAR(128)",
        "label": "VARCHAR(100) NOT NULL DEFAULT ''",
        "newapi_token_id": "INTEGER",
        "newapi_token_key": "VARCHAR(255)",
        "points_balance": "INTEGER NOT NULL DEFAULT 0",
        "pending_points": "NUMERIC(18, 6) NOT NULL DEFAULT 0",
        "is_disabled": "BOOLEAN NOT NULL DEFAULT 0",
    }
    table_additions = {
        "prices": {
            "unit_price_yuan": "FLOAT NOT NULL DEFAULT 0",
            "unit_price": "INTEGER NOT NULL DEFAULT 0",
        },
        "ai_usage_ledger": {
            "unit": "VARCHAR(12) NOT NULL DEFAULT ''",
            "price_yuan": "FLOAT NOT NULL DEFAULT 0",
            "ratio_snapshot": "INTEGER NOT NULL DEFAULT 0",
            "cost_yuan": "FLOAT NOT NULL DEFAULT 0",
            "cost_points": "FLOAT NOT NULL DEFAULT 0",
        },
        "wallet_txns": {
            "ratio_snapshot": "INTEGER NOT NULL DEFAULT 0",
            "amount_yuan": "FLOAT NOT NULL DEFAULT 0",
        },
        "bailian_voices": {
            "create_seq": "INTEGER NOT NULL DEFAULT 0",
            "voice_prompt": "TEXT",
            "bound": "BOOLEAN NOT NULL DEFAULT 0",
            "bound_at": "DATETIME",
            "deleted_at": "DATETIME",
        },
    }
    with engine.begin() as conn:
        columns = _sqlite_columns(conn, "users")
        if columns:
            added_points = "points_balance" not in columns
            for name, ddl in additions.items():
                if name not in columns:
                    conn.exec_driver_sql(f"ALTER TABLE users ADD COLUMN {name} {ddl}")
            # 历史用户补齐对外 ID：先补值再建唯一索引，避免空串或 NULL 冲突。
            from .models import generate_user_id

            legacy_ids = conn.exec_driver_sql(
                "SELECT id FROM users WHERE user_id IS NULL OR user_id = ''"
            ).fetchall()
            if legacy_ids:
                used = {
                    str(row[0])
                    for row in conn.exec_driver_sql(
                        "SELECT user_id FROM users "
                        "WHERE user_id IS NOT NULL AND user_id <> ''"
                    ).fetchall()
                }
                for (row_id,) in legacy_ids:
                    value = generate_user_id()
                    while value in used:
                        value = generate_user_id()
                    used.add(value)
                    conn.exec_driver_sql(
                        "UPDATE users SET user_id = ? WHERE id = ?",
                        (value, row_id),
                    )
            conn.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_user_id "
                "ON users (user_id)"
            )
            conn.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_device_id "
                "ON users (device_id)"
            )
            if added_points and "balance" in columns:
                conn.exec_driver_sql(
                    "UPDATE users SET points_balance = balance WHERE points_balance = 0"
                )
        for table, extra in table_additions.items():
            present = _sqlite_columns(conn, table)
            if not present:
                continue
            for name, ddl in extra.items():
                if name not in present:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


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
        (
            "watercolor",
            "水彩",
            "soft watercolor illustration, translucent washes, visible paper texture, gentle edges",
            3,
        ),
        (
            "storybook",
            "手绘绘本",
            "hand-drawn children's storybook illustration, warm palette, soft pencil and gouache texture",
            4,
        ),
        (
            "ink",
            "国风",
            "Chinese ink-wash illustration, elegant brush strokes, rice paper texture, muted traditional palette",
            5,
        ),
        (
            "comic",
            "卡通描边",
            "comic-style illustration, bold clean outlines, vibrant flat colors, dynamic shapes",
            6,
        ),
        (
            "clay",
            "黏土",
            "claymation style, soft clay texture, rounded handmade shapes, studio lighting",
            7,
        ),
        (
            "oil",
            "油画",
            "oil painting illustration, rich textured brush strokes, warm layered colors",
            8,
        ),
    ]
    default_prices = {
        "image": ("image", 0.12),
        "text": ("mtoken", 50.0),
        "audio": ("second", 0.05),
    }
    legacy_kinds = {"outline", "prompt", "tts"}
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
        existing = {p.kind: p for p in db.scalars(select(Price)).all()}
        # 文本计费单位从「千 token」改为「百万 token」：单价 ×1000，避免少收 1000 倍。
        for row in existing.values():
            if row.unit == "ktoken":
                row.unit = "mtoken"
                row.unit_price_yuan = round(float(row.unit_price_yuan or 0) * 1000, 6)
        flag = db.get(SystemFlag, "points_per_yuan")
        try:
            ratio = int(flag.value) if flag is not None else 100
        except (TypeError, ValueError):
            ratio = 100
        if ratio <= 0:
            ratio = 100
        for kind, (unit, yuan) in default_prices.items():
            row = existing.get(kind)
            if row is None:
                db.add(Price(kind=kind, unit=unit, unit_price_yuan=yuan, active=True))
                continue
            row.unit = unit
            row.active = True
            if not row.unit_price_yuan:
                # 老库只有积分价：按当前比例折算成元。
                legacy_points = int(row.unit_price or 0)
                row.unit_price_yuan = (
                    round(legacy_points / ratio, 6) if legacy_points > 0 else yuan
                )
        for kind in legacy_kinds:
            row = existing.get(kind)
            if row is not None:
                row.active = False
        # 旧版按 page / call 计价的条目已废弃，直接删除，避免有人误用。
        db.query(Price).filter(Price.unit.in_(("page", "call"))).delete(
            synchronize_session=False
        )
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
        default_flags = {
            "points_per_yuan": "100",
            "audio_cost_yuan_per_second": "0.01667",
            "audio_concurrency": "5",
            "audio_min_seconds": "2",
            "image_concurrency": "3",
            "voice_create_cost_yuan": "0.01",
            "bailian_tts_input_yuan_per_mtoken": "1.5",
            "bailian_tts_output_yuan_per_mtoken": "12",
        }
        for name, value in default_flags.items():
            if db.get(SystemFlag, name) is None:
                db.add(SystemFlag(name=name, value=value))
        seed_admin(db)
        db.commit()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_price(db: Session, kind: str) -> tuple[str, float]:
    """返回 (计量单位, 用户单价元)；未配置时回退到内置默认值。"""
    from .models import Price

    price = db.scalar(select(Price).where(Price.kind == kind, Price.active.is_(True)))
    if price is not None:
        return price.unit, float(price.unit_price_yuan or 0)
    fallback = {
        "image": ("image", 0.12),
        "text": ("ktoken", 0.006),
        "audio": ("second", 0.05),
    }
    return fallback.get(kind, ("call", 0.0))
