"""画风字典：默认种子、公共列表与后台 CRUD。"""

from __future__ import annotations

from helpers import admin_login, headers, register

DEFAULT_STYLES = {
    "3d": ("3D", "3D cartoon character, soft shading, clean render", 0),
    "modern": ("现代", "modern flat illustration, clean shapes, subtle gradients", 1),
    "flat": ("平面", "flat 2D vector illustration, bold outlines, solid colors", 2),
    "watercolor": (
        "水彩",
        "soft watercolor illustration, translucent washes, visible paper texture, gentle edges",
        3,
    ),
    "storybook": (
        "手绘绘本",
        "hand-drawn children's storybook illustration, warm palette, soft pencil and gouache texture",
        4,
    ),
    "ink": (
        "国风",
        "Chinese ink-wash illustration, elegant brush strokes, rice paper texture, muted traditional palette",
        5,
    ),
    "comic": (
        "卡通描边",
        "comic-style illustration, bold clean outlines, vibrant flat colors, dynamic shapes",
        6,
    ),
    "clay": (
        "黏土",
        "claymation style, soft clay texture, rounded handmade shapes, studio lighting",
        7,
    ),
    "oil": (
        "油画",
        "oil painting illustration, rich textured brush strokes, warm layered colors",
        8,
    ),
}


def _admin_headers(client) -> dict[str, str]:
    return headers(admin_login(client)["token"])


def _user_headers(client) -> dict[str, str]:
    return headers(register(client)["token"])


def test_default_styles_seeded_and_public_list(client):
    from app.db import init_db

    # 重复初始化不会重复插入种子。
    init_db()

    admin_auth = _admin_headers(client)
    response = client.get("/api/v1/admin/styles", headers=admin_auth)
    assert response.status_code == 200, response.text
    styles = response.json()["styles"]
    assert len(styles) == 9
    by_id = {item["id"]: item for item in styles}
    assert set(by_id) == set(DEFAULT_STYLES)
    for style_id, (name, prompt, sort) in DEFAULT_STYLES.items():
        item = by_id[style_id]
        assert item["name"] == name
        assert item["prompt"] == prompt
        assert item["sort"] == sort
        assert item["active"] is True

    user_auth = _user_headers(client)
    public = client.get("/api/v1/styles", headers=user_auth)
    assert public.status_code == 200, public.text
    assert public.json()["styles"] == [
        {"id": style_id, "name": name, "prompt": prompt}
        for style_id, (name, prompt, _sort) in sorted(
            DEFAULT_STYLES.items(), key=lambda item: item[1][2]
        )
    ]

    # 公共接口必须带 Bearer 登录。
    assert client.get("/api/v1/styles").status_code == 401


def test_admin_styles_crud_and_soft_delete(client):
    admin_auth = _admin_headers(client)
    user_auth = _user_headers(client)

    created = client.post(
        "/api/v1/admin/styles",
        headers=admin_auth,
        json={
            "id": "watercolor",
            "name": "水彩",
            "prompt": "soft watercolor illustration, paper texture",
            "active": True,
            "sort": 5,
        },
    )
    assert created.status_code == 200, created.text
    assert created.json() == {
        "id": "watercolor",
        "name": "水彩",
        "prompt": "soft watercolor illustration, paper texture",
        "active": True,
        "sort": 5,
    }

    # 未给 id 时按名称生成 slug。
    generated = client.post(
        "/api/v1/admin/styles",
        headers=admin_auth,
        json={"name": "Oil Paint", "prompt": "thick oil brush strokes"},
    )
    assert generated.status_code == 200, generated.text
    assert generated.json()["id"] == "oil-paint"

    chinese = client.post(
        "/api/v1/admin/styles",
        headers=admin_auth,
        json={"name": "蜡笔", "prompt": "crayon drawing for children"},
    )
    assert chinese.status_code == 200, chinese.text
    assert chinese.json()["id"].startswith("style-")
    assert chinese.json()["id"].isascii()

    public_ids = [
        item["id"]
        for item in client.get("/api/v1/styles", headers=user_auth).json()["styles"]
    ]
    assert "watercolor" in public_ids
    assert "oil-paint" in public_ids
    assert chinese.json()["id"] in public_ids

    # 按 id upsert：更新名称、提示词、排序并停用。
    updated = client.post(
        "/api/v1/admin/styles",
        headers=admin_auth,
        json={
            "id": "watercolor",
            "name": "水彩风",
            "prompt": "updated watercolor prompt",
            "active": False,
            "sort": 9,
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "水彩风"
    assert updated.json()["active"] is False
    assert updated.json()["sort"] == 9

    listed = {
        item["id"]: item
        for item in client.get("/api/v1/admin/styles", headers=admin_auth).json()[
            "styles"
        ]
    }
    # 9 个默认画风 + 新建的 oil-paint / 中文 slug（watercolor 为默认画风，走 upsert）。
    assert len(listed) == 11
    assert listed["watercolor"]["prompt"] == "updated watercolor prompt"
    public_ids = [
        item["id"]
        for item in client.get("/api/v1/styles", headers=user_auth).json()["styles"]
    ]
    assert "watercolor" not in public_ids

    # DELETE 采用软删除：仅停用，响应说明保留历史引用。
    deleted = client.delete("/api/v1/admin/styles/oil-paint", headers=admin_auth)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["active"] is False
    assert deleted.json()["deleted"] is False
    assert "保留历史引用" in deleted.json()["message"]
    public_ids = [
        item["id"]
        for item in client.get("/api/v1/styles", headers=user_auth).json()["styles"]
    ]
    assert "oil-paint" not in public_ids
    assert "oil-paint" in {
        item["id"]
        for item in client.get("/api/v1/admin/styles", headers=admin_auth).json()[
            "styles"
        ]
    }

    missing = client.delete("/api/v1/admin/styles/not-exist", headers=admin_auth)
    assert missing.status_code == 404
    assert "画风不存在" in missing.json()["detail"]


def test_admin_styles_invalid_params(client):
    admin_auth = _admin_headers(client)

    bad_name = client.post(
        "/api/v1/admin/styles",
        headers=admin_auth,
        json={"name": "   ", "prompt": "prompt"},
    )
    assert bad_name.status_code == 422
    assert "画风名称不能为空" in bad_name.text

    bad_prompt = client.post(
        "/api/v1/admin/styles",
        headers=admin_auth,
        json={"name": "水彩", "prompt": "  "},
    )
    assert bad_prompt.status_code == 422
    assert "画风提示词不能为空" in bad_prompt.text

    bad_sort = client.post(
        "/api/v1/admin/styles",
        headers=admin_auth,
        json={"name": "水彩", "prompt": "prompt", "sort": -1},
    )
    assert bad_sort.status_code == 422
    assert "排序值不能小于 0" in bad_sort.text

    bad_active = client.post(
        "/api/v1/admin/styles",
        headers=admin_auth,
        json={"name": "水彩", "prompt": "prompt", "active": "yes"},
    )
    assert bad_active.status_code == 422
    assert "active 必须为布尔值" in bad_active.text

    bad_id = client.post(
        "/api/v1/admin/styles",
        headers=admin_auth,
        json={"id": "非法 ID", "name": "水彩", "prompt": "prompt"},
    )
    assert bad_id.status_code == 422
    assert "画风编号只能包含" in bad_id.text

    bad_delete = client.delete("/api/v1/admin/styles/非法", headers=admin_auth)
    assert bad_delete.status_code == 400
    assert bad_delete.json()["detail"] == "画风编号不合法"

    # 普通用户不能访问管理接口。
    denied = client.get("/api/v1/admin/styles", headers=_user_headers(client))
    assert denied.status_code == 403
    assert "管理员" in denied.json()["detail"]
