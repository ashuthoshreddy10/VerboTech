"""VerboTech streaming API.

Serves the REST endpoints used by the React client and the ``/ws/stream``
WebSocket that carries live microphone audio, runs voice-activity detection on
it, and returns the final multimodal score when the session ends.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

import numpy as np
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketState

try:  # Optional: keeps local development ergonomic without adding a hard dep.
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - python-dotenv is optional
    pass

from db import (  # noqa: E402  (import after load_dotenv so DATABASE_URL applies)
    as_utc,
    FeedbackEvent,
    PushSubscription,
    Question,
    SessionData,
    SessionFeedback,
    SessionLocal,
    UserBaseline,
    UserStreak,
    engine,
    get_db,
    init_db,
    run_safe_migrations,
    session_scope,
)
from logging_config import configure_logging  # noqa: E402
from monitoring import start_monitoring  # noqa: E402
from ml.audio.pcm import (  # noqa: E402
    TARGET_SAMPLE_RATE,
    decode_pcm,
    downmix_to_mono,
    resample_to_16k,
    rms_dbfs,
)
from ml.vad.service import StreamingVadSession, get_speech_detector  # noqa: E402
import access  # noqa: E402
import usage  # noqa: E402
from auth import AuthenticatedUser, AuthError, get_current_user, verify_id_token  # noqa: E402
from rate_limit import (  # noqa: E402
    connection_limiter,
    describe_rate_limiting,
    limiter,
    session_finish_limiter,
)
from notifications import (  # noqa: E402
    VAPID_PUBLIC_KEY,
    build_reminder,
    push_is_configured,
    send_push,
)
from streaks import (  # noqa: E402
    apply_practice,
    clamp_utc_offset,
    daily_question_id,
    local_date,
    streak_is_live,
)

from reports import store_session  # noqa: E402
from routes import account, benchmark, client_errors, cohorts, pilot, practice, training  # noqa: E402
from routes import intelligence as intelligence_routes  # noqa: E402

configure_logging()
start_monitoring()
logger = logging.getLogger("verbotech.api")

# Re-exported so that ``from main import SessionLocal, UserBaseline`` keeps
# working for any existing scripts; new code should import from ``db``.
__all__ = ["app", "SessionLocal", "UserBaseline", "SessionData", "SessionFeedback"]

# --------------------------------------------------------------------------- config

LIVE_VAD_INTERVAL_SEC = float(os.getenv("LIVE_VAD_INTERVAL_SEC", "0.15"))
WS_RECEIVE_TIMEOUT_SEC = float(os.getenv("WS_RECEIVE_TIMEOUT_SEC", "60"))
WS_HEARTBEAT_SEC = float(os.getenv("WS_HEARTBEAT_SEC", "20"))
MAX_SESSION_SECONDS = float(os.getenv("MAX_SESSION_SECONDS", "900"))  # 15 minutes
MAX_SESSION_SAMPLES = int(MAX_SESSION_SECONDS * TARGET_SAMPLE_RATE)
MAX_VISION_FRAMES = int(os.getenv("MAX_VISION_FRAMES", "20000"))
CELERY_RESULT_TIMEOUT_SEC = float(os.getenv("CELERY_RESULT_TIMEOUT_SEC", "25"))
# Hard ceiling on the entire Celery round-trip. Slightly above the result
# timeout so a working-but-slow worker still gets its full window, while an
# unreachable broker cannot stall the request past this no matter what.
CELERY_DISPATCH_CEILING_SEC = float(
    os.getenv("CELERY_DISPATCH_CEILING_SEC", str(CELERY_RESULT_TIMEOUT_SEC + 5))
)

# WebSocket close codes (RFC 6455 private range).
WS_CLOSE_NORMAL = 1000
WS_CLOSE_INTERNAL_ERROR = 1011
WS_CLOSE_POLICY_VIOLATION = 1008
# Private-use range (RFC 6455 section 7.4.2). The client keys its
# reconnect/error-message logic off these, so they are part of the contract
# with useAudioPipeline.js, not arbitrary.
WS_CLOSE_UNAUTHORIZED = 4401
WS_CLOSE_RATE_LIMITED = 4429

WS_CLOSE_CONSENT_REQUIRED = 4403
WS_CLOSE_NOT_INVITED = 4410

WS_AUTH_TIMEOUT_SEC = float(os.getenv("WS_AUTH_TIMEOUT_SEC", "10"))


def _allowed_origins() -> List[str]:
    """CORS origins from ``CORS_ALLOW_ORIGINS`` (comma separated).

    Defaults to the local Vite dev servers. ``*`` is accepted but disables
    credentialed requests, since the two are mutually exclusive per the spec.
    """
    raw = os.getenv(
        "CORS_ALLOW_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173",
    )
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


# ------------------------------------------------------------------------- lifespan


# "unchecked" | "ok" | "unavailable", reported by /health.
_llm_state = "unchecked"


async def _check_llm() -> None:
    """Prove that answers can actually be judged.

    Scoring survives without the LLM, which is exactly why its absence needs
    announcing: the only other symptom is that off-topic answers score well.
    """
    global _llm_state
    if os.getenv("LLM_STARTUP_CHECK", "true").lower() != "true":
        return
    try:
        from ml.llm.factory import get_llm_provider

        reply = await get_llm_provider().chat(
            messages=[{"role": "user", "content": "Reply with the word ready."}],
            temperature=0.0,
            max_tokens=10,
        )
        _llm_state = "ok" if reply.strip() else "unavailable"
    except Exception:
        logger.exception("LLM startup check failed")
        _llm_state = "unavailable"
    if _llm_state != "ok":
        logger.error(
            "The LLM is not answering. Sessions will be scored on delivery only: "
            "nothing will check whether the question was answered."
        )


async def _watch_llm() -> None:
    """Recheck hourly, since a hosted model can be retired while this is running,
    and every minute while it is down, so a brief outage is not reported for an hour."""
    while True:
        await _check_llm()
        await asyncio.sleep(60 if _llm_state == "unavailable" else 3600)


async def _hourly_retention() -> None:
    """Keep the promise to delete old transcripts even where no scheduler runs."""
    from jobs.purge_expired import purge_as_configured

    while True:
        try:
            await asyncio.to_thread(purge_as_configured)
        except Exception:
            logger.exception("Deleting expired transcripts failed")
        await asyncio.sleep(3600)


async def _daily_backup() -> None:
    """Back up a SQLite database once a day. Does nothing on PostgreSQL."""
    from jobs.backup import create_if_due

    while True:
        try:
            await asyncio.to_thread(create_if_due)
        except Exception:
            logger.exception("The daily database backup failed")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Load the schema and the ML singletons once, before serving traffic."""
    init_db()

    detector = await asyncio.to_thread(get_speech_detector)
    if detector.is_model_loaded:
        logger.info(
            "VAD ready (threshold_on=%.2f threshold_off=%.2f min_speech_ms=%d)",
            detector.threshold_on,
            detector.threshold_off,
            detector.min_speech_ms,
        )
    else:
        logger.error(
            "Silero VAD model unavailable at %s - the service will degrade to RMS "
            "energy gating, which is far less accurate.",
            detector.model_file,
        )

    # ASR is optional: a failure here must not stop the API from serving, since
    # sessions are still scored from acoustic evidence without a transcript.
    if os.getenv("ASR_WARMUP", "true").lower() == "true":
        try:
            from ml.asr.factory import warmup_asr

            await asyncio.to_thread(warmup_asr)
        except Exception:
            logger.exception("ASR warmup failed; transcription may be degraded")

        # Same flag: both are "warm the ML stack before serving". pyin's JIT
        # costs several seconds on its first call, and paying it here keeps it
        # off the first session recorded after a deploy.
        try:
            from ml.audio.prosody import warmup_prosody

            await asyncio.to_thread(warmup_prosody)
        except Exception:
            logger.exception("Prosody warmup failed; the first session will be slower")

    background = [asyncio.create_task(_watch_llm()), asyncio.create_task(_hourly_retention())]
    if os.getenv("AUTO_BACKUP", "true").lower() == "true":
        background.append(asyncio.create_task(_daily_backup()))

    logger.info("Rate limiting: %s", describe_rate_limiting())
    logger.info("Access: %s", access.describe())
    logger.info("VerboTech API startup complete")
    try:
        yield
    finally:
        for task in background:
            task.cancel()
        engine.dispose()
        logger.info("VerboTech API shutdown complete")


app = FastAPI(title="VerboTech API", version="5.0.0", lifespan=lifespan)

origins = _allowed_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    # A wildcard origin cannot be combined with credentials.
    allow_credentials="*" not in origins,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

for _module in (practice, account, cohorts, client_errors, intelligence_routes, training, benchmark, pilot):
    app.include_router(_module.router)


# --------------------------------------------------------------- error handling


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.warning(
        "Validation error on %s: %s",
        request.url.path,
        # Not the submitted values: they can be a resume or an answer.
        [(e["loc"], e["type"]) for e in exc.errors()],
    )
    return JSONResponse(
        status_code=422,
        # "ctx" can hold the original exception, which is not JSON.
        content={
            "error": "validation_error",
            "detail": [{k: v for k, v in e.items() if k != "ctx"} for e in exc.errors()],
        },
    )


@app.exception_handler(SQLAlchemyError)
async def database_exception_handler(request: Request, exc: SQLAlchemyError):
    logger.exception("Database error on %s", request.url.path)
    return JSONResponse(
        status_code=503,
        content={"error": "database_unavailable", "detail": "Persistence layer error."},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={"error": "internal_error", "detail": "An unexpected error occurred."},
    )


# -------------------------------------------------------------------- schemas


class SessionCreate(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    question_id: str = Field(min_length=1, max_length=128)
    scenario_title: str = "Unknown Scenario"
    category: str = "Unknown Category"
    difficulty: str = "Unknown Difficulty"
    mode: str = "video"
    duration: int = Field(ge=0, le=86400)
    silence_count: int = Field(default=0, ge=0)
    silence_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    eye_contact: str = "Unknown"
    expressiveness: str = "Unknown"
    confidence_score: float = Field(ge=0.0, le=100.0)
    delta_score: float = 0.0


class FeedbackCreate(BaseModel):
    session_id: int = Field(ge=1)
    perceived_score: float = Field(ge=0.0, le=100.0)
    # There is no ai_score here on purpose. It is read from our own record: a
    # client that could state it could teach the calibration anything.
    user_correction: str = Field(default="", max_length=4000)


class PushSubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=8, max_length=2000)
    p256dh: str = Field(min_length=8, max_length=512)
    auth: str = Field(min_length=4, max_length=512)
    tz_offset: int = 0


class PushUnsubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=8, max_length=2000)


class AIFeedbackRequest(BaseModel):
    questionPrompt: str = Field(default="", max_length=2000)
    finalConfidence: float = Field(default=50.0, ge=0.0, le=100.0)
    transcript: str = Field(default="", max_length=20000)
    mode: str = "video"


class FollowUpRequest(BaseModel):
    questionPrompt: str = Field(default="", max_length=2000)
    transcript: str = Field(default="", max_length=20000)
    mode: str = "video"
    relevance: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    # When given, the question comes from the stored answer: an unexplained
    # difference from an earlier interview first, then the biggest gap.
    session_id: Optional[int] = Field(default=None, ge=1)
    persona: str = Field(default="neutral", max_length=20)


# ------------------------------------------------------------------ REST API

EYE_CONTACT_SCORES = {"Good": 1.0, "Fair": 0.5, "Low Alignment": 0.35, "Poor": 0.0}
EXPRESSIVENESS_SCORES = {
    "Expressive Communication": 1.0,
    "Expressive": 1.0,
    "Facial Activity (Silent)": 0.6,
    "Neutral": 0.5,
    "Flat": 0.0,
}


@app.get("/")
def read_root() -> Dict[str, str]:
    return {"message": "VerboTech streaming API is live", "version": app.version}


@app.get("/health")
def health() -> Dict[str, Any]:
    """Readiness probe covering the database and the VAD model."""
    detector = get_speech_detector()
    db_ok = True
    try:
        with SessionLocal() as db:
            db.execute(SessionData.__table__.select().limit(1))
    except SQLAlchemyError:
        logger.exception("Health check database probe failed")
        db_ok = False

    healthy = db_ok and detector.is_model_loaded
    return {
        "status": "ok" if healthy else "degraded",
        "database": "ok" if db_ok else "error",
        "vad_model": "loaded" if detector.is_model_loaded else "fallback_energy_gate",
        "llm": _llm_state,
        "sample_rate": TARGET_SAMPLE_RATE,
    }


@app.post("/api/sessions", status_code=201)
@limiter.limit("30/minute")
def create_session(
    request: Request,
    session_data: SessionCreate,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Persist final session metadata.

    ``user_id`` in the body is never trusted: the verified token's uid is what
    actually gets written, so an authenticated caller cannot write a session
    into someone else's history.
    """
    if session_data.user_id != user.uid:
        logger.info(
            "Overriding client-supplied user_id %r with authenticated uid %r",
            session_data.user_id,
            user.uid,
        )
    db_session = SessionData(
        user_id=user.uid,
        question_id=session_data.question_id,
        scenario_title=session_data.scenario_title,
        category=session_data.category,
        difficulty=session_data.difficulty,
        mode=session_data.mode,
        duration=session_data.duration,
        silence_count=session_data.silence_count,
        silence_ratio=session_data.silence_ratio,
        eye_contact_score=EYE_CONTACT_SCORES.get(session_data.eye_contact, 0.5),
        expressiveness_score=EXPRESSIVENESS_SCORES.get(session_data.expressiveness, 0.5),
        confidence_score=session_data.confidence_score,
        delta_score=session_data.delta_score,
    )
    db.add(db_session)
    db.commit()
    db.refresh(db_session)
    logger.info(
        "Stored session %s for user %s (score=%.1f)",
        db_session.id,
        user.uid,
        session_data.confidence_score,
    )
    return {"status": "success", "session_id": db_session.id}


@app.post("/api/feedback", status_code=201)
@limiter.limit("30/minute")
def submit_feedback(
    request: Request,
    feedback_data: FeedbackCreate,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    """Record the user's own rating of one of their scored sessions.

    One rating per session: a second replaces the first, and both stay in the
    audit trail.
    """
    session = (
        db.query(SessionData)
        .filter(
            SessionData.id == feedback_data.session_id,
            SessionData.user_id == user.uid,
            SessionData.source == "server",
        )
        .first()
    )
    if session is None or session.confidence_score is None:
        db.add(
            FeedbackEvent(
                user_id=user.uid, session_id=feedback_data.session_id,
                perceived_score=feedback_data.perceived_score, outcome="rejected_not_theirs",
            )
        )
        db.commit()
        raise HTTPException(404, "That answer was not found in your history.")
    row = (
        db.query(SessionFeedback)
        .filter(SessionFeedback.session_id == session.id, SessionFeedback.user_id == user.uid)
        .first()
    )
    replaced = row is not None
    if row is None:
        row = SessionFeedback(session_id=session.id, user_id=user.uid)
        db.add(row)
    row.perceived_score = feedback_data.perceived_score
    row.ai_score = session.confidence_score
    row.score_version = session.score_version or 1
    row.verified = True
    row.user_correction = feedback_data.user_correction
    db.add(
        FeedbackEvent(
            user_id=user.uid, session_id=session.id, perceived_score=feedback_data.perceived_score,
            ai_score=session.confidence_score, outcome="replaced" if replaced else "recorded",
        )
    )
    db.commit()
    return {"status": "feedback_recorded"}


@app.post("/api/ai-feedback")
@limiter.limit("15/minute")
async def generate_ai_feedback(
    request: Request,
    data: AIFeedbackRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Optional[str]]:
    """Generate coaching feedback with the configured LLM provider.

    Requires auth purely to keep this endpoint - which spends real money on an
    LLM call per request - restricted to signed-in app users; it does not
    read or write anything scoped to ``user.uid``.
    """
    from ml.llm.service import FeedbackService

    service = FeedbackService()
    feedback_text = await service.generate_executive_critique(
        question_prompt=data.questionPrompt,
        final_confidence=data.finalConfidence,
        transcript=data.transcript,
        mode=data.mode,
    )
    if not feedback_text:
        # The client renders its own deterministic summary when this is null.
        logger.warning("LLM produced no critique; returning null feedback")
    return {"feedback": feedback_text}


@app.post("/api/follow-up")
@limiter.limit("10/minute")
async def generate_follow_up_question(
    request: Request,
    data: FollowUpRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Optional[str]]:
    """The interviewer's next question in conversational mode.

    Costs one LLM call, so it is authenticated and rate limited like the
    critique endpoint. A null question is a normal outcome, not an error: the
    client simply ends the interview rather than asking something generic.
    """
    from ml.llm.followup import FOLLOWUP_TIMEOUT_SEC, generate_follow_up

    if data.session_id is not None:
        found = await _informed_follow_up(user.uid, data.session_id, data.persona)
        if found:
            return found

    try:
        question = await asyncio.wait_for(
            generate_follow_up(
                question_prompt=data.questionPrompt,
                transcript=data.transcript,
                mode=data.mode,
                relevance=data.relevance,
            ),
            timeout=FOLLOWUP_TIMEOUT_SEC,
        )
    except asyncio.TimeoutError:
        logger.warning("Follow-up generation timed out; ending the interview")
        question = None

    return {"question": question, "reason": "answer" if question else None}


INFORMED_FOLLOWUP_TIMEOUT_SEC = float(os.getenv("INFORMED_FOLLOWUP_TIMEOUT_SEC", "25"))


async def _informed_follow_up(
    user_id: str, session_id: int, persona: str
) -> Optional[Dict[str, Optional[str]]]:
    """A follow-up from the claim map or the reasoning graph, if either has one."""
    from intelligence import service
    from intelligence.questions import write_question

    # Shielded: when this gives up waiting, the analysis still finishes and is
    # there for the report.
    task = asyncio.create_task(service.analyse(user_id, session_id))
    _background.add(task)
    task.add_done_callback(_background.discard)
    try:
        result = await asyncio.wait_for(asyncio.shield(task), timeout=INFORMED_FOLLOWUP_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        logger.info("Analysis of session %s was too slow for a follow-up", session_id)
        return None
    except Exception:
        logger.exception("Analysis for a follow-up failed")
        return None
    if not result:
        return None
    for link in result["links"]:
        if link["status"] == "open":
            return {
                "question": f"Earlier you said: \u201c{link['earlier']['quote']}\u201d {link['question']}",
                "reason": "memory",
            }
    gaps = (result["graph"] or {}).get("gaps") or []
    if not gaps:
        return None
    question = gaps[0]["question"]
    if persona not in ("", "neutral"):
        question = await write_question(
            f"Ask about this gap in their answer: {gaps[0]['missing']} For example: {question}", persona=persona
        ) or question
    return {"question": question, "reason": "gap"}


# Keeps a reference to running tasks: asyncio itself only holds a weak one.
_background: set = set()


# ------------------------------------------------------- practice library & streaks


def _question_dict(q: Question) -> Dict[str, Any]:
    return {
        "id": q.id,
        "text": q.text,
        "category": q.category,
        "difficulty": q.difficulty,
        "stakes": q.stakes,
        "duration": q.duration,
    }


def _streak_dict(row: Optional[UserStreak], today: datetime.date) -> Dict[str, Any]:
    """Streak state as the UI should display it *now*.

    ``current_streak`` is recomputed against today rather than read raw: stored
    state only changes when someone practises, so a streak left untouched for a
    week is stale by the time it is read back.
    """
    if row is None:
        return {
            "current_streak": 0,
            "longest_streak": 0,
            "total_sessions": 0,
            "last_practice_date": None,
            "practiced_today": False,
        }
    return {
        "current_streak": streak_is_live(today, row.last_practice_date, row.current_streak or 0),
        "longest_streak": row.longest_streak or 0,
        "total_sessions": row.total_sessions or 0,
        "last_practice_date": row.last_practice_date.isoformat() if row.last_practice_date else None,
        "practiced_today": row.last_practice_date == today,
    }


def record_practice(user_id: str, tz_offset_minutes: int) -> Dict[str, Any]:
    """Fold one scored session into the user's streak. Returns the new state.

    Called from the WebSocket after scoring rather than from the REST history
    endpoint, because only the scorer knows whether the session actually
    contained speech - and a streak that counts empty sessions is worthless.
    """
    today = local_date(tz_offset_minutes)
    with session_scope() as db:
        row = db.query(UserStreak).filter(UserStreak.user_id == user_id).first()
        if row is None:
            row = UserStreak(
                user_id=user_id, current_streak=0, longest_streak=0, total_sessions=0
            )
            db.add(row)

        # A streak that lapsed days ago must not resume from its old length.
        stored_streak = row.current_streak or 0
        effective_current = streak_is_live(today, row.last_practice_date, stored_streak)

        # `streak_is_live` has already zeroed a lapsed streak by this point, so
        # apply_practice cannot tell a break from a first-ever session. Capture
        # it here while the stored value is still visible.
        lapsed_from = stored_streak if (stored_streak > 1 and effective_current == 0) else None

        update = apply_practice(
            today=today,
            current_streak=effective_current,
            longest_streak=row.longest_streak or 0,
            last_practice_date=row.last_practice_date,
            total_sessions=row.total_sessions or 0,
        )

        row.current_streak = update.current_streak
        row.longest_streak = update.longest_streak
        row.last_practice_date = update.last_practice_date
        row.total_sessions = update.total_sessions

        broke_from = lapsed_from or update.reset_from
        if broke_from:
            logger.info(
                "Streak reset for %s: %d-day streak lapsed, restarting at 1",
                user_id,
                broke_from,
            )
        elif update.extended:
            logger.info("Streak extended for %s: now %d days", user_id, update.current_streak)

        return {
            "current_streak": update.current_streak,
            "longest_streak": update.longest_streak,
            "total_sessions": update.total_sessions,
            "last_practice_date": update.last_practice_date.isoformat(),
            "practiced_today": True,
            # True only when the streak actually grew - a streak restarting at 1
            # after a lapse must not be celebrated as an extension.
            "extended_today": bool(update.extended and not broke_from),
            "already_practiced_today": update.already_practiced_today,
            "reset_from": broke_from,
        }


@app.get("/api/questions")
@limiter.limit("60/minute")
def list_questions(
    request: Request,
    category: Optional[str] = None,
    difficulty: Optional[str] = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    """The practice library, optionally filtered."""
    query = db.query(Question).filter(Question.is_active.is_(True))
    if category:
        query = query.filter(Question.category == category)
    if difficulty:
        query = query.filter(Question.difficulty == difficulty)
    rows = query.order_by(Question.category, Question.id).limit(max(1, min(limit, 500))).all()
    return [_question_dict(q) for q in rows]


@app.get("/api/streak")
@limiter.limit("60/minute")
def get_streak(
    request: Request,
    tz_offset: int = 0,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """The caller's own streak state."""
    today = local_date(clamp_utc_offset(tz_offset))
    row = db.query(UserStreak).filter(UserStreak.user_id == user.uid).first()
    return _streak_dict(row, today)


@app.get("/api/daily")
@limiter.limit("60/minute")
def get_daily_challenge(
    request: Request,
    tz_offset: int = 0,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Today's challenge for this user, plus their streak.

    The pick is deterministic in (user, local date), so refreshing cannot
    reroll it, and it avoids questions the user answered in the last fortnight
    unless the bank is too small to allow that.
    """
    offset = clamp_utc_offset(tz_offset)
    today = local_date(offset)

    pool = [
        q.id
        for q in db.query(Question.id).filter(Question.is_active.is_(True)).all()
    ]

    # The recency window deliberately stops at the start of the user's own
    # today. Including today would reroll the challenge the instant they
    # completed it - they would finish "today's challenge", return to this
    # screen, and be shown a different one, which makes the whole idea
    # meaningless.
    local_midnight_utc = datetime.datetime.combine(
        today, datetime.time.min, tzinfo=datetime.timezone.utc
    ) - datetime.timedelta(minutes=offset)
    recent_cutoff = local_midnight_utc - datetime.timedelta(days=14)

    recent = [
        s.question_id
        for s in db.query(SessionData.question_id)
        .filter(
            SessionData.user_id == user.uid,
            SessionData.timestamp >= recent_cutoff,
            SessionData.timestamp < local_midnight_utc,
        )
        .all()
    ]

    chosen_id = daily_question_id(user.uid, today, pool, recent)
    question = (
        db.query(Question).filter(Question.id == chosen_id).first() if chosen_id else None
    )

    streak_row = db.query(UserStreak).filter(UserStreak.user_id == user.uid).first()

    return {
        "date": today.isoformat(),
        "question": _question_dict(question) if question else None,
        "library_size": len(pool),
        "streak": _streak_dict(streak_row, today),
    }


# ------------------------------------------------------------------ push


@app.get("/api/push/public-key")
@limiter.limit("60/minute")
def push_public_key(
    request: Request, user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    """The VAPID public key the browser needs to subscribe.

    Public by design - it is the applicationServerKey every push subscription
    embeds. The private half never leaves the server.
    """
    return {"public_key": VAPID_PUBLIC_KEY, "configured": push_is_configured()}


@app.post("/api/push/subscribe", status_code=201)
@limiter.limit("20/minute")
def push_subscribe(
    request: Request,
    body: PushSubscribeRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    """Register (or re-register) this browser for reminders."""
    existing = (
        db.query(PushSubscription)
        .filter(PushSubscription.endpoint == body.endpoint)
        .first()
    )
    offset = clamp_utc_offset(body.tz_offset)

    if existing is None:
        db.add(
            PushSubscription(
                endpoint=body.endpoint,
                user_id=user.uid,
                p256dh=body.p256dh,
                auth=body.auth,
                tz_offset_minutes=offset,
                failure_count=0,
            )
        )
    else:
        # An endpoint can be reassigned when a shared browser changes account.
        existing.user_id = user.uid
        existing.p256dh = body.p256dh
        existing.auth = body.auth
        existing.tz_offset_minutes = offset
        existing.failure_count = 0

    db.commit()
    logger.info("Push subscription registered for %s", user.uid)
    return {"status": "subscribed"}


@app.post("/api/push/unsubscribe")
@limiter.limit("20/minute")
def push_unsubscribe(
    request: Request,
    body: PushUnsubscribeRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    """Drop this browser's subscription. Scoped to the caller's own rows."""
    deleted = (
        db.query(PushSubscription)
        .filter(
            PushSubscription.endpoint == body.endpoint,
            PushSubscription.user_id == user.uid,
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"status": "unsubscribed" if deleted else "not_found"}


@app.get("/api/push/status")
@limiter.limit("60/minute")
def push_status(
    request: Request,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """How many devices this account has subscribed."""
    count = (
        db.query(PushSubscription).filter(PushSubscription.user_id == user.uid).count()
    )
    return {"subscribed_devices": count, "configured": push_is_configured()}


@app.post("/api/push/test")
@limiter.limit("5/minute")
def push_test(
    request: Request,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Send a notification to the caller's own devices, so they can confirm
    the permission actually works before relying on it."""
    subs = db.query(PushSubscription).filter(PushSubscription.user_id == user.uid).all()
    if not subs:
        raise HTTPException(status_code=404, detail="No subscribed devices.")

    payload = build_reminder(0, None)
    payload["title"] = "Notifications are working"
    payload["body"] = "This is what a practice reminder looks like."

    results = [send_push(sub, payload) for sub in subs]
    for sub, outcome in zip(subs, results):
        if outcome == "expired":
            db.delete(sub)
    db.commit()

    return {"sent": results.count("sent"), "devices": len(results)}


@app.get("/api/sessions/{user_id}")
@limiter.limit("60/minute")
def get_user_sessions(
    request: Request,
    user_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    """Session history for the History and Trends screens.

    Scoped to the caller's own uid - a valid token for one account cannot be
    used to read another account's session history by changing the URL.
    """
    if user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only read your own session history.",
        )

    # The newest 500, returned oldest first. Ordering ascending before the
    # limit would hide a prolific user's most recent work.
    sessions = (
        db.query(SessionData)
        .filter(SessionData.user_id == user_id)
        .order_by(SessionData.timestamp.desc())
        .limit(500)
        .all()
    )[::-1]
    return [
        {
            "id": s.id,
            "questionId": s.question_id,
            "scenarioTitle": s.scenario_title,
            "category": s.category,
            "difficulty": s.difficulty,
            "mode": s.mode,
            "avgConfidence": s.confidence_score,
            "deltaScore": s.delta_score,
            "scoreVersion": s.score_version or 1,
            "legacyScore": s.legacy_score,
            "interviewId": s.interview_id,
            "hasReport": bool(s.report_json),
            "duration": s.duration,
            "time": as_utc(s.timestamp).isoformat() if s.timestamp else None,
        }
        for s in sessions
    ]


# ------------------------------------------------------------- WebSocket stream


class _StreamState:
    """Everything a single streaming connection owns.

    Audio is accumulated as a list of float32 blocks and concatenated once at
    the end; appending to a Python list is O(1) whereas growing one ndarray per
    frame would be quadratic over a long session.
    """

    __slots__ = (
        "session_id",
        "blocks",
        "sample_count",
        "vision_tensors",
        "vad",
        "input_rate",
        "input_format",
        "input_channels",
        "last_live_send",
        "started_at",
        "truncated",
        "peak_dbfs",
        "user",
        "tz_offset_minutes",
        "allow_visual",
    )

    def __init__(self, session_id: str, vad: StreamingVadSession):
        self.session_id = session_id
        self.blocks: List[np.ndarray] = []
        self.sample_count = 0
        self.vision_tensors: List[List[float]] = []
        self.vad = vad
        self.input_rate = TARGET_SAMPLE_RATE
        self.input_format = "f32"
        self.input_channels = 1
        self.last_live_send = 0.0
        self.started_at = time.monotonic()
        self.truncated = False
        self.peak_dbfs = -120.0
        # Set only after the connection completes the auth handshake; nothing
        # else in this class runs before that.
        self.user: Optional[AuthenticatedUser] = None
        # The client's UTC offset, so the streak's day boundary is the user's
        # local midnight rather than the server's.
        self.tz_offset_minutes = 0
        self.allow_visual = True

    def append(self, samples: np.ndarray) -> None:
        if self.sample_count >= MAX_SESSION_SAMPLES:
            self.truncated = True
            return
        room = MAX_SESSION_SAMPLES - self.sample_count
        if samples.size > room:
            samples = samples[:room]
            self.truncated = True
        self.blocks.append(samples)
        self.sample_count += samples.size

    def pcm_bytes(self) -> bytes:
        if not self.blocks:
            return b""
        return np.concatenate(self.blocks).astype(np.float32).tobytes()


async def _safe_send_json(websocket: WebSocket, payload: Dict[str, Any]) -> bool:
    """Send JSON, returning False when the peer has already gone away.

    Both states matter: ``client_state`` goes DISCONNECTED when the browser
    closes, ``application_state`` when we have already sent our own close
    frame. Sending in either case raises inside Starlette.
    """
    if (
        websocket.client_state != WebSocketState.CONNECTED
        or websocket.application_state != WebSocketState.CONNECTED
    ):
        return False
    try:
        await websocket.send_json(payload)
        return True
    except (WebSocketDisconnect, RuntimeError):
        return False


async def _safe_close(websocket: WebSocket, code: int, reason: str = "") -> None:
    """Close the socket, tolerating a peer that has already disconnected.

    A client that navigates away mid-analysis leaves the connection half-torn;
    closing it then raises, and an exception escaping the endpoint is logged by
    uvicorn as an ASGI application error even though nothing is actually wrong.
    """
    if websocket.application_state != WebSocketState.CONNECTED:
        return
    try:
        await websocket.close(code=code, reason=reason)
    except (WebSocketDisconnect, RuntimeError):
        logger.debug("Peer already disconnected before close", exc_info=True)


def _apply_hello(state: _StreamState, payload: Dict[str, Any]) -> None:
    """Record the client's declared PCM format, ignoring invalid values."""
    if "tz_offset" in payload:
        state.tz_offset_minutes = clamp_utc_offset(payload.get("tz_offset"))
    rate = payload.get("sample_rate")
    if isinstance(rate, (int, float)) and 8000 <= float(rate) <= 192000:
        state.input_rate = int(rate)
    fmt = payload.get("format")
    if fmt in ("f32", "s16"):
        state.input_format = fmt
    channels = payload.get("channels")
    if isinstance(channels, int) and 1 <= channels <= 8:
        state.input_channels = channels


def _normalise_frame(state: _StreamState, raw: bytes) -> np.ndarray:
    """Decode one binary frame into mono float32 at 16 kHz."""
    samples = decode_pcm(raw, state.input_format)
    samples = downmix_to_mono(samples, state.input_channels)
    return resample_to_16k(samples, state.input_rate)


async def _run_final_analysis(
    state: _StreamState,
    user_id: str,
    is_onboarding: bool,
    mode: str,
    question_prompt: str = "",
) -> Dict[str, Any]:
    """Score the session on a Celery worker, falling back to a local thread.

    The fallback keeps single-container deployments (no Redis, no worker)
    functional; it runs off the event loop so the server stays responsive.
    """
    from workers.celery_app import broker_is_reachable
    from workers.tasks import process_multimodal_session

    kwargs = dict(
        audio_hex=state.pcm_bytes().hex(),
        tensors_json=json.dumps(state.vision_tensors),
        user_id=user_id,
        is_onboarding=is_onboarding,
        mode=mode,
        question_prompt=question_prompt,
    )

    def _dispatch_and_wait():
        # Both the publish and the result wait block on the broker socket, so
        # the whole round-trip runs in a worker thread.
        task = process_multimodal_session.delay(**kwargs)
        return task.get(timeout=CELERY_RESULT_TIMEOUT_SEC)

    # Skip the dispatch entirely when nothing is listening on the broker.
    # Celery's own failure path takes ~30s to give up; this takes ~1ms and
    # means a deployment without Redis scores at full speed rather than
    # waiting out a timeout on every single session.
    if not await asyncio.to_thread(broker_is_reachable):
        logger.info(
            "Broker unreachable for session %s; scoring in-process",
            state.session_id,
        )
        return await asyncio.to_thread(process_multimodal_session, **kwargs)

    try:
        # A hard ceiling on the whole Celery attempt, independent of whatever
        # retry behaviour kombu/celery apply internally. This is the backstop
        # for a broker that accepts connections but then misbehaves - the
        # pre-flight above only proves something is listening.
        return await asyncio.wait_for(
            asyncio.to_thread(_dispatch_and_wait),
            timeout=CELERY_DISPATCH_CEILING_SEC,
        )
    except (Exception, asyncio.TimeoutError) as worker_err:
        logger.warning(
            "Celery unavailable for session %s (%s: %s); scoring in-process",
            state.session_id,
            type(worker_err).__name__,
            worker_err,
        )
        return await asyncio.to_thread(process_multimodal_session, **kwargs)


async def _transcribe_language(state: _StreamState, language: str) -> Dict[str, Any]:
    """Words only, in a supported language. Runs in-process: it is rare, and the
    model stays out of every worker's memory."""
    from intelligence.multilingual import LANGUAGES
    from workers.tasks import transcribe_other_language

    if language not in LANGUAGES:
        return {"valid": False, "status": "unsupported_language", "transcript": {"text": ""}}
    try:
        return await asyncio.to_thread(
            transcribe_other_language, state.pcm_bytes().hex(), LANGUAGES[language].whisper
        )
    except Exception:
        logger.exception("Transcription in %s failed", language)
        return {"valid": False, "status": "transcription_failed", "transcript": {"text": ""}}


async def _heartbeat(websocket: WebSocket, session_id: str) -> None:
    """Application-level keep-alive.

    Proxies commonly drop idle WebSockets after 30-60 s. A periodic frame keeps
    the connection warm and lets the client notice a dead link.
    """
    try:
        while True:
            await asyncio.sleep(WS_HEARTBEAT_SEC)
            if not await _safe_send_json(
                websocket, {"type": "heartbeat", "ts": time.time()}
            ):
                return
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.debug("Heartbeat stopped for %s", session_id, exc_info=True)


async def _authenticate_stream(
    websocket: WebSocket, session_id: str
) -> Optional[tuple[AuthenticatedUser, Dict[str, Any]]]:
    """Consume the connection's first message and require it to authenticate.

    The first message must be a ``hello`` frame carrying a valid Firebase
    ``id_token``. Anything else - a timeout, a different message type, a bad
    or expired token - closes the socket with an explanatory reason and
    returns ``None``. No audio, tensor, or finish message is ever processed
    before this returns a real user. On success, returns the verified user
    together with the hello payload so the caller can apply its format fields.
    """
    try:
        message = await asyncio.wait_for(websocket.receive(), timeout=WS_AUTH_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        logger.info(
            "Session %s did not authenticate within %.0fs", session_id, WS_AUTH_TIMEOUT_SEC
        )
        await _safe_close(websocket, WS_CLOSE_UNAUTHORIZED, "authentication timeout")
        return None

    if message.get("type") == "websocket.disconnect":
        return None

    payload = None
    if message.get("text") is not None:
        try:
            parsed = json.loads(message["text"])
            if isinstance(parsed, dict) and parsed.get("type") == "hello":
                payload = parsed
        except json.JSONDecodeError:
            pass

    if payload is None:
        logger.info("Session %s sent no auth frame first; rejecting", session_id)
        await _safe_send_json(
            websocket,
            {
                "type": "error",
                "code": "auth_required",
                "message": "The first message must be a hello frame carrying id_token.",
            },
        )
        await _safe_close(websocket, WS_CLOSE_UNAUTHORIZED, "expected hello frame")
        return None

    try:
        user = verify_id_token(payload.get("id_token") or "")
    except AuthError as err:
        logger.info("Session %s failed authentication: %s", session_id, err)
        await _safe_send_json(
            websocket,
            {
                "type": "error",
                "code": "unauthorized",
                "message": "Your session has expired. Please sign in again.",
            },
        )
        await _safe_close(websocket, WS_CLOSE_UNAUTHORIZED, "invalid token")
        return None

    if access.invite_only():
        got = await asyncio.to_thread(access.access_for, user)
        if not got.allowed:
            await _safe_send_json(
                websocket,
                {"type": "error", "code": "not_invited", "message": access.MESSAGES[got.reason or "not_invited"]},
            )
            await _safe_close(websocket, WS_CLOSE_NOT_INVITED, "not invited")
            return None

    if account.REQUIRE_CONSENT and not await asyncio.to_thread(account.has_consent, user.uid):
        await _safe_send_json(
            websocket,
            {
                "type": "error",
                "code": "consent_required",
                "message": "Please accept the privacy notice before recording.",
            },
        )
        await _safe_close(websocket, WS_CLOSE_CONSENT_REQUIRED, "consent required")
        return None

    if not connection_limiter.try_acquire(user.uid):
        logger.info(
            "Session %s rejected: too many concurrent streams for uid=%s",
            session_id,
            user.uid,
        )
        await _safe_send_json(
            websocket,
            {
                "type": "error",
                "code": "too_many_connections",
                "message": "Too many active practice sessions. Close another tab and try again.",
            },
        )
        await _safe_close(websocket, WS_CLOSE_RATE_LIMITED, "too many concurrent connections")
        return None

    return user, payload


@app.websocket("/ws/stream/{session_id}")
async def stream_telemetry(websocket: WebSocket, session_id: str) -> None:
    """Ingest live audio + vision tensors and return the final analysis.

    The socket is accepted immediately so the client learns the connection
    opened, but nothing else is processed until the first message
    authenticates it - see ``_authenticate_stream`` and docs/security.md.
    """
    await websocket.accept()
    if len(session_id) > 100:
        await _safe_close(websocket, WS_CLOSE_POLICY_VIOLATION, "bad recording id")
        return

    detector = get_speech_detector()
    state = _StreamState(session_id, StreamingVadSession(detector))

    logger.info("WebSocket connected: session=%s", session_id)
    await _safe_send_json(
        websocket,
        {
            "type": "ready",
            "session_id": session_id,
            "expected_sample_rate": TARGET_SAMPLE_RATE,
            "expected_format": "f32",
        },
    )

    auth_result = await _authenticate_stream(websocket, session_id)
    if auth_result is None:
        return
    user, hello_payload = auth_result

    state.user = user
    _apply_hello(state, hello_payload)
    try:
        from intelligence.service import preferences

        state.allow_visual = (await asyncio.to_thread(preferences, user.uid))["allow_visual"]
    except Exception:
        # Not knowing the choice is treated as "no".
        logger.exception("Could not read preferences for %s", user.uid)
        state.allow_visual = False
    logger.info(
        "Session %s authenticated: uid=%s rate=%dHz format=%s channels=%d",
        session_id,
        user.uid,
        state.input_rate,
        state.input_format,
        state.input_channels,
    )
    await _safe_send_json(
        websocket,
        {
            "type": "hello_ack",
            "input_rate": state.input_rate,
            "input_format": state.input_format,
            "channels": state.input_channels,
            "resampling": state.input_rate != TARGET_SAMPLE_RATE,
            "vad_model_loaded": detector.is_model_loaded,
        },
    )

    heartbeat_task = asyncio.create_task(_heartbeat(websocket, session_id))

    try:
        while True:
            try:
                message = await asyncio.wait_for(
                    websocket.receive(), timeout=WS_RECEIVE_TIMEOUT_SEC
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "No data for %.0fs on session %s; closing",
                    WS_RECEIVE_TIMEOUT_SEC,
                    session_id,
                )
                await _safe_close(websocket, WS_CLOSE_NORMAL, "idle timeout")
                break

            if message.get("type") == "websocket.disconnect":
                raise WebSocketDisconnect(message.get("code", WS_CLOSE_NORMAL))

            if message.get("bytes") is not None:
                await _handle_audio_frame(websocket, state, message["bytes"])
            elif message.get("text") is not None:
                should_stop = await _handle_text_frame(websocket, state, message["text"])
                if should_stop:
                    break

    except WebSocketDisconnect:
        logger.info(
            "WebSocket disconnected: session=%s samples=%d speech=%.1fs",
            session_id,
            state.sample_count,
            state.vad.speech_seconds,
        )
    except Exception:
        logger.exception("WebSocket error on session %s", session_id)
        await _safe_close(websocket, WS_CLOSE_INTERNAL_ERROR, "internal error")
    finally:
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except (asyncio.CancelledError, Exception):
            pass
        connection_limiter.release(user.uid)
        logger.info(
            "Stream closed: session=%s uid=%s duration=%.1fs samples=%d frames=%d speech=%.1fs peak=%.1fdBFS",
            session_id,
            user.uid,
            time.monotonic() - state.started_at,
            state.sample_count,
            state.vad.total_frames,
            state.vad.speech_seconds,
            state.peak_dbfs,
        )


async def _handle_audio_frame(
    websocket: WebSocket, state: _StreamState, raw: bytes
) -> None:
    """Decode, buffer and VAD-score one binary audio frame."""
    if not raw:
        return

    samples = _normalise_frame(state, raw)
    if samples.size == 0:
        return

    state.append(samples)
    state.peak_dbfs = max(state.peak_dbfs, rms_dbfs(samples))

    # ONNX inference is CPU-bound; running it inline would stall every other
    # connection served by this event loop.
    result = await asyncio.to_thread(state.vad.push, samples)

    now = time.monotonic()
    if now - state.last_live_send < LIVE_VAD_INTERVAL_SEC:
        return
    state.last_live_send = now

    await _safe_send_json(
        websocket,
        {
            "type": "live_vad",
            "speech_present": bool(result["speaking"]),
            "status": "speaking" if result["speaking"] else "listening",
            "prob": round(float(result["smoothed_probability"]), 3),
            "peak_prob": round(float(result["peak_probability"]), 3),
            "rms_dbfs": round(rms_dbfs(samples), 1),
            "frames_processed": int(result["frames"]),
            "samples_received": int(state.sample_count),
            "speech_seconds": round(state.vad.speech_seconds, 2),
        },
    )


# Recordings being scored right now in this process, as (user, recording id).
_scoring: set = set()


def _stored_answer(user_id: str, stream_id: str) -> Optional[int]:
    with SessionLocal() as db:
        row = (
            db.query(SessionData.id)
            .filter(SessionData.user_id == user_id, SessionData.stream_id == stream_id)
            .first()
        )
        return row[0] if row else None


@app.get("/api/recordings/{stream_id}")
@limiter.limit("60/minute")
def recording_status(
    request: Request, stream_id: str, user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    """What became of a recording whose connection was lost while being scored."""
    # In this order: an answer is stored before it stops counting as in progress.
    working = (user.uid, stream_id) in _scoring
    stored = _stored_answer(user.uid, stream_id)
    return {"state": "done" if stored else "working" if working else "unknown", "session_id": stored}


async def _handle_text_frame(
    websocket: WebSocket, state: _StreamState, text_data: str
) -> bool:
    """Handle a JSON control frame. Returns True when the stream should end."""
    try:
        payload = json.loads(text_data)
    except json.JSONDecodeError:
        logger.debug("Ignoring non-JSON text frame on session %s", state.session_id)
        return False

    if not isinstance(payload, dict):
        return False

    msg_type = payload.get("type")

    if msg_type == "hello":
        _apply_hello(state, payload)
        logger.info(
            "Client handshake session=%s rate=%dHz format=%s channels=%d",
            state.session_id,
            state.input_rate,
            state.input_format,
            state.input_channels,
        )
        await _safe_send_json(
            websocket,
            {
                "type": "hello_ack",
                "input_rate": state.input_rate,
                "input_format": state.input_format,
                "channels": state.input_channels,
                "resampling": state.input_rate != TARGET_SAMPLE_RATE,
            },
        )
        return False

    if msg_type == "ping":
        await _safe_send_json(websocket, {"type": "pong", "ts": time.time()})
        return False

    if msg_type == "tensor":
        data = payload.get("data")
        # Enforced here too: the choice must hold whatever the browser sends.
        if state.allow_visual and isinstance(data, list) and len(state.vision_tensors) < MAX_VISION_FRAMES:
            state.vision_tensors.append(data)
        return False

    if payload.get("action") == "finish" or msg_type == "finish":
        # The authenticated uid is what gets scored and persisted, never
        # whatever the client claims in the payload - this is what stops one
        # account from writing scored sessions into another account's history.
        user_id = state.user.uid
        is_onboarding = bool(payload.get("is_onboarding", False))
        mode = payload.get("mode") if payload.get("mode") in ("voice", "video") else "video"
        # The question is what the answer is judged against. Without it the
        # score can only describe delivery, never whether anything was answered.
        question_prompt = str(payload.get("question_prompt") or "")[:2000]

        # The same recording sent twice is scored once. The browser then fetches
        # the first result.
        recording = (user_id, state.session_id)
        if recording in _scoring or await asyncio.to_thread(_stored_answer, *recording):
            await _safe_send_json(
                websocket,
                {"type": "final_result", "valid": False, "status": "already_sent", "mode": mode,
                 "communication_score": None},
            )
            return True

        if not session_finish_limiter.allow(user_id):
            await asyncio.to_thread(usage.record, "answer", "rate_limited", user_id=user_id)
            logger.info("Session %s rate-limited: too many finishes for %s", state.session_id, user_id)
            await _safe_send_json(
                websocket,
                {
                    "type": "final_result",
                    "valid": False,
                    "status": "rate_limited",
                    "mode": mode,
                    "speech_present": False,
                    "communication_score": None,
                    "confidence_score": None,
                    "delta_score": 0.0,
                    "message": "Too many sessions finished recently. Wait a moment and try again.",
                },
            )
            return True

        logger.info(
            "Finalising session=%s mode=%s samples=%d speech=%.1fs vision_frames=%d",
            state.session_id,
            mode,
            state.sample_count,
            state.vad.speech_seconds,
            len(state.vision_tensors),
        )
        await _safe_send_json(websocket, {"type": "analysis_started"})

        language = payload.get("language")
        if isinstance(language, str) and language != "en":
            result = await _transcribe_language(state, language)
            await _safe_send_json(websocket, {"type": "final_result", "mode": mode, **result})
            await _safe_close(websocket, WS_CLOSE_NORMAL)
            return True

        _scoring.add(recording)
        try:
            return await _score_and_store(websocket, state, payload, is_onboarding, mode, question_prompt)
        finally:
            _scoring.discard(recording)

    return False


async def _score_and_store(
    websocket: WebSocket, state: _StreamState, payload: Dict[str, Any],
    is_onboarding: bool, mode: str, question_prompt: str,
) -> bool:
    """Runs to the end even if the browser has gone, so the answer is not lost."""
    user_id = state.user.uid
    began = time.monotonic()
    try:
        result = await _run_final_analysis(
            state, user_id, is_onboarding, mode, question_prompt
        )
    except Exception:
        logger.exception("Final analysis failed for session %s", state.session_id)
        result = {
            "valid": False,
            "status": "analysis_error",
            "mode": mode,
            "speech_present": False,
            "communication_score": None,
            "confidence_score": None,
            "delta_score": 0.0,
            "message": "Analysis pipeline failed. Please retry.",
        }

    result.setdefault("type", "final_result")
    if state.truncated:
        result["truncated"] = True

    # Only a session that actually produced a score counts toward the
    # streak. Doing this here rather than on the REST history write means
    # the streak reflects our own scoring verdict, and cannot be earned by
    # a client that simply posts a session row.
    if result.get("valid"):
        try:
            result["streak"] = await asyncio.to_thread(
                record_practice, user_id, state.tz_offset_minutes
            )
        except Exception:
            # A streak failure must never cost the user their score.
            logger.exception("Streak update failed for %s", user_id)
        try:
            result["session_id"] = await asyncio.to_thread(
                store_session,
                user_id,
                result,
                payload.get("session_meta"),
                state.sample_count / TARGET_SAMPLE_RATE,
                state.session_id,
            )
        except Exception:
            logger.exception("Could not store the report for %s", user_id)

    await asyncio.to_thread(
        usage.record, "answer", usage.answer_outcome(result), user_id=user_id, seconds=time.monotonic() - began
    )
    logger.info(
        "Session %s scored: valid=%s score=%s status=%s",
        state.session_id,
        result.get("valid"),
        result.get("communication_score"),
        result.get("status"),
    )
    if not await _safe_send_json(websocket, result):
        # The score was computed but nobody is listening any more. Worth a
        # warning: it means the user saw a failure screen for a session the
        # backend actually scored successfully.
        logger.warning(
            "Session %s scored but the result could not be delivered "
            "(client disconnected before analysis finished)",
            state.session_id,
        )
    await _safe_close(websocket, WS_CLOSE_NORMAL)
    return True


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        reload=os.getenv("RELOAD", "false").lower() == "true",
        log_config=None,  # logging_config.configure_logging owns the handlers
    )
