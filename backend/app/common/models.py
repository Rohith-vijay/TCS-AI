import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.common.types import JSONType, UTCDateTime, utcnow
from app.extensions import db

VALUE_KINDS = ("actual", "forecast", "estimate", "synthetic")


def enum(name: str, *values: str) -> sa.Enum:
    """Portable enum: VARCHAR + CHECK constraint (works on SQLite and Postgres)."""
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32,
                   validate_strings=True)


def value_kind_col(default: str) -> Mapped[str]:
    return mapped_column(enum("value_kind", *VALUE_KINDS), default=default, nullable=False)


def fk(table: str, ondelete: str = "RESTRICT", **kw):
    return sa.ForeignKey(f"{table}.id", ondelete=ondelete, **kw)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow,
                                                 nullable=False)


class TenantMixin(TimestampMixin):
    id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)

    @declared_attr
    def organization_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(fk("organizations"), index=True, nullable=False)


class AuditLog(TenantMixin, db.Model):
    __tablename__ = "audit_logs"
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(fk("users", "SET NULL"))
    action: Mapped[str] = mapped_column(sa.String(64))
    entity_type: Mapped[str] = mapped_column(sa.String(64))
    entity_id: Mapped[str | None] = mapped_column(sa.String(64))
    before: Mapped[dict | None] = mapped_column(JSONType)
    after: Mapped[dict | None] = mapped_column(JSONType)
    request_id: Mapped[str | None] = mapped_column(sa.String(64))
    ip: Mapped[str | None] = mapped_column(sa.String(45))

    __table_args__ = (
        sa.Index("ix_audit_logs_org_entity", "organization_id", "entity_type", "entity_id"),
        sa.Index("ix_audit_logs_org_created", "organization_id", "created_at"),
    )


class Notification(TenantMixin, db.Model):
    __tablename__ = "notifications"
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users", "CASCADE"))
    kind: Mapped[str] = mapped_column(sa.String(64))
    title: Mapped[str] = mapped_column(sa.String(200))
    body: Mapped[str | None] = mapped_column(sa.Text)
    link: Mapped[str | None] = mapped_column(sa.String(500))
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (sa.Index("ix_notifications_org_user_read", "organization_id", "user_id", "read_at"),)


JOB_TYPES = ("import", "segmentation", "forecast", "uplift", "affinity", "store_graph", "recommendation", "export")
JOB_STATUSES = ("queued", "running", "succeeded", "failed")


class Job(TenantMixin, db.Model):
    """Progress of any slow task (imports, AI runs). The UI follows it live via job:progress / job:done events."""
    __tablename__ = "jobs"
    type: Mapped[str] = mapped_column(enum("type", *JOB_TYPES))
    status: Mapped[str] = mapped_column(enum("status", *JOB_STATUSES), default="queued")
    progress: Mapped[int] = mapped_column(default=0)
    message: Mapped[str | None] = mapped_column(sa.String(500))
    ref_type: Mapped[str | None] = mapped_column(sa.String(32))  # import_jobs | model_runs
    ref_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    result: Mapped[dict | None] = mapped_column(JSONType)
    celery_task_id: Mapped[str | None] = mapped_column(sa.String(64))
    created_by: Mapped[uuid.UUID | None] = mapped_column(fk("users", "SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        sa.Index("ix_jobs_org_created", "organization_id", "created_at"),
        sa.CheckConstraint("progress >= 0 AND progress <= 100", name="progress_range"),
    )


class ImportJob(TenantMixin, db.Model):
    __tablename__ = "import_jobs"
    kind: Mapped[str] = mapped_column(enum("kind", "products", "inventory", "customers", "sales", "stores"))
    status: Mapped[str] = mapped_column(enum("status", "queued", "running", "succeeded", "failed"),
                                        default="queued")
    filename: Mapped[str | None] = mapped_column(sa.String(255))
    file_data: Mapped[bytes | None] = mapped_column(sa.LargeBinary, deferred=True)  # bytea on Postgres
    file_size: Mapped[int] = mapped_column(default=0)
    celery_task_id: Mapped[str | None] = mapped_column(sa.String(64))
    total_rows: Mapped[int] = mapped_column(default=0)
    inserted_rows: Mapped[int] = mapped_column(default=0)
    updated_rows: Mapped[int] = mapped_column(default=0)
    skipped_rows: Mapped[int] = mapped_column(default=0)  # unchanged rows + duplicate sales
    rejected_rows: Mapped[int] = mapped_column(default=0)
    error_message: Mapped[str | None] = mapped_column(sa.Text)  # fatal error (bad header, crash)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by: Mapped[uuid.UUID | None] = mapped_column(fk("users", "SET NULL"))

    __table_args__ = (sa.Index("ix_import_jobs_org_status_created", "organization_id", "status", "created_at"),)


class ImportRejectedRow(TenantMixin, db.Model):
    __tablename__ = "import_rejected_rows"
    import_job_id: Mapped[uuid.UUID] = mapped_column(fk("import_jobs", "CASCADE"))
    row_number: Mapped[int]  # line in the file; header is line 1
    reason: Mapped[str] = mapped_column(sa.Text)
    data: Mapped[dict] = mapped_column(JSONType)  # the raw row as uploaded

    __table_args__ = (sa.Index("ix_import_rejected_rows_job_row", "import_job_id", "row_number"),)
