"""Tenant scoping. organization_id and store access come ONLY from the verified JWT."""
import uuid

import sqlalchemy as sa
from flask import abort
from flask_jwt_extended import get_jwt

from app.extensions import db


def _claims() -> dict:
    claims = get_jwt()  # raises RuntimeError if the route did not verify a JWT
    if not claims or "org_id" not in claims:
        abort(401, "Authentication required.")
    return claims


def current_org_id() -> uuid.UUID:
    return uuid.UUID(_claims()["org_id"])


def current_user_id() -> uuid.UUID:
    return uuid.UUID(_claims()["user_id"])


def current_role() -> str:
    return _claims()["role"]


def current_store_ids() -> list[uuid.UUID]:
    return [uuid.UUID(s) for s in _claims().get("store_ids", [])]


def scoped(model) -> sa.Select:
    """SELECT model filtered to the caller's org; store users also limited to assigned stores.

    A model's store column is `store_id` unless it sets `__store_column__` (Store uses "id").
    Models without a store column are org-wide (e.g. products).
    """
    stmt = sa.select(model).where(model.organization_id == current_org_id())
    if current_role() == "store":
        col = getattr(model, getattr(model, "__store_column__", "store_id"), None)
        if col is not None:
            stmt = stmt.where(col.in_(current_store_ids()))
    return stmt


def get_or_404(model, obj_id):
    """Fetch one row by id within the caller's scope. Other tenants' rows are 404, never 403."""
    try:
        obj_id = obj_id if isinstance(obj_id, uuid.UUID) else uuid.UUID(str(obj_id))
    except ValueError:
        abort(404)
    obj = db.session.scalars(scoped(model).where(model.id == obj_id)).first()
    if obj is None:
        abort(404)
    return obj
