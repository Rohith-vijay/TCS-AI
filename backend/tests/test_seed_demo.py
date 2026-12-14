import io
from datetime import date

import numpy as np
import pytest
import sqlalchemy as sa

from app.auth.models import User
from app.inventory.models import Inventory
from app.organizations.models import Organization
from app.products.models import Product
from app.sales.models import Sale, SalesDaily
from scripts import seed_demo

from .helpers import auth, login

PASSWORD = "demo-password-123"
END = date(2026, 11, 30)


@pytest.fixture
def seeded(app, db, tmp_path):
    summary = seed_demo.seed(PASSWORD, end=END, weeks=10, n_products=60, n_customers=150, csv_dir=tmp_path)
    return summary, tmp_path


def test_generation_is_deterministic():
    a = seed_demo.generate(END, 6, 40, 50)
    b = seed_demo.generate(END, 6, 40, 50)
    assert np.array_equal(a["units"], b["units"]) and np.array_equal(a["oos"], b["oos"])
    assert [p["sku"] + p["name"] for p in a["products"]] == [p["sku"] + p["name"] for p in b["products"]]
    assert [p["id"] for p in a["products"]] == [p["id"] for p in b["products"]]


def test_promotions_have_lift_consistent_with_elasticity():
    g = seed_demo.generate(END, 104, 300, 10)
    assert len(g["promos"]) == 20
    for pr in g["promos"]:
        assert pr["true_lift"] > 1
        assert pr["observed_lift"] > 1, pr["name"]  # discount days sell more than the 4 weeks before


def test_seed_structure_and_planted_problems(seeded, db):
    summary, _ = seeded
    orgs = {o.slug: o for o in db.session.scalars(sa.select(Organization))}
    assert set(orgs) == {"demo-retail", "other-retail"}
    demo = orgs["demo-retail"].id
    roles = set(db.session.scalars(sa.select(User.role).where(User.organization_id == demo)))
    assert roles == {"admin", "marketing", "inventory", "finance", "store", "analyst"}
    assert db.session.scalar(sa.select(sa.func.count()).select_from(Product).where(
        Product.organization_id == demo, Product.cost_price.is_(None))) == summary["products_missing_cost"] >= 1
    # all sales synthetic
    assert db.session.scalar(sa.select(sa.func.count()).select_from(Sale).where(Sale.is_synthetic.is_(False))) == 0
    assert set(db.session.scalars(sa.select(SalesDaily.value_kind).distinct())) == {"synthetic"}
    # stockout days: 0 units because stock was 0
    oos = db.session.execute(sa.select(sa.func.count(), sa.func.sum(SalesDaily.units)).where(
        SalesDaily.was_out_of_stock.is_(True))).one()
    assert oos[0] > 0 and oos[1] == 0
    # slow movers carry 90+ days of cover
    for sku in summary["slow_movers"]:
        pid = db.session.scalar(sa.select(Product.id).where(Product.sku == sku, Product.organization_id == demo))
        on_hand = db.session.scalar(sa.select(sa.func.min(Inventory.on_hand)).where(Inventory.product_id == pid))
        sold = db.session.scalar(sa.select(sa.func.coalesce(sa.func.sum(SalesDaily.units), 0)).where(
            SalesDaily.product_id == pid)) / 70 / 12
        assert on_hand >= 30 and on_hand >= 90 * sold


def test_data_quality_shows_planted_issues(seeded, client):
    summary, _ = seeded
    h = auth(login(client, "analyst@demo-retail.example", PASSWORD)["access_token"])
    dq = client.get("/api/v1/data-quality", headers=h).get_json()
    assert dq["products_missing_cost_or_price"]["count"] == summary["products_missing_cost"]
    assert dq["inventory_stale"]["count"] == summary["inventory_stale"] > 0
    assert dq["synthetic_share"]["sales"]["share"] == 1.0
    assert dq["synthetic_share"]["sales_daily"]["share"] == 1.0


def test_second_org_is_isolated(seeded, client):
    h = auth(login(client, "admin@other-retail.example", PASSWORD)["access_token"])
    assert client.get("/api/v1/products?page_size=100", headers=h).get_json()["total"] == 10
    assert client.get("/api/v1/data-quality", headers=h).get_json()["products_missing_cost_or_price"]["count"] == 0


def test_demo_csvs_import_into_a_fresh_org(seeded, client, db):
    _, csv_dir = seeded
    reg = client.post("/api/v1/auth/register", json={"organization_name": "Import Test", "email": "it@x.example",
                                                     "password": PASSWORD}).get_json()
    h = auth(reg["access_token"])
    for line in (csv_dir / "categories.csv").read_text().splitlines()[1:]:
        code, name = line.split(",")
        assert client.post("/api/v1/categories", json={"code": code, "name": name}, headers=h).status_code == 201
    for line in (csv_dir / "stores.csv").read_text().splitlines()[1:]:
        code, name, _region, lat, lng, tz = line.split(",")
        assert client.post("/api/v1/stores", json={"code": code, "name": name, "lat": float(lat), "lng": float(lng),
                                                   "timezone": tz}, headers=h).status_code == 201
    expected = {}
    for kind in ("products", "inventory", "customers", "sales"):
        data = (csv_dir / f"{kind}.csv").read_bytes()
        resp = client.post(f"/api/v1/imports/{kind}", headers=h, content_type="multipart/form-data",
                           data={"file": (io.BytesIO(data), f"{kind}.csv")})
        job = client.get(f"/api/v1/imports/{resp.get_json()['job_id']}", headers=h).get_json()
        assert job["status"] == "succeeded" and job["rejected"] == 0, (kind, job)
        expected[kind] = job["inserted"]
    assert expected["sales"] > 0

    # the imported transactions reproduce the seeded SalesDaily for the transaction window
    def daily(org_slug):
        org = db.session.scalar(sa.select(Organization.id).where(Organization.slug == org_slug))
        rows = db.session.execute(
            sa.select(Product.sku, SalesDaily.day, SalesDaily.units, SalesDaily.revenue)
            .join(Product, Product.id == SalesDaily.product_id)
            .where(SalesDaily.organization_id == org, SalesDaily.units > 0,
                   SalesDaily.day > date.fromordinal(END.toordinal() - seed_demo.TXN_WINDOW_DAYS))).all()
        return sorted((sku, d, u, str(r)) for sku, d, u, r in rows)

    imported = daily(db.session.scalar(sa.select(Organization.slug).where(Organization.name == "Import Test")))
    assert imported == daily("demo-retail")

    # importing the same files again adds nothing
    data = (csv_dir / "sales.csv").read_bytes()
    resp = client.post("/api/v1/imports/sales", headers=h, content_type="multipart/form-data",
                       data={"file": (io.BytesIO(data), "sales.csv")})
    job = client.get(f"/api/v1/imports/{resp.get_json()['job_id']}", headers=h).get_json()
    assert job["inserted"] == 0 and job["skipped"] == expected["sales"]


def test_seed_refuses_to_overwrite_without_reset(seeded):
    with pytest.raises(SystemExit):
        seed_demo.seed(PASSWORD, end=END, weeks=2, n_products=20, n_customers=10, csv_dir=None)


def test_reset_replaces_demo_data(seeded, db):
    seed_demo.seed(PASSWORD, end=END, weeks=2, n_products=20, n_customers=10, csv_dir=None, do_reset=True)
    assert db.session.scalar(sa.select(sa.func.count()).select_from(Organization)) == 2
    assert db.session.scalar(sa.select(sa.func.count()).select_from(Product).join(
        Organization, Organization.id == Product.organization_id).where(Organization.slug == "demo-retail")) == 20
