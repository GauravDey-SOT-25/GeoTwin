import asyncio
import threading
import traceback
from typing import Any, Callable, Coroutine
import uuid

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.spatial import AsyncJob


class JobCancelledError(Exception):
    """Raised when an async pipeline job detects cancel_requested=True."""


class AsyncJobManager:
    """
    MySQL-backed async job manager supporting persistent job tracking,
    progress reporting, cancellation, retries, and startup interrupted-job recovery.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def recover_interrupted_jobs(self) -> int:
        """On server startup, mark stale queued/running jobs from prior process as failed."""
        with SessionLocal() as db:
            stale = db.execute(
                select(AsyncJob).where(AsyncJob.status.in_(["queued", "running"]))
            ).scalars().all()
            for j in stale:
                j.status = "failed"
                j.stage = "interrupted"
                j.message = "Interrupted by server restart — safe to retry"
                j.error_message = "Server restarted while job was in progress"
            if stale:
                db.commit()
            return len(stale)

    def create_job(
        self,
        job_type: str,
        target_id: str,
        user_id: str | None = None,
        payload_json: dict[str, Any] | None = None,
        retry_count: int = 0,
    ) -> str:
        job_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(
                AsyncJob(
                    job_id=job_id,
                    user_id=user_id,
                    job_type=job_type,
                    target_id=target_id,
                    status="queued",
                    stage="queued",
                    progress_pct=0,
                    message="Job queued",
                    cancel_requested=False,
                    retry_count=retry_count,
                    payload_json=payload_json,
                )
            )
            db.commit()
        return job_id

    def update_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        stage: str | None = None,
        progress_pct: int | None = None,
        message: str | None = None,
        result: Any = None,
        error: str | None = None,
    ) -> None:
        with SessionLocal() as db:
            job = db.get(AsyncJob, job_id)
            if not job:
                return
            if status is not None:
                job.status = status
            if stage is not None:
                job.stage = stage
            if progress_pct is not None:
                job.progress_pct = max(0, min(100, progress_pct))
            if message is not None:
                job.message = message
            if result is not None:
                job.result_json = result
            if error is not None:
                job.error_message = error
            db.commit()

    def is_cancel_requested(self, job_id: str) -> bool:
        with SessionLocal() as db:
            job = db.get(AsyncJob, job_id)
            return bool(job and job.cancel_requested)

    def request_cancel(self, job_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            job = db.get(AsyncJob, job_id)
            if not job:
                return None
            if job.status in ("completed", "failed", "cancelled"):
                return self._to_dict(job)
            job.cancel_requested = True
            if job.status == "queued":
                job.status = "cancelled"
                job.stage = "cancelled"
                job.message = "Job cancelled before execution"
            else:
                job.message = "Cancellation requested..."
            db.commit()
            db.refresh(job)
            return self._to_dict(job)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            job = db.get(AsyncJob, job_id)
            return self._to_dict(job) if job else None

    def list_jobs(self, user_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            q = select(AsyncJob).order_by(AsyncJob.created_at.desc()).limit(limit)
            if user_id:
                q = select(AsyncJob).where(AsyncJob.user_id == user_id).order_by(AsyncJob.created_at.desc()).limit(limit)
            rows = db.execute(q).scalars().all()
            return [self._to_dict(j) for j in rows]

    @staticmethod
    def _to_dict(j: AsyncJob) -> dict[str, Any]:
        return {
            "job_id": j.job_id,
            "user_id": j.user_id,
            "job_type": j.job_type,
            "target_id": j.target_id,
            "status": j.status,
            "stage": j.stage,
            "progress_pct": j.progress_pct,
            "message": j.message,
            "cancel_requested": j.cancel_requested,
            "retry_count": j.retry_count,
            "payload": j.payload_json,
            "result": j.result_json,
            "error": j.error_message,
            "created_at": j.created_at.isoformat() if j.created_at else None,
            "updated_at": j.updated_at.isoformat() if j.updated_at else None,
        }

    def launch_async_coro(
        self,
        job_id: str,
        coro_factory: Callable[[Callable[[int, str, str], None]], Coroutine[Any, Any, Any]],
    ) -> None:
        def progress_cb(pct: int, stage: str, msg: str) -> None:
            if self.is_cancel_requested(job_id):
                raise JobCancelledError("Job cancelled by user")
            self.update_job(job_id, status="running", progress_pct=pct, stage=stage, message=msg)

        async def _runner() -> None:
            try:
                if self.is_cancel_requested(job_id):
                    raise JobCancelledError("Job cancelled before start")
                self.update_job(job_id, status="running", stage="starting", progress_pct=2, message="Starting pipeline...")
                res = await coro_factory(progress_cb)
                self.update_job(
                    job_id,
                    status="completed",
                    stage="completed",
                    progress_pct=100,
                    message="Pipeline completed successfully",
                    result=res,
                )
            except JobCancelledError as exc:
                self.update_job(
                    job_id,
                    status="cancelled",
                    stage="cancelled",
                    message=str(exc),
                )
            except Exception as exc:
                self.update_job(
                    job_id,
                    status="failed",
                    stage="failed",
                    message=str(exc),
                    error=f"{exc}\n{traceback.format_exc(limit=3)}",
                )

        asyncio.create_task(_runner())

    def launch_thread_task(
        self,
        job_id: str,
        fn: Callable[[Callable[[int, str], None]], Any],
    ) -> None:
        def progress_cb(pct: int, msg: str) -> None:
            if self.is_cancel_requested(job_id):
                raise JobCancelledError("Training cancelled by user")
            self.update_job(job_id, status="running", progress_pct=pct, stage="training", message=msg)

        def _worker() -> None:
            try:
                if self.is_cancel_requested(job_id):
                    raise JobCancelledError("Training cancelled before start")
                self.update_job(job_id, status="running", stage="training", progress_pct=3, message="Starting training...")
                res = fn(progress_cb)
                self.update_job(
                    job_id,
                    status="completed",
                    stage="completed",
                    progress_pct=100,
                    message="Training completed successfully",
                    result=res,
                )
            except JobCancelledError as exc:
                self.update_job(job_id, status="cancelled", stage="cancelled", message=str(exc))
            except Exception as exc:
                self.update_job(
                    job_id,
                    status="failed",
                    stage="failed",
                    message=str(exc),
                    error=f"{exc}\n{traceback.format_exc(limit=3)}",
                )

        t = threading.Thread(target=_worker, daemon=True)
        t.start()


_job_manager: AsyncJobManager | None = None


def get_job_manager() -> AsyncJobManager:
    global _job_manager
    if _job_manager is None:
        _job_manager = AsyncJobManager()
    return _job_manager
