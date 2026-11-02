"""真实硬件码。

Windows 下通过 PowerShell/WMI 读取主板与系统盘序列号，清洗后与固定盐一起做
sha256；读取失败时回退到 `platform.node() + uuid.getnode()`。

`data/device_id` 只是上一次读取失败时的兜底缓存：每次启动都会优先尝试真实
硬件，只有硬件读取失败才使用缓存，避免换硬件后仍沿用旧设备号。
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import subprocess
import uuid
from pathlib import Path

from .store import atomic_write_bytes

CACHE_FILE = "device_id"
DEVICE_SALT = "diandushu-device"
POWERSHELL_TIMEOUT = 10
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

BOARD_SCRIPT = "(Get-CimInstance Win32_BaseBoard).SerialNumber"
DISK_SCRIPT = (
    "(Get-CimInstance Win32_DiskDrive | "
    "Where-Object { $_.Index -eq 0 } | "
    "Select-Object -First 1).SerialNumber"
)

# WMI 常见的占位值，视作“没有读到”。
_PLACEHOLDERS = {
    "tobefilledbyoem",
    "to be filled by o.e.m.",
    "defaultstring",
    "default string",
    "none",
    "unknown",
    "n/a",
    "notapplicable",
    "not applicable",
    "systemserialnumber",
    "0",
}


def _default_data_dir() -> Path:
    raw = os.environ.get("WINPY_DATA_DIR")
    if raw:
        return Path(raw).resolve()
    return (Path(__file__).resolve().parents[2] / "data").resolve()


def _data_path(data_dir: str | Path | None) -> Path:
    return Path(data_dir).resolve() if data_dir is not None else _default_data_dir()


def _stdout(completed: object) -> str:
    value = getattr(completed, "stdout", "") or ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "ignore")
    return str(value)


def _run_powershell(script: str) -> str:
    """调用一次 PowerShell；任何异常都交给上层回退。"""
    completed = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
        timeout=POWERSHELL_TIMEOUT,
    )
    if int(getattr(completed, "returncode", 0) or 0) != 0:
        return ""
    return _stdout(completed)


def _first_line(text: str) -> str:
    for line in str(text or "").replace("\r", "\n").split("\n"):
        if line.strip():
            return line.strip()
    return ""


def clean_serial(value: object) -> str:
    """去掉空白；全 0、空值和常见 OEM 占位值都视为无效。"""
    if value is None:
        return ""
    text = re.sub(r"\s+", "", str(value)).strip()
    if not text:
        return ""
    if set(text) == {"0"}:
        return ""
    if text.lower() in _PLACEHOLDERS:
        return ""
    return text


def _read_serial(script: str) -> str:
    try:
        return clean_serial(_first_line(_run_powershell(script)))
    except Exception:  # noqa: BLE001 - 任何读取失败都走回退
        return ""


def hardware_raw() -> str:
    """主板序列号|系统盘序列号；都读不到时返回空串。"""
    parts = [part for part in (_read_serial(BOARD_SCRIPT), _read_serial(DISK_SCRIPT)) if part]
    return "|".join(parts)


def fallback_raw() -> str:
    return f"{platform.node()}{uuid.getnode()}"


def digest(raw: str) -> str:
    return hashlib.sha256(f"{raw}{DEVICE_SALT}".encode("utf-8")).hexdigest()


def _cache_path(data_dir: str | Path | None) -> Path:
    return _data_path(data_dir) / CACHE_FILE


def cached_device_id(data_dir: str | Path | None = None) -> str:
    """只读缓存，不触发硬件探测。"""
    try:
        value = _cache_path(data_dir).read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return value if HEX64_RE.fullmatch(value) else ""


def _write_cache(data_dir: str | Path | None, value: str) -> None:
    try:
        atomic_write_bytes(_cache_path(data_dir), value.encode("utf-8"))
    except OSError:
        # 缓存写不进去不影响本次设备码使用。
        pass


def device_id(data_dir: str | Path | None = None) -> str:
    """返回 64 位十六进制设备码。

    真实硬件优先；硬件读取失败才用 `data/device_id` 缓存；缓存也没有时用
    `platform.node() + uuid.getnode()` 回退并写入缓存。
    """
    raw = hardware_raw()
    if raw:
        value = digest(raw)
        _write_cache(data_dir, value)
        return value

    cached = cached_device_id(data_dir)
    if cached:
        return cached

    value = digest(fallback_raw())
    _write_cache(data_dir, value)
    return value


def device_summary(value: str | None = None, data_dir: str | Path | None = None) -> str:
    """给界面展示的短设备码，如 `AB12…9F`。"""
    text = str(value or "").strip() or device_id(data_dir)
    if len(text) <= 6:
        return text
    return f"{text[:4].upper()}…{text[-2:].upper()}"


def mask_device_id(value: str | None = None, data_dir: str | Path | None = None) -> str:
    return device_summary(value, data_dir)
