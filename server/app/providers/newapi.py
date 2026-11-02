"""new-api 兼容出口（OpenAI 风格）。

模型密钥只从环境变量读取，代码和日志中不出现密钥。
"""

from __future__ import annotations

import base64

import httpx

from ..config import settings
from .base import ChatProvider, ImageProvider, ProviderError, TtsProvider


def _headers() -> dict[str, str]:
    key = settings.newapi_key.strip()
    if not key:
        raise ProviderError("云端模型服务未配置访问密钥")
    return {"Authorization": f"Bearer {key}"}


def _base_url() -> str:
    return settings.newapi_base_url.rstrip("/")


def _post(path: str, **kwargs) -> httpx.Response:
    url = f"{_base_url()}{path}"
    try:
        with httpx.Client(timeout=settings.newapi_timeout_seconds) as client:
            response = client.post(url, headers=_headers(), **kwargs)
    except httpx.TimeoutException as exc:
        raise ProviderError("云端模型服务超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("无法连接云端模型服务") from exc
    if response.status_code < 200 or response.status_code >= 300:
        raise ProviderError(f"云端模型服务返回错误（HTTP {response.status_code}）")
    return response


class NewApiChatProvider(ChatProvider):
    def complete(self, messages: list[dict]) -> str:
        response = _post(
            "/v1/chat/completions",
            json={
                "model": settings.newapi_chat_model,
                "messages": messages,
                "temperature": 0.4,
            },
        )
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("云端模型返回内容无法解析") from exc
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("云端模型返回了空内容")
        return content


class NewApiImageProvider(ImageProvider):
    def edit(self, image: bytes, prompt: str, size: str = "1024x1024") -> bytes:
        if image:
            response = _post(
                "/v1/images/edits",
                data={
                    "model": settings.newapi_image_model,
                    "prompt": prompt,
                    "size": size,
                },
                files={"image": ("input.png", image, "image/png")},
            )
        else:
            # 没有参考图时走文生图：部分渠道不接受 edits 的空白画布
            response = _post(
                "/v1/images/generations",
                json={
                    "model": settings.newapi_image_model,
                    "prompt": prompt,
                    "size": size,
                    "n": 1,
                },
            )
        return _decode_image(response)


def _decode_image(response: httpx.Response) -> bytes:
    try:
        item = response.json()["data"][0]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ProviderError("图片服务返回内容无法解析") from exc
    encoded = item.get("b64_json")
    if encoded:
        try:
            return base64.b64decode(encoded)
        except (ValueError, TypeError) as exc:
            raise ProviderError("图片服务返回的图片数据无效") from exc
    url = item.get("url")
    if url:
        try:
            with httpx.Client(timeout=settings.newapi_timeout_seconds) as client:
                downloaded = client.get(url)
            downloaded.raise_for_status()
            return downloaded.content
        except httpx.HTTPError as exc:
            raise ProviderError("下载生成图片失败") from exc
    raise ProviderError("图片服务未返回图片数据")


class NewApiTtsProvider(TtsProvider):
    def synthesize(self, text: str, voice_ref: str | None = None) -> bytes:
        response = _post(
            "/v1/audio/speech",
            json={
                "model": settings.newapi_tts_model,
                "input": text,
                "voice": voice_ref or "alloy",
                "response_format": "wav",
            },
        )
        if not response.content:
            raise ProviderError("语音服务返回了空音频")
        return response.content
