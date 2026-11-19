"""本地文本模型：OpenAI 兼容 ``/v1/chat/completions``。"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .bookgen.base import ChatProvider, ProviderError

DEFAULT_TIMEOUT = 120.0
_DETAIL_LIMIT = 500


def _config(model_settings: Any) -> dict[str, Any]:
    """兼容 ModelSettingsStore 与测试用的普通配置对象。"""
    getter = getattr(model_settings, "chat_config", None)
    if callable(getter):
        return dict(getter())
    data = dict(model_settings or {})
    data.setdefault("api_key", "")
    return data


def chat_url(base_url: str) -> str:
    """拼 /v1/chat/completions；base_url 已带 /v1 时不重复拼接。"""
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ProviderError("尚未配置文本模型地址，请在「模型配置」中填写")
    if base.lower().endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"


def response_detail(response: httpx.Response) -> str:
    """提取上游错误信息：优先 ``error.message``，其次纯文本。"""
    detail = ""
    try:
        body = response.json()
    except (ValueError, TypeError):
        try:
            detail = response.text or ""
        except Exception:  # pragma: no cover - 响应体不可读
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


class LocalChatProvider(ChatProvider):
    """直接请求用户配置的文本模型，不经过 server / new-api。"""

    def __init__(self, model_settings: Any, *, client_factory: Any = None) -> None:
        self.settings = model_settings
        self._client_factory = client_factory or (
            lambda timeout: httpx.Client(timeout=httpx.Timeout(timeout))
        )

    def complete(self, messages: list[dict]) -> str:
        config = _config(self.settings)
        model = str(config.get("model") or "").strip()
        if not model:
            raise ProviderError("尚未配置文本模型，请在「模型配置」中填写")
        api_key = str(config.get("api_key") or "").strip()
        if not api_key:
            raise ProviderError("尚未配置文本模型密钥，请在「模型配置」中填写")
        url = chat_url(str(config.get("base_url") or ""))
        timeout = float(config.get("timeout") or DEFAULT_TIMEOUT)

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0.4,
        }
        try:
            with self._client_factory(timeout) as client:
                response = client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderError("文本模型请求超时，请稍后重试") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("无法连接文本模型服务，请检查地址与网络") from exc

        if response.status_code < 200 or response.status_code >= 300:
            detail = response_detail(response) or "上游未返回错误信息"
            raise ProviderError(
                f"文本模型服务返回错误（HTTP {response.status_code}）：{detail}"
            )

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("文本模型返回内容无法解析") from exc
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("文本模型返回了空内容")
        return content
