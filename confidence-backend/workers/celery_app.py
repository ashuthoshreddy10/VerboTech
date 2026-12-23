"""Celery application.

Celery is an optional dependency: a single-container deployment with no Redis
still works, because the API falls back to scoring in a threadpool. When the
package is missing, a stub whose ``delay`` raises is installed so that fallback
path is taken deterministically instead of by accident.
"""
from __future__ import annotations

import logging
import os
import socket
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
TASK_TIME_LIMIT = int(os.getenv("CELERY_TASK_TIME_LIMIT", "120"))
TASK_SOFT_TIME_LIMIT = int(os.getenv("CELERY_TASK_SOFT_TIME_LIMIT", "100"))


def broker_is_reachable(timeout: float = 1.0) -> bool:
    """Cheap TCP pre-flight against the broker.

    Celery's own failure path for an unreachable broker is slow - the publish
    blocks, then the result backend reconnects several times - so a dead Redis
    stalled every session finish for ~30s before the fallback ran. A plain
    socket connect answers "is anything listening?" in milliseconds, which is
    all that is needed to decide between dispatching and scoring in-process.

    Deliberately only a connectivity probe: a Redis that accepts connections
    but misbehaves is still handled by the timeout ceiling around the dispatch.
    """
    try:
        parsed = urlparse(REDIS_URL)
    except ValueError:
        logger.warning("REDIS_URL is not parseable; treating broker as unreachable")
        return False

    # A URL that yields no host is a misconfiguration, not localhost. Defaulting
    # to 127.0.0.1 here would mask the typo and, worse, silently dispatch work
    # to whatever unrelated Redis happens to be running on the machine.
    if not parsed.hostname:
        logger.warning(
            "REDIS_URL %r has no host; treating broker as unreachable", REDIS_URL
        )
        return False

    port = parsed.port or 6379

    try:
        with socket.create_connection((parsed.hostname, port), timeout=timeout):
            return True
    except OSError:
        return False


class BrokerUnavailable(RuntimeError):
    """Raised by the stub so callers fall back to in-process execution."""


class _StubTask:
    """Mimics the parts of ``celery.Task`` that this codebase relies on."""

    def __init__(self, func):
        self._func = func
        self.__name__ = getattr(func, "__name__", "task")
        self.__doc__ = func.__doc__

    def __call__(self, *args, **kwargs):
        return self._func(*args, **kwargs)

    def delay(self, *args, **kwargs):
        raise BrokerUnavailable(
            "Celery is not installed; run the task in-process instead."
        )

    def apply_async(self, *args, **kwargs):
        raise BrokerUnavailable(
            "Celery is not installed; run the task in-process instead."
        )


class _StubCeleryApp:
    def task(self, *_args, **_kwargs):
        def decorator(func):
            return _StubTask(func)

        return decorator


try:
    from celery import Celery
    from celery.signals import after_setup_logger, worker_process_init

    from monitoring import start_monitoring

    celery_app = Celery(
        "verbo_workers",
        broker=REDIS_URL,
        backend=REDIS_URL,
        include=["workers.tasks"],
    )
    celery_app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_time_limit=TASK_TIME_LIMIT,
        task_soft_time_limit=TASK_SOFT_TIME_LIMIT,
        task_acks_late=True,
        # Celery documents a 4 second limit for a child to come up. Ours
        # load Whisper and, on a new machine, compile the pitch tracker in turn.
        worker_proc_alive_timeout=300,
        worker_prefetch_multiplier=1,  # scoring is CPU-heavy; do not hoard tasks
        broker_connection_retry_on_startup=True,
        broker_transport_options={"visibility_timeout": TASK_TIME_LIMIT + 60},
        result_expires=3600,
        # Producer side: fail fast when the broker is down so the API can fall
        # back to in-process scoring instead of retrying inside the request.
        task_publish_retry=False,
        broker_connection_max_retries=0,
        broker_connection_timeout=3.0,
        # The RESULT BACKEND retries independently of the broker settings
        # above - celery.backends.redis defaults to 20 reconnect attempts,
        # which turned a dead Redis into a multi-minute hang on every session
        # finish instead of a fast fallback to in-process scoring.
        result_backend_transport_options={
            "max_connection_retries": 1,
            "retry_policy": {"max_retries": 0},
        },
        redis_socket_connect_timeout=3.0,
        redis_socket_timeout=5.0,
        redis_retry_on_timeout=False,
    )

    @after_setup_logger.connect
    def _watch_for_errors(**_kwargs):
        # After Celery has built its own logging, which replaces the handlers.
        start_monitoring()

    @worker_process_init.connect
    def _prepare_worker_process(**_kwargs):
        """Bootstrap each forked worker process.

        The API creates the schema during its lifespan startup, but a worker can
        boot first (or run against a fresh volume), so the tables are ensured
        here too - ``init_db`` is idempotent. Loading the VAD singleton now also
        keeps the first task off the model-loading critical path.
        """
        from db import init_db
        from ml.vad.service import get_speech_detector

        init_db()
        get_speech_detector()

        if os.getenv("ASR_WARMUP", "true").lower() == "true":
            try:
                from ml.asr.factory import warmup_asr

                warmup_asr()

                from ml.audio.prosody import warmup_prosody

                warmup_prosody()
            except Exception:
                logger.exception("ASR warmup failed in worker; continuing")

        logger.info("Celery worker process ready")

    logger.info("Celery configured against broker %s", REDIS_URL.split("@")[-1])
except ImportError:
    logger.warning("Celery not installed - session scoring will run in-process")
    celery_app = _StubCeleryApp()
