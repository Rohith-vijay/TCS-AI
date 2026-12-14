"""Audit trail: log(action, entity, before, after). Adds to the session; the caller commits."""
import uuid
from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from flask import g, has_request_context, request
from flask_jwt_extended import get_jwt, verify_jwt_in_request

from app.common.models import AuditLog
from app.extensions import db

SENSITIVE = {"password_hash"}


def _json_safe(v):
    if isinstance(v, (uuid.UUID, Decimal)):
        return str(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def snapshot(obj, exclude: set[str] = frozenset()) -> dict | None:
    """Column values of a model instance as a JSON-safe dict (sensitive columns dropped)."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items() if k not in SENSITIVE}
    skip = SENSITIVE | set(exclude)
    return {c.key: _json_safe(getattr(obj, c.key)) for c in sa.inspect(obj).mapper.column_attrs
            if c.key not in skip}


def _claims() -> dict:
    if not has_request_context():
        return {}
    try:
        return get_jwt() or {}  # already verified by the route
    except RuntimeError:
        pass
    try:
        verify_jwt_in_request(optional=True)
        return get_jwt() or {}
    except Exception:
        return {}


def log(action: str, entity=None, before=None, after=None, *, entity_type: str | None = None,
        entity_id=None, org_id=None, actor_id=None) -> AuditLog:
    claims = _claims()
    if entity is not None:
        if getattr(entity, "id", None) is None:
            db.session.flush()
        entity_type = entity_type or entity.__tablename__
        entity_id = entity_id or entity.id
        if org_id is None:
            org_id = getattr(entity, "organization_id", None)
            if org_id is None and entity.__tablename__ == "organizations":
                org_id = entity.id
    org_id = org_id or (claims.get("org_id") and uuid.UUID(claims["org_id"]))
    actor_id = actor_id or (claims.get("user_id") and uuid.UUID(claims["user_id"]))
    if org_id is None:
        raise ValueError("audit.log needs an organization (entity, org_id or JWT)")

    row = AuditLog(
        organization_id=org_id,
        actor_user_id=actor_id or None,
        action=action,
        entity_type=entity_type or "unknown",
        entity_id=str(entity_id) if entity_id is not None else None,
        before=snapshot(before),
        after=snapshot(after),
        request_id=g.get("request_id") if has_request_context() else None,
        ip=request.remote_addr if has_request_context() else None,
    )
    db.session.add(row)
    return row
