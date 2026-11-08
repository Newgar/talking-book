"""大纲、单页内容重写与提示词拼接。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..billing import credits, pricing, system_settings, usage
from ..config import settings
from ..db import get_db, get_price
from ..models import Task, TaskStatus, TaskType, User
from ..orchestrator.outline import generate_outline
from ..orchestrator.page import (
    generate_image_prompt,
    generate_page,
    generate_visual_description,
)
from ..orchestrator.prompt import compose_image_prompt
from ..providers import ProviderError, build_chat_provider, newapi_admin
from ..providers.newapi import start_usage_collection
from ..security import get_current_user
from ..tasks.queue import prepare_task

router = APIRouter(prefix="/books", tags=["books"])


class OutlineIn(BaseModel):
    theme: str = Field(default="动物园的一天", max_length=500)
    page_count: int = Field(default=4, ge=3, le=30)
    characters: list[dict] = Field(default_factory=list)
    style: dict | None = None


class PromptIn(BaseModel):
    page: dict | None = None
    style: dict | None = None
    character: dict | None = None
    characters: list[dict] = Field(default_factory=list)


class PageIn(BaseModel):
    mode: str = Field(default="content", pattern="^(content|prompt|visual)$")
    theme: str = Field(default="", max_length=200)
    page_number: int = Field(default=1, ge=1, le=30)
    page_count: int = Field(default=1, ge=1, le=30)
    characters: list[dict] = Field(default_factory=list)
    style: dict | None = None
    current: dict | None = None
    replacement: dict | None = None
    existing_words: list[str] = Field(default_factory=list)


@router.post("/outline")
def outline(body: OutlineIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    payload = body.model_dump()
    try:
        task, cost = prepare_task(db, user.id, TaskType.OUTLINE, payload)
    except credits.InsufficientCredits as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except credits.CreditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    actual = cost
    try:
        api_key: str | None = None
        if not settings.mock_providers:
            newapi_admin.ensure_user_token(user, db)
            api_key = user.newapi_token_key
        sink = start_usage_collection()
        model = system_settings.text_model(db)
        result = generate_outline(
            theme=body.theme,
            page_count=body.page_count,
            characters=body.characters,
            style=body.style,
            chat=(
                build_chat_provider(api_key=api_key, model=model)
                if model
                else (
                    build_chat_provider(api_key=api_key)
                    if api_key
                    else build_chat_provider()
                )
            ),
        )
        _unit, unit_price = get_price(db, TaskType.OUTLINE)
        actual, usage_entries = usage.resolve_usage(
            sink,
            task_type=TaskType.OUTLINE,
            units=body.page_count,
            unit_price=unit_price,
            reserved=cost,
            ratio=system_settings.points_per_yuan(db),
        )
        credits.settle(user.id, task.id, actual, "文本生成", usage=usage_entries)
    except (ProviderError, ValueError) as exc:
        _mark_failed(db, task, str(exc))
        raise HTTPException(status_code=502, detail=f"大纲生成失败：{exc}") from exc
    except newapi_admin.NewAPIError as exc:
        _mark_failed(db, task, "用户模型令牌初始化失败")
        raise HTTPException(
            status_code=502, detail=f"大纲生成失败：用户模型令牌初始化失败（{exc}）"
        ) from exc
    except credits.CreditError as exc:
        _mark_failed(db, task, str(exc))
        raise HTTPException(status_code=402, detail=str(exc)) from exc

    db.refresh(task)
    task.status = TaskStatus.DONE
    task.progress = 100
    import json

    task.result_json = json.dumps(result, ensure_ascii=False)
    task.settled = actual
    db.commit()
    return {
        "task_id": task.id,
        "theme": result["theme"],
        "page_count": result["page_count"],
        "characters": result["characters"],
        "title_cn": result["title_cn"],
        "title_en": result["title_en"],
        "cover": result["cover"],
        "pages": result["pages"],
        "reserved": cost,
        "settled": actual,
        "balance": credits.balance_of(user.id),
    }


def _mark_failed(db: Session, task: Task, message: str) -> None:
    try:
        credits.refund(task.user_id, task.id, "文本生成失败退款")
    except credits.CreditError:
        pass
    db.refresh(task)
    task.status = TaskStatus.FAILED
    task.error = message[:500]
    db.commit()


@router.post("/page")
def page(
    body: PageIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    payload = body.model_dump()
    try:
        task, cost = prepare_task(db, user.id, TaskType.PROMPT, payload)
    except credits.InsufficientCredits as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except credits.CreditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    actual = cost
    try:
        api_key: str | None = None
        if not settings.mock_providers:
            newapi_admin.ensure_user_token(user, db)
            api_key = user.newapi_token_key
        sink = start_usage_collection()
        model = system_settings.text_model(db)
        chat = (
            build_chat_provider(api_key=api_key, model=model)
            if model
            else (
                build_chat_provider(api_key=api_key)
                if api_key
                else build_chat_provider()
            )
        )
        if body.mode == "prompt":
            result = {
                "mode": "prompt",
                "image_prompt": generate_image_prompt(
                    page=body.current if isinstance(body.current, dict) else {},
                    characters=body.characters,
                    style=body.style,
                    chat=chat,
                ),
            }
        elif body.mode == "visual":
            visual = generate_visual_description(
                theme=body.theme,
                page_number=body.page_number,
                page_count=body.page_count,
                characters=body.characters,
                style=body.style,
                current=body.current,
                chat=chat,
            )
            result = {
                "mode": "visual",
                "visual_description": visual["visual_description"],
                "image_prompt": visual["image_prompt"],
            }
        else:
            result = {
                "mode": "content",
                "page": generate_page(
                    theme=body.theme,
                    page_number=body.page_number,
                    page_count=body.page_count,
                    characters=body.characters,
                    style=body.style,
                    current=body.current,
                    replacement=body.replacement,
                    chat=chat,
                    existing_words=body.existing_words,
                ),
            }

        _unit, unit_price = get_price(db, pricing.price_kind(TaskType.PROMPT))
        actual, usage_entries = usage.resolve_usage(
            sink,
            task_type=TaskType.PROMPT,
            units=0.0005,
            unit_price=unit_price,
            reserved=cost,
            ratio=system_settings.points_per_yuan(db),
        )
        credits.settle(user.id, task.id, actual, "文本生成", usage=usage_entries)
    except (ProviderError, ValueError) as exc:
        _mark_failed(db, task, str(exc))
        raise HTTPException(status_code=502, detail=f"单页重写失败：{exc}") from exc
    except newapi_admin.NewAPIError as exc:
        _mark_failed(db, task, "用户模型令牌初始化失败")
        raise HTTPException(
            status_code=502, detail=f"单页重写失败：用户模型令牌初始化失败（{exc}）"
        ) from exc
    except credits.CreditError as exc:
        _mark_failed(db, task, str(exc))
        raise HTTPException(status_code=402, detail=str(exc)) from exc

    db.refresh(task)
    task.status = TaskStatus.DONE
    task.progress = 100
    import json

    task.result_json = json.dumps(result, ensure_ascii=False)
    task.settled = actual
    db.commit()

    result["charged_points"] = actual
    result["balance"] = credits.balance_of(user.id)
    return result


@router.post("/prompt")
def prompt(body: PromptIn, _user: User = Depends(get_current_user)) -> dict:
    page = body.page if isinstance(body.page, dict) else {}
    if body.characters:
        characters = [item for item in body.characters if isinstance(item, dict)]
    elif body.character:
        characters = [body.character]
    else:
        characters = []
    subject = (
        page.get("visual_description") or page.get("image_prompt") or ""
    )
    return {
        "image_prompt": compose_image_prompt(subject, body.style, characters)
    }
