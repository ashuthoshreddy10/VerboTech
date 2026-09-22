# VerboTech Project History

A single consolidated copy of every Markdown document in this repository, assembled for anyone who wants the complete written history and documentation in one place instead of jumping between files.

**This file is a copy, not the source of truth.** Every document listed below still exists at its own path and is maintained there. This file is produced by concatenating those originals verbatim (with heading levels shifted down so the whole document nests under one title) and should be regenerated the same way rather than hand-edited, or it will drift out of sync with the sources.

_Assembled 2026-09-22 from 17 source files._

## Contents

- [Project README (root)](#project-readme-root) — `README.md`
- [Documentation Hub](#documentation-hub) — `docs/README.md`
- [Architecture](#architecture) — `docs/architecture.md`
- [API Reference](#api-reference) — `docs/api.md`
- [Audio Pipeline](#audio-pipeline) — `docs/audio-pipeline.md`
- [ML Pipeline](#ml-pipeline) — `docs/ml-pipeline.md`
- [Expression Analysis](#expression-analysis) — `docs/expression-analysis.md`
- [NVIDIA NIM ASR](#nvidia-nim-asr) — `docs/nvidia-nim-asr.md`
- [Notifications and Replay](#notifications-and-replay) — `docs/notifications.md`
- [Deployment](#deployment) — `docs/deployment.md`
- [Setup and Onboarding](#setup-and-onboarding) — `docs/setup.md`
- [Environment Variables](#environment-variables) — `docs/environment.md`
- [Security](#security) — `docs/security.md`
- [Roadmap](#roadmap) — `docs/roadmap.md`
- [Contributing](#contributing) — `docs/contributing.md`
- [ML Architecture Blueprint (ml directory)](#ml-architecture-blueprint-ml-directory) — `ml/README.md`
- [Frontend Package README (confidence-speaker directory)](#frontend-package-readme-confidence-speaker-directory) — `confidence-speaker/README.md`

---

## Project README (root)

> Source: `README.md`

### VerboTech

![Python 3.13](https://img.shields.io/badge/python-3.13-blue?logo=python)
![React 19](https://img.shields.io/badge/react-19.2.0-61DAFB?logo=react)
![FastAPI](https://img.shields.io/badge/FastAPI-0.135.1-009688?logo=fastapi)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql)
![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis)
![Firebase Auth](https://img.shields.io/badge/Auth-Firebase-FFCA28?logo=firebase)

> VerboTech is an AI interview-coaching platform: record a spoken answer, get a
> confidence score that actually reflects whether you answered the question,
> and come back tomorrow because the app remembers you did.

#### What it does

Record an answer to an interview question (voice-only or with camera) and get:

- **A communication score** fused from six independently-measured modalities:
  vocal prosody (pitch, pace, dynamics), facial behaviour (video mode only),
  what the words themselves show (fillers, hedging, structure), elaboration,
  and **content relevance** — an LLM judges whether the transcript actually
  answers the question asked, and caps the score when it doesn't. A fluent
  answer to a different question no longer scores well just for being fluent.
  Any modality that can't be measured is dropped and the rest renormalise,
  rather than being scored as a penalising zero.
- **A coaching critique**, produced by the same LLM call that judges
  relevance, so the score and the feedback text always agree with each other.
- **A quantified findings panel** — "10 hedges: 'sort of', 'kind of', 'i
  think'", "on camera 78% of the time", "3.1 semitones of pitch movement" —
  derived deterministically from the measurements at no extra model cost, so
  every claim on the report screen names the evidence behind it.
- **A conversational follow-up**, optionally: the interviewer asks one more
  question written from what you actually said, and the report shows both
  rounds with the score as their mean.
- **A session replay** — the recording plays back with the transcript
  highlighted in sync, word by word.
- **A streak and a daily challenge** that persist across devices, tied to your
  signed-in account rather than to one browser's storage.
- **A push notification** in the evening if you have a streak at risk of
  lapsing, and nowhere else.
- **A trend line against your own baseline** — not just today's score, but
  whether today beat your average.

#### Why this exists

Most "AI interview practice" tools score how you sound and never check what
you said. This one was built specifically to close that gap: a reported bug
where a fluent recitation of an unrelated passage scored 85/100 is what
motivated the relevance-judging pipeline and the score-capping logic described
below — see [`docs/ml-pipeline.md`](docs/ml-pipeline.md) for the full story
and the regression tests that pin it (`tests/test_relevance.py`).

#### Architecture

```mermaid
flowchart LR
  Browser["Browser: mic/camera capture,\nAudioWorklet, MediaPipe blendshapes"]
  Browser -->|"Firebase ID token + audio/vision\nover WebSocket"| API[FastAPI Gateway]
  API -->|"verifies token\n(google-auth, no service account)"| Firebase[(Firebase Auth)]
  API -->|"session finish\n(dispatch with a hard timeout)"| Celery[Celery Worker]
  Celery -->|VAD + ASR| Text[Transcript]
  Celery -->|prosody, blendshapes, lexical| Signals[Measured signals]
  Text --> Signals
  Signals -->|calibrated fusion| Score[Communication Score]
  Signals --> Profile[Expression Profile]
  Celery -->|"relevance + critique\n(one LLM call)"| LLM[NVIDIA NIM LLM]
  Celery -->|"follow-up question\n(conversational mode, opt-in)"| LLM
  API -->|sessions, streaks, questions| DB[(PostgreSQL / SQLite)]
  API -->|task queue + rate limits| Redis[(Redis)]
  API -->|evening reminder| Push[Web Push]
  Score --> DB
```

ASR falls back from a remote NVIDIA NIM endpoint to a local faster-whisper
model when the remote one is unset or unreachable, so a deployment without a
GPU still produces transcripts. Celery falls back to running the scoring
pipeline in-process when Redis is unreachable, so a broker outage degrades
latency rather than losing sessions. Both fallbacks are load-bearing design
decisions, not incidental — see [`docs/architecture.md`](docs/architecture.md).

The deep-learning fusion network described in the original ML blueprint
(`ml/README.md`) was never trained and never called, and has been removed
rather than left implying a capability the system did not have — see
[Expression Analysis](docs/expression-analysis.md) for what runs instead.

#### Repository layout

```text
confidence-backend/
  main.py               FastAPI app: REST endpoints, WebSocket stream, auth wiring
  db.py                 SQLAlchemy models, PostgreSQL/SQLite engine, additive migrations
  auth.py                Firebase ID token verification (no service account needed)
  rate_limit.py          Redis-backed (or in-process) request limiting
  streaks.py             Streak and daily-challenge logic (pure functions, heavily tested)
  notifications.py       Web Push: VAPID signing, AES128GCM encryption, reminder scheduling
  workers/
    celery_app.py         Celery app, broker reachability pre-flight
    tasks.py               The scoring pipeline: VAD -> ASR -> signals -> fusion -> streak
  ml/
    asr/                   NVIDIA NIM client + local Whisper fallback
    llm/                   assessment.py (relevance+critique), followup.py (conversational mode)
    audio/prosody.py       Pitch (semitones), pace, dynamics - not absolute loudness
    vision/blendshapes.py  Facial behaviour from 52 MediaPipe blendshapes, not raw landmarks
    text/lexical.py        Fillers, hedging, concrete detail, STAR structure - free, from the transcript
    profile.py              Assembles the above into the quantified findings the report shows
    calibration.py          Learned score calibration, gated on real feedback (see below)
    vad/                   Silero VAD (ONNX) streaming session
  jobs/                   VAPID key generation, reminder cron job, calibration fitting
  data/questions_seed.json  The practice question bank (68 prompts, 10 categories)
  tests/                  251 tests: unit, integration, and one real-browser e2e suite

confidence-speaker/
  src/screens/            Situation (pick a question) -> Speaking (record) ->
                           FollowUpInterlude (conversational mode) -> Feedback (report)
  src/screens/History.jsx, ConfidenceTrends.jsx   Session history and baseline trend charts
  src/components/        SessionReplay, StreakBadge, ReminderToggle
  src/utils/             useAudioPipeline (capture+WS), useFaceAnalyzer (MediaPipe),
                          blendshapes.js (52-coefficient wire contract with ml/vision/),
                          apiClient, storage (server-as-source-of-truth session history)
  public/sw.js           Service worker for push notifications

docker-compose.yml       PostgreSQL, Redis, API, Celery worker, reminder job, nginx-served SPA
ml/README.md             The original ML architecture blueprint this pipeline was built from
```

#### Feature status

Everything below is implemented and covered by tests or a real-browser
verification run — not aspirational. See [`docs/roadmap.md`](docs/roadmap.md)
for what is genuinely still open.

**Security (P0) — done.** Every endpoint that reads/writes user data or spends
money on an LLM call requires a verified Firebase ID token; a client-supplied
`user_id` is never trusted for identity. The WebSocket is gated the same way,
with per-account concurrency limits. Rate limiting is Redis-backed when
available so limits hold across replicas. Details and what's *still*
outstanding (RBAC, revocation checks) are in
[`docs/security.md`](docs/security.md).

**Retention (P1) — done.** Server-side streaks and a daily challenge that
can't be rerolled by refreshing; a 68-question practice library seeded from
data rather than hardcoded; web push reminders when a streak is at risk;
session replay with synced transcript highlighting; conversational interview
mode with LLM follow-up questions; and a personal-baseline trend surfaced on
the report, in history, and as its own chart — previously computed but never
actually shown anywhere reachable.

**PostgreSQL — done.** The same models and additive migrations run on both
SQLite (zero-setup local dev) and PostgreSQL (every real deployment), and the
full test suite passes against each. A managed provider's `postgres://` URL
is rewritten onto the psycopg 3 driver automatically. Timestamp columns are
timezone-aware (`TIMESTAMPTZ`) — a bare `DateTime` on Postgres silently
discards the UTC offset, which would have broken the daily-challenge date
window.

**Cost-optimized LLM usage.** Relevance judging and the coaching critique
used to be two separate LLM calls; they now come from one, since they take
identical inputs. Input is truncated (bounding token cost on long sessions)
and a StrictMode double-fetch bug that tripled the call count in development
is fixed. See [`docs/ml-pipeline.md`](docs/ml-pipeline.md) for the full
before/after.

**Expression analysis (Phases 1-4, 6 of 7) — mostly done.** The scoring
pipeline's acoustic and visual modalities were replaced with measurements that
are genuinely evidence-based rather than heuristic placeholders, and every
signal now reaches the user instead of being computed and discarded:

- *Facial behaviour* is read from 52 MediaPipe blendshape coefficients, not
  raw landmark coordinates that moved with head position and camera distance.
- *Vocal prosody* is measured in semitones relative to each speaker's own
  median, so the same expressive range scores the same for a low voice and a
  high one - and absolute loudness, which reflects the microphone more than
  the speaker, is measured but never graded.
- *Lexical signals* (fillers, hedging, concrete detail, STAR structure) come
  free from the transcript relevance-judging already produces. A missing
  filler count is reported as possibly ASR-normalised, never as a compliment.
- An *expression profile* assembles all of the above into quantified,
  ranked findings - "10 hedges: 'sort of', 'kind of', 'i think'" - shown on
  the report screen, not left in an API response nobody reads.
- *Score calibration* is wired in and gated on real user feedback
  (`python -m jobs.fit_calibration`); with the 0 ratings currently in the
  database it runs as an identity, which is the correct behaviour, not a gap.

Two phases are intentionally not done: a demographic fairness harness needs
real stratified recordings to be collected first, and temporal (TCN) modeling
needs the calibration step to prove the features carry signal before it is
worth training. See [Expression Analysis](docs/expression-analysis.md) for
the full account, including a design decision this project takes seriously -
no micro-expression detection (unreachable at this frame rate) and no
personality or emotion inference (not evidence-based, and a liability in
anything adjacent to hiring).

#### Quick start

##### Backend

```bash
cd confidence-backend
python -m venv .venv && .venv\Scripts\activate    # or source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env       # set FIREBASE_PROJECT_ID at minimum
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

SQLite is the default (`DATABASE_URL=sqlite:///./confidence.db`) — no database
setup needed for local development. Tables, migrations, and the question seed
are all applied automatically at startup.

##### Frontend

```bash
cd confidence-speaker
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Then open `http://127.0.0.1:5173/`.

##### Full stack with Docker Compose

```bash
cp .env.docker.example .env    # set POSTGRES_PASSWORD and FIREBASE_PROJECT_ID
docker compose up --build
```

Brings up PostgreSQL, Redis, the API, the Celery worker, the hourly reminder
job, and the SPA behind nginx on `http://localhost:8080`. Compose refuses to
start without `POSTGRES_PASSWORD` rather than booting a blank-password
database.

##### Testing

```bash
cd confidence-backend
python -m unittest discover -s tests -t .
```

251 tests: VAD and ASR behavior, the scoring pipeline, auth, rate limiting,
streaks, push delivery (against a real mock push service with genuine
VAPID/AES128GCM crypto), the relevance/critique LLM contract, conversational
follow-up generation, database portability, and the expression-analysis
modules - including invariance tests (rotating the head must not change what
an expression measures; register must not change what pitch variability
measures) and a calibration test that catches a fit which wins on error by
flattening every score toward the mean. The same command run with
`DATABASE_URL=postgresql+psycopg://...` exercises the identical suite against
real PostgreSQL — worth doing before any deploy, since SQLite is forgiving in
ways Postgres is not.

#### Documentation

- [Architecture](docs/architecture.md) — system topology, why SQLite/Postgres both exist, scaling notes
- [API Reference](docs/api.md) — REST endpoints and the WebSocket contract
- [Audio Pipeline](docs/audio-pipeline.md) — capture, VAD, resampling, AudioWorklet details
- [ML Pipeline](docs/ml-pipeline.md) — fusion scoring, relevance judging, LLM cost per session
- [Expression Analysis](docs/expression-analysis.md) — prosody, facial behaviour, lexical signals, calibration, and what this system deliberately does not measure
- [NVIDIA NIM ASR](docs/nvidia-nim-asr.md) — the remote ASR provider and its local fallback
- [Notifications & Replay](docs/notifications.md) — push delivery and session replay
- [Deployment](docs/deployment.md) — Docker Compose, managed Postgres, schema management
- [Setup & Onboarding](docs/setup.md) — full local dev walkthrough
- [Environment Variables](docs/environment.md) — every `.env` key, what it does, its default
- [Security](docs/security.md) — auth model, rate limiting, what's still outstanding
- [Roadmap](docs/roadmap.md) — what's shipped vs. genuinely still open
- [Contributing](docs/contributing.md)

Start with `docs/architecture.md` for the full picture; `docs/README.md` is
the documentation hub if you want the complete index.

#### What's next

PostgreSQL migration, P0/P1, and most of expression analysis are done.
Genuinely open items:

- **Persist per-modality signals with each scored session.** This is the
  single highest-leverage next step: it unblocks learned *weights* (not just
  score calibration), and the feedback ratings already being collected only
  become useful for that once the signals behind them are recoverable.
- A demographic fairness evaluation harness for the facial and vocal
  modalities — needs real stratified recordings collected first, not more
  code. See [Expression Analysis](docs/expression-analysis.md#9-delivery-plan).
- A real migration tool (Alembic) for destructive schema changes — the
  current additive path only ever adds columns, by design.
- Managed Redis for production (currently self-hosted in the compose stack).
- Team analytics, RBAC for admin routes, and the other Phase 3/4 roadmap items.

---

## Documentation Hub

> Source: `docs/README.md`

### VerboTech Documentation

Welcome to the VerboTech technical documentation hub. This repository is designed to provide engineers, product leaders, and investors with a complete understanding of system architecture, AI tooling, deployment strategy, and developer onboarding.

#### Documentation Index

- [Architecture](architecture.md)
- [API Reference](api.md)
- [Audio Pipeline](audio-pipeline.md)
- [Notifications & Replay](notifications.md)
- [ML Pipeline](ml-pipeline.md)
- [Expression Analysis](expression-analysis.md)
- [NVIDIA NIM ASR](nvidia-nim-asr.md)
- [Deployment](deployment.md)
- [Setup & Onboarding](setup.md)
- [Environment Variables](environment.md)
- [Security](security.md)
- [Contributing](contributing.md)
- [Roadmap](roadmap.md)

#### How to Use This Documentation

1. Start with `architecture.md` to understand the overall platform topology.
2. Use `api.md` to review the REST and WebSocket contract.
3. Use `ml-pipeline.md` to understand how speech and vision data is transformed into confidence scoring.
4. Refer to `deployment.md` for production deployment and scaling recommendations.

#### Audience

- Engineers: system design, deployment, and integration guidance.
- Data scientists: ML flow, model architecture, and pipeline expectations.
- Product and operations: scaling, monitoring, and security posture.
- Investors: technical depth, growth roadmap, and deployment maturity.

---

## Architecture

> Source: `docs/architecture.md`

### Architecture

VerboTech is organized as a modular multimodal inference platform. It separates the concerns of browser-side capture, API gateway responsibilities, background compute, and long-term storage.

#### System Architecture Overview

##### Core Layers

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

#### Folder Structure Explanation

The current repository is intentionally segmented for maintainability and future production hardening.

- `confidence-speaker/` — frontend application with capture, dashboard, and session history.
- `confidence-backend/` — gateway application with API, WebSocket endpoint, database models, and worker launch points.
- `ml/` — AI architecture documentation and model design reference for the multimodal pipeline.

##### Backend Structure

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

##### Frontend Structure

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

#### Request Lifecycle Explanation

##### 1. Session Initialization

The client begins a session by opening a WebSocket connection to the FastAPI backend at `/ws/stream/{session_id}`.

##### 2. Streaming Telemetry

- Audio chunks are streamed as binary messages.
- Vision tensors are streamed as JSON frames.
- The gateway buffers payloads until the client signals completion.

##### 3. Task Dispatch

When the session completes, the gateway dispatches a Celery background task (`process_multimodal_session`) with serialized audio and tensor payloads.

##### 4. Asynchronous Inference

The worker performs heavy model computation outside the request thread:
- Raw audio is deserialized and standardized.
- Vision tensors are formatted and padded.
- Per-modality scores are combined by a weighted mean, renormalised over
  whichever modalities were measurable.
- A calibration layer adjusts scores with acoustic and visual anchors.
- The result is returned to the gateway or persisted to storage.

##### 5. Persistence and Feedback

Final session metadata is persisted through `/api/sessions` and can be retrieved via `/api/sessions/{user_id}`. User feedback is captured with `/api/feedback`.

#### Async Worker Architecture Explanation

VerboTech uses Celery paired with Redis for the worker architecture.

##### Key design principles

- **Separation of concerns** — the API gateway never blocks on model inference.
- **Resilience** — Redis decouples ingestion from compute and enables retries.
- **Scalability** — workers can scale horizontally for peak sessions.

##### Current implementation details

- `workers/celery_app.py` configures Celery with `broker=redis://localhost:6379/0`.
- `workers/tasks.py` implements `process_multimodal_session`, which serializes audio as hex and vision tensors as JSON.
- The worker uses `SessionLocal` to update baselines and compute personalized delta scores after inference.

#### Technical Decision Explanations

##### Why FastAPI?

FastAPI provides asynchronous request handling, first-class WebSocket support, and industry-leading documentation generation. This enables VerboTech to maintain a responsive gateway while the background inference is offloaded.

##### Why Celery + Redis?

Celery is a proven pattern for Python async workloads. Redis is lightweight, easily provisioned, and supports the low-latency queueing demands of real-time session ingestion.

##### Why multimodal fusion?

Public speaking performance is inherently multimodal, and combining vocal,
visual and lexical evidence reduces single-modality bias. The fusion is a
weighted mean over independently-measured signals rather than a learned head:
a neural fusion network was scaffolded early on, never trained and never
called, and has been removed. See
[Expression Analysis](expression-analysis.md) for what each modality measures
and the staged plan for a learned model.

##### Why SQLite in development but PostgreSQL in production?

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

#### Scaling / System Design Explanation

The architecture is built for progressive scaling.

##### Horizontal scaling

- **Frontend** — deploy static assets to a CDN or edge host.
- **Gateway** — scale FastAPI behind a load balancer.
- **Workers** — scale Celery workers independently.
- **Storage** — migrate from SQLite to PostgreSQL and use S3-compatible storage for raw session artifacts.

##### Performance considerations

- Use WebSockets for low-latency telemetry and fewer round trips.
- Buffer audio in memory only long enough to batch inference.
- Apply model quantization or ONNX for production inference.

##### Operational design

- Use metrics and tracing for WebSocket session health.
- Add rate limiting on API endpoints.
- Keep data pipelines idempotent and retry-safe.

---

## API Reference

> Source: `docs/api.md`

### API Reference

VerboTech exposes a lightweight API surface for session orchestration, feedback management, and streaming telemetry.

#### REST Endpoints

##### `GET /`

Returns a health-check response and indicates the API is reachable.

**Response**

```json
{
  "message": "VerboTech Phase 1 Streaming API is live"
}
```

##### `POST /api/sessions`

Saves final session metadata and confidence scores.

**Request Body**

```json
{
  "user_id": "user-123",
  "question_id": "q-456",
  "scenario_title": "Investor Pitch",
  "category": "Presentation",
  "difficulty": "Intermediate",
  "duration": 78,
  "silence_count": 4,
  "silence_ratio": 0.12,
  "eye_contact": "Good",
  "expressiveness": "Expressive",
  "confidence_score": 77.5,
  "delta_score": 5.3
}
```

**Response**

```json
{
  "status": "success",
  "session_id": 101
}
```

##### `GET /api/sessions/{user_id}`

Retrieves historical sessions for a given user.

**Example**

`GET /api/sessions/user-123`

**Response**

```json
[
  {
    "id": 101,
    "questionId": "q-456",
    "scenarioTitle": "Investor Pitch",
    "category": "Presentation",
    "difficulty": "Intermediate",
    "avgConfidence": 77.5,
    "duration": 78,
    "time": "2026-05-08T13:00:00"
  }
]
```

##### `POST /api/feedback`

Captures user-perceived feedback for AI score validation.

**Request Body**

```json
{
  "session_id": 101,
  "user_id": "user-123",
  "perceived_score": 72.0,
  "ai_score": 77.5,
  "user_correction": "My pacing was too fast"
}
```

**Response**

```json
{
  "status": "Feedback absorbed into Flywheel successfully"
}
```

##### `POST /api/follow-up`

The interviewer's next question in conversational mode, written from the
answer just given. Costs one LLM call, so it is authenticated and rate
limited at 10/minute.

**Request Body**

```json
{
  "questionPrompt": "Tell me about a time you led a project.",
  "transcript": "I led the migration of our billing service last year...",
  "mode": "voice",
  "relevance": 88
}
```

`relevance` is the score the session assessment already produced, and is
optional. Passing it costs a few tokens and stops the interviewer chasing a
tangent when the answer did not address the question.

**Response**

```json
{
  "question": "Which scope did you cut, and what did that cost you?"
}
```

A `null` question is a normal outcome rather than an error: the answer had
nothing to probe, or no usable question could be written. The client ends the
interview and goes to the report instead of asking something generic.

#### WebSocket Contract

##### `ws://<host>/ws/stream/{session_id}`

This endpoint is the streaming entry point for audio and vision telemetry.

###### Message types

- **Binary** — raw audio payloads captured from the browser.
- **Text** — JSON payloads carrying vision tensor frames or terminal actions.

###### Completion payload

Clients should send a final `finish` action to signal the end of a session.

```json
{
  "action": "finish",
  "user_id": "user-123",
  "is_onboarding": false
}
```

##### Example browser usage

```js
const ws = new WebSocket("ws://localhost:8000/ws/stream/session-001");

ws.addEventListener("open", () => {
  console.log("Connected to VerboTech telemetry stream");
});

ws.addEventListener("message", (event) => {
  console.log("Worker response:", event.data);
});

function sendVisionFrame(frame) {
  ws.send(JSON.stringify({ type: "tensor", data: frame }));
}
```

#### API Design Notes

- The gateway is intentionally thin: it accepts telemetry, stores metadata, and delegates heavy compute to Celery.
- Session payloads are designed for simple mobile or browser integration.
- The WebSocket flow supports both binary audio capture and JSON tensor frames.
- Future versions can add JWT/Firebase auth wrappers and input validation middleware.

#### Error Handling

VerboTech should expose consistent error responses and HTTP status codes.

**Typical response**

```json
{
  "detail": "Invalid request payload"
}
```

#### Example cURL

```bash
curl -X POST http://localhost:8000/api/sessions \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "user-123",
    "question_id": "q-456",
    "scenario_title": "Investor Pitch",
    "category": "Presentation",
    "difficulty": "Intermediate",
    "duration": 78,
    "silence_count": 4,
    "silence_ratio": 0.12,
    "eye_contact": "Good",
    "expressiveness": "Expressive",
    "confidence_score": 77.5,
    "delta_score": 5.3
  }'
```

#### Future API Enhancements

- Add authenticated user sessions using Firebase JWT validation.
- Add `/api/sessions/{session_id}/artifacts` for raw audio and tensor retrieval.
- Add server-side model explainability metadata for each inference.

---

## Audio Pipeline

> Source: `docs/audio-pipeline.md`

### Audio Pipeline

How microphone audio travels from the browser to the voice-activity detector,
what the wire format is, and how to diagnose a session where speech is not
being detected.

#### The contract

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

#### Client path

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

#### Control messages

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

#### Server path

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

#### Tuning detection sensitivity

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

#### Diagnosing "my voice isn't detected"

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

#### Transcription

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

---

## ML Pipeline

> Source: `docs/ml-pipeline.md`

### ML Pipeline

VerboTech’s ML pipeline is designed for multimodal confidence scoring. It blends audio-based speech analysis with visual engagement signals, then calibrates the result against personalized user baselines.

#### Model Inference Flow Explanation

```mermaid
flowchart TD
  A[Browser Audio] --> B[Audio Serializer]
  C[Vision Tensors] --> D[Vision Formatter]
  B --> E[Celery Worker]
  D --> E
  E --> F[VAD + ASR + prosody]
  E --> G[Blendshape + lexical analysis]
  F --> H[Weighted fusion]
  G --> H
  H --> I[Calibration & Personalization]
  I --> J[Confidence Score]
  J --> K[Session Persistence]
```

##### Step 1: Audio Capture and Preprocessing

The frontend captures raw audio at 16 kHz and streams it as binary chunks. On the worker side:

- Raw bytes are deserialized into a `Float32` array.
- A minimal quality check verifies signal length.
- The signal is standardized for the audio encoder.

##### Step 2: Vision Tensor Formatting

The browser sends MediaPipe-derived facial and posture tensors in JSON form. The worker:

- Validates the frame width against the blendshape wire contract.
- Drops the modality outright when frames are missing or malformed, rather
  than padding with zeros that would read as a motionless face.

##### Step 3: Prosody

> Prosody is measured directly from the signal by `ml/audio/prosody.py`.
> There is no learned audio encoder in the scoring path.

Pitch is tracked with probabilistic YIN and reported in **semitones relative
to the speaker's own median**, so vocal register cancels out - in Hz the same
musical interval measures about twice as large for a high voice as a low one.

Signals:

- pitch median, variability and range (semitones)
- monotone stretches, over a rolling 2 s window
- speaking rate and its variability, from ASR word timings
- loudness dynamics, and whether the recording clips

Absolute loudness is measured but **not graded**: it is a property of the
microphone and the distance from it, not of the speaker. It decides only
whether the audio is analysable at all.

##### Step 4: Facial behaviour from blendshapes

> What runs is the deterministic analysis below. A TCN over these
> blendshapes is the natural first temporal model, but it is Phase 7 in
> [Expression Analysis](expression-analysis.md) — gated on having enough
> rated sessions to show the features carry signal.

The client streams 52 MediaPipe blendshape coefficients plus head pose at
15 Hz. Because blendshapes are solved from the pose-aligned canonical mesh,
they are invariant to head rotation and camera distance - unlike the raw
landmark coordinates previously sent, where leaning toward the camera
rescaled every value.

`ml/vision/blendshapes.py` derives named, observable signals:

- expression variability, over the most active channels
- gaze on camera, from real head pose rather than nose position
- smile events, and whether the cheek raiser co-activates
- brow activity and blink rate, counted as events rather than frames
- jaw tension, symmetry, head steadiness

These are behaviours, not inferred emotional states. The module deliberately
does not attempt micro-expression detection, personality inference or
discrete emotion labels, for reasons set out in the design document.

##### Step 4b: Lexical signals

`ml/text/lexical.py` reads the transcript that relevance judging already
produces, so it costs no extra model call:

- filler and verbal-tic counts, with the phrases found
- hedging density ("sort of", "I think", "maybe")
- concrete detail: numbers, dates, proper nouns
- vocabulary diversity, length-corrected
- first-person share, and STAR structure - behavioural prompts only

Fillers only ever count against an answer. ASR normalises disfluencies
unevenly, so an empty filler count may be a fluent speaker or a tidy decoder,
and the payload says which it cannot distinguish rather than treating silence
as success.

##### Step 5: Weighted fusion

The per-modality scores are combined by `workers/tasks.py` as a weighted mean,
renormalised over whichever modalities were actually measured, then passed
through the learned calibration in `ml/calibration.py`.

There is no neural fusion head. A HuBERT + TCN + fusion network was scaffolded
early on but never trained and never called, so it was removed rather than
left implying a capability the system did not have; see
[Expression Analysis](expression-analysis.md). The temporal model that would
replace this weighted mean is Phase 7 there, gated on having enough rated
sessions to prove the features carry signal.

##### Step 6: Calibration and Personalization

The score is mapped onto the perceived scale by `ml/calibration.py`, which is
an identity until enough user ratings exist to fit anything, and which
refuses a fit that does not beat leaving the score alone. A personalization
delta is then computed against the user's stored `UserBaseline`.

#### Training vs Inference

In the current repository, the pipeline is optimized for inference. A production version should split training into:

- data ingestion pipeline
- supervised learning for the calibration layer, and later the weights
- periodic evaluation against a labeled public-speaking corpus

#### Quality Assurance

Key quality controls:

- verify audio sample rate and frame length
- ensure vision tensors are not empty before inference
- clamp final confidence scores to `[0, 100]`
- preserve a fallback path when visual or audio data is missing

#### Future ML Enhancements

- Add transformer-based temporal attention on visual embeddings
- Export inference graphs to ONNX for low-latency deployment
- Replace heuristic calibration with learned normalization
- Add a semantic layer with ASR and transcript-level speaking quality

#### Relevance: does the answer address the question?

Scoring originally measured only *how* someone spoke - vocal energy, pause
structure, and word count. It never looked at *what* they said, because the
question was never sent to the scorer at all: the WebSocket `finish` payload
carried `user_id`, `is_onboarding` and `mode`, and nothing else.

The "semantic" component was `50 + word_count * 2.5`, capped at 95, so roughly
eighteen words of anything scored full marks for meaning. A fluent recital of
an unrelated encyclopedia passage scored **85/100**. The LLM critique on the
same session correctly described it as having "drifted from the prompt" - the
system understood the problem, the number just did not reflect it.

##### How it works now

The question travels with the `finish` frame, and `ml/llm/assessment.py` asks
the configured LLM to rate 0-100 how well the answer addresses it - returning
the coaching critique from the same call.

Lexical methods were considered and rejected. Interview prompts are short and
generic ("Tell me about yourself"), so a genuinely excellent answer shares
almost no vocabulary with the question - TF-IDF or keyword overlap would
punish good answers and pass any sufficiently long off-topic one.

##### Relevance gates the score, it does not merely average into it

A weighted mean let excellent delivery carry an off-topic answer into the 60s.
Since answering a different question well is not a good answer, low relevance
caps the total:

| Relevance | Effect | `score_capped_by` |
|---|---|---|
| ≥ 70 | no cap | `null` |
| 40-69 | capped at 75 | `partially_off_topic` |
| < 40 | capped at 55 | `off_topic` |

Thresholds are configurable (`RELEVANCE_POOR_BELOW`, `RELEVANCE_POOR_CAP`,
`RELEVANCE_WEAK_BELOW`, `RELEVANCE_WEAK_CAP`). The Feedback screen explains
any cap in words, because an unexplained 55 after a well-delivered answer is
more confusing than a wrong 85.

##### When it cannot be judged

Relevance is reported as **unavailable**, never as zero - the weights
renormalise over the remaining modalities so an outage never costs a user
marks, and the report says "Not assessed" rather than implying the content was
checked.

One transient `503 Service temporarily overloaded` from the provider was
enough to drop the signal and let an off-topic answer score 96.2 in a live
session, so `judge_relevance` retries a bounded number of times
(`RELEVANCE_ATTEMPTS`, default 3) before giving up.

##### LLM cost per session

Relevance and the coaching critique take the same two inputs - the question and
the transcript - and differ only in what they return, so they are produced by a
**single request** rather than two.

| | LLM calls per scored session |
|---|---|
| Originally | 2 (relevance during scoring, critique from the Feedback screen) |
| In development | 3 - StrictMode double-invoked the critique effect, and `isMounted` only guarded the `setState`, not the request |
| Now | **1** |

The Feedback screen reads the critique straight off the scoring result and only
falls back to `POST /api/ai-feedback` for sessions scored before the merge, or
where the assessment could not be made.

Input tokens dominate the bill on a request of this shape, so the transcript is
capped at `MAX_TRANSCRIPT_CHARS` (3000) and truncated *from the middle* - the
opening establishes whether the question was engaged with and the close carries
the conclusion, so the middle is the cheapest part to drop. Output is capped at
`ASSESSMENT_MAX_TOKENS` (320), enough for a two-sentence critique plus the JSON
envelope.

Sessions with no speech never reach this stage at all: the validity gate
returns before any content scoring, so a silent session costs nothing.

Conversational mode adds **one** further call per session, and only when the
user opted in: the follow-up question (`ml/llm/followup.py`). It reuses the
same input bounds, and short-circuits without calling the model when there is
no answer to probe. A failed request returns no completion, so its retries
cost latency rather than spend.

##### Reading a reasoning model's replies

Both the assessment and the follow-up ask for **JSON**, because the configured
model reasons in plain prose rather than `<think>` tags. Asked for "the
question only", it replied with its own scratchpad - *"We need to ask a
follow-up question that steers back to..."* - and told to keep the question
"under 30 words" it numbered them inline: *"Can(1) you2 share3 a4..."*. Both
reached the interview screen during testing.

The parser therefore prefers the JSON contract, falls back to the last quoted
question (reasoning models narrate, then quote the answer), and rejects a
candidate that describes itself, counts its own words, or was cut off
mid-sentence by the token ceiling. A rejected reply is retried; if none
survives, the round is skipped rather than shown.

---

## Expression Analysis

> Source: `docs/expression-analysis.md`

### Multimodal Expression Analysis

A design for the facial and vocal analysis module: what it measures, what it
deliberately refuses to measure, and how it gets built in stages that each
ship something usable.

---

#### 1. What exists today

An audit of the running system, because the design has to start from what is
actually there rather than from `ml/README.md`, which describes a system that
was never wired up.

##### The score is entirely heuristic

Every number the user sees comes from `workers/tasks.py`:

| Modality | Weight | What it actually computes |
|---|---|---|
| `acoustic` | 35 | Mean RMS volume, plus a 3-tier bonus for pitch variance |
| `fluency` | 20 | Pause count and speech ratio |
| `relevance` | 30 | The LLM assessment — the only signal that reads content |
| `vision` | 25 | `np.std()` of the landmark array, bucketed into 85 / 65 / 60 |
| `semantic` | 12 | `40 + word_count * 2` — a word count |

The weight-renormalisation logic that drops unmeasured modalities rather than
scoring them zero is genuinely good and should survive into the new design.

##### The deep-learning stack is dead code

`MultimodalConfidenceNetwork` in `ml/models/fusion.py` — HuBERT + TCN + fusion
head — was **never called** (it has since been deleted; see below). `get_multimodal_predictor()` has no callers, and
`load_state_dict` appears nowhere in the repository. Its `fusion_layer` is
randomly initialised, so even if it were invoked it would emit a random number
scaled to 0–100. `train.py` writes `confidence_model.joblib`, which nothing
ever loads.

This is not a criticism of the scaffolding — it is a reasonable skeleton. But
no part of the "multimodal fusion" described in the blueprint is currently
influencing a score, and any plan has to account for that rather than assume a
working model to extend.

##### The vision feed is broken in a specific, fixable way

```js
const tensor = lm.map(p => [p.x, p.y, p.z]).flat().slice(0, 52);
```

MediaPipe returns 478 landmarks — 1434 floats. `slice(0, 52)` keeps landmarks
0–16 and one stray x-coordinate. The mouth, brows and irises are discarded:
precisely the regions that carry expression. 52 is not divisible by 3, so the
feature vector does not even align to whole points.

Worse, these are raw normalised image coordinates. Leaning toward the camera
rescales every value; turning your head translates all of them. Rigid head
motion and camera distance dominate the signal, which is why the only
statistic the backend can extract is a jitter proxy.

**The fix is already implied by the code.** `TemporalConvNet(num_features=52)`
is not an arbitrary number: MediaPipe's FaceLandmarker emits exactly **52
ARKit blendshape coefficients** when `outputFaceBlendshapes` is enabled. The
TCN was written for blendshapes and wired to truncated coordinates by mistake.

Blendshapes are solved from the pose-aligned canonical mesh, so they are
inherently invariant to head rotation, translation and camera distance — they
fix the normalisation problem for free. They are also semantically named
(`jawOpen`, `browInnerUp`, `mouthSmileLeft`, `eyeSquintLeft`) and map closely
onto FACS Action Units, which makes every downstream signal explainable.

Enabling one flag and sending the coefficients instead of sliced coordinates
is the single highest-value change in this document.

---

#### 2. The central design decision

The brief asks for micro-expression detection and personality inference. Both
should be declined, for reasons that are technical first and ethical second.

##### Micro-expressions are not reachable from this capture path

A micro-expression is 40–200 ms. The research corpora that define the task —
CASME II, SAMM — are recorded at **200 fps** for that reason. This pipeline
runs landmark detection on `requestAnimationFrame` (~30 fps) and **throttles
transmission to 10 Hz**. At a 100 ms sampling interval a 40 ms event can fall
entirely between two samples. This is a sampling-theorem problem, not an
engineering-effort problem: no model downstream can recover what was never
captured.

Raising capture to 200 fps would require a dedicated camera path, would not
survive typical webcam hardware or browser throttling, and would still rest on
a contested literature linking micro-expressions to concealed emotion.

##### Personality inference from voice is the wrong thing to ship

Predicting Big Five traits or "intent" from vocal timbre is not supported by
evidence that would survive scrutiny, and in interview software it is actively
dangerous. This is the exact class of system that drew an FTC complaint
against HireVue, which withdrew its facial analysis in 2021. Jurisdictions
have since moved: NYC Local Law 144 requires bias audits of automated
employment decision tools, and the EU AI Act restricts emotion inference in
employment contexts.

The distinction that matters for VerboTech: a user analysing **their own**
practice session with consent is a different product from an employer
screening candidates. The first is defensible. If the system ever grows a B2B
screening story, shipped personality inference becomes a liability that is far
cheaper to never build than to remove.

##### What to build instead: observable behaviour

Replace inferred internal states with measured behaviour.

| Instead of | Measure | Why it is better |
|---|---|---|
| "You seemed anxious" | Pitch instability, speech-rate variance, long pauses | Observable, reproducible, and the user can act on it |
| "Detected: contempt" | Asymmetric mouth activation, brow-lowering frequency | States the evidence rather than a diagnosis |
| "Low conscientiousness" | Filler-word rate, hedging language, sentence completion | Coachable in a way a trait score never is |
| "Happy: 0.82" | Duchenne-smile proportion, expression variability | Describes the face, not the mind behind it |

This is not a watered-down version of the brief. It is more useful for
coaching, because "you were monotone for 40 seconds" tells someone what to
change and "arousal: 0.3" does not. It is also the version that can be
validated, since every signal has a ground truth you can point a human at.

**Dimensional affect (arousal / valence) stays in scope** as a secondary,
clearly-labelled signal, because it is measurable, well-benchmarked, and does
not claim to name an emotion or a trait.

---

#### 3. Architecture

```mermaid
flowchart TB
  subgraph Client["Browser — real time"]
    Cam[Camera] --> MP["MediaPipe FaceLandmarker<br/>blendshapes + transform matrix"]
    MP --> FF["52 blendshapes + head pose<br/>@ 15 Hz"]
    Mic[Microphone] --> WL["AudioWorklet → PCM 16 kHz"]
    WL --> VAD["Silero VAD (existing)"]
  end

  FF -->|WebSocket| Ingest
  VAD -->|WebSocket| Ingest[FastAPI stream handler]

  subgraph Worker["Celery worker — post-session"]
    Ingest --> FA["Facial analyser<br/>AU proxies, gaze, variability"]
    Ingest --> VA["Vocal analyser<br/>eGeMAPS + prosody"]
    Ingest --> ASR["ASR (existing)"]
    ASR --> LX["Lexical<br/>fillers, hedging, pace"]
    VA --> AFF["Dimensional affect<br/>arousal/valence (optional)"]
    FA --> FUSE
    VA --> FUSE
    LX --> FUSE
    AFF --> FUSE
    FUSE["Late fusion + per-modality<br/>confidence weighting"] --> OUT["ExpressionProfile JSON v1"]
  end
```

Three principles carried from the existing code:

1. **Nothing unmeasured is scored zero.** A modality that could not be
   measured is dropped and the remaining weights renormalise. `tasks.py`
   already does this; the new module keeps it per-signal rather than
   per-modality.
2. **The WebSocket path stays cheap.** Heavy models run in the Celery worker
   after `finish`, never in the streaming handler.
3. **Every score carries its evidence.** The UI already explains a capped
   score; every new signal ships with the numbers that produced it.

---

#### 4. Facial pipeline

##### Capture (client)

```js
FaceLandmarker.createFromOptions(resolver, {
  baseOptions: { modelAssetPath: FACE_LANDMARKER_TASK },
  runningMode: "VIDEO",
  numFaces: 1,
  outputFaceBlendshapes: true,              // the 52 coefficients
  outputFacialTransformationMatrixes: true, // real head pose
});
```

Per sampled frame, send:

- **52 blendshape coefficients** — pose-invariant, AU-aligned, already the
  TCN's declared input width.
- **Head pose** as yaw/pitch/roll decomposed from the 4×4 transform matrix.
  This replaces the current nose-x heuristic, which conflates turning your
  head with sitting off-centre.
- **Gaze offset** from the iris landmarks already being read.

56 floats at 15 Hz is ~3.4 KB/s — cheaper than today's 52-float feed is
worth, and actually meaningful.

Raise the throttle from 10 Hz to 15 Hz. Blink detection needs it (a blink is
100–400 ms) and the bandwidth is negligible.

##### Derived signals (worker)

All computed from the blendshape sequence, all explainable:

| Signal | Computation | Coaching value |
|---|---|---|
| `expression_variability` | Mean σ across expressive blendshapes | Distinguishes animated from frozen — the single best predictor of perceived engagement |
| `duchenne_smile_ratio` | Frames where `mouthSmile*` **and** `cheekSquint*` co-activate, over frames with `mouthSmile*` | Separates felt from social smiling; the cheek raiser is the classic marker |
| `brow_activity` | Rate of `browInnerUp` / `browDown*` excursions | Emphasis and emotional punctuation |
| `blink_rate` | `eyeBlink*` peaks per minute | Deviation from the 15–20/min baseline is a recognised cognitive-load correlate |
| `jaw_tension` | `jawForward` + `mouthPress*` sustained activation | Tension proxy, reported as behaviour not as "stress" |
| `gaze_on_camera_pct` | Head pose within cone **and** iris centred | Replaces today's binary label with a proportion |
| `asymmetry_index` | Mean abs difference between L/R pairs | Flagged, never diagnosed — asymmetry has many benign causes |
| `smile_authenticity` | Onset/offset duration of smile events | Genuine smiles have slower, smoother onsets |

The TCN then becomes optional rather than load-bearing: these signals are
directly computable and interpretable. The TCN earns its place only once
there is labelled data to train it on (§6).

##### Robustness

Honest position: MediaPipe's landmarker is trained on a broad dataset and is
the most robust option available client-side, but **demographic performance
gaps in face analysis are well documented and must be measured, not asserted**.
The deliverable is therefore an evaluation harness, not a claim:

- A held-out evaluation set stratified by skin tone (Fitzpatrick I–VI),
  age band, glasses, facial hair, and lighting condition.
- Per-stratum reporting of landmark-detection failure rate and signal
  variance, published in the repo.
- A hard rule: any signal whose failure rate varies by more than an agreed
  margin across strata is not allowed to affect the score until fixed.

Low-light and off-angle handling: MediaPipe returns a per-frame confidence;
frames below threshold are excluded from aggregation and counted. If the
excluded fraction is high, the facial modality is marked `unavailable` and
dropped from the weighting — the existing mechanism, reused.

---

#### 5. Vocal pipeline

Four layers over the same PCM the VAD already produces.

##### Layer 1 — Prosody (deterministic, fast, ships first)

| Signal | Method |
|---|---|
| F0 contour, median, range | `librosa.pyin` (probabilistic YIN — far better than the current `piptrack`) |
| Pitch variability | Semitone σ of voiced F0. Semitones, not Hz, so it is comparable across voices |
| Monotone detection | Sustained low pitch variance over a rolling window |
| Terminal contour | F0 slope over final 300 ms of each utterance — detects uptalk on statements |
| Loudness | RMS in dBFS with a speech-only mask (already done) |
| Jitter / shimmer | Cycle-to-cycle F0 and amplitude perturbation — vocal-tension proxies |
| Speaking rate | Words per minute from **ASR word timings, already captured** in `transcriptWords` |
| Rate variance | Rolling WPM σ — rushing under pressure is visible here |
| Pause structure | Distribution, not just count: rhetorical pauses vs. hesitation, separated by position relative to clause boundaries |

Measuring pitch in **semitones relative to the speaker's own median** matters:
it removes the sex- and voice-dependent baseline that makes raw Hz variance a
biased feature.

##### Layer 2 — Spectral / paralinguistic

The **eGeMAPS v02** feature set (88 features) is the standard for
computational paralinguistics and is the right target. Two routes:

- `opensmile` Python package — reference implementation. **Verify the
  commercial licence terms before shipping**; openSMILE has historically been
  free for research with separate commercial licensing.
- Reimplement the eGeMAPS subset over `librosa` / `torchaudio` (permissive
  licences). More work, no licensing question, and only ~20 of the 88
  features carry most of the signal for this use case.

Plus MFCCs (13 + Δ + ΔΔ) and log-mel spectrograms as model inputs.

##### Layer 3 — Learned embeddings (optional, gated on value)

`wav2vec2` gives embeddings, not emotions — a pretrained checkpoint alone
produces nothing interpretable. Useful variants:

- **Dimensional affect**: a wav2vec2 model fine-tuned for
  arousal/valence/dominance (e.g. the audEERING MSP-Podcast checkpoints).
  Dimensional output is materially more defensible than discrete emotion
  labels and is reported as a *vocal* measurement, never as a claim about
  what the person felt.
- **Discrete emotion classifiers are excluded.** Accuracy on acted corpora
  does not transfer to spontaneous speech, and the labels invite exactly the
  over-claiming this design avoids.

Cost note: `wav2vec2-large` inference on CPU is roughly real-time, i.e. ~60 s
for a 60 s answer. That is acceptable in a Celery task and unacceptable in the
WebSocket path. Gate it behind a flag and measure before enabling by default.

##### Layer 4 — Lexical (free; the transcript already exists)

Filler rate (`um`, `uh`, `like`, `you know`), hedging density ("sort of", "I
think maybe"), sentence completion rate, vocabulary diversity, and STAR-shape
detection for behavioural answers. This is high-value and nearly free, since
the ASR transcript with word timings is already produced.

---

#### 6. Fusion and the path to a learned model

##### Why not end-to-end now

The existing fusion network is untrained because there is no labelled dataset
— that is the real blocker, and no architecture choice removes it. Shipping a
randomly-initialised network that emits plausible-looking numbers is strictly
worse than a transparent heuristic.

##### Stage 1 — Interpretable late fusion (ship now)

Extend the existing weighted scheme with the new signals, keeping
renormalisation over available modalities. Every sub-score carries a
`confidence` derived from measurement quality (frames usable, voiced-frame
proportion, ASR confidence). Low-confidence signals contribute proportionally
less rather than being trusted equally.

##### Stage 2 — Calibration from the data flywheel

**The labelling mechanism already exists and is collecting data.** The
`SessionFeedback` table stores `perceived_score`, `ai_score` and
`user_correction` from the Feedback screen's thumbs-up/down panel. That is a
supervision signal for learning a calibration layer that maps measured signals
onto perceived communication quality.

This is the honest route to a learned model: a small ridge or gradient-boosted
regressor over the interpretable features, trained on accumulated feedback,
with the heuristic retained as a fallback and as a sanity bound. It needs on
the order of a few thousand rated sessions — a concrete, reachable target that
gives the flywheel a purpose beyond collecting rows.

##### Stage 3 — Temporal modelling

Only once Stage 2 shows the features carry signal. The TCN over correctly-fed
blendshapes is the natural first temporal model, trained against the same
labels, evaluated against Stage 2 as the baseline it has to beat.

---

#### 7. Output contract

Versioned, null-honest, evidence-carrying. Nulls mean *not measured* and are
distinct from zero.

```json
{
  "schema_version": "expression.v1",
  "session_id": "sess-1790008104-a3f9",
  "modalities": {
    "facial": "available",
    "vocal": "available",
    "lexical": "available",
    "dimensional_affect": "disabled"
  },
  "facial": {
    "frames_analysed": 842,
    "frames_rejected": 31,
    "confidence": 0.96,
    "signals": {
      "expression_variability": { "value": 0.34, "percentile": 62, "unit": "sigma" },
      "duchenne_smile_ratio":   { "value": 0.71, "events": 7 },
      "gaze_on_camera_pct":     { "value": 78.4 },
      "blink_rate_per_min":     { "value": 22.1, "reference_range": [15, 20] },
      "brow_activity":          { "value": 0.18, "events_per_min": 11 },
      "jaw_tension":            { "value": 0.09 },
      "asymmetry_index":        { "value": 0.04 },
      "head_stability":         { "value": 0.81 }
    },
    "timeline": [
      { "t": 12.4, "signal": "gaze_away", "duration_s": 3.1 },
      { "t": 31.0, "signal": "smile_onset", "duration_s": 1.8, "duchenne": true }
    ]
  },
  "vocal": {
    "voiced_frames_pct": 63.2,
    "confidence": 0.91,
    "signals": {
      "pitch_median_hz":        { "value": 142.0 },
      "pitch_variability_st":   { "value": 2.4, "unit": "semitones" },
      "monotone_segments":      { "count": 2, "total_s": 41.3 },
      "speaking_rate_wpm":      { "value": 168 },
      "rate_variance":          { "value": 0.22 },
      "loudness_dbfs":          { "value": -21.3 },
      "jitter_pct":             { "value": 1.1 },
      "shimmer_db":             { "value": 0.42 },
      "terminal_rise_ratio":    { "value": 0.38, "note": "uptalk on statements" },
      "pause_structure":        { "rhetorical": 4, "hesitation": 9, "longest_s": 2.8 }
    }
  },
  "lexical": {
    "filler_rate_per_min":  { "value": 7.2, "instances": ["um", "like"] },
    "hedging_density":      { "value": 0.06 },
    "vocabulary_diversity": { "value": 0.61 },
    "answer_structure":     { "detected": "partial_STAR", "missing": ["result"] }
  },
  "dimensional_affect": null,
  "summary": {
    "headline": "Clear and well-paced, but vocally flat in the middle third.",
    "strengths": ["steady_gaze", "consistent_pace"],
    "focus_areas": ["pitch_variability", "filler_rate"],
    "evidence_refs": ["vocal.monotone_segments", "lexical.filler_rate_per_min"]
  },
  "not_measured": {
    "micro_expressions": "out_of_scope_sampling_rate",
    "personality_traits": "out_of_scope_by_design",
    "discrete_emotion": "out_of_scope_by_design"
  }
}
```

The `not_measured` block is deliberate. It documents the boundary in the
payload itself, so a future integrator cannot mistake absence for an
unimplemented feature and "fix" it.

---

#### 8. Open-source components

| Component | Use | Assessment |
|---|---|---|
| **MediaPipe Tasks Vision** | Landmarks, blendshapes, head pose | Already a dependency. Apache-2.0. Real-time in-browser, no server GPU. The right foundation. |
| **OpenFace 2.0** | FACS AU intensities | Gold standard for AU research, **but licensed for academic/non-commercial use** — likely a blocker for a commercial product. Verify with CMU before any use. Blendshape-derived AU proxies avoid the question. |
| **py-feat** | AU detection in Python | Permissively licensed and actively maintained; the realistic alternative if server-side AUs are needed. |
| **DeepFace** | Emotion classification | MIT-licensed, but the emotion head is a small CNN trained on FER2013 — noisy labels, modest accuracy, documented demographic gaps. Not suitable as a scoring input. |
| **openSMILE** | eGeMAPS features | Reference implementation. **Confirm commercial licence terms.** |
| **librosa / torchaudio** | Prosody, MFCC, spectrograms | Permissive, already a dependency. Safe default. |
| **Silero VAD** | Voice activity | Already integrated and working. Keep. |
| **wav2vec2 (audEERING A/V/D)** | Dimensional affect | Optional, flag-gated. Check checkpoint licence individually. |

Licence notes are a starting point for review, not legal advice — confirm each
before shipping commercially.

---

#### 9. Delivery plan

Each phase ships something usable on its own.

**Phase 1 — Fix the feed. ✅ Delivered.** `outputFaceBlendshapes` and
`outputFacialTransformationMatrixes` are enabled; the client sends 52
coefficients plus head pose at 15 Hz (`src/utils/blendshapes.js`); the
`np.std` bucket score is replaced by `ml/vision/blendshapes.py`. Head pose
now comes from the transformation matrix rather than the nose's horizontal
position, which could not tell a turned head from someone sitting
off-centre.

Covered by `tests/test_vision_blendshapes.py`, including a test that the two
copies of the wire contract stay in sync, and one pinning the property that
motivated the change: rotating the head must not alter what the expression
measures, while still changing the gaze measurement.

Two caveats carried forward. The `visual_score` cut points are reasoned from
the range the coefficients occupy, not fitted to rated sessions — Phase 6.
And the blendshape output itself has not been exercised against a real face:
headless Chromium's fake camera is a colour pattern, so MediaPipe finds no
face in it. The API surface is confirmed present in the pinned version and
the frame construction and pose decomposition are verified numerically, but
a human in front of a webcam is still the outstanding check.

**Phase 2 — Vocal prosody. ✅ Delivered.** `ml/audio/prosody.py` replaces the
RMS-plus-bonus acoustic score, which was 35% of the total weight.

Two changes to what is measured, both correctness rather than resolution:

*Loudness is no longer graded.* Absolute level is a property of the
microphone, its gain and the distance from it, so the old
`clip(avg_volume / 0.04 * 75, 35, 90)` marked down a quiet setup and rewarded
a hot one. Level now only decides whether the recording is analysable — too
quiet to measure, or clipping — and the graded signals are all relative.

*Pitch is measured in semitones relative to the speaker's own median.* In Hz
the same musical interval measures roughly twice as large for a high voice as
for a low one, so the old scale was systematically biased by vocal register.
`tests/test_prosody.py` pins both properties: changing the gain must not
change the score, and a low and a high voice moving over the same interval
must score the same.

Signals: pitch median, variability and range in semitones; monotone stretches
over a rolling 2 s window; speaking rate from ASR word timings with rolling
variability; loudness dynamics; clipping.

*Jitter and shimmer are deliberately absent.* Both are cycle-to-cycle
measures needing glottal period extraction. A frame-level approximation would
mostly re-measure pitch movement under a clinical-sounding name, and doing
them properly means Praat via parselmouth, which is GPL and needs a licensing
decision first.

*Cost.* Pitch tracking is the expensive step: ~3.7 s for a 90 s session at a
64 ms hop, measured. Halving the hop doubles that for the same median pitch,
so 64 ms is the floor that matters; librosa rejects a larger one. This sits
inside a 25 s Celery result timeout shared with ASR and the LLM assessment,
and **overrunning it re-runs the entire pipeline in-process**, LLM call
included — so `warmup_prosody()` runs at API and worker startup to keep
pyin's several-second JIT compilation off the first session after a deploy.

**Phase 3 — Lexical. ✅ Delivered.** `ml/text/lexical.py`, wired in as its own
modality at weight 15. It runs on the transcript that relevance judging
already produces, so it adds no model call and no measurable latency - the
whole test module runs in 0.016 s.

Three measurement decisions shape it, each guarding against a way this kind
of analysis goes wrong:

*Fillers only ever penalise.* ASR normalises disfluencies to varying degrees
and Whisper often drops them, so a transcript with no "um" may mean a fluent
speaker or a tidy decoder - indistinguishable from here. A clean transcript
therefore earns nothing, and the payload reports
`filler_detection: none_found_may_be_asr_normalised` rather than
congratulating the user on fluency that may never have been measured.

*Only unambiguous markers are counted.* "Um" and "you know" are never
anything else. "Like", "actually" and "basically" are ordinary words at least
as often as they are tics, and separating the two needs part-of-speech
tagging. Counting them would mean confident false positives on good answers,
so they are excluded - pinned by a test that "I like the approach" scores
zero fillers.

*Vocabulary diversity is length-corrected.* A plain type-token ratio falls
as a text grows for purely mechanical reasons, so scoring it raw would mark
down every long answer. A moving-average ratio over a fixed 50-word window is
comparable across lengths, and a test asserts that a text five times longer
measures the same.

Signals: filler and tic counts with examples; hedging density with the
phrases found; concrete detail (numbers, dates, proper nouns); vocabulary
diversity; first-person share; and STAR structure. The last two apply only to
behavioural prompts, detected from the question text - asking "where is your
Result?" of a salary question would be nonsense.

Proper nouns are skipped entirely when the decoder emits lowercase, since
counting zero would read as vagueness rather than as a missing signal.

On a worked example the separation is wide and every point is traceable: a
specific STAR answer scores 93 (`specificity +14`, `vocabulary +4`), a hedged
one 32 (`fillers -11`, `hedging -12`, `specificity -8`, `structure -12`),
each adjustment naming the phrases behind it.

**Phase 4 — Unified output + UI. ✅ Delivered.** `ml/profile.py` assembles a
versioned summary shipped as `expression_profile`, and the report screen now
shows it. Until this phase every signal from Phases 1-3 was computed and
displayed nowhere.

It deviates from the schema sketched in §7 in one way, deliberately. That
sketch re-nested every signal under `facial` / `vocal` / `lexical`, which
would have duplicated the whole `metrics` block in each payload and given the
same number two places to drift. What was actually missing was the
*interpretation* layer, so the profile adds a version, a headline, ranked
strengths and focus areas, and an explicit `not_measured` block - and points
at `metrics` rather than copying it.

Every finding carries the measurement behind it, because that is what makes
it actionable: "10 hedges - \"sort of\", \"kind of\", \"i think\"" can be worked
on, "hedging language" cannot. The headline leads with relevance when the
score was capped, since telling someone they answered a different question
matters more than praising their pacing. Components in the ordinary middle
band are mentioned neither way - a report that lists everything says nothing.

It is derived deterministically, so it costs no model call and is testable.

**Phase 5 — Fairness harness. ⚠️ Not delivered; blocked on data.** The
deliverable is a stratified evaluation set - real recordings across skin
tones, ages, glasses and lighting conditions - and that has to be collected,
not coded. Building the reporting harness against a dataset that does not
exist would produce a green dashboard measuring nothing, which is worse than
an honest gap.

What is needed: recordings labelled by stratum, per-stratum reporting of
landmark-detection failure rate and signal variance, and the rule that any
signal whose failure rate varies materially across strata does not affect the
score until fixed. Until then, **no claim of demographic robustness should be
made about this system**, in documentation or marketing.

**Phase 6 — Learned calibration. ◐ Pipeline delivered, model blocked on
data.** `ml/calibration.py` plus `python -m jobs.fit_calibration`. Against the
live database it currently reports `insufficient_data: 0 rated sessions; 200
needed`, and scoring runs uncalibrated - which is the correct behaviour, not a
failure.

Scope is narrower than §6 sketched, for a concrete reason: `SessionFeedback`
stores only `(ai_score, perceived_score)`, so the per-modality signals that
produced a score cannot be recovered afterwards. That supports calibrating
the score *scale*, which is what the roadmap asked for, but not re-weighting
the modalities. **Persisting the signals alongside each session is the
prerequisite** for learned weights, and is a schema change.

Four gates keep it safe to leave switched on: it refuses to fit below a
minimum sample count; it only replaces the identity mapping if it beats it on
held-out feedback; it refuses a fit that wins on error by flattening every
score towards the mean; and isotonic regression cannot reorder sessions, so a
better delivery can never calibrate below a worse one.

That third gate exists because a test caught the fit being *accepted* on pure
noise. With ratings unrelated to the score, predicting the mean for everything
genuinely beats the identity on error - roughly 25 against 33 - while
collapsing every session onto the same number. Error alone was not a
sufficient gate.

**Phase 7 — Temporal models. Not started, and correctly so.** It was always
gated on Phase 6 showing the features carry signal, and Phase 6 is gated on
feedback data. Training a TCN now would mean fitting a model with no way to
tell whether it beat the heuristic it replaced.

Dead code to remove or fix along the way: `MultimodalConfidenceNetwork` and
`train.py`/`confidence_model.joblib` are both unreferenced and currently
imply capability that does not exist.

---

#### 10. What this deliberately does not do

- **Micro-expression detection** — unreachable at 10–30 Hz; would need a
  200 fps capture path and rests on contested science.
- **Personality or trait inference** — not evidentially supported, and a
  serious liability in anything adjacent to hiring.
- **Discrete emotion labels** — the face-to-emotion mapping is not reliable
  across people and contexts; dimensional affect is offered instead.
- **Deception or honesty signals** — no credible basis; explicitly excluded.
- **Any claim of demographic robustness before it is measured.**

If the product later targets employers screening candidates rather than
individuals practising, this module needs a fresh legal review before it goes
anywhere near a hiring decision.

---

## NVIDIA NIM ASR

> Source: `docs/nvidia-nim-asr.md`

### VerboTech — NVIDIA Speech NIM Realtime ASR Integration

This document outlines the architecture, deployment instructions, environment configuration, and verification process for integrating **NVIDIA Speech NIM Realtime ASR** into VerboTech.

---

#### 1. Architecture Overview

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
     /v1/realtime?intent=transcription        └── Prosody signals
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
             Prosody    Vision   Semantic (NVIDIA ASR Signal)
                 │        │        │
                 └────────┼────────┘
                          ▼
                   Weighted fusion
                          │
                          ▼
                   Feedback & Scoring
```

##### Key Integration Characteristics
- **Network Boundaries**: VerboTech FastAPI backend establishes an authenticated server-side WebSocket connection to the remote Cloud GPU VM running the NVIDIA NIM Speech container.
- **Audio Processing**: Converts browser Float32 PCM audio to signed `int16` PCM16 data, buffered at a configurable 160 ms target (`NVIDIA_NIM_CHUNK_MS=160`).
- **Signal Role**: NVIDIA ASR provides the transcription used by the relevance and lexical layers, leaving acoustic (VAD + prosody) and visual (MediaPipe blendshape) analysis unchanged.

---

#### 2. Cloud GPU Deployment (NVIDIA NIM Container)

NVIDIA Speech NIM runs exclusively on a remote Cloud GPU VM (e.g. AWS EC2, GCP, Azure, or private GPU host). No CUDA or NIM dependencies are required on developer laptops.

##### Container Launch Command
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

#### 3. Environment Variables Configuration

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

#### 4. Normalized Transcript Schema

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

#### 5. Verification & Unit Testing

Run backend test suite to verify PCM16 conversion, configurable chunking, normalized schema parsing, and controlled error handling when NIM is offline:

```powershell
cd confidence-backend
..\.venv\Scripts\python.exe -m unittest discover -s tests
```

---

## Notifications and Replay

> Source: `docs/notifications.md`

### Notifications & Session Replay

The two halves of the retention loop: a reason to come back, and a way to be
reminded.

#### Session replay

After a scored session the Feedback screen plays the take back with the
transcript highlighting in time. Clicking a word seeks to it.

**The audio never leaves the browser.** `useAudioPipeline` retains the same
16 kHz float32 frames it streams to the server, `wavEncoder.js` turns them into
a WAV Blob, and the Feedback screen plays that Blob from an object URL. There
is no upload, no storage, and no retention policy to get wrong - which is what
`docs/security.md` asks for when it says to minimise raw biometric artifact
retention.

The trade-off is honest and worth stating: a session is replayable only while
its Feedback screen is open. This is a review tool, not an archive. Retention
is capped at `MAX_REPLAY_SECONDS` (300s) so a long session cannot balloon
browser memory.

Word timings come from the ASR provider (`word_timestamps=True` in
`local_whisper.py`). Words Whisper was unsure of - confidence below 0.5 - are
underlined in amber, which is a useful signal in itself: a word the recogniser
barely caught is often one that was mumbled.

#### Push reminders

##### Why Web Push

No third-party sending service, no deliverability reputation to maintain, and
no email address on file. The only setup is a VAPID keypair.

##### Setup

```bash
python -m jobs.generate_vapid_keys      # or: docker compose run --rm api python -m jobs.generate_vapid_keys
```

Put the output in `confidence-backend/.env`. The public key is handed to every
browser that subscribes and is not secret; the private key signs those
subscriptions. **Rotating the private key invalidates every existing
subscription** and forces users to grant permission again.

Leaving both empty disables notifications cleanly - the UI hides the control
and the job exits without sending.

##### When a reminder fires

A notification is sent only when **all** of these hold:

| Condition | Why |
|---|---|
| The user explicitly subscribed | Permission is never requested on load |
| Local time is 18:00-22:00 | `REMINDER_START_HOUR` / `REMINDER_END_HOUR`; no 3am buzzing |
| They have not practised today | Nothing at risk means nothing to say |
| They were not already nudged today | One per local day, tracked per subscription |

The window is evaluated in **the user's** timezone, captured at subscribe
time. That is why the job runs hourly: each pass catches whichever timezones
have just entered their evening.

A reminder that fires when there is nothing to defend trains people to turn
notifications off - and once a browser permission is denied, it is never
requested again. That is the reasoning behind every condition above.

##### Running the job

```bash
python -m jobs.send_reminders --dry-run   # report who would be nudged
python -m jobs.send_reminders             # send
```

Schedule it hourly one of three ways:

- **Docker** - the `reminders` service in `docker-compose.yml` already loops hourly.
- **cron** - `0 * * * * cd /app && python -m jobs.send_reminders`
- **Celery Beat** - schedule `workers.tasks.send_streak_reminders`.

##### Endpoint lifecycle

A push service replying `404` or `410` means the browser dropped the
subscription (cleared site data, uninstalled). Those rows are deleted rather
than retried. An endpoint that fails `MAX_PUSH_FAILURES` times consecutively
is dropped too.

##### What cannot be tested automatically

Headless Chromium refuses notification permission, so the browser half - the
permission prompt and the rendered notification - has to be checked by hand.
Everything the server is responsible for is covered by
`tests/test_push_delivery.py`, which runs a real mock push service and asserts
the request arriving at it is AES128GCM ciphertext carrying a VAPID
`Authorization` header.

---

## Deployment

> Source: `docs/deployment.md`

### Deployment

This document outlines the recommended production deployment strategy for VerboTech, including environment topology, containerization, scaling, monitoring, and CI/CD.

#### Production Architecture

VerboTech splits into two production services:

1. **Frontend** — static React assets served from a CDN or edge host.
2. **Backend** — FastAPI gateway with Celery workers and persistent storage.

**Recommended production components**

- Frontend: Vercel, Netlify, or Cloudflare Pages
- Backend: Render, Fly.io, AWS ECS / Fargate, or Google Cloud Run
- Database: PostgreSQL
- Broker: Redis (managed service)
- Artifact storage: AWS S3, GCP Cloud Storage, or Azure Blob
- Logging/monitoring: Datadog / New Relic / Prometheus + Grafana

#### Deployment Topology

```mermaid
flowchart LR
  subgraph CDN
    FE[React Static Site]
  end
  subgraph API
    API[FastAPI Gateway]
    Redis[Redis Broker]
    PG[PostgreSQL]
    Worker[Celery Worker Pool]
  end
  subgraph Storage
    S3[Blob Storage]
  end

  FE -->|REST/WebSocket| API
  API -->|Queue| Redis
  Worker -->|Read/Write| PG
  Worker -->|Artifacts| S3
  API -->|Metadata| PG
```

#### Production Deployment Instructions

##### Option 1: Docker + Docker Compose

The stack is defined in `docker-compose.yml` at the repository root — Postgres,
Redis, the API, the Celery worker, the reminder job and the nginx-served SPA.
Use that file rather than a snippet copied from this page, which will drift.

```bash
cp .env.docker.example .env      # then set POSTGRES_PASSWORD and FIREBASE_PROJECT_ID
docker compose up --build
```

The SPA is then on `http://localhost:8080` and proxies `/api` and `/ws` to the
API, so the browser only ever talks to one origin.

**The database.** Compose builds `DATABASE_URL` from `POSTGRES_USER`,
`POSTGRES_PASSWORD` and `POSTGRES_DB`. `POSTGRES_PASSWORD` deliberately has no
default: compose refuses to start without it rather than bringing up a database
with a blank password. The API, worker and reminder services all wait on the
Postgres healthcheck, which probes the application database by name — the
default probe checks a database named after the OS user, which does not exist
here, and so reports healthy while the real one is still initialising.

Set `DATABASE_URL` explicitly only to use a database outside compose, such as a
managed instance; it overrides the values above.

##### Pointing at managed PostgreSQL

Paste the provider's connection string unedited. Heroku, Render, Railway and
Supabase issue `postgres://` URLs, which SQLAlchemy 2 rejects, and a bare
`postgresql://` URL resolves to psycopg2, which this project does not install.
`db.py` rewrites both onto `postgresql+psycopg://` at startup.

Tune the pool to the instance: `DB_POOL_SIZE` (default 10) and
`DB_MAX_OVERFLOW` (20) are per process, so the ceiling is roughly
`(pool + overflow) x api replicas + worker concurrency`. Keep that comfortably
under the server's `max_connections` — a small managed instance often allows
only 20-100 — or add PgBouncer.

##### Schema management

`init_db()` runs at API startup: it creates missing tables and applies the
additive column migrations in `db.py`, which run on both SQLite and Postgres.
That covers the additive changes made so far. Anything destructive — dropping
or renaming a column, changing a type, backfilling — needs a real migration
tool; Alembic is the natural fit and is not yet set up.

##### Option 2: Managed Hosting

- Frontend: deploy `confidence-speaker` on Vercel using `npm run build`
- Backend: deploy `confidence-backend` on Render or Cloud Run with `uvicorn main:app`
- Workers: deploy as separate worker services using the same `confidence-backend` image
- Redis: use managed Redis (e.g. AWS ElastiCache, Redis Cloud)
- Database: use managed PostgreSQL for reliability

#### Build and Release Workflow

1. Build frontend artifacts
   - `cd confidence-speaker && npm ci && npm run build`
2. Build backend container
   - `cd confidence-backend && docker build -t verbo-backend .`
3. Deploy backend and worker services separately
4. Connect backend to managed Redis and PostgreSQL
5. Validate the `/` health endpoint and WebSocket flow

#### CI/CD Recommendations

A mature pipeline should include:

- **Linting** — ESLint for frontend, Python linting for backend.
- **Type & schema validation** — React type checking and Pydantic model validation.
- **Security scanning** — dependency vulnerability checks for `npm` and Python.
- **Integration tests** — API smoke tests and WebSocket smoke tests.
- **Artifact publishing** — frontend build artifacts deployed to CDN.
- **Deployment gating** — require passing pipeline before production.

#### Monitoring and Logging

##### Backend telemetry

- Use structured logs for API request IDs, session IDs, and errors.
- Capture WebSocket connection lifecycle events.
- Publish metrics for queue length, task latency, and inference duration.

##### Worker observability

- Monitor Celery task success, retry, and failure rates.
- Observe Redis queue depth and worker availability.
- Track model inference time and backpressure.

##### Suggested tools

- Prometheus + Grafana
- Sentry or Rollbar
- Datadog or New Relic
- Loki for centralized log storage

#### Performance Optimization

- Serve frontend statically from edge CDN.
- Enable HTTP/2 and TLS termination at the load balancer.
- Use a managed Redis for low-latency queueing.
- Consider model distillation or ONNX export for inference.
- Cache static metadata and session lookup queries.

#### Troubleshooting

##### Common issues

- `WebSocket failed to connect`
  - verify backend host, CORS config, and firewall rules.
- `Celery worker not processing tasks`
  - verify `REDIS_URL`, worker logs, and queue status.
- `Database connection refused`
  - verify `DATABASE_URL` and database readiness.
- `Static frontend assets missing`
  - confirm frontend build output and deployment path.

##### Debugging checklist

1. Confirm backend reachable at `http://<host>:8000/`
2. Confirm Redis is reachable from backend and worker
3. Confirm worker logs show `process_multimodal_session` execution
4. Validate `POST /api/sessions` and `GET /api/sessions/{user_id}`

#### Production Hardening

- Use secrets management for all keys and database credentials.
- Enforce HTTPS across all endpoints.
- Apply rate limiting to the gateway.
- Separate analytics storage from operational storage.
- Add feature flags for experimental ML pipelines.

---

## Setup and Onboarding

> Source: `docs/setup.md`

### Setup & Onboarding

This guide helps new engineers get VerboTech running locally and understand the developer workflow.

#### Prerequisites

- Windows / macOS / Linux
- Node.js 20.x or newer
- npm 10.x or newer
- Python 3.12 (3.11+ works)
- Git
- Redis for local worker queueing

#### Local Environment Setup

##### 1. Clone the repository

```bash
git clone https://github.com/ashuthoshreddy10/VerboTech.git
cd VerboTech
```

##### 2. Backend setup

```powershell
cd confidence-backend
python -m venv ..\.venv
..\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

##### 3. Frontend setup

```bash
cd ../confidence-speaker
npm install
```

##### 4. Redis setup

- Install Redis locally or use Docker.
- Start Redis on `localhost:6379`.

##### 5. Environment variables

Both projects ship an `.env.example`. Copy each one and fill in the values;
neither `.env` is committed.

```bash
cp confidence-backend/.env.example confidence-backend/.env
cp confidence-speaker/.env.example confidence-speaker/.env
```

Then confirm the following values:

- `VITE_FIREBASE_API_KEY`
- `VITE_FIREBASE_AUTH_DOMAIN`
- `VITE_FIREBASE_PROJECT_ID`
- `VITE_FIREBASE_APP_ID`

For backend development, create a `.env` file with:

```env
REDIS_URL=redis://localhost:6379/0
DATABASE_URL=sqlite:///./confidence.db
ENVIRONMENT=development
```

SQLite is the default because it needs no setup. Every deployment uses
PostgreSQL, and the driver is already installed, so pointing at one is just a
connection string:

```env
DATABASE_URL=postgresql+psycopg://verbotech:verbotech@localhost:5432/verbotech
```

A `postgres://` URL from a managed provider works unedited — it is rewritten
onto the psycopg 3 driver at startup. To run one locally:

```bash
docker run -d --name verbotech-pg \
  -e POSTGRES_USER=verbotech -e POSTGRES_PASSWORD=verbotech -e POSTGRES_DB=verbotech \
  -p 5432:5432 postgres:16-alpine
```

Tables and the additive column migrations are applied automatically at API
startup, and the question bank is seeded, so there is no separate setup step.

##### 6. Verify the install

```bash
cd confidence-backend
python -m unittest discover -s tests -t .    # VAD, scoring, auth and schema tests
```

The suite runs against whichever backend `DATABASE_URL` names. Running it once
against Postgres before deploying is worth the minute it takes, since SQLite
accepts things Postgres rejects:

```bash
DATABASE_URL=postgresql+psycopg://verbotech:verbotech@localhost:5432/verbotech \
  python -m unittest discover -s tests -t .
```

#### Running Locally

##### Start the backend

```powershell
cd confidence-backend
..\.venv\Scripts\Activate.ps1
..\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

##### Start the frontend

```bash
cd ../confidence-speaker
npm run dev -- --host 0.0.0.0
```

##### Start the worker

```powershell
cd confidence-backend
..\.venv\Scripts\Activate.ps1
..\.venv\Scripts\python.exe -m celery -A workers.celery_app worker --loglevel=info
```

#### Developer Onboarding Instructions

##### First day checklist

- [ ] Review `docs/architecture.md`
- [ ] Run the frontend and backend locally
- [ ] Validate WebSocket connectivity and API health
- [ ] Inspect `workers/tasks.py` and `docs/expression-analysis.md`
- [ ] Explore `confidence-speaker/src/utils` for telemetry capture logic

##### Recommended workflow

1. Create a feature branch from `main`
2. Run linting and tests locally
3. Open a pull request with summary, architecture impact, and testing notes
4. Seek review from one backend and one frontend engineer

#### Key Local Commands

| Area | Command | Purpose |
|---|---|---|
| Frontend | `npm run dev -- --host 0.0.0.0` | Start dev server |
| Backend | `uvicorn main:app --reload --host 0.0.0.0 --port 8000` | Start API |
| Worker | `celery -A workers.celery_app worker --loglevel=info` | Start Celery worker |
| Backend | `pip install -r requirements.txt` | Install backend deps |
| Frontend | `npm install` | Install frontend deps |
| Backend | `python -m unittest discover -s tests` | Run backend tests |
| Backend | `python -m tests.test_stream_e2e` | End-to-end audio streaming check (server must be running) |
| Frontend | `npm run lint` | Lint the React app |
| Stack | `docker compose up --build` | Run the whole stack in containers |

#### Onboarding Notes for Engineers

- `confidence-backend/main.py` is the gateway entrypoint.
- `workers/tasks.py` contains the core asynchronous scoring workflow.
- `ml/vision/blendshapes.py`, `ml/audio/prosody.py` and `ml/text/lexical.py`
  produce the measured signals; `ml/profile.py` turns them into the report.
- `confidence-speaker/src/screens/` contains the main user experiences.
- `confidence-speaker/src/utils/useAudioPipeline.js` owns microphone capture,
  resampling and the analysis WebSocket. See `docs/audio-pipeline.md` before
  changing anything in that path.

#### Notes

- Microphone capture requires a secure context. `http://localhost` qualifies;
  any other host must be served over https, or `getUserMedia` is unavailable.
- Redis is optional locally: with no broker reachable the API scores sessions
  in a thread pool instead of dispatching to Celery.

---

## Environment Variables

> Source: `docs/environment.md`

### Environment Variables

This document describes the environment variables used by VerboTech in development and production.

#### Frontend Variables

The frontend uses Vite environment variables and expects them to be prefixed with `VITE_`.

| Variable | Description | Required | Example |
|---|---|---|---|
| `VITE_FIREBASE_API_KEY` | Firebase project API key for authentication and app initialization | yes | `AIza...` |
| `VITE_FIREBASE_AUTH_DOMAIN` | Firebase auth domain | yes | `verbotech-a6953.firebaseapp.com` |
| `VITE_FIREBASE_PROJECT_ID` | Firebase project ID | yes | `verbotech-a6953` |
| `VITE_FIREBASE_APP_ID` | Firebase application identifier | yes | `1:290443785030:web:...` |

#### Backend Variables

| Variable | Description | Required | Example |
|---|---|---|---|
| `REDIS_URL` | Redis broker URL for Celery tasks | yes | `redis://localhost:6379/0` |
| `DATABASE_URL` | SQLAlchemy connection string for session persistence | yes | `sqlite:///./confidence.db` or `postgresql+psycopg://user:pass@host:5432/db` |
| `ASR_PROVIDER` | Speech-to-Text provider engine | yes | `nvidia` |
| `NVIDIA_NIM_ASR_URL` | Remote NVIDIA Speech NIM Realtime WebSocket URL | yes | `ws://<cloud-gpu-ip>:9000/v1/realtime?intent=transcription` |
| `NVIDIA_NIM_MODEL` | Application-level NIM model identifier | yes | `parakeet-1.1b-ctc` |
| `NVIDIA_NIM_CHUNK_MS` | Configurable ASR buffering target (ms) | no | `160` |
| `NVIDIA_NIM_CLIENT_SECRET` | Optional runtime WebSocket client secret | no | `client-secret-token` |
| `ENVIRONMENT` | Deployment environment name | no | `development`, `staging`, `production` |
| `AWS_S3_BUCKET` | S3 bucket name for raw session artifact storage | no | `verbotech-artifacts` |
| `AWS_ACCESS_KEY_ID` | AWS access key ID for object storage | no | `AKIA...` |
| `AWS_SECRET_ACCESS_KEY` | AWS secret access key for object storage | no | `*****` |
| `JWT_SECRET` | Secret used for signing auth tokens in future secured endpoints | no | `super-secret-key` |

#### Recommended Environment Setup

##### Frontend

Create a local environment file in `confidence-speaker`:

```env
VITE_FIREBASE_API_KEY=<your-firebase-api-key>
VITE_FIREBASE_AUTH_DOMAIN=<your-firebase-auth-domain>
VITE_FIREBASE_PROJECT_ID=<your-firebase-project-id>
VITE_FIREBASE_APP_ID=<your-firebase-app-id>
```

##### Backend

Save backend runtime configuration in `confidence-backend/.env` or in a secure secrets store:

```env
REDIS_URL=redis://localhost:6379/0
DATABASE_URL=sqlite:///./confidence.db
ENVIRONMENT=development
```

#### Secrets Management

- Do not commit `.env` files to source control.
- Use `.gitignore` to exclude local secrets.
- In production, store credentials in a managed secrets service (AWS Secrets Manager, GCP Secret Manager, or similar).

#### Notes on Local Defaults

- SQLite is the local default and needs no setup; `docker compose` and every
  deployment use PostgreSQL, which the psycopg 3 driver in `requirements.txt`
  supports out of the box.
- A `postgres://` URL from a managed provider is rewritten onto
  `postgresql+psycopg://` at startup, so it can be pasted unedited.
- `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_RECYCLE` and `DB_CONNECT_TIMEOUT`
  apply to PostgreSQL only and are per process; SQLite ignores them.
- Redis is required for asynchronous worker orchestration and should be available at `REDIS_URL`.

#### Future Environment Variables

Future production-ready builds may include:

- `SENTRY_DSN` for crash and error reporting
- `PROMETHEUS_URL` for metrics export
- `FIREBASE_DATABASE_URL` for Firebase-backed session sync
- `MODEL_CACHE_PATH` for storing loaded model weights locally

---

## Security

> Source: `docs/security.md`

### Security

Security is critical for a platform that processes voice, video, and personalized confidence analytics. This document captures the current security posture and recommended best practices.

#### Security Principles

- **Least privilege** — only grant access to required systems.
- **Defense in depth** — combine network, application, and data protections.
- **Secure defaults** — do not assume public trust.
- **Encrypt in transit** and at rest.
- **Validate all inputs** and fail safely.

#### Data Privacy

VerboTech handles sensitive session-level metadata and telemetry. Protect user data by:

- storing only derived analytics in production databases
- minimizing raw biometric artifact retention
- applying strict access controls to any stored recordings

#### API Security

##### Authentication (implemented)

Every endpoint that reads or writes user data, or that spends money on an
external inference call, requires a Firebase ID token. `auth.py` verifies it
against Google's public certificates for the Firebase Secure Token service -
the same mechanism the Admin SDK uses internally.

**No service-account key file is needed.** The only configuration is
`FIREBASE_PROJECT_ID`, which is public information already shipped in the
frontend bundle (it is the `aud` claim of every Firebase ID token). A server
started without it fails closed and rejects every token rather than accepting
unverified ones.

| Endpoint | Protection |
|---|---|
| `GET /`, `GET /health` | Public (no user data) |
| `POST /api/sessions` | Auth required; 30/min |
| `GET /api/sessions/{user_id}` | Auth required; **403 unless `user_id` is the caller's own uid**; 60/min |
| `POST /api/feedback` | Auth required; 30/min |
| `POST /api/ai-feedback` | Auth required; 15/min (each call costs an LLM request) |
| `POST /api/follow-up` | Auth required; 10/min (each call costs an LLM request) |
| `WS /ws/stream/{id}` | First message must be a `hello` carrying `id_token`; 3 concurrent sockets per account; 6 scored sessions per minute |

**Nothing in a request is trusted as identity.** A `user_id` in a POST body, a
URL path segment, or a WebSocket payload is never used to decide ownership -
the verified token's uid is. Posting a session with someone else's `user_id`
writes it under the caller's own account, and the uid handed to the scorer on
`finish` comes from the token, not from the client's claim.

The WebSocket is gated before any work happens: the socket is accepted so the
client knows it connected, but audio, vision tensors, and `finish` are all
refused until the first message authenticates. An unauthenticated socket is
closed with code `4401`; one that exceeds the per-account concurrency cap with
`4429`. Both are terminal - the client does not auto-reconnect on either.

##### Rate limiting (implemented)

`rate_limit.py` keys HTTP limits by authenticated uid where available and by
client IP otherwise, so limits cannot be dodged by never authenticating. The
in-process store is correct for a single backend instance; **once this runs
behind more than one process or replica, back slowapi with Redis**
(`Limiter(storage_uri="redis://...")`) or the limits become per-process
instead of per-account.

##### The development bypass token

`AUTH_DEV_BYPASS_TOKEN` makes one fixed token value authenticate as a stub
user. It exists so `tests/test_stream_e2e.py` can drive a live server without
creating throwaway Firebase accounts on every run.

**It must never be set in a production environment.** It is deliberately
absent from `.env.example` so it cannot be copied into a real deployment by
accident, and the server logs a loud warning at startup whenever it is set:

```
AUTH_DEV_BYPASS_TOKEN is set - authentication is bypassed for one fixed
token value. This must NEVER be set outside of a test environment.
```

If that line appears in production logs, treat it as an incident.

##### Still outstanding

- Role-based access control for admin and analytics routes.
- Redis-backed rate limiting once more than one replica runs.
- Revocation checks (a token stays valid for up to an hour after a user is
  disabled; the Admin SDK's `check_revoked` would close that window).

#### Worker and Queue Security

- Protect Redis with access credentials and network restrictions.
- Use separate Redis instances for production enqueueing and local development.
- Run Celery workers in isolated compute environments.

#### Secret Management

- Never commit `.env` or secret files to Git.
- Use managed secrets services in production.
- Rotate API keys and service credentials regularly.

#### Dependency Security

- Periodically audit Python dependencies with `pip-audit`.
- Periodically audit Node dependencies with `npm audit`.
- Keep `requirements.txt` and `package.json` dependencies up to date.

#### Secure Deployment Recommendations

- Use managed PostgreSQL and Redis services if possible.
- Follow cloud provider best practices for network segmentation.
- Configure firewall rules to isolate backend and worker traffic.
- Keep infrastructure as code declarative and version controlled.

#### Logging and Incident Response

- Log security-related events explicitly (authentication, failed requests, suspicious WebSocket behavior).
- Use centralized logging for rapid incident analysis.
- Track and alert on application errors and worker failures.

#### Threat Model Considerations

- **Malicious payloads** — sanitize JSON input and binary payloads.
- **Session hijacking** — protect WebSocket connections with token auth.
- **Data leakage** — avoid exposing internal model details in responses.
- **Infrastructure compromise** — rely on least privilege service credentials.

---

## Roadmap

> Source: `docs/roadmap.md`

### Roadmap

This roadmap outlines strategic product and technical milestones for VerboTech.

#### Phase 1 — Foundation

- Establish browser-based audio + vision telemetry capture.
- Implement FastAPI gateway and Celery worker architecture.
- Build the initial confidence scoring pipeline. (The HuBERT/TCN fusion
  network scaffolded here was never trained and has since been removed in
  favour of measured signals; see `docs/expression-analysis.md`.)
- Deliver session history, feedback capture, and user profile capabilities.
- Validate local development flow and document the architecture.

#### Phase 2 — Production Hardening

- **PostgreSQL (done)** — the same models and additive migrations run on both
  SQLite and Postgres, and the full test suite passes against each. `psycopg`
  ships in `requirements.txt`, `docker compose` brings up Postgres by default,
  and a managed provider's `postgres://` URL is rewritten onto the psycopg 3
  driver at startup so it can be pasted unedited. Timestamp columns are
  `TIMESTAMPTZ`, without which the daily-challenge window would have compared
  naive stored values against timezone-aware bounds.
- Deploy the frontend to a CDN host like Vercel.
- Deploy backend and worker services to a managed cloud environment.
- Add real authentication and authorization with Firebase JWT.
- Introduce comprehensive monitoring, logging, and error tracking.

#### Phase 3 — AI Maturity

- Replace heuristic calibration with learned score normalization.
- Add semantic transcription analysis and speaking structure feedback.
- Add support for multi-language confidence modeling.
- Develop model explainability outputs for each session.
- Introduce adaptive personalization and baseline drift tracking.

#### Retention (P1) — delivered

Delivered:

- **Practice library** — 68 prompts across 10 categories, seeded from
  `confidence-backend/data/questions_seed.json` into the `questions` table
  rather than hardcoded in the bundle, with category filtering in the UI.
- **Daily challenge** — deterministic in (user, local date), so it cannot be
  rerolled by refreshing, and it avoids prompts answered in the past fortnight.
- **Server-side streaks** — `user_streaks`, keyed to the verified Firebase uid.
  Only a *scored* session counts, so an empty session cannot inflate a streak,
  and the day boundary follows the user's own timezone rather than the
  server's.
- **Push notifications** — VAPID-signed, AES128GCM-encrypted web push
  (`notifications.py`, `PushSubscription`), with a service worker
  (`public/sw.js`) and evening streak-at-risk reminders that fire at most
  once per local day.
- **Session replay** — synchronised transcript playback
  (`src/components/SessionReplay.jsx`).
- **Conversational interview** — opt-in on the scenario screen. After the
  answer, the interviewer asks one follow-up written from what was actually
  said (`ml/llm/followup.py`), and the report scores the interview as the mean
  of its rounds with each round shown so the mean is decomposable. When no
  usable question can be written the round is skipped rather than replaced
  with a generic probe.
- **Progress against baseline** — the personal delta was already computed and
  stored but only appeared as a row at the bottom of a telemetry list. It is
  now a badge beside the score, a stat card and a per-session figure in
  History, and a chart on the Trends screen — which was unreachable until now,
  having never been routed.

Session history for these screens reads the server as the source of truth and
merges the richer local entries over it. It previously read `localStorage`
alone, which only holds sessions the user explicitly saved from the report and
only on one device, so the trend screens were empty for most users.

#### Phase 4 — Growth and Differentiation

- Add team analytics and cohort performance dashboards.
- Support enterprise-grade admin controls and audit logging.
- Add mobile-first capture experiences and offline mode.
- Add integrations with calendar, learning management, and hiring platforms.

#### Prioritized Technical Initiatives

1. **Production-grade deployment** — PostgreSQL is in place; managed Redis and
   a real migration tool (Alembic, for the destructive changes the additive
   path in `db.py` deliberately does not cover) are the remaining pieces.
2. **Observability** — expose metrics for queue latency, inference duration, and session quality.
3. **Secure auth** — enforce token-based access for both REST and WebSocket APIs.
4. **Model pipeline refinement** — move from heuristic score adjustments to model-driven calibration.
5. **Developer experience** — add CI/CD, tests, and developer onboarding documentation.

#### Long-Term Vision

- VerboTech becomes the platform for actionable speaking feedback at scale.
- The platform supports live coaching, interview training, and executive presence analytics.
- The underlying multimodal pipeline evolves into a general-purpose confidence and engagement engine.
- The product delivers measurable improvement across public speaking, sales, and leadership training.

---

## Contributing

> Source: `docs/contributing.md`

### Contributing

This document defines the contribution workflow and quality expectations for VerboTech.

#### Contribution Principles

VerboTech follows a culture of clean code, clear architectural intent, and collaborative review.

- Keep changes scoped and incremental.
- Prefer readability over cleverness.
- Document any architectural changes in `docs/architecture.md`.
- Ship features with tests, or clearly note why a test cannot be added.

#### Branching Strategy

- `main` — production-ready code.
- `develop` — integration branch for in-progress work.
- feature branches — `feature/<area>-<short-description>`.
- bugfix branches — `bugfix/<issue>-<short-description>`.

#### Pull Request Workflow

1. Create a branch from `main` or `develop`.
2. Push your branch to the repository.
3. Open a PR with:
   - summary of changes
   - architecture impact
   - testing performed
   - deployment considerations
4. Request reviews from at least one backend and one frontend engineer for cross-cutting changes.
5. Address review feedback and iterate.

#### Coding Standards

##### Backend

- Use Python 3.11 idioms.
- Prefer explicit typing and Pydantic models.
- Keep API routes thin.
- Put inference and business logic into `workers/` and `ml/` modules.
- Keep database schema changes backward compatible.

##### Frontend

- Follow React functional component patterns.
- Keep logic in `src/utils/` for telemetry and reuse.
- Keep presentation in `src/screens/`.
- Use descriptive variable names and avoid deep nesting.

#### Testing and Validation

- Run frontend `npm run lint` and unit tests if available.
- Run backend linting and validation with your preferred Python tooling.
- Test WebSocket paths and REST endpoints locally.

#### Issue Reporting

When opening an issue, include:

- a concise title
- reproduction steps
- expected behavior
- actual behavior
- any error logs or screenshots

#### Documentation Updates

If you modify system behavior, update the documentation in one or more of the following files:

- `docs/architecture.md`
- `docs/api.md`
- `docs/ml-pipeline.md`
- `docs/deployment.md`
- `README.md`

#### Release Notes

Include a short changelog summary in each PR. Highlight:

- new features
- bug fixes
- architecture changes
- deployment and environment updates

---

## ML Architecture Blueprint (ml directory)

> Source: `ml/README.md`

### Production ML Architecture Blueprint: VerboTech 2.0

#### 1. System Modules & Architecture

##### Frontend (React/Vite & WebAssembly)
*   **Responsibilities:** Capture browser audio/video, run lightweight MediaPipe (WASM) for local face tracking to save bandwidth, compress audio chunks, and stream binary payloads.
*   **I/O Contract:** `AudioBlob (WebM) + Float32Array (Landmarks) -> WebSocket`
*   **Tech:** `react`, `@mediapipe/tasks-vision`, `framer-motion`, `lucide-react`.

##### Streaming Layer (WebSockets)
*   **Responsibilities:** Maintain persistent, low-latency stateful connections. Route incoming binary audio/tensor data into backend ingestion buffers.
*   **I/O Contract:** `Binary chunks -> FastAPI WebSockets -> Redis Pub/Sub or Kafka`
*   **Tech:** FastAPI `WebSocket` endpoint, `redis.asyncio` for buffering state.

##### Backend Gateway (FastAPI)
*   **Responsibilities:** Auth validation via Firebase, WebSocket session state management, CRUD for historical sessions, DB routing. It does **zero** ML processing.
*   **I/O Contract:** `JSON Auth/REST -> PostgreSQL`, `WebSocket binary -> Redis buffer`

##### Worker System (Celery / Redis)
*   **Responsibilities:** Dequeue complete or windowed audio buffers and tensor payloads from Redis, orchestrate pipeline execution on GPU/CPU nodes, and push results to Postgres.
*   **I/O Contract:** `Task(audio_uri, tensor_payload) -> DL Models -> Postgres(Result)`
*   **Tech:** `celery`, `redis` (broker), `boto3` (S3).

##### ML Inference Pipelines & Fusion Model (PyTorch)
*   **Audio Pipeline:** Silero VAD (Voice Activity) -> RNNoise (Denoise) -> **HuBERT-Base** (Acoustic embeddings).
*   **Semantic Pipeline:** **NVIDIA Speech NIM Realtime ASR** (Parakeet 1.1B CTC WebSocket streaming) -> Structural Critique / Executive Coaching LLM.
*   **Vision Pipeline:** Lightweight Temporal Convolutional Network (TCN) trained on 3D MediaPipe coordinate streams to extract micro-expression embeddings.
*   **Multimodal Fusion:** Cross-attention layer concatenating HuBERT, TCN, and Semantic embeddings to output a synthesized 0-100 Confidence Score and psychological vectors.

##### Storage Layer
*   **Relational:** `PostgreSQL` (Sessions, Users, Metadata, Telemetry JSONBs).
*   **Object/Blob:** `AWS S3` or GCP Cloud Storage (Raw `.webm` files).
*   **In-Memory/Queue:** `Redis` (Active WebSocket frame buffering, Celery queues).

---

#### 2. Production Tech Stack
*   **API Gateway:** FastAPI (Python 3.11, Uvicorn)
*   **Message Broker / State:** Redis (Async)
*   **Async Workers:** Celery
*   **Database:** PostgreSQL (SQLAlchemy + Alembic for migrations)
*   **Blob Storage:** AWS S3 (via Boto3)
*   **Deep Learning Framework:** PyTorch 2.x
*   **Model Weights & Remote Services:** 
    *   Audio: `facebook/hubert-base-ls960`
    *   ASR: `NVIDIA Speech NIM (Parakeet 1.1B CTC / parakeet-1-1b-ctc-en-us)`
    *   VAD: `silero-vad`

---

#### 3. Production Folder Structure

```text
verbotech-backend/
├── api/
│   ├── routes/
│   │   ├── auth.py
│   │   ├── sessions.py
│   │   └── stream.py       # WebSocket routing
│   └── dependencies.py     # Auth checks, DB session yields
├── core/
│   ├── config.py           # Pydantic Settings
│   ├── database.py         # SQLAlchemy engine
│   └── redis_pool.py
├── ml/
│   ├── models/
│   │   ├── hubert_audio.py # PyTorch HuBERT wrapper
│   │   ├── tcn_vision.py   # PyTorch TCN for MediaPipe tensors
│   │   └── fusion.py       # Cross-attention fusion head
│   ├── pipelines/
│   │   ├── inference.py    # Ties models together for predicting
│   │   └── audio_prep.py   # Silero VAD + Resampling
│   └── weights/            # Local cache for .pt or ONNX files
├── workers/
│   ├── celery_app.py
│   └── tasks.py            # Background inference jobs
├── schemas/                # Pydantic validation
│   └── session.py
├── alembic/                # DB Migrations
├── tests/
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── main.py                 # FastAPI application factory
```

---

#### 4. Code Blueprints

##### A. FastAPI WebSocket Gateway (`api/routes/stream.py`)
```python
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
# from core.redis_pool import get_redis

router = APIRouter()

@router.websocket("/ws/stream/{session_id}")
async def stream_telemetry(websocket: WebSocket, session_id: str):
    await websocket.accept()
    # redis = await get_redis()
    try:
        while True:
            # Expecting interleaved binary (audio chunk) and JSON (MediaPipe frames)
            message = await websocket.receive()
            if "bytes" in message:
                audio_chunk = message["bytes"]
                # Push to Redis list to buffer until 5-second window is reached
                # await redis.rpush(f"audio:{session_id}", audio_chunk)
            elif "text" in message:
                tensor_data = message["text"]
                # await redis.rpush(f"tensors:{session_id}", tensor_data)
                
            # Naive trigger: If buffer is large enough, fire Celery task for sliding window inference
    except WebSocketDisconnect:
        # User finished speaking. Dispatch final Celery aggregation task.
        # from workers.tasks import process_final_session
        # process_final_session.delay(session_id)
        pass
```

##### B. Client Streaming Setup (React/Vite)
```javascript
// src/utils/useStreamingSession.js
import { useEffect, useRef } from "react";

export function useStreamingSession(sessionId, isRecording) {
  const wsRef = useRef(null);
  const mediaRecorderRef = useRef(null);

  useEffect(() => {
    if (!isRecording) return;
    
    wsRef.current = new WebSocket(`ws://localhost:8000/ws/stream/${sessionId}`);
    
    navigator.mediaDevices.getUserMedia({ audio: true }).then(stream => {
      // 250ms chunks for low-latency streaming
      mediaRecorderRef.current = new MediaRecorder(stream, { mimeType: 'audio/webm' });
      mediaRecorderRef.current.ondataavailable = (e) => {
        if (e.data.size > 0 && wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(e.data); // Send raw binary audio
        }
      };
      mediaRecorderRef.current.start(250);
    });

    return () => {
      mediaRecorderRef.current?.stop();
      wsRef.current?.close();
    };
  }, [sessionId, isRecording]);
  
  // Expose a method for the MediaPipe loop to send tensors
  const sendVisualTensors = (tensorFloat32Array) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(Array.from(tensorFloat32Array)));
    }
  };

  return { sendVisualTensors };
}
```

##### C. Multimodal Fusion Model (`ml/models/fusion.py`)
```python
import torch
import torch.nn as nn
from transformers import HubertModel

class MultimodalConfidenceNetwork(nn.Module):
    def __init__(self):
        super().__init__()
        # 1. Acoustic Embeddings (HuBERT)
        self.hubert = HubertModel.from_pretrained("facebook/hubert-base-ls960")
        self.audio_proj = nn.Linear(768, 256)
        
        # 2. Vision Embeddings (Temporal Convolution over MediaPipe vectors)
        # Assuming 52 flattened landmark floats as input
        self.vision_tcn = nn.Sequential(
            nn.Conv1d(in_channels=52, out_channels=128, kernel_size=3, padding=1),
            nn.ReLU(),
            nn.MaxPool1d(2),
            nn.Conv1d(in_channels=128, out_channels=256, kernel_size=3, padding=1),
            nn.AdaptiveAvgPool1d(1)
        )
        
        # 3. Fusion Head
        self.fusion_layer = nn.Sequential(
            nn.Linear(256 + 256, 128),
            nn.LayerNorm(128),
            nn.ReLU(),
            nn.Dropout(0.3),
            nn.Linear(128, 1),
            nn.Sigmoid() # Outputs 0.0 to 1.0 (Multiply by 100 for score)
        )

    def forward(self, audio_wave, vision_tensors):
        # audio_wave shape: (Batch, sequence_length)
        # vision_tensors shape: (Batch, channels, time)
        
        # Audio Pass
        audio_out = self.hubert(audio_wave).last_hidden_state # (B, T, 768)
        audio_emb = torch.mean(audio_out, dim=1)              # Mean pooling
        audio_feat = self.audio_proj(audio_emb)               # (B, 256)
        
        # Vision Pass
        vision_feat = self.vision_tcn(vision_tensors).squeeze(-1) # (B, 256)
        
        # Fusion
        combined = torch.cat((audio_feat, vision_feat), dim=1) # (B, 512)
        score = self.fusion_layer(combined)                    # (B, 1)
        
        return score * 100.0
```

##### D. Celery Worker Inference Pipeline (`workers/tasks.py`)
```python
# from celery_app import celery
# from ml.pipelines.inference import evaluate_session
# import boto3

# @celery.task(bind=True, name="process_final_session")
def process_final_session(self, session_id: str):
    # 1. Reconstruct .webm from Redis buffers
    # audio_buffer, tensor_data = reconstruct_from_redis(session_id)
    
    # 2. Upload raw artifact to S3 for data flywheel
    # s3_uri = upload_to_s3(session_id, audio_buffer)
    
    # 3. ML Inference (Heavy compute)
    # runs Silero -> HuBERT -> TCN -> Fusion -> WhisperX
    # inference_results = evaluate_session(audio_buffer, tensor_data)
    
    # 4. Compute Personalization Delta
    # delta = compute_personalization_delta(session_id, inference_results["raw_score"])
    
    # 5. Save to Postgres
    # save_to_pg(session_id, inference_results, delta, s3_uri)
    
    return {"status": "success"} #, "score": inference_results["raw_score"]}
```

---

#### 5. Personalization Engine

**The Concept:** A score of "65%" means nothing. What matters is "Did you deviate from your baseline?"
1. **Onboarding:** User completes a 30-second "Casual Introduction". We run the Multimodal Model on this.
2. **Storage:** We save the derived `audio_feat` and `vision_feat` (256-dim vectors) to Postgres in a `user_baselines` table.
3. **Delta Computation:** During a high-stress scenario, we compute the explicit drop/gain mathematically.

**Schema:**
```sql
CREATE TABLE user_baselines (
    user_id VARCHAR PRIMARY KEY,
    baseline_score FLOAT,
    acoustic_centroid Vector(256), -- Requires pgvector extension
    vision_centroid Vector(256),
    updated_at TIMESTAMP
);
```

---

#### 6. Data Flywheel & Retraining

We must aggressively capture whether the model was right or wrong.

**Feedback API:**
`POST /api/feedback { session_id, perceived_score, ai_score, user_correction }`

**Retraining Pipeline:**
1. Nightly CRON job query identifies sessions where `ABS(perceived_score - ai_score) > 15` (Model was severely wrong).
2. It generates a labeling payload via Label Studio API linking the S3 audio URI and the MediaPipe tensor dump.
3. Human engineers validate the "true" score.
4. Ray / PyTorch DDP cluster spun up on AWS EC2 pulls the validated batch to fine-tune the Multimodal Fusion head layer weights.

---

#### 7. Execution Strategy: The Refactor Roadmap

**Phase 1: Subtraction (Day 1)**
*   **DELETE IMMEDIATELY:** The entire `train.py` (Random Forest code) and SQLite implementation.
*   **DELETE IMMEDIATELY:** The heuristic IF/ELSE math in `/api/analyze-audio` and `/api/predict`.
*   **WHY:** Keeping them creates technical debt and prevents streaming adoption. Replace SQLite with PostgreSQL immediately via Docker.

**Phase 2: Plumbing & Transport (Week 1)**
*   Implement the WebSocket ingest in FastAPI (`routes/stream.py`).
*   Implement Redis for buffering chunked frames.
*   Implement the S3 bucket upload mechanism.
*   Update React to stream buffers rather than holding giant Blobs in RAM.

**Phase 3: The Deep Learning Worker Plane (Week 2-3)**
*   Bootstrap the Celery cluster.
*   Wire up `Silero-VAD` and the PyTorch `HuBERT` models inside `ml/pipelines`.
*   Ensure the Celery worker can dequeue a buffered session from Redis, evaluate it via the PyTorch model, and write the score to Postgres.

**Phase 4: Personalization & Analytics (Week 4)**
*   Build the `user_baselines` flow.
*   Launch the Feedback collection UI (thumbs up/down + "What score did you expect?").

---

## Frontend Package README (confidence-speaker directory)

> Source: `confidence-speaker/README.md`

### React + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Babel](https://babeljs.io/) (or [oxc](https://oxc.rs) when used in [rolldown-vite](https://vite.dev/guide/rolldown)) for Fast Refresh
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/) for Fast Refresh

#### React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

#### Expanding the ESLint configuration

If you are developing a production application, we recommend using TypeScript with type-aware lint rules enabled. Check out the [TS template](https://github.com/vitejs/vite/tree/main/packages/create-vite/template-react-ts) for information on how to integrate TypeScript and [`typescript-eslint`](https://typescript-eslint.io) in your project.

---
