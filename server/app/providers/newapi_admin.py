"""new-api 管理面客户端（同步 httpx）。

参考实现的路由形状：
- POST /api/token/               建令牌（响应不含 id，建完必须按 name 回查）
- GET  /api/token/search         按 name 精确搜索
- POST /api/token/{id}/key       取明文 key
- GET  /api/log/?request_id=...  按 request_id 精确取一条用量日志
- GET  /api/log/stat             按令牌名与时间窗统计 quota
- GET  /api/status               quota_per_unit

业务错误是 HTTP 200 + ``success=false`` 信封，因此 HTTP 状态和 success 都要判。
``MOCK_PROVIDERS=1`` 时所有函数直接返回，不发起任何 HTTP 请求。
"""

from __future__ import annotations

import math
import os
from typing import Any

import httpx
from sqlalchemy.orm import Session, object_session

from ..config import settings
from ..models import User

__all__ = [
    "NewAPIError",
    "ModelsNotFoundError",
    "ensure_models_available",
    "list_pricing_models",
    "ensure_user_token",
    "get_request_log",
    "get_token_usage",
    "get_quota_per_unit",
    "quota_to_points",
]

CREATE_PATH = "/api/token/"
SEARCH_PATH = "/api/token/search"
TOKEN_KEY_PATH = "/api/token/{token_id}/key"
LOG_PATH = "/api/log/"
LOG_STAT_PATH = "/api/log/stat"
STATUS_PATH = "/api/status"
PRICING_PATH = "/api/pricing"


class NewAPIError(RuntimeError):
    """new-api 管理调用失败（HTTP 错误 / success=false / 结构异常 / 传输错误）。"""


class ModelsNotFoundError(ValueError):
    """请求的模型不在 new-api 价目表中。"""


def _base_url() -> str:
    value = (os.getenv("NEWAPI_BASE_URL") or "").strip() or settings.newapi_base_url
    return (value or "").strip().rstrip("/")


def _admin_token() -> str:
    return (os.getenv("NEWAPI_ADMIN_TOKEN") or "").strip() or (
        settings.newapi_admin_token or ""
    ).strip()


def _request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json: Any = None,
) -> Any:
    if settings.mock_providers:
        return None
    base = _base_url()
    if not base:
        raise NewAPIError("未配置 new-api 地址：请在后台「系统设置」中填写")
    token = _admin_token()
    if not token:
        raise NewAPIError("未配置 new-api 管理令牌：请在后台「系统设置」中填写")
    url = f"{base}{path}"
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
    }
    try:
        with httpx.Client(timeout=settings.newapi_timeout_seconds) as client:
            response = client.request(
                method, url, params=params, json=json, headers=headers
            )
    except httpx.TimeoutException as exc:
        raise NewAPIError("new-api 管理接口超时") from exc
    except httpx.HTTPError as exc:
        raise NewAPIError("无法连接 new-api 管理接口") from exc
    if response.status_code < 200 or response.status_code >= 300:
        raise NewAPIError(f"new-api 管理接口返回 HTTP {response.status_code}")
    try:
        body = response.json()
    except ValueError as exc:
        raise NewAPIError("new-api 管理接口返回了非 JSON 内容") from exc
    if not isinstance(body, dict):
        raise NewAPIError("new-api 管理接口返回结构异常")
    if body.get("success") is False:
        message = str(body.get("message") or "未知错误")
        raise NewAPIError(f"new-api 管理接口业务错误：{message}")
    return body.get("data")


def _get_public(path: str, *, base_url: str | None = None) -> Any:
    """GET 免凭证的公开接口（不带任何鉴权头）。"""
    base = (
        _base_url()
        if base_url is None
        else str(base_url).strip().rstrip("/")
    )
    if not base:
        raise NewAPIError("未配置 new-api 地址：请在后台「系统设置」中填写")
    url = f"{base}{path}"
    try:
        with httpx.Client(timeout=settings.newapi_timeout_seconds) as client:
            response = client.get(url, headers={"Accept": "application/json"})
    except httpx.TimeoutException as exc:
        raise NewAPIError(f"new-api 价目表接口超时：{base}") from exc
    except httpx.HTTPError as exc:
        raise NewAPIError(f"无法连接 new-api 价目表接口：{base}") from exc
    if response.status_code < 200 or response.status_code >= 300:
        raise NewAPIError(
            f"new-api 价目表接口返回 HTTP {response.status_code}：{base}"
        )
    try:
        return response.json()
    except ValueError as exc:
        raise NewAPIError("new-api 价目表接口返回了非 JSON 内容") from exc


def list_pricing_models(base_url: str | None = None) -> list[str]:
    """读取价目表里的模型名，去空、去重并保持原顺序。"""
    body = _get_public(PRICING_PATH, base_url=base_url)
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        raise NewAPIError("new-api 价目表响应结构异常：缺少 data 列表")
    names: list[str] = []
    seen: set[str] = set()
    for item in body["data"]:
        if not isinstance(item, dict):
            continue
        raw = item.get("model_name")
        if not isinstance(raw, str):
            continue
        name = raw.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def ensure_models_available(
    names: list[str], *, base_url: str | None = None
) -> None:
    """确认所有模型都在 new-api 价目表中，否则一次性报出全部缺失项。"""
    wanted: list[str] = []
    for raw in names or []:
        name = str(raw or "").strip()
        if name and name not in wanted:
            wanted.append(name)
    if not wanted:
        return
    available = set(list_pricing_models(base_url=base_url))
    missing = [name for name in wanted if name not in available]
    if missing:
        raise ModelsNotFoundError("new-api 中找不到模型：" + "、".join(missing))


def _find_token_id_by_name(name: str) -> int | None:
    data = _request(
        "GET",
        SEARCH_PATH,
        params={"keyword": name, "p": 1, "page_size": 100},
    )
    items = data.get("items") if isinstance(data, dict) else None
    for item in items or []:
        if isinstance(item, dict) and item.get("name") == name:
            value = item.get("id")
            if isinstance(value, int):
                return value
    return None


def ensure_user_token(user: User, db: Session | None = None) -> User:
    """按 ``pb-{user.id}`` 懒建/复用 new-api 令牌，并回写 id 与明文 key。

    兼容两种调用顺序：``ensure_user_token(user, db)`` 与旧内部写法
    ``ensure_user_token(db, user)``；省略 db 时尝试从 ORM 对象取当前会话。
    """
    if isinstance(user, Session):  # type: ignore[unreachable]
        user, db = db, user  # type: ignore[assignment]
    if settings.mock_providers:
        return user
    if user.newapi_token_id and user.newapi_token_key:
        return user

    session = db or object_session(user)
    name = f"pb-{user.id}"
    token_id = user.newapi_token_id
    if token_id is None:
        token_id = _find_token_id_by_name(name)
    if token_id is None:
        _request(
            "POST",
            CREATE_PATH,
            json={
                "name": name,
                "remain_quota": 0,
                "unlimited_quota": False,
                "expired_time": -1,
            },
        )
        token_id = _find_token_id_by_name(name)
        if token_id is None:
            raise NewAPIError(f"建令牌后未回查到 id：name={name!r}")
    if not user.newapi_token_key:
        key = _request("POST", TOKEN_KEY_PATH.format(token_id=token_id))
        token_key = key.get("key") if isinstance(key, dict) else None
        if not isinstance(token_key, str) or not token_key:
            raise NewAPIError(f"读取令牌 key 失败：token_id={token_id}")
        user.newapi_token_key = token_key
    user.newapi_token_id = token_id
    if session is not None:
        session.commit()
        session.refresh(user)
    return user


def get_request_log(request_id: str) -> dict | None:
    """按 request_id 精确取一条使用日志；无匹配返回 None。"""
    if settings.mock_providers or not request_id:
        return None
    data = _request(
        "GET",
        LOG_PATH,
        params={"request_id": request_id, "p": 1, "page_size": 1},
    )
    items = data.get("items") if isinstance(data, dict) else None
    if not items:
        return None
    first = items[0]
    return first if isinstance(first, dict) else None


def get_token_usage(token_name: str, start: int, end: int) -> int:
    """[start, end) 区间该令牌的 quota 消耗总和。"""
    if settings.mock_providers:
        return 0
    data = _request(
        "GET",
        LOG_STAT_PATH,
        params={
            "token_name": token_name,
            "start_timestamp": int(start),
            "end_timestamp": int(end),
        },
    )
    quota = data.get("quota") if isinstance(data, dict) else None
    if not isinstance(quota, (int, float)):
        raise NewAPIError("用量统计响应缺少 quota 字段")
    return int(quota)


def get_quota_per_unit() -> float:
    """取站点 quota_per_unit；mock 模式直接用环境配置，不联网。"""
    if settings.mock_providers:
        return float(settings.newapi_quota_per_unit)
    data = _request("GET", STATUS_PATH)
    value = data.get("quota_per_unit") if isinstance(data, dict) else None
    if not isinstance(value, (int, float)) or value <= 0:
        raise NewAPIError("站点状态响应缺少有效的 quota_per_unit")
    return float(value)


def quota_to_points(quota: float, quota_per_unit: float | None = None) -> int:
    """按 quota / quota_per_unit / 单价 × 每元积分换算实际积分。"""
    per_unit = float(quota_per_unit or settings.newapi_quota_per_unit or 500000)
    price = float(settings.newapi_price_per_unit or 1)
    if per_unit <= 0 or price <= 0:
        return 0
    points = float(quota) / per_unit / price * float(settings.points_per_yuan)
    return max(0, int(math.ceil(points)))
