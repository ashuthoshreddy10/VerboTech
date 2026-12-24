"""Reasoning graphs, claim memory, training runs and versioned scoring

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('answer_arenas',
    sa.Column('session_id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('result_json', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('session_id')
    )
    with op.batch_alter_table('answer_arenas', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_answer_arenas_user_id'), ['user_id'], unique=False)

    op.create_table('behaviour_snapshots',
    sa.Column('session_id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('category', sa.String(), nullable=True),
    sa.Column('features_json', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('session_id')
    )
    with op.batch_alter_table('behaviour_snapshots', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_behaviour_snapshots_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_behaviour_snapshots_user_id'), ['user_id'], unique=False)

    op.create_table('benchmark_items',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('dataset', sa.String(), nullable=False),
    sa.Column('question', sa.Text(), nullable=False),
    sa.Column('transcript', sa.Text(), nullable=False),
    sa.Column('language_group', sa.String(), nullable=True),
    sa.Column('condition', sa.String(), nullable=True),
    sa.Column('ai_scores_json', sa.Text(), nullable=True),
    sa.Column('score_version', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('benchmark_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_benchmark_items_dataset'), ['dataset'], unique=False)

    op.create_table('benchmark_ratings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('item_id', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('scores_json', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('item_id', 'user_id', name='uq_benchmark_rating')
    )
    with op.batch_alter_table('benchmark_ratings', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_benchmark_ratings_item_id'), ['item_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_benchmark_ratings_user_id'), ['user_id'], unique=False)

    op.create_table('claim_links',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('earlier_id', sa.Integer(), nullable=False),
    sa.Column('later_id', sa.Integer(), nullable=False),
    sa.Column('relation', sa.String(), nullable=False),
    sa.Column('explanation', sa.Text(), nullable=True),
    sa.Column('question', sa.Text(), nullable=True),
    sa.Column('confidence', sa.Float(), nullable=False),
    sa.Column('status', sa.String(), nullable=False),
    sa.Column('clarification', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('earlier_id', 'later_id', name='uq_claim_link')
    )
    with op.batch_alter_table('claim_links', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_claim_links_earlier_id'), ['earlier_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_claim_links_later_id'), ['later_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_claim_links_user_id'), ['user_id'], unique=False)

    op.create_table('claims',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('session_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('subject', sa.String(), nullable=False),
    sa.Column('statement', sa.Text(), nullable=False),
    sa.Column('quote', sa.Text(), nullable=False),
    sa.Column('confidence', sa.Float(), nullable=False),
    sa.Column('status', sa.String(), nullable=False),
    sa.Column('clarification', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('claims', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_claims_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_claims_session_id'), ['session_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_claims_user_id'), ['user_id'], unique=False)

    op.create_table('feedback_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('session_id', sa.Integer(), nullable=True),
    sa.Column('perceived_score', sa.Float(), nullable=True),
    sa.Column('ai_score', sa.Float(), nullable=True),
    sa.Column('outcome', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('feedback_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_feedback_events_session_id'), ['session_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_feedback_events_user_id'), ['user_id'], unique=False)

    op.create_table('reasoning_graphs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('session_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('rubric', sa.String(), nullable=False),
    sa.Column('prompt_version', sa.String(), nullable=False),
    sa.Column('model', sa.String(), nullable=True),
    sa.Column('graph_json', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('reasoning_graphs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_reasoning_graphs_session_id'), ['session_id'], unique=True)
        batch_op.create_index(batch_op.f('ix_reasoning_graphs_user_id'), ['user_id'], unique=False)

    op.create_table('skill_mastery',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('skill', sa.String(), nullable=False),
    sa.Column('mean', sa.Float(), nullable=False),
    sa.Column('variance', sa.Float(), nullable=False),
    sa.Column('observations', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'skill', name='uq_skill_mastery')
    )
    with op.batch_alter_table('skill_mastery', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_skill_mastery_user_id'), ['user_id'], unique=False)

    op.create_table('training_runs',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('status', sa.String(), nullable=False),
    sa.Column('config_json', sa.Text(), nullable=False),
    sa.Column('turns_json', sa.Text(), nullable=False),
    sa.Column('result_json', sa.Text(), nullable=True),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('training_runs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_training_runs_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_training_runs_kind'), ['kind'], unique=False)
        batch_op.create_index(batch_op.f('ix_training_runs_user_id'), ['user_id'], unique=False)

    op.create_table('user_preferences',
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('allow_visual', sa.Boolean(), nullable=False),
    sa.Column('remember_claims', sa.Boolean(), nullable=False),
    sa.Column('retention_days', sa.Integer(), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('user_id')
    )
    with op.batch_alter_table('session_feedbacks', schema=None) as batch_op:
        batch_op.add_column(sa.Column('verified', sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column('score_version', sa.Integer(), nullable=True))

    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('score_version', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('legacy_score', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('claims_checked', sa.Boolean(), nullable=True))

    with op.batch_alter_table('user_baselines', schema=None) as batch_op:
        batch_op.add_column(sa.Column('score_version', sa.Integer(), nullable=True))

    # Everything scored so far came from version 1.
    op.execute("UPDATE sessions SET score_version = 1, legacy_score = confidence_score")
    op.execute("UPDATE user_baselines SET score_version = 1")
    # A rating counts as verified only if its AI score matches a session that
    # the same person owns and that our own scorer wrote.
    op.execute(sa.text(
        "UPDATE session_feedbacks SET score_version = 1, verified = EXISTS ("
        "SELECT 1 FROM sessions s WHERE s.id = session_feedbacks.session_id "
        "AND s.user_id = session_feedbacks.user_id AND s.source = 'server' "
        "AND ABS(s.confidence_score - session_feedbacks.ai_score) <= 1.0)"
    ))


def downgrade() -> None:
    with op.batch_alter_table('user_baselines', schema=None) as batch_op:
        batch_op.drop_column('score_version')

    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.drop_column('claims_checked')
        batch_op.drop_column('legacy_score')
        batch_op.drop_column('score_version')

    with op.batch_alter_table('session_feedbacks', schema=None) as batch_op:
        batch_op.drop_column('score_version')
        batch_op.drop_column('verified')

    op.drop_table('user_preferences')
    with op.batch_alter_table('training_runs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_training_runs_user_id'))
        batch_op.drop_index(batch_op.f('ix_training_runs_kind'))
        batch_op.drop_index(batch_op.f('ix_training_runs_created_at'))

    op.drop_table('training_runs')
    with op.batch_alter_table('skill_mastery', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_skill_mastery_user_id'))

    op.drop_table('skill_mastery')
    with op.batch_alter_table('reasoning_graphs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_reasoning_graphs_user_id'))
        batch_op.drop_index(batch_op.f('ix_reasoning_graphs_session_id'))

    op.drop_table('reasoning_graphs')
    with op.batch_alter_table('feedback_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_feedback_events_user_id'))
        batch_op.drop_index(batch_op.f('ix_feedback_events_session_id'))

    op.drop_table('feedback_events')
    with op.batch_alter_table('claims', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_claims_user_id'))
        batch_op.drop_index(batch_op.f('ix_claims_session_id'))
        batch_op.drop_index(batch_op.f('ix_claims_created_at'))

    op.drop_table('claims')
    with op.batch_alter_table('claim_links', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_claim_links_user_id'))
        batch_op.drop_index(batch_op.f('ix_claim_links_later_id'))
        batch_op.drop_index(batch_op.f('ix_claim_links_earlier_id'))

    op.drop_table('claim_links')
    with op.batch_alter_table('benchmark_ratings', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_benchmark_ratings_user_id'))
        batch_op.drop_index(batch_op.f('ix_benchmark_ratings_item_id'))

    op.drop_table('benchmark_ratings')
    with op.batch_alter_table('benchmark_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_benchmark_items_dataset'))

    op.drop_table('benchmark_items')
    with op.batch_alter_table('behaviour_snapshots', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_behaviour_snapshots_user_id'))
        batch_op.drop_index(batch_op.f('ix_behaviour_snapshots_created_at'))

    op.drop_table('behaviour_snapshots')
    with op.batch_alter_table('answer_arenas', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_answer_arenas_user_id'))

    op.drop_table('answer_arenas')
