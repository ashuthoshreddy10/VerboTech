"""Portability of the persistence layer across SQLite and PostgreSQL.

SQLite is forgiving in ways PostgreSQL is not, so a schema that works in
development can still be wrong in production. These tests pin the three
differences that actually bit:

* a provider's ``postgres://`` URL, which SQLAlchemy 2 refuses outright
* naive timestamp columns, which cannot be compared with the timezone-aware
  datetimes the daily challenge window and the reminder scheduler are built
  from
* the additive migration, which used ``PRAGMA table_info`` and so silently did
  nothing on PostgreSQL - where ``create_all`` does not add columns to a table
  that already exists

Run against either backend:

    python -m unittest tests.test_database
    DATABASE_URL=postgresql+psycopg://... python -m unittest tests.test_database
"""
from __future__ import annotations

import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_database.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from sqlalchemy import DateTime, inspect, text  # noqa: E402

import db as db_module  # noqa: E402
from db import (  # noqa: E402
    Base,
    SessionData,
    _redact,
    engine,
    init_db,
    normalize_database_url,
    run_safe_migrations,
    session_scope,
)


class TestUrlNormalisation(unittest.TestCase):
    """Managed providers hand out URLs SQLAlchemy 2 will not accept."""

    def test_heroku_style_scheme_is_rewritten(self):
        self.assertEqual(
            normalize_database_url("postgres://u:p@host:5432/dbname"),
            "postgresql+psycopg://u:p@host:5432/dbname",
        )

    def test_bare_postgresql_is_pinned_to_psycopg3(self):
        """Otherwise SQLAlchemy resolves psycopg2, which is not installed."""
        self.assertEqual(
            normalize_database_url("postgresql://u:p@host:5432/dbname"),
            "postgresql+psycopg://u:p@host:5432/dbname",
        )

    def test_an_explicit_driver_is_left_alone(self):
        url = "postgresql+psycopg://u:p@host:5432/dbname"
        self.assertEqual(normalize_database_url(url), url)

    def test_sqlite_is_untouched(self):
        self.assertEqual(
            normalize_database_url("sqlite:///./confidence.db"),
            "sqlite:///./confidence.db",
        )

    def test_a_password_never_reaches_the_logs(self):
        redacted = _redact("postgresql+psycopg://user:hunter2@db.example.com:5432/verbotech")
        self.assertNotIn("hunter2", redacted)
        self.assertNotIn("user", redacted)
        self.assertIn("db.example.com", redacted)


class TestTimestampsAreTimezoneAware(unittest.TestCase):
    """Every stored timestamp is UTC, so every column must say so.

    On PostgreSQL a bare ``DateTime`` is TIMESTAMP WITHOUT TIME ZONE: the
    offset is dropped on write and the value read back cannot be compared
    with an aware datetime.
    """

    def test_no_model_declares_a_naive_timestamp(self):
        naive = []
        for table in Base.metadata.tables.values():
            for column in table.columns:
                if isinstance(column.type, DateTime) and not column.type.timezone:
                    naive.append(f"{table.name}.{column.name}")

        self.assertEqual(
            naive,
            [],
            "these columns would lose their UTC offset on PostgreSQL; "
            "declare them with the UtcDateTime type in db.py",
        )

    def test_a_timezone_aware_window_query_runs(self):
        """The shape of the daily-challenge recency filter in main.py."""
        init_db()
        now = datetime.datetime.now(datetime.timezone.utc)
        with session_scope() as session:
            # Must not raise: on a naive column PostgreSQL rejects or silently
            # shifts the comparison against these aware bounds.
            session.query(SessionData.question_id).filter(
                SessionData.user_id == "tz-probe",
                SessionData.timestamp >= now - datetime.timedelta(days=14),
                SessionData.timestamp < now,
            ).all()


class TestAdditiveMigration(unittest.TestCase):
    """Databases older than the first migration can be missing columns."""

    def test_a_dropped_column_is_restored(self):
        init_db()
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE sessions DROP COLUMN delta_score"))

        self.assertNotIn(
            "delta_score",
            {c["name"] for c in inspect(engine).get_columns("sessions")},
        )

        run_safe_migrations()

        self.assertIn(
            "delta_score",
            {c["name"] for c in inspect(engine).get_columns("sessions")},
            "an upgraded deployment would fail on the first query touching it",
        )

    def test_running_it_twice_changes_nothing(self):
        init_db()
        before = {c["name"] for c in inspect(engine).get_columns("sessions")}
        run_safe_migrations()
        run_safe_migrations()
        after = {c["name"] for c in inspect(engine).get_columns("sessions")}
        self.assertEqual(before, after)

    def test_it_is_not_sqlite_only(self):
        """Regression: the PRAGMA version was a silent no-op on PostgreSQL."""
        with open(db_module.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn(
            "PRAGMA table_info(sessions)",
            source,
            "introspection must go through SQLAlchemy so it runs on both backends",
        )


class TestMigrations(unittest.TestCase):
    """Run against a scratch file: these need a database in a known old state."""

    def setUp(self):
        import os
        import tempfile
        from sqlalchemy import create_engine

        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        self.engine = create_engine(f"sqlite:///{self.path}")

    def tearDown(self):
        import os

        self.engine.dispose()
        os.unlink(self.path)

    def _migrate(self):
        with self.engine.connect() as connection:
            db_module.migrate(connection)
            connection.commit()

    def test_an_empty_database_matches_the_models(self):
        from alembic.autogenerate import compare_metadata
        from alembic.migration import MigrationContext

        self._migrate()
        with self.engine.connect() as connection:
            diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        self.assertEqual(diff, [], "a model changed without a migration")

    def test_a_database_from_before_migrations_keeps_its_rows(self):
        self._migrate()
        with self.engine.begin() as conn:
            # Back to the old shape: no version record, no new columns.
            conn.execute(text("DROP TABLE alembic_version"))
            conn.execute(text("DROP TABLE questions"))
            for table in set(inspect(conn).get_table_names()) & {
                "claims", "claim_links", "reasoning_graphs", "answer_arenas", "skill_mastery",
                "training_runs", "behaviour_snapshots", "benchmark_items", "benchmark_ratings",
                "feedback_events", "user_preferences", "benchmark_assignments", "pilot_members",
                "pilot_feedback", "usage_events",
            }:
                conn.execute(text(f"DROP TABLE {table}"))
            conn.execute(text("DROP INDEX uq_sessions_stream"))
            for table, column in (
                ("sessions", "stream_id"), ("sessions", "score_version"), ("sessions", "legacy_score"), ("sessions", "claims_checked"),
                ("user_baselines", "score_version"),
                ("session_feedbacks", "verified"), ("session_feedbacks", "score_version"),
            ):
                conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
            conn.execute(text(
                "INSERT INTO sessions (id, user_id, confidence_score, source) VALUES (1, 'a', 71.5, 'server')"
            ))
            conn.execute(text(
                "INSERT INTO session_feedbacks (session_id, user_id, ai_score, perceived_score) "
                "VALUES (1, 'a', 72, 60), (1, 'b', 72, 0), (1, 'a', 5, 100)"
            ))
        self._migrate()
        self._migrate()  # idempotent
        with self.engine.connect() as conn:
            row = conn.execute(text("SELECT confidence_score, legacy_score, score_version FROM sessions")).one()
            verified = conn.execute(text("SELECT verified FROM session_feedbacks ORDER BY id")).scalars().all()
            self.assertIn("questions", inspect(conn).get_table_names())
        self.assertEqual(tuple(row), (71.5, 71.5, 1))
        self.assertEqual([bool(v) for v in verified], [True, False, False], "only the owner's real score counts")


class TestStartupCollision(unittest.TestCase):
    """The API and workers can all create the schema at the same moment."""

    def _run(self, failures):
        import db
        from unittest.mock import patch
        from sqlalchemy.exc import OperationalError

        clash = OperationalError("CREATE TABLE", {}, Exception("already exists"))
        with patch.object(db.time, "sleep"), patch.object(
            db, "migrate", side_effect=[clash] * failures + [None]
        ) as create:
            db.init_db()
        return create.call_count

    def test_a_collision_is_retried(self):
        self.assertEqual(self._run(1), 2)

    def test_a_broken_database_still_fails(self):
        from sqlalchemy.exc import OperationalError

        with self.assertRaises(OperationalError):
            self._run(3)


if __name__ == "__main__":
    unittest.main()
