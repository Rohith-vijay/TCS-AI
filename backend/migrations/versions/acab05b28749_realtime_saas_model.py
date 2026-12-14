"""realtime saas model

Revision ID: acab05b28749
Revises: 2ba43adae5a9
Create Date: 2026-12-14 16:14:30.958585

"""
from alembic import op
import sqlalchemy as sa
import app.common.types
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'acab05b28749'
down_revision = '2ba43adae5a9'
branch_labels = None
depends_on = None

CAMPAIGN_STATUSES = ['draft', 'submitted', 'in_review', 'approved', 'rejected', 'scheduled', 'active', 'paused',
                     'completed', 'cancelled']
MODEL_KINDS = ['forecast', 'segmentation', 'basket', 'recommendation', 'uplift', 'affinity', 'store_graph']


def _in(col, values):
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def upgrade():
    op.create_table('jobs',
    sa.Column('type', sa.Enum('import', 'segmentation', 'forecast', 'uplift', 'affinity', 'store_graph', 'recommendation', 'export', name='type', native_enum=False, create_constraint=True, length=32), nullable=False),
    sa.Column('status', sa.Enum('queued', 'running', 'succeeded', 'failed', name='status', native_enum=False, create_constraint=True, length=32), nullable=False),
    sa.Column('progress', sa.Integer(), nullable=False),
    sa.Column('message', sa.String(length=500), nullable=True),
    sa.Column('ref_type', sa.String(length=32), nullable=True),
    sa.Column('ref_id', sa.Uuid(), nullable=True),
    sa.Column('result', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('celery_task_id', sa.String(length=64), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('started_at', app.common.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('finished_at', app.common.types.UTCDateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', app.common.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.common.types.UTCDateTime(timezone=True), nullable=False),
    sa.CheckConstraint('progress >= 0 AND progress <= 100', name=op.f('ck_jobs_progress_range')),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_jobs_created_by_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_jobs_organization_id_organizations'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_jobs'))
    )
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.create_index('ix_jobs_org_created', ['organization_id', 'created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_jobs_organization_id'), ['organization_id'], unique=False)

    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.add_column(sa.Column('required_reviews', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False, server_default='[]'))
        batch_op.add_column(sa.Column('segment_id', sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column('submitted_at', app.common.types.UTCDateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('approved_at', app.common.types.UTCDateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(batch_op.f('fk_campaigns_segment_id_segments'), 'segments', ['segment_id'], ['id'], ondelete='SET NULL')
        batch_op.drop_constraint(op.f('ck_campaigns_status'), type_='check')
        batch_op.create_check_constraint('status', _in('status', CAMPAIGN_STATUSES))

    with op.batch_alter_table('campaign_approvals', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_campaign_approvals_stage'), type_='check')
        batch_op.create_check_constraint('stage', _in('stage', ['marketing', 'inventory', 'finance', 'operations']))

    with op.batch_alter_table('forecasts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('method', sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column('horizon_week', sa.Integer(), nullable=True))

    with op.batch_alter_table('model_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('version', sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column('result', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True))
        batch_op.drop_constraint(op.f('ck_model_runs_kind'), type_='check')
        batch_op.create_check_constraint('kind', _in('kind', MODEL_KINDS))


def downgrade():
    op.execute("DELETE FROM model_runs WHERE kind IN ('uplift', 'affinity', 'store_graph')")
    op.execute("UPDATE campaigns SET status = 'approved' WHERE status IN ('in_review', 'scheduled', 'active', 'paused')")
    with op.batch_alter_table('campaign_approvals', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_campaign_approvals_stage'), type_='check')
        batch_op.create_check_constraint('stage', _in('stage', ['marketing', 'finance', 'operations']))
    with op.batch_alter_table('model_runs', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_model_runs_kind'), type_='check')
        batch_op.create_check_constraint('kind', _in('kind', ['forecast', 'segmentation', 'basket', 'recommendation']))
        batch_op.drop_column('result')
        batch_op.drop_column('version')

    with op.batch_alter_table('forecasts', schema=None) as batch_op:
        batch_op.drop_column('horizon_week')
        batch_op.drop_column('method')

    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_campaigns_segment_id_segments'), type_='foreignkey')
        batch_op.drop_constraint(op.f('ck_campaigns_status'), type_='check')
        batch_op.create_check_constraint(
            'status', _in('status', ['draft', 'submitted', 'approved', 'rejected', 'completed', 'cancelled']))
        batch_op.drop_column('approved_at')
        batch_op.drop_column('submitted_at')
        batch_op.drop_column('segment_id')
        batch_op.drop_column('required_reviews')

    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_jobs_organization_id'))
        batch_op.drop_index('ix_jobs_org_created')

    op.drop_table('jobs')
