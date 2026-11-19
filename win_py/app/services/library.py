"""角色库：characters/<id>/character.json + ref/ + voice/ + avatar.png。

角色资料（中文名/英文名/性格/来源/画风/参考图/头像）全部落在这个目录里；
预览草稿和临时参考图放在 characters/_drafts/，保存角色时才复制进角色目录。
所有外部传入的相对路径都会 resolve()，越过 characters/ 一律拒绝。
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from .. import models
from ..errors import (
    CloudError,
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    PathSecurityError,
    ValidationError,
)
from .character_profile import (
    AGE_GROUPS,
    GENDERS,
    SPECIES_TYPES,
    image_phrases,
    normalize_profile,
    validate_profile,
)
from .character_sheet import build_character_sheet_prompt
from .store import (
    WINDOWS_BAD_CHARS,
    atomic_write_bytes,
    atomic_write_json,
    read_json,
    resolve_in_root,
)

MAX_VOICE_BYTES = 20 * 1024 * 1024
VOICE_SUFFIXES = {".mp3", ".wav"}
MAX_REF_BYTES = 10 * 1024 * 1024
REF_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
ORIGIN_TYPES = {"original", "existing"}
PREVIEW_TIMEOUT_SECONDS = 180.0
# 角色预览任务同样每 3 秒查询一次，避免频繁打 server。
PREVIEW_POLL_SECONDS = 3.0
PREVIEW_PROMPT_SUFFIX = "character design sheet, full body, white background, no text"


def _normalize_character(data: dict[str, Any]) -> dict[str, Any]:
    """兼容旧 character.json：缺失的新字段按默认值补齐。"""
    data.setdefault("name_en", "")
    if not data.get("personality") and isinstance(data.get("traits"), str):
        data["personality"] = data["traits"]
    data.pop("traits", None)
    origin = data.get("origin_type")
    data["origin_type"] = origin if origin in ORIGIN_TYPES else "original"
    data.setdefault("art_style", None)
    data.setdefault("voice_preset", None)
    data.setdefault("voice_id", "")
    data.setdefault("voice_prompt", None)
    data.setdefault("voice_preview", None)
    data.setdefault("voice_seed", None)
    data.update(normalize_profile(data))
    avatar = data.get("avatar")
    data["avatar"] = avatar if isinstance(avatar, str) else ""
    refs = data.get("ref_images")
    if not isinstance(refs, list):
        refs = []
    data["ref_images"] = [str(item) for item in refs if isinstance(item, str)]
    return data


def _text(value: Any, limit: int = 0) -> str:
    text = "" if value is None else str(value).strip()
    return text[:limit] if limit and len(text) > limit else text


class CharacterLibrary:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.characters_root = (self.root / "characters").resolve()

    # ------------------------------------------------------------------ 路径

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

    def drafts_dir(self, *, create: bool = False) -> Path:
        path = (self.characters_root / "_drafts").resolve()
        if path.parent != self.characters_root:
            raise PathSecurityError("草稿目录越出了 characters 目录")
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return path

    def resolve_draft(self, value: str, label: str = "草稿图片") -> Path:
        """把 characters/_drafts/<file> 或 _drafts/<file> 解析成真实路径。"""
        text = _text(value)
        if not text:
            raise ValidationError(f"{label}不能为空")
        text = text.replace("\\", "/")
        if text.startswith("characters/"):
            candidate = resolve_in_root(self.root, text, label)
        else:
            candidate = resolve_in_root(self.characters_root, text, label)
        drafts = self.drafts_dir()
        if candidate.parent != drafts:
            raise PathSecurityError(f"{label}必须位于 characters/_drafts 目录")
        if not candidate.is_file():
            raise ValidationError(f"{label}不存在：{value}")
        return candidate

    def _resolve_new_ref(self, value: str, label: str = "参考图") -> Path:
        """新建角色时，参考图来源允许是 characters/ 下任意已存在文件。"""
        text = _text(value)
        if not text:
            raise ValidationError(f"{label}路径不能为空")
        text = text.replace("\\", "/")
        if text.startswith("characters/"):
            candidate = resolve_in_root(self.root, text, label)
        else:
            candidate = resolve_in_root(self.characters_root, text, label)
        suffix = candidate.suffix.lower()
        if suffix not in REF_SUFFIXES:
            raise ValidationError("参考图只支持 png / jpg / webp 格式")
        if not candidate.is_file():
            raise ValidationError(f"{label}不存在：{value}")
        return candidate

    def _resolve_character_ref(self, directory: Path, value: str) -> Path:
        text = _text(value)
        if not text:
            raise ValidationError("参考图路径不能为空")
        text = text.replace("\\", "/")
        if text.startswith("characters/"):
            candidate = resolve_in_root(self.root, text, "参考图")
        elif text.startswith("_drafts/"):
            candidate = resolve_in_root(self.characters_root, text, "参考图")
        else:
            candidate = resolve_in_root(directory, text, "参考图")
        suffix = candidate.suffix.lower()
        if suffix not in REF_SUFFIXES:
            raise ValidationError("参考图只支持 png / jpg / webp 格式")
        if not candidate.is_file():
            raise ValidationError(f"参考图不存在：{value}")
        return candidate

    def validate_avatar(self, directory: Path, value: str) -> str:
        text = _text(value)
        if not text:
            return ""
        resolve_in_root(directory, text, "头像路径")
        return text

    # ------------------------------------------------------------------ 角色 CRUD

    def list(self) -> list[dict[str, Any]]:
        if not self.characters_root.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for directory in sorted(self.characters_root.iterdir()):
            if not directory.is_dir() or directory.name == "_drafts":
                continue
            path = directory / "character.json"
            if not path.is_file():
                continue
            try:
                data = read_json(path)
            except ValidationError:
                continue
            if isinstance(data, dict):
                items.append(_normalize_character(data))
        return items

    def get(self, character_id: str) -> dict[str, Any]:
        path = self.character_path(character_id)
        if not path.is_file():
            raise NotFoundError(f"角色不存在：{character_id}")
        data = read_json(path)
        if not isinstance(data, dict):
            raise ValidationError("character.json 结构不正确")
        return _normalize_character(data)

    def _validate_profile(
        self,
        *,
        name_cn: str,
        species_type: str,
        species_name: str,
        gender: str,
        age_group: str,
        personality: str,
        appearance: str,
        voice_style: str | None,
        origin_type: str | None,
        art_style: str | None,
        ref_images: list[str] | None,
        draft_image: str | None,
    ) -> tuple[dict[str, Any], str, str | None]:
        """校验资料与来源；返回 (规范化资料, origin_type, art_style)。"""
        profile = validate_profile(
            {
                "name_cn": name_cn,
                "species_type": species_type,
                "species_name": species_name,
                "gender": gender,
                "age_group": age_group,
                "personality": personality,
                "appearance": appearance,
                "voice_style": voice_style,
            }
        )
        if origin_type not in ORIGIN_TYPES:
            raise ValidationError("角色来源只能是 original（原创）或 existing（已有）")
        style = _text(art_style) or None
        if origin_type == "original" and not style:
            raise ValidationError("原创角色必须选择画风（art_style）")
        if origin_type == "existing" and not (ref_images or _text(draft_image)):
            raise ValidationError("已有角色至少需要上传一张参考图")
        return profile, origin_type, style

    def create(
        self,
        name_cn: str,
        name_en: str = "",
        character_id: str | None = None,
        voice_preset: str | None = None,
        personality: str = "",
        appearance: str = "",
        species_type: str = "other",
        species_name: str = "",
        gender: str = "unspecified",
        age_group: str = "unspecified",
        voice_style: str | None = None,
        origin_type: str | None = None,
        art_style: str | None = None,
        avatar: str = "",
        ref_images: list[str] | None = None,
        draft_image: str | None = None,
        voice_id: str | None = None,
        voice_prompt: str | None = None,
        voice_preview: str | None = None,
        voice_seed: int | None = None,
    ) -> dict[str, Any]:
        # 旧版请求只带 name_cn/name_en（历史桌面端和旧测试），按旧格式放行。
        legacy = (
            origin_type is None
            and not _text(personality)
            and not _text(appearance)
            and not _text(species_name)
            and art_style is None
            and not ref_images
            and draft_image is None
        )
        if legacy:
            origin_type = "original"
            style = None
            profile = normalize_profile({})
        else:
            profile, origin_type, style = self._validate_profile(
                name_cn=name_cn,
                species_type=species_type,
                species_name=species_name,
                gender=gender,
                age_group=age_group,
                personality=personality,
                appearance=appearance,
                voice_style=voice_style,
                origin_type=origin_type,
                art_style=art_style,
                ref_images=ref_images,
                draft_image=draft_image,
            )

        cid = character_id or models.slugify(name_en or name_cn, fallback="")
        if not cid or not re.fullmatch(models.SLUG_PATTERN, cid):
            raise ValidationError("角色 ID 只能包含小写字母、数字和连字符")
        directory = self.character_dir(cid)
        if directory.exists():
            raise ConflictError(f"角色已存在：{cid}")

        # 先校验草稿/参考图来源，避免创建一半再失败。
        draft_source = (
            self.resolve_draft(draft_image, "角色头像草稿") if draft_image else None
        )
        ref_sources = [self._resolve_new_ref(value) for value in (ref_images or [])]
        preview_source = (
            self.resolve_voice_draft(voice_preview) if voice_preview else None
        )
        voice_key = _text(voice_id, 100)
        if voice_key and not re.fullmatch(
            r"(?:bv_\d+|(?:cosyvoice|qwen|bailian)[-_A-Za-z0-9.]*)", voice_key
        ):
            raise ValidationError("音色编号格式不正确")

        directory.mkdir(parents=True)
        try:
            ref_dir = directory / "ref"
            voice_dir = directory / "voice"
            ref_dir.mkdir()
            voice_dir.mkdir()

            preview_relative: str | None = None
            if preview_source is not None:
                atomic_write_bytes(voice_dir / "preview.wav", preview_source.read_bytes())
                preview_relative = "voice/preview.wav"

            stored_refs: list[str] = []
            for source in ref_sources:
                target = (ref_dir / source.name).resolve()
                if target.parent != ref_dir.resolve():
                    raise PathSecurityError("参考图路径越出了 ref 目录")
                shutil.copyfile(source, target)
                relative = f"ref/{target.name}"
                if relative not in stored_refs:
                    stored_refs.append(relative)

            avatar_name = self.validate_avatar(directory, avatar)
            if draft_source is not None:
                atomic_write_bytes(directory / "avatar.png", draft_source.read_bytes())
                avatar_name = "avatar.png"

            timestamp = models.now_iso()
            data = {
                "id": cid,
                "name_cn": _text(name_cn, 100),
                "name_en": _text(name_en, 100),
                **profile,
                "origin_type": origin_type,
                "art_style": style,
                "voice_file": "",
                "voice_id": voice_key,
                "voice_preset": voice_preset,
                "voice_prompt": _text(voice_prompt, 500) or None,
                "voice_preview": preview_relative,
                "voice_seed": int(voice_seed) if voice_seed is not None else None,
                "avatar": avatar_name,
                "ref_images": stored_refs,
                "created_at": timestamp,
                "updated_at": timestamp,
            }
            atomic_write_json(directory / "character.json", data)
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return _normalize_character(data)

    def update(self, character_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        data = self.get(character_id)
        allowed = {
            "name_cn",
            "name_en",
            "species_type",
            "species_name",
            "gender",
            "age_group",
            "personality",
            "appearance",
            "voice_style",
            "art_style",
            "voice_id",
            "voice_preset",
            "ref_images",
            "draft_image",
        }
        unknown = sorted(set(patch) - allowed)
        if unknown:
            raise ValidationError(f"不能更新的角色字段：{', '.join(unknown)}")

        name_cn = patch.get("name_cn", data.get("name_cn", ""))
        if not _text(name_cn):
            raise ValidationError("角色中文名不能为空")
        for key, label in (
            ("personality", "角色性格/特点"),
            ("appearance", "角色外形描述"),
        ):
            if key in patch and not _text(patch[key]):
                raise ValidationError(f"{label}不能为空")
        if "species_type" in patch and patch["species_type"] not in SPECIES_TYPES:
            raise ValidationError("角色类型不合法")
        if "gender" in patch and patch["gender"] not in GENDERS:
            raise ValidationError("性别不合法")
        if "age_group" in patch and patch["age_group"] not in AGE_GROUPS:
            raise ValidationError("年龄段不合法")
        if "art_style" in patch:
            value = patch["art_style"]
            if value is not None and not _text(value):
                raise ValidationError("画风不能为空")
        if "name_en" in patch:
            value = patch["name_en"]
            if value is not None:
                patch["name_en"] = _text(value, 100)

        directory = self.character_dir(character_id)
        ref_patch = patch.pop("ref_images", None)
        draft_image = patch.pop("draft_image", None)

        for key, value in patch.items():
            # voice_preset / art_style 允许显式写 null，用于清除。
            if value is None and key not in {"voice_preset", "art_style"}:
                continue
            data[key] = _text(value) if key == "art_style" and value is not None else value

        if ref_patch is not None:
            if not isinstance(ref_patch, list):
                raise ValidationError("ref_images 必须是路径列表")
            if not ref_patch and data.get("origin_type") == "existing" and not draft_image:
                raise ValidationError("已有角色至少需要保留一张参考图")
            ref_dir = (directory / "ref").resolve()
            ref_dir.mkdir(exist_ok=True)
            stored_refs: list[str] = []
            for value in ref_patch:
                source = self._resolve_character_ref(directory, value)
                target = (ref_dir / source.name).resolve()
                if target.parent != ref_dir:
                    raise PathSecurityError("参考图路径越出了 ref 目录")
                if source.resolve() != target:
                    shutil.copyfile(source, target)
                relative = f"ref/{target.name}"
                if relative not in stored_refs:
                    stored_refs.append(relative)
            data["ref_images"] = stored_refs

        avatar_note: str | None = None
        if draft_image:
            source = self.resolve_draft(draft_image, "角色头像草稿")
            old_avatar = _text(data.get("avatar"))
            if old_avatar:
                old_path = resolve_in_root(directory, old_avatar, "旧头像路径")
                if old_path.is_file():
                    stamp = time.strftime("%Y%m%d%H%M%S")
                    backup = directory / f"avatar-old-{stamp}.png"
                    counter = 2
                    while backup.exists():
                        backup = directory / f"avatar-old-{stamp}-{counter}.png"
                        counter += 1
                    os.replace(old_path, backup)
                    avatar_note = f"旧头像已保留为 {backup.name}"
            atomic_write_bytes(directory / "avatar.png", source.read_bytes())
            data["avatar"] = "avatar.png"

        data.update(validate_profile(data))
        data["updated_at"] = models.now_iso()
        atomic_write_json(self.character_path(character_id), data)
        result = _normalize_character(data)
        if avatar_note:
            result["avatar_note"] = avatar_note
        return result

    def delete(self, character_id: str) -> None:
        directory = self.character_dir(character_id)
        if not directory.is_dir():
            raise NotFoundError(f"角色不存在：{character_id}")
        shutil.rmtree(directory)

    # ------------------------------------------------------------------ 音频 / 参考图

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
        return _normalize_character(data)

    def save_ref(
        self,
        character_id: str,
        filename: str,
        content: bytes,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """保存角色参考图到 characters/<id>/ref/，并登记到 ref_images。"""
        if len(content) > MAX_REF_BYTES:
            raise ValidationError("参考图不能超过 10MB")
        raw = str(filename or "").strip()
        if not raw or raw in {".", ".."}:
            raise ValidationError("参考图文件名不能为空")
        if "/" in raw or "\\" in raw or ".." in raw:
            raise ValidationError("参考图文件名不能包含路径分隔符或 ..")
        if any(char in WINDOWS_BAD_CHARS or ord(char) < 32 for char in raw):
            raise ValidationError("参考图文件名包含非法字符")
        suffix = Path(raw).suffix.lower()
        if suffix not in REF_SUFFIXES:
            raise ValidationError("参考图只支持 png / jpg / webp 格式")
        if content_type and content_type.lower().startswith("text/"):
            raise ValidationError("参考图只支持 png / jpg / webp 格式")
        if not content:
            raise ValidationError("参考图不能为空")

        directory = self.character_dir(character_id)
        if not directory.is_dir():
            raise NotFoundError(f"角色不存在：{character_id}")

        ref_dir = (directory / "ref").resolve()
        ref_dir.mkdir(exist_ok=True)
        target = (ref_dir / Path(raw).name).resolve()
        if target.parent != ref_dir:
            raise PathSecurityError("参考图路径越出了 ref 目录")
        atomic_write_bytes(target, content)

        relative = f"ref/{target.name}"
        data = self.get(character_id)
        refs = list(data.get("ref_images") or [])
        if relative not in refs:
            refs.append(relative)
        data["ref_images"] = refs
        data["updated_at"] = models.now_iso()
        atomic_write_json(directory / "character.json", data)
        return _normalize_character(data)

    # ------------------------------------------------------------------ 草稿 / 预览

    def save_temp_ref(
        self,
        filename: str,
        content: bytes,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """保存临时参考图到 characters/_drafts/ref-<uuid>.<ext>。"""
        if len(content) > MAX_REF_BYTES:
            raise ValidationError("参考图不能超过 10MB")
        raw = str(filename or "").strip()
        if not raw or raw in {".", ".."}:
            raise ValidationError("参考图文件名不能为空")
        if "/" in raw or "\\" in raw or ".." in raw:
            raise ValidationError("参考图文件名不能包含路径分隔符或 ..")
        if any(char in WINDOWS_BAD_CHARS or ord(char) < 32 for char in raw):
            raise ValidationError("参考图文件名包含非法字符")
        suffix = Path(raw).suffix.lower()
        if suffix not in REF_SUFFIXES:
            raise ValidationError("参考图只支持 png / jpg / webp 格式")
        if content_type and content_type.lower().startswith("text/"):
            raise ValidationError("参考图只支持 png / jpg / webp 格式")
        if not content:
            raise ValidationError("参考图不能为空")

        drafts = self.drafts_dir(create=True)
        name = f"ref-{uuid.uuid4().hex}{suffix}"
        target = (drafts / name).resolve()
        if target.parent != drafts:
            raise PathSecurityError("临时参考图路径越出了 _drafts 目录")
        atomic_write_bytes(target, content)
        relative = f"characters/_drafts/{name}"
        return {"path": relative, "ref_image": relative, "image": relative}

    def save_voice_draft(
        self, draft_id: str, content: bytes, meta: dict[str, Any]
    ) -> dict[str, Any]:
        """保存试音草稿：characters/_drafts/voice/<draft_id>.wav + .json。"""
        if not content:
            raise ValidationError("试音音频不能为空")
        directory = (self.drafts_dir(create=True) / "voice").resolve()
        directory.mkdir(parents=True, exist_ok=True)
        target = (directory / f"{draft_id}.wav").resolve()
        if target.parent != directory:
            raise PathSecurityError("试音草稿路径越出了 voice 目录")
        atomic_write_bytes(target, content)
        atomic_write_json(directory / f"{draft_id}.json", meta)
        return {
            "draft_id": draft_id,
            "audio_path": f"characters/_drafts/voice/{target.name}",
        }

    def resolve_voice_draft(self, value: str) -> Path:
        """把 characters/_drafts/voice/<file> 解析成真实路径。"""
        text = _text(value).replace("\\", "/")
        if not text:
            raise ValidationError("试音草稿不能为空")
        if text.startswith("characters/"):
            candidate = resolve_in_root(self.root, text, "试音草稿")
        else:
            candidate = resolve_in_root(self.characters_root, text, "试音草稿")
        directory = (self.drafts_dir() / "voice").resolve()
        if candidate.parent != directory:
            raise PathSecurityError("试音草稿必须位于 characters/_drafts/voice 目录")
        if candidate.suffix.lower() != ".wav":
            raise ValidationError("试音草稿只支持 wav 格式")
        if not candidate.is_file():
            raise ValidationError(f"试音草稿不存在：{value}")
        return candidate

    def _style_prompt(self, client: Any, art_style: str | None) -> str:
        if not _text(art_style):
            return ""
        styles: Any = []
        try:
            if hasattr(client, "styles"):
                styles = client.styles()
        except Exception:  # noqa: BLE001 - 画风取不到时退回 art_style id
            styles = []
        if isinstance(styles, dict):
            styles = styles.get("styles") or styles.get("data") or []
        if isinstance(styles, list):
            for entry in styles:
                if not isinstance(entry, dict):
                    continue
                style_id = _text(entry.get("id"))
                if style_id != art_style:
                    continue
                return (
                    _text(entry.get("prompt"))
                    or _text(entry.get("description"))
                    or _text(entry.get("name"))
                    or style_id
                )
        return _text(art_style)

    def _wait_preview(self, client: Any, task_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + PREVIEW_TIMEOUT_SECONDS
        while True:
            task = client.get_task(task_id)
            if not isinstance(task, dict):
                raise CloudError("云端返回的任务状态无法解析", 502)
            status = str(task.get("status") or "").lower()
            if status == "done":
                return task
            if status == "failed":
                message = _text(task.get("error") or task.get("message")) or "云端生成失败"
                raise CloudError(message, 502)
            if status == "cancelled":
                raise CloudError("角色预览任务已取消", 502)
            if time.monotonic() >= deadline:
                raise CloudError("角色预览生成超时（180 秒），请稍后重试", 504)
            time.sleep(PREVIEW_POLL_SECONDS)

    def _preview_ref_b64(self, value: str | None) -> str | None:
        text = _text(value)
        if not text:
            return None
        if text.startswith("data:"):
            if "," not in text:
                raise ValidationError("参考图 data URL 格式不正确")
            try:
                content = base64.b64decode(text.split(",", 1)[1], validate=True)
            except Exception as exc:  # noqa: BLE001
                raise ValidationError("参考图 data URL 无法解码") from exc
        else:
            source = self.resolve_draft(text, "参考图")
            content = source.read_bytes()
        if len(content) > MAX_REF_BYTES:
            raise ValidationError("参考图不能超过 10MB")
        if not content:
            raise ValidationError("参考图不能为空")
        return base64.b64encode(content).decode("ascii")

    def preview(
        self,
        *,
        name_cn: str,
        species_type: str = "other",
        species_name: str = "",
        gender: str = "unspecified",
        age_group: str = "unspecified",
        personality: str = "",
        appearance: str = "",
        voice_style: str | None = None,
        origin_type: str,
        art_style: str | None,
        ref_image: str | None,
        client: Any,
    ) -> dict[str, Any]:
        """同步调用云端 image 任务生成角色设计图草稿。"""
        profile = validate_profile(
            {
                "name_cn": name_cn,
                "species_type": species_type,
                "species_name": species_name,
                "gender": gender,
                "age_group": age_group,
                "personality": personality,
                "appearance": appearance,
                "voice_style": voice_style,
            }
        )
        if origin_type not in ORIGIN_TYPES:
            raise ValidationError("角色来源只能是 original（原创）或 existing（已有）")
        style = _text(art_style) or None
        if origin_type == "original" and not style:
            raise ValidationError("原创角色必须选择画风（art_style）")
        if origin_type == "existing" and not _text(ref_image):
            raise ValidationError("已有角色预览需要参考图")

        ref_b64 = self._preview_ref_b64(ref_image)
        style_prompt = self._style_prompt(client, style)
        if origin_type == "original":
            # 原创角色只出一张「多视角角色参考表」。
            subject = "，".join(
                [f"角色名：{_text(name_cn)}", *image_phrases(profile)]
            )
            prompt = build_character_sheet_prompt(
                subject, style_prompt, has_reference=bool(ref_b64)
            )
        else:
            # 已有角色保留单图预览能力（前端不再调用，接口能力保留）。
            prompt = ", ".join(
                item
                for item in (
                    style_prompt,
                    *image_phrases(profile),
                    PREVIEW_PROMPT_SUFFIX,
                )
                if item
            )
        page: dict[str, Any] = {"number": 1, "image_prompt": prompt}
        if ref_b64:
            page["ref_image_b64"] = ref_b64

        try:
            created = client.create_task("image", {"pages": [page]})
            if not isinstance(created, dict):
                raise CloudError("云端创建任务后返回的数据无法解析", 502)
            task_id = created.get("task_id") or created.get("id")
            if not task_id:
                raise CloudError("云端创建任务后没有返回任务 ID", 502)
            finished = self._wait_preview(client, str(task_id))
            asset_names: list[str] = []
            result = finished.get("result")
            raw_assets = result.get("assets") if isinstance(result, dict) else None
            if not raw_assets:
                raw_assets = finished.get("assets")
            for entry in raw_assets or []:
                if isinstance(entry, dict):
                    name = entry.get("name") or entry.get("filename")
                else:
                    name = entry
                if name:
                    asset_names.append(str(name))
            if not asset_names:
                raise CloudError("云端没有返回角色图片，请稍后重试", 502)
            content, _media_type = client.get_asset(str(task_id), asset_names[0])
        except CloudError as exc:
            raise CloudError(f"角色预览生成失败：{exc.message}", exc.status_code) from None
        except Exception as exc:  # noqa: BLE001 - 统一转成中文错误
            raise CloudError(f"角色预览生成失败：{exc}", 502) from None

        if not content:
            raise CloudError("云端返回的角色图片为空，请稍后重试", 502)
        draft_id = uuid.uuid4().hex
        drafts = self.drafts_dir(create=True)
        target = (drafts / f"{draft_id}.png").resolve()
        if target.parent != drafts:
            raise PathSecurityError("角色草稿路径越出了 _drafts 目录")
        atomic_write_bytes(target, content)
        return {
            "draft_id": draft_id,
            "image": f"characters/_drafts/{draft_id}.png",
        }
