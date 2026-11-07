"""FastAPI 应用入口。"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .db import init_db
from . import voice_cleanup
from .routers import admin, books, credits, device, me, styles, tasks, voices
from .tasks import store
from .tasks.queue import task_queue

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("diandushu")


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(max(60, settings.cleanup_interval_seconds))
        try:
            await asyncio.to_thread(store.cleanup_expired)
        except Exception:  # noqa: BLE001 - 清理失败不能影响服务
            logger.exception("临时资源清理失败")


async def _voice_cleanup_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(voice_cleanup.run_once)
        except Exception:  # noqa: BLE001 - 清理失败不能影响服务
            logger.exception("音色清理失败")
        await asyncio.sleep(max(60, settings.voice_cleanup_interval_seconds))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    from .billing import credits as billing_credits
    from .providers import newapi_admin

    # 积分变动后同步 new-api 令牌额度；同步失败只记日志，不影响本地积分。
    billing_credits.set_balance_hook(newapi_admin.sync_user_quota)
    removed = store.cleanup_expired(settings.asset_ttl_hours)
    if removed:
        logger.info("启动清理过期临时资源：%s 个", removed)
    await task_queue.start()
    cleaner = asyncio.create_task(_cleanup_loop(), name="asset-cleaner")
    voice_cleaner = asyncio.create_task(_voice_cleanup_loop(), name="voice-cleaner")
    try:
        yield
    finally:
        for task in (cleaner, voice_cleaner):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await task_queue.stop()


app = FastAPI(
    title="点读书云端 API",
    version="1.0.0",
    description="用户 / 积分 / 任务 / 编排 / 模型出口",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1"
app.include_router(device.router, prefix=API_PREFIX)
app.include_router(me.router, prefix=API_PREFIX)
app.include_router(credits.router, prefix=API_PREFIX)
app.include_router(books.router, prefix=API_PREFIX)
app.include_router(styles.router, prefix=API_PREFIX)
app.include_router(tasks.router, prefix=API_PREFIX)
app.include_router(voices.router, prefix=API_PREFIX)
app.include_router(admin.router, prefix=API_PREFIX)
app.include_router(admin.protected, prefix=API_PREFIX)


@app.get(f"{API_PREFIX}/health", tags=["health"])
def health() -> dict:
    return {"status": "ok", "mock_providers": settings.mock_providers}
