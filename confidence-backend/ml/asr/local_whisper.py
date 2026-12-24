"""Local Whisper ASR provider (faster-whisper / CTranslate2).

Runs entirely in-process on CPU, so transcription keeps working when the
NVIDIA NIM endpoint is unreachable - which is the normal state for any
deployment that does not have a GPU box running the Parakeet container.

The model is a process-wide singleton: loading it costs seconds and a few
hundred MB, so it must not happen per request. Inference itself is blocking
and CPU-bound, so callers reach it through ``asyncio.to_thread``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
from typing import Any, Dict, List, Optional

import numpy as np

from ml.asr.base import ASRProvider, NormalizedTranscript, SegmentTimestamp, WordTimestamp

logger = logging.getLogger(__name__)

# base.en is the accuracy/latency sweet spot on CPU: roughly 7x faster than
# real time with int8 quantisation, and good enough for word counts and
# filler-word analysis. Override with WHISPER_MODEL (tiny.en, small.en, ...).
DEFAULT_MODEL = "base.en"

# The ".en" models only know English. The multilingual one is loaded the first
# time somebody speaks another language, so it costs nothing until then.
DEFAULT_MULTILINGUAL_MODEL = "small"

_models: Dict[tuple, Any] = {}
_model_lock = threading.Lock()


def _resolve_device(requested: str) -> tuple[str, str]:
    """Pick the execution device and matching compute type.

    ``auto`` prefers CUDA when a working GPU build is present and silently
    degrades to int8 on CPU otherwise, so the same image runs in both places.
    """
    compute = os.getenv("WHISPER_COMPUTE_TYPE", "").strip()

    if requested in ("cuda", "gpu"):
        return "cuda", compute or "float16"
    if requested == "cpu":
        return "cpu", compute or "int8"

    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", compute or "float16"
    except Exception:
        logger.debug("CUDA probe failed; using CPU", exc_info=True)
    return "cpu", compute or "int8"


def _workers() -> int:
    """How many recordings are transcribed at once. With one, people who finish
    together queue behind each other while most of the processor sits idle."""
    chosen = int(os.getenv("WHISPER_NUM_WORKERS", "0") or 0)
    return chosen if chosen > 0 else max(1, min(3, (os.cpu_count() or 1) // 4))


def get_whisper_model(name: Optional[str] = None):
    """Load (once) and return the shared WhisperModel instance."""
    model_name = name or os.getenv("WHISPER_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    device, compute_type = _resolve_device(
        os.getenv("WHISPER_DEVICE", "auto").strip().lower()
    )
    key = (model_name, device, compute_type)

    if key in _models:
        return _models[key]

    with _model_lock:
        if key in _models:
            return _models[key]

        from faster_whisper import WhisperModel  # imported lazily: optional dep

        download_root = os.getenv("WHISPER_DOWNLOAD_ROOT") or None
        logger.info(
            "Loading Whisper model '%s' (device=%s, compute=%s)",
            model_name,
            device,
            compute_type,
        )
        try:
            model = WhisperModel(
                model_name,
                device=device,
                compute_type=compute_type,
                download_root=download_root,
                cpu_threads=int(os.getenv("WHISPER_CPU_THREADS", "0")) or 0,
                num_workers=_workers(),
            )
        except Exception:
            if device == "cpu":
                raise
            # A CUDA build can be present but unusable (driver mismatch, no
            # free memory). Falling back beats failing the whole session.
            logger.warning(
                "Whisper failed to initialise on %s; retrying on CPU", device, exc_info=True
            )
            device, compute_type = "cpu", "int8"
            model = WhisperModel(
                model_name,
                device=device,
                compute_type=compute_type,
                download_root=download_root,
                num_workers=_workers(),
            )

        # Under the key that was asked for, even after falling back to the CPU,
        # so a broken GPU is not retried on every request.
        _models[key] = model
        logger.info("Whisper model ready (%s on %s)", model_name, device)
        return model


def is_available() -> bool:
    """True when faster-whisper is importable, without loading the model."""
    try:
        import faster_whisper  # noqa: F401

        return True
    except ImportError:
        return False


class LocalWhisperASRProvider(ASRProvider):
    """Offline speech recognition over raw float32 PCM."""

    provider_name = "local_whisper"

    def __init__(
        self,
        model: Optional[str] = None,
        beam_size: Optional[int] = None,
        language: Optional[str] = None,
    ):
        self.model_name = model or os.getenv("WHISPER_MODEL", DEFAULT_MODEL)
        self.beam_size = beam_size or int(os.getenv("WHISPER_BEAM_SIZE", "1"))
        self.language = language or os.getenv("WHISPER_LANGUAGE", "en")
        self.with_words = os.getenv("WHISPER_WORD_TIMESTAMPS", "true").lower() == "true"

    def warmup(self) -> bool:
        """Load the model ahead of the first real request."""
        try:
            get_whisper_model(self.model_name)
            return True
        except Exception:
            logger.exception("Whisper warmup failed")
            return False

    def _transcribe_sync(self, audio: np.ndarray) -> NormalizedTranscript:
        model = get_whisper_model(self.model_name)
        duration = float(audio.size) / 16000.0

        segments_iter, info = model.transcribe(
            audio,
            language=self.language or None,
            beam_size=self.beam_size,
            word_timestamps=self.with_words,
            # Whisper invents text on silence; its own VAD plus the
            # no-speech/logprob gates below keep hallucinations out. The
            # session is separately gated on Silero VAD in workers/tasks.py.
            vad_filter=True,
            condition_on_previous_text=False,
            no_speech_threshold=float(os.getenv("WHISPER_NO_SPEECH_THRESHOLD", "0.6")),
            log_prob_threshold=float(os.getenv("WHISPER_LOGPROB_THRESHOLD", "-1.0")),
        )

        parts: List[str] = []
        segments: List[SegmentTimestamp] = []
        words: List[WordTimestamp] = []

        for seg in segments_iter:  # generator: work happens during iteration
            text = (seg.text or "").strip()
            if not text:
                continue
            parts.append(text)

            seg_words = None
            if self.with_words and getattr(seg, "words", None):
                seg_words = [
                    WordTimestamp(
                        word=(w.word or "").strip(),
                        start=float(w.start or 0.0),
                        end=float(w.end or 0.0),
                        confidence=(
                            float(w.probability) if w.probability is not None else None
                        ),
                    )
                    for w in seg.words
                    if (w.word or "").strip()
                ]
                words.extend(seg_words)

            segments.append(
                SegmentTimestamp(
                    text=text,
                    start=float(seg.start or 0.0),
                    end=float(seg.end or 0.0),
                    words=seg_words,
                )
            )

        full_text = " ".join(parts).strip()
        detected = getattr(info, "language", None) or self.language

        return NormalizedTranscript(
            text=full_text,
            language=detected,
            segments=segments or None,
            words=words or None,
            provider=self.provider_name,
            model=self.model_name,
            duration=round(duration, 2),
            status="success",
        )

    async def transcribe(
        self, audio_bytes: bytes, sample_rate: int = 16000
    ) -> NormalizedTranscript:
        """Transcribe float32 little-endian PCM at 16 kHz."""
        if not audio_bytes or len(audio_bytes) < 320:
            return NormalizedTranscript(
                text="",
                provider=self.provider_name,
                model=self.model_name,
                status="insufficient_audio",
                duration=0.0,
            )

        usable = len(audio_bytes) - (len(audio_bytes) % 4)
        audio = np.frombuffer(audio_bytes[:usable], dtype="<f4").astype(np.float32)
        np.nan_to_num(audio, copy=False, nan=0.0, posinf=1.0, neginf=-1.0)

        if sample_rate != 16000:
            from ml.audio.pcm import resample_to_16k

            audio = resample_to_16k(audio, sample_rate)

        if audio.size == 0:
            return NormalizedTranscript(
                text="",
                provider=self.provider_name,
                model=self.model_name,
                status="insufficient_audio",
                duration=0.0,
            )

        try:
            # Blocking, CPU-bound: never run it on the caller's event loop.
            return await asyncio.to_thread(self._transcribe_sync, audio)
        except ImportError as err:
            logger.warning("faster-whisper is not installed: %s", err)
            return NormalizedTranscript(
                text="",
                provider=self.provider_name,
                model=self.model_name,
                duration=round(audio.size / 16000.0, 2),
                status="error",
                error="faster-whisper is not installed (pip install faster-whisper)",
            )
        except Exception as err:
            logger.exception("Local Whisper transcription failed")
            return NormalizedTranscript(
                text="",
                provider=self.provider_name,
                model=self.model_name,
                duration=round(audio.size / 16000.0, 2),
                status="error",
                error=str(err),
            )


def multilingual_provider(language: str) -> LocalWhisperASRProvider:
    return LocalWhisperASRProvider(
        model=os.getenv("WHISPER_MULTILINGUAL_MODEL", DEFAULT_MULTILINGUAL_MODEL), language=language
    )
