"""音色参考音频的持久化。

故意独立于 ``tasks.store``：任务资源会按 TTL 清理，参考音频必须长期保留，
用于上游音色失效后的重建。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .config import settings

_SUFFIX_RE = re.compile(r"^\.[A-Za-z0-9]{1,8}$")


class VoiceSampleError(Exception):
    """参考音频路径非法或文件不存在。"""


def root() -> Path:
    return settings.voice_dir


def save(user_id: int, data: bytes, suffix: str = ".bin") -> str:
    """写入参考音频，返回相对路径（以 POSIX 分隔符存库）。"""
    if not data:
        raise VoiceSampleError("参考音频为空")
    ext = suffix if _SUFFIX_RE.match(suffix or "") else ".bin"
    base = root().resolve()
    directory = base / str(int(user_id))
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()
    target = directory / f"{digest}{ext}"
    target.write_bytes(data)
    return target.relative_to(base).as_posix()


def read(relative: str | None) -> bytes:
    """按相对路径读回参考音频；拒绝路径穿越。"""
    if not relative:
        raise VoiceSampleError("没有已保存的参考音频")
    base = root().resolve()
    target = (base / relative).resolve()
    if not target.is_relative_to(base):
        raise VoiceSampleError("非法的参考音频路径")
    if not target.is_file():
        raise VoiceSampleError("参考音频不存在")
    return target.read_bytes()
