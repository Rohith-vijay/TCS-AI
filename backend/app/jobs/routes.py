import sqlalchemy as sa
from flask_smorest import Blueprint
from marshmallow import Schema, fields, validate

from app.common.models import JOB_TYPES, Job
from app.common.pagination import PageArgsSchema, page_of, paginate
from app.common.permissions import require_roles
from app.common.schemas import ALL_ROLES
from app.common.tenant import current_role, current_user_id, get_or_404, scoped

blp = Blueprint("jobs", __name__, url_prefix="/api/v1/jobs", description="Background job progress")
BLUEPRINTS = [blp]


class JobProgressSchema(Schema):
    id = fields.UUID()
    type = fields.String()
    status = fields.String()
    progress = fields.Integer()
    message = fields.String(allow_none=True)
    result = fields.Dict(allow_none=True)
    created_at = fields.DateTime()
    started_at = fields.DateTime(allow_none=True)
    finished_at = fields.DateTime(allow_none=True)


class JobArgsSchema(PageArgsSchema):
    type = fields.String(validate=validate.OneOf(JOB_TYPES))
    active = fields.Boolean()


def _visible():
    stmt = scoped(Job)
    if current_role() == "store":  # store users only see what they started
        stmt = stmt.where(Job.created_by == current_user_id())
    return stmt


@blp.get("")
@require_roles(*ALL_ROLES)
@blp.arguments(JobArgsSchema, location="query")
@blp.response(200, page_of(JobProgressSchema))
def list_jobs(args):
    stmt = _visible().order_by(Job.created_at.desc())
    if "type" in args:
        stmt = stmt.where(Job.type == args["type"])
    if args.get("active"):
        stmt = stmt.where(Job.status.in_(("queued", "running")))
    return paginate(stmt, args["page"], args["page_size"])


@blp.get("/<job_id>")
@require_roles(*ALL_ROLES)
@blp.response(200, JobProgressSchema)
def get_job(job_id):
    job = get_or_404(Job, job_id)
    if current_role() == "store" and job.created_by != current_user_id():
        from flask import abort

        abort(404)
    return job
