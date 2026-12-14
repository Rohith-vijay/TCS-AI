"""AI planner + campaign workflow tests (the 5 required demo checks are marked REQUIRED)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
import sqlalchemy as sa

from app.ai import feasibility, forecast as fc, optimizer, uplift
from app.campaigns.models import Campaign, PolicyConfig, Recommendation
from app.common.models import AuditLog
from app.inventory.models import Inventory
from app.organizations.models import Store
from app.products.models import Category, Product
from app.sales.models import SalesDaily

from .helpers import assert_tenant_isolated, auth, make_org, make_user, token_for

POLICY = {"min_margin_pct": 10.0, "max_discount_pct": 30.0, "safety_buffer_pct": 15.0,
          "finance_review_discount_pct": 20.0}
LAST = date(2026, 11, 30)


@pytest.fixture
def ctx(client, db):
    org = make_org("Acme")
    store = Store(organization_id=org.id, code="S1", name="Store One", timezone="UTC")
    cat = Category(organization_id=org.id, code="BEV", name="Beverages")
    db.session.add_all([store, cat])
    db.session.flush()
    products = []
    for i, (cost, price, on_hand, rate) in enumerate([(50, 100, 400, 2), (60, 100, 400, 3), (88, 100, 400, 2),
                                                      (40, 100, 5, 3)]):
        p = Product(organization_id=org.id, sku=f"SKU-{i}", name=f"Product {i}", category_id=cat.id,
                    cost_price=Decimal(cost), selling_price=Decimal(price))
        db.session.add(p)
        db.session.flush()
        db.session.add(Inventory(organization_id=org.id, store_id=store.id, product_id=p.id, on_hand=on_hand))
        days = [LAST - timedelta(days=d) for d in range(7 * 20)]
        db.session.execute(sa.insert(SalesDaily), [{
            "id": uuid.uuid4(), "organization_id": org.id, "store_id": store.id, "product_id": p.id, "day": d,
            "units": rate, "revenue": Decimal(rate * price), "is_promo": False, "discount_pct": Decimal(0),
            "was_out_of_stock": False, "value_kind": "synthetic"} for d in days])
        products.append(p)
    db.session.add(PolicyConfig(organization_id=org.id, scope="org", scope_key="org", version=1, is_current=True,
                                min_margin_pct=Decimal(10), max_discount_pct=Decimal(30),
                                safety_buffer_pct=Decimal(15), finance_review_discount_pct=Decimal(20),
                                finance_review_budget=Decimal(1_000_000)))
    db.session.commit()
    users = {r: make_user(org, r) for r in ("admin", "marketing", "finance", "inventory")}
    tokens = {r: auth(token_for(client, u)) for r, u in users.items()}
    return {"org": org, "store": store, "products": products, "h": tokens}


def make_rec(ctx, product, discount=10, units=20, start=date(2026, 12, 7), days=14, status="feasible"):
    r = Recommendation(organization_id=ctx["org"].id, product_id=product.id, store_id=ctx["store"].id,
                       discount_pct=Decimal(discount), start_date=start, end_date=start + timedelta(days=days - 1),
                       expected_units=Decimal(units), expected_revenue=Decimal(units * 90),
                       expected_margin=Decimal(units * 20), status=status, objective="clear_excess",
                       policy_version=1, input_snapshot={"discount_cost": units * discount})
    from app.extensions import db
    db.session.add(r)
    db.session.commit()
    return r


def new_campaign(client, ctx, recs, name="Camp"):
    resp = client.post("/api/v1/campaigns", json={"name": name, "recommendation_ids": [str(r.id) for r in recs]},
                       headers=ctx["h"]["marketing"])
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def act(client, ctx, cid, action, role, **body):
    return client.post(f"/api/v1/campaigns/{cid}/{action}", json=body, headers=ctx["h"][role])


# ------------------------------------------------------------------ REQUIRED 1
def test_org_b_cannot_read_org_a_products(client, db, ctx):
    pid = ctx["products"][0].id
    assert client.get(f"/api/v1/products/{pid}", headers=ctx["h"]["admin"]).status_code == 200
    assert_tenant_isolated(client, "GET", f"/api/v1/products/{pid}")


# ------------------------------------------------------------------ REQUIRED 2
def test_marketing_cannot_approve(client, db, ctx):
    c = new_campaign(client, ctx, [make_rec(ctx, ctx["products"][0])])
    assert act(client, ctx, c["id"], "submit", "marketing").status_code == 200
    resp = act(client, ctx, c["id"], "approve", "marketing")
    assert resp.status_code == 403
    assert db.session.get(Campaign, uuid.UUID(c["id"])).status == "submitted"


# ------------------------------------------------------------------ REQUIRED 3
def test_feasibility_rejects_below_margin_discount():
    # cost 85, price 100: 10% off -> unit price 90, margin 5.6% < 10% policy minimum
    r = feasibility.check(available=500, cost=85.0, price=100.0, baseline_units=20, elasticity=1.5, discount=0.10,
                          policy=POLICY)
    assert r["status"] == "rejected"
    assert "MARGIN_BELOW_MIN" in r["reasons"]
    ok = feasibility.check(available=500, cost=50.0, price=100.0, baseline_units=20, elasticity=1.5,
                           discount=0.10, policy=POLICY)
    assert ok["status"] == "feasible" and ok["reasons"] == []


def test_feasibility_reason_codes():
    base = dict(cost=50.0, price=100.0, baseline_units=20, elasticity=1.5, policy=POLICY)
    assert feasibility.check(available=500, discount=0.35, **base)["reasons"][:1] == ["DISCOUNT_ABOVE_MAX"]
    short = feasibility.check(available=10, discount=0.10, **base)  # expects 23 units
    assert short["status"] == "rejected" and "STOCK_SHORT" in short["reasons"]
    buffer = feasibility.check(available=24, discount=0.10, **base)  # 23 <= 24 < 23 * 1.15
    assert buffer["status"] == "flagged" and buffer["reasons"] == ["STOCK_SHORT"]
    fin = feasibility.check(available=500, discount=0.25, **base)
    assert fin["status"] == "flagged" and fin["reasons"] == ["NEEDS_FINANCE_REVIEW"]
    missing = feasibility.check(available=500, discount=0.10, **{**base, "cost": None})
    assert missing["status"] == "rejected" and missing["reasons"] == ["MISSING_COST_OR_PRICE"]


# ------------------------------------------------------------------ REQUIRED 4
@pytest.mark.parametrize("budget", [0, 50, 500, 2_000, 10_000])
def test_optimizer_never_exceeds_budget(budget):
    rng = np.random.default_rng(budget)
    rows = []
    stock = {f"k{k}": float(rng.integers(5, 200)) for k in range(40)}  # 60 candidates share 40 store x products
    for c in range(60):
        avail = stock[f"k{c % 40}"]
        for s, d in enumerate(feasibility.STEPS):
            u = float(rng.uniform(1, 60)) * (1 + 1.5 * d)
            p = float(rng.uniform(10, 300))
            rows.append({"cand_id": c, "step_id": s, "status": "feasible" if rng.random() > 0.1 else "rejected",
                         "key": f"k{c % 40}", "available": avail, "expected_units": round(u, 3),
                         "revenue": round(u * p * (1 - d), 2), "margin_value": round(u * p * 0.2, 2),
                         "discount_cost": round(u * p * d, 2)})
    options = pd.DataFrame(rows)
    for objective in optimizer.OBJECTIVE_COLUMN:
        res = optimizer.optimize(options, objective, budget, time_limit_s=2)
        sel = options.set_index(["cand_id", "step_id"]).loc[sorted(res["selected"])] if res["selected"] else \
            options.iloc[:0]
        assert sel["discount_cost"].sum() <= budget + 1e-9
        assert (sel["status"] != "rejected").all()
        assert sel.reset_index()["cand_id"].is_unique  # one step per candidate
        for key, g in sel.groupby("key"):  # never more than the available stock per store x product
            assert g["expected_units"].sum() <= g["available"].iloc[0] + 1e-9
        if budget >= 2_000:
            assert res["selected"]


# ------------------------------------------------------------------ REQUIRED 5
def test_second_competing_approve_is_blocked(client, db, ctx):
    p = ctx["products"][0]
    a = new_campaign(client, ctx, [make_rec(ctx, p, units=50)], "A")
    b = new_campaign(client, ctx, [make_rec(ctx, p, units=50, start=date(2026, 12, 10))], "B")
    for c in (a, b):
        assert act(client, ctx, c["id"], "submit", "marketing").status_code == 200
    first = act(client, ctx, a["id"], "approve", "finance")
    assert first.status_code == 200 and first.get_json()["items"][0]["reserved_qty"] == 50
    second = act(client, ctx, b["id"], "approve", "finance")
    assert second.status_code == 409
    assert "overlaps" in second.get_json()["error"]["details"]
    assert db.session.get(Campaign, uuid.UUID(b["id"])).status == "submitted"
    inv = db.session.scalars(sa.select(Inventory).where(Inventory.product_id == p.id)).one()
    assert inv.reserved == 50


def test_approve_blocked_when_stock_already_reserved(client, db, ctx):
    p = ctx["products"][0]  # 400 on hand
    a = new_campaign(client, ctx, [make_rec(ctx, p, units=300)], "A")
    b = new_campaign(client, ctx, [make_rec(ctx, p, units=300, start=date(2027, 1, 4))], "B")  # no date overlap
    for c in (a, b):
        act(client, ctx, c["id"], "submit", "marketing")
    assert act(client, ctx, a["id"], "approve", "finance").status_code == 200
    resp = act(client, ctx, b["id"], "approve", "finance")
    assert resp.status_code == 409
    short = resp.get_json()["error"]["details"]["stock_short"][0]
    assert short["needed"] == 300 and short["available"] == 100
    # completing A releases its reservation, then B can be approved
    assert act(client, ctx, a["id"], "complete", "marketing").status_code == 200
    assert act(client, ctx, b["id"], "approve", "finance").status_code == 200
    inv = db.session.scalars(sa.select(Inventory).where(Inventory.product_id == p.id)).one()
    db.session.refresh(inv)
    assert inv.reserved == 300


def test_invalid_transitions_are_409(client, db, ctx):
    c = new_campaign(client, ctx, [make_rec(ctx, ctx["products"][0])])
    assert act(client, ctx, c["id"], "approve", "finance").status_code == 409  # draft cannot be approved
    assert act(client, ctx, c["id"], "complete", "marketing").status_code == 409
    act(client, ctx, c["id"], "submit", "marketing")
    assert act(client, ctx, c["id"], "submit", "marketing").status_code == 409
    assert act(client, ctx, c["id"], "reject", "finance").status_code == 422  # comment required
    resp = act(client, ctx, c["id"], "reject", "finance", comment="Too deep for Q4")
    assert resp.status_code == 200 and resp.get_json()["status"] == "rejected"
    assert resp.get_json()["approvals"][0]["comment"] == "Too deep for Q4"
    assert act(client, ctx, c["id"], "approve", "finance").status_code == 409
    actions = {a.action for a in db.session.scalars(sa.select(AuditLog))}
    assert {"campaign.create", "campaign.submit", "campaign.reject"} <= actions


def test_finance_must_approve_discount_above_threshold(client, db, ctx):
    c = new_campaign(client, ctx, [make_rec(ctx, ctx["products"][0], discount=25)])
    resp = act(client, ctx, c["id"], "submit", "marketing")
    assert resp.get_json()["needs_finance_review"] is True
    assert act(client, ctx, c["id"], "approve", "admin").status_code == 403
    assert act(client, ctx, c["id"], "approve", "finance").status_code == 200
    small = new_campaign(client, ctx, [make_rec(ctx, ctx["products"][1], discount=15)])
    act(client, ctx, small["id"], "submit", "marketing")
    assert act(client, ctx, small["id"], "approve", "admin").status_code == 200


def test_campaign_rejects_rejected_recommendation_and_other_org(client, db, ctx):
    bad = make_rec(ctx, ctx["products"][2], status="rejected")
    resp = client.post("/api/v1/campaigns", json={"name": "x", "recommendation_ids": [str(bad.id)]},
                       headers=ctx["h"]["marketing"])
    assert resp.status_code == 422
    c = new_campaign(client, ctx, [make_rec(ctx, ctx["products"][0])])
    assert_tenant_isolated(client, "GET", f"/api/v1/campaigns/{c['id']}")
    assert_tenant_isolated(client, "POST", f"/api/v1/campaigns/{c['id']}/approve", json={})


# ------------------------------------------------------------------ AI pipeline through the API
def test_generate_recommendations_end_to_end(client, db, ctx):
    resp = client.post("/api/v1/ai/recommendations/generate", headers=ctx["h"]["marketing"], json={
        "objective": "clear_excess", "budget": "5000", "start_date": "2026-12-07", "end_date": "2026-12-20"})
    assert resp.status_code == 202, resp.get_json()
    run_id = resp.get_json()["run_id"]
    run = client.get(f"/api/v1/ai/runs/{run_id}", headers=ctx["h"]["marketing"]).get_json()
    assert run["status"] == "succeeded", run
    assert run["metrics"]["discount_cost"] <= 5000
    recs = client.get(f"/api/v1/ai/recommendations?run_id={run_id}", headers=ctx["h"]["finance"]).get_json()
    by_sku = {r["sku"]: r for r in recs["items"]}
    assert by_sku, recs
    for r in recs["items"]:
        assert r["value_kind"] == "estimate" and r["explanation"]
        assert r["input_snapshot"]["forecast"]["value_kind"] == "forecast"
    # SKU-2: cost 88 / price 100 -> even 5% off (margin 7.4%) breaks the 10% floor
    assert by_sku["SKU-2"]["status"] == "rejected" and "MARGIN_BELOW_MIN" in by_sku["SKU-2"]["reasons"]
    assert not by_sku["SKU-2"]["selected"]
    # SKU-3 has 5 units on hand and sells 3/day: not excess stock, so not a clear_excess candidate
    assert "SKU-3" not in by_sku
    assert any(r["selected"] for r in recs["items"])
    # marketing can build a campaign from the selected ones
    sel = [r["id"] for r in recs["items"] if r["selected"]]
    c = client.post("/api/v1/campaigns", json={"name": "Clear BEV", "recommendation_ids": sel},
                    headers=ctx["h"]["marketing"])
    assert c.status_code == 201 and c.get_json()["objective"] == "clear_excess"


def test_generate_permissions_and_isolation(client, db, ctx):
    body = {"objective": "grow_revenue", "budget": "100"}
    assert client.post("/api/v1/ai/recommendations/generate", json=body,
                       headers=ctx["h"]["finance"]).status_code == 403
    run_id = client.post("/api/v1/ai/recommendations/generate", json=body,
                         headers=ctx["h"]["admin"]).get_json()["run_id"]
    assert_tenant_isolated(client, "GET", f"/api/v1/ai/runs/{run_id}")


def test_dashboard_every_series_has_value_kind(client, db, ctx):
    resp = client.get("/api/v1/analytics/dashboard", headers=ctx["h"]["inventory"])
    assert resp.status_code == 200
    body = resp.get_json()
    for k in body["kpis"].values():
        assert k["value_kind"] in {"actual", "forecast", "estimate", "synthetic"}
    for s in body["series"].values():
        assert s["value_kind"] in {"actual", "forecast", "estimate", "synthetic"}
        assert all(p["value_kind"] in {"actual", "forecast", "estimate", "synthetic"} for p in s["points"])
    assert body["series"]["forecast_units"]["value_kind"] == "forecast"
    assert body["series"]["weekly_sales"]["value_kind"] == "synthetic"
    assert len(body["series"]["forecast_units"]["points"]) == 4


# ------------------------------------------------------------------ pure AI units
def test_forecast_baseline_skips_promo_and_stockout_weeks():
    days = [LAST - timedelta(days=d) for d in range(7 * 20)]
    df = pd.DataFrame({"store_id": "s", "product_id": "p", "day": days, "units": 2,
                       "is_promo": False, "was_out_of_stock": False})
    df.loc[df["day"] > LAST - timedelta(days=7), ["units", "is_promo"]] = [9, True]  # week 0 promo
    df.loc[(df["day"] <= LAST - timedelta(days=7)) & (df["day"] > LAST - timedelta(days=14)),
           ["units", "was_out_of_stock"]] = [0, True]  # week 1 stock-out
    first = pd.DataFrame({"store_id": ["s"], "product_id": ["p"], "first_day": [min(days)]})
    out = fc.forecast(df, LAST, first).iloc[0]
    assert out["status"] == "ok" and out["base_weekly"] == 14.0 and out["clean_weeks"] == 4
    short = fc.forecast(df[df["day"] > LAST - timedelta(days=50)], LAST,
                        first.assign(first_day=LAST - timedelta(days=49))).iloc[0]
    assert short["status"] == "insufficient_history"


def test_uplift_default_elasticity_with_few_promos():
    el = uplift.category_elasticity(pd.DataFrame(), {"p1": "c1"})
    assert el["c1"] == {"elasticity": uplift.DEFAULT_ELASTICITY, "promos": 0, "source": "default",
                        "value_kind": "estimate"}
    assert uplift.expected_units(10, 1.5, 0.2) == pytest.approx(13.0)


# ------------------------------------------------------------------ settings, explorer, performance, users
def test_policy_versioning_and_roles(client, db, ctx):
    p = client.get("/api/v1/policy", headers=ctx["h"]["marketing"]).get_json()
    assert p["version"] == 1 and p["finance_review_discount_pct"] == "20.00"
    body = {"min_margin_pct": "12", "max_discount_pct": "30", "safety_buffer_pct": "10",
            "finance_review_discount_pct": "15", "finance_review_budget": "250000"}
    assert client.put("/api/v1/policy", json=body, headers=ctx["h"]["marketing"]).status_code == 403
    bad = client.put("/api/v1/policy", json={**body, "finance_review_discount_pct": "35"}, headers=ctx["h"]["finance"])
    assert bad.status_code == 422
    new = client.put("/api/v1/policy", json=body, headers=ctx["h"]["finance"]).get_json()
    assert new["version"] == 2 and new["min_margin_pct"] == "12.00"
    rows = db.session.scalars(sa.select(PolicyConfig).order_by(PolicyConfig.version)).all()
    assert [r.is_current for r in rows] == [False, True]
    assert db.session.scalars(sa.select(AuditLog).where(AuditLog.action == "policy.update")).first()


def test_forecast_explorer(client, db, ctx):
    p = ctx["products"][0]
    resp = client.get(f"/api/v1/ai/forecast?store_id={ctx['store'].id}&product_id={p.id}",
                      headers=ctx["h"]["inventory"])
    assert resp.status_code == 200, resp.get_json()
    d = resp.get_json()
    assert d["last_sales_day"] == LAST.isoformat()
    assert d["status"] == "ok" and d["base_weekly"] == 14.0
    assert len(d["history"]) == 26 and d["history"][-1]["value_kind"] == "synthetic"
    assert [f["value_kind"] for f in d["forecast"]] == ["forecast"] * 4
    assert len(d["scenarios_2w"]) == 6 and all(s["value_kind"] == "estimate" for s in d["scenarios_2w"])
    assert_tenant_isolated(client, "GET", f"/api/v1/ai/forecast?store_id={ctx['store'].id}&product_id={p.id}")


def test_campaign_performance(client, db, ctx):
    p = ctx["products"][0]  # sells 2/day for the 20 weeks before LAST
    c = new_campaign(client, ctx, [make_rec(ctx, p, units=56, start=LAST - timedelta(days=13), days=14)])
    d = client.get(f"/api/v1/campaigns/{c['id']}/performance", headers=ctx["h"]["analyst"]
                   if "analyst" in ctx["h"] else ctx["h"]["finance"]).get_json()
    assert d["days"] == 14 and d["days_with_data"] == 14
    assert d["totals"]["actual_units"] == {"value": 28, "value_kind": "synthetic"}
    assert d["totals"]["expected_units_to_date"]["value"] == 56.0
    assert d["totals"]["lift_vs_baseline"]["value"] == 1.0


def test_admin_lists_users(client, db, ctx):
    resp = client.get("/api/v1/users?role=finance", headers=ctx["h"]["admin"])
    assert resp.status_code == 200 and resp.get_json()["total"] == 1
    assert client.get("/api/v1/users", headers=ctx["h"]["marketing"]).status_code == 403
