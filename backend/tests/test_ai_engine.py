"""Phase 5: segments (silhouette k), XGBoost forecast + backtest, log-log uplift, affinity, store graph,
new reason codes, run endpoints with Job progress and tenant isolation."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
import sqlalchemy as sa

from app.ai import affinity, candidates, feasibility, forecast_ml, segments, store_graph, uplift
from app.analytics.models import Forecast, ModelRun
from app.common.models import Job
from app.inventory.models import Inventory
from app.organizations.models import Region, Store
from app.products.models import Category, Product
from app.sales.models import SalesDaily

from .helpers import assert_tenant_isolated, auth, make_org, make_user, token_for

POLICY = {"min_margin_pct": 10.0, "max_discount_pct": 30.0, "safety_buffer_pct": 15.0,
          "finance_review_discount_pct": 20.0}
LAST = date(2026, 11, 29)


# ------------------------------------------------------------------ pure app.ai
def test_segments_pick_k_by_silhouette():
    rng = np.random.default_rng(0)
    centers = [(5, 20, 9000), (60, 3, 800), (200, 1, 150), (20, 10, 3000)]
    rows = [{"recency_days": max(0, rng.normal(r, r * 0.05 + 1)), "frequency": max(1, rng.normal(f, f * 0.05 + .1)),
             "monetary": max(1, rng.normal(m, m * 0.05)), "share_A": 0.5, "share_B": 0.5}
            for r, f, m in centers for _ in range(60)]
    feats = pd.DataFrame(rows, index=[f"c{i}" for i in range(len(rows))])
    labels, profile, sel = segments.cluster(feats)
    assert 3 <= sel["k"] <= 8 and sel["k"] == max(sel["silhouette"], key=sel["silhouette"].get)
    assert sel["k"] == 4 and len(profile) == 4 and labels.index.equals(feats.index)
    names = segments.name_segments(profile, {"A": "Snacks", "B": "Drinks"})
    assert len({v["name"] for v in names.values()}) == 4  # unique, human-readable


def _panel(n_series=6, weeks=104, young=None):
    rows, series = [], []
    rng = np.random.default_rng(1)
    for s in range(n_series):
        level = 20 + 5 * s
        first = LAST - timedelta(days=7 * (weeks if s != young else 8) - 1)
        series.append({"store_id": f"s{s % 2}", "product_id": f"p{s}", "first_day": first, "price": 100.0,
                       "store_idx": s % 2, "category_idx": 0})
        for w in range(weeks if s != young else 8):
            woy = (LAST - timedelta(days=7 * w)).isocalendar()[1]
            u = level * (1.6 if woy in forecast_ml.FESTIVAL_WEEKS else 1.0) + rng.normal(0, 1.5)
            rows.append({"store_id": f"s{s % 2}", "product_id": f"p{s}", "w": w, "units": max(u, 0),
                         "revenue": max(u, 0) * 100, "promo": 0, "oos": 0})
    return pd.DataFrame(rows), pd.DataFrame(series)


def test_xgboost_forecast_backtest_quantiles_and_history():
    weekly, series = _panel(young=5)
    out, metrics = forecast_ml.run(weekly, series, LAST, 104)
    assert metrics["backtest"]["weeks"] == 8 and metrics["backtest"]["wape_chosen"] <= max(
        metrics["backtest"]["wape_baseline"], metrics["backtest"]["wape_xgboost"])
    young = out[out["product_id"] == "p5"].iloc[0]
    assert young["status"] == "insufficient_history" and young["method"] == "seasonal_naive"
    for r in out.itertuples():
        assert len(r.weekly) == forecast_ml.HORIZON
        assert all(lo <= p <= hi for lo, p, hi in zip(r.lower, r.weekly, r.upper))
    # where XGBoost was chosen it beat the baseline on that series in the backtest
    chosen = out[out["method"] == "xgboost"]
    assert (chosen["wape_xgboost"] < chosen["wape_baseline"]).all()
    assert set(out["method"]) <= {"xgboost", "seasonal_naive"}


def test_loglog_elasticity_recovers_known_value():
    rng = np.random.default_rng(2)
    rows = []
    for i in range(12):
        d = rng.choice([0.1, 0.2, 0.3])
        base = 10.0
        rows.append({"product_id": "p1", "discount": d, "baseline_daily": base, "promo_days": 7,
                     "promo_units": base * 7 * (1 - d) ** -2.0})  # true log-log elasticity 2
    el = uplift.category_elasticity(pd.DataFrame(rows), {"p1": "c1"})["c1"]
    assert el["source"] == "learned" and el["value_kind"] == "estimate"
    assert el["elasticity"] == pytest.approx(2.0, abs=0.05)
    few = uplift.category_elasticity(pd.DataFrame(rows[:4]), {"p1": "c1"})["c1"]
    assert few["source"] == "default" and few["elasticity"] == uplift.DEFAULT_ELASTICITY


def test_affinity_rules_per_segment_skip_small():
    lines = []
    for sale in range(400):
        cust = f"c{sale % 120}"
        items = ["Tea", "Biscuits"] if sale % 2 else ["Soap", "Shampoo"]
        lines += [{"sale_id": f"s{sale}", "customer_id": cust, "item": it} for it in items]
    for sale in range(30):
        lines.append({"sale_id": f"x{sale}", "customer_id": f"small{sale % 10}", "item": "Tea"})
    labels = pd.Series({**{f"c{i}": "big" for i in range(120)}, **{f"small{i}": "tiny" for i in range(10)}})
    out = affinity.by_segment(pd.DataFrame(lines), labels)
    assert out["tiny"]["skipped"] == "too_few_customers" and out["tiny"]["rules"] == []
    pairs = {(tuple(r["antecedents"]), tuple(r["consequents"])) for r in out["big"]["rules"]}
    assert (("Tea",), ("Biscuits",)) in pairs and all(r["lift"] > 1 for r in out["big"]["rules"])


def test_store_graph_edges_and_centrality():
    stores = pd.DataFrame([
        {"store_id": "a", "name": "A", "code": "A", "region": "N", "lat": 28.6, "lng": 77.2},
        {"store_id": "b", "name": "B", "code": "B", "region": "N", "lat": 26.9, "lng": 75.8},
        {"store_id": "c", "name": "C", "code": "C", "region": "S", "lat": 12.9, "lng": 77.6},
        {"store_id": "d", "name": "D", "code": "D", "region": "S", "lat": 13.0, "lng": 80.2},
    ])
    t = np.arange(20)
    weekly = pd.concat([pd.DataFrame({"store_id": s, "week": t, "units": u}) for s, u in [
        ("a", 100 + 10 * np.sin(t)), ("b", 50 + 5 * np.sin(t)), ("c", 80 + 8 * np.cos(t)),
        ("d", 70 + 7 * np.cos(t))]])
    g = store_graph.build(stores, weekly)
    edges = {(e["source"], e["target"]): e for e in g["edges"]}
    assert set(edges) == {("a", "b"), ("c", "d")}  # same region + correlated + near; N-S pairs far and uncorrelated
    assert "sales_correlation" in edges[("a", "b")]["reasons"] and edges[("c", "d")]["distance_km"] < 400
    assert g["communities"] == 2 and {n["degree"] for n in g["nodes"]} == {1}
    assert store_graph.haversine_km((28.6139, 77.2090), (19.0760, 72.8777)) == pytest.approx(1150, rel=0.02)


def test_new_reason_codes():
    base = dict(available=1000.0, cost=50.0, price=100.0, baseline_units=100, elasticity=1.5, discount=0.1,
                policy=POLICY)
    assert feasibility.check(**base)["status"] == "feasible"
    over = feasibility.check(**base, budget=100.0)
    assert "OVER_BUDGET" in over["reasons"] and over["status"] == "rejected"
    ov = feasibility.check(**base, overlapping=True)
    assert "OVERLAPPING_CAMPAIGN" in ov["reasons"] and ov["status"] == "rejected"
    out = feasibility.check(**base, outside_window=True)
    assert out["reasons"] == ["DATE_OUTSIDE_WINDOW"] and out["status"] == "flagged"


def test_candidates_drop_low_segment_presence():
    inv = pd.DataFrame([{"store_id": s, "product_id": "p", "category_id": "c", "status": "active", "on_hand": 500,
                         "reserved": 0, "cost_price": 50.0, "selling_price": 100.0, "window_units": 10.0,
                         "forecast_status": "ok"} for s in ("s1", "s2")])
    cands, excluded = candidates.build(inv, "clear_excess", 14, 10, {"s1": 0.30, "s2": 0.01})
    assert list(cands["store_id"]) == ["s1"] and excluded["low_segment_presence"] == 1


# ------------------------------------------------------------------ API + DB
@pytest.fixture
def org_data(client, db):
    org = make_org("Graph Co")
    region = Region(organization_id=org.id, code="N", name="North")
    db.session.add(region)
    db.session.flush()
    cat = Category(organization_id=org.id, code="BEV", name="Beverages")
    stores = [Store(organization_id=org.id, code=f"S{i}", name=f"Store {i}", timezone="UTC", region_id=region.id,
                    lat=Decimal(str(28.6 + i * 0.1)), lng=Decimal("77.2")) for i in range(2)]
    db.session.add_all([cat, *stores])
    db.session.flush()
    rows = []
    for j in range(3):
        p = Product(organization_id=org.id, sku=f"SKU{j}", name=f"P{j}", category_id=cat.id,
                    cost_price=Decimal(50), selling_price=Decimal(100))
        db.session.add(p)
        db.session.flush()
        for s in stores:
            db.session.add(Inventory(organization_id=org.id, store_id=s.id, product_id=p.id, on_hand=500))
            for d in range(7 * 30):
                day = LAST - timedelta(days=d)
                u = 3 + j + (d % 7 == 5)
                rows.append({"id": uuid.uuid4(), "organization_id": org.id, "store_id": s.id, "product_id": p.id,
                             "day": day, "units": u, "revenue": Decimal(u * 100), "is_promo": False,
                             "discount_pct": Decimal(0), "was_out_of_stock": False, "value_kind": "synthetic"})
    db.session.execute(sa.insert(SalesDaily), rows)
    db.session.commit()
    return {"org": org, "h": auth(token_for(client, make_user(org, "analyst")))}


@pytest.mark.parametrize("kind,path", [("forecast", "forecast"), ("uplift", "uplift"),
                                       ("store_graph", "store-graph")])
def test_run_endpoints_store_results_with_job_progress(client, db, org_data, monkeypatch, kind, path):
    events = []
    monkeypatch.setattr("app.common.jobs.emit", lambda e, d, **kw: events.append((e, d)))
    h = org_data["h"]
    assert client.post(f"/api/v1/ai/{path}/latest", headers=h).status_code == 405
    assert client.get(f"/api/v1/ai/{path}/latest", headers=h).status_code == 404
    resp = client.post(f"/api/v1/ai/{path}/run", headers=h)
    assert resp.status_code == 202, resp.get_json()
    job_id = resp.get_json()["job_id"]
    assert job_id == resp.get_json()["run_id"]
    run = db.session.get(ModelRun, uuid.UUID(job_id))
    assert run.status == "succeeded", run.metrics
    assert run.version and run.metrics["version"] == run.version
    job = db.session.get(Job, uuid.UUID(job_id))
    assert (job.type, job.status, job.progress) == (kind, "succeeded", 100)
    assert [e for e, _ in events][-1] == "job:done" and any(e == "job:progress" for e, _ in events)
    latest = client.get(f"/api/v1/ai/{path}/latest", headers=h).get_json()
    assert latest["run_id"] == job_id
    if kind == "forecast":
        n = db.session.scalar(sa.select(sa.func.count()).select_from(Forecast).where(Forecast.model_run_id == run.id))
        assert n == 6 * forecast_ml.HORIZON
        assert run.metrics["methods"]
    if kind == "store_graph":
        assert len(latest["result"]["nodes"]) == 2 and latest["result"]["edges"][0]["reasons"]
    if kind == "uplift":
        assert latest["result"]["elasticity"]
    assert_tenant_isolated(client, "GET", f"/api/v1/jobs/{job_id}")


def test_run_endpoints_need_roles(client, db, org_data):
    store_user = auth(token_for(client, make_user(org_data["org"], "store")))
    assert client.post("/api/v1/ai/forecast/run", headers=store_user).status_code == 403
    assert client.post("/api/v1/ai/affinity/run", headers=org_data["h"]).status_code == 202  # fails: no segments
    job = client.get("/api/v1/jobs?type=affinity", headers=org_data["h"]).get_json()["items"][0]
    assert job["status"] == "failed" and "segmentation" in job["message"]


def test_recommendations_use_stored_forecast(client, db, org_data):
    h = org_data["h"]
    client.post("/api/v1/ai/forecast/run", headers=h)
    mk = auth(token_for(client, make_user(org_data["org"], "marketing")))
    resp = client.post("/api/v1/ai/recommendations/generate", json={"objective": "clear_excess", "budget": "50000"},
                       headers=mk)
    run = db.session.get(ModelRun, uuid.UUID(resp.get_json()["run_id"]))
    assert run.status == "succeeded", run.metrics
    assert sum(run.metrics["forecast_methods"].values()) == 6
