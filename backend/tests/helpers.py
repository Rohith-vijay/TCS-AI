"""Shared test helpers. Every module's tests must call assert_tenant_isolated on its id-based routes."""
import uuid

from app.auth.models import User, UserStore
from app.auth.services import hash_password
from app.extensions import db
from app.organizations.models import Organization

PASSWORD = "correct-horse-battery-staple"


def make_org(name: str = "Org") -> Organization:
    org = Organization(name=name, slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}")
    db.session.add(org)
    db.session.flush()
    return org


def make_user(org: Organization, role: str = "admin", email: str | None = None,
              password: str = PASSWORD, store_ids=()) -> User:
    user = User(organization_id=org.id, email=email or f"{role}-{uuid.uuid4().hex[:8]}@test.example",
                password_hash=hash_password(password), role=role)
    db.session.add(user)
    db.session.flush()
    for sid in store_ids:
        db.session.add(UserStore(organization_id=org.id, user_id=user.id, store_id=uuid.UUID(str(sid))))
    db.session.commit()
    return user


def refresh_cookie(resp) -> str | None:
    """The refresh token is only in the httpOnly Set-Cookie header, never in the body."""
    for header in resp.headers.getlist("Set-Cookie"):
        if header.startswith("refresh_token="):
            return header.split(";", 1)[0].split("=", 1)[1]
    return None


def login(client, email: str, password: str = PASSWORD) -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert "refresh_token" not in body
    return {**body, "refresh_token": refresh_cookie(resp)}  # tests may still use it as a Bearer header


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def token_for(client, user: User) -> str:
    return login(client, user.email)["access_token"]


def assert_tenant_isolated(client, method: str, url: str, json=None) -> None:
    """An admin of a different organization must get 404 (not 403/200) for org A's resource."""
    other = make_user(make_org("Intruder"), role="admin")
    resp = client.open(url, method=method.upper(), json=json, headers=auth(token_for(client, other)))
    assert resp.status_code == 404, (
        f"{method} {url}: cross-tenant request returned {resp.status_code}, expected 404: {resp.get_json()}")
    assert resp.get_json()["error"]["code"] == "not_found"
