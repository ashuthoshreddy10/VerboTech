"""Backups that restore, and alerts that arrive without leaking anything."""
import logging
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import monitoring
from jobs import backup


class TestBackup(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "live.db"
        self._sql("CREATE TABLE t (v TEXT)")
        self._sql("INSERT INTO t VALUES ('first')")
        for patcher in (
            patch.object(backup, "database_file", return_value=self.db),
            patch.dict(os.environ, {"BACKUP_DIR": str(Path(self._tmp.name) / "b"), "BACKUP_KEEP_DAYS": "14"}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _sql(self, statement):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            return conn.execute(statement).fetchall()

    def test_restore_brings_back_the_data_and_keeps_what_it_replaced(self):
        saved = backup.create()
        self._sql("UPDATE t SET v = 'second'")
        backup.restore(saved)
        self.assertEqual(self._sql("SELECT v FROM t"), [("first",)])
        backup.restore(backup.existing()[-1])
        self.assertEqual(self._sql("SELECT v FROM t"), [("second",)])

    def test_backs_up_once_a_day_and_drops_only_expired_copies(self):
        old = backup.create()
        self.assertIsNone(backup.create_if_due())
        os.utime(old, (time.time() - 30 * 86400,) * 2)
        new = backup.create_if_due()
        self.assertEqual(backup.existing(), [new])

    def test_a_damaged_database_does_not_replace_good_backups(self):
        good = backup.create()
        os.utime(good, (time.time() - 30 * 86400,) * 2)
        self.db.write_bytes(b"not a database" * 100)
        with self.assertRaises(sqlite3.DatabaseError):
            backup.create()
        self.assertEqual(list(backup.backup_dir().iterdir()), [good])


class TestAlerts(unittest.TestCase):
    def setUp(self):
        received = self.received = []

        class Receiver(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Receiver)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.log = logging.getLogger("test.alerts")
        self.log.propagate = False
        self.addCleanup(self.log.handlers.clear)

    def test_repeats_are_sent_once_and_the_message_stays_private(self):
        handler = monitoring.AlertHandler(self.url + "/topic")
        self.log.addHandler(handler)
        for _ in range(5):
            try:
                raise ValueError("I was fired from my last job")
            except ValueError:
                self.log.exception("Failed for user %s", "uid-123")
        self.log.warning("not a problem")
        handler.close()
        self.assertEqual(len(self.received), 1)
        self.assertIn("ValueError in test_operations", self.received[0])
        self.assertNotIn("fired", self.received[0])
        self.assertNotIn("uid-123", self.received[0])

    def test_discord_addresses_get_json(self):
        monitoring.post_alert(self.url + "/api/webhooks/1/abc", "hello")
        self.assertEqual(self.received, ['{"content": "hello"}'])

    def test_a_dead_alert_service_does_not_break_logging(self):
        handler = monitoring.AlertHandler("http://127.0.0.1:9/topic")
        self.log.addHandler(handler)
        self.log.error("still fine")
        handler.close()


class TestBrowserCrashReports(unittest.TestCase):
    def test_a_crash_is_logged_as_an_error_without_signing_in(self):
        from fastapi.testclient import TestClient

        import main

        client = TestClient(main.app)
        with self.assertLogs("routes.client_errors", "ERROR") as logs:
            res = client.post("/api/client-errors", json={"message": "x is undefined\nFAKE", "page": "/report/:id"})
        self.assertEqual(res.status_code, 204)
        self.assertNotIn("\n", logs.records[0].getMessage())
        self.assertEqual(client.post("/api/client-errors", json={"message": "x" * 301}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
