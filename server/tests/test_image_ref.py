"""生图任务参考图：Base64 解码、大小限制与失败退款。"""

from __future__ import annotations

import base64

from app.providers.mock import white_png
from app.tasks import queue
from helpers import grant, headers, register, wait_task


class RecordingImageProvider:
    """记录每次 edit 收到的参考图字节，用于断言透传是否正确。"""

    def __init__(self) -> None:
        self.calls: list[tuple[bytes, str, str]] = []

    def edit(self, image: bytes, prompt: str, size: str = "1024x1024") -> bytes:
        self.calls.append((image, prompt, size))
        return white_png(8, 8)


def _install_provider(monkeypatch) -> RecordingImageProvider:
    provider = RecordingImageProvider()
    monkeypatch.setattr(
        queue, "build_image_provider", lambda api_key=None: provider
    )
    return provider


def _submit_image(client, token: str, pages: list[dict]) -> str:
    response = client.post(
        "/api/v1/tasks",
        headers=headers(token),
        json={"type": "image", "payload": {"pages": pages}},
    )
    assert response.status_code == 200, response.text
    return response.json()["task_id"]


def test_image_task_passes_reference_bytes(client, monkeypatch):
    provider = _install_provider(monkeypatch)
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 1100

    raw = b"reference-image-\x89PNG\x00\x01\x02"
    encoded = base64.b64encode(raw).decode("ascii")
    task_id = _submit_image(
        client,
        created["token"],
        [
            {
                "number": 1,
                "prompt": "佩奇站在草地上",
                "ref_image_b64": f"data:image/png;base64,{encoded}",
            },
            {"number": 2, "prompt": "佩奇和大象"},
            {
                "number": 3,
                "prompt": "佩奇在河边",
                "ref_image_b64": f"  {encoded}\n",
            },
        ],
    )
    finished = wait_task(client, created["token"], task_id)
    assert finished["status"] == "done", finished
    assert len(finished["result"]["assets"]) == 3
    assert len(provider.calls) == 3
    # 生图是并发的，调用顺序不保证；按提示词核对透传内容。
    by_prompt = {call[1]: call for call in provider.calls}
    assert by_prompt["佩奇站在草地上"][0] == raw
    assert by_prompt["佩奇和大象"][0] == b""
    assert by_prompt["佩奇在河边"][0] == raw
    assert by_prompt["佩奇站在草地上"][2] == "1024x1024"
    assert by_prompt["佩奇和大象"][2] == "1024x1024"


def test_invalid_base64_fails_task_with_chinese_error(client, monkeypatch):
    provider = _install_provider(monkeypatch)
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 1100

    task_id = _submit_image(
        client,
        created["token"],
        [
            {
                "number": 1,
                "prompt": "佩奇",
                "ref_image_b64": "@@@not-a-base64@@@",
            }
        ],
    )
    finished = wait_task(client, created["token"], task_id)
    assert finished["status"] == "failed", finished
    assert "参考图" in finished["error"]
    assert "Base64" in finished["error"]
    assert provider.calls == []
    assert client.get("/api/v1/me", headers=headers(created["token"])).json()[
        "balance"
    ] == 1100

    bad_data_url = _submit_image(
        client,
        created["token"],
        [
            {
                "number": 1,
                "prompt": "佩奇",
                "ref_image_b64": "data:image/png,abc",
            }
        ],
    )
    failed = wait_task(client, created["token"], bad_data_url)
    assert failed["status"] == "failed"
    assert "data URL" in failed["error"]


def test_oversized_reference_fails_task_with_chinese_error(client, monkeypatch):
    provider = _install_provider(monkeypatch)
    monkeypatch.setattr(queue, "MAX_REF_IMAGE_BYTES", 32)
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == 1100

    oversized = base64.b64encode(b"x" * 33).decode("ascii")
    task_id = _submit_image(
        client,
        created["token"],
        [
            {
                "number": 1,
                "prompt": "佩奇",
                "ref_image_b64": oversized,
            }
        ],
    )
    finished = wait_task(client, created["token"], task_id)
    assert finished["status"] == "failed", finished
    assert "参考图" in finished["error"]
    assert "10MB" in finished["error"]
    assert provider.calls == []
    balance = client.get(
        "/api/v1/me", headers=headers(created["token"])
    ).json()["balance"]
    assert balance == 1100
