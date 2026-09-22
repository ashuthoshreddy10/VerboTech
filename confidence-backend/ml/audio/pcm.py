"""PCM decoding, downmixing and resampling helpers.

The browser is asked to deliver mono float32 at 16 kHz, but a client on an
older browser (or a third-party integration) may legitimately send int16 or a
different sample rate. Every path into the VAD/ASR stack funnels through these
helpers so the models always receive the mono float32 16 kHz signal they were
trained on.
"""
from __future__ import annotations

import logging
from typing import Literal

import numpy as np

logger = logging.getLogger(__name__)

TARGET_SAMPLE_RATE = 16000

PcmFormat = Literal["f32", "s16"]

_INT16_SCALE = 32768.0


def decode_pcm(raw: bytes, fmt: PcmFormat = "f32") -> np.ndarray:
    """Decode interleaved PCM bytes into a float32 array in ``[-1.0, 1.0]``.

    Trailing bytes that do not form a whole sample are dropped rather than
    raising, because a WebSocket frame can be truncated at a sample boundary
    when a client disconnects mid-send.
    """
    if not raw:
        return np.zeros(0, dtype=np.float32)

    if fmt == "s16":
        usable = len(raw) - (len(raw) % 2)
        if usable != len(raw):
            logger.debug("Dropping %d dangling byte(s) from int16 frame", len(raw) - usable)
        if usable == 0:
            return np.zeros(0, dtype=np.float32)
        ints = np.frombuffer(raw[:usable], dtype="<i2")
        return (ints.astype(np.float32) / _INT16_SCALE).astype(np.float32)

    usable = len(raw) - (len(raw) % 4)
    if usable != len(raw):
        logger.debug("Dropping %d dangling byte(s) from float32 frame", len(raw) - usable)
    if usable == 0:
        return np.zeros(0, dtype=np.float32)

    samples = np.frombuffer(raw[:usable], dtype="<f4").astype(np.float32, copy=True)
    # Guard against NaN/Inf reaching ONNX, which would poison the recurrent state.
    np.nan_to_num(samples, copy=False, nan=0.0, posinf=1.0, neginf=-1.0)
    return np.clip(samples, -1.0, 1.0, out=samples)


def downmix_to_mono(samples: np.ndarray, channels: int) -> np.ndarray:
    """Average interleaved channels down to mono."""
    if channels <= 1 or samples.size == 0:
        return samples
    usable = samples.size - (samples.size % channels)
    if usable == 0:
        return np.zeros(0, dtype=np.float32)
    return samples[:usable].reshape(-1, channels).mean(axis=1).astype(np.float32)


def resample_to_16k(samples: np.ndarray, source_rate: int) -> np.ndarray:
    """Linearly resample a mono float32 signal to 16 kHz.

    Linear interpolation is used rather than a windowed-sinc filter because this
    runs per WebSocket frame on the request path; for speech energy and Silero
    VAD the aliasing it introduces is inaudible to the model, and the offline
    scoring path re-reads the already-16 kHz session buffer.
    """
    if source_rate == TARGET_SAMPLE_RATE or samples.size == 0:
        return samples.astype(np.float32, copy=False)
    if source_rate <= 0:
        raise ValueError(f"Invalid source sample rate: {source_rate}")

    ratio = TARGET_SAMPLE_RATE / float(source_rate)
    out_len = int(round(samples.size * ratio))
    if out_len <= 0:
        return np.zeros(0, dtype=np.float32)

    src_idx = np.linspace(0.0, samples.size - 1, num=out_len, dtype=np.float64)
    resampled = np.interp(src_idx, np.arange(samples.size, dtype=np.float64), samples)
    return resampled.astype(np.float32)


def rms_dbfs(samples: np.ndarray) -> float:
    """Root-mean-square level of a float32 frame expressed in dBFS."""
    if samples.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    if rms <= 1e-9:
        return -120.0
    return float(20.0 * np.log10(rms))
