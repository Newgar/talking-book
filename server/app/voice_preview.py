"""角色音色预览：文本模型 → 音色设计/复刻 → 试音。"""

from __future__ import annotations

import random
from typing import Any

from sqlalchemy.orm import Session

from .character_profile import describe_for_voice, normalize_profile
from .models import utcnow
from .providers import bailian_voices
from .providers.base import ProviderError
from .providers.bailian_tts import wav_duration

#: 标准试音文本。15–200 字，满足百炼声音设计的 preview_text 限制。
PREVIEW_TEXT = "你好，很高兴认识你。希望我的声音，能陪你读完这个温暖的故事。"

SYSTEM_PROMPT = (
    "你是儿童绘本的角色音色设计师。根据角色资料输出一段中文音色描述，"
    "覆盖性别、年龄、音调、语速、情感、特点、用途，不超过 120 字；"
    "只输出描述本身，不要解释，不要模仿具体人物。"
    "若资料里有「音色补充」，必须优先遵循。"
)

FALLBACK_PROMPT = "温柔自然的儿童绘本角色声音，吐字清晰，语速适中，语气亲切。"

MAX_PROMPT_CHARS = 500
MAX_SEED = 65535


def build_voice_prompt(chat: Any, character: dict[str, Any]) -> str:
    """让文本模型把角色资料总结成音色描述；失败时用固定兜底。"""
    user = describe_for_voice(character)
    try:
        text = chat.complete(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user},
            ]
        )
    except Exception:  # noqa: BLE001 - 模型不可用不能阻断建音色
        return FALLBACK_PROMPT
    cleaned = " ".join(str(text or "").split())
    return cleaned[:MAX_PROMPT_CHARS] or FALLBACK_PROMPT


def tts_provider() -> Any:
    from .providers.bailian_tts import BailianTtsProvider

    return BailianTtsProvider()


def generate(
    db: Session,
    user_id: int,
    character: dict[str, Any],
    ref_audio: bytes | None = None,
    chat: Any = None,
) -> dict[str, Any]:
    """生成音色与试音音频。

    - 有参考音频：复刻后合成标准试音文本。
    - 无参考音频：文本模型生成描述，声音设计一次返回试音。
    """
    profile = normalize_profile(character)
    if ref_audio:
        row, created = bailian_voices.ensure_voice(db, user_id, ref_audio)
        if not row.voice_id:
            raise ProviderError("音色尚未就绪，请稍后重试")
        seed = random.randint(0, MAX_SEED)
        result = tts_provider().synthesize(PREVIEW_TEXT, row.voice_id, seed=seed)
        row.last_used_at = utcnow()
        db.commit()
        return {
            "row": row,
            "voice_key": f"bv_{row.id}",
            "voice_prompt": None,
            "audio": result.audio,
            "seed": seed,
            "seconds": result.duration_seconds,
            "created": created,
            "input_tokens": int(result.input_tokens or 0),
            "output_tokens": int(result.output_tokens or 0),
            "chat_prompt_tokens": 0,
            "chat_completion_tokens": 0,
        }

    prompt = (
        build_voice_prompt(chat, character)
        if chat is not None
        else FALLBACK_PROMPT
    )
    row, audio = bailian_voices.design_voice(db, user_id, prompt, PREVIEW_TEXT)
    return {
        "row": row,
        "voice_key": f"bv_{row.id}",
        "voice_prompt": row.voice_prompt,
        "audio": audio,
        "seed": None,
        "seconds": wav_duration(audio),
        "created": True,
        "input_tokens": 0,
        "output_tokens": 0,
        "chat_prompt_tokens": max(
            1, (len(SYSTEM_PROMPT) + len(describe_for_voice(character))) // 2
        ),
        "chat_completion_tokens": max(1, len(prompt) // 2),
    }


def reroll(
    db: Session,
    user_id: int,
    voice_key: str,
    tts: Any = None,
    seed: int | None = None,
) -> dict[str, Any]:
    """同音色重新合成标准试音文本。"""
    upstream = bailian_voices.resolve_voice_id(db, user_id, voice_key)
    chosen = int(seed) if seed is not None else random.randint(0, MAX_SEED)
    chosen = max(0, min(MAX_SEED, chosen))
    provider = tts if tts is not None else tts_provider()
    result = provider.synthesize(PREVIEW_TEXT, upstream, seed=chosen)
    row = bailian_voices.find_voice(db, user_id, voice_key)
    if row is not None:
        row.last_used_at = utcnow()
        db.commit()
    return {
        "voice_key": voice_key,
        "preview_audio": result.audio,
        "seed": chosen,
        "seconds": result.duration_seconds,
        "input_tokens": int(result.input_tokens or 0),
        "output_tokens": int(result.output_tokens or 0),
    }
