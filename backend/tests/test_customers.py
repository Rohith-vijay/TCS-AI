from datetime import datetime, timezone
from decimal import Decimal
import uuid

import pytest
import sqlalchemy as sa

from app.customers.models import Customer
from app.sales.models import Sale

from .helpers import assert_tenant_isolated, auth, make_org, make_user, token_for

API = "/api/v1/customers"


@pytest.fixture
def ctx(client, db):
    org = make_org("Acme")
    admin_h = auth(token_for(client, make_user(org, role="admin")))
    store = client.post("/api/v1/stores", json={"code": "S1", "name": "S1"}, headers=admin_h).get_json()
    return {"org": org, "h": admin_h, "store": store}


def mk(client, h, ref="C-1", status=201, **kw):
    resp = client.post(API, json={"external_ref": ref, **kw}, headers=h)
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()


def test_customer_crud_and_consent_timestamp(client, db, ctx):
    c = mk(client, ctx["h"], attributes={"age_band": "25-34", "loyalty_tier": "gold"},
           home_store_id=ctx["store"]["id"])
    assert c["marketing_consent"] is False and c["consent_updated_at"]
    url = f"{API}/{c['id']}"
    upd = client.patch(url, json={"marketing_consent": True}, headers=ctx["h"]).get_json()
    assert upd["marketing_consent"] is True and upd["consent_updated_at"] > c["consent_updated_at"]
    assert client.delete(url, headers=ctx["h"]).status_code == 204
    assert client.get(url, headers=ctx["h"]).status_code == 404


@pytest.mark.parametrize("field", ["name", "phone", "address", "email"])
def test_no_pii_top_level_fields(client, db, ctx, field):
    mk(client, ctx["h"], status=422, **{field: "x"})


@pytest.mark.parametrize("key", ["name", "first_name", "Phone", "home_address", "email", "dob"])
def test_no_pii_in_attributes(client, db, ctx, key):
    mk(client, ctx["h"], status=422, attributes={key: "x"})


def test_attributes_must_be_scalars(client, db, ctx):
    mk(client, ctx["h"], status=422, attributes={"tags": ["a", "b"]})


def test_response_has_no_pii_fields(client, db, ctx):
    c = mk(client, ctx["h"])
    assert set(c) == {"id", "external_ref", "marketing_consent", "consent_updated_at", "home_store_id",
                      "attributes", "created_at", "updated_at"}


def test_external_ref_unique_per_org(client, db, ctx):
    mk(client, ctx["h"])
    mk(client, ctx["h"], status=409)


def test_foreign_home_store_422(client, db, ctx):
    other = auth(token_for(client, make_user(make_org("Other"), role="admin")))
    s = client.post("/api/v1/stores", json={"code": "X", "name": "X"}, headers=other).get_json()
    mk(client, ctx["h"], status=422, home_store_id=s["id"])


def test_list_filters_search_pagination(client, db, ctx):
    mk(client, ctx["h"], "LOY-001", marketing_consent=True, home_store_id=ctx["store"]["id"])
    mk(client, ctx["h"], "LOY-002")
    mk(client, ctx["h"], "WEB-001", marketing_consent=True)

    def get(qs):
        return client.get(f"{API}?{qs}", headers=ctx["h"]).get_json()

    assert get("q=loy")["total"] == 2
    assert get("marketing_consent=true")["total"] == 2
    assert [c["external_ref"] for c in get(f"home_store_id={ctx['store']['id']}")["items"]] == ["LOY-001"]
    assert len(get("page_size=1&page=3")["items"]) == 1


def test_roles_marketing_reads_others_denied(client, db, ctx):
    c = mk(client, ctx["h"])
    for role, read in (("marketing", 200), ("analyst", 200), ("inventory", 403), ("finance", 403)):
        h = auth(token_for(client, make_user(ctx["org"], role=role)))
        assert client.get(API, headers=h).status_code == read
        assert client.get(f"{API}/{c['id']}", headers=h).status_code == read
        assert client.patch(f"{API}/{c['id']}", json={"marketing_consent": True}, headers=h).status_code == 403
    h = auth(token_for(client, make_user(ctx["org"], role="store", store_ids=[ctx["store"]["id"]])))
    assert client.get(API, headers=h).status_code == 403


def test_delete_keeps_sales_anonymised(client, db, ctx):
    c = mk(client, ctx["h"])
    db.session.add(Sale(organization_id=ctx["org"].id, store_id=uuid.UUID(ctx["store"]["id"]),
                        customer_id=uuid.UUID(c["id"]), external_txn_id="T1",
                        sold_at=datetime(2026, 1, 1, tzinfo=timezone.utc), total_amount=Decimal("5.00")))
    db.session.commit()
    assert client.delete(f"{API}/{c['id']}", headers=ctx["h"]).status_code == 204
    db.session.expire_all()
    assert db.session.scalars(sa.select(Sale)).one().customer_id is None
    assert db.session.get(Customer, uuid.UUID(c["id"])) is None


def test_customers_tenant_isolated(client, db, ctx):
    url = f"{API}/{mk(client, ctx['h'])['id']}"
    assert_tenant_isolated(client, "GET", url)
    assert_tenant_isolated(client, "PATCH", url, json={"marketing_consent": True})
    assert_tenant_isolated(client, "DELETE", url)
