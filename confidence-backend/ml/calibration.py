"""Learned calibration of the score scale, from real user feedback.

The scoring weights and cut points throughout this pipeline are *reasoned* -
chosen from the ranges each measurement occupies - not fitted to anything. The
honest way to replace that guesswork is to learn from users telling us whether
a score matched what they experienced, which is exactly what the Feedback
screen's thumbs-up/down already collects into ``session_feedbacks``.

This maps the raw score onto the perceived one. It does **not** re-weight the
modalities, and cannot: ``SessionFeedback`` stores only ``(ai_score,
perceived_score)``, so the per-modality signals that produced a score are not
recoverable after the fact. Learning weights needs those signals persisted
first - see ``docs/expression-analysis.md``.

Four properties make this safe to leave switched on:

*It refuses to fit on too little data.* Below ``CALIBRATION_MIN_SAMPLES`` the
result would be noise dressed as personalisation.

*It only replaces the identity mapping if it beats it.* The fit is scored on
held-out feedback against simply returning the raw score, and discarded if it
is not actually better. Calibration that makes scores worse is worse than no
calibration.

*It refuses to flatten.* Beating the error is not sufficient on its own: if
ratings turn out to be unrelated to the score, predicting the mean for
everything wins on error while making every session look identical. The fit
has to preserve the spread as well.

*It is monotonic.* Isotonic regression cannot reorder sessions, so a better
delivery can never calibrate below a worse one - which a free-form regressor
on sparse data very much can.

With no model present every function here is an identity, so the pipeline runs
unchanged until there is enough data to earn a change.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Tuple

from ml.scoring.readiness import SCORE_VERSION

logger = logging.getLogger(__name__)

CALIBRATION_PATH = os.getenv(
    "CALIBRATION_MODEL_PATH",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f"calibration_v{SCORE_VERSION}.joblib"),
)

# A one-dimensional monotonic fit needs far less data than a weighting model,
# but not this little: under a couple of hundred ratings the curve is chasing
# individual opinions.
CALIBRATION_MIN_SAMPLES = int(os.getenv("CALIBRATION_MIN_SAMPLES", "200"))

# One person can count at most this many times, so nobody can bend everyone's
# scores by rating their own answers over and over.
CALIBRATION_MAX_PER_USER = int(os.getenv("CALIBRATION_MAX_PER_USER", "5"))

# Held-out share used to decide whether the fit beats doing nothing.
HOLDOUT_FRACTION = 0.25

# A calibration must keep sessions distinguishable. If ratings turn out to be
# unrelated to the score, the best isotonic fit is to predict the mean for
# everything - which genuinely beats the identity on error (roughly 25 against
# 33 for uniform noise) while collapsing every session onto the same number.
# Beating the error is therefore not sufficient on its own; the output has to
# retain most of the input's spread as well.
MIN_SPREAD_RATIO = float(os.getenv("CALIBRATION_MIN_SPREAD_RATIO", "0.5"))

_cached: Optional[Any] = None
_cache_loaded = False


def load_pairs() -> List[Tuple[float, float]]:
    """Trusted ``(raw score, perceived score)`` pairs for the current scoring.

    Self-ratings are opinions, not ground truth, and this only ever adjusts the
    scale. A rating counts when its AI score was read from our own record of a
    session its author owns (``verified``), it is on the current scoring
    version, and it is among that person's latest few.
    """
    from db import SessionFeedback, session_scope

    with session_scope() as db:
        rows = (
            db.query(SessionFeedback.user_id, SessionFeedback.ai_score, SessionFeedback.perceived_score)
            .filter(
                SessionFeedback.verified.is_(True),
                SessionFeedback.score_version == SCORE_VERSION,
                SessionFeedback.ai_score.isnot(None),
                SessionFeedback.perceived_score.isnot(None),
            )
            .order_by(SessionFeedback.id.desc())
            .all()
        )
    counts: Dict[str, int] = {}
    pairs = []
    for user_id, ai, perceived in rows:
        counts[user_id] = counts.get(user_id, 0) + 1
        if counts[user_id] <= CALIBRATION_MAX_PER_USER and 0.0 <= ai <= 100.0 and 0.0 <= perceived <= 100.0:
            pairs.append((float(ai), float(perceived)))
    return pairs


def fit_calibration(save: bool = True) -> Dict[str, Any]:
    """Fit, evaluate against doing nothing, and save only if it is better.

    Returns a status dict rather than raising, so the job can report "not yet"
    as a normal outcome - which, until the feedback table fills up, it is.
    """
    pairs = load_pairs()
    n = len(pairs)

    if n < CALIBRATION_MIN_SAMPLES:
        return {
            "status": "insufficient_data",
            "samples": n,
            "required": CALIBRATION_MIN_SAMPLES,
            "detail": (
                f"{n} rated sessions; {CALIBRATION_MIN_SAMPLES} needed before a "
                "fit means anything. Scoring continues uncalibrated."
            ),
        }

    import numpy as np
    from sklearn.isotonic import IsotonicRegression

    rng = np.random.default_rng(0)  # deterministic, so a rerun is comparable
    order = rng.permutation(n)
    raw = np.array([pairs[i][0] for i in order])
    perceived = np.array([pairs[i][1] for i in order])

    split = int(n * (1.0 - HOLDOUT_FRACTION))
    train_x, train_y = raw[:split], perceived[:split]
    test_x, test_y = raw[split:], perceived[split:]

    model = IsotonicRegression(y_min=0.0, y_max=100.0, out_of_bounds="clip")
    model.fit(train_x, train_y)

    # The baseline is the current behaviour: return the raw score untouched.
    baseline_mae = float(np.mean(np.abs(test_x - test_y)))
    fitted_mae = float(np.mean(np.abs(model.predict(test_x) - test_y)))

    if fitted_mae >= baseline_mae:
        return {
            "status": "rejected_not_better",
            "samples": n,
            "baseline_mae": round(baseline_mae, 2),
            "fitted_mae": round(fitted_mae, 2),
            "detail": (
                "The fit did not beat returning the raw score on held-out "
                "feedback, so it was discarded."
            ),
        }

    raw_spread = float(np.std(test_x))
    fitted_spread = float(np.std(model.predict(test_x)))
    spread_ratio = fitted_spread / raw_spread if raw_spread > 1e-6 else 0.0

    if spread_ratio < MIN_SPREAD_RATIO:
        return {
            "status": "rejected_degenerate",
            "samples": n,
            "baseline_mae": round(baseline_mae, 2),
            "fitted_mae": round(fitted_mae, 2),
            "spread_ratio": round(spread_ratio, 3),
            "detail": (
                "The fit improved the error by flattening scores towards the "
                "mean, which would make every session look alike. Discarded: "
                "the ratings carry little signal about the score."
            ),
        }

    if save:
        import joblib

        joblib.dump(model, CALIBRATION_PATH)
        _invalidate_cache()
        logger.info(
            "Calibration fitted on %d samples (MAE %.2f -> %.2f)",
            n,
            baseline_mae,
            fitted_mae,
        )

    return {
        "status": "fitted",
        "samples": n,
        "baseline_mae": round(baseline_mae, 2),
        "fitted_mae": round(fitted_mae, 2),
        "improvement": round(baseline_mae - fitted_mae, 2),
        "spread_ratio": round(spread_ratio, 3),
        "path": CALIBRATION_PATH if save else None,
    }


def _invalidate_cache() -> None:
    global _cached, _cache_loaded
    _cached, _cache_loaded = None, False


def get_calibrator() -> Optional[Any]:
    """The saved model, or ``None`` when scoring should stay uncalibrated."""
    global _cached, _cache_loaded
    if _cache_loaded:
        return _cached

    _cache_loaded = True
    if not os.path.exists(CALIBRATION_PATH):
        _cached = None
        return None

    try:
        import joblib

        _cached = joblib.load(CALIBRATION_PATH)
        logger.info("Score calibration loaded from %s", CALIBRATION_PATH)
    except Exception:
        # A corrupt or incompatible artefact must not take scoring down with
        # it; uncalibrated is a perfectly good outcome.
        logger.exception("Calibration model unreadable; scoring uncalibrated")
        _cached = None
    return _cached


def calibrate(score: Optional[float]) -> Optional[float]:
    """Map a raw score onto the perceived scale, or return it unchanged."""
    if score is None:
        return None

    model = get_calibrator()
    if model is None:
        return score

    try:
        calibrated = float(model.predict([float(score)])[0])
    except Exception:
        logger.exception("Calibration failed for score %.2f; using it raw", score)
        return score

    return max(0.0, min(100.0, calibrated))
