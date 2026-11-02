"""真实硬件码。

Windows 下通过一次 PowerShell/WMI 调用同时读取主板与系统盘序列号，清洗后
与固定盐一起做 sha256；读取失败时回退到 `platform.node() + uuid.getnode()`。

进程内只探测一次：首次成功读取后缓存在模块级变量，后续调用 O(1)。
`data/device_id` 只是上一次探测失败时的兜底缓存：每次启动仍优先尝试真实
硬件，只有硬件读取失败才使用缓存，避免换硬件后仍沿用旧设备号。

调试/测试可用环境变量 `WINPY_DEVICE_ID` 直接覆盖，此时完全不碰 WMI。
"""

from __future__ import annotations

import hashlib
import json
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

# 一次 PowerShell 调用同时取主板与系统盘（Index=0）序列号，输出压缩 JSON。
WMI_SCRIPT = (
    "$board=(Get-CimInstance Win32_BaseBoard).SerialNumber;"
    "$disk=(Get-CimInstance Win32_DiskDrive -Filter 'Index=0').SerialNumber;"
    "@{board=$board;disk=$disk} | ConvertTo-Json -Compress"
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

# 进程内缓存：只在真实硬件成功读取后写入。
_CACHE_ID = ""
_ORIGINAL_SUBPROCESS_RUN = subprocess.run


def reset_cache() -> None:
    """清空进程内缓存（测试或模拟换硬件时使用）。"""
    global _CACHE_ID
    _CACHE_ID = ""


def _subprocess_is_stubbed() -> bool:
    """测试替换了 subprocess.run 时绕过模块缓存，方便验证各种探测分支。"""
    return subprocess.run is not _ORIGINAL_SUBPROCESS_RUN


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


def _parse_serials(output: str) -> str:
    """解析 JSON（优先）或两行文本，返回 `主板|硬盘`。"""
    text = str(output or "").strip()
    if not text:
        return ""

    board = ""
    disk = ""
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        data = None
    if isinstance(data, dict):
        board = clean_serial(data.get("board"))
        disk = clean_serial(data.get("disk"))
    else:
        # 兼容测试或旧版 PowerShell 返回的两行纯文本。
        lines = [line for line in text.replace("\r", "\n").split("\n") if line.strip()]
        if lines:
            board = clean_serial(lines[0])
        if len(lines) > 1:
            disk = clean_serial(lines[1])

    return "|".join(part for part in (board, disk) if part)


def hardware_raw() -> str:
    """主板序列号|系统盘序列号；都读不到时返回空串。"""
    try:
        return _parse_serials(_run_powershell(WMI_SCRIPT))
    except Exception:  # noqa: BLE001 - 任何读取失败都走回退
        return ""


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
    """返回设备码。

    优先级：`WINPY_DEVICE_ID` 环境变量 > 进程内缓存 > 真实硬件 >
    `data/device_id` 文件缓存 > `platform.node() + uuid.getnode()` 回退。
    """
    override = os.environ.get("WINPY_DEVICE_ID", "").strip()
    if override:
        return override

    global _CACHE_ID
    stubbed = _subprocess_is_stubbed()
    if _CACHE_ID and not stubbed:
        return _CACHE_ID

    raw = hardware_raw()
    if raw:
        value = digest(raw)
        _write_cache(data_dir, value)
        if not stubbed:
            _CACHE_ID = value
        return value

    cached = cached_device_id(data_dir)
    if cached:
        return cached

    value = digest(fallback_raw())
    _write_cache(data_dir, value)
    return value


def device_summary(value: str | None = None, data_dir: str | Path | None = None) -> str:
    """给界面展示的短设备码，如 `53E39C...6782F`（纯 ASCII）。"""
    text = str(value or "").strip() or device_id(data_dir)
    if len(text) <= 11:
        return text
    return f"{text[:6].upper()}...{text[-5:].upper()}"


def mask_device_id(value: str | None = None, data_dir: str | Path | None = None) -> str:
    return device_summary(value, data_dir)
