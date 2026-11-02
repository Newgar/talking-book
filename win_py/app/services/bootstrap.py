"""设备自动开户：首次启动注册设备，后续启动复用 session token。"""

from __future__ import annotations

import logging
import platform
from pathlib import Path
from typing import Any, Callable

from .. import models
from . import hardware
from .cloud import CloudClient, read_session, write_session

logger = logging.getLogger(__name__)

DEFAULT_CLOUD_BASE = "http://127.0.0.1:8000/api/v1"

# 同一进程内，真实网络失败后不重复等待连接超时；手动刷新（force=True）仍会重试。
_FAILED: dict[tuple[str, str], str] = {}


def reset_failure_cache() -> None:
    """清空开户失败缓存（测试或网络恢复后主动重试用）。"""
    _FAILED.clear()


def _label() -> str:
    return (platform.node() or "Windows").strip()[:100]


def _base(cloud_base: str | None) -> str:
    return (cloud_base or DEFAULT_CLOUD_BASE).strip().rstrip("/")


def _close(client: Any) -> None:
    try:
        client.close()
    except Exception:  # noqa: BLE001 - 关闭失败不影响开户结果
        pass


def _session_view(
    device: str,
    session: dict[str, Any],
    *,
    cached: bool = False,
) -> dict[str, Any]:
    return {
        "ok": True,
        "registered": True,
        "device_id": device,
        "device_id_masked": hardware.device_summary(device),
        "token": session.get("token") or "",
        "user": session.get("user") or {},
        "cached": cached,
    }


def ensure_device_session(
    data_dir: str | Path,
    cloud_base: str | None = None,
    *,
    client_factory: Callable[[], Any] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """确保 `data/session.json` 里有本机设备的 token。

    * 已注册且硬件码未变：直接复用，不访问网络；
    * 首次启动 / 换硬件 / `force=True`：调用云端 `device/register`；
    * 网络失败：返回 `{ok: False, error: ...}`，不写 session，不阻塞本地功能。
    """
    data_path = Path(data_dir)
    session = read_session(data_path)
    device = hardware.device_id(data_path)

    token = session.get("token")
    same_device = bool(device) and str(session.get("device_id") or "") == device
    if token and same_device and not force:
        return _session_view(device, session, cached=True)

    base = _base(cloud_base)
    failure_key = (base, device)
    if not force and client_factory is None and failure_key in _FAILED:
        message = _FAILED[failure_key]
        return {
            "ok": False,
            "registered": bool(token) and same_device,
            "device_id": device,
            "device_id_masked": hardware.device_summary(device),
            "error": message,
        }

    client: Any | None = None
    owns_client = client_factory is None
    try:
        client = client_factory() if client_factory is not None else CloudClient(base)
        result = client.device_register(device, label=_label())
        if not isinstance(result, dict):
            raise ValueError("云端开户响应格式不正确")
        new_token = result.get("token") or result.get("access_token")
        if not new_token:
            raise ValueError("云端开户成功但响应里缺少 token")
        user = result.get("user")
        if not isinstance(user, dict):
            user = {}
        record = {
            "device_id": device,
            "token": str(new_token),
            "user": user,
            "registered_at": models.now_iso(),
        }
        write_session(data_path, record)
        _FAILED.pop(failure_key, None)
        logger.info("云端设备开户成功：%s", hardware.device_summary(device))
        return _session_view(device, record)
    except Exception as exc:  # noqa: BLE001 - 网络失败不能阻塞启动
        message = str(exc).strip() or "未知错误"
        logger.warning("云端设备开户失败：%s", message)
        error = f"云端开户失败：{message}"
        if client_factory is None:
            _FAILED[failure_key] = error
        return {
            "ok": False,
            "registered": bool(token) and same_device,
            "device_id": device,
            "device_id_masked": hardware.device_summary(device),
            "error": error,
        }
    finally:
        if owns_client and client is not None:
            _close(client)
