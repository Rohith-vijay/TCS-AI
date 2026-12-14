import uuid

from celery import shared_task

from app.planner import engine, services


def _task(name, fn):
    def run(run_id: str) -> None:
        services.execute(uuid.UUID(run_id), fn)

    run.__name__ = run.__qualname__ = f"run_{name}"
    return shared_task(name=f"planner.{name}", ignore_result=True)(run)


run_segments = _task("segments", services.segment_run)
run_recommendations = _task("recommendations", services.recommendation_run)
run_forecast = _task("forecast", engine.forecast_run)
run_uplift = _task("uplift", engine.uplift_run)
run_affinity = _task("affinity", engine.affinity_run)
run_store_graph = _task("store_graph", engine.store_graph_run)

TASKS = {"segmentation": run_segments, "recommendation": run_recommendations, "forecast": run_forecast,
         "uplift": run_uplift, "affinity": run_affinity, "store_graph": run_store_graph}


@shared_task(name="planner.nightly_store_graph", ignore_result=True)
def nightly_store_graph() -> None:
    """Beat: rebuild every active organization's store graph."""
    import sqlalchemy as sa

    from app.extensions import db
    from app.organizations.models import Organization

    for org_id in db.session.scalars(sa.select(Organization.id).where(Organization.is_active.is_(True))).all():
        services.start_run("store_graph", {"trigger": "beat"}, org_id=org_id, user_id=None)
