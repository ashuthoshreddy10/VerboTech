"""Shared pieces for the interview intelligence tests.

``Script`` stands in for the language model. It answers by the kind of request,
recognised by the system prompt, so a test says what the model finds and not in
which order it is called. What the real model does is measured separately by
``evals/run_live.py``; nothing here is evidence of model quality.
"""
from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_market.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from fastapi.testclient import TestClient  # noqa: E402

import db as database  # noqa: E402
import main  # noqa: E402
from auth import AuthenticatedUser, get_current_user, get_signed_in_user  # noqa: E402
from intelligence import arena, claims, judge, multilingual, questions, reasoning  # noqa: E402
from reports import store_session  # noqa: E402

KINDS = {
    reasoning._SYSTEM: "graph", claims._EXTRACT: "claims", claims._COMPARE: "compare",
    arena._WRITE: "versions", arena._JUDGE: "blind", judge.SYSTEM: "judge",
    questions._SYSTEM: "question", multilingual._SYSTEM: "bilingual",
}


class Script:
    model = "scripted"

    def __init__(self, **replies):
        self.replies, self.calls = replies, []

    async def chat(self, messages, **_):
        kind = KINDS.get(messages[0]["content"], "other")
        self.calls.append((kind, messages[1]["content"]))
        reply = self.replies.get(kind)
        if callable(reply):
            reply = reply(messages[1]["content"])
        if isinstance(reply, list):
            reply = reply.pop(0) if reply else None
        return reply if isinstance(reply, str) else json.dumps(reply) if reply is not None else ""

    def count(self, kind):
        return sum(k == kind for k, _ in self.calls)


def levels(names, level, quote=""):
    return {"criteria": {n: {"level": level, "quote": quote, "note": "n"} for n in names}, "feedback": "Do this."}


def scored(transcript, score=70.0, **extra):
    return {
        "valid": True, "mode": "voice", "communication_score": score, "score_version": 2, "legacy_score": 60.0,
        "score_kind": "full", "skills": {"relevance": 80.0, "evidence": 50.0},
        "transcript": {"text": transcript, "words": extra.pop("words", None)},
        "modalities": {"vision": "not_captured", "relevance": "available"},
        "metrics": {"speech": {"pause_count": 2, "hesitations": []},
                    "semantic": {"word_count": len(transcript.split())},
                    "lexical": {"signals": {"filler_rate_per_min": 2.0}}},
        **extra,
    }


class ApiCase(unittest.TestCase):
    ANA, BEN = AuthenticatedUser(uid="vt2-ana"), AuthenticatedUser(uid="vt2-ben")

    @classmethod
    def setUpClass(cls):
        database.init_db()
        main.limiter.enabled = False
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        main.limiter.enabled = True

    def setUp(self):
        for who in (self.BEN, self.ANA):
            self.as_(who)
            self.client.delete("/api/account")

    def tearDown(self):
        main.app.dependency_overrides.clear()

    def as_(self, user):
        main.app.dependency_overrides[get_current_user] = lambda: user
        main.app.dependency_overrides[get_signed_in_user] = lambda: user

    def model(self, **replies):
        script = Script(**replies)
        patcher = patch("ml.llm.structured.get_llm_provider", return_value=script)
        patcher.start()
        self.addCleanup(patcher.stop)
        return script

    def store(self, transcript, user=None, question="Tell me about a project.", **extra):
        meta = extra.pop("meta", {})
        return store_session((user or self.ANA).uid, scored(transcript, **extra), {"title": question, **meta}, 30)
