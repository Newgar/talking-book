"""后台用户 / 钱包 / 用量列表的筛选参数。"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.billing import credits
from app.db import SessionLocal
from app.models import AiUsageLedger, WalletTxn, utcnow
from helpers import admin_login, headers, register, unique_device_id


def _create_user(client, auth: dict, email: str, role: str = "user") -> int:
    response = client.post(
        "/api/v1/admin/users",
        headers=auth,
        json={"email": email, "password": "secret123", "role": role},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_admin_users_keyword_and_role_filters(client):
    admin = admin_login(client)
    auth = headers(admin["token"])

    alice = register(
        client, device_id=unique_device_id("dev-alice"), label="Alice Reader"
    )
    alice_id = alice["user"]["id"]
    bob = register(client, device_id=unique_device_id("dev-bob"))
    bob_id = bob["user"]["id"]
    carol = register(
        client, device_id=unique_device_id("dev-carol"), label="Carol"
    )
    carol_id = carol["user"]["id"]

    teacher_id = _create_user(client, auth, "Teacher@Example.com", role="admin")
    student_id = _create_user(client, auth, "student@example.com", role="user")

    # nickname / label：大小写不敏感模糊匹配。
    matched = client.get(
        "/api/v1/admin/users", headers=auth, params={"keyword": "ALICE reader"}
    )
    assert matched.status_code == 200, matched.text
    body = matched.json()
    assert body["total"] == 1
    assert [row["id"] for row in body["users"]] == [alice_id]

    # device_id：大小写不敏感模糊匹配。
    matched = client.get(
        "/api/v1/admin/users", headers=auth, params={"keyword": "DEV-BOB"}
    )
    assert matched.status_code == 200, matched.text
    assert matched.json()["total"] == 1
    assert matched.json()["users"][0]["id"] == bob_id

    # email：大小写不敏感模糊匹配。
    matched = client.get(
        "/api/v1/admin/users", headers=auth, params={"keyword": "TEACHER@example"}
    )
    assert matched.status_code == 200, matched.text
    assert matched.json()["total"] == 1
    assert matched.json()["users"][0]["id"] == teacher_id

    # label 为空时，nickname 回退为「点读书用户{id}」。
    matched = client.get(
        "/api/v1/admin/users",
        headers=auth,
        params={"keyword": f"点读书用户{bob_id}"},
    )
    assert matched.status_code == 200, matched.text
    assert matched.json()["total"] == 1
    assert matched.json()["users"][0]["id"] == bob_id

    # role 精确过滤，total 只统计过滤后的行。
    admins = client.get(
        "/api/v1/admin/users", headers=auth, params={"role": "admin"}
    )
    assert admins.status_code == 200, admins.text
    admin_body = admins.json()
    assert admin_body["total"] == 2
    assert {row["id"] for row in admin_body["users"]} == {
        admin["user"]["id"],
        teacher_id,
    }
    assert all(row["role"] == "admin" for row in admin_body["users"])

    users = client.get("/api/v1/admin/users", headers=auth, params={"role": "user"})
    assert users.status_code == 200, users.text
    user_body = users.json()
    assert user_body["total"] == 4
    assert {row["id"] for row in user_body["users"]} == {
        alice_id,
        bob_id,
        carol_id,
        student_id,
    }

    # keyword 与 role 组合：无交集时 total 为 0。
    empty = client.get(
        "/api/v1/admin/users",
        headers=auth,
        params={"keyword": "Alice", "role": "admin"},
    )
    assert empty.status_code == 200, empty.text
    assert empty.json() == {"total": 0, "users": []}

    # 分页不影响 total。
    paged = client.get(
        "/api/v1/admin/users",
        headers=auth,
        params={"role": "admin", "limit": 1, "offset": 0},
    )
    assert paged.status_code == 200, paged.text
    assert paged.json()["total"] == 2
    assert len(paged.json()["users"]) == 1

    # 非法 role -> 422，中文提示。
    bad_role = client.get(
        "/api/v1/admin/users", headers=auth, params={"role": "superuser"}
    )
    assert bad_role.status_code == 422
    assert "role" in bad_role.json()["detail"]


def test_admin_wallet_type_and_time_filters(client):
    created = register(client)
    user_id = created["user"]["id"]
    admin = admin_login(client)
    auth = headers(admin["token"])

    # 注册赠送 recharge
    assert (
        client.post(
            f"/api/v1/admin/users/{user_id}/points",
            headers=auth,
            json={"amount": 250, "note": "活动充值"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/admin/users/{user_id}/points",
            headers=auth,
            json={"amount": -50, "note": "人工扣减"},
        ).status_code
        == 200
    )
    credits.reserve(user_id, 10, "task-wallet-filter")
    credits.settle(user_id, "task-wallet-filter", 10, usage=[])

    stamps = [
        datetime(2026, 1, 1, 10, 0, 0),
        datetime(2026, 1, 2, 10, 0, 0),
        datetime(2026, 1, 3, 10, 0, 0),
        datetime(2026, 1, 4, 10, 0, 0),
    ]
    with SessionLocal() as db:
        rows = db.scalars(
            select(WalletTxn)
            .where(WalletTxn.user_id == user_id)
            .order_by(WalletTxn.id)
        ).all()
        assert [row.type for row in rows] == [
            "recharge",
            "recharge",
            "adjust",
            "consume",
        ]
        for row, stamp in zip(rows, stamps):
            row.created_at = stamp
        db.commit()

    def query(**params) -> dict:
        response = client.get(
            "/api/v1/admin/wallet",
            headers=auth,
            params={"user_id": user_id, **params},
        )
        assert response.status_code == 200, response.text
        return response.json()

    # type 过滤，total 与过滤结果一致。
    recharge = query(type="recharge")
    assert recharge["total"] == 2
    assert [row["type"] for row in recharge["ledger"]] == ["recharge", "recharge"]

    consume = query(type="consume")
    assert consume["total"] == 1
    assert consume["ledger"][0]["amount_points"] == -10

    adjust = query(type="adjust")
    assert adjust["total"] == 1
    assert adjust["ledger"][0]["amount_points"] == -50

    # 日期范围含首尾边界：1 月 2 日 00:00 至 1 月 3 日 23:59:59.999999。
    ranged = query(**{"from": "2026-01-02", "to": "2026-01-03"})
    assert ranged["total"] == 2
    assert {row["created_at"][:10] for row in ranged["ledger"]} == {
        "2026-01-02",
        "2026-01-03",
    }

    # 日期时间边界：from 恰好等于记录时间时仍包含该记录。
    from_exact = query(**{"from": "2026-01-02T10:00:00"})
    assert from_exact["total"] == 3

    to_exact = query(**{"to": "2026-01-02T10:00:00"})
    assert to_exact["total"] == 2
    assert {row["created_at"][:10] for row in to_exact["ledger"]} == {
        "2026-01-01",
        "2026-01-02",
    }

    same_day = query(**{"from": "2026-01-02", "to": "2026-01-02"})
    assert same_day["total"] == 1

    combined = query(type="adjust", **{"from": "2026-01-03", "to": "2026-01-03"})
    assert combined["total"] == 1
    assert combined["ledger"][0]["type"] == "adjust"

    # 分页时 total 仍是过滤后的总量。
    paged = query(type="recharge", limit=1)
    assert paged["total"] == 2
    assert len(paged["ledger"]) == 1

    # 非法 type -> 422；非法日期 -> 400；提示为中文。
    bad_type = client.get(
        "/api/v1/admin/wallet",
        headers=auth,
        params={"user_id": user_id, "type": "transfer"},
    )
    assert bad_type.status_code == 422
    assert "type" in bad_type.json()["detail"]

    bad_date = client.get(
        "/api/v1/admin/wallet",
        headers=auth,
        params={"user_id": user_id, "from": "not-a-date"},
    )
    assert bad_date.status_code == 400
    assert bad_date.json()["detail"] == "时间格式不正确"


def test_admin_usage_total_matches_filters(client):
    created = register(client)
    user_id = created["user"]["id"]
    other = register(client)
    other_id = other["user"]["id"]

    with SessionLocal() as db:
        db.add_all(
            [
                AiUsageLedger(
                    user_id=user_id,
                    modality="text",
                    model="mock",
                    qty=1,
                    points=2,
                    points_after=0,
                    created_at=datetime(2026, 2, 1, 9, 0, 0),
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="text",
                    model="mock",
                    qty=1,
                    points=3,
                    points_after=0,
                    created_at=datetime(2026, 2, 1, 23, 59, 59),
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="image",
                    model="mock",
                    qty=1,
                    points=5,
                    points_after=0,
                    created_at=datetime(2026, 2, 2, 9, 0, 0),
                ),
                AiUsageLedger(
                    user_id=other_id,
                    modality="text",
                    model="mock",
                    qty=1,
                    points=1,
                    points_after=0,
                    created_at=datetime(2026, 2, 1, 9, 0, 0),
                ),
            ]
        )
        db.commit()

    admin = admin_login(client)
    auth = headers(admin["token"])

    def query(**params) -> dict:
        response = client.get(
            "/api/v1/admin/usage",
            headers=auth,
            params={"user_id": user_id, **params},
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert query()["total"] == 3
    assert query(modality="text")["total"] == 2
    assert query(modality="image")["total"] == 1
    assert query(modality="tts")["total"] == 0

    # 日期边界：只给日期时，to 包含当天整天。
    day = query(**{"from": "2026-02-01", "to": "2026-02-01"})
    assert day["total"] == 2
    assert all(row["created_at"].startswith("2026-02-01") for row in day["usage"])

    exact = query(**{"to": "2026-02-01T09:00:00"})
    assert exact["total"] == 1

    after = query(**{"from": "2026-02-02"})
    assert after["total"] == 1
    assert after["usage"][0]["modality"] == "image"

    # 分页不影响过滤后的 total。
    paged = query(limit=1, offset=1)
    assert paged["total"] == 3
    assert len(paged["usage"]) == 1

    empty = query(**{"from": "2027-01-01"})
    assert empty["total"] == 0
    assert empty["usage"] == []

    # 非法日期 -> 400。
    bad = client.get(
        "/api/v1/admin/usage",
        headers=auth,
        params={"user_id": user_id, "from": "2026-13-45"},
    )
    assert bad.status_code == 400
    assert bad.json()["detail"] == "时间格式不正确"


def _insert_usage_rows(user_id: int, other_id: int) -> None:
    """四类用量各插一条；audio 额外插一条 model 为空的行。"""
    with SessionLocal() as db:
        db.add_all(
            [
                AiUsageLedger(
                    user_id=user_id,
                    modality="text",
                    model="gpt-test",
                    qty=1,
                    points=2,
                    points_after=0,
                    prompt_tokens=10,
                    completion_tokens=5,
                    cost_yuan=0.02,
                    cost_points=2.0,
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="image",
                    model="img-test",
                    qty=1,
                    points=5,
                    points_after=0,
                    prompt_tokens=1,
                    completion_tokens=1,
                    cost_yuan=0.05,
                    cost_points=5.0,
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="tts",
                    model="doubao-tts",
                    qty=1,
                    points=7,
                    points_after=0,
                    prompt_tokens=3,
                    completion_tokens=4,
                    cost_yuan=0.07,
                    cost_points=7.0,
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="tts",
                    model="",
                    qty=1,
                    points=1,
                    points_after=0,
                    cost_yuan=0.01,
                    cost_points=1.0,
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="tts",
                    model="voice-enrollment",
                    qty=1,
                    points=11,
                    points_after=0,
                    cost_yuan=0.11,
                    cost_points=11.0,
                ),
                # 其他用户的数据不能计入 summary。
                AiUsageLedger(
                    user_id=other_id,
                    modality="text",
                    model="gpt-test",
                    qty=1,
                    points=100,
                    points_after=0,
                    cost_yuan=1.0,
                    cost_points=100.0,
                ),
            ]
        )
        db.commit()


def test_admin_usage_type_filter_and_summary(client):
    created = register(client)
    user_id = created["user"]["id"]
    other = register(client)
    other_id = other["user"]["id"]
    _insert_usage_rows(user_id, other_id)

    admin = admin_login(client)
    auth = headers(admin["token"])

    def query(**params) -> dict:
        response = client.get(
            "/api/v1/admin/usage",
            headers=auth,
            params={"user_id": user_id, **params},
        )
        assert response.status_code == 200, response.text
        return response.json()

    # 四类互斥且各自只返回对应类型。
    text = query(type="text")
    assert text["total"] == 1
    assert [row["type"] for row in text["usage"]] == ["text"]
    assert text["usage"][0]["type_label"] == "文本生成"
    assert text["usage"][0]["modality"] == "text"

    image = query(type="image")
    assert image["total"] == 1
    assert [row["type"] for row in image["usage"]] == ["image"]
    assert image["usage"][0]["type_label"] == "图片生成"

    # 普通 tts 与 model 为空的 tts 都算音频生成。
    audio = query(type="audio")
    assert audio["total"] == 2
    assert [row["type"] for row in audio["usage"]] == ["audio", "audio"]
    assert all(row["type_label"] == "音频生成" for row in audio["usage"])

    voice = query(type="voice")
    assert voice["total"] == 1
    assert voice["usage"][0]["model"] == "voice-enrollment"
    assert voice["usage"][0]["type"] == "voice"
    assert voice["usage"][0]["type_label"] == "音色生成"

    # summary 与筛选结果一致。
    assert text["summary"] == {
        "calls": 1,
        "points": 2,
        "cost_yuan": pytest.approx(0.02),
        "cost_points": pytest.approx(2.0),
        "prompt_tokens": 10,
        "completion_tokens": 5,
    }
    assert image["summary"]["calls"] == 1
    assert image["summary"]["points"] == 5
    assert audio["summary"] == {
        "calls": 2,
        "points": 8,
        "cost_yuan": pytest.approx(0.08),
        "cost_points": pytest.approx(8.0),
        "prompt_tokens": 3,
        "completion_tokens": 4,
    }
    assert voice["summary"]["calls"] == 1
    assert voice["summary"]["points"] == 11
    assert voice["summary"]["cost_yuan"] == pytest.approx(0.11)

    # 分页只影响列表，不影响 total 与 summary。
    paged = query(type="audio", limit=1)
    assert paged["total"] == 2
    assert len(paged["usage"]) == 1
    assert paged["summary"]["calls"] == 2
    assert paged["summary"]["points"] == 8

    # modality 与 type 可同时使用。
    assert query(modality="tts", type="audio")["total"] == 2
    assert query(modality="tts", type="voice")["total"] == 1
    combined = query(modality="text", type="audio")
    assert combined["total"] == 0
    assert combined["summary"]["calls"] == 0
    assert combined["summary"]["points"] == 0

    bad_type = client.get(
        "/api/v1/admin/usage",
        headers=auth,
        params={"user_id": user_id, "type": "video"},
    )
    assert bad_type.status_code == 422
    assert "type" in bad_type.json()["detail"]


def test_admin_usage_stats_group_by_type(client):
    created = register(client)
    user_id = created["user"]["id"]
    day = (utcnow() - timedelta(days=1)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )

    with SessionLocal() as db:
        db.add_all(
            [
                AiUsageLedger(
                    user_id=user_id,
                    modality="text",
                    model="gpt-test",
                    points=2,
                    points_after=0,
                    prompt_tokens=10,
                    completion_tokens=5,
                    upstream_quota=100,
                    created_at=day,
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="text",
                    model="gpt-test",
                    points=3,
                    points_after=0,
                    prompt_tokens=20,
                    completion_tokens=10,
                    upstream_quota=200,
                    created_at=day,
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="image",
                    model="img-test",
                    points=5,
                    points_after=0,
                    created_at=day,
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="tts",
                    model="doubao-tts",
                    points=7,
                    points_after=0,
                    created_at=day,
                ),
                AiUsageLedger(
                    user_id=user_id,
                    modality="tts",
                    model="voice-enrollment",
                    points=11,
                    points_after=0,
                    created_at=day,
                ),
            ]
        )
        db.commit()

    admin = admin_login(client)
    auth = headers(admin["token"])
    response = client.get(
        "/api/v1/admin/usage/stats", headers=auth, params={"days": 7}
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    by_type = {item["type"]: item for item in items}
    assert set(by_type) == {"text", "image", "audio", "voice"}
    assert all(item["date"] == day.date().isoformat() for item in items)

    assert by_type["text"]["type_label"] == "文本生成"
    assert by_type["text"]["modality"] == "text"
    assert by_type["text"]["calls"] == 2
    assert by_type["text"]["points"] == 5
    assert by_type["text"]["prompt_tokens"] == 30
    assert by_type["text"]["completion_tokens"] == 15
    assert by_type["text"]["upstream_quota"] == pytest.approx(300)

    assert by_type["image"]["type_label"] == "图片生成"
    assert by_type["image"]["modality"] == "image"

    assert by_type["audio"]["type_label"] == "音频生成"
    assert by_type["audio"]["modality"] == "tts"
    assert by_type["audio"]["points"] == 7

    # 旧字段 modality 保留原始值，类型字段用于新前端。
    assert by_type["voice"]["type_label"] == "音色生成"
    assert by_type["voice"]["modality"] == "tts"
    assert by_type["voice"]["points"] == 11
