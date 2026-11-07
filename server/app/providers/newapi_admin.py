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

import logging
import math
import os
import time
from typing import Any

import httpx
from sqlalchemy.orm import Session, object_session

from ..billing import system_settings
from ..config import settings
from ..db import SessionLocal
from ..models import User, generate_user_id

logger = logging.getLogger("diandushu.newapi")

__all__ = [
    "NewAPIError",
    "ModelsNotFoundError",
    "ensure_models_available",
    "get_pricing_items",
    "clear_pricing_cache",
    "list_pricing_models",
    "ensure_user_token",
    "sync_user_quota",
    "points_to_quota",
    "get_request_log",
    "get_token_usage",
    "get_quota_per_unit",
    "quota_to_points",
    "quota_to_cost_yuan",
]

CREATE_PATH = "/api/token/"
SEARCH_PATH = "/api/token/search"
TOKEN_KEY_PATH = "/api/token/{token_id}/key"
LOG_PATH = "/api/log/"
LOG_STAT_PATH = "/api/log/stat"
STATUS_PATH = "/api/status"
PRICING_PATH = "/api/pricing"

#: 价目表进程内缓存：(拉取时刻 monotonic, data 条目)。默认站点专用。
_PRICING_CACHE_TTL_SECONDS = 60.0
_pricing_cache: tuple[float, list[dict]] | None = None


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


def _admin_user_id() -> int:
    """管理接口需要的 New-Api-User：环境变量优先，其次配置，默认 1。"""
    raw = (os.getenv("NEWAPI_ADMIN_USER_ID") or "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value >= 1:
            return value
    fallback = int(getattr(settings, "newapi_admin_user_id", 1) or 1)
    return fallback if fallback >= 1 else 1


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
        "New-Api-User": str(_admin_user_id()),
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
    data = body.get("data")
    message = str(body.get("message") or "")
    code = body.get("code")
    if isinstance(data, dict):
        message = message or str(data.get("message") or "")
        code = code if code is not None else data.get("code")
    if code == "ACCESS_TOKEN_LEGACY_RETIRED" or "Legacy access tokens" in message:
        raise NewAPIError(
            "new-api 访问令牌已停用，请在个人设置 → 安全设置重新生成系统访问令牌"
        )
    if body.get("success") is False:
        raise NewAPIError(
            f"new-api 管理接口业务错误：{message or '未知错误'}"
        )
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


def clear_pricing_cache() -> None:
    """清空价目表缓存（测试或手动刷新用）。"""
    global _pricing_cache
    _pricing_cache = None


def _parse_pricing_items(body: Any) -> list[dict]:
    """从价目表响应里取 ``data`` 条目；结构异常直接抛 NewAPIError。"""
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        raise NewAPIError("new-api 价目表响应结构异常：缺少 data 列表")
    return [item for item in body["data"] if isinstance(item, dict)]


def get_pricing_items(base_url: str | None = None) -> list[dict]:
    """读取 ``/api/pricing`` 的 ``data`` 条目，进程内缓存 60 秒。

    ``base_url`` 为空时走默认站点并复用缓存；显式传入地址（后台保存前校验）
    时不使用缓存，避免把临时地址的结果落到默认站点。
    mock 模式没有真实站点，直接返回空列表。
    """
    if settings.mock_providers:
        return []
    global _pricing_cache
    now = time.monotonic()
    if base_url is None and _pricing_cache is not None:
        fetched_at, cached = _pricing_cache
        if now - fetched_at < _PRICING_CACHE_TTL_SECONDS:
            return list(cached)
    items = _parse_pricing_items(_get_public(PRICING_PATH, base_url=base_url))
    if base_url is None:
        _pricing_cache = (now, items)
    return list(items)


def list_pricing_models(base_url: str | None = None) -> list[str]:
    """读取价目表里的模型名，去空、去重并保持原顺序。"""
    items = get_pricing_items(base_url=base_url)
    if not items and settings.mock_providers:
        # mock 模式不访问真实站点；保留旧口径，仍解析离线注入的价目表内容。
        items = _parse_pricing_items(
            _get_public(PRICING_PATH, base_url=base_url)
        )
    names: list[str] = []
    seen: set[str] = set()
    for item in items:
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


def _find_token(name: str) -> dict | None:
    """按名称精确搜索令牌，返回完整 item（包含 id 与需保留的字段）。"""
    data = _request(
        "GET",
        SEARCH_PATH,
        params={"keyword": name, "p": 1, "page_size": 100},
    )
    items = data.get("items") if isinstance(data, dict) else None
    for item in items or []:
        if isinstance(item, dict) and item.get("name") == name:
            return item
    return None


def _find_token_id_by_name(name: str) -> int | None:
    """兼容旧调用：只取令牌 id。"""
    item = _find_token(name)
    value = item.get("id") if isinstance(item, dict) else None
    return value if isinstance(value, int) else None


def _update_token(
    item: dict, *, name: str, remain_quota: int
) -> None:
    """改名并同步额度；保留原令牌的有效配置，避免更新时被清空。"""
    body: dict[str, Any] = {
        "id": item.get("id"),
        "name": name,
        "remain_quota": int(remain_quota),
        "unlimited_quota": False,
        "expired_time": item.get("expired_time", -1),
    }
    if body["expired_time"] is None:
        body["expired_time"] = -1
    for key in (
        "group",
        "model_limits_enabled",
        "model_limits",
        "allow_ips",
        "status",
    ):
        if key in item:
            body[key] = item[key]
    _request("PUT", CREATE_PATH, json=body)


def _create_token(name: str, remain_quota: int) -> None:
    _request(
        "POST",
        CREATE_PATH,
        json={
            "name": name,
            "remain_quota": int(remain_quota),
            "unlimited_quota": False,
            "expired_time": -1,
        },
    )


def points_to_quota(
    points: float,
    quota_per_unit: float | None = None,
    price_per_unit: float | None = None,
    points_per_yuan: float | None = None,
) -> int:
    """积分换算成 new-api quota：ceil(积分 / 每元积分 × 单价 × 每单位 quota)。"""
    try:
        value = float(points)
    except (TypeError, ValueError):
        return 0
    if value <= 0:
        return 0
    per_unit = float(
        quota_per_unit
        if quota_per_unit is not None
        else (settings.newapi_quota_per_unit or 500000)
    )
    price = float(
        price_per_unit
        if price_per_unit is not None
        else (settings.newapi_price_per_unit or 1)
    )
    per_yuan = float(
        points_per_yuan
        if points_per_yuan is not None
        else (settings.points_per_yuan or 100)
    )
    if per_unit <= 0 or price <= 0 or per_yuan <= 0:
        return 0
    return max(0, int(math.ceil(value / per_yuan * price * per_unit)))


def ensure_user_token(user: User, db: Session | None = None) -> User:
    """确保 new-api 令牌存在且名称为 ``user.user_id``，并回写 id 与明文 key。

    迁移策略：先按 user_id 搜；找不到再按旧名 ``pb-{user.id}`` 搜，找到后
    原地改名，不重新创建。兼容两种调用顺序：``ensure_user_token(user, db)``
    与旧内部写法 ``ensure_user_token(db, user)``。
    """
    if isinstance(user, Session):  # type: ignore[unreachable]
        user, db = db, user  # type: ignore[assignment]
    if settings.mock_providers:
        return user

    session = db or object_session(user)
    if not user.user_id:
        user.user_id = generate_user_id()
        if session is not None:
            session.commit()

    name = user.user_id
    if session is not None:
        per_yuan = system_settings.points_per_yuan(session)
    else:
        per_yuan = int(settings.points_per_yuan or 100)
    try:
        quota_per_unit = get_quota_per_unit()
    except Exception:  # noqa: BLE001 - 取不到站点配置时回退本地默认值
        quota_per_unit = float(settings.newapi_quota_per_unit or 500000)
    quota = points_to_quota(
        user.points_balance or 0,
        quota_per_unit=quota_per_unit,
        price_per_unit=settings.newapi_price_per_unit,
        points_per_yuan=per_yuan,
    )

    item = _find_token(name)
    if item is None and user.id is not None:
        item = _find_token(f"pb-{user.id}")
    if item is None:
        _create_token(name, quota)
        item = _find_token(name)
        if not isinstance(item, dict):
            raise NewAPIError(f"建令牌后未回查到：name={name!r}")
    else:
        _update_token(item, name=name, remain_quota=quota)
        item["name"] = name

    token_id = item.get("id")
    if not isinstance(token_id, int):
        raise NewAPIError(f"new-api 令牌缺少有效 id：name={name!r}")

    previous_id = user.newapi_token_id
    token_key = user.newapi_token_key
    if not token_key or previous_id != token_id:
        key = _request("POST", TOKEN_KEY_PATH.format(token_id=token_id))
        token_key = key.get("key") if isinstance(key, dict) else None
        if not isinstance(token_key, str) or not token_key:
            raise NewAPIError(f"读取令牌 key 失败：token_id={token_id}")

    user.newapi_token_id = token_id
    user.newapi_token_key = token_key
    if session is not None:
        session.commit()
        session.refresh(user)
    return user


def sync_user_quota(user_id: int) -> None:
    """把用户最新积分同步到 new-api 令牌额度（best-effort）。

    积分操作提交后由 ``credits`` 的余额钩子调用。任何失败只记日志，
    绝不影响本地积分结果；下一次积分变动或建令牌时会再纠正额度。
    """
    if settings.mock_providers:
        return
    try:
        with SessionLocal() as db:
            user = db.get(User, user_id)
            if user is None or user.role == "admin":
                return
            ensure_user_token(user, db)
    except Exception as exc:  # noqa: BLE001 - 同步失败不能影响积分操作
        logger.warning("同步 new-api 令牌额度失败 user=%s: %s", user_id, exc)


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


def quota_to_points(
    quota: float,
    quota_per_unit: float | None = None,
    points_per_yuan: float | None = None,
) -> int:
    """按 quota / quota_per_unit / 单价 × 每元积分换算实际积分。

    ``points_per_yuan`` 传入当前积分比例时优先使用，避免读到过期的环境默认值。
    """
    try:
        amount = float(quota)
        per_unit = float(
            quota_per_unit
            if quota_per_unit is not None
            else (settings.newapi_quota_per_unit or 500000)
        )
        price = float(settings.newapi_price_per_unit or 1)
        per_yuan = float(
            points_per_yuan
            if points_per_yuan is not None
            else (settings.points_per_yuan or 100)
        )
    except (TypeError, ValueError):
        return 0
    if amount <= 0 or per_unit <= 0 or price <= 0 or per_yuan <= 0:
        return 0
    points = amount / per_unit / price * per_yuan
    return max(0, int(math.ceil(points)))


def quota_to_cost_yuan(
    quota: float, quota_per_unit: float | None = None
) -> float:
    """把 new-api quota 换算成上游成本（元）。

    与 :func:`quota_to_points` 同一口径：
    ``quota / quota_per_unit / 每单位单价``；这样成本积分在取整前与扣费积分一致。
    """
    try:
        amount = float(quota)
        per_unit = float(
            quota_per_unit
            if quota_per_unit is not None
            else (settings.newapi_quota_per_unit or 500000)
        )
        price = float(settings.newapi_price_per_unit or 1)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if amount <= 0 or per_unit <= 0 or price <= 0:
        return 0.0
    cost = amount / per_unit / price
    if not math.isfinite(cost):
        return 0.0
    return max(0.0, cost)
