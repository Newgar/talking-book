"""把 win_py 期望的 ``CloudClient`` 接口映射到本地模型与本地任务。

win_py 只区分「客户端」和「业务结果」，因此这里保持同样的方法名，
但内部直接调用本地文本 / 图片 / 语音 provider，不访问 server。
"""

from __future__ import annotations

import base64
import random
from pathlib import Path
from typing import Any

from . import paths  # noqa: F401  # 必须在导入 app.* 之前执行
from . import voices
from .bookgen.base import ProviderError
from .bookgen.character_profile import describe_for_voice
from .bookgen.outline import generate_outline
from .bookgen.page import (
    generate_image_prompt,
    generate_page,
    generate_visual_description,
)
from .chat import LocalChatProvider
from .tasks import LocalTasks

from app.errors import CloudError, ValidationError

#: 与 server ``db.seed_defaults`` 完全一致的内置画风。
LOCAL_STYLES: list[dict[str, str]] = [
    {
        "id": "3d",
        "name": "3D",
        "prompt": "3D cartoon character, soft shading, clean render",
    },
    {
        "id": "modern",
        "name": "现代",
        "prompt": "modern flat illustration, clean shapes, subtle gradients",
    },
    {
        "id": "flat",
        "name": "平面",
        "prompt": "flat 2D vector illustration, bold outlines, solid colors",
    },
    {
        "id": "watercolor",
        "name": "水彩",
        "prompt": "soft watercolor illustration, translucent washes, visible paper texture, gentle edges",
    },
    {
        "id": "storybook",
        "name": "手绘绘本",
        "prompt": "hand-drawn children's storybook illustration, warm palette, soft pencil and gouache texture",
    },
    {
        "id": "ink",
        "name": "国风",
        "prompt": "Chinese ink-wash illustration, elegant brush strokes, rice paper texture, muted traditional palette",
    },
    {
        "id": "comic",
        "name": "卡通描边",
        "prompt": "comic-style illustration, bold clean outlines, vibrant flat colors, dynamic shapes",
    },
    {
        "id": "clay",
        "name": "黏土",
        "prompt": "claymation style, soft clay texture, rounded handmade shapes, studio lighting",
    },
    {
        "id": "oil",
        "name": "油画",
        "prompt": "oil painting illustration, rich textured brush strokes, warm layered colors",
    },
]

MAX_SEED = 65535

VOICE_SYSTEM_PROMPT = (
    "你是儿童绘本的角色音色设计师。根据角色资料输出一段中文音色描述，"
    "覆盖性别、年龄、音调、语速、情感、特点、用途，不超过 120 字；"
    "只输出描述本身，不要解释，不要模仿具体人物。"
    "若资料里有「音色补充」，必须优先遵循。"
)
VOICE_FALLBACK_PROMPT = "温柔自然的儿童绘本角色声音，吐字清晰，语速适中，语气亲切。"
MAX_VOICE_PROMPT_CHARS = 120


def _wrap(action: str, exc: BaseException) -> CloudError:
    message = str(exc).strip() or "上游模型调用失败"
    if message.startswith(action):
        return CloudError(message, 502)
    return CloudError(f"{action}：{message}", 502)


class LocalClient:
    """本地实现；每次请求由 ``cloud_client_factory`` 新建一个实例。"""

    def __init__(
        self,
        model_settings: Any,
        *,
        tasks: LocalTasks | None = None,
        chat_factory: Any = None,
        data_dir: str | Path | None = None,
    ) -> None:
        self.settings = model_settings
        resolved = data_dir if data_dir is not None else getattr(tasks, "data_dir", None)
        self.data_dir = (
            Path(resolved) if resolved is not None else paths.default_data_dir()
        )
        self.tasks = (
            tasks
            if tasks is not None
            else LocalTasks(model_settings, data_dir=self.data_dir)
        )
        self._chat_factory = chat_factory or (lambda: LocalChatProvider(model_settings))

    # ------------------------------------------------------------------ 文本

    def _chat(self) -> Any:
        return self._chat_factory()

    def outline(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = payload if isinstance(payload, dict) else {}
        theme = str(data.get("theme") or "").strip()
        try:
            page_count = int(data.get("page_count") or 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError("页数必须是 3–30 的整数") from exc
        characters = data.get("characters")
        characters = [item for item in characters if isinstance(item, dict)] if isinstance(characters, list) else []
        style = data.get("style") if isinstance(data.get("style"), dict) else None

        try:
            return generate_outline(
                theme=theme,
                page_count=page_count,
                characters=characters,
                style=style,
                chat=self._chat(),
            )
        except ProviderError as exc:
            raise _wrap("大纲生成失败", exc) from exc
        except ValueError as exc:
            raise ValidationError(f"大纲生成失败：{exc}") from exc

    def page(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = payload if isinstance(payload, dict) else {}
        mode = str(data.get("mode") or "content").strip().lower()
        characters = data.get("characters")
        characters = [item for item in characters if isinstance(item, dict)] if isinstance(characters, list) else []
        style = data.get("style") if isinstance(data.get("style"), dict) else None
        chat = self._chat()

        try:
            if mode == "prompt":
                return {
                    "mode": "prompt",
                    "image_prompt": generate_image_prompt(
                        page=data.get("current") if isinstance(data.get("current"), dict) else {},
                        characters=characters,
                        style=style,
                        chat=chat,
                    ),
                }
            if mode == "visual":
                result = generate_visual_description(
                    theme=str(data.get("theme") or ""),
                    page_number=int(data.get("page_number") or 1),
                    page_count=int(data.get("page_count") or 1),
                    characters=characters,
                    style=style,
                    current=data.get("current") if isinstance(data.get("current"), dict) else None,
                    chat=chat,
                )
                return {
                    "mode": "visual",
                    "visual_description": result["visual_description"],
                    "image_prompt": result["image_prompt"],
                }
            if mode != "content":
                raise ValidationError(f"不支持的页面模式：{mode}")
            return {
                "mode": "content",
                "page": generate_page(
                    theme=str(data.get("theme") or ""),
                    page_number=int(data.get("page_number") or 1),
                    page_count=int(data.get("page_count") or 1),
                    characters=characters,
                    style=style,
                    current=data.get("current") if isinstance(data.get("current"), dict) else None,
                    replacement=data.get("replacement") if isinstance(data.get("replacement"), dict) else None,
                    chat=chat,
                    existing_words=data.get("existing_words")
                    if isinstance(data.get("existing_words"), list)
                    else None,
                ),
            }
        except ProviderError as exc:
            raise _wrap("页面生成失败", exc) from exc
        except ValueError as exc:
            raise ValidationError(f"页面生成失败：{exc}") from exc

    # ------------------------------------------------------------------ 任务

    def create_task(self, task_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return self.tasks.create_task(task_type, payload)
        except ProviderError as exc:
            raise CloudError(str(exc), 502) from exc

    def get_task(self, task_id: str) -> dict[str, Any]:
        return self.tasks.get_task(task_id)

    def get_asset(self, task_id: str, name: str) -> tuple[bytes, str]:
        return self.tasks.get_asset(task_id, name)

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        # 本地任务不单独维护取消状态，创建即执行；保留接口兼容 win_py。
        return {"ok": True, "task_id": task_id}

    # ------------------------------------------------------------------ 画风

    def styles(self) -> list[dict[str, str]]:
        return [dict(item) for item in LOCAL_STYLES]

    # ------------------------------------------------------------------ 音色

    def _tts(self) -> Any:
        from .tts import LocalTtsProvider

        return LocalTtsProvider(self.settings)

    def _default_voice(self) -> str:
        try:
            return str(self.settings.tts_config().get("voice") or "").strip()
        except Exception:  # noqa: BLE001 - 由 provider 抛出更具体的中文错误
            return ""

    def _voice_prompt(self, character: dict[str, Any]) -> str:
        """让文本模型把角色资料总结成音色描述；失败时用固定兜底。"""
        try:
            text = self._chat().complete(
                [
                    {"role": "system", "content": VOICE_SYSTEM_PROMPT},
                    {"role": "user", "content": describe_for_voice(character)},
                ]
            )
        except Exception:  # noqa: BLE001 - 模型不可用不能阻断建音色
            return VOICE_FALLBACK_PROMPT
        cleaned = " ".join(str(text or "").split())
        return cleaned[:MAX_VOICE_PROMPT_CHARS] or VOICE_FALLBACK_PROMPT

    def _preview(
        self, text: str, voice: str | None = None, seed: int | None = None
    ) -> bytes:
        try:
            result = self._tts().synthesize(text, voice or None, seed=seed)
        except ProviderError as exc:
            raise _wrap("试音合成失败", exc) from exc
        if not result.audio:
            raise CloudError("试音合成没有返回音频", 502)
        return result.audio

    def preview_voice(self, payload: dict[str, Any]) -> dict[str, Any]:
        """试音：有参考音频先复刻音色；没有则按角色资料设计音色。"""
        body = payload if isinstance(payload, dict) else {}
        raw = body.get("ref_audio_b64")
        if raw:
            try:
                sample = voices.decode_sample(str(raw))
                voice = voices.ensure_voice(self.settings, self.data_dir, sample)
            except ProviderError as exc:
                raise _wrap("音色复刻失败", exc) from exc
            seed = random.randint(0, MAX_SEED)
            audio = self._preview(voices.PREVIEW_TEXT, voice, seed)
            return {
                "voice_key": voice,
                "voice_prompt": "",
                "preview_text": voices.PREVIEW_TEXT,
                "preview_audio_b64": base64.b64encode(audio).decode("ascii"),
                "seed": seed,
            }

        character = body.get("character") if isinstance(body.get("character"), dict) else {}
        prompt = self._voice_prompt(character)
        try:
            voice, audio = voices.design_voice(
                self.settings, self.data_dir, prompt, voices.PREVIEW_TEXT
            )
        except ProviderError as exc:
            raise _wrap("音色设计失败", exc) from exc
        return {
            "voice_key": voice,
            "voice_prompt": prompt,
            "preview_text": voices.PREVIEW_TEXT,
            "preview_audio_b64": base64.b64encode(audio).decode("ascii"),
            "seed": 0,
        }

    def reroll_voice(self, voice_key: str, seed: int | None = None) -> dict[str, Any]:
        """同音色重抽试音；未复刻的音色回退到配置默认音色。"""
        chosen = int(seed) if seed is not None else 0
        chosen = max(0, min(MAX_SEED, chosen))
        key = str(voice_key or "").strip()
        voice = key if voices.is_known(self.data_dir, key) else self._default_voice()
        audio = self._preview(voices.PREVIEW_TEXT, voice, chosen)
        return {
            "voice_key": key or voice or "default",
            "voice_prompt": "",
            "preview_text": voices.PREVIEW_TEXT,
            "preview_audio_b64": base64.b64encode(audio).decode("ascii"),
            "seed": chosen,
        }

    def sync_voices(self, voice_keys: list[str]) -> dict[str, int]:
        # 本阶段没有云端音色绑定；返回 0 表示无需同步。
        return {"synced": 0}

    def close(self) -> None:
        """任务由共享的 LocalTasks 持有，客户端关闭不清理后台任务。"""
