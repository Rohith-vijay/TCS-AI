"""Campaign workflow. One transition table; anything else is 409.

draft -submit-> submitted -approve (per required review)-> in_review ... -> approved -schedule-> scheduled
-activate-> active <-pause/resume-> paused -complete-> completed;  reject: submitted|in_review -> rejected;
cancel: draft|submitted|in_review|approved|scheduled -> cancelled.

Submit: 409 when an approved/scheduled/active/paused campaign overlaps on store x product x dates; sets the
required reviews: inventory always, finance when a discount or the budget exceeds the policy thresholds.
The last required approval re-checks stock and reserves ceil(expected_units) per item in one transaction and picks a
control group (10% customer holdout for a segment campaign, otherwise one matched store per promoted store).
Reservations are released on reject / cancel / complete.
"""
import csv
import hashlib
import io
import math
import uuid
from decimal import Decimal

import sqlalchemy as sa
from flask import abort
from werkzeug.exceptions import Conflict

from app.campaigns.models import Campaign, CampaignApproval, CampaignItem, Recommendation
from app.common import audit
from app.common.pagination import paginate
from app.common.tenant import current_org_id, current_role, current_user_id, get_or_404, scoped
from app.common.types import utcnow
from app.extensions import db
from app.inventory.models import Inventory
from app.organizations.models import Store
from app.planner.services import current_policy
from app.products.models import Product

TRANSITIONS = {  # action -> (from statuses, to status). approve may land in in_review until all reviews are in.
    "submit": ({"draft"}, "submitted"),
    "approve": ({"submitted", "in_review"}, "approved"),
    "reject": ({"submitted", "in_review"}, "rejected"),
    "schedule": ({"approved"}, "scheduled"),
    "activate": ({"scheduled"}, "active"),
    "pause": ({"active"}, "paused"),
    "resume": ({"paused"}, "active"),
    "complete": ({"active", "paused"}, "completed"),
    "cancel": ({"draft", "submitted", "in_review", "approved", "scheduled"}, "cancelled"),
}
REVIEWERS = {"admin", "inventory", "finance"}
OPERATORS = {"admin", "marketing"}
ACTION_ROLES = {a: (REVIEWERS if a in ("approve", "reject") else OPERATORS) for a in TRANSITIONS}
ROLE_STAGE = {"inventory": "inventory", "finance": "finance"}  # admin may sign off every pending stage
LIVE = ("approved", "scheduled", "active", "paused")  # hold stock; block overlapping campaigns
CONTROL_SHARE = 10  # percent


def conflict(message: str, details=None):
    exc = Conflict(message)
    if details is not None:
        exc.data = {"messages": details}
    raise exc


def _items(campaign_id) -> list[CampaignItem]:
    return list(db.session.scalars(sa.select(CampaignItem).where(
        CampaignItem.organization_id == current_org_id(), CampaignItem.campaign_id == campaign_id)
        .order_by(CampaignItem.store_id, CampaignItem.product_id)))


def _totals(items) -> dict:
    s = lambda attr: sum((getattr(i, attr) or Decimal(0)) for i in items)  # noqa: E731
    return {"item_count": len(items), "expected_units": s("expected_units"), "expected_revenue":
            s("expected_revenue"), "expected_margin": s("expected_margin"),
            "max_discount_pct": max((i.discount_pct for i in items), default=None)}


def _base(c: Campaign, items) -> dict:
    return {**{k: getattr(c, k) for k in ("id", "name", "status", "objective", "start_date", "end_date", "budget",
                                          "needs_finance_review", "created_by", "created_at", "updated_at")},
            **_totals(items), "value_kind": "estimate"}


def pending_reviews(c: Campaign) -> list[str]:
    done = set(db.session.scalars(sa.select(CampaignApproval.stage).where(
        CampaignApproval.campaign_id == c.id, CampaignApproval.decision == "approved",
        CampaignApproval.decided_at >= (c.submitted_at or c.created_at))))
    return [s for s in (c.required_reviews or []) if s not in done]


def _stages_for(role: str, pending: list[str]) -> list[str]:
    if role == "admin":
        return list(pending)
    stage = ROLE_STAGE.get(role)
    return [stage] if stage in pending else []


def allowed_actions(c: Campaign, role: str) -> list[str]:
    acts = [a for a, (src, _) in TRANSITIONS.items() if c.status in src and role in ACTION_ROLES[a]]
    if {"approve", "reject"} & set(acts) and not _stages_for(role, pending_reviews(c)):
        acts = [a for a in acts if a not in ("approve", "reject")]
    return acts


def detail(campaign_id) -> dict:
    c = get_or_404(Campaign, campaign_id)
    items = _items(c.id)
    products = {p.id: p for p in db.session.scalars(sa.select(Product).where(
        Product.id.in_({i.product_id for i in items})))}
    stores = dict(db.session.execute(sa.select(Store.id, Store.name).where(
        Store.id.in_({i.store_id for i in items}))).all())
    approvals = db.session.scalars(sa.select(CampaignApproval).where(
        CampaignApproval.organization_id == current_org_id(), CampaignApproval.campaign_id == c.id)
        .order_by(CampaignApproval.decided_at)).all()
    return {**_base(c, items), "approvals": approvals, "allowed_actions": allowed_actions(c, current_role()),
            "required_reviews": c.required_reviews or [], "pending_reviews": pending_reviews(c),
            "control_group": _control_view(c.control_group), "segment_id": c.segment_id,
            "submitted_at": c.submitted_at, "approved_at": c.approved_at,
            "items": [{**{k: getattr(i, k) for k in (
                "id", "product_id", "store_id", "recommendation_id", "discount_pct", "reserved_qty", "expected_units",
                "expected_revenue", "expected_margin", "value_kind")},
                "sku": products[i.product_id].sku, "product_name": products[i.product_id].name,
                "store_name": stores.get(i.store_id)} for i in items]}


def list_campaigns(args) -> dict:
    stmt = scoped(Campaign).order_by(Campaign.created_at.desc(), Campaign.id)
    if "status" in args:
        stmt = stmt.where(Campaign.status == args["status"])
    page = paginate(stmt, args["page"], args["page_size"])
    ids = [c.id for c in page["items"]]
    by_campaign: dict = {i: [] for i in ids}
    for it in db.session.scalars(sa.select(CampaignItem).where(CampaignItem.campaign_id.in_(ids))):
        by_campaign[it.campaign_id].append(it)
    page["items"] = [_base(c, by_campaign[c.id]) for c in page["items"]]
    return page


def create(data: dict) -> dict:
    org_id = current_org_id()
    ids = list(dict.fromkeys(data["recommendation_ids"]))
    recs = db.session.scalars(scoped(Recommendation).where(Recommendation.id.in_(ids))).all()
    if len(recs) != len(ids):
        abort(404, "One or more recommendations were not found.")
    if bad := [str(r.id) for r in recs if r.status == "rejected"]:
        abort(422, f"Rejected recommendations cannot be added to a campaign: {', '.join(bad)}")
    keys = [(r.store_id, r.product_id) for r in recs]
    if len(set(keys)) != len(keys):
        abort(422, "A campaign can hold one discount per store and product.")
    objectives = {r.objective for r in recs}
    budget = data.get("budget")
    if budget is None:
        budget = sum((Decimal(str((r.input_snapshot or {}).get("discount_cost") or 0)) for r in recs), Decimal(0))
    c = Campaign(organization_id=org_id, name=data["name"], status="draft",
                 objective=objectives.pop() if len(objectives) == 1 else None,
                 start_date=min(r.start_date for r in recs), end_date=max(r.end_date for r in recs),
                 budget=Decimal(budget).quantize(Decimal("0.01")), created_by=current_user_id(),
                 control_group={"method": "none"}, segment_id=data.get("segment_id"), required_reviews=[])
    if c.segment_id:
        from app.customers.models import Segment

        get_or_404(Segment, c.segment_id)
    db.session.add(c)
    db.session.flush()
    for r in recs:
        db.session.add(CampaignItem(
            organization_id=org_id, campaign_id=c.id, recommendation_id=r.id, product_id=r.product_id,
            store_id=r.store_id, discount_pct=r.discount_pct, reserved_qty=0, expected_units=r.expected_units,
            expected_revenue=r.expected_revenue, expected_margin=r.expected_margin, value_kind="estimate"))
    audit.log("campaign.create", c, after={"name": c.name, "recommendations": [str(i) for i in ids],
                                           "budget": str(c.budget)})
    db.session.commit()
    return detail(c.id)


def _reserve_qty(item: CampaignItem) -> int:
    return max(1, math.ceil(item.expected_units or 0))


def _overlaps(c: Campaign, items) -> list[dict]:
    keys = {(i.store_id, i.product_id) for i in items}
    if not keys:
        return []
    other = (sa.select(Campaign.id, Campaign.name, CampaignItem.store_id, CampaignItem.product_id)
             .join(CampaignItem, CampaignItem.campaign_id == Campaign.id)
             .where(Campaign.organization_id == c.organization_id, Campaign.status.in_(LIVE),
                    Campaign.id != c.id, Campaign.start_date <= c.end_date, Campaign.end_date >= c.start_date,
                    CampaignItem.product_id.in_({k[1] for k in keys})))
    return [{"campaign_id": str(r.id), "campaign": r.name, "store_id": str(r.store_id),
             "product_id": str(r.product_id)}
            for r in db.session.execute(other) if (r.store_id, r.product_id) in keys]


def _release(c: Campaign, items, reason: str) -> None:
    for it in items:
        if it.reserved_qty > 0:
            db.session.execute(sa.update(Inventory).where(
                Inventory.organization_id == c.organization_id, Inventory.store_id == it.store_id,
                Inventory.product_id == it.product_id).values(
                reserved=sa.case((Inventory.reserved >= it.reserved_qty, Inventory.reserved - it.reserved_qty),
                                 else_=0)))
            it.reserved_qty = 0


def _reserve(c: Campaign, items) -> None:
    short = []
    for it in items:
        qty = _reserve_qty(it)
        res = db.session.execute(sa.update(Inventory).where(
            Inventory.organization_id == c.organization_id, Inventory.store_id == it.store_id,
            Inventory.product_id == it.product_id, Inventory.on_hand - Inventory.reserved >= qty)
            .values(reserved=Inventory.reserved + qty))
        if res.rowcount != 1:
            inv = db.session.execute(sa.select(Inventory.on_hand, Inventory.reserved).where(
                Inventory.organization_id == c.organization_id, Inventory.store_id == it.store_id,
                Inventory.product_id == it.product_id)).first()
            short.append({"store_id": str(it.store_id), "product_id": str(it.product_id), "needed": qty,
                          "available": (inv.on_hand - inv.reserved) if inv else 0, "reason": "STOCK_SHORT"})
        else:
            it.reserved_qty = qty
    if short:
        db.session.rollback()
        conflict("Not enough available stock to approve; another campaign may have reserved it.",
                 {"stock_short": short})


def _stock_short(c: Campaign, items) -> list[dict]:
    short = []
    for it in items:
        inv = db.session.execute(sa.select(Inventory.on_hand, Inventory.reserved).where(
            Inventory.organization_id == c.organization_id, Inventory.store_id == it.store_id,
            Inventory.product_id == it.product_id)).first()
        avail = (inv.on_hand - inv.reserved) if inv else 0
        if avail < _reserve_qty(it):
            short.append({"store_id": str(it.store_id), "product_id": str(it.product_id),
                          "needed": _reserve_qty(it), "available": avail, "reason": "STOCK_SHORT"})
    return short


def _bucket(*parts) -> int:
    return int(hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()[:8], 16) % 100


def _control_group(c: Campaign, items) -> dict:
    """10% customer holdout (segment campaign) or one matched non-promoted store per promoted store."""
    if c.segment_id:
        from app.customers.models import SegmentMembership

        members = [str(m) for m in db.session.scalars(sa.select(SegmentMembership.customer_id).where(
            SegmentMembership.organization_id == c.organization_id, SegmentMembership.segment_id == c.segment_id))]
        hold = sorted(m for m in members if _bucket(c.id, m) < CONTROL_SHARE)
        return {"method": "customer_holdout", "share_pct": CONTROL_SHARE, "targeted": len(members) - len(hold),
                "holdout": len(hold), "customer_ids": hold, "value_kind": "estimate"}
    promoted = {str(i.store_id) for i in items}
    stores = {str(s.id): s for s in db.session.scalars(sa.select(Store).where(
        Store.organization_id == c.organization_id, Store.is_active.is_(True)))}
    pool = [s for s in stores if s not in promoted]
    from app.planner.engine import latest_result

    graph = (latest_result(c.organization_id, "store_graph") or {}).get("result") or {}
    weight: dict = {}
    for e in graph.get("edges", []):
        weight[(e["source"], e["target"])] = weight[(e["target"], e["source"])] = e["weight"]
    pairs = {}
    for s in sorted(promoted):
        if not pool:
            pairs[s] = None
            continue
        same_region = lambda x: stores[x].region_id == stores[s].region_id if s in stores else False  # noqa: E731
        pairs[s] = max(pool, key=lambda x: (weight.get((s, x), 0.0), same_region(x), -_bucket(s, x)))
    return {"method": "matched_stores", "pairs": pairs, "value_kind": "estimate",
            "basis": "store graph weight" if weight else "same region"}


def _control_view(cg: dict | None) -> dict:
    cg = dict(cg or {"method": "none"})
    cg.pop("customer_ids", None)  # large; used only for results
    return cg


def transition(campaign_id, action: str, comment: str | None = None) -> dict:
    role = current_role()
    if action not in TRANSITIONS:
        abort(404)
    if role not in ACTION_ROLES[action]:
        abort(403, "You do not have permission to perform this action.")
    # lock the campaign row (Postgres) so two approvals cannot interleave
    c = db.session.scalars(scoped(Campaign).where(Campaign.id == _uuid(campaign_id)).with_for_update()).first()
    if c is None:
        abort(404)
    src, dst = TRANSITIONS[action]
    if c.status not in src:
        conflict(f"Cannot {action} a campaign that is {c.status}.")
    items = _items(c.id)
    before = {"status": c.status}

    if action == "submit":
        if not items:
            abort(422, "Add at least one item before submitting.")
        if clashes := _overlaps(c, items):
            conflict("Another campaign already promotes the same product in the same store on overlapping dates.",
                     {"overlaps": clashes})
        policy = current_policy(c.organization_id)
        c.needs_finance_review = any(i.discount_pct > policy.finance_review_discount_pct for i in items) or (
            c.budget > policy.finance_review_budget)
        c.required_reviews = ["inventory"] + (["finance"] if c.needs_finance_review else [])
        c.submitted_at = utcnow()
    elif action in ("approve", "reject"):
        stages = _stages_for(role, pending_reviews(c))
        if not stages:
            if role == "finance" and "finance" not in (c.required_reviews or []):
                conflict("This campaign does not need a finance review.")
            conflict(f"No {ROLE_STAGE.get(role, role)} review is pending on this campaign.")
        if action == "approve" and "inventory" in stages and (short := _stock_short(c, items)):
            conflict("Not enough available stock for this campaign.", {"stock_short": short})
        for stage in stages:
            db.session.add(CampaignApproval(
                organization_id=c.organization_id, campaign_id=c.id, approver_user_id=current_user_id(),
                stage=stage, decision="approved" if action == "approve" else "rejected", comment=comment,
                decided_at=utcnow()))
        db.session.flush()
        if action == "approve":
            if pending_reviews(c):
                dst = "in_review"
            else:  # last sign-off: reserve stock atomically, pick the control group
                if clashes := _overlaps(c, items):
                    conflict("Another approved campaign already promotes the same product in the same store on "
                             "overlapping dates.", {"overlaps": clashes})
                _reserve(c, items)
                c.control_group = _control_group(c, items)
                c.approved_at = utcnow()
        else:
            _release(c, items, action)
    elif action in ("complete", "cancel"):
        _release(c, items, action)

    c.status = dst
    audit.log(f"campaign.{action}", c, before=before, after={
        "status": dst, "comment": comment, "required_reviews": c.required_reviews,
        "reserved": {f"{i.store_id}:{i.product_id}": i.reserved_qty for i in items}})
    db.session.commit()
    return detail(c.id)


def export(campaign_id, fmt: str):
    """Execution file for stores / POS: one row per store x product."""
    d = detail(campaign_id)
    c = get_or_404(Campaign, campaign_id)
    codes = dict(db.session.execute(sa.select(Store.id, Store.code).where(
        Store.id.in_({i["store_id"] for i in d["items"]}))).all())
    rows = [{"campaign": d["name"], "status": d["status"], "store_code": codes.get(i["store_id"]),
             "store_name": i["store_name"], "sku": i["sku"], "product_name": i["product_name"],
             "discount_pct": str(i["discount_pct"]), "start_date": c.start_date.isoformat(),
             "end_date": c.end_date.isoformat(), "reserved_qty": i["reserved_qty"],
             "expected_units": str(i["expected_units"]), "value_kind": "estimate"} for i in d["items"]]
    audit.log("campaign.export", c, after={"format": fmt, "rows": len(rows)})
    db.session.commit()
    if fmt == "json":
        return {"campaign_id": str(c.id), "name": c.name, "control_group": _control_view(c.control_group),
                "items": rows}
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]) if rows else ["campaign"])
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def advance_all(today) -> dict:
    """Beat: scheduled -> active on start_date; active/paused -> completed after end_date (releases stock)."""
    started = ended = 0
    for c in db.session.scalars(sa.select(Campaign).where(Campaign.status == "scheduled",
                                                          Campaign.start_date <= today)):
        c.status = "active"
        audit.log("campaign.activate", c, before={"status": "scheduled"}, after={"status": "active", "by": "beat"})
        started += 1
    for c in db.session.scalars(sa.select(Campaign).where(Campaign.status.in_(("active", "paused")),
                                                          Campaign.end_date < today)):
        items = list(db.session.scalars(sa.select(CampaignItem).where(CampaignItem.campaign_id == c.id)))
        _release(c, items, "complete")
        before = c.status
        c.status = "completed"
        audit.log("campaign.complete", c, before={"status": before}, after={"status": "completed", "by": "beat"})
        ended += 1
    db.session.commit()
    return {"activated": started, "completed": ended}


def _uuid(v):
    try:
        return v if isinstance(v, uuid.UUID) else uuid.UUID(str(v))
    except ValueError:
        abort(404)


def performance(campaign_id) -> dict:
    """Actual sales in the campaign window vs the estimate and vs the 28 days before it.
    Observed numbers carry the data's value_kind (actual/synthetic); expectations are estimates."""
    from datetime import timedelta

    from app.sales.models import SalesDaily

    c = get_or_404(Campaign, campaign_id)
    items = _items(c.id)
    org = c.organization_id
    pre_start = c.start_date - timedelta(days=28)
    days = (c.end_date - c.start_date).days + 1
    rows = db.session.execute(
        sa.select(SalesDaily.store_id, SalesDaily.product_id, SalesDaily.day, SalesDaily.units, SalesDaily.revenue,
                  SalesDaily.is_promo, SalesDaily.value_kind)
        .where(SalesDaily.organization_id == org, SalesDaily.day >= pre_start, SalesDaily.day <= c.end_date,
               SalesDaily.product_id.in_({i.product_id for i in items}),
               SalesDaily.store_id.in_({i.store_id for i in items}))).all()
    last_day = db.session.scalar(sa.select(sa.func.max(SalesDaily.day)).where(SalesDaily.organization_id == org))
    kinds = {r.value_kind for r in rows}
    observed = "synthetic" if "synthetic" in kinds else "actual"
    elapsed = 0 if last_day is None or last_day < c.start_date else (min(last_day, c.end_date) - c.start_date).days + 1
    by_key: dict = {}
    for r in rows:
        k = by_key.setdefault((r.store_id, r.product_id), {"units": 0, "revenue": Decimal(0), "pre_units": 0,
                                                           "pre_days": 28})
        if r.day >= c.start_date:
            k["units"] += r.units
            k["revenue"] += r.revenue
        elif r.is_promo:
            k["pre_days"] -= 1
        else:
            k["pre_units"] += r.units
    out, tot = [], {"units": 0, "revenue": Decimal(0), "expected_units": Decimal(0), "baseline_units": 0.0}
    names = detail(c.id)["items"]
    for it, view in zip(items, names):
        k = by_key.get((it.store_id, it.product_id), {"units": 0, "revenue": Decimal(0), "pre_units": 0,
                                                      "pre_days": 28})
        baseline = k["pre_units"] / max(k["pre_days"], 1) * elapsed
        exp = (it.expected_units or Decimal(0)) * Decimal(elapsed) / Decimal(days)
        out.append({"sku": view["sku"], "product_name": view["product_name"], "store_name": view["store_name"],
                    "discount_pct": it.discount_pct, "actual_units": k["units"], "actual_revenue": k["revenue"],
                    "expected_units_to_date": round(float(exp), 1), "baseline_units_to_date": round(baseline, 1),
                    "lift_vs_baseline": round(k["units"] / baseline, 3) if baseline > 0 else None})
        tot["units"] += k["units"]
        tot["revenue"] += k["revenue"]
        tot["expected_units"] += exp
        tot["baseline_units"] += baseline
    return {
        "campaign_id": c.id, "status": c.status, "days": days, "days_with_data": elapsed,
        "observed_value_kind": observed,
        "totals": {"actual_units": {"value": tot["units"], "value_kind": observed},
                   "actual_revenue": {"value": float(tot["revenue"]), "value_kind": observed},
                   "expected_units_to_date": {"value": round(float(tot["expected_units"]), 1),
                                              "value_kind": "estimate"},
                   "baseline_units_to_date": {"value": round(tot["baseline_units"], 1), "value_kind": "estimate"},
                   "lift_vs_baseline": {"value": round(tot["units"] / tot["baseline_units"], 3)
                                        if tot["baseline_units"] > 0 else None, "value_kind": "estimate"}},
        "items": out,
    }
