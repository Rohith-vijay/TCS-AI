import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import TenantMixin, enum, fk
from app.common.types import UTCDateTime
from app.extensions import db

ROLES = ("admin", "marketing", "inventory", "finance", "store", "analyst")


class User(TenantMixin, db.Model):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(sa.String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(sa.String(255))
    full_name: Mapped[str | None] = mapped_column(sa.String(200))
    role: Mapped[str] = mapped_column(enum("role", *ROLES))
    is_active: Mapped[bool] = mapped_column(default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    failed_login_count: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # pending invite: sha256 of the token (never the raw token) + expiry
    invite_token_hash: Mapped[str | None] = mapped_column(sa.String(64), unique=True)
    invite_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (sa.Index("ix_users_org_role", "organization_id", "role"),)


class UserStore(TenantMixin, db.Model):
    __tablename__ = "user_stores"
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users", "CASCADE"))
    store_id: Mapped[uuid.UUID] = mapped_column(fk("stores", "CASCADE"))

    __table_args__ = (
        sa.UniqueConstraint("user_id", "store_id"),
        sa.Index("ix_user_stores_org_store", "organization_id", "store_id"),
    )
