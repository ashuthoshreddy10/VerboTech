import os
import json
import asyncio
import logging
import numpy as np
from typing import Optional
from ml.asr.base import ASRProvider, NormalizedTranscript, SegmentTimestamp, WordTimestamp

logger = logging.getLogger("nvidia_nim_asr")

class NvidiaNimASRProvider(ASRProvider):
    def __init__(
        self,
        url: Optional[str] = None,
        model: Optional[str] = None,
        client_secret: Optional[str] = None,
        chunk_ms: Optional[int] = None,
        open_timeout: float = 2.0
    ):
        self.url = url or os.getenv(
            "NVIDIA_NIM_ASR_URL", 
            "ws://localhost:9000/v1/realtime?intent=transcription"
        )
        self.model = model or os.getenv("NVIDIA_NIM_MODEL", "parakeet-1.1b-ctc")
        self.client_secret = client_secret or os.getenv("NVIDIA_NIM_CLIENT_SECRET", "")
        self.chunk_ms = chunk_ms or int(os.getenv("NVIDIA_NIM_CHUNK_MS", "160"))
        self.open_timeout = open_timeout

    def convert_float32_to_pcm16(self, audio_bytes: bytes) -> bytes:
        """
        Converts raw Float32 PCM audio bytes (-1.0 to 1.0) into signed PCM16 (16-bit) bytes.
        """
        try:
            # Interpret bytes as Float32 array
            float_arr = np.frombuffer(audio_bytes, dtype=np.float32)
            if len(float_arr) == 0:
                return b""
            # Clip values to range [-1.0, 1.0] and scale to int16 range [-32768, 32767]
            clipped = np.clip(float_arr, -1.0, 1.0)
            pcm16_arr = (clipped * 32767.0).astype(np.int16)
            return pcm16_arr.tobytes()
        except Exception as e:
            logger.warning(f"PCM float32 to pcm16 conversion fallback: {e}")
            return audio_bytes

    async def transcribe(self, audio_bytes: bytes, sample_rate: int = 16000) -> NormalizedTranscript:
        """
        Transcribe audio using NVIDIA Speech NIM Realtime WebSocket API.
        """
        if not audio_bytes or len(audio_bytes) < 320:
            return NormalizedTranscript(
                text="",
                provider="nvidia_nim",
                model=self.model,
                status="insufficient_audio",
                duration=0.0
            )

        # 1. Convert Float32 PCM to PCM16 if necessary
        # Sample check: if length corresponds to float32 vs int16
        pcm16_data = self.convert_float32_to_pcm16(audio_bytes)
        duration_sec = len(pcm16_data) / (sample_rate * 2) # 2 bytes per 16-bit sample

        headers = {}
        if self.client_secret:
            headers["Authorization"] = f"Bearer {self.client_secret}"

        # 2. Attempt WebSocket Realtime NIM Connection
        try:
            import websockets
            
            connect_kwargs = {
                "open_timeout": self.open_timeout,
                "close_timeout": 2.0
            }
            if headers:
                # Support both websockets >= 14 (additional_headers) and < 14 (extra_headers)
                try:
                    connect_kwargs["additional_headers"] = headers
                except Exception:
                    connect_kwargs["extra_headers"] = headers

            async with websockets.connect(self.url, **connect_kwargs) as ws:
                logger.info(f"[NVIDIA NIM ASR] Connected to {self.url} (Model: {self.model})")
                
                # Configurable chunking (160ms chunks by default)
                # 160ms at 16kHz 16-bit mono = 0.16 * 16000 * 2 = 5120 bytes
                chunk_bytes = int((self.chunk_ms / 1000.0) * sample_rate * 2)
                chunk_bytes = max(320, chunk_bytes)

                # Send audio in chunks
                for offset in range(0, len(pcm16_data), chunk_bytes):
                    chunk = pcm16_data[offset:offset + chunk_bytes]
                    await ws.send(chunk)
                    await asyncio.sleep(0.01) # Yield to event loop

                # Signal end of stream
                await ws.send(json.dumps({"action": "flush"}))

                final_text_parts = []
                segments = []
                words = []

                # Read response frames until connection closes or timeout reached
                try:
                    while True:
                        resp_msg = await asyncio.wait_for(ws.recv(), timeout=4.0)
                        if isinstance(resp_msg, str):
                            data = json.loads(resp_msg)
                            
                            # Standard NIM realtime payload fields
                            text_chunk = data.get("text") or data.get("transcript") or ""
                            is_final = data.get("is_final", False)
                            
                            if text_chunk:
                                final_text_parts.append(text_chunk.strip())

                            # Extract optional segments/words if returned by NIM model (e.g., Parakeet TDT)
                            if "segments" in data and isinstance(data["segments"], list):
                                for seg in data["segments"]:
                                    segments.append(SegmentTimestamp(
                                        text=seg.get("text", ""),
                                        start=float(seg.get("start", 0.0)),
                                        end=float(seg.get("end", 0.0))
                                    ))
                            
                            if "words" in data and isinstance(data["words"], list):
                                for w in data["words"]:
                                    words.append(WordTimestamp(
                                        word=w.get("word", ""),
                                        start=float(w.get("start", 0.0)),
                                        end=float(w.get("end", 0.0)),
                                        confidence=w.get("confidence")
                                    ))

                            if is_final or data.get("status") == "completed":
                                break

                except asyncio.TimeoutError:
                    logger.debug("[NVIDIA NIM ASR] Stream flush completed / timeout reached.")

                full_text = " ".join(final_text_parts).strip()
                
                return NormalizedTranscript(
                    text=full_text,
                    language="en",
                    segments=segments if segments else None,
                    words=words if words else None,
                    provider="nvidia_nim",
                    model=self.model,
                    duration=round(duration_sec, 2),
                    status="success"
                )

        except Exception as e:  # includes ImportError when `websockets` is absent
            logger.warning(f"[NVIDIA NIM ASR] Realtime WS service unavailable/fallback triggered: {e}")
            # Fallback to local structured error response (or offline estimation)
            return NormalizedTranscript(
                text="",
                provider="nvidia_nim",
                model=self.model,
                duration=round(duration_sec, 2),
                status="error",
                error=f"NVIDIA NIM ASR service unavailable at {self.url}: {str(e)}"
            )
