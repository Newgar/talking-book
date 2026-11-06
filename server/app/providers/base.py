"""模型出口抽象。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class ProviderError(Exception):
    """上游模型调用失败（消息可直接展示给最终用户）。"""


class VoiceGoneError(ProviderError):
    """上游音色已不存在，需要用本地样本重建。"""

    def __init__(self, message: str, voice_key: str) -> None:
        super().__init__(message)
        self.voice_key = voice_key


@dataclass(frozen=True)
class TtsResult:
    """一次语音合成的结果：音频 + 计费所需的原始时长与 token 用量。"""

    audio: bytes
    duration_seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    request_id: str | None = None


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
    def synthesize(
        self,
        text: str,
        voice_ref: str | None = None,
        references: list[dict] | None = None,
    ) -> TtsResult:
        """把文本合成语音，返回音频二进制与原始时长。

        时长用于按秒计费：上游（如 Seed-Audio）返回 ``original_duration`` 时
        必须原样带上；拿不到时返回 0，由调用方按文本估算。

        ``references`` 是厂商原生的参考音频列表，只有直连豆包的实现会用到，
        其它实现可以忽略。
        """
