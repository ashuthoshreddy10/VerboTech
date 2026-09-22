"""Facial behaviour signals from blendshape frames.

The previous visual score was ``np.std()`` over truncated landmark
coordinates, bucketed into three constants. Those coordinates moved with the
head and the camera, so the same expression measured differently depending on
how far back the speaker sat. The tests that matter here are therefore about
*invariance* as much as about the individual signals.

    python -m unittest tests.test_vision_blendshapes
"""
from __future__ import annotations

import os
import re
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_vision.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from ml.vision.blendshapes import (  # noqa: E402
    BLENDSHAPE_NAMES,
    FRAME_HZ,
    IDX,
    VISION_FRAME_FLOATS,
    analyse_frames,
    visual_score,
)

CLIENT_CONTRACT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "confidence-speaker",
    "src",
    "utils",
    "blendshapes.js",
)


def frames(count, **activations):
    """A neutral sequence with named blendshapes driven to given values.

    Each activation is either a scalar (held constant) or a sequence applied
    frame by frame, so a blink or a smile onset can be described directly.
    """
    arr = np.zeros((count, VISION_FRAME_FLOATS), dtype=np.float32)
    for name, value in activations.items():
        column = IDX[name] if name in IDX else {"yaw": 52, "pitch": 53, "roll": 54}[name]
        arr[:, column] = value
    return arr.tolist()


class TestWireContract(unittest.TestCase):
    """The blendshape order is duplicated across two languages by necessity."""

    def test_the_client_and_server_agree_on_the_feature_order(self):
        """A silent permutation here would corrupt every signal downstream."""
        with open(CLIENT_CONTRACT, encoding="utf-8") as handle:
            source = handle.read()

        block = re.search(r"BLENDSHAPE_ORDER = \[(.*?)\];", source, re.DOTALL)
        self.assertIsNotNone(block, "client contract file has no BLENDSHAPE_ORDER")
        client_names = re.findall(r'"([^"]+)"', block.group(1))

        self.assertEqual(
            client_names,
            BLENDSHAPE_NAMES,
            "confidence-speaker/src/utils/blendshapes.js and "
            "ml/vision/blendshapes.py must be changed together",
        )

    def test_the_frame_width_is_52_shapes_plus_head_pose(self):
        self.assertEqual(len(BLENDSHAPE_NAMES), 52)
        self.assertEqual(VISION_FRAME_FLOATS, 55)


class TestUnmeasurableInput(unittest.TestCase):
    """Nothing measurable means the modality is dropped, never scored zero."""

    def test_the_old_landmark_format_is_refused(self):
        """Regression: 52 sliced coordinates are not 52 blendshapes.

        A client still sending the previous payload would otherwise have its
        raw x/y/z values read as expression coefficients, producing confident
        nonsense rather than an honest gap.
        """
        legacy = np.random.rand(60, 52).tolist()
        self.assertIsNone(analyse_frames(legacy))

    def test_too_short_a_clip_is_refused(self):
        self.assertIsNone(analyse_frames(frames(int(FRAME_HZ) - 1)))

    def test_malformed_input_is_refused(self):
        self.assertIsNone(analyse_frames("not frames"))
        self.assertIsNone(analyse_frames([]))

    def test_an_unmeasured_face_scores_none_rather_than_neutral(self):
        result = visual_score(None)
        self.assertIsNone(result["score"])


class TestPoseInvariance(unittest.TestCase):
    """The reason the module was rewritten.

    Blendshapes are solved from the pose-aligned mesh, so turning the head
    must not change what the expression measures. The previous implementation
    could not separate the two.
    """

    def test_head_rotation_does_not_change_expression_variability(self):
        smile = np.linspace(0.0, 0.8, 90)

        facing_forward = analyse_frames(frames(90, mouthSmileLeft=smile, yaw=0.0))
        turned_away = analyse_frames(frames(90, mouthSmileLeft=smile, yaw=35.0))

        self.assertAlmostEqual(
            facing_forward["expression_variability"],
            turned_away["expression_variability"],
            places=5,
            msg="expression must be measured independently of head pose",
        )

    def test_head_rotation_does_change_the_gaze_measurement(self):
        """Invariance must not be so total that looking away goes unnoticed."""
        facing = analyse_frames(frames(90, yaw=0.0))
        turned = analyse_frames(frames(90, yaw=35.0))

        self.assertEqual(facing["gaze_on_camera_pct"], 100.0)
        self.assertEqual(turned["gaze_on_camera_pct"], 0.0)


class TestBehaviouralSignals(unittest.TestCase):
    def test_a_frozen_face_scores_below_an_animated_one(self):
        frozen = analyse_frames(frames(120))
        animated = analyse_frames(
            frames(120, browInnerUp=np.abs(np.sin(np.linspace(0, 8, 120))) * 0.6)
        )

        self.assertLess(
            frozen["expression_variability"], animated["expression_variability"]
        )
        self.assertLess(
            visual_score(frozen)["score"], visual_score(animated)["score"]
        )

    def test_expressiveness_is_ordered_frozen_then_single_channel_then_speech(self):
        """An ordering test, so recalibrating the cut points cannot break it.

        The thresholds in visual_score are reasoned rather than fitted, so
        what is asserted here is the relationship between the three cases,
        not the particular numbers they currently land on.
        """
        t = np.linspace(0, 8, 120)
        wave = np.abs(np.sin(t))

        frozen = analyse_frames(frames(120))
        single = analyse_frames(frames(120, browInnerUp=wave * 0.6))
        # Speaking drives the jaw and several mouth channels at once.
        speech = analyse_frames(
            frames(
                120,
                jawOpen=wave * 0.7,
                mouthClose=np.abs(np.cos(t)) * 0.4,
                mouthFunnel=wave * 0.3,
                mouthLowerDownLeft=wave * 0.35,
                mouthLowerDownRight=wave * 0.35,
                browInnerUp=np.abs(np.sin(t / 3)) * 0.5,
            )
        )

        self.assertLess(frozen["expression_variability"], single["expression_variability"])
        self.assertLess(single["expression_variability"], speech["expression_variability"])
        self.assertLessEqual(
            visual_score(frozen)["score"], visual_score(single)["score"]
        )
        self.assertLessEqual(
            visual_score(single)["score"], visual_score(speech)["score"]
        )

    def test_a_smile_reaching_the_eyes_is_distinguished_from_one_that_does_not(self):
        """The cheek raiser is the marker; it is reported, not interpreted."""
        social = analyse_frames(frames(60, mouthSmileLeft=0.7, mouthSmileRight=0.7))
        felt = analyse_frames(
            frames(
                60,
                mouthSmileLeft=0.7,
                mouthSmileRight=0.7,
                cheekSquintLeft=0.5,
                cheekSquintRight=0.5,
            )
        )

        self.assertEqual(social["duchenne_smile_ratio"], 0.0)
        self.assertEqual(felt["duchenne_smile_ratio"], 1.0)

    def test_no_smile_reports_none_rather_than_zero(self):
        """Zero would claim every smile was social when there were none."""
        result = analyse_frames(frames(60))
        self.assertIsNone(result["duchenne_smile_ratio"])

    def test_blinks_are_counted_as_events_not_frames(self):
        """Holding the eyes shut is one blink, not a hundred."""
        blinking = np.zeros(int(FRAME_HZ) * 60, dtype=np.float32)
        for start in range(0, blinking.size, int(FRAME_HZ) * 4):  # one per 4s
            blinking[start : start + 3] = 0.9

        result = analyse_frames(
            frames(blinking.size, eyeBlinkLeft=blinking, eyeBlinkRight=blinking)
        )
        self.assertAlmostEqual(result["blink_rate_per_min"], 15.0, delta=1.0)

    def test_a_sustained_closure_is_a_single_event(self):
        held = np.zeros(int(FRAME_HZ) * 60, dtype=np.float32)
        held[100:400] = 0.9

        result = analyse_frames(
            frames(held.size, eyeBlinkLeft=held, eyeBlinkRight=held)
        )
        self.assertAlmostEqual(result["blink_rate_per_min"], 1.0, delta=0.1)

    def test_gaze_percentage_reflects_time_on_camera(self):
        yaw = np.zeros(100, dtype=np.float32)
        yaw[:25] = 40.0  # looking away for a quarter of the clip

        result = analyse_frames(frames(100, yaw=yaw))
        self.assertAlmostEqual(result["gaze_on_camera_pct"], 75.0, delta=0.1)

    def test_looking_away_lowers_the_score(self):
        engaged = analyse_frames(frames(100, yaw=0.0))
        averted = analyse_frames(frames(100, yaw=40.0))

        self.assertGreater(
            visual_score(engaged)["score"], visual_score(averted)["score"]
        )

    def test_the_score_carries_its_components(self):
        result = visual_score(analyse_frames(frames(60)))
        self.assertIn("gaze", result["components"])
        self.assertIn("expressiveness", result["components"])
        self.assertIn("steadiness", result["components"])


if __name__ == "__main__":
    unittest.main()
