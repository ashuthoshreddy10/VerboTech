# VerboTech

![Python 3.13](https://img.shields.io/badge/python-3.13-blue?logo=python)
![React 19](https://img.shields.io/badge/react-19.2.0-61DAFB?logo=react)
![FastAPI](https://img.shields.io/badge/FastAPI-0.135.1-009688?logo=fastapi)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql)
![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis)
![Firebase Auth](https://img.shields.io/badge/Auth-Firebase-FFCA28?logo=firebase)

> VerboTech is an AI interview-coaching platform: record a spoken answer, get a
> confidence score that actually reflects whether you answered the question,
> and come back tomorrow because the app remembers you did.

## What it does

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

## Why this exists

Most "AI interview practice" tools score how you sound and never check what
you said. This one was built specifically to close that gap: a reported bug
where a fluent recitation of an unrelated passage scored 85/100 is what
motivated the relevance-judging pipeline and the score-capping logic described
below — see [`docs/ml-pipeline.md`](docs/ml-pipeline.md) for the full story
and the regression tests that pin it (`tests/test_relevance.py`).

## Architecture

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
(`ml/models/fusion.py`, `ml/README.md`) is untrained and not in this scoring
path — see [Expression Analysis](docs/expression-analysis.md) for why, and
what runs instead.

## Repository layout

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
    tasks.py               The scoring pipeline: VAD -> ASR -> fusion -> relevance -> streak
  ml/
    asr/                   NVIDIA NIM client + local Whisper fallback
    llm/                   assessment.py (relevance+critique), followup.py (conversational mode)
    audio/prosody.py       Pitch (semitones), pace, dynamics - not absolute loudness
    vision/blendshapes.py  Facial behaviour from 52 MediaPipe blendshapes, not raw landmarks
    text/lexical.py        Fillers, hedging, concrete detail, STAR structure - free, from the transcript
    profile.py              Assembles the above into the quantified findings the report shows
    calibration.py          Learned score calibration, gated on real feedback (see below)
    models/                HuBERT audio + TCN vision + fusion head - scaffolded, not trained, not called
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

## Feature status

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

## Quick start

### Backend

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

### Frontend

```bash
cd confidence-speaker
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Then open `http://127.0.0.1:5173/`.

### Full stack with Docker Compose

```bash
cp .env.docker.example .env    # set POSTGRES_PASSWORD and FIREBASE_PROJECT_ID
docker compose up --build
```

Brings up PostgreSQL, Redis, the API, the Celery worker, the hourly reminder
job, and the SPA behind nginx on `http://localhost:8080`. Compose refuses to
start without `POSTGRES_PASSWORD` rather than booting a blank-password
database.

### Testing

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

## Documentation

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

## What's next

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
