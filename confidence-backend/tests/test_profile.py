"""The summary the report screen reads.

Phases 1-3 measured a great deal and showed the user none of it. What matters
here is that every finding carries the number behind it - "monotone for 41 s"
can be acted on, "low expressiveness" cannot - and that a modality which was
not measured is named as such rather than quietly omitted.

    python -m unittest tests.test_profile
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_profile.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from ml.profile import NOT_MEASURED, SCHEMA_VERSION, build_profile  # noqa: E402

ALL_AVAILABLE = {
    "speech": "available",
    "acoustic": "available",
    "vision": "available",
    "semantic": "available",
    "lexical": "available",
    "relevance": "available",
}


def metrics(acoustic=None, visual=None, lexical=None):
    return {
        "acoustic": {
            "components": acoustic or {"pitch": 95.0, "pace": 95.0, "dynamics": 95.0},
            "signals": {
                "pitch_variability_st": 3.1,
                "monotone_seconds": 0.0,
                "speaking_rate_wpm": 150.0,
                "loudness_variability_db": 5.0,
            },
        },
        "visual": {
            "components": visual or {"gaze": 95.0, "expressiveness": 95.0, "steadiness": 95.0},
            "signals": {
                "gaze_on_camera_pct": 88.0,
                "expression_variability": 0.12,
                "head_motion_deg_per_frame": 0.6,
            },
        },
        "lexical": {
            "adjustments": lexical if lexical is not None else {"specificity": 14.0},
            "signals": {
                "filler_count": 8,
                "filler_rate_per_min": 9.0,
                "filler_examples": ["um", "you know"],
                "hedge_count": 5,
                "hedge_examples": ["sort of", "i think"],
                "specificity_per_100_words": 3.4,
                "vocabulary_diversity": {"value": 0.78},
                "first_person_share": 0.62,
                "star": {"missing": ["result"]},
            },
        },
    }


class TestFindingsCarryTheirNumbers(unittest.TestCase):
    """A finding without its measurement is not actionable."""

    def test_a_weak_component_becomes_a_focus_area_with_evidence(self):
        profile = build_profile(
            metrics(acoustic={"pitch": 40.0, "pace": 95.0, "dynamics": 95.0}),
            ALL_AVAILABLE,
        )
        pitch = next(f for f in profile["focus_areas"] if f["signal"] == "pitch")
        self.assertIn("semitones", pitch["evidence"])

    def test_a_strong_component_becomes_a_strength(self):
        profile = build_profile(metrics(), ALL_AVAILABLE)
        signals = {s["signal"] for s in profile["strengths"]}
        self.assertTrue({"pitch", "gaze"} & signals)

    def test_filler_evidence_names_the_actual_words(self):
        profile = build_profile(metrics(lexical={"fillers": -11.0}), ALL_AVAILABLE)
        fillers = next(f for f in profile["focus_areas"] if f["signal"] == "fillers")
        self.assertIn("um", fillers["evidence"])
        self.assertIn("9.0/min", fillers["evidence"])

    def test_structure_evidence_names_the_missing_part(self):
        profile = build_profile(metrics(lexical={"structure": -4.0}), ALL_AVAILABLE)
        structure = next(f for f in profile["focus_areas"] if f["signal"] == "structure")
        self.assertIn("result", structure["evidence"])

    def test_keyword_checks_do_not_contradict_a_judged_answer(self):
        profile = build_profile(
            metrics(lexical={"structure": -4.0, "specificity": 3.0, "fillers": -11.0}), ALL_AVAILABLE, content_judged=True
        )
        named = {s["signal"] for s in profile["strengths"] + profile["focus_areas"]}
        self.assertIn("fillers", named)
        self.assertFalse(named & {"structure", "specificity"})

    def test_an_ordinary_component_is_mentioned_neither_way(self):
        """A report that lists everything communicates nothing."""
        profile = build_profile(
            metrics(acoustic={"pitch": 78.0, "pace": 78.0, "dynamics": 78.0}),
            ALL_AVAILABLE,
        )
        mentioned = {s["signal"] for s in profile["strengths"] + profile["focus_areas"]}
        self.assertNotIn("pitch", mentioned)


class TestWhatWasNotMeasured(unittest.TestCase):
    def test_the_out_of_scope_list_is_always_present(self):
        profile = build_profile(metrics(), ALL_AVAILABLE)
        for key in NOT_MEASURED:
            self.assertIn(key, profile["not_measured"])

    def test_an_unavailable_modality_is_named_not_omitted(self):
        modalities = {**ALL_AVAILABLE, "vision": "unavailable"}
        profile = build_profile(metrics(), modalities)

        self.assertIn("vision", profile["not_measured"])
        self.assertNotIn("vision", profile["measured"])

    def test_signals_from_an_unavailable_modality_are_not_reported(self):
        """Otherwise a dropped modality would still produce findings."""
        modalities = {**ALL_AVAILABLE, "vision": "unavailable"}
        profile = build_profile(
            metrics(visual={"gaze": 20.0, "expressiveness": 20.0, "steadiness": 20.0}),
            modalities,
        )
        signals = {s["signal"] for s in profile["strengths"] + profile["focus_areas"]}
        self.assertFalse({"gaze", "expressiveness", "steadiness"} & signals)


class TestHeadline(unittest.TestCase):
    def test_an_off_topic_answer_leads_with_that(self):
        """Delivery praise must not bury the thing that actually matters."""
        profile = build_profile(metrics(), ALL_AVAILABLE, score_capped_by="off_topic")
        self.assertIn("different question", profile["headline"])

    def test_a_partly_off_topic_answer_says_so(self):
        profile = build_profile(
            metrics(), ALL_AVAILABLE, score_capped_by="partially_off_topic"
        )
        self.assertIn("partly", profile["headline"])

    def test_otherwise_it_pairs_a_strength_with_a_focus(self):
        profile = build_profile(
            metrics(acoustic={"pitch": 40.0, "pace": 95.0, "dynamics": 95.0}),
            ALL_AVAILABLE,
        )
        self.assertIn("but", profile["headline"])

    def test_a_clean_session_still_gets_a_sentence(self):
        profile = build_profile(metrics(lexical={}), ALL_AVAILABLE)
        self.assertTrue(profile["headline"])


class TestShape(unittest.TestCase):
    def test_the_payload_is_versioned(self):
        self.assertEqual(build_profile(metrics(), ALL_AVAILABLE)["schema_version"], SCHEMA_VERSION)

    def test_findings_are_capped_so_the_report_stays_readable(self):
        profile = build_profile(
            metrics(
                acoustic={"pitch": 40.0, "pace": 40.0, "dynamics": 40.0},
                visual={"gaze": 40.0, "expressiveness": 40.0, "steadiness": 40.0},
                lexical={"fillers": -11.0, "hedging": -12.0, "structure": -4.0},
            ),
            ALL_AVAILABLE,
        )
        self.assertLessEqual(len(profile["focus_areas"]), 3)

    def test_the_worst_finding_comes_first(self):
        profile = build_profile(
            metrics(lexical={"fillers": -5.0, "hedging": -12.0}), ALL_AVAILABLE
        )
        self.assertEqual(profile["focus_areas"][0]["signal"], "hedging")

    def test_missing_signals_do_not_crash_it(self):
        bare = {"acoustic": {}, "visual": {}, "lexical": {}}
        profile = build_profile(bare, ALL_AVAILABLE)
        self.assertTrue(profile["headline"])
        self.assertEqual(profile["strengths"], [])


if __name__ == "__main__":
    unittest.main()
