"""运行配置：全部来自环境变量，并给出可离线开发的默认值。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./data/app.db"
    jwt_secret: str = "dev-jwt-secret-change-me-0123456789abcdef"
    jwt_expire_hours: int = 72
    mock_providers: bool = True
    newapi_base_url: str = "https://newapi.local"
    newapi_key: str = ""
    newapi_chat_model: str = "gpt-4o-mini"
    newapi_image_model: str = "gpt-image-1"
    newapi_tts_model: str = "tts-1"
    newapi_timeout_seconds: float = 120.0
    asset_ttl_hours: int = 24
    asset_dir: Path = Path("data/tmp")
    machine_salt: str = "dev-machine-salt-change-me"
    cleanup_interval_seconds: int = 3600


def load_settings() -> Settings:
    return Settings(
        database_url=os.getenv("DATABASE_URL", "sqlite:///./data/app.db"),
        jwt_secret=os.getenv("JWT_SECRET", "dev-jwt-secret-change-me-0123456789abcdef"),
        jwt_expire_hours=_env_int("JWT_EXPIRE_HOURS", 72),
        mock_providers=_env_bool("MOCK_PROVIDERS", True),
        newapi_base_url=os.getenv("NEWAPI_BASE_URL", "https://newapi.local"),
        newapi_key=os.getenv("NEWAPI_KEY", ""),
        newapi_chat_model=os.getenv("NEWAPI_CHAT_MODEL", "gpt-4o-mini"),
        newapi_image_model=os.getenv("NEWAPI_IMAGE_MODEL", "gpt-image-1"),
        newapi_tts_model=os.getenv("NEWAPI_TTS_MODEL", "tts-1"),
        newapi_timeout_seconds=float(_env_int("NEWAPI_TIMEOUT_SECONDS", 120)),
        asset_ttl_hours=_env_int("ASSET_TTL_HOURS", 24),
        asset_dir=Path(os.getenv("ASSET_DIR", "data/tmp")),
        machine_salt=os.getenv("MACHINE_SALT", "dev-machine-salt-change-me"),
        cleanup_interval_seconds=_env_int("CLEANUP_INTERVAL_SECONDS", 3600),
    )


settings = load_settings()
