"""豆包 Seed-Audio 1.0 直连 provider。

上游：``POST {base}/api/v3/tts/create``
- 纯文本：只传 ``text_prompt``
- 参考音频：``references`` + 文本里的 ``@音频N``
- 已有音色：``references: [{"speaker": "S_xxx"}]``

计费依据是响应里的 ``original_duration``（倍速不影响），必须原样带回。
"""

from __future__ import annotations

import base64
import binascii
import os
import uuid
from typing import Any

import httpx

from ..config import settings
from .base import ProviderError, TtsProvider, TtsResult


def _post(
    url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
) -> tuple[int, dict[str, Any], dict[str, str]]:
    """发一次请求；测试会替换掉它，避免联网。"""
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, headers=headers, json=payload)
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    return response.status_code, body, dict(response.headers)


def _message(body: dict[str, Any], status: int) -> str:
    text = str(body.get("message") or "").strip()
    if text:
        return text
    return f"HTTP {status}"


class DoubaoAudioTtsProvider(TtsProvider):
    """Seed-Audio 直连。不占用音色槽位。"""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.api_key = (
            api_key
            if api_key is not None
            else (os.getenv("DOUBAO_API_KEY") or settings.doubao_api_key)
        ).strip()
        self.base_url = (base_url or settings.doubao_audio_base_url).rstrip("/")
        self.model = model or settings.doubao_audio_model
        self.timeout = float(timeout or settings.doubao_timeout_seconds)

    def synthesize(
        self,
        text: str,
        voice_ref: str | None = None,
        references: list[dict[str, Any]] | None = None,
    ) -> TtsResult:
        if not self.api_key:
            raise ProviderError("豆包语音未配置 API Key（DOUBAO_API_KEY）")
        prompt = (text or "").strip()
        if not prompt:
            raise ProviderError("语音文本不能为空")

        payload: dict[str, Any] = {
            "model": self.model,
            "text_prompt": prompt,
            "audio_config": {"format": "wav", "sample_rate": 24000},
        }
        if references:
            payload["references"] = references
        elif voice_ref:
            payload["references"] = [{"speaker": voice_ref}]

        headers = {
            "Content-Type": "application/json",
            "X-Api-Key": self.api_key,
            "X-Api-Request-Id": str(uuid.uuid4()),
        }
        status, body, _headers = _post(
            f"{self.base_url}/api/v3/tts/create", headers, payload, self.timeout
        )

        code = 0
        try:
            code = int(body.get("code") or 0)
        except (TypeError, ValueError):
            code = 0
        if status >= 400 or code != 0:
            raise ProviderError(f"语音生成失败：{_message(body, status)}")

        encoded = body.get("audio")
        if isinstance(encoded, str) and encoded.strip():
            try:
                audio = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ProviderError("语音服务返回的音频数据无效") from exc
        else:
            audio = self._download(body.get("url"))
        if not audio:
            raise ProviderError("语音服务未返回音频")

        try:
            seconds = float(body.get("original_duration") or 0)
        except (TypeError, ValueError):
            seconds = 0.0
        return TtsResult(audio=audio, duration_seconds=max(0.0, seconds))

    def _download(self, url: object) -> bytes:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return b""
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.get(url)
            response.raise_for_status()
            return response.content
        except httpx.HTTPError as exc:
            raise ProviderError("下载生成音频失败") from exc
