import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import TenantMixin, enum, fk
from app.common.types import UTCDateTime, utcnow
from app.extensions import db


class Inventory(TenantMixin, db.Model):
    __tablename__ = "inventory"
    store_id: Mapped[uuid.UUID] = mapped_column(fk("stores"))
    product_id: Mapped[uuid.UUID] = mapped_column(fk("products"))
    on_hand: Mapped[int] = mapped_column(default=0)
    reserved: Mapped[int] = mapped_column(default=0)
    reorder_level: Mapped[int] = mapped_column(default=0)

    __table_args__ = (
        sa.UniqueConstraint("organization_id", "store_id", "product_id"),
        sa.CheckConstraint("on_hand >= 0 AND reserved >= 0 AND reorder_level >= 0", name="qty_nonneg"),
    )


class StockMovement(TenantMixin, db.Model):
    __tablename__ = "stock_movements"
    store_id: Mapped[uuid.UUID] = mapped_column(fk("stores"))
    product_id: Mapped[uuid.UUID] = mapped_column(fk("products"))
    qty_delta: Mapped[int]
    reason: Mapped[str] = mapped_column(
        enum("reason", "sale", "receipt", "adjustment", "transfer", "reserve", "release"))
    ref_type: Mapped[str | None] = mapped_column(sa.String(64))
    ref_id: Mapped[str | None] = mapped_column(sa.String(64))
    note: Mapped[str | None] = mapped_column(sa.String(500))
    on_hand_after: Mapped[int | None]
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(fk("users", "SET NULL"))

    __table_args__ = (
        sa.Index("ix_stock_movements_org_store_product_at",
                 "organization_id", "store_id", "product_id", "occurred_at"),
    )
