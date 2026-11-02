from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response

from .. import models
from ..errors import CloudError
from ..services.cloud import CloudClient, read_session

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _client(request: Request) -> CloudClient:
    session = read_session(request.app.state.data_dir)
    token = session.get("token")
    if not token:
        raise CloudError("尚未注册云端账号，请刷新账号后重试", 401)
    settings = request.app.state.settings.get()
    return CloudClient(
        settings["cloud_base_url"],
        token=token,
        data_dir=request.app.state.data_dir,
    )


@router.post("", status_code=201)
def create_task(payload: models.TaskCreate, request: Request) -> dict[str, Any]:
    client = _client(request)
    try:
        return client.create_task(payload.type, payload.payload)
    finally:
        client.close()


@router.get("/{task_id}")
def get_task(task_id: str, request: Request) -> dict[str, Any]:
    client = _client(request)
    try:
        return client.get_task(task_id)
    finally:
        client.close()


@router.post("/{task_id}/cancel")
def cancel_task(task_id: str, request: Request) -> dict[str, Any]:
    client = _client(request)
    try:
        return client.cancel_task(task_id)
    finally:
        client.close()


@router.get("/{task_id}/assets/{name}")
def get_asset(task_id: str, name: str, request: Request) -> Response:
    client = _client(request)
    try:
        content, media_type = client.get_asset(task_id, name)
    finally:
        client.close()
    return Response(content=content, media_type=media_type)
