"""Dashboard: every number/series carries value_kind (actual | forecast | estimate | synthetic)."""
from datetime import timedelta
from decimal import Decimal

import pandas as pd
import sqlalchemy as sa

from app.ai import forecast as fc
from app.campaigns.models import Campaign, CampaignItem
from app.common.tenant import current_org_id, current_role, current_store_ids
from app.extensions import db
from app.inventory.models import Inventory
from app.products.models import Category, Product
from app.sales.models import SalesDaily

WEEKS = 26


def _kind(kinds: set) -> str:
    """Observed data is 'actual' unless any of it is synthetic (demo seed)."""
    return "synthetic" if "synthetic" in kinds else "actual"


def dashboard() -> dict:
    org = current_org_id()
    store_filter = current_store_ids() if current_role() == "store" else None

    def sd(stmt):
        stmt = stmt.where(SalesDaily.organization_id == org)
        return stmt.where(SalesDaily.store_id.in_(store_filter)) if store_filter is not None else stmt

    last = db.session.scalar(sd(sa.select(sa.func.max(SalesDaily.day))))
    out = {"last_sales_day": last, "kpis": {}, "series": {}}
    if last is None:
        return out
    kinds = {k for (k,) in db.session.execute(sd(sa.select(SalesDaily.value_kind).distinct()))}
    observed = _kind(kinds)

    since = last - timedelta(days=WEEKS * 7 - 1)
    daily = pd.DataFrame(db.session.execute(sd(
        sa.select(SalesDaily.day, sa.func.sum(SalesDaily.units), sa.func.sum(SalesDaily.revenue),
                  sa.func.sum(sa.case((SalesDaily.is_promo.is_(True), SalesDaily.revenue), else_=0)))
        .where(SalesDaily.day >= last - timedelta(days=fc.N_WEEKS * 7 - 1)).group_by(SalesDaily.day))).all(),
        columns=["day", "units", "revenue", "promo_revenue"])
    for c in ("units", "revenue", "promo_revenue"):
        daily[c] = daily[c].astype(float)
    daily["week"] = ((pd.Timestamp(last) - pd.to_datetime(daily["day"])).dt.days // 7)
    recent = daily[daily["day"] >= since]
    weekly = recent.groupby("week").agg(units=("units", "sum"), revenue=("revenue", "sum")).sort_index(
        ascending=False)
    week_points = [{"week_ending": (last - timedelta(days=7 * int(w))).isoformat(),
                    "units": round(r.units), "revenue": round(r.revenue, 2), "value_kind": observed}
                   for w, r in weekly.iterrows()]
    fweeks = fc.aggregate_forecast(daily[["day", "units"]], last)
    fpoints = [{"week_ending": (last + timedelta(days=7 * h)).isoformat(), "units": round(u),
                "value_kind": "forecast"} for h, u in enumerate(fweeks, start=1)]
    out["series"]["weekly_sales"] = {"value_kind": observed, "points": week_points}
    out["series"]["forecast_units"] = {"value_kind": "forecast", "points": fpoints,
                                       "method": "last 4 clean weeks x seasonal index"}

    last28 = daily[daily["day"] > last - timedelta(days=28)]
    rev28 = last28["revenue"].sum()
    out["kpis"]["revenue_28d"] = {"value": round(rev28, 2), "value_kind": observed}
    out["kpis"]["units_28d"] = {"value": int(last28["units"].sum()), "value_kind": observed}
    out["kpis"]["promo_revenue_share_28d"] = {
        "value": round(last28["promo_revenue"].sum() / rev28, 4) if rev28 else 0.0, "value_kind": observed}
    out["kpis"]["forecast_units_next_4w"] = {"value": int(round(sum(fweeks))), "value_kind": "forecast"}

    cat = db.session.execute(sd(
        sa.select(Category.name, sa.func.sum(SalesDaily.revenue))
        .join(Product, Product.id == SalesDaily.product_id).join(Category, Category.id == Product.category_id)
        .where(SalesDaily.day > last - timedelta(days=28)).group_by(Category.name)
        .order_by(sa.func.sum(SalesDaily.revenue).desc()))).all()
    out["series"]["category_revenue_28d"] = {"value_kind": observed, "points": [
        {"category": n, "revenue": float(v or 0), "value_kind": observed} for n, v in cat]}

    inv = sa.select(sa.func.count(), sa.func.count().filter(
        Inventory.on_hand - Inventory.reserved <= Inventory.reorder_level),
        sa.func.coalesce(sa.func.sum(Inventory.reserved), 0)).where(Inventory.organization_id == org)
    if store_filter is not None:
        inv = inv.where(Inventory.store_id.in_(store_filter))
    total, low, reserved = db.session.execute(inv).one()
    out["kpis"]["low_stock_items"] = {"value": int(low), "value_kind": "actual"}
    out["kpis"]["reserved_units"] = {"value": int(reserved), "value_kind": "actual"}
    out["series"]["stock_status"] = {"value_kind": "actual", "points": [
        {"status": "low", "count": int(low), "value_kind": "actual"},
        {"status": "ok", "count": int(total - low), "value_kind": "actual"}]}

    by_status = dict(db.session.execute(sa.select(Campaign.status, sa.func.count()).where(
        Campaign.organization_id == org).group_by(Campaign.status)).all())
    out["series"]["campaigns_by_status"] = {"value_kind": "actual", "points": [
        {"status": s, "count": int(n), "value_kind": "actual"} for s, n in sorted(by_status.items())]}
    out["kpis"]["pending_approvals"] = {"value": int(by_status.get("submitted", 0)), "value_kind": "actual"}
    planned = db.session.execute(
        sa.select(sa.func.coalesce(sa.func.sum(CampaignItem.expected_revenue), 0),
                  sa.func.coalesce(sa.func.sum(CampaignItem.expected_margin), 0))
        .join(Campaign, Campaign.id == CampaignItem.campaign_id)
        .where(Campaign.organization_id == org, Campaign.status == "approved")).one()
    out["kpis"]["approved_expected_revenue"] = {"value": float(Decimal(planned[0])), "value_kind": "estimate"}
    out["kpis"]["approved_expected_margin"] = {"value": float(Decimal(planned[1])), "value_kind": "estimate"}
    return out
