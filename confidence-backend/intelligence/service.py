"""Load a stored answer, analyse it once, and keep the result."""
from __future__ import annotations

import asyncio
import json
import logging
import weakref
from statistics import mean, stdev
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db import (
    AnswerArena, BehaviourSnapshot, ClaimLink, ReasoningGraph, SessionData, SkillMastery, TrainingRun,
    UserPreference, as_utc, session_scope,
)
from intelligence import claims, reasoning
from ml.llm.base import LLMProvider
from ml.scoring.readiness import DIMENSIONS, JUDGE_SPREAD, SCORE_VERSION, VALIDATED
from reports import loads

logger = logging.getLogger(__name__)

# One analysis at a time per session. The report page and the follow-up can both
# ask within a second of each other, and each analysis is paid for.
_locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


def session_lock(session_id: int, work: str = "analysis") -> asyncio.Lock:
    """One at a time per answer and kind of work, so the arena never delays the map."""
    key = f"{work}:{session_id}"
    lock = _locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _locks[key] = lock
    return lock


def preferences(user_id: str) -> Dict[str, Any]:
    with session_scope() as db:
        row = db.query(UserPreference).filter(UserPreference.user_id == user_id).first()
        return {
            "allow_visual": row.allow_visual if row else True,
            "remember_claims": row.remember_claims if row else True,
            "retention_days": row.retention_days if row else None,
        }


def load_answer(user_id: str, session_id: int) -> Optional[Dict[str, Any]]:
    """The question and transcript as we stored them, only for their owner."""
    with session_scope() as db:
        row = (
            db.query(SessionData)
            .filter(SessionData.id == session_id, SessionData.user_id == user_id, SessionData.source == "server")
            .first()
        )
        if row is None:
            return None
        return {
            "id": row.id, "question": row.scenario_title or "", "question_id": row.question_id,
            "interview_id": row.interview_id, "category": row.category or "", "transcript": row.transcript or "",
            "relevance": row.relevance_score, "score": row.confidence_score,
            "split": loads(row.report_json).get("split"),
        }


def _stored_graph(session_id: int) -> Optional[Dict[str, Any]]:
    with session_scope() as db:
        row = db.query(ReasoningGraph).filter(ReasoningGraph.session_id == session_id).first()
        return json.loads(row.graph_json) if row else None


async def _graph(user_id: str, answer: Dict[str, Any], provider: Optional[LLMProvider]) -> Optional[Dict[str, Any]]:
    stored = await asyncio.to_thread(_stored_graph, answer["id"])
    if stored:
        return stored
    graph = await reasoning.extract_graph(answer["question"], answer["transcript"], answer["category"], provider)
    if graph is None:
        return None
    payload = graph.model_dump()

    def save() -> None:
        from ml.llm.factory import get_llm_provider

        try:
            with session_scope() as db:
                # Deleted while the model was thinking: keep nothing.
                if not db.query(SessionData.id).filter(SessionData.id == answer["id"]).first():
                    return
                db.add(ReasoningGraph(
                    session_id=answer["id"], user_id=user_id, rubric=graph.rubric,
                    prompt_version=reasoning.PROMPT_VERSION, graph_json=json.dumps(payload),
                    model=getattr(provider or get_llm_provider(), "model", None),
                ))
        except IntegrityError:
            logger.info("Graph for session %s was stored by another request", answer["id"])

    await asyncio.to_thread(save)
    return payload


async def analyse(
    user_id: str, session_id: int, provider: Optional[LLMProvider] = None
) -> Optional[Dict[str, Any]]:
    """Reasoning graph, and claims compared with earlier ones. ``None`` if not theirs."""
    answer = await asyncio.to_thread(load_answer, user_id, session_id)
    if answer is None:
        return None
    if not answer["transcript"]:
        return {"graph": None, "links": [], "memory": "expired"}
    lock = session_lock(session_id)
    async with lock:
        prefs = await asyncio.to_thread(preferences, user_id)
        already = await asyncio.to_thread(_claims_checked, session_id)

        async def memory() -> str:
            if not prefs["remember_claims"]:
                return "off"
            if already:
                return "ok"
            done = await claims.remember(
                user_id=user_id, session_id=session_id, question=answer["question"],
                transcript=answer["transcript"], provider=provider,
            )
            if done:
                await asyncio.to_thread(_mark_checked, session_id)
            return "ok" if done else "unavailable"

        graph, state = await asyncio.gather(_graph(user_id, answer, provider), memory())

    def read_links() -> List[Dict[str, Any]]:
        with session_scope() as db:
            return [
                link for link in claims.links_for(db, user_id, session_id) if link["relation"] in claims.ASKABLE
            ]

    return {"graph": graph, "links": await asyncio.to_thread(read_links), "memory": state}


def _claims_checked(session_id: int) -> bool:
    with session_scope() as db:
        return bool(db.query(SessionData.claims_checked).filter(SessionData.id == session_id).scalar())


def _mark_checked(session_id: int) -> None:
    with session_scope() as db:
        db.query(SessionData).filter(SessionData.id == session_id).update({"claims_checked": True})


def forget_answer(db: Session, user_id: str, session_id: int) -> None:
    """Everything derived from one answer. Called when its report is deleted."""
    claims.forget_session(db, user_id, session_id)
    for model in (ReasoningGraph, AnswerArena, BehaviourSnapshot):
        db.query(model).filter(model.session_id == session_id, model.user_id == user_id).delete(
            synchronize_session=False
        )
    # The exercise it was part of keeps its scores but not the words.
    for run in db.query(TrainingRun).filter(TrainingRun.user_id == user_id).all():
        turns = json.loads(run.turns_json)
        touched = False
        for turn in turns:
            if (turn.get("answer") or {}).get("session_id") == session_id:
                turn["answer"] = {"session_id": None, "transcript": "", "deleted": True}
                turn["evaluation"] = None
                touched = True
        if touched:
            run.turns_json = json.dumps(turns)


def open_link(user_id: str, session_id: int) -> Optional[Dict[str, Any]]:
    with session_scope() as db:
        for link in claims.links_for(db, user_id, session_id):
            if link["status"] == "open":
                return link
    return None


def beliefs(db: Session, user_id: str) -> Dict[str, Dict[str, Any]]:
    return {
        r.skill: {"mean": r.mean, "variance": r.variance, "observations": r.observations, "updated_at": r.updated_at}
        for r in db.query(SkillMastery).filter(SkillMastery.user_id == user_id).all()
    }


def _aggregate(values: Sequence[float]) -> Dict[str, Any]:
    """A mean with a range that is wide for few answers and never vanishes."""
    n = len(values)
    if not n:
        return {"score": None, "low": None, "high": None, "samples": 0, "status": "not_measured"}
    centre = mean(values)
    spread = max(JUDGE_SPREAD, stdev(values) if n > 1 else 15.0) * 1.28 / n**0.5
    half = max(3.0, spread)
    return {
        "score": round(centre), "low": round(max(0.0, centre - half)), "high": round(min(100.0, centre + half)),
        "samples": n, "status": "early" if n < 3 else "measured",
    }


RECENT = 10


def readiness_profile(db: Session, user_id: str) -> Dict[str, Any]:
    rows = (
        db.query(SessionData)
        .filter(
            SessionData.user_id == user_id, SessionData.source == "server",
            SessionData.score_version == SCORE_VERSION,
        )
        .order_by(SessionData.timestamp.desc())
        .limit(RECENT)
        .all()
    )
    seen: Dict[str, List[float]] = {name: [] for name in DIMENSIONS}
    parts: Dict[str, Dict[str, List[float]]] = {name: {} for name in DIMENSIONS}
    evidence: List[Dict[str, Any]] = []
    no_camera = no_content = follow_ups = 0
    adaptive: List[float] = []
    for row in rows:
        report = loads(row.report_json)
        modalities = report.get("modalities") or {}
        no_camera += modalities.get("vision") != "available"
        no_content += modalities.get("relevance") != "available"
        for dimension in (report.get("readiness") or {}).get("dimensions") or []:
            if dimension["score"] is None:
                continue
            seen[dimension["name"]].append(dimension["score"])
            if dimension["name"] == "answer" and row.question_id == "follow-up":
                adaptive.append(dimension["score"])
                follow_ups += 1
            for part in dimension["parts"]:
                parts[dimension["name"]].setdefault(part["name"], []).append(part["score"])
        quotes = report.get("answer_evidence") or {}
        if quotes and len(evidence) < 4:
            evidence.append({
                "session_id": row.id, "question": row.scenario_title,
                "time": as_utc(row.timestamp).isoformat() if row.timestamp else None, **quotes,
            })

    runs = (
        db.query(TrainingRun)
        .filter(TrainingRun.user_id == user_id, TrainingRun.status == "done")
        .order_by(TrainingRun.finished_at.desc())
        .limit(40)
        .all()
    )
    sources = {"follow_up": follow_ups, "ladder": 0, "transfer": 0, "zero_cue": 0}
    recovery: List[float] = []
    recovery_parts: Dict[str, List[float]] = {}
    adaptive_parts: Dict[str, List[float]] = {}
    for run in runs:
        result = loads(run.result_json)
        if result.get("score") is None:
            continue
        if run.kind == "recovery":
            recovery.append(result["score"])
            target = recovery_parts
        elif run.kind in sources:
            adaptive.append(result["score"])
            sources[run.kind] += 1
            target = adaptive_parts
        else:
            continue
        for name, item in (result.get("criteria") or {}).items():
            target.setdefault(name, []).append(item["score"])

    def dimension(name: str, label: str, values: Sequence[float], detail: Dict[str, List[float]]) -> Dict[str, Any]:
        return {
            "name": name, "label": label, **_aggregate(values[:RECENT]),
            "parts": [
                {"name": n, "score": round(mean(v)), "samples": len(v)} for n, v in sorted(detail.items())
            ],
        }

    return {
        "score_version": SCORE_VERSION, "validated": VALIDATED,
        "dimensions": [
            *(dimension(n, spec["label"], seen[n], parts[n]) for n, spec in DIMENSIONS.items()),
            dimension("adaptive", "Adaptive thinking", adaptive, adaptive_parts),
            dimension("recovery", "Recovery ability", recovery, recovery_parts),
        ],
        "adaptive_sources": sources, "evidence": evidence, "answers": len(rows),
        "missing": {"camera": no_camera, "content": no_content},
        "open_questions": db.query(ClaimLink.id)
        .filter(ClaimLink.user_id == user_id, ClaimLink.status == "open").count(),
    }
