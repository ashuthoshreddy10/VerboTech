import unittest
import asyncio
from unittest.mock import patch
import numpy as np
import os
import sys

# Ensure backend path is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from ml.asr.base import NormalizedTranscript, SegmentTimestamp, WordTimestamp, ASRProvider
from ml.asr.nvidia_nim import NvidiaNimASRProvider
from ml.asr.factory import ChainedASRProvider, NullASRProvider, get_asr_provider

class TestNvidiaNimASR(unittest.TestCase):

    def test_normalized_transcript_schema(self):
        """Verify provider-independent schema and optional timestamp fields"""
        transcript = NormalizedTranscript(
            text="I built a machine learning model",
            language="en",
            segments=[
                SegmentTimestamp(text="I built a machine learning model", start=0.0, end=2.5)
            ],
            words=[
                WordTimestamp(word="I", start=0.0, end=0.3, confidence=0.98),
                WordTimestamp(word="built", start=0.3, end=0.6, confidence=0.95)
            ],
            provider="nvidia_nim",
            model="parakeet-1.1b-ctc",
            duration=2.5,
            status="success"
        )
        self.assertEqual(transcript.text, "I built a machine learning model")
        self.assertEqual(transcript.provider, "nvidia_nim")
        self.assertEqual(len(transcript.words), 2)
        self.assertEqual(transcript.words[0].word, "I")
        self.assertEqual(transcript.words[0].confidence, 0.98)

    def test_float32_to_pcm16_conversion(self):
        """Test Float32 PCM to PCM16 conversion and chunk size math"""
        provider = NvidiaNimASRProvider(chunk_ms=160)
        
        # Create 1 second of 16kHz sine wave Float32 PCM (-1.0 to 1.0)
        sample_rate = 16000
        t = np.linspace(0, 1.0, sample_rate, dtype=np.float32)
        float32_signal = np.sin(2 * np.pi * 440 * t).astype(np.float32)
        float32_bytes = float32_signal.tobytes()

        pcm16_bytes = provider.convert_float32_to_pcm16(float32_bytes)
        
        # PCM16 is 2 bytes per sample -> 16000 samples = 32000 bytes
        self.assertEqual(len(pcm16_bytes), 32000)
        
        # 160ms chunk size math: 0.160 * 16000 * 2 = 5120 bytes
        chunk_bytes = int((provider.chunk_ms / 1000.0) * sample_rate * 2)
        self.assertEqual(chunk_bytes, 5120)

    def test_factory_uses_nim_when_url_is_configured(self):
        """A real NIM endpoint is used as the primary engine."""
        with patch.dict(
            os.environ,
            {
                "ASR_PROVIDER": "nvidia",
                "ASR_FALLBACK_PROVIDER": "none",
                "NVIDIA_NIM_ASR_URL": "ws://asr.internal:9000/v1/realtime?intent=transcription",
            },
        ):
            provider = get_asr_provider(refresh=True)
        self.assertIsInstance(provider, NvidiaNimASRProvider)

    def test_factory_skips_placeholder_nim_url(self):
        """An unconfigured NIM URL must fall back instead of timing out per session.

        This is the regression guard for a deployment shipping with the
        .env.example placeholder still in place: the old factory returned the
        NIM provider regardless, so every session waited for a connection to a
        host that does not exist and then returned an empty transcript.
        """
        from ml.asr.local_whisper import LocalWhisperASRProvider, is_available

        if not is_available():
            self.skipTest("faster-whisper is not installed")

        for placeholder in ("", "ws://YOUR_CLOUD_GPU_IP:9000/v1/realtime", "ws://<nim-host>:9000"):
            with self.subTest(url=placeholder):
                with patch.dict(
                    os.environ,
                    {
                        "ASR_PROVIDER": "nvidia",
                        "ASR_FALLBACK_PROVIDER": "local",
                        "NVIDIA_NIM_ASR_URL": placeholder,
                    },
                ):
                    provider = get_asr_provider(refresh=True)
                self.assertIsInstance(provider, LocalWhisperASRProvider)

    def test_factory_honours_explicit_local_provider(self):
        """ASR_PROVIDER=local selects the offline engine."""
        from ml.asr.local_whisper import LocalWhisperASRProvider, is_available

        if not is_available():
            self.skipTest("faster-whisper is not installed")

        with patch.dict(
            os.environ, {"ASR_PROVIDER": "local", "ASR_FALLBACK_PROVIDER": "none"}
        ):
            provider = get_asr_provider(refresh=True)
        self.assertIsInstance(provider, LocalWhisperASRProvider)

    def test_factory_chains_primary_and_fallback(self):
        """Both engines are kept, in order, when both are usable."""
        from ml.asr.local_whisper import is_available

        if not is_available():
            self.skipTest("faster-whisper is not installed")

        with patch.dict(
            os.environ,
            {
                "ASR_PROVIDER": "nvidia",
                "ASR_FALLBACK_PROVIDER": "local",
                "NVIDIA_NIM_ASR_URL": "ws://asr.internal:9000/v1/realtime",
            },
        ):
            provider = get_asr_provider(refresh=True)
        self.assertIsInstance(provider, ChainedASRProvider)
        self.assertEqual(
            [type(p).__name__ for p in provider.providers],
            ["NvidiaNimASRProvider", "LocalWhisperASRProvider"],
        )

    def test_factory_can_disable_asr(self):
        """ASR_PROVIDER=none yields a provider that never transcribes."""
        with patch.dict(os.environ, {"ASR_PROVIDER": "none"}):
            provider = get_asr_provider(refresh=True)
        self.assertIsInstance(provider, NullASRProvider)

    def test_chain_falls_through_to_second_provider(self):
        """A primary that returns no text hands off to the fallback."""

        class _Empty(ASRProvider):
            async def transcribe(self, audio_bytes, sample_rate=16000):
                return NormalizedTranscript(text="", status="error", provider="primary")

        class _Works(ASRProvider):
            async def transcribe(self, audio_bytes, sample_rate=16000):
                return NormalizedTranscript(
                    text="hello there", status="success", provider="fallback"
                )

        chain = ChainedASRProvider([_Empty(), _Works()])
        result = asyncio.run(chain.transcribe(bytes(4000)))
        self.assertEqual(result.text, "hello there")
        self.assertEqual(result.provider, "fallback")

    def test_nim_unavailable_graceful_fallback(self):
        """Test controlled error response when remote NIM endpoint is unreachable"""
        # Point provider to invalid endpoint URL with short timeout for fast unit testing
        provider = NvidiaNimASRProvider(
            url="ws://127.0.0.1:59999/v1/realtime?intent=transcription",
            open_timeout=0.2
        )
        
        # Generate dummy 500ms audio bytes
        dummy_audio = np.zeros(8000, dtype=np.float32).tobytes()

        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(provider.transcribe(dummy_audio, sample_rate=16000))
        finally:
            loop.close()

        self.assertIsInstance(result, NormalizedTranscript)
        self.assertEqual(result.status, "error")
        self.assertIn("NVIDIA NIM ASR service unavailable", result.error)
        self.assertEqual(result.provider, "nvidia_nim")

    def test_multimodal_worker_task_integration(self):
        """Test process_multimodal_session task execution with ASR payload structure"""
        from workers.tasks import process_multimodal_session
        
        # Generate 500ms float32 audio signal hex
        audio_arr = np.sin(np.linspace(0, 1.0, 8000, dtype=np.float32)).astype(np.float32)
        audio_hex = audio_arr.tobytes().hex()
        
        result = process_multimodal_session(
            audio_hex=audio_hex,
            tensors_json="[]",
            user_id="test_user",
            is_onboarding=False
        )

        self.assertEqual(result["status"], "insufficient_speech")
        self.assertIn("confidence_score", result)
        self.assertIn("delta_score", result)
        self.assertIn("transcript", result)
        self.assertIsInstance(result["transcript"], dict)

if __name__ == "__main__":
    unittest.main()
