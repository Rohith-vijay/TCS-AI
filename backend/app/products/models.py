import uuid
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import TenantMixin, enum, fk
from app.common.types import Money
from app.extensions import db


class Category(TenantMixin, db.Model):
    __tablename__ = "categories"
    parent_id: Mapped[uuid.UUID | None] = mapped_column(fk("categories"))
    code: Mapped[str] = mapped_column(sa.String(50))
    name: Mapped[str] = mapped_column(sa.String(200))

    __table_args__ = (sa.UniqueConstraint("organization_id", "code"),)


class Product(TenantMixin, db.Model):
    __tablename__ = "products"
    sku: Mapped[str] = mapped_column(sa.String(64))
    name: Mapped[str] = mapped_column(sa.String(255))
    category_id: Mapped[uuid.UUID | None] = mapped_column(fk("categories"))
    # nullable: imports may lack prices; flagged by /data-quality and excluded from recommendations
    cost_price: Mapped[Decimal | None] = mapped_column(Money)
    selling_price: Mapped[Decimal | None] = mapped_column(Money)
    status: Mapped[str] = mapped_column(enum("status", "active", "inactive", "discontinued"), default="active")

    __table_args__ = (
        sa.UniqueConstraint("organization_id", "sku"),
        sa.Index("ix_products_org_category", "organization_id", "category_id"),
        sa.Index("ix_products_org_status", "organization_id", "status"),
        sa.CheckConstraint("cost_price >= 0 AND selling_price >= 0", name="prices_nonneg"),
    )
