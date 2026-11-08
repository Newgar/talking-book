"""生成链路：大纲落库、图片/音频任务轮询与资源落地。

云端只在任务线程里访问；任何失败都会写回进程内任务状态，绝不留下
"running" 僵尸任务。所有 book.json 更新都走 LibraryStore.save_book 的
临时文件 + os.replace，保证原子性。
"""

from __future__ import annotations

import base64
import re
import threading
import time
from pathlib import Path
from typing import Any

from .. import models
from ..errors import (
    CloudError,
    NotFoundError,
    PathSecurityError,
    ValidationError,
)
from . import cloud as cloud_module
from .cloud import CloudClient, read_session
from .store import (
    WINDOWS_BAD_CHARS,
    atomic_write_bytes,
    resolve_in_root,
)

IMAGE_SIZE = "1024x1024"
TASK_TIMEOUT_SECONDS = 15 * 60
# 任务状态每 3 秒查询一次，避免频繁打 server。
POLL_INTERVAL_SECONDS = 3.0
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
AUDIO_SUFFIXES = {".wav", ".mp3"}
MAX_CHARACTER_REF_BYTES = 10 * 1024 * 1024

# 同一项目的图片/音频任务可能并行，保存 book.json 时必须串行化读改写。
_BOOK_SAVE_LOCK = threading.RLock()
_ORIGINAL_CLOUD_CLIENT = CloudClient
_ORIGINAL_CLOUD_METHODS = {
    name: getattr(CloudClient, name)
    for name in ("outline", "create_task", "get_task", "get_asset")
}


class JobCancelled(Exception):
    """云端任务被取消，不是失败。"""


# --------------------------------------------------------------------------- 云端客户端


def _client_class() -> type[CloudClient]:
    """允许测试替换 generation.CloudClient 或 cloud.CloudClient。"""
    if CloudClient is not _ORIGINAL_CLOUD_CLIENT:
        return CloudClient
    return getattr(cloud_module, "CloudClient", _ORIGINAL_CLOUD_CLIENT)


def _client_is_patched(client_class: Any) -> bool:
    if client_class is not _ORIGINAL_CLOUD_CLIENT:
        return True
    return any(
        getattr(client_class, name) is not original
        for name, original in _ORIGINAL_CLOUD_METHODS.items()
    )


def make_client(app_state: Any) -> Any:
    factory = getattr(app_state, "cloud_client_factory", None)
    if factory is not None:
        return factory() if callable(factory) else factory

    session = read_session(app_state.data_dir)
    token = session.get("token")
    client_class = _client_class()
    if not token and not _client_is_patched(client_class):
        raise CloudError("尚未注册云端账号，请刷新账号后重试", 401)
    settings = app_state.settings.get()
    return client_class(
        settings["cloud_base_url"],
        token=token or "",
        data_dir=app_state.data_dir,
    )


def close_client(client: Any) -> None:
    try:
        client.close()
    except Exception:  # noqa: BLE001 - 关闭失败不影响业务结果
        pass


# --------------------------------------------------------------------------- 通用


def _text(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return str(value).strip()[:limit]


def _page_map(book: dict[str, Any]) -> dict[int, dict[str, Any]]:
    result: dict[int, dict[str, Any]] = {}
    for page in book.get("pages") or []:
        if isinstance(page, dict) and isinstance(page.get("number"), int):
            result[int(page["number"])] = page
    return result


def validate_numbers(
    book: dict[str, Any],
    numbers: list[int] | None,
    include_cover: bool = False,
) -> list[int]:
    total = len(book.get("pages") or [])
    if numbers is None:
        return list(range(1, total + 1))
    if not isinstance(numbers, list):
        raise ValidationError("numbers 不能为空")
    if not numbers:
        # 允许只生成封面：空页码列表 + include_cover 是合法请求。
        if include_cover:
            return []
        raise ValidationError("numbers 不能为空")
    result: list[int] = []
    for raw in numbers:
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValidationError("页码必须是整数")
        if not 1 <= raw <= total:
            raise ValidationError(f"页码超出范围：{raw}（共 {total} 页）")
        if raw not in result:
            result.append(raw)
    if not result:
        raise ValidationError("没有需要生成的页面")
    return result


def _task_id(created: dict[str, Any]) -> str:
    task_id = created.get("task_id") or created.get("id")
    if not task_id:
        raise CloudError("云端创建任务后没有返回任务 ID", 502)
    return str(task_id)


def _asset_names(finished: dict[str, Any]) -> list[str]:
    result = finished.get("result")
    raw = None
    if isinstance(result, dict):
        raw = result.get("assets")
    if not raw:
        raw = finished.get("assets")
    names: list[str] = []
    for entry in raw or []:
        if isinstance(entry, dict):
            name = entry.get("name") or entry.get("filename")
        else:
            name = entry
        if name:
            names.append(str(name))
    return names


def _number_from_asset(name: str) -> int | None:
    stem = Path(str(name)).stem
    return int(stem) if stem.isdigit() else None


def _assets_for_numbers(asset_names: list[str], numbers: list[int]) -> list[str | None]:
    """优先按资源名里的页号匹配，匹配不全时按返回顺序对应。"""
    if not asset_names:
        return [None for _ in numbers]
    by_number: dict[int, str] = {}
    for name in asset_names:
        number = _number_from_asset(name)
        if number is not None and number not in by_number:
            by_number[number] = name
    if all(number in by_number for number in numbers):
        return [by_number[number] for number in numbers]
    return [
        asset_names[index] if index < len(asset_names) else None
        for index in range(len(numbers))
    ]


def _safe_asset_name(name: str, default_suffix: str, allowed: set[str]) -> str:
    """拒绝路径分隔符与 ..，确保资源只能落在 pages/ 或 audio/ 下。"""
    raw = str(name or "").strip()
    if not raw:
        raise ValidationError("云端没有返回资源文件名")
    if "/" in raw or "\\" in raw or ".." in raw:
        raise PathSecurityError("云端资源文件名不能包含路径分隔符")
    if any(char in WINDOWS_BAD_CHARS or ord(char) < 32 for char in raw):
        raise ValidationError("云端资源文件名包含非法字符")
    base = raw
    suffix = Path(base).suffix.lower()
    if not suffix:
        base = f"{base}{default_suffix}"
        suffix = default_suffix
    if suffix not in allowed:
        raise ValidationError(f"云端资源格式不支持：{suffix}")
    if len(base) > 120:
        raise ValidationError("云端资源文件名过长")
    return base


def _wait_for_task(
    client: Any,
    jobs: Any,
    job_id: str,
    task_id: str,
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    deadline = time.monotonic() + (
        TASK_TIMEOUT_SECONDS if timeout is None else float(timeout)
    )
    while True:
        task = client.get_task(task_id)
        if not isinstance(task, dict):
            raise CloudError("云端返回的任务状态无法解析", 502)
        status = str(task.get("status") or "").lower()
        if status == "done":
            return task
        if status == "failed":
            message = str(task.get("error") or task.get("message") or "云端任务失败")
            raise CloudError(message, 502)
        if status == "cancelled":
            raise JobCancelled("云端任务已取消")

        progress = task.get("progress")
        if isinstance(progress, (int, float)):
            local = 5 + int(80 * max(0, min(100, float(progress))) / 100)
            jobs.set_progress(job_id, local, f"云端生成中：{int(progress)}%")

        if time.monotonic() >= deadline:
            raise CloudError("云端任务超时（15 分钟），请稍后重试", 504)
        time.sleep(POLL_INTERVAL_SECONDS)


def _remember_balance(jobs: Any, job_id: str, created: dict[str, Any]) -> int | None:
    balance = created.get("balance")
    if isinstance(balance, int):
        jobs.update(job_id, balance=balance)
        return balance
    return None


def _finish_message(label: str, done: int, total: int, failed: list[int], balance: int | None) -> str:
    if failed:
        message = f"{label}生成结束：成功 {done} 页，失败 {len(failed)} 页（{', '.join(map(str, failed))}）"
    else:
        message = f"{label}生成完成：共 {done} 页"
    if balance is not None:
        message += f"；当前余额 {balance}"
    return message


# --------------------------------------------------------------------------- 大纲


def _selected_characters(
    book: dict[str, Any],
    character_ids: list[str] | None,
    library: Any,
) -> list[str]:
    people = [dict(item) for item in (book.get("characters") or []) if isinstance(item, dict)]
    existing = {str(item.get("id")): item for item in people}
    selected: list[str] = []
    seen: set[str] = set()

    for raw in character_ids or []:
        cid = str(raw or "").strip()
        if not cid or not re.fullmatch(models.SLUG_PATTERN, cid):
            raise ValidationError(f"角色 ID 不合法：{raw}")
        if cid in seen:
            continue
        seen.add(cid)
        if cid not in existing:
            person: dict[str, Any] | None = None
            try:
                data = library.get(cid)
            except (NotFoundError, ValidationError):
                data = None
            if isinstance(data, dict):
                person = {
                    "id": cid,
                    "name_cn": _text(data.get("name_cn"), 100) or cid,
                    "name_en": _text(data.get("name_en"), 100) or cid,
                }
            if person is None:
                person = {"id": cid, "name_cn": cid, "name_en": cid}
            existing[cid] = person
            people.append(person)
        selected.append(cid)

    if not selected:
        selected = [str(item["id"]) for item in people if item.get("id")]

    if not selected:
        person = {"id": "narrator", "name_cn": "旁白", "name_en": "Narrator"}
        people.append(person)
        existing["narrator"] = person
        selected = ["narrator"]

    book["characters"] = people
    return selected


def _character_profile(
    app_state: Any, character_id: str, fallback: dict[str, Any] | None
) -> dict[str, Any]:
    """优先角色库里的完整资料；缺失时退回书里保存的最小字段。"""
    library = getattr(app_state, "characters", None)
    if library is not None:
        try:
            data = library.get(character_id)
        except (NotFoundError, ValidationError):
            data = None
        except Exception:  # noqa: BLE001 - 取不到资料就用书里的兜底
            data = None
        if isinstance(data, dict):
            return data
    return dict(
        fallback
        or {"id": character_id, "name_cn": character_id, "name_en": character_id}
    )


def _page_character_ids(
    source: dict[str, Any], fallback_id: str, known: set[str]
) -> list[str]:
    """取云端页面的角色：只保留书中已有角色，去重后最多 4 个。"""
    picked: list[str] = []
    raw = source.get("character_ids")
    if isinstance(raw, list):
        for item in raw:
            cid = _text(item, 64)
            if cid in known and cid not in picked:
                picked.append(cid)
            if len(picked) >= 4:
                break
    if not picked:
        picked = [fallback_id]
    return picked


def _cover_character_ids(
    source: dict[str, Any], known_ids: list[str], known: set[str]
) -> list[str]:
    """取云端封面的角色：只保留书中已有角色，去重后 1–4 个；空则全部角色前 4。"""
    picked: list[str] = []
    raw = source.get("character_ids")
    if isinstance(raw, list):
        for item in raw:
            cid = _text(item, 64)
            if cid in known and cid not in picked:
                picked.append(cid)
            if len(picked) >= 4:
                break
    return picked or list(known_ids[:4])


def _apply_outline(
    book: dict[str, Any],
    *,
    page_count: int,
    result: dict[str, Any],
    selected: list[str],
) -> dict[str, Any]:
    raw_pages = result.get("pages")
    if not isinstance(raw_pages, list) or not raw_pages:
        raise CloudError("云端大纲没有返回可用的页面", 502)

    known_ids = [
        str(item.get("id"))
        for item in book.get("characters") or []
        if isinstance(item, dict) and item.get("id")
    ]
    known = set(known_ids)
    pages: list[dict[str, Any]] = []
    for index in range(page_count):
        source = raw_pages[index] if index < len(raw_pages) and isinstance(raw_pages[index], dict) else {}
        number = index + 1
        pages.append(
            {
                "number": number,
                "character_ids": _page_character_ids(
                    source, selected[index % len(selected)], known
                ),
                "word_cn": _text(source.get("word_cn"), 100) or "待填写",
                "word_en": _text(source.get("word_en"), 100) or "TBD",
                "visual_description": _text(source.get("visual_description"), 2000),
                "image_prompt": _text(source.get("image_prompt"), 4000),
                "transcript_cn": _text(source.get("transcript_cn"), 1000),
                "image": "",
                "audio": "",
                "status": {"script": "done", "image": "pending", "audio": "pending"},
            }
        )

    book["pages"] = pages
    book["meta"]["page_count"] = page_count
    for key in ("title_cn", "title_en"):
        value = result.get(key)
        if isinstance(value, str) and value.strip():
            book["meta"][key] = value.strip()[:200]

    raw_cover = result.get("cover")
    if not isinstance(raw_cover, dict):
        raw_cover = {}
    book["cover"] = {
        "character_ids": _cover_character_ids(raw_cover, known_ids, known),
        "visual_description": _text(raw_cover.get("visual_description"), 2000),
        "image_prompt": _text(raw_cover.get("image_prompt"), 4000),
        "image": "",
        "status": {"image": "pending"},
    }
    return book


def generate_outline(
    app_state: Any,
    project_id: str,
    payload: models.OutlineGenerateRequest,
) -> dict[str, Any]:
    store = app_state.projects
    book = store.get_project(project_id)
    selected = _selected_characters(book, payload.character_ids, app_state.characters)
    by_id = {str(item["id"]): item for item in book["characters"]}

    request: dict[str, Any] = {
        "theme": payload.theme,
        "page_count": payload.page_count,
        "characters": [
            _character_profile(app_state, cid, by_id.get(cid)) for cid in selected
        ],
    }
    # 优先用本次请求的画风，否则回退到项目的画风。
    style = payload.style
    if style is None:
        meta = book.get("meta")
        if isinstance(meta, dict) and isinstance(meta.get("art_style"), dict):
            style = meta["art_style"]
    if style is not None:
        request["style"] = style
    client = make_client(app_state)
    try:
        result = client.outline(request)
    finally:
        close_client(client)

    if not isinstance(result, dict):
        raise CloudError("云端大纲返回格式不正确", 502)
    book = _apply_outline(
        book,
        page_count=int(payload.page_count),
        result=result,
        selected=selected,
    )
    book["meta"]["theme"] = str(payload.theme or "").strip()[:500]
    return store.save_book(project_id, book)


# --------------------------------------------------------------------------- 任务启动


def start_image_job(
    app_state: Any,
    project_id: str,
    numbers: list[int],
    include_cover: bool = False,
) -> str:
    total = len(numbers) + (1 if include_cover else 0)
    job = app_state.jobs.create("image", project_id=project_id, total=total)
    thread = threading.Thread(
        target=_run_image_job,
        args=(app_state, project_id, list(numbers), job["id"], include_cover),
        name=f"winpy-image-{job['id'][:8]}",
        daemon=True,
    )
    thread.start()
    return str(job["id"])


def start_audio_job(app_state: Any, project_id: str, numbers: list[int]) -> str:
    job = app_state.jobs.create("audio", project_id=project_id, total=len(numbers))
    thread = threading.Thread(
        target=_run_audio_job,
        args=(app_state, project_id, list(numbers), job["id"]),
        name=f"winpy-audio-{job['id'][:8]}",
        daemon=True,
    )
    thread.start()
    return str(job["id"])


# --------------------------------------------------------------------------- 图片


def _save_image(
    store: Any,
    project_id: str,
    number: int,
    filename: str,
    content: bytes,
) -> None:
    pages_dir = (store.project_dir(project_id) / "pages").resolve()
    pages_dir.mkdir(parents=True, exist_ok=True)
    target = (pages_dir / filename).resolve()
    if target.parent != pages_dir:
        raise PathSecurityError("图片路径越出了 pages 目录")
    atomic_write_bytes(target, content)

    with _BOOK_SAVE_LOCK:
        book = store.get_project(project_id)
        if number == 0:
            cover = book.get("cover")
            if not isinstance(cover, dict):
                raise NotFoundError("封面不存在")
            cover["image"] = f"pages/{filename}"
            status = dict(cover.get("status") or {})
            status["image"] = "done"
            cover["status"] = status
            store.save_book(project_id, book)
            return
        page = _page_map(book).get(number)
        if page is None:
            raise NotFoundError(f"第 {number} 页不存在")
        page["image"] = f"pages/{filename}"
        status = dict(page.get("status") or {})
        status["image"] = "done"
        page["status"] = status
        store.save_book(project_id, book)


def _read_character_image_b64(directory: Path, relative: str) -> str | None:
    """读取角色目录内的形象图；越界、缺失、空文件或超限都返回 None。"""
    text = _text(relative, 260)
    if not text:
        return None
    try:
        path = resolve_in_root(directory, text, "角色形象图")
    except (PathSecurityError, ValidationError):
        return None
    if not path.is_file():
        return None
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size <= 0 or size > MAX_CHARACTER_REF_BYTES:
        return None
    try:
        content = path.read_bytes()
    except OSError:
        return None
    if not content or len(content) > MAX_CHARACTER_REF_BYTES:
        return None
    return base64.b64encode(content).decode("ascii")


def _character_ref(app_state: Any, character_id: str) -> dict[str, Any] | None:
    """角色参考图 → {"id", "name", "image_b64"}；优先 avatar，缺失回退 ref_images[0]。"""
    cid = _text(character_id, 64)
    if not cid or not re.fullmatch(models.SLUG_PATTERN, cid):
        return None
    library = getattr(app_state, "characters", None)
    if library is None:
        return None
    try:
        directory = library.character_dir(cid)
        if not directory.is_dir():
            return None
        data = library.get(cid)
    except (NotFoundError, ValidationError, PathSecurityError):
        return None
    except Exception:  # noqa: BLE001 - 读角色失败只跳过参考图
        return None
    if not isinstance(data, dict):
        return None

    encoded: str | None = None
    avatar = _text(data.get("avatar"), 260)
    if avatar:
        encoded = _read_character_image_b64(directory, avatar)

    if not encoded:
        refs = data.get("ref_images")
        if isinstance(refs, list) and refs:
            first = refs[0]
            if isinstance(first, str):
                encoded = _read_character_image_b64(directory, first)
    if not encoded:
        return None
    return {
        "id": cid,
        "name": _text(data.get("name_cn"), 100) or cid,
        "image_b64": encoded,
    }


def _character_ref_b64(app_state: Any, character_id: str) -> str | None:
    """角色唯一形象图的 base64；没有可用图片时返回 None。"""
    entry = _character_ref(app_state, character_id)
    return entry["image_b64"] if entry else None


def _page_character_refs(
    app_state: Any,
    page: dict[str, Any],
    cache: dict[str, dict[str, Any] | None],
) -> list[dict[str, Any]]:
    """页面的角色参考图列表（最多 4 个）；同一任务内按角色 ID 缓存。"""
    raw = page.get("character_ids")
    if not isinstance(raw, list):
        return []
    refs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw[:4]:
        cid = _text(item, 64)
        if not cid or cid in seen:
            continue
        seen.add(cid)
        if cid not in cache:
            try:
                cache[cid] = _character_ref(app_state, cid)
            except Exception:  # noqa: BLE001 - 读图失败不能中断生图
                cache[cid] = None
        entry = cache[cid]
        if entry:
            refs.append(dict(entry))
    return refs


def _run_image_job(
    app_state: Any,
    project_id: str,
    numbers: list[int],
    job_id: str,
    include_cover: bool = False,
) -> None:
    jobs = app_state.jobs
    jobs.start(job_id, "正在准备图片任务")
    balance: int | None = None
    done = 0
    try:
        store = app_state.projects
        book = store.get_project(project_id)
        pages = _page_map(book)
        payload_pages: list[dict[str, Any]] = []
        ref_cache: dict[str, dict[str, Any] | None] = {}
        for number in numbers:
            page = pages.get(number)
            if page is None:
                jobs.page_failed(job_id, number)
                continue
            prompt = _text(page.get("image_prompt"), 4000) or _text(
                page.get("visual_description"), 2000
            )
            item: dict[str, Any] = {
                "number": number,
                "image_prompt": prompt,
                "size": IMAGE_SIZE,
            }
            refs = _page_character_refs(app_state, page, ref_cache)
            if refs:
                item["character_refs"] = refs
            payload_pages.append(item)

        # 封面作为伪页面（number=0）追加在普通页之后，资产名固定为 000.png。
        if include_cover:
            cover = book.get("cover")
            if not isinstance(cover, dict):
                cover = {}
            cover_prompt = _text(cover.get("image_prompt"), 4000) or _text(
                cover.get("visual_description"), 2000
            )
            cover_item: dict[str, Any] = {
                "number": 0,
                "image_prompt": cover_prompt,
                "size": IMAGE_SIZE,
            }
            refs = _page_character_refs(app_state, cover, ref_cache)
            if refs:
                cover_item["character_refs"] = refs
            payload_pages.append(cover_item)

        pending = [int(item["number"]) for item in payload_pages]
        if not pending:
            raise ValidationError("没有需要生成图片的页面")

        jobs.set_progress(job_id, 3, "正在提交图片任务")
        client = make_client(app_state)
        try:
            created = client.create_task("image", {"pages": payload_pages})
            balance = _remember_balance(jobs, job_id, created)
            task_id = _task_id(created)
            finished = _wait_for_task(client, jobs, job_id, task_id)
            names = _assets_for_numbers(_asset_names(finished), pending)

            for number, asset_name in zip(pending, names):
                if not asset_name:
                    jobs.page_failed(job_id, number)
                    continue
                try:
                    filename = _safe_asset_name(asset_name, ".png", IMAGE_SUFFIXES)
                    content, _media_type = client.get_asset(task_id, asset_name)
                    _save_image(store, project_id, number, filename, content)
                except Exception:  # noqa: BLE001 - 单页失败不应中断其他页
                    jobs.page_failed(job_id, number)
                    continue
                jobs.page_done(job_id, number)
                done += 1
        finally:
            close_client(client)

        failed = list((jobs.snapshot(job_id) or {}).get("pages_failed") or [])
        if failed or done == 0:
            jobs.finish(
                job_id,
                "failed",
                _finish_message("图片", done, len(pending), failed, balance),
            )
        else:
            jobs.finish(
                job_id,
                "done",
                _finish_message("图片", done, len(pending), failed, balance),
            )
    except JobCancelled as exc:
        jobs.finish(job_id, "cancelled", str(exc))
    except Exception as exc:  # noqa: BLE001 - 任何异常都要落到任务状态
        jobs.finish(job_id, "failed", f"图片生成失败：{exc}")


# --------------------------------------------------------------------------- 音频


def _voice_for(app_state: Any, character_id: str) -> str:
    try:
        data = app_state.characters.get(character_id)
    except (NotFoundError, ValidationError):
        data = None
    if isinstance(data, dict):
        voice_id = data.get("voice_id")
        if isinstance(voice_id, str) and voice_id.strip():
            return voice_id.strip()
        preset = data.get("voice_preset")
        if isinstance(preset, str) and preset.strip():
            return preset.strip()
    return character_id


def _save_audio(
    store: Any,
    project_id: str,
    number: int,
    filename: str,
    content: bytes,
) -> None:
    audio_dir = (store.project_dir(project_id) / "audio").resolve()
    audio_dir.mkdir(parents=True, exist_ok=True)
    target = (audio_dir / filename).resolve()
    if target.parent != audio_dir:
        raise PathSecurityError("音频路径越出了 audio 目录")
    atomic_write_bytes(target, content)

    with _BOOK_SAVE_LOCK:
        book = store.get_project(project_id)
        page = _page_map(book).get(number)
        if page is None:
            raise NotFoundError(f"第 {number} 页不存在")
        page["audio"] = f"audio/{filename}"
        status = dict(page.get("status") or {})
        status["audio"] = "done"
        page["status"] = status
        store.save_book(project_id, book)


def _run_audio_job(app_state: Any, project_id: str, numbers: list[int], job_id: str) -> None:
    jobs = app_state.jobs
    jobs.start(job_id, "正在准备音频任务")
    balance: int | None = None
    done = 0
    try:
        store = app_state.projects
        book = store.get_project(project_id)
        pages = _page_map(book)
        items: list[dict[str, Any]] = []
        for number in numbers:
            page = pages.get(number)
            if page is None:
                jobs.page_failed(job_id, number)
                continue
            # 朗读文本统一为：中文单词，英文单词，中文台词。
            text = "，".join(
                value
                for value in (
                    _text(page.get("word_cn"), 100),
                    _text(page.get("word_en"), 100),
                    _text(page.get("transcript_cn"), 1000),
                )
                if value
            )
            ids = page.get("character_ids")
            first = _text(ids[0], 64) if isinstance(ids, list) and ids else ""
            voice = _voice_for(app_state, first or "narrator")
            items.append({"number": number, "text": text, "voice": voice})

        pending = [int(item["number"]) for item in items]
        if not pending:
            raise ValidationError("没有需要生成音频的页面")

        jobs.set_progress(job_id, 3, "正在提交音频任务")
        client = make_client(app_state)
        try:
            # items 是本地契约；texts/voice_ref 兼容当前云端 TTS 实现。
            payload = {
                "items": items,
                "texts": [item["text"] for item in items],
            }
            created = client.create_task("tts", payload)
            balance = _remember_balance(jobs, job_id, created)
            task_id = _task_id(created)
            finished = _wait_for_task(client, jobs, job_id, task_id)
            names = _assets_for_numbers(_asset_names(finished), pending)

            for number, asset_name in zip(pending, names):
                if not asset_name:
                    jobs.page_failed(job_id, number)
                    continue
                try:
                    _safe_asset_name(asset_name, ".wav", AUDIO_SUFFIXES)
                    content, _media_type = client.get_asset(task_id, asset_name)
                    filename = f"{number:03d}.wav"
                    _save_audio(store, project_id, number, filename, content)
                except Exception:  # noqa: BLE001 - 单页失败不应中断其他页
                    jobs.page_failed(job_id, number)
                    continue
                jobs.page_done(job_id, number)
                done += 1
        finally:
            close_client(client)

        failed = list((jobs.snapshot(job_id) or {}).get("pages_failed") or [])
        if failed or done == 0:
            jobs.finish(
                job_id,
                "failed",
                _finish_message("音频", done, len(pending), failed, balance),
            )
        else:
            jobs.finish(
                job_id,
                "done",
                _finish_message("音频", done, len(pending), failed, balance),
            )
    except JobCancelled as exc:
        jobs.finish(job_id, "cancelled", str(exc))
    except Exception as exc:  # noqa: BLE001 - 任何异常都要落到任务状态
        jobs.finish(job_id, "failed", f"音频生成失败：{exc}")
