import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor

from sqlmodel import select

from app.db.models import JobRow, utcnow
from app.db.session import session_scope
from app.services.context import AppContext
from app.services.pipeline import new_id, run_grading_job

log = logging.getLogger("gradeassist.jobs")


# Runs grading jobs one at a time in a background thread (models share a 4 GB GPU, so never in parallel).
class JobRunner:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="grading")
        self._futures: dict[str, Future] = {}
        self._lock = threading.Lock()

    # Mark jobs left queued/running by a previous server process as failed (no zombie jobs).
    def recover_interrupted(self) -> int:
        with session_scope(self.ctx.engine) as session:
            stale = session.exec(select(JobRow).where(JobRow.status.in_(["queued", "running"]))).all()
            for job in stale:
                job.status = "failed"
                job.error = "The server restarted before this job finished. Start grading again."
                job.current_step = "Stopped"
                job.finished_at = utcnow()
                session.add(job)
            return len(stale)

    # Create a queued job row for an exam and start it in the background.
    def submit(self, exam_id: str) -> JobRow:
        job = JobRow(id=new_id("job"), exam_id=exam_id, status="queued", progress=0, current_step="Waiting to start")
        with session_scope(self.ctx.engine) as session:
            session.add(job)
        with self._lock:
            self._futures[job.id] = self._executor.submit(self._run, job.id)
        return job

    # Run one job and log anything unexpected (run_grading_job already records failures on the job).
    def _run(self, job_id: str) -> None:
        try:
            run_grading_job(self.ctx, job_id)
        except Exception:
            log.exception("Unhandled error in job %s", job_id)

    # Block until a job finishes (used by tests and scripts).
    def wait(self, job_id: str, timeout: float | None = None) -> None:
        with self._lock:
            future = self._futures.get(job_id)
        if future is not None:
            future.result(timeout=timeout)

    # Stop accepting jobs and wait for the current one to finish.
    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=True)
