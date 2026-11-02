from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Request, UploadFile

from .. import models
from ..errors import PayloadTooLargeError, ValidationError
from ..services.library import MAX_REF_BYTES, MAX_VOICE_BYTES

router = APIRouter(prefix="/characters", tags=["characters"])


def _library(request: Request):
    return request.app.state.characters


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
    )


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
