"""系统设置：积分比例、语音成本价、并发数等（存 system_flags 键值对）。"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from ..config import settings
from ..models import SystemFlag

POINTS_PER_YUAN = "points_per_yuan"
AUDIO_COST_PER_SECOND = "audio_cost_yuan_per_second"
AUDIO_CONCURRENCY = "audio_concurrency"
AUDIO_MIN_SECONDS = "audio_min_seconds"
IMAGE_CONCURRENCY = "image_concurrency"
VOICE_CREATE_COST_YUAN = "voice_create_cost_yuan"
BAILIAN_INPUT_PER_MTOKEN = "bailian_tts_input_yuan_per_mtoken"
BAILIAN_OUTPUT_PER_MTOKEN = "bailian_tts_output_yuan_per_mtoken"

#: 文本 / 图片模型名：只由管理员在后台填写，没有默认值，也不读环境变量。
TEXT_MODEL = "text_model"
IMAGE_MODEL = "image_model"

#: 语音出口与密钥：后台可改，写入后立即同步到进程环境。
TTS_PROVIDER = "tts_provider"
DOUBAO_API_KEY = "doubao_api_key"
BAILIAN_API_KEY = "bailian_api_key"
BAILIAN_WORKSPACE_ID = "bailian_workspace_id"
BAILIAN_REGION = "bailian_region"

#: new-api 网关地址与管理员令牌：后台可改，写入后立即同步到进程环境。
NEWAPI_BASE_URL = "newapi_base_url"
NEWAPI_ADMIN_TOKEN = "newapi_admin_token"
NEWAPI_ADMIN_USER_ID = "newapi_admin_user_id"

_TTS_PROVIDERS = ("mock", "newapi", "doubao", "bailian")
_BAILIAN_REGIONS = ("beijing", "singapore")

#: 由本模块写入过的环境变量，清空时要能一起撤掉。
_APPLIED_ENV: set[str] = set()

DEFAULTS: dict[str, str] = {
    POINTS_PER_YUAN: "100",
    AUDIO_COST_PER_SECOND: "0.01667",
    AUDIO_CONCURRENCY: "5",
    AUDIO_MIN_SECONDS: "2",
    IMAGE_CONCURRENCY: "3",
    VOICE_CREATE_COST_YUAN: "0.01",
    BAILIAN_INPUT_PER_MTOKEN: "1.5",
    BAILIAN_OUTPUT_PER_MTOKEN: "12",
}


def _raw(db: Session, name: str) -> str:
    flag = db.get(SystemFlag, name)
    if flag is None or not str(flag.value or "").strip():
        return DEFAULTS.get(name, "")
    return str(flag.value).strip()


def _write(db: Session, name: str, value: object) -> None:
    flag = db.get(SystemFlag, name)
    if flag is None:
        db.add(SystemFlag(name=name, value=str(value)))
    else:
        flag.value = str(value)
    db.commit()


def _as_float(raw: str, fallback: float) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return fallback


# ------------------------------------------------------------------ 积分比例


def points_per_yuan(db: Session) -> int:
    """1 元对应多少积分；只在充值与扣费时刻生效，余额本身是积分。"""
    value = int(_as_float(_raw(db, POINTS_PER_YUAN), 100))
    return value if value > 0 else 100


def set_points_per_yuan(db: Session, value: int) -> int:
    value = int(value)
    if value <= 0:
        raise ValueError("积分比例必须大于 0")
    if value > 1_000_000:
        raise ValueError("积分比例不能超过 1000000")
    _write(db, POINTS_PER_YUAN, value)
    return value


# ---------------------------------------------------------------- 语音成本价


def audio_cost_yuan_per_second(db: Session) -> float:
    return max(0.0, _as_float(_raw(db, AUDIO_COST_PER_SECOND), 0.01667))


def set_audio_cost_yuan_per_second(db: Session, value: float) -> float:
    value = float(value)
    if value < 0 or value > 100:
        raise ValueError("语音成本价必须在 0 到 100 元/秒之间")
    _write(db, AUDIO_COST_PER_SECOND, round(value, 6))
    return value


# -------------------------------------------------------------------- 并发数


def audio_concurrency(db: Session) -> int:
    value = int(_as_float(_raw(db, AUDIO_CONCURRENCY), 5))
    return min(64, max(1, value))


def set_audio_concurrency(db: Session, value: int) -> int:
    value = int(value)
    if value < 1 or value > 64:
        raise ValueError("语音并发必须在 1 到 64 之间")
    _write(db, AUDIO_CONCURRENCY, value)
    return value


# ---------------------------------------------------------------- 最小计费秒


def audio_min_seconds(db: Session) -> float:
    value = _as_float(_raw(db, AUDIO_MIN_SECONDS), 2.0)
    return min(120.0, max(0.0, value))


def set_audio_min_seconds(db: Session, value: float) -> float:
    value = float(value)
    if value < 0 or value > 120:
        raise ValueError("最小计费秒数必须在 0 到 120 之间")
    _write(db, AUDIO_MIN_SECONDS, round(value, 3))
    return value


# ------------------------------------------------------------------ 图片并发


def image_concurrency(db: Session) -> int:
    value = int(_as_float(_raw(db, IMAGE_CONCURRENCY), 3))
    return min(64, max(1, value))


def set_image_concurrency(db: Session, value: int) -> int:
    value = int(value)
    if value < 1 or value > 64:
        raise ValueError("图片并发必须在 1 到 64 之间")
    _write(db, IMAGE_CONCURRENCY, value)
    return value


# ------------------------------------------------------------------ 音色与百炼


def voice_create_cost_yuan(db: Session) -> float:
    return max(0.0, _as_float(_raw(db, VOICE_CREATE_COST_YUAN), 0.01))


def set_voice_create_cost_yuan(db: Session, value: float) -> float:
    value = float(value)
    if value < 0 or value > 100:
        raise ValueError("音色创建单价必须在 0 到 100 元之间")
    _write(db, VOICE_CREATE_COST_YUAN, round(value, 6))
    return value


def bailian_tts_input_yuan_per_mtoken(db: Session) -> float:
    return max(0.0, _as_float(_raw(db, BAILIAN_INPUT_PER_MTOKEN), 1.5))


def set_bailian_tts_input_yuan_per_mtoken(db: Session, value: float) -> float:
    value = float(value)
    if value < 0 or value > 100_000:
        raise ValueError("百炼输入价必须在 0 到 100000 元/百万 token 之间")
    _write(db, BAILIAN_INPUT_PER_MTOKEN, round(value, 6))
    return value


def bailian_tts_output_yuan_per_mtoken(db: Session) -> float:
    return max(0.0, _as_float(_raw(db, BAILIAN_OUTPUT_PER_MTOKEN), 12.0))


def set_bailian_tts_output_yuan_per_mtoken(db: Session, value: float) -> float:
    value = float(value)
    if value < 0 or value > 100_000:
        raise ValueError("百炼输出价必须在 0 到 100000 元/百万 token 之间")
    _write(db, BAILIAN_OUTPUT_PER_MTOKEN, round(value, 6))
    return value


# ---------------------------------------------------------------- 模型名称


def text_model(db: Session) -> str:
    """后台配置的文本模型名；未配置时为空串。"""
    return _db_text(db, TEXT_MODEL)


def set_text_model(db: Session, value: str) -> str:
    text = str(value or "").strip()
    if len(text) > 200:
        raise ValueError("文本模型名不能超过 200 个字符")
    _write(db, TEXT_MODEL, text)
    return text


def image_model(db: Session) -> str:
    """后台配置的图片模型名；未配置时为空串。"""
    return _db_text(db, IMAGE_MODEL)


def set_image_model(db: Session, value: str) -> str:
    text = str(value or "").strip()
    if len(text) > 200:
        raise ValueError("图片模型名不能超过 200 个字符")
    _write(db, IMAGE_MODEL, text)
    return text


# ------------------------------------------------------------ 语音出口与密钥


def _db_text(db: Session, name: str) -> str:
    flag = db.get(SystemFlag, name)
    return str(flag.value or "").strip() if flag is not None else ""


def _apply_env(name: str, value: str) -> None:
    """把数据库里的值同步到进程环境；空值只撤销我们此前写入的值。"""
    if value:
        os.environ[name] = value
        _APPLIED_ENV.add(name)
    elif name in _APPLIED_ENV:
        os.environ.pop(name, None)
        _APPLIED_ENV.discard(name)


def _write_secret(db: Session, name: str, env_name: str, value: object) -> str:
    text = str(value or "").strip()
    _write(db, name, text)
    _apply_env(env_name, text)
    return text


def tts_provider(db: Session) -> str:
    value = _db_text(db, TTS_PROVIDER).lower()
    if value in _TTS_PROVIDERS:
        return value
    env = (os.getenv("TTS_PROVIDER") or "").strip().lower()
    if env in _TTS_PROVIDERS:
        return env
    return "mock" if settings.mock_providers else "newapi"


def set_tts_provider(db: Session, value: str) -> str:
    choice = str(value or "").strip().lower()
    if choice not in _TTS_PROVIDERS:
        raise ValueError("语音出口必须是 mock/newapi/doubao/bailian")
    _write(db, TTS_PROVIDER, choice)
    _apply_env("TTS_PROVIDER", choice)
    return choice


def doubao_api_key(db: Session) -> str:
    return _db_text(db, DOUBAO_API_KEY) or (settings.doubao_api_key or "").strip()


def set_doubao_api_key(db: Session, value: str) -> str:
    return _write_secret(db, DOUBAO_API_KEY, "DOUBAO_API_KEY", value)


def bailian_api_key(db: Session) -> str:
    return _db_text(db, BAILIAN_API_KEY) or (settings.bailian_api_key or "").strip()


def set_bailian_api_key(db: Session, value: str) -> str:
    return _write_secret(db, BAILIAN_API_KEY, "BAILIAN_API_KEY", value)


def bailian_workspace_id(db: Session) -> str:
    return _db_text(db, BAILIAN_WORKSPACE_ID) or (
        settings.bailian_workspace_id or ""
    ).strip()


def set_bailian_workspace_id(db: Session, value: str) -> str:
    text = str(value or "").strip()
    if len(text) > 128:
        raise ValueError("业务空间 ID 不能超过 128 个字符")
    _write(db, BAILIAN_WORKSPACE_ID, text)
    _apply_env("BAILIAN_WORKSPACE_ID", text)
    return text


def bailian_region(db: Session) -> str:
    value = (_db_text(db, BAILIAN_REGION) or settings.bailian_region or "beijing").lower()
    return value if value in _BAILIAN_REGIONS else "beijing"


def set_bailian_region(db: Session, value: str) -> str:
    region = str(value or "").strip().lower()
    if region not in _BAILIAN_REGIONS:
        raise ValueError("百炼地域必须是 beijing 或 singapore")
    _write(db, BAILIAN_REGION, region)
    _apply_env("BAILIAN_REGION", region)
    return region


# ---------------------------------------------------------------- new-api 网关


def normalize_newapi_base_url(value: object) -> str:
    """去空白与末尾斜杠，并校验 http(s) 地址；空串表示清除。"""
    text = str(value or "").strip().rstrip("/")
    if not text:
        return ""
    if len(text) > 500:
        raise ValueError("new-api 地址不能超过 500 个字符")
    parsed = urlsplit(text)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(
            "new-api 地址必须以 http:// 或 https:// 开头，且包含主机名"
        )
    return text


def newapi_base_url(db: Session) -> str:
    """生效的 new-api 地址：数据库 → 环境变量 → 空串。"""
    value = _db_text(db, NEWAPI_BASE_URL)
    if value:
        return value
    return (os.getenv("NEWAPI_BASE_URL") or "").strip().rstrip("/")


def set_newapi_base_url(db: Session, value: object) -> str:
    text = normalize_newapi_base_url(value)
    _write(db, NEWAPI_BASE_URL, text)
    _apply_env("NEWAPI_BASE_URL", text)
    return text


def newapi_admin_token(db: Session) -> str:
    """管理令牌：数据库 → 环境变量 → 空串；只用于服务端调用，不回显。"""
    return _db_text(db, NEWAPI_ADMIN_TOKEN) or (os.getenv("NEWAPI_ADMIN_TOKEN") or "").strip()


def set_newapi_admin_token(db: Session, value: object) -> str:
    return _write_secret(db, NEWAPI_ADMIN_TOKEN, "NEWAPI_ADMIN_TOKEN", value)


def _positive_int(raw: str) -> int | None:
    try:
        value = int(str(raw or "").strip())
    except (TypeError, ValueError):
        return None
    return value if value >= 1 else None


def newapi_admin_user_id(db: Session) -> int:
    """new-api 管理员数字 ID：数据库 → 环境变量 → 1。"""
    value = _positive_int(_db_text(db, NEWAPI_ADMIN_USER_ID))
    if value is not None:
        return value
    value = _positive_int(os.getenv("NEWAPI_ADMIN_USER_ID") or "")
    return value if value is not None else 1


def set_newapi_admin_user_id(db: Session, value: object) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("new-api 管理员 ID 必须是整数") from exc
    if number < 1 or number > 2_147_483_647:
        raise ValueError("new-api 管理员 ID 必须在 1 到 2147483647 之间")
    _write(db, NEWAPI_ADMIN_USER_ID, number)
    _apply_env("NEWAPI_ADMIN_USER_ID", str(number))
    return number


def apply_to_env(db: Session) -> None:
    """启动时把数据库里显式配置过的语音设置同步到环境变量。"""
    _apply_env("TTS_PROVIDER", _db_text(db, TTS_PROVIDER))
    _apply_env("DOUBAO_API_KEY", _db_text(db, DOUBAO_API_KEY))
    _apply_env("BAILIAN_API_KEY", _db_text(db, BAILIAN_API_KEY))
    _apply_env("BAILIAN_WORKSPACE_ID", _db_text(db, BAILIAN_WORKSPACE_ID))
    _apply_env("BAILIAN_REGION", _db_text(db, BAILIAN_REGION))
    _apply_env("NEWAPI_BASE_URL", _db_text(db, NEWAPI_BASE_URL))
    _apply_env("NEWAPI_ADMIN_TOKEN", _db_text(db, NEWAPI_ADMIN_TOKEN))
    _apply_env("NEWAPI_ADMIN_USER_ID", _db_text(db, NEWAPI_ADMIN_USER_ID))


def snapshot(db: Session) -> dict:
    """一次性读出全部设置，供后台页面使用。密钥只返回「是否已配置」。"""
    return {
        "points_per_yuan": points_per_yuan(db),
        "audio_cost_yuan_per_second": audio_cost_yuan_per_second(db),
        "audio_concurrency": audio_concurrency(db),
        "audio_min_seconds": audio_min_seconds(db),
        "image_concurrency": image_concurrency(db),
        "voice_create_cost_yuan": voice_create_cost_yuan(db),
        "bailian_tts_input_yuan_per_mtoken": bailian_tts_input_yuan_per_mtoken(db),
        "bailian_tts_output_yuan_per_mtoken": bailian_tts_output_yuan_per_mtoken(db),
        "tts_provider": tts_provider(db),
        "doubao_api_key_configured": bool(doubao_api_key(db)),
        "bailian_api_key_configured": bool(bailian_api_key(db)),
        "bailian_workspace_id": bailian_workspace_id(db),
        "bailian_region": bailian_region(db),
        "text_model": text_model(db),
        "image_model": image_model(db),
        "newapi_base_url": newapi_base_url(db),
        "newapi_admin_token_configured": bool(newapi_admin_token(db)),
        "newapi_admin_user_id": newapi_admin_user_id(db),
    }
