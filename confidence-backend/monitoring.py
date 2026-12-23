"""Tell someone when the service breaks.

Two independent channels, both off until configured and both free to start:

- ``SENTRY_DSN``: full crash reports, grouped and searchable, with email.
- ``ALERT_URL``: a short push message for each new problem. Works with an
  ntfy.sh topic, which needs no account, or a Discord webhook.
  ``python -m jobs.setup_alerts`` creates a topic.

Alerts name the place that failed and the type of error, never the logged text:
that can hold a user id or a piece of someone's answer.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
import time
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

REPEAT_AFTER = 3600.0  # the same problem is announced once an hour
MAX_PER_HOUR = 20


def post_alert(url: str, text: str) -> None:
    """Send one message, raising if it was not accepted."""
    if urlparse(url).path.startswith("/api/webhooks/"):
        response = requests.post(url, json={"content": text}, timeout=5)
    else:
        response = requests.post(url, data=text.encode("utf-8"), timeout=5)
    response.raise_for_status()


class AlertHandler(logging.Handler):
    """Turns ERROR log records into alerts, off the thread that logged them."""

    def __init__(self, url: str) -> None:
        super().__init__(level=logging.ERROR)
        self.url = url
        self._lock_seen = threading.Lock()
        self._seen: dict[str, float] = {}
        self._queue: queue.Queue[str] = queue.Queue(maxsize=MAX_PER_HOUR)
        self._thread: threading.Thread | None = None

    def emit(self, record: logging.LogRecord) -> None:
        if record.name == __name__:
            return  # a failed alert must not raise another
        text = describe(record)
        now = time.monotonic()
        with self._lock_seen:
            self._seen = {k: t for k, t in self._seen.items() if now - t < REPEAT_AFTER}
            if text in self._seen or len(self._seen) >= MAX_PER_HOUR:
                return
            self._seen[text] = now
            # Started on first use, so it exists in forked Celery workers too.
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._send, name="alerts", daemon=True)
                self._thread.start()
        try:
            self._queue.put_nowait(text)
        except queue.Full:
            pass

    def _send(self) -> None:
        while True:
            text = self._queue.get()
            try:
                post_alert(self.url, text)
            except Exception as err:
                logger.warning("Alert could not be sent (%s)", type(err).__name__)
            finally:
                self._queue.task_done()

    def close(self) -> None:
        """Give short-lived jobs a moment to deliver before they exit."""
        deadline = time.monotonic() + 6
        while self._queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.05)
        super().close()


def describe(record: logging.LogRecord) -> str:
    error = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else "Error"
    label = os.getenv("ALERT_LABEL", "Server")
    return f"{label}: {error} in {record.module}.{record.funcName} (line {record.lineno}). See the logs."


def install_alerts() -> None:
    """Attach the alert handler to the root logger. Safe to call repeatedly."""
    url = os.getenv("ALERT_URL", "").strip()
    root = logging.getLogger()
    if url and not any(isinstance(h, AlertHandler) for h in root.handlers):
        root.addHandler(AlertHandler(url))


def init_error_tracking() -> None:
    """Report crashes to Sentry when SENTRY_DSN is set.

    Request bodies and local variables are withheld: here they contain
    transcripts, resumes and audio.
    """
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        return
    import sentry_sdk

    sentry_sdk.init(
        dsn=dsn,
        environment=os.getenv("ENVIRONMENT", "production"),
        max_request_body_size="never",
        data_collection={
            "user_info": False,
            "http_bodies": [],
            "stack_frame_variables": False,
            "database_query_data": False,
            "queues": False,
        },
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0")),
    )


def start_monitoring() -> None:
    init_error_tracking()
    install_alerts()
