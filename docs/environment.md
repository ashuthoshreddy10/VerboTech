# Environment Variables

This document describes the environment variables used by VerboTech in development and production.

## Frontend Variables

The frontend uses Vite environment variables and expects them to be prefixed with `VITE_`.

| Variable | Description | Required | Example |
|---|---|---|---|
| `VITE_FIREBASE_API_KEY` | Firebase project API key for authentication and app initialization | yes | `AIza...` |
| `VITE_FIREBASE_AUTH_DOMAIN` | Firebase auth domain | yes | `verbotech-a6953.firebaseapp.com` |
| `VITE_FIREBASE_PROJECT_ID` | Firebase project ID | yes | `verbotech-a6953` |
| `VITE_FIREBASE_APP_ID` | Firebase application identifier | yes | `1:290443785030:web:...` |

## Backend Variables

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

## Recommended Environment Setup

### Frontend

Create a local environment file in `confidence-speaker`:

```env
VITE_FIREBASE_API_KEY=<your-firebase-api-key>
VITE_FIREBASE_AUTH_DOMAIN=<your-firebase-auth-domain>
VITE_FIREBASE_PROJECT_ID=<your-firebase-project-id>
VITE_FIREBASE_APP_ID=<your-firebase-app-id>
```

### Backend

Save backend runtime configuration in `confidence-backend/.env` or in a secure secrets store:

```env
REDIS_URL=redis://localhost:6379/0
DATABASE_URL=sqlite:///./confidence.db
ENVIRONMENT=development
```

## Secrets Management

- Do not commit `.env` files to source control.
- Use `.gitignore` to exclude local secrets.
- In production, store credentials in a managed secrets service (AWS Secrets Manager, GCP Secret Manager, or similar).

## Notes on Local Defaults

- SQLite is the local default and needs no setup; `docker compose` and every
  deployment use PostgreSQL, which the psycopg 3 driver in `requirements.txt`
  supports out of the box.
- A `postgres://` URL from a managed provider is rewritten onto
  `postgresql+psycopg://` at startup, so it can be pasted unedited.
- `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_RECYCLE` and `DB_CONNECT_TIMEOUT`
  apply to PostgreSQL only and are per process; SQLite ignores them.
- Redis is required for asynchronous worker orchestration and should be available at `REDIS_URL`.

## Future Environment Variables

Future production-ready builds may include:

- `SENTRY_DSN` for crash and error reporting
- `PROMETHEUS_URL` for metrics export
- `FIREBASE_DATABASE_URL` for Firebase-backed session sync
- `MODEL_CACHE_PATH` for storing loaded model weights locally
