# Environment Variables

`confidence-backend/.env.example` and `.env.docker.example` are the templates.
This page lists what you need to decide; tuning values not listed here have
working defaults and are explained in the template.

## Frontend (build time)

| Variable | Needed | Meaning |
|---|---|---|
| `VITE_FIREBASE_API_KEY`, `VITE_FIREBASE_AUTH_DOMAIN`, `VITE_FIREBASE_PROJECT_ID`, `VITE_FIREBASE_APP_ID` | yes | Firebase web config. Public by design |
| `VITE_SUPPORT_EMAIL` | **before launch** | Contact address on the privacy and terms pages. They show a placeholder without it |
| `VITE_BACKEND_URL` | if the API is on another origin | API address |

## Backend: needed in production

| Variable | Meaning |
|---|---|
| `FIREBASE_PROJECT_ID` | Without it every token is rejected |
| `DATABASE_URL` | PostgreSQL. SQLite is for local work only |
| `REDIS_URL` | Task queue and shared rate limits |
| `CORS_ALLOW_ORIGINS` | Your real site address |
| `REQUIRE_CONSENT` | `true`. It is `false` by default outside Docker |
| `INVITE_ONLY` | Only invited people get in. **On unless set to `false`**, or unless `ENVIRONMENT` is `test` or `development` |
| `ADMIN_EMAILS` | Addresses, comma separated, that may use the app and invite others at `/pilot`. Empty means nobody can invite from the site |
| `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | Any OpenAI-compatible service. Or use `NVIDIA_LLM_API_KEY` and `NVIDIA_LLM_MODEL` for NVIDIA |

Without a working LLM, answers are still scored, but nothing checks whether they
addressed the question, and interviews fall back to library questions.

## Backend: optional

| Variable | Default | Meaning |
|---|---|---|
| `NVIDIA_LLM_FALLBACK_MODELS` | a smaller model | Tried when the main model has been retired |
| `LLM_EXTRA_BODY` | empty | JSON merged into each LLM request |
| `LLM_STARTUP_CHECK` | `true` | Check the model at startup |
| `NVIDIA_NIM_ASR_URL` | empty | Remote speech recognition. Empty uses local Whisper |
| `WHISPER_MODEL`, `WHISPER_LANGUAGE` | see template, `en` | Local speech recognition |
| `WHISPER_NUM_WORKERS` | `0` | Recordings transcribed at once. `0` means one per four processor threads, at most three |
| `WHISPER_MULTILINGUAL_MODEL` | `small` | For answers in other languages. About 480 MB, downloaded on first use |
| `ENVIRONMENT` | `production` | Name in error reports; also guards the test sign-in and the invitation check |
| `JUDGE_TIMEOUT_SEC`, `CLAIMS_TIMEOUT_SEC`, `REASONING_TIMEOUT_SEC`, `ARENA_TIMEOUT_SEC`, `QUESTION_TIMEOUT_SEC`, `BILINGUAL_TIMEOUT_SEC` | `35`, `30`, `40`, `60`, `20`, `50` | Longest wait for each kind of AI call |
| `INFORMED_FOLLOWUP_TIMEOUT_SEC` | `25` | How long a follow-up waits for memory and gaps before using the plain one |
| `CALIBRATION_MAX_PER_USER` | `5` | Ratings one person can add to calibration |
| `PILOT_MAX_MEMBERS` | `50` | Most people who can be in the trial at once |
| `BENCHMARK_RATERS` | empty | User ids allowed to rate, besides people invited as raters |
| `TRANSCRIPT_RETENTION_DAYS` | `365` | The API then erases transcripts and reports, checking hourly. `0` keeps them |
| `SENTRY_DSN`, `SENTRY_TRACES_SAMPLE_RATE` | empty, `0` | Error tracking. Request bodies, users and variables are not sent |
| `ALERT_URL` | empty | ntfy topic or Discord webhook told about each new error, at most once an hour each. `python -m jobs.setup_alerts` makes one |
| `ALERT_LABEL` | `Server` | Name at the start of each alert, to tell servers apart |
| `AUTO_BACKUP` | `true` | Daily backup of a SQLite database by the API |
| `BACKUP_DIR` | `backups` beside the database | Where SQLite backups go |
| `BACKUP_PATH` | `./backups` | Docker only: host folder for PostgreSQL backups |
| `BACKUP_KEEP_DAYS` | `14` | Older backups are deleted. The privacy notice states 14 |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | empty | Reminders. Create with the job in `jobs/` |
| `RELEVANCE_MIN_CAP`, `RELEVANCE_FULL_AT` | `20`, `85` | See [ml-pipeline.md](ml-pipeline.md) |

`AUTH_DEV_BYPASS_TOKEN` turns off authentication for one token value. The server
refuses to start with it unless `ENVIRONMENT` is `test` or `development`.

Never commit a filled-in `.env`.
