"""把本机角色引用的音色同步到云端。

角色数据只在本机，云端无法反查，所以每次同步都上报当前完整集合；
云端按用户整体替换绑定状态。失败只记日志，不能影响本地功能。
"""

from __future__ import annotations

import logging
from typing import Any

from .cloud import CloudClient, read_session

logger = logging.getLogger(__name__)


def collect_voice_keys(library: Any) -> list[str]:
    keys: set[str] = set()
    try:
        characters = library.list()
    except Exception:  # noqa: BLE001 - 读不到角色时按空集合上报
        return []
    for character in characters or []:
        if not isinstance(character, dict):
            continue
        value = character.get("voice_id")
        if isinstance(value, str) and value.strip().startswith("bv_"):
            keys.add(value.strip())
    return sorted(keys)


def _client(app_state: Any) -> Any:
    factory = getattr(app_state, "cloud_client_factory", None)
    if factory is not None:
        return factory() if callable(factory) else factory
    settings = app_state.settings.get()
    session = read_session(app_state.data_dir)
    return CloudClient(
        settings["cloud_base_url"],
        token=session.get("token") or "",
        timeout=10.0,
        data_dir=app_state.data_dir,
    )


def sync(app_state: Any) -> dict[str, Any]:
    """上报本机全部角色的音色；异常只记日志。"""
    factory = getattr(app_state, "cloud_client_factory", None)
    if factory is None:
        session = read_session(app_state.data_dir)
        if not session.get("token"):
            return {}
    keys = collect_voice_keys(app_state.characters)
    client: Any = None
    try:
        client = _client(app_state)
        result = client.sync_voices(keys)
        return result if isinstance(result, dict) else {}
    except Exception as exc:  # noqa: BLE001 - 云端不可达不影响本地角色
        logger.info("音色绑定同步跳过：%s", exc)
        return {}
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001 - 关闭失败不影响结果
                pass
