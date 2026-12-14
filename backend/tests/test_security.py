"""Phase 3: cookie refresh + CSRF, login rate limit, every route declares its roles."""
import pytest
from flask.views import MethodView

from app import create_app
from app.config import TestConfig

from .helpers import PASSWORD, auth, make_org, make_user, refresh_cookie


def _login(client, user):
    return client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})


def test_login_sets_httponly_refresh_cookie(client, db):
    user = make_user(make_org(), "marketing")
    resp = _login(client, user)
    body = resp.get_json()
    assert "refresh_token" not in body and body["csrf_token"]
    cookie = next(h for h in resp.headers.getlist("Set-Cookie") if h.startswith("refresh_token="))
    assert "HttpOnly" in cookie and "Path=/api/v1/auth" in cookie and "SameSite=Lax" in cookie
    assert "Max-Age=604800" in cookie  # 7 days


def test_cookie_refresh_requires_csrf_header(client, db):
    user = make_user(make_org(), "finance")
    csrf = _login(client, user).get_json()["csrf_token"]  # client keeps the cookie
    assert client.post("/api/v1/auth/refresh").status_code == 401  # cookie alone is not enough
    resp = client.post("/api/v1/auth/refresh", headers={"X-CSRF-TOKEN": csrf})
    assert resp.status_code == 200, resp.get_json()
    access = resp.get_json()["access_token"]
    assert resp.get_json()["csrf_token"] == csrf
    assert client.get("/api/v1/auth/me", headers=auth(access)).get_json()["role"] == "finance"


def test_logout_revokes_and_clears_cookie(client, db):
    user = make_user(make_org(), "analyst")
    login = _login(client, user)
    body, rt = login.get_json(), refresh_cookie(login)
    resp = client.post("/api/v1/auth/logout", headers={**auth(body["access_token"]), "X-CSRF-TOKEN": body["csrf_token"]})
    assert resp.status_code == 204
    assert any(h.startswith("refresh_token=;") for h in resp.headers.getlist("Set-Cookie"))
    assert client.post("/api/v1/auth/refresh", headers=auth(rt)).status_code == 401  # revoked
    assert client.get("/api/v1/auth/me", headers=auth(body["access_token"])).status_code == 401


def test_login_is_rate_limited():
    class Limited(TestConfig):
        RATELIMIT_ENABLED = True
        LOGIN_RATE_LIMIT = "3 per minute"

    import fakeredis

    app = create_app(Limited)
    app.extensions["redis"] = fakeredis.FakeRedis()
    with app.app_context():
        from app.extensions import db as _db

        _db.create_all()
        client = app.test_client()
        codes = [client.post("/api/v1/auth/login", json={"email": "x@example.com", "password": "nope"}).status_code
                 for _ in range(4)]
        assert codes == [401, 401, 401, 429]
        resp = client.post("/api/v1/auth/login", json={"email": "x@example.com", "password": "nope"})
        assert resp.get_json()["error"]["code"] == "too_many_requests"
        _db.session.remove()
        _db.drop_all()


PUBLIC = {"/health", "/api/v1/auth/register", "/api/v1/auth/login", "/api/v1/auth/accept-invite",
          "/api/v1/auth/refresh"}  # refresh: refresh token only


def _view_functions(app, rule):
    view = app.view_functions[rule.endpoint]
    if getattr(view, "_required_roles", None):  # MethodView with class-level decorators = [require_roles(...)]
        return [view]
    cls = getattr(view, "view_class", None)
    if cls and issubclass(cls, MethodView):
        return [getattr(cls, m.lower()) for m in rule.methods - {"HEAD", "OPTIONS"}]
    return [view]


def test_every_api_route_declares_roles(app):
    missing = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/v1") or rule.rule in PUBLIC:
            continue
        for fn in _view_functions(app, rule):
            if not getattr(fn, "_required_roles", None):
                missing.append(f"{sorted(rule.methods - {'HEAD', 'OPTIONS'})} {rule.rule}")
    assert not missing, "routes without @require_roles:\n" + "\n".join(missing)


@pytest.mark.parametrize("path", ["/api/v1/jobs"])
def test_new_lists_need_auth(client, db, path):
    assert client.get(path).status_code == 401
