"""确定性 mock provider：测试与离线开发完全不联网。"""

from __future__ import annotations

import json
import struct
import zlib

from .base import ChatProvider, ImageProvider, TtsProvider, TtsResult

_ANIMALS: list[tuple[str, str]] = [
    ("大象", "Elephant"),
    ("长颈鹿", "Giraffe"),
    ("狮子", "Lion"),
    ("斑马", "Zebra"),
    ("猴子", "Monkey"),
    ("河马", "Hippo"),
    ("犀牛", "Rhinoceros"),
    ("袋鼠", "Kangaroo"),
    ("企鹅", "Penguin"),
    ("海豚", "Dolphin"),
    ("鹦鹉", "Parrot"),
    ("乌龟", "Turtle"),
    ("鳄鱼", "Crocodile"),
    ("孔雀", "Peacock"),
    ("熊猫", "Panda"),
    ("老虎", "Tiger"),
    ("兔子", "Rabbit"),
    ("狐狸", "Fox"),
    ("松鼠", "Squirrel"),
    ("刺猬", "Hedgehog"),
    ("猫头鹰", "Owl"),
    ("火烈鸟", "Flamingo"),
    ("骆驼", "Camel"),
    ("绵羊", "Sheep"),
    ("奶牛", "Cow"),
    ("小马", "Pony"),
    ("鸭子", "Duck"),
    ("青蛙", "Frog"),
    ("蝴蝶", "Butterfly"),
    ("蜜蜂", "Bee"),
]


def white_png(width: int = 64, height: int = 64) -> bytes:
    """生成纯白 PNG，不依赖 Pillow。"""
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def silent_wav(seconds: float = 1.0, sample_rate: int = 8000) -> bytes:
    """1 秒 16bit 单声道静音 WAV。"""
    frames = int(seconds * sample_rate)
    data = b"\x00\x00" * frames
    byte_rate = sample_rate * 2
    header = (
        b"RIFF"
        + struct.pack("<I", 36 + len(data))
        + b"WAVE"
        + b"fmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, byte_rate, 2, 16)
        + b"data"
        + struct.pack("<I", len(data))
    )
    return header + data


class MockChatProvider(ChatProvider):
    def complete(self, messages: list[dict]) -> str:
        request: dict = {}
        for message in reversed(messages):
            if message.get("role") != "user":
                continue
            try:
                request = json.loads(message.get("content", "{}"))
                break
            except (json.JSONDecodeError, TypeError):
                continue
        page_count = int(request.get("page_count") or 4)
        page_count = max(3, min(30, page_count))
        theme = str(request.get("theme") or "动物园的一天")
        characters = request.get("characters") or [
            {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"}
        ]

        pages = []
        for index in range(page_count):
            word_cn, word_en = _ANIMALS[index % len(_ANIMALS)]
            character = characters[index % len(characters)]
            number = index + 1
            name_cn = character.get("name_cn") or character.get("id") or "佩奇"
            name_en = character.get("name_en") or character.get("id") or "Peppa"
            pages.append(
                {
                    "number": number,
                    "character_ids": [character["id"]],
                    "word_cn": word_cn,
                    "word_en": word_en,
                    "visual_description": (
                        f"{name_cn}在{theme}里遇到了{word_cn}，"
                        f"他们一起做了第{number}个有趣的动作。"
                    ),
                    "image_prompt": (
                        f"{name_en} meets a {word_en} in a cheerful scene, "
                        f"{name_en} smiling and playing with the {word_en}"
                    ),
                    "transcript_cn": (
                        f"哇，好大的{word_cn}！我可以摸一摸它吗？"
                    ),
                    "image": "",
                    "audio": "",
                    "status": {
                        "script": "done",
                        "image": "pending",
                        "audio": "pending",
                    },
                }
            )
        cover_characters = characters[:4]
        cover_names_cn = "、".join(
            str(character.get("name_cn") or character.get("id") or "角色")
            for character in cover_characters
        ) or "角色"
        cover_names_en = ", ".join(
            str(character.get("name_en") or character.get("id") or "the characters")
            for character in cover_characters
        ) or "the characters"
        cover = {
            "character_ids": [
                str(character.get("id") or "") for character in cover_characters
            ],
            "visual_description": (
                f"《{theme}》封面：{cover_names_cn}在{theme}的背景里开心合影。"
            ),
            "image_prompt": (
                f"{cover_names_en} standing together in a bright cheerful scene, "
                "warm group composition for a picture book cover"
            ),
        }
        return json.dumps(
            {
                "title_cn": theme[:10] or "我的绘本",
                "title_en": "A Cheerful Day",
                "cover": cover,
                "pages": pages,
            },
            ensure_ascii=False,
        )


class MockImageProvider(ImageProvider):
    def edit(self, image: bytes, prompt: str, size: str = "1024x1024") -> bytes:
        return white_png(64, 64)


class MockTtsProvider(TtsProvider):
    def synthesize(
        self, text: str, voice_ref: str | None = None, references: list[dict] | None = None
    ) -> TtsResult:
        # 中文朗读约 4.5 字/秒；mock 用它给出可预期的计费时长。
        seconds = max(1.0, len(text.strip()) / 4.5)
        return TtsResult(
            audio=silent_wav(round(seconds, 2), 8000),
            duration_seconds=round(seconds, 3),
        )
