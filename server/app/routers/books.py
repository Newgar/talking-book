"""大纲与单页提示词。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..billing import credits, system_settings, usage
from ..config import settings
from ..db import get_db, get_price
from ..models import Task, TaskStatus, TaskType, User
from ..orchestrator.outline import generate_outline
from ..orchestrator.prompt import rebuild_prompt
from ..providers import ProviderError, build_chat_provider, newapi_admin
from ..providers.newapi import start_usage_collection
from ..security import get_current_user
from ..tasks.queue import prepare_task

router = APIRouter(prefix="/books", tags=["books"])


class OutlineIn(BaseModel):
    theme: str = Field(default="动物园的一天", max_length=200)
    page_count: int = Field(default=4, ge=3, le=30)
    characters: list[dict] = Field(default_factory=list)
    style: dict | None = None


class PromptIn(BaseModel):
    page: dict | None = None
    style: dict | None = None
    character: dict | None = None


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


@router.post("/prompt")
def prompt(body: PromptIn, _user: User = Depends(get_current_user)) -> dict:
    page = body.page if isinstance(body.page, dict) else {}
    return {"image_prompt": rebuild_prompt(page, body.style, body.character)}
