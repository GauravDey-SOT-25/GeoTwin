import asyncio
from datetime import datetime, timezone
import threading
import traceback
from typing import Any, Callable, Coroutine
import uuid


class AsyncJobManager:
    """
    Lightweight thread-safe async job tracker for long-running geospatial analysis
    and PyTorch MPS fine-tuning tasks, reporting live stage & percentage progress.
    """

    def __init__(self) -> None:
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def create_job(self, job_type: str, target_id: str) -> str:
        job_id = str(uuid.uuid4())
        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id,
                "job_type": job_type,
                "target_id": target_id,
                "status": "queued",
                "stage": "queued",
                "progress_pct": 0,
                "message": "Job queued",
                "result": None,
                "error": None,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        return job_id

    def update_job(self, job_id: str, *, status: str | None = None, stage: str | None = None, progress_pct: int | None = None, message: str | None = None, result: Any = None, error: str | None = None) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            if status is not None:
                job["status"] = status
            if stage is not None:
                job["stage"] = stage
            if progress_pct is not None:
                job["progress_pct"] = max(0, min(100, progress_pct))
            if message is not None:
                job["message"] = message
            if result is not None:
                job["result"] = result
            if error is not None:
                job["error"] = error
            job["updated_at"] = datetime.now(timezone.utc).isoformat()

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def launch_async_coro(self, job_id: str, coro_factory: Callable[[Callable[[int, str, str], None]], Coroutine[Any, Any, Any]]) -> None:
        def progress_cb(pct: int, stage: str, msg: str) -> None:
            self.update_job(job_id, status="running", progress_pct=pct, stage=stage, message=msg)

        async def _runner() -> None:
            try:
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
            except Exception as exc:
                self.update_job(
                    job_id,
                    status="failed",
                    stage="failed",
                    message=str(exc),
                    error=f"{exc}\n{traceback.format_exc(limit=3)}",
                )

        asyncio.create_task(_runner())

    def launch_thread_task(self, job_id: str, fn: Callable[[Callable[[int, str], None]], Any]) -> None:
        def progress_cb(pct: int, msg: str) -> None:
            self.update_job(job_id, status="running", progress_pct=pct, stage="training", message=msg)

        def _worker() -> None:
            try:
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
