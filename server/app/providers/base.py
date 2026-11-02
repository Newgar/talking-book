"""模型出口抽象。"""

from __future__ import annotations

from abc import ABC, abstractmethod


class ProviderError(Exception):
    """上游模型调用失败（消息可直接展示给最终用户）。"""


class ChatProvider(ABC):
    @abstractmethod
    def complete(self, messages: list[dict]) -> str:
        """返回助手回复文本。"""


class ImageProvider(ABC):
    @abstractmethod
    def edit(self, image: bytes, prompt: str, size: str = "1024x1024") -> bytes:
        """按提示词生成/编辑图片，返回图片二进制。"""


class TtsProvider(ABC):
    @abstractmethod
    def synthesize(self, text: str, voice_ref: str | None = None) -> bytes:
        """把文本合成语音，返回音频二进制。"""
