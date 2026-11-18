from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from .. import models
from ..errors import NotFoundError
from ..services import generation

router = APIRouter(tags=["generation"])


@router.post("/projects/{project_id}/generate/outline")
def generate_outline(
    project_id: str,
    payload: models.OutlineGenerateRequest,
    request: Request,
) -> dict[str, Any]:
    return generation.generate_outline(request.app.state, project_id, payload)


@router.post("/projects/{project_id}/generate/images", status_code=202)
def generate_images(
    project_id: str,
    request: Request,
    payload: models.GenerationRequest | None = None,
) -> dict[str, str]:
    store = request.app.state.projects
    book = store.get_project(project_id)
    include_cover = bool(payload.include_cover) if payload else False
    raw_numbers = payload.numbers if payload else None
    numbers = generation.validate_numbers(book, raw_numbers, include_cover)
    job_id = generation.start_image_job(
        request.app.state, project_id, numbers, include_cover
    )
    return {"job_id": job_id}


@router.post("/projects/{project_id}/generate/audio", status_code=202)
def generate_audio(
    project_id: str,
    request: Request,
    payload: models.GenerationRequest | None = None,
) -> dict[str, str]:
    store = request.app.state.projects
    book = store.get_project(project_id)
    numbers = generation.validate_numbers(book, payload.numbers if payload else None)
    job_id = generation.start_audio_job(request.app.state, project_id, numbers)
    return {"job_id": job_id}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request) -> dict[str, Any]:
    job = request.app.state.jobs.get(job_id)
    if job is None:
        raise NotFoundError(f"任务不存在：{job_id}")
    return job


@router.get("/projects/{project_id}/jobs")
def list_project_jobs(project_id: str, request: Request) -> dict[str, Any]:
    return {"jobs": request.app.state.jobs.list_active(project_id)}
