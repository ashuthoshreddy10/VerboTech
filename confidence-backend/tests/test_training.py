"""Guided exercises, mastery, feedback integrity and the human benchmark."""
from __future__ import annotations

import itertools
import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.support import ApiCase, levels, scored  # noqa: E402

import db as database  # noqa: E402
from intelligence import mastery, training  # noqa: E402
from ml.scoring import agreement  # noqa: E402
from reports import split_at, store_session  # noqa: E402

REPLY = "I would first ask who is affected and then fix the slowest step because it blocks everyone."
QUOTE = "fix the slowest step because it blocks everyone"


def numbered(prefix="Consider"):
    """A different question every time, as the real writer is asked for."""
    names = ["alpha", "bravo", "cedar", "delta", "ember", "frost", "grove", "haven", "inlet", "jolly"]
    pairs = itertools.permutations(names, 2)
    return lambda _: {"question": "{} {} {}, why?".format(prefix, *next(pairs))}


class TestMastery(unittest.TestCase):
    def test_strong_answers_raise_and_weak_ones_lower(self):
        up, v = mastery.update(0.0, 1.5, 3, 1.0)
        down, _ = mastery.update(0.0, 1.5, 3, 0.0)
        self.assertGreater(up, 0)
        self.assertLess(down, 0)
        self.assertLess(v, 1.5, "evidence reduces uncertainty")

    def test_an_easy_success_says_less_than_a_hard_one(self):
        self.assertLess(mastery.update(0.0, 1.0, 1, 1.0)[0], mastery.update(0.0, 1.0, 5, 1.0)[0])

    def test_it_recovers_a_known_ability(self):
        import random
        rng, mean, var = random.Random(1), mastery.PRIOR_MEAN, mastery.PRIOR_VAR
        for _ in range(60):
            level = mastery.next_level(3, mean, None)
            mean, var = mastery.update(mean, var, level, float(rng.random() < mastery.expected(1.0, level)))
        self.assertAlmostEqual(mean, 1.0, delta=0.8)

    def test_levels_move_one_step_and_stay_in_range(self):
        self.assertEqual([mastery.next_level(5, 0, 1.0), mastery.next_level(1, 0, 0.0), mastery.next_level(3, 0, 0.5)], [5, 1, 3])

    def test_skills_rotate(self):
        self.assertNotEqual(mastery.next_skill({}, ["concepts", "concepts"]), "concepts")
        weak = {s: {"mean": 2.0, "variance": 0.1} for s in mastery.SKILLS}
        weak["evidence"]["mean"] = -2.0
        self.assertEqual(mastery.next_skill(weak, []), "evidence")

    def test_no_estimate_without_evidence(self):
        self.assertTrue(all(r["level"] is None for r in mastery.describe({})))


class TestSplit(unittest.TestCase):
    WORDS = [{"word": w, "start": i, "end": i + .5} for i, w in enumerate("the background was long the decision was this".split())]

    def test_before_and_after(self):
        got = split_at({"transcript": {"words": self.WORDS}}, 4)
        self.assertEqual((got["before"], got["after"]), ("the background was long", "the decision was this"))

    def test_bad_input_is_ignored(self):
        for at in (None, True, "4", 99):
            self.assertIsNone(split_at({"transcript": {"words": self.WORDS}}, at))
        self.assertIsNone(split_at({"transcript": {}}, 4))


class TestRuns(ApiCase):
    def start(self, **body):
        got = self.client.post("/api/training", json=body)
        self.assertEqual(got.status_code, 201, got.text)
        return got.json()

    def reply(self, run, text=REPLY, **extra):
        return self.client.post(f"/api/training/{run['id']}/answer", json={"turn": len(run["turns"]) - 1, "text": text, **extra})

    def finish(self, run):
        while run["status"] == "active":
            got = self.reply(run)
            self.assertEqual(got.status_code, 200, got.text)
            run = got.json()
        return run

    def test_recovery_disrupts_and_scores(self):
        script = self.model(question=numbered(), judge=levels(training.RECOVERY_CRITERIA, 3, QUOTE))
        run = self.finish(self.start(kind="recovery", intensity="standard"))
        self.assertEqual([t["label"] for t in run["turns"]], ["Opening question", "Asked to clarify", "Challenged", "The situation changes"])
        self.assertEqual((run["result"]["score"], run["result"]["judged_turns"]), (75.0, 3))
        self.assertEqual(script.count("judge"), 3)

    def test_weak_recovery_gets_exercises(self):
        self.model(question=numbered(), judge=levels(training.RECOVERY_CRITERIA, 1))
        run = self.finish(self.start(kind="recovery", intensity="gentle"))
        self.assertEqual(len(run["result"]["exercises"]), 2)

    def test_an_interruption_is_judged_from_what_came_after_it(self):
        script = self.model(question=numbered(), judge=levels(training.RECOVERY_CRITERIA, 3, "the decision was this"))
        run = self.start(kind="recovery", intensity="intense")
        self.assertTrue(run["turns"][0]["interrupt"]["text"])
        sid = store_session(self.ANA.uid, scored("the background was long the decision was this", words=TestSplit.WORDS), {
            "title": run["turns"][0]["question"], "question_id": f"{run['id']}:0", "interrupted_at": 4}, 9)
        self.assertEqual(self.reply(run, "", session_id=sid).status_code, 200)
        prompt = next(p for k, p in script.calls if k == "judge")
        self.assertIn("<answer>\nthe decision was this\n</answer>", prompt)

    def test_the_ladder_climbs_falls_and_remembers(self):
        self.model(question=numbered(), judge=[levels(training.LADDER_CRITERIA, 4, QUOTE)] * 2 + [levels(training.LADDER_CRITERIA, 0)] * 2)
        run = self.finish(self.start(kind="ladder", topic="Kafka", length=4))
        path = [t["level"] for t in run["turns"]]
        self.assertEqual([path[1] - path[0], path[2] - path[1], path[3] - path[2]], [1, 1, -1])
        self.assertEqual(len({t["question"] for t in run["turns"]}), 4)
        skills = self.client.get("/api/readiness").json()["mastery"]
        self.assertEqual({s["observations"] for s in skills}, {4})
        self.assertTrue(all(s["low"] < s["level"] < s["high"] for s in skills))

    def test_a_model_outage_runs_from_prepared_questions_without_a_score(self):
        self.model()
        run = self.finish(self.start(kind="ladder", topic="Kafka", length=3))
        self.assertEqual((run["result"]["evaluated"], run["result"]["score"]), (False, None))
        self.assertTrue(all(s["level"] is None for s in self.client.get("/api/readiness").json()["mastery"]))

    def test_transfer_notices_recitation(self):
        self.model(question=numbered(), judge=levels(training.TRANSFER_CRITERIA, 2))
        run = self.finish(self.start(kind="transfer"))
        self.assertEqual((run["result"]["repeated"], run["result"]["recited"]), (1.0, True))

    def test_zero_cue_stays_silent(self):
        self.model(judge=levels(training.ZERO_CUE_CRITERIA, 2))
        run = self.start(kind="zero_cue")
        self.assertIsNone(run["turns"][0]["label"], "a label would be a hint")
        self.assertNotIn("bank", run["config"])
        ask = lambda: self.client.post(f"/api/training/{run['id']}/clarify", json={"turn": 0, "text": "What do you mean?"})
        self.assertTrue(ask().json()["reply"])
        self.assertEqual(ask().json()["reply"], "That is all I can tell you.")
        ask()
        self.assertEqual(ask().status_code, 409)
        middle = self.reply(run).json()
        self.assertNotIn("evaluation", middle["turns"][0], "no feedback until the end")
        done = self.finish(middle)
        self.assertIsNotNone(done["turns"][0]["evaluation"])

    def test_bilingual_keeps_thinking_and_english_apart(self):
        native = "\u0c28\u0c47\u0c28\u0c41 Kafka \u0c35\u0c3e\u0c21\u0c3e\u0c28\u0c41 \u0c0e\u0c02\u0c26\u0c41\u0c15\u0c02\u0c1f\u0c47 \u0c05\u0c26\u0c3f \u0c35\u0c47\u0c17\u0c02\u0c17\u0c3e \u0c09\u0c02\u0c26\u0c3f"
        english = "I use Kafka it is fast for the work"
        c = lambda level, quote: {"level": level, "quote": quote, "note": "n"}
        script = self.model(bilingual={
            "reference": "I used Kafka because it was fast.",
            "criteria": {"reasoning": c(4, native), "fluency": c(1, ""), "vocabulary": c(1, ""), "professional_expression": c(1, "")},
            "kept": ["Kafka", "speed"], "lost": ["because"], "added": [],
            "changed": [{"meant": "past", "said": "I use Kafka", "try": "I used Kafka"}, {"meant": "x", "said": "never said this", "try": "y"}],
            "phrases": []})
        run = self.start(kind="bilingual", language="te")
        self.assertEqual(run["turns"][0]["language"], "te")
        run = self.reply(run, native).json()
        self.assertEqual(run["turns"][1]["language"], "en")
        got = self.reply(run, english).json()["result"]
        self.assertEqual((got["thinking"], got["expression"]), (100.0, 25.0))
        self.assertEqual(len(got["comparison"]["changed"]), 1, "a correction must quote them")
        self.assertEqual(got["comparison"]["meaning_kept"], {"kept": 2, "of": 4})
        self.assertIn(native, script.calls[-1][1])

    def test_only_the_right_recording_counts(self):
        self.model(question=numbered(), judge=levels(training.RECOVERY_CRITERIA, 3, QUOTE))
        run = self.start(kind="recovery", intensity="gentle")
        question = run["turns"][0]["question"]
        right = {"title": question, "question_id": f"{run['id']}:0"}
        for who, meta in ((self.BEN, right), (self.ANA, {**right, "title": "An easier one"}), (self.ANA, {**right, "question_id": "x"})):
            sid = store_session(who.uid, scored(REPLY), meta, 9)
            self.assertEqual(self.reply(run, "", session_id=sid).status_code, 409)
        sid = store_session(self.ANA.uid, scored(REPLY), right, 9)
        self.assertEqual(self.reply(run, "", session_id=sid).status_code, 200)
        self.assertEqual(self.reply(run, "", session_id=sid).status_code, 409, "the same turn twice")

    def test_runs_are_private(self):
        self.model(question=numbered())
        run = self.start(kind="recovery")
        self.as_(self.BEN)
        self.assertEqual(self.client.get(f"/api/training/{run['id']}").status_code, 404)
        self.assertEqual(self.reply(run).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/training/{run['id']}").status_code, 404)

    def test_a_second_tab_cannot_overwrite(self):
        from fastapi import HTTPException
        from routes.training import _load, _save
        self.model(question=numbered())
        run = self.start(kind="recovery")
        a, b = _load(self.ANA.uid, run["id"]), _load(self.ANA.uid, run["id"])
        _save(a)
        with self.assertRaises(HTTPException) as caught:
            _save(b)
        self.assertEqual(caught.exception.status_code, 409)

    def test_bad_settings_are_refused(self):
        for body in ({"kind": "ladder"}, {"kind": "bilingual", "language": "xx"}, {"kind": "recovery", "persona": "cruel"}, {"kind": "nope"}):
            self.assertEqual(self.client.post("/api/training", json=body).status_code, 422)

    def test_deleting_the_recording_empties_the_exercise(self):
        self.model(question=numbered())
        run = self.start(kind="recovery", intensity="gentle")
        sid = store_session(self.ANA.uid, scored("my private words about this"), {"title": run["turns"][0]["question"], "question_id": f"{run['id']}:0"}, 9)
        self.reply(run, "", session_id=sid)
        self.client.delete(f"/api/reports/{sid}")
        with database.session_scope() as db:
            self.assertNotIn("private words", db.query(database.TrainingRun).filter_by(id=run["id"]).one().turns_json)


class TestFeedbackIntegrity(ApiCase):
    def rate(self, sid, perceived=50, **extra):
        return self.client.post("/api/feedback", json={"session_id": sid, "perceived_score": perceived, **extra})

    def rows(self, model=database.SessionFeedback, who=None):
        with database.session_scope() as db:
            got = db.query(model).filter(model.user_id == (who or self.ANA).uid).all()
            db.expunge_all()
            return got

    def test_the_ai_score_is_ours_whatever_the_browser_says(self):
        self.assertEqual(self.rate(self.store(REPLY, score=71.0), ai_score=3).status_code, 201)
        row, = self.rows()
        self.assertEqual((row.ai_score, row.verified, row.score_version), (71.0, True, 2))

    def test_rating_twice_replaces_and_leaves_a_trail(self):
        sid = self.store(REPLY)
        self.rate(sid, 40), self.rate(sid, 60)
        self.assertEqual([r.perceived_score for r in self.rows()], [60])
        self.assertEqual([e.outcome for e in self.rows(database.FeedbackEvent)], ["recorded", "replaced"])

    def test_other_peoples_and_unscored_sessions_are_refused(self):
        self.assertEqual(self.rate(self.store(REPLY, self.BEN)).status_code, 404)
        self.assertEqual(self.rate(10**9).status_code, 404)
        self.assertEqual(self.rows(), [])
        self.assertEqual({e.outcome for e in self.rows(database.FeedbackEvent)}, {"rejected_not_theirs"})

    def test_one_person_cannot_flood_the_calibration(self):
        from ml.calibration import CALIBRATION_MAX_PER_USER, load_pairs
        before = len(load_pairs())
        for _ in range(CALIBRATION_MAX_PER_USER + 3):
            self.rate(self.store(REPLY), 0)
        self.assertEqual(len(load_pairs()) - before, CALIBRATION_MAX_PER_USER)


class TestAgreement(unittest.TestCase):
    def test_kappa(self):
        self.assertEqual(agreement.weighted_kappa([0, 1, 2, 3, 4], [0, 1, 2, 3, 4]), 1.0)
        self.assertLess(agreement.weighted_kappa([0, 1, 2, 3, 4], [4, 3, 2, 1, 0]), 0)
        # Worked by hand: observed 2, expected by chance 6 (times equal weights).
        self.assertAlmostEqual(agreement.weighted_kappa([0, 0, 4, 4], [0, 4, 4, 4]), 0.5)

    def test_calibration_error(self):
        self.assertEqual(agreement.calibration_error([10, 90], [10, 90]), 0)
        self.assertEqual(agreement.calibration_error([10, 90], [30, 70]), 20)

    @staticmethod
    def _rated(count):
        items, ratings = [], []
        for i in range(count):
            group, level = ("a", 1) if i % 2 else ("b", 3)
            level += (i // 2) % 2
            items.append({"id": str(i), "ai": {"relevance": level * 25.0 - (10 if group == "a" else 0)}, "group": group})
            ratings += [{"item": str(i), "rater": r, "scores": {"relevance": level}} for r in "xy"]
        return items, ratings

    def test_group_bias_is_about_error_not_ability(self):
        items, ratings = self._rated(60)
        got = agreement.report(items, ratings, ["relevance"])
        self.assertAlmostEqual(got["criteria"]["relevance"]["group_bias_gap"], 10.0)
        self.assertEqual(got["criteria"]["relevance"]["human_agreement"], 1.0)
        self.assertTrue(got["enough"])

    def test_no_figure_is_given_before_there_are_enough_ratings(self):
        items, ratings = self._rated(49)
        got = agreement.report(items, ratings, ["relevance"])
        self.assertEqual(got["criteria"]["relevance"], {"n": 49, "enough": False})
        self.assertFalse(got["enough"])
        items, ratings = self._rated(60)
        alone = [r for r in ratings if r["rater"] == "x"]
        got = agreement.report(items, alone, ["relevance"])
        self.assertEqual(got["criteria"]["relevance"], {"n": 0, "enough": False}, "one person is not agreement")

    def test_disagreements_keep_what_each_person_gave(self):
        got = agreement.disagreements([
            {"item": "a", "rater": "R1", "scores": {"evidence": 0, "reasoning": 2}},
            {"item": "a", "rater": "R2", "scores": {"evidence": 3, "reasoning": 3}},
            {"item": "b", "rater": "R1", "scores": {"evidence": 4}},
        ])
        self.assertEqual(got, [{"item": "a", "criterion": "evidence", "levels": {"R1": 0, "R2": 3}, "gap": 3}])


class TestBenchmarkApi(ApiCase):
    SCORES = {"relevance": 3, "reasoning": 2, "evidence": 2, "structure": 3, "specificity": 2, "communication": 3}

    def setUp(self):
        super().setUp()
        with database.session_scope() as db:
            db.query(database.BenchmarkRating).delete()
            db.query(database.BenchmarkItem).delete()
            db.query(database.BenchmarkAssignment).delete()
            db.add(database.BenchmarkItem(id="t1", dataset="t", question="Q", transcript="T", ai_scores_json='{"relevance": 99}'))

    def test_hidden_from_everyone_else(self):
        self.assertEqual(self.client.get("/api/benchmark/next").status_code, 404)

    def test_blind_and_once(self):
        from jobs.benchmark import assign
        with patch.dict(os.environ, {"BENCHMARK_RATERS": self.ANA.uid}):
            self.assertIsNone(self.client.get("/api/benchmark/next").json()["item"], "nothing assigned yet")
            self.assertEqual(self.client.post("/api/benchmark/t1", json={"scores": self.SCORES}).status_code, 404)
            self.assertEqual(assign(1), 1)
            got = self.client.get("/api/benchmark/next")
            self.assertNotIn("99", got.text, "raters must not see the AI's score")
            self.assertEqual(self.client.post("/api/benchmark/t1", json={"scores": {"relevance": 3}}).status_code, 422)
            self.assertEqual(self.client.post("/api/benchmark/t1", json={"scores": self.SCORES}).status_code, 201)
            self.assertEqual(self.client.post("/api/benchmark/t1", json={"scores": self.SCORES}).status_code, 409)
            self.assertIsNone(self.client.get("/api/benchmark/next").json()["item"])

    def test_answers_are_shared_out_evenly_and_never_taken_back(self):
        from jobs.benchmark import assign
        with database.session_scope() as db:
            for n in range(2, 7):
                db.add(database.BenchmarkItem(id=f"t{n}", dataset="t", question="Q", transcript="T"))

        def held():
            with database.session_scope() as db:
                return {(a.item_id, a.user_id) for a in db.query(database.BenchmarkAssignment).all()}

        with patch.dict(os.environ, {"BENCHMARK_RATERS": "a,b,c"}):
            self.assertEqual(assign(2), 12)
            first = held()
            self.assertEqual({sum(u == who for _, u in first) for who in "abc"}, {4})
            self.assertEqual(assign(2), 0, "running it again changes nothing")
        with patch.dict(os.environ, {"BENCHMARK_RATERS": "a"}), self.assertRaises(SystemExit):
            assign(2)
        self.assertEqual(held(), first)

    def test_export_names_nobody_and_cannot_run_as_a_formula(self):
        import csv
        import tempfile
        from jobs.benchmark import assign, export
        with patch.dict(os.environ, {"BENCHMARK_RATERS": f"{self.ANA.uid},{self.BEN.uid}"}):
            assign(2)
            for who, relevance in ((self.ANA, 0), (self.BEN, 4)):
                self.as_(who)
                body = {"scores": {**self.SCORES, "relevance": relevance}, "note": "=1+1"}
                self.assertEqual(self.client.post("/api/benchmark/t1", json=body).status_code, 201)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "r.csv")
            self.assertEqual(export(path), 2)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            rows = list(csv.DictReader(text.splitlines()))
            self.assertEqual({r["rater"] for r in rows}, {"R1", "R2"})
            self.assertEqual(rows[0]["note"], "'=1+1")
            self.assertEqual(rows[0]["ai_relevance"], "99")
            self.assertNotIn(self.ANA.uid, text)
            path = os.path.join(folder, "r.json")
            export(path)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["disagreements"][0]["gap"], 4)

    def test_import_refuses_contact_details(self):
        import tempfile
        from jobs.benchmark import import_items
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "x.json")
            with open(path, "w") as f:
                json.dump([{"id": "p", "question": "Q", "transcript": "write to me at a@b.com"}], f)
            with self.assertRaises(SystemExit):
                import_items(path)


if __name__ == "__main__":
    unittest.main()
