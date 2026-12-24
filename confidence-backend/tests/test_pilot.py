"""The invited trial: who gets in, what admins can see, and lost connections."""
from __future__ import annotations

import asyncio
import datetime
import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.support import ApiCase, scored  # noqa: E402

import access  # noqa: E402
import db as database  # noqa: E402
import main  # noqa: E402
import usage  # noqa: E402
from auth import AuthenticatedUser  # noqa: E402

BOSS = AuthenticatedUser(uid="p-boss", email="Boss@Example.com", email_verified=True)
ANA = AuthenticatedUser(uid="p-ana", email="ana@example.com", email_verified=True)
FAKE = AuthenticatedUser(uid="p-fake", email="ana@example.com", email_verified=False)
EVE = AuthenticatedUser(uid="p-eve", email="eve@example.com", email_verified=True)
PEOPLE = {"boss": BOSS, "ana": ANA, "fake": FAKE, "eve": EVE}


def token_owner(token):
    from auth import AuthError
    if token not in PEOPLE:
        raise AuthError("no")
    return PEOPLE[token]


class PilotCase(unittest.TestCase):
    """Goes through the real sign-in check, with only the token's owner faked."""

    @classmethod
    def setUpClass(cls):
        ApiCase.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        main.limiter.enabled = True

    def setUp(self):
        main.app.dependency_overrides.clear()
        self.clear()
        self.addCleanup(self.clear)
        for patcher in (
            patch.dict(os.environ, {"INVITE_ONLY": "true", "ADMIN_EMAILS": "boss@example.com"}),
            patch("auth.verify_id_token", token_owner), patch("main.verify_id_token", token_owner),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def clear():
        with database.session_scope() as db:
            for model in (database.PilotMember, database.PilotFeedback, database.UsageEvent):
                db.query(model).delete()
            for model in (database.SessionData, database.BehaviourSnapshot):
                db.query(model).filter(model.user_id.like("p-%")).delete()

    def call(self, who, method, path, body=None):
        return self.client.request(method, path, json=body, headers={"Authorization": f"Bearer {who}"})

    def invite(self, email="ana@example.com", role="participant"):
        return self.call("boss", "POST", "/api/pilot/members", {"email": email, "role": role})


class TestInvitations(PilotCase):
    def test_the_gate_is_on_unless_this_is_a_test_environment(self):
        for env, expected in (
            ({}, True), ({"ENVIRONMENT": "production"}, True), ({"ENVIRONMENT": "staging"}, True),
            ({"ENVIRONMENT": "test"}, False), ({"INVITE_ONLY": "false"}, False), ({"INVITE_ONLY": "flase"}, True),
            ({"INVITE_ONLY": "true", "ENVIRONMENT": "test"}, True),
        ):
            with patch.dict(os.environ, env):
                for name in {"INVITE_ONLY", "ENVIRONMENT"} - set(env):
                    os.environ.pop(name, None)
                self.assertEqual(access.invite_only(), expected, env)

    def test_a_stranger_can_do_nothing_but_leave_with_their_data(self):
        self.assertEqual(self.call("eve", "GET", "/api/questions").status_code, 403)
        self.assertEqual(self.call("eve", "GET", "/api/account/consent").status_code, 403)
        got = self.call("eve", "GET", "/api/pilot/access").json()
        self.assertEqual((got["allowed"], got["reason"]), (False, "not_invited"))
        self.assertEqual(self.call("eve", "GET", "/api/account/export").status_code, 200)
        self.assertEqual(self.call("eve", "DELETE", "/api/account").status_code, 200)

    def test_every_other_route_refuses_a_stranger(self):
        open_to_all = {"/", "/health", "/api/client-errors", "/api/pilot/access", "/api/account/export", "/api/account"}
        checked = 0
        for path, operations in main.app.openapi()["paths"].items():
            if path in open_to_all:
                continue
            for method in operations:
                url = path.replace("{session_id}", "1").replace("{user_id}", "p-eve")
                for name in ("run_id", "item_id", "stream_id", "claim_id", "link_id", "cohort_id", "plan_id", "code"):
                    url = url.replace("{%s}" % name, "1")
                self.assertEqual(self.call("eve", method.upper(), url, {}).status_code, 403, f"{method} {path}")
                checked += 1
        self.assertGreater(checked, 45)

    def test_an_invited_person_gets_in_once_their_address_is_verified(self):
        self.assertEqual(self.invite("  ANA@example.com ").status_code, 201)
        self.assertEqual(self.call("fake", "GET", "/api/questions").status_code, 403)
        self.assertEqual(self.call("fake", "GET", "/api/pilot/access").json()["reason"], "verify_email")
        self.assertEqual(self.call("ana", "GET", "/api/questions").status_code, 200)
        self.assertEqual(self.call("fake", "GET", "/api/questions").status_code, 403, "still not theirs")
        member = self.call("boss", "GET", "/api/pilot/members").json()["members"][0]
        self.assertEqual((member["email"], member["status"]), ("ana@example.com", "joined"))

    def test_an_unverified_address_does_not_learn_whether_it_was_invited(self):
        before = self.call("fake", "GET", "/api/pilot/access").json()
        self.invite()
        self.assertEqual(self.call("fake", "GET", "/api/pilot/access").json(), before)

    def test_removal_takes_effect_at_once(self):
        self.invite()
        self.assertEqual(self.call("ana", "GET", "/api/questions").status_code, 200)
        self.assertEqual(self.call("boss", "POST", "/api/pilot/members/remove", {"email": "ana@example.com"}).status_code, 200)
        self.assertEqual(self.call("ana", "GET", "/api/questions").status_code, 403)
        self.assertEqual(self.call("ana", "GET", "/api/account/export").status_code, 200)
        self.invite()
        self.assertEqual(self.call("ana", "GET", "/api/questions").status_code, 200)

    def test_deleting_an_account_deletes_the_invitation_too(self):
        self.invite()
        self.call("ana", "GET", "/api/questions")
        self.assertEqual(self.call("ana", "DELETE", "/api/account").json()["rows"]["pilot_members"], 1)
        self.assertEqual(self.call("ana", "GET", "/api/questions").status_code, 403)

    def test_only_admins_run_the_trial(self):
        self.invite()
        for method, path, body in (
            ("GET", "/api/pilot/members", None), ("GET", "/api/pilot/health", None), ("GET", "/api/pilot/feedback", None),
            ("POST", "/api/pilot/members", {"email": "x@example.com", "role": "admin"}),
            ("POST", "/api/pilot/members/remove", {"email": "ana@example.com"}),
        ):
            self.assertEqual(self.call("ana", method, path, body).status_code, 404, path)
        self.invite(role="admin")
        self.assertEqual(self.call("ana", "GET", "/api/pilot/members").status_code, 200)
        self.assertEqual(self.call("ana", "POST", "/api/pilot/members/remove", {"email": "ana@example.com"}).status_code, 409)

    def test_the_size_limit_holds(self):
        with patch("routes.pilot.MAX_MEMBERS", 1):
            self.assertEqual(self.invite().status_code, 201)
            self.assertEqual(self.invite("two@example.com").status_code, 409)
            self.assertEqual(self.invite(role="rater").status_code, 201, "a role change is not a new person")

    def test_nonsense_addresses_are_refused(self):
        for bad in ("", "ana", "a@b", "a b@example.com", "a@example.com,b@example.com"):
            self.assertEqual(self.invite(bad).status_code, 422, bad)

    def test_a_rater_role_opens_the_rating_page_and_nothing_else(self):
        self.invite()
        self.assertEqual(self.call("ana", "GET", "/api/benchmark/next").status_code, 404)
        self.invite(role="rater")
        self.assertEqual(self.call("ana", "GET", "/api/benchmark/next").status_code, 200)
        self.assertEqual(self.call("ana", "GET", "/api/pilot/health").status_code, 404)

    def test_a_stranger_cannot_open_a_recording(self):
        with self.client.websocket_connect("/ws/stream/p1") as ws:
            self.assertEqual(ws.receive_json()["type"], "ready")
            ws.send_json({"type": "hello", "id_token": "eve"})
            self.assertEqual(ws.receive_json()["code"], "not_invited")
            self.assertEqual(ws.receive()["code"], main.WS_CLOSE_NOT_INVITED)


class TestHealth(PilotCase):
    def test_counts_without_content(self):
        self.invite()
        self.call("ana", "GET", "/api/questions")
        for outcome, seconds in (("scored", 2.0), ("scored", 4.0), ("delivery_only", 30.0), ("analysis_error", 1.0)):
            usage.record("answer", outcome, user_id=ANA.uid, seconds=seconds)
        self.client.post("/api/client-errors", json={"message": "x is undefined", "page": "/practice?code=secret"})
        self.assertEqual(self.call("ana", "POST", "/api/pilot/feedback", {"kind": "score", "message": "Too low", "rating": 2}).status_code, 201)
        self.assertEqual(self.call("ana", "POST", "/api/pilot/feedback", {"kind": "score", "message": "  "}).status_code, 422)
        reply = self.call("boss", "GET", "/api/pilot/health")
        got = reply.json()
        self.assertEqual((got["answers"]["attempted"], got["answers"]["scored"], got["answers"]["without_judge"]), (4, 3, 1))
        self.assertEqual(got["answers"]["not_scored"], {"analysis_error": 1})
        self.assertEqual(got["answers"]["median_seconds"], 4.0)
        self.assertEqual(got["people"]["active"], 1)
        self.assertEqual(got["browser_errors"], [{"message": "x is undefined", "page": "/practice", "count": 1}])
        for private in ("Too low", "ana@", ANA.uid, "secret"):
            self.assertNotIn(private, reply.text)
        said = self.call("boss", "GET", "/api/pilot/feedback")
        self.assertEqual(said.json()[0]["message"], "Too low")
        self.assertNotIn(ANA.uid, said.text)

    def test_counting_never_breaks_what_it_counts(self):
        with patch("usage.session_scope", side_effect=RuntimeError("down")), self.assertLogs("usage", "ERROR"):
            usage.record("answer", "scored")

    def test_old_counts_are_dropped(self):
        from jobs.purge_expired import purge
        usage.record("answer", "scored", user_id=ANA.uid)
        later = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=usage.KEEP_DAYS + 1)
        with patch("jobs.purge_expired._purge", return_value=0):
            purge(365, later)
        with database.session_scope() as db:
            self.assertEqual(db.query(database.UsageEvent).count(), 0)


class TestLostConnection(PilotCase):
    def setUp(self):
        super().setUp()
        self.invite()
        self.runs = []

        async def analyse(*_):
            self.runs.append(1)
            return scored("I fixed the slow query because it blocked everyone.")

        patcher = patch("main._run_final_analysis", analyse)
        patcher.start()
        self.addCleanup(patcher.stop)

    def finish(self, stream):
        with self.client.websocket_connect(f"/ws/stream/{stream}") as ws:
            ws.receive_json()
            ws.send_json({"type": "hello", "id_token": "ana"})
            self.assertEqual(ws.receive_json()["type"], "hello_ack")
            ws.send_json({"action": "finish", "mode": "voice"})
            while True:
                got = ws.receive_json()
                if got["type"] == "final_result" or "communication_score" in got:
                    return got

    def test_the_score_is_found_after_the_browser_disconnects(self):
        # Called directly: the test client stops the server's work when it
        # disconnects, which a real server does not.
        class Gone:
            client_state = application_state = main.WebSocketState.DISCONNECTED

        state = main._StreamState("lost-1", None)
        state.user, state.vad = ANA, type("Vad", (), {"speech_seconds": 5.0})()
        seen = []
        real = main._score_and_store

        async def watched(*args):
            seen.append(self.call("ana", "GET", "/api/recordings/lost-1").json()["state"])
            return await real(*args)

        with patch("main._score_and_store", watched):
            asyncio.run(main._handle_text_frame(Gone(), state, json.dumps({"action": "finish", "mode": "voice"})))
        self.assertEqual(seen, ["working"])
        got = self.call("ana", "GET", "/api/recordings/lost-1").json()
        self.assertEqual(got["state"], "done")
        self.assertEqual(self.call("ana", "GET", f"/api/reports/{got['session_id']}").status_code, 200)
        self.invite("eve@example.com")
        self.assertEqual(self.call("eve", "GET", "/api/recordings/lost-1").json(), {"state": "unknown", "session_id": None})

    def test_the_same_recording_is_scored_once(self):
        first = self.finish("twice-1")
        self.assertTrue(first["valid"])
        self.assertEqual(self.finish("twice-1")["status"], "already_sent")
        self.assertEqual(len(self.runs), 1)
        with database.session_scope() as db:
            self.assertEqual(db.query(database.SessionData).filter_by(user_id=ANA.uid).count(), 1)
            self.assertEqual([e.outcome for e in db.query(database.UsageEvent).all()], ["scored"])


if __name__ == "__main__":
    unittest.main()
