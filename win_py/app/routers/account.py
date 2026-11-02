"""账号相关接口：代理云端用户信息，并提供手动刷新入口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from ..errors import CloudError
from ..services import hardware
from ..services.bootstrap import ensure_device_session
from ..services.cloud import CloudClient, read_session

router = APIRouter(tags=["account"])


def _session(request: Request) -> dict[str, Any]:
    return read_session(request.app.state.data_dir)


def _require_token(request: Request) -> dict[str, Any]:
    session = _session(request)
    if not session.get("token"):
        raise CloudError("尚未注册云端账号，请刷新账号后重试", 401)
    return session


def _client(request: Request) -> Any:
    factory = getattr(request.app.state, "cloud_client_factory", None)
    if factory is not None:
        return factory() if callable(factory) else factory
    settings = request.app.state.settings.get()
    return CloudClient(
        settings["cloud_base_url"],
        token=_session(request).get("token") or "",
        data_dir=request.app.state.data_dir,
    )


def _close(client: Any) -> None:
    try:
        client.close()
    except Exception:  # noqa: BLE001 - 关闭失败不影响响应
        pass


def _masked(session: dict[str, Any], body: dict[str, Any], request: Request) -> str:
    value = body.get("device_id_masked")
    if isinstance(value, str) and value:
        return value
    device = session.get("device_id")
    if not device:
        device = hardware.device_id(request.app.state.data_dir)
    return hardware.device_summary(str(device))


def _account_view(body: dict[str, Any], session: dict[str, Any], request: Request) -> dict[str, Any]:
    balance = body.get("points_balance")
    if balance is None:
        balance = body.get("balance")
    return {
        "id": body.get("id"),
        "nickname": body.get("nickname") or body.get("name") or "",
        "points_balance": balance,
        "device_id_masked": _masked(session, body, request),
        "usage": body.get("usage") or {},
        "recent_usage": body.get("recent_usage") or [],
    }


@router.get("/account")
def get_account(request: Request) -> dict[str, Any]:
    session = _require_token(request)
    client = _client(request)
    try:
        body = client.userinfo()
    finally:
        _close(client)
    if not isinstance(body, dict):
        raise CloudError("云端用户信息格式不正确", 502)
    return _account_view(body, session, request)


@router.get("/account/usage")
def get_account_usage(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> Any:
    _require_token(request)
    client = _client(request)
    try:
        return client.usage(limit=limit, offset=offset)
    finally:
        _close(client)


@router.get("/account/ledger")
def get_account_ledger(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
) -> Any:
    _require_token(request)
    client = _client(request)
    try:
        return client.wallet_ledger(limit=limit)
    finally:
        _close(client)


@router.post("/account/refresh")
def refresh_account(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings.get()
    result = ensure_device_session(
        request.app.state.data_dir,
        settings["cloud_base_url"],
        client_factory=getattr(request.app.state, "cloud_client_factory", None),
        force=True,
    )
    return result
