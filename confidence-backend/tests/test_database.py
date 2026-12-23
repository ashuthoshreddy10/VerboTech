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
    """``create_all`` never adds a column to a table that already exists."""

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


class TestStartupCollision(unittest.TestCase):
    """The API and workers can all create the schema at the same moment."""

    def _run(self, failures):
        import db
        from unittest.mock import patch
        from sqlalchemy.exc import OperationalError

        clash = OperationalError("CREATE TABLE", {}, Exception("already exists"))
        with patch.object(db.time, "sleep"), patch.object(
            db.Base.metadata, "create_all", side_effect=[clash] * failures + [None]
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
