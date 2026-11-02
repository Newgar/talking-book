"""积分账本：reserve → settle / refund。

设计要点：
- 所有写操作都在数据库事务内完成；SQLite 使用 ``BEGIN IMMEDIATE`` 拿到写锁，
  其他数据库使用行锁（``SELECT ... FOR UPDATE``）。
- 余额不允许为负。
- 流水只追加，``(task_id, kind)`` 唯一索引保证同一任务同一操作只记一次。
- 函数接收 user_id，方便后台任务在独立会话/线程中调用。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import text

from ..db import engine


class CreditError(Exception):
    """积分操作失败。"""


class InsufficientCredits(CreditError):
    """余额不足。"""


class ReservationNotFound(CreditError):
    """找不到预扣记录。"""


def _now_text() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")


def _begin(conn) -> None:
    if engine.dialect.name == "sqlite":
        conn.exec_driver_sql("BEGIN IMMEDIATE")


def _balance(conn, user_id: int, for_update: bool = False) -> int:
    statement = "SELECT balance FROM users WHERE id = :uid"
    if for_update and engine.dialect.name != "sqlite":
        statement += " FOR UPDATE"
    row = conn.execute(text(statement), {"uid": user_id}).first()
    if row is None:
        raise CreditError("用户不存在")
    return int(row[0])


def _set_balance(conn, user_id: int, balance: int) -> None:
    conn.execute(
        text("UPDATE users SET balance = :balance WHERE id = :uid"),
        {"balance": balance, "uid": user_id},
    )


def _find_ledger(conn, task_id: str, kind: str):
    return conn.execute(
        text(
            "SELECT id, amount, balance_after FROM credit_ledger "
            "WHERE task_id = :tid AND kind = :kind LIMIT 1"
        ),
        {"tid": task_id, "kind": kind},
    ).first()


def _append_ledger(
    conn,
    user_id: int,
    task_id: str | None,
    kind: str,
    amount: int,
    balance_after: int,
    reason: str,
) -> None:
    conn.execute(
        text(
            "INSERT INTO credit_ledger "
            "(user_id, task_id, kind, amount, balance_after, reason, created_at) "
            "VALUES (:uid, :tid, :kind, :amount, :balance_after, :reason, :created_at)"
        ),
        {
            "uid": user_id,
            "tid": task_id,
            "kind": kind,
            "amount": amount,
            "balance_after": balance_after,
            "reason": reason,
            "created_at": _now_text(),
        },
    )


def reserve(user_id: int, amount: int, task_id: str, reason: str = "任务预扣") -> dict:
    """预扣积分。同一 task_id 重复调用只生效一次。"""
    if amount < 0:
        raise CreditError("预扣金额不能为负")
    with engine.connect() as conn:
        _begin(conn)
        existing = _find_ledger(conn, task_id, "reserve")
        if existing is not None:
            conn.commit()
            return {
                "task_id": task_id,
                "amount": -int(existing[1]),
                "balance_after": int(existing[2]),
                "idempotent": True,
            }
        balance = _balance(conn, user_id, for_update=True)
        if balance < amount:
            raise InsufficientCredits(
                f"积分不足：需要 {amount}，当前余额 {balance}"
            )
        balance_after = balance - amount
        _set_balance(conn, user_id, balance_after)
        _append_ledger(conn, user_id, task_id, "reserve", -amount, balance_after, reason)
        conn.commit()
        return {
            "task_id": task_id,
            "amount": amount,
            "balance_after": balance_after,
            "idempotent": False,
        }


def settle(user_id: int, task_id: str, actual: int, reason: str = "任务结算") -> dict:
    """按实际用量结算，退回预扣与实际之间的差额。"""
    if actual < 0:
        raise CreditError("结算金额不能为负")
    with engine.connect() as conn:
        _begin(conn)
        existing = _find_ledger(conn, task_id, "settle")
        if existing is not None:
            conn.commit()
            return {
                "task_id": task_id,
                "actual": None,
                "refund": int(existing[1]),
                "balance_after": int(existing[2]),
                "idempotent": True,
            }
        if _find_ledger(conn, task_id, "refund") is not None:
            raise CreditError("任务已退款，不能结算")
        reserved_row = _find_ledger(conn, task_id, "reserve")
        if reserved_row is None:
            raise ReservationNotFound("未找到该任务的预扣记录")
        reserved = -int(reserved_row[1])
        refund_amount = reserved - actual
        balance = _balance(conn, user_id, for_update=True)
        if refund_amount < 0 and balance < -refund_amount:
            raise InsufficientCredits(
                f"结算需补扣 {-refund_amount}，当前余额 {balance} 不足"
            )
        balance_after = balance + refund_amount
        _set_balance(conn, user_id, balance_after)
        _append_ledger(
            conn, user_id, task_id, "settle", refund_amount, balance_after, reason
        )
        conn.commit()
        return {
            "task_id": task_id,
            "actual": actual,
            "refund": refund_amount,
            "balance_after": balance_after,
            "idempotent": False,
        }


def refund(user_id: int, task_id: str, reason: str = "任务失败退款") -> dict:
    """全额退回预扣。重复调用只生效一次。"""
    with engine.connect() as conn:
        _begin(conn)
        existing = _find_ledger(conn, task_id, "refund")
        if existing is not None:
            conn.commit()
            return {
                "task_id": task_id,
                "refund": int(existing[1]),
                "balance_after": int(existing[2]),
                "idempotent": True,
            }
        if _find_ledger(conn, task_id, "settle") is not None:
            raise CreditError("任务已结算，不能退款")
        reserved_row = _find_ledger(conn, task_id, "reserve")
        if reserved_row is None:
            raise ReservationNotFound("未找到该任务的预扣记录")
        reserved = -int(reserved_row[1])
        balance = _balance(conn, user_id, for_update=True)
        balance_after = balance + reserved
        _set_balance(conn, user_id, balance_after)
        _append_ledger(
            conn, user_id, task_id, "refund", reserved, balance_after, reason
        )
        conn.commit()
        return {
            "task_id": task_id,
            "refund": reserved,
            "balance_after": balance_after,
            "idempotent": False,
        }


def adjust(user_id: int, amount: int, reason: str = "管理员调整") -> dict:
    """管理员调整余额，支持正负；不产生负余额。"""
    with engine.connect() as conn:
        _begin(conn)
        balance = _balance(conn, user_id, for_update=True)
        balance_after = balance + amount
        if balance_after < 0:
            raise InsufficientCredits("调整后余额不能为负")
        _set_balance(conn, user_id, balance_after)
        _append_ledger(conn, user_id, None, "adjust", amount, balance_after, reason)
        conn.commit()
        return {"amount": amount, "balance_after": balance_after}


def balance_of(user_id: int) -> int:
    with engine.connect() as conn:
        return _balance(conn, user_id)
