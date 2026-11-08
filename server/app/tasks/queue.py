"""任务队列与执行：pending → running → done | failed | cancelled。"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from ..billing import concurrency, credits, pricing, system_settings, usage
from ..config import settings
from ..db import SessionLocal, get_price
from ..models import Task, TaskStatus, TaskType, User, utcnow
from ..providers import (
    ProviderError,
    bailian_voices,
    build_chat_provider,
    build_image_provider,
    build_tts_provider,
    newapi_admin,
    tts_choice,
)
from ..providers.base import TtsResult, VoiceGoneError
from ..providers.newapi import current_usage_collection, start_usage_collection
from ..orchestrator.outline import generate_outline
from ..services.ref_image import compose_character_refs, reference_map_prompt
from . import store

logger = logging.getLogger("diandushu.tasks")

DEFAULT_PAGE_COUNT = 4
MAX_REF_IMAGE_BYTES = 10 * 1024 * 1024
MAX_CHARACTER_REFS = 4
#: 模型名包含这些关键字时，视为支持多张参考图直传的渠道。
MULTI_IMAGE_MODEL_HINTS = ("doubao", "seedream")

#: 任务类型 → 钱包消费备注；未知类型沿用兜底文案。
TASK_SETTLE_NOTES = {
    TaskType.OUTLINE: "文本生成",
    TaskType.PROMPT: "文本生成",
    TaskType.IMAGE: "图片生成",
    TaskType.TTS: "音频生成",
}


def settle_note(task_type: str) -> str:
    return TASK_SETTLE_NOTES.get(task_type, "任务结算")


def refund_note(task_type: str) -> str:
    label = TASK_SETTLE_NOTES.get(task_type)
    return f"{label}失败退款" if label else "任务失败退款"


def _decode_ref_image(raw: object, index: int) -> bytes:
    """解析可选的参考图 Base64；返回 b"" 表示走文生图。

    兼容 ``data:image/png;base64,...`` 前缀，解码后限制 10MB。
    """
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
            raise ProviderError(
                f"第 {index + 1} 页参考图 data URL 格式错误，仅支持 Base64 编码"
            )
        text = payload.strip()

    compact = "".join(text.split())
    if not compact:
        raise ProviderError(f"第 {index + 1} 页参考图 Base64 内容为空")
    # 先按长度粗筛，避免超限数据被完整解码占用内存。
    if len(compact) > MAX_REF_IMAGE_BYTES * 4 // 3 + 8:
        raise ProviderError(f"第 {index + 1} 页参考图超过 10MB 限制")
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ProviderError(
            f"第 {index + 1} 页参考图 Base64 解码失败，请检查图片数据"
        ) from exc
    if len(data) > MAX_REF_IMAGE_BYTES:
        raise ProviderError(f"第 {index + 1} 页参考图超过 10MB 限制")
    if not data:
        raise ProviderError(f"第 {index + 1} 页参考图解码后为空")
    return data


def _character_refs(item: dict, index: int) -> tuple[list[bytes], list[str]]:
    """解析页面的多角色参考图，最多取前 3 张。

    每项形如 ``{"id": "peppa", "name": "佩奇", "image_b64": "..."}``；
    ``name`` 缺失时回退到 ``id``，再回退到「角色N」。
    """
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
        labels.append(
            str(ref.get("name") or ref.get("id") or f"角色{position + 1}")
        )
        if len(images) >= MAX_CHARACTER_REFS:
            break
    return images, labels


def _multi_image_model(provider: object) -> bool:
    model = str(getattr(provider, "model", "") or "").lower()
    return any(hint in model for hint in MULTI_IMAGE_MODEL_HINTS)


def _with_reference_map(
    prompt: str, labels: list[str], *, composite: bool
) -> str:
    return f"{reference_map_prompt(labels, composite=composite)}\n\n{prompt}"


def _page_count(payload: dict) -> int:
    try:
        return max(1, int(payload.get("page_count") or DEFAULT_PAGE_COUNT))
    except (TypeError, ValueError):
        return DEFAULT_PAGE_COUNT


def estimate_units(task_type: str, payload: dict) -> float:
    if task_type == TaskType.OUTLINE:
        # 文本按百万 token 计价：每页约 0.8 千 token = 0.0008 M token。
        return round(_page_count(payload) * 0.8 / 1000, 6)
    if task_type == TaskType.PROMPT:
        return 0.0005
    if task_type == TaskType.IMAGE:
        pages = payload.get("pages")
        if isinstance(pages, list) and pages:
            return len(pages)
        try:
            return max(1, int(payload.get("count") or 1))
        except (TypeError, ValueError):
            return 1
    if task_type == TaskType.TTS:
        texts: list[str] = []
        items = payload.get("items")
        if isinstance(items, list) and items:
            texts = [
                str(item.get("text") or "") for item in items if isinstance(item, dict)
            ]
        else:
            raw = payload.get("texts")
            if isinstance(raw, list) and raw:
                texts = [str(text or "") for text in raw]
            else:
                texts = [str(payload.get("text") or "")]
        chars = sum(len(text.strip()) for text in texts)
        # 中文朗读约 4.5 字/秒，预扣按预估秒数。
        return round(max(1.0, chars / 4.5), 1)
    return 1


def estimate_cost(db: Session, task_type: str, payload: dict) -> tuple[float, float, int]:
    """返回 (预估用量, 元单价, 预估扣费积分)。"""
    qty = estimate_units(task_type, payload)
    quote = pricing.quote(db, pricing.price_kind(task_type), qty)
    return quote["qty"], quote["price_yuan"], int(quote["points"])


def prepare_task(db: Session, user_id: int, task_type: str, payload: dict) -> tuple[Task, int]:
    """落库并预扣积分，返回 (任务, 预扣金额)。

    预扣失败时会删除任务行，保证不留脏数据。
    """
    import uuid

    _units, _unit_price, cost = estimate_cost(db, task_type, payload)
    task = Task(
        id=str(uuid.uuid4()),
        user_id=user_id,
        type=task_type,
        status=TaskStatus.PENDING,
        progress=0,
        payload_json=json.dumps(payload, ensure_ascii=False),
        reserved=cost,
        settled=0,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    try:
        credits.reserve(user_id, cost, task.id, "任务预扣")
    except Exception:
        db.delete(task)
        db.commit()
        raise
    return task, cost


def _set_progress(db: Session, task: Task, progress: int) -> None:
    task.progress = max(0, min(100, int(progress)))
    db.commit()


def _cancelled(db: Session, task_id: str) -> bool:
    db.expire_all()
    current = db.get(Task, task_id)
    return current is None or current.status == TaskStatus.CANCELLED


def _asset_public(name: str, size: int, content_type: str) -> dict:
    return {"name": name, "size": size, "content_type": content_type}


def _run_outline(db: Session, task: Task, payload: dict, api_key: str | None = None) -> dict:
    page_count = _page_count(payload)
    model = system_settings.text_model(db)
    outline = generate_outline(
        theme=str(payload.get("theme") or "动物园的一天"),
        page_count=page_count,
        characters=payload.get("characters") or [],
        style=payload.get("style") if isinstance(payload.get("style"), dict) else None,
        chat=(
            build_chat_provider(api_key=api_key, model=model)
            if model
            else (build_chat_provider(api_key=api_key) if api_key else build_chat_provider())
        ),
    )
    _set_progress(db, task, 90)
    return outline


def _run_images(
    db: Session, task: Task, payload: dict, api_key: str | None = None
) -> dict:
    model = system_settings.image_model(db)
    if model:
        provider = build_image_provider(api_key=api_key, model=model)
    elif api_key:
        provider = build_image_provider(api_key=api_key)
    else:
        provider = build_image_provider()
    pages = payload.get("pages")
    if not isinstance(pages, list) or not pages:
        pages = [{"number": 1, "prompt": payload.get("prompt") or ""}]
    default_size = str(payload.get("size") or "1024x1024")

    jobs: list[tuple[int, dict, str]] = []
    for index, page in enumerate(pages):
        item = page if isinstance(page, dict) else {}
        prompt = str(
            item.get("image_prompt")
            or item.get("prompt")
            or payload.get("prompt")
            or ""
        )
        if not prompt.strip():
            raise ProviderError(f"第 {index + 1} 页缺少图片提示词")
        jobs.append((index, item, prompt))

    def render(job: tuple[int, dict, str]) -> bytes:
        index, item, prompt = job
        size = str(item.get("size") or default_size)
        refs, labels = _character_refs(item, index)
        if refs:
            if _multi_image_model(provider):
                multi_prompt = _with_reference_map(
                    prompt, labels, composite=False
                )
                edit_many = getattr(provider, "edit_many", None)
                if callable(edit_many):
                    try:
                        return edit_many(refs, multi_prompt, size)
                    except ProviderError as exc:
                        logger.warning(
                            "第 %d 页多图编辑失败，回退合成参考图：%s",
                            index + 1,
                            exc,
                        )
                else:
                    logger.warning(
                        "第 %d 页图片渠道不支持多图参考，回退合成参考图",
                        index + 1,
                    )
            try:
                composed = compose_character_refs(refs, labels)
            except ValueError as exc:
                raise ProviderError(str(exc)) from exc
            composite_prompt = _with_reference_map(
                prompt, labels, composite=True
            )
            return provider.edit(composed, composite_prompt, size)

        # 旧版单张参考图：保持原有透传行为，不改提示词。
        legacy_ref = _decode_ref_image(item.get("ref_image_b64"), index)
        return provider.edit(legacy_ref, prompt, size)

    workers = system_settings.image_concurrency(db)
    images = concurrency.run_many(render, jobs, workers)

    assets: list[dict] = []
    total = len(jobs)
    for index, ((_index, item, _prompt), data) in enumerate(zip(jobs, images)):
        if _cancelled(db, task.id):
            return {"assets": assets, "cancelled": True}
        raw_number = item.get("number")
        if raw_number in (None, ""):
            number = index + 1
        else:
            try:
                number = int(raw_number)
            except (TypeError, ValueError) as exc:
                raise ProviderError(f"第 {index + 1} 页的页码无效") from exc
        name = f"{number:03d}.png"
        store.write_asset(task.id, name, data)
        assets.append(_asset_public(name, len(data), "image/png"))
        _set_progress(db, task, 10 + int(80 * (index + 1) / total))
    return {"assets": assets, "pages": total}


def _tts_jobs(payload: dict) -> list[tuple[int, str, str | None]]:
    """把 tts 载荷归一化为 [(页码, 文本, 音色)]。

    新格式 ``items`` 支持逐页页码与角色音色；旧格式 ``texts`` 按顺序从 1 编号。
    """
    voice_ref = payload.get("voice_ref")
    default_voice = str(voice_ref) if voice_ref else None
    items = payload.get("items")
    if isinstance(items, list) and items:
        jobs: list[tuple[int, str, str | None]] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise ProviderError(f"第 {index + 1} 项语音参数格式错误")
            text = str(item.get("text") or "")
            raw_number = item.get("number")
            if raw_number in (None, ""):
                number = index + 1
            else:
                try:
                    number = int(raw_number)
                except (TypeError, ValueError) as exc:
                    raise ProviderError(f"第 {index + 1} 项的页码无效") from exc
                if number < 1:
                    raise ProviderError(f"第 {index + 1} 项的页码必须从 1 开始")
            voice = item.get("voice")
            jobs.append((number, text, str(voice) if voice else default_voice))
        return jobs

    texts = payload.get("texts")
    if not isinstance(texts, list) or not texts:
        texts = [str(payload.get("text") or "")]
    return [(index + 1, str(text), default_voice) for index, text in enumerate(texts)]


def _split_tts_result(produced: object, text: str) -> TtsResult:
    """兼容两种 provider 契约，统一返回 ``TtsResult``：

    - ``TtsResult``：带上游返回的原始时长 / token 用量，直接用于计费；
    - 老实现只返回 bytes：按中文朗读速度估算，避免账单为 0。
    """
    if isinstance(produced, TtsResult):
        audio = produced.audio
        seconds = max(0.0, float(produced.duration_seconds or 0))
        input_tokens = int(produced.input_tokens or 0)
        output_tokens = int(produced.output_tokens or 0)
        request_id = produced.request_id
    else:
        audio = bytes(produced)  # type: ignore[arg-type]
        seconds = 0.0
        input_tokens = 0
        output_tokens = 0
        request_id = None
    if seconds <= 0:
        seconds = max(0.5, len(text.strip()) / 4.5)
    return TtsResult(
        audio=audio,
        duration_seconds=round(seconds, 3),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        request_id=request_id,
    )


def _tts_model_name(choice: str) -> str:
    """账本里记录的必须是实际使用的模型，不能被 mock 开关覆盖。"""
    if choice == "bailian":
        return bailian_voices.current_model()
    if choice == "doubao":
        return settings.doubao_audio_model
    if choice == "mock":
        return "mock"
    return settings.newapi_tts_model


def _run_tts(
    db: Session, task: Task, payload: dict, api_key: str | None = None
) -> dict:
    choice = tts_choice(payload)
    provider = build_tts_provider(api_key=api_key, choice=choice)
    jobs = _tts_jobs(payload)
    if not any(text.strip() for _number, text, _voice in jobs):
        raise ProviderError("缺少需要合成的文本")
    assets: list[dict] = []
    total = len(jobs)
    for index, (_number, text, _voice) in enumerate(jobs):
        if not text.strip():
            raise ProviderError(f"第 {index + 1} 段文本为空")

    # 百炼的音色键必须在主线程解析成上游 voice_id；工作线程里不碰数据库。
    resolved_voices: dict[str, str] = {}
    if choice == "bailian":
        keys = sorted({voice for _number, _text, voice in jobs if voice})
        for key in keys:
            resolved_voices[key] = bailian_voices.resolve_voice_id(
                db, task.user_id, key
            )

    model_name = _tts_model_name(choice)

    def synthesize(job: tuple[int, str, str | None]) -> TtsResult:
        _number, text, voice = job
        voice_ref = resolved_voices.get(voice, voice) if voice else voice
        try:
            produced = provider.synthesize(
                text, voice_ref, payload.get("references")
            )
        except ProviderError as exc:
            if choice == "bailian" and voice and bailian_voices.is_voice_gone(exc):
                raise VoiceGoneError(str(exc), voice) from exc
            raise
        return _split_tts_result(produced, text)

    workers = system_settings.audio_concurrency(db)
    try:
        produced = concurrency.run_many(synthesize, jobs, workers)
    except VoiceGoneError as exc:
        # 主线程里落库；工作线程不碰数据库会话。
        bailian_voices.mark_voice_missing(db, task.user_id, exc.voice_key)
        raise ProviderError(
            f"音色 {exc.voice_key} 已失效，请在音色管理中重建后再试"
        ) from exc

    seconds_total = 0.0
    detail: list[dict] = []
    for index, ((number, text, _voice), item) in enumerate(zip(jobs, produced)):
        if _cancelled(db, task.id):
            return {"assets": assets, "cancelled": True}
        seconds_total += item.duration_seconds
        detail.append(
            {
                "number": number,
                "seconds": item.duration_seconds,
                "chars": len(text.strip()),
                "input_tokens": item.input_tokens,
                "output_tokens": item.output_tokens,
                "request_id": item.request_id,
                "model": model_name,
            }
        )
        name = f"{number:03d}.wav"
        store.write_asset(task.id, name, item.audio)
        assets.append(_asset_public(name, len(item.audio), "audio/wav"))
        _set_progress(db, task, 10 + int(80 * (index + 1) / total))
    return {
        "assets": assets,
        "segments": total,
        "seconds": round(seconds_total, 3),
        "segments_detail": detail,
    }


def _run_prompt(db: Session, task: Task, payload: dict) -> dict:
    from ..orchestrator.prompt import rebuild_prompt

    page = payload.get("page") if isinstance(payload.get("page"), dict) else payload
    prompt = rebuild_prompt(
        page,
        payload.get("style") if isinstance(payload.get("style"), dict) else None,
        payload.get("character") if isinstance(payload.get("character"), dict) else None,
    )
    _set_progress(db, task, 90)
    return {"image_prompt": prompt}


def _actual_units(task_type: str, payload: dict, result: dict) -> int:
    if task_type == TaskType.IMAGE:
        assets = result.get("assets") or []
        if assets:
            return len(assets)
    if task_type == TaskType.TTS:
        assets = result.get("assets") or []
        if assets:
            return len(assets)
    return estimate_units(task_type, payload)


def _tts_usage_entry(
    quote: dict,
    *,
    model: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    request_id: str | None = None,
) -> dict:
    return {
        "modality": "tts",
        "model": model
        or ("mock" if settings.mock_providers else settings.newapi_tts_model),
        "qty": quote["qty"],
        "unit": quote["unit"],
        "points": quote["points"],
        "price_snapshot": quote["price_yuan"],
        "price_yuan": quote["price_yuan"],
        "ratio_snapshot": quote["ratio"],
        "cost_yuan": quote["cost_yuan"],
        "cost_points": quote["cost_points"],
        "upstream_quota": None,
        "prompt_tokens": int(input_tokens or 0),
        "completion_tokens": int(output_tokens or 0),
        "request_id": request_id,
    }


def execute_task(task_id: str) -> None:
    """同步执行单个任务；由队列放到线程池里调用。"""
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        if task is None or task.status != TaskStatus.PENDING:
            return
        task.status = TaskStatus.RUNNING
        task.progress = 5
        db.commit()
        try:
            payload: dict[str, Any] = json.loads(task.payload_json or "{}")
            api_key: str | None = None
            needs_newapi = not settings.mock_providers
            if needs_newapi and task.type == TaskType.TTS:
                # 直连豆包/百炼不需要 new-api 令牌；没有 new-api 也能单独跑语音。
                if tts_choice(payload) in {"doubao", "bailian"}:
                    needs_newapi = False
            if needs_newapi:
                user = db.get(User, task.user_id)
                if user is None:
                    raise ProviderError("用户不存在")
                try:
                    newapi_admin.ensure_user_token(user, db)
                except newapi_admin.NewAPIError as exc:
                    logger.warning("任务 %s 初始化用户模型令牌失败：%s", task_id, exc)
                    raise ProviderError("用户模型令牌初始化失败，请稍后重试") from exc
                api_key = user.newapi_token_key

            sink = start_usage_collection()
            if task.type == TaskType.OUTLINE:
                result = _run_outline(db, task, payload, api_key)
            elif task.type == TaskType.IMAGE:
                result = _run_images(db, task, payload, api_key)
            elif task.type == TaskType.TTS:
                result = _run_tts(db, task, payload, api_key)
            elif task.type == TaskType.PROMPT:
                result = _run_prompt(db, task, payload)
            else:
                raise ProviderError("不支持的任务类型")

            if result.get("cancelled") or _cancelled(db, task_id):
                return

            reserved = int(task.reserved or 0)
            if task.type == TaskType.TTS:
                # 语音按上游返回的原始秒数逐段结算，不走 new-api 的 quota。
                detail = result.get("segments_detail") or [
                    {"seconds": float(result.get("seconds") or 0)}
                ]
                usage_entries = []
                actual = 0
                for item in detail:
                    seconds = float(item.get("seconds") or 0)
                    input_tokens = int(item.get("input_tokens") or 0)
                    output_tokens = int(item.get("output_tokens") or 0)
                    cost_yuan = None
                    if input_tokens + output_tokens > 0:
                        cost_yuan = (
                            input_tokens
                            * system_settings.bailian_tts_input_yuan_per_mtoken(db)
                            + output_tokens
                            * system_settings.bailian_tts_output_yuan_per_mtoken(db)
                        ) / 1_000_000
                    quote = pricing.quote(
                        db, "audio", seconds, cost_yuan=cost_yuan
                    )
                    actual += int(quote["points"])
                    usage_entries.append(
                        _tts_usage_entry(
                            quote,
                            model=item.get("model"),
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                            request_id=item.get("request_id"),
                        )
                    )
            else:
                units = _actual_units(task.type, payload, result)
                _unit, unit_price = get_price(db, pricing.price_kind(task.type))
                actual, usage_entries = usage.resolve_usage(
                    sink,
                    task_type=task.type,
                    units=units,
                    unit_price=unit_price,
                    reserved=reserved,
                    ratio=system_settings.points_per_yuan(db),
                )
            user_id = task.user_id
            outcome = db.execute(
                update(Task)
                .where(Task.id == task_id, Task.status == TaskStatus.RUNNING)
                .values(
                    status=TaskStatus.DONE,
                    progress=100,
                    result_json=json.dumps(result, ensure_ascii=False),
                    settled=actual,
                    updated_at=utcnow(),
                )
            )
            db.commit()
            if outcome.rowcount == 0:
                # 任务已被取消，不能再结算。
                return
            try:
                credits.settle(
                    user_id,
                    task_id,
                    actual,
                    reason=settle_note(task.type),
                    usage=usage_entries,
                )
            except credits.CreditError as exc:
                logger.warning("任务 %s 结算失败：%s", task_id, exc)
        except Exception as exc:  # noqa: BLE001 - 失败必须落库并退款
            db.rollback()
            current = db.get(Task, task_id)
            if current is None or current.status == TaskStatus.CANCELLED:
                return
            message = str(exc) if isinstance(exc, ProviderError) else "任务执行失败，请稍后重试"
            current.status = TaskStatus.FAILED
            current.error = message
            current.progress = min(current.progress, 99)
            db.commit()
            try:
                credits.refund(current.user_id, current.id, refund_note(current.type))
            except credits.CreditError as refund_error:
                logger.warning("任务 %s 退款失败：%s", current.id, refund_error)
            logger.exception("任务 %s 执行失败", task_id)
    finally:
        db.close()


class TaskQueue:
    """进程内 asyncio 队列；单 worker 串行执行，避免本地 SQLite 写竞争。"""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[str] | None = None
        self._worker: asyncio.Task | None = None

    async def start(self) -> None:
        if self._queue is None:
            self._queue = asyncio.Queue()
            self._worker = asyncio.create_task(self._loop(), name="worker-tasks")

    async def stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass
        self._worker = None
        self._queue = None

    async def put(self, task_id: str) -> None:
        if self._queue is None:
            await self.start()
        assert self._queue is not None
        await self._queue.put(task_id)

    async def _loop(self) -> None:
        assert self._queue is not None
        while True:
            task_id = await self._queue.get()
            try:
                await asyncio.to_thread(execute_task, task_id)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 单任务异常不能拖垮 worker
                logger.exception("任务 %s 队列执行异常", task_id)
            finally:
                self._queue.task_done()


task_queue = TaskQueue()
