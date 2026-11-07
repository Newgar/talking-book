"""用户 ID 生成、历史数据迁移与 new-api 令牌管理。"""

from __future__ import annotations

import dataclasses
import re

import pytest
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal, engine, migrate_sqlite
from app.models import User, generate_user_id
from app.providers import newapi_admin
from helpers import admin_login, headers, make_admin, register

USER_ID_RE = re.compile(r"^[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}$")


def _real_mode(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi_admin,
        "settings",
        dataclasses.replace(settings, mock_providers=False),
    )


def _install_fake_http(monkeypatch, body: dict) -> dict:
    """替换 httpx.Client，记录最后一次请求头。"""
    captured: dict = {}

    class FakeResponse:
        status_code = 200

        def json(self) -> dict:
            return body

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> bool:
            return False

        def request(self, method, url, params=None, json=None, headers=None):
            captured["method"] = method
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            return FakeResponse()

    monkeypatch.setattr(newapi_admin.httpx, "Client", FakeClient)
    return captured


def _admin_env(monkeypatch) -> None:
    _real_mode(monkeypatch)
    monkeypatch.setenv("NEWAPI_BASE_URL", "http://127.0.0.1:3000")
    monkeypatch.setenv("NEWAPI_ADMIN_TOKEN", "sk-admin-token")


# ------------------------------------------------------------------ 用户 ID


def test_generate_user_id_is_formatted_and_unique() -> None:
    values = [generate_user_id() for _ in range(50)]
    assert all(USER_ID_RE.match(value) for value in values)
    assert len(set(values)) == 50


def test_existing_user_id_is_generated_when_missing(client, monkeypatch) -> None:
    created = register(client)
    user_id = created["user"]["id"]
    _real_mode(monkeypatch)
    monkeypatch.setattr(newapi_admin, "get_quota_per_unit", lambda: 500000.0)
    monkeypatch.setattr(newapi_admin, "_request", lambda *args, **kwargs: {"key": "sk"})
    state = {"item": {"id": 1, "name": "placeholder"}}

    def fake_find(name: str):
        state["item"]["name"] = name
        return dict(state["item"])

    monkeypatch.setattr(newapi_admin, "_find_token", fake_find)
    monkeypatch.setattr(newapi_admin, "_update_token", lambda *args, **kwargs: None)

    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert user is not None
        user.user_id = ""
        db.commit()
        newapi_admin.ensure_user_token(user, db)
        db.refresh(user)
        assert USER_ID_RE.match(user.user_id)
        generated = user.user_id

    with SessionLocal() as db:
        assert db.get(User, user_id).user_id == generated


def test_migrate_fills_legacy_user_ids(client) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE users")
        conn.exec_driver_sql(
            "CREATE TABLE users ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "email VARCHAR(200), "
            "balance INTEGER NOT NULL DEFAULT 0, "
            "points_balance INTEGER NOT NULL DEFAULT 0)"
        )
        conn.exec_driver_sql(
            "INSERT INTO users (email) VALUES ('legacy-a@example.com')"
        )
        conn.exec_driver_sql(
            "INSERT INTO users (email) VALUES ('legacy-b@example.com')"
        )

    migrate_sqlite()
    with engine.begin() as conn:
        first = conn.exec_driver_sql(
            "SELECT id, user_id FROM users ORDER BY id"
        ).fetchall()
    assert len(first) == 2
    values = [str(row[1]) for row in first]
    assert all(USER_ID_RE.match(value) for value in values)
    assert len(set(values)) == 2

    # 重复执行不改动已有值
    migrate_sqlite()
    with engine.begin() as conn:
        second = conn.exec_driver_sql(
            "SELECT id, user_id FROM users ORDER BY id"
        ).fetchall()
    assert second == first


# --------------------------------------------------------- 创建用户时预建令牌


def test_device_register_provisions_token(client, monkeypatch) -> None:
    calls: list[tuple[int, str]] = []

    def fake_ensure(user: User, db) -> User:
        calls.append((user.id, user.user_id))
        return user

    monkeypatch.setattr("app.accounts.newapi_admin.ensure_user_token", fake_ensure)
    created = register(client)

    assert calls == [(created["user"]["id"], created["user"]["user_id"])]


def test_admin_create_user_provisions_token(client, monkeypatch) -> None:
    calls: list[int] = []

    def fake_ensure(user: User, db) -> User:
        calls.append(user.id)
        return user

    monkeypatch.setattr("app.accounts.newapi_admin.ensure_user_token", fake_ensure)
    admin = admin_login(client)
    response = client.post(
        "/api/v1/admin/users",
        headers=headers(admin["token"]),
        json={
            "email": "provision@example.com",
            "password": "secret123",
            "role": "user",
            "initial_credits": 5,
        },
    )
    assert response.status_code == 201, response.text
    assert calls == [response.json()["id"]]


def test_token_failure_does_not_block_user_creation(client, monkeypatch) -> None:
    def boom(user: User, db) -> User:
        raise newapi_admin.NewAPIError("上游暂时不可用")

    monkeypatch.setattr("app.accounts.newapi_admin.ensure_user_token", boom)

    created = register(client)
    assert created["created"] is True
    assert created["user"]["points_balance"] == 1000

    admin = admin_login(client)
    response = client.post(
        "/api/v1/admin/users",
        headers=headers(admin["token"]),
        json={"email": "still-created@example.com", "password": "secret123"},
    )
    assert response.status_code == 201, response.text


# -------------------------------------------------------------- 令牌迁移逻辑


def test_ensure_creates_token_named_user_id(client, monkeypatch) -> None:
    created = register(client)
    _real_mode(monkeypatch)
    monkeypatch.setattr(newapi_admin, "get_quota_per_unit", lambda: 500000.0)
    monkeypatch.setattr(
        newapi_admin, "_request", lambda *args, **kwargs: {"key": "sk-created"}
    )
    monkeypatch.setattr(
        newapi_admin, "_update_token", lambda *args, **kwargs: pytest.fail("不应更新")
    )
    state: dict = {"item": None}
    created_calls: list[tuple[str, int]] = []

    def fake_find(name: str):
        return state["item"]

    def fake_create(name: str, remain_quota: int) -> None:
        created_calls.append((name, remain_quota))
        state["item"] = {"id": 42, "name": name, "remain_quota": remain_quota}

    monkeypatch.setattr(newapi_admin, "_find_token", fake_find)
    monkeypatch.setattr(newapi_admin, "_create_token", fake_create)

    with SessionLocal() as db:
        user = db.get(User, created["user"]["id"])
        newapi_admin.ensure_user_token(user, db)
        assert user.newapi_token_id == 42
        assert user.newapi_token_key == "sk-created"
        assert user.user_id == created["user"]["user_id"]

    # 1000 积分 / 100 积分每元 × 1 元每单位 × 500000 quota = 5,000,000
    assert created_calls == [(created["user"]["user_id"], 5_000_000)]


def test_ensure_renames_legacy_token_without_recreating(client, monkeypatch) -> None:
    created = register(client)
    numeric_id = created["user"]["id"]
    name = created["user"]["user_id"]
    legacy_name = f"pb-{numeric_id}"
    _real_mode(monkeypatch)
    monkeypatch.setattr(newapi_admin, "get_quota_per_unit", lambda: 500000.0)
    monkeypatch.setattr(
        newapi_admin, "_request", lambda *args, **kwargs: {"key": "sk-legacy"}
    )
    monkeypatch.setattr(
        newapi_admin, "_create_token", lambda *args, **kwargs: pytest.fail("不应新建")
    )
    legacy = {
        "id": 7,
        "name": legacy_name,
        "expired_time": 0,
        "group": "vip",
        "model_limits_enabled": True,
        "model_limits": "gpt-4o-mini",
        "allow_ips": "",
    }
    searched: list[str] = []
    updates: list[dict] = []

    def fake_find(token_name: str):
        searched.append(token_name)
        return dict(legacy) if token_name == legacy_name else None

    def fake_update(item: dict, *, name: str, remain_quota: int) -> None:
        updates.append(
            {
                "id": item.get("id"),
                "name": name,
                "remain_quota": remain_quota,
                "group": item.get("group"),
                "model_limits": item.get("model_limits"),
            }
        )
        item["name"] = name

    monkeypatch.setattr(newapi_admin, "_find_token", fake_find)
    monkeypatch.setattr(newapi_admin, "_update_token", fake_update)

    with SessionLocal() as db:
        user = db.get(User, numeric_id)
        newapi_admin.ensure_user_token(db, user)
        assert user.newapi_token_id == 7
        assert user.newapi_token_key == "sk-legacy"

    assert searched == [name, legacy_name]
    assert updates == [
        {
            "id": 7,
            "name": name,
            "remain_quota": 5_000_000,
            "group": "vip",
            "model_limits": "gpt-4o-mini",
        }
    ]


def test_ensure_syncs_existing_user_id_token(client, monkeypatch) -> None:
    created = register(client)
    numeric_id = created["user"]["id"]
    name = created["user"]["user_id"]
    _real_mode(monkeypatch)
    monkeypatch.setattr(newapi_admin, "get_quota_per_unit", lambda: 500000.0)
    monkeypatch.setattr(
        newapi_admin, "_request", lambda *args, **kwargs: {"key": "sk-synced"}
    )
    monkeypatch.setattr(
        newapi_admin, "_create_token", lambda *args, **kwargs: pytest.fail("不应新建")
    )
    updates: list[tuple[str, int]] = []

    def fake_update(item: dict, *, name: str, remain_quota: int) -> None:
        updates.append((name, remain_quota))

    monkeypatch.setattr(
        newapi_admin,
        "_find_token",
        lambda token_name: {"id": 9, "name": name} if token_name == name else None,
    )
    monkeypatch.setattr(newapi_admin, "_update_token", fake_update)

    with SessionLocal() as db:
        user = db.get(User, numeric_id)
        newapi_admin.ensure_user_token(user, db)
        assert user.newapi_token_id == 9
        assert user.newapi_token_key == "sk-synced"

    assert updates == [(name, 5_000_000)]


def test_points_to_quota_formula_and_edges() -> None:
    assert (
        newapi_admin.points_to_quota(
            100, quota_per_unit=500000, price_per_unit=1, points_per_yuan=100
        )
        == 500000
    )
    assert (
        newapi_admin.points_to_quota(
            1, quota_per_unit=500000, price_per_unit=1, points_per_yuan=100
        )
        == 5000
    )
    assert (
        newapi_admin.points_to_quota(
            10, quota_per_unit=500000, price_per_unit=2, points_per_yuan=100
        )
        == 100000
    )
    # 向上取整
    assert (
        newapi_admin.points_to_quota(
            1, quota_per_unit=1, price_per_unit=1, points_per_yuan=3
        )
        == 1
    )
    assert newapi_admin.points_to_quota(0) == 0
    assert newapi_admin.points_to_quota(-10) == 0
    assert newapi_admin.points_to_quota(100, quota_per_unit=0) == 0
    assert newapi_admin.points_to_quota(100, points_per_yuan=0) == 0


def test_quota_to_points_accepts_ratio() -> None:
    # quota / quota_per_unit / 单价 × 每元积分：1000000/500000/1×100 = 200
    assert newapi_admin.quota_to_points(
        1000000, 500000, points_per_yuan=100
    ) == 200
    assert newapi_admin.quota_to_points(
        60000, 500000, points_per_yuan=100
    ) == 12
    # 同样的 quota 在不同比例下结果不同，确认传参真正生效。
    assert newapi_admin.quota_to_points(
        60000, 500000, points_per_yuan=50
    ) == 6


def test_quota_to_cost_yuan_formula_and_edges(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi_admin,
        "settings",
        dataclasses.replace(
            settings,
            newapi_price_per_unit=1.0,
            newapi_quota_per_unit=500000.0,
        ),
    )
    assert newapi_admin.quota_to_cost_yuan(60000, 500000) == pytest.approx(0.12)
    assert newapi_admin.quota_to_cost_yuan(1000000, 500000) == pytest.approx(2.0)
    # 不传 quota_per_unit 时回退 settings。
    assert newapi_admin.quota_to_cost_yuan(60000) == pytest.approx(0.12)

    # 边界：0 / 负数 / None / 非法参数都返回 0.0，不会抛错。
    assert newapi_admin.quota_to_cost_yuan(0, 500000) == 0.0
    assert newapi_admin.quota_to_cost_yuan(-100, 500000) == 0.0
    assert newapi_admin.quota_to_cost_yuan(None, 500000) == 0.0
    assert newapi_admin.quota_to_cost_yuan(60000, 0) == 0.0
    assert newapi_admin.quota_to_cost_yuan(60000, -500000) == 0.0
    assert newapi_admin.quota_to_cost_yuan("bad", 500000) == 0.0

    # 单价不为 1 时，成本与积分为同一口径（除以单价），不会反向放大。
    monkeypatch.setattr(
        newapi_admin,
        "settings",
        dataclasses.replace(
            settings,
            newapi_price_per_unit=2.0,
            newapi_quota_per_unit=500000.0,
        ),
    )
    assert (
        newapi_admin.quota_to_points(1000000, 500000, points_per_yuan=100)
        == 100
    )
    assert newapi_admin.quota_to_cost_yuan(1000000, 500000) == pytest.approx(1.0)
    assert newapi_admin.quota_to_cost_yuan(
        1000000, 500000
    ) * 100 == pytest.approx(100)


# ------------------------------------------------------------ 管理请求头与错误


def test_admin_request_sends_newapi_user_header(monkeypatch) -> None:
    _admin_env(monkeypatch)
    monkeypatch.setenv("NEWAPI_ADMIN_USER_ID", "7")
    captured = _install_fake_http(
        monkeypatch, {"success": True, "data": {"quota_per_unit": 500000}}
    )

    assert newapi_admin.get_quota_per_unit() == 500000.0
    assert captured["headers"]["New-Api-User"] == "7"


def test_admin_user_id_falls_back_to_settings(monkeypatch) -> None:
    _admin_env(monkeypatch)
    monkeypatch.delenv("NEWAPI_ADMIN_USER_ID", raising=False)
    monkeypatch.setattr(
        newapi_admin,
        "settings",
        dataclasses.replace(settings, mock_providers=False, newapi_admin_user_id=5),
    )
    captured = _install_fake_http(
        monkeypatch, {"success": True, "data": {"quota_per_unit": 500000}}
    )

    newapi_admin.get_quota_per_unit()
    assert captured["headers"]["New-Api-User"] == "5"


@pytest.mark.parametrize(
    "body",
    [
        {
            "success": False,
            "code": "ACCESS_TOKEN_LEGACY_RETIRED",
            "message": "legacy token",
        },
        {"success": False, "message": "Legacy access tokens are no longer accepted"},
    ],
)
def test_legacy_token_error_is_translated(monkeypatch, body: dict) -> None:
    _admin_env(monkeypatch)
    _install_fake_http(monkeypatch, body)

    with pytest.raises(newapi_admin.NewAPIError) as excinfo:
        newapi_admin._request("GET", "/api/token/search")

    message = str(excinfo.value)
    assert "访问令牌已停用" in message
    assert "重新生成" in message


# ------------------------------------------------- 积分变动 → 令牌额度同步


def test_sync_user_quota_mock_mode_short_circuits(monkeypatch) -> None:
    monkeypatch.setattr(
        newapi_admin, "ensure_user_token", lambda *a, **k: pytest.fail("不应同步")
    )
    monkeypatch.setattr(
        newapi_admin, "SessionLocal", lambda *a, **k: pytest.fail("不应查库")
    )

    newapi_admin.sync_user_quota(1)  # mock 模式下直接返回，不抛错


def test_sync_user_quota_calls_ensure_for_normal_user(client, monkeypatch) -> None:
    created = register(client)
    _real_mode(monkeypatch)
    calls: list[int] = []

    def fake_ensure(user: User, db) -> User:
        calls.append(user.id)
        return user

    monkeypatch.setattr(newapi_admin, "ensure_user_token", fake_ensure)

    newapi_admin.sync_user_quota(created["user"]["id"])
    assert calls == [created["user"]["id"]]


def test_sync_user_quota_skips_missing_user_and_admin(client, monkeypatch) -> None:
    created = register(client)
    _real_mode(monkeypatch)
    calls: list[int] = []

    def fake_ensure(user: User, db) -> User:
        calls.append(user.id)
        return user

    monkeypatch.setattr(newapi_admin, "ensure_user_token", fake_ensure)

    newapi_admin.sync_user_quota(999_999)  # 用户不存在
    assert calls == []

    make_admin(created["user"]["id"])
    newapi_admin.sync_user_quota(created["user"]["id"])  # 管理员跳过
    assert calls == []


def test_sync_user_quota_swallows_errors_and_logs(client, monkeypatch, caplog) -> None:
    created = register(client)
    _real_mode(monkeypatch)

    def boom(user: User, db) -> User:
        raise newapi_admin.NewAPIError("上游暂时不可用")

    monkeypatch.setattr(newapi_admin, "ensure_user_token", boom)

    with caplog.at_level("WARNING"):
        newapi_admin.sync_user_quota(created["user"]["id"])  # 不应抛出

    assert "同步 new-api 令牌额度失败" in caplog.text
    assert str(created["user"]["id"]) in caplog.text


def test_lifespan_registers_balance_hook(client) -> None:
    from app.billing import credits

    assert credits._balance_hook is newapi_admin.sync_user_quota


def test_points_and_quota_round_trip_edges() -> None:
    # 100 积分 ≈ 1 元 ≈ 500000 quota；正向与反向在整点上互逆。
    quota = newapi_admin.points_to_quota(
        100, quota_per_unit=500000, price_per_unit=1, points_per_yuan=100
    )
    assert quota == 500000
    assert newapi_admin.quota_to_points(quota, quota_per_unit=500000) == 100

    quota = newapi_admin.points_to_quota(
        250, quota_per_unit=500000, price_per_unit=1, points_per_yuan=100
    )
    assert quota == 1_250_000
    assert newapi_admin.quota_to_points(quota, quota_per_unit=500000) == 250

    # 边界：0 / 负数 / 非法比例都落到 0，不会返回负数。
    assert newapi_admin.quota_to_points(0) == 0
    assert newapi_admin.quota_to_points(-100) == 0
    assert newapi_admin.points_to_quota(0) == 0
    assert newapi_admin.points_to_quota(-100) == 0
