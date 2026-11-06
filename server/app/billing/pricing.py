"""计价：把用量换算成「扣多少积分」和「成本多少元」。

定价以元为真值；余额以积分为真值。``points_per_yuan`` 只在换算时刻生效。
"""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy.orm import Session

from ..db import get_price
from . import system_settings

#: 任务类型 -> 价格项。大纲和提示词都算文本。
TASK_PRICE_KIND = {
    "outline": "text",
    "prompt": "text",
    "image": "image",
    "tts": "audio",
}

#: 各价格项的计量单位（与价格行的 unit 保持一致）。
UNIT_BY_KIND = {
    "image": "image",
    "text": "mtoken",
    "audio": "second",
}


def price_kind(task_type: str) -> str:
    return TASK_PRICE_KIND.get(task_type, task_type)


def quote(
    db: Session,
    kind: str,
    qty: float,
    cost_yuan: float | None = None,
) -> dict[str, Any]:
    """按用量报价。

    - 用户扣费 = ceil(计费量 × 元单价 × 比例)
    - 成本只在语音上有（元/秒）
    - 语音的计费量不低于“最小计费秒数”，成本按实际秒数
    - 传入 ``cost_yuan`` 时直接覆盖成本（百炼按 token 计价）
    """
    unit, price_yuan = get_price(db, kind)
    ratio = system_settings.points_per_yuan(db)
    qty = max(0.0, float(qty or 0))

    billed = qty
    if kind == "audio":
        billed = max(qty, system_settings.audio_min_seconds(db))

    # 减去极小量，避免 0.1+0.2 之类的浮点误差把整数ceil成 +1。
    points = int(math.ceil(billed * price_yuan * ratio - 1e-9))
    points = max(0, points)

    actual_cost_yuan = 0.0
    if kind == "audio":
        actual_cost_yuan = qty * system_settings.audio_cost_yuan_per_second(db)
    if cost_yuan is not None:
        actual_cost_yuan = max(0.0, float(cost_yuan))
    cost_points = actual_cost_yuan * ratio

    return {
        "kind": kind,
        "unit": unit or UNIT_BY_KIND.get(kind, ""),
        "qty": round(qty, 4),
        "billed_qty": round(billed, 4),
        "price_yuan": float(price_yuan),
        "ratio": ratio,
        "points": points,
        "cost_yuan": round(actual_cost_yuan, 6),
        "cost_points": round(cost_points, 6),
    }


def quote_task(db: Session, task_type: str, qty: float) -> dict[str, Any]:
    return quote(db, price_kind(task_type), qty)
