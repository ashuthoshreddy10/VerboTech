"""Silero VAD v5 inference service.

Two entry points are exposed:

``SpeechPresenceDetector.detect_session_speech``
    Offline analysis of a complete session buffer, used by the Celery worker.

``StreamingVadSession``
    Per-connection wrapper used by the WebSocket endpoint. It owns the
    recurrent state, buffers samples that do not fill a whole 512-sample frame,
    and applies the same hysteresis as the offline path so the live badge and
    the final score cannot disagree.
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512  # 32 ms at 16 kHz - the window size Silero v5 expects
CONTEXT_SAMPLES = 64  # v5 prepends the previous frame's tail before inference
STATE_SHAPE = (2, 1, 128)

# Used only when the ONNX model cannot be loaded at all.
_ENERGY_FALLBACK_RMS = 0.02


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        logger.warning("Invalid float for %s, using default %s", name, default)
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        logger.warning("Invalid int for %s, using default %s", name, default)
        return default


def _new_state() -> Dict[str, np.ndarray]:
    return {
        "state": np.zeros(STATE_SHAPE, dtype=np.float32),
        "context": np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32),
    }


class _HysteresisResult:
    __slots__ = ("mask", "pause_count", "avg_pause_sec")

    def __init__(self, mask: np.ndarray, pause_count: int, avg_pause_sec: float):
        self.mask = mask
        self.pause_count = pause_count
        self.avg_pause_sec = avg_pause_sec


def _ema(values: np.ndarray, alpha: float) -> np.ndarray:
    """Exponential moving average, seeded with the first sample.

    Seeding with ``values[0]`` rather than 0.0 matters for the live path: a
    zero seed costs roughly three frames (~100 ms) of attack time at the start
    of every utterance, which reads to the user as the mic not responding.
    """
    if values.size == 0:
        return values
    out = np.empty_like(values)
    acc = float(values[0])
    for i, value in enumerate(values):
        acc = alpha * float(value) + (1.0 - alpha) * acc
        out[i] = acc
    return out


class SpeechPresenceDetector:
    """Loads the Silero ONNX graph once and runs speech-probability inference.

    ONNX Runtime sessions are safe to call from multiple threads, but the
    recurrent state is *not* shared - each caller supplies its own state dict,
    so one detector instance serves every concurrent WebSocket connection.
    """

    def __init__(self, model_path: Optional[str] = None):
        self.threshold_on = _env_float("VAD_THRESHOLD_ON", 0.45)
        self.threshold_off = _env_float("VAD_THRESHOLD_OFF", 0.25)
        self.min_speech_ms = _env_int("VAD_MIN_SPEECH_MS", 200)
        self.min_silence_ms = _env_int("VAD_MIN_SILENCE_MS", 400)
        self.min_evidence_speech_sec = _env_float("MIN_EVIDENCE_SPEECH_SEC", 1.5)
        self.sample_rate = SAMPLE_RATE
        self.context_size = CONTEXT_SAMPLES

        self.model_file = self._resolve_model_path(model_path)
        self.session = None
        self._load_lock = threading.Lock()
        self._init_session()

    # ------------------------------------------------------------------ setup

    @staticmethod
    def _resolve_model_path(explicit: Optional[str]) -> str:
        """Find silero_vad.onnx regardless of the process working directory."""
        backend_root = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
        candidates = [
            explicit,
            os.getenv("SILERO_VAD_MODEL_PATH"),
            os.path.join(backend_root, "silero_vad.onnx"),
            os.path.join(os.getcwd(), "silero_vad.onnx"),
        ]
        for candidate in candidates:
            if candidate and os.path.exists(candidate):
                return os.path.abspath(candidate)
        return os.path.join(backend_root, "silero_vad.onnx")

    def _init_session(self) -> None:
        with self._load_lock:
            if self.session is not None:
                return
            try:
                import onnxruntime as ort

                threads = _env_int("VAD_ORT_THREADS", 1)
                opts = ort.SessionOptions()
                opts.inter_op_num_threads = threads
                opts.intra_op_num_threads = threads
                opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                self.session = ort.InferenceSession(
                    self.model_file, opts, providers=["CPUExecutionProvider"]
                )
                self._validate_signature()
                self.warmup()
                logger.info("Silero VAD loaded from %s", self.model_file)
            except Exception:
                logger.exception(
                    "Could not load Silero VAD at %s - falling back to RMS energy gating",
                    self.model_file,
                )
                self.session = None

    def _validate_signature(self) -> None:
        """Fail loudly at startup rather than silently per frame."""
        names = {i.name for i in self.session.get_inputs()}
        missing = {"input", "state", "sr"} - names
        if missing:
            raise RuntimeError(
                f"Unexpected Silero model signature, missing inputs: {sorted(missing)}. "
                "This service targets Silero VAD v5."
            )

    def warmup(self) -> None:
        """Run one inference so the first real frame is not slowed by lazy init."""
        if self.session is None:
            return
        self.detect_chunk_probability(
            np.zeros(FRAME_SAMPLES, dtype=np.float32), _new_state()
        )

    @property
    def is_model_loaded(self) -> bool:
        return self.session is not None

    # -------------------------------------------------------------- inference

    def reset_state(self) -> Dict[str, np.ndarray]:
        """Fresh recurrent state and a zeroed 64-sample context prefix."""
        return _new_state()

    def detect_chunk_probability(
        self, chunk: np.ndarray, state: Any = None
    ) -> Tuple[float, Dict[str, np.ndarray]]:
        """Return the speech probability for one 512-sample float32 frame."""
        if isinstance(state, dict):
            h_state = state.get("state")
            context = state.get("context")
        elif isinstance(state, np.ndarray):
            # Tolerated for callers that predate the context-aware state dict.
            h_state, context = state, None
        else:
            h_state, context = None, None

        if h_state is None or getattr(h_state, "shape", None) != STATE_SHAPE:
            h_state = np.zeros(STATE_SHAPE, dtype=np.float32)
        if context is None or getattr(context, "shape", None) != (1, CONTEXT_SAMPLES):
            context = np.zeros((1, CONTEXT_SAMPLES), dtype=np.float32)

        chunk = np.asarray(chunk, dtype=np.float32).ravel()
        if chunk.size < FRAME_SAMPLES:
            padded = np.zeros(FRAME_SAMPLES, dtype=np.float32)
            padded[: chunk.size] = chunk
            chunk = padded
        elif chunk.size > FRAME_SAMPLES:
            chunk = chunk[:FRAME_SAMPLES]

        if self.session is None:
            return self._energy_probability(chunk), {"state": h_state, "context": context}

        try:
            chunk_2d = chunk.reshape(1, FRAME_SAMPLES)
            model_input = np.concatenate([context, chunk_2d], axis=1)
            out, new_state = self.session.run(
                None,
                {
                    "input": model_input,
                    "state": h_state,
                    "sr": np.array(self.sample_rate, dtype=np.int64),
                },
            )
            prob = float(out[0][0])
            new_context = chunk_2d[:, -CONTEXT_SAMPLES:].copy()
            return prob, {"state": new_state, "context": new_context}
        except Exception:
            logger.exception("Silero inference failed for one frame; using energy gate")
            return self._energy_probability(chunk), {"state": h_state, "context": context}

    @staticmethod
    def _energy_probability(chunk: np.ndarray) -> float:
        if chunk.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(np.square(chunk, dtype=np.float64))))
        return 1.0 if rms > _ENERGY_FALLBACK_RMS else 0.0

    # ------------------------------------------------------- offline analysis

    def frame_probabilities(self, pcm: np.ndarray) -> Tuple[np.ndarray, int, bool]:
        """Probability per 512-sample frame across a whole buffer."""
        pcm = np.asarray(pcm, dtype=np.float32).ravel()
        num_full = pcm.size // FRAME_SAMPLES
        has_partial = (pcm.size % FRAME_SAMPLES) > 0

        state = self.reset_state()
        probs: List[float] = []
        for i in range(num_full):
            prob, state = self.detect_chunk_probability(
                pcm[i * FRAME_SAMPLES : (i + 1) * FRAME_SAMPLES], state
            )
            probs.append(prob)
        if has_partial:
            prob, state = self.detect_chunk_probability(
                pcm[num_full * FRAME_SAMPLES :], state
            )
            probs.append(prob)

        return np.asarray(probs, dtype=np.float32), num_full, has_partial

    def detect_session_speech(self, pcm_data: np.ndarray) -> Dict[str, Any]:
        """Analyse a complete 16 kHz mono float32 recording."""
        pcm_data = np.asarray(pcm_data, dtype=np.float32).ravel()

        if pcm_data.size < 1600:  # under 100 ms
            return {
                "speech_present": False,
                "speech_ratio": 0.0,
                "speech_duration_sec": 0.0,
                "silence_duration_sec": round(pcm_data.size / self.sample_rate, 2),
                "pause_count": 0,
                "avg_pause_sec": 0.0,
                "peak_probability": 0.0,
                "valid_speech_mask": np.zeros(pcm_data.size, dtype=bool),
            }

        probs, num_full, has_partial = self.frame_probabilities(pcm_data)
        smoothed = _ema(probs, alpha=0.35)
        gated = self._hysteresis_mask(smoothed)

        sample_mask = np.zeros(pcm_data.size, dtype=bool)
        for i in range(num_full):
            if gated.mask[i]:
                sample_mask[i * FRAME_SAMPLES : (i + 1) * FRAME_SAMPLES] = True
        if has_partial and gated.mask[num_full]:
            sample_mask[num_full * FRAME_SAMPLES :] = True

        speech_duration = float(np.count_nonzero(sample_mask)) / self.sample_rate
        total_duration = pcm_data.size / self.sample_rate
        silence_duration = max(0.0, total_duration - speech_duration)
        speech_ratio = speech_duration / total_duration if total_duration > 0 else 0.0

        return {
            "speech_present": bool(speech_duration >= self.min_evidence_speech_sec),
            "speech_ratio": round(float(speech_ratio), 3),
            "speech_duration_sec": round(speech_duration, 2),
            "silence_duration_sec": round(silence_duration, 2),
            "pause_count": gated.pause_count,
            "avg_pause_sec": round(gated.avg_pause_sec, 2),
            "peak_probability": round(float(probs.max()) if probs.size else 0.0, 3),
            "valid_speech_mask": sample_mask,
        }

    def _hysteresis_mask(self, smoothed: np.ndarray) -> _HysteresisResult:
        """Dual-threshold gating with minimum speech/silence run lengths."""
        frames_per_sec = self.sample_rate / FRAME_SAMPLES
        min_speech_frames = max(1, int((self.min_speech_ms / 1000.0) * frames_per_sec))
        min_silence_frames = max(1, int((self.min_silence_ms / 1000.0) * frames_per_sec))

        mask = np.zeros(smoothed.size, dtype=bool)
        is_speaking = False
        speaking_run = 0
        silence_run = 0
        pause_count = 0
        pause_durations: List[float] = []
        current_pause_frames = 0

        for i, value in enumerate(smoothed):
            if is_speaking:
                if value < self.threshold_off:
                    silence_run += 1
                    if silence_run >= min_silence_frames:
                        is_speaking = False
                        # The trailing silence run was not speech; unmark it.
                        mask[max(0, i - silence_run + 1) : i + 1] = False
                        current_pause_frames = silence_run
                        silence_run = 0
                        speaking_run = 0
                        pause_count += 1
                    else:
                        mask[i] = True
                else:
                    silence_run = 0
                    mask[i] = True
            else:
                if value >= self.threshold_on:
                    speaking_run += 1
                    if speaking_run >= min_speech_frames:
                        is_speaking = True
                        mask[max(0, i - min_speech_frames + 1) : i + 1] = True
                        speaking_run = 0
                        silence_run = 0
                        if current_pause_frames > 0:
                            pause_durations.append(
                                current_pause_frames * (FRAME_SAMPLES / self.sample_rate)
                            )
                            current_pause_frames = 0
                else:
                    speaking_run = 0
                    current_pause_frames += 1

        avg_pause = float(np.mean(pause_durations)) if pause_durations else 0.0
        return _HysteresisResult(mask=mask, pause_count=pause_count, avg_pause_sec=avg_pause)


class StreamingVadSession:
    """Per-connection live VAD with sample-accurate frame carry-over.

    A WebSocket frame rarely contains a whole multiple of 512 samples once
    resampling is involved. Leftover samples are carried into the next frame
    instead of being discarded, so no audio is lost at frame boundaries.
    """

    def __init__(self, detector: SpeechPresenceDetector):
        self.detector = detector
        self._state = detector.reset_state()
        self._residual = np.zeros(0, dtype=np.float32)
        self._ema = 0.0
        self._ema_seeded = False
        self._is_speaking = False
        self._speaking_run = 0
        self._silence_run = 0

        frames_per_sec = SAMPLE_RATE / FRAME_SAMPLES
        self._min_speech_frames = max(
            1, int((detector.min_speech_ms / 1000.0) * frames_per_sec)
        )
        self._min_silence_frames = max(
            1, int((detector.min_silence_ms / 1000.0) * frames_per_sec)
        )

        self.total_samples = 0
        self.total_frames = 0
        self.speech_frames = 0

    def push(self, samples: np.ndarray) -> Dict[str, Any]:
        """Consume mono 16 kHz float32 samples and return the current verdict."""
        samples = np.asarray(samples, dtype=np.float32).ravel()
        self.total_samples += samples.size

        buffer = (
            samples
            if self._residual.size == 0
            else np.concatenate([self._residual, samples])
        )
        num_frames = buffer.size // FRAME_SAMPLES
        self._residual = buffer[num_frames * FRAME_SAMPLES :].copy()

        peak = 0.0
        frame_probs: List[float] = []
        for i in range(num_frames):
            frame = buffer[i * FRAME_SAMPLES : (i + 1) * FRAME_SAMPLES]
            prob, self._state = self.detector.detect_chunk_probability(frame, self._state)
            frame_probs.append(prob)
            peak = max(peak, prob)
            self._advance(prob)

        self.total_frames += num_frames
        return {
            "speaking": self._is_speaking,
            "frames": num_frames,
            "peak_probability": peak,
            "mean_probability": float(np.mean(frame_probs)) if frame_probs else 0.0,
            "smoothed_probability": self._ema,
        }

    def _advance(self, prob: float) -> None:
        """Update the smoothed probability and the speaking/silent state machine."""
        if not self._ema_seeded:
            self._ema = prob
            self._ema_seeded = True
        else:
            self._ema = 0.35 * prob + 0.65 * self._ema

        if self._is_speaking:
            if self._ema < self.detector.threshold_off:
                self._silence_run += 1
                if self._silence_run >= self._min_silence_frames:
                    self._is_speaking = False
                    self._silence_run = 0
                    self._speaking_run = 0
            else:
                self._silence_run = 0
                self.speech_frames += 1
        else:
            if self._ema >= self.detector.threshold_on:
                self._speaking_run += 1
                if self._speaking_run >= self._min_speech_frames:
                    self._is_speaking = True
                    self._speaking_run = 0
                    self._silence_run = 0
                    self.speech_frames += self._min_speech_frames
            else:
                self._speaking_run = 0

    @property
    def speech_seconds(self) -> float:
        return self.speech_frames * FRAME_SAMPLES / SAMPLE_RATE


_detector_instance: Optional[SpeechPresenceDetector] = None
_detector_lock = threading.Lock()


def get_speech_detector() -> SpeechPresenceDetector:
    """Process-wide singleton; the ONNX graph is loaded exactly once."""
    global _detector_instance
    if _detector_instance is None:
        with _detector_lock:
            if _detector_instance is None:
                _detector_instance = SpeechPresenceDetector()
    return _detector_instance
