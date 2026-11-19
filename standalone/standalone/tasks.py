"""本地任务注册表：图片 / 语音任务的线程执行与内存资源。

win_py 的生成链路只需要 ``create_task`` / ``get_task`` / ``get_asset`` 三个方法，
这里用后台线程实现，不联网排队、不计费、不依赖 server。

* 任务完成后资源在内存中保留 30 分钟；
* 失败统一记录中文错误；
* 线程安全由一把 ``RLock`` 保证。
"""

from __future__ import annotations

import base64
import binascii
import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from . import paths  # noqa: F401  # 必须在导入 app.* 之前执行
from . import voices
from .bookgen.base import ProviderError, TtsResult
from .image import LocalImageProvider
from .ref_image import compose_character_refs, reference_map_prompt
from .tts import LocalTtsProvider

from app.errors import NotFoundError

logger = logging.getLogger(__name__)

DEFAULT_SIZE = "1024x1024"
MAX_REF_IMAGE_BYTES = 10 * 1024 * 1024
MAX_CHARACTER_REFS = 4
MULTI_IMAGE_MODEL_HINTS = ("doubao", "seedream")
#: 任务结束后资源保留时长（秒）。
RETENTION_SECONDS = 30 * 60


def _number(value: Any, default: int, label: str, minimum: int = 0) -> int:
    if value in (None, ""):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ProviderError(f"{label}无效") from exc
    if number < minimum:
        raise ProviderError(f"{label}必须从 {minimum} 开始")
    return number


def _decode_ref_image(raw: object, index: int) -> bytes:
    """解析可选的参考图 Base64；返回 b"" 表示走文生图。"""
    if raw is None:
        return b""
    if not isinstance(raw, str):
        raise ProviderError(f"第 {index + 1} 页参考图必须为 Base64 字符串")
    text = raw.strip()
    if not text:
        return b""
    if text[:5].lower() == "data:":
        header, separator, payload = text.partition(",")
        if not separator or "base64" not in header.lower():
            raise ProviderError(f"第 {index + 1} 页参考图 data URL 格式错误")
        text = payload.strip()
    compact = "".join(text.split())
    if not compact:
        raise ProviderError(f"第 {index + 1} 页参考图 Base64 内容为空")
    if len(compact) > MAX_REF_IMAGE_BYTES * 4 // 3 + 8:
        raise ProviderError(f"第 {index + 1} 页参考图超过 10MB 限制")
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ProviderError(f"第 {index + 1} 页参考图 Base64 解码失败") from exc
    if len(data) > MAX_REF_IMAGE_BYTES:
        raise ProviderError(f"第 {index + 1} 页参考图超过 10MB 限制")
    return data


def _character_refs(item: dict[str, Any], index: int) -> tuple[list[bytes], list[str]]:
    """解析页面多角色参考图，最多取前 4 张。"""
    refs = item.get("character_refs")
    images: list[bytes] = []
    labels: list[str] = []
    if not isinstance(refs, list):
        return images, labels
    for position, ref in enumerate(refs):
        if not isinstance(ref, dict):
            raise ProviderError(f"第 {index + 1} 页角色参考图格式错误")
        data = _decode_ref_image(ref.get("image_b64"), index)
        if not data:
            continue
        images.append(data)
        labels.append(str(ref.get("name") or ref.get("id") or f"角色{position + 1}"))
        if len(images) >= MAX_CHARACTER_REFS:
            break
    return images, labels


def _multi_image_model(provider: object) -> bool:
    model = str(getattr(provider, "model", "") or "").lower()
    return any(hint in model for hint in MULTI_IMAGE_MODEL_HINTS)


def _with_reference_map(prompt: str, labels: list[str], *, composite: bool) -> str:
    return f"{reference_map_prompt(labels, composite=composite)}\n\n{prompt}"


def _tts_jobs(
    payload: dict[str, Any], default_voice: str, data_dir: Any = None
) -> list[tuple[int, str, str]]:
    """把 tts 载荷归一化为 [(页码, 文本, 音色)]。

    win_py 传来的 ``voice`` 是角色保存的 ``voice_id``；只有本地复刻过
    （``voices.json`` 里有记录）才直接使用，否则回退到「模型配置」默认音色，
    避免把角色 id（如 ``peppa``）当成上游音色。
    """

    def pick(raw: Any) -> str:
        candidate = str(raw or "").strip()
        if candidate and voices.is_known(data_dir, candidate):
            return candidate
        return default_voice

    items = payload.get("items")
    jobs: list[tuple[int, str, str]] = []
    if isinstance(items, list) and items:
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise ProviderError(f"第 {index + 1} 项语音参数格式错误")
            text = str(item.get("text") or "").strip()
            number = _number(item.get("number"), index + 1, f"第 {index + 1} 项的页码")
            jobs.append((number, text, pick(item.get("voice"))))
        return jobs

    texts = payload.get("texts")
    if not isinstance(texts, list) or not texts:
        texts = [payload.get("text") or ""]
    voice = pick(payload.get("voice"))
    for index, raw in enumerate(texts):
        jobs.append((index + 1, str(raw or "").strip(), voice))
    return jobs



class LocalTasks:
    """进程内任务表；一个任务一个后台线程。"""

    def __init__(
        self,
        model_settings: Any,
        data_dir: Path | None = None,
        *,
        image_provider_factory: Any = None,
        tts_provider_factory: Any = None,
    ) -> None:
        self.settings = model_settings
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self._image_factory = image_provider_factory or (
            lambda: LocalImageProvider(model_settings)
        )
        self._tts_factory = tts_provider_factory or (
            lambda: LocalTtsProvider(model_settings)
        )
        self._lock = threading.RLock()
        self._tasks: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------ 对外

    def create_task(self, task_type: str, payload: dict[str, Any] | None) -> dict[str, str]:
        kind = str(task_type or "").strip().lower()
        if kind not in {"image", "tts"}:
            raise ProviderError(f"不支持的任务类型：{task_type}")

        task_id = uuid.uuid4().hex
        record: dict[str, Any] = {
            "id": task_id,
            "type": kind,
            "status": "pending",
            "progress": 0,
            "assets": {},
            "error": "",
            "created_at": time.time(),
            "finished_at": None,
        }
        with self._lock:
            self._prune_locked()
            self._tasks[task_id] = record
        thread = threading.Thread(
            target=self._run,
            args=(task_id, kind, dict(payload or {})),
            name=f"standalone-{kind}-{task_id[:8]}",
            daemon=True,
        )
        thread.start()
        return {"task_id": task_id, "id": task_id}

    def get_task(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            self._prune_locked()
            record = self._tasks.get(str(task_id))
            if record is None:
                raise NotFoundError(f"任务不存在或已过期：{task_id}")
            assets = [
                {
                    "name": name,
                    "size": len(asset["data"]),
                    "media_type": asset["media_type"],
                }
                for name, asset in record["assets"].items()
            ]
            return {
                "id": record["id"],
                "status": record["status"],
                "progress": record["progress"],
                "assets": assets,
                "error": record["error"],
            }

    def get_asset(self, task_id: str, name: str) -> tuple[bytes, str]:
        with self._lock:
            self._prune_locked()
            record = self._tasks.get(str(task_id))
            if record is None:
                raise NotFoundError(f"任务不存在或已过期：{task_id}")
            asset = record["assets"].get(str(name))
            if asset is None:
                raise NotFoundError(f"资源不存在：{name}")
            return asset["data"], asset["media_type"]

    # ------------------------------------------------------------------ 线程

    def _run(self, task_id: str, kind: str, payload: dict[str, Any]) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if record is None:
                return
            record["status"] = "running"
            record["progress"] = 5
        try:
            if kind == "image":
                self._run_image(task_id, payload)
            else:
                self._run_tts(task_id, payload)
        except ProviderError as exc:
            self._fail(task_id, str(exc))
        except Exception as exc:  # noqa: BLE001 - 任何异常都要落到任务状态
            logger.warning("本地 %s 任务 %s 失败", kind, task_id, exc_info=True)
            self._fail(task_id, f"任务执行失败：{exc}")
        else:
            with self._lock:
                record = self._tasks.get(task_id)
                if record is not None:
                    record["status"] = "done"
                    record["progress"] = 100
                    record["error"] = ""
                    record["finished_at"] = time.time()

    def _fail(self, task_id: str, message: str) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if record is None:
                return
            record["status"] = "failed"
            record["error"] = message or "任务执行失败"
            record["finished_at"] = time.time()

    def _set_progress(self, task_id: str, done: int, total: int) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if record is not None:
                record["progress"] = min(99, 10 + int(80 * done / max(1, total)))

    def _add_asset(self, task_id: str, name: str, data: bytes, media_type: str) -> None:
        with self._lock:
            record = self._tasks.get(task_id)
            if record is not None:
                record["assets"][name] = {"data": bytes(data), "media_type": media_type}

    def _prune_locked(self) -> None:
        deadline = time.time() - RETENTION_SECONDS
        expired = [
            task_id
            for task_id, record in self._tasks.items()
            if record.get("finished_at") and record["finished_at"] < deadline
        ]
        for task_id in expired:
            self._tasks.pop(task_id, None)

    # ------------------------------------------------------------------ 图片

    def _run_image(self, task_id: str, payload: dict[str, Any]) -> None:
        pages = payload.get("pages")
        if not isinstance(pages, list) or not pages:
            raise ProviderError("图片任务缺少 pages")
        provider = self._image_factory()
        default_size = str(payload.get("size") or DEFAULT_SIZE)
        total = len(pages)

        for index, raw_page in enumerate(pages):
            page = raw_page if isinstance(raw_page, dict) else {}
            prompt = str(
                page.get("image_prompt")
                or page.get("prompt")
                or payload.get("prompt")
                or ""
            ).strip()
            if not prompt:
                raise ProviderError(f"第 {index + 1} 页缺少图片提示词")
            number = _number(page.get("number"), index + 1, f"第 {index + 1} 页的页码")
            size = str(page.get("size") or default_size)

            refs, labels = _character_refs(page, index)
            if refs:
                data = self._edit_with_refs(provider, refs, labels, prompt, size, index)
            else:
                legacy_ref = _decode_ref_image(page.get("ref_image_b64"), index)
                data = provider.edit(legacy_ref, prompt, size)

            if not data:
                raise ProviderError(f"第 {index + 1} 页图片服务没有返回图片数据")
            self._add_asset(task_id, f"{number:03d}.png", data, "image/png")
            self._set_progress(task_id, index + 1, total)

    def _edit_with_refs(
        self,
        provider: Any,
        refs: list[bytes],
        labels: list[str],
        prompt: str,
        size: str,
        index: int,
    ) -> bytes:
        if _multi_image_model(provider):
            edit_many = getattr(provider, "edit_many", None)
            if callable(edit_many):
                try:
                    return edit_many(
                        refs,
                        _with_reference_map(prompt, labels, composite=False),
                        size,
                    )
                except ProviderError as exc:
                    logger.warning(
                        "第 %d 页多图编辑失败，回退合成参考图：%s", index + 1, exc
                    )
        try:
            composed = compose_character_refs(refs, labels)
        except ValueError as exc:
            raise ProviderError(str(exc)) from exc
        return provider.edit(
            composed,
            _with_reference_map(prompt, labels, composite=True),
            size,
        )

    # ------------------------------------------------------------------ 语音

    def _default_voice(self) -> str:
        try:
            config = self.settings.tts_config()
        except Exception:  # noqa: BLE001 - 读不到配置时交给 provider 报错
            return ""
        return str(config.get("voice") or "").strip()

    def _run_tts(self, task_id: str, payload: dict[str, Any]) -> None:
        jobs = _tts_jobs(payload, self._default_voice(), self.data_dir)
        if not jobs:
            raise ProviderError("缺少需要合成的文本")
        if not any(text for _number_value, text, _voice in jobs):
            raise ProviderError("缺少需要合成的文本")
        provider = self._tts_factory()
        total = len(jobs)
        for index, (number, text, voice) in enumerate(jobs):
            if not text:
                raise ProviderError(f"第 {index + 1} 段文本为空")
            produced = provider.synthesize(text, voice or None)
            audio = produced.audio if isinstance(produced, TtsResult) else bytes(produced)
            if not audio:
                raise ProviderError(f"第 {index + 1} 段语音服务没有返回音频")
            self._add_asset(task_id, f"{number:03d}.wav", audio, "audio/wav")
            self._set_progress(task_id, index + 1, total)
