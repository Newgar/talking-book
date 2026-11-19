"""本地客户端：文本大纲/换页/提示词与画风字典。"""

from __future__ import annotations

import json

from standalone.local_client import LocalClient

OUTLINE_JSON = {
    "title_cn": "小熊的奇妙旅行",
    "title_en": "Bear's Amazing Journey",
    "cover": {
        "character_ids": ["peppa"],
        "visual_description": "佩奇和小熊在草地上合影",
        "image_prompt": "all characters standing together in a meadow",
    },
    "pages": [
        {
            "number": 1,
            "character_ids": ["peppa"],
            "word_cn": "苹果",
            "word_en": "Apple",
            "visual_description": "佩奇站在苹果旁边",
            "image_prompt": "Peppa standing next to an apple",
            "transcript_cn": "哇，这个苹果看起来好甜呀！",
        },
        {
            "number": 2,
            "character_ids": ["peppa"],
            "word_cn": "香蕉",
            "word_en": "Banana",
            "visual_description": "佩奇拿着香蕉",
            "image_prompt": "Peppa holding a banana",
            "transcript_cn": "我最喜欢吃香蕉啦！",
        },
        {
            "number": 3,
            "character_ids": ["peppa"],
            "word_cn": "西瓜",
            "word_en": "Watermelon",
            "visual_description": "佩奇坐在西瓜旁边",
            "image_prompt": "Peppa sitting next to a watermelon",
            "transcript_cn": "这个西瓜圆圆的真可爱！",
        },
    ],
}

PAGE_JSON = {
    "number": 1,
    "character_ids": ["peppa"],
    "word_cn": "苹果",
    "word_en": "Apple",
    "visual_description": "佩奇站在苹果旁边，开心地笑",
    "image_prompt": "Peppa standing next to a big apple",
    "transcript_cn": "哇，好大的苹果呀！",
}


class FakeChat:
    """默认返回大纲/页面 JSON；音色设计请求返回一段描述。"""

    VOICE_DESCRIPTION = "温柔的女声，语速稍慢，语气亲切，适合讲睡前故事。"

    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    def complete(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        system = str(messages[0].get("content") or "")
        if "音色设计师" in system:
            return self.VOICE_DESCRIPTION
        if "分页策划助手" in system:
            return json.dumps(OUTLINE_JSON, ensure_ascii=False)
        if "生图提示词助手" in system:
            return json.dumps({"image_prompt": "Peppa standing next to an apple"})
        if "画面描述助手" in system:
            return json.dumps(
                {
                    "visual_description": "佩奇在草地上和苹果互动，画面明亮。",
                    "image_prompt": "Peppa interacting from the side with an apple",
                },
                ensure_ascii=False,
            )
        return json.dumps(PAGE_JSON, ensure_ascii=False)


class FakeSettings:
    def chat_config(self) -> dict:
        return {
            "base_url": "https://api.example.com/v1",
            "model": "fake-chat",
            "timeout": 30,
            "api_key": "sk-fake",
        }

    def tts_config(self) -> dict:
        return {
            "provider": "bailian",
            "base_url": "wss://example.com/tts",
            "model": "qwen-audio-3.1-tts-flash",
            "voice": "Cherry",
            "timeout": 5,
            "api_key": "sk-fake",
        }


class FakeTts:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None, int | None]] = []

    def synthesize(self, text, voice_ref=None, references=None, *, seed=None):
        from standalone.bookgen.base import TtsResult

        self.calls.append((text, voice_ref, seed))
        return TtsResult(audio=b"RIFF-preview", duration_seconds=1.0)


def _client(chat: FakeChat) -> LocalClient:
    return LocalClient(FakeSettings(), chat_factory=lambda: chat)


def test_outline_fields():
    chat = FakeChat()
    client = _client(chat)

    result = client.outline(
        {
            "theme": "水果的一天",
            "page_count": 3,
            "characters": [{"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"}],
            "style": {"id": "3d", "name": "3D", "prompt": "3D cartoon"},
        }
    )

    for key in ("theme", "page_count", "characters", "title_cn", "title_en", "cover", "pages"):
        assert key in result
    assert result["title_cn"] == "小熊的奇妙旅行"
    assert len(result["pages"]) == 3
    assert result["pages"][0]["word_cn"] == "苹果"
    # 程序注入的画风与固定约束必须存在
    assert "PAGE SCENE:" in result["pages"][0]["image_prompt"]
    assert "FIXED CONSTRAINTS:" in result["pages"][0]["image_prompt"]
    assert "PAGE SCENE:" in result["cover"]["image_prompt"]
    assert chat.calls, "应当调用文本模型"


def test_page_content_mode():
    chat = FakeChat()
    result = _client(chat).page(
        {
            "mode": "content",
            "theme": "水果的一天",
            "page_number": 1,
            "page_count": 3,
            "characters": [{"id": "peppa", "name_cn": "佩奇"}],
            "style": {"id": "3d", "prompt": "3D cartoon"},
            "current": {"number": 1, "word_cn": "旧词"},
            "replacement": {"mode": "random"},
        }
    )

    assert result["mode"] == "content"
    page = result["page"]
    assert page["number"] == 1
    assert page["word_cn"] == "苹果"
    assert page["word_en"] == "Apple"
    assert page["character_ids"] == ["peppa"]
    assert "PAGE SCENE:" in page["image_prompt"]


def test_page_prompt_mode():
    result = _client(FakeChat()).page(
        {
            "mode": "prompt",
            "current": {"visual_description": "佩奇拿着苹果"},
            "characters": [{"id": "peppa", "name_cn": "佩奇"}],
            "style": {"id": "flat", "prompt": "flat 2D"},
        }
    )

    assert result["mode"] == "prompt"
    assert "PAGE SCENE:" in result["image_prompt"]
    assert "ART STYLE" in result["image_prompt"]


def test_page_visual_mode():
    result = _client(FakeChat()).page(
        {
            "mode": "visual",
            "theme": "水果的一天",
            "page_number": 2,
            "page_count": 3,
            "characters": [{"id": "peppa", "name_cn": "佩奇"}],
            "current": {"number": 2, "character_ids": ["peppa"]},
        }
    )

    assert result["mode"] == "visual"
    assert result["visual_description"]
    assert "PAGE SCENE:" in result["image_prompt"]


def test_styles_has_nine_builtin():
    styles = _client(FakeChat()).styles()
    ids = [item["id"] for item in styles]

    assert len(styles) == 9
    assert ids == [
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
    for item in styles:
        assert item["name"]
        assert item["prompt"]


def test_sync_voices_is_noop():
    assert _client(FakeChat()).sync_voices(["a", "b"]) == {"synced": 0}


def test_chat_url_normalization():
    import pytest

    from standalone.bookgen.base import ProviderError
    from standalone.chat import chat_url

    assert chat_url("https://api.example.com/v1/") == (
        "https://api.example.com/v1/chat/completions"
    )
    assert chat_url("https://api.example.com") == (
        "https://api.example.com/v1/chat/completions"
    )
    with pytest.raises(ProviderError):
        chat_url("")


def test_preview_voice_uses_reference_enrollment(monkeypatch, tmp_path):
    import base64

    from standalone import voices
    from standalone.local_client import LocalClient as ClientClass

    fake_tts = FakeTts()
    monkeypatch.setattr(ClientClass, "_tts", lambda self: fake_tts)
    monkeypatch.setattr(voices, "ensure_voice", lambda settings, data_dir, sample: "ref-voice")
    client = LocalClient(FakeSettings(), data_dir=tmp_path, chat_factory=lambda: FakeChat())

    result = client.preview_voice(
        {"character": {"name_cn": "佩奇"}, "ref_audio_b64": base64.b64encode(b"RIFF-ref").decode()}
    )

    assert result["voice_key"] == "ref-voice"
    assert result["voice_prompt"] == ""
    assert result["preview_text"] == voices.PREVIEW_TEXT
    assert fake_tts.calls[0][1] == "ref-voice"


def test_preview_voice_without_reference_designs_voice(monkeypatch, tmp_path):
    import base64

    from standalone import voices
    from standalone.local_client import LocalClient as ClientClass

    design_calls: list[tuple] = []

    def fake_design(settings, data_dir, voice_prompt, preview_text):
        design_calls.append((data_dir, voice_prompt, preview_text))
        return "design-voice", b"RIFF-design"

    def _no_tts(_self):
        raise AssertionError("音色设计直接返回试音，不应调用 TTS")

    monkeypatch.setattr(voices, "design_voice", fake_design)
    monkeypatch.setattr(ClientClass, "_tts", _no_tts)
    chat = FakeChat()
    client = ClientClass(FakeSettings(), data_dir=tmp_path, chat_factory=lambda: chat)

    result = client.preview_voice(
        {
            "character": {
                "name_cn": "佩奇",
                "species_type": "animal",
                "gender": "female",
                "age_group": "child",
                "personality": "活泼",
                "voice_style": "声音甜一点",
            }
        }
    )

    assert result["voice_key"] == "design-voice"
    assert result["voice_prompt"] == FakeChat.VOICE_DESCRIPTION
    assert result["preview_text"] == voices.PREVIEW_TEXT
    assert result["seed"] == 0
    assert base64.b64decode(result["preview_audio_b64"]) == b"RIFF-design"
    assert design_calls[0][0] == tmp_path
    assert design_calls[0][1] == FakeChat.VOICE_DESCRIPTION
    assert design_calls[0][2] == voices.PREVIEW_TEXT
    # 角色资料必须交给文本模型
    system = str(chat.calls[-1][0].get("content") or "")
    assert "音色设计师" in system
    assert "音色补充" in str(chat.calls[-1][1].get("content") or "")


def test_preview_voice_design_falls_back_when_chat_fails(monkeypatch, tmp_path):
    from standalone import voices

    class BrokenChat:
        def complete(self, messages):
            raise RuntimeError("模型不可用")

    captured: list[str] = []

    def fake_design(settings, data_dir, voice_prompt, preview_text):
        captured.append(voice_prompt)
        return "design-voice", b"RIFF-design"

    monkeypatch.setattr(voices, "design_voice", fake_design)
    client = LocalClient(
        FakeSettings(), data_dir=tmp_path, chat_factory=lambda: BrokenChat()
    )

    result = client.preview_voice({"character": {"name_cn": "佩奇"}})

    assert result["voice_key"] == "design-voice"
    assert captured == ["温柔自然的儿童绘本角色声音，吐字清晰，语速适中，语气亲切。"]


def test_reroll_voice_uses_seed(monkeypatch):
    import base64

    from standalone.local_client import LocalClient as ClientClass
    from standalone.voices import PREVIEW_TEXT

    fake_tts = FakeTts()
    monkeypatch.setattr(ClientClass, "_tts", lambda self: fake_tts)
    client = _client(FakeChat())

    result = client.reroll_voice("bv_1", 7)

    assert result["voice_key"] == "bv_1"
    assert result["seed"] == 7
    assert result["preview_text"] == PREVIEW_TEXT
    assert base64.b64decode(result["preview_audio_b64"]) == b"RIFF-preview"
    assert fake_tts.calls[0][2] == 7
    # 未复刻的音色回退到配置默认音色
    assert fake_tts.calls[0][1] == "Cherry"
