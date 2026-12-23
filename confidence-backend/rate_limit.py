"""Rate limiting.

HTTP endpoints go through slowapi, keyed by the authenticated user's uid where
available (set on ``request.state.user`` by ``auth.get_current_user``) and by
client IP otherwise, so an anonymous caller cannot dodge limits by never
authenticating.

WebSocket sessions do not go through slowapi - it targets HTTP routes - so two
small in-process primitives cover the two things that actually cost money or
resources on that path: how often one account can trigger a scored session
(each one runs ASR and, on the feedback endpoint, an LLM call), and how many
sockets one account can hold open at once.

HTTP limits are shared across replicas automatically: when ``REDIS_URL`` is
set the slowapi limiter stores its counters there (on logical database 1, so
it cannot collide with Celery's queues on 0). Without Redis it falls back to
in-process counters, which are correct for a single instance only - with N
replicas the effective limit silently becomes N times what is configured.

The two WebSocket limiters at the bottom are still in-process. That is a known
gap: the per-account socket cap and the finish-rate cap are per-replica, so
they need moving to the shared store before this runs multi-instance.
"""
from __future__ import annotations

import logging
import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

logger = logging.getLogger(__name__)


def _rate_limit_key(request: Request) -> str:
    """Key by authenticated uid when known, else by client IP."""
    user = getattr(request.state, "user", None)
    if user is not None:
        return f"user:{user.uid}"
    return f"ip:{get_remote_address(request)}"


def _limiter_storage_uri() -> Optional[str]:
    """Where slowapi keeps its counters.

    In-memory counters are per-process, so N replicas silently allow N times
    the configured limit - the failure is invisible until someone is abusing
    the LLM endpoint at 4x the intended rate. Pointing slowapi at Redis makes
    the limit shared and actually mean what it says.

    ``RATELIMIT_STORAGE_URI`` wins if set; otherwise the existing ``REDIS_URL``
    is reused (on a separate logical database, so limiter keys never collide
    with Celery's queues). Set ``RATELIMIT_STORAGE_URI=memory://`` to force the
    in-process store for a single-instance deployment.
    """
    explicit = os.getenv("RATELIMIT_STORAGE_URI", "").strip()
    if explicit:
        return explicit

    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        return None

    # Celery uses database 0 by default; move the limiter to 1.
    if redis_url.rstrip("/").rsplit("/", 1)[-1].isdigit():
        redis_url = redis_url.rstrip("/").rsplit("/", 1)[0] + "/1"
    return redis_url


# A generous default protects the public, unauthenticated routes (/, /health)
# from casual abuse; the routes that actually cost money declare their own
# tighter limit with @limiter.limit(...).
# Populated by _build_limiter at import time and reported by
# describe_rate_limiting() once logging is actually configured - this module is
# imported before configure_logging() runs, so anything logged here is lost.
_storage_description = "unknown"


def _build_limiter() -> Limiter:
    global _storage_description
    storage_uri = _limiter_storage_uri()
    if not storage_uri or storage_uri.startswith("memory://"):
        _storage_description = "in-process counters (single instance only)"
        return Limiter(key_func=_rate_limit_key, default_limits=["300/minute"])

    try:
        limiter_instance = Limiter(
            key_func=_rate_limit_key,
            default_limits=["300/minute"],
            storage_uri=storage_uri,
            # Redis can also die later. Without this every request then fails,
            # /health included; with it, counting moves in-process until the
            # store answers again. The timeouts cover a store that hangs.
            in_memory_fallback_enabled=True,
            storage_options=(
                {"socket_connect_timeout": 1, "socket_timeout": 2}
                if storage_uri.startswith("redis")
                else {}
            ),
        )
        # slowapi/limits connects lazily, so probe now rather than discovering
        # a dead Redis on the first rate-limited request.
        limiter_instance.limiter.storage.check()
        _storage_description = f"shared storage at {_redact(storage_uri)}"
        return limiter_instance
    except Exception as err:
        # A rate limiter that cannot reach its store must not take the API
        # down; degrade to per-process counters and say so loudly at startup.
        _storage_description = (
            f"in-process counters - FALLBACK, could not reach "
            f"{_redact(storage_uri)} ({type(err).__name__}). With more than one "
            f"replica the effective limit is now per-process, not per-account."
        )
        return Limiter(key_func=_rate_limit_key, default_limits=["300/minute"])


def _redact(uri: str) -> str:
    if "@" in uri and "//" in uri:
        scheme, _, rest = uri.partition("//")
        return f"{scheme}//***@{rest.rpartition('@')[2]}"
    return uri


limiter = _build_limiter()


class TokenBucketLimiter:
    """Fixed-window event limiter keyed by an arbitrary string (e.g. a uid)."""

    def __init__(self, max_events: int, per_seconds: float):
        self.max_events = max_events
        self.per_seconds = per_seconds
        self._events: Dict[str, Deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        bucket = self._events[key]
        while bucket and now - bucket[0] > self.per_seconds:
            bucket.popleft()
        if len(bucket) >= self.max_events:
            return False
        bucket.append(now)
        return True


class ConcurrencyLimiter:
    """Caps how many concurrent "slots" one key may hold at once."""

    def __init__(self, max_concurrent: int):
        self.max_concurrent = max_concurrent
        self._counts: Dict[str, int] = defaultdict(int)

    def try_acquire(self, key: str) -> bool:
        if self._counts[key] >= self.max_concurrent:
            return False
        self._counts[key] += 1
        return True

    def release(self, key: str) -> None:
        if self._counts.get(key, 0) > 0:
            self._counts[key] -= 1


# One finish/scoring event triggers Silero VAD, an ASR pass, and (on the
# separate ai-feedback call) an LLM request - all real compute or real money.
# 6 per minute per user is generous for genuine practice sessions and well
# below what makes scripted abuse worthwhile.
session_finish_limiter = TokenBucketLimiter(max_events=6, per_seconds=60)

# Caps how many /ws/stream sockets one account can hold open simultaneously,
# so a single account cannot pin the whole audio worker pool.
connection_limiter = ConcurrencyLimiter(max_concurrent=3)


def describe_rate_limiting() -> str:
    """Where the HTTP limiter is storing its counters.

    Called from the API's lifespan startup rather than logged at import: this
    module is imported before ``configure_logging()`` runs, so a log emitted
    here never reaches a handler - and "are my limits actually shared?" is
    exactly the question an operator needs answered from the logs.
    """
    return _storage_description
