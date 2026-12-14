import logging
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
import sqlalchemy as sa
from flask_jwt_extended import decode_token

from app.auth.models import User
from app.common.models import AuditLog
from app.common.types import utcnow
from app.inventory.models import Inventory
from app.organizations.models import Store
from app.products.models import Product

from .helpers import PASSWORD, assert_tenant_isolated, auth, login, make_org, make_user, token_for

API = "/api/v1"


@pytest.fixture
def ctx(client, db):
    org = make_org("Acme")
    admin = make_user(org, role="admin")
    return {"org": org, "admin": admin, "h": auth(token_for(client, admin))}


def actions(db, prefix=""):
    return {a for (a,) in db.session.execute(sa.select(AuditLog.action)) if a.startswith(prefix)}


def mk_region(client, h, code="N", name="North"):
    resp = client.post(f"{API}/regions", json={"code": code, "name": name}, headers=h)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def mk_store(client, h, code="S1", **kw):
    resp = client.post(f"{API}/stores", json={"code": code, "name": f"Store {code}", **kw}, headers=h)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


# ---------- organizations/me ----------

def test_org_me_get_and_patch(client, db, ctx):
    assert client.get(f"{API}/organizations/me", headers=ctx["h"]).get_json()["name"] == "Acme"
    resp = client.patch(f"{API}/organizations/me", json={"name": "Acme Retail"}, headers=ctx["h"])
    assert resp.status_code == 200 and resp.get_json()["name"] == "Acme Retail"
    assert "organization.update" in actions(db)


def test_org_me_is_own_org_only(client, db, ctx):
    make_org("Other")
    assert client.get(f"{API}/organizations/me", headers=ctx["h"]).get_json()["id"] == str(ctx["org"].id)


def test_org_me_admin_only(client, db, ctx):
    h = auth(token_for(client, make_user(ctx["org"], role="marketing")))
    assert client.get(f"{API}/organizations/me", headers=h).status_code == 403
    assert client.patch(f"{API}/organizations/me", json={"name": "X1"}, headers=h).status_code == 403


def test_org_patch_empty_body_422(client, db, ctx):
    assert client.patch(f"{API}/organizations/me", json={}, headers=ctx["h"]).status_code == 422


# ---------- regions ----------

def test_region_crud_and_audit(client, db, ctx):
    r = mk_region(client, ctx["h"])
    url = f"{API}/regions/{r['id']}"
    assert client.get(url, headers=ctx["h"]).get_json()["code"] == "N"
    assert client.patch(url, json={"name": "Northern"}, headers=ctx["h"]).get_json()["name"] == "Northern"
    assert client.delete(url, headers=ctx["h"]).status_code == 204
    assert client.get(url, headers=ctx["h"]).status_code == 404
    assert {"region.create", "region.update", "region.delete"} <= actions(db, "region.")


def test_region_list_paginated_and_tenant_scoped(client, db, ctx):
    for i in range(3):
        mk_region(client, ctx["h"], code=f"R{i}")
    other = make_user(make_org("Other"))
    mk_region(client, auth(token_for(client, other)), code="OTHER")
    body = client.get(f"{API}/regions?page=2&page_size=2", headers=ctx["h"]).get_json()
    assert body["total"] == 3 and body["page"] == 2 and [r["code"] for r in body["items"]] == ["R2"]
    assert client.get(f"{API}/regions?page_size=101", headers=ctx["h"]).status_code == 422


def test_region_duplicate_code_409(client, db, ctx):
    mk_region(client, ctx["h"])
    assert client.post(f"{API}/regions", json={"code": "N", "name": "x"}, headers=ctx["h"]).status_code == 409


def test_region_with_stores_cannot_be_deleted(client, db, ctx):
    r = mk_region(client, ctx["h"])
    mk_store(client, ctx["h"], region_id=r["id"])
    assert client.delete(f"{API}/regions/{r['id']}", headers=ctx["h"]).status_code == 409


def test_regions_admin_only(client, db, ctx):
    h = auth(token_for(client, make_user(ctx["org"], role="inventory")))
    assert client.get(f"{API}/regions", headers=h).status_code == 403
    assert client.post(f"{API}/regions", json={"code": "X", "name": "X"}, headers=h).status_code == 403


def test_regions_tenant_isolated(client, db, ctx):
    url = f"{API}/regions/{mk_region(client, ctx['h'])['id']}"
    assert_tenant_isolated(client, "GET", url)
    assert_tenant_isolated(client, "PATCH", url, json={"name": "hijack"})
    assert_tenant_isolated(client, "DELETE", url)


# ---------- stores ----------

def test_store_crud_and_audit(client, db, ctx):
    r = mk_region(client, ctx["h"])
    s = mk_store(client, ctx["h"], region_id=r["id"], lat=12.9716, lng=77.5946, timezone="Asia/Kolkata")
    assert s["lat"] == 12.9716 and s["timezone"] == "Asia/Kolkata" and s["region_id"] == r["id"]
    url = f"{API}/stores/{s['id']}"
    assert client.patch(url, json={"is_active": False}, headers=ctx["h"]).get_json()["is_active"] is False
    assert client.delete(url, headers=ctx["h"]).status_code == 204
    assert {"store.create", "store.update", "store.delete"} <= actions(db, "store.")


@pytest.mark.parametrize("bad", [{"timezone": "Mars/Base"}, {"lat": 91}, {"lng": -181}, {"code": ""}])
def test_store_validation_422(client, db, ctx, bad):
    resp = client.post(f"{API}/stores", json={"code": "S1", "name": "S", **bad}, headers=ctx["h"])
    assert resp.status_code == 422


def test_store_region_from_other_org_422(client, db, ctx):
    foreign = mk_region(client, auth(token_for(client, make_user(make_org("Other")))))
    resp = client.post(f"{API}/stores", json={"code": "S", "name": "S", "region_id": foreign["id"]},
                       headers=ctx["h"])
    assert resp.status_code == 422
    s = mk_store(client, ctx["h"])
    resp = client.patch(f"{API}/stores/{s['id']}", json={"region_id": foreign["id"]}, headers=ctx["h"])
    assert resp.status_code == 422


def test_store_duplicate_code_409(client, db, ctx):
    mk_store(client, ctx["h"])
    assert client.post(f"{API}/stores", json={"code": "S1", "name": "x"}, headers=ctx["h"]).status_code == 409


def test_store_with_inventory_cannot_be_deleted(client, db, ctx):
    s = mk_store(client, ctx["h"])
    p = Product(organization_id=ctx["org"].id, sku="P", name="P", cost_price=1, selling_price=2)
    db.session.add(p)
    db.session.flush()
    db.session.add(Inventory(organization_id=ctx["org"].id, store_id=uuid.UUID(s["id"]), product_id=p.id, on_hand=1))
    db.session.commit()
    assert client.delete(f"{API}/stores/{s['id']}", headers=ctx["h"]).status_code == 409
    assert db.session.get(Store, uuid.UUID(s["id"])) is not None


def test_get_stores_all_roles_and_store_scoping(client, db, ctx):
    s1, s2 = mk_store(client, ctx["h"], "S1"), mk_store(client, ctx["h"], "S2")
    mk_store(client, ctx["h"], "S3", is_active=False)
    for role in ("marketing", "inventory", "finance", "analyst"):
        h = auth(token_for(client, make_user(ctx["org"], role=role)))
        assert client.get(f"{API}/stores", headers=h).get_json()["total"] == 3
    h = auth(token_for(client, make_user(ctx["org"], role="store", store_ids=[s1["id"]])))
    body = client.get(f"{API}/stores", headers=h).get_json()
    assert [s["code"] for s in body["items"]] == ["S1"]
    assert client.get(f"{API}/stores/{s1['id']}", headers=h).status_code == 200
    assert client.get(f"{API}/stores/{s2['id']}", headers=h).status_code == 404
    active = client.get(f"{API}/stores?is_active=true", headers=ctx["h"]).get_json()
    assert active["total"] == 2


def test_store_writes_admin_only(client, db, ctx):
    s = mk_store(client, ctx["h"])
    h = auth(token_for(client, make_user(ctx["org"], role="store", store_ids=[s["id"]])))
    assert client.post(f"{API}/stores", json={"code": "X", "name": "X"}, headers=h).status_code == 403
    assert client.patch(f"{API}/stores/{s['id']}", json={"name": "X"}, headers=h).status_code == 403
    assert client.delete(f"{API}/stores/{s['id']}", headers=h).status_code == 403


def test_stores_tenant_isolated(client, db, ctx):
    url = f"{API}/stores/{mk_store(client, ctx['h'])['id']}"
    assert_tenant_isolated(client, "GET", url)
    assert_tenant_isolated(client, "PATCH", url, json={"name": "hijack"})
    assert_tenant_isolated(client, "DELETE", url)
    other = make_user(make_org("Other"))
    assert client.get(f"{API}/stores", headers=auth(token_for(client, other))).get_json()["total"] == 0


# ---------- invites ----------

def _invite(client, h, caplog, **body):
    with caplog.at_level(logging.INFO, logger="app.organizations.services"):
        resp = client.post(f"{API}/users/invite", json={"email": "new@acme.test", "role": "marketing", **body},
                           headers=h)
    links = [r.extra_fields["invite_url"] for r in caplog.records if r.getMessage() == "user_invite_link"]
    return resp, (parse_qs(urlparse(links[-1]).query)["token"][0] if links else None)


def test_invite_and_accept(client, db, ctx, caplog):
    resp, token = _invite(client, ctx["h"], caplog, full_name="New Person")
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["status"] == "invited" and body["is_active"] is False and token

    # invited user cannot log in yet
    assert client.post(f"{API}/auth/login", json={"email": "new@acme.test", "password": PASSWORD}).status_code == 401

    acc = client.post(f"{API}/auth/accept-invite", json={"token": token, "password": PASSWORD})
    assert acc.status_code == 200
    claims = decode_token(acc.get_json()["access_token"])
    assert claims["role"] == "marketing" and claims["org_id"] == str(ctx["org"].id)
    login(client, "new@acme.test")

    # token is single-use
    again = client.post(f"{API}/auth/accept-invite", json={"token": token, "password": PASSWORD})
    assert again.status_code == 400
    assert {"user.invite", "user.invite_accepted"} <= actions(db, "user.")
    user = db.session.scalars(sa.select(User).where(User.email == "new@acme.test")).one()
    assert user.invite_token_hash is None and token not in str(db.session.scalars(sa.select(AuditLog.after)).all())


def test_invite_expired(client, db, ctx, caplog):
    resp, token = _invite(client, ctx["h"], caplog)
    user = db.session.get(User, uuid.UUID(resp.get_json()["id"]))
    user.invite_expires_at = utcnow() - timedelta(seconds=1)
    db.session.commit()
    assert client.post(f"{API}/auth/accept-invite", json={"token": token, "password": PASSWORD}).status_code == 400


def test_accept_invite_bad_token(client, db):
    resp = client.post(f"{API}/auth/accept-invite", json={"token": "x" * 43, "password": PASSWORD})
    assert resp.status_code == 400


def test_invite_store_user_with_stores(client, db, ctx, caplog):
    s = mk_store(client, ctx["h"])
    resp, token = _invite(client, ctx["h"], caplog, role="store", store_ids=[s["id"]])
    assert resp.get_json()["store_ids"] == [s["id"]]
    acc = client.post(f"{API}/auth/accept-invite", json={"token": token, "password": PASSWORD}).get_json()
    assert decode_token(acc["access_token"])["store_ids"] == [s["id"]]


@pytest.mark.parametrize("body, code", [
    ({"role": "store"}, 422),                       # store role needs stores
    ({"role": "superuser"}, 422),
    ({"email": "not-an-email"}, 422),
])
def test_invite_validation(client, db, ctx, caplog, body, code):
    resp, _ = _invite(client, ctx["h"], caplog, **body)
    assert resp.status_code == code


def test_invite_foreign_store_422_and_existing_email_409(client, db, ctx, caplog):
    foreign = mk_store(client, auth(token_for(client, make_user(make_org("Other")))))
    resp, _ = _invite(client, ctx["h"], caplog, role="store", store_ids=[foreign["id"]])
    assert resp.status_code == 422
    resp, _ = _invite(client, ctx["h"], caplog, email=ctx["admin"].email)
    assert resp.status_code == 409


def test_invite_admin_only(client, db, ctx, caplog):
    h = auth(token_for(client, make_user(ctx["org"], role="finance")))
    resp, _ = _invite(client, h, caplog)
    assert resp.status_code == 403


# ---------- PATCH /users/{id} ----------

def test_patch_user_role_and_stores(client, db, ctx):
    s1, s2 = mk_store(client, ctx["h"], "S1"), mk_store(client, ctx["h"], "S2")
    user = make_user(ctx["org"], role="analyst")
    resp = client.patch(f"{API}/users/{user.id}", json={"role": "store", "store_ids": [s1["id"], s2["id"]]},
                        headers=ctx["h"])
    assert resp.status_code == 200
    assert resp.get_json()["role"] == "store" and len(resp.get_json()["store_ids"]) == 2
    claims = decode_token(login(client, user.email)["access_token"])
    assert claims["role"] == "store" and sorted(claims["store_ids"]) == sorted([s1["id"], s2["id"]])
    row = db.session.scalars(sa.select(AuditLog).where(AuditLog.action == "user.update")).one()
    assert row.before["role"] == "analyst" and row.after["role"] == "store"
    assert "password_hash" not in row.after


def test_patch_user_store_role_without_stores_422_no_partial_write(client, db, ctx):
    user = make_user(ctx["org"], role="analyst")
    resp = client.patch(f"{API}/users/{user.id}", json={"role": "store"}, headers=ctx["h"])
    assert resp.status_code == 422
    db.session.expire_all()
    assert db.session.get(User, user.id).role == "analyst"


def test_patch_user_foreign_store_422(client, db, ctx):
    foreign = mk_store(client, auth(token_for(client, make_user(make_org("Other")))))
    user = make_user(ctx["org"], role="analyst")
    resp = client.patch(f"{API}/users/{user.id}", json={"store_ids": [foreign["id"]]}, headers=ctx["h"])
    assert resp.status_code == 422


def test_deactivate_user_blocks_login_and_refresh(client, db, ctx):
    user = make_user(ctx["org"], role="marketing")
    tokens = login(client, user.email)
    assert client.patch(f"{API}/users/{user.id}", json={"is_active": False}, headers=ctx["h"]).status_code == 200
    assert client.post(f"{API}/auth/login", json={"email": user.email, "password": PASSWORD}).status_code == 401
    assert client.post(f"{API}/auth/refresh", headers=auth(tokens["refresh_token"])).status_code == 401


def test_cannot_remove_last_admin(client, db, ctx):
    url = f"{API}/users/{ctx['admin'].id}"
    assert client.patch(url, json={"role": "analyst"}, headers=ctx["h"]).status_code == 409
    assert client.patch(url, json={"is_active": False}, headers=ctx["h"]).status_code == 409
    make_user(ctx["org"], role="admin")
    assert client.patch(url, json={"role": "analyst"}, headers=ctx["h"]).status_code == 200


def test_deactivating_pending_invite_revokes_it(client, db, ctx, caplog):
    resp, token = _invite(client, ctx["h"], caplog)
    uid = resp.get_json()["id"]
    assert client.patch(f"{API}/users/{uid}", json={"is_active": False}, headers=ctx["h"]).status_code == 200
    assert client.post(f"{API}/auth/accept-invite", json={"token": token, "password": PASSWORD}).status_code == 400


def test_patch_user_admin_only(client, db, ctx):
    h = auth(token_for(client, make_user(ctx["org"], role="marketing")))
    target = make_user(ctx["org"], role="analyst")
    assert client.patch(f"{API}/users/{target.id}", json={"role": "admin"}, headers=h).status_code == 403


def test_users_tenant_isolated(client, db, ctx):
    target = make_user(ctx["org"], role="analyst")
    assert_tenant_isolated(client, "PATCH", f"{API}/users/{target.id}", json={"role": "admin"})
    db.session.expire_all()
    assert db.session.get(User, target.id).role == "analyst"
