"""Scoring must survive a broken message broker.

Regression tests for a bug that only appeared once the ``redis`` package was
installed: before that, ``.delay()`` failed instantly with an AttributeError
and the API fell straight through to in-process scoring. With redis present,
Celery instead *retried a dead broker twenty times*, so every session finish
hung for ~30s and the client timed out waiting for a score that had been
computed perfectly well.

Three states have to behave:

===========================  ===========================================
broker down                  skip Celery immediately, score in-process
broker up, no worker         dispatch, give up at the ceiling, score in-process
broker up, worker consuming   offload to the worker
===========================  ===========================================
"""
from __future__ import annotations

import os
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_broker.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from workers.celery_app import broker_is_reachable  # noqa: E402


class TestBrokerPreflight(unittest.TestCase):
    """The cheap connectivity probe that avoids Celery's slow failure path."""

    def test_reports_false_when_nothing_is_listening(self):
        # Port 1 is reserved and never has a listener.
        with patch("workers.celery_app.REDIS_URL", "redis://127.0.0.1:1/0"):
            self.assertFalse(broker_is_reachable(timeout=1.0))

    def test_reports_true_when_something_is_listening(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        try:
            with patch("workers.celery_app.REDIS_URL", f"redis://127.0.0.1:{port}/0"):
                self.assertTrue(broker_is_reachable(timeout=2.0))
        finally:
            listener.close()

    def test_is_fast_when_the_broker_is_down(self):
        """The whole point: failing must cost milliseconds, not half a minute.

        Celery's own path took ~30s to give up, which is what made a dead
        broker look like a broken app.
        """
        import time

        with patch("workers.celery_app.REDIS_URL", "redis://127.0.0.1:1/0"):
            start = time.monotonic()
            broker_is_reachable(timeout=1.0)
            elapsed = time.monotonic() - start

        self.assertLess(elapsed, 3.0, f"pre-flight took {elapsed:.1f}s; it must fail fast")

    def test_malformed_broker_url_does_not_raise(self):
        """A bad REDIS_URL must degrade to "unreachable", not crash scoring."""
        with patch("workers.celery_app.REDIS_URL", "not-a-url"):
            self.assertFalse(broker_is_reachable(timeout=1.0))


class TestDispatchCeiling(unittest.TestCase):
    def test_ceiling_exceeds_the_result_timeout(self):
        """The hard ceiling must not fire before a healthy worker's window.

        If the ceiling were tighter than the result timeout, a slow-but-working
        worker would be abandoned and its result discarded in favour of
        redundant in-process scoring.
        """
        import main

        self.assertGreater(main.CELERY_DISPATCH_CEILING_SEC, main.CELERY_RESULT_TIMEOUT_SEC)


if __name__ == "__main__":
    unittest.main()
