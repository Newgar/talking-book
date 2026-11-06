from __future__ import annotations

import base64
import binascii
import logging
import uuid
from typing import Any

from fastapi import APIRouter, File, Request, UploadFile

from .. import models
from ..errors import CloudError, PayloadTooLargeError, ValidationError
from ..services import voice_sync
from ..services.cloud import CloudClient, read_session
from ..services.library import MAX_REF_BYTES, MAX_VOICE_BYTES

router = APIRouter(prefix="/characters", tags=["characters"])
styles_router = APIRouter(tags=["characters"])

logger = logging.getLogger(__name__)

LOCAL_STYLES = [
    {
        "id": "3d",
        "name": "3D",
        "prompt": "3D cartoon character, soft shading, clean render",
    },
    {
        "id": "modern",
        "name": "现代",
        "prompt": "modern flat illustration, clean shapes, subtle gradients",
    },
    {
        "id": "flat",
        "name": "平面",
        "prompt": "flat 2D vector illustration, bold outlines, solid colors",
    },
    {
        "id": "watercolor",
        "name": "水彩",
        "prompt": "soft watercolor illustration, translucent washes, visible paper texture, gentle edges",
    },
    {
        "id": "storybook",
        "name": "手绘绘本",
        "prompt": "hand-drawn children's storybook illustration, warm palette, soft pencil and gouache texture",
    },
    {
        "id": "ink",
        "name": "国风",
        "prompt": "Chinese ink-wash illustration, elegant brush strokes, rice paper texture, muted traditional palette",
    },
    {
        "id": "comic",
        "name": "卡通描边",
        "prompt": "comic-style illustration, bold clean outlines, vibrant flat colors, dynamic shapes",
    },
    {
        "id": "clay",
        "name": "黏土",
        "prompt": "claymation style, soft clay texture, rounded handmade shapes, studio lighting",
    },
    {
        "id": "oil",
        "name": "油画",
        "prompt": "oil painting illustration, rich textured brush strokes, warm layered colors",
    },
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
    saved = _library(request).create(
        name_cn=payload.name_cn,
        name_en=payload.name_en,
        character_id=payload.id,
        voice_preset=payload.voice_preset,
        species_type=payload.species_type,
        species_name=payload.species_name,
        gender=payload.gender,
        age_group=payload.age_group,
        personality=payload.personality,
        appearance=payload.appearance,
        voice_style=payload.voice_style,
        origin_type=payload.origin_type,
        art_style=payload.art_style,
        avatar=payload.avatar,
        ref_images=payload.ref_images,
        draft_image=payload.draft_image,
        voice_id=payload.voice_id,
        voice_prompt=payload.voice_prompt,
        voice_preview=payload.voice_preview,
        voice_seed=payload.voice_seed,
    )
    _sync_voice_bindings(request)
    return saved


@router.post("/preview")
def preview_character(payload: models.CharacterPreviewIn, request: Request) -> dict[str, Any]:
    client = _cloud_client(request)
    try:
        return _library(request).preview(
            name_cn=payload.name_cn,
            species_type=payload.species_type,
            species_name=payload.species_name,
            gender=payload.gender,
            age_group=payload.age_group,
            personality=payload.personality,
            appearance=payload.appearance,
            voice_style=payload.voice_style,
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


def _sync_voice_bindings(request: Request) -> None:
    """把本机角色引用的音色同步到云端；失败只记日志，不影响主流程。"""
    try:
        voice_sync.sync(request.app.state)
    except Exception:  # noqa: BLE001 - 同步失败不能阻断角色操作
        logger.warning("同步音色绑定失败", exc_info=True)


def _save_voice_preview(request: Request, result: dict[str, Any]) -> dict[str, Any]:
    encoded = str(result.get("preview_audio_b64") or "")
    if not encoded:
        raise CloudError("云端没有返回试音音频", 502)
    try:
        audio = base64.b64decode(encoded, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise CloudError("云端返回的试音音频无效", 502) from exc
    if not audio:
        raise CloudError("云端返回的试音音频为空", 502)

    draft_id = uuid.uuid4().hex
    meta = {
        "voice_key": result.get("voice_key"),
        "voice_prompt": result.get("voice_prompt"),
        "preview_text": result.get("preview_text"),
        "seed": result.get("seed"),
    }
    saved = _library(request).save_voice_draft(draft_id, audio, meta)
    return {
        "voice_key": result.get("voice_key"),
        "voice_prompt": result.get("voice_prompt"),
        "preview_text": result.get("preview_text"),
        "seed": result.get("seed"),
        "charged_points": result.get("charged_points"),
        "audio_path": saved["audio_path"],
        "draft_id": saved["draft_id"],
    }


@router.post("/voice/preview")
def preview_voice(payload: models.VoicePreviewIn, request: Request) -> dict[str, Any]:
    client = _cloud_client(request)
    try:
        body: dict[str, Any] = {
            "character": payload.character.model_dump(),
        }
        if payload.ref_audio_b64:
            body["ref_audio_b64"] = payload.ref_audio_b64
        result = client.preview_voice(body)
    finally:
        _close(client)
    return _save_voice_preview(request, result)


@router.post("/voice/reroll")
def reroll_voice(payload: models.VoiceRerollIn, request: Request) -> dict[str, Any]:
    client = _cloud_client(request)
    try:
        result = client.reroll_voice(payload.voice_key, payload.seed)
    finally:
        _close(client)
    return _save_voice_preview(request, result)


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
    _sync_voice_bindings(request)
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
