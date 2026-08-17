import unittest
import numpy as np
import json
from ml.vad.service import get_speech_detector
from workers.tasks import process_multimodal_session

def generate_silence(duration_sec: float = 3.0, sample_rate: int = 16000) -> bytes:
    samples = int(duration_sec * sample_rate)
    pcm = np.zeros(samples, dtype=np.float32)
    return pcm.tobytes()

def generate_white_noise(duration_sec: float = 3.0, sample_rate: int = 16000, amplitude: float = 0.02) -> bytes:
    samples = int(duration_sec * sample_rate)
    pcm = np.random.uniform(-amplitude, amplitude, samples).astype(np.float32)
    return pcm.tobytes()

def generate_synthetic_speech(duration_sec: float = 3.0, sample_rate: int = 16000) -> bytes:
    t = np.linspace(0, duration_sec, int(sample_rate * duration_sec), endpoint=False)
    # Fundamental pitch 150Hz + 300Hz + 450Hz harmonics modulated by speech envelope
    envelope = 0.5 * (1.0 + np.sin(2 * np.pi * 3.0 * t)) # 3 Hz syllable pacing
    envelope = np.where(envelope > 0.3, envelope, 0.0)
    signal = envelope * (0.3 * np.sin(2 * np.pi * 150.0 * t) + 0.2 * np.sin(2 * np.pi * 300.0 * t) + 0.1 * np.sin(2 * np.pi * 450.0 * t))
    return signal.astype(np.float32).tobytes()

def generate_impulse_clicks(duration_sec: float = 3.0, sample_rate: int = 16000) -> bytes:
    samples = int(duration_sec * sample_rate)
    pcm = np.zeros(samples, dtype=np.float32)
    # Add sharp 5ms keyboard clicks every 500ms
    for idx in range(0, samples, 8000):
        pcm[idx:idx+80] = 0.1
    return pcm.tobytes()

class TestMetrics(unittest.TestCase):

    def test_vad_detector_silence(self):
        detector = get_speech_detector()
        pcm = np.frombuffer(generate_silence(3.0), dtype=np.float32)
        res = detector.detect_session_speech(pcm)
        self.assertFalse(res["speech_present"])
        self.assertEqual(res["speech_duration_sec"], 0.0)

    def test_complete_silence_session(self):
        audio_bytes = generate_silence(3.0)
        res = process_multimodal_session(audio_bytes.hex(), "[]", user_id="test_user")
        self.assertFalse(res["valid"])
        self.assertEqual(res["status"], "insufficient_speech")
        self.assertFalse(res["speech_present"])
        self.assertIsNone(res["communication_score"])
        self.assertIsNone(res["confidence_score"])

    def test_background_noise_session(self):
        audio_bytes = generate_white_noise(3.0, amplitude=0.025)
        res = process_multimodal_session(audio_bytes.hex(), "[]", user_id="test_user")
        self.assertFalse(res["valid"])
        self.assertIsNone(res["communication_score"])

    def test_keyboard_clicks_session(self):
        audio_bytes = generate_impulse_clicks(3.0)
        res = process_multimodal_session(audio_bytes.hex(), "[]", user_id="test_user")
        self.assertFalse(res["valid"])
        self.assertIsNone(res["communication_score"])

    def test_silent_mouth_and_face_movement(self):
        audio_bytes = generate_silence(3.0)
        dummy_tensors = [[0.5] * 52 for _ in range(30)] # 30 frames of vision landmark tensors
        tensors_json = json.dumps(dummy_tensors)
        res = process_multimodal_session(audio_bytes.hex(), tensors_json, user_id="test_user")
        self.assertFalse(res["valid"])
        self.assertIsNone(res["communication_score"])
        self.assertEqual(res["modalities"]["vision"], "available")
        self.assertEqual(res["modalities"]["speech"], "unavailable")

    def test_synthetic_speech_session(self):
        audio_bytes = generate_synthetic_speech(4.0)
        pcm = np.frombuffer(audio_bytes, dtype=np.float32)
        mock_vad = {
            "speech_present": True,
            "speech_ratio": 0.8,
            "speech_duration_sec": 3.2,
            "silence_duration_sec": 0.8,
            "pause_count": 1,
            "avg_pause_sec": 0.8,
            "valid_speech_mask": np.ones(len(pcm), dtype=bool)
        }
        from unittest.mock import patch
        with patch("ml.vad.service.SpeechPresenceDetector.detect_session_speech", return_value=mock_vad):
            res = process_multimodal_session(audio_bytes.hex(), "[]", user_id="test_user")
            self.assertTrue(res["valid"])
            self.assertEqual(res["status"], "valid")
            self.assertTrue(res["speech_present"])
            self.assertIsNotNone(res["communication_score"])
            self.assertTrue(0.0 <= res["communication_score"] <= 100.0)

    def test_camera_unavailable_renormalization(self):
        audio_bytes = generate_synthetic_speech(4.0)
        pcm = np.frombuffer(audio_bytes, dtype=np.float32)
        mock_vad = {
            "speech_present": True,
            "speech_ratio": 0.8,
            "speech_duration_sec": 3.2,
            "silence_duration_sec": 0.8,
            "pause_count": 1,
            "avg_pause_sec": 0.8,
            "valid_speech_mask": np.ones(len(pcm), dtype=bool)
        }
        from unittest.mock import patch
        with patch("ml.vad.service.SpeechPresenceDetector.detect_session_speech", return_value=mock_vad):
            res = process_multimodal_session(audio_bytes.hex(), "[]", user_id="test_user")
            self.assertTrue(res["valid"])
            self.assertEqual(res["modalities"]["vision"], "unavailable")
            self.assertEqual(res["modalities"]["acoustic"], "available")
            self.assertIsNotNone(res["communication_score"])

if __name__ == "__main__":
    unittest.main()
