"""Policy settings (versioned) and the per store x product forecast explorer."""
from datetime import timedelta
from decimal import Decimal

import pandas as pd
import sqlalchemy as sa
from flask import abort

from app.ai import feasibility
from app.analytics.models import ModelRun
from app.campaigns.models import PolicyConfig
from app.common import audit
from app.common.tenant import current_org_id, current_user_id, get_or_404
from app.extensions import db
from app.inventory.models import Inventory
from app.organizations.models import Store
from app.planner.services import _elasticities, _forecasts, _last_day, current_policy, policy_dict
from app.products.models import Product
from app.sales.models import SalesDaily

POLICY_FIELDS = ("min_margin_pct", "max_discount_pct", "safety_buffer_pct", "finance_review_discount_pct",
                 "finance_review_budget")
HISTORY_WEEKS = 26


def policy_view(p: PolicyConfig) -> dict:
    return {"version": p.version, **{f: getattr(p, f) for f in POLICY_FIELDS}, "updated_at": p.created_at}


def get_policy() -> dict:
    p = current_policy(current_org_id())
    db.session.commit()  # persists defaults for a fresh org
    return policy_view(p)


def update_policy(data: dict) -> dict:
    """Never update in place: insert version+1 and move is_current (keeps the history auditable)."""
    org = current_org_id()
    old = current_policy(org)
    if data["finance_review_discount_pct"] > data["max_discount_pct"]:
        abort(422, "The finance review threshold cannot exceed the maximum discount.")
    new = PolicyConfig(organization_id=org, scope="org", scope_key="org", version=old.version + 1, is_current=True,
                       created_by=current_user_id(), **{f: Decimal(str(data[f])) for f in POLICY_FIELDS})
    old.is_current = False
    db.session.flush()
    db.session.add(new)
    audit.log("policy.update", new, before=policy_view(old), after=policy_view(new))
    db.session.commit()
    return policy_view(new)


def forecast_explorer(store_id, product_id) -> dict:
    org = current_org_id()
    store = get_or_404(Store, store_id)  # store users: own stores only
    product = get_or_404(Product, product_id)
    last = _last_day(org)
    if last is None:
        abort(404, "No sales history yet.")
    # ids as the DB renders them as text, matching how _forecasts reads them
    sid = db.session.scalar(sa.select(sa.cast(Store.id, sa.String)).where(Store.id == store.id))
    pid = db.session.scalar(sa.select(sa.cast(Product.id, sa.String)).where(Product.id == product.id))
    key = pd.DataFrame({"store_id": [sid], "product_id": [pid]})
    from app.planner import engine

    f = engine.overlay_forecasts(org, last, _forecasts(org, last, key, only_keys=True)).iloc[0]
    band = isinstance(f["lower"], list)

    since = last - timedelta(days=HISTORY_WEEKS * 7 - 1)
    rows = db.session.execute(sa.select(SalesDaily.day, SalesDaily.units, SalesDaily.is_promo,
                                        SalesDaily.was_out_of_stock, SalesDaily.value_kind)
                              .where(SalesDaily.organization_id == org, SalesDaily.store_id == store.id,
                                     SalesDaily.product_id == product.id, SalesDaily.day >= since)).all()
    df = pd.DataFrame(rows, columns=["day", "units", "promo", "oos", "kind"])
    observed = "synthetic" if (df["kind"] == "synthetic").any() else "actual"
    history = []
    for w in range(HISTORY_WEEKS - 1, -1, -1):
        hi, lo = last - timedelta(days=7 * w), last - timedelta(days=7 * w + 6)
        wk = df[(df["day"] >= lo) & (df["day"] <= hi)]
        history.append({"week_ending": hi.isoformat(), "units": int(wk["units"].sum()),
                        "promo": bool(wk["promo"].any()), "out_of_stock": bool(wk["oos"].any()),
                        "value_kind": observed})
    future = [{"week_ending": (last + timedelta(days=7 * h)).isoformat(), "units": round(float(u), 1),
               "lower": round(float(f["lower"][h - 1]), 1) if band else None,
               "upper": round(float(f["upper"][h - 1]), 1) if band else None,
               "seasonal_index": float(i), "value_kind": "forecast"}
              for h, (u, i) in enumerate(zip(f["weekly"], f["seasonal_index"]), start=1)]

    cat = db.session.scalar(sa.select(sa.cast(Product.category_id, sa.String)).where(Product.id == product.id))
    # reuse the elasticities of the latest recommendation run; learn them only if there is none
    latest = db.session.scalar(sa.select(ModelRun.metrics).where(
        ModelRun.organization_id == org, ModelRun.kind == "recommendation", ModelRun.status == "succeeded")
        .order_by(ModelRun.finished_at.desc()).limit(1))
    known = engine.latest_elasticities(org) or (latest or {}).get("elasticity") or {}
    el = known.get(cat) or _elasticities(org, {pid: cat}).get(cat) or {
        "elasticity": 1.5, "source": "default", "promos": 0}
    inv = db.session.scalars(sa.select(Inventory).where(Inventory.organization_id == org,
                                                        Inventory.store_id == store.id,
                                                        Inventory.product_id == product.id)).first()
    available = (inv.on_hand - inv.reserved) if inv else 0
    policy = policy_dict(current_policy(org))
    two_weeks = float(sum(f["weekly"][:2]))
    cost = None if product.cost_price is None else float(product.cost_price)
    price = None if product.selling_price is None else float(product.selling_price)
    scenarios = [{**{k: r[k] for k in ("discount", "expected_units", "status", "reasons", "margin_pct", "revenue",
                                        "margin_value", "discount_cost")}, "value_kind": "estimate"}
                 for r in (feasibility.check(available=float(available), cost=cost, price=price,
                                             baseline_units=two_weeks, elasticity=el["elasticity"], discount=d,
                                             policy=policy, insufficient_history=f["status"] != "ok")
                           for d in feasibility.STEPS)]
    return {"store": {"id": store.id, "name": store.name}, "sku": product.sku, "product_name": product.name,
            "cost_price": product.cost_price, "selling_price": product.selling_price, "last_sales_day": last,
            "status": f["status"], "method": f["method"], "history_weeks": int(f["history_weeks"]), "base_weekly": float(f["base_weekly"]),
            "clean_weeks": int(f["clean_weeks"]), "available": available, "elasticity": el,
            "history": history, "forecast": future, "scenarios_2w": scenarios, "policy": policy}
