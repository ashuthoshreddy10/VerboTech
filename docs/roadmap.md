# Roadmap

This roadmap outlines strategic product and technical milestones for VerboTech.

## Phase 1 — Foundation

- Establish browser-based audio + vision telemetry capture.
- Implement FastAPI gateway and Celery worker architecture.
- Build the initial confidence scoring pipeline. (The HuBERT/TCN fusion
  network scaffolded here was never trained and has since been removed in
  favour of measured signals; see `docs/expression-analysis.md`.)
- Deliver session history, feedback capture, and user profile capabilities.
- Validate local development flow and document the architecture.

## Phase 2 — Production Hardening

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

## Phase 3 — AI Maturity

- Replace heuristic calibration with learned score normalization.
- Add semantic transcription analysis and speaking structure feedback.
- Add support for multi-language confidence modeling.
- Develop model explainability outputs for each session.
- Introduce adaptive personalization and baseline drift tracking.

## Retention (P1) — delivered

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

## Phase 4 — Growth and Differentiation

- Add team analytics and cohort performance dashboards.
- Support enterprise-grade admin controls and audit logging.
- Add mobile-first capture experiences and offline mode.
- Add integrations with calendar, learning management, and hiring platforms.

## Prioritized Technical Initiatives

1. **Production-grade deployment** — PostgreSQL is in place; managed Redis and
   a real migration tool (Alembic, for the destructive changes the additive
   path in `db.py` deliberately does not cover) are the remaining pieces.
2. **Observability** — expose metrics for queue latency, inference duration, and session quality.
3. **Secure auth** — enforce token-based access for both REST and WebSocket APIs.
4. **Model pipeline refinement** — move from heuristic score adjustments to model-driven calibration.
5. **Developer experience** — add CI/CD, tests, and developer onboarding documentation.

## Long-Term Vision

- VerboTech becomes the platform for actionable speaking feedback at scale.
- The platform supports live coaching, interview training, and executive presence analytics.
- The underlying multimodal pipeline evolves into a general-purpose confidence and engagement engine.
- The product delivers measurable improvement across public speaking, sales, and leadership training.
