"""账号创建：空库首个注册用户自动成为管理员。"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .db import SessionLocal, engine
from .models import User, utcnow
from .security import hash_password

BOOTSTRAP_FLAG = "bootstrap_admin"


class EmailAlreadyExists(Exception):
    """邮箱已被注册。"""


def create_user(email: str, password: str) -> User:
    """在单个事务里判定角色并插入用户。

    SQLite 使用 ``BEGIN IMMEDIATE`` 串行化写入；其他数据库锁定 ``system_flags``
    中的引导标记行。并发注册时最多只有一个请求能观察到空用户表，
    因此最多产生一个自动管理员。
    """
    password_hash = hash_password(password)
    created_at = utcnow().isoformat(sep=" ")
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            conn.execute(
                text("SELECT value FROM system_flags WHERE name = :name FOR UPDATE"),
                {"name": BOOTSTRAP_FLAG},
            )
        user_count = int(
            conn.execute(text("SELECT COUNT(*) FROM users")).scalar_one()
        )
        role = "admin" if user_count == 0 else "user"
        try:
            inserted = conn.execute(
                text(
                    "INSERT INTO users "
                    "(email, password_hash, role, balance, machine_hash, created_at) "
                    "VALUES (:email, :password_hash, :role, 0, NULL, :created_at)"
                ),
                {
                    "email": email,
                    "password_hash": password_hash,
                    "role": role,
                    "created_at": created_at,
                },
            )
        except IntegrityError as exc:
            conn.rollback()
            raise EmailAlreadyExists("该邮箱已注册") from exc
        user_id = int(inserted.lastrowid)
        if role == "admin":
            conn.execute(
                text("UPDATE system_flags SET value = :value WHERE name = :name"),
                {"value": str(user_id), "name": BOOTSTRAP_FLAG},
            )
        conn.commit()

    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None:  # pragma: no cover - 插入成功后不应发生
            raise RuntimeError("用户创建后读取失败")
        return user
