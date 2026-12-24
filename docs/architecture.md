# Architecture

VerboTech is organized as a modular multimodal inference platform. It separates the concerns of browser-side capture, API gateway responsibilities, background compute, and long-term storage.

## System Architecture Overview

### Core Layers

- **Frontend** — React + Vite app that captures microphone audio and MediaPipe vision tensors in-browser.
- **API Gateway** — FastAPI service handling WebSocket ingestion, REST session management, and request routing.
- **Asynchronous Worker Layer** — Celery workers process heavy inference asynchronously to keep the gateway responsive.
- **ML Inference** — deterministic signal extraction (Silero VAD, prosody, facial blendshapes, lexical analysis) combined by a weighted, renormalising fusion and a learned calibration layer.
- **Storage** — Persistent session data storage and optional artifact blob storage.

```mermaid
flowchart LR
  subgraph Browser
    A[User Speech + Webcam Capture] --> B[React/Vite Client]
  end

  subgraph Gateway
    B --> C[FastAPI REST + WebSocket API]
    C --> D[SQLite / Postgres]
    C --> E[Redis Broker]
  end

  subgraph Worker
    E --> F[Celery Worker]
    F --> G[Weighted fusion + calibration]
    G --> D
  end

  subgraph ML
    F --> H[Silero VAD + ASR]
    F --> I[Prosody / blendshapes / lexical]
    H --> G
    I --> G
    G --> J[Personalization baseline]
  end
```

### Interview intelligence (version 2)

```mermaid
flowchart LR
  S[Stored transcript] --> A[Analysis: reasoning map + claims]
  S --> R[Arena: write, shuffle, judge]
  S --> H[Speaking averages]
  A --> F[Follow-up: memory, then gap, then answer]
  T[Exercise run] --> J[Judge with quotes] --> M[Ladder level]
  J --> P[Readiness profile]
  M --> P
  H --> B[Speaking habits]
  S --> P
```

These run in the API process, on request, because each is a network wait on the
model and not local computing. Recording and scoring stay in the worker. Results
are stored, so opening a report again costs nothing. Schema changes are Alembic
migrations in `migrations/versions/`, applied at startup under a lock. Details:
[interview-intelligence.md](interview-intelligence.md).

### Invited trial and recovery

- **Access.** `auth.py` verifies the token, then `access.py` checks the invitation.
  `routes/pilot.py` holds invitations, feedback and the health page.
- **A dropped connection.** The browser keeps the recording in memory and sends all of
  it again on each new connection. The stream id is stored with the session under a
  unique index, so one recording cannot be scored into two sessions.
- **Queue down.** If Redis does not answer, the API scores in its own process and
  counts rate limits in memory.
- **Retention.** The API erases expired transcripts hourly, with or without Docker.

## Folder Structure Explanation

The current repository is intentionally segmented for maintainability and future production hardening.

- `confidence-speaker/` — frontend application with capture, dashboard, and session history.
- `confidence-backend/` — gateway application with API, WebSocket endpoint, database models, and worker launch points.
- `ml/` — AI architecture documentation and model design reference for the multimodal pipeline.

### Backend Structure

```text
confidence-backend/
  main.py              # FastAPI service definition and REST/WebSocket contract
  workers/
    celery_app.py      # Celery broker/backend configuration
    tasks.py           # Async inference and personalization workflow
  ml/
    vad/               # Silero VAD (ONNX) streaming session
    asr/               # NVIDIA NIM client + local Whisper fallback
    audio/prosody.py   # Pitch, pace, dynamics
    vision/blendshapes.py  # Facial behaviour from MediaPipe blendshapes
    text/lexical.py    # Fillers, hedging, structure
    llm/               # Relevance + critique, follow-up questions
    profile.py         # Assembles the measured findings
    calibration.py     # Learned score calibration
```

### Frontend Structure

```text
confidence-speaker/
  package.json
  vite.config.js
  src/
    App.jsx
    main.jsx
    screens/           # UI routes and core experiences
    utils/             # audio/video capture and analysis helpers
```

## Request Lifecycle Explanation

### 1. Session Initialization

The client begins a session by opening a WebSocket connection to the FastAPI backend at `/ws/stream/{session_id}`.

### 2. Streaming Telemetry

- Audio chunks are streamed as binary messages.
- Vision tensors are streamed as JSON frames.
- The gateway buffers payloads until the client signals completion.

### 3. Task Dispatch

When the session completes, the gateway dispatches a Celery background task (`process_multimodal_session`) with serialized audio and tensor payloads.

### 4. Asynchronous Inference

The worker performs heavy model computation outside the request thread:
- Raw audio is deserialized and standardized.
- Vision tensors are formatted and padded.
- Per-modality scores are combined by a weighted mean, renormalised over
  whichever modalities were measurable.
- A calibration layer adjusts scores with acoustic and visual anchors.
- The result is returned to the gateway or persisted to storage.

### 5. Persistence and Feedback

Final session metadata is persisted through `/api/sessions` and can be retrieved via `/api/sessions/{user_id}`. User feedback is captured with `/api/feedback`.

## Async Worker Architecture Explanation

VerboTech uses Celery paired with Redis for the worker architecture.

### Key design principles

- **Separation of concerns** — the API gateway never blocks on model inference.
- **Resilience** — Redis decouples ingestion from compute and enables retries.
- **Scalability** — workers can scale horizontally for peak sessions.

### Current implementation details

- `workers/celery_app.py` configures Celery with `broker=redis://localhost:6379/0`.
- `workers/tasks.py` implements `process_multimodal_session`, which serializes audio as hex and vision tensors as JSON.
- The worker uses `SessionLocal` to update baselines and compute personalized delta scores after inference.

## Technical Decision Explanations

### Why FastAPI?

FastAPI provides asynchronous request handling, first-class WebSocket support, and industry-leading documentation generation. This enables VerboTech to maintain a responsive gateway while the background inference is offloaded.

### Why Celery + Redis?

Celery is a proven pattern for Python async workloads. Redis is lightweight, easily provisioned, and supports the low-latency queueing demands of real-time session ingestion.

### Why multimodal fusion?

Public speaking performance is inherently multimodal, and combining vocal,
visual and lexical evidence reduces single-modality bias. The fusion is a
weighted mean over independently-measured signals rather than a learned head:
a neural fusion network was scaffolded early on, never trained and never
called, and has been removed. See
[Expression Analysis](expression-analysis.md) for what each modality measures
and the staged plan for a learned model.

### Why SQLite in development but PostgreSQL in production?

SQLite needs no setup, which keeps a first checkout to one command. It cannot
back a deployment though: it serialises writes behind a single lock and lives
on one container's filesystem, so a second API replica would neither see the
same data nor be able to write concurrently.

Both are supported by the same models and the same additive migration path,
and the test suite runs against either — `DATABASE_URL=postgresql+psycopg://...
python -m unittest ...`. Running it on Postgres before deploying is worth the
minute it takes, because SQLite is forgiving in ways Postgres is not: it
accepts a timezone-aware datetime into a naive column and compares mismatched
types, where Postgres rejects or silently shifts them. `tests/test_database.py`
pins the differences that actually caused problems.

## Scaling / System Design Explanation

The architecture is built for progressive scaling.

### Horizontal scaling

- **Frontend** — deploy static assets to a CDN or edge host.
- **Gateway** — scale FastAPI behind a load balancer.
- **Workers** — scale Celery workers independently.
- **Storage** — PostgreSQL. Raw audio is never stored, so there is no artifact storage to run.

### Performance considerations

- Use WebSockets for low-latency telemetry and fewer round trips.
- Buffer audio in memory only long enough to batch inference.
- Apply model quantization or ONNX for production inference.

### Operational design

- Use metrics and tracing for WebSocket session health.
- Add rate limiting on API endpoints.
- Keep data pipelines idempotent and retry-safe.
