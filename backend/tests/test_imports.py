import io
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
import sqlalchemy as sa

from app.common.types import utcnow
from app.customers.models import Customer
from app.imports import processing
from app.inventory.models import Inventory, StockMovement
from app.products.models import Product
from app.sales.models import Sale, SaleItem, SalesDaily

from .helpers import assert_tenant_isolated, auth, make_org, make_user, token_for

API = "/api/v1"


@pytest.fixture
def ctx(client, db):
    org = make_org("Acme")
    h = auth(token_for(client, make_user(org, role="admin")))
    for code, tz in (("BLR-01", "Asia/Kolkata"), ("DEL-01", "Asia/Kolkata")):
        assert client.post(f"{API}/stores", json={"code": code, "name": code, "timezone": tz},
                           headers=h).status_code == 201
    assert client.post(f"{API}/categories", json={"code": "BEV", "name": "Bev"}, headers=h).status_code == 201
    return {"org": org, "h": h}


def upload(client, h, kind, text, status=202):
    resp = client.post(f"{API}/imports/{kind}", headers=h, content_type="multipart/form-data",
                       data={"file": (io.BytesIO(text.encode()), f"{kind}.csv")})
    assert resp.status_code == status, resp.get_json()
    if status != 202:
        return resp
    job = client.get(f"{API}/imports/{resp.get_json()['job_id']}", headers=h).get_json()
    return job


PRODUCTS = """sku,name,category_code,cost_price,selling_price,status
COLA,Cola,BEV,10.00,15.00,active
CHIPS,Chips,,5,8.5,
NOCOST,No cost item,BEV,,20.00,active
BAD1,Bad price,BEV,abc,1,active
,Missing sku,BEV,1,2,active
BAD2,Unknown cat,XXX,1,2,active
COLA,Cola duplicate,BEV,11,16,active
"""


def products_import(client, ctx):
    return upload(client, ctx["h"], "products", PRODUCTS)


# ---------- templates ----------

@pytest.mark.parametrize("kind", processing.KINDS)
def test_templates(client, ctx, kind):
    resp = client.get(f"{API}/imports/templates/{kind}.csv", headers=ctx["h"])
    assert resp.status_code == 200 and resp.mimetype == "text/csv"
    header = resp.get_data(as_text=True).splitlines()[0].split(",")
    assert header == processing.SPECS[kind][0]


def test_template_unknown_kind_404(client, ctx):
    assert client.get(f"{API}/imports/templates/nope.csv", headers=ctx["h"]).status_code == 404


def test_template_round_trip_imports_cleanly(client, ctx):
    tpl = client.get(f"{API}/imports/templates/products.csv", headers=ctx["h"]).get_data(as_text=True)
    job = upload(client, ctx["h"], "products", tpl)
    assert (job["status"], job["inserted"], job["rejected"]) == ("succeeded", 1, 0)


# ---------- products ----------

def test_products_import_counts_and_rejects(client, db, ctx):
    job = products_import(client, ctx)
    assert job["status"] == "succeeded"
    assert (job["total"], job["inserted"], job["updated"], job["rejected"]) == (7, 3, 0, 4)
    nocost = db.session.scalars(sa.select(Product).where(Product.sku == "NOCOST")).one()
    assert nocost.cost_price is None
    chips = db.session.scalars(sa.select(Product).where(Product.sku == "CHIPS")).one()
    assert str(chips.selling_price) == "8.50" and chips.status == "active"

    csv_text = client.get(f"{API}/imports/{job['id']}/rejected.csv", headers=ctx["h"]).get_data(as_text=True)
    lines = csv_text.splitlines()
    assert lines[0].startswith("row_number,reason,sku")
    body = "\n".join(lines[1:])
    assert "cost_price is not a number" in body
    assert "sku is required" in body
    assert "unknown category_code" in body
    assert "duplicate sku (first seen at row 2)" in body


def test_products_reimport_adds_nothing_and_updates_changes(client, db, ctx):
    products_import(client, ctx)
    again = products_import(client, ctx)
    assert (again["inserted"], again["updated"], again["skipped"]) == (0, 0, 3)
    changed = upload(client, ctx["h"], "products", "sku,name,cost_price,selling_price\nCOLA,Cola,10.00,17.00\n")
    assert (changed["inserted"], changed["updated"]) == (0, 1)
    assert db.session.scalar(sa.select(sa.func.count()).select_from(Product)) == 3


# ---------- inventory ----------

def test_inventory_import_upserts_with_movements(client, db, ctx):
    products_import(client, ctx)
    csv_ = "store_code,sku,on_hand,reorder_level\nBLR-01,COLA,40,10\nBLR-01,CHIPS,0,5\nXXX,COLA,1,1\nBLR-01,COLA,-3,1\n"
    job = upload(client, ctx["h"], "inventory", csv_)
    assert (job["inserted"], job["rejected"]) == (2, 2)
    assert db.session.scalar(sa.select(sa.func.count()).select_from(StockMovement)) == 1  # CHIPS 0 -> no move

    again = upload(client, ctx["h"], "inventory", csv_)
    assert (again["inserted"], again["updated"], again["skipped"]) == (0, 0, 2)
    assert db.session.scalar(sa.select(sa.func.count()).select_from(StockMovement)) == 1

    upd = upload(client, ctx["h"], "inventory", "store_code,sku,on_hand\nBLR-01,COLA,25\n")
    assert upd["updated"] == 1
    mv = db.session.scalars(sa.select(StockMovement).order_by(StockMovement.created_at.desc())).first()
    assert (mv.qty_delta, mv.on_hand_after, mv.ref_type) == (-15, 25, "import")


def test_inventory_import_below_reserved_rejected(client, db, ctx):
    products_import(client, ctx)
    upload(client, ctx["h"], "inventory", "store_code,sku,on_hand\nBLR-01,COLA,40\n")
    inv = db.session.scalars(sa.select(Inventory)).one()
    inv.reserved = 30
    db.session.commit()
    job = upload(client, ctx["h"], "inventory", "store_code,sku,on_hand\nBLR-01,COLA,20\n")
    assert job["rejected"] == 1
    db.session.refresh(inv)
    assert inv.on_hand == 40


# ---------- customers ----------

def test_customers_import_attributes_and_consent(client, db, ctx):
    csv_ = ("external_ref,marketing_consent,home_store_code,attr_age_band\n"
            "C1,yes,BLR-01,25-34\nC2,,,\nC3,maybe,,\n")
    job = upload(client, ctx["h"], "customers", csv_)
    assert (job["inserted"], job["rejected"]) == (2, 1)
    c1 = db.session.scalars(sa.select(Customer).where(Customer.external_ref == "C1")).one()
    assert c1.marketing_consent is True and c1.attributes == {"age_band": "25-34"} and c1.home_store_id
    assert upload(client, ctx["h"], "customers", csv_)["inserted"] == 0
    upd = upload(client, ctx["h"], "customers", "external_ref,marketing_consent\nC1,no\n")
    assert upd["updated"] == 1


@pytest.mark.parametrize("header", ["external_ref,name", "external_ref,attr_phone", "external_ref,attr_full_name"])
def test_customers_pii_columns_fail_job(client, db, ctx, header):
    job = upload(client, ctx["h"], "customers", f"{header}\nC1,x\n")
    assert job["status"] == "failed" and job["inserted"] == 0
    assert db.session.scalar(sa.select(sa.func.count()).select_from(Customer)) == 0


# ---------- sales ----------

SALES = """external_txn_id,store_code,sold_at,sku,quantity,unit_price,discount_amount,customer_ref,is_synthetic
T1,BLR-01,2026-03-01T04:00:00Z,COLA,2,15.00,3.00,,false
T1,BLR-01,2026-03-01T04:00:00Z,CHIPS,1,8.50,,,false
T2,BLR-01,2026-03-01T20:00:00Z,COLA,1,15.00,,,false
T3,DEL-01,2026-03-02T09:00:00+05:30,COLA,3,15.00,,,true
T4,BLR-01,not-a-date,COLA,1,15.00,,,false
T5,BLR-01,2026-03-01T04:00:00Z,COLA,0,15.00,,,false
T6,BLR-01,2026-03-01T04:00:00Z,COLA,1,15.00,20.00,,false
T7,BLR-01,2026-03-01T04:00:00Z,COLA,1,15.00,,NOPE,false
"""


def test_sales_import_totals_daily_and_idempotent(client, db, ctx):
    products_import(client, ctx)
    job = upload(client, ctx["h"], "sales", SALES)
    assert job["status"] == "succeeded", job
    assert (job["total"], job["inserted"], job["rejected"]) == (8, 4, 4)
    t1 = db.session.scalars(sa.select(Sale).where(Sale.external_txn_id == "T1")).one()
    assert str(t1.total_amount) == "35.50" and str(t1.discount_amount) == "3.00"

    # SalesDaily uses the store-local day: T2 at 20:00Z is 01:30 on 2 March in Asia/Kolkata
    rows = {(r.day, r.units) for r in db.session.scalars(sa.select(SalesDaily).join(
        Product, Product.id == SalesDaily.product_id).where(Product.sku == "COLA"))}
    assert rows == {(date(2026, 3, 1), 2), (date(2026, 3, 2), 1), (date(2026, 3, 2), 3)}
    promo = db.session.scalars(sa.select(SalesDaily).where(SalesDaily.day == date(2026, 3, 1),
                                                         SalesDaily.is_promo.is_(True))).one()
    assert str(promo.discount_pct) == "10.00"
    synth = db.session.scalars(sa.select(SalesDaily).where(SalesDaily.value_kind == "synthetic")).one()
    assert synth.units == 3

    counts = lambda m: db.session.scalar(sa.select(sa.func.count()).select_from(m))  # noqa: E731
    before = (counts(Sale), counts(SaleItem), counts(SalesDaily))
    again = upload(client, ctx["h"], "sales", SALES)
    assert (again["inserted"], again["skipped"]) == (0, 4)
    assert (counts(Sale), counts(SaleItem), counts(SalesDaily)) == before


def test_sales_transaction_split_across_chunks(client, db, ctx, monkeypatch):
    products_import(client, ctx)
    monkeypatch.setattr(processing, "CHUNK_ROWS", 2)
    text = ("external_txn_id,store_code,sold_at,sku,quantity,unit_price\n"
            + "".join(f"TX,BLR-01,2026-03-01T04:00:00Z,COLA,1,15.00\n" for _ in range(5)))
    job = upload(client, ctx["h"], "sales", text)
    assert job["inserted"] == 5
    sale = db.session.scalars(sa.select(Sale)).one()
    assert str(sale.total_amount) == "75.00"


def test_out_of_stock_flag_from_movements(client, db, ctx):
    products_import(client, ctx)
    upload(client, ctx["h"], "inventory", "store_code,sku,on_hand\nBLR-01,COLA,0\nBLR-01,CHIPS,5\n")
    # opening movement at import time; today's (store-local) SalesDaily rows refreshed
    rows = {r.product_id: r for r in db.session.scalars(sa.select(SalesDaily))}
    skus = dict(db.session.execute(sa.select(Product.id, Product.sku)).all())
    by_sku = {skus[pid]: r for pid, r in rows.items()}
    assert by_sku["CHIPS"].was_out_of_stock is False
    # COLA had no movement (0 -> 0) so no key; now drain CHIPS to 0
    upload(client, ctx["h"], "inventory", "store_code,sku,on_hand\nBLR-01,CHIPS,0\n")
    db.session.expire_all()
    chips = db.session.scalars(sa.select(SalesDaily).join(Product, Product.id == SalesDaily.product_id)
                               .where(Product.sku == "CHIPS")).one()
    assert chips.was_out_of_stock is True and chips.units == 0


# ---------- job failures, validation, roles, tenancy ----------

def test_bad_header_fails_job(client, db, ctx):
    job = upload(client, ctx["h"], "products", "sku,price\nA,1\n")
    assert job["status"] == "failed" and "Missing required column(s): name" in job["error_message"]


@pytest.mark.parametrize("name, body, status", [("x.txt", b"a", 422), ("x.csv", b"   ", 422)])
def test_upload_validation(client, ctx, name, body, status):
    resp = client.post(f"{API}/imports/products", headers=ctx["h"], content_type="multipart/form-data",
                       data={"file": (io.BytesIO(body), name)})
    assert resp.status_code == status


def test_unknown_kind_404_and_missing_file_422(client, ctx):
    assert client.post(f"{API}/imports/widgets", headers=ctx["h"]).status_code == 404
    assert client.post(f"{API}/imports/products", headers=ctx["h"]).status_code == 422


def test_import_roles(client, db, ctx):
    mk = make_user(ctx["org"], role="marketing")
    h = auth(token_for(client, mk))
    assert upload(client, h, "products", PRODUCTS, status=403).status_code == 403
    assert upload(client, h, "customers", "external_ref\nC1\n", status=403).status_code == 403
    job = products_import(client, ctx)
    assert client.get(f"{API}/imports/{job['id']}", headers=h).status_code == 403  # marketing can't see products
    inv_h = auth(token_for(client, make_user(ctx["org"], role="inventory")))
    assert client.get(f"{API}/imports/{job['id']}", headers=inv_h).status_code == 200
    store_h = auth(token_for(client, make_user(ctx["org"], role="admin")))
    assert client.get(f"{API}/imports/{job['id']}", headers=store_h).status_code == 200


def test_imports_tenant_isolated(client, db, ctx):
    job = products_import(client, ctx)
    assert_tenant_isolated(client, "GET", f"{API}/imports/{job['id']}")
    assert_tenant_isolated(client, "GET", f"{API}/imports/{job['id']}/rejected.csv")


def test_import_rows_belong_to_importing_org(client, db, ctx):
    other = auth(token_for(client, make_user(make_org("Other"), role="admin")))
    job = upload(client, other, "products", PRODUCTS)
    assert job["inserted"] == 1  # only CHIPS (no category); BEV rows rejected: Other has no BEV category
    assert db.session.scalar(sa.select(sa.func.count()).select_from(Product).where(
        Product.organization_id == ctx["org"].id)) == 0


# ---------- data quality ----------

def test_data_quality(client, db, ctx):
    products_import(client, ctx)
    upload(client, ctx["h"], "inventory", "store_code,sku,on_hand\nBLR-01,COLA,5\nBLR-01,CHIPS,5\n")
    old = utcnow() - timedelta(days=10)
    db.session.execute(sa.update(Inventory).where(
        Inventory.product_id == db.session.scalar(sa.select(Product.id).where(Product.sku == "CHIPS")))
        .values(updated_at=old))
    db.session.commit()
    upload(client, ctx["h"], "sales", SALES)
    dq = client.get(f"{API}/data-quality", headers=ctx["h"]).get_json()
    assert dq["products_missing_cost_or_price"] == {"count": 1, "sample_skus": ["NOCOST"]}
    assert dq["inventory_stale"]["count"] == 1 and dq["inventory_stale"]["sample"][0]["sku"] == "CHIPS"
    assert dq["rejected_rows"]["total"] == 8 and dq["rejected_rows"]["by_kind"] == {"products": 4, "sales": 4}
    assert dq["synthetic_share"]["sales"] == {"rows": 3, "synthetic_rows": 1, "share": 0.3333}  # T1, T2, T3


def test_data_quality_roles_and_isolation(client, db, ctx):
    products_import(client, ctx)
    h = auth(token_for(client, make_user(make_org("Other"), role="analyst")))
    assert client.get(f"{API}/data-quality", headers=h).get_json()["products_missing_cost_or_price"]["count"] == 0
    store_h = auth(token_for(client, make_user(ctx["org"], role="store")))
    assert client.get(f"{API}/data-quality", headers=store_h).status_code == 403


# ---------- performance ----------

@pytest.mark.slow
def test_100k_sales_rows_under_2_minutes(client, db, ctx):
    stores, n_products = ["BLR-01", "DEL-01"], 200
    prods = "sku,name,cost_price,selling_price\n" + "".join(
        f"P{i:04d},Product {i},10.00,15.00\n" for i in range(n_products))
    upload(client, ctx["h"], "products", prods)
    start_day = datetime(2025, 1, 1, tzinfo=timezone.utc)
    lines = ["external_txn_id,store_code,sold_at,sku,quantity,unit_price,discount_amount"]
    for i in range(100_000):
        txn = i // 3  # 3 lines per transaction
        ts = (start_day + timedelta(minutes=7 * txn)).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(f"T{txn},{stores[txn % 2]},{ts},P{i % n_products:04d},{1 + i % 4},15.00,{'1.50' if i % 10 == 0 else ''}")
    text = "\n".join(lines) + "\n"
    t0 = time.perf_counter()
    job = upload(client, ctx["h"], "sales", text)
    elapsed = time.perf_counter() - t0
    print(f"\n100k sales rows imported in {elapsed:.1f}s")
    assert job["status"] == "succeeded" and job["inserted"] == 100_000 and job["rejected"] == 0
    assert elapsed < 120
    t0 = time.perf_counter()
    again = upload(client, ctx["h"], "sales", text)
    print(f"re-import (all duplicates) in {time.perf_counter() - t0:.1f}s")
    assert again["inserted"] == 0 and again["skipped"] == 100_000


def test_import_reports_live_progress_on_a_job(client, db, ctx, monkeypatch):
    events = []
    monkeypatch.setattr("app.common.jobs.emit", lambda event, data, **kw: events.append((event, data, kw)))
    job = products_import(client, ctx)
    progress = [d["progress"] for e, d, _ in events if e == "job:progress"]
    assert progress and progress == sorted(progress) and max(progress) < 100
    done = [d for e, d, _ in events if e == "job:done"]
    assert done and done[-1]["status"] == "succeeded" and done[-1]["progress"] == 100
    assert done[-1]["job_id"] == job["id"] and "3 inserted" in done[-1]["message"]
    assert all(kw["org_id"] == ctx["org"].id for _, _, kw in events)
    api_job = client.get(f"{API}/jobs/{job['id']}", headers=ctx["h"]).get_json()
    assert api_job["type"] == "import" and api_job["status"] == "succeeded" and api_job["progress"] == 100
    listed = client.get(f"{API}/jobs?type=import", headers=ctx["h"]).get_json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == job["id"]
    assert client.get(f"{API}/jobs?active=true", headers=ctx["h"]).get_json()["total"] == 0
    assert_tenant_isolated(client, "GET", f"{API}/jobs/{job['id']}")
