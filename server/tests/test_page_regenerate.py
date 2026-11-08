"""单页内容重写与生图提示词重写。"""

from __future__ import annotations

import json

from app.character_profile import character_digest
from app.providers.base import ChatProvider, ProviderError
from app.orchestrator.page import generate_image_prompt
from helpers import (
    INITIAL_POINTS,
    balance_of,
    grant,
    headers,
    ledger_rows,
    register,
)

import app.routers.books as books_router

PEPPA = {
    "id": "peppa",
    "name_cn": "佩奇",
    "name_en": "Peppa",
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "female",
    "age_group": "child",
    "appearance": "穿红色连衣裙",
}
GEORGE = {
    "id": "george",
    "name_cn": "乔治",
    "name_en": "George",
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "male",
    "age_group": "child",
    "appearance": "穿蓝色上衣",
}
CHARACTERS = [PEPPA, GEORGE]
STYLE = {
    "id": "watercolor",
    "name": "清新水彩",
    "prompt": "soft watercolor illustration, translucent washes",
}


class FakeChat(ChatProvider):
    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply
        self.messages: list[dict] | None = None

    def complete(self, messages: list[dict]) -> str:
        self.messages = messages
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def _mock_chat(monkeypatch, reply: str | Exception) -> FakeChat:
    fake = FakeChat(reply)
    monkeypatch.setattr(books_router, "build_chat_provider", lambda **_kw: fake)
    return fake


def _page_request(**overrides) -> dict:
    payload = {
        "mode": "content",
        "theme": "消防站的一天",
        "page_number": 2,
        "page_count": 4,
        "characters": CHARACTERS,
        "style": STYLE,
        "current": {
            "word_cn": "大象",
            "word_en": "Elephant",
            "visual_description": "佩奇在草地上给大象浇水。",
        },
        "replacement": {"mode": "specified", "word_cn": "消防车"},
    }
    payload.update(overrides)
    return payload


def _content_reply(**overrides) -> str:
    page = {
        "number": 2,
        "word_cn": "消防车",
        "word_en": "Fire truck",
        "character_ids": ["peppa", "george", "unknown"],
        "visual_description": "佩奇和乔治围着红色的消防车，乔治伸手想摸水管。",
        "image_prompt": (
            "Peppa and George stand beside a big red fire truck, "
            "George reaching for the hose while Peppa laughs"
        ),
        "transcript_cn": "佩奇发现了消防车，乔治踮起脚想去摸水管，两个人笑成一团！",
        "transcript_en": "Peppa found a fire truck.",
    }
    page.update(overrides)
    return json.dumps(page, ensure_ascii=False)


def test_content_specified_page_rewrites_word_and_prompt(client, monkeypatch):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    fake = _mock_chat(
        monkeypatch, _content_reply(word_cn="公交车", word_en="")
    )
    response = client.post(
        "/api/v1/books/page",
        headers=auth,
        json=_page_request(
            replacement={
                "mode": "specified",
                "word_cn": "消防车",
                "word_en": "Fire truck",
            }
        ),
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["mode"] == "content"
    page = body["page"]
    assert page["number"] == 2
    assert page["word_cn"] == "消防车"
    assert page["word_en"] == "Fire truck"
    assert page["character_ids"] == ["peppa", "george"]
    assert "transcript_en" not in page
    assert set(page) == {
        "number",
        "character_ids",
        "word_cn",
        "word_en",
        "visual_description",
        "image_prompt",
        "transcript_cn",
    }

    prompt = page["image_prompt"]
    assert "PAGE SCENE:" in prompt
    assert "ART STYLE / 画风:" in prompt
    assert STYLE["prompt"] in prompt
    assert "FIXED CONSTRAINTS:" in prompt
    assert character_digest(PEPPA) in prompt
    assert character_digest(GEORGE) in prompt
    assert "transcript_en" not in prompt

    # 用户消息里带上了页码、角色与换页条件。
    request = json.loads(fake.messages[-1]["content"])
    assert request["theme"] == "消防站的一天"
    assert request["page_number"] == 2
    assert request["replacement"]["mode"] == "specified"

    # 预扣和结算都落在账本上，返回的余额与账本一致。
    assert body["charged_points"] > 0
    assert body["balance"] == INITIAL_POINTS + 100 - body["charged_points"]
    assert balance_of(client, created["token"]) == body["balance"]
    kinds = [row.kind for row in ledger_rows(user_id)]
    assert kinds == ["adjust", "reserve", "settle"]


def test_content_random_page_differs_from_current(client, monkeypatch):
    created = register(client)
    assert grant(created["user"]["id"], 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    _mock_chat(
        monkeypatch,
        _content_reply(
            word_cn="大象",
            word_en="Elephant",
            transcript_cn="佩奇围着大象转圈，大象用鼻子给她喷了一点水！",
        ),
    )
    response = client.post(
        "/api/v1/books/page",
        headers=auth,
        json=_page_request(replacement={"mode": "random"}),
    )
    assert response.status_code == 200, response.text
    page = response.json()["page"]
    assert page["word_cn"]
    assert page["word_cn"] != "大象"
    assert page["word_en"]


def test_content_page_sends_existing_words_to_model(client, monkeypatch):
    created = register(client)
    assert grant(created["user"]["id"], 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    fake = _mock_chat(monkeypatch, _content_reply())
    response = client.post(
        "/api/v1/books/page",
        headers=auth,
        json=_page_request(existing_words=["小汽车", "消防车"]),
    )
    assert response.status_code == 200, response.text

    system_prompt = fake.messages[0]["content"]
    assert "existing_words" in system_prompt
    assert "不得出现在" in system_prompt

    request = json.loads(fake.messages[-1]["content"])
    assert request["existing_words"] == ["小汽车", "消防车"]


def test_content_random_page_rejects_word_used_by_other_pages(client, monkeypatch):
    created = register(client)
    assert grant(created["user"]["id"], 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    existing_words = ["小汽车", "消防车"]
    _mock_chat(
        monkeypatch,
        _content_reply(word_cn="消防车", word_en="Fire truck"),
    )
    response = client.post(
        "/api/v1/books/page",
        headers=auth,
        json=_page_request(
            replacement={"mode": "random"},
            existing_words=existing_words,
        ),
    )
    assert response.status_code == 200, response.text
    page = response.json()["page"]
    assert page["word_cn"] not in existing_words
    assert page["word_cn"] != "大象"
    assert page["word_en"]


def test_content_random_page_keeps_fresh_word(client, monkeypatch):
    created = register(client)
    assert grant(created["user"]["id"], 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    _mock_chat(
        monkeypatch,
        _content_reply(word_cn="消防云梯", word_en="Fire ladder"),
    )
    response = client.post(
        "/api/v1/books/page",
        headers=auth,
        json=_page_request(
            replacement={"mode": "random"},
            existing_words=["小汽车", "消防车"],
        ),
    )
    assert response.status_code == 200, response.text
    page = response.json()["page"]
    assert page["word_cn"] == "消防云梯"
    assert page["word_en"] == "Fire ladder"


def test_content_random_page_rejects_current_word(client, monkeypatch):
    created = register(client)
    assert grant(created["user"]["id"], 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    _mock_chat(
        monkeypatch,
        _content_reply(word_cn="大象", word_en="Elephant"),
    )
    response = client.post(
        "/api/v1/books/page",
        headers=auth,
        json=_page_request(
            replacement={"mode": "random"},
            existing_words=["小汽车", "消防车"],
        ),
    )
    assert response.status_code == 200, response.text
    page = response.json()["page"]
    assert page["word_cn"] != "大象"
    assert page["word_cn"] not in ["小汽车", "消防车"]
    assert page["word_en"]


def test_content_specified_page_allows_word_used_by_other_pages(client, monkeypatch):
    created = register(client)
    assert grant(created["user"]["id"], 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    _mock_chat(monkeypatch, _content_reply(word_cn="公交车", word_en="Bus"))
    response = client.post(
        "/api/v1/books/page",
        headers=auth,
        json=_page_request(
            replacement={"mode": "specified", "word_cn": "消防车"},
            existing_words=["小汽车", "消防车"],
        ),
    )
    assert response.status_code == 200, response.text
    page = response.json()["page"]
    assert page["word_cn"] == "消防车"


def test_prompt_mode_injects_style_characters_and_keeps_page(client, monkeypatch):
    created = register(client)
    assert grant(created["user"]["id"], 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    current = {
        "number": 2,
        "word_cn": "公交车",
        "word_en": "Bus",
        "visual_description": "佩奇和乔治在车站等一辆红色公交车。",
    }
    _mock_chat(
        monkeypatch,
        json.dumps(
            {
                "image_prompt": (
                    "Peppa and George wait at a bus stop while a red bus "
                    "pulls up, Peppa waving at the driver"
                )
            },
            ensure_ascii=False,
        ),
    )
    response = client.post(
        "/api/v1/books/page",
        headers=auth,
        json={
            "mode": "prompt",
            "characters": CHARACTERS,
            "style": STYLE,
            "current": current,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "prompt"
    assert "page" not in body
    prompt = body["image_prompt"]
    assert STYLE["prompt"] in prompt
    assert character_digest(PEPPA) in prompt
    assert character_digest(GEORGE) in prompt
    assert "FIXED CONSTRAINTS:" in prompt
    assert body["charged_points"] > 0
    assert body["balance"] == INITIAL_POINTS + 100 - body["charged_points"]

    # 纯函数也不会改动传入的 page。
    snapshot = dict(current)
    generate_image_prompt(
        current,
        CHARACTERS,
        STYLE,
        FakeChat('{"image_prompt": "Peppa waves at a red bus"}'),
    )
    assert current == snapshot


def _visual_request(**overrides) -> dict:
    payload = {
        "mode": "visual",
        "theme": "动物园的一天",
        "page_number": 2,
        "page_count": 4,
        "characters": CHARACTERS,
        "style": STYLE,
        "current": {
            "number": 2,
            "character_ids": ["george"],
            "word_cn": "大象",
            "word_en": "Elephant",
            "visual_description": "佩奇在草地上给大象浇水。",
            "image_prompt": "Peppa waters an elephant",
            "transcript_cn": "佩奇说：好大的大象！",
        },
    }
    payload.update(overrides)
    return payload


def _visual_reply(**overrides) -> str:
    data = {
        "visual_description": "新的画面描述",
        "image_prompt": "a new scene",
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


def test_visual_mode_rewrites_description_and_injects_prompt(client, monkeypatch):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    fake = _mock_chat(monkeypatch, _visual_reply())
    response = client.post("/api/v1/books/page", headers=auth, json=_visual_request())
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["mode"] == "visual"
    assert body["visual_description"] == "新的画面描述"
    assert "page" not in body

    prompt = body["image_prompt"]
    assert "ART STYLE / 画风:" in prompt
    assert STYLE["prompt"] in prompt
    assert "PAGE SCENE:" in prompt
    assert "a new scene" in prompt
    assert "CHARACTER CONSISTENCY:" in prompt
    assert character_digest(GEORGE) in prompt
    assert character_digest(PEPPA) not in prompt
    assert "FIXED CONSTRAINTS:" in prompt

    # 只重写画面描述与提示词，不返回核心单词或台词。
    assert "word_cn" not in body
    assert "transcript_cn" not in body

    # 计费仍走文本生成：预扣 + 结算。
    assert body["charged_points"] > 0
    assert body["balance"] == INITIAL_POINTS + 100 - body["charged_points"]
    assert balance_of(client, created["token"]) == body["balance"]
    kinds = [row.kind for row in ledger_rows(user_id)]
    assert kinds == ["adjust", "reserve", "settle"]

    assert fake.messages is not None


def test_visual_mode_sends_theme_characters_style_and_current(client, monkeypatch):
    created = register(client)
    assert grant(created["user"]["id"], 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    fake = _mock_chat(monkeypatch, _visual_reply())
    response = client.post("/api/v1/books/page", headers=auth, json=_visual_request())
    assert response.status_code == 200, response.text

    system_prompt = fake.messages[0]["content"]
    assert "visual_description" in system_prompt
    assert "image_prompt" in system_prompt

    request = json.loads(fake.messages[-1]["content"])
    assert request["theme"] == "动物园的一天"
    assert request["page_number"] == 2
    assert request["page_count"] == 4
    assert request["current"]["visual_description"] == "佩奇在草地上给大象浇水。"
    assert request["current"]["character_ids"] == ["george"]
    assert request["characters"][0]["id"] == "peppa"
    assert request["style"]["prompt"] == STYLE["prompt"]


def test_visual_mode_empty_description_fails_and_refunds(client, monkeypatch):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    _mock_chat(monkeypatch, _visual_reply(visual_description=""))
    response = client.post("/api/v1/books/page", headers=auth, json=_visual_request())
    assert response.status_code == 502, response.text
    assert "失败" in response.json()["detail"]
    assert "画面描述" in response.json()["detail"]
    assert balance_of(client, created["token"]) == INITIAL_POINTS + 100
    kinds = [row.kind for row in ledger_rows(user_id)]
    assert kinds == ["adjust", "reserve", "refund"]


def test_page_failure_refunds_reserved(client, monkeypatch):
    created = register(client)
    user_id = created["user"]["id"]
    assert grant(user_id, 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    _mock_chat(monkeypatch, ProviderError("上游超时"))
    response = client.post("/api/v1/books/page", headers=auth, json=_page_request())
    assert response.status_code == 502, response.text
    assert "失败" in response.json()["detail"]
    assert balance_of(client, created["token"]) == INITIAL_POINTS + 100
    kinds = [row.kind for row in ledger_rows(user_id)]
    assert kinds == ["adjust", "reserve", "refund"]


def test_prompt_rebuild_supports_multiple_characters(client):
    created = register(client)
    assert grant(created["user"]["id"], 100) == INITIAL_POINTS + 100
    auth = headers(created["token"])

    response = client.post(
        "/api/v1/books/prompt",
        headers=auth,
        json={
            "page": {
                "word_cn": "公交车",
                "word_en": "Bus",
                "visual_description": "佩奇和乔治一起坐上红色公交车。",
            },
            "style": STYLE,
            "characters": CHARACTERS,
        },
    )
    assert response.status_code == 200, response.text
    prompt = response.json()["image_prompt"]
    assert STYLE["prompt"] in prompt
    assert character_digest(PEPPA) in prompt
    assert character_digest(GEORGE) in prompt
    assert "FIXED CONSTRAINTS:" in prompt
    assert "佩奇和乔治一起坐上红色公交车。" in prompt
    # 纯拼装接口不调用模型，也不扣费。
    assert balance_of(client, created["token"]) == INITIAL_POINTS + 100
