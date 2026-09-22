"""Learned calibration of the score scale.

Calibration is the one part of this pipeline that changes scores based on
data rather than reasoning, so the tests are mostly about when it refuses to
act: on too little data, and when the fit does not actually beat leaving the
score alone. A calibration that makes scores worse is worse than none.

    python -m unittest tests.test_calibration
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_calibration.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

import ml.calibration as calibration  # noqa: E402


def linear_pairs(n=400, offset=10.0):
    """Users consistently rating sessions higher than the raw score."""
    return [(float(i % 100), min(100.0, float(i % 100) + offset)) for i in range(n)]


def noise_pairs(n=400):
    """Ratings unrelated to the score: nothing to learn."""
    import numpy as np

    rng = np.random.default_rng(7)
    return [(float(rng.uniform(0, 100)), float(rng.uniform(0, 100))) for _ in range(n)]


class TestIdentityWithoutAModel(unittest.TestCase):
    """Nothing fitted means nothing changes."""

    def setUp(self):
        calibration._invalidate_cache()

    def test_a_score_passes_through_untouched(self):
        with patch.object(calibration, "CALIBRATION_PATH", "/nonexistent/model.joblib"):
            calibration._invalidate_cache()
            self.assertEqual(calibration.calibrate(72.5), 72.5)

    def test_none_stays_none(self):
        self.assertIsNone(calibration.calibrate(None))

    def test_an_unreadable_model_degrades_to_identity(self):
        """A corrupt artefact must not take scoring down with it."""
        with tempfile.NamedTemporaryFile(suffix=".joblib", delete=False) as handle:
            handle.write(b"not a model")
            path = handle.name
        try:
            with patch.object(calibration, "CALIBRATION_PATH", path):
                calibration._invalidate_cache()
                self.assertEqual(calibration.calibrate(64.0), 64.0)
        finally:
            os.unlink(path)


class TestRefusesToFitOnTooLittle(unittest.TestCase):
    def test_an_empty_feedback_table_reports_not_yet(self):
        with patch.object(calibration, "load_pairs", return_value=[]):
            result = calibration.fit_calibration(save=False)

        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["samples"], 0)

    def test_the_threshold_is_reported_so_progress_is_visible(self):
        with patch.object(calibration, "load_pairs", return_value=linear_pairs(50)):
            result = calibration.fit_calibration(save=False)

        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["required"], calibration.CALIBRATION_MIN_SAMPLES)


class TestOnlyAcceptsAnImprovement(unittest.TestCase):
    def test_a_learnable_bias_is_fitted(self):
        with patch.object(calibration, "load_pairs", return_value=linear_pairs()):
            result = calibration.fit_calibration(save=False)

        self.assertEqual(result["status"], "fitted")
        self.assertLess(result["fitted_mae"], result["baseline_mae"])

    def test_unlearnable_noise_is_rejected_as_degenerate(self):
        """Noise is rejected even though it lowers the error.

        With ratings unrelated to the score the best isotonic fit predicts
        the mean for everything, which beats the identity on error while
        making every session score alike. Error alone is not a sufficient
        gate, so spread is checked too.
        """
        with patch.object(calibration, "load_pairs", return_value=noise_pairs()):
            result = calibration.fit_calibration(save=False)

        self.assertEqual(result["status"], "rejected_degenerate")
        self.assertLess(result["fitted_mae"], result["baseline_mae"])
        self.assertLess(result["spread_ratio"], calibration.MIN_SPREAD_RATIO)

    def test_a_rejected_fit_is_never_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "calibration.joblib")
            with patch.object(calibration, "CALIBRATION_PATH", path), patch.object(
                calibration, "load_pairs", return_value=noise_pairs()
            ):
                calibration.fit_calibration(save=True)
            self.assertFalse(os.path.exists(path))


class TestFittedBehaviour(unittest.TestCase):
    def test_a_saved_model_is_applied_and_is_monotonic(self):
        """Isotonic regression cannot reorder sessions.

        A free-form regressor on sparse feedback could map a better delivery
        below a worse one; that would be worse than no calibration at all.
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "calibration.joblib")
            with patch.object(calibration, "CALIBRATION_PATH", path), patch.object(
                calibration, "load_pairs", return_value=linear_pairs()
            ):
                result = calibration.fit_calibration(save=True)
                self.assertEqual(result["status"], "fitted")
                self.assertTrue(os.path.exists(path))

                calibration._invalidate_cache()
                scores = [calibration.calibrate(v) for v in range(0, 101, 10)]

        self.assertEqual(scores, sorted(scores), "calibration must not reorder sessions")
        self.assertTrue(all(0.0 <= s <= 100.0 for s in scores))

    def test_it_learns_the_direction_of_the_bias(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "calibration.joblib")
            with patch.object(calibration, "CALIBRATION_PATH", path), patch.object(
                calibration, "load_pairs", return_value=linear_pairs(offset=10.0)
            ):
                calibration.fit_calibration(save=True)
                calibration._invalidate_cache()
                adjusted = calibration.calibrate(50.0)

        self.assertGreater(adjusted, 50.0, "users rated higher than the raw score")


class TestScoringIsUnaffectedToday(unittest.TestCase):
    def test_the_pipeline_runs_uncalibrated_with_no_model(self):
        """The wiring is live, but it is an identity until data exists."""
        with patch.object(calibration, "CALIBRATION_PATH", "/nonexistent/x.joblib"):
            calibration._invalidate_cache()
            for value in (0.0, 37.4, 55.0, 100.0):
                self.assertEqual(calibration.calibrate(value), value)


if __name__ == "__main__":
    unittest.main()
