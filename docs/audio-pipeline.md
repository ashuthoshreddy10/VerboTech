# Audio Pipeline

How microphone audio travels from the browser to the voice-activity detector,
what the wire format is, and how to diagnose a session where speech is not
being detected.

## The contract

| Property | Value |
|---|---|
| Sample rate | 16 000 Hz |
| Channels | 1 (mono) |
| Encoding | 32-bit IEEE float, little-endian, range `[-1.0, 1.0]` |
| Frame size | 512 samples (32 ms) — Silero VAD v5's window |
| WebSocket message | 1024 samples = 4096 bytes (two frames, 64 ms) |
| Transport | Binary WebSocket frames; `ws.binaryType = "arraybuffer"` |

Control traffic on the same socket is JSON text. Anything else the server sees
is treated as audio.

## Client path

`confidence-speaker/src/utils/useAudioPipeline.js` owns the whole chain and is
the only place that touches the microphone:

```
getUserMedia (hardware rate, mono, browser DSP on)
  └─ AudioContext (native rate — 44 100 or 48 000 Hz)
       └─ MediaStreamAudioSourceNode
            └─ AudioWorkletNode  "pcm-capture-processor"
                 │   downmix → linear resample to 16 kHz → 512-sample framing
                 └─ GainNode (gain = 0) → destination
```

The muted gain node exists so the graph is pulled without echoing the
microphone to the speakers. A `ScriptProcessorNode` in particular produces
nothing at all unless its output is connected.

Two rules matter enough to call out:

**One AudioContext per session.** Building a second context over the same
`MediaStream` is what broke voice detection originally: Chrome delivers audio
reliably to one `MediaStreamAudioSourceNode`, and the second one — the one
feeding the WebSocket — emitted digital silence. Every frame that reached
Silero was zeros, so `speech_present` never became true while the on-screen
level meter, fed by the *first* context, looked perfectly healthy.

**Never pin the AudioContext to 16 kHz.** `new AudioContext({ sampleRate: 16000 })`
looks like a shortcut to the rate the models want, but browser support for a
rate the output device does not offer is inconsistent: the context can stay
suspended, or `createMediaStreamSource` can return silence. Run the context at
the hardware rate and resample in the worklet instead
(`src/utils/audio/pcmResampler.js`, mirrored inside `captureWorklet.js`).

The resampler keeps the fractional read position and the previous block's last
sample across render quanta, so interpolation continues across the 128-sample
boundary rather than restarting and injecting a click every quantum.

## Control messages

Client to server:

```jsonc
// Must be the FIRST message. Carries the Firebase ID token; the server
// refuses everything else until this is verified.
{ "type": "hello", "id_token": "eyJhbGci…", "sample_rate": 16000,
  "format": "f32", "channels": 1 }
{ "type": "tensor", "data": [ /* 52 face-landmark floats */ ] }
{ "type": "ping" }
{ "type": "finish", "is_onboarding": false, "mode": "voice" }
```

Server to client:

```jsonc
{ "type": "ready",     "expected_sample_rate": 16000, "vad_model_loaded": true }
{ "type": "hello_ack", "input_rate": 16000, "resampling": false }
{ "type": "live_vad",  "speech_present": true, "prob": 0.97, "rms_dbfs": -18.4,
  "frames_processed": 2, "samples_received": 128000, "speech_seconds": 7.2 }
{ "type": "heartbeat", "ts": 1757000000.0 }
{ "type": "analysis_started" }
{ "type": "error", "code": "unauthorized", "message": "…" }  // then closes 4401
// then the terminal scoring payload
```

Every non-terminal frame type above is listed in `CONTROL_MESSAGE_TYPES` in
`useAudioPipeline.js`. That list is load-bearing: the client treats any
*unrecognised* frame as the final verdict, so adding a new progress frame here
without adding it there makes the UI render that frame as the result.

`hello` is **required and must come first** - it is the authentication
handshake. A socket that sends audio first, omits `id_token`, or presents an
invalid one is closed with code `4401` before a single sample is processed
(see docs/security.md). Its format fields are still optional: declaring
`sample_rate`/`format`/`channels` makes the server resample and downmix
server-side, so a client that can only produce 48 kHz or int16 still works.

`finish` carries no identity. The uid used for scoring and for the personal
baseline comes from the verified token, never from the payload.

## Server path

`main.py` decodes each binary frame (`ml/audio/pcm.py`), then feeds it to a
per-connection `StreamingVadSession` (`ml/vad/service.py`). That session carries
leftover samples into the next frame, so nothing is dropped at message
boundaries, and applies the same dual-threshold hysteresis as the offline
scorer — the live badge and the final score cannot disagree about whether the
user spoke.

ONNX inference is CPU-bound, so it runs via `asyncio.to_thread`; doing it inline
would stall every other connection on the event loop.

On `finish`, the accumulated buffer is scored by
`workers/tasks.process_multimodal_session`, on a Celery worker when the broker
is reachable and in a thread pool otherwise.

## Tuning detection sensitivity

All of these are environment variables (see `confidence-backend/.env.example`):

| Variable | Default | Effect |
|---|---|---|
| `VAD_THRESHOLD_ON` | `0.45` | Probability at which speech starts. Lower it if quiet speakers are missed. |
| `VAD_THRESHOLD_OFF` | `0.25` | Probability at which speech stops. Must stay below `_ON`. |
| `VAD_MIN_SPEECH_MS` | `200` | Speech must persist this long before the state flips. |
| `VAD_MIN_SILENCE_MS` | `400` | Silence must persist this long before a pause is counted. |
| `MIN_EVIDENCE_SPEECH_SEC` | `1.5` | Total speech required before a session is scored at all. |

A transcript alone never validates a session. ASR models hallucinate text on
silence, so `workers/tasks.py` requires measured speech duration regardless of
what came back from the recogniser.

## Diagnosing "my voice isn't detected"

Work down this list; each step isolates one hop.

1. **Is audio leaving the browser?** In development the Speaking screen prints
   the capture mode, the context sample rate, and a running chunk count. A
   rising `chunks sent` with a flat level meter means the graph is running but
   the device is muted or the wrong input is selected.

2. **Is the socket up?** The badge in the top-right of the recording view shows
   the live connection state. `Offline` or `Connection failed` means nothing is
   being scored, and the screen says so explicitly.

3. **Is the server receiving samples?** Every stream logs a closing line:

   ```
   Stream closed: session=… samples=128000 frames=250 speech=7.2s peak=-12.1dBFS
   ```

   `peak=-120.0dBFS` is digital silence — the problem is upstream of the server.
   A healthy speaking voice lands around −25 to −10 dBFS.

4. **Is the model loaded?** `GET /health` reports
   `"vad_model": "loaded"` or `"fallback_energy_gate"`. The fallback is a crude
   RMS gate and will behave very differently; it means `silero_vad.onnx` could
   not be opened.

5. **Reproduce without a browser.** `tests/test_stream_e2e.py` replays a real
   recording through the same resampling path and asserts both that speech is
   detected live and that silence is rejected. If that passes against your
   server, the backend is fine.

## Transcription

Speech recognition is a chain, configured by two variables:

| Variable | Default | Meaning |
|---|---|---|
| `ASR_PROVIDER` | `nvidia` | Primary engine: `nvidia`, `local`, or `none`. |
| `ASR_FALLBACK_PROVIDER` | `local` | Used when the primary returns no usable transcript. |

`nvidia` targets a Speech NIM container over WebSocket and needs a GPU host
running it. `local` is faster-whisper, which runs in-process on CPU at roughly
7x real time with the default `base.en` model - no external service, no GPU.

The factory skips a NIM endpoint whose URL is empty or still contains a
placeholder (`<nim-host>`, `YOUR_...`) rather than spending the connect timeout
on every session rediscovering that it was never configured. So a checkout with
an untouched `.env` transcribes through local Whisper automatically.

A transcript never validates a session on its own - Whisper and Parakeet both
invent text on silence, so `workers/tasks.py` still requires measured speech
duration from Silero before any score is produced.

Model weights are baked into the backend image at build time
(`WHISPER_MODEL`, cached in `WHISPER_DOWNLOAD_ROOT`), so a container does not
download anything on its first request.
