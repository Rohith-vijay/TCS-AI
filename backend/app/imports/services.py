import csv
import io
import logging
import uuid

import sqlalchemy as sa
from flask import abort, current_app

from app.common import audit, jobs
from app.common.models import ImportJob, ImportRejectedRow
from app.common.tenant import current_org_id, current_role, current_user_id, get_or_404
from app.extensions import db
from app.imports.processing import KINDS, SPECS

log = logging.getLogger(__name__)

# who may import / view each kind
KIND_ROLES = {
    "products": ("admin", "inventory"),
    "inventory": ("admin", "inventory"),
    "customers": ("admin",),
    "sales": ("admin", "analyst"),
}


def _check_kind(kind: str) -> None:
    if kind not in KINDS:
        abort(404, f"Unknown import kind. Use one of: {', '.join(KINDS)}.")
    if current_role() not in KIND_ROLES[kind]:
        abort(403, "You do not have permission to import this kind of data.")


def create_job(kind: str, upload) -> dict:
    from app.imports.tasks import run_import

    _check_kind(kind)
    if upload is None or not upload.filename:
        abort(422, "Attach the CSV as multipart form field 'file'.")
    if not upload.filename.lower().endswith(".csv"):
        abort(422, "Only .csv files are accepted.")
    data = upload.read(current_app.config["MAX_IMPORT_BYTES"] + 1)
    if len(data) > current_app.config["MAX_IMPORT_BYTES"]:
        abort(413, "File is too large.")
    if not data.strip():
        abort(422, "File is empty.")

    job_id, task_id = uuid.uuid4(), str(uuid.uuid4())
    job = ImportJob(id=job_id, organization_id=current_org_id(), kind=kind, status="queued",
                    filename=upload.filename[:255], file_data=data, file_size=len(data),
                    celery_task_id=task_id, created_by=current_user_id())
    db.session.add(job)
    jobs.create("import", org_id=job.organization_id, user_id=job.created_by, job_id=job_id, ref_type="import_jobs",
                message=f"Queued {kind} import of {upload.filename[:100]}")
    audit.log("import.create", job, after={"kind": kind, "filename": job.filename, "bytes": len(data)})
    db.session.commit()
    try:
        run_import.apply_async(args=[str(job_id)], task_id=task_id)
    except Exception:
        log.exception("import_enqueue_failed")
        db.session.execute(sa.update(ImportJob).where(ImportJob.id == job_id).values(
            status="failed", error_message="Could not queue the import; try again."))
        db.session.commit()
        jobs.finish(job_id, "failed", "Could not queue the import")
        abort(503, "Import queue is unavailable; try again shortly.")
    return {"job_id": job_id, "status": "queued"}


def get_job(job_id) -> ImportJob:
    job = get_or_404(ImportJob, job_id)
    if current_role() not in KIND_ROLES[job.kind]:
        abort(403, "You do not have permission to view this import.")
    return job


def rejected_csv(job_id) -> tuple[str, str]:
    job = get_job(job_id)
    rows = db.session.scalars(sa.select(ImportRejectedRow).where(ImportRejectedRow.import_job_id == job.id)
                              .order_by(ImportRejectedRow.row_number))
    out = io.StringIO()
    writer = None
    for row in rows:
        if writer is None:
            writer = csv.DictWriter(out, fieldnames=["row_number", "reason", *row.data.keys()],
                                    extrasaction="ignore")
            writer.writeheader()
        writer.writerow({"row_number": row.row_number, "reason": row.reason, **row.data})
    if writer is None:
        out.write("row_number,reason\n")
    return out.getvalue(), f"import-{job.id}-rejected.csv"


def template_csv(kind: str) -> str:
    if kind not in KINDS:
        abort(404, f"Unknown import kind. Use one of: {', '.join(KINDS)}.")
    cols, _, example = SPECS[kind]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(cols)
    w.writerow(example)
    return out.getvalue()
