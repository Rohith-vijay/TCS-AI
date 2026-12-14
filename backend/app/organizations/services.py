import hashlib
import logging
import secrets
import uuid
from datetime import timedelta
from decimal import Decimal

import sqlalchemy as sa
from flask import abort, current_app

from app.auth.models import User, UserStore
from app.common import audit
from app.common.db import commit_or_409
from app.common.pagination import paginate
from app.common.tenant import current_org_id, get_or_404, scoped
from app.common.types import utcnow
from app.extensions import db
from app.organizations.models import Organization, Region, Store

log = logging.getLogger(__name__)


def _apply(obj, data: dict) -> None:
    for k, v in data.items():
        setattr(obj, k, v)


# ---------- organization ----------

def get_my_org() -> Organization:
    org = db.session.get(Organization, current_org_id())
    if org is None:
        abort(404)
    return org


def update_my_org(data: dict) -> Organization:
    org = get_my_org()
    before = audit.snapshot(org)
    _apply(org, data)
    audit.log("organization.update", org, before=before, after=org)
    db.session.commit()
    return org


# ---------- regions ----------

def list_regions(page: int, page_size: int) -> dict:
    return paginate(scoped(Region).order_by(Region.code), page, page_size)


def create_region(data: dict) -> Region:
    region = Region(id=uuid.uuid4(), organization_id=current_org_id(), **data)
    db.session.add(region)
    audit.log("region.create", region, after=region)
    commit_or_409("A region with this code already exists.")
    return region


def update_region(region_id, data: dict) -> Region:
    region = get_or_404(Region, region_id)
    before = audit.snapshot(region)
    _apply(region, data)
    audit.log("region.update", region, before=before, after=region)
    commit_or_409("A region with this code already exists.")
    return region


def delete_region(region_id) -> None:
    region = get_or_404(Region, region_id)
    audit.log("region.delete", region, before=region)
    db.session.delete(region)
    commit_or_409("Region still has stores; move or delete them first.")


# ---------- stores ----------

def _check_region(region_id) -> None:
    if region_id is not None and db.session.scalar(
            scoped(Region).where(Region.id == region_id).with_only_columns(Region.id)) is None:
        abort(422, "region_id does not exist in this organization.")


def _coords(data: dict) -> dict:
    for k in ("lat", "lng"):
        if data.get(k) is not None:
            data[k] = Decimal(str(round(data[k], 6)))
    return data


def list_stores(args: dict) -> dict:
    stmt = scoped(Store).order_by(Store.code)
    if "region_id" in args:
        stmt = stmt.where(Store.region_id == args["region_id"])
    if "is_active" in args:
        stmt = stmt.where(Store.is_active == args["is_active"])
    return paginate(stmt, args["page"], args["page_size"])


def create_store(data: dict) -> Store:
    _check_region(data.get("region_id"))
    store = Store(id=uuid.uuid4(), organization_id=current_org_id(), **_coords(data))
    db.session.add(store)
    audit.log("store.create", store, after=store)
    commit_or_409("A store with this code already exists.")
    return store


def update_store(store_id, data: dict) -> Store:
    store = get_or_404(Store, store_id)
    if "region_id" in data:
        _check_region(data["region_id"])
    before = audit.snapshot(store)
    _apply(store, _coords(data))
    audit.log("store.update", store, before=before, after=store)
    commit_or_409("A store with this code already exists.")
    return store


def delete_store(store_id) -> None:
    store = get_or_404(Store, store_id)
    audit.log("store.delete", store, before=store)
    db.session.execute(sa.delete(UserStore).where(UserStore.store_id == store.id))
    db.session.delete(store)
    commit_or_409("Store has inventory, sales or other data; deactivate it instead (is_active=false).")


# ---------- users ----------

def _store_ids(user: User) -> list[uuid.UUID]:
    return sorted(db.session.scalars(sa.select(UserStore.store_id).where(UserStore.user_id == user.id)))


def user_view(user: User) -> dict:
    status = "invited" if user.invite_token_hash else ("active" if user.is_active else "inactive")
    return {**{c: getattr(user, c) for c in ("id", "email", "full_name", "role", "is_active", "last_login_at",
                                             "invite_expires_at", "created_at")},
            "status": status, "store_ids": _store_ids(user)}


def _audit_user(user: User) -> dict:
    snap = audit.snapshot(user, exclude={"invite_token_hash", "failed_login_count", "locked_until"})
    snap["store_ids"] = [str(s) for s in _store_ids(user)]
    return snap


def _validate_stores(store_ids: list) -> list[uuid.UUID]:
    ids = set(store_ids)
    found = set(db.session.scalars(scoped(Store).where(Store.id.in_(ids)).with_only_columns(Store.id)))
    if found != ids:
        abort(422, "One or more store_ids do not exist in this organization.")
    return sorted(ids)


def _set_stores(user: User, store_ids: list[uuid.UUID]) -> None:
    db.session.execute(sa.delete(UserStore).where(UserStore.user_id == user.id))
    db.session.add_all(UserStore(organization_id=user.organization_id, user_id=user.id, store_id=s)
                       for s in store_ids)
    db.session.flush()


def hash_invite_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def invite_user(data: dict) -> dict:
    email = data["email"].strip().lower()
    if db.session.scalar(sa.select(User.id).where(User.email == email)):
        abort(409, "An account with this email already exists.")
    store_ids = _validate_stores(data["store_ids"])
    token = secrets.token_urlsafe(32)
    user = User(id=uuid.uuid4(), organization_id=current_org_id(), email=email, full_name=data["full_name"],
                role=data["role"], is_active=False,
                password_hash="!invited",  # not an argon2 hash: password login impossible until accepted
                invite_token_hash=hash_invite_token(token),
                invite_expires_at=utcnow() + timedelta(hours=current_app.config["INVITE_EXPIRES_HOURS"]))
    db.session.add(user)
    db.session.flush()
    _set_stores(user, store_ids)
    audit.log("user.invite", user, after=_audit_user(user))
    commit_or_409("An account with this email already exists.")

    # No email yet: the link is logged (decision P4). Remove when an email provider is added.
    url = f"{current_app.config['FRONTEND_URL']}/accept-invite?token={token}"
    log.info("user_invite_link", extra={"extra_fields": {"user_id": str(user.id), "email": email,
                                                         "invite_url": url}})
    return user_view(user)


def _active_admins_besides(user: User) -> int:
    return db.session.scalar(
        sa.select(sa.func.count()).select_from(User).where(
            User.organization_id == user.organization_id, User.role == "admin", User.is_active.is_(True),
            User.id != user.id))


def update_user(user_id, data: dict) -> dict:
    user = get_or_404(User, user_id)
    before = _audit_user(user)

    new_role = data.get("role", user.role)
    new_active = data.get("is_active", user.is_active)
    if user.role == "admin" and user.is_active and (new_role != "admin" or not new_active) \
            and _active_admins_besides(user) == 0:
        abort(409, "Cannot remove the last active admin of the organization.")

    target_stores = _validate_stores(data["store_ids"]) if "store_ids" in data else _store_ids(user)
    if new_role == "store" and not target_stores:
        abort(422, "Store users need at least one store.")

    if "store_ids" in data:
        _set_stores(user, target_stores)
    user.role = new_role
    if user.invite_token_hash is None:  # invited users become active only by accepting
        user.is_active = new_active
    elif "is_active" in data and not new_active:
        user.invite_token_hash = None  # deactivating a pending invite revokes it
        user.invite_expires_at = None
        user.is_active = False

    audit.log("user.update", user, before=before, after=_audit_user(user))
    db.session.commit()
    return user_view(user)


def list_users(args: dict) -> dict:
    stmt = scoped(User).order_by(User.email)
    if role := args.get("role"):
        stmt = stmt.where(User.role == role)
    if q := args.get("q"):
        stmt = stmt.where(sa.or_(User.email.icontains(q, autoescape=True), User.full_name.icontains(q, autoescape=True)))
    page = paginate(stmt, args["page"], args["page_size"])
    page["items"] = [user_view(u) for u in page["items"]]
    return page
