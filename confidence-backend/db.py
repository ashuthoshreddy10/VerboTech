"""Database engine, ORM models and session helpers.

This module deliberately contains **no FastAPI imports**. The Celery worker
imports the models from here, so pulling in the web application (and with it
the ML singletons and the ASGI app object) is avoided entirely.
"""
import datetime
import logging
import os
import time
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

logger = logging.getLogger(__name__)

def normalize_database_url(url: str) -> str:
    """Make a provider-issued connection string usable by SQLAlchemy 2.

    Managed Postgres (Heroku, Render, Railway, Supabase) hands out URLs with
    the ``postgres://`` scheme, which SQLAlchemy 2 refuses outright. Bare
    ``postgresql://`` resolves to psycopg2, which this project does not
    install, so both are pinned to the psycopg 3 driver.
    """
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


DATABASE_URL = normalize_database_url(os.getenv("DATABASE_URL", "sqlite:///./confidence.db"))

IS_SQLITE = DATABASE_URL.startswith("sqlite")

_engine_kwargs = {
    "pool_pre_ping": True,  # transparently recycles connections dropped by the DB
    "future": True,
}

if IS_SQLITE:
    # SQLite connections are bound to the creating thread by default, but the
    # worker pool and the FastAPI threadpool both touch the session factory.
    _engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    if ":memory:" in DATABASE_URL:
        _engine_kwargs["poolclass"] = StaticPool
else:
    _engine_kwargs["pool_size"] = int(os.getenv("DB_POOL_SIZE", "10"))
    _engine_kwargs["max_overflow"] = int(os.getenv("DB_MAX_OVERFLOW", "20"))
    _engine_kwargs["pool_recycle"] = int(os.getenv("DB_POOL_RECYCLE", "1800"))
    # Without this a database that is unreachable rather than refusing hangs
    # the request until the OS gives up, which on Linux is over two minutes.
    _engine_kwargs["connect_args"] = {
        "connect_timeout": int(os.getenv("DB_CONNECT_TIMEOUT", "10"))
    }

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


# Every timestamp this application writes is timezone-aware UTC, so the columns
# holding them must be too. On PostgreSQL a bare DateTime is TIMESTAMP WITHOUT
# TIME ZONE: the offset is discarded on write, and the naive value read back
# cannot be compared with the aware datetimes the daily-challenge window and
# the reminder scheduler are built from. TIMESTAMPTZ stores UTC and returns
# aware values. SQLite has no timezone-aware storage either way, so this is a
# no-op there and existing files are unaffected.
UtcDateTime = DateTime(timezone=True)


def as_utc(value):
    """SQLite drops the UTC offset; PostgreSQL answers in its own timezone.

    Sent without one, a browser reads the time as local and shows the wrong
    hour, and near midnight the wrong day.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


class SessionData(Base):
    __tablename__ = "sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String, index=True)
    question_id = Column(String)
    scenario_title = Column(String)
    category = Column(String)
    difficulty = Column(String)
    mode = Column(String, default="video")

    duration = Column(Integer)
    silence_count = Column(Integer)
    silence_ratio = Column(Float)
    eye_contact_score = Column(Float)
    expressiveness_score = Column(Float)
    confidence_score = Column(Float)
    delta_score = Column(Float, default=0.0)
    timestamp = Column(UtcDateTime, default=_utcnow, index=True)

    # Written by the scorer. "client" rows come from the legacy REST endpoint,
    # whose score is whatever the browser claims, so anything shown to a third
    # party (cohort dashboards) must filter on source == "server".
    source = Column(String, default="client")
    interview_id = Column(String, index=True)
    relevance_score = Column(Float)
    transcript = Column(Text)
    # Per-skill scores and the full report, JSON encoded. Keeping the signals
    # next to the score is what makes fitting modality weights possible later.
    skills_json = Column(Text)
    report_json = Column(Text)
    # Which algorithm produced confidence_score. Scores from different versions
    # are never averaged together; legacy_score keeps version 1 alongside, so
    # progress across the change stays visible.
    score_version = Column(Integer, default=1)
    legacy_score = Column(Float)
    # Looked for claims in this answer already, even if there were none.
    claims_checked = Column(Boolean, default=False)
    # The recording it came from, so a browser that lost its connection can find
    # the score, and the same recording is never stored twice.
    stream_id = Column(String)

    __table_args__ = (Index("uq_sessions_stream", "user_id", "stream_id", unique=True),)


class InterviewPlan(Base):
    """A generated mock interview.

    The resume and job description it was written from are deliberately NOT
    stored: they are used for one model call and discarded.
    """

    __tablename__ = "interview_plans"

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    title = Column(String, nullable=False)
    role = Column(String)
    company = Column(String)
    questions_json = Column(Text, nullable=False)
    tailored = Column(Boolean, default=False)
    created_at = Column(UtcDateTime, default=_utcnow, index=True)


class UserConsent(Base):
    """Which version of the privacy notice a user accepted, and when."""

    __tablename__ = "user_consents"

    user_id = Column(String, primary_key=True)
    version = Column(String, nullable=False)
    accepted_at = Column(UtcDateTime, default=_utcnow)


class Cohort(Base):
    """A class, batch or team whose coordinator can see practice progress."""

    __tablename__ = "cohorts"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    owner_id = Column(String, index=True, nullable=False)
    join_code = Column(String, unique=True, index=True, nullable=False)
    created_at = Column(UtcDateTime, default=_utcnow)


class CohortMember(Base):
    __tablename__ = "cohort_members"
    __table_args__ = (UniqueConstraint("cohort_id", "user_id", name="uq_cohort_member"),)

    id = Column(Integer, primary_key=True)
    cohort_id = Column(String, index=True, nullable=False)
    user_id = Column(String, index=True, nullable=False)
    display_name = Column(String, nullable=False)
    joined_at = Column(UtcDateTime, default=_utcnow)


class UserBaseline(Base):
    __tablename__ = "user_baselines"

    user_id = Column(String, primary_key=True, index=True)
    baseline_score = Column(Float)
    # The scale baseline_score is on. A new scoring version starts a new one.
    score_version = Column(Integer, default=1)
    acoustic_centroid = Column(String)  # JSON encoded list of floats
    vision_centroid = Column(String)  # JSON encoded list of floats
    updated_at = Column(UtcDateTime, default=_utcnow, onupdate=_utcnow)


class SessionFeedback(Base):
    __tablename__ = "session_feedbacks"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, index=True)
    user_id = Column(String, index=True)
    perceived_score = Column(Float)
    ai_score = Column(Float)
    user_correction = Column(String)
    timestamp = Column(UtcDateTime, default=_utcnow)
    # True only when ai_score was read from our own scored session. Calibration
    # ignores everything else.
    verified = Column(Boolean, default=False)
    score_version = Column(Integer, default=1)


class FeedbackEvent(Base):
    """Append-only trail of every rating, including ones later replaced."""

    __tablename__ = "feedback_events"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    session_id = Column(Integer, index=True)
    perceived_score = Column(Float)
    ai_score = Column(Float)
    outcome = Column(String, nullable=False)  # recorded | replaced | rejected_*
    created_at = Column(UtcDateTime, default=_utcnow)


class UserPreference(Base):
    """Data-handling choices. A missing row means the defaults."""

    __tablename__ = "user_preferences"

    user_id = Column(String, primary_key=True)
    allow_visual = Column(Boolean, default=True, nullable=False)
    remember_claims = Column(Boolean, default=True, nullable=False)
    # Null follows the server's own limit; a person may only shorten it.
    retention_days = Column(Integer)
    updated_at = Column(UtcDateTime, default=_utcnow, onupdate=_utcnow)


class ReasoningGraph(Base):
    __tablename__ = "reasoning_graphs"

    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, unique=True, index=True, nullable=False)
    user_id = Column(String, index=True, nullable=False)
    rubric = Column(String, nullable=False)
    prompt_version = Column(String, nullable=False)
    model = Column(String)
    graph_json = Column(Text, nullable=False)
    created_at = Column(UtcDateTime, default=_utcnow)


class Claim(Base):
    """Something the person said about their own experience, and where."""

    __tablename__ = "claims"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    session_id = Column(Integer, index=True, nullable=False)
    kind = Column(String, nullable=False)
    subject = Column(String, nullable=False)
    statement = Column(Text, nullable=False)
    quote = Column(Text, nullable=False)  # verbatim from the transcript
    confidence = Column(Float, nullable=False)
    status = Column(String, default="active", nullable=False)  # active | superseded
    clarification = Column(Text)
    created_at = Column(UtcDateTime, default=_utcnow, index=True)


class ClaimLink(Base):
    """How a later claim relates to an earlier one."""

    __tablename__ = "claim_links"
    __table_args__ = (UniqueConstraint("earlier_id", "later_id", name="uq_claim_link"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    earlier_id = Column(Integer, index=True, nullable=False)
    later_id = Column(Integer, index=True, nullable=False)
    relation = Column(String, nullable=False)
    explanation = Column(Text)
    question = Column(Text)
    confidence = Column(Float, nullable=False)
    status = Column(String, default="open", nullable=False)  # open | clarified | dismissed
    clarification = Column(Text)
    created_at = Column(UtcDateTime, default=_utcnow)
    resolved_at = Column(UtcDateTime)


class AnswerArena(Base):
    """Alternative versions of one answer, judged beside the original."""

    __tablename__ = "answer_arenas"

    session_id = Column(Integer, primary_key=True, autoincrement=False)
    user_id = Column(String, index=True, nullable=False)
    result_json = Column(Text, nullable=False)
    created_at = Column(UtcDateTime, default=_utcnow)


class SkillMastery(Base):
    """A provisional ability estimate, always stored with its uncertainty."""

    __tablename__ = "skill_mastery"
    __table_args__ = (UniqueConstraint("user_id", "skill", name="uq_skill_mastery"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    skill = Column(String, nullable=False)
    mean = Column(Float, nullable=False)
    variance = Column(Float, nullable=False)
    observations = Column(Integer, default=0, nullable=False)
    updated_at = Column(UtcDateTime, default=_utcnow, onupdate=_utcnow)


class TrainingRun(Base):
    """One guided exercise: recovery, ladder, transfer, zero-cue or bilingual."""

    __tablename__ = "training_runs"

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    kind = Column(String, index=True, nullable=False)
    status = Column(String, default="active", nullable=False)  # active | done | abandoned
    config_json = Column(Text, nullable=False)
    turns_json = Column(Text, nullable=False)
    result_json = Column(Text)
    # Bumped on every write, so two tabs cannot both answer the same turn.
    revision = Column(Integer, default=0, nullable=False)
    created_at = Column(UtcDateTime, default=_utcnow, index=True)
    finished_at = Column(UtcDateTime)


class BehaviourSnapshot(Base):
    """The measurable habits in one answer. Numbers and short phrases only."""

    __tablename__ = "behaviour_snapshots"

    session_id = Column(Integer, primary_key=True, autoincrement=False)
    user_id = Column(String, index=True, nullable=False)
    category = Column(String)
    features_json = Column(Text, nullable=False)
    created_at = Column(UtcDateTime, default=_utcnow, index=True)


class BenchmarkItem(Base):
    """An anonymous answer for people to score. Never a user's own session."""

    __tablename__ = "benchmark_items"

    id = Column(String, primary_key=True)
    dataset = Column(String, index=True, nullable=False)
    question = Column(Text, nullable=False)
    transcript = Column(Text, nullable=False)
    language_group = Column(String)
    condition = Column(String)
    ai_scores_json = Column(Text)
    score_version = Column(Integer)
    created_at = Column(UtcDateTime, default=_utcnow)


class BenchmarkRating(Base):
    __tablename__ = "benchmark_ratings"
    __table_args__ = (UniqueConstraint("item_id", "user_id", name="uq_benchmark_rating"),)

    id = Column(Integer, primary_key=True)
    item_id = Column(String, index=True, nullable=False)
    user_id = Column(String, index=True, nullable=False)  # the rater
    scores_json = Column(Text, nullable=False)
    note = Column(Text)
    created_at = Column(UtcDateTime, default=_utcnow)


class BenchmarkAssignment(Base):
    """Which rater was asked to rate which answer."""

    __tablename__ = "benchmark_assignments"

    item_id = Column(String, primary_key=True)
    user_id = Column(String, primary_key=True, index=True)  # the rater
    created_at = Column(UtcDateTime, default=_utcnow)


class PilotMember(Base):
    """Someone invited to the trial. ``user_id`` is filled in when they arrive."""

    __tablename__ = "pilot_members"

    email = Column(String, primary_key=True)
    role = Column(String, nullable=False, default="participant")
    user_id = Column(String, index=True)
    invited_by = Column(String)
    created_at = Column(UtcDateTime, default=_utcnow)
    joined_at = Column(UtcDateTime)
    revoked_at = Column(UtcDateTime)


class PilotFeedback(Base):
    """What someone chose to tell us about the app."""

    __tablename__ = "pilot_feedback"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    kind = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    rating = Column(Integer)
    page = Column(String)
    created_at = Column(UtcDateTime, default=_utcnow, index=True)


class UsageEvent(Base):
    """That something happened and how long it took, never what was said."""

    __tablename__ = "usage_events"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, index=True)
    kind = Column(String, nullable=False)
    outcome = Column(String, nullable=False)
    seconds = Column(Float)
    detail = Column(String)
    created_at = Column(UtcDateTime, default=_utcnow, index=True)


class PushSubscription(Base):
    """A browser's Web Push endpoint, owned by one authenticated user.

    Keyed by endpoint rather than by user: the same account legitimately has
    several (laptop, phone, a second browser), and each is revoked
    independently when its push service reports it gone.
    """

    __tablename__ = "push_subscriptions"

    endpoint = Column(String, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    p256dh = Column(String, nullable=False)
    auth = Column(String, nullable=False)
    # Captured at subscribe time so reminders can be sent in the user's
    # evening rather than at an arbitrary server hour.
    tz_offset_minutes = Column(Integer, default=0)
    # Guards against sending the same nudge twice in one local day.
    last_notified_date = Column(Date, index=True)
    failure_count = Column(Integer, default=0)
    created_at = Column(UtcDateTime, default=_utcnow)
    updated_at = Column(UtcDateTime, default=_utcnow, onupdate=_utcnow)


class Question(Base):
    """The practice library.

    Seeded from ``data/questions_seed.json`` rather than hardcoded in the
    frontend, so the bank can grow (and later be generated per role) without
    shipping a new bundle.
    """

    __tablename__ = "questions"

    id = Column(String, primary_key=True, index=True)
    text = Column(String, nullable=False)
    category = Column(String, index=True)
    difficulty = Column(String, index=True)
    stakes = Column(String, default="interview")
    duration = Column(Integer, default=60)
    is_active = Column(Boolean, default=True, index=True)
    created_at = Column(UtcDateTime, default=_utcnow)


class UserStreak(Base):
    """Daily practice streak, tracked server-side against the verified uid.

    Kept on the server rather than in localStorage for two reasons: a streak
    in browser storage is trivially edited, and it silently resets the moment
    someone opens the app on a second device - which is exactly when a habit
    loop most needs to survive.
    """

    __tablename__ = "user_streaks"

    user_id = Column(String, primary_key=True, index=True)
    current_streak = Column(Integer, default=0)
    longest_streak = Column(Integer, default=0)
    # The user's own local date, not UTC - see main.py's streak endpoint for
    # why the client's UTC offset is used to derive it.
    last_practice_date = Column(Date, index=True)
    total_sessions = Column(Integer, default=0)
    updated_at = Column(UtcDateTime, default=_utcnow, onupdate=_utcnow)


# Columns added after the first release. Each entry is applied with ALTER TABLE
# when absent, so an existing database keeps its rows. The DDL is written in
# the subset of types SQLite and PostgreSQL both accept.
_SESSION_ADDED_COLUMNS = {
    "category": "VARCHAR DEFAULT 'general'",
    "difficulty": "VARCHAR DEFAULT 'medium'",
    "scenario_title": "VARCHAR DEFAULT 'Unknown Scenario'",
    "mode": "VARCHAR DEFAULT 'video'",
    "delta_score": "FLOAT DEFAULT 0.0",
    "source": "VARCHAR DEFAULT 'client'",
    "interview_id": "VARCHAR",
    "relevance_score": "FLOAT",
    "transcript": "TEXT",
    "skills_json": "TEXT",
    "report_json": "TEXT",
}


def run_safe_migrations() -> None:
    """Add columns introduced by later releases without dropping user data.

    Only for databases older than the first migration, which can be missing any
    of these. Everything newer belongs in ``migrations/versions``.

    Introspection goes through SQLAlchemy's inspector rather than SQLite's
    ``PRAGMA table_info``, so the same additive step runs on PostgreSQL. The
    column names come from a fixed dict in this module and never from user
    input, which is what makes the interpolated DDL safe.
    """
    try:
        inspector = inspect(engine)
        if "sessions" not in inspector.get_table_names():
            return  # a fresh database; the migrations create it

        existing = {column["name"] for column in inspector.get_columns("sessions")}
        missing = {
            name: ddl
            for name, ddl in _SESSION_ADDED_COLUMNS.items()
            if name not in existing
        }
        if not missing:
            return

        with engine.begin() as conn:
            for column, ddl in missing.items():
                conn.execute(text(f"ALTER TABLE sessions ADD COLUMN {column} {ddl}"))
                logger.info("Added missing column '%s' to sessions table", column)
    except Exception:
        logger.exception("Inline schema migration failed")


QUESTIONS_SEED_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data", "questions_seed.json"
)


def seed_questions(path: str = QUESTIONS_SEED_PATH) -> int:
    """Load the question bank, inserting new rows and refreshing changed text.

    Idempotent: existing rows are updated in place rather than duplicated, and
    a question removed from the seed file is deactivated rather than deleted
    so that historical sessions referencing it still resolve.
    """
    import json

    if not os.path.exists(path):
        logger.warning("Question seed file not found at %s; skipping", path)
        return 0

    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        seed = payload.get("questions", [])
    except (OSError, json.JSONDecodeError):
        logger.exception("Could not read question seed file")
        return 0

    if not seed:
        return 0

    inserted = 0
    with session_scope() as db:
        existing = {q.id: q for q in db.query(Question).all()}
        seen = set()

        for item in seed:
            qid = item.get("id")
            if not qid or not item.get("text"):
                continue
            seen.add(qid)
            row = existing.get(qid)
            if row is None:
                db.add(
                    Question(
                        id=qid,
                        text=item["text"],
                        category=item.get("category", "general"),
                        difficulty=item.get("difficulty", "medium"),
                        stakes=item.get("stakes", "interview"),
                        duration=int(item.get("duration", 60)),
                        is_active=True,
                    )
                )
                inserted += 1
            else:
                row.text = item["text"]
                row.category = item.get("category", row.category)
                row.difficulty = item.get("difficulty", row.difficulty)
                row.stakes = item.get("stakes", row.stakes)
                row.duration = int(item.get("duration", row.duration))
                row.is_active = True

        # Retired questions stay in the table so old sessions still resolve.
        for qid, row in existing.items():
            if qid not in seen and row.is_active:
                row.is_active = False
                logger.info("Deactivated question %s (no longer in seed)", qid)

    if inserted:
        logger.info("Seeded %d new question(s)", inserted)
    return inserted


MIGRATIONS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")
# Any fixed number: it only has to be the same in every process.
_MIGRATION_LOCK = 7236101


def migrate(connection) -> None:
    """Bring the schema to the newest migration on ``connection``.

    Databases created before migrations existed have most of the baseline tables
    but no version record. The baseline skips what it finds, so they are adopted
    rather than rebuilt.
    """
    from alembic import command
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", MIGRATIONS_PATH.replace("%", "%%"))
    config.attributes["connection"] = connection

    command.upgrade(config, "head")


def init_db() -> None:
    """Create or upgrade the schema. Safe to call repeatedly.

    The API and each worker all call this as they start. PostgreSQL serialises
    them with an advisory lock; on SQLite the loser of a collision retries.
    """
    for attempts_left in (2, 1, 0):
        try:
            run_safe_migrations()
            with engine.connect() as connection:
                postgres = connection.dialect.name == "postgresql"
                if postgres:
                    connection.execute(
                        text("SELECT pg_advisory_lock(:key)"), {"key": _MIGRATION_LOCK}
                    )
                    connection.commit()
                try:
                    migrate(connection)
                    connection.commit()
                finally:
                    if postgres:
                        connection.rollback()
                        connection.execute(
                            text("SELECT pg_advisory_unlock(:key)"), {"key": _MIGRATION_LOCK}
                        )
                        connection.commit()
            seed_questions()
            break
        except SQLAlchemyError:
            if not attempts_left:
                raise
            logger.info("Database setup collided with another process; retrying")
            time.sleep(1)
    logger.info("Database ready at %s", _redact(DATABASE_URL))


def _redact(url: str) -> str:
    """Hide credentials before a connection string reaches the logs."""
    if "@" in url and "//" in url:
        scheme, _, rest = url.partition("//")
        return f"{scheme}//***@{rest.rpartition('@')[2]}"
    return url


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a session that is always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope for non-request code (Celery tasks, scripts)."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
