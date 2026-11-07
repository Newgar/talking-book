"""把上游调用快照转换成结算金额与 ``ai_usage_ledger`` 行。"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from ..config import settings
from ..providers import newapi_admin
from .pricing import UNIT_BY_KIND, price_kind

logger = logging.getLogger("diandushu.billing")


def modality_for_task(task_type: str) -> str:
    if task_type == "image":
        return "image"
    if task_type == "tts":
        return "tts"
    return "text"


def _allocate(total: int, weights: list[float]) -> list[int]:
    """把整数积分按权重分摊，保证总和恰好等于 total。"""
    if not weights:
        return []
    weight_sum = sum(max(0.0, float(w)) for w in weights)
    if weight_sum <= 0:
        weights = [1.0] * len(weights)
        weight_sum = float(len(weights))
    values: list[int] = []
    used = 0
    for index, weight in enumerate(weights):
        if index == len(weights) - 1:
            value = total - used
        else:
            value = int(round(total * max(0.0, float(weight)) / weight_sum))
            value = max(0, min(value, total - used))
        values.append(value)
        used += value
    return values


def resolve_usage(
    calls: Iterable[dict[str, Any]],
    *,
    task_type: str,
    units: int,
    unit_price: int,
    reserved: int,
    ratio: int | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    """返回 (实际结算积分, 用量明细列表)。

    真实模式且能从 new-api 日志拿到 quota 时，按
    ``quota / quota_per_unit / NEWAPI_PRICE_PER_UNIT × 每元积分`` 计算积分，
    同时把 quota 换算成上游成本写入 ``cost_yuan`` / ``cost_points``。
    ``ratio`` 为当前积分比例（1 元兑换多少积分），为空时回退配置默认值。
    否则按预扣额结算。
    """
    effective_ratio = int(ratio or settings.points_per_yuan or 100)
    call_list = [call for call in calls if isinstance(call, dict)]
    unit = UNIT_BY_KIND.get(price_kind(task_type), "")
    if settings.mock_providers or not call_list:
        # 没有真实上游调用快照时按“模型调用次数”补账：图片/语音按单位数，
        # 大纲等文本任务视为一次调用。这样 mock 模式也能看到逐次用量。
        count = max(1, int(units)) if task_type in {"image", "tts"} else 1
        if task_type in {"image", "tts"}:
            qty = 1.0 if count > 1 else float(max(1, units))
        else:
            # 文本单位是百万 token，用量可能小于 1，不能向上取整成 1。
            qty = float(units) if units else 1.0
        allocated = _allocate(reserved, [1.0] * count)
        entries: list[dict[str, Any]] = []
        for points in allocated:
            entries.append(
                {
                    "modality": modality_for_task(task_type),
                    "model": "mock" if settings.mock_providers else "local",
                    "qty": qty,
                    "unit": unit,
                    "points": points,
                    "price_snapshot": (
                        round(points / qty, 6) if qty else float(unit_price)
                    ),
                    "price_yuan": float(unit_price),
                    "upstream_quota": None,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "request_id": None,
                }
            )
        return reserved, entries

    quota_per_unit: float | None = None
    try:
        quota_per_unit = newapi_admin.get_quota_per_unit()
    except newapi_admin.NewAPIError as exc:
        logger.warning("读取 new-api quota_per_unit 失败，使用环境默认值：%s", exc)
        quota_per_unit = settings.newapi_quota_per_unit

    entries: list[dict[str, Any]] = []
    logged_points: list[int] = []
    for call in call_list:
        request_id = call.get("request_id")
        log = None
        if request_id:
            try:
                log = newapi_admin.get_request_log(str(request_id))
            except newapi_admin.NewAPIError as exc:
                logger.warning("按 request_id 查询用量失败：%s", exc)
        quota = None
        cost_yuan = 0.0
        prompt_tokens = int(call.get("prompt_tokens") or 0)
        completion_tokens = int(call.get("completion_tokens") or 0)
        points = 0
        if isinstance(log, dict):
            try:
                quota = float(log.get("quota") or 0)
            except (TypeError, ValueError):
                quota = None
            prompt_tokens = int(log.get("prompt_tokens") or prompt_tokens)
            completion_tokens = int(
                log.get("completion_tokens") or completion_tokens
            )
            if quota is not None:
                points = newapi_admin.quota_to_points(
                    quota,
                    quota_per_unit,
                    points_per_yuan=effective_ratio,
                )
                cost_yuan = newapi_admin.quota_to_cost_yuan(
                    quota, quota_per_unit
                )
        logged_points.append(points)
        entries.append(
            {
                "modality": str(call.get("modality") or "text"),
                "model": str(call.get("model") or ""),
                "qty": float(call.get("qty") or 0),
                "unit": unit,
                "points": points,
                "price_snapshot": 0.0,
                "price_yuan": float(unit_price),
                "upstream_quota": quota,
                "cost_yuan": round(cost_yuan, 6),
                "cost_points": round(cost_yuan * effective_ratio, 6),
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "request_id": request_id,
            }
        )

    actual = sum(logged_points)
    if actual <= 0:
        # 有调用但拿不到日志：按预扣额结算，并按调用权重分摊到明细。
        actual = reserved
        allocated = _allocate(actual, [float(e["qty"] or 1) for e in entries])
        for entry, points in zip(entries, allocated):
            entry["points"] = points
            entry["price_snapshot"] = (
                round(points / entry["qty"], 6) if entry["qty"] else float(unit_price)
            )
    else:
        for entry in entries:
            if entry["points"] <= 0:
                continue
            entry["price_snapshot"] = (
                round(entry["points"] / entry["qty"], 6)
                if entry["qty"]
                else float(unit_price)
            )
    return actual, entries
