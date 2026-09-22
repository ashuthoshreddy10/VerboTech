"""ASR provider selection.

``ASR_PROVIDER`` picks the primary engine and ``ASR_FALLBACK_PROVIDER`` the one
used when the primary returns nothing usable. The default pairing - remote
NVIDIA NIM with a local Whisper fallback - means a deployment without a GPU box
still produces transcripts instead of silently returning empty text.
"""
from __future__ import annotations

import logging
import os
import re
from typing import List, Optional

from ml.asr.base import ASRProvider, NormalizedTranscript

logger = logging.getLogger(__name__)

# Aliases kept broad so existing .env files keep working.
NVIDIA_ALIASES = {"nvidia", "nvidia_nim", "nim", "parakeet", "riva"}
LOCAL_ALIASES = {"local", "whisper", "faster-whisper", "faster_whisper", "whisperx", "local_whisper"}
DISABLED_ALIASES = {"none", "off", "disabled", "false"}

# Values shipped in .env.example that mean "not configured yet".
_PLACEHOLDER_PATTERN = re.compile(
    r"(<[^>]*>|YOUR_|CHANGE_?ME|EXAMPLE\.COM|localhost|127\.0\.0\.1)", re.IGNORECASE
)


def _is_placeholder_url(url: str) -> bool:
    """Detect an ASR endpoint that was never pointed at a real deployment."""
    if not url or not url.strip():
        return True
    return bool(_PLACEHOLDER_PATTERN.search(url))


def _build(name: str) -> Optional[ASRProvider]:
    """Instantiate one provider by name, or None when unavailable."""
    if name in DISABLED_ALIASES:
        return None

    if name in LOCAL_ALIASES:
        from ml.asr.local_whisper import LocalWhisperASRProvider, is_available

        if not is_available():
            logger.warning(
                "Local Whisper requested but faster-whisper is not installed "
                "(pip install faster-whisper)"
            )
            return None
        return LocalWhisperASRProvider()

    if name in NVIDIA_ALIASES:
        from ml.asr.nvidia_nim import NvidiaNimASRProvider

        url = os.getenv("NVIDIA_NIM_ASR_URL", "")
        if _is_placeholder_url(url):
            # Skipping here avoids burning the connect timeout on every single
            # session just to rediscover that the URL was never filled in.
            logger.warning(
                "NVIDIA NIM ASR is selected but NVIDIA_NIM_ASR_URL is unset or still "
                "a placeholder (%r) - skipping it.",
                url,
            )
            return None
        return NvidiaNimASRProvider()

    logger.warning("Unknown ASR provider %r - ignoring", name)
    return None


class ChainedASRProvider(ASRProvider):
    """Tries each provider in order until one returns a usable transcript."""

    def __init__(self, providers: List[ASRProvider]):
        self.providers = providers

    async def transcribe(
        self, audio_bytes: bytes, sample_rate: int = 16000
    ) -> NormalizedTranscript:
        last: Optional[NormalizedTranscript] = None

        for provider in self.providers:
            name = type(provider).__name__
            try:
                result = await provider.transcribe(audio_bytes, sample_rate=sample_rate)
            except Exception as err:
                logger.warning("%s raised during transcription: %s", name, err)
                continue

            last = result
            if result.status == "success" and result.text.strip():
                return result
            # Genuinely silent audio is a final answer, not a reason to retry
            # on the next engine.
            if result.status == "insufficient_audio":
                return result
            logger.info(
                "%s produced no transcript (status=%s); trying next provider",
                name,
                result.status,
            )

        if last is not None:
            return last
        return NormalizedTranscript(
            text="",
            provider="none",
            status="error",
            error="No ASR provider is configured or available.",
        )


class NullASRProvider(ASRProvider):
    """Used when ASR is switched off; scoring proceeds on acoustics alone."""

    async def transcribe(
        self, audio_bytes: bytes, sample_rate: int = 16000
    ) -> NormalizedTranscript:
        return NormalizedTranscript(
            text="", provider="none", status="disabled", error="ASR is disabled."
        )


_cached_provider: Optional[ASRProvider] = None


def get_asr_provider(refresh: bool = False) -> ASRProvider:
    """Return the configured provider chain (cached after the first call)."""
    global _cached_provider
    if _cached_provider is not None and not refresh:
        return _cached_provider

    primary = os.getenv("ASR_PROVIDER", "nvidia").lower().strip()
    fallback = os.getenv("ASR_FALLBACK_PROVIDER", "local").lower().strip()

    if primary in DISABLED_ALIASES:
        logger.info("ASR is disabled via ASR_PROVIDER=%s", primary)
        _cached_provider = NullASRProvider()
        return _cached_provider

    chain: List[ASRProvider] = []
    for name in (primary, fallback):
        if not name or name in DISABLED_ALIASES:
            continue
        provider = _build(name)
        if provider is not None and not any(
            type(p) is type(provider) for p in chain
        ):
            chain.append(provider)

    if not chain:
        logger.error(
            "No ASR provider could be constructed (ASR_PROVIDER=%r, "
            "ASR_FALLBACK_PROVIDER=%r). Sessions will be scored without a transcript.",
            primary,
            fallback,
        )
        _cached_provider = NullASRProvider()
        return _cached_provider

    logger.info(
        "ASR chain: %s", " -> ".join(type(p).__name__ for p in chain)
    )
    _cached_provider = chain[0] if len(chain) == 1 else ChainedASRProvider(chain)
    return _cached_provider


def warmup_asr() -> None:
    """Preload local models so the first session does not pay for it."""
    provider = get_asr_provider()
    targets = getattr(provider, "providers", [provider])
    for target in targets:
        warm = getattr(target, "warmup", None)
        if callable(warm):
            warm()
