"""模型出口的最小契约：文本 provider、错误类型与语音结果。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class ProviderError(Exception):
    """上游模型调用失败（消息可直接展示给最终用户）。"""


@dataclass(frozen=True)
class TtsResult:
    """一次语音合成的结果：音频与上游用量（本阶段仅记录，不计费）。"""

    audio: bytes
    duration_seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    request_id: str | None = None


class ChatProvider(ABC):
    @abstractmethod
    def complete(self, messages: list[dict]) -> str:
        """返回助手回复文本。"""
