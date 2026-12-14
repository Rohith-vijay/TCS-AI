import uuid

import sqlalchemy as sa
from flask import abort

from app.common import audit
from app.common.db import commit_or_409
from app.common.pagination import paginate
from app.common.tenant import current_org_id, get_or_404, scoped
from app.extensions import db
from app.products.models import Category, Product


def _apply(obj, data):
    for k, v in data.items():
        setattr(obj, k, v)


def check_exists(model, obj_id, field: str) -> None:
    """422 if a referenced id is not in the caller's org (or store scope)."""
    if obj_id is not None and db.session.scalar(
            scoped(model).where(model.id == obj_id).with_only_columns(model.id)) is None:
        abort(422, f"{field} does not exist in this organization.")


# ---------- categories ----------

def list_categories(args: dict) -> dict:
    stmt = scoped(Category).order_by(Category.code)
    if "parent_id" in args:
        stmt = stmt.where(Category.parent_id == args["parent_id"])
    if q := args.get("q"):
        stmt = stmt.where(sa.or_(Category.code.icontains(q, autoescape=True),
                                 Category.name.icontains(q, autoescape=True)))
    return paginate(stmt, args["page"], args["page_size"])


def _check_parent(category_id, parent_id) -> None:
    if parent_id is None:
        return
    check_exists(Category, parent_id, "parent_id")
    node, seen = parent_id, set()
    while node is not None and node not in seen:  # walk up: parent must not be self or a descendant
        if node == category_id:
            abort(422, "parent_id would create a cycle.")
        seen.add(node)
        node = db.session.scalar(sa.select(Category.parent_id).where(Category.id == node))


def create_category(data: dict) -> Category:
    cat_id = uuid.uuid4()
    _check_parent(cat_id, data.get("parent_id"))
    cat = Category(id=cat_id, organization_id=current_org_id(), **data)
    db.session.add(cat)
    audit.log("category.create", cat, after=cat)
    commit_or_409("A category with this code already exists.")
    return cat


def update_category(category_id, data: dict) -> Category:
    cat = get_or_404(Category, category_id)
    if "parent_id" in data:
        _check_parent(cat.id, data["parent_id"])
    before = audit.snapshot(cat)
    _apply(cat, data)
    audit.log("category.update", cat, before=before, after=cat)
    commit_or_409("A category with this code already exists.")
    return cat


def delete_category(category_id) -> None:
    cat = get_or_404(Category, category_id)
    audit.log("category.delete", cat, before=cat)
    db.session.delete(cat)
    commit_or_409("Category has sub-categories, products or policies; reassign them first.")


# ---------- products ----------

def list_products(args: dict) -> dict:
    stmt = scoped(Product).order_by(Product.sku)
    if "category_id" in args:
        stmt = stmt.where(Product.category_id == args["category_id"])
    if "status" in args:
        stmt = stmt.where(Product.status == args["status"])
    if q := args.get("q"):
        stmt = stmt.where(sa.or_(Product.sku.icontains(q, autoescape=True),
                                 Product.name.icontains(q, autoescape=True)))
    return paginate(stmt, args["page"], args["page_size"])


def create_product(data: dict) -> Product:
    check_exists(Category, data.get("category_id"), "category_id")
    product = Product(id=uuid.uuid4(), organization_id=current_org_id(), **data)
    db.session.add(product)
    audit.log("product.create", product, after=product)
    commit_or_409("A product with this SKU already exists.")
    return product


def update_product(product_id, data: dict) -> Product:
    product = get_or_404(Product, product_id)
    if "category_id" in data:
        check_exists(Category, data["category_id"], "category_id")
    before = audit.snapshot(product)
    _apply(product, data)
    audit.log("product.update", product, before=before, after=product)
    commit_or_409("A product with this SKU already exists.")
    return product


def delete_product(product_id) -> None:
    product = get_or_404(Product, product_id)
    audit.log("product.delete", product, before=product)
    db.session.delete(product)
    commit_or_409("Product has inventory, sales or campaigns; set status=discontinued instead.")
