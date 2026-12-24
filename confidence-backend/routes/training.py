"""Guided exercises: recovery, ladder, transfer, zero-cue and bilingual."""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import random
import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

from auth import AuthenticatedUser, get_current_user
from db import SkillMastery, TrainingRun, as_utc, session_scope
from intelligence import mastery, service, training
from intelligence.multilingual import LANGUAGES
from intelligence.questions import PERSONAS
from rate_limit import limiter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/training", tags=["training"])


class StartRequest(BaseModel):
    kind: Literal["recovery", "ladder", "transfer", "zero_cue", "bilingual"]
    intensity: Literal["gentle", "standard", "intense"] = "standard"
    persona: str = "neutral"
    topic: str = Field(default="", max_length=120)
    question: str = Field(default="", max_length=400)
    language: Optional[str] = None
    length: int = Field(default=5, ge=3, le=8)

    @model_validator(mode="after")
    def check(self) -> "StartRequest":
        if self.persona not in PERSONAS:
            raise ValueError("Unknown interviewer.")
        if self.kind == "ladder" and len(self.topic.strip()) < 2:
            raise ValueError("Choose a topic.")
        if self.kind == "bilingual" and self.language not in LANGUAGES:
            raise ValueError("Choose a language.")
        return self


class AnswerRequest(BaseModel):
    turn: int = Field(ge=0, le=20)
    session_id: Optional[int] = None
    # Typing is an alternative for anyone who cannot or would rather not speak,
    # and for languages speech recognition is weak in.
    text: str = Field(default="", max_length=8000)


class ClarifyRequest(BaseModel):
    turn: int = Field(ge=0, le=20)
    text: str = Field(min_length=3, max_length=300)


def _public(run: Dict[str, Any]) -> Dict[str, Any]:
    """What the browser may see. Feedback waits until the end, so nobody is
    coached (or put off) halfway through."""
    done = run["status"] == "done"
    turns = []
    for index, turn in enumerate(run["turns"]):
        turns.append({
            "index": index, "question": turn["question"], "duration": turn["duration"],
            "language": turn["language"], "interrupt": turn["interrupt"],
            "clarifications": turn["clarifications"], "level": turn.get("level"),
            "label": turn["label"] if run["kind"] != "zero_cue" else None,
            "answered": turn["answer"] is not None,
            **({
                "session_id": (turn["answer"] or {}).get("session_id"),
                "transcript": (turn["answer"] or {}).get("transcript"),
                "typed": (turn["answer"] or {}).get("typed", False),
                "evaluation": turn["evaluation"], "skill": turn.get("skill"),
            } if done else {}),
        })
    config = {k: v for k, v in run["config"].items() if k not in ("seed", "bank")}
    return {
        "id": run["id"], "kind": run["kind"], "status": run["status"], "config": config, "turns": turns,
        "planned": training.planned_turns(run["config"]), "result": run["result"], "created_at": run["created_at"],
    }


def _as_dict(row: TrainingRun) -> Dict[str, Any]:
    return {
        "id": row.id, "kind": row.kind, "status": row.status, "revision": row.revision,
        "config": json.loads(row.config_json), "turns": json.loads(row.turns_json),
        "result": json.loads(row.result_json) if row.result_json else None,
        "created_at": as_utc(row.created_at).isoformat() if row.created_at else None,
    }


def _load(user_id: str, run_id: str) -> Dict[str, Any]:
    with session_scope() as db:
        row = db.query(TrainingRun).filter(TrainingRun.id == run_id, TrainingRun.user_id == user_id).first()
        if row is None:
            raise HTTPException(404, "That exercise was not found.")
        return _as_dict(row)


def _save(run: Dict[str, Any]) -> None:
    """Write the run only if nobody else has since it was read."""
    with session_scope() as db:
        changed = (
            db.query(TrainingRun)
            .filter(TrainingRun.id == run["id"], TrainingRun.revision == run["revision"])
            .update({
                "turns_json": json.dumps(run["turns"]), "status": run["status"],
                "config_json": json.dumps(run["config"]),
                "result_json": json.dumps(run["result"]) if run["result"] else None,
                "finished_at": datetime.datetime.now(datetime.timezone.utc) if run["status"] == "done" else None,
                "revision": run["revision"] + 1,
            }, synchronize_session=False)
        )
    if not changed:
        raise HTTPException(409, "This exercise moved on in another tab. Reload to continue.")


def _beliefs(user_id: str) -> Dict[str, Any]:
    with session_scope() as db:
        return service.beliefs(db, user_id)


def _learn(user_id: str, turn: Dict[str, Any], keep: bool) -> Dict[str, Any]:
    """The estimates after this answer.

    Called once without ``keep`` to choose the next question, and once with it
    after the answer is safely recorded, so an answer sent twice counts once.
    """
    criteria = (turn.get("evaluation") or {}).get("criteria") or {}
    now = datetime.datetime.now(datetime.timezone.utc)
    with session_scope() as db:
        rows = {r.skill: r for r in db.query(SkillMastery).filter(SkillMastery.user_id == user_id).all()}
        for skill in mastery.SKILLS:
            level = (criteria.get(skill) or {}).get("level")
            if level is None:
                continue
            row = rows.get(skill)
            if row is None:
                row = SkillMastery(
                    user_id=user_id, skill=skill, mean=mastery.PRIOR_MEAN, variance=mastery.PRIOR_VAR,
                    observations=0, updated_at=now,
                )
                db.add(row)
            days = (now - as_utc(row.updated_at)).total_seconds() / 86400
            row.mean, row.variance = mastery.update(row.mean, row.variance, turn["level"], level / 4.0, days)
            row.observations += 1
            row.updated_at = now
        db.flush()
        known = service.beliefs(db, user_id)
        if not keep:
            db.rollback()
        return known


@router.get("/options")
@limiter.limit("60/minute")
def options(request: Request, user: AuthenticatedUser = Depends(get_current_user)) -> Dict[str, Any]:
    return {
        "personas": [{"id": k, "label": v[0]} for k, v in PERSONAS.items()],
        "languages": [
            {"id": k, "name": v.name, "native": v.native, "speech_is_rough": v.speech_is_rough}
            for k, v in LANGUAGES.items()
        ],
        "intensities": [
            {"id": k, "disruptions": [training.DISRUPTIONS[d]["label"] for d in v]}
            for k, v in training.INTENSITY.items()
        ],
    }


@router.post("", status_code=201)
@limiter.limit("10/minute")
async def start(
    request: Request, body: StartRequest, user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    config: Dict[str, Any] = {"kind": body.kind, "persona": body.persona, "seed": random.randrange(2**31)}
    if body.question.strip() and body.kind in ("recovery", "transfer", "bilingual"):
        config["question"] = body.question.strip()
    if body.kind == "recovery":
        config["intensity"] = body.intensity
    elif body.kind == "ladder":
        config.update(topic=body.topic.strip(), length=body.length)
    elif body.kind == "bilingual":
        config["language"] = body.language
    known = await asyncio.to_thread(_beliefs, user.uid)
    turn = await training.first_turn(config, known)

    def create() -> Dict[str, Any]:
        with session_scope() as db:
            row = TrainingRun(
                id=uuid.uuid4().hex, user_id=user.uid, kind=body.kind, status="active",
                config_json=json.dumps(config), turns_json=json.dumps([turn]), revision=0,
            )
            db.add(row)
            db.flush()
            return _as_dict(row)

    return _public(await asyncio.to_thread(create))


@router.get("")
@limiter.limit("60/minute")
def list_runs(request: Request, user: AuthenticatedUser = Depends(get_current_user)) -> List[Dict[str, Any]]:
    with session_scope() as db:
        rows = (
            db.query(TrainingRun).filter(TrainingRun.user_id == user.uid)
            .order_by(TrainingRun.created_at.desc()).limit(30).all()
        )
        out = []
        for row in rows:
            run = _as_dict(row)
            out.append({
                "id": run["id"], "kind": run["kind"], "status": run["status"], "created_at": run["created_at"],
                "topic": run["config"].get("topic"), "answered": sum(t["answer"] is not None for t in run["turns"]),
                "planned": training.planned_turns(run["config"]), "score": (run["result"] or {}).get("score"),
            })
        return out


@router.get("/{run_id}")
@limiter.limit("60/minute")
def get_run(request: Request, run_id: str, user: AuthenticatedUser = Depends(get_current_user)) -> Dict[str, Any]:
    return _public(_load(user.uid, run_id))


@router.delete("/{run_id}")
@limiter.limit("30/minute")
def delete_run(request: Request, run_id: str, user: AuthenticatedUser = Depends(get_current_user)) -> Dict[str, str]:
    with session_scope() as db:
        if not db.query(TrainingRun).filter(TrainingRun.id == run_id, TrainingRun.user_id == user.uid).delete():
            raise HTTPException(404, "That exercise was not found.")
    return {"status": "deleted"}


def _current(run: Dict[str, Any], index: int) -> Dict[str, Any]:
    if run["status"] != "active":
        raise HTTPException(409, "This exercise is already finished.")
    if index != len(run["turns"]) - 1 or run["turns"][index]["answer"] is not None:
        raise HTTPException(409, "That question was already answered. Reload to continue.")
    return run["turns"][index]


@router.post("/{run_id}/clarify")
@limiter.limit("20/minute")
def clarify(
    request: Request, run_id: str, body: ClarifyRequest, user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    run = _load(user.uid, run_id)
    turn = _current(run, body.turn)
    if run["kind"] != "zero_cue":
        raise HTTPException(409, "This exercise does not take questions.")
    if len(turn["clarifications"]) >= 3:
        raise HTTPException(409, "You have asked enough. Answer with what you have.")
    reply = training.clarify(turn)
    turn["clarifications"].append({"asked": body.text.strip(), "reply": reply})
    _save(run)
    return {"reply": reply, "clarifications": turn["clarifications"]}


@router.post("/{run_id}/answer")
@limiter.limit("20/minute")
async def answer(
    request: Request, run_id: str, body: AnswerRequest, user: AuthenticatedUser = Depends(get_current_user)
) -> Dict[str, Any]:
    """Record an answer, judge it, and return the next question or the result."""
    run = await asyncio.to_thread(_load, user.uid, run_id)
    turn = _current(run, body.turn)
    if body.session_id is not None:
        stored = await asyncio.to_thread(service.load_answer, user.uid, body.session_id)
        # It has to be the answer to this question, not any good answer of theirs.
        if stored is None or stored["question_id"] != f"{run_id}:{body.turn}" or stored["question"] != turn["question"]:
            raise HTTPException(409, "That recording does not belong to this question.")
        turn["answer"] = {
            "session_id": body.session_id, "transcript": stored["transcript"], "split": stored["split"], "typed": False,
        }
    else:
        text = body.text.strip()
        if len(text) < 10:
            raise HTTPException(422, "Say or write a little more first.")
        turn["answer"] = {"session_id": None, "transcript": text, "split": None, "typed": True}

    turns, config = run["turns"], run["config"]
    known = await asyncio.to_thread(_beliefs, user.uid)
    if run["kind"] == "ladder":
        # The next question depends on how this one went.
        turn["evaluation"] = await training.evaluate(config, turns)
        known = await asyncio.to_thread(_learn, user.uid, turn, False)
        following = await training.next_turn(config, turns, known)
    else:
        turn["evaluation"], following = await asyncio.gather(
            training.evaluate(config, turns), training.next_turn(config, turns, known)
        )
    if following is not None:
        turns.append(following)
    else:
        run["status"] = "done"
        run["result"] = training.summarise(config, turns)
    await asyncio.to_thread(_save, run)
    if run["kind"] == "ladder":
        await asyncio.to_thread(_learn, user.uid, turn, True)
    return _public(run)
