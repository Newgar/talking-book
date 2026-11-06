"""语音并发：按设置并行，且不超过上限。"""

from __future__ import annotations

import threading
import time

from app.billing import audio_limit


def test_run_many_respects_worker_limit() -> None:
    active = 0
    peak = 0
    lock = threading.Lock()

    def work(item: int) -> int:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return item * 2

    results = audio_limit.run_many(work, [1, 2, 3, 4], workers=2)

    assert results == [2, 4, 6, 8]
    assert peak == 2


def test_run_many_serial_when_one_worker() -> None:
    order: list[int] = []

    def work(item: int) -> int:
        order.append(item)
        return item

    assert audio_limit.run_many(work, [3, 1, 2], workers=1) == [3, 1, 2]
    assert order == [3, 1, 2]


def test_run_many_propagates_errors() -> None:
    def work(item: int) -> int:
        if item == 2:
            raise ValueError("boom")
        return item

    try:
        audio_limit.run_many(work, [1, 2, 3], workers=2)
    except ValueError as exc:
        assert str(exc) == "boom"
    else:  # pragma: no cover - 必须抛错
        raise AssertionError("应当向上抛出异常")
