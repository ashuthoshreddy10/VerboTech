# VerboTech

![Python 3.13](https://img.shields.io/badge/python-3.13-blue?logo=python)
![React 19](https://img.shields.io/badge/react-19.2.0-61DAFB?logo=react)
![FastAPI](https://img.shields.io/badge/FastAPI-0.135.1-009688?logo=fastapi)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql)
![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis)
![Firebase Auth](https://img.shields.io/badge/Auth-Firebase-FFCA28?logo=firebase)

> Practise the interview you are about to have. Add the job post and your
> resume, answer out loud, and see exactly what to change.

## What it does

- **Interviews about your own experience.** Questions are written from the resume
  and job post, read aloud, and followed up based on what you say.
- **A score that checks the content.** If you answer a different question, however
  smoothly, the score is limited and the report says why.
- **One thing to fix next**, plus separate scores for content, communication and
  delivery, each with a range and your own words as evidence.
- **A map of your reasoning** that shows which claims have no support, and asks
  about the biggest gap.
- **Memory across interviews.** If two answers tell the same project differently,
  it asks which is right. It never calls it a lie.
- **Exercises** for being challenged, harder and harder questions, unfamiliar
  situations, an interviewer with no reactions, and going from your own language
  to English.
- **A stronger version of your answer** that marks missing facts as gaps instead of
  inventing them.
- **Progress.** A readiness profile, your speaking habits, stored reports, trends against your own baseline, a daily
  challenge, streaks and reminders.
- **Groups** for classes and placement cells: a join code, a progress dashboard
  and CSV export, without exposing anyone's transcripts.
- **Privacy.** Audio is never saved and camera pictures never leave the device.
  Users can export or erase everything.

Scores have not yet been validated against human coaches. See the
[launch checklist](docs/launch-checklist.md) for that and everything else to do
before going live.

## Why this exists

Most "AI interview practice" tools score how you sound and never check what
you said. This one was built specifically to close that gap: a reported bug
where a fluent recitation of an unrelated passage scored 85/100 is what
motivated the relevance-judging pipeline and the score-capping logic described
below. See [`docs/ml-pipeline.md`](docs/ml-pipeline.md) for the full story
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
(`ml/README.md`) was never trained and never called, and has been removed
rather than left implying a capability the system did not have — see
[Expression Analysis](docs/expression-analysis.md) for what runs instead.

## Repository layout

```text
confidence-backend/
  main.py               FastAPI app: REST endpoints, WebSocket stream, auth wiring
  db.py                 SQLAlchemy models, PostgreSQL/SQLite engine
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
  intelligence/           Reasoning maps, claim memory, arena, exercises, habits, languages
  migrations/             Alembic schema versions, applied at startup
  evals/                  Live-model checks and benchmark answers, separate from the tests
  data/questions_seed.json  The practice question bank (68 prompts, 10 categories)
  routes/                 account (consent, export, erase), practice (interviews, reports), cohorts
  insights.py             Per-skill scores, weakest skill, next step
  tests/                  Unit and integration tests, and a live-server stream test

confidence-speaker/
  src/screens/            Landing, Dashboard, InterviewSetup, PracticeFlow, Speaking,
                          Feedback, History, Trends, Cohorts, Account, Privacy, Terms
  src/components/         AppShell, ConsentGate, AnswerReport, SessionReplay, shared ui
  src/utils/              Audio capture and streaming, face measurement, API client
  public/sw.js            Service worker for reminders

.github/workflows/ci.yml Tests, lint, build and vulnerability checks
docker-compose.yml       PostgreSQL, Redis, API, Celery worker, reminder job, nginx-served SPA
ml/README.md             The original ML architecture blueprint this pipeline was built from
```

## Feature status

See [`docs/roadmap.md`](docs/roadmap.md)
for what is genuinely still open.

**Security (P0) — done.** Every endpoint that reads/writes user data or spends
money on an LLM call requires a verified Firebase ID token; a client-supplied
`user_id` is never trusted for identity. The WebSocket is gated the same way,
with per-account concurrency limits. Rate limiting is Redis-backed when
available so limits hold across replicas. Details are in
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

### Invited trial

The server admits only invited people unless `INVITE_ONLY=false`. For local work set
`ENVIRONMENT=development`, or put your own address in `ADMIN_EMAILS`. See
[docs/invited-pilot-plan.md](docs/invited-pilot-plan.md).

### Testing

Details: [docs/testing.md](docs/testing.md).

```bash
./run_tests.sh                                # backend, about a minute
cd confidence-speaker && npm run lint && npm test && npm run test:browser && npm run build
```

The backend suite covers VAD and ASR behavior, the scoring pipeline, auth, rate limiting,
streaks, push delivery (against a real mock push service with genuine
VAPID/AES128GCM crypto), the relevance/critique LLM contract, conversational
follow-up generation, database portability, and the expression-analysis
modules - including invariance tests (rotating the head must not change what
an expression measures; register must not change what pitch variability
measures) and a calibration test that catches a fit which wins on error by
flattening every score toward the mean. Running
`python -m unittest discover -s tests -t .` from `confidence-backend` with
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
- [Launch Checklist](docs/launch-checklist.md) — what is left before real users
- [Roadmap](docs/roadmap.md) — what's shipped vs. genuinely still open
- [Contributing](docs/contributing.md)

Start with `docs/architecture.md` for the full picture; `docs/README.md` is
the documentation hub if you want the complete index.
