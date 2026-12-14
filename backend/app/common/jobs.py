"""Live progress for slow work. A Job shares its id with the ImportJob / ModelRun it tracks, so one id serves the API,
the progress bar and the socket events. Updates commit the caller's session (callers commit at chunk boundaries)."""
import uuid

from app.common.models import Job
from app.common.types import utcnow
from app.extensions import db
from app.realtime import emit


def create(job_type: str, *, org_id, user_id=None, job_id=None, ref_type=None, message="Queued") -> Job:
    job = Job(id=job_id or uuid.uuid4(), organization_id=org_id, type=job_type, status="queued", progress=0,
              message=message, ref_type=ref_type, ref_id=job_id, created_by=user_id)
    db.session.add(job)
    return job


def payload(job: Job) -> dict:
    return {"job_id": str(job.id), "type": job.type, "status": job.status, "progress": job.progress,
            "message": job.message, "result": job.result}


def report(job_id, progress: int, message: str | None = None, *, commit: bool = True) -> None:
    """Set progress (0-100) and emit job:progress to the job's organization."""
    job = db.session.get(Job, job_id)
    if job is None:
        return
    job.status = "running"
    job.started_at = job.started_at or utcnow()
    job.progress = max(job.progress, min(int(progress), 99))
    if message:
        job.message = message[:500]
    if commit:
        db.session.commit()
    emit("job:progress", payload(job), org_id=job.organization_id)


def finish(job_id, status: str, message: str | None = None, result: dict | None = None) -> None:
    """Mark succeeded/failed, commit, emit job:done."""
    job = db.session.get(Job, job_id)
    if job is None:
        return
    job.status, job.finished_at = status, utcnow()
    job.progress = 100 if status == "succeeded" else job.progress
    job.message = (message or ("Done" if status == "succeeded" else "Failed"))[:500]
    if result is not None:
        job.result = result
    db.session.commit()
    emit("job:done", payload(job), org_id=job.organization_id)
