"""Ask the LLM for JSON and get a validated object back, or ``None``."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Callable, Dict, Optional, TypeVar

from ml.llm.base import LLMProvider
from ml.llm.factory import get_llm_provider
from ml.llm.service import FeedbackService

logger = logging.getLogger(__name__)

T = TypeVar("T")


def parse_object(raw: str) -> Optional[Dict[str, Any]]:
    """The first JSON object in a reply, tolerating prose and code fences."""
    cleaned = FeedbackService.strip_reasoning_tags(raw or "")
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not match:
        return None
    # Models sometimes forget the last closing brace or two of a nested object.
    # Only repaired when the reply ends there; one cut off mid-sentence fails.
    finished = cleaned.rstrip("` \n").endswith("}")
    for missing in ("", "}", "}}") if finished else ("",):
        try:
            payload = json.loads(match.group(0) + missing)
        except ValueError:
            continue
        return payload if isinstance(payload, dict) else None
    return None


async def ask_json(
    system: str,
    user: str,
    validate: Callable[[Dict[str, Any]], Optional[T]],
    *,
    max_tokens: int,
    timeout_sec: float,
    attempts: int = 2,
    temperature: float = 0.4,
    provider: Optional[LLMProvider] = None,
) -> Optional[T]:
    """``validate`` returns the cleaned value, or ``None`` to reject and retry.

    ``timeout_sec`` bounds the whole exchange, retries included, because a
    person is waiting on it.
    """

    async def _run() -> Optional[T]:
        llm = provider or get_llm_provider()
        # The provider's own per-request ceiling is tuned for short replies.
        if hasattr(llm, "timeout"):
            llm.timeout = max(llm.timeout, timeout_sec)
        for attempt in range(1, attempts + 1):
            raw = await llm.chat(
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )
            payload = parse_object(raw)
            value = validate(payload) if payload else None
            if value is not None:
                return value
            logger.warning("Unusable structured reply (attempt %d/%d)", attempt, attempts)
        return None

    try:
        return await asyncio.wait_for(_run(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        logger.warning("Structured LLM request timed out after %.0fs", timeout_sec)
    except Exception:
        logger.exception("Structured LLM request failed")
    return None
