"""Behavioural signals from a sequence of facial blendshape frames.

This replaces a visual score that was ``np.std()`` over truncated landmark
coordinates mapped into three hardcoded buckets (85 / 65 / 60). That number
could not distinguish an engaged speaker from a fidgeting one, because the
coordinates it measured moved with the head and the camera rather than with
the expression.

Every signal here is an *observable behaviour* with a named cause, not an
inferred emotional state. "Brows moved 11 times a minute" is measurable and
can be coached; "felt surprised" is neither. See ``docs/expression-analysis.md``
for why the module draws that line, and what it deliberately does not do.

Frame layout is the contract in ``confidence-speaker/src/utils/blendshapes.js``:
52 blendshape coefficients in ``BLENDSHAPE_NAMES`` order, then yaw, pitch and
roll in degrees. The two lists must be changed together.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

logger = logging.getLogger(__name__)

BLENDSHAPE_NAMES: List[str] = [
    "_neutral",
    "browDownLeft",
    "browDownRight",
    "browInnerUp",
    "browOuterUpLeft",
    "browOuterUpRight",
    "cheekPuff",
    "cheekSquintLeft",
    "cheekSquintRight",
    "eyeBlinkLeft",
    "eyeBlinkRight",
    "eyeLookDownLeft",
    "eyeLookDownRight",
    "eyeLookInLeft",
    "eyeLookInRight",
    "eyeLookOutLeft",
    "eyeLookOutRight",
    "eyeLookUpLeft",
    "eyeLookUpRight",
    "eyeSquintLeft",
    "eyeSquintRight",
    "eyeWideLeft",
    "eyeWideRight",
    "jawForward",
    "jawLeft",
    "jawOpen",
    "jawRight",
    "mouthClose",
    "mouthDimpleLeft",
    "mouthDimpleRight",
    "mouthFrownLeft",
    "mouthFrownRight",
    "mouthFunnel",
    "mouthLeft",
    "mouthLowerDownLeft",
    "mouthLowerDownRight",
    "mouthPressLeft",
    "mouthPressRight",
    "mouthPucker",
    "mouthRight",
    "mouthRollLower",
    "mouthRollUpper",
    "mouthShrugLower",
    "mouthShrugUpper",
    "mouthSmileLeft",
    "mouthSmileRight",
    "mouthStretchLeft",
    "mouthStretchRight",
    "mouthUpperUpLeft",
    "mouthUpperUpRight",
    "noseSneerLeft",
    "noseSneerRight",
]

IDX = {name: i for i, name in enumerate(BLENDSHAPE_NAMES)}

#: 52 coefficients + yaw + pitch + roll.
VISION_FRAME_FLOATS = len(BLENDSHAPE_NAMES) + 3
YAW, PITCH, ROLL = len(BLENDSHAPE_NAMES), len(BLENDSHAPE_NAMES) + 1, len(BLENDSHAPE_NAMES) + 2

#: Must match VISION_FRAME_HZ on the client; per-minute rates depend on it.
FRAME_HZ = 15.0

# Gaze cone. Beyond this the speaker is looking away from the interviewer
# rather than merely shifting position.
YAW_ON_CAMERA_DEG = 20.0
PITCH_ON_CAMERA_DEG = 18.0

# Blendshape coefficients are 0-1. An expression has to clear this to count as
# deliberate rather than tracker noise around a resting face.
ACTIVATION_FLOOR = 0.15
BLINK_THRESHOLD = 0.5

# Eyes-open blink rate in adults sits near 15-20/min; conversation pushes it
# higher. Used only to describe the measurement, never to diagnose.
BLINK_REFERENCE_RANGE = (15.0, 25.0)

# Expression is summarised over the most active channels rather than averaged
# across all of them. A face speaking normally drives perhaps five or six
# coefficients; dividing that movement by the fifty-one that exist pushed
# every session under the "frozen" threshold, so an animated speaker and a
# motionless one scored identically.
EXPRESSION_TOP_K = 5

# The coefficients that carry voluntary expression. `_neutral` is a residual,
# and the `eyeLook*` family tracks gaze direction rather than expression, so
# including either would make looking around read as expressiveness.
_EXPRESSIVE = [
    name
    for name in BLENDSHAPE_NAMES
    if name != "_neutral" and not name.startswith("eyeLook")
]
_EXPRESSIVE_IDX = [IDX[n] for n in _EXPRESSIVE]

# Left/right pairs, for the symmetry measurement.
_PAIRS = [
    (IDX[name], IDX[name.replace("Left", "Right")])
    for name in BLENDSHAPE_NAMES
    if name.endswith("Left") and name.replace("Left", "Right") in IDX
]


def _count_events(series: np.ndarray, threshold: float) -> int:
    """Rising-edge crossings: how many times the signal became active.

    Counting frames above the threshold instead would score one long smile
    the same as twenty brief ones.
    """
    active = series >= threshold
    if active.size < 2:
        return 0
    return int(np.count_nonzero(active[1:] & ~active[:-1]))


def _pair_mean(frames: np.ndarray, left: str, right: str) -> np.ndarray:
    return (frames[:, IDX[left]] + frames[:, IDX[right]]) / 2.0


def analyse_frames(tensors: Sequence[Sequence[float]]) -> Optional[Dict[str, Any]]:
    """Behavioural signals for one session, or ``None`` if unmeasurable.

    ``None`` means the vision modality is dropped and its weight redistributed
    over the modalities that were measured - never scored as zero, which would
    penalise the user for something the system failed to observe.
    """
    try:
        frames = np.asarray(tensors, dtype=np.float32)
    except (ValueError, TypeError):
        logger.debug("Malformed vision frames", exc_info=True)
        return None

    if frames.ndim != 2 or frames.shape[0] < int(FRAME_HZ):
        return None  # under a second of usable video

    if frames.shape[1] != VISION_FRAME_FLOATS:
        # A client on the old wire format (sliced landmark coordinates) lands
        # here. Those values are not blendshapes and reading them as such
        # would produce confident nonsense, so the modality is dropped.
        logger.warning(
            "Vision frames are %d wide, expected %d; dropping the modality",
            frames.shape[1],
            VISION_FRAME_FLOATS,
        )
        return None

    frames = np.clip(frames, -180.0, 180.0)
    shapes = np.clip(frames[:, : len(BLENDSHAPE_NAMES)], 0.0, 1.0)
    duration_min = max(frames.shape[0] / FRAME_HZ, 1e-6) / 60.0

    # --- Expression variability ------------------------------------------
    # The single best-supported correlate of perceived engagement: how much
    # the face moves across expressive channels, not how much it moves in
    # absolute pixels. Averaged over the top-K channels, so movement is not
    # diluted by the majority that stay still during any given expression.
    per_channel = np.std(shapes[:, _EXPRESSIVE_IDX], axis=0)
    top_k = np.sort(per_channel)[-EXPRESSION_TOP_K:]
    variability = float(np.mean(top_k))

    # --- Smiles, and whether they reach the eyes -------------------------
    smile = np.maximum(shapes[:, IDX["mouthSmileLeft"]], shapes[:, IDX["mouthSmileRight"]])
    cheek = _pair_mean(shapes, "cheekSquintLeft", "cheekSquintRight")
    smiling = smile >= ACTIVATION_FLOOR
    smile_events = _count_events(smile, ACTIVATION_FLOOR)
    # The cheek raiser is the classic marker separating a felt smile from a
    # social one; it is reported as co-activation, not as sincerity.
    duchenne_ratio = (
        float(np.mean(cheek[smiling] >= ACTIVATION_FLOOR * 0.6)) if np.any(smiling) else None
    )

    # --- Brow activity ----------------------------------------------------
    brow_up = np.maximum(
        shapes[:, IDX["browInnerUp"]],
        _pair_mean(shapes, "browOuterUpLeft", "browOuterUpRight"),
    )
    brow_down = _pair_mean(shapes, "browDownLeft", "browDownRight")
    brow_events = _count_events(brow_up, ACTIVATION_FLOOR) + _count_events(
        brow_down, ACTIVATION_FLOOR
    )

    # --- Blinks -----------------------------------------------------------
    blink = _pair_mean(shapes, "eyeBlinkLeft", "eyeBlinkRight")
    blink_rate = _count_events(blink, BLINK_THRESHOLD) / duration_min

    # --- Tension ----------------------------------------------------------
    jaw_tension = float(
        np.mean(
            np.maximum(
                shapes[:, IDX["jawForward"]],
                _pair_mean(shapes, "mouthPressLeft", "mouthPressRight"),
            )
        )
    )

    # --- Symmetry ---------------------------------------------------------
    # Reported, never diagnosed: asymmetry has many benign causes and is here
    # only so a downstream consumer can see the measurement.
    asymmetry = float(
        np.mean([np.mean(np.abs(shapes[:, a] - shapes[:, b])) for a, b in _PAIRS])
    )

    # --- Head pose and gaze ----------------------------------------------
    yaw, pitch = frames[:, YAW], frames[:, PITCH]
    on_camera = (np.abs(yaw) <= YAW_ON_CAMERA_DEG) & (np.abs(pitch) <= PITCH_ON_CAMERA_DEG)
    gaze_pct = float(np.mean(on_camera) * 100.0)

    # Frame-to-frame rotation: distinguishes natural motion from both a
    # frozen posture and restless swivelling.
    head_motion = float(np.mean(np.abs(np.diff(yaw)))) + float(np.mean(np.abs(np.diff(pitch))))

    return {
        "frames_analysed": int(frames.shape[0]),
        "duration_sec": round(frames.shape[0] / FRAME_HZ, 1),
        "expression_variability": round(variability, 4),
        "duchenne_smile_ratio": None if duchenne_ratio is None else round(duchenne_ratio, 3),
        "smile_events": smile_events,
        "brow_events_per_min": round(brow_events / duration_min, 1),
        "blink_rate_per_min": round(blink_rate, 1),
        "blink_reference_range": list(BLINK_REFERENCE_RANGE),
        "jaw_tension": round(jaw_tension, 4),
        "asymmetry_index": round(asymmetry, 4),
        "gaze_on_camera_pct": round(gaze_pct, 1),
        "head_motion_deg_per_frame": round(head_motion, 3),
    }


def visual_score(signals: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Fold the signals into 0-100, keeping the contributions inspectable.

    Weighted toward gaze and expressiveness because those are what an
    interviewer actually registers, and what a user can act on.
    """
    if not signals:
        return {"score": None, "signals": None}

    # Gaze: full marks from 70% on camera. Demanding more would punish the
    # normal glancing-away that accompanies thinking.
    gaze = float(np.clip(signals["gaze_on_camera_pct"] / 70.0 * 100.0, 0.0, 100.0))

    # Expressiveness: a plateau rather than a peak, so there is no single
    # "correct" amount of animation to hit.
    # These cut points are provisional: they are reasoned from the range the
    # coefficients occupy, not fitted to rated sessions. Calibrating them
    # against accumulated SessionFeedback is Phase 6 in
    # docs/expression-analysis.md, and until then this signal is deliberately
    # the smallest of the three contributions.
    v = signals["expression_variability"]
    if v < 0.03:
        expressive = 45.0  # frozen
    elif v < 0.07:
        expressive = 75.0  # subdued, or expressive in only one channel
    elif v <= 0.30:
        expressive = 95.0  # naturally animated
    else:
        expressive = 70.0  # very busy; not penalised heavily

    # Stillness: some head movement is natural, a lot is distracting.
    m = signals["head_motion_deg_per_frame"]
    if m < 0.05:
        steadiness = 60.0  # rigid
    elif m <= 1.5:
        steadiness = 95.0
    elif m <= 3.0:
        steadiness = 75.0
    else:
        steadiness = 55.0

    score = 0.45 * gaze + 0.35 * expressive + 0.20 * steadiness
    return {
        "score": float(np.clip(score, 0.0, 100.0)),
        "components": {
            "gaze": round(gaze, 1),
            "expressiveness": round(expressive, 1),
            "steadiness": round(steadiness, 1),
        },
        "signals": signals,
    }
