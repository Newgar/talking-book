"""并发控制：语音与图片请求共用同一套限流工具。

并发数由后台「系统设置」分别配置，语音默认 5、图片默认 3。
任务队列本身是单 worker 串行，所以这里限制的是「同一条任务内同时在飞的请求数」。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable, TypeVar

T = TypeVar("T")
R = TypeVar("R")

DEFAULT_CONCURRENCY = 5
MIN_CONCURRENCY = 1
MAX_CONCURRENCY = 64


def clamp(value: object, default: int = DEFAULT_CONCURRENCY) -> int:
    try:
        workers = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(MIN_CONCURRENCY, min(MAX_CONCURRENCY, workers))


def run_many(
    fn: Callable[[T], R],
    items: Iterable[T],
    workers: int = DEFAULT_CONCURRENCY,
) -> list[R]:
    """按顺序返回结果；并发不超过 ``workers``。

    任一任务抛错时向上传播，由调用方决定失败/退款。
    """
    batch = list(items)
    size = clamp(workers)
    if size <= 1 or len(batch) <= 1:
        return [fn(item) for item in batch]
    with ThreadPoolExecutor(max_workers=size) as pool:
        return list(pool.map(fn, batch))
