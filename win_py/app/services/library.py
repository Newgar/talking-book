"""角色库：characters/<id>/character.json + ref/ + voice/。

角色图（ref/）留给后续 M2 使用；M1 只实现角色 CRUD 与参考音频上传。
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from .. import models
from ..errors import (
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    PathSecurityError,
    ValidationError,
)
from .store import atomic_write_bytes, atomic_write_json, read_json

MAX_VOICE_BYTES = 20 * 1024 * 1024
VOICE_SUFFIXES = {".mp3", ".wav"}


class CharacterLibrary:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.characters_root = (self.root / "characters").resolve()

    def character_dir(self, character_id: str) -> Path:
        if not isinstance(character_id, str) or not re.fullmatch(
            models.SLUG_PATTERN, character_id
        ):
            raise ValidationError(f"角色 ID 不合法：{character_id}")
        path = (self.characters_root / character_id).resolve()
        if path.parent != self.characters_root:
            raise PathSecurityError("角色路径越出了 characters 目录")
        return path

    def character_path(self, character_id: str) -> Path:
        return self.character_dir(character_id) / "character.json"

    def list(self) -> list[dict[str, Any]]:
        if not self.characters_root.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for directory in sorted(self.characters_root.iterdir()):
            if not directory.is_dir():
                continue
            path = directory / "character.json"
            if not path.is_file():
                continue
            try:
                data = read_json(path)
            except ValidationError:
                continue
            if isinstance(data, dict):
                items.append(data)
        return items

    def get(self, character_id: str) -> dict[str, Any]:
        path = self.character_path(character_id)
        if not path.is_file():
            raise NotFoundError(f"角色不存在：{character_id}")
        data = read_json(path)
        if not isinstance(data, dict):
            raise ValidationError("character.json 结构不正确")
        return data

    def create(
        self,
        name_cn: str,
        name_en: str,
        character_id: str | None = None,
    ) -> dict[str, Any]:
        cid = character_id or models.slugify(name_en, fallback="")
        if not cid or not re.fullmatch(models.SLUG_PATTERN, cid):
            raise ValidationError("角色 ID 只能包含小写字母、数字和连字符")
        directory = self.character_dir(cid)
        if directory.exists():
            raise ConflictError(f"角色已存在：{cid}")
        directory.mkdir(parents=True)
        (directory / "ref").mkdir()
        (directory / "voice").mkdir()
        timestamp = models.now_iso()
        data = {
            "id": cid,
            "name_cn": name_cn,
            "name_en": name_en,
            "voice_file": "",
            "voice_id": "",
            "created_at": timestamp,
            "updated_at": timestamp,
        }
        atomic_write_json(directory / "character.json", data)
        return data

    def update(self, character_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        data = self.get(character_id)
        allowed = {"name_cn", "name_en", "voice_id"}
        unknown = sorted(set(patch) - allowed)
        if unknown:
            raise ValidationError(f"不能更新的角色字段：{', '.join(unknown)}")
        for key, value in patch.items():
            if value is not None:
                data[key] = value
        data["updated_at"] = models.now_iso()
        atomic_write_json(self.character_path(character_id), data)
        return data

    def delete(self, character_id: str) -> None:
        directory = self.character_dir(character_id)
        if not directory.is_dir():
            raise NotFoundError(f"角色不存在：{character_id}")
        shutil.rmtree(directory)

    def save_voice(
        self,
        character_id: str,
        filename: str,
        content: bytes,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        if len(content) > MAX_VOICE_BYTES:
            raise PayloadTooLargeError("参考音频不能超过 20MB")
        suffix = Path(filename or "").suffix.lower()
        if suffix not in VOICE_SUFFIXES:
            raise ValidationError("参考音频只支持 mp3 / wav 格式")
        if content_type and content_type.lower().startswith("text/"):
            raise ValidationError("参考音频只支持 mp3 / wav 格式")
        if not content:
            raise ValidationError("参考音频不能为空")

        directory = self.character_dir(character_id)
        if not directory.is_dir():
            raise NotFoundError(f"角色不存在：{character_id}")

        voice_dir = directory / "voice"
        voice_dir.mkdir(exist_ok=True)
        for old in voice_dir.iterdir():
            if old.is_file():
                old.unlink()
        target = voice_dir / f"reference{suffix}"
        atomic_write_bytes(target, content)

        data = self.get(character_id)
        data["voice_file"] = f"voice/{target.name}"
        data["updated_at"] = models.now_iso()
        atomic_write_json(directory / "character.json", data)
        return data
