import uuid

import pytest
import sqlalchemy as sa
from flask import jsonify
from flask_jwt_extended import jwt_required

from app.common import audit
from app.common.models import AuditLog
from app.common.permissions import require_roles
from app.common.tenant import get_or_404, scoped
from app.extensions import db as _db
from app.organizations.models import Store

from .helpers import assert_tenant_isolated, auth, make_org, make_user, token_for


@pytest.fixture
def probe(app):
    """Test-only routes exercising tenant.py / permissions.py / audit.py."""

    @app.get("/_probe/finance-only")
    @require_roles("finance", "admin")
    def finance_only():
        return jsonify(ok=True)

    @app.get("/_probe/stores")
    @jwt_required()
    def list_stores():
        return jsonify(sorted(s.code for s in _db.session.scalars(scoped(Store))))

    @app.get("/_probe/stores/<store_id>")
    @jwt_required()
    def get_store(store_id):
        return jsonify(code=get_or_404(Store, store_id).code)

    @app.patch("/_probe/stores/<store_id>")
    @require_roles("admin")
    def rename_store(store_id):
        store = get_or_404(Store, store_id)
        before = audit.snapshot(store)
        store.name = "Renamed"
        audit.log("store.update", store, before=before, after=store)
        _db.session.commit()
        return jsonify(ok=True)

    return app


def _stores(org, *codes):
    stores = [Store(organization_id=org.id, code=c, name=c) for c in codes]
    _db.session.add_all(stores)
    _db.session.commit()
    return stores


def test_role_denied_403(probe, client, db):
    user = make_user(make_org(), role="marketing")
    resp = client.get("/_probe/finance-only", headers=auth(token_for(client, user)))
    assert resp.status_code == 403
    assert resp.get_json()["error"]["code"] == "forbidden"


def test_role_allowed(probe, client, db):
    user = make_user(make_org(), role="finance")
    assert client.get("/_probe/finance-only", headers=auth(token_for(client, user))).status_code == 200


def test_role_required_needs_token(probe, client, db):
    assert client.get("/_probe/finance-only").status_code == 401


def test_require_roles_rejects_unknown_role():
    with pytest.raises(ValueError):
        require_roles("superuser")


def test_cross_tenant_404(probe, client, db):
    (store,) = _stores(make_org("A"), "A1")
    assert_tenant_isolated(client, "GET", f"/_probe/stores/{store.id}")
    assert_tenant_isolated(client, "PATCH", f"/_probe/stores/{store.id}")


def test_same_tenant_200_and_bad_id_404(probe, client, db):
    org = make_org()
    (store,) = _stores(org, "S1")
    tok = token_for(client, make_user(org))
    assert client.get(f"/_probe/stores/{store.id}", headers=auth(tok)).get_json() == {"code": "S1"}
    assert client.get(f"/_probe/stores/{uuid.uuid4()}", headers=auth(tok)).status_code == 404
    assert client.get("/_probe/stores/not-a-uuid", headers=auth(tok)).status_code == 404


def test_scoped_lists_only_own_org(probe, client, db):
    a, b = make_org("A"), make_org("B")
    _stores(a, "A1", "A2")
    _stores(b, "B1")
    tok = token_for(client, make_user(a))
    assert client.get("/_probe/stores", headers=auth(tok)).get_json() == ["A1", "A2"]


def test_store_role_sees_assigned_stores_only(probe, client, db):
    org = make_org()
    s1, s2 = _stores(org, "S1", "S2")
    tok = token_for(client, make_user(org, role="store", store_ids=[s1.id]))
    assert client.get("/_probe/stores", headers=auth(tok)).get_json() == ["S1"]
    assert client.get(f"/_probe/stores/{s2.id}", headers=auth(tok)).status_code == 404


def test_audit_log_records_before_after(probe, client, db):
    org = make_org()
    (store,) = _stores(org, "S1")
    user = make_user(org)
    client.patch(f"/_probe/stores/{store.id}", headers=auth(token_for(client, user)))
    row = db.session.scalars(sa.select(AuditLog).where(AuditLog.action == "store.update")).one()
    assert row.organization_id == org.id and row.actor_user_id == user.id
    assert row.entity_type == "stores" and row.entity_id == str(store.id)
    assert row.before["name"] == "S1" and row.after["name"] == "Renamed"
    assert row.request_id
