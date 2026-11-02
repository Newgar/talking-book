from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Request, UploadFile

from .. import models
from ..errors import PayloadTooLargeError, ValidationError
from ..services.cloud import CloudClient, read_session
from ..services.library import MAX_REF_BYTES, MAX_VOICE_BYTES

router = APIRouter(prefix="/characters", tags=["characters"])
styles_router = APIRouter(tags=["characters"])

LOCAL_STYLES = [
    {"id": "3d", "name": "3D"},
    {"id": "modern", "name": "现代"},
    {"id": "flat", "name": "平面"},
]


def _library(request: Request):
    return request.app.state.characters


def _cloud_client(request: Request) -> Any:
    factory = getattr(request.app.state, "cloud_client_factory", None)
    if factory is not None:
        return factory() if callable(factory) else factory
    settings = request.app.state.settings.get()
    session = read_session(request.app.state.data_dir)
    return CloudClient(
        settings["cloud_base_url"],
        token=session.get("token") or "",
        data_dir=request.app.state.data_dir,
    )


def _close(client: Any) -> None:
    try:
        client.close()
    except Exception:  # noqa: BLE001 - 关闭失败不影响业务结果
        pass


@router.get("")
def list_characters(request: Request) -> list[dict[str, Any]]:
    return _library(request).list()


@router.post("", status_code=201)
def create_character(payload: models.CharacterIn, request: Request) -> dict[str, Any]:
    return _library(request).create(
        name_cn=payload.name_cn,
        name_en=payload.name_en,
        character_id=payload.id,
        voice_preset=payload.voice_preset,
        traits=payload.traits,
        origin_type=payload.origin_type,
        art_style=payload.art_style,
        avatar=payload.avatar,
        ref_images=payload.ref_images,
        draft_image=payload.draft_image,
    )


@router.post("/preview")
def preview_character(payload: models.CharacterPreviewIn, request: Request) -> dict[str, Any]:
    client = _cloud_client(request)
    try:
        return _library(request).preview(
            name_cn=payload.name_cn,
            traits=payload.traits,
            origin_type=payload.origin_type,
            art_style=payload.art_style,
            ref_image=payload.ref_image_path or payload.ref_image,
            client=client,
        )
    finally:
        _close(client)


@router.post("/ref-temp")
async def upload_temp_ref(
    request: Request,
    file: UploadFile = File(..., description="临时参考图（png / jpg / webp，≤10MB）"),
) -> dict[str, Any]:
    content = await file.read(MAX_REF_BYTES + 1)
    if len(content) > MAX_REF_BYTES:
        raise ValidationError("参考图不能超过 10MB")
    return _library(request).save_temp_ref(
        file.filename or "",
        content,
        file.content_type,
    )


@styles_router.get("/styles")
def list_styles(request: Request) -> list[dict[str, Any]]:
    client: Any = None
    try:
        client = _cloud_client(request)
        items = client.styles()
        if isinstance(items, list) and items:
            return items
    except Exception:  # noqa: BLE001 - 云端不可达时使用本地兜底
        pass
    finally:
        if client is not None:
            _close(client)
    return [dict(item) for item in LOCAL_STYLES]


@router.get("/{character_id}")
def get_character(character_id: str, request: Request) -> dict[str, Any]:
    return _library(request).get(character_id)


@router.put("/{character_id}")
def update_character(
    character_id: str,
    payload: models.CharacterUpdate,
    request: Request,
) -> dict[str, Any]:
    return _library(request).update(character_id, payload.model_dump(exclude_unset=True))


@router.delete("/{character_id}")
def delete_character(character_id: str, request: Request) -> dict[str, bool]:
    _library(request).delete(character_id)
    return {"ok": True}


@router.post("/{character_id}/voice")
async def upload_voice(
    character_id: str,
    request: Request,
    file: UploadFile = File(..., description="参考音频（mp3 / wav，≤20MB）"),
) -> dict[str, Any]:
    content = await file.read(MAX_VOICE_BYTES + 1)
    if len(content) > MAX_VOICE_BYTES:
        raise PayloadTooLargeError("参考音频不能超过 20MB")
    return _library(request).save_voice(
        character_id,
        file.filename or "",
        content,
        file.content_type,
    )


@router.post("/{character_id}/ref")
async def upload_ref(
    character_id: str,
    request: Request,
    file: UploadFile = File(..., description="参考图（png / jpg / webp，≤10MB）"),
) -> dict[str, Any]:
    content = await file.read(MAX_REF_BYTES + 1)
    if len(content) > MAX_REF_BYTES:
        # 参考图超限按 400 返回，与桌面端表单提示保持一致。
        raise ValidationError("参考图不能超过 10MB")
    return _library(request).save_ref(
        character_id,
        file.filename or "",
        content,
        file.content_type,
    )
