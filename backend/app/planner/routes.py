from flask_smorest import Blueprint

from app.common.pagination import PageArgsSchema, page_of
from app.common.permissions import require_roles

from . import services
from .schemas import (GenerateSchema, JobSchema, LatestResultSchema, RecArgsSchema, RecommendationSchema, RunSchema,
                      SegmentSchema)

blp = Blueprint("ai", __name__, url_prefix="/api/v1/ai", description="AI planner: segments, recommendations")
BLUEPRINTS = [blp]

READERS = ("admin", "marketing", "finance", "inventory", "analyst")


@blp.post("/segments/run")
@require_roles("admin", "marketing", "analyst")
@blp.response(202, JobSchema)
def run_segments():
    """Queue RFM + KMeans segmentation (k = 3..8 by silhouette). Progress: GET /jobs/{job_id} or socket events."""
    return services.start_run("segmentation", {})


@blp.get("/segments")
@require_roles("admin", "marketing", "analyst")
@blp.arguments(PageArgsSchema, location="query")
@blp.response(200, page_of(SegmentSchema))
def segments(args):
    return services.list_segments(args)


@blp.post("/recommendations/generate")
@require_roles("admin", "marketing")
@blp.arguments(GenerateSchema)
@blp.response(202, JobSchema)
def generate(data):
    """Queue a recommendation run (forecast, uplift, feasibility, CP-SAT). Poll GET /ai/runs/{run_id}."""
    return services.start_run("recommendation", services.generate_params(data))


@blp.get("/recommendations")
@require_roles(*READERS)
@blp.arguments(RecArgsSchema, location="query")
@blp.response(200, page_of(RecommendationSchema))
def recommendations(args):
    """Recommendations of run_id (default: latest succeeded run)."""
    return services.list_recommendations(args)


RUN_KINDS = {"forecast": "forecast", "uplift": "uplift", "affinity": "affinity", "store-graph": "store_graph"}


def _run_endpoint(path_kind: str, kind: str):
    @require_roles("admin", "marketing", "analyst")
    def start():
        return services.start_run(kind, {})

    start.__name__ = f"run_{kind}"
    start.__doc__ = f"Queue a {kind.replace('_', ' ')} run (Celery). Returns the job id."
    blp.route(f"/{path_kind}/run", methods=["POST"])(blp.response(202, JobSchema)(start))

    @require_roles(*READERS)
    def latest():
        from flask import abort

        from app.common.tenant import current_org_id
        from app.planner import engine

        out = engine.latest_result(current_org_id(), kind)
        if out is None:
            abort(404, f"No successful {kind.replace('_', ' ')} run yet.")
        return out

    latest.__name__ = f"latest_{kind}"
    latest.__doc__ = f"Latest successful {kind.replace('_', ' ')} run with its stored result."
    blp.route(f"/{path_kind}/latest", methods=["GET"])(blp.response(200, LatestResultSchema)(latest))


for _path, _kind in RUN_KINDS.items():
    _run_endpoint(_path, _kind)


@blp.get("/runs/<run_id>")
@require_roles(*READERS)
@blp.response(200, RunSchema)
def run(run_id):
    return services.get_run(run_id)


from . import insights  # noqa: E402
from .schemas import ForecastArgsSchema, PolicySchema  # noqa: E402

policy_blp = Blueprint("policy", __name__, url_prefix="/api/v1/policy", description="Promotion policy (versioned)")
BLUEPRINTS.append(policy_blp)


@policy_blp.get("")
@require_roles(*READERS)
@policy_blp.response(200, PolicySchema)
def get_policy():
    return insights.get_policy()


@policy_blp.put("")
@require_roles("admin", "finance")
@policy_blp.arguments(PolicySchema)
@policy_blp.response(200, PolicySchema)
def put_policy(data):
    """Creates a new policy version; recommendations keep the version they were made with."""
    return insights.update_policy(data)


@blp.get("/forecast")
@require_roles("admin", "marketing", "inventory", "finance", "store", "analyst")
@blp.arguments(ForecastArgsSchema, location="query")
def forecast(args):
    """26 weeks of history, 4-week forecast and discount scenarios for one store x product."""
    return insights.forecast_explorer(args["store_id"], args["product_id"])
