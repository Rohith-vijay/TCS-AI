import uuid
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import TenantMixin, TimestampMixin, fk
from app.extensions import db


class Organization(TimestampMixin, db.Model):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(sa.String(200))
    slug: Mapped[str] = mapped_column(sa.String(80), unique=True)
    is_active: Mapped[bool] = mapped_column(default=True)


class Region(TenantMixin, db.Model):
    __tablename__ = "regions"
    code: Mapped[str] = mapped_column(sa.String(50))
    name: Mapped[str] = mapped_column(sa.String(200))

    __table_args__ = (sa.UniqueConstraint("organization_id", "code"),)


class Store(TenantMixin, db.Model):
    __tablename__ = "stores"
    __store_column__ = "id"  # tenant.scoped(): store users see only their own stores

    region_id: Mapped[uuid.UUID | None] = mapped_column(fk("regions"))
    code: Mapped[str] = mapped_column(sa.String(50))
    name: Mapped[str] = mapped_column(sa.String(200))
    lat: Mapped[Decimal | None] = mapped_column(sa.Numeric(9, 6))
    lng: Mapped[Decimal | None] = mapped_column(sa.Numeric(9, 6))
    timezone: Mapped[str] = mapped_column(sa.String(64), default="UTC")
    is_active: Mapped[bool] = mapped_column(default=True)

    __table_args__ = (
        sa.UniqueConstraint("organization_id", "code"),
        sa.Index("ix_stores_org_region", "organization_id", "region_id"),
    )
