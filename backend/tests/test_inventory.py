import uuid

import pytest
import sqlalchemy as sa

from app.common.models import AuditLog
from app.inventory import services as inv_services
from app.inventory.models import Inventory, StockMovement

from .helpers import assert_tenant_isolated, auth, make_org, make_user, token_for

API = "/api/v1"


def post(client, h, path, body, status=201):
    resp = client.post(f"{API}/{path}", json=body, headers=h)
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()


@pytest.fixture
def ctx(client, db):
    org = make_org("Acme")
    admin_h = auth(token_for(client, make_user(org, role="admin")))
    s1 = post(client, admin_h, "stores", {"code": "S1", "name": "S1"})
    s2 = post(client, admin_h, "stores", {"code": "S2", "name": "S2"})
    cat = post(client, admin_h, "categories", {"code": "BEV", "name": "Bev"})
    cola = post(client, admin_h, "products", {"sku": "COLA", "name": "Cola", "cost_price": 1, "selling_price": 2,
                                              "category_id": cat["id"]})
    chips = post(client, admin_h, "products", {"sku": "CHIPS", "name": "Chips", "cost_price": 1, "selling_price": 2})
    h = auth(token_for(client, make_user(org, role="inventory")))
    return {"org": org, "h": h, "s1": s1, "s2": s2, "cola": cola, "chips": chips, "cat": cat}


def mk_inv(client, ctx, store="s1", product="cola", on_hand=50, reorder_level=10):
    return post(client, ctx["h"], "inventory", {"store_id": ctx[store]["id"], "product_id": ctx[product]["id"],
                                                "on_hand": on_hand, "reorder_level": reorder_level})


def adjust(client, ctx, delta, reason="adjustment", store="s1", product="cola", status=201, h=None):
    return post(client, h or ctx["h"], "inventory/adjustments",
                {"store_id": ctx[store]["id"], "product_id": ctx[product]["id"], "qty_delta": delta,
                 "reason": reason, "note": "cycle count"}, status)


def movements(db):
    return db.session.scalars(sa.select(StockMovement).order_by(StockMovement.occurred_at)).all()


# ---------- CRUD + computed fields ----------

def test_create_inventory_computed_fields_and_opening_movement(client, db, ctx):
    inv = mk_inv(client, ctx, on_hand=50, reorder_level=10)
    assert inv["available"] == 50 and inv["stock_status"] == "ok" and inv["sku"] == "COLA"
    (mv,) = movements(db)
    assert mv.qty_delta == 50 and mv.on_hand_after == 50


def test_stock_status_low_when_available_le_reorder(client, db, ctx):
    inv = mk_inv(client, ctx, on_hand=15, reorder_level=10)
    row = db.session.get(Inventory, uuid.UUID(inv["id"]))
    row.reserved = 5
    db.session.commit()
    got = client.get(f"{API}/inventory/{inv['id']}", headers=ctx["h"]).get_json()
    assert got["available"] == 10 and got["stock_status"] == "low"


def test_duplicate_inventory_409_and_foreign_refs_422(client, db, ctx):
    mk_inv(client, ctx)
    post(client, ctx["h"], "inventory", {"store_id": ctx["s1"]["id"], "product_id": ctx["cola"]["id"]}, 409)
    post(client, ctx["h"], "inventory", {"store_id": str(uuid.uuid4()), "product_id": ctx["cola"]["id"]}, 422)


def test_patch_only_reorder_level(client, db, ctx):
    inv = mk_inv(client, ctx)
    url = f"{API}/inventory/{inv['id']}"
    assert client.patch(url, json={"reorder_level": 60}, headers=ctx["h"]).get_json()["stock_status"] == "low"
    assert client.patch(url, json={"on_hand": 999}, headers=ctx["h"]).status_code == 422


def test_delete_requires_zero_stock(client, db, ctx):
    inv = mk_inv(client, ctx, on_hand=3)
    url = f"{API}/inventory/{inv['id']}"
    assert client.delete(url, headers=ctx["h"]).status_code == 409
    adjust(client, ctx, -3)
    assert client.delete(url, headers=ctx["h"]).status_code == 204


def test_list_filters_and_search(client, db, ctx):
    mk_inv(client, ctx, "s1", "cola", on_hand=5, reorder_level=10)
    mk_inv(client, ctx, "s1", "chips", on_hand=50)
    mk_inv(client, ctx, "s2", "cola", on_hand=50)

    def get(qs):
        return client.get(f"{API}/inventory?{qs}", headers=ctx["h"])

    assert get("").get_json()["total"] == 3
    assert get(f"store_id={ctx['s2']['id']}").get_json()["total"] == 1
    assert get(f"category_id={ctx['cat']['id']}").get_json()["total"] == 2
    low = get("stock_status=low").get_json()["items"]
    assert len(low) == 1 and low[0]["on_hand"] == 5
    assert get("stock_status=ok").get_json()["total"] == 2
    assert {i["sku"] for i in get("q=chi").get_json()["items"]} == {"CHIPS"}
    assert get("page_size=500").status_code == 422


# ---------- adjustments ----------

def test_adjustment_updates_and_records_movement(client, db, ctx):
    mk_inv(client, ctx, on_hand=50)
    res = adjust(client, ctx, -8)
    assert res["inventory"]["on_hand"] == 42 and res["inventory"]["available"] == 42
    mv = db.session.get(StockMovement, uuid.UUID(res["movement_id"]))
    assert (mv.qty_delta, mv.reason, mv.note, mv.on_hand_after) == (-8, "adjustment", "cycle count", 42)
    audit = db.session.scalars(sa.select(AuditLog).where(AuditLog.action == "inventory.adjust")).one()
    assert audit.before["on_hand"] == 50 and audit.after["on_hand"] == 42


def test_adjustment_reason_required_and_user_reasons_only(client, db, ctx):
    mk_inv(client, ctx)
    base = {"store_id": ctx["s1"]["id"], "product_id": ctx["cola"]["id"], "qty_delta": 1}
    post(client, ctx["h"], "inventory/adjustments", base, 422)
    post(client, ctx["h"], "inventory/adjustments", {**base, "reason": "sale"}, 422)
    post(client, ctx["h"], "inventory/adjustments", {**base, "reason": "receipt", "qty_delta": 0}, 422)


def test_adjustment_cannot_go_negative_or_below_reserved(client, db, ctx):
    inv = mk_inv(client, ctx, on_hand=10)
    adjust(client, ctx, -11, status=409)
    row = db.session.get(Inventory, uuid.UUID(inv["id"]))
    row.reserved = 6
    db.session.commit()
    adjust(client, ctx, -5, status=409)  # would leave 5 < reserved 6
    adjust(client, ctx, -4)
    db.session.refresh(row)
    assert row.on_hand == 6


def test_adjustment_without_inventory_row_404(client, db, ctx):
    adjust(client, ctx, 5, status=404)


def test_adjustment_rolls_back_when_movement_write_fails(client, db, ctx, monkeypatch):
    """on_hand UPDATE succeeds, then the StockMovement write fails: nothing may persist."""
    inv = mk_inv(client, ctx, on_hand=50)
    n_movements = len(movements(db))

    def boom(*_a, **_kw):
        db.session.flush()  # the UPDATE is already in the transaction at this point
        raise RuntimeError("disk full")

    monkeypatch.setattr(inv_services, "write_movement", boom)
    resp = client.post(f"{API}/inventory/adjustments", headers=ctx["h"],
                       json={"store_id": ctx["s1"]["id"], "product_id": ctx["cola"]["id"],
                             "qty_delta": -20, "reason": "adjustment"})
    assert resp.status_code == 500
    db.session.expire_all()
    assert db.session.get(Inventory, uuid.UUID(inv["id"])).on_hand == 50
    assert len(movements(db)) == n_movements
    assert not db.session.scalars(sa.select(AuditLog).where(AuditLog.action == "inventory.adjust")).all()


# ---------- roles ----------

def test_only_inventory_and_admin_edit_stock(client, db, ctx):
    inv = mk_inv(client, ctx)
    for role in ("marketing", "finance", "analyst"):
        h = auth(token_for(client, make_user(ctx["org"], role=role)))
        assert client.get(f"{API}/inventory", headers=h).status_code == 200
        adjust(client, ctx, 1, h=h, status=403)
        assert client.patch(f"{API}/inventory/{inv['id']}", json={"reorder_level": 1}, headers=h).status_code == 403


def test_store_role_limited_to_its_stores(client, db, ctx):
    a = mk_inv(client, ctx, "s1", "cola")
    b = mk_inv(client, ctx, "s2", "cola")
    h = auth(token_for(client, make_user(ctx["org"], role="store", store_ids=[ctx["s1"]["id"]])))
    body = client.get(f"{API}/inventory", headers=h).get_json()
    assert [i["id"] for i in body["items"]] == [a["id"]]
    assert client.get(f"{API}/inventory/{b['id']}", headers=h).status_code == 404
    assert client.get(f"{API}/inventory?store_id={ctx['s2']['id']}", headers=h).get_json()["total"] == 0
    adjust(client, ctx, 1, h=h, status=403)


# ---------- tenant isolation ----------

def test_inventory_tenant_isolated(client, db, ctx):
    inv = mk_inv(client, ctx)
    url = f"{API}/inventory/{inv['id']}"
    assert_tenant_isolated(client, "GET", url)
    assert_tenant_isolated(client, "PATCH", url, json={"reorder_level": 1})
    assert_tenant_isolated(client, "DELETE", url)
    assert_tenant_isolated(client, "POST", f"{API}/inventory/adjustments",
                           json={"store_id": ctx["s1"]["id"], "product_id": ctx["cola"]["id"],
                                 "qty_delta": -1, "reason": "adjustment"})
    db.session.expire_all()
    assert db.session.get(Inventory, uuid.UUID(inv["id"])).on_hand == 50
