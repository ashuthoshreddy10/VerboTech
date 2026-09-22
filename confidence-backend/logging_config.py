"""Centralised structured logging for the VerboTech backend.

Every module obtains its logger via ``logging.getLogger(__name__)``; this module
installs a single root handler so that FastAPI, Uvicorn, Celery and the ML
services all emit the same machine-parseable format.
"""
import json
import logging
import os
import sys
import time


class JsonFormatter(logging.Formatter):
    """Emits one JSON object per log record (suitable for Loki/CloudWatch)."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("session_id", "user_id", "event", "frames", "samples"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class ConsoleFormatter(logging.Formatter):
    """Human readable format used for local development."""

    def __init__(self) -> None:
        super().__init__(
            fmt="%(asctime)s %(levelname)-8s %(name)-24s %(message)s",
            datefmt="%H:%M:%S",
        )


def configure_logging() -> None:
    """Idempotently install the root log handler.

    ``LOG_LEVEL`` controls verbosity (default INFO) and ``LOG_FORMAT=json``
    switches to structured output for production deployments.
    """
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    if os.getenv("LOG_FORMAT", "console").lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(ConsoleFormatter())

    root.addHandler(handler)
    root.setLevel(level)

    # Uvicorn installs its own handlers; force them through ours so the output
    # of the HTTP server and the application are consistently formatted.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers = []
        uv_logger.propagate = True

    # These libraries are extremely chatty at DEBUG level.
    logging.getLogger("numba").setLevel(logging.WARNING)
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.INFO)
