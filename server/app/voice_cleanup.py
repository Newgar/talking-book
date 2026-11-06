"""每日回收未被角色绑定的百炼音色。"""

from __future__ import annotations

import logging

from .config import settings
from .db import SessionLocal
from .providers import bailian_voices

logger = logging.getLogger("diandushu.voice")


def run_once() -> dict:
    with SessionLocal() as db:
        result = bailian_voices.cleanup_orphans(
            db, dry_run=bool(settings.voice_cleanup_dry_run)
        )
    logger.info("音色清理完成：%s", result)
    return result
