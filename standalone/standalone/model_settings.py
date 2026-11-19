"""本地模型配置：``data/model_settings.json`` + Windows DPAPI 加密 key。

设计要点：

* 只有本机单用户使用，不需要账号与积分；
* ``api_key`` 一律用 DPAPI（当前 Windows 登录用户）加密后再 base64 落盘；
* 对外只返回 ``has_key``，日志与响应里不出现明文；
* 非 Windows 或 DPAPI 调用失败时给出中文错误。
"""

from __future__ import annotations

import base64
import copy
import ctypes
import json
import os
import re
from ctypes import wintypes
from pathlib import Path
from typing import Any

SETTINGS_FILE = "model_settings.json"

DEFAULT_CHAT = {"base_url": "", "model": "", "timeout": 120}
DEFAULT_IMAGE = {"base_url": "", "model": "", "size": "1024x1024", "timeout": 120}
DEFAULT_TTS = {
    "provider": "bailian",
    "base_url": "",
    "model": "qwen-audio-3.1-tts-flash",
    "voice": "",
    "timeout": 120,
}
DEFAULT_CONCURRENCY = 4
MAX_CONCURRENCY = 16

_KIND_FIELDS = {
    "chat": ("base_url", "model", "timeout", "api_key"),
    "image": ("base_url", "model", "size", "timeout", "api_key"),
    "tts": ("provider", "base_url", "model", "voice", "timeout", "api_key"),
}
_KIND_DEFAULTS = {
    "chat": DEFAULT_CHAT,
    "image": DEFAULT_IMAGE,
    "tts": DEFAULT_TTS,
}
#: 这些值表示「保持原 key 不变」。
_KEY_PLACEHOLDERS = {"", "****", "******"}

_SIZE_RE = re.compile(r"^\s*(\d{2,5})\s*[xX×]\s*(\d{2,5})\s*$")

_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class ModelSettingsError(Exception):
    """模型配置读写 / 加解密失败（消息可直接展示给用户）。"""


# --------------------------------------------------------------------------- DPAPI


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi(protect: bool, data: bytes) -> bytes:
    """调用 CryptProtectData / CryptUnprotectData。"""
    if os.name != "nt":
        raise ModelSettingsError("当前系统不支持 Windows DPAPI，无法安全保存模型密钥")
    try:
        crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    except (AttributeError, OSError) as exc:  # pragma: no cover - 非 Windows
        raise ModelSettingsError("无法加载 Windows DPAPI，模型密钥无法保存") from exc

    buffer = ctypes.create_string_buffer(data, len(data))
    blob_in = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DataBlob()

    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    function.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    function.restype = wintypes.BOOL

    description = "standalone-model-settings" if protect else None
    ok = function(
        ctypes.byref(blob_in),
        description,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        code = int(kernel32.GetLastError())
        action = "加密" if protect else "解密"
        raise ModelSettingsError(f"模型密钥{action}失败（DPAPI 错误码 {code}）")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def encrypt_secret(text: str) -> str:
    """把明文 key 加密成可落盘的 base64 字符串。"""
    encrypted = _dpapi(True, str(text).encode("utf-8"))
    return base64.b64encode(encrypted).decode("ascii")


def decrypt_secret(token: str) -> str:
    """解密 base64 存储的 DPAPI 数据。"""
    try:
        raw = base64.b64decode(str(token), validate=True)
    except (ValueError, TypeError) as exc:
        raise ModelSettingsError("模型密钥存储格式不正确，请重新填写") from exc
    if not raw:
        raise ModelSettingsError("模型密钥存储为空，请重新填写")
    return _dpapi(False, raw).decode("utf-8")


# --------------------------------------------------------------------------- 工具


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _number(value: Any, default: int, *, minimum: int, maximum: int, label: str) -> int:
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ModelSettingsError(f"{label}必须是整数") from exc
    if not minimum <= number <= maximum:
        raise ModelSettingsError(f"{label}必须在 {minimum}–{maximum} 之间")
    return number


def _safe_int(value: Any, default: int) -> int:
    """读取旧配置时容错：非法值回退默认，不让 GET 直接 500。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ModelSettingsError("模型配置文件损坏，请删除后重新填写") from exc
    return data if isinstance(data, dict) else {}


class ModelSettingsStore:
    """读写 ``model_settings.json``；api_key 加解密只发生在本机。"""

    def __init__(self, data_dir: str | Path) -> None:
        self.root = Path(data_dir).resolve()
        self.path = self.root / SETTINGS_FILE

    # -------------------------------------------------------------- 底层读写

    def _raw(self) -> dict[str, Any]:
        return _read_json(self.path)

    def _write(self, data: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, self.path)

    def _merged(self, kind: str) -> dict[str, Any]:
        raw = self._raw().get(kind)
        raw = raw if isinstance(raw, dict) else {}
        result = copy.deepcopy(_KIND_DEFAULTS[kind])
        for field in _KIND_FIELDS[kind]:
            if field == "api_key":
                continue
            if field in raw and raw[field] is not None:
                result[field] = raw[field]
        return result

    def _encrypted_key(self, kind: str) -> str:
        raw = self._raw().get(kind)
        raw = raw if isinstance(raw, dict) else {}
        return _text(raw.get("api_key_enc"))

    def secret(self, kind: str) -> str:
        """读取并解密指定模型的 api_key；未配置返回空字符串。"""
        token = self._encrypted_key(kind)
        return decrypt_secret(token) if token else ""

    # -------------------------------------------------------------- 对外视图

    def public(self) -> dict[str, Any]:
        """GET /model-settings 的返回结构：key 只暴露 has_key。"""
        chat = self._merged("chat")
        image = self._merged("image")
        tts = self._merged("tts")
        return {
            "chat": {
                "base_url": _text(chat.get("base_url")),
                "model": _text(chat.get("model")),
                "timeout": _safe_int(chat.get("timeout"), 120),
                "has_key": bool(self._encrypted_key("chat")),
            },
            "image": {
                "base_url": _text(image.get("base_url")),
                "model": _text(image.get("model")),
                "size": _text(image.get("size")) or "1024x1024",
                "timeout": _safe_int(image.get("timeout"), 120),
                "has_key": bool(self._encrypted_key("image")),
            },
            "tts": {
                "provider": _text(tts.get("provider")) or "bailian",
                "base_url": _text(tts.get("base_url")),
                "model": _text(tts.get("model")) or DEFAULT_TTS["model"],
                "voice": _text(tts.get("voice")),
                "has_key": bool(self._encrypted_key("tts")),
            },
            "concurrency": self.concurrency(),
        }

    def concurrency(self) -> int:
        raw = self._raw().get("concurrency")
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return DEFAULT_CONCURRENCY
        return value if 1 <= value <= MAX_CONCURRENCY else DEFAULT_CONCURRENCY

    # -------------------------------------------------------------- 模型配置

    def chat_config(self) -> dict[str, Any]:
        config = self._merged("chat")
        config["api_key"] = self.secret("chat")
        return config

    def image_config(self) -> dict[str, Any]:
        config = self._merged("image")
        config["api_key"] = self.secret("image")
        return config

    def tts_config(self) -> dict[str, Any]:
        config = self._merged("tts")
        config["api_key"] = self.secret("tts")
        return config

    # -------------------------------------------------------------- 更新

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        """合并更新；``api_key`` 为空字符串 / ``****`` 表示保持原 key。"""
        if not isinstance(patch, dict):
            raise ModelSettingsError("模型设置必须是 JSON 对象")
        unknown = sorted(set(patch) - {"chat", "image", "tts", "concurrency"})
        if unknown:
            raise ModelSettingsError(f"不支持的模型设置项：{', '.join(unknown)}")

        data = self._raw()
        # GET 返回里带 has_key；允许前端原样回传，但忽略它。
        allowed_extra = {"has_key"}

        for kind in ("chat", "image", "tts"):
            if kind not in patch or patch[kind] is None:
                continue
            incoming = patch[kind]
            if not isinstance(incoming, dict):
                raise ModelSettingsError(f"{kind} 配置必须是 JSON 对象")
            unknown_fields = sorted(
                set(incoming) - set(_KIND_FIELDS[kind]) - allowed_extra
            )
            if unknown_fields:
                raise ModelSettingsError(
                    f"{kind} 不支持这些字段：{', '.join(unknown_fields)}"
                )
            stored = data.get(kind)
            stored = dict(stored) if isinstance(stored, dict) else {}

            api_key = incoming.get("api_key")
            for field in _KIND_FIELDS[kind]:
                if field == "api_key":
                    continue
                if field not in incoming:
                    continue
                value = incoming[field]
                if field == "timeout":
                    stored[field] = _number(
                        value,
                        int(_KIND_DEFAULTS[kind].get("timeout") or 120),
                        minimum=1,
                        maximum=3600,
                        label=f"{kind} 超时",
                    )
                elif field == "size":
                    size = _text(value) or "1024x1024"
                    match = _SIZE_RE.match(size)
                    if not match:
                        raise ModelSettingsError("图片尺寸格式应为 宽x高，例如 1024x1024")
                    stored[field] = f"{int(match.group(1))}x{int(match.group(2))}"
                else:
                    stored[field] = _text(value)

            if api_key is not None and str(api_key) not in _KEY_PLACEHOLDERS:
                stored["api_key_enc"] = encrypt_secret(str(api_key))
            data[kind] = stored

        if "concurrency" in patch and patch["concurrency"] is not None:
            data["concurrency"] = _number(
                patch["concurrency"],
                DEFAULT_CONCURRENCY,
                minimum=1,
                maximum=MAX_CONCURRENCY,
                label="并发数",
            )

        self._write(data)
        return self.public()
