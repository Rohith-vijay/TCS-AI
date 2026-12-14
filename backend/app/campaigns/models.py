import uuid
from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import TenantMixin, enum, fk, value_kind_col
from app.common.types import JSONType, Money, Pct, UTCDateTime, utcnow
from app.extensions import db


REC_STATUSES = ("feasible", "flagged", "rejected")
CAMPAIGN_STATUSES = ("draft", "submitted", "in_review", "approved", "rejected", "scheduled", "active", "paused",
                     "completed", "cancelled")
OBJECTIVES = ("clear_excess", "grow_revenue", "protect_margin")
APPROVAL_STAGES = ("marketing", "inventory", "finance", "operations")  # operations = admin override


class PolicyConfig(TenantMixin, db.Model):
    """Versioned: never updated in place. A change inserts version+1 and moves is_current."""
    __tablename__ = "policy_configs"
    scope: Mapped[str] = mapped_column(enum("scope", "org", "category", "product"))
    category_id: Mapped[uuid.UUID | None] = mapped_column(fk("categories"))
    product_id: Mapped[uuid.UUID | None] = mapped_column(fk("products"))
    scope_key: Mapped[str] = mapped_column(sa.String(64))  # "org" | "category:<id>" | "product:<id>"
    version: Mapped[int] = mapped_column(default=1)
    is_current: Mapped[bool] = mapped_column(default=True)
    min_margin_pct: Mapped[Decimal] = mapped_column(Pct)
    max_discount_pct: Mapped[Decimal] = mapped_column(Pct)
    safety_buffer_pct: Mapped[Decimal] = mapped_column(Pct)
    finance_review_discount_pct: Mapped[Decimal] = mapped_column(Pct)
    finance_review_budget: Mapped[Decimal] = mapped_column(Money)
    created_by: Mapped[uuid.UUID | None] = mapped_column(fk("users", "SET NULL"))

    __table_args__ = (
        sa.UniqueConstraint("organization_id", "scope_key", "version"),
        sa.Index("ix_policy_configs_org_scope_current", "organization_id", "scope_key", "is_current"),
        sa.CheckConstraint(
            "(scope = 'org' AND category_id IS NULL AND product_id IS NULL)"
            " OR (scope = 'category' AND category_id IS NOT NULL AND product_id IS NULL)"
            " OR (scope = 'product' AND product_id IS NOT NULL AND category_id IS NULL)",
            name="scope_target",
        ),
    )


class Recommendation(TenantMixin, db.Model):
    __tablename__ = "recommendations"
    product_id: Mapped[uuid.UUID] = mapped_column(fk("products"))
    store_id: Mapped[uuid.UUID] = mapped_column(fk("stores"))
    segment_id: Mapped[uuid.UUID | None] = mapped_column(fk("segments", "SET NULL"))
    discount_pct: Mapped[Decimal] = mapped_column(Pct)
    start_date: Mapped[date]
    end_date: Mapped[date]
    expected_units: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 3))
    expected_revenue: Mapped[Decimal | None] = mapped_column(Money)
    expected_margin: Mapped[Decimal | None] = mapped_column(Money)
    score: Mapped[float | None]
    value_kind: Mapped[str] = value_kind_col("estimate")
    # feasibility of the chosen discount step: feasible | flagged (soft issues) | rejected (hard rule broken)
    status: Mapped[str] = mapped_column(enum("status", *REC_STATUSES), default="feasible")
    objective: Mapped[str | None] = mapped_column(sa.String(32))
    selected: Mapped[bool] = mapped_column(default=False)  # chosen by the optimizer within budget
    rank: Mapped[int | None]
    reasons: Mapped[list] = mapped_column(JSONType, default=list)  # reason codes
    explanation: Mapped[str | None] = mapped_column(sa.Text)
    input_snapshot: Mapped[dict] = mapped_column(JSONType, default=dict)
    policy_version: Mapped[int]
    model_run_id: Mapped[uuid.UUID | None] = mapped_column(fk("model_runs", "SET NULL"))

    __table_args__ = (
        sa.Index("ix_recommendations_org_store_product_start",
                 "organization_id", "store_id", "product_id", "start_date"),
        sa.Index("ix_recommendations_org_status", "organization_id", "status"),
    )


class Campaign(TenantMixin, db.Model):
    __tablename__ = "campaigns"
    name: Mapped[str] = mapped_column(sa.String(200))
    status: Mapped[str] = mapped_column(
        enum("status", *CAMPAIGN_STATUSES), default="draft")
    objective: Mapped[str | None] = mapped_column(sa.String(32))
    start_date: Mapped[date]
    end_date: Mapped[date]
    budget: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    needs_finance_review: Mapped[bool] = mapped_column(default=False)
    control_group: Mapped[dict] = mapped_column(JSONType, default=dict)
    required_reviews: Mapped[list] = mapped_column(JSONType, default=list, server_default="[]")  # ["inventory", "finance"]
    segment_id: Mapped[uuid.UUID | None] = mapped_column(fk("segments", "SET NULL"))
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by: Mapped[uuid.UUID | None] = mapped_column(fk("users", "SET NULL"))

    __table_args__ = (
        sa.Index("ix_campaigns_org_status", "organization_id", "status"),
        sa.Index("ix_campaigns_org_start", "organization_id", "start_date"),
        sa.CheckConstraint("end_date >= start_date", name="dates_ordered"),
    )


class CampaignItem(TenantMixin, db.Model):
    __tablename__ = "campaign_items"
    campaign_id: Mapped[uuid.UUID] = mapped_column(fk("campaigns", "CASCADE"))
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(fk("recommendations", "SET NULL"))
    product_id: Mapped[uuid.UUID] = mapped_column(fk("products"))
    store_id: Mapped[uuid.UUID] = mapped_column(fk("stores"))
    segment_id: Mapped[uuid.UUID | None] = mapped_column(fk("segments", "SET NULL"))
    discount_pct: Mapped[Decimal] = mapped_column(Pct)
    reserved_qty: Mapped[int] = mapped_column(default=0)
    expected_units: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 3))
    expected_revenue: Mapped[Decimal | None] = mapped_column(Money)
    expected_margin: Mapped[Decimal | None] = mapped_column(Money)
    value_kind: Mapped[str] = value_kind_col("estimate")

    __table_args__ = (
        sa.UniqueConstraint("campaign_id", "product_id", "store_id", "segment_id"),
        sa.Index("ix_campaign_items_org_store_product", "organization_id", "store_id", "product_id"),
    )


class CampaignApproval(TenantMixin, db.Model):
    __tablename__ = "campaign_approvals"
    campaign_id: Mapped[uuid.UUID] = mapped_column(fk("campaigns", "CASCADE"), index=True)
    approver_user_id: Mapped[uuid.UUID | None] = mapped_column(fk("users", "SET NULL"))
    stage: Mapped[str] = mapped_column(enum("stage", *APPROVAL_STAGES))
    decision: Mapped[str] = mapped_column(enum("decision", "approved", "rejected", "changes_requested"))
    comment: Mapped[str | None] = mapped_column(sa.Text)
    decided_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
