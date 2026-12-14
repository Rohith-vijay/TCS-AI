import uuid
from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import TenantMixin, fk, value_kind_col
from app.common.types import Money, Pct, UTCDateTime
from app.extensions import db


class Sale(TenantMixin, db.Model):
    __tablename__ = "sales"
    store_id: Mapped[uuid.UUID] = mapped_column(fk("stores"))
    customer_id: Mapped[uuid.UUID | None] = mapped_column(fk("customers", "SET NULL"))
    external_txn_id: Mapped[str] = mapped_column(sa.String(128))
    sold_at: Mapped[datetime] = mapped_column(UTCDateTime)
    total_amount: Mapped[Decimal] = mapped_column(Money)
    discount_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    is_synthetic: Mapped[bool] = mapped_column(default=False)
    import_job_id: Mapped[uuid.UUID | None] = mapped_column(fk("import_jobs", "SET NULL"))

    __table_args__ = (
        sa.UniqueConstraint("organization_id", "store_id", "external_txn_id"),
        sa.Index("ix_sales_org_store_sold", "organization_id", "store_id", "sold_at"),
        sa.Index("ix_sales_org_customer", "organization_id", "customer_id"),
    )


class SaleItem(TenantMixin, db.Model):
    __tablename__ = "sale_items"
    sale_id: Mapped[uuid.UUID] = mapped_column(fk("sales", "CASCADE"), index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(fk("products"))
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Money)
    discount_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    line_total: Mapped[Decimal] = mapped_column(Money)

    __table_args__ = (sa.Index("ix_sale_items_org_product", "organization_id", "product_id"),)


class SalesDaily(TenantMixin, db.Model):
    """Aggregated daily sales per (store, product): the training/feature table."""
    __tablename__ = "sales_daily"
    store_id: Mapped[uuid.UUID] = mapped_column(fk("stores"))
    product_id: Mapped[uuid.UUID] = mapped_column(fk("products"))
    day: Mapped[date]
    units: Mapped[int] = mapped_column(default=0)
    revenue: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    is_promo: Mapped[bool] = mapped_column(default=False)
    discount_pct: Mapped[Decimal] = mapped_column(Pct, default=Decimal("0.00"))
    was_out_of_stock: Mapped[bool] = mapped_column(default=False)
    value_kind: Mapped[str] = value_kind_col("actual")

    # unique (org, store, product, day) doubles as the lookup index
    __table_args__ = (sa.UniqueConstraint("organization_id", "store_id", "product_id", "day"),)
