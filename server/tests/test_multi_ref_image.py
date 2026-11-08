"""多角色参考图：合成、提示词映射、多图透传与回退。"""

from __future__ import annotations

import base64
import io

from PIL import Image

from app.providers.base import ProviderError
from app.providers.mock import white_png
from app.services.ref_image import compose_character_refs, reference_map_prompt
from app.tasks import queue
from helpers import grant, headers, register, wait_task


# --------------------------------------------------------------------------- #
# 合成图与提示词
# --------------------------------------------------------------------------- #


def _png_size(data: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(data)).size


def test_compose_single_image_returns_png() -> None:
    composed = compose_character_refs([white_png(120, 80)], ["佩奇"])

    assert composed.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = _png_size(composed)
    assert width > 0 and height > 0
    assert (width, height) == (512, 512)


def test_compose_two_images_is_side_by_side() -> None:
    composed = compose_character_refs(
        [white_png(120, 80), white_png(80, 120)], ["佩奇", "乔治"]
    )

    assert composed.startswith(b"\x89PNG\r\n\x1a\n")
    assert _png_size(composed) == (1024, 512)


def test_compose_three_images_is_single_row() -> None:
    composed = compose_character_refs(
        [white_png(120, 80), white_png(80, 120), white_png(96, 96)],
        ["佩奇", "乔治", "猪爸爸"],
    )

    assert composed.startswith(b"\x89PNG\r\n\x1a\n")
    assert _png_size(composed) == (1536, 512)


def test_compose_four_images_is_two_by_two() -> None:
    composed = compose_character_refs(
        [white_png(120, 80) for _ in range(4)],
        ["佩奇", "乔治", "猪爸爸", "猪妈妈"],
    )

    assert composed.startswith(b"\x89PNG\r\n\x1a\n")
    assert _png_size(composed) == (1024, 1024)


def test_compose_rejects_more_than_four() -> None:
    images = [white_png(20, 20) for _ in range(5)]
    try:
        compose_character_refs(images, ["1", "2", "3", "4", "5"])
    except ValueError as exc:
        assert "4" in str(exc)
    else:  # pragma: no cover - 必须报错
        raise AssertionError("超过 4 张应拒绝合成")


def test_reference_map_prompt_composite() -> None:
    text = reference_map_prompt(["佩奇", "乔治"], composite=True)

    assert text.startswith("REFERENCE IDENTITY MAP:")
    assert "contains 2 character references" in text
    assert "1 = 佩奇" in text
    assert "2 = 乔治" in text
    assert "Do not swap identities." in text


def test_reference_map_prompt_multi() -> None:
    text = reference_map_prompt(["佩奇", "乔治"], composite=False)

    assert text.startswith("REFERENCE IMAGE MAP:")
    assert "Image 1 = 佩奇" in text
    assert "Image 2 = 乔治" in text
    assert "Do not swap identities." in text


# --------------------------------------------------------------------------- #
# 任务执行
# --------------------------------------------------------------------------- #


class RecordingImageProvider:
    """同时记录 edit / edit_many 的入参。"""

    def __init__(self, model: str = "") -> None:
        self.model = model
        self.edit_calls: list[tuple[bytes, str, str]] = []
        self.many_calls: list[tuple[list[bytes], str, str]] = []
        self.fail_many = False

    def edit(self, image: bytes, prompt: str, size: str = "1024x1024") -> bytes:
        self.edit_calls.append((image, prompt, size))
        return white_png(8, 8)

    def edit_many(
        self, images: list[bytes], prompt: str, size: str = "1024x1024"
    ) -> bytes:
        self.many_calls.append((list(images), prompt, size))
        if self.fail_many:
            raise ProviderError("上游不支持多图编辑")
        return white_png(8, 8)


def _ref(name: str, color: bytes = b"\x00") -> dict:
    raw = white_png(40, 40) + color
    return {
        "id": name,
        "name": name,
        "image_b64": "data:image/png;base64,"
        + base64.b64encode(raw).decode("ascii"),
    }


def _install_provider(monkeypatch, provider: RecordingImageProvider) -> None:
    monkeypatch.setattr(
        queue, "build_image_provider", lambda **kwargs: provider
    )


def _submit(client, token: str, pages: list[dict]) -> str:
    response = client.post(
        "/api/v1/tasks",
        headers=headers(token),
        json={"type": "image", "payload": {"pages": pages}},
    )
    assert response.status_code == 200, response.text
    return response.json()["task_id"]


def _registered(client) -> tuple[str, str]:
    created = register(client)
    assert grant(created["user"]["id"], 100) == 1100
    return created["token"], headers(created["token"])


def test_gpt_model_composes_refs_into_single_image(client, monkeypatch) -> None:
    provider = RecordingImageProvider(model="gpt-image-x")
    _install_provider(monkeypatch, provider)
    token, auth = _registered(client)

    task_id = _submit(
        client,
        token,
        [
            {
                "number": 1,
                "prompt": "佩奇和乔治在草地上",
                "character_refs": [_ref("佩奇"), _ref("乔治", b"\x01")],
            }
        ],
    )
    finished = wait_task(client, token, task_id)
    assert finished["status"] == "done", finished

    assert provider.many_calls == []
    assert len(provider.edit_calls) == 1
    image, prompt, size = provider.edit_calls[0]
    assert image.startswith(b"\x89PNG\r\n\x1a\n")
    # 合成图是一张，尺寸为两格横排。
    assert _png_size(image) == (1024, 512)
    assert "REFERENCE IDENTITY MAP:" in prompt
    assert "1 = 佩奇" in prompt
    assert "2 = 乔治" in prompt
    assert "佩奇和乔治在草地上" in prompt
    assert size == "1024x1024"


def test_doubao_model_passes_multiple_refs_to_edit_many(client, monkeypatch) -> None:
    provider = RecordingImageProvider(model="doubao-seedream-4")
    _install_provider(monkeypatch, provider)
    token, _auth = _registered(client)

    task_id = _submit(
        client,
        token,
        [
            {
                "number": 1,
                "prompt": "佩奇和乔治一起玩",
                "character_refs": [_ref("佩奇"), _ref("乔治", b"\x02")],
            }
        ],
    )
    finished = wait_task(client, token, task_id)
    assert finished["status"] == "done", finished

    assert provider.edit_calls == []
    assert len(provider.many_calls) == 1
    images, prompt, size = provider.many_calls[0]
    assert len(images) == 2
    assert all(item.startswith(b"\x89PNG\r\n\x1a\n") for item in images)
    assert "REFERENCE IMAGE MAP:" in prompt
    assert "Image 1 = 佩奇" in prompt
    assert "Image 2 = 乔治" in prompt
    assert "佩奇和乔治一起玩" in prompt
    assert size == "1024x1024"


def test_multi_image_failure_falls_back_to_composite(client, monkeypatch) -> None:
    provider = RecordingImageProvider(model="doubao-seedream-4")
    provider.fail_many = True
    _install_provider(monkeypatch, provider)
    token, _auth = _registered(client)

    task_id = _submit(
        client,
        token,
        [
            {
                "number": 1,
                "prompt": "佩奇和乔治一起玩",
                "character_refs": [_ref("佩奇"), _ref("乔治", b"\x03")],
            }
        ],
    )
    finished = wait_task(client, token, task_id)
    assert finished["status"] == "done", finished

    assert len(provider.many_calls) == 1
    assert len(provider.edit_calls) == 1
    image, prompt, _size = provider.edit_calls[0]
    assert image.startswith(b"\x89PNG\r\n\x1a\n")
    assert _png_size(image) == (1024, 512)
    assert "REFERENCE IDENTITY MAP:" in prompt
    assert "1 = 佩奇" in prompt


def test_legacy_single_ref_image_still_works(client, monkeypatch) -> None:
    provider = RecordingImageProvider(model="gpt-image-x")
    _install_provider(monkeypatch, provider)
    token, _auth = _registered(client)

    raw = white_png(40, 40)
    encoded = base64.b64encode(raw).decode("ascii")
    task_id = _submit(
        client,
        token,
        [
            {
                "number": 1,
                "prompt": "旧版单张参考图",
                "ref_image_b64": encoded,
            }
        ],
    )
    finished = wait_task(client, token, task_id)
    assert finished["status"] == "done", finished

    assert provider.many_calls == []
    assert len(provider.edit_calls) == 1
    image, prompt, _size = provider.edit_calls[0]
    assert image == raw
    assert prompt == "旧版单张参考图"


# --------------------------------------------------------------------------- #
# 页号与资产命名
# --------------------------------------------------------------------------- #


def test_cover_page_number_zero_keeps_000_asset(client, monkeypatch) -> None:
    """封面伪页面 number=0 不能被当成缺省值改成 1。"""
    provider = RecordingImageProvider(model="gpt-image-x")
    _install_provider(monkeypatch, provider)
    token, auth = _registered(client)

    task_id = _submit(client, token, [{"number": 0, "image_prompt": "cover"}])
    finished = wait_task(client, token, task_id)
    assert finished["status"] == "done", finished
    assert [asset["name"] for asset in finished["result"]["assets"]] == ["000.png"]

    asset = client.get(f"/api/v1/tasks/{task_id}/assets/000.png", headers=auth)
    assert asset.status_code == 200
    assert asset.content.startswith(b"\x89PNG\r\n\x1a\n")
    missing = client.get(f"/api/v1/tasks/{task_id}/assets/001.png", headers=auth)
    assert missing.status_code == 404


def test_normal_page_number_is_used_for_asset_name(client, monkeypatch) -> None:
    provider = RecordingImageProvider(model="gpt-image-x")
    _install_provider(monkeypatch, provider)
    token, _auth = _registered(client)

    task_id = _submit(client, token, [{"number": 2, "image_prompt": "第二页"}])
    finished = wait_task(client, token, task_id)
    assert finished["status"] == "done", finished
    assert [asset["name"] for asset in finished["result"]["assets"]] == ["002.png"]


def test_missing_number_falls_back_to_page_order(client, monkeypatch) -> None:
    provider = RecordingImageProvider(model="gpt-image-x")
    _install_provider(monkeypatch, provider)
    token, _auth = _registered(client)

    task_id = _submit(
        client, token, [{"image_prompt": "第一页"}, {"image_prompt": "第二页"}]
    )
    finished = wait_task(client, token, task_id)
    assert finished["status"] == "done", finished
    assert [asset["name"] for asset in finished["result"]["assets"]] == [
        "001.png",
        "002.png",
    ]


# --------------------------------------------------------------------------- #
# new-api 多图出口
# --------------------------------------------------------------------------- #


def test_newapi_edit_many_posts_multiple_files(monkeypatch) -> None:
    from app.providers import newapi

    calls: list[tuple[str, dict]] = []

    class FakeResponse:
        headers: dict = {}

        def json(self) -> dict:
            return {"data": [{"b64_json": base64.b64encode(b"PNG-BYTES").decode()}]}

    def fake_post(path: str, **kwargs):
        calls.append((path, kwargs))
        return FakeResponse()

    monkeypatch.setattr(newapi, "_post", fake_post)
    sink = newapi.start_usage_collection()

    result = newapi.NewApiImageProvider(model="doubao-seedream").edit_many(
        [b"first", b"second"], "map prompt", "2048x2048"
    )

    assert result == b"PNG-BYTES"
    assert calls[0][0] == "/v1/images/edits"
    kwargs = calls[0][1]
    files = kwargs["files"]
    assert isinstance(files, list)
    assert len(files) == 2
    assert files[0][0] == "image"
    assert files[0][1][0] == "001.png"
    assert files[0][1][1] == b"first"
    assert files[0][1][2] == "image/png"
    assert files[1][1][0] == "002.png"
    assert files[1][1][1] == b"second"
    assert kwargs["data"]["model"] == "doubao-seedream"
    assert kwargs["data"]["prompt"] == "map prompt"
    assert kwargs["data"]["size"] == "2048x2048"

    facts = sink[0]["facts"]
    assert facts["input_images"] == 2
    assert facts["image_count"] == 1
    assert facts["images_above_1_5k"] == 1
