"""单用户本地服务：复用 win_py 的项目 / 角色 / 模板 / 导出能力。

与 win_py 的区别：

* 不连接 server，没有账号、注册、积分；
* 文本 / 图片 / 语音直接调用用户在本机配置的模型；
* 音色：参考音频走百炼 enrollment 复刻，结果记在本地 ``voices.json``。
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import paths
from .local_client import LocalClient
from .local_settings import router as local_settings_router
from .model_settings import ModelSettingsError, ModelSettingsStore
from .tasks import LocalTasks
from .tts import DEFAULT_WS_URL

# 复用 win_py 的实现（paths 已把 win_py 放进 sys.path）。
from app.errors import AppError, ValidationError
from app.routers import characters, export, generation, projects, templates
from app.services.jobs import JobManager
from app.services.library import CharacterLibrary
from app.services.store import LibraryStore, SettingsStore, load_or_create_token

logger = logging.getLogger(__name__)

VERSION = "1.0.0"
SYSTEM_INFO: dict[str, Any] = {
    "mode": "local",
    "version": VERSION,
    "capabilities": {
        "account": False,
        "billing": False,
        "model_config": True,
        "cloud_settings": False,
    },
}


def require_token(
    request: Request,
    x_local_token: str | None = Header(default=None, alias="X-Local-Token"),
) -> None:
    expected = getattr(request.app.state, "local_token", None)
    if not expected:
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


# --------------------------------------------------------------------------- 模型连通性


def _result(kind: str, ok: bool, message: str) -> dict[str, Any]:
    return {"ok": bool(ok), "kind": kind, "message": message}


def _http_base(value: str) -> str:
    """把 ws/wss 地址转成 http(s)，便于做可达性探测。"""
    raw = (value or "").strip()
    if not raw:
        return ""
    if raw.startswith("wss://"):
        raw = "https://" + raw[len("wss://") :]
    elif raw.startswith("ws://"):
        raw = "http://" + raw[len("ws://") :]
    elif not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    return raw.rstrip("/")


def _probe(url: str) -> str | None:
    """探测地址是否可达：返回 None 表示可达，否则返回中文错误。"""
    if not url:
        return "尚未配置服务地址"
    try:
        with httpx.Client(timeout=httpx.Timeout(8.0), follow_redirects=True) as client:
            client.get(url, headers={"Accept": "*/*"})
    except httpx.TimeoutException:
        return "地址连接超时，请检查网络"
    except httpx.HTTPError:
        return "地址不可达，请检查地址与网络"
    return None


def _test_chat(store: ModelSettingsStore) -> dict[str, Any]:
    config = store.chat_config()
    missing = [label for key, label in (
        ("base_url", "服务地址"),
        ("model", "文本模型"),
        ("api_key", "访问密钥"),
    ) if not str(config.get(key) or "").strip()]
    if missing:
        return _result("chat", False, "请先填写" + "、".join(missing))

    base = str(config["base_url"]).rstrip("/")
    url = f"{base}/models" if base.lower().endswith("/v1") else f"{base}/v1/models"
    try:
        with httpx.Client(timeout=httpx.Timeout(15.0), follow_redirects=True) as client:
            response = client.get(
                url,
                headers={
                    "Authorization": f"Bearer {config['api_key']}",
                    "Accept": "application/json",
                },
            )
    except httpx.TimeoutException:
        return _result("chat", False, "文本模型连接超时，请稍后重试")
    except httpx.HTTPError:
        return _result("chat", False, "无法连接文本模型服务，请检查地址与网络")

    if 200 <= response.status_code < 300:
        return _result("chat", True, "文本模型连接正常")
    if response.status_code in (401, 403):
        return _result("chat", False, "文本模型密钥无效或没有权限")
    return _result("chat", False, f"文本模型返回 HTTP {response.status_code}，请检查地址与模型名")


def _test_image(store: ModelSettingsStore) -> dict[str, Any]:
    config = store.image_config()
    missing = [label for key, label in (
        ("base_url", "服务地址"),
        ("model", "图片模型"),
        ("api_key", "访问密钥"),
    ) if not str(config.get(key) or "").strip()]
    if missing:
        return _result("image", False, "请先填写" + "、".join(missing))
    error = _probe(_http_base(str(config["base_url"])))
    if error:
        return _result("image", False, f"图片模型地址{error}")
    return _result("image", True, "图片模型地址可达；实际生成会按上游计费，请自行确认")


def _test_tts(store: ModelSettingsStore) -> dict[str, Any]:
    config = store.tts_config()
    provider = str(config.get("provider") or "bailian").strip().lower() or "bailian"
    if provider != "bailian":
        return _result("tts", False, "目前仅支持百炼（bailian）语音合成")
    missing = [label for key, label in (
        ("model", "语音模型"),
        ("api_key", "访问密钥"),
        ("voice", "语音音色"),
    ) if not str(config.get(key) or "").strip()]
    if missing:
        return _result("tts", False, "请先填写" + "、".join(missing))
    address = str(config.get("base_url") or "").strip() or DEFAULT_WS_URL
    error = _probe(_http_base(address))
    if error:
        return _result("tts", False, f"语音服务地址{error}")
    return _result("tts", True, "语音服务地址可达；实际合成会按上游计费，请自行确认")


_MODEL_TESTS = {
    "chat": _test_chat,
    "image": _test_image,
    "tts": _test_tts,
}


# --------------------------------------------------------------------------- 应用装配


def create_app(
    data_dir: str | Path | None = None,
    *,
    token: str | None = None,
    template_root: str | Path | None = None,
) -> FastAPI:
    data_path = Path(data_dir).resolve() if data_dir is not None else paths.default_data_dir()
    templates_path = (
        Path(template_root).resolve() if template_root is not None else paths.default_template_root()
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        data_path.mkdir(parents=True, exist_ok=True)
        # 上次删除时可能有文件被占用，留下回收站目录；启动时尽力清掉。
        try:
            await asyncio.to_thread(application.state.projects.cleanup_trash)
        except Exception:  # noqa: BLE001 - 清理失败不影响启动
            logger.warning("清理回收站失败", exc_info=True)
        if not getattr(application.state, "local_token", None):
            application.state.local_token = load_or_create_token(data_path / "local_token")
        # 生成任务的并发数以「模型配置」为准；首次启动同步给 win_py 的 SettingsStore。
        try:
            concurrency = application.state.model_settings.concurrency()
            if int(application.state.settings.get().get("concurrency") or 0) != concurrency:
                application.state.settings.update({"concurrency": concurrency})
        except Exception:  # noqa: BLE001 - 同步失败不影响启动
            logger.warning("同步并发数到本地设置失败", exc_info=True)
        # 本地没有账号 / 音色同步 / 云端校准，lifespan 只做数据目录准备。
        yield

    application = FastAPI(
        title="点读书单用户本地服务",
        description="本地项目库 / 角色库 / docx 导出；模型由用户本机配置。",
        version=VERSION,
        lifespan=lifespan,
    )

    model_store = ModelSettingsStore(data_path)
    application.state.data_dir = data_path
    application.state.template_root = templates_path
    application.state.local_token = token
    application.state.projects = LibraryStore(data_path)
    application.state.characters = CharacterLibrary(data_path)
    application.state.settings = SettingsStore(
        data_path, defaults={"cloud_base_url": "http://127.0.0.1:0"}
    )
    application.state.model_settings = model_store
    application.state.tasks = LocalTasks(model_store, data_dir=data_path)
    application.state.jobs = JobManager()
    application.state.cloud_client_factory = lambda: LocalClient(
        model_store, tasks=application.state.tasks, data_dir=data_path
    )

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
    application.include_router(local_settings_router, dependencies=protected)

    @application.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "standalone", "version": VERSION}

    @application.get("/system/info", tags=["system"], dependencies=protected)
    def system_info() -> dict[str, Any]:
        return SYSTEM_INFO

    @application.get("/model-settings", tags=["model-settings"], dependencies=protected)
    def get_model_settings(request: Request) -> dict[str, Any]:
        try:
            return request.app.state.model_settings.public()
        except ModelSettingsError as exc:
            raise ValidationError(str(exc)) from exc

    @application.put("/model-settings", tags=["model-settings"], dependencies=protected)
    def put_model_settings(payload: dict[str, Any], request: Request) -> dict[str, Any]:
        try:
            view = request.app.state.model_settings.update(payload)
        except ModelSettingsError as exc:
            raise ValidationError(str(exc)) from exc
        # 生成任务的并发数以模型配置为准，同步给 win_py 的 SettingsStore。
        try:
            request.app.state.settings.update({"concurrency": view["concurrency"]})
        except Exception:  # noqa: BLE001 - 同步失败不影响配置保存
            logger.warning("同步并发数到本地设置失败", exc_info=True)
        return view

    @application.post("/model-settings/test", tags=["model-settings"], dependencies=protected)
    def test_model_settings(payload: dict[str, Any], request: Request) -> dict[str, Any]:
        kind = str((payload or {}).get("kind") or "").strip().lower()
        if kind not in _MODEL_TESTS:
            raise ValidationError("kind 必须是 chat、image 或 tts")
        try:
            return _MODEL_TESTS[kind](request.app.state.model_settings)
        except ModelSettingsError as exc:
            raise ValidationError(str(exc)) from exc

    return application


app = create_app()


def main() -> None:
    uvicorn.run(app, host="127.0.0.1", port=paths.default_port())


if __name__ == "__main__":
    main()
