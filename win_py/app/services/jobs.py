"""进程内生成任务状态：只依赖 threading，不引入队列库。

任务状态机：pending → running → done | failed | cancelled。
线程安全由一把 `threading.RLock` 保证；对外只暴露固定字段。
"""

from __future__ import annotations

import copy
import threading
import uuid
from typing import Any

JOB_STATUSES = {"pending", "running", "done", "failed", "cancelled"}
JOB_VIEW_FIELDS = (
    "id",
    "kind",
    "status",
    "progress",
    "message",
    "pages_done",
    "pages_failed",
    "total",
)

ACTIVE_JOB_STATUSES = {"pending", "running"}


class JobManager:
    """保存本进程内的生成任务；服务重启后自动清空。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}

    def create(
        self,
        kind: str,
        *,
        project_id: str,
        total: int,
        message: str = "任务已排队",
    ) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        job: dict[str, Any] = {
            "id": job_id,
            "kind": str(kind),
            "status": "pending",
            "progress": 0,
            "message": message,
            "pages_done": [],
            "pages_failed": [],
            "project_id": str(project_id),
            "total": int(total),
        }
        with self._lock:
            self._jobs[job_id] = job
        return self.snapshot(job_id) or {}

    def snapshot(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return {key: copy.deepcopy(job.get(key)) for key in JOB_VIEW_FIELDS}

    def get(self, job_id: str) -> dict[str, Any] | None:
        return self.snapshot(job_id)

    def list_active(self, project_id: str) -> list[dict[str, Any]]:
        """返回该项目仍在 pending/running 的任务快照，按创建顺序。"""
        target = str(project_id)
        with self._lock:
            job_ids = [
                job_id
                for job_id, job in self._jobs.items()
                if job.get("project_id") == target
                and job.get("status") in ACTIVE_JOB_STATUSES
            ]
        return [snapshot for job_id in job_ids if (snapshot := self.snapshot(job_id))]

    def update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, value in fields.items():
                job[key] = value

    def start(self, job_id: str, message: str = "正在生成") -> None:
        self.update(job_id, status="running", progress=max(1, self._progress(job_id)), message=message)

    def set_progress(self, job_id: str, progress: int, message: str | None = None) -> None:
        value = max(0, min(100, int(progress)))
        fields: dict[str, Any] = {"progress": value}
        if message is not None:
            fields["message"] = message
        self.update(job_id, **fields)

    def page_done(self, job_id: str, number: int) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            done = job.setdefault("pages_done", [])
            if number not in done:
                done.append(int(number))
            total = max(1, int(job.get("total") or 1))
            completed = len(done) + len(job.setdefault("pages_failed", []))
            job["progress"] = min(99, max(int(job.get("progress") or 0), 5 + int(90 * completed / total)))

    def page_failed(self, job_id: str, number: int) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            failed = job.setdefault("pages_failed", [])
            if number not in failed:
                failed.append(int(number))
            total = max(1, int(job.get("total") or 1))
            completed = len(job.setdefault("pages_done", [])) + len(failed)
            job["progress"] = min(99, max(int(job.get("progress") or 0), 5 + int(90 * completed / total)))

    def finish(self, job_id: str, status: str, message: str) -> None:
        if status not in JOB_STATUSES:
            status = "failed"
        progress = 100 if status == "done" else self._progress(job_id)
        self.update(job_id, status=status, message=str(message), progress=progress)

    def _progress(self, job_id: str) -> int:
        with self._lock:
            job = self._jobs.get(job_id)
            return int((job or {}).get("progress") or 0)
