"""积分账本：reserve → settle / refund，并同步用户钱包流水与 AI 用量明细。

设计要点：
- 所有写操作都在数据库事务内完成；SQLite 使用 ``BEGIN IMMEDIATE`` 拿到写锁，
  其他数据库使用行锁（``SELECT ... FOR UPDATE``）。
- 余额（``users.points_balance``）不允许为负。
- ``credit_ledger`` 只追加，``(task_id, kind)`` 唯一索引保证同一任务同一操作只记一次；
  它负责预扣/结算幂等，用户侧展示读 ``wallet_txns``。
- 结算写 1 条 ``wallet_txns(consume)`` 与每个模型调用 1 条 ``ai_usage_ledger``；
  退款写 1 条 ``wallet_txns(adjust)``。
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from sqlalchemy import text

from ..db import engine

logger = logging.getLogger("diandushu.credits")

_balance_hook: Callable[[int], None] | None = None


def set_balance_hook(hook: Callable[[int], None] | None) -> None:
    """注册余额变动钩子（例如同步 new-api 令牌额度）；传 None 清除。"""
    global _balance_hook
    _balance_hook = hook


def _notify_balance_change(user_id: int) -> None:
    """余额已落库后通知钩子；钩子失败只记日志，绝不影响积分操作。"""
    hook = _balance_hook
    if hook is None:
        return
    try:
        hook(user_id)
    except Exception as exc:  # noqa: BLE001 - 钩子是 best-effort
        logger.warning("余额变动钩子执行失败 user=%s: %s", user_id, exc)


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
    statement = "SELECT points_balance FROM users WHERE id = :uid"
    if for_update and engine.dialect.name != "sqlite":
        statement += " FOR UPDATE"
    row = conn.execute(text(statement), {"uid": user_id}).first()
    if row is None:
        raise CreditError("用户不存在")
    return int(row[0] or 0)


def _set_balance(conn, user_id: int, balance: int) -> None:
    # balance 是旧版列，保持同步，避免存量客户端读到旧值。
    conn.execute(
        text(
            "UPDATE users SET points_balance = :balance, balance = :balance "
            "WHERE id = :uid"
        ),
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


def _ratio(conn) -> int:
    """当前积分比例；只在写流水时读取，余额本身始终是积分。"""
    row = conn.execute(
        text("SELECT value FROM system_flags WHERE name = 'points_per_yuan'")
    ).first()
    try:
        value = int(float(row[0])) if row is not None else 100
    except (TypeError, ValueError):
        value = 100
    return value if value > 0 else 100


def _append_wallet(
    conn,
    user_id: int,
    txn_type: str,
    amount: int,
    points_after: int,
    note: str,
    ref_task_id: str | None = None,
) -> None:
    ratio = _ratio(conn)
    amount_yuan = round(amount / ratio, 6)
    conn.execute(
        text(
            "INSERT INTO wallet_txns "
            "(user_id, type, amount_points, points_after, note, ref_task_id, "
            " ratio_snapshot, amount_yuan, created_at) "
            "VALUES (:uid, :type, :amount, :points_after, :note, :ref_task_id, "
            " :ratio, :amount_yuan, :created_at)"
        ),
        {
            "uid": user_id,
            "type": txn_type,
            "amount": amount,
            "points_after": points_after,
            "note": note,
            "ref_task_id": ref_task_id,
            "ratio": ratio,
            "amount_yuan": amount_yuan,
            "created_at": _now_text(),
        },
    )


def _append_usage(
    conn,
    user_id: int,
    task_id: str | None,
    points_after: int,
    usage: dict[str, Any],
) -> None:
    ratio = int(usage.get("ratio_snapshot") or 0) or _ratio(conn)
    price_yuan = usage.get("price_yuan")
    if price_yuan is None:
        price_yuan = usage.get("price_snapshot") or 0
    price_yuan = float(price_yuan)
    conn.execute(
        text(
            "INSERT INTO ai_usage_ledger "
            "(user_id, task_id, modality, model, qty, points, points_after, "
            " price_snapshot, price_yuan, ratio_snapshot, cost_yuan, cost_points, "
            " unit, upstream_quota, prompt_tokens, completion_tokens, "
            " request_id, created_at) "
            "VALUES (:uid, :tid, :modality, :model, :qty, :points, :points_after, "
            " :price_snapshot, :price_yuan, :ratio_snapshot, :cost_yuan, :cost_points, "
            " :unit, :upstream_quota, :prompt_tokens, :completion_tokens, "
            " :request_id, :created_at)"
        ),
        {
            "uid": user_id,
            "tid": task_id,
            "modality": str(usage.get("modality") or "text")[:8],
            "model": str(usage.get("model") or "")[:100],
            "qty": float(usage.get("qty") or 0),
            "points": int(usage.get("points") or 0),
            "points_after": points_after,
            "price_snapshot": price_yuan,
            "price_yuan": price_yuan,
            "ratio_snapshot": ratio,
            "cost_yuan": float(usage.get("cost_yuan") or 0),
            "cost_points": float(usage.get("cost_points") or 0),
            "unit": str(usage.get("unit") or "")[:12],
            "upstream_quota": (
                float(usage["upstream_quota"])
                if usage.get("upstream_quota") is not None
                else None
            ),
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "request_id": (
                str(usage["request_id"])[:200]
                if usage.get("request_id") is not None
                else None
            ),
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
        _notify_balance_change(user_id)
        return {
            "task_id": task_id,
            "amount": amount,
            "balance_after": balance_after,
            "idempotent": False,
        }


def settle(
    user_id: int,
    task_id: str,
    actual: int,
    reason: str = "任务结算",
    usage: Iterable[dict[str, Any]] | None = None,
) -> dict:
    """按实际用量结算，退回预扣与实际之间的差额，并写钱包/用量账本。"""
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
        _append_wallet(conn, user_id, "consume", -actual, balance_after, reason, task_id)
        for item in usage or []:
            if isinstance(item, dict):
                _append_usage(conn, user_id, task_id, balance_after, item)
        conn.commit()
        _notify_balance_change(user_id)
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
        _append_wallet(conn, user_id, "adjust", reserved, balance_after, reason, task_id)
        conn.commit()
        _notify_balance_change(user_id)
        return {
            "task_id": task_id,
            "refund": reserved,
            "balance_after": balance_after,
            "idempotent": False,
        }


def adjust(
    user_id: int,
    amount: int,
    reason: str = "管理员调整",
    txn_type: str | None = None,
) -> dict:
    """管理员调整余额，支持正负；正数记为 recharge，负数记为 adjust。"""
    if amount == 0:
        raise CreditError("调整金额不能为 0")
    with engine.connect() as conn:
        _begin(conn)
        balance = _balance(conn, user_id, for_update=True)
        balance_after = balance + amount
        if balance_after < 0:
            raise InsufficientCredits("调整后余额不能为负")
        _set_balance(conn, user_id, balance_after)
        _append_ledger(conn, user_id, None, "adjust", amount, balance_after, reason)
        _append_wallet(
            conn,
            user_id,
            txn_type or ("recharge" if amount > 0 else "adjust"),
            amount,
            balance_after,
            reason,
            None,
        )
        conn.commit()
        _notify_balance_change(user_id)
        return {"amount": amount, "balance_after": balance_after}


def recharge(user_id: int, amount: int, reason: str = "充值") -> dict:
    if amount <= 0:
        raise CreditError("充值金额必须大于 0")
    return adjust(user_id, amount, reason, txn_type="recharge")


def balance_of(user_id: int) -> int:
    with engine.connect() as conn:
        return _balance(conn, user_id)
