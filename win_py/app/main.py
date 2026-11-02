"""点读书本地 FastAPI 服务。

启动：`python -m uvicorn app.main:app --app-dir win_py --port 8765`
监听 127.0.0.1；除 `/health` 外所有接口都要求 `X-Local-Token`。
"""

from __future__ import annotations

import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .errors import AppError
from .routers import (
    account,
    characters,
    export,
    generation,
    projects,
    settings,
    tasks,
    templates,
)
from .services.bootstrap import ensure_device_session
from .services.jobs import JobManager
from .services.library import CharacterLibrary
from .services.store import LibraryStore, SettingsStore, load_or_create_token

logger = logging.getLogger(__name__)

WIN_PY = Path(__file__).resolve().parents[1]
PROGRAM_ROOT = WIN_PY.parent
DEFAULT_PORT = 8765


def default_data_dir() -> Path:
    return Path(os.environ.get("WINPY_DATA_DIR", WIN_PY / "data")).resolve()


def default_template_root() -> Path:
    return Path(os.environ.get("WINPY_TEMPLATES", PROGRAM_ROOT / "templates")).resolve()


def default_cloud_url() -> str:
    return os.environ.get("WINPY_CLOUD_URL", "http://127.0.0.1:8000/api/v1")


def require_token(
    request: Request,
    x_local_token: str | None = Header(default=None, alias="X-Local-Token"),
) -> None:
    expected = getattr(request.app.state, "local_token", None)
    if not expected:
        # 便于不带 lifespan 的 TestClient / 直接 ASGI 调用也能拿到同一枚 token。
        try:
            expected = load_or_create_token(request.app.state.data_dir / "local_token")
            request.app.state.local_token = expected
        except OSError:
            raise HTTPException(status_code=503, detail="本地访问令牌尚未初始化") from None
    if not x_local_token or not secrets.compare_digest(str(expected), str(x_local_token)):
        raise HTTPException(status_code=401, detail="缺少或无效的本地访问令牌")


def _translated_validation_message(error: dict[str, Any]) -> str:
    message = str(error.get("msg") or "")
    replacements = (
        ("Field required", "缺少必填字段"),
        ("Input should be a valid integer", "必须是整数"),
        ("Input should be a valid string", "必须是字符串"),
        ("Input should be greater than or equal to", "不能小于"),
        ("Input should be less than or equal to", "不能大于"),
        ("String should match pattern", "格式不匹配"),
        ("String should have at least", "长度不能少于"),
        ("String should have at most", "长度不能超过"),
    )
    for old, new in replacements:
        message = message.replace(old, new)
    return message


def create_app(
    data_dir: str | Path | None = None,
    *,
    token: str | None = None,
    template_root: str | Path | None = None,
    cloud_base_url: str | None = None,
) -> FastAPI:
    data_path = Path(data_dir).resolve() if data_dir is not None else default_data_dir()
    templates_path = (
        Path(template_root).resolve() if template_root is not None else default_template_root()
    )
    cloud_url = (cloud_base_url or default_cloud_url()).rstrip("/")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        data_path.mkdir(parents=True, exist_ok=True)
        if not getattr(app.state, "local_token", None):
            app.state.local_token = load_or_create_token(data_path / "local_token")
        # 首次启动自动开户；后续启动复用 session token。失败只记日志，
        # 本地项目、导出等离线功能不受影响。
        try:
            cloud_base = app.state.settings.get()["cloud_base_url"]
            result = ensure_device_session(
                data_path,
                cloud_base,
                client_factory=getattr(app.state, "cloud_client_factory", None),
            )
            if not result.get("ok"):
                logger.warning("自动开户未完成：%s", result.get("error"))
        except Exception as exc:  # noqa: BLE001 - 启动阶段不能因账号失败而崩溃
            logger.warning("自动开户异常：%s", exc)
        yield

    application = FastAPI(
        title="点读书本地服务",
        description="本地项目库 / 角色库 / docx 导出；数据不出本机。",
        version="1.0.0",
        lifespan=lifespan,
    )

    application.state.data_dir = data_path
    application.state.template_root = templates_path
    application.state.local_token = token
    application.state.projects = LibraryStore(data_path)
    application.state.characters = CharacterLibrary(data_path)
    application.state.settings = SettingsStore(
        data_path, defaults={"cloud_base_url": cloud_url}
    )
    application.state.jobs = JobManager()
    # 测试或桌面端可替换成假客户端；留空时按 session.json 创建真实 CloudClient。
    application.state.cloud_client_factory = None

    @application.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        parts: list[str] = []
        for error in exc.errors()[:5]:
            location = ".".join(
                str(item) for item in error.get("loc", ()) if item not in {"body", "query"}
            )
            message = _translated_validation_message(error)
            parts.append(f"{location or '请求体'}：{message}")
        return JSONResponse(
            status_code=422,
            content={"detail": "请求参数不合法：" + "；".join(parts)},
        )

    protected = [Depends(require_token)]
    application.include_router(projects.router, dependencies=protected)
    application.include_router(generation.router, dependencies=protected)
    application.include_router(characters.router, dependencies=protected)
    application.include_router(characters.styles_router, dependencies=protected)
    application.include_router(templates.router, dependencies=protected)
    application.include_router(export.router, dependencies=protected)
    application.include_router(tasks.router, dependencies=protected)
    application.include_router(settings.router, dependencies=protected)
    application.include_router(account.router, dependencies=protected)

    @application.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "win_py", "version": "1.0.0"}

    return application


app = create_app()


def main() -> None:
    port = int(os.environ.get("WINPY_PORT", str(DEFAULT_PORT)))
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
