"""planner: recommendation feasibility fields, campaign workflow states

Revision ID: 2ba43adae5a9
Revises: 825556a25b7c
Create Date: 2026-12-14 14:59:30.524260

"""
from alembic import op
import sqlalchemy as sa
import app.common.types
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '2ba43adae5a9'
down_revision = '825556a25b7c'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def _in(col, values):
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def upgrade():
    with op.batch_alter_table('campaign_items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('expected_units', sa.Numeric(precision=12, scale=3), nullable=True))

    op.execute("UPDATE campaigns SET status = 'submitted' WHERE status = 'pending_approval'")
    op.execute("UPDATE campaigns SET status = 'approved' WHERE status = 'active'")
    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.add_column(sa.Column('objective', sa.String(length=32), nullable=True))
        batch_op.drop_constraint(op.f('ck_campaigns_status'), type_='check')
        batch_op.create_check_constraint(
            'status', _in('status', ['draft', 'submitted', 'approved', 'rejected', 'completed', 'cancelled']))

    op.execute("UPDATE recommendations SET status = 'feasible' WHERE status IN ('proposed', 'accepted')")
    op.execute("UPDATE recommendations SET status = 'rejected' WHERE status = 'expired'")
    with op.batch_alter_table('recommendations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('objective', sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column('selected', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('rank', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('reasons', JSON, nullable=False, server_default='[]'))
        batch_op.add_column(sa.Column('explanation', sa.Text(), nullable=True))
        batch_op.drop_constraint(op.f('ck_recommendations_status'), type_='check')
        batch_op.create_check_constraint('status', _in('status', ['feasible', 'flagged', 'rejected']))

    with op.batch_alter_table('campaign_approvals', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_campaign_approvals_stage'), type_='check')
        batch_op.create_check_constraint('stage', _in('stage', ['marketing', 'finance', 'operations']))


def downgrade():
    with op.batch_alter_table('campaign_approvals', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_campaign_approvals_stage'), type_='check')
        batch_op.create_check_constraint('stage', _in('stage', ['marketing', 'finance']))

    op.execute("UPDATE recommendations SET status = 'proposed' WHERE status IN ('feasible', 'flagged')")
    with op.batch_alter_table('recommendations', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_recommendations_status'), type_='check')
        batch_op.create_check_constraint('status', _in('status', ['proposed', 'accepted', 'rejected', 'expired']))
        batch_op.drop_column('explanation')
        batch_op.drop_column('reasons')
        batch_op.drop_column('rank')
        batch_op.drop_column('selected')
        batch_op.drop_column('objective')

    op.execute("UPDATE campaigns SET status = 'pending_approval' WHERE status = 'submitted'")
    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_campaigns_status'), type_='check')
        batch_op.create_check_constraint(
            'status', _in('status', ['draft', 'pending_approval', 'approved', 'rejected', 'active', 'completed',
                                     'cancelled']))
        batch_op.drop_column('objective')

    with op.batch_alter_table('campaign_items', schema=None) as batch_op:
        batch_op.drop_column('expected_units')
