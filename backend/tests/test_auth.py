from datetime import timedelta

import pytest
import redis
import sqlalchemy as sa
from flask_jwt_extended import create_access_token, decode_token

from app.auth.models import User
from app.common.models import AuditLog
from app.common.types import utcnow
from app.organizations.models import Organization

from .helpers import PASSWORD, auth, login, make_org, make_user

REG = {"organization_name": "Acme Retail", "email": "Owner@Acme.test", "password": PASSWORD,
       "full_name": "Owner"}


def actions(db):
    return [a for (a,) in db.session.execute(sa.select(AuditLog.action).order_by(AuditLog.created_at))]


# ---------- register ----------

def test_register_creates_org_and_admin(client, db):
    resp = client.post("/api/v1/auth/register", json=REG)
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["access_token"] and body["csrf_token"] and body["expires_in"] == 900
    assert "refresh_token" not in body

    me = client.get("/api/v1/auth/me", headers=auth(body["access_token"])).get_json()
    assert me["email"] == "owner@acme.test"
    assert me["role"] == "admin"
    assert me["organization_name"] == "Acme Retail"
    user = db.session.scalars(sa.select(User)).one()
    assert user.password_hash.startswith("$argon2id$")
    assert {"organization.create", "user.create"} <= set(actions(db))
    audit_user = db.session.scalars(sa.select(AuditLog).where(AuditLog.action == "user.create")).one()
    assert "password_hash" not in audit_user.after


def test_register_duplicate_email_409(client, db):
    client.post("/api/v1/auth/register", json=REG)
    resp = client.post("/api/v1/auth/register", json={**REG, "organization_name": "Other"})
    assert resp.status_code == 409
    assert resp.get_json()["error"]["code"] == "conflict"


def test_register_validation_422(client, db):
    resp = client.post("/api/v1/auth/register", json={**REG, "password": "short", "email": "nope"})
    assert resp.status_code == 422
    err = resp.get_json()["error"]
    assert err["code"] == "unprocessable_entity"
    assert {"password", "email"} <= set(err["details"]["json"])


# ---------- login ----------

def test_login_success_claims(client, db):
    org = make_org()
    store_ids = []
    user = make_user(org, role="marketing")
    tokens = login(client, user.email)
    claims = decode_token(tokens["access_token"])
    assert claims["user_id"] == str(user.id)
    assert claims["org_id"] == str(org.id)
    assert claims["role"] == "marketing"
    assert claims["store_ids"] == store_ids
    assert claims["exp"] - claims["iat"] == 15 * 60
    r = decode_token(tokens["refresh_token"])
    assert r["type"] == "refresh" and r["exp"] - r["iat"] == 7 * 24 * 3600
    assert "auth.login" in actions(db)


def test_login_wrong_password_and_unknown_email_same_401(client, db):
    user = make_user(make_org())
    bad = client.post("/api/v1/auth/login", json={"email": user.email, "password": "wrong-password!"})
    unknown = client.post("/api/v1/auth/login", json={"email": "ghost@x.test", "password": "whatever!!"})
    assert bad.status_code == unknown.status_code == 401
    assert bad.get_json() == unknown.get_json()


def test_login_inactive_user_401(client, db):
    user = make_user(make_org())
    user.is_active = False
    db.session.commit()
    resp = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert resp.status_code == 401


# ---------- lockout ----------

def _bad_login(client, email):
    return client.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password!"})


def test_lockout_after_5_failures(client, db):
    user = make_user(make_org())
    for _ in range(4):
        assert _bad_login(client, user.email).status_code == 401
    fifth = _bad_login(client, user.email)
    assert fifth.status_code == 423
    assert fifth.get_json()["error"]["code"] == "locked"

    # correct password is refused while locked
    resp = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert resp.status_code == 423
    db.session.refresh(user)
    lock_left = user.locked_until - utcnow()
    assert timedelta(minutes=14) < lock_left <= timedelta(minutes=15)
    assert "auth.lockout" in actions(db)


def test_lock_expires_after_15_minutes(client, db):
    user = make_user(make_org())
    for _ in range(5):
        _bad_login(client, user.email)
    db.session.refresh(user)
    user.locked_until = utcnow() - timedelta(seconds=1)  # time passes
    db.session.commit()
    login(client, user.email)
    db.session.refresh(user)
    assert user.locked_until is None and user.failed_login_count == 0


def test_success_resets_failure_counter(client, db):
    user = make_user(make_org())
    for _ in range(4):
        _bad_login(client, user.email)
    login(client, user.email)
    for _ in range(4):
        assert _bad_login(client, user.email).status_code == 401  # counter restarted


# ---------- refresh ----------

def test_refresh_issues_new_access_with_fresh_claims(client, db):
    user = make_user(make_org(), role="analyst")
    tokens = login(client, user.email)
    user.role = "finance"
    db.session.commit()
    resp = client.post("/api/v1/auth/refresh", headers=auth(tokens["refresh_token"]))
    assert resp.status_code == 200
    new = resp.get_json()["access_token"]
    assert decode_token(new)["role"] == "finance"
    assert client.get("/api/v1/auth/me", headers=auth(new)).status_code == 200


def test_access_token_cannot_refresh_and_refresh_cannot_access(client, db):
    tokens = login(client, make_user(make_org()).email)
    assert client.post("/api/v1/auth/refresh", headers=auth(tokens["access_token"])).status_code == 401
    assert client.get("/api/v1/auth/me", headers=auth(tokens["refresh_token"])).status_code == 401


def test_refresh_rejected_for_deactivated_user(client, db):
    user = make_user(make_org())
    tokens = login(client, user.email)
    user.is_active = False
    db.session.commit()
    assert client.post("/api/v1/auth/refresh", headers=auth(tokens["refresh_token"])).status_code == 401


def test_expired_access_token(client, db):
    user = make_user(make_org())
    tok = create_access_token(identity=str(user.id), expires_delta=timedelta(seconds=-1),
                              additional_claims={"user_id": str(user.id), "org_id": str(user.organization_id),
                                                 "role": "admin", "store_ids": []})
    resp = client.get("/api/v1/auth/me", headers=auth(tok))
    assert resp.status_code == 401
    assert resp.get_json()["error"]["code"] == "token_expired"


def test_missing_token_401(client, db):
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 401
    assert resp.get_json() == {"error": {"code": "unauthorized", "message": "Authentication required."}}


# ---------- logout ----------

def test_logout_revokes_access_and_refresh(client, db):
    tokens = login(client, make_user(make_org()).email)
    resp = client.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]},
                       headers=auth(tokens["access_token"]))
    assert resp.status_code == 204
    me = client.get("/api/v1/auth/me", headers=auth(tokens["access_token"]))
    assert me.status_code == 401 and me.get_json()["error"]["code"] == "token_revoked"
    assert client.post("/api/v1/auth/refresh", headers=auth(tokens["refresh_token"])).status_code == 401
    assert "auth.logout" in actions(db)


def test_logout_rejects_someone_elses_refresh_token(client, db):
    org = make_org()
    a = login(client, make_user(org).email)
    b = login(client, make_user(org).email)
    resp = client.post("/api/v1/auth/logout", json={"refresh_token": b["refresh_token"]},
                       headers=auth(a["access_token"]))
    assert resp.status_code == 400


def test_blocklist_fails_closed_when_redis_down(app, client, db):
    tokens = login(client, make_user(make_org()).email)
    app.extensions["redis"] = redis.Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    assert client.get("/api/v1/auth/me", headers=auth(tokens["access_token"])).status_code == 401


def test_inactive_org_cannot_login(client, db):
    org = make_org()
    user = make_user(org)
    db.session.get(Organization, org.id).is_active = False
    db.session.commit()
    resp = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert resp.status_code == 401


@pytest.mark.parametrize("email", ["UPPER@CASE.TEST"])
def test_login_email_case_insensitive(client, db, email):
    make_user(make_org(), email=email.lower())
    login(client, email)
