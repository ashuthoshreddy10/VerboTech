# Deployment

This document outlines the recommended production deployment strategy for VerboTech, including environment topology, containerization, scaling, monitoring, and CI/CD.

## Production Architecture

VerboTech splits into two production services:

1. **Frontend** — static React assets served from a CDN or edge host.
2. **Backend** — FastAPI gateway with Celery workers and persistent storage.

**Recommended production components**

- Frontend: Vercel, Netlify, or Cloudflare Pages
- Backend: Render, Fly.io, AWS ECS / Fargate, or Google Cloud Run
- Database: PostgreSQL
- Broker: Redis (managed service)
- Logging/monitoring: Datadog / New Relic / Prometheus + Grafana

## Deployment Topology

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

  FE -->|REST/WebSocket| API
  API -->|Queue| Redis
  Worker -->|Read/Write| PG
  API -->|Metadata| PG
```

## Production Deployment Instructions

### Option 1: Docker + Docker Compose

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

### Pointing at managed PostgreSQL

Paste the provider's connection string unedited. Heroku, Render, Railway and
Supabase issue `postgres://` URLs, which SQLAlchemy 2 rejects, and a bare
`postgresql://` URL resolves to psycopg2, which this project does not install.
`db.py` rewrites both onto `postgresql+psycopg://` at startup.

Tune the pool to the instance: `DB_POOL_SIZE` (default 10) and
`DB_MAX_OVERFLOW` (20) are per process, so the ceiling is roughly
`(pool + overflow) x api replicas + worker concurrency`. Keep that comfortably
under the server's `max_connections` — a small managed instance often allows
only 20-100 — or add PgBouncer.

### Schema management

`init_db()` runs at API startup and applies the Alembic migrations in
`migrations/versions/`, on both SQLite and Postgres. Copy the database before
updating: older code refuses to start on a newer database.

### Invited trial

The server only admits invited people unless `INVITE_ONLY=false`. Set `ADMIN_EMAILS`
to your own sign-in address before starting, or you lock yourself out. Then invite
people at `/pilot`. See [invited-pilot-plan.md](invited-pilot-plan.md) for the whole
process and for rolling back.

### Option 2: Managed Hosting

- Frontend: Vercel. Import the repository, set **Root Directory** to
  `confidence-speaker`, and add the `VITE_FIREBASE_*` variables plus
  `VITE_BACKEND_URL`, the public `https://` address of the backend. Add the Vercel
  address to the backend's `CORS_ALLOW_ORIGINS`. Until a backend answers, the site
  tells visitors that practice is unavailable. Never put a secret in a `VITE_`
  variable: those are published inside the site.
- Backend: deploy `confidence-backend` on Render or Cloud Run with `uvicorn main:app`
- Workers: deploy as separate worker services using the same `confidence-backend` image
- Redis: use managed Redis (e.g. AWS ElastiCache, Redis Cloud)
- Database: use managed PostgreSQL for reliability

### Option 3: Your own Windows PC, for a few testers

Free, and only online while the PC is on. Not for a real launch: Tailscale's
free plan is for non-commercial use.

1. Install [Tailscale](https://tailscale.com/download) and sign in.
2. Double-click `share-with-testers.cmd`. The first time, open the link it prints
   and allow Funnel. It ends with `Online at https://...ts.net`.
3. In Vercel, set `VITE_BACKEND_URL` to that address and redeploy. The address
   stays the same, so this is needed once.

The script always turns consent and the invitation check on, stops if nobody could
get in, disables the test sign-in, accepts browser
requests only from the live site, and uses port 8010, so a development server on
8000 is never made public. Keep the laptop lid open: closing it still sleeps the PC.

## Build and Release Workflow

1. Build frontend artifacts
   - `cd confidence-speaker && npm ci && npm run build`
2. Build backend container
   - `cd confidence-backend && docker build -t verbo-backend .`
3. Deploy backend and worker services separately
4. Connect backend to managed Redis and PostgreSQL
5. Validate the `/health` endpoint and WebSocket flow

## CI

`.github/workflows/ci.yml` runs on every pull request: the backend tests on both
SQLite and PostgreSQL, the frontend lint, tests and build, and a check for known
vulnerabilities. Make these checks required on `main` in the repository settings.

## Backups

Every backup is read back before it is kept. They hold personal data: keep them
private, and copy them to a second place, because one on the same disk is lost with it.

**SQLite.** The API makes one a day in `confidence-backend/backups`.

```bash
python -m jobs.backup                  # make one now
python -m jobs.backup --list
python -m jobs.backup --restore FILE   # stop the API first
```

**PostgreSQL in Docker.** The `backup` service makes one a day in `./backups`.

```bash
docker compose exec backup sh /ops/pg-backup.sh now
docker compose stop api worker reminders
docker compose exec backup sh /ops/pg-backup.sh restore /backups/FILE.dump
docker compose start api worker reminders
```

Both restores save the current database first. A managed PostgreSQL has its own
backups; turn those on instead.

After restoring an older copy, delete again any account removed since it was made.

## Monitoring

- `GET /health` reports the database, the speech model and the AI model.
- Phone alerts: run `python -m jobs.setup_alerts` once. Each new problem sends one
  short message naming where it failed, never user data. Browser crashes are included.
- Set `SENTRY_DSN` for full crash reports.
- `.github/workflows/uptime.yml` checks the site every hour and GitHub emails you
  when it fails. Set the repository variable `BACKEND_URL` to include the server.
  GitHub pauses schedules after 60 days without a commit.
- Set `LOG_FORMAT=json` for log collection.
- `/pilot` shows how many answers were scored, how long people waited and why any
  failed. Queue length is not measured.

Go through [launch-checklist.md](launch-checklist.md) before going live.

## Performance Optimization

- Serve frontend statically from edge CDN.
- Enable HTTP/2 and TLS termination at the load balancer.
- Use a managed Redis for low-latency queueing.
- Consider model distillation or ONNX export for inference.
- Cache static metadata and session lookup queries.

## Troubleshooting

### Common issues

- `WebSocket failed to connect`
  - verify backend host, CORS config, and firewall rules.
- `Celery worker not processing tasks`
  - verify `REDIS_URL`, worker logs, and queue status.
- `Database connection refused`
  - verify `DATABASE_URL` and database readiness.
- `Static frontend assets missing`
  - confirm frontend build output and deployment path.

### Debugging checklist

1. Confirm backend reachable at `http://<host>:8000/`
2. Confirm Redis is reachable from backend and worker
3. Confirm worker logs show `process_multimodal_session` execution
4. Validate `POST /api/sessions` and `GET /api/sessions/{user_id}`

## Production Hardening

- Use secrets management for all keys and database credentials.
- Enforce HTTPS across all endpoints.
- Apply rate limiting to the gateway.
- Separate analytics storage from operational storage.
- Add feature flags for experimental ML pipelines.
