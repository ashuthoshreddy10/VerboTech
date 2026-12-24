"""End-to-end WebSocket streaming test.

Replays a real speech recording through the exact path the browser uses -
48 kHz capture, linear resampling to 16 kHz, float32 little-endian binary
frames - and asserts that the server reports live speech and returns a scored
session. This is the regression test for the "voice is not detected" failure.

Run against a server started with:

    uvicorn main:app --host 127.0.0.1 --port 8123

    python -m tests.test_stream_e2e            # or: pytest tests/test_stream_e2e.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

WS_BASE = os.getenv("VERBOTECH_WS_BASE", "ws://127.0.0.1:8123")

# The stream now requires a Firebase ID token. Rather than creating throwaway
# Firebase accounts on every test run, the server exposes a bypass token that
# only works when AUTH_DEV_BYPASS_TOKEN is explicitly set in its environment -
# start the server under test with the same value:
#
#   ENVIRONMENT=test AUTH_DEV_BYPASS_TOKEN=local-e2e uvicorn main:app --port 8123
#   AUTH_DEV_BYPASS_TOKEN=local-e2e python -m tests.test_stream_e2e
#
# It must never be set in a real deployment; see docs/security.md.
AUTH_TOKEN = os.getenv("AUTH_DEV_BYPASS_TOKEN", "local-e2e")

# Matches the browser: 512-sample frames at 16 kHz, two per message.
CHUNK_SAMPLES = 1024
BROWSER_RATE = 48000

# Each message carries 64 ms of audio. A real microphone delivers it in real
# time; blasting the whole session in a few milliseconds instead would collapse
# every live_vad update into the server's 150 ms throttle window and make the
# live-detection assertions meaningless. PLAYBACK_SPEED keeps the test quick
# while still producing a realistic number of updates.
CHUNK_SECONDS = CHUNK_SAMPLES / 16000
PLAYBACK_SPEED = float(os.getenv("E2E_PLAYBACK_SPEED", "4"))


def _browser_resample(block: np.ndarray, source_rate: int) -> np.ndarray:
    """Mirror of the client-side linear resampler in pcmResampler.js."""
    out_len = int(round(block.size * 16000 / source_rate))
    src_idx = np.linspace(0.0, block.size - 1, num=out_len)
    return np.interp(src_idx, np.arange(block.size), block).astype(np.float32)


def _load_speech(seconds: float) -> np.ndarray:
    """Real speech at 48 kHz, as the microphone would deliver it."""
    import librosa

    y, _ = librosa.load(librosa.ex("libri1"), sr=BROWSER_RATE)
    return y[: int(BROWSER_RATE * seconds)].astype(np.float32)


def _accept_consent() -> None:
    """A server with REQUIRE_CONSENT on refuses to stream until this is done."""
    import requests

    base = WS_BASE.replace("ws", "http", 1)
    headers = {"Authorization": f"Bearer {AUTH_TOKEN}"}
    status = requests.get(f"{base}/api/account/consent", headers=headers, timeout=10).json()
    if not status["accepted"]:
        body = {"version": status["current_version"], "is_adult": True}
        requests.post(
            f"{base}/api/account/consent", headers=headers, json=body, timeout=10
        ).raise_for_status()


async def _stream(pcm_48k: np.ndarray, label: str) -> dict:
    import websockets

    url = f"{WS_BASE}/ws/stream/pytest-{label}"
    live_updates = []
    final_result = None
    _accept_consent()

    async with websockets.connect(url, max_size=None) as ws:
        await ws.send(
            json.dumps(
                {
                    "type": "hello",
                    "id_token": AUTH_TOKEN,
                    "sample_rate": 16000,
                    "format": "f32",
                    "channels": 1,
                }
            )
        )

        async def reader():
            nonlocal final_result
            async for raw in ws:
                if not isinstance(raw, str):
                    continue
                msg = json.loads(raw)
                if msg.get("type") == "live_vad":
                    live_updates.append(msg)
                elif msg.get("type") not in ("ready", "hello_ack", "heartbeat", "analysis_started"):
                    final_result = msg
                    return

        reader_task = asyncio.create_task(reader())

        # Feed 128-sample render quanta, resample, and send 1024-sample chunks.
        pending = np.zeros(0, dtype=np.float32)
        for offset in range(0, pcm_48k.size, 128):
            resampled = _browser_resample(pcm_48k[offset : offset + 128], BROWSER_RATE)
            pending = np.concatenate([pending, resampled])
            while pending.size >= CHUNK_SAMPLES:
                await ws.send(pending[:CHUNK_SAMPLES].astype("<f4").tobytes())
                pending = pending[CHUNK_SAMPLES:]
                await asyncio.sleep(CHUNK_SECONDS / PLAYBACK_SPEED)

        await ws.send(
            json.dumps({"action": "finish", "user_id": f"pytest-{label}", "mode": "voice"})
        )
        await asyncio.wait_for(reader_task, timeout=60)

    return {"live": live_updates, "final": final_result}


def test_speech_is_detected_and_scored():
    out = asyncio.run(_stream(_load_speech(8.0), "speech"))

    speaking = [u for u in out["live"] if u["speech_present"]]
    assert len(out["live"]) > 5, f"expected a stream of live_vad updates, got {len(out['live'])}"
    assert speaking, "real speech produced no speech_present=True update"
    assert max(u["peak_prob"] for u in out["live"]) > 0.9
    # The live speech counter must advance, not just flip a boolean.
    assert max(u["speech_seconds"] for u in out["live"]) > 3.0

    final = out["final"]
    assert final is not None, "no final analysis returned"
    assert final["valid"] is True, final
    assert final["communication_score"] is not None
    assert final["metrics"]["speech"]["speech_duration_sec"] > 5.0
    print("speech  ->", final["status"], final["communication_score"])


def test_silence_is_rejected():
    silence = np.zeros(BROWSER_RATE * 8, dtype=np.float32)
    out = asyncio.run(_stream(silence, "silence"))

    assert not any(u["speech_present"] for u in out["live"])
    final = out["final"]
    assert final["valid"] is False
    assert final["communication_score"] is None
    assert final["status"] == "insufficient_speech"
    print("silence ->", final["status"], final["communication_score"])


if __name__ == "__main__":
    test_speech_is_detected_and_scored()
    test_silence_is_rejected()
    print("\nAll streaming end-to-end checks passed.")
