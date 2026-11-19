"""本地任务注册表：图片 / 语音任务与内存资源。"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import time

import pytest
from PIL import Image

from standalone.bookgen.base import ProviderError, TtsResult
from standalone.tasks import LocalTasks

PNG = b"\x89PNG\r\n\x1a\nfake-image-bytes"


def _real_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class FakeImageProvider:
    def __init__(self, model: str = "gpt-image-1", fail: bool = False) -> None:
        self.model = model
        self.fail = fail
        self.edit_calls: list[tuple[bytes, str, str]] = []
        self.edit_many_calls: list[tuple[list[bytes], str, str]] = []

    def edit(self, image: bytes, prompt: str, size: str = "1024x1024") -> bytes:
        if self.fail:
            raise ProviderError("图片上游返回错误（HTTP 500）：测试失败")
        self.edit_calls.append((image, prompt, size))
        return PNG

    def edit_many(
        self, images: list[bytes], prompt: str, size: str = "1024x1024"
    ) -> bytes:
        if self.fail:
            raise ProviderError("图片上游返回错误（HTTP 500）：测试失败")
        self.edit_many_calls.append((list(images), prompt, size))
        return PNG + b"-many"


class FakeTtsProvider:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, str | None]] = []

    def synthesize(self, text, voice_ref=None, references=None, *, seed=None):
        if self.fail:
            raise ProviderError("语音上游不可达")
        self.calls.append((text, voice_ref))
        return TtsResult(audio=b"RIFFfake-wav", duration_seconds=1.2)


class FakeSettings:
    def image_config(self) -> dict:
        return {"base_url": "https://img.example.com", "model": "gpt-image-1", "timeout": 5}

    def tts_config(self) -> dict:
        return {
            "provider": "bailian",
            "base_url": "wss://example.com/tts",
            "model": "qwen-audio-3.1-tts-flash",
            "voice": "Cherry",
            "timeout": 5,
        }


def _manager(
    image: FakeImageProvider | None = None,
    tts: FakeTtsProvider | None = None,
    data_dir=None,
):
    image = image or FakeImageProvider()
    tts = tts or FakeTtsProvider()
    return (
        LocalTasks(
            FakeSettings(),
            data_dir=data_dir,
            image_provider_factory=lambda: image,
            tts_provider_factory=lambda: tts,
        ),
        image,
        tts,
    )


def _wait(manager: LocalTasks, task_id: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        task = manager.get_task(task_id)
        if task["status"] in {"done", "failed", "cancelled"}:
            return task
        time.sleep(0.01)
    raise AssertionError(f"任务 {task_id} 超时未结束")


def test_create_image_task_and_read_assets():
    manager, image, _tts = _manager()
    created = manager.create_task(
        "image",
        {
            "pages": [
                {"number": 1, "image_prompt": "a cat", "size": "512x512"},
                {"number": 2, "image_prompt": "a dog"},
            ]
        },
    )
    assert created["task_id"] == created["id"]

    task = _wait(manager, created["task_id"])
    assert task["status"] == "done"
    assert task["progress"] == 100
    names = [asset["name"] for asset in task["assets"]]
    assert names == ["001.png", "002.png"]
    assert task["assets"][0]["media_type"] == "image/png"
    assert task["assets"][0]["size"] == len(PNG)

    content, media_type = manager.get_asset(created["task_id"], "001.png")
    assert content == PNG
    assert media_type == "image/png"
    # 无参考图时走文生图
    assert image.edit_calls[0][0] == b""
    assert image.edit_calls[0][2] == "512x512"


def test_image_refs_prefer_multi_image_model():
    provider = FakeImageProvider(model="doubao-seedream-3")
    manager, image, _tts = _manager(image=provider)
    ref = base64.b64encode(b"ref-bytes").decode("ascii")

    created = manager.create_task(
        "image",
        {
            "pages": [
                {
                    "number": 1,
                    "image_prompt": "a cat",
                    "character_refs": [{"id": "cat", "name": "小猫", "image_b64": ref}],
                }
            ]
        },
    )
    task = _wait(manager, created["task_id"])
    assert task["status"] == "done"
    assert len(image.edit_many_calls) == 1
    assert image.edit_many_calls[0][0] == [b"ref-bytes"]
    assert "Image 1 = 小猫" in image.edit_many_calls[0][1]


def test_image_refs_fallback_composite_for_single_image_model():
    provider = FakeImageProvider(model="gpt-image-1")
    manager, image, _tts = _manager(image=provider)
    ref = base64.b64encode(_real_png()).decode("ascii")

    created = manager.create_task(
        "image",
        {
            "pages": [
                {
                    "number": 1,
                    "image_prompt": "a cat",
                    "character_refs": [{"id": "cat", "name": "小猫", "image_b64": ref}],
                }
            ]
        },
    )
    task = _wait(manager, created["task_id"])
    assert task["status"] == "done"
    assert image.edit_many_calls == []
    assert len(image.edit_calls) == 1
    # 合成参考图不是空字节
    assert image.edit_calls[0][0]


def test_image_task_failure_has_chinese_error():
    manager, _image, _tts = _manager(image=FakeImageProvider(fail=True))
    created = manager.create_task(
        "image", {"pages": [{"number": 1, "image_prompt": "a cat"}]}
    )
    task = _wait(manager, created["task_id"])
    assert task["status"] == "failed"
    assert task["assets"] == []
    assert "图片" in task["error"]


def test_tts_task_assets():
    manager, _image, tts = _manager()
    created = manager.create_task(
        "tts",
        {"items": [{"number": 1, "text": "你好呀"}, {"number": 2, "text": "再见"}]},
    )
    task = _wait(manager, created["task_id"])
    assert task["status"] == "done"
    assert [asset["name"] for asset in task["assets"]] == ["001.wav", "002.wav"]
    assert task["assets"][0]["media_type"] == "audio/wav"

    content, media_type = manager.get_asset(created["task_id"], "001.wav")
    assert content == b"RIFFfake-wav"
    assert media_type == "audio/wav"
    # 未指定音色时使用配置里的默认音色
    assert tts.calls == [("你好呀", "Cherry"), ("再见", "Cherry")]


def test_tts_texts_format_and_failure():
    manager, _image, tts = _manager(tts=FakeTtsProvider(fail=True))
    created = manager.create_task("tts", {"texts": ["第一段"]})
    task = _wait(manager, created["task_id"])
    assert task["status"] == "failed"
    assert "语音" in task["error"]

    manager2, _image2, _tts2 = _manager()
    created2 = manager2.create_task("tts", {"texts": ["第一段"]})
    task2 = _wait(manager2, created2["task_id"])
    assert task2["status"] == "done"
    assert [asset["name"] for asset in task2["assets"]] == ["001.wav"]


def test_tts_task_prefers_registered_voice(tmp_path):
    voice_id = "cosyvoice-v2-known"
    digest = hashlib.sha256(b"ref-audio").hexdigest()
    (tmp_path / "voices.json").write_text(
        json.dumps({digest: {"voice_id": voice_id}}), encoding="utf-8"
    )
    manager, _image, tts = _manager(data_dir=tmp_path)

    created = manager.create_task(
        "tts", {"items": [{"number": 1, "text": "你好呀", "voice": voice_id}]}
    )
    task = _wait(manager, created["task_id"])

    assert task["status"] == "done"
    assert tts.calls == [("你好呀", voice_id)]


def test_tts_task_falls_back_for_unregistered_voice(tmp_path):
    manager, _image, tts = _manager(data_dir=tmp_path)

    created = manager.create_task(
        "tts", {"items": [{"number": 1, "text": "你好呀", "voice": "peppa"}]}
    )
    task = _wait(manager, created["task_id"])

    assert task["status"] == "done"
    # 角色 id 不是复刻音色，回退配置默认音色
    assert tts.calls == [("你好呀", "Cherry")]


def test_unknown_task_and_asset():
    manager, _image, _tts = _manager()
    with pytest.raises(Exception):
        manager.get_asset("missing-task", "001.png")
    with pytest.raises(Exception):
        manager.get_task("missing-task")
