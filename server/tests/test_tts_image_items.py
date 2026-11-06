"""逐页语音 items 与图片 size 透传。"""

from __future__ import annotations

from helpers import grant, headers, register, wait_task

from app.providers.mock import silent_wav, white_png


class RecordingTtsProvider:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    def synthesize(self, text: str, voice_ref: str | None = None, references: list | None = None) -> bytes:
        self.calls.append((text, voice_ref))
        return silent_wav(1.0, 8000)


class RecordingImageProvider:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def edit(self, image: bytes, prompt: str, size: str = "1024x1024") -> bytes:
        self.calls.append((prompt, size))
        return white_png(64, 64)


def _auth(client) -> tuple[str, dict[str, str]]:
    created = register(client)
    assert grant(created["user"]["id"], 100) == 1100
    return created["token"], headers(created["token"])


def test_tts_items_named_by_page(client, monkeypatch):
    token, auth = _auth(client)
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider",
        lambda api_key=None, choice=None: RecordingTtsProvider(),
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {
                "items": [
                    {"number": 5, "text": "第五页"},
                    {"number": 12, "text": "第十二页"},
                    {"text": "缺省页码按顺序"},
                ]
            },
        },
    )
    assert response.status_code == 200, response.text
    task_id = response.json()["task_id"]
    finished = wait_task(client, token, task_id)
    assert finished["status"] == "done", finished
    assert [asset["name"] for asset in finished["result"]["assets"]] == [
        "005.wav",
        "012.wav",
        "003.wav",
    ]

    for name in ("005.wav", "012.wav", "003.wav"):
        audio = client.get(f"/api/v1/tasks/{task_id}/assets/{name}", headers=auth)
        assert audio.status_code == 200
        assert audio.headers["content-type"] == "audio/wav"
        assert audio.content.startswith(b"RIFF")


def test_tts_items_with_voice(client, monkeypatch):
    token, auth = _auth(client)
    provider = RecordingTtsProvider()
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider", lambda api_key=None, choice=None: provider
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {
                "voice_ref": "narrator",
                "items": [
                    {"number": 1, "text": "佩奇说你好", "voice": "peppa"},
                    {"number": 2, "text": "旁白文本"},
                    {"number": 3, "text": "乔治说再见", "voice": "george"},
                ],
            },
        },
    )
    assert response.status_code == 200, response.text
    finished = wait_task(client, token, response.json()["task_id"])
    assert finished["status"] == "done", finished
    # 并发合成后调用顺序不保证，按「文本 -> 音色」核对映射。
    assert dict(provider.calls) == {
        "佩奇说你好": "peppa",
        "旁白文本": "narrator",
        "乔治说再见": "george",
    }
    assert [asset["name"] for asset in finished["result"]["assets"]] == [
        "001.wav",
        "002.wav",
        "003.wav",
    ]


def test_tts_legacy_texts_still_works(client, monkeypatch):
    token, auth = _auth(client)
    provider = RecordingTtsProvider()
    monkeypatch.setattr(
        "app.tasks.queue.build_tts_provider", lambda api_key=None, choice=None: provider
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "tts",
            "payload": {"texts": ["你好", "再见"], "voice_ref": "legacy-voice"},
        },
    )
    assert response.status_code == 200, response.text
    finished = wait_task(client, token, response.json()["task_id"])
    assert finished["status"] == "done", finished
    # 语音并发执行，调用顺序不保证；按文本核对音色映射。
    assert dict(provider.calls) == {"你好": "legacy-voice", "再见": "legacy-voice"}
    assert [asset["name"] for asset in finished["result"]["assets"]] == [
        "001.wav",
        "002.wav",
    ]


def test_image_size_passthrough(client, monkeypatch):
    token, auth = _auth(client)
    provider = RecordingImageProvider()
    monkeypatch.setattr(
        "app.tasks.queue.build_image_provider", lambda api_key=None, choice=None: provider
    )

    response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "image",
            "payload": {
                "size": "512x512",
                "pages": [
                    {"number": 1, "prompt": "第一页"},
                    {"number": 2, "prompt": "第二页", "size": "768x768"},
                    {"number": 3, "prompt": "第三页"},
                ],
            },
        },
    )
    assert response.status_code == 200, response.text
    finished = wait_task(client, token, response.json()["task_id"])
    assert finished["status"] == "done", finished
    # 生图并发执行，顺序不保证；按提示词核对尺寸透传。
    assert dict(provider.calls) == {
        "第一页": "512x512",
        "第二页": "768x768",
        "第三页": "512x512",
    }
    assert [asset["name"] for asset in finished["result"]["assets"]] == [
        "001.png",
        "002.png",
        "003.png",
    ]

    provider.calls.clear()
    default_response = client.post(
        "/api/v1/tasks",
        headers=auth,
        json={
            "type": "image",
            "payload": {"pages": [{"number": 1, "prompt": "默认尺寸"}]},
        },
    )
    assert default_response.status_code == 200, default_response.text
    default_finished = wait_task(client, token, default_response.json()["task_id"])
    assert default_finished["status"] == "done", default_finished
    assert provider.calls == [("默认尺寸", "1024x1024")]
