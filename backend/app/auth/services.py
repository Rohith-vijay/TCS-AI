import logging
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from flask import abort, current_app, jsonify
from flask_jwt_extended import JWTManager, create_access_token, create_refresh_token, decode_token
from sqlalchemy.exc import IntegrityError

from app.auth.models import User, UserStore
from app.common import audit
from app.common.types import utcnow
from app.extensions import db
from app.organizations.models import Organization

log = logging.getLogger(__name__)
INVALID_LOGIN = "Invalid email or password."


# ---------- passwords ----------

def _hasher() -> PasswordHasher:
    ph = current_app.extensions.get("argon2")
    if ph is None:
        ph = current_app.extensions["argon2"] = PasswordHasher(**current_app.config["ARGON2_PARAMS"])
    return ph


def hash_password(password: str) -> str:
    return _hasher().hash(password)


def verify_password(user: User, password: str) -> bool:
    ph = _hasher()
    try:
        ph.verify(user.password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
    if ph.check_needs_rehash(user.password_hash):
        user.password_hash = ph.hash(password)
    return True


def _burn_time(password: str) -> None:
    """Equalise timing for unknown emails so they can't be enumerated."""
    _hasher().hash(password)


# ---------- tokens ----------

def build_claims(user: User) -> dict:
    store_ids = db.session.scalars(
        sa.select(UserStore.store_id).where(UserStore.user_id == user.id,
                                            UserStore.organization_id == user.organization_id)
    ).all()
    return {"user_id": str(user.id), "org_id": str(user.organization_id), "role": user.role,
            "store_ids": sorted(str(s) for s in store_ids)}


def issue_tokens(user: User) -> dict:
    claims = build_claims(user)
    return {
        "access_token": create_access_token(identity=str(user.id), additional_claims=claims),
        "refresh_token": create_refresh_token(identity=str(user.id), additional_claims=claims),
        "token_type": "Bearer",
        "expires_in": int(current_app.config["JWT_ACCESS_TOKEN_EXPIRES"].total_seconds()),
    }


def token_response(tokens: dict, status: int = 200):
    """Body: access token (+ CSRF token for cookie calls). The refresh token goes only into the httpOnly cookie."""
    from flask import jsonify
    from flask_jwt_extended import get_csrf_token, set_refresh_cookies

    refresh_token = tokens.get("refresh_token")
    body = {k: v for k, v in tokens.items() if k != "refresh_token"}
    if refresh_token:
        body["csrf_token"] = get_csrf_token(refresh_token)
    resp = jsonify(body)
    resp.status_code = status
    if refresh_token:
        set_refresh_cookies(resp, refresh_token,
                            max_age=int(current_app.config["JWT_REFRESH_TOKEN_EXPIRES"].total_seconds()))
    return resp


def _blocklist_key(jti: str) -> str:
    return f"jwt:blocklist:{jti}"


def revoke(payload: dict) -> None:
    ttl = max(int(payload["exp"] - datetime.now(timezone.utc).timestamp()), 1)
    current_app.extensions["redis"].set(_blocklist_key(payload["jti"]), "1", ex=ttl)


def is_revoked(payload: dict) -> bool:
    try:
        return bool(current_app.extensions["redis"].exists(_blocklist_key(payload["jti"])))
    except Exception:
        log.exception("jwt_blocklist_unavailable")
        return True  # fail closed: cannot prove the token is not revoked


def register_jwt_callbacks(jwt: JWTManager) -> None:
    def err(status, code, message):
        return jsonify({"error": {"code": code, "message": message}}), status

    jwt.token_in_blocklist_loader(lambda _h, payload: is_revoked(payload))
    jwt.unauthorized_loader(lambda msg: err(401, "unauthorized", "Authentication required."))
    jwt.invalid_token_loader(lambda msg: err(401, "invalid_token", msg))
    jwt.expired_token_loader(lambda _h, _p: err(401, "token_expired", "Token has expired."))
    jwt.revoked_token_loader(lambda _h, _p: err(401, "token_revoked", "Token has been revoked."))


# ---------- use cases ----------

def _unique_slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "org"
    slug = base
    while db.session.scalar(sa.select(Organization.id).where(Organization.slug == slug)):
        slug = f"{base}-{secrets.token_hex(3)}"
    return slug


def register(data: dict) -> dict:
    email = data["email"].strip().lower()
    if db.session.scalar(sa.select(User.id).where(User.email == email)):
        abort(409, "An account with this email already exists.")

    org = Organization(id=uuid.uuid4(), name=data["organization_name"].strip(),
                       slug=_unique_slug(data["organization_name"]))
    user = User(id=uuid.uuid4(), organization_id=org.id, email=email,
                password_hash=hash_password(data["password"]), full_name=data.get("full_name"),
                role="admin", last_login_at=utcnow())
    db.session.add(org)
    db.session.flush()  # no ORM relationships, so flush parent before child for FK order
    db.session.add(user)
    db.session.flush()
    audit.log("organization.create", org, after=org, actor_id=user.id)
    audit.log("user.create", user, after=user, actor_id=user.id)
    try:
        db.session.commit()
    except IntegrityError:  # concurrent registration with the same email
        db.session.rollback()
        abort(409, "An account with this email already exists.")
    return issue_tokens(user)


def login(email: str, password: str) -> dict:
    cfg = current_app.config
    now = utcnow()
    user = db.session.scalar(sa.select(User).where(User.email == email.strip().lower()))
    if user is None:
        _burn_time(password)
        abort(401, INVALID_LOGIN)

    if user.locked_until and user.locked_until > now:
        audit.log("auth.login_blocked", user, actor_id=user.id)
        db.session.commit()
        abort(423, "Account is temporarily locked after too many failed logins. Try again later.")

    if not verify_password(user, password):
        user.failed_login_count = (user.failed_login_count or 0) + 1
        if user.failed_login_count >= cfg["LOGIN_MAX_FAILURES"]:
            user.locked_until = now + timedelta(minutes=cfg["LOGIN_LOCK_MINUTES"])
            user.failed_login_count = 0
            audit.log("auth.lockout", user, actor_id=user.id)
            db.session.commit()
            abort(423, "Account is temporarily locked after too many failed logins. Try again later.")
        audit.log("auth.login_failed", user, actor_id=user.id)
        db.session.commit()
        abort(401, INVALID_LOGIN)

    org = db.session.get(Organization, user.organization_id)
    if not user.is_active or not org.is_active:
        db.session.commit()
        abort(401, INVALID_LOGIN)

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    audit.log("auth.login", user, actor_id=user.id)
    db.session.commit()
    return issue_tokens(user)


def accept_invite(data: dict) -> dict:
    from app.organizations.services import hash_invite_token

    user = db.session.scalar(sa.select(User).where(User.invite_token_hash == hash_invite_token(data["token"])))
    if user is None or user.invite_expires_at is None or user.invite_expires_at <= utcnow():
        abort(400, "Invite is invalid or has expired.")
    org = db.session.get(Organization, user.organization_id)
    if not org.is_active:
        abort(400, "Invite is invalid or has expired.")
    user.password_hash = hash_password(data["password"])
    if data.get("full_name"):
        user.full_name = data["full_name"]
    user.is_active = True
    user.invite_token_hash = None
    user.invite_expires_at = None
    user.last_login_at = utcnow()
    audit.log("user.invite_accepted", user, actor_id=user.id)
    db.session.commit()
    return issue_tokens(user)


def _active_user(user_id: uuid.UUID, org_id: uuid.UUID) -> User:
    user = db.session.scalar(sa.select(User).where(User.id == user_id, User.organization_id == org_id))
    if user is None or not user.is_active or (user.locked_until and user.locked_until > utcnow()):
        abort(401, "Authentication required.")
    org = db.session.get(Organization, org_id)
    if not org.is_active:
        abort(401, "Authentication required.")
    return user


def refresh(claims: dict) -> dict:
    """New access token with claims re-read from the DB (role / store changes apply)."""
    user = _active_user(uuid.UUID(claims["user_id"]), uuid.UUID(claims["org_id"]))
    return {
        "access_token": create_access_token(identity=str(user.id), additional_claims=build_claims(user)),
        "token_type": "Bearer",
        "expires_in": int(current_app.config["JWT_ACCESS_TOKEN_EXPIRES"].total_seconds()),
        "csrf_token": claims.get("csrf"),
    }


def logout(access_claims: dict, refresh_token: str | None) -> None:
    revoke(access_claims)
    if refresh_token:
        try:
            payload = decode_token(refresh_token, allow_expired=True)
        except Exception:
            abort(400, "Invalid refresh token.")
        if payload.get("type") != "refresh" or payload.get("sub") != access_claims["sub"]:
            abort(400, "Invalid refresh token.")
        revoke(payload)
    audit.log("auth.logout", entity_type="users", entity_id=access_claims["user_id"])
    db.session.commit()


def me(claims: dict) -> dict:
    user = _active_user(uuid.UUID(claims["user_id"]), uuid.UUID(claims["org_id"]))
    org = db.session.get(Organization, user.organization_id)
    return {
        "id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role,
        "organization_id": org.id, "organization_name": org.name,
        "store_ids": build_claims(user)["store_ids"], "last_login_at": user.last_login_at,
    }
