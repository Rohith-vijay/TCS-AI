import uuid

import sqlalchemy as sa
from flask import abort

from app.common import audit
from app.common.db import commit_or_409
from app.common.pagination import paginate
from app.common.tenant import current_org_id, current_user_id, get_or_404, scoped
from app.common.types import utcnow
from app.extensions import db
from app.inventory.models import Inventory, StockMovement
from app.organizations.models import Store
from app.products.models import Product
from app.products.services import check_exists

_available = Inventory.on_hand - Inventory.reserved


def view(inv: Inventory, product: Product | None = None) -> dict:
    product = product or db.session.get(Product, inv.product_id)
    available = inv.on_hand - inv.reserved
    return {
        "id": inv.id, "store_id": inv.store_id, "product_id": inv.product_id,
        "sku": product.sku, "product_name": product.name,
        "on_hand": inv.on_hand, "reserved": inv.reserved, "available": available,
        "reorder_level": inv.reorder_level,
        "stock_status": "low" if available <= inv.reorder_level else "ok",
        "updated_at": inv.updated_at,
    }


def list_inventory(args: dict) -> dict:
    stmt = scoped(Inventory).join(Product, Product.id == Inventory.product_id).order_by(
        Product.sku, Inventory.store_id)
    for key in ("store_id", "product_id"):
        if key in args:
            stmt = stmt.where(getattr(Inventory, key) == args[key])
    if "category_id" in args:
        stmt = stmt.where(Product.category_id == args["category_id"])
    if (status := args.get("stock_status")) == "low":
        stmt = stmt.where(_available <= Inventory.reorder_level)
    elif status == "ok":
        stmt = stmt.where(_available > Inventory.reorder_level)
    if q := args.get("q"):
        stmt = stmt.where(sa.or_(Product.sku.icontains(q, autoescape=True),
                                 Product.name.icontains(q, autoescape=True)))
    page = paginate(stmt, args["page"], args["page_size"])
    products = {p.id: p for p in db.session.scalars(
        sa.select(Product).where(Product.id.in_({i.product_id for i in page["items"]})))}
    page["items"] = [view(i, products[i.product_id]) for i in page["items"]]
    return page


def get_inventory(inventory_id) -> dict:
    return view(get_or_404(Inventory, inventory_id))


def create_inventory(data: dict) -> dict:
    check_exists(Store, data["store_id"], "store_id")
    check_exists(Product, data["product_id"], "product_id")
    inv = Inventory(id=uuid.uuid4(), organization_id=current_org_id(), store_id=data["store_id"],
                    product_id=data["product_id"], on_hand=data["on_hand"], reorder_level=data["reorder_level"])
    db.session.add(inv)
    if inv.on_hand:
        db.session.add(_movement(inv, inv.on_hand, "adjustment", "Opening balance", ref_type="inventory.create"))
    audit.log("inventory.create", inv, after=inv)
    commit_or_409("Inventory for this store and product already exists.")
    return view(inv)


def update_inventory(inventory_id, data: dict) -> dict:
    inv = get_or_404(Inventory, inventory_id)
    before = audit.snapshot(inv)
    inv.reorder_level = data["reorder_level"]
    audit.log("inventory.update", inv, before=before, after=inv)
    db.session.commit()
    return view(inv)


def delete_inventory(inventory_id) -> None:
    inv = get_or_404(Inventory, inventory_id)
    if inv.on_hand or inv.reserved:
        abort(409, "Inventory still has stock or reservations; adjust to 0 first.")
    audit.log("inventory.delete", inv, before=inv)
    db.session.delete(inv)
    db.session.commit()


def _movement(inv: Inventory, delta: int, reason: str, note: str | None, **kw) -> StockMovement:
    return StockMovement(id=uuid.uuid4(), organization_id=inv.organization_id, store_id=inv.store_id,
                         product_id=inv.product_id, qty_delta=delta, reason=reason, note=note,
                         on_hand_after=inv.on_hand, occurred_at=utcnow(), actor_user_id=current_user_id(), **kw)


def write_movement(inv: Inventory, data: dict) -> StockMovement:
    mv = _movement(inv, data["qty_delta"], data["reason"], data.get("note"), ref_type="adjustment")
    db.session.add(mv)
    db.session.flush()
    return mv


def adjust(data: dict) -> dict:
    """Change on_hand and record a StockMovement in ONE transaction.

    The guarded UPDATE (on_hand + delta >= reserved) is atomic in the DB, so concurrent
    adjustments can't drive stock below zero or below what campaigns have reserved.
    Any failure before commit rolls back both writes.
    """
    inv = db.session.scalar(scoped(Inventory).where(Inventory.store_id == data["store_id"],
                                                    Inventory.product_id == data["product_id"]))
    if inv is None:
        abort(404, "No inventory record for this store and product.")
    before = audit.snapshot(inv)
    delta = data["qty_delta"]
    try:
        result = db.session.execute(
            sa.update(Inventory)
            .where(Inventory.id == inv.id, Inventory.on_hand + delta >= Inventory.reserved,
                   Inventory.on_hand + delta >= 0)
            .values(on_hand=Inventory.on_hand + delta, updated_at=utcnow())
            .execution_options(synchronize_session=False))
        if result.rowcount != 1:
            abort(409, "Insufficient stock: on_hand would drop below 0 or below reserved quantity.")
        db.session.refresh(inv)
        mv = write_movement(inv, data)
        audit.log("inventory.adjust", inv, before=before,
                  after={**audit.snapshot(inv), "qty_delta": delta, "reason": data["reason"]})
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return {"movement_id": mv.id, "inventory": view(inv)}
