"""Prosodic signals from the speech signal: pitch, pace, dynamics.

This replaces an acoustic score that was mean RMS volume mapped onto a curve,
plus a three-tier bonus for raw pitch variance in Hz. Two things were wrong
with it beyond the coarseness.

Absolute loudness is not a property of the speaker. It is a property of the
microphone, its gain, and how far away the person sat. Scoring it directly
marked down a quiet setup and rewarded a hot one, so level is used here only
to decide whether the recording is *analysable* - too quiet to measure, or
clipped - and the graded signals are all relative ones.

Pitch variance in Hz carries the speaker's baseline with it: the same
expressive range measures roughly twice as large for a high voice as for a
low one, so a scale built on it is systematically biased by vocal register.
Semitones relative to the speaker's own median remove that, which is why
every pitch figure here is in semitones.

Jitter and shimmer are deliberately absent. Both are cycle-to-cycle measures
requiring glottal period extraction; computing something frame-level and
calling it jitter would mostly re-measure pitch movement - already reported
as ``pitch_variability_st`` - under a clinical-sounding name. Doing them
properly means Praat via parselmouth, which is GPL and so needs a licensing
decision before it goes anywhere near this codebase.

Everything is an observable property of the audio. Nothing infers an emotion,
a trait or a state of mind - see ``docs/expression-analysis.md``.
"""
from __future__ import annotations

import logging
import os
import tempfile
from typing import Any, Dict, Optional, Sequence

import numpy as np

logger = logging.getLogger(__name__)

# Pitch tracking runs at 8 kHz: speech F0 lives below 400 Hz, so the extra
# bandwidth costs time without changing the estimate (measured: the median
# drifts 0.5 Hz from a 16 kHz reference, for the same voiced-frame count).
PITCH_SR = 8000
# 64 ms frames. Halving the hop doubles the cost (measured: 7.97 s against
# 3.43 s for the same 45 s clip) and returns the same median pitch, and the
# statistics here - contour spread, percentiles, a 2 s monotone window - do
# not need finer resolution. Cycle-level measures such as jitter would, which
# is one reason they are not computed; see the module note below.
PITCH_HOP = 512
PITCH_FRAME = 1024
F0_MIN_HZ = 65.0
F0_MAX_HZ = 400.0

# Bounds the worst case. Pitch tracking costs roughly 4.5 s per minute of
# audio on CPU, and the Celery result timeout covers the whole pipeline -
# VAD, ASR, prosody and the LLM assessment together. Prompts in the library
# cap at 90 s, so this only engages on an unusually long session.
MAX_ANALYSIS_SEC = float(os.getenv("PROSODY_MAX_ANALYSIS_SEC", "120"))

# Below this the recording is too quiet to measure rather than badly spoken;
# at the ceiling samples are hitting the rails and the level is meaningless.
MIN_AUDIBLE_DBFS = -50.0
CLIPPING_CEILING = 0.99

# Compiling takes about half a minute on a small server, and other workers wait.
TRACKER_LOCK_TIMEOUT_SEC = 120
_tracker_loaded = False

# Conversational speech sits near 2-4 semitones of F0 variation. Sustained
# movement under this reads as monotone.
MONOTONE_ST = 1.5
MONOTONE_WINDOW_SEC = 2.0


def _dbfs(x: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(x)))) if x.size else 0.0
    return 20.0 * float(np.log10(max(rms, 1e-10)))


def _semitones(f0: np.ndarray, reference: float) -> np.ndarray:
    """Pitch relative to the speaker's own median, so register cancels out."""
    return 12.0 * np.log2(np.clip(f0, 1e-6, None) / max(reference, 1e-6))


def _speaking_rate(
    words: Optional[Sequence[Dict[str, Any]]],
    word_count: int,
    speech_duration_sec: float,
) -> Dict[str, Optional[float]]:
    """Words per minute, preferring real timings over an average.

    With timestamps the rate is measured over the span actually spoken in and
    its variation can be reported; without them only a session average is
    possible, and ``rate_variability_wpm`` stays null rather than guessing.
    """
    timed = [
        w
        for w in (words or [])
        if isinstance(w, dict) and w.get("start") is not None and w.get("end") is not None
    ]

    if len(timed) < 5:
        if speech_duration_sec <= 0 or word_count <= 0:
            return {"speaking_rate_wpm": None, "rate_variability_wpm": None}
        return {
            "speaking_rate_wpm": round(word_count / speech_duration_sec * 60.0, 1),
            "rate_variability_wpm": None,
        }

    starts = np.array([float(w["start"]) for w in timed])
    span = float(starts[-1] - starts[0])
    if span <= 0:
        return {"speaking_rate_wpm": None, "rate_variability_wpm": None}

    overall = len(timed) / span * 60.0

    # Rolling 10 s windows: rushing under pressure shows up here even when the
    # session average looks unremarkable.
    window = 10.0
    rates = []
    t = starts[0]
    while t + window <= starts[-1]:
        n = int(np.count_nonzero((starts >= t) & (starts < t + window)))
        rates.append(n / window * 60.0)
        t += window / 2.0

    return {
        "speaking_rate_wpm": round(overall, 1),
        "rate_variability_wpm": round(float(np.std(rates)), 1) if len(rates) > 1 else None,
    }


def _load_pitch_tracker() -> None:
    """Compile or load librosa's numba code, one process at a time.

    Numba keeps compiled code in a cache on disk that all processes share.
    Workers starting together would write and load it at the same moment, which
    on Linux crashed the process outright (SIGSEGV inside librosa's localmin).
    Everything prosody needs is run once here, so later calls never touch the
    cache and need no lock.
    """
    global _tracker_loaded
    if _tracker_loaded:
        return
    from filelock import FileLock

    owner = getattr(os, "getuid", lambda: "")()
    path = os.path.join(tempfile.gettempdir(), f"verbotech-numba{owner}.lock")
    with FileLock(path, timeout=TRACKER_LOCK_TIMEOUT_SEC):
        # Importing librosa already loads some of the compiled code.
        import librosa

        tone = 0.1 * np.sin(2.0 * np.pi * 120.0 * np.arange(PITCH_SR) / PITCH_SR)
        tone = tone.astype(np.float32)
        librosa.pyin(
            tone,
            fmin=F0_MIN_HZ,
            fmax=F0_MAX_HZ,
            sr=PITCH_SR,
            hop_length=PITCH_HOP,
            frame_length=PITCH_FRAME,
        )
        librosa.feature.rms(y=tone, hop_length=512)
    _tracker_loaded = True


def analyse_prosody(
    y: np.ndarray,
    sr: int,
    speech_mask: Optional[np.ndarray] = None,
    words: Optional[Sequence[Dict[str, Any]]] = None,
    word_count: int = 0,
    speech_duration_sec: float = 0.0,
) -> Optional[Dict[str, Any]]:
    """Prosodic signals for one session, or ``None`` if unmeasurable.

    ``y`` is the whole session and ``speech_mask`` selects the speech samples
    within it. The mask is applied *after* pitch tracking rather than before,
    because concatenating the speech first would splice together moments that
    were seconds apart and invent a pitch jump at every join.
    """
    try:
        y = np.asarray(y, dtype=np.float32).ravel()
    except (ValueError, TypeError):
        logger.debug("Malformed audio for prosody", exc_info=True)
        return None

    if y.size < sr:  # under a second
        return None

    limit = int(MAX_ANALYSIS_SEC * sr)
    if y.size > limit:
        y = y[:limit]
        if speech_mask is not None:
            speech_mask = speech_mask[:limit]

    peak = float(np.max(np.abs(y)))
    has_mask = speech_mask is not None and bool(np.any(speech_mask))
    speech = y[speech_mask] if has_mask else y
    level_dbfs = _dbfs(speech)

    if level_dbfs < MIN_AUDIBLE_DBFS:
        # Too quiet to measure. Reported as unmeasured rather than scored
        # badly: a low gain setting is not a speaking fault.
        logger.info("Audio at %.1f dBFS is too quiet for prosody", level_dbfs)
        return None

    try:
        _load_pitch_tracker()
        import librosa

        y_pitch = librosa.resample(y, orig_sr=sr, target_sr=PITCH_SR)
        f0, _, _ = librosa.pyin(
            y_pitch,
            fmin=F0_MIN_HZ,
            fmax=F0_MAX_HZ,
            sr=PITCH_SR,
            hop_length=PITCH_HOP,
            frame_length=PITCH_FRAME,
        )
    except Exception:
        logger.exception("Pitch tracking failed; scoring without prosody")
        return None

    frame_sec = PITCH_HOP / PITCH_SR

    # Keep frames that are both voiced and inside detected speech.
    keep = ~np.isnan(f0)
    if has_mask:
        centres = (np.arange(f0.size) * frame_sec * sr).astype(int)
        centres = np.clip(centres, 0, speech_mask.size - 1)
        keep &= speech_mask[centres]

    voiced = f0[keep]
    if voiced.size * frame_sec < 1.0:  # under a second of voiced speech
        return None

    median_f0 = float(np.median(voiced))
    contour = _semitones(voiced, median_f0)
    p5, p95 = np.percentile(contour, [5, 95])

    # Monotone stretches, over the voiced contour in sequence. A session can
    # average well and still lose the listener for a continuous stretch.
    window_frames = max(int(MONOTONE_WINDOW_SEC / frame_sec), 2)
    step = max(window_frames // 2, 1)
    monotone_frames = 0
    if contour.size >= window_frames:
        for i in range(0, contour.size - window_frames + 1, step):
            if float(np.std(contour[i : i + window_frames])) < MONOTONE_ST:
                monotone_frames += step
    monotone_sec = monotone_frames * frame_sec
    voiced_sec = voiced.size * frame_sec

    # Loudness dynamics in dB relative to the speaker's own mean. Absolute
    # level is deliberately not graded.
    rms = librosa.feature.rms(y=speech, hop_length=512)[0]
    rms_db = 20.0 * np.log10(np.clip(rms, 1e-10, None))
    rms_db = rms_db[rms_db > level_dbfs - 30.0]  # ignore inter-word troughs

    rate = _speaking_rate(words, word_count, speech_duration_sec)

    return {
        "pitch_median_hz": round(median_f0, 1),
        "pitch_variability_st": round(float(np.std(contour)), 2),
        "pitch_range_st": round(float(p95 - p5), 2),
        "monotone_seconds": round(monotone_sec, 1),
        "monotone_ratio": round(monotone_sec / voiced_sec, 3) if voiced_sec else None,
        "voiced_seconds": round(voiced_sec, 1),
        "level_dbfs": round(level_dbfs, 1),
        "loudness_variability_db": (
            round(float(np.std(rms_db)), 2) if rms_db.size > 1 else None
        ),
        "clipping": bool(peak >= CLIPPING_CEILING),
        **rate,
    }


def warmup_prosody() -> None:
    """Pay pyin's numba JIT compilation at startup rather than mid-session.

    The first call in a process costs several seconds more than later ones.
    Without this the bill lands on whoever records first after a deploy, and
    a slow enough session hits the Celery result timeout - which falls back
    to re-running the whole pipeline in-process, ASR and LLM call included.
    """
    try:
        _load_pitch_tracker()
        logger.info("Prosody pitch tracker warmed")
    except Exception:
        logger.exception("Prosody warmup failed; the first session will be slower")


def acoustic_score(signals: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Fold prosody into 0-100, keeping each contribution inspectable.

    Weighted toward pitch variation because monotone delivery is both the
    most commonly cited interview weakness and the most directly coachable.

    As with the facial cut points, these bands are reasoned from the ranges
    the measurements occupy rather than fitted to rated sessions; calibrating
    them against accumulated feedback is Phase 6 in the design document.
    """
    if not signals:
        return {"score": None, "signals": None}

    # Pitch variation. Conversational speech sits near 2-4 semitones; the
    # plateau avoids implying a single correct amount of animation.
    v = signals["pitch_variability_st"]
    if v < 1.2:
        pitch = 40.0  # flat
    elif v < 2.0:
        pitch = 65.0
    elif v <= 6.0:
        pitch = 95.0  # naturally varied
    else:
        pitch = 80.0  # very animated, which is not a fault

    # Pace. The band is wide on purpose: delivery speed is partly style, and
    # only the extremes genuinely cost a listener.
    wpm = signals.get("speaking_rate_wpm")
    if wpm is None:
        pace = None
    elif wpm < 90:
        pace = 55.0  # halting
    elif wpm < 115:
        pace = 80.0
    elif wpm <= 185:
        pace = 95.0
    elif wpm <= 220:
        pace = 75.0
    else:
        pace = 55.0  # rushed

    # Dynamics: does the voice move in level at all, or land flat.
    d = signals.get("loudness_variability_db")
    if d is None:
        dynamics = None
    elif d < 2.0:
        dynamics = 60.0
    elif d <= 9.0:
        dynamics = 95.0
    else:
        dynamics = 75.0

    # Long monotone stretches are penalised separately from the average, for
    # the same reason they are measured separately.
    ratio = signals.get("monotone_ratio")
    monotone_penalty = (
        0.0 if ratio is None else float(np.clip(ratio - 0.3, 0.0, 0.5)) * 30.0
    )

    parts = {"pitch": (0.5, pitch), "pace": (0.3, pace), "dynamics": (0.2, dynamics)}
    available = {k: (w, s) for k, (w, s) in parts.items() if s is not None}
    total_weight = sum(w for w, _ in available.values())
    if not total_weight:
        return {"score": None, "signals": signals}

    score = sum(w * s for w, s in available.values()) / total_weight - monotone_penalty
    return {
        "score": float(np.clip(score, 0.0, 100.0)),
        "components": {
            **{k: round(s, 1) for k, (_, s) in available.items()},
            "monotone_penalty": round(monotone_penalty, 1),
        },
        "signals": signals,
    }
