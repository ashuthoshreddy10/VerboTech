"""Invitations, pilot feedback, usage counts, rater assignments, answer recovery

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

STAMP = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        'pilot_members',
        sa.Column('email', sa.String(), nullable=False),
        sa.Column('role', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=True),
        sa.Column('invited_by', sa.String(), nullable=True),
        sa.Column('created_at', STAMP, nullable=True),
        sa.Column('joined_at', STAMP, nullable=True),
        sa.Column('revoked_at', STAMP, nullable=True),
        sa.PrimaryKeyConstraint('email'),
    )
    op.create_index('ix_pilot_members_user_id', 'pilot_members', ['user_id'])
    op.create_table(
        'pilot_feedback',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('kind', sa.String(), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('rating', sa.Integer(), nullable=True),
        sa.Column('page', sa.String(), nullable=True),
        sa.Column('created_at', STAMP, nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_pilot_feedback_user_id', 'pilot_feedback', ['user_id'])
    op.create_index('ix_pilot_feedback_created_at', 'pilot_feedback', ['created_at'])
    op.create_table(
        'usage_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=True),
        sa.Column('kind', sa.String(), nullable=False),
        sa.Column('outcome', sa.String(), nullable=False),
        sa.Column('seconds', sa.Float(), nullable=True),
        sa.Column('detail', sa.String(), nullable=True),
        sa.Column('created_at', STAMP, nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_usage_events_user_id', 'usage_events', ['user_id'])
    op.create_index('ix_usage_events_created_at', 'usage_events', ['created_at'])
    op.create_table(
        'benchmark_assignments',
        sa.Column('item_id', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('created_at', STAMP, nullable=True),
        sa.PrimaryKeyConstraint('item_id', 'user_id'),
    )
    op.create_index('ix_benchmark_assignments_user_id', 'benchmark_assignments', ['user_id'])
    op.add_column('benchmark_ratings', sa.Column('note', sa.Text(), nullable=True))
    op.add_column('sessions', sa.Column('stream_id', sa.String(), nullable=True))
    # Empty for every older answer, and empty values never clash.
    op.create_index('uq_sessions_stream', 'sessions', ['user_id', 'stream_id'], unique=True)


def downgrade() -> None:
    op.drop_index('uq_sessions_stream', table_name='sessions')
    with op.batch_alter_table('sessions') as batch_op:
        batch_op.drop_column('stream_id')
    with op.batch_alter_table('benchmark_ratings') as batch_op:
        batch_op.drop_column('note')
    for table in ('benchmark_assignments', 'usage_events', 'pilot_feedback', 'pilot_members'):
        op.drop_table(table)
