import uuid
from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import TenantMixin, enum, fk, value_kind_col
from app.common.types import JSONType, Pct, UTCDateTime
from app.extensions import db


MODEL_KINDS = ("forecast", "segmentation", "basket", "recommendation", "uplift", "affinity", "store_graph")


class ModelRun(TenantMixin, db.Model):
    __tablename__ = "model_runs"
    kind: Mapped[str] = mapped_column(enum("kind", *MODEL_KINDS))
    status: Mapped[str] = mapped_column(enum("status", "queued", "running", "succeeded", "failed"),
                                        default="queued")
    params: Mapped[dict] = mapped_column(JSONType, default=dict)
    metrics: Mapped[dict | None] = mapped_column(JSONType)
    version: Mapped[str | None] = mapped_column(sa.String(32))  # algorithm version, e.g. "xgb-1"
    result: Mapped[dict | None] = mapped_column(JSONType)  # payloads: store graph, affinity rules, elasticities
    artifact_uri: Mapped[str | None] = mapped_column(sa.String(500))
    data_from: Mapped[date | None]
    data_to: Mapped[date | None]
    celery_task_id: Mapped[str | None] = mapped_column(sa.String(64))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (sa.Index("ix_model_runs_org_kind_created", "organization_id", "kind", "created_at"),)


class Forecast(TenantMixin, db.Model):
    __tablename__ = "forecasts"
    model_run_id: Mapped[uuid.UUID] = mapped_column(fk("model_runs", "CASCADE"))
    store_id: Mapped[uuid.UUID] = mapped_column(fk("stores"))
    product_id: Mapped[uuid.UUID] = mapped_column(fk("products"))
    day: Mapped[date]
    scenario: Mapped[str] = mapped_column(enum("scenario", "baseline", "promo"), default="baseline")
    discount_pct: Mapped[Decimal] = mapped_column(Pct, default=Decimal("0.00"))
    units_pred: Mapped[Decimal] = mapped_column(sa.Numeric(12, 3))
    units_lower: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 3))
    units_upper: Mapped[Decimal | None] = mapped_column(sa.Numeric(12, 3))
    method: Mapped[str | None] = mapped_column(sa.String(32))  # seasonal_naive | xgboost
    horizon_week: Mapped[int | None]  # 1..4; day = first day of that week
    value_kind: Mapped[str] = value_kind_col("forecast")

    __table_args__ = (
        sa.UniqueConstraint("model_run_id", "store_id", "product_id", "day", "scenario"),
        sa.Index("ix_forecasts_org_store_product_day", "organization_id", "store_id", "product_id", "day"),
    )
