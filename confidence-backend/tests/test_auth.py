"""Authentication and rate-limiting tests.

Covers the P0 holes these were written to close:

* every data endpoint rejects an unauthenticated caller
* a valid token for account A cannot read or write account B's data
* a client-supplied ``user_id`` never overrides the verified token's uid
* the WebSocket refuses to process anything before it is authenticated
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_auth.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from fastapi import Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from auth import AuthError, AuthenticatedUser, get_current_user, verify_id_token  # noqa: E402
from db import init_db  # noqa: E402
from rate_limit import ConcurrencyLimiter, TokenBucketLimiter  # noqa: E402

ALICE = AuthenticatedUser(uid="alice-uid", email="alice@example.com")
BOB = AuthenticatedUser(uid="bob-uid", email="bob@example.com")


def _session_payload(user_id: str = "whoever") -> dict:
    return {
        "user_id": user_id,
        "question_id": "q_casual_01",
        "scenario_title": "Test",
        "category": "casual",
        "difficulty": "low",
        "mode": "voice",
        "duration": 60,
        "silence_count": 0,
        "silence_ratio": 0.0,
        "eye_contact": "Disabled",
        "expressiveness": "Disabled",
        "confidence_score": 88.0,
        "delta_score": 0.0,
    }


class TestTokenVerification(unittest.TestCase):
    """Unit-level checks on the verifier itself."""

    def test_empty_token_rejected(self):
        with self.assertRaises(AuthError):
            verify_id_token("")

    def test_malformed_token_rejected(self):
        with self.assertRaises(AuthError):
            verify_id_token("not-a-real-jwt")

    def test_clock_skew_tolerance_is_applied(self):
        """Regression: a server clock trailing Google's must not reject tokens.

        google-auth defaults to zero tolerance, so a machine a few seconds slow
        rejected every real Firebase token with "Token used too early". This
        asserts the tolerance is actually passed through to the verifier.
        """
        import auth as auth_module

        self.assertGreaterEqual(auth_module.AUTH_CLOCK_SKEW_SEC, 30)

        captured = {}

        def _fake_verify(token, request, audience=None, clock_skew_in_seconds=0):
            captured["skew"] = clock_skew_in_seconds
            return {"sub": "someone", "email": "a@b.c"}

        with patch("auth.FIREBASE_PROJECT_ID", "test-project"), patch(
            "auth._DEV_BYPASS_TOKEN", ""
        ), patch("auth.google_id_token.verify_firebase_token", _fake_verify):
            user = verify_id_token("a.real.token")

        self.assertEqual(user.uid, "someone")
        self.assertEqual(captured["skew"], auth_module.AUTH_CLOCK_SKEW_SEC)

    def test_the_test_sign_in_cannot_run_in_production(self):
        from auth import check_bypass

        for environment in ("production", "", "staging"):
            with self.assertRaises(RuntimeError):
                check_bypass("token", environment)
        check_bypass("token", "test")
        check_bypass("", "production")

    def test_missing_project_id_fails_closed(self):
        """A misconfigured server must reject, never accept unverified tokens."""
        with patch("auth.FIREBASE_PROJECT_ID", ""), patch("auth._DEV_BYPASS_TOKEN", ""):
            with self.assertRaises(AuthError):
                verify_id_token("anything.at.all")


class TestRestEndpointAuth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(main.app)

    def tearDown(self):
        main.app.dependency_overrides.clear()

    def _as(self, user: AuthenticatedUser):
        main.app.dependency_overrides[get_current_user] = lambda: user

    # ---------------------------------------------------------- unauthenticated

    def test_public_endpoints_stay_open(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_create_session_requires_auth(self):
        res = self.client.post("/api/sessions", json=_session_payload())
        self.assertEqual(res.status_code, 401)

    def test_read_history_requires_auth(self):
        self.assertEqual(self.client.get("/api/sessions/alice-uid").status_code, 401)

    def test_submit_feedback_requires_auth(self):
        res = self.client.post(
            "/api/feedback",
            json={"session_id": 1, "user_id": "alice-uid", "perceived_score": 80, "ai_score": 80},
        )
        self.assertEqual(res.status_code, 401)

    def test_ai_feedback_requires_auth(self):
        """The LLM endpoint costs money per call, so it must not be open."""
        res = self.client.post("/api/ai-feedback", json={"questionPrompt": "hi"})
        self.assertEqual(res.status_code, 401)

    def test_garbage_bearer_token_rejected(self):
        res = self.client.get(
            "/api/sessions/alice-uid", headers={"Authorization": "Bearer garbage"}
        )
        self.assertEqual(res.status_code, 401)

    # -------------------------------------------------------------- authorised

    def test_authenticated_user_can_write_and_read_own_history(self):
        self._as(ALICE)
        created = self.client.post("/api/sessions", json=_session_payload(ALICE.uid))
        self.assertEqual(created.status_code, 201)

        history = self.client.get(f"/api/sessions/{ALICE.uid}")
        self.assertEqual(history.status_code, 200)
        self.assertTrue(any(s["questionId"] == "q_casual_01" for s in history.json()))

    def test_cannot_read_another_users_history(self):
        """A valid token for Bob must not unlock Alice's history."""
        self._as(BOB)
        res = self.client.get(f"/api/sessions/{ALICE.uid}")
        self.assertEqual(res.status_code, 403)

    def test_client_supplied_user_id_cannot_forge_ownership(self):
        """Posting as Bob with alice-uid in the body must store it under Bob."""
        self._as(BOB)
        res = self.client.post("/api/sessions", json=_session_payload(ALICE.uid))
        self.assertEqual(res.status_code, 201)
        session_id = res.json()["session_id"]

        # It landed in Bob's history...
        bob_history = self.client.get(f"/api/sessions/{BOB.uid}").json()
        self.assertIn(session_id, [s["id"] for s in bob_history])

        # ...and not in Alice's.
        self._as(ALICE)
        alice_history = self.client.get(f"/api/sessions/{ALICE.uid}").json()
        self.assertNotIn(session_id, [s["id"] for s in alice_history])


class TestWebSocketAuth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(main.app)

    def _drain_until_close(self, ws):
        """Read frames until the server closes, returning what it sent."""
        frames = []
        try:
            while True:
                frames.append(json.loads(ws.receive_text()))
        except Exception:
            pass
        return frames

    def test_audio_before_authentication_is_refused(self):
        """Binary audio sent before a hello must not be processed."""
        with self.client.websocket_connect("/ws/stream/test-a") as ws:
            ready = json.loads(ws.receive_text())
            self.assertEqual(ready["type"], "ready")
            ws.send_bytes(b"\x00" * 4096)
            frames = self._drain_until_close(ws)
        self.assertTrue(
            any(f.get("code") == "auth_required" for f in frames),
            f"expected an auth_required error, got {frames}",
        )

    def test_hello_without_token_is_refused(self):
        with self.client.websocket_connect("/ws/stream/test-b") as ws:
            json.loads(ws.receive_text())  # ready
            ws.send_text(json.dumps({"type": "hello", "sample_rate": 16000}))
            frames = self._drain_until_close(ws)
        self.assertTrue(
            any(f.get("code") == "unauthorized" for f in frames),
            f"expected an unauthorized error, got {frames}",
        )

    def test_hello_with_invalid_token_is_refused(self):
        with self.client.websocket_connect("/ws/stream/test-c") as ws:
            json.loads(ws.receive_text())  # ready
            ws.send_text(json.dumps({"type": "hello", "id_token": "bogus"}))
            frames = self._drain_until_close(ws)
        self.assertTrue(any(f.get("code") == "unauthorized" for f in frames))

    def test_valid_token_is_accepted(self):
        with patch("main.verify_id_token", return_value=ALICE):
            with self.client.websocket_connect("/ws/stream/test-d") as ws:
                json.loads(ws.receive_text())  # ready
                ws.send_text(
                    json.dumps({"type": "hello", "id_token": "good", "sample_rate": 16000})
                )
                ack = json.loads(ws.receive_text())
        self.assertEqual(ack["type"], "hello_ack")
        self.assertEqual(ack["input_rate"], 16000)

    def test_finish_scores_under_the_token_uid_not_the_claimed_one(self):
        """The uid handed to the scorer comes from the token, not the payload."""
        captured = {}

        async def _fake_analysis(state, user_id, is_onboarding, mode, question_prompt=""):
            captured["user_id"] = user_id
            captured["question_prompt"] = question_prompt
            return {"valid": False, "status": "insufficient_speech", "communication_score": None}

        with patch("main.verify_id_token", return_value=ALICE), patch(
            "main._run_final_analysis", side_effect=_fake_analysis
        ):
            with self.client.websocket_connect("/ws/stream/test-e") as ws:
                json.loads(ws.receive_text())  # ready
                ws.send_text(json.dumps({"type": "hello", "id_token": "good"}))
                json.loads(ws.receive_text())  # hello_ack
                ws.send_text(
                    json.dumps({"action": "finish", "user_id": BOB.uid, "mode": "voice"})
                )
                self._drain_until_close(ws)

        self.assertEqual(
            captured.get("user_id"),
            ALICE.uid,
            "the scorer must receive the authenticated uid, not the client's claim",
        )


class TestRateLimiters(unittest.TestCase):
    def test_token_bucket_blocks_past_the_limit(self):
        bucket = TokenBucketLimiter(max_events=2, per_seconds=60)
        self.assertTrue(bucket.allow("u"))
        self.assertTrue(bucket.allow("u"))
        self.assertFalse(bucket.allow("u"))

    def test_token_bucket_is_per_key(self):
        bucket = TokenBucketLimiter(max_events=1, per_seconds=60)
        self.assertTrue(bucket.allow("a"))
        self.assertFalse(bucket.allow("a"))
        self.assertTrue(bucket.allow("b"))

    def test_token_bucket_window_expires(self):
        bucket = TokenBucketLimiter(max_events=1, per_seconds=0.05)
        self.assertTrue(bucket.allow("u"))
        self.assertFalse(bucket.allow("u"))
        import time

        time.sleep(0.08)
        self.assertTrue(bucket.allow("u"))

    def test_concurrency_limiter_acquire_and_release(self):
        limiter = ConcurrencyLimiter(max_concurrent=2)
        self.assertTrue(limiter.try_acquire("u"))
        self.assertTrue(limiter.try_acquire("u"))
        self.assertFalse(limiter.try_acquire("u"))
        limiter.release("u")
        self.assertTrue(limiter.try_acquire("u"))

    def test_release_never_goes_negative(self):
        limiter = ConcurrencyLimiter(max_concurrent=1)
        limiter.release("never-acquired")
        self.assertTrue(limiter.try_acquire("never-acquired"))


class TestRateLimitStoreOutage(unittest.TestCase):
    def test_the_api_survives_redis_dying_and_still_limits(self):
        from fastapi import FastAPI
        from limits.storage import MemoryStorage
        from slowapi import _rate_limit_exceeded_handler
        from slowapi.errors import RateLimitExceeded

        import rate_limit

        class DyingStore(MemoryStorage):
            dead = False

            def incr(self, *args, **kwargs):
                if self.dead:
                    raise ConnectionError("redis is gone")
                return super().incr(*args, **kwargs)

            def check(self):
                return not self.dead

        with patch.object(rate_limit, "_limiter_storage_uri", return_value="async+x://"), patch(
            "slowapi.extension.storage_from_string", return_value=DyingStore()
        ):
            limiter = rate_limit._build_limiter()
        store = limiter._storage
        self.assertIsInstance(store, DyingStore)

        app = FastAPI()
        app.state.limiter = limiter
        app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

        @app.get("/x")
        @limiter.limit("2/minute")
        def x(request: Request):
            return {}

        client = TestClient(app, raise_server_exceptions=False)
        self.assertEqual(client.get("/x").status_code, 200)
        store.dead = True
        self.assertEqual([client.get("/x").status_code for _ in range(3)], [200, 200, 429])


if __name__ == "__main__":
    unittest.main()
