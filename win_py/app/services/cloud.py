"""云端 API 客户端（httpx）。

本地只持 JWT；云端不可达时抛 `CloudError`，信息统一转成中文。
导出流程完全不依赖本模块，保证离线仍能出 docx。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from ..errors import CloudError
from .store import atomic_write_json, read_json

SESSION_FILE = "session.json"


def read_session(data_dir: Path) -> dict[str, Any]:
    path = Path(data_dir) / SESSION_FILE
    if not path.is_file():
        return {}
    try:
        data = read_json(path)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def write_session(data_dir: Path, data: dict[str, Any]) -> Path:
    path = Path(data_dir) / SESSION_FILE
    atomic_write_json(path, data)
    return path


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except (json.JSONDecodeError, ValueError):
        return (response.text or "").strip()[:300]
    if isinstance(body, dict):
        value = body.get("detail") or body.get("message") or body.get("error")
        if isinstance(value, list):
            return "；".join(str(item) for item in value)
        if value:
            return str(value)
    return json.dumps(body, ensure_ascii=False)[:300]


def _status_message(response: httpx.Response) -> CloudError:
    code = response.status_code
    detail = _detail(response)
    if code == 401:
        return CloudError("云端凭证已失效，请刷新账号后重试", 401)
    if code == 402:
        return CloudError("积分不足，请充值后再试", 402)
    if code == 403:
        return CloudError("当前账号没有权限执行该操作", 403)
    if code == 404:
        return CloudError("云端资源不存在或已被清理", 404)
    if code == 409:
        return CloudError("该账号已在其他设备登录，请联系管理员解绑", 409)
    if code == 422:
        return CloudError(f"云端参数校验失败：{detail or '请求内容不合法'}", 400)
    if code == 429:
        return CloudError("云端请求过于频繁，请稍后再试", 429)
    if 500 <= code <= 599:
        return CloudError(f"云端服务异常（HTTP {code}）：{detail or '请稍后重试'}", 502)
    return CloudError(f"云端请求失败（HTTP {code}）：{detail or '未知错误'}", 502)


class CloudClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000/api/v1",
        token: str | None = None,
        timeout: float = 120.0,
        data_dir: str | Path | None = None,
    ) -> None:
        self.base_url = (base_url or "").strip().rstrip("/") + "/"
        if not (self.base_url.startswith("http://") or self.base_url.startswith("https://")):
            raise CloudError("云地址必须以 http:// 或 https:// 开头", 400)
        self.token = token or ""
        self.timeout = timeout
        # 设置 data_dir 后，每次请求都从 session.json 读取最新 token，避免
        # 手动刷新账号后旧客户端仍带着过期凭证。
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout),
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "CloudClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _current_token(self) -> str:
        if self.data_dir is not None:
            try:
                session_token = read_session(self.data_dir).get("token")
            except Exception:  # noqa: BLE001 - 读取失败时退回构造时传入的 token
                session_token = None
            if session_token:
                return str(session_token)
        return self.token

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        token = self._current_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._client.request(
                method,
                path.lstrip("/"),
                headers=self._headers(),
                **kwargs,
            )
        except (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout):
            raise CloudError("云端请求超时，请检查网络后重试", 504) from None
        except httpx.ConnectError:
            raise CloudError("云端不可达，请检查网络或确认云端服务已启动", 502) from None
        except httpx.RequestError as exc:
            raise CloudError(f"云端请求失败：{exc}", 502) from None
        if response.status_code >= 400:
            raise _status_message(response)
        return response

    def _json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        response = self._request(method, path, **kwargs)
        if response.status_code == 204 or not response.content:
            return {}
        try:
            body = response.json()
        except (json.JSONDecodeError, ValueError):
            raise CloudError("云端返回了无法解析的数据", 502) from None
        return body if isinstance(body, dict) else {"data": body}

    # ------------------------------------------------------------------ 接口

    def device_register(self, device_id: str, label: str | None = None) -> dict[str, Any]:
        """按硬件码开户/取回 token；服务端保证幂等。"""
        payload: dict[str, Any] = {"device_id": device_id}
        if label:
            payload["label"] = label
        return self._json("POST", "device/register", json=payload)

    def device_token(self, device_id: str | None = None) -> dict[str, Any]:
        payload = {"device_id": device_id} if device_id else {}
        return self._json("POST", "device/token", json=payload)

    def userinfo(self) -> dict[str, Any]:
        return self._json("GET", "userinfo")

    def usage(self, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return self._json(
            "GET",
            "usage",
            params={"limit": int(limit), "offset": int(offset)},
        )

    def wallet_ledger(self, limit: int = 50) -> dict[str, Any]:
        return self._json("GET", "wallet/ledger", params={"limit": int(limit)})

    def outline(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._json("POST", "books/outline", json=payload)

    def prompt(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._json("POST", "books/prompt", json=payload)

    def page(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._json("POST", "books/page", json=payload)

    def styles(self) -> list[dict[str, str]]:
        """云端画风字典：兼容 `{styles: [...]}` 与直接返回数组两种形式。"""
        data = self._json("GET", "styles")
        raw: Any = None
        if isinstance(data, dict):
            raw = data.get("styles") or data.get("data") or data.get("items")
            if raw is None and "id" in data:
                raw = [data]
        elif isinstance(data, list):
            raw = data
        items: list[dict[str, str]] = []
        for entry in raw or []:
            if isinstance(entry, dict):
                style_id = entry.get("id") or entry.get("style_id") or entry.get("key")
                if not style_id:
                    continue
                name = entry.get("name") or entry.get("label") or style_id
                item: dict[str, str] = {"id": str(style_id), "name": str(name)}
                for key in ("prompt", "description"):
                    value = entry.get(key)
                    if value:
                        item[key] = str(value)
                items.append(item)
            elif isinstance(entry, str) and entry.strip():
                items.append({"id": entry.strip(), "name": entry.strip()})
        return items

    def create_task(self, task_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._json("POST", "tasks", json={"type": task_type, "payload": payload})

    def preview_voice(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._json("POST", "voices/preview", json=payload)

    def reroll_voice(self, voice_key: str, seed: int | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {} if seed is None else {"seed": int(seed)}
        return self._json(
            "POST", f"voices/{quote(voice_key, safe='')}/preview", json=body
        )

    def sync_voices(self, voice_keys: list[str]) -> dict[str, Any]:
        return self._json(
            "POST", "voices/sync", json={"voice_keys": [str(key) for key in voice_keys]}
        )

    def image_task(self, pages: list[dict[str, Any]]) -> dict[str, Any]:
        """构造 image 任务；pages 可带 ref_image_b64 作为参考图。"""
        return self.create_task("image", {"pages": pages})

    def get_task(self, task_id: str) -> dict[str, Any]:
        return self._json("GET", f"tasks/{quote(task_id, safe='')}")

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        return self._json("POST", f"tasks/{quote(task_id, safe='')}/cancel")

    def get_asset(self, task_id: str, name: str) -> tuple[bytes, str]:
        path = f"tasks/{quote(task_id, safe='')}/assets/{quote(name, safe='')}"
        response = self._request("GET", path)
        media_type = response.headers.get("content-type", "application/octet-stream")
        return response.content, media_type
