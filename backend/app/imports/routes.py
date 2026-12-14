from flask import Response, request
from flask_smorest import Blueprint

from app.common.permissions import require_roles

from . import services
from .schemas import ImportCreatedSchema, ImportJobSchema

blp = Blueprint("imports", __name__, url_prefix="/api/v1/imports", description="CSV imports")
BLUEPRINTS = [blp]

staff = require_roles("admin", "inventory", "marketing", "finance", "analyst")


def _csv(text: str, filename: str) -> Response:
    return Response(text, mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@blp.get("/templates/<kind>.csv")
@staff
def template(kind):
    return _csv(services.template_csv(kind), f"{kind}-template.csv")


@blp.post("/<kind>")
@staff
@blp.response(202, ImportCreatedSchema)
def create(kind):
    """Upload a CSV (multipart field 'file'). Returns a job id; processing runs in the background."""
    return services.create_job(kind, request.files.get("file"))


@blp.get("/<job_id>")
@staff
@blp.response(200, ImportJobSchema)
def get(job_id):
    return services.get_job(job_id)


@blp.get("/<job_id>/rejected.csv")
@staff
def rejected(job_id):
    return _csv(*services.rejected_csv(job_id))
