"""provider 工厂：默认 mock，生产环境切换 new-api。"""

from __future__ import annotations

from ..config import settings
from .base import ChatProvider, ImageProvider, ProviderError, TtsProvider
from .mock import MockChatProvider, MockImageProvider, MockTtsProvider


def build_chat_provider(api_key: str | None = None) -> ChatProvider:
    if settings.mock_providers:
        return MockChatProvider()
    from .newapi import NewApiChatProvider

    return NewApiChatProvider(api_key=api_key)


def build_image_provider(api_key: str | None = None) -> ImageProvider:
    if settings.mock_providers:
        return MockImageProvider()
    from .newapi import NewApiImageProvider

    return NewApiImageProvider(api_key=api_key)


def build_tts_provider(api_key: str | None = None) -> TtsProvider:
    if settings.mock_providers:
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
]
