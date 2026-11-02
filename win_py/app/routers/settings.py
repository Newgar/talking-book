from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from .. import models
from ..errors import CloudError
from ..services.cloud import CloudClient, read_session, write_session

router = APIRouter(tags=["settings"])


def _settings(request: Request):
    return request.app.state.settings


def _view(request: Request) -> dict[str, Any]:
    data = _settings(request).get()
    session = read_session(request.app.state.data_dir)
    data["data_dir"] = str(request.app.state.data_dir)
    data["cloud_logged_in"] = bool(session.get("token"))
    data["session_user"] = session.get("user") or None
    return data


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    return _view(request)


@router.put("/settings")
def update_settings(payload: models.SettingsUpdate, request: Request) -> dict[str, Any]:
    patch = payload.model_dump(exclude_unset=True)
    _settings(request).update(patch)
    return _view(request)


@router.post("/cloud/login")
def cloud_login(payload: models.CloudLoginRequest, request: Request) -> dict[str, Any]:
    settings = _settings(request).get()
    client = CloudClient(settings["cloud_base_url"], token=None)
    try:
        result = client.login(payload.email, payload.password, payload.machine_code)
    finally:
        client.close()

    token = result.get("token") or result.get("access_token")
    if not token:
        raise CloudError("云端登录成功但响应里缺少 token", 502)
    user = result.get("user") or {}
    write_session(
        request.app.state.data_dir,
        {
            "token": token,
            "user": user,
            "cloud_base_url": settings["cloud_base_url"],
            "logged_in_at": models.now_iso(),
        },
    )
    return {"token": token, "user": user}
