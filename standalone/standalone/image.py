"""本地图片模型：复用 server 的 new-api 图片逻辑，改为读取本地配置。

有参考图走 ``/v1/images/edits``，没有参考图走 ``/v1/images/generations``；
本阶段不记录计费，只保证图片二进制可用。
"""

from __future__ import annotations

import base64
import re
from typing import Any

import httpx

from .bookgen.base import ProviderError
from .chat import response_detail

DEFAULT_SIZE = "1024x1024"
DEFAULT_TIMEOUT = 120.0

_IMAGE_SIZE_RE = re.compile(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$")


def _config(model_settings: Any) -> dict[str, Any]:
    getter = getattr(model_settings, "image_config", None)
    if callable(getter):
        return dict(getter())
    data = dict(model_settings or {})
    data.setdefault("api_key", "")
    return data


def _images_url(base_url: str, path: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ProviderError("尚未配置图片模型地址，请在「模型配置」中填写")
    if base.lower().endswith("/v1"):
        return f"{base}{path}"
    return f"{base}/v1{path}"


def _decode_image(response: httpx.Response, timeout: float) -> bytes:
    try:
        item = response.json()["data"][0]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ProviderError("图片服务返回内容无法解析") from exc

    encoded = item.get("b64_json") if isinstance(item, dict) else None
    if encoded:
        try:
            return base64.b64decode(encoded)
        except (ValueError, TypeError) as exc:
            raise ProviderError("图片服务返回的图片数据无效") from exc

    url = item.get("url") if isinstance(item, dict) else None
    if url:
        try:
            with httpx.Client(timeout=httpx.Timeout(timeout)) as client:
                downloaded = client.get(str(url))
            downloaded.raise_for_status()
            return downloaded.content
        except httpx.HTTPError as exc:
            raise ProviderError("下载生成图片失败") from exc
    raise ProviderError("图片服务未返回图片数据")


class LocalImageProvider:
    """用户配置的图片模型；``model`` 供任务层判断是否支持多图直传。"""

    def __init__(self, model_settings: Any, *, client_factory: Any = None) -> None:
        self.settings = model_settings
        config = _config(model_settings)
        self.model = str(config.get("model") or "").strip()
        self._client_factory = client_factory or (
            lambda timeout: httpx.Client(timeout=httpx.Timeout(timeout))
        )

    def _prepare(self) -> dict[str, Any]:
        config = _config(self.settings)
        model = str(config.get("model") or "").strip()
        if not model:
            raise ProviderError("尚未配置图片模型，请在「模型配置」中填写")
        api_key = str(config.get("api_key") or "").strip()
        if not api_key:
            raise ProviderError("尚未配置图片模型密钥，请在「模型配置」中填写")
        config["model"] = model
        config["api_key"] = api_key
        config["timeout"] = float(config.get("timeout") or DEFAULT_TIMEOUT)
        return config

    def _post(self, url: str, *, config: dict[str, Any], **kwargs: Any) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {config['api_key']}",
            "Accept": "application/json",
        }
        try:
            with self._client_factory(config["timeout"]) as client:
                response = client.post(url, headers=headers, **kwargs)
        except httpx.TimeoutException as exc:
            raise ProviderError("图片模型请求超时，请稍后重试") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("无法连接图片模型服务，请检查地址与网络") from exc
        if response.status_code < 200 or response.status_code >= 300:
            detail = response_detail(response) or "上游未返回错误信息"
            raise ProviderError(
                f"图片模型服务返回错误（HTTP {response.status_code}）：{detail}"
            )
        return response

    def edit(self, image: bytes, prompt: str, size: str = DEFAULT_SIZE) -> bytes:
        config = self._prepare()
        if image:
            response = self._post(
                _images_url(config.get("base_url", ""), "/images/edits"),
                config=config,
                data={
                    "model": config["model"],
                    "prompt": prompt,
                    "size": size or DEFAULT_SIZE,
                },
                files={"image": ("input.png", image, "image/png")},
            )
        else:
            # 没有参考图时走文生图：部分渠道不接受 edits 的空白画布。
            response = self._post(
                _images_url(config.get("base_url", ""), "/images/generations"),
                config=config,
                json={
                    "model": config["model"],
                    "prompt": prompt,
                    "size": size or DEFAULT_SIZE,
                    "n": 1,
                },
            )
        return _decode_image(response, config["timeout"])

    def edit_many(
        self,
        images: list[bytes],
        prompt: str,
        size: str = DEFAULT_SIZE,
    ) -> bytes:
        """把多张角色参考图一起传给上游（豆包 / Seedream 等多图渠道）。"""
        if not images:
            raise ProviderError("多图编辑缺少参考图")
        config = self._prepare()
        files = [
            ("image", (f"{index:03d}.png", image, "image/png"))
            for index, image in enumerate(images, start=1)
        ]
        response = self._post(
            _images_url(config.get("base_url", ""), "/images/edits"),
            config=config,
            data={
                "model": config["model"],
                "prompt": prompt,
                "size": size or DEFAULT_SIZE,
            },
            files=files,
        )
        return _decode_image(response, config["timeout"])
