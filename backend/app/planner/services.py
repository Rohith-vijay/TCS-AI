"""Flask/DB side of the AI planner: load DataFrames, call app.ai, persist results on a ModelRun."""
import logging
import math
import uuid
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import sqlalchemy as sa
from flask import abort

from app.ai import candidates as cand_mod
from app.ai import explain as explain_mod
from app.ai import feasibility, optimizer, segments as seg_mod, uplift
from app.ai import forecast as fc
from app.analytics.models import ModelRun
from app.campaigns.models import PolicyConfig, Recommendation
from app.common import audit
from app.common.pagination import paginate
from app.common.tenant import current_org_id, current_user_id, get_or_404, scoped
from app.common.types import utcnow
from app.customers.models import Customer, Segment, SegmentMembership, SegmentStorePresence
from app.extensions import db
from app.inventory.models import Inventory
from app.organizations.models import Store
from app.products.models import Category, Product
from app.sales.models import Sale, SaleItem, SalesDaily

log = logging.getLogger(__name__)

MAX_CANDIDATES = 400
SEGMENT_DAYS = 90


def _f(x) -> float | None:
    return None if x is None else float(x)


def _dec(x, places="0.01") -> Decimal | None:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return None
    return Decimal(str(x)).quantize(Decimal(places))


def _frame(stmt, columns) -> pd.DataFrame:
    return pd.DataFrame(db.session.execute(stmt).all(), columns=columns)


def current_policy(org_id) -> PolicyConfig:
    p = db.session.scalars(sa.select(PolicyConfig).where(
        PolicyConfig.organization_id == org_id, PolicyConfig.scope_key == "org",
        PolicyConfig.is_current.is_(True)).order_by(PolicyConfig.version.desc())).first()
    if p is None:  # sensible defaults so a fresh org still works; recorded in docs/decisions.md
        p = PolicyConfig(organization_id=org_id, scope="org", scope_key="org", version=1, is_current=True,
                         min_margin_pct=Decimal("10"), max_discount_pct=Decimal("30"),
                         safety_buffer_pct=Decimal("15"), finance_review_discount_pct=Decimal("20"),
                         finance_review_budget=Decimal("500000"))
        db.session.add(p)
        db.session.flush()
    return p


def policy_dict(p: PolicyConfig) -> dict:
    return {"version": p.version, "min_margin_pct": float(p.min_margin_pct),
            "max_discount_pct": float(p.max_discount_pct), "safety_buffer_pct": float(p.safety_buffer_pct),
            "finance_review_discount_pct": float(p.finance_review_discount_pct)}


# ---------------------------------------------------------------- runs (Celery)
JOB_TYPE = {"segmentation": "segmentation", "recommendation": "recommendation", "forecast": "forecast",
            "uplift": "uplift", "affinity": "affinity", "store_graph": "store_graph"}


def start_run(kind: str, params: dict, org_id=None, user_id=None) -> dict:
    """Create ModelRun + Job (same id) and queue the task. org/user default to the JWT (beat passes them)."""
    from app.common import jobs
    from app.planner import tasks

    if org_id is None:  # API call: both come from the JWT
        org_id, user_id = current_org_id(), current_user_id()
    run = ModelRun(organization_id=org_id, kind=kind, status="queued", params=params,
                   celery_task_id=str(uuid.uuid4()))
    db.session.add(run)
    db.session.flush()
    jobs.create(JOB_TYPE[kind], org_id=org_id, user_id=user_id, job_id=run.id, ref_type="model_runs",
                message=f"Queued {kind.replace('_', ' ')}")
    audit.log(f"ai.{kind}.start", run, after=params, actor_id=user_id)
    db.session.commit()
    try:
        tasks.TASKS[kind].apply_async(args=[str(run.id)], task_id=run.celery_task_id)
    except Exception:
        log.exception("ai_enqueue_failed")
        run.status, run.metrics = "failed", {"error": "Could not queue the job; try again."}
        db.session.commit()
        jobs.finish(run.id, "failed", "Could not queue the job")
        abort(503, "Job queue is unavailable; try again shortly.")
    db.session.refresh(run)
    return {"run_id": run.id, "job_id": run.id, "status": run.status}


def progress(run: ModelRun, pct: int, message: str) -> None:
    """Report progress of the running ModelRun's job (commits)."""
    from app.common import jobs

    jobs.report(run.id, pct, message)


def execute(run_id: uuid.UUID, fn) -> None:
    """Task body: mark running, call fn(run) -> metrics, mark succeeded/failed; Job mirrors it live."""
    from app.common import jobs

    run = db.session.get(ModelRun, run_id)
    if run is None or run.status != "queued":
        return
    run.status, run.started_at = "running", utcnow()
    db.session.commit()
    jobs.report(run_id, 1, "Started")
    try:
        metrics = fn(run)
        run.status, run.metrics = "succeeded", metrics
        run.version = run.version or (metrics or {}).get("version")
        ok, message = True, (metrics or {}).get("summary") or "Done"
    except Exception as exc:  # keep the error on the run for the UI
        db.session.rollback()
        log.exception("ai_run_failed")
        run = db.session.get(ModelRun, run_id)
        run.status, run.metrics = "failed", {"error": str(exc)[:500]}
        ok, message = False, str(exc)[:500]
    run.finished_at = utcnow()
    db.session.commit()
    jobs.finish(run_id, "succeeded" if ok else "failed", message,
                result={"run_id": str(run_id), "kind": run.kind})


def get_run(run_id) -> ModelRun:
    return get_or_404(ModelRun, run_id)


# ---------------------------------------------------------------- segments
def segment_run(run: ModelRun) -> dict:
    org_id = run.organization_id
    end = db.session.scalar(sa.select(sa.func.max(Sale.sold_at)).where(Sale.organization_id == org_id))
    if end is None:
        raise ValueError("No transactions with customers to segment.")
    since = end - timedelta(days=SEGMENT_DAYS)
    lines = _frame(
        sa.select(Sale.customer_id, Sale.id, Sale.sold_at, Sale.store_id, SaleItem.line_total, Category.code)
        .join(SaleItem, SaleItem.sale_id == Sale.id).join(Product, Product.id == SaleItem.product_id)
        .join(Category, Category.id == Product.category_id)
        .where(Sale.organization_id == org_id, Sale.customer_id.is_not(None), Sale.sold_at >= since),
        ["customer_id", "sale_id", "sold_at", "store_id", "line_total", "category"])
    if lines.empty:
        raise ValueError("No transactions with customers to segment.")
    lines["line_total"] = lines["line_total"].astype(float)
    ref_day = pd.Timestamp(end).date()
    feats = seg_mod.build_features(lines, ref_day)
    run.version = seg_mod.VERSION
    progress(run, 30, f"Clustering {len(feats):,} customers (k = 3..8)")
    labels, profile, selection = seg_mod.cluster(feats)
    progress(run, 70, f"Chose k = {selection['k']} by silhouette; saving segments")
    cat_names = dict(db.session.execute(sa.select(Category.code, Category.name).where(
        Category.organization_id == org_id)).all())
    named = seg_mod.name_segments(profile, cat_names)
    presence = seg_mod.store_presence(lines, labels)

    db.session.execute(sa.update(Segment).where(Segment.organization_id == org_id, Segment.method == "kmeans")
                       .values(is_active=False))
    seg_ids, now = {}, utcnow()
    for lab, info in named.items():
        s = Segment(organization_id=org_id, name=info["name"][:200], method="kmeans", definition=info,
                    model_run_id=run.id, value_kind="estimate", is_active=True)
        db.session.add(s)
        db.session.flush()
        seg_ids[lab] = s.id
    db.session.execute(sa.insert(SegmentMembership), [
        {"id": uuid.uuid4(), "organization_id": org_id, "segment_id": seg_ids[int(lab)], "customer_id": cid,
         "score": None, "model_run_id": run.id, "created_at": now, "updated_at": now}
        for cid, lab in labels.items()])
    rows = [{"id": uuid.uuid4(), "organization_id": org_id, "segment_id": seg_ids[int(r.label)],
             "store_id": r.store_id, "customers": int(r.customers),
             "sales_share": Decimal(str(round(float(r.sales_share), 4))), "model_run_id": run.id,
             "value_kind": "estimate", "created_at": now, "updated_at": now} for r in presence.itertuples()]
    if rows:
        db.session.execute(sa.insert(SegmentStorePresence), rows)
    run.data_from, run.data_to = since.date(), ref_day
    return {"customers": int(len(feats)), "k": selection["k"], "silhouette": selection["silhouette"],
            "version": seg_mod.VERSION, "summary": f"{selection['k']} segments from {len(feats):,} customers",
            "segments": [{"id": str(seg_ids[k]), **v} for k, v in named.items()]}


def list_segments(args) -> dict:
    stmt = scoped(Segment).where(Segment.is_active.is_(True)).order_by(Segment.name)
    return paginate(stmt, args["page"], args["page_size"])


# ---------------------------------------------------------------- recommendations
def _last_day(org_id) -> date | None:
    return db.session.scalar(sa.select(sa.func.max(SalesDaily.day)).where(SalesDaily.organization_id == org_id))


def default_window(org_id) -> tuple[date, date]:
    last = _last_day(org_id) or date.today()
    start = last + timedelta(days=7 - last.weekday())  # next Monday
    return start, start + timedelta(days=13)


def _sid(col, name):
    """Read a UUID column as text: pandas groups strings much faster than uuid.UUID objects."""
    return sa.cast(col, sa.String).label(name)


def _elasticities(org_id, product_category: dict) -> dict:
    promo = _frame(sa.select(_sid(SalesDaily.store_id, "s"), _sid(SalesDaily.product_id, "p"), SalesDaily.day,
                             SalesDaily.units, SalesDaily.discount_pct)
                   .where(SalesDaily.organization_id == org_id, SalesDaily.is_promo.is_(True)),
                   ["store_id", "product_id", "day", "units", "discount_pct"])
    episodes = uplift.promo_episodes(promo)
    if episodes.empty:
        return uplift.category_elasticity(episodes, product_category)
    parts = []  # baseline: 28 days before each promo start, only for that promo's series (small queries)
    for _, g in episodes.groupby(episodes["start"].map(lambda d: d.toordinal() // 14)):
        start, last_start = min(g["start"]), max(g["start"])
        parts.append(_frame(
            sa.select(_sid(SalesDaily.store_id, "s"), _sid(SalesDaily.product_id, "p"), SalesDaily.day,
                      SalesDaily.units, SalesDaily.is_promo, SalesDaily.was_out_of_stock)
            .where(SalesDaily.organization_id == org_id,
                   SalesDaily.day >= start - timedelta(days=uplift.BASELINE_DAYS), SalesDaily.day < last_start,
                   SalesDaily.product_id.in_({uuid.UUID(x) for x in g["product_id"]}),
                   SalesDaily.store_id.in_({uuid.UUID(x) for x in g["store_id"]})),
            ["store_id", "product_id", "day", "units", "is_promo", "was_out_of_stock"]))
    lifts = uplift.episode_lifts(episodes, pd.concat(parts, ignore_index=True))
    return uplift.category_elasticity(lifts, product_category)


def _forecasts(org_id, last_day: date, keys: pd.DataFrame, only_keys: bool = False) -> pd.DataFrame:
    """Weekly buckets are summed in SQL (one row per series x week) to keep the transfer small.
    only_keys: restrict the SQL to the stores/products in keys (fast path for a few series)."""
    narrow = []
    if only_keys:
        narrow = [SalesDaily.store_id.in_({uuid.UUID(s) for s in keys["store_id"]}),
                  SalesDaily.product_id.in_({uuid.UUID(p) for p in keys["product_id"]})]
    first = _frame(sa.select(_sid(SalesDaily.store_id, "s"), _sid(SalesDaily.product_id, "p"),
                             sa.func.min(SalesDaily.day))
                   .where(SalesDaily.organization_id == org_id, *narrow)
                   .group_by(SalesDaily.store_id, SalesDaily.product_id), ["store_id", "product_id", "first_day"])
    first = keys.merge(first, on=["store_id", "product_id"], how="left")
    first["first_day"] = first["first_day"].fillna(last_day)
    buckets = fc.week_buckets(last_day)
    w = sa.case(*[(SalesDaily.day.between(lo, hi), wk) for wk, lo, hi in buckets]).label("w")
    flag = lambda col: sa.func.max(sa.case((col.is_(True), 1), else_=0))  # noqa: E731
    weekly = _frame(sa.select(_sid(SalesDaily.store_id, "s"), _sid(SalesDaily.product_id, "p"), w,
                              sa.func.sum(SalesDaily.units), flag(SalesDaily.is_promo),
                              flag(SalesDaily.was_out_of_stock))
                    .where(SalesDaily.organization_id == org_id, *narrow,
                           sa.or_(*[SalesDaily.day.between(lo, hi) for _, lo, hi in buckets]))
                    .group_by(SalesDaily.store_id, SalesDaily.product_id, w),
                    ["store_id", "product_id", "w", "units", "promo", "oos"])
    weekly["promo"] = weekly["promo"].astype(bool)
    weekly["oos"] = weekly["oos"].astype(bool)
    return fc.forecast_weekly(weekly, last_day, first)


OVERLAP_STATUSES = ("approved", "scheduled", "active")


def _overlapping(org_id, inv: pd.DataFrame, start: date, end: date) -> list[bool]:
    """True where store x product is already in an approved/scheduled/active campaign overlapping [start, end]."""
    from app.campaigns.models import Campaign, CampaignItem

    busy = {(s, p) for s, p in db.session.execute(
        sa.select(_sid(CampaignItem.store_id, "s"), _sid(CampaignItem.product_id, "p"))
        .join(Campaign, Campaign.id == CampaignItem.campaign_id)
        .where(Campaign.organization_id == org_id, Campaign.status.in_(OVERLAP_STATUSES),
               Campaign.start_date <= end, Campaign.end_date >= start)).all()}
    return [(s, p) in busy for s, p in zip(inv["store_id"], inv["product_id"])]


def recommendation_run(run: ModelRun) -> dict:
    org_id, prm = run.organization_id, run.params
    objective, budget = prm["objective"], float(prm["budget"])
    start, end = date.fromisoformat(prm["start_date"]), date.fromisoformat(prm["end_date"])
    window_days = (end - start).days + 1
    last_day = _last_day(org_id)
    if last_day is None:
        raise ValueError("No sales history: import sales or run the demo seed first.")
    policy_row = current_policy(org_id)
    policy = policy_dict(policy_row)

    stmt = (sa.select(_sid(Inventory.store_id, "s"), _sid(Inventory.product_id, "p"),
                      _sid(Product.category_id, "c"), Product.status,
                      Inventory.on_hand, Inventory.reserved, Product.cost_price, Product.selling_price,
                      Product.sku, Product.name, Store.name)
            .join(Product, Product.id == Inventory.product_id).join(Store, Store.id == Inventory.store_id)
            .where(Inventory.organization_id == org_id, Store.is_active.is_(True)))
    if prm.get("store_ids"):
        stmt = stmt.where(Inventory.store_id.in_([uuid.UUID(s) for s in prm["store_ids"]]))
    if prm.get("category_id"):
        stmt = stmt.where(Product.category_id == uuid.UUID(prm["category_id"]))
    inv = _frame(stmt, ["store_id", "product_id", "category_id", "status", "on_hand", "reserved", "cost_price",
                        "selling_price", "sku", "product_name", "store_name"])
    if inv.empty:
        raise ValueError("No inventory matches the filters.")
    for c in ("cost_price", "selling_price"):
        inv[c] = pd.to_numeric(inv[c].map(_f), errors="coerce")

    from app.planner import engine

    progress(run, 10, f"Forecasting {len(inv):,} store x product series")
    fcs = engine.overlay_forecasts(org_id, last_day, _forecasts(org_id, last_day, inv[["store_id", "product_id"]]))
    inv = inv.merge(fcs, on=["store_id", "product_id"], how="left")
    inv["window_units"] = [fc.window_units(w, last_day, start, end) for w in inv["weekly"]]
    inv = inv.rename(columns={"status_x": "status", "status_y": "forecast_status"})

    presence = None
    if prm.get("segment_id"):
        presence = {s: float(v) for s, v in db.session.execute(
            sa.select(_sid(SegmentStorePresence.store_id, "s"), SegmentStorePresence.sales_share).where(
                SegmentStorePresence.organization_id == org_id,
                SegmentStorePresence.segment_id == uuid.UUID(prm["segment_id"]))).all()}
    inv["overlapping"] = _overlapping(org_id, inv, start, end)
    cands, excluded = cand_mod.build(inv, objective, window_days, policy["min_margin_pct"], presence)
    sort_col, asc = {"clear_excess": ("days_of_cover", False), "grow_revenue": ("daily_rate", False),
                     "protect_margin": ("margin_pct_full", False)}[objective]
    cands = cands.sort_values([sort_col, "sku"], ascending=[asc, True]).head(MAX_CANDIDATES).reset_index(drop=True)
    cands["cand_id"] = cands.index

    product_category = dict(zip(inv["product_id"], inv["category_id"]))
    progress(run, 35, f"Uplift and feasibility for {len(cands):,} candidates")
    el = engine.latest_elasticities(org_id) or _elasticities(org_id, product_category)
    outside = start <= last_day or end > last_day + timedelta(days=7 * fc.HORIZON)
    options = feasibility.evaluate(cands, {k: v["elasticity"] for k, v in el.items()}, policy, budget=budget,
                                   outside_window=outside)
    if options.empty:
        run.data_to = last_day
        return {"candidates": 0, "excluded": excluded, "selected": 0, "solver_status": "NO_CANDIDATES",
                "summary": "No candidates passed the filters",
                "discount_cost": 0.0, "objective_value": 0.0, "budget": budget, "last_sales_day": str(last_day)}
    options = options.merge(cands[["cand_id", "store_id", "product_id"]], on="cand_id")
    options["key"] = options["store_id"].astype(str) + ":" + options["product_id"].astype(str)
    progress(run, 60, f"CP-SAT over {len(options):,} options (5-30% steps)")
    result = optimizer.optimize(options, objective, budget)
    progress(run, 85, "Writing explanations")
    selected = result["selected"]

    col = optimizer.OBJECTIVE_COLUMN[objective]
    options["is_selected"] = [(c, s) in selected for c, s in zip(options["cand_id"], options["step_id"])]
    options["usable"] = options["status"] != "rejected"
    options["value"] = options[col]
    chosen = (options.sort_values(["cand_id", "is_selected", "usable", "value"], ascending=[True, False, False,
                                                                                            False])
              .groupby("cand_id").head(1).set_index("cand_id"))
    chosen = chosen.join(cands.set_index("cand_id")[[
        "sku", "product_name", "store_name", "on_hand", "reserved", "cost_price", "selling_price", "window_units",
        "days_of_cover", "daily_rate", "base_weekly", "weekly", "seasonal_index", "history_weeks", "category_id",
        "forecast_status", "method", "lower", "upper"]])
    chosen = chosen.sort_values(["is_selected", "usable", "value"], ascending=False)

    recs = []
    for rank, (cid, r) in enumerate(chosen.iterrows(), start=1):
        cover = None if not math.isfinite(r["days_of_cover"]) else round(float(r["days_of_cover"]), 1)
        cat = el.get(r["category_id"], {"elasticity": uplift.DEFAULT_ELASTICITY, "source": "default", "promos": 0})
        n = {"store_name": r["store_name"], "days_of_cover": cover, "available": float(r["available"]),
             "baseline_units": float(r["window_units"]), "window_days": window_days,
             "discount_pct": r["discount"] * 100, "expected_units": float(r["expected_units"]),
             "elasticity": float(r["elasticity"]), "margin_pct": r["margin_pct"], "min_margin":
                 policy["min_margin_pct"], "max_discount": policy["max_discount_pct"],
             "finance_pct": policy["finance_review_discount_pct"], "buffer": policy["safety_buffer_pct"],
             "reasons": list(r["reasons"]), "status": r["status"], "selected": bool(r["is_selected"])}
        snapshot = {
            "sku": r["sku"], "product_name": r["product_name"], "store_name": r["store_name"],
            "on_hand": int(r["on_hand"]), "reserved": int(r["reserved"]), "available": float(r["available"]),
            "cost_price": _f(r["cost_price"]), "selling_price": _f(r["selling_price"]),
            "unit_price": r["unit_price"], "margin_pct": r["margin_pct"], "discount_cost": r["discount_cost"],
            "forecast": {"status": r["forecast_status"], "history_weeks": int(r["history_weeks"]),
                         "base_weekly": float(r["base_weekly"]), "weekly": list(r["weekly"]),
                         "seasonal_index": list(r["seasonal_index"]), "window_units": round(float(r["window_units"]), 3),
                         "last_sales_day": str(last_day), "value_kind": "forecast", "method": r["method"],
                         "lower": None if not isinstance(r["lower"], list) else list(r["lower"]),
                         "upper": None if not isinstance(r["upper"], list) else list(r["upper"])},
            "days_of_cover": cover, "elasticity": {**cat, "category_id": r["category_id"]},
            "policy": policy, "objective": objective, "budget": budget, "segment_id": prm.get("segment_id"),
        }
        recs.append(Recommendation(
            organization_id=org_id, product_id=uuid.UUID(r["product_id"]), store_id=uuid.UUID(r["store_id"]),
            discount_pct=_dec(r["discount"] * 100), start_date=start, end_date=end,
            expected_units=_dec(r["expected_units"], "0.001"), expected_revenue=_dec(r["revenue"]),
            expected_margin=_dec(r["margin_value"]), score=float(r["value"]), value_kind="estimate",
            status=r["status"], objective=objective, selected=bool(r["is_selected"]), rank=rank,
            reasons=list(r["reasons"]), explanation=explain_mod.explain(n), input_snapshot=snapshot,
            policy_version=policy_row.version, model_run_id=run.id))
    db.session.add_all(recs)
    run.data_to = last_day
    by_status = chosen["status"].value_counts().to_dict()
    return {"candidates": int(len(cands)), "excluded": excluded, "selected": len(selected),
            "by_status": {k: int(v) for k, v in by_status.items()}, "solver_status": result["status"],
            "discount_cost": round(result["discount_cost"], 2), "objective_value": round(result["objective_value"], 2),
            "budget": budget, "last_sales_day": str(last_day), "policy": policy,
            "elasticity": el, "forecast_methods": {k: int(v) for k, v in fcs["method"].value_counts().items()},
            "summary": f"{len(selected)} promotions selected from {len(cands):,} candidates"}


def list_recommendations(args) -> dict:
    stmt = scoped(Recommendation).order_by(Recommendation.rank, Recommendation.id)
    if "run_id" in args:
        stmt = stmt.where(Recommendation.model_run_id == args["run_id"])
    else:
        latest = db.session.scalar(sa.select(ModelRun.id).where(
            ModelRun.organization_id == current_org_id(), ModelRun.kind == "recommendation",
            ModelRun.status == "succeeded").order_by(ModelRun.finished_at.desc()).limit(1))
        stmt = stmt.where(Recommendation.model_run_id == latest)
    for key in ("status", "store_id"):
        if key in args:
            stmt = stmt.where(getattr(Recommendation, key) == args[key])
    if "selected" in args:
        stmt = stmt.where(Recommendation.selected.is_(args["selected"]))
    page = paginate(stmt, args["page"], args["page_size"])
    page["items"] = [rec_view(r) for r in page["items"]]
    return page


def rec_view(r: Recommendation) -> dict:
    s = r.input_snapshot or {}
    return {**{c: getattr(r, c) for c in (
        "id", "product_id", "store_id", "discount_pct", "start_date", "end_date", "expected_units",
        "expected_revenue", "expected_margin", "score", "value_kind", "status", "objective", "selected", "rank",
        "reasons", "explanation", "policy_version", "model_run_id")},
        "run_id": r.model_run_id, "sku": s.get("sku"), "product_name": s.get("product_name"),
        "store_name": s.get("store_name"), "available": s.get("available"),
        "discount_cost": s.get("discount_cost"), "margin_pct": s.get("margin_pct"),
        "days_of_cover": s.get("days_of_cover"), "input_snapshot": s}


def generate_params(data: dict) -> dict:
    org_id = current_org_id()
    start, end = default_window(org_id)
    start, end = data.get("start_date", start), data.get("end_date", end)
    if end < start:
        abort(422, "end_date must be on or after start_date.")
    if (end - start).days > 62:
        abort(422, "Campaign window can be at most 63 days.")
    for sid in data.get("store_ids", []):
        get_or_404(Store, sid)
    if data.get("category_id"):
        get_or_404(Category, data["category_id"])
    return {"objective": data["objective"], "budget": str(data["budget"]), "start_date": start.isoformat(),
            "end_date": end.isoformat(), "store_ids": [str(s) for s in data.get("store_ids", [])],
            "category_id": str(data["category_id"]) if data.get("category_id") else None,
            "segment_id": str(get_or_404(Segment, data["segment_id"]).id) if data.get("segment_id") else None,
            "requested_by": str(current_user_id())}
