"""provider 工厂：默认 mock，生产环境切换 new-api。"""

from __future__ import annotations

import os

from ..config import settings
from .base import ChatProvider, ImageProvider, ProviderError, TtsProvider
from .mock import MockChatProvider, MockImageProvider, MockTtsProvider


def build_chat_provider(
    api_key: str | None = None, model: str = ""
) -> ChatProvider:
    if settings.mock_providers:
        return MockChatProvider()
    from .newapi import NewApiChatProvider

    return NewApiChatProvider(api_key=api_key, model=model)


def build_image_provider(
    api_key: str | None = None, model: str = ""
) -> ImageProvider:
    if settings.mock_providers:
        return MockImageProvider()
    from .newapi import NewApiImageProvider

    return NewApiImageProvider(api_key=api_key, model=model)


def tts_choice(payload: dict | None = None) -> str:
    """语音出口选择：请求载荷 > 环境变量 > mock 开关。"""
    choice = ""
    if isinstance(payload, dict):
        choice = str(payload.get("provider") or "").strip().lower()
    if not choice:
        choice = (os.getenv("TTS_PROVIDER") or "").strip().lower()
    if not choice:
        choice = "mock" if settings.mock_providers else "newapi"
    return choice


def build_tts_provider(
    api_key: str | None = None, choice: str | None = None
) -> TtsProvider:
    """语音出口：``TTS_PROVIDER=mock|newapi|doubao|bailian``。

    未显式传入 ``choice`` 时按环境变量与 mock 开关决定。
    """
    resolved = (choice or tts_choice()).strip().lower()
    if resolved == "bailian":
        from .bailian_tts import BailianTtsProvider

        return BailianTtsProvider()
    if resolved == "doubao":
        from .doubao_audio import DoubaoAudioTtsProvider

        return DoubaoAudioTtsProvider()
    if resolved == "mock":
        return MockTtsProvider()
    from .newapi import NewApiTtsProvider

    return NewApiTtsProvider(api_key=api_key)


__all__ = [
    "ChatProvider",
    "ImageProvider",
    "TtsProvider",
    "ProviderError",
    "build_chat_provider",
    "build_image_provider",
    "build_tts_provider",
    "tts_choice",
]
