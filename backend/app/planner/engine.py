"""Flask/DB side of the Phase 5 AI runs: forecast (XGBoost + baseline), uplift, affinity, store graph.
Each loads DataFrames, calls pure app.ai code, stores results (Forecast rows / ModelRun.result) and reports progress."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pandas as pd
import sqlalchemy as sa

from app.ai import affinity as aff_mod
from app.ai import forecast_ml, store_graph, uplift
from app.analytics.models import Forecast, ModelRun
from app.common.types import utcnow
from app.customers.models import Segment, SegmentMembership
from app.extensions import db
from app.organizations.models import Region, Store
from app.products.models import Category, Product
from app.planner.services import SEGMENT_DAYS, _elasticities, _frame, _last_day, _sid, progress
from app.sales.models import Sale, SaleItem, SalesDaily

FORECAST_WEEKS = 104
GRAPH_WEEKS = 52


def _week_index(last_day):
    """Whole weeks between a SalesDaily day and last_day, computed in SQL (portable SQLite / Postgres)."""
    if db.engine.dialect.name == "sqlite":
        days = sa.cast(sa.func.julianday(sa.literal(last_day.isoformat())) - sa.func.julianday(SalesDaily.day),
                       sa.Integer)
    else:
        days = sa.literal(last_day) - SalesDaily.day
    return days // 7


def _latest_run(org_id, kind: str, data_to=None) -> ModelRun | None:
    stmt = sa.select(ModelRun).where(ModelRun.organization_id == org_id, ModelRun.kind == kind,
                                     ModelRun.status == "succeeded")
    if data_to is not None:
        stmt = stmt.where(ModelRun.data_to == data_to)
    return db.session.scalars(stmt.order_by(ModelRun.finished_at.desc()).limit(1)).first()


# ---------------------------------------------------------------- forecast
def forecast_run(run: ModelRun) -> dict:
    org_id = run.organization_id
    last_day = _last_day(org_id)
    if last_day is None:
        raise ValueError("No sales history: import sales or run the demo seed first.")
    run.version = forecast_ml.VERSION
    progress(run, 5, f"Loading {FORECAST_WEEKS} weeks of sales")
    since = last_day - timedelta(days=FORECAST_WEEKS * 7 - 1)
    w = _week_index(last_day).label("w")
    flag = lambda col: sa.func.max(sa.case((col.is_(True), 1), else_=0))  # noqa: E731
    weekly = _frame(sa.select(_sid(SalesDaily.store_id, "s"), _sid(SalesDaily.product_id, "p"), w,
                              sa.func.sum(SalesDaily.units), sa.func.sum(SalesDaily.revenue),
                              flag(SalesDaily.is_promo), flag(SalesDaily.was_out_of_stock))
                    .where(SalesDaily.organization_id == org_id, SalesDaily.day >= since,
                           SalesDaily.day <= last_day)
                    .group_by(SalesDaily.store_id, SalesDaily.product_id, w),
                    ["store_id", "product_id", "w", "units", "revenue", "promo", "oos"])
    weekly["revenue"] = weekly["revenue"].astype(float)
    weekly["units"] = weekly["units"].astype(float)
    series = _frame(sa.select(_sid(SalesDaily.store_id, "s"), _sid(SalesDaily.product_id, "p"),
                              sa.func.min(SalesDaily.day), Product.selling_price, _sid(Product.category_id, "c"))
                    .join(Product, Product.id == SalesDaily.product_id)
                    .where(SalesDaily.organization_id == org_id)
                    .group_by(SalesDaily.store_id, SalesDaily.product_id, Product.selling_price,
                              Product.category_id),
                    ["store_id", "product_id", "first_day", "price", "category_id"])
    if series.empty:
        raise ValueError("No sales history to forecast.")
    series["price"] = pd.to_numeric(series["price"].map(lambda x: None if x is None else float(x)),
                                    errors="coerce").fillna(0.0)
    series["store_idx"] = series["store_id"].astype("category").cat.codes
    series["category_idx"] = series["category_id"].fillna("none").astype("category").cat.codes
    progress(run, 20, f"Training XGBoost on {len(series):,} series; 8-week backtest vs seasonal naive")
    out, metrics = forecast_ml.run(weekly, series, last_day, FORECAST_WEEKS)

    progress(run, 80, "Saving forecasts")
    db.session.execute(sa.delete(Forecast).where(Forecast.organization_id == org_id,
                                                 Forecast.model_run_id != run.id))  # keep only the latest run
    now, rows = utcnow(), []
    for r in out.itertuples(index=False):
        for h in range(forecast_ml.HORIZON):
            rows.append({"id": uuid.uuid4(), "organization_id": org_id, "model_run_id": run.id,
                         "store_id": uuid.UUID(r.store_id), "product_id": uuid.UUID(r.product_id),
                         "day": last_day + timedelta(days=1 + 7 * h), "scenario": "baseline",
                         "discount_pct": Decimal("0.00"), "units_pred": Decimal(str(round(r.weekly[h], 3))),
                         "units_lower": Decimal(str(round(r.lower[h], 3))),
                         "units_upper": Decimal(str(round(r.upper[h], 3))), "method": r.method,
                         "horizon_week": h + 1, "value_kind": "forecast", "created_at": now, "updated_at": now})
    for i in range(0, len(rows), 5000):
        db.session.execute(sa.insert(Forecast), rows[i:i + 5000])
    run.data_from, run.data_to = since, last_day
    by_method = out["method"].value_counts().to_dict()
    bt = metrics.get("backtest") or {}
    return {**metrics, "rows": len(rows), "methods": {k: int(v) for k, v in by_method.items()},
            "last_sales_day": str(last_day), "value_kind": "forecast",
            "summary": f"{len(out):,} series forecast; XGBoost used for {by_method.get('xgboost', 0):,}"
                       + (f" (backtest WAPE {bt['wape_chosen']:.1%} vs baseline {bt['wape_baseline']:.1%})"
                          if bt else "")}


def stored_forecasts(org_id, last_day, keys: pd.DataFrame | None = None) -> pd.DataFrame:
    """Latest forecast run's rows for last_day as one row per series: method, weekly / lower / upper lists.
    Empty when no forecast run matches the current data."""
    run = _latest_run(org_id, "forecast", data_to=last_day)
    if run is None:
        return pd.DataFrame(columns=["store_id", "product_id", "method", "weekly", "lower", "upper"])
    stmt = sa.select(_sid(Forecast.store_id, "s"), _sid(Forecast.product_id, "p"), Forecast.horizon_week,
                     Forecast.units_pred, Forecast.units_lower, Forecast.units_upper, Forecast.method).where(
        Forecast.organization_id == org_id, Forecast.model_run_id == run.id, Forecast.scenario == "baseline")
    if keys is not None and len(keys) <= 50:
        stmt = stmt.where(Forecast.store_id.in_({uuid.UUID(s) for s in keys["store_id"]}),
                          Forecast.product_id.in_({uuid.UUID(p) for p in keys["product_id"]}))
    df = _frame(stmt, ["store_id", "product_id", "h", "pred", "lower", "upper", "method"])
    if df.empty:
        return pd.DataFrame(columns=["store_id", "product_id", "method", "weekly", "lower", "upper"])
    for c in ("pred", "lower", "upper"):
        df[c] = df[c].astype(float)
    df = df.sort_values("h")
    g = df.groupby(["store_id", "product_id"], sort=False)
    out = g.agg(method=("method", "first"), weekly=("pred", list), lower=("lower", list),
                upper=("upper", list)).reset_index()
    out["forecast_run_id"] = str(run.id)
    return out


def overlay_forecasts(org_id, last_day, base: pd.DataFrame) -> pd.DataFrame:
    """Replace baseline weekly values with the stored (backtest-chosen) forecast where one exists."""
    stored = stored_forecasts(org_id, last_day, base[["store_id", "product_id"]])
    base = base.copy()
    if stored.empty:
        base["method"] = "seasonal_naive"
        base["lower"] = base["upper"] = None
        return base
    m = base.merge(stored, on=["store_id", "product_id"], how="left", suffixes=("", "_s"))
    has = m["weekly_s"].notna()
    m.loc[has, "weekly"] = m.loc[has, "weekly_s"]
    m["method"] = m["method"].fillna("seasonal_naive")
    return m.drop(columns=["weekly_s"])


# ---------------------------------------------------------------- uplift
def uplift_run(run: ModelRun) -> dict:
    org_id = run.organization_id
    run.version = uplift.VERSION
    pc = dict(db.session.execute(sa.select(sa.cast(Product.id, sa.String), sa.cast(Product.category_id, sa.String))
                                 .where(Product.organization_id == org_id,
                                        Product.category_id.is_not(None))).all())
    progress(run, 20, "Finding past promo episodes and their baselines")
    el = _elasticities(org_id, pc)
    run.data_to = _last_day(org_id)
    run.result = {"elasticity": el, "version": uplift.VERSION}
    learned = sum(1 for v in el.values() if v["source"] == "learned")
    return {"categories": len(el), "learned": learned, "elasticity": el, "version": uplift.VERSION,
            "value_kind": "estimate", "summary": f"Elasticity learned for {learned} of {len(el)} categories"}


def latest_elasticities(org_id) -> dict | None:
    run = _latest_run(org_id, "uplift")
    return (run.result or {}).get("elasticity") if run else None


# ---------------------------------------------------------------- affinity
def affinity_run(run: ModelRun) -> dict:
    org_id = run.organization_id
    run.version = aff_mod.VERSION
    segs = dict(db.session.execute(sa.select(Segment.id, Segment.name).where(
        Segment.organization_id == org_id, Segment.is_active.is_(True))).all())
    if not segs:
        raise ValueError("Run customer segmentation first.")
    end = db.session.scalar(sa.select(sa.func.max(Sale.sold_at)).where(Sale.organization_id == org_id))
    since = end - timedelta(days=SEGMENT_DAYS)
    progress(run, 15, "Loading baskets")
    labels = pd.Series(dict(db.session.execute(
        sa.select(SegmentMembership.customer_id, SegmentMembership.segment_id).where(
            SegmentMembership.organization_id == org_id, SegmentMembership.segment_id.in_(list(segs)))).all()))
    lines = _frame(sa.select(Sale.id, Sale.customer_id, Category.name)
                   .join(SaleItem, SaleItem.sale_id == Sale.id).join(Product, Product.id == SaleItem.product_id)
                   .join(Category, Category.id == Product.category_id)
                   .where(Sale.organization_id == org_id, Sale.customer_id.is_not(None), Sale.sold_at >= since),
                   ["sale_id", "customer_id", "item"])
    progress(run, 40, f"Mining rules in {len(segs)} segments")
    result = aff_mod.by_segment(lines, labels)
    out = {str(k): {"segment_name": segs.get(k), **v} for k, v in result.items()}
    run.data_from, run.data_to = since.date(), end.date()
    run.result = {"segments": out, "version": aff_mod.VERSION, "level": "category",
                  "min_support": aff_mod.MIN_SUPPORT}
    n_rules = sum(len(v["rules"]) for v in out.values())
    return {"segments": len(out), "rules": n_rules, "version": aff_mod.VERSION, "value_kind": "estimate",
            "summary": f"{n_rules} rules across {len(out)} segments"}


# ---------------------------------------------------------------- store graph
def store_graph_run(run: ModelRun) -> dict:
    org_id = run.organization_id
    run.version = store_graph.VERSION
    stores = _frame(sa.select(_sid(Store.id, "s"), Store.name, Store.code, Region.code, Store.lat, Store.lng)
                    .outerjoin(Region, Region.id == Store.region_id)
                    .where(Store.organization_id == org_id, Store.is_active.is_(True)),
                    ["store_id", "name", "code", "region", "lat", "lng"])
    if stores.empty:
        raise ValueError("No active stores.")
    last_day = _last_day(org_id)
    weekly = pd.DataFrame(columns=["store_id", "week", "units"])
    if last_day is not None:
        progress(run, 20, "Loading weekly store sales")
        w = _week_index(last_day).label("w")
        weekly = _frame(sa.select(_sid(SalesDaily.store_id, "s"), w, sa.func.sum(SalesDaily.units))
                        .where(SalesDaily.organization_id == org_id,
                               SalesDaily.day > last_day - timedelta(days=GRAPH_WEEKS * 7))
                        .group_by(SalesDaily.store_id, w), ["store_id", "week", "units"])
        weekly["units"] = weekly["units"].astype(float)
    progress(run, 60, "Building graph")
    graph = store_graph.build(stores, weekly)
    run.data_to = last_day
    run.result = graph
    return {"stores": len(graph["nodes"]), "edges": len(graph["edges"]), "communities": graph["communities"],
            "density": graph["density"], "version": store_graph.VERSION, "value_kind": "estimate",
            "summary": f"{len(graph['edges'])} links between {len(graph['nodes'])} stores, "
                       f"{graph['communities']} communities"}


def latest_result(org_id, kind: str) -> dict | None:
    run = _latest_run(org_id, kind)
    if run is None:
        return None
    return {"run_id": run.id, "finished_at": run.finished_at, "version": run.version, "result": run.result,
            "metrics": run.metrics}
