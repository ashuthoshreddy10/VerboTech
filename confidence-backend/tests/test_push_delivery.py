"""End-to-end push delivery against a mock push service.

Headless Chromium will not grant notification permission, so the browser half
of this feature cannot be driven automatically. What *can* be verified - and
is the part this codebase is actually responsible for - is everything from a
stored subscription to an encrypted, VAPID-signed HTTP request arriving at a
push endpoint:

    subscription row -> due logic -> payload -> AES-GCM encryption
    -> VAPID signature -> POST to the endpoint

A real browser subscription is simulated with a genuine P-256 keypair, which
is exactly what the Push API hands out.

    python -m unittest tests.test_push_delivery
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_push_delivery.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")
# A real keypair so the VAPID signature is genuinely produced and verifiable.
os.environ.setdefault(
    "VAPID_PUBLIC_KEY",
    "BCgTqUUoQ5yBHMoAZc90UYoTXcKyFmpU3YTYwZZMjNgol28M2Zrzb_hzOi_2m78ElEO214HMFsY4GEWFV5QCyK4",
)
os.environ.setdefault("VAPID_PRIVATE_KEY", "6UO9I7z9JWGXIZiyUf1Lyi2S-y16-RyNAd-_XIYi-TI")

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

import notifications  # noqa: E402
from db import PushSubscription, UserStreak, init_db, session_scope  # noqa: E402


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_browser_subscription_keys() -> tuple[str, str]:
    """Produce (p256dh, auth) exactly as a browser's PushSubscription would."""
    key = ec.generate_private_key(ec.SECP256R1())
    p256dh = _b64url(
        key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
    )
    auth = _b64url(os.urandom(16))  # 16-byte auth secret, per RFC 8291
    return p256dh, auth


class _PushHandler(BaseHTTPRequestHandler):
    received = []

    def do_POST(self):  # noqa: N802 - required by BaseHTTPRequestHandler
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        _PushHandler.received.append(
            {
                "path": self.path,
                "headers": dict(self.headers),
                "body_len": len(body),
                "body": body,
            }
        )
        self.send_response(201)
        self.end_headers()

    def log_message(self, *args):
        pass  # keep the test output clean


class TestPushDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.server = HTTPServer(("127.0.0.1", 0), _PushHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _PushHandler.received.clear()
        self.endpoint = f"http://127.0.0.1:{self.port}/push/test-endpoint"
        p256dh, auth = make_browser_subscription_keys()
        with session_scope() as db:
            db.query(PushSubscription).delete()
            db.query(UserStreak).delete()
            db.add(
                PushSubscription(
                    endpoint=self.endpoint,
                    user_id="push-user",
                    p256dh=p256dh,
                    auth=auth,
                    tz_offset_minutes=0,
                    failure_count=0,
                )
            )

    def test_notification_is_encrypted_and_signed(self):
        """The push service must receive ciphertext with a VAPID header."""
        with session_scope() as db:
            sub = db.query(PushSubscription).first()
            outcome = notifications.send_push(sub, {"title": "Hi", "body": "Test"})

        self.assertEqual(outcome, "sent")
        self.assertEqual(len(_PushHandler.received), 1)

        sent = _PushHandler.received[0]
        headers = {k.lower(): v for k, v in sent["headers"].items()}

        # VAPID identifies the sender to the push service.
        self.assertIn("authorization", headers)
        self.assertTrue(headers["authorization"].startswith("vapid"), headers["authorization"][:20])

        # RFC 8291: the body is AES128GCM ciphertext, not readable JSON.
        self.assertEqual(headers.get("content-encoding"), "aes128gcm")
        self.assertGreater(sent["body_len"], 0)
        self.assertNotIn(b"Test", sent["body"], "payload must not be sent in clear text")

    def test_evening_run_sends_to_a_user_whose_streak_is_at_risk(self):
        yesterday = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
        with session_scope() as db:
            db.add(
                UserStreak(
                    user_id="push-user",
                    current_streak=4,
                    longest_streak=4,
                    last_practice_date=yesterday,
                    total_sessions=4,
                )
            )

        evening = dt.datetime.now(dt.timezone.utc).replace(hour=19, minute=0)
        run = notifications.run_streak_reminders(now=evening)

        self.assertEqual(run.sent, 1, run.as_dict())
        self.assertEqual(len(_PushHandler.received), 1)

    def test_second_run_the_same_day_sends_nothing(self):
        """Nobody is nudged twice in one local day."""
        yesterday = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
        with session_scope() as db:
            db.add(
                UserStreak(
                    user_id="push-user",
                    current_streak=4,
                    longest_streak=4,
                    last_practice_date=yesterday,
                    total_sessions=4,
                )
            )

        evening = dt.datetime.now(dt.timezone.utc).replace(hour=19, minute=0)
        first = notifications.run_streak_reminders(now=evening)
        second = notifications.run_streak_reminders(now=evening)

        self.assertEqual(first.sent, 1)
        self.assertEqual(second.sent, 0)
        self.assertEqual(second.skipped_already_notified, 1)
        self.assertEqual(len(_PushHandler.received), 1)

    def test_user_who_already_practised_is_not_nudged(self):
        with session_scope() as db:
            db.add(
                UserStreak(
                    user_id="push-user",
                    current_streak=4,
                    longest_streak=4,
                    last_practice_date=dt.datetime.now(dt.timezone.utc).date(),
                    total_sessions=4,
                )
            )

        evening = dt.datetime.now(dt.timezone.utc).replace(hour=19, minute=0)
        run = notifications.run_streak_reminders(now=evening)

        self.assertEqual(run.sent, 0)
        self.assertEqual(run.skipped_not_due, 1)
        self.assertEqual(_PushHandler.received, [])

    def test_nothing_is_sent_at_3am(self):
        yesterday = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
        with session_scope() as db:
            db.add(
                UserStreak(
                    user_id="push-user",
                    current_streak=4,
                    longest_streak=4,
                    last_practice_date=yesterday,
                    total_sessions=4,
                )
            )

        night = dt.datetime.now(dt.timezone.utc).replace(hour=3, minute=0)
        run = notifications.run_streak_reminders(now=night)

        self.assertEqual(run.sent, 0)
        self.assertEqual(run.skipped_wrong_hour, 1)
        self.assertEqual(_PushHandler.received, [])

    def test_gone_endpoint_is_removed(self):
        """A 410 from the push service means the subscription is dead."""

        class _GoneHandler(_PushHandler):
            def do_POST(self):  # noqa: N802
                # The request body MUST be drained before replying. Closing the
                # connection with an unread encrypted payload still buffered
                # makes the client see a connection reset rather than the 410,
                # which surfaces as "failed" instead of "expired" - and made
                # this test fail about three runs in four.
                length = int(self.headers.get("Content-Length", 0))
                if length:
                    self.rfile.read(length)
                self.send_response(410)
                self.send_header("Content-Length", "0")
                self.end_headers()

        gone_server = HTTPServer(("127.0.0.1", 0), _GoneHandler)
        thread = threading.Thread(target=gone_server.serve_forever, daemon=True)
        thread.start()
        try:
            dead_endpoint = f"http://127.0.0.1:{gone_server.server_address[1]}/dead"
            p256dh, auth = make_browser_subscription_keys()
            yesterday = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
            with session_scope() as db:
                db.query(PushSubscription).delete()
                db.add(
                    PushSubscription(
                        endpoint=dead_endpoint,
                        user_id="push-user",
                        p256dh=p256dh,
                        auth=auth,
                        tz_offset_minutes=0,
                        failure_count=0,
                    )
                )
                db.add(
                    UserStreak(
                        user_id="push-user",
                        current_streak=2,
                        longest_streak=2,
                        last_practice_date=yesterday,
                        total_sessions=2,
                    )
                )

            evening = dt.datetime.now(dt.timezone.utc).replace(hour=19, minute=0)
            run = notifications.run_streak_reminders(now=evening)

            self.assertEqual(run.expired, 1, run.as_dict())
            with session_scope() as db:
                self.assertEqual(
                    db.query(PushSubscription)
                    .filter(PushSubscription.endpoint == dead_endpoint)
                    .count(),
                    0,
                    "a gone endpoint must be deleted, not retried forever",
                )
        finally:
            gone_server.shutdown()
            gone_server.server_close()


if __name__ == "__main__":
    unittest.main()
