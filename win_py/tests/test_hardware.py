"""硬件码：WMI 读取、清洗、缓存与回退。"""

from __future__ import annotations

import hashlib
import subprocess
from types import SimpleNamespace

from app.services import hardware


def _patch_hardware(monkeypatch, board: str, disk: str) -> None:
    def fake_run(command, **_kwargs):
        script = command[-1]
        if "Win32_BaseBoard" in script:
            return SimpleNamespace(returncode=0, stdout=f"  {board}  \n")
        return SimpleNamespace(returncode=0, stdout=f"{disk}\r\n")

    monkeypatch.setattr(hardware.subprocess, "run", fake_run)


def _patch_fallback(monkeypatch, node: str = "TEST-PC", node_id: int = 123456789) -> None:
    monkeypatch.setattr(hardware.platform, "node", lambda: node)
    monkeypatch.setattr(hardware.uuid, "getnode", lambda: node_id)


def test_device_id_is_stable_hex_and_cached(monkeypatch, tmp_path) -> None:
    _patch_hardware(monkeypatch, "BOARD-ABC", "DISK-XYZ")

    first = hardware.device_id(tmp_path)
    second = hardware.device_id(tmp_path)

    assert first == second
    assert len(first) == 64
    assert all(char in "0123456789abcdef" for char in first)
    assert (tmp_path / "device_id").read_text(encoding="utf-8").strip() == first


def test_device_id_falls_back_when_serials_are_all_zero(monkeypatch, tmp_path) -> None:
    _patch_hardware(monkeypatch, "00000000", "0 0 0")
    _patch_fallback(monkeypatch, "ZERO-PC", 42)

    expected = hashlib.sha256(
        f"ZERO-PC42{hardware.DEVICE_SALT}".encode("utf-8")
    ).hexdigest()
    assert hardware.device_id(tmp_path) == expected


def test_device_id_falls_back_on_subprocess_error(monkeypatch, tmp_path) -> None:
    def boom(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="powershell", timeout=10)

    monkeypatch.setattr(hardware.subprocess, "run", boom)
    _patch_fallback(monkeypatch, "BOOM-PC", 7)

    expected = hardware.digest("BOOM-PC7")
    assert hardware.device_id(tmp_path) == expected


def test_cached_device_id_is_used_only_when_hardware_fails(monkeypatch, tmp_path) -> None:
    _patch_hardware(monkeypatch, "BOARD-ABC", "DISK-XYZ")
    real = hardware.device_id(tmp_path)

    def boom(*_args, **_kwargs):
        raise OSError("powershell 不可用")

    monkeypatch.setattr(hardware.subprocess, "run", boom)
    _patch_fallback(monkeypatch, "OTHER-PC", 1)

    assert hardware.device_id(tmp_path) == real


def test_device_summary_is_short() -> None:
    value = "AB12" + "0" * 58 + "9F"
    assert hardware.device_summary(value) == "AB12…9F"
