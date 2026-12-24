# Security

Security is critical for a platform that processes voice, video, and personalized confidence analytics. This document captures the current security posture and recommended best practices.

## Security Principles

- **Least privilege** — only grant access to required systems.
- **Defense in depth** — combine network, application, and data protections.
- **Secure defaults** — do not assume public trust.
- **Encrypt in transit** and at rest.
- **Validate all inputs** and fail safely.

## Data Privacy

| Data | Where it goes | How long |
|---|---|---|
| Audio | Streamed for scoring, held in memory or the queue | At most about an hour. Never saved |
| Camera pictures | Never leave the browser | - |
| Remembered claims, reasoning maps, alternatives, exercises | Database | Same as transcripts, or until the user deletes them |
| Speaking averages | Database | Until the report or account is deleted |
| Transcripts and reports | Database | `TRANSCRIPT_RETENTION_DAYS`, 365 by default |
| Scores | Database | Until the user deletes them |
| Resume and job post | One AI request | Not stored. The questions written from them are |

- With `REQUIRE_CONSENT=true` the server refuses audio until the user accepts the
  current notice and confirms they are 18 or over.
- Users can export or erase everything from the Account page.
- Users can turn off camera analysis (the server then drops those numbers), turn
  off claim memory (which erases it) and choose a shorter retention.
- Numbers describing a face are personal data, even without pictures. They are
  never scored, never used to recognise anyone, and only averages are stored.
- A group coordinator sees scores and skill averages since the member joined,
  never transcripts, and only scores the server calculated.
- Text from users is passed to the AI inside marked blocks and treated as data. A
  rewritten answer containing a number the user never said is rejected.

## API Security

### Authentication (implemented)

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
| Everything else under `/api` | Auth required; limits in [api.md](api.md) |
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

### Rate limiting (implemented)

`rate_limit.py` keys HTTP limits by authenticated uid where available and by
client IP otherwise, so limits cannot be dodged by never authenticating. Counters
live in Redis when `REDIS_URL` is set, so they hold across replicas.

### The development bypass token

`AUTH_DEV_BYPASS_TOKEN` makes one fixed token value authenticate as a stub
user. It exists so `tests/test_stream_e2e.py` can drive a live server without
creating throwaway Firebase accounts on every run.

**It must never be set in a production environment.** It is deliberately
absent from `.env.example` so it cannot be copied into a real deployment by
accident, and **the server refuses to start with it** unless `ENVIRONMENT` is
`test` or `development`. Unset counts as production.

### Invitations (implemented)

`access.py` decides who may use the app, on every request and when a recording
starts. It is on unless switched off, so a forgotten setting closes the site and
does not open it. Only a confirmed email address counts. Someone with an unconfirmed
address is told to confirm it, never whether that address was invited. People whose
access ended can still export and delete their data.

`usage.py` keeps counts, outcomes and waiting times for 90 days: no answers,
questions or scores. They are part of a person's export and deletion.

### Feedback integrity

`POST /api/feedback` accepts only a rating of the caller's own stored session. The
AI score is read from the database, one rating counts per session, every change is
kept in `feedback_events`, and one person's share of calibration is capped.

### Still outstanding

- A full Content-Security-Policy for scripts. The current one blocks plugins,
  foreign frames and `<base>` changes. Limiting script sources has to be tried
  with real Google sign-in first, or it can lock everyone out.
- An independent penetration test.
- A sign-in token stays valid for up to an hour after a Firebase account is
  disabled. Removing the person from the trial works on their next request; a
  recording already running can go on for up to 15 minutes.
- Limits on open streams are counted per server process.
- The camera feature loads its code from jsDelivr and its model from Google, so
  those companies see the visitor's network address when it is used.
- An early database with 3 sessions is still in the public Git history. Removing it
  means rewriting history.

## Worker and Queue Security

- Protect Redis with access credentials and network restrictions.
- Use separate Redis instances for production enqueueing and local development.
- Run Celery workers in isolated compute environments.

## Secret Management

- Never commit `.env` or secret files to Git.
- Use managed secrets services in production.
- Rotate API keys and service credentials regularly.

## Dependency Security

- CI runs `pip-audit` and `npm audit` on every pull request.
- Keep `requirements.txt` and `package.json` dependencies up to date.

## Secure Deployment Recommendations

- Use managed PostgreSQL and Redis services if possible.
- Follow cloud provider best practices for network segmentation.
- Configure firewall rules to isolate backend and worker traffic.
- Keep infrastructure as code declarative and version controlled.

## Logging and Incident Response

- Log security-related events explicitly (authentication, failed requests, suspicious WebSocket behavior).
- Use centralized logging for rapid incident analysis.
- Track and alert on application errors and worker failures.

## Threat Model Considerations

- **Malicious payloads** — sanitize JSON input and binary payloads.
- **Session hijacking** — protect WebSocket connections with token auth.
- **Data leakage** — avoid exposing internal model details in responses.
- **Infrastructure compromise** — rely on least privilege service credentials.
