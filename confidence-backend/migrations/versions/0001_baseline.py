"""Baseline: the schema as it was before migrations existed.

Tables that are already there are left alone, so a database that predates this
file is adopted rather than rebuilt.

Revision ID: 0001
Revises: 
"""
import sqlalchemy as sa
from alembic import op

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())

    if 'cohort_members' not in existing:
        op.create_table('cohort_members',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('cohort_id', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('display_name', sa.String(), nullable=False),
        sa.Column('joined_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('cohort_id', 'user_id', name='uq_cohort_member')
        )
        with op.batch_alter_table('cohort_members', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_cohort_members_cohort_id'), ['cohort_id'], unique=False)
            batch_op.create_index(batch_op.f('ix_cohort_members_user_id'), ['user_id'], unique=False)

    if 'cohorts' not in existing:
        op.create_table('cohorts',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('owner_id', sa.String(), nullable=False),
        sa.Column('join_code', sa.String(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('cohorts', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_cohorts_join_code'), ['join_code'], unique=True)
            batch_op.create_index(batch_op.f('ix_cohorts_owner_id'), ['owner_id'], unique=False)

    if 'interview_plans' not in existing:
        op.create_table('interview_plans',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('role', sa.String(), nullable=True),
        sa.Column('company', sa.String(), nullable=True),
        sa.Column('questions_json', sa.Text(), nullable=False),
        sa.Column('tailored', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('interview_plans', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_interview_plans_created_at'), ['created_at'], unique=False)
            batch_op.create_index(batch_op.f('ix_interview_plans_user_id'), ['user_id'], unique=False)

    if 'push_subscriptions' not in existing:
        op.create_table('push_subscriptions',
        sa.Column('endpoint', sa.String(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('p256dh', sa.String(), nullable=False),
        sa.Column('auth', sa.String(), nullable=False),
        sa.Column('tz_offset_minutes', sa.Integer(), nullable=True),
        sa.Column('last_notified_date', sa.Date(), nullable=True),
        sa.Column('failure_count', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('endpoint')
        )
        with op.batch_alter_table('push_subscriptions', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_push_subscriptions_last_notified_date'), ['last_notified_date'], unique=False)
            batch_op.create_index(batch_op.f('ix_push_subscriptions_user_id'), ['user_id'], unique=False)

    if 'questions' not in existing:
        op.create_table('questions',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('text', sa.String(), nullable=False),
        sa.Column('category', sa.String(), nullable=True),
        sa.Column('difficulty', sa.String(), nullable=True),
        sa.Column('stakes', sa.String(), nullable=True),
        sa.Column('duration', sa.Integer(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('questions', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_questions_category'), ['category'], unique=False)
            batch_op.create_index(batch_op.f('ix_questions_difficulty'), ['difficulty'], unique=False)
            batch_op.create_index(batch_op.f('ix_questions_id'), ['id'], unique=False)
            batch_op.create_index(batch_op.f('ix_questions_is_active'), ['is_active'], unique=False)

    if 'session_feedbacks' not in existing:
        op.create_table('session_feedbacks',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('session_id', sa.Integer(), nullable=True),
        sa.Column('user_id', sa.String(), nullable=True),
        sa.Column('perceived_score', sa.Float(), nullable=True),
        sa.Column('ai_score', sa.Float(), nullable=True),
        sa.Column('user_correction', sa.String(), nullable=True),
        sa.Column('timestamp', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('session_feedbacks', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_session_feedbacks_id'), ['id'], unique=False)
            batch_op.create_index(batch_op.f('ix_session_feedbacks_session_id'), ['session_id'], unique=False)
            batch_op.create_index(batch_op.f('ix_session_feedbacks_user_id'), ['user_id'], unique=False)

    if 'sessions' not in existing:
        op.create_table('sessions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.String(), nullable=True),
        sa.Column('question_id', sa.String(), nullable=True),
        sa.Column('scenario_title', sa.String(), nullable=True),
        sa.Column('category', sa.String(), nullable=True),
        sa.Column('difficulty', sa.String(), nullable=True),
        sa.Column('mode', sa.String(), nullable=True),
        sa.Column('duration', sa.Integer(), nullable=True),
        sa.Column('silence_count', sa.Integer(), nullable=True),
        sa.Column('silence_ratio', sa.Float(), nullable=True),
        sa.Column('eye_contact_score', sa.Float(), nullable=True),
        sa.Column('expressiveness_score', sa.Float(), nullable=True),
        sa.Column('confidence_score', sa.Float(), nullable=True),
        sa.Column('delta_score', sa.Float(), nullable=True),
        sa.Column('timestamp', sa.DateTime(timezone=True), nullable=True),
        sa.Column('source', sa.String(), nullable=True),
        sa.Column('interview_id', sa.String(), nullable=True),
        sa.Column('relevance_score', sa.Float(), nullable=True),
        sa.Column('transcript', sa.Text(), nullable=True),
        sa.Column('skills_json', sa.Text(), nullable=True),
        sa.Column('report_json', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('sessions', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_sessions_id'), ['id'], unique=False)
            batch_op.create_index(batch_op.f('ix_sessions_interview_id'), ['interview_id'], unique=False)
            batch_op.create_index(batch_op.f('ix_sessions_timestamp'), ['timestamp'], unique=False)
            batch_op.create_index(batch_op.f('ix_sessions_user_id'), ['user_id'], unique=False)

    if 'user_baselines' not in existing:
        op.create_table('user_baselines',
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('baseline_score', sa.Float(), nullable=True),
        sa.Column('acoustic_centroid', sa.String(), nullable=True),
        sa.Column('vision_centroid', sa.String(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('user_id')
        )
        with op.batch_alter_table('user_baselines', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_user_baselines_user_id'), ['user_id'], unique=False)

    if 'user_consents' not in existing:
        op.create_table('user_consents',
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('version', sa.String(), nullable=False),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('user_id')
        )
        op.create_table('user_streaks',
        sa.Column('user_id', sa.String(), nullable=False),
        sa.Column('current_streak', sa.Integer(), nullable=True),
        sa.Column('longest_streak', sa.Integer(), nullable=True),
        sa.Column('last_practice_date', sa.Date(), nullable=True),
        sa.Column('total_sessions', sa.Integer(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('user_id')
        )
        with op.batch_alter_table('user_streaks', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_user_streaks_last_practice_date'), ['last_practice_date'], unique=False)
            batch_op.create_index(batch_op.f('ix_user_streaks_user_id'), ['user_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('user_streaks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_user_streaks_user_id'))
        batch_op.drop_index(batch_op.f('ix_user_streaks_last_practice_date'))

    op.drop_table('user_streaks')
    op.drop_table('user_consents')
    with op.batch_alter_table('user_baselines', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_user_baselines_user_id'))

    op.drop_table('user_baselines')
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sessions_user_id'))
        batch_op.drop_index(batch_op.f('ix_sessions_timestamp'))
        batch_op.drop_index(batch_op.f('ix_sessions_interview_id'))
        batch_op.drop_index(batch_op.f('ix_sessions_id'))

    op.drop_table('sessions')
    with op.batch_alter_table('session_feedbacks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_session_feedbacks_user_id'))
        batch_op.drop_index(batch_op.f('ix_session_feedbacks_session_id'))
        batch_op.drop_index(batch_op.f('ix_session_feedbacks_id'))

    op.drop_table('session_feedbacks')
    with op.batch_alter_table('questions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_questions_is_active'))
        batch_op.drop_index(batch_op.f('ix_questions_id'))
        batch_op.drop_index(batch_op.f('ix_questions_difficulty'))
        batch_op.drop_index(batch_op.f('ix_questions_category'))

    op.drop_table('questions')
    with op.batch_alter_table('push_subscriptions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_push_subscriptions_user_id'))
        batch_op.drop_index(batch_op.f('ix_push_subscriptions_last_notified_date'))

    op.drop_table('push_subscriptions')
    with op.batch_alter_table('interview_plans', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_interview_plans_user_id'))
        batch_op.drop_index(batch_op.f('ix_interview_plans_created_at'))

    op.drop_table('interview_plans')
    with op.batch_alter_table('cohorts', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_cohorts_owner_id'))
        batch_op.drop_index(batch_op.f('ix_cohorts_join_code'))

    op.drop_table('cohorts')
    with op.batch_alter_table('cohort_members', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_cohort_members_user_id'))
        batch_op.drop_index(batch_op.f('ix_cohort_members_cohort_id'))

    op.drop_table('cohort_members')
