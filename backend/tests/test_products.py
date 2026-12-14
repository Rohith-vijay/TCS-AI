import pytest
import sqlalchemy as sa

from app.common.models import AuditLog

from .helpers import assert_tenant_isolated, auth, make_org, make_user, token_for

API = "/api/v1"


@pytest.fixture
def ctx(client, db):
    org = make_org("Acme")
    return {"org": org, "h": auth(token_for(client, make_user(org, role="inventory")))}


def mk(client, h, path, **body):
    resp = client.post(f"{API}/{path}", json=body, headers=h)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def mk_product(client, h, sku="SKU-1", **kw):
    return mk(client, h, "products", sku=sku, name=kw.pop("name", f"Product {sku}"), cost_price="10.00",
              selling_price="15.50", **kw)


# ---------- categories ----------

def test_category_crud(client, db, ctx):
    parent = mk(client, ctx["h"], "categories", code="FOOD", name="Food")
    child = mk(client, ctx["h"], "categories", code="SNK", name="Snacks", parent_id=parent["id"])
    url = f"{API}/categories/{child['id']}"
    assert client.get(url, headers=ctx["h"]).get_json()["parent_id"] == parent["id"]
    assert client.patch(url, json={"name": "Chips"}, headers=ctx["h"]).get_json()["name"] == "Chips"
    # parent with children can't be deleted
    assert client.delete(f"{API}/categories/{parent['id']}", headers=ctx["h"]).status_code == 409
    assert client.delete(url, headers=ctx["h"]).status_code == 204
    acts = {a for (a,) in db.session.execute(sa.select(AuditLog.action))}
    assert {"category.create", "category.update", "category.delete"} <= acts


def test_category_cycle_rejected(client, db, ctx):
    a = mk(client, ctx["h"], "categories", code="A", name="A")
    b = mk(client, ctx["h"], "categories", code="B", name="B", parent_id=a["id"])
    url = f"{API}/categories/{a['id']}"
    assert client.patch(url, json={"parent_id": b["id"]}, headers=ctx["h"]).status_code == 422
    assert client.patch(url, json={"parent_id": a["id"]}, headers=ctx["h"]).status_code == 422


def test_category_list_filter_search(client, db, ctx):
    p = mk(client, ctx["h"], "categories", code="FOOD", name="Food")
    mk(client, ctx["h"], "categories", code="SNK", name="Snacks", parent_id=p["id"])
    mk(client, ctx["h"], "categories", code="BEV", name="Beverages")
    assert client.get(f"{API}/categories?parent_id={p['id']}", headers=ctx["h"]).get_json()["total"] == 1
    items = client.get(f"{API}/categories?q=bev", headers=ctx["h"]).get_json()["items"]
    assert [c["code"] for c in items] == ["BEV"]


def test_categories_tenant_isolated(client, db, ctx):
    url = f"{API}/categories/{mk(client, ctx['h'], 'categories', code='X', name='X')['id']}"
    assert_tenant_isolated(client, "GET", url)
    assert_tenant_isolated(client, "PATCH", url, json={"name": "hijack"})
    assert_tenant_isolated(client, "DELETE", url)


# ---------- products ----------

def test_product_crud_money_as_decimal_strings(client, db, ctx):
    p = mk_product(client, ctx["h"])
    assert p["cost_price"] == "10.00" and p["selling_price"] == "15.50" and p["status"] == "active"
    url = f"{API}/products/{p['id']}"
    resp = client.patch(url, json={"selling_price": "19.999", "status": "inactive"}, headers=ctx["h"])
    assert resp.get_json()["selling_price"] == "20.00" and resp.get_json()["status"] == "inactive"
    assert client.delete(url, headers=ctx["h"]).status_code == 204


def test_product_sku_unique_per_org_not_global(client, db, ctx):
    mk_product(client, ctx["h"], "DUP")
    body = {"sku": "DUP", "name": "x", "cost_price": 1, "selling_price": 1}
    assert client.post(f"{API}/products", json=body, headers=ctx["h"]).status_code == 409
    other = auth(token_for(client, make_user(make_org("Other"), role="admin")))
    mk_product(client, other, "DUP")


@pytest.mark.parametrize("bad", [{"cost_price": -1}, {"status": "gone"}, {"sku": ""}, {"selling_price": "abc"}])
def test_product_validation(client, db, ctx, bad):
    body = {"sku": "S", "name": "N", "cost_price": "1.00", "selling_price": "2.00", **bad}
    assert client.post(f"{API}/products", json=body, headers=ctx["h"]).status_code == 422


def test_product_category_from_other_org_422(client, db, ctx):
    other = auth(token_for(client, make_user(make_org("Other"), role="admin")))
    foreign = mk(client, other, "categories", code="F", name="F")
    resp = client.post(f"{API}/products", json={"sku": "S", "name": "N", "cost_price": 1, "selling_price": 2,
                                                "category_id": foreign["id"]}, headers=ctx["h"])
    assert resp.status_code == 422


def test_product_filters_and_search(client, db, ctx):
    cat = mk(client, ctx["h"], "categories", code="BEV", name="Beverages")
    mk_product(client, ctx["h"], "COLA-330", name="Cola Can", category_id=cat["id"])
    mk_product(client, ctx["h"], "COLA-1L", name="Cola Bottle", status="discontinued")
    mk_product(client, ctx["h"], "CHIPS-1", name="Salted chips")

    def get(qs):
        return client.get(f"{API}/products?{qs}", headers=ctx["h"]).get_json()

    assert [p["sku"] for p in get("q=cola")["items"]] == ["COLA-1L", "COLA-330"]
    assert [p["sku"] for p in get("q=salted")["items"]] == ["CHIPS-1"]
    assert [p["sku"] for p in get(f"category_id={cat['id']}")["items"]] == ["COLA-330"]
    assert [p["sku"] for p in get("status=discontinued")["items"]] == ["COLA-1L"]
    assert get("q=%25")["total"] == 0  # LIKE wildcards are escaped
    page = get("page=2&page_size=2")
    assert page["total"] == 3 and len(page["items"]) == 1


def test_products_read_all_roles_write_restricted(client, db, ctx):
    p = mk_product(client, ctx["h"])
    for role in ("marketing", "finance", "analyst"):
        h = auth(token_for(client, make_user(ctx["org"], role=role)))
        assert client.get(f"{API}/products", headers=h).status_code == 200
        assert client.get(f"{API}/products/{p['id']}", headers=h).status_code == 200
        assert client.patch(f"{API}/products/{p['id']}", json={"name": "x"}, headers=h).status_code == 403
        assert client.post(f"{API}/categories", json={"code": "x", "name": "x"}, headers=h).status_code == 403


def test_products_tenant_isolated(client, db, ctx):
    url = f"{API}/products/{mk_product(client, ctx['h'])['id']}"
    assert_tenant_isolated(client, "GET", url)
    assert_tenant_isolated(client, "PATCH", url, json={"name": "hijack"})
    assert_tenant_isolated(client, "DELETE", url)
