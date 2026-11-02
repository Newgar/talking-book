from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from .. import models
from ..services import hardware
from ..services.cloud import read_session

router = APIRouter(tags=["settings"])


def _settings(request: Request):
    return request.app.state.settings


def _device_for_view(request: Request, session: dict[str, Any]) -> str:
    device = session.get("device_id")
    if device:
        return str(device)
    cached = hardware.cached_device_id(request.app.state.data_dir)
    if cached:
        return cached
    return hardware.device_id(request.app.state.data_dir)


def _view(request: Request) -> dict[str, Any]:
    settings = _settings(request).get()
    session = read_session(request.app.state.data_dir)
    user = session.get("user") if isinstance(session.get("user"), dict) else {}

    data: dict[str, Any] = {
        "cloud_base_url": settings["cloud_base_url"],
        "device_id_masked": hardware.device_summary(
            _device_for_view(request, session)
        ),
        "registered": bool(session.get("token")),
        # 兼容现有桌面端读取的字段。
        "data_dir": str(request.app.state.data_dir),
        "cloud_logged_in": bool(session.get("token")),
        "session_user": user or None,
        "concurrency": settings.get("concurrency"),
        "default_template": settings.get("default_template"),
    }
    balance = user.get("points_balance")
    if balance is None:
        balance = user.get("balance")
    if balance is not None:
        data["points_balance"] = balance
    return data


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    return _view(request)


@router.put("/settings")
def update_settings(payload: models.SettingsUpdate, request: Request) -> dict[str, Any]:
    patch = payload.model_dump(exclude_unset=True)
    _settings(request).update(patch)
    return _view(request)
