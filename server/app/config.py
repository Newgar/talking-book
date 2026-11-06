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


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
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
    newapi_admin_token: str = ""
    newapi_chat_model: str = "gpt-4o-mini"
    newapi_image_model: str = "gpt-image-1"
    newapi_tts_model: str = "tts-1"
    doubao_api_key: str = ""
    doubao_audio_base_url: str = "https://openspeech.bytedance.com"
    doubao_audio_model: str = "seed-audio-1.0"
    doubao_timeout_seconds: float = 180.0
    bailian_api_key: str = ""
    bailian_workspace_id: str = ""
    bailian_region: str = "beijing"
    bailian_timeout_seconds: float = 60.0
    bailian_ws_timeout_seconds: float = 120.0
    bailian_voice_sample_max_bytes: int = 10 * 1024 * 1024
    voice_cleanup_interval_seconds: int = 86400
    voice_cleanup_dry_run: bool = True
    newapi_timeout_seconds: float = 120.0
    newapi_quota_per_unit: float = 500000.0
    newapi_price_per_unit: float = 1.0
    points_per_yuan: int = 100
    initial_points: int = 1000
    admin_username: str = "admin"
    admin_password: str = "admin123"
    asset_ttl_hours: int = 24
    asset_dir: Path = Path("data/tmp")
    voice_dir: Path = Path("data/voices")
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
        newapi_admin_token=os.getenv("NEWAPI_ADMIN_TOKEN", ""),
        newapi_chat_model=os.getenv("NEWAPI_CHAT_MODEL", "gpt-4o-mini"),
        newapi_image_model=os.getenv("NEWAPI_IMAGE_MODEL", "gpt-image-1"),
        newapi_tts_model=os.getenv("NEWAPI_TTS_MODEL", "tts-1"),
        doubao_api_key=os.getenv("DOUBAO_API_KEY", ""),
        doubao_audio_base_url=os.getenv(
            "DOUBAO_AUDIO_BASE_URL", "https://openspeech.bytedance.com"
        ).rstrip("/"),
        doubao_audio_model=os.getenv("DOUBAO_AUDIO_MODEL", "seed-audio-1.0"),
        doubao_timeout_seconds=float(_env_int("DOUBAO_TIMEOUT_SECONDS", 180)),
        bailian_api_key=os.getenv("BAILIAN_API_KEY", ""),
        bailian_workspace_id=os.getenv("BAILIAN_WORKSPACE_ID", "").strip(),
        bailian_region=(os.getenv("BAILIAN_REGION", "beijing").strip().lower() or "beijing"),
        bailian_timeout_seconds=_env_float("BAILIAN_TIMEOUT_SECONDS", 60.0),
        bailian_ws_timeout_seconds=_env_float("BAILIAN_WS_TIMEOUT_SECONDS", 120.0),
        bailian_voice_sample_max_bytes=_env_int(
            "BAILIAN_VOICE_SAMPLE_MAX_BYTES", 10 * 1024 * 1024
        ),
        voice_cleanup_interval_seconds=_env_int(
            "VOICE_CLEANUP_INTERVAL_SECONDS", 86400
        ),
        voice_cleanup_dry_run=_env_bool("VOICE_CLEANUP_DRY_RUN", True),
        newapi_timeout_seconds=float(_env_int("NEWAPI_TIMEOUT_SECONDS", 120)),
        newapi_quota_per_unit=_env_float("NEWAPI_QUOTA_PER_UNIT", 500000.0),
        newapi_price_per_unit=_env_float("NEWAPI_PRICE_PER_UNIT", 1.0),
        points_per_yuan=_env_int("POINTS_PER_YUAN", 100),
        initial_points=_env_int("INITIAL_POINTS", 1000),
        admin_username=os.getenv("ADMIN_USERNAME", "admin"),
        admin_password=os.getenv("ADMIN_PASSWORD", "admin123"),
        asset_ttl_hours=_env_int("ASSET_TTL_HOURS", 24),
        asset_dir=Path(os.getenv("ASSET_DIR", "data/tmp")),
        voice_dir=Path(os.getenv("VOICE_DIR", "data/voices")),
        machine_salt=os.getenv("MACHINE_SALT", "dev-machine-salt-change-me"),
        cleanup_interval_seconds=_env_int("CLEANUP_INTERVAL_SECONDS", 3600),
    )


settings = load_settings()
