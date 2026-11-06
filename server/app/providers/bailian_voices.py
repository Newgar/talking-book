"""阿里云百炼自定义音色（voice-enrollment）。

按「用户 + 参考音频内容 + 目标模型」寻址：同一样本只创建一次，创建成功后
音色长期有效。音色创建接口是同步 HTTP，但响应里没有状态，必须再查一次。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable

import httpx
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import voice_store
from ..billing import system_settings
from ..config import settings
from ..models import BailianVoice, utcnow
from .base import ProviderError

logger = logging.getLogger("diandushu.voice")

DEFAULT_TARGET_MODEL = "qwen-audio-3.1-tts-flash"
POLL_ATTEMPTS = 60
POLL_INTERVAL = 0.5
MAX_ATTEMPTS = 3

_ENROLLMENT_MODEL = "voice-enrollment"
_BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"
_EXT_BY_MIME = {
    "audio/wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
}

#: 进程内按「用户:指纹:目标模型」串行化，避免并发重复创建扣费。
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()

_sleep = time.sleep


def _lock_for(key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[key] = lock
        return lock


def _host(scheme: str) -> str:
    region = (os.getenv("BAILIAN_REGION") or settings.bailian_region or "beijing").strip().lower()
    workspace = (os.getenv("BAILIAN_WORKSPACE_ID") or settings.bailian_workspace_id or "").strip()
    if region == "singapore":
        if workspace:
            return f"{scheme}://{workspace}.ap-southeast-1.maas.aliyuncs.com"
        return f"{scheme}://dashscope-intl.aliyuncs.com"
    if workspace:
        return f"{scheme}://{workspace}.cn-beijing.maas.aliyuncs.com"
    return f"{scheme}://dashscope.aliyuncs.com"


def base_url() -> str:
    return f"{_host('https')}/api/v1/services/audio/tts/customization"


def ws_url() -> str:
    return f"{_host('wss')}/api-ws/v1/inference"


def headers() -> dict[str, str]:
    key = (os.getenv("BAILIAN_API_KEY") or settings.bailian_api_key or "").strip()
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def current_model() -> str:
    """百炼模型固定为 3.1-flash；plus 按字符计价，与当前成本模型不兼容。"""
    return DEFAULT_TARGET_MODEL


def _post(
    url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
) -> tuple[int, dict[str, Any]]:
    """发一次请求；测试会替换掉它，避免联网。"""
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, headers=headers, json=payload)
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    return response.status_code, body


def _call(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    return _post(
        base_url(), headers(), payload, float(settings.bailian_timeout_seconds)
    )


def _message(body: dict[str, Any]) -> str:
    for key in ("message", "code"):
        text = str(body.get(key) or "").strip()
        if text:
            return text
    output = body.get("output")
    if isinstance(output, dict):
        for key in ("message", "code"):
            text = str(output.get(key) or "").strip()
            if text:
                return text
    return "未知错误"


def fingerprint(user_id: int, sample: bytes) -> str:
    return hashlib.sha256(f"{user_id}\n".encode("utf-8") + sample).hexdigest()


def decode_sample(raw: str) -> bytes:
    """解析参考音频 Base64，兼容 ``data:audio/...;base64,`` 前缀。"""
    if not isinstance(raw, str):
        raise ProviderError("参考音频必须为 Base64 字符串")
    text = raw.strip()
    if not text:
        raise ProviderError("参考音频不能为空")

    if text[:5].lower() == "data:":
        header, separator, payload = text.partition(",")
        if not separator or "base64" not in header.lower():
            raise ProviderError("参考音频 data URL 格式错误，仅支持 Base64 编码")
        text = payload.strip()

    compact = "".join(text.split())
    if not compact:
        raise ProviderError("参考音频 Base64 内容为空")

    limit = max(1, int(settings.bailian_voice_sample_max_bytes or 10 * 1024 * 1024))
    # 先按编码长度粗筛，避免超限数据被完整解码占用内存。
    if len(compact) > limit * 4 // 3 + 8:
        raise ProviderError(f"参考音频超过 {limit // (1024 * 1024)}MB 限制")
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ProviderError("参考音频 Base64 解码失败，请检查音频数据") from exc
    if not data:
        raise ProviderError("参考音频解码后为空")
    if len(data) > limit:
        raise ProviderError(f"参考音频超过 {limit // (1024 * 1024)}MB 限制")
    return data


def _base36(value: int) -> str:
    value = max(0, int(value))
    if value == 0:
        return "0"
    digits: list[str] = []
    while value:
        value, remainder = divmod(value, 36)
        digits.append(_BASE36[remainder])
    return "".join(reversed(digits))


def _prefix_for(row: BailianVoice) -> str:
    return "d" + _base36(row.id)


def _find(db: Session, user_id: int, digest: str, target_model: str) -> BailianVoice | None:
    return db.scalar(
        select(BailianVoice).where(
            BailianVoice.user_id == user_id,
            BailianVoice.fingerprint == digest,
            BailianVoice.target_model == target_model,
        )
    )


def query_voice(voice_id: str) -> dict[str, Any]:
    status, body = _call(
        {
            "model": _ENROLLMENT_MODEL,
            "input": {"action": "query_voice", "voice_id": voice_id},
        }
    )
    if status >= 400:
        raise ProviderError(f"查询音色失败：{_message(body)}")
    output = body.get("output")
    return output if isinstance(output, dict) else {}


def list_voices(prefix: str) -> list[dict[str, Any]]:
    status, body = _call(
        {
            "model": _ENROLLMENT_MODEL,
            "input": {
                "action": "list_voice",
                "prefix": prefix,
                "page_size": 100,
                "page_index": 0,
            },
        }
    )
    if status >= 400:
        raise ProviderError(f"查询音色列表失败：{_message(body)}")
    output = body.get("output")
    items = output.get("voice_list") if isinstance(output, dict) else None
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _mime_of(sample: bytes) -> str:
    """按文件头判断参考音频格式，避免把 mp3/m4a 误标成 wav。"""
    if sample[:4] == b"RIFF" and sample[8:12] == b"WAVE":
        return "audio/wav"
    if sample[:3] == b"ID3" or sample[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if sample[4:8] == b"ftyp":
        return "audio/mp4"
    # 识别不出来时按 wav 声明，上游会按内容再校验。
    return "audio/wav"


def _create_payload(sample: bytes, prefix: str, target_model: str) -> dict[str, Any]:
    encoded = base64.b64encode(sample).decode("ascii")
    return {
        "model": _ENROLLMENT_MODEL,
        "input": {
            "action": "create_voice",
            "target_model": target_model,
            "prefix": prefix,
            "audio": f"data:{_mime_of(sample)};base64,{encoded}",
            "language_hints": ["zh"],
            "max_prompt_audio_length": 10.0,
            "enable_preprocess": False,
            "enable_volume_normalization": "false",
        },
    }


def _resolve_existing(
    db: Session, row: BailianVoice
) -> tuple[BailianVoice, bool] | None:
    """处理已存在的音色行；需要重新创建时返回 None。"""
    if row.status == "ok" and row.voice_id:
        return row, False
    if row.status == "creating" and row.voice_id:
        return _poll_until_ready(db, row), False
    if row.status == "failed" and int(row.attempt or 0) >= MAX_ATTEMPTS:
        raise ProviderError("音色创建失败次数过多，请更换参考音频")
    return None


def _insert_placeholder(
    db: Session, user_id: int, digest: str, sample: bytes, target_model: str
) -> BailianVoice | None:
    row = BailianVoice(
        user_id=user_id,
        fingerprint=digest,
        target_model=target_model,
        status="creating",
        sample_sha256=hashlib.sha256(sample).hexdigest(),
        attempt=0,
        create_cost_yuan=0.0,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # 并发插入撞唯一约束：回滚后复用已有行。
        db.rollback()
        return None
    db.refresh(row)
    return row


def _poll_until_ready(db: Session, row: BailianVoice) -> BailianVoice:
    attempts = max(1, int(POLL_ATTEMPTS))
    for index in range(attempts):
        if not row.voice_id:
            break
        try:
            output = query_voice(row.voice_id)
        except ProviderError:
            output = {}
        state = str(output.get("status") or "").strip().upper()
        if state == "OK":
            row.status = "ok"
            row.error = None
            db.commit()
            return row
        if "FAIL" in state or "ERROR" in state:
            row.status = "failed"
            row.attempt = int(row.attempt or 0) + 1
            row.error = f"音色状态异常：{state}"[:300]
            db.commit()
            raise ProviderError("音色创建失败，请更换参考音频重试")
        if index < attempts - 1:
            _sleep(POLL_INTERVAL)
    # 上游还在部署：保留创建结果，下次只查询、不重建。
    row.status = "creating"
    db.commit()
    return row


def _create_and_poll(
    db: Session, row: BailianVoice, sample: bytes, target_model: str
) -> tuple[BailianVoice, bool]:
    if not row.prefix:
        row.prefix = _prefix_for(row)
        db.commit()

    try:
        status, body = _post(
            base_url(),
            headers(),
            _create_payload(sample, row.prefix, target_model),
            float(settings.bailian_timeout_seconds),
        )
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        # 上游可能已经建好但响应丢了：按 prefix 认领孤儿音色。
        try:
            orphans = list_voices(row.prefix)
        except ProviderError:
            orphans = []
        if len(orphans) == 1:
            row.voice_id = str(orphans[0].get("voice_id") or "").strip() or None
            row.status = "creating"
            db.commit()
            if row.voice_id:
                return _poll_until_ready(db, row), True
        row.status = "failed"
        row.attempt = int(row.attempt or 0) + 1
        row.error = "音色创建超时，请重试"
        db.commit()
        raise ProviderError("音色创建超时，请重试") from exc

    text = _message(body)
    if status >= 400:
        # 百炼没有音色数量硬上限：超出免费额度后按 0.01 元/个正常创建。
        # 上游任何 4xx 都按普通失败处理，累计次数，由用户换音频或稍后重试。
        row.status = "failed"
        row.attempt = int(row.attempt or 0) + 1
        row.error = text[:300]
        db.commit()
        raise ProviderError(f"音色创建失败：{text}")

    output = body.get("output")
    voice_id = ""
    if isinstance(output, dict):
        voice_id = str(output.get("voice_id") or "").strip()
    if not voice_id:
        row.status = "failed"
        row.attempt = int(row.attempt or 0) + 1
        row.error = "上游未返回音色编号"
        db.commit()
        raise ProviderError("音色创建失败：上游未返回音色编号")

    row.voice_id = voice_id
    row.request_id = str(body.get("request_id") or "").strip() or None
    row.create_cost_yuan = system_settings.voice_create_cost_yuan(db)
    row.status = "creating"
    row.error = None
    try:
        suffix = _EXT_BY_MIME.get(_mime_of(sample), ".bin")
        row.sample_path = voice_store.save(row.user_id, sample, suffix)
    except (OSError, voice_store.VoiceSampleError) as exc:
        # 落盘失败不能让已经建好的音色不可用，只是以后无法自动重建。
        logger.warning("音色 %s 参考音频落盘失败：%s", row.id, exc)
    db.commit()
    return _poll_until_ready(db, row), True


def ensure_voice(
    db: Session,
    user_id: int,
    sample: bytes,
    target_model: str | None = None,
) -> tuple[BailianVoice, bool]:
    """确保用户拥有该样本对应的音色，返回 ``(行, 是否新建)``。"""
    if not sample:
        raise ProviderError("参考音频不能为空")
    target = (target_model or DEFAULT_TARGET_MODEL).strip() or DEFAULT_TARGET_MODEL
    digest = fingerprint(user_id, sample)
    lock = _lock_for(f"{user_id}:{digest}:{target}")

    with lock:
        row = _find(db, user_id, digest, target)
        if row is not None:
            resolved = _resolve_existing(db, row)
            if resolved is not None:
                return resolved

        if row is None:
            row = _insert_placeholder(db, user_id, digest, sample, target)
            if row is None:
                # 并发插入：另一个线程已经建好占位行，重新按分支处理。
                row = _find(db, user_id, digest, target)
                if row is None:
                    raise ProviderError("音色创建失败，请稍后重试")
                resolved = _resolve_existing(db, row)
                if resolved is not None:
                    return resolved

        return _create_and_poll(db, row, sample, target)


def resolve_voice_id(db: Session, user_id: int, voice_key: str) -> str:
    """把用户侧 ``bv_12`` 解析成上游 voice_id，并刷新最近使用时间。"""
    if not str(voice_key or "").strip():
        raise ProviderError("百炼语音必须指定音色")
    row = _row_by_key(db, user_id, voice_key)
    if row is None:
        raise ProviderError("音色不存在或不属于当前用户")
    if row.status == "failed":
        raise ProviderError("音色已失效，请在音色管理中重建后再试")
    if row.status != "ok" or not row.voice_id:
        raise ProviderError("音色尚未就绪，请稍后重试")
    if row.target_model != current_model():
        raise ProviderError(
            f"音色由 {row.target_model} 创建，当前模型是 {current_model()}，请重建音色"
        )
    row.last_used_at = utcnow()
    db.commit()
    return row.voice_id


def _row_by_key(db: Session, user_id: int, voice_key: str) -> BailianVoice | None:
    key = str(voice_key or "").strip()
    if not key.startswith("bv_"):
        return None
    try:
        row_id = int(key[3:])
    except (TypeError, ValueError):
        return None
    row = db.get(BailianVoice, row_id)
    if row is None or row.user_id != user_id:
        return None
    return row


def find_voice(db: Session, user_id: int, voice_key: str) -> BailianVoice | None:
    """按用户侧 ``bv_12`` 查找并校验归属。"""
    return _row_by_key(db, user_id, voice_key)


def design_voice(
    db: Session, user_id: int, voice_prompt: str, preview_text: str
) -> tuple[BailianVoice, bytes]:
    """用文字描述创建音色，返回 ``(行, 试音音频)``。"""
    prompt = (voice_prompt or "").strip()
    text = (preview_text or "").strip()
    if not prompt:
        raise ProviderError("音色描述不能为空")
    if not text:
        raise ProviderError("试音文本不能为空")

    digest = hashlib.sha256(
        f"design:{uuid.uuid4().hex}:{time.time_ns()}".encode()
    ).hexdigest()
    row = BailianVoice(
        user_id=user_id,
        fingerprint=digest,
        target_model=DEFAULT_TARGET_MODEL,
        status="creating",
        sample_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        voice_prompt=prompt[:500],
        attempt=0,
        create_cost_yuan=0.0,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    row.prefix = _prefix_for(row)
    db.commit()

    try:
        status, body = _post(
            base_url(),
            headers(),
            {
                "model": _ENROLLMENT_MODEL,
                "input": {
                    "action": "create_voice",
                    "target_model": DEFAULT_TARGET_MODEL,
                    "prefix": row.prefix,
                    "voice_prompt": row.voice_prompt,
                    "preview_text": text,
                    "language_hints": ["zh"],
                },
            },
            float(settings.bailian_timeout_seconds),
        )
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        row.status = "failed"
        row.attempt = int(row.attempt or 0) + 1
        row.error = "音色设计超时"
        db.commit()
        raise ProviderError("音色设计超时，请重试") from exc

    if status >= 400:
        message = _message(body)
        row.status = "failed"
        row.attempt = int(row.attempt or 0) + 1
        row.error = message[:300]
        db.commit()
        raise ProviderError(f"音色设计失败：{message}")

    output = body.get("output") if isinstance(body.get("output"), dict) else {}
    voice_id = str(output.get("voice_id") or "").strip()
    preview = output.get("preview_audio")
    encoded = str(preview.get("data") or "") if isinstance(preview, dict) else ""

    if not voice_id:
        row.status = "failed"
        row.attempt = int(row.attempt or 0) + 1
        row.error = "上游未返回音色编号"
        db.commit()
        raise ProviderError("音色设计失败：上游未返回音色编号")
    if not encoded:
        row.status = "failed"
        row.attempt = int(row.attempt or 0) + 1
        row.error = "上游未返回试音音频"
        db.commit()
        raise ProviderError("音色设计失败：上游未返回试音音频")
    try:
        audio = base64.b64decode(encoded, validate=False)
    except (binascii.Error, ValueError) as exc:
        row.status = "failed"
        row.attempt = int(row.attempt or 0) + 1
        row.error = "上游返回的试音音频无效"
        db.commit()
        raise ProviderError("音色设计失败：上游返回的试音音频无效") from exc

    row.voice_id = voice_id
    row.request_id = str(body.get("request_id") or "").strip() or None
    row.create_cost_yuan = system_settings.voice_create_cost_yuan(db)
    row.create_seq = int(row.create_seq or 0) + 1
    row.status = "creating"
    row.error = None
    row.last_used_at = utcnow()
    db.commit()

    return _poll_until_ready(db, row), audio


def delete_voice(voice_id: str) -> None:
    """删除上游音色；上游已不存在时视为成功。"""
    voice = str(voice_id or "").strip()
    if not voice:
        return
    status, body = _post(
        base_url(),
        headers(),
        {
            "model": _ENROLLMENT_MODEL,
            "input": {"action": "delete_voice", "voice_id": voice},
        },
        float(settings.bailian_timeout_seconds),
    )
    if status >= 400:
        message = _message(body)
        lowered = message.lower()
        if status == 404 or "not found" in lowered or "不存在" in message:
            return
        raise ProviderError(f"删除音色失败：{message}")


def sync_bindings(db: Session, user_id: int, voice_keys: list[str]) -> dict[str, int]:
    """用客户端上报的集合整体替换该用户的绑定状态。"""
    wanted = {
        str(key).strip()
        for key in voice_keys or []
        if str(key or "").strip().startswith("bv_")
    }
    rows = db.scalars(
        select(BailianVoice).where(BailianVoice.user_id == user_id)
    ).all()
    bound = 0
    for row in rows:
        key = f"bv_{row.id}"
        if key in wanted and row.status != "deleted":
            row.bound = True
            row.bound_at = utcnow()
            bound += 1
        else:
            row.bound = False
    db.commit()
    return {"bound": bound, "unbound": max(0, len(rows) - bound)}


def cleanup_orphans(
    db: Session, *, dry_run: bool, now: datetime | None = None
) -> dict[str, int | bool]:
    """删除未被绑定、创建满 1 天且 3 天未使用的音色。"""
    current = now or utcnow()
    rows = db.scalars(
        select(BailianVoice).where(
            BailianVoice.status != "deleted",
            BailianVoice.bound.is_(False),
            BailianVoice.voice_id.is_not(None),
            BailianVoice.voice_id != "",
            BailianVoice.created_at <= current - timedelta(days=1),
            or_(
                BailianVoice.last_used_at.is_(None),
                BailianVoice.last_used_at <= current - timedelta(days=3),
            ),
        )
    ).all()

    deleted = 0
    failed = 0
    for row in rows:
        if dry_run:
            logger.info(
                "voice cleanup dry-run: 将删除 %s（user=%s）", row.voice_id, row.user_id
            )
            continue
        try:
            delete_voice(row.voice_id or "")
        except ProviderError as exc:
            failed += 1
            logger.warning("voice cleanup 删除 %s 失败：%s", row.voice_id, exc)
            continue
        row.status = "deleted"
        row.deleted_at = current
        db.commit()
        deleted += 1

    return {
        "candidates": len(rows),
        "deleted": deleted,
        "failed": failed,
        "dry_run": dry_run,
    }


#: 上游表示“这个 voice_id 不存在”的常见文案。
_VOICE_GONE_MARKERS = (
    "voice not found",
    "voice_not_found",
    "voice does not exist",
    "invalid voice",
    "音色不存在",
)


def is_voice_gone(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in _VOICE_GONE_MARKERS)


def mark_voice_missing(db: Session, user_id: int, voice_key: str) -> None:
    """把失效音色标成 failed，并清零失败计数，允许直接重建。"""
    row = _row_by_key(db, user_id, voice_key)
    if row is None:
        return
    row.status = "failed"
    row.attempt = 0
    row.error = "上游音色已失效，需要重建"
    db.commit()


def rebuild_voice(
    db: Session,
    user_id: int,
    voice_key: str,
    sample: bytes | None = None,
    before_create: Callable[[BailianVoice], None] | None = None,
) -> tuple[BailianVoice, bool]:
    """用已保存的样本（或新样本）重建音色。

    ``before_create`` 在真正调用上游之前、行锁内执行，路由用它做预扣；
    这样扣费与创建一一对应，并发重建也不会重复扣。
    """
    if not str(voice_key or "").strip():
        raise ProviderError("百炼语音必须指定音色")
    row = _row_by_key(db, user_id, voice_key)
    if row is None:
        raise ProviderError("音色不存在或不属于当前用户")

    start_seq = int(row.create_seq or 0)
    lock = _lock_for(f"row:{row.id}")
    with lock:
        db.refresh(row)
        # 另一个请求已经重建过：不重复创建、不重复扣费。
        if int(row.create_seq or 0) != start_seq:
            return row, False
        if row.status == "ok" and row.voice_id:
            return row, False

        data = sample
        if not data:
            try:
                data = voice_store.read(row.sample_path)
            except voice_store.VoiceSampleError as exc:
                raise ProviderError("缺少参考音频，请重新上传后再重建") from exc
        if not data:
            raise ProviderError("缺少参考音频，请重新上传后再重建")

        digest = fingerprint(user_id, data)
        target = current_model()
        if digest != row.fingerprint or target != row.target_model:
            other = _find(db, user_id, digest, target)
            if other is not None and other.id != row.id:
                raise ProviderError("该音频已对应另一个音色，请直接使用那个音色")

        row.fingerprint = digest
        row.target_model = target
        row.sample_sha256 = hashlib.sha256(data).hexdigest()
        try:
            suffix = _EXT_BY_MIME.get(_mime_of(data), ".bin")
            row.sample_path = voice_store.save(user_id, data, suffix)
        except (OSError, voice_store.VoiceSampleError) as exc:
            logger.warning("音色 %s 重建时落盘失败：%s", row.id, exc)

        row.voice_id = None
        row.prefix = None
        row.status = "failed"
        row.attempt = 0
        row.error = None
        row.create_seq = int(row.create_seq or 0) + 1
        if before_create is not None:
            before_create(row)
        db.commit()

        return _create_and_poll(db, row, data, target)


def _isoformat(value: object) -> str | None:
    if value is None:
        return None
    text = getattr(value, "isoformat", None)
    if callable(text):
        return str(text(timespec="seconds")) + "Z"
    return str(value)


def voice_public(row: BailianVoice) -> dict[str, Any]:
    return {
        "voice_key": f"bv_{row.id}",
        "voice_id": row.voice_id,
        "status": row.status,
        "target_model": row.target_model,
        "created_at": _isoformat(row.created_at),
        "last_used_at": _isoformat(row.last_used_at),
    }
