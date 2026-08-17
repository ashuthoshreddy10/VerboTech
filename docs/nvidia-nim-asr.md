# VerboTech — NVIDIA Speech NIM Realtime ASR Integration

This document outlines the architecture, deployment instructions, environment configuration, and verification process for integrating **NVIDIA Speech NIM Realtime ASR** into VerboTech.

---

## 1. Architecture Overview

```text
                           BROWSER CLIENT
                                │
                                │ Float32 PCM (~250 ms chunks)
                                ▼
                       FastAPI WebSocket Gateway
                                │
                 ┌──────────────┴──────────────┐
                 │                             │
                 ▼                             ▼
            ASR Adapter                 Existing Audio Pipeline
                 │                             │
                 ▼                             ├── VAD (Silero)
       NVIDIA NIM Realtime (:9000)             ├── RNNoise (Denoise)
     /v1/realtime?intent=transcription        └── HuBERT Embeddings
                 │
       ┌─────────┴────────┐
       │                  │
  Partial Transcript  Final Transcript
       │                  │
       ▼                  ▼
  Live UI            Session Analysis Layer
                          │
                 ┌────────┼────────┐
                 ▼        ▼        ▼
              HuBERT    Vision   Semantic (NVIDIA ASR Signal)
                 │        │        │
                 └────────┼────────┘
                          ▼
                   Multimodal Fusion
                          │
                          ▼
                   Feedback & Scoring
```

### Key Integration Characteristics
- **Network Boundaries**: VerboTech FastAPI backend establishes an authenticated server-side WebSocket connection to the remote Cloud GPU VM running the NVIDIA NIM Speech container.
- **Audio Processing**: Converts browser Float32 PCM audio to signed `int16` PCM16 data, buffered at a configurable 160 ms target (`NVIDIA_NIM_CHUNK_MS=160`).
- **Signal Role**: NVIDIA ASR provides the transcription signal used by the semantic analysis layer while leaving acoustic (VAD/RNNoise/HuBERT) and visual (MediaPipe/TCN) feature extraction 100% unchanged.

---

## 2. Cloud GPU Deployment (NVIDIA NIM Container)

NVIDIA Speech NIM runs exclusively on a remote Cloud GPU VM (e.g. AWS EC2, GCP, Azure, or private GPU host). No CUDA or NIM dependencies are required on developer laptops.

### Container Launch Command
On the Cloud GPU VM host:

```bash
export NGC_API_KEY="your-ngc-api-key"

docker run -d --gpus all \
  -e NGC_API_KEY=$NGC_API_KEY \
  -p 9000:9000 \
  -p 50051:50051 \
  --name nvidia-parakeet-nim \
  nvcr.io/nim/nvidia/parakeet-1-1b-ctc-en-us:latest
```

---

## 3. Environment Variables Configuration

Backend `.env` file configuration in `confidence-backend/`:

```env
# ASR Provider (nvidia)
ASR_PROVIDER=nvidia

# Remote NVIDIA Speech NIM Realtime WebSocket endpoint (Port 9000)
NVIDIA_NIM_ASR_URL=ws://<cloud-gpu-ip>:9000/v1/realtime?intent=transcription

# Application-level model identifier
NVIDIA_NIM_MODEL=parakeet-1.1b-ctc

# Configurable ASR buffering target in milliseconds (Default: 160ms for low-latency profile)
NVIDIA_NIM_CHUNK_MS=160

# Optional runtime client secret / session token if authentication is enabled
NVIDIA_NIM_CLIENT_SECRET=
```

---

## 4. Normalized Transcript Schema

The ASR adapter converts raw NIM WebSocket responses into a provider-independent schema with optional timestamps:

```python
class WordTimestamp(BaseModel):
    word: str
    start: float
    end: float
    confidence: Optional[float] = None

class SegmentTimestamp(BaseModel):
    text: str
    start: float
    end: float
    words: Optional[List[WordTimestamp]] = None

class NormalizedTranscript(BaseModel):
    text: str
    language: Optional[str] = "en"
    segments: Optional[List[SegmentTimestamp]] = None
    words: Optional[List[WordTimestamp]] = None
    provider: str = "nvidia_nim"
    model: str = "parakeet-1.1b-ctc"
    duration: float = 0.0
    status: str = "success"
    error: Optional[str] = None
```

---

## 5. Verification & Unit Testing

Run backend test suite to verify PCM16 conversion, configurable chunking, normalized schema parsing, and controlled error handling when NIM is offline:

```powershell
cd confidence-backend
..\.venv\Scripts\python.exe -m unittest discover -s tests
```
