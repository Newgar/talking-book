"""任务临时资源存储：``data/tmp/<task_id>/``，按 TTL 清理。"""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

from ..config import settings

_TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_ASSET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class AssetError(Exception):
    """资源路径非法或资源不存在。"""


def _check_task_id(task_id: str) -> str:
    if not _TASK_ID_RE.match(task_id or "") or ".." in task_id:
        raise AssetError("非法的任务编号")
    return task_id


def safe_asset_name(name: str) -> str:
    if not _ASSET_NAME_RE.match(name or "") or ".." in name:
        raise AssetError("非法的资源名称")
    return name


def root() -> Path:
    return settings.asset_dir


def task_dir(task_id: str, create: bool = False) -> Path:
    path = root() / _check_task_id(task_id)
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def write_asset(task_id: str, name: str, data: bytes) -> Path:
    safe_asset_name(name)
    directory = task_dir(task_id, create=True)
    target = directory / name
    resolved = target.resolve()
    if not str(resolved).startswith(str(directory.resolve())):
        raise AssetError("非法的资源路径")
    resolved.write_bytes(data)
    return resolved


def asset_path(task_id: str, name: str) -> Path:
    safe_asset_name(name)
    directory = task_dir(task_id)
    target = (directory / name).resolve()
    if not str(target).startswith(str(directory.resolve())):
        raise AssetError("非法的资源路径")
    if not target.is_file():
        raise AssetError("资源不存在")
    return target


def cleanup_expired(hours: int | None = None) -> int:
    """删除最后修改时间超过 TTL 的任务目录，返回删除数量。"""
    ttl_hours = settings.asset_ttl_hours if hours is None else hours
    cutoff = time.time() - max(0, ttl_hours) * 3600
    base = root()
    if not base.exists():
        return 0
    removed = 0
    for entry in base.iterdir():
        try:
            modified = entry.stat().st_mtime
        except OSError:
            continue
        if modified >= cutoff:
            continue
        try:
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed
