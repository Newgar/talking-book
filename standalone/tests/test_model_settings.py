"""模型配置存储：DPAPI 加解密、key 掩码与「保持原 key」语义。"""

from __future__ import annotations

import base64
import json
import os

import pytest

from standalone import model_settings


def _fake_crypto(monkeypatch: pytest.MonkeyPatch) -> None:
    """测试环境用可逆 Base64 代替 DPAPI，避免依赖登录用户密钥。"""

    def encrypt(text: str) -> str:
        return "enc:" + base64.b64encode(text.encode("utf-8")).decode("ascii")

    def decrypt(token: str) -> str:
        if not token.startswith("enc:"):
            raise model_settings.ModelSettingsError("测试令牌格式不合法")
        return base64.b64decode(token[4:]).decode("utf-8")

    monkeypatch.setattr(model_settings, "encrypt_secret", encrypt)
    monkeypatch.setattr(model_settings, "decrypt_secret", decrypt)


def _store(tmp_path):
    return model_settings.ModelSettingsStore(tmp_path)


def test_public_view_hides_key(tmp_path, monkeypatch):
    _fake_crypto(monkeypatch)
    store = _store(tmp_path)
    store.update(
        {
            "chat": {
                "base_url": "https://api.example.com/v1",
                "model": "gpt-test",
                "api_key": "sk-secret",
            }
        }
    )

    view = store.public()
    assert view["chat"]["has_key"] is True
    assert view["chat"]["model"] == "gpt-test"
    assert "api_key" not in view["chat"]
    assert "sk-secret" not in json.dumps(view, ensure_ascii=False)


def test_key_not_stored_in_plaintext(tmp_path, monkeypatch):
    _fake_crypto(monkeypatch)
    store = _store(tmp_path)
    store.update({"chat": {"api_key": "sk-plain"}})

    raw = (tmp_path / "model_settings.json").read_text(encoding="utf-8")
    assert "sk-plain" not in raw
    assert store.chat_config()["api_key"] == "sk-plain"


def test_masked_key_keeps_original(tmp_path, monkeypatch):
    _fake_crypto(monkeypatch)
    store = _store(tmp_path)
    store.update({"chat": {"api_key": "sk-original"}})

    store.update({"chat": {"api_key": "****"}})
    assert store.chat_config()["api_key"] == "sk-original"

    store.update({"chat": {"api_key": ""}})
    assert store.chat_config()["api_key"] == "sk-original"

    assert store.public()["chat"]["has_key"] is True


def test_replace_key(tmp_path, monkeypatch):
    _fake_crypto(monkeypatch)
    store = _store(tmp_path)
    store.update({"chat": {"api_key": "sk-old"}})
    store.update({"chat": {"api_key": "sk-new"}})
    assert store.chat_config()["api_key"] == "sk-new"


def test_defaults_shape(tmp_path, monkeypatch):
    _fake_crypto(monkeypatch)
    view = _store(tmp_path).public()

    assert view["chat"] == {
        "base_url": "",
        "model": "",
        "timeout": 120,
        "has_key": False,
    }
    assert view["image"]["size"] == "1024x1024"
    assert view["tts"]["provider"] == "bailian"
    assert view["tts"]["model"] == "qwen-audio-3.1-tts-flash"
    assert view["concurrency"] == 4


def test_concurrency_validation(tmp_path, monkeypatch):
    _fake_crypto(monkeypatch)
    store = _store(tmp_path)
    with pytest.raises(model_settings.ModelSettingsError):
        store.update({"concurrency": 99})


@pytest.mark.skipif(os.name != "nt", reason="DPAPI 仅 Windows 可用")
def test_dpapi_roundtrip():
    token = model_settings.encrypt_secret("sk-dpapi-roundtrip")
    assert token
    assert "sk-dpapi-roundtrip" not in token
    assert model_settings.decrypt_secret(token) == "sk-dpapi-roundtrip"
