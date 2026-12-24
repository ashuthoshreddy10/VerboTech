"""Blind human ratings, to find out whether the scores deserve trust.

Raters are people invited with the rater role, or named in ``BENCHMARK_RATERS``
(comma-separated account ids). Each sees only the answers assigned to them with
``python -m jobs.benchmark assign``: anonymous answers from a prepared dataset,
never a user's own session. They are never shown the AI's score or that another
rater's score exists, either of which would pull their rating towards it. A
rating cannot be changed once it is saved.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from auth import AuthenticatedUser, get_current_user
import access
from db import BenchmarkAssignment, BenchmarkItem, BenchmarkRating, get_db
from rate_limit import limiter

router = APIRouter(prefix="/api/benchmark", tags=["benchmark"])

RUBRIC = {
    "relevance": "Does it answer the question that was asked?",
    "reasoning": "Do the reasons given support what they say?",
    "evidence": "Are claims backed by examples, facts or results?",
    "structure": "Is it easy to follow from start to finish?",
    "specificity": "Is it concrete, or could anybody have said it?",
    "communication": "Would a stranger understand it on one hearing? Ignore accent and grammar slips.",
    "adaptability": "If something changed or was challenged, did they adjust? Leave empty if nothing was.",
    "recovery": "If they got stuck or made a mistake, did they get back on track? Leave empty if they did not.",
}


def raters() -> set:
    return {r.strip() for r in os.getenv("BENCHMARK_RATERS", "").split(",") if r.strip()}


def is_rater(user: AuthenticatedUser, got: access.Access) -> bool:
    return user.uid in raters() or got.role == "rater"


def rater(user: AuthenticatedUser = Depends(get_current_user), db: Session = Depends(get_db)) -> AuthenticatedUser:
    if not is_rater(user, access.check(db, user)):
        raise HTTPException(404, "Not found.")
    return user


class Rating(BaseModel):
    scores: Dict[str, int] = Field(min_length=1, max_length=len(RUBRIC))
    # Why, or what made it hard to judge. Explains disagreements later.
    note: Optional[str] = Field(default=None, max_length=500)

    @field_validator("scores")
    @classmethod
    def known(cls, value: Dict[str, int]) -> Dict[str, int]:
        if not set(value) <= set(RUBRIC) or any(not 0 <= v <= 4 for v in value.values()):
            raise ValueError("Scores are 0 to 4, on the listed criteria.")
        if not {"relevance", "reasoning", "evidence", "structure", "specificity", "communication"} <= set(value):
            raise ValueError("The first six criteria are required.")
        return value


@router.get("/next")
@limiter.limit("60/minute")
def next_item(request: Request, db: Session = Depends(get_db), user: AuthenticatedUser = Depends(rater)) -> Dict[str, Any]:
    done = {r.item_id for r in db.query(BenchmarkRating.item_id).filter(BenchmarkRating.user_id == user.uid).all()}
    items = (
        db.query(BenchmarkItem)
        .join(BenchmarkAssignment, BenchmarkAssignment.item_id == BenchmarkItem.id)
        .filter(BenchmarkAssignment.user_id == user.uid)
        .all()
    )
    # A fixed shuffle per rater, so order effects do not line up between people.
    items.sort(key=lambda i: hashlib.sha256(f"{user.uid}:{i.id}".encode()).hexdigest())
    left = [i for i in items if i.id not in done]
    item = left[0] if left else None
    return {
        "rubric": RUBRIC, "done": len(items) - len(left), "total": len(items),
        "item": {"id": item.id, "question": item.question, "transcript": item.transcript} if item else None,
    }


@router.post("/{item_id}", status_code=201)
@limiter.limit("60/minute")
def rate(
    request: Request, item_id: str, body: Rating,
    db: Session = Depends(get_db), user: AuthenticatedUser = Depends(rater),
) -> Dict[str, str]:
    if not db.query(BenchmarkAssignment.item_id).filter(
        BenchmarkAssignment.item_id == item_id, BenchmarkAssignment.user_id == user.uid
    ).first():
        raise HTTPException(404, "That answer is not assigned to you.")
    if db.query(BenchmarkRating.id).filter(
        BenchmarkRating.item_id == item_id, BenchmarkRating.user_id == user.uid
    ).first():
        raise HTTPException(409, "You have already rated this one.")
    db.add(BenchmarkRating(
        item_id=item_id, user_id=user.uid, scores_json=json.dumps(body.scores), note=(body.note or "").strip() or None,
    ))
    db.commit()
    return {"status": "recorded"}
