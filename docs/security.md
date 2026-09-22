# Security

Security is critical for a platform that processes voice, video, and personalized confidence analytics. This document captures the current security posture and recommended best practices.

## Security Principles

- **Least privilege** — only grant access to required systems.
- **Defense in depth** — combine network, application, and data protections.
- **Secure defaults** — do not assume public trust.
- **Encrypt in transit** and at rest.
- **Validate all inputs** and fail safely.

## Data Privacy

VerboTech handles sensitive session-level metadata and telemetry. Protect user data by:

- storing only derived analytics in production databases
- minimizing raw biometric artifact retention
- applying strict access controls to any stored recordings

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
client IP otherwise, so limits cannot be dodged by never authenticating. The
in-process store is correct for a single backend instance; **once this runs
behind more than one process or replica, back slowapi with Redis**
(`Limiter(storage_uri="redis://...")`) or the limits become per-process
instead of per-account.

### The development bypass token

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

### Still outstanding

- Role-based access control for admin and analytics routes.
- Redis-backed rate limiting once more than one replica runs.
- Revocation checks (a token stays valid for up to an hour after a user is
  disabled; the Admin SDK's `check_revoked` would close that window).

## Worker and Queue Security

- Protect Redis with access credentials and network restrictions.
- Use separate Redis instances for production enqueueing and local development.
- Run Celery workers in isolated compute environments.

## Secret Management

- Never commit `.env` or secret files to Git.
- Use managed secrets services in production.
- Rotate API keys and service credentials regularly.

## Dependency Security

- Periodically audit Python dependencies with `pip-audit`.
- Periodically audit Node dependencies with `npm audit`.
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
