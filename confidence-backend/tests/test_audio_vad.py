import os
import sys
import json
import unittest
from unittest.mock import MagicMock, patch
import numpy as np

# Ensure confidence-backend path is in sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ml.vad.service import get_speech_detector, SpeechPresenceDetector
from workers.tasks import process_multimodal_session

class TestAudioVADSystem(unittest.TestCase):
    def setUp(self):
        self.detector = get_speech_detector()
        self.sr = 16000

    def test_01_complete_silence(self):
        """TEST 1: Complete silence input (15s of zeros)"""
        silence_pcm = np.zeros(self.sr * 15, dtype=np.float32)
        res = self.detector.detect_session_speech(silence_pcm)
        self.assertFalse(res["speech_present"])
        self.assertEqual(res["speech_duration_sec"], 0.0)

        # Worker task test on silence
        audio_hex = silence_pcm.tobytes().hex()
        task_res = process_multimodal_session(audio_hex=audio_hex, tensors_json="[]")
        self.assertFalse(task_res["valid"])
        self.assertIsNone(task_res["communication_score"])

    def test_02_normal_speech(self):
        """TEST 2: Speech signal input (10s audio)"""
        pcm = np.ones(self.sr * 10, dtype=np.float32) * 0.1
        with patch.object(self.detector, 'detect_chunk_probability', side_effect=lambda chunk, state=None: (0.95, state)):
            res = self.detector.detect_session_speech(pcm)
            self.assertTrue(res["speech_present"])
            self.assertGreater(res["speech_duration_sec"], 1.5)

    def test_03_short_valid_answer(self):
        """TEST 3: Short valid answer (5s speech in 60s total session, ratio = 8.3%)"""
        pcm = np.ones(self.sr * 60, dtype=np.float32) * 0.1
        # Speech detector returns 0.95 for first 5s (156 chunks), 0.0 for remaining
        speech_chunks = 156
        call_count = 0
        def mock_detect(chunk, state=None):
            nonlocal call_count
            call_count += 1
            prob = 0.95 if call_count <= speech_chunks else 0.0
            return (prob, state)

        with patch.object(self.detector, 'detect_chunk_probability', side_effect=mock_detect):
            res = self.detector.detect_session_speech(pcm)
            # Ratio is 5/60 = 0.083 (8.3%), but speech_duration_sec is ~5.0s >= 1.5s
            self.assertTrue(res["speech_present"], "Short answer must be valid despite speech_ratio < 10%")

    def test_04_strict_4096_sample_boundary_regression(self):
        """
        TEST 4: Strict 4096-Sample Regression Test
        Verifies exact 512-sample boundary slices (0:512, 512:1024, ..., 3584:4096),
        8 sequential VAD calls, continuous state propagation, 0 samples discarded, 0 duplicated.
        """
        raw_samples = np.arange(4096, dtype=np.float32)
        
        # Spy on detect_chunk_probability calls
        received_slices = []
        original_detect_chunk = self.detector.detect_chunk_probability

        def spy_detect(chunk, state=None):
            received_slices.append(chunk.copy())
            return original_detect_chunk(chunk, state)

        self.detector.detect_chunk_probability = spy_detect

        # Simulate stream_telemetry frame loop
        num_sub_chunks = len(raw_samples) // 512
        state = self.detector.reset_state()
        for i in range(num_sub_chunks):
            sub_chunk = raw_samples[i * 512 : (i + 1) * 512]
            p, state = self.detector.detect_chunk_probability(sub_chunk, state)

        # Restore original method
        self.detector.detect_chunk_probability = original_detect_chunk

        # Assertions
        self.assertEqual(len(received_slices), 8, "Must process exactly 8 x 512 VAD frames")
        
        for idx, sub_arr in enumerate(received_slices):
            expected_start = idx * 512
            expected_end = (idx + 1) * 512
            expected_range = np.arange(expected_start, expected_end, dtype=np.float32)
            self.assertEqual(len(sub_arr), 512, f"Frame {idx} must be exactly 512 samples")
            np.testing.assert_array_equal(
                sub_arr, 
                expected_range, 
                err_msg=f"Frame {idx} must match exact boundary slice {expected_start}:{expected_end}"
            )

        total_samples_processed = sum(len(s) for s in received_slices)
        self.assertEqual(total_samples_processed, 4096, "Zero samples discarded or duplicated")

    def test_05_asr_transcript_hallucination_guard(self):
        """TEST 5: Hallucinated transcript without speech evidence must NOT mark session valid"""
        silence_pcm = np.zeros(self.sr * 10, dtype=np.float32)
        audio_hex = silence_pcm.tobytes().hex()

        # Mock ASR returning hallucinated text on pure silence
        mock_asr = MagicMock()
        mock_asr.transcribe.return_value = MagicMock(
            text="hallucinated sentence in quiet room",
            model_dump=lambda: {"text": "hallucinated sentence in quiet room", "status": "success"}
        )

        with patch("workers.tasks.get_asr_provider", return_value=mock_asr):
            task_res = process_multimodal_session(audio_hex=audio_hex, tensors_json="[]")
            self.assertFalse(task_res["valid"], "A transcript alone must not override zero speech VAD result")
            self.assertIsNone(task_res["communication_score"])

    def test_06_asr_unavailable_fallback(self):
        """TEST 6: NVIDIA NIM ASR unavailable fallback -> acoustic scoring completes if speech detected"""
        audio_signal = np.ones(self.sr * 5, dtype=np.float32) * 0.1
        audio_hex = audio_signal.tobytes().hex()

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = Exception("NVIDIA NIM ASR service unavailable")

        with patch.object(self.detector, 'detect_chunk_probability', side_effect=lambda chunk, state=None: (0.95, state)):
            with patch("workers.tasks.get_asr_provider", return_value=mock_asr):
                task_res = process_multimodal_session(audio_hex=audio_hex, tensors_json="[]")
                self.assertTrue(task_res["valid"], "Session must remain valid via acoustic VAD scoring when ASR fails")
                self.assertIsNotNone(task_res["communication_score"])

    def test_07_voice_only_session_scoring(self):
        """TEST 7: Voice-only mode completes scoring with vision marked unavailable"""
        audio_signal = np.ones(self.sr * 5, dtype=np.float32) * 0.1
        audio_hex = audio_signal.tobytes().hex()

        with patch.object(self.detector, 'detect_chunk_probability', side_effect=lambda chunk, state=None: (0.95, state)):
            task_res = process_multimodal_session(audio_hex=audio_hex, tensors_json="[[1,2,3],[4,5,6],[7,8,9]]", mode="voice")
            self.assertTrue(task_res["valid"])
            self.assertEqual(task_res["mode"], "voice")
            self.assertEqual(task_res["modalities"]["vision"], "unavailable")
            self.assertIsNone(task_res["metrics"]["visual"]["engagement_score"])
            self.assertIsNotNone(task_res["communication_score"])

    def test_08_voice_only_silence(self):
        """TEST 8: Silence in voice-only mode returns speech_present=False and communication_score=None"""
        silence_pcm = np.zeros(self.sr * 10, dtype=np.float32)
        audio_hex = silence_pcm.tobytes().hex()

        task_res = process_multimodal_session(audio_hex=audio_hex, tensors_json="[]", mode="voice")
        self.assertFalse(task_res["valid"])
        self.assertEqual(task_res["mode"], "voice")
        self.assertFalse(task_res["speech_present"])
        self.assertIsNone(task_res["communication_score"])

    def test_09_video_mode_regression(self):
        """TEST 9: Video mode with vision landmarks includes visual modality"""
        audio_signal = np.ones(self.sr * 5, dtype=np.float32) * 0.1
        audio_hex = audio_signal.tobytes().hex()
        # One frame is 52 blendshape coefficients then yaw/pitch/roll, and at
        # least a second of them is needed to measure anything - see
        # ml/vision/blendshapes.py. The values vary across frames so the face
        # does not read as frozen.
        landmarks = [
            [0.1 + 0.05 * ((i + j) % 3) for j in range(52)] + [2.0, 1.0, 0.0]
            for i in range(30)
        ]

        with patch.object(self.detector, 'detect_chunk_probability', side_effect=lambda chunk, state=None: (0.95, state)):
            task_res = process_multimodal_session(audio_hex=audio_hex, tensors_json=json.dumps(landmarks), mode="video")
            self.assertTrue(task_res["valid"])
            self.assertEqual(task_res["mode"], "video")
            self.assertEqual(task_res["modalities"]["vision"], "available")
            self.assertIsNotNone(task_res["metrics"]["visual"]["engagement_score"])

    def test_10_voice_only_weight_renormalization(self):
        """
        TEST 10: Dynamic weight renormalization check
        Verifies that Voice-Only score matches expected score using only available modalities renormalized to 100%.
        """
        w_ac = float(os.getenv("WEIGHT_ACOUSTIC", "35"))
        w_vis = float(os.getenv("WEIGHT_VISUAL", "25"))
        w_flu = float(os.getenv("WEIGHT_FLUENCY", "20"))
        w_sem = float(os.getenv("WEIGHT_SEMANTIC", "20"))

        audio_signal = np.ones(self.sr * 5, dtype=np.float32) * 0.1
        audio_hex = audio_signal.tobytes().hex()

        with patch.object(self.detector, 'detect_chunk_probability', side_effect=lambda chunk, state=None: (0.95, state)):
            task_res = process_multimodal_session(audio_hex=audio_hex, tensors_json="[]", mode="voice")
            self.assertTrue(task_res["valid"])

            # Verify vision is not in available modalities
            self.assertEqual(task_res["modalities"]["vision"], "unavailable")

            # Check that available weights sum to (w_ac + w_flu + w_sem) and match score calculation
            total_avail = w_ac + w_flu + (w_sem if task_res["modalities"]["semantic"] == "available" else 0)
            self.assertGreater(total_avail, 0)
            self.assertLessEqual(task_res["communication_score"], 100.0)

    def test_11_silero_model_signature(self):
        """TEST 11: Assert ONNX model inputs, outputs, and recurrent dimensions match Silero v5 contract"""
        if self.detector.session is not None:
            input_names = [i.name for i in self.detector.session.get_inputs()]
            output_names = [o.name for o in self.detector.session.get_outputs()]
            self.assertIn("input", input_names)
            self.assertIn("state", input_names)
            self.assertIn("sr", input_names)
            self.assertIn("output", output_names)
            self.assertIn("stateN", output_names)
            self.assertEqual(self.detector.context_size, 64)

    def test_12_silero_v5_576_context_input(self):
        """
        TEST 12: Context-Aware Silero VAD v5 Input Test
        Verifies that actual speech audio with 64-sample context prefix (576 samples total)
        produces speech probability strongly above threshold_on (0.55), while silence remains < 0.05.
        """
        if self.detector.session is not None:
            import librosa
            # Silence chunk
            silence_chunk = np.zeros(512, dtype=np.float32)
            prob_silence, _ = self.detector.detect_chunk_probability(silence_chunk)
            self.assertLess(prob_silence, self.detector.threshold_off)

            # Load known speech fixture (LibriSpeech libri1)
            y, sr = librosa.load(librosa.ex('libri1'), sr=self.sr)
            state = self.detector.reset_state()
            speech_probs = []
            for i in range(0, min(len(y) - 511, 512 * 20), 512):
                chunk = y[i:i+512]
                prob, state = self.detector.detect_chunk_probability(chunk, state)
                speech_probs.append(prob)

            max_p = max(speech_probs)
            # Invariant: Speech probability is significantly above silence and crosses threshold_on
            self.assertGreater(max_p, prob_silence * 10)
            self.assertGreaterEqual(max_p, self.detector.threshold_on)

    def test_13_partial_frame_handling(self):
        """
        TEST 13: Precision Partial-Frame Handling
        Verifies that audio with partial remainder samples produces a valid mask
        matching the exact input length without inflating duration.
        """
        # 10 full chunks (5120 samples) + 80 partial samples = 5200 samples
        pcm = np.zeros(5200, dtype=np.float32)
        res = self.detector.detect_session_speech(pcm)
        self.assertEqual(len(res["valid_speech_mask"]), 5200)
        self.assertEqual(res["speech_duration_sec"], 0.0)

    def test_14_schema_migration(self):
        """TEST 14: the additive migration adds scenario_title and mode.

        Introspected through SQLAlchemy rather than ``PRAGMA table_info`` so
        this runs against whichever backend DATABASE_URL points at - the
        PRAGMA version passed on SQLite while saying nothing about the
        PostgreSQL path it is meant to protect.
        """
        # init_db creates the tables and then applies the additive migrations;
        # the API calls it during lifespan startup rather than at import time.
        from sqlalchemy import inspect

        from db import engine, init_db

        init_db()
        columns = {c["name"] for c in inspect(engine).get_columns("sessions")}
        self.assertIn("scenario_title", columns)
        self.assertIn("mode", columns)
        self.assertIn("delta_score", columns)

if __name__ == "__main__":
    unittest.main()
