"""Tailored interviews, saved reports, answer coaching and insights."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import AuthenticatedUser, get_current_user
from db import InterviewPlan, Question, SessionData, as_utc, get_db
from insights import recommendation, skill_summary
from intelligence.service import forget_answer
from ml.llm.answer_coach import improve_answer
from ml.llm.interview_plan import generate_questions
from rate_limit import limiter
from reports import loads

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["practice"])

MAX_RESUME_BYTES = 3 * 1024 * 1024
MAX_RESUME_PAGES = 8


class InterviewRequest(BaseModel):
    role: str = Field(min_length=2, max_length=120)
    company: str = Field(default="", max_length=120)
    level: str = Field(default="", max_length=60)
    interview_type: Literal["mixed", "behavioral", "technical", "hr"] = "mixed"
    resume: str = Field(default="", max_length=30000)
    job_description: str = Field(default="", max_length=30000)
    count: int = Field(default=5, ge=3, le=8)


class ImproveRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    transcript: str = Field(min_length=10, max_length=20000)


def _plan_dict(plan: InterviewPlan) -> Dict[str, Any]:
    return {
        "id": plan.id,
        "title": plan.title,
        "role": plan.role,
        "company": plan.company,
        "tailored": bool(plan.tailored),
        "created_at": as_utc(plan.created_at).isoformat() if plan.created_at else None,
        "questions": json.loads(plan.questions_json),
    }


def _bank_questions(db: Session, interview_type: str, count: int) -> List[Dict[str, str]]:
    """The fallback when no LLM is available: a sensible spread from the bank."""
    order = {
        "behavioral": ["behavioral", "leadership", "situational", "growth"],
        "hr": ["personal", "self_evaluation", "weakness", "situational", "closing"],
    }.get(interview_type, ["personal", "behavioral", "situational", "self_evaluation", "leadership", "closing"])
    pools = {
        c: db.query(Question)
        .filter(Question.is_active.is_(True), Question.category == c)
        .order_by(Question.id)
        .all()
        for c in order
    }
    picked: List[Dict[str, str]] = []
    depth = 0
    while len(picked) < count and any(len(p) > depth for p in pools.values()):
        for category in order:
            if len(pools[category]) > depth and len(picked) < count:
                q = pools[category][depth]
                picked.append({"text": q.text, "category": q.category, "looking_for": ""})
        depth += 1
    return picked


@router.post("/interviews", status_code=201)
@limiter.limit("6/minute")
async def create_interview(
    request: Request,
    body: InterviewRequest,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    """Generate a mock interview. ``tailored`` is false when the bank was used."""
    questions = await generate_questions(**body.model_dump())
    tailored = questions is not None
    if questions is None:
        questions = _bank_questions(db, body.interview_type, body.count)
    if not questions:
        raise HTTPException(503, "No interview questions are available right now.")

    title = f"{body.role} at {body.company}" if body.company else body.role
    plan = InterviewPlan(
        id=uuid.uuid4().hex,
        user_id=user.uid,
        title=title,
        role=body.role,
        company=body.company or None,
        tailored=tailored,
        questions_json=json.dumps(questions),
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return _plan_dict(plan)


@router.get("/interviews")
@limiter.limit("60/minute")
def list_interviews(
    request: Request,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    rows = (
        db.query(InterviewPlan)
        .filter(InterviewPlan.user_id == user.uid)
        .order_by(InterviewPlan.created_at.desc())
        .limit(20)
        .all()
    )
    return [_plan_dict(r) for r in rows]


def extract_pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages[:MAX_RESUME_PAGES]).strip()


@router.post("/resume/parse")
@limiter.limit("10/minute")
async def parse_resume(
    request: Request,
    file: UploadFile,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    """Return a PDF's text to the browser. Nothing is written to disk or the DB."""
    data = await file.read(MAX_RESUME_BYTES + 1)
    if len(data) > MAX_RESUME_BYTES:
        raise HTTPException(413, "That file is larger than 3 MB.")
    if not data.startswith(b"%PDF"):
        raise HTTPException(415, "Please upload a PDF, or paste the text instead.")
    try:
        text = await asyncio.wait_for(asyncio.to_thread(extract_pdf_text, data), timeout=20)
    except Exception:
        logger.info("Resume PDF could not be read", exc_info=True)
        raise HTTPException(422, "That PDF could not be read. Paste the text instead.")
    if len(text) < 40:
        raise HTTPException(422, "No text found - it may be a scan. Paste the text instead.")
    return {"text": text[:30000]}


@router.post("/improve-answer")
@limiter.limit("10/minute")
async def improve(
    request: Request,
    body: ImproveRequest,
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    result = await improve_answer(body.question, body.transcript)
    if result is None:
        raise HTTPException(503, "A stronger version could not be written right now.")
    return result


@router.get("/reports/{session_id}")
@limiter.limit("60/minute")
def get_report(
    request: Request,
    session_id: int,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    row = (
        db.query(SessionData)
        .filter(SessionData.id == session_id, SessionData.user_id == user.uid)
        .first()
    )
    # 404 for someone else's report too: a 403 would confirm that it exists.
    if row is None or not row.report_json:
        raise HTTPException(404, "Report not found.")
    return {
        "id": row.id,
        "question_id": row.question_id,
        "title": row.scenario_title,
        "category": row.category,
        "difficulty": row.difficulty,
        "duration": row.duration,
        "time": as_utc(row.timestamp).isoformat() if row.timestamp else None,
        "transcript": row.transcript or "",
        "report": loads(row.report_json),
    }


@router.delete("/reports/{session_id}")
@limiter.limit("30/minute")
def delete_report(
    request: Request,
    session_id: int,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, str]:
    forget_answer(db, user.uid, session_id)
    deleted = (
        db.query(SessionData)
        .filter(SessionData.id == session_id, SessionData.user_id == user.uid)
        .delete(synchronize_session=False)
    )
    db.commit()
    if not deleted:
        raise HTTPException(404, "Report not found.")
    return {"status": "deleted"}


@router.get("/insights")
@limiter.limit("60/minute")
def get_insights(
    request: Request,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
) -> Dict[str, Any]:
    rows = (
        db.query(SessionData.skills_json)
        .filter(SessionData.user_id == user.uid, SessionData.source == "server")
        .order_by(SessionData.timestamp.desc())
        .limit(50)
        .all()
    )
    history = [loads(r.skills_json) for r in reversed(rows)]
    summary = skill_summary(history)
    focus: Optional[Dict[str, Any]] = recommendation(summary)
    if focus:
        q = (
            db.query(Question)
            .filter(Question.is_active.is_(True), Question.category == focus["category"])
            .order_by(Question.id)
            .offset(len(history) % 5)
            .first()
        )
        focus["question"] = (
            {"id": q.id, "text": q.text, "category": q.category,
             "difficulty": q.difficulty, "duration": q.duration}
            if q
            else None
        )
    return {"sessions": len(history), "skills": summary, "focus": focus}
