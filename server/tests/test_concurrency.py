"""并发控制：语音与图片共用同一套限流，互不干扰地读取各自设置。"""

from __future__ import annotations

import threading
import time

from helpers import admin_login, grant, headers, register, wait_task

from app.billing import concurrency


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

    assert concurrency.run_many(work, [1, 2, 3, 4], workers=2) == [2, 4, 6, 8]
    assert peak == 2


def test_run_many_serial_when_one_worker() -> None:
    order: list[int] = []

    def work(item: int) -> int:
        order.append(item)
        return item

    assert concurrency.run_many(work, [3, 1, 2], workers=1) == [3, 1, 2]
    assert order == [3, 1, 2]


def test_run_many_propagates_errors() -> None:
    def work(item: int) -> int:
        if item == 2:
            raise ValueError("boom")
        return item

    try:
        concurrency.run_many(work, [1, 2, 3], workers=2)
    except ValueError as exc:
        assert str(exc) == "boom"
    else:  # pragma: no cover - 必须抛错
        raise AssertionError("应当向上抛出异常")


def test_image_task_uses_configured_concurrency(client, monkeypatch) -> None:
    created = register(client)
    grant(created["user"]["id"], 100)
    auth = headers(created["token"])
    admin_auth = headers(admin_login(client)["token"])
    assert (
        client.put(
            "/api/v1/admin/settings",
            headers=admin_auth,
            json={"image_concurrency": 2},
        ).status_code
        == 200
    )

    seen: list[int] = []

    def fake_run_many(fn, items, workers=5):
        seen.append(int(workers))
        return [fn(item) for item in items]

    monkeypatch.setattr("app.billing.concurrency.run_many", fake_run_many)
    monkeypatch.setattr(
        "app.tasks.queue.build_image_provider",
        lambda api_key=None: type(
            "P", (), {"edit": lambda self, image, prompt, size="1024x1024": b"\x89PNG\r\n\x1a\n"}
        )(),
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "image",
            "payload": {"pages": [{"prompt": f"第{i}页"} for i in range(1, 4)]},
        },
    )
    assert response.status_code == 200, response.text
    task = wait_task(client, created["token"], response.json()["task_id"])
    assert task["status"] == "done", task
    assert seen == [2]
