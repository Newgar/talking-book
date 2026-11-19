"""本地 settings 接口：单用户，无账号 / 无积分 / 无云端地址。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from . import paths  # noqa: F401  # 必须在导入 app.* 之前执行

from app import models
from app.errors import ValidationError

router = APIRouter(tags=["settings"])


def _view(request: Request) -> dict[str, Any]:
    state = request.app.state
    stored = state.settings.get()
    concurrency = stored.get("concurrency")
    store = getattr(state, "model_settings", None)
    if store is not None:
        # 本地服务的并发以「模型配置」为唯一事实来源。
        try:
            concurrency = store.concurrency()
        except Exception:  # noqa: BLE001 - 配置损坏时回退到本地设置
            concurrency = stored.get("concurrency")
    return {
        "data_dir": str(state.data_dir),
        "concurrency": concurrency,
        "default_template": stored.get("default_template"),
        "registered": True,
        "points_balance": None,
        "cloud_base_url": "",
    }


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    return _view(request)


@router.put("/settings")
def update_settings(payload: models.SettingsUpdate, request: Request) -> dict[str, Any]:
    patch = payload.model_dump(exclude_unset=True)
    # 本地服务没有云端地址，忽略该字段，避免 SettingsStore 的 URL 校验误伤。
    patch.pop("cloud_base_url", None)

    concurrency = patch.pop("concurrency", None)
    if concurrency is not None:
        try:
            request.app.state.model_settings.update({"concurrency": concurrency})
        except Exception as exc:  # noqa: BLE001 - 统一转中文业务错误
            raise ValidationError(str(exc)) from exc

    if patch:
        request.app.state.settings.update(patch)
    return _view(request)
