"""任务创建、查询、资源下载与取消。"""

from __future__ import annotations

import mimetypes

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..billing import credits
from ..db import get_db
from ..models import Task, TaskStatus, TaskType, User, task_public, utcnow
from ..security import get_current_user
from ..tasks import store
from ..tasks.queue import prepare_task, task_queue

router = APIRouter(prefix="/tasks", tags=["tasks"])

_CHUNK = 64 * 1024


class TaskIn(BaseModel):
    type: str = Field(min_length=1, max_length=20)
    payload: dict = Field(default_factory=dict)


@router.post("")
async def create_task(
    body: TaskIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    task_type = body.type.strip().lower()
    if task_type not in TaskType.ALL:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的任务类型：{body.type}",
        )
    try:
        task, cost = prepare_task(db, user.id, task_type, body.payload or {})
    except credits.InsufficientCredits as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from exc
    except credits.CreditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await task_queue.put(task.id)
    return {
        "task_id": task.id,
        "type": task.type,
        "status": task.status,
        "reserved": cost,
        "balance": credits.balance_of(user.id),
    }


def _owned_task(db: Session, task_id: str, user: User) -> Task:
    task = db.get(Task, task_id)
    if task is None or task.user_id != user.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@router.get("/{task_id}")
def get_task(
    task_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    return task_public(_owned_task(db, task_id, user))


@router.get("/{task_id}/assets/{name}")
def get_asset(
    task_id: str,
    name: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _owned_task(db, task_id, user)
    try:
        path = store.asset_path(task_id, name)
    except store.AssetError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    size = path.stat().st_size

    def iter_file():
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(_CHUNK)
                if not chunk:
                    break
                yield chunk

    return StreamingResponse(
        iter_file(),
        media_type=media_type,
        headers={
            "Content-Length": str(size),
            "Content-Disposition": f'attachment; filename="{path.name}"',
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.post("/{task_id}/cancel")
def cancel_task(
    task_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    task = _owned_task(db, task_id, user)
    outcome = db.execute(
        update(Task)
        .where(
            Task.id == task_id,
            Task.user_id == user.id,
            Task.status.in_((TaskStatus.PENDING, TaskStatus.RUNNING)),
            Task.settled == 0,
        )
        .values(
            status=TaskStatus.CANCELLED,
            progress=min(task.progress, 99),
            updated_at=utcnow(),
        )
    )
    db.commit()
    if outcome.rowcount == 0:
        raise HTTPException(status_code=409, detail="任务已结束，无法取消")
    try:
        credits.refund(user.id, task.id, "任务取消退款")
    except credits.CreditError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.refresh(task)
    return {
        "task_id": task.id,
        "status": task.status,
        "refunded": task.reserved,
        "balance": credits.balance_of(user.id),
    }
