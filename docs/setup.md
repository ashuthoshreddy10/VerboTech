# Setup & Onboarding

This guide helps new engineers get VerboTech running locally and understand the developer workflow.

## Prerequisites

- Windows / macOS / Linux
- Node.js 20.x or newer
- npm 10.x or newer
- Python 3.12 (3.11+ works)
- Git
- Redis for local worker queueing

## Local Environment Setup

### 1. Clone the repository

```bash
git clone https://github.com/ashuthoshreddy10/VerboTech.git
cd VerboTech
```

### 2. Backend setup

```powershell
cd confidence-backend
python -m venv ..\.venv
..\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Frontend setup

```bash
cd ../confidence-speaker
npm install
```

### 4. Redis setup

- Install Redis locally or use Docker.
- Start Redis on `localhost:6379`.

### 5. Environment variables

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

### 6. Verify the install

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

## Running Locally

### Start the backend

```powershell
cd confidence-backend
..\.venv\Scripts\Activate.ps1
..\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

### Start the frontend

```bash
cd ../confidence-speaker
npm run dev -- --host 0.0.0.0
```

### Start the worker

```powershell
cd confidence-backend
..\.venv\Scripts\Activate.ps1
..\.venv\Scripts\python.exe -m celery -A workers.celery_app worker --loglevel=info
```

## Developer Onboarding Instructions

### First day checklist

- [ ] Review `docs/architecture.md`
- [ ] Run the frontend and backend locally
- [ ] Validate WebSocket connectivity and API health
- [ ] Inspect `workers/tasks.py` and `docs/expression-analysis.md`
- [ ] Explore `confidence-speaker/src/utils` for telemetry capture logic

### Recommended workflow

1. Create a feature branch from `main`
2. Run linting and tests locally
3. Open a pull request with summary, architecture impact, and testing notes
4. Seek review from one backend and one frontend engineer

## Key Local Commands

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

## Onboarding Notes for Engineers

- `confidence-backend/main.py` is the gateway entrypoint.
- `workers/tasks.py` contains the core asynchronous scoring workflow.
- `ml/vision/blendshapes.py`, `ml/audio/prosody.py` and `ml/text/lexical.py`
  produce the measured signals; `ml/profile.py` turns them into the report.
- `confidence-speaker/src/screens/` contains the main user experiences.
- `confidence-speaker/src/utils/useAudioPipeline.js` owns microphone capture,
  resampling and the analysis WebSocket. See `docs/audio-pipeline.md` before
  changing anything in that path.

## Notes

- Microphone capture requires a secure context. `http://localhost` qualifies;
  any other host must be served over https, or `getUserMedia` is unavailable.
- Redis is optional locally: with no broker reachable the API scores sessions
  in a thread pool instead of dispatching to Celery.
