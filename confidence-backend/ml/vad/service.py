import os
import logging
import numpy as np
import onnxruntime as ort
from typing import Dict, Any, List

logger = logging.getLogger("speech_vad")

class SpeechPresenceDetector:
    def __init__(self, model_path: str = "silero_vad.onnx"):
        self.threshold_on = float(os.getenv("VAD_THRESHOLD_ON", "0.55"))
        self.threshold_off = float(os.getenv("VAD_THRESHOLD_OFF", "0.30"))
        self.min_speech_ms = int(os.getenv("VAD_MIN_SPEECH_MS", "300"))
        self.min_silence_ms = int(os.getenv("VAD_MIN_SILENCE_MS", "400"))
        self.sample_rate = 16000

        # Resolve model path
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        alt_path = os.path.join(base_dir, "..", "silero_vad.onnx")
        if os.path.exists(model_path):
            self.model_file = model_path
        elif os.path.exists(alt_path):
            self.model_file = alt_path
        else:
            self.model_file = "silero_vad.onnx"

        self.session = None
        self._init_session()

    def _init_session(self):
        try:
            opts = ort.SessionOptions()
            opts.inter_op_num_threads = 1
            opts.intra_op_num_threads = 1
            self.session = ort.InferenceSession(self.model_file, opts)
            logger.info(f"[VAD] Loaded Silero VAD ONNX model from {self.model_file}")
        except Exception as e:
            logger.warning(f"[VAD] Error loading ONNX model at {self.model_file}: {e}")
            self.session = None

    def reset_state(self):
        return np.zeros((2, 1, 128), dtype=np.float32)

    def detect_chunk_probability(self, chunk: np.ndarray, state: np.ndarray = None) -> (float, np.ndarray):
        """
        Evaluates a 512-sample (32ms at 16kHz) Float32 array chunk.
        Returns (speech_probability, updated_state)
        """
        if state is None:
            state = self.reset_state()

        if self.session is None:
            # Fallback energy check if model failed to load
            rms = np.sqrt(np.mean(chunk**2)) if len(chunk) > 0 else 0.0
            prob = 1.0 if rms > 0.03 else 0.0
            return prob, state

        try:
            # Ensure chunk is exactly 512 samples
            if len(chunk) < 512:
                padded = np.zeros(512, dtype=np.float32)
                padded[:len(chunk)] = chunk
                chunk = padded
            elif len(chunk) > 512:
                chunk = chunk[:512]

            input_data = chunk.reshape(1, -1).astype(np.float32)
            sr_data = np.array(self.sample_rate, dtype=np.int64)

            inputs = {
                "input": input_data,
                "state": state,
                "sr": sr_data
            }

            out, new_state = self.session.run(None, inputs)
            prob = float(out[0][0])
            return prob, new_state
        except Exception as err:
            logger.warning(f"[VAD] Inference chunk error: {err}")
            rms = np.sqrt(np.mean(chunk**2)) if len(chunk) > 0 else 0.0
            return (1.0 if rms > 0.03 else 0.0), state

    def detect_session_speech(self, pcm_data: np.ndarray) -> Dict[str, Any]:
        """
        Evaluates full audio recording buffer (1D Float32 array at 16kHz).
        Returns detailed speech presence, timeline, duration, and pause statistics.
        """
        if len(pcm_data) < 1600: # Less than 100ms
            return {
                "speech_present": False,
                "speech_ratio": 0.0,
                "speech_duration_sec": 0.0,
                "silence_duration_sec": len(pcm_data) / self.sample_rate,
                "pause_count": 0,
                "avg_pause_sec": 0.0,
                "valid_speech_mask": np.zeros(len(pcm_data), dtype=bool)
            }

        chunk_size = 512 # 32ms
        num_chunks = len(pcm_data) // chunk_size
        probs = []
        state = self.reset_state()

        for i in range(num_chunks):
            chunk = pcm_data[i * chunk_size : (i + 1) * chunk_size]
            prob, state = self.detect_chunk_probability(chunk, state)
            probs.append(prob)

        probs = np.array(probs)

        # Exponential Moving Average Smoothing (alpha = 0.35)
        smoothed = np.zeros_like(probs)
        curr = 0.0
        for i, p in enumerate(probs):
            curr = 0.35 * p + 0.65 * curr
            smoothed[i] = curr

        # Dual-threshold Hysteresis & Minimum Duration Gating
        min_speech_chunks = int((self.min_speech_ms / 1000.0) * (self.sample_rate / chunk_size))
        min_silence_chunks = int((self.min_silence_ms / 1000.0) * (self.sample_rate / chunk_size))
        min_speech_chunks = max(1, min_speech_chunks)
        min_silence_chunks = max(1, min_silence_chunks)

        is_speaking = False
        speaking_counter = 0
        silence_counter = 0
        speech_chunks_mask = np.zeros(len(smoothed), dtype=bool)
        pause_count = 0
        pause_durations = []
        current_pause_chunks = 0

        for i, val in enumerate(smoothed):
            if is_speaking:
                if val < self.threshold_off:
                    silence_counter += 1
                    if silence_counter >= min_silence_chunks:
                        is_speaking = False
                        silence_counter = 0
                        speaking_counter = 0
                        pause_count += 1
                        current_pause_chunks = 1
                else:
                    silence_counter = 0
                    speech_chunks_mask[i] = True
            else:
                if val >= self.threshold_on:
                    speaking_counter += 1
                    if speaking_counter >= min_speech_chunks:
                        is_speaking = True
                        speaking_counter = 0
                        silence_counter = 0
                        # Backfill speech mask for the trigger window
                        start_backfill = max(0, i - min_speech_chunks + 1)
                        speech_chunks_mask[start_backfill : i + 1] = True
                        if current_pause_chunks > 0:
                            pause_durations.append(current_pause_chunks * (chunk_size / self.sample_rate))
                            current_pause_chunks = 0
                else:
                    speaking_counter = 0
                    current_pause_chunks += 1

        total_speech_chunks = np.sum(speech_chunks_mask)
        speech_duration_sec = total_speech_chunks * (chunk_size / self.sample_rate)
        total_duration_sec = len(pcm_data) / self.sample_rate
        silence_duration_sec = max(0.0, total_duration_sec - speech_duration_sec)
        speech_ratio = speech_duration_sec / total_duration_sec if total_duration_sec > 0 else 0.0

        avg_pause_sec = float(np.mean(pause_durations)) if len(pause_durations) > 0 else 0.0

        # Expand chunk mask back to sample mask
        sample_mask = np.repeat(speech_chunks_mask, chunk_size)
        if len(sample_mask) < len(pcm_data):
            pad_len = len(pcm_data) - len(sample_mask)
            sample_mask = np.pad(sample_mask, (0, pad_len), mode='edge')

        # Overall Speech Presence Decision
        min_evidence_speech_sec = float(os.getenv("MIN_EVIDENCE_SPEECH_SEC", "2.0"))
        speech_present = bool(speech_duration_sec >= min_evidence_speech_sec and speech_ratio >= 0.10)

        return {
            "speech_present": speech_present,
            "speech_ratio": round(float(speech_ratio), 3),
            "speech_duration_sec": round(float(speech_duration_sec), 2),
            "silence_duration_sec": round(float(silence_duration_sec), 2),
            "pause_count": pause_count,
            "avg_pause_sec": round(float(avg_pause_sec), 2),
            "valid_speech_mask": sample_mask
        }

_detector_instance = None

def get_speech_detector() -> SpeechPresenceDetector:
    global _detector_instance
    if _detector_instance is None:
        _detector_instance = SpeechPresenceDetector()
    return _detector_instance
