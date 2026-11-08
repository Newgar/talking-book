"""本地项目仓库：books/<id>/book.json + pages/ + audio/。

所有写操作都走临时文件 + os.replace，避免断电/崩溃留下半个 JSON。
所有外部传入的相对路径都会 resolve()，越过项目根目录一律拒绝。
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import secrets
import shutil
import tempfile
from pathlib import Path, PureWindowsPath
from typing import Any

from .. import models
from ..errors import (
    ConflictError,
    NotFoundError,
    PathSecurityError,
    ValidationError,
)

PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
WINDOWS_BAD_CHARS = set('<>:"|?*')
MAX_PATH_LENGTH = 260

#: 删除时先把目录改名为带此后缀的回收站目录，再尽力清理。
TRASH_SUFFIX = ".__deleted__"

logger = logging.getLogger("diandushu.store")


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """在同一目录写临时文件，再原子替换目标文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        try:
            temp.unlink(missing_ok=True)
        finally:
            raise


def atomic_write_json(path: Path, data: Any) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    atomic_write_bytes(Path(path), payload.encode("utf-8"))


def read_json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValidationError(f"{Path(path).name} 不是合法 JSON：{exc}") from exc


def load_or_create_token(path: Path) -> str:
    path = Path(path)
    if path.is_file():
        token = path.read_text(encoding="utf-8").strip()
        if len(token) >= 16:
            return token
    token = secrets.token_urlsafe(32)
    atomic_write_bytes(path, token.encode("utf-8"))
    return token


def resolve_in_root(root: Path, value: str, label: str = "路径") -> Path:
    """把相对路径解析到 root 内；绝对路径、盘符、UNC、`..` 全部拒绝。"""
    root = Path(root).resolve()
    if not isinstance(value, str) or not value.strip():
        raise PathSecurityError(f"{label}不能为空")
    if len(value) > MAX_PATH_LENGTH:
        raise PathSecurityError(f"{label}过长（最多 {MAX_PATH_LENGTH} 个字符）")

    text = value.strip()
    if text.startswith(("/", "\\")):
        raise PathSecurityError(f"{label}必须是项目内的相对路径：{value}")
    windows_path = PureWindowsPath(text)
    if windows_path.drive or windows_path.root:
        raise PathSecurityError(f"{label}不能使用绝对路径或盘符：{value}")

    normalized = text.replace("\\", "/")
    parts = normalized.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise PathSecurityError(f"{label}不能包含 ..、. 或空目录：{value}")
    if any(char in WINDOWS_BAD_CHARS for char in normalized):
        raise PathSecurityError(f"{label}包含 Windows 保留字符：{value}")

    candidate = (root / normalized).resolve()
    if candidate != root and root not in candidate.parents:
        raise PathSecurityError(f"{label}越出了项目目录：{value}")
    return candidate


def _project_id(value: str) -> str:
    if not isinstance(value, str) or not PROJECT_ID_RE.fullmatch(value) or len(value) > 64:
        raise ValidationError(f"项目 ID 不合法：{value}")
    return value


def _normalize_character_ids(value: Any) -> list[str]:
    """去空、去重、截断到 4 个，用于内容变化比较。"""
    ids: list[str] = []
    for raw in value or []:
        cid = str(raw).strip()
        if cid and cid not in ids:
            ids.append(cid)
    return ids[:4]


def _content_changed(
    page: dict[str, Any], values: dict[str, Any], content_fields: set[str]
) -> bool:
    """判断补丁中的内容字段是否相对当前页真实发生变化。"""
    for key in content_fields:
        if key not in values:
            continue
        new_value = values[key]
        if key == "character_ids":
            if _normalize_character_ids(new_value) != _normalize_character_ids(
                page.get("character_ids")
            ):
                return True
        elif str(new_value).strip() != str(page.get(key) or "").strip():
            return True
    return False


class SettingsStore:
    """data/settings.json 的读写；缺省值可用环境变量覆盖。"""

    DEFAULT_KEYS = ("cloud_base_url", "concurrency", "default_template")

    def __init__(self, root: Path, defaults: dict[str, Any] | None = None) -> None:
        self.root = Path(root).resolve()
        self.path = self.root / "settings.json"
        self.defaults = {
            "cloud_base_url": "http://127.0.0.1:8000/api/v1",
            "concurrency": 2,
            "default_template": "peppa-zoo",
        }
        if defaults:
            self.defaults.update(defaults)

    def get(self) -> dict[str, Any]:
        data = copy.deepcopy(self.defaults)
        if self.path.is_file():
            stored = read_json(self.path)
            if isinstance(stored, dict):
                for key in self.DEFAULT_KEYS:
                    if key in stored:
                        data[key] = stored[key]
        return data

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        unknown = sorted(set(patch) - set(self.DEFAULT_KEYS))
        if unknown:
            raise ValidationError(f"不支持的设置项：{', '.join(unknown)}")
        data = self.get()
        for key, value in patch.items():
            if value is None:
                continue
            data[key] = value

        base = str(data["cloud_base_url"]).strip().rstrip("/")
        if not (base.startswith("http://") or base.startswith("https://")):
            raise ValidationError("云地址必须以 http:// 或 https:// 开头")
        data["cloud_base_url"] = base

        try:
            concurrency = int(data["concurrency"])
        except (TypeError, ValueError) as exc:
            raise ValidationError("并发数必须是 1–16 的整数") from exc
        if not 1 <= concurrency <= 16:
            raise ValidationError("并发数必须在 1–16 之间")
        data["concurrency"] = concurrency

        template = str(data["default_template"]).strip()
        if not re.fullmatch(models.SLUG_PATTERN, template):
            raise ValidationError("默认模板 ID 只能包含小写字母、数字和连字符")
        data["default_template"] = template

        atomic_write_json(self.path, {key: data[key] for key in self.DEFAULT_KEYS})
        return data


class LibraryStore:
    """项目库。root 是 data 目录，项目位于 root/books/<id>/。"""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.books_root = (self.root / "books").resolve()

    # ------------------------------------------------------------------ 路径

    def project_dir(self, project_id: str) -> Path:
        pid = _project_id(project_id)
        path = (self.books_root / pid).resolve()
        if path.parent != self.books_root:
            raise PathSecurityError("项目路径越出了 books 目录")
        return path

    def book_path(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "book.json"

    def resolve_project_path(self, project_id: str, relative: str, label: str = "路径") -> Path:
        return resolve_in_root(self.project_dir(project_id), relative, label)

    def _validate_assets(self, project_id: str, book: dict[str, Any]) -> None:
        root = self.project_dir(project_id)
        pages = book.get("pages") if isinstance(book.get("pages"), list) else []
        for page in pages:
            if not isinstance(page, dict):
                continue
            for field in ("image", "audio"):
                value = page.get(field)
                if value in (None, ""):
                    continue
                try:
                    resolve_in_root(root, value, f"第 {page.get('number', '?')} 页 {field} 路径")
                except PathSecurityError as exc:
                    raise PathSecurityError(exc.message) from exc

    # ------------------------------------------------------------------ 项目

    def exists(self, project_id: str) -> bool:
        try:
            return self.book_path(project_id).is_file()
        except ValidationError:
            return False

    def list_projects(self) -> list[dict[str, Any]]:
        if not self.books_root.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for directory in sorted(self.books_root.iterdir()):
            if not directory.is_dir():
                continue
            if TRASH_SUFFIX in directory.name:
                continue
            book_file = directory / "book.json"
            if not book_file.is_file():
                continue
            try:
                book = read_json(book_file)
            except ValidationError:
                continue
            meta = book.get("meta") or {}
            items.append(
                {
                    "id": meta.get("id") or directory.name,
                    "title_cn": meta.get("title_cn", ""),
                    "title_en": meta.get("title_en", ""),
                    "theme": meta.get("theme", ""),
                    "cover_image": (book.get("cover") or {}).get("image", ""),
                    "page_count": meta.get("page_count", 0),
                    "template_id": meta.get("template_id", ""),
                    "template_version": meta.get("template_version", 1),
                    "style_id": meta.get("style_id", ""),
                    "created_at": meta.get("created_at", ""),
                    "path": str(directory),
                }
            )
        return items

    def create_project(
        self,
        *,
        title_cn: str = "",
        title_en: str = "",
        theme: str = "",
        page_count: int = 20,
        template_id: str = "peppa-zoo",
        template_version: int = 1,
        style_id: str = "default",
        characters: list[dict[str, str]] | None = None,
        style: dict[str, Any] | None = None,
        art_style: dict[str, Any] | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        pid = _project_id(project_id) if project_id else models.project_id()
        directory = self.project_dir(pid)
        if directory.exists():
            raise ConflictError(f"项目已存在：{pid}")
        directory.mkdir(parents=True, exist_ok=False)
        for name in ("pages", "audio", "export"):
            (directory / name).mkdir(exist_ok=True)

        try:
            book = models.build_book(
                project_id=pid,
                title_cn=title_cn,
                title_en=title_en,
                theme=theme,
                page_count=page_count,
                template_id=template_id,
                template_version=template_version,
                style_id=style_id,
                style=style,
                characters=characters,
                art_style=art_style,
            )
            self.save_book(pid, book)
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return book

    def get_project(self, project_id: str) -> dict[str, Any]:
        path = self.book_path(project_id)
        if not path.is_file():
            raise NotFoundError(f"项目不存在：{project_id}")
        book = read_json(path)
        if not isinstance(book, dict):
            raise ValidationError("book.json 结构不正确")
        # 读取时只做内存迁移，下次保存再落盘为 v3。
        return models.migrate_v2_to_v3(book)

    def save_book(self, project_id: str, book: dict[str, Any]) -> dict[str, Any]:
        pid = _project_id(project_id)
        models.migrate_v2_to_v3(book)
        self._validate_assets(pid, book)
        models.validate_book(book)
        meta_id = (book.get("meta") or {}).get("id")
        if meta_id != pid:
            raise ValidationError(f"book.json 的 meta.id（{meta_id}）与项目 ID（{pid}）不一致")
        directory = self.project_dir(pid)
        if not directory.is_dir():
            raise NotFoundError(f"项目不存在：{pid}")
        (directory / "pages").mkdir(exist_ok=True)
        (directory / "audio").mkdir(exist_ok=True)
        atomic_write_json(directory / "book.json", book)
        return book

    def update_project(self, project_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        book = self.get_project(project_id)
        meta = book["meta"]
        allowed = {"title_cn", "title_en", "page_count", "template_id", "template_version", "style_id"}
        unknown = sorted(set(patch) - allowed)
        if unknown:
            raise ValidationError(f"不能更新的字段：{', '.join(unknown)}")

        for key, value in patch.items():
            if value is not None:
                meta[key] = value

        page_count = int(meta["page_count"])
        pages = book["pages"]
        if len(pages) > page_count:
            book["pages"] = pages[:page_count]
        elif len(pages) < page_count:
            character_id = book["characters"][0]["id"] if book.get("characters") else "peppa"
            for number in range(len(pages) + 1, page_count + 1):
                pages.append(models.new_page(number, [character_id]))

        return self.save_book(project_id, book)

    def cleanup_trash(self) -> None:
        """尽力清理上次删除失败遗留的回收站目录。"""
        if not self.books_root.is_dir():
            return
        for entry in self.books_root.iterdir():
            if entry.is_dir() and TRASH_SUFFIX in entry.name:
                shutil.rmtree(entry, ignore_errors=True)

    def delete_project(self, project_id: str) -> None:
        directory = self.project_dir(project_id)
        if not directory.is_dir():
            raise NotFoundError(f"项目不存在：{project_id}")
        self.cleanup_trash()
        # 先原子改名：成功即视为删除成功，避免删到一半留下空壳目录。
        trash = directory.with_name(
            f"{directory.name}{TRASH_SUFFIX}{secrets.token_hex(4)}"
        )
        try:
            directory.rename(trash)
        except PermissionError as exc:
            raise ConflictError(
                "项目文件正在被其他程序占用（例如图片或文档已打开），请关闭后重试"
            ) from exc
        except OSError as exc:
            raise ConflictError(f"无法删除项目：{exc}") from exc
        try:
            shutil.rmtree(trash, ignore_errors=True)
        except OSError as exc:  # ignore_errors 通常不会抛，兜底
            logger.warning("回收站清理失败：%s（%s）", trash.name, exc)

    def update_page(self, project_id: str, number: int, patch: dict[str, Any]) -> dict[str, Any]:
        book = self.get_project(project_id)
        if not 1 <= number <= len(book["pages"]):
            raise NotFoundError(f"第 {number} 页不存在")
        page = book["pages"][number - 1]

        allowed = {
            "character_ids",
            "word_cn",
            "word_en",
            "visual_description",
            "image_prompt",
            "transcript_cn",
            "image",
            "audio",
            "status",
        }
        unknown = sorted(set(patch) - allowed)
        if unknown:
            raise ValidationError(f"不能更新的页面字段：{', '.join(unknown)}")

        values = {key: value for key, value in patch.items() if value is not None}

        # 内容真正变化后旧图旧音才失效：清空资源并重置状态。
        content_fields = {
            "character_ids",
            "word_cn",
            "word_en",
            "visual_description",
            "transcript_cn",
        }
        if _content_changed(page, values, content_fields):
            page["image"] = ""
            page["audio"] = ""
            status = dict(page.get("status") or {})
            status["image"] = "pending"
            status["audio"] = "pending"
            page["status"] = status

        known_characters = {item["id"] for item in book.get("characters") or []}
        for key, value in values.items():
            if key == "status" and isinstance(value, dict):
                merged = dict(page.get("status") or {})
                merged.update({k: v for k, v in value.items() if v is not None})
                page["status"] = merged
            elif key == "character_ids":
                ids: list[str] = []
                for raw in value:
                    cid = str(raw).strip()
                    if cid and cid not in ids:
                        ids.append(cid)
                if not ids:
                    raise ValidationError("每页至少需要 1 个角色")
                if len(ids) > 4:
                    raise ValidationError("每页最多 4 个角色")
                unknown_characters = [cid for cid in ids if cid not in known_characters]
                if unknown_characters:
                    raise ValidationError(
                        f"页面引用了不存在的角色：{', '.join(unknown_characters)}"
                    )
                page["character_ids"] = ids
            elif key in {"word_cn", "word_en"}:
                text = str(value).strip()
                if not text:
                    raise ValidationError("核心单词不能为空")
                page[key] = text[:100]
            else:
                page[key] = value

        book = self.save_book(project_id, book)
        return book["pages"][number - 1]

    def update_page_visual(
        self,
        project_id: str,
        number: int,
        visual_description: str,
        image_prompt: str,
    ) -> dict[str, Any]:
        """重画插图前更新画面描述与提示词。

        只清空旧图并重置图片状态，配音、台词和单词等其它内容保持不变。
        """
        book = self.get_project(project_id)
        if not 1 <= number <= len(book["pages"]):
            raise NotFoundError(f"第 {number} 页不存在")

        visual = str(visual_description or "").strip()
        prompt = str(image_prompt or "").strip()
        if not visual:
            raise ValidationError("画面描述不能为空")
        if len(visual) > 2000:
            raise ValidationError("画面描述不能超过 2000 个字符")
        if len(prompt) > 4000:
            raise ValidationError("生图提示词不能超过 4000 个字符")

        page = book["pages"][number - 1]
        page["visual_description"] = visual
        page["image_prompt"] = prompt
        page["image"] = ""
        status = dict(page.get("status") or {})
        status["image"] = "pending"
        page["status"] = status

        book = self.save_book(project_id, book)
        return book["pages"][number - 1]

    def update_cover(
        self,
        project_id: str,
        patch: dict[str, Any],
        title_cn: str | None = None,
        title_en: str | None = None,
    ) -> dict[str, Any]:
        """更新封面；内容字段变化时旧封面图失效，只改提示词/标题不清图。"""
        book = self.get_project(project_id)
        meta = book["meta"]
        if title_cn is not None:
            meta["title_cn"] = str(title_cn).strip()[:200]
        if title_en is not None:
            meta["title_en"] = str(title_en).strip()[:200]

        cover = book.get("cover")
        if not isinstance(cover, dict):
            all_ids = [
                str(item.get("id"))
                for item in book.get("characters") or []
                if isinstance(item, dict) and item.get("id")
            ][:4]
            cover = {
                "character_ids": all_ids,
                "visual_description": "",
                "image_prompt": "",
                "image": "",
                "status": {"image": "pending"},
            }
            book["cover"] = cover

        allowed = {"character_ids", "visual_description", "image_prompt", "image", "status"}
        unknown = sorted(set(patch) - allowed)
        if unknown:
            raise ValidationError(f"不能更新的封面字段：{', '.join(unknown)}")

        values = {key: value for key, value in patch.items() if value is not None}

        # 只有角色或画面描述真正变化才让旧封面图失效。
        content_fields = {"character_ids", "visual_description"}
        if _content_changed(cover, values, content_fields):
            cover["image"] = ""
            status = dict(cover.get("status") or {})
            status["image"] = "pending"
            cover["status"] = status

        known_characters = {item["id"] for item in book.get("characters") or []}
        for key, value in values.items():
            if key == "status" and isinstance(value, dict):
                merged = dict(cover.get("status") or {})
                merged.update(
                    {k: v for k, v in value.items() if k == "image" and v is not None}
                )
                cover["status"] = merged
            elif key == "character_ids":
                ids: list[str] = []
                for raw in value:
                    cid = str(raw).strip()
                    if cid and cid not in ids:
                        ids.append(cid)
                if not ids:
                    raise ValidationError("封面至少需要 1 个角色")
                if len(ids) > 4:
                    raise ValidationError("封面最多 4 个角色")
                unknown_characters = [cid for cid in ids if cid not in known_characters]
                if unknown_characters:
                    raise ValidationError(
                        f"封面引用了不存在的角色：{', '.join(unknown_characters)}"
                    )
                cover["character_ids"] = ids
            elif key == "visual_description":
                cover[key] = str(value).strip()[:2000]
            elif key == "image_prompt":
                cover[key] = str(value).strip()[:4000]
            else:
                cover[key] = value

        return self.save_book(project_id, book)

    def import_v1(self, project_id: str, content: dict[str, Any]) -> dict[str, Any]:
        book = self.get_project(project_id)
        migrated = models.migrate_v1(book, content)
        return self.save_book(project_id, migrated)
