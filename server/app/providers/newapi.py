"""new-api 兼容出口（OpenAI 风格）。

每个用户优先使用自己的 new-api 令牌（``api_key``），未传时回退服务端密钥。
模型密钥只从数据库/环境变量读取，代码和日志中不出现密钥。
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from contextvars import ContextVar
from typing import Any

import httpx

from ..config import settings
from .base import ChatProvider, ImageProvider, ProviderError, TtsProvider, TtsResult

logger = logging.getLogger("diandushu.newapi")

#: 错误详情最多保留的字符数，避免把整段上游响应写进异常和日志。
_DETAIL_LIMIT = 500

#: 当前任务收集到的上游调用快照，供结算阶段按 request_id 查真实用量。
_usage_sink: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "newapi_usage_sink", default=None
)


def start_usage_collection() -> list[dict[str, Any]]:
    sink: list[dict[str, Any]] = []
    _usage_sink.set(sink)
    return sink


def current_usage_collection() -> list[dict[str, Any]]:
    return list(_usage_sink.get() or [])


def _record_call(
    response: httpx.Response,
    *,
    modality: str,
    model: str,
    qty: float,
    payload: dict | None = None,
    facts: dict[str, Any] | None = None,
) -> None:
    sink = _usage_sink.get()
    if sink is None:
        return
    headers = getattr(response, "headers", None) or {}
    request_id = None
    for name in (
        "x-oneapi-request-id",
        "x-request-id",
        "request-id",
    ):
        value = headers.get(name) if hasattr(headers, "get") else None
        if value:
            request_id = str(value)
            break
    if request_id is None and isinstance(payload, dict):
        value = payload.get("id")
        if isinstance(value, str) and value:
            request_id = value
    prompt_tokens = 0
    completion_tokens = 0
    cache_tokens = 0
    if isinstance(payload, dict) and isinstance(payload.get("usage"), dict):
        usage = payload["usage"]
        try:
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            completion_tokens = int(usage.get("completion_tokens") or 0)
        except (TypeError, ValueError):
            prompt_tokens = completion_tokens = 0
        details = usage.get("prompt_tokens_details")
        if isinstance(details, dict):
            try:
                cache_tokens = max(0, int(details.get("cached_tokens") or 0))
            except (TypeError, ValueError):
                cache_tokens = 0
    sink.append(
        {
            "modality": modality,
            "model": model,
            "qty": float(qty),
            "request_id": request_id,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cache_tokens": cache_tokens,
            "facts": dict(facts or {}),
        }
    )


def _headers(api_key: str | None = None) -> dict[str, str]:
    key = (api_key or "").strip() or settings.newapi_key.strip()
    if not key:
        raise ProviderError("云端模型服务未配置访问密钥")
    return {"Authorization": f"Bearer {key}"}


def _base_url() -> str:
    value = (os.getenv("NEWAPI_BASE_URL") or "").strip() or settings.newapi_base_url
    return (value or "").strip().rstrip("/")


def _request_id(response: httpx.Response) -> str | None:
    headers = getattr(response, "headers", None) or {}
    for name in (
        "x-oneapi-request-id",
        "x-request-id",
        "request-id",
    ):
        value = headers.get(name) if hasattr(headers, "get") else None
        if value:
            return str(value)
    return None


def _response_detail(response: httpx.Response) -> str:
    """尽力提取上游错误详情：优先 JSON 里的错误字段，其次原始文本。"""
    detail = ""
    try:
        body = response.json()
    except (ValueError, TypeError):
        try:
            detail = response.text or ""
        except Exception:  # pragma: no cover - 极端情况下响应体不可读
            detail = ""
    else:
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict) and isinstance(error.get("message"), str):
                detail = error["message"]
            elif isinstance(error, str):
                detail = error
            elif isinstance(body.get("message"), str):
                detail = body["message"]
            elif isinstance(body.get("detail"), str):
                detail = body["detail"]
        if not detail:
            try:
                detail = json.dumps(body, ensure_ascii=False)
            except (TypeError, ValueError):
                detail = str(body)
    detail = re.sub(r"\s+", " ", str(detail)).strip()
    return detail[:_DETAIL_LIMIT]


def _post(path: str, *, api_key: str | None = None, **kwargs) -> httpx.Response:
    base = _base_url()
    if not base:
        raise ProviderError("未配置 new-api 地址，请在后台「系统设置」中填写")
    url = f"{base}{path}"
    headers = _headers(api_key)
    try:
        with httpx.Client(timeout=settings.newapi_timeout_seconds) as client:
            response = client.post(url, headers=headers, **kwargs)
    except httpx.TimeoutException as exc:
        raise ProviderError("云端模型服务超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        raise ProviderError("无法连接云端模型服务") from exc
    if response.status_code < 200 or response.status_code >= 300:
        status = response.status_code
        detail = _response_detail(response) or "上游未返回错误信息"
        logger.warning("new-api %s 返回 HTTP %s: %s", path, status, detail)
        message = f"云端模型服务返回错误（HTTP {status}）：{detail}"
        request_id = _request_id(response)
        if request_id:
            message += f"（request_id={request_id}）"
        raise ProviderError(message)
    return response


def _log_chat_input(model: str, messages: list[dict]) -> None:
    """把发出的文本提示词原样写进日志，便于排查大纲/换页效果。"""
    try:
        body = json.dumps(messages, ensure_ascii=False)
    except (TypeError, ValueError):
        body = repr(messages)
    logger.info("文本请求 model=%s prompt=%s", model, body)


class NewApiChatProvider(ChatProvider):
    def __init__(self, api_key: str | None = None, model: str = "") -> None:
        self.api_key = api_key
        self.model = (model or "").strip()

    def _ensure_model(self) -> None:
        if not self.model:
            raise ProviderError("尚未配置文本模型，请在后台「系统设置」中填写")

    def complete(self, messages: list[dict]) -> str:
        self._ensure_model()
        _log_chat_input(self.model, messages)
        response = _post(
            "/v1/chat/completions",
            api_key=self.api_key,
            json={
                "model": self.model,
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
        usage = payload.get("usage") if isinstance(payload, dict) else None
        qty = 1.0
        if isinstance(usage, dict):
            qty = max(
                1.0,
                float(usage.get("prompt_tokens") or 0)
                + float(usage.get("completion_tokens") or 0),
            )
        _record_call(
            response,
            modality="text",
            model=self.model,
            qty=qty,
            payload=payload,
        )
        return content


_IMAGE_SIZE_RE = re.compile(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$")


def _image_usage_facts(
    image: bytes, size: str, *, input_images: int | None = None
) -> dict[str, int]:
    """把图片尺寸与参考图数量转成结算用的用量事实。

    解析失败按 1K 处理；宽高取最大值与 1536 比较，避免 16:9 等比例误判。
    ``input_images`` 用于多图编辑显式传入参考图张数。
    """
    facts: dict[str, int] = {
        "image_count": 1,
        "images_up_to_1_5k": 1,
        "images_above_1_5k": 0,
        "input_images": (
            int(input_images) if input_images is not None else (1 if image else 0)
        ),
        "layer_decomposition": 0,
    }
    match = _IMAGE_SIZE_RE.match(str(size or ""))
    if match:
        longest = max(int(match.group(1)), int(match.group(2)))
        if longest > 1536:
            facts["images_up_to_1_5k"] = 0
            facts["images_above_1_5k"] = 1
    return facts


class NewApiImageProvider(ImageProvider):
    def __init__(self, api_key: str | None = None, model: str = "") -> None:
        self.api_key = api_key
        self.model = (model or "").strip()

    def _ensure_model(self) -> None:
        if not self.model:
            raise ProviderError("尚未配置图片模型，请在后台「系统设置」中填写")

    def edit(self, image: bytes, prompt: str, size: str = "1024x1024") -> bytes:
        self._ensure_model()
        if image:
            response = _post(
                "/v1/images/edits",
                api_key=self.api_key,
                data={
                    "model": self.model,
                    "prompt": prompt,
                    "size": size,
                },
                files={"image": ("input.png", image, "image/png")},
            )
        else:
            # 没有参考图时走文生图：部分渠道不接受 edits 的空白画布
            response = _post(
                "/v1/images/generations",
                api_key=self.api_key,
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "size": size,
                    "n": 1,
                },
            )
        data = _decode_image(response)
        _record_call(
            response,
            modality="image",
            model=self.model,
            qty=1.0,
            facts=_image_usage_facts(image, size),
        )
        return data

    def edit_many(
        self,
        images: list[bytes],
        prompt: str,
        size: str = "1024x1024",
    ) -> bytes:
        """把多张角色参考图一起传给上游（豆包 / Seedream 等多图渠道）。"""
        self._ensure_model()
        if not images:
            raise ProviderError("多图编辑缺少参考图")
        files = [
            ("image", (f"{index:03d}.png", image, "image/png"))
            for index, image in enumerate(images, start=1)
        ]
        response = _post(
            "/v1/images/edits",
            api_key=self.api_key,
            data={
                "model": self.model,
                "prompt": prompt,
                "size": size,
            },
            files=files,
        )
        data = _decode_image(response)
        _record_call(
            response,
            modality="image",
            model=self.model,
            qty=1.0,
            facts=_image_usage_facts(
                b"", size, input_images=len(images)
            ),
        )
        return data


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
    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key

    def synthesize(
        self, text: str, voice_ref: str | None = None, references: list[dict] | None = None
    ) -> TtsResult:
        response = _post(
            "/v1/audio/speech",
            api_key=self.api_key,
            json={
                "model": settings.newapi_tts_model,
                "input": text,
                "voice": voice_ref or "alloy",
                "response_format": "wav",
            },
        )
        if not response.content:
            raise ProviderError("语音服务返回了空音频")
        _record_call(
            response,
            modality="tts",
            model=settings.newapi_tts_model,
            qty=float(len(text)),
        )
        # OpenAI 兼容接口不返回时长，按中文朗读速度估算，真实实现（Seed-Audio）
        # 会用上游的 original_duration 覆盖。
        seconds = max(0.5, len(text.strip()) / 4.5)
        return TtsResult(audio=response.content, duration_seconds=round(seconds, 3))
