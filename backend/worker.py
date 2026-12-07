"""
GeoTwin 3D Standalone Persistent ML & Pipeline Worker (`python -m worker`).

Polls MySQL `async_jobs` atomically using `FOR UPDATE SKIP LOCKED`, executes
queued `aoi_analysis` and `ml_finetune` jobs with timeouts and cooperative
cancellation, updates progress in MySQL, and handles SIGTERM gracefully.
"""
import asyncio
import gc
import logging
import signal
import sys
import traceback
from typing import Any

from sqlalchemy import select

from app.api.routes_analysis import _execute_analysis_pipeline
from app.api.routes_ml import _collect_region_samples, _record_finetuned_model
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.core.middleware import configure_logging
from app.models.spatial import AsyncJob
from app.schemas.schemas import AnalysisRequest, FineTuneRequest
from app.services.job_manager import JobCancelledError, get_job_manager
from ml.finetune import run_finetuning_job
from ml.model_loader import get_model_manager

configure_logging()
logger = logging.getLogger("geotwin.worker")


class GracefulWorker:
    def __init__(self, once: bool = False) -> None:
        self.once = once
        self.stopping = False
        self.settings = get_settings()
        self.jm = get_job_manager()

    def request_stop(self, signum: int, _frame: Any) -> None:
        logger.info("Worker received signal %s; finishing current step cleanly...", signum)
        self.stopping = True

    def claim_next_job(self) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = (
                db.execute(
                    select(AsyncJob)
                    .where(AsyncJob.status == "queued", AsyncJob.cancel_requested.is_(False))
                    .order_by(AsyncJob.created_at.asc())
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                .scalars()
                .first()
            )
            if not row:
                return None
            row.status = "running"
            row.stage = "claimed"
            row.progress_pct = 2
            row.message = "Claimed by background ML worker"
            db.commit()
            return self.jm._to_dict(row)

    async def process_job(self, job: dict[str, Any]) -> None:
        job_id = job["job_id"]
        job_type = job["job_type"]
        target_id = job["target_id"]
        user_id = job.get("user_id")
        payload_dict = job.get("payload") or {}
        timeout_s = self.settings.WORKER_JOB_TIMEOUT_SECONDS

        logger.info("Processing job_id=%s type=%s target=%s", job_id, job_type, target_id)
        try:
            if job_type == "aoi_analysis":
                payload = AnalysisRequest(**payload_dict)

                def progress_cb(pct: int, stage: str, msg: str) -> None:
                    if self.jm.is_cancel_requested(job_id) or self.stopping:
                        raise JobCancelledError("Job cancelled or worker shutting down")
                    self.jm.update_job(job_id, status="running", progress_pct=pct, stage=stage, message=msg)

                session = SessionLocal()
                try:
                    res = await asyncio.wait_for(
                        _execute_analysis_pipeline(
                            target_id,
                            payload,
                            session,
                            progress_cb=progress_cb,
                            viewer_user_id=user_id,
                        ),
                        timeout=timeout_s,
                    )
                finally:
                    session.close()

                self.jm.update_job(
                    job_id,
                    status="completed",
                    stage="completed",
                    progress_pct=100,
                    message="Pipeline completed by worker",
                    result=res,
                )

            elif job_type == "ml_finetune":
                payload = FineTuneRequest(**payload_dict)

                def ft_cb(pct: int, msg: str) -> None:
                    if self.jm.is_cancel_requested(job_id) or self.stopping:
                        raise JobCancelledError("Training cancelled or worker shutting down")
                    self.jm.update_job(job_id, status="running", progress_pct=pct, stage="training", message=msg)

                def _run_ft() -> dict[str, Any]:
                    session = SessionLocal()
                    try:
                        region_samples = _collect_region_samples(session, payload)
                    finally:
                        session.close()

                    res = run_finetuning_job(
                        max_train_samples=payload.max_train_samples,
                        max_val_samples=payload.max_val_samples,
                        epochs=payload.epochs,
                        batch_size=payload.batch_size,
                        learning_rate=payload.learning_rate,
                        region_samples=region_samples,
                        export_onnx=payload.export_onnx,
                        progress_cb=ft_cb,
                    )
                    session2 = SessionLocal()
                    try:
                        _record_finetuned_model(session2, payload, res)
                    finally:
                        session2.close()
                    return res

                res = await asyncio.wait_for(asyncio.to_thread(_run_ft), timeout=timeout_s)
                self.jm.update_job(
                    job_id,
                    status="completed",
                    stage="completed",
                    progress_pct=100,
                    message="Fine-tuning completed by worker",
                    result=res,
                )
            else:
                raise ValueError(f"Unsupported worker job_type: {job_type}")

        except JobCancelledError as exc:
            self.jm.update_job(job_id, status="cancelled", stage="cancelled", message=str(exc))
            logger.info("Job cancelled job_id=%s", job_id)
        except TimeoutError:
            msg = f"Worker exceeded timeout ({timeout_s}s)"
            self.jm.update_job(job_id, status="failed", stage="timeout", message=msg, error=msg)
            logger.error("Job timeout job_id=%s limit=%ds", job_id, timeout_s)
        except Exception as exc:
            self.jm.update_job(
                job_id,
                status="failed",
                stage="failed",
                message=str(exc),
                error=f"{exc}\n{traceback.format_exc(limit=3)}",
            )
            logger.exception("Job failed job_id=%s: %s", job_id, exc)
        finally:
            gc.collect()

    async def run(self) -> None:
        self.settings.validate_runtime_security()
        self.settings.ensure_directories()
        init_db()
        recovered = self.jm.recover_interrupted_jobs()
        if recovered:
            logger.warning("Recovered %d interrupted job(s) from prior worker run.", recovered)

        logger.info(
            "Worker started (env=%s, mode=%s, poll=%.1fs, timeout=%ds)",
            self.settings.APP_ENV,
            self.settings.JOB_EXECUTION_MODE,
            self.settings.WORKER_POLL_INTERVAL_SECONDS,
            self.settings.WORKER_JOB_TIMEOUT_SECONDS,
        )

        idle_polls = 0
        while not self.stopping:
            job = self.claim_next_job()
            if job:
                idle_polls = 0
                await self.process_job(job)
                if self.once:
                    break
            else:
                if self.once:
                    break
                idle_polls += 1
                if idle_polls == 10:
                    mgr = get_model_manager()
                    if mgr.onnx_session is not None or mgr.refiner_session is not None:
                        mgr.reset_sessions()
                        gc.collect()
                        logger.info("Released idle ML sessions from worker memory after 10 empty polls.")
                await asyncio.sleep(self.settings.WORKER_POLL_INTERVAL_SECONDS)

        logger.info("Worker exited cleanly.")


def main() -> None:
    once = "--once" in sys.argv
    worker = GracefulWorker(once=once)
    signal.signal(signal.SIGTERM, worker.request_stop)
    signal.signal(signal.SIGINT, worker.request_stop)
    asyncio.run(worker.run())


if __name__ == "__main__":
    main()
