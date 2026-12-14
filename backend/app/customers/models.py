import uuid
from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import TenantMixin, enum, fk, value_kind_col
from app.common.types import JSONType, UTCDateTime
from app.extensions import db


class Customer(TenantMixin, db.Model):
    __tablename__ = "customers"
    external_ref: Mapped[str] = mapped_column(sa.String(128))
    marketing_consent: Mapped[bool] = mapped_column(default=False)
    consent_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    home_store_id: Mapped[uuid.UUID | None] = mapped_column(fk("stores"))
    attributes: Mapped[dict] = mapped_column(JSONType, default=dict)

    __table_args__ = (sa.UniqueConstraint("organization_id", "external_ref"),)


class Segment(TenantMixin, db.Model):
    __tablename__ = "segments"
    name: Mapped[str] = mapped_column(sa.String(200))
    method: Mapped[str] = mapped_column(enum("method", "rule", "rfm", "kmeans", "manual"))
    definition: Mapped[dict] = mapped_column(JSONType, default=dict)
    model_run_id: Mapped[uuid.UUID | None] = mapped_column(fk("model_runs", "SET NULL"))
    value_kind: Mapped[str] = value_kind_col("estimate")
    is_active: Mapped[bool] = mapped_column(default=True)

    __table_args__ = (sa.Index("ix_segments_org_active", "organization_id", "is_active"),)


class SegmentMembership(TenantMixin, db.Model):
    __tablename__ = "segment_memberships"
    segment_id: Mapped[uuid.UUID] = mapped_column(fk("segments", "CASCADE"))
    customer_id: Mapped[uuid.UUID] = mapped_column(fk("customers", "CASCADE"))
    score: Mapped[float | None]
    model_run_id: Mapped[uuid.UUID | None] = mapped_column(fk("model_runs", "SET NULL"))

    __table_args__ = (
        sa.UniqueConstraint("segment_id", "customer_id"),
        sa.Index("ix_segment_memberships_org_customer", "organization_id", "customer_id"),
    )


class SegmentStorePresence(TenantMixin, db.Model):
    __tablename__ = "segment_store_presence"
    segment_id: Mapped[uuid.UUID] = mapped_column(fk("segments", "CASCADE"))
    store_id: Mapped[uuid.UUID] = mapped_column(fk("stores"))
    customers: Mapped[int] = mapped_column(default=0)
    sales_share: Mapped[Decimal] = mapped_column(sa.Numeric(5, 4), default=Decimal("0"))
    model_run_id: Mapped[uuid.UUID | None] = mapped_column(fk("model_runs", "SET NULL"))
    value_kind: Mapped[str] = value_kind_col("estimate")

    __table_args__ = (
        sa.UniqueConstraint("segment_id", "store_id"),
        sa.Index("ix_segment_store_presence_org_store", "organization_id", "store_id"),
    )
