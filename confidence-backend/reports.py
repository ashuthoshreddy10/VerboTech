"""Server-side session records.

The scorer writes the row itself, rather than trusting the browser to post
its own score back. That is what lets a coordinator believe a cohort
dashboard, and what lets a report be reopened on another device.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from db import SessionData, session_scope

logger = logging.getLogger(__name__)

# Word timings only make sense next to the recording, which never leaves the
# browser, and they are the bulk of the payload.
_REPORT_KEYS = (
    "status",
    "mode",
    "communication_score",
    "delta_score",
    "score_kind",
    "score_capped_by",
    "critique",
    "skills",
    "modalities",
    "evidence",
    "metrics",
    "expression_profile",
)


def _clip(value: Any, limit: int, default: str) -> str:
    return (str(value).strip()[:limit] if value else "") or default


def store_session(
    user_id: str, result: Dict[str, Any], meta: Optional[Dict[str, Any]], duration_sec: float
) -> int:
    """Persist one scored session and return its id."""
    meta = meta if isinstance(meta, dict) else {}
    transcript = result.get("transcript") or {}
    metrics = result.get("metrics") or {}
    speech = metrics.get("speech") or {}
    relevance = (metrics.get("relevance") or {}).get("relevance_score")
    ratio = speech.get("speech_ratio")

    with session_scope() as db:
        row = SessionData(
            user_id=user_id,
            question_id=_clip(meta.get("question_id"), 128, "custom"),
            scenario_title=_clip(meta.get("title"), 500, "Practice session"),
            category=_clip(meta.get("category"), 60, "general"),
            difficulty=_clip(meta.get("difficulty"), 40, "medium"),
            mode=result.get("mode") or "voice",
            duration=int(round(duration_sec)),
            silence_count=int(speech.get("pause_count") or 0),
            silence_ratio=max(0.0, min(1.0, 1.0 - ratio)) if ratio is not None else 0.0,
            confidence_score=result.get("communication_score"),
            delta_score=result.get("delta_score") or 0.0,
            source="server",
            interview_id=_clip(meta.get("interview_id"), 64, "") or None,
            relevance_score=relevance,
            transcript=transcript.get("text") or "",
            skills_json=json.dumps(result.get("skills") or {}),
            report_json=json.dumps(
                {k: result.get(k) for k in _REPORT_KEYS}, default=float
            ),
        )
        db.add(row)
        db.flush()
        return row.id


def loads(raw: Optional[str]) -> Dict[str, Any]:
    try:
        value = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}
