"""Prosodic signals: pitch, pace and dynamics.

The previous acoustic score was mean RMS volume plus a bonus for pitch
variance in Hz. Two properties matter most in replacing it, and both are
pinned here: loudness must not be graded (it measures the microphone, not
the speaker), and pitch must be measured in semitones relative to the
speaker's own median, so the same expressive range scores the same for a
high voice and a low one.

    python -m unittest tests.test_prosody
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_prosody.db")
os.environ.setdefault("FIREBASE_PROJECT_ID", "test-project")

from ml.audio.prosody import (  # noqa: E402
    MIN_AUDIBLE_DBFS,
    _semitones,
    _speaking_rate,
    acoustic_score,
    analyse_prosody,
)

SR = 16000


def tone(hz, seconds=6.0, amplitude=0.1, sr=SR):
    """A steady tone: voiced, perfectly flat in pitch."""
    t = np.arange(int(seconds * sr)) / sr
    # A couple of harmonics so pyin locks onto the fundamental as it would
    # for a voice, rather than treating a pure sine as ambiguous.
    wave = np.sin(2 * np.pi * hz * t) + 0.5 * np.sin(4 * np.pi * hz * t)
    return (amplitude * wave / np.max(np.abs(wave))).astype(np.float32)


def glide(low_hz, high_hz, seconds=6.0, amplitude=0.1, sr=SR):
    """A tone sweeping between two pitches: voiced and highly varied."""
    t = np.arange(int(seconds * sr)) / sr
    f = np.linspace(low_hz, high_hz, t.size)
    phase = 2 * np.pi * np.cumsum(f) / sr
    wave = np.sin(phase) + 0.5 * np.sin(2 * phase)
    return (amplitude * wave / np.max(np.abs(wave))).astype(np.float32)


def words_at(rate_wpm, count=40, start=0.5):
    step = 60.0 / rate_wpm
    return [
        {"word": f"w{i}", "start": start + i * step, "end": start + i * step + step * 0.6}
        for i in range(count)
    ]


class TestSemitoneScale(unittest.TestCase):
    """Pitch in Hz carries the speaker's register; semitones do not."""

    def test_an_octave_is_twelve_semitones(self):
        self.assertAlmostEqual(float(_semitones(np.array([200.0]), 100.0)[0]), 12.0, places=6)
        self.assertAlmostEqual(float(_semitones(np.array([50.0]), 100.0)[0]), -12.0, places=6)

    def test_the_same_relative_range_measures_the_same_for_any_voice(self):
        """The core reason Hz was the wrong unit.

        A low and a high voice moving over the same musical interval have
        very different variance in Hz, and identical variance in semitones.
        """
        low = np.array([90.0, 100.0, 110.0, 120.0])
        high = low * 2.0  # an octave up, same intervals

        low_st = _semitones(low, float(np.median(low)))
        high_st = _semitones(high, float(np.median(high)))

        self.assertGreater(np.std(high), np.std(low) * 1.9, "Hz variance is register-dependent")
        self.assertAlmostEqual(float(np.std(low_st)), float(np.std(high_st)), places=6)


class TestUnmeasurableAudio(unittest.TestCase):
    """Unmeasured is reported as such, never scored as a poor delivery."""

    def test_near_silence_is_refused_rather_than_scored_low(self):
        quiet = tone(140, amplitude=10 ** (( MIN_AUDIBLE_DBFS - 10) / 20))
        self.assertIsNone(analyse_prosody(quiet, SR))

    def test_a_clip_under_a_second_is_refused(self):
        self.assertIsNone(analyse_prosody(tone(140, seconds=0.5), SR))

    def test_malformed_audio_is_refused(self):
        self.assertIsNone(analyse_prosody(np.array([]), SR))

    def test_an_unmeasured_session_scores_none(self):
        self.assertIsNone(acoustic_score(None)["score"])


class TestLoudnessIsNotGraded(unittest.TestCase):
    """Absolute level measures the microphone, not the speaker.

    The previous score was `clip(avg_volume / 0.04 * 75, 35, 90)`, so the
    same delivery recorded at a lower gain scored materially worse.
    """

    def test_gain_does_not_change_the_score(self):
        loud = analyse_prosody(glide(110, 160, amplitude=0.30), SR, word_count=40,
                               speech_duration_sec=6.0)
        quiet = analyse_prosody(glide(110, 160, amplitude=0.03), SR, word_count=40,
                                speech_duration_sec=6.0)

        self.assertIsNotNone(loud)
        self.assertIsNotNone(quiet)
        self.assertNotEqual(loud["level_dbfs"], quiet["level_dbfs"])
        self.assertAlmostEqual(
            acoustic_score(loud)["score"],
            acoustic_score(quiet)["score"],
            delta=1.0,
            msg="a quieter microphone must not read as a worse delivery",
        )

    def test_the_level_is_still_reported(self):
        """Not graded is not the same as not measured."""
        signals = analyse_prosody(tone(140), SR)
        self.assertLess(signals["level_dbfs"], 0.0)
        self.assertIn("clipping", signals)


class TestPitchVariation(unittest.TestCase):
    def test_a_flat_pitch_reads_as_monotone(self):
        signals = analyse_prosody(tone(140, seconds=8.0), SR, word_count=25,
                                  speech_duration_sec=8.0)
        self.assertIsNotNone(signals)
        self.assertLess(signals["pitch_variability_st"], 1.0)
        self.assertGreater(signals["monotone_ratio"], 0.5)

    def test_a_varied_pitch_outscores_a_flat_one(self):
        flat = analyse_prosody(tone(140, seconds=8.0), SR, word_count=25,
                               speech_duration_sec=8.0)
        varied = analyse_prosody(glide(110, 220, seconds=8.0), SR, word_count=25,
                                 speech_duration_sec=8.0)

        self.assertLess(flat["pitch_variability_st"], varied["pitch_variability_st"])
        self.assertLess(acoustic_score(flat)["score"], acoustic_score(varied)["score"])

    def test_register_does_not_change_the_score(self):
        """A low voice and a high voice with the same interval range."""
        low = analyse_prosody(glide(90, 135, seconds=8.0), SR, word_count=25,
                              speech_duration_sec=8.0)
        high = analyse_prosody(glide(180, 270, seconds=8.0), SR, word_count=25,
                               speech_duration_sec=8.0)

        self.assertGreater(high["pitch_median_hz"], low["pitch_median_hz"] * 1.5)
        self.assertAlmostEqual(
            low["pitch_variability_st"], high["pitch_variability_st"], delta=0.5
        )
        self.assertAlmostEqual(
            acoustic_score(low)["score"], acoustic_score(high)["score"], delta=1.0
        )


class TestSpeakingRate(unittest.TestCase):
    def test_rate_comes_from_word_timings_when_present(self):
        rate = _speaking_rate(words_at(150), word_count=40, speech_duration_sec=999.0)
        self.assertAlmostEqual(rate["speaking_rate_wpm"], 150.0, delta=5.0)

    def test_it_falls_back_to_an_average_without_timings(self):
        rate = _speaking_rate(None, word_count=100, speech_duration_sec=60.0)
        self.assertAlmostEqual(rate["speaking_rate_wpm"], 100.0, delta=0.1)
        self.assertIsNone(
            rate["rate_variability_wpm"], "variability cannot be known without timings"
        )

    def test_nothing_to_measure_reports_none(self):
        rate = _speaking_rate(None, word_count=0, speech_duration_sec=0.0)
        self.assertIsNone(rate["speaking_rate_wpm"])

    def test_a_comfortable_pace_outscores_a_rushed_one(self):
        base = analyse_prosody(glide(110, 160, seconds=8.0), SR, word_count=25,
                               speech_duration_sec=8.0)
        comfortable = acoustic_score({**base, "speaking_rate_wpm": 150.0})
        rushed = acoustic_score({**base, "speaking_rate_wpm": 260.0})
        halting = acoustic_score({**base, "speaking_rate_wpm": 70.0})

        self.assertGreater(comfortable["score"], rushed["score"])
        self.assertGreater(comfortable["score"], halting["score"])

    def test_an_unknown_pace_drops_out_instead_of_scoring_zero(self):
        base = analyse_prosody(glide(110, 160, seconds=8.0), SR, word_count=25,
                               speech_duration_sec=8.0)
        scored = acoustic_score({**base, "speaking_rate_wpm": None})

        self.assertIsNotNone(scored["score"])
        self.assertNotIn("pace", scored["components"])


class TestScoreShape(unittest.TestCase):
    def test_components_are_reported_alongside_the_score(self):
        scored = acoustic_score(
            analyse_prosody(glide(110, 160, seconds=8.0), SR, word_count=25,
                            speech_duration_sec=8.0)
        )
        self.assertIn("pitch", scored["components"])
        self.assertIn("monotone_penalty", scored["components"])
        self.assertTrue(0.0 <= scored["score"] <= 100.0)

    def test_the_speech_mask_selects_what_is_measured(self):
        """Silence outside the mask must not count as voiced speech."""
        speech = glide(110, 160, seconds=6.0)
        padded = np.concatenate([np.zeros(SR * 3, dtype=np.float32), speech])
        mask = np.zeros(padded.size, dtype=bool)
        mask[SR * 3 :] = True

        signals = analyse_prosody(padded, SR, speech_mask=mask, word_count=20,
                                  speech_duration_sec=6.0)
        self.assertIsNotNone(signals)
        self.assertLessEqual(signals["voiced_seconds"], 6.5)


class TestPitchTrackerLoading(unittest.TestCase):
    def test_first_use_waits_for_other_processes(self):
        """Unlocked, workers starting together crashed on Linux (SIGSEGV)."""
        from ml.audio import prosody

        with patch.object(prosody, "_tracker_loaded", False), patch(
            "filelock.FileLock"
        ) as lock:
            prosody._load_pitch_tracker()
            prosody._load_pitch_tracker()
            lock.assert_called_once()
            lock.return_value.__enter__.assert_called_once()


if __name__ == "__main__":
    unittest.main()
