"""角色资料、预览草稿与头像测试：全部使用假 CloudClient，不联网。"""

from __future__ import annotations

import base64
import json

from app.errors import CloudError

PROFILE = {
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "female",
    "age_group": "child",
    "personality": "活泼、爱跳",
    "appearance": "穿红色连衣裙",
}


def profile(**overrides):
    return {**PROFILE, **overrides}


class FakeCloud:
    def __init__(
        self,
        *,
        styles: list[dict] | None = None,
        styles_error: Exception | None = None,
        assets: dict[str, bytes] | None = None,
        create_error: Exception | None = None,
        task_error: Exception | None = None,
    ) -> None:
        self.styles_result = styles if styles is not None else [{"id": "modern", "name": "现代"}]
        self.styles_error = styles_error
        self.assets = assets or {}
        self.create_error = create_error
        self.task_error = task_error
        self.created: list[tuple[str, dict]] = []
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def styles(self) -> list[dict]:
        if self.styles_error is not None:
            raise self.styles_error
        return self.styles_result

    def create_task(self, task_type: str, payload: dict) -> dict:
        self.created.append((task_type, payload))
        if self.create_error is not None:
            raise self.create_error
        return {"task_id": f"{task_type}-draft", "status": "pending", "balance": 10}

    def get_task(self, task_id: str) -> dict:
        if self.task_error is not None:
            raise self.task_error
        return {
            "task_id": task_id,
            "status": "done",
            "result": {"assets": [{"name": name} for name in self.assets]},
        }

    def get_asset(self, task_id: str, name: str) -> tuple[bytes, str]:
        return self.assets[name], "image/png"


def use_fake(local_app, fake: FakeCloud) -> FakeCloud:
    local_app.state.cloud_client_factory = lambda: fake
    return fake


def upload_temp_ref(client, name: str = "ref.png", content: bytes = b"\x89PNG-ref") -> str:
    response = client.post(
        "/characters/ref-temp",
        files={"file": (name, content, "image/png")},
    )
    assert response.status_code == 200, response.text
    return response.json()["path"]


def test_original_requires_art_style(client) -> None:
    response = client.post(
        "/characters",
        json={
            "id": "rabbit",
            "name_cn": "小兔",
            **profile(species_name="兔", appearance="白色绒毛", personality="活泼、爱跳"),
            "origin_type": "original",
        },
    )
    assert response.status_code == 400, response.text
    assert "画风" in response.json()["detail"]


def test_existing_requires_reference_image(client) -> None:
    response = client.post(
        "/characters",
        json={
            "id": "peppa-copy",
            "name_cn": "佩奇",
            **profile(),
            "origin_type": "existing",
        },
    )
    assert response.status_code == 400, response.text
    assert "参考图" in response.json()["detail"]


def test_non_human_requires_species_name(client) -> None:
    response = client.post(
        "/characters",
        json={
            "id": "unknown-animal",
            "name_cn": "小动物",
            **profile(species_name=""),
            "origin_type": "original",
            "art_style": "3d",
        },
    )
    assert response.status_code == 400, response.text
    assert "物种" in response.json()["detail"]


def test_personality_and_appearance_required(client) -> None:
    for field in ("personality", "appearance"):
        response = client.post(
            "/characters",
            json={
                "id": f"missing-{field}",
                "name_cn": "佩奇",
                **profile(**{field: ""}),
                "origin_type": "original",
                "art_style": "3d",
            },
        )
        assert response.status_code == 400, response.text


def test_preview_success_writes_draft(client, local_app) -> None:
    ref_path = upload_temp_ref(client)
    fake = use_fake(
        local_app,
        FakeCloud(assets={"001.png": b"\x89PNG-draft"}),
    )

    response = client.post(
        "/characters/preview",
        json={
            "name_cn": "佩奇",
            **profile(personality="爱笑", appearance="穿红裙子、爱跳泥坑"),
            "origin_type": "existing",
            "ref_image_path": ref_path,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["image"].startswith("characters/_drafts/")
    draft = local_app.state.data_dir / body["image"]
    assert draft.is_file()
    assert draft.read_bytes() == b"\x89PNG-draft"

    task_type, payload = fake.created[0]
    assert task_type == "image"
    page = payload["pages"][0]
    assert page["number"] == 1
    assert "character design sheet, full body, white background, no text" in page["image_prompt"]
    assert "人形动物·猪" in page["image_prompt"]
    assert "爱跳泥坑" in page["image_prompt"]
    assert page["ref_image_b64"] == base64.b64encode(b"\x89PNG-ref").decode("ascii")


def test_preview_original_uses_character_sheet_prompt(client, local_app) -> None:
    fake = use_fake(
        local_app,
        FakeCloud(
            styles=[
                {
                    "id": "watercolor",
                    "name": "水彩",
                    "prompt": "soft watercolor illustration, paper texture",
                }
            ],
            assets={"001.png": b"\x89PNG-sheet"},
        ),
    )

    response = client.post(
        "/characters/preview",
        json={
            "name_cn": "佩奇",
            **profile(personality="爱笑", appearance="穿红裙子、爱跳泥坑"),
            "origin_type": "original",
            "art_style": "watercolor",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["image"].startswith("characters/_drafts/")

    task_type, payload = fake.created[0]
    assert task_type == "image"
    page = payload["pages"][0]
    prompt = page["image_prompt"]
    # 多视角角色参考表的硬约束（按最终英文版式用词断言）。
    for keyword in (
        "multi-panel",
        "FRONT VIEW",
        "SIDE VIEW",
        "BACK VIEW",
        "white background",
        "no text",
        "no labels",
        "no captions",
    ):
        assert keyword in prompt, keyword
    # 必须明确是儿童绘本角色参考表，避免生成真人写真 / 游戏角色设定图。
    assert "children's picture-book character" in prompt
    assert "儿童绘本角色" in prompt
    assert "角色名：佩奇" in prompt
    assert "人形动物·猪" in prompt
    assert "爱跳泥坑" in prompt
    # 画风 prompt 来自 /styles，不允许写死。
    assert "soft watercolor illustration, paper texture" in prompt
    # 原创角色只生成多视角参考表，不带上参考图。
    assert "ref_image_b64" not in page
    # 没有参考图时不能出现参考图使用说明。
    assert "REFERENCE IMAGE USAGE" not in prompt
    assert "参考图使用" not in prompt
    # 无论有没有参考图，都要约束中性表情与文字资料决定服装。
    assert "Neutral, friendly expression" in prompt
    assert "outfit is defined by the subject description" in prompt


def test_preview_original_with_reference_marks_identity_only(client, local_app) -> None:
    ref_path = upload_temp_ref(client, "identity.png", b"\x89PNG-identity")
    fake = use_fake(
        local_app,
        FakeCloud(
            styles=[
                {
                    "id": "watercolor",
                    "name": "水彩",
                    "prompt": "soft watercolor illustration, paper texture",
                }
            ],
            assets={"001.png": b"\x89PNG-sheet-ref"},
        ),
    )

    response = client.post(
        "/characters/preview",
        json={
            "name_cn": "佩奇",
            **profile(personality="爱笑", appearance="穿红裙子、爱跳泥坑"),
            "origin_type": "original",
            "art_style": "watercolor",
            "ref_image_path": ref_path,
        },
    )
    assert response.status_code == 200, response.text

    task_type, payload = fake.created[0]
    assert task_type == "image"
    page = payload["pages"][0]
    prompt = page["image_prompt"]
    # 有参考图时必须声明只取身份特征，禁止照搬表情/服装/姿势/背景。
    assert "REFERENCE IMAGE USAGE (identity only)" in prompt
    assert "Do NOT copy" in prompt
    assert "参考图使用｜仅身份" in prompt
    assert "服装、发型、配饰以文字资料为准" in prompt
    # 参考图仍然作为身份参考传给云端。
    assert page["ref_image_b64"] == base64.b64encode(b"\x89PNG-identity").decode("ascii")


def test_preview_cloud_failure_is_chinese(client, local_app) -> None:
    use_fake(
        local_app,
        FakeCloud(create_error=CloudError("积分不足，请充值后再试", 402)),
    )
    response = client.post(
        "/characters/preview",
        json={
            "name_cn": "乔治",
            **profile(gender="male", personality="喜欢恐龙", appearance="绿色皮肤"),
            "origin_type": "original",
            "art_style": "modern",
        },
    )
    assert response.status_code == 402, response.text
    assert "角色预览生成失败" in response.json()["detail"]
    assert "积分不足" in response.json()["detail"]


def test_create_with_draft_avatar(client, local_app) -> None:
    draft = upload_temp_ref(client, "head.png", b"\x89PNG-avatar")
    response = client.post(
        "/characters",
        json={
            "id": "daddy",
            "name_cn": "猪爸爸",
            **profile(gender="male", age_group="middle_aged", personality="温和、爱讲笑话", appearance="穿蓝色衬衫"),
            "origin_type": "original",
            "art_style": "flat",
            "draft_image": draft,
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["avatar"] == "avatar.png"
    assert body["personality"] == "温和、爱讲笑话"
    assert body["appearance"] == "穿蓝色衬衫"
    assert body["species_name"] == "猪"
    assert body["origin_type"] == "original"
    assert body["art_style"] == "flat"

    character_dir = local_app.state.data_dir / "characters" / "daddy"
    assert (character_dir / "avatar.png").read_bytes() == b"\x89PNG-avatar"
    stored = json.loads((character_dir / "character.json").read_text(encoding="utf-8"))
    assert stored["avatar"] == "avatar.png"
    assert stored["personality"] == "温和、爱讲笑话"
    assert "traits" not in stored
    # 草稿保留，不因保存角色而删除。
    assert (local_app.state.data_dir / draft).is_file()


def test_update_replaces_avatar_and_keeps_old(client, local_app) -> None:
    first = upload_temp_ref(client, "one.png", b"\x89PNG-old")
    created = client.post(
        "/characters",
        json={
            "id": "mummy",
            "name_cn": "猪妈妈",
            **profile(personality="温柔、能干"),
            "origin_type": "original",
            "art_style": "3d",
            "draft_image": first,
        },
    )
    assert created.status_code == 201, created.text

    second = upload_temp_ref(client, "two.png", b"\x89PNG-new")
    response = client.put("/characters/mummy", json={"draft_image": second})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["avatar"] == "avatar.png"
    assert "avatar-old-" in body["avatar_note"]

    character_dir = local_app.state.data_dir / "characters" / "mummy"
    assert (character_dir / "avatar.png").read_bytes() == b"\x89PNG-new"
    olds = list(character_dir.glob("avatar-old-*.png"))
    assert len(olds) == 1
    assert olds[0].read_bytes() == b"\x89PNG-old"


def test_styles_falls_back_when_cloud_fails(client, local_app) -> None:
    use_fake(local_app, FakeCloud(styles_error=CloudError("云端不可达", 502)))
    response = client.get("/styles")
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()] == [
        "3d",
        "modern",
        "flat",
        "watercolor",
        "storybook",
        "ink",
        "comic",
        "clay",
        "oil",
    ]
    # 兜底画风也要带 prompt，云端不可达时仍能拼出画风提示词。
    assert all(item.get("prompt") for item in response.json())


def test_styles_prefers_cloud(client, local_app) -> None:
    use_fake(local_app, FakeCloud(styles=[{"id": "watercolor", "name": "水彩"}]))
    response = client.get("/styles")
    assert response.status_code == 200, response.text
    assert response.json() == [{"id": "watercolor", "name": "水彩"}]


def test_draft_path_traversal_rejected(client, local_app) -> None:
    response = client.post(
        "/characters",
        json={
            "id": "escape",
            "name_cn": "越界",
            **profile(),
            "origin_type": "original",
            "art_style": "3d",
            "draft_image": "../../escape.png",
        },
    )
    assert response.status_code == 400, response.text
    assert not (local_app.state.data_dir.parent / "escape.png").exists()

    use_fake(local_app, FakeCloud(assets={"001.png": b"x"}))
    preview = client.post(
        "/characters/preview",
        json={
            "name_cn": "越界",
            **profile(),
            "origin_type": "existing",
            "ref_image_path": "../escape.png",
        },
    )
    assert preview.status_code == 400, preview.text
