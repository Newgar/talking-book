"""硬件码：单次 WMI 调用、进程缓存、环境变量覆盖与回退。"""

from __future__ import annotations

import hashlib
import json
import subprocess
from types import SimpleNamespace

import pytest

from app.services import hardware


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    hardware.reset_cache()
    monkeypatch.delenv("WINPY_DEVICE_ID", raising=False)
    yield
    hardware.reset_cache()


def _fake_wmi(monkeypatch, board: str = "BOARD-ABC", disk: str = "DISK-XYZ", calls=None):
    def fake_run(command, **_kwargs):
        if calls is not None:
            calls.append(command)
        body = json.dumps({"board": board, "disk": disk})
        return SimpleNamespace(returncode=0, stdout=body)

    monkeypatch.setattr(hardware.subprocess, "run", fake_run)


def _patch_fallback(monkeypatch, node: str = "TEST-PC", node_id: int = 123456789) -> None:
    monkeypatch.setattr(hardware.platform, "node", lambda: node)
    monkeypatch.setattr(hardware.uuid, "getnode", lambda: node_id)


def test_device_id_uses_one_powershell_call(monkeypatch, tmp_path) -> None:
    calls: list[list[str]] = []
    _fake_wmi(monkeypatch, calls=calls)

    value = hardware.device_id(tmp_path)

    assert len(value) == 64
    assert all(char in "0123456789abcdef" for char in value)
    assert len(calls) == 1
    assert "Win32_BaseBoard" in calls[0][-1]
    assert "Win32_DiskDrive" in calls[0][-1]
    assert (tmp_path / "device_id").read_text(encoding="utf-8").strip() == value


def test_second_call_hits_process_cache(monkeypatch, tmp_path) -> None:
    calls: list[str] = []

    def fake_hardware_raw() -> str:
        calls.append("probe")
        return "BOARD-ABC|DISK-XYZ"

    monkeypatch.setattr(hardware, "hardware_raw", fake_hardware_raw)

    first = hardware.device_id(tmp_path)
    second = hardware.device_id(tmp_path)

    assert first == second
    assert calls == ["probe"]


def test_env_override_skips_wmi(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("WINPY_DEVICE_ID", "env-device-001")

    def boom(*_args, **_kwargs):
        raise AssertionError("设置 WINPY_DEVICE_ID 后不应调用 WMI")

    monkeypatch.setattr(hardware.subprocess, "run", boom)

    assert hardware.device_id(tmp_path) == "env-device-001"
    assert hardware.device_summary("env-device-001") == "ENV-DE...E-001"
    assert not (tmp_path / "device_id").exists()


def test_all_zero_serials_fall_back_to_node_and_getnode(monkeypatch, tmp_path) -> None:
    _fake_wmi(monkeypatch, board="00000000", disk="0 0 0")
    _patch_fallback(monkeypatch, "ZERO-PC", 42)

    expected = hardware.digest("ZERO-PC42")
    assert hardware.device_id(tmp_path) == expected


def test_subprocess_error_falls_back(monkeypatch, tmp_path) -> None:
    def boom(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="powershell", timeout=10)

    monkeypatch.setattr(hardware.subprocess, "run", boom)
    _patch_fallback(monkeypatch, "BOOM-PC", 7)

    assert hardware.device_id(tmp_path) == hardware.digest("BOOM-PC7")


def test_file_cache_is_used_when_probe_fails(monkeypatch, tmp_path) -> None:
    cached = "e" * 64
    (tmp_path / "device_id").write_text(cached, encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise OSError("powershell 不可用")

    monkeypatch.setattr(hardware.subprocess, "run", boom)
    _patch_fallback(monkeypatch, "OTHER-PC", 1)

    assert hardware.device_id(tmp_path) == cached


def test_device_summary_is_ascii() -> None:
    value = "53E39C" + "0" * 53 + "6782F"
    summary = hardware.device_summary(value)
    assert summary == "53E39C...6782F"
    assert summary.isascii()
