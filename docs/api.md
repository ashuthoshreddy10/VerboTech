# API Reference

Every endpoint except `GET /` and `GET /health` needs a Firebase ID token:

```
Authorization: Bearer <id token>
```

The caller's identity always comes from that token. A `user_id` in a body or
path is never trusted. FastAPI serves the exact request and response schemas at
`/docs` on a running server; this page covers what each endpoint is for.

Errors are `{"detail": "..."}` with a normal HTTP status. Limits are per account
and answer `429` when exceeded.

## Health

| Endpoint | Returns |
|---|---|
| `GET /` | A fixed message |
| `GET /health` | `database`, `vad_model` and `llm` status. Point uptime monitoring here: `llm` stops saying `ok` when the configured model has been retired or the key is rejected |

## Practice

| Endpoint | Limit/min | Purpose |
|---|---|---|
| `GET /api/questions` | 60 | The question library |
| `GET /api/daily` | 60 | Today's challenge |
| `GET /api/streak` | 60 | Current streak |
| `POST /api/resume/parse` | 10 | Upload a PDF (`file`), get its text. Nothing is stored |
| `POST /api/interviews` | 6 | Write a tailored interview. The resume and job post are used once and not stored |
| `GET /api/interviews` | 60 | Interviews created so far |
| `POST /api/follow-up` | 10 | The next question. With `session_id` it can use claim memory and reasoning gaps; `persona` sets the interviewer. Returns `question` (`null` is normal) and `reason`: `memory`, `gap` or `answer` |
| `POST /api/improve-answer` | 10 | A stronger version of an answer, with `[gaps]` for facts the speaker did not give |

`POST /api/interviews` body: `role` (required), `company`, `level`,
`interview_type` (`mixed`, `behavioral`, `technical`, `hr`), `resume`,
`job_description`, `count` (3 to 8). `tailored: false` in the reply means the AI
was unavailable and library questions were used instead.

## Reports and progress

| Endpoint | Limit/min | Purpose |
|---|---|---|
| `GET /api/sessions/{user_id}` | 60 | Own history. `403` for anyone else's id |
| `GET /api/reports/{session_id}` | 60 | One stored report. `404` if it is not yours |
| `DELETE /api/reports/{session_id}` | 30 | Delete it |
| `GET /api/insights` | 60 | Skill averages, weakest skill, and what to practise next |
| `POST /api/feedback` | 30 | The user's own rating: `session_id`, `perceived_score`. The AI score is read from the database; one in the request is ignored |
| `POST /api/sessions` | 30 | Fallback save, used only when the scorer could not write the session. Marked `client`, so it never counts in a group dashboard |

## Interview intelligence

| Endpoint | Limit/min | Purpose |
|---|---|---|
| `POST /api/sessions/{id}/analysis` | 20 | Reasoning graph, and links to earlier claims. Slow the first time, stored after |
| `POST /api/sessions/{id}/arena` | 6 | Up to six honest alternatives judged beside the original. `503` if the model is unavailable |
| `GET /api/claims` | 60 | What is remembered, and how it relates |
| `POST /api/claims/links/{id}` | 30 | `outcome`: `compatible`, `current`, `earlier` or `dismiss`; optional `clarification` |
| `DELETE /api/claims/{id}` | 60 | Forget one |
| `GET /api/twin` | 30 | Speaking habits with sample sizes |
| `GET /api/readiness` | 30 | Five dimensions with ranges, and ladder levels |
| `GET`, `POST /api/preferences` | 60, 20 | `allow_visual`, `remember_claims`, `retention_days` |

## Exercises

| Endpoint | Limit/min | Purpose |
|---|---|---|
| `GET /api/training/options` | 60 | Interviewers, languages, intensities |
| `POST /api/training` | 10 | Start: `kind` is `recovery`, `ladder`, `transfer`, `zero_cue` or `bilingual` |
| `GET /api/training`, `GET /api/training/{id}` | 60 | Past runs, one run |
| `POST /api/training/{id}/clarify` | 20 | Ask the zero-cue interviewer something |
| `POST /api/training/{id}/answer` | 20 | `turn` and either `session_id` (recorded) or `text` (typed). Returns the next question, or the result |
| `DELETE /api/training/{id}` | 30 | Delete |

A recorded answer must carry `question_id` `{run id}:{turn}`, or it is refused.
`GET /api/benchmark/next` and `POST /api/benchmark/{item}` exist only for raters,
and only for the answers assigned to them; everyone else gets `404`. See
[scoring.md](scoring.md).

## Invited trial

When the trial is on, everything except the first row and the account routes for
export and deletion answers `403` to people who are not invited.

| Endpoint | Purpose |
|---|---|
| `GET /api/pilot/access` | Whether the caller may use the app, and why not |
| `GET`, `POST /api/pilot/feedback` | Read (admin) or send feedback |
| `GET`, `POST /api/pilot/members`, `POST /api/pilot/members/remove` | Admin: see, invite, remove |
| `GET /api/pilot/health` | Admin: counts, waits and failures. No answers or scores |

Admin routes answer `404` to everyone else.

## Groups

| Endpoint | Limit/min | Purpose |
|---|---|---|
| `POST /api/cohorts` | 10 | Create a group |
| `GET /api/cohorts` | 60 | Groups you run and groups you are in |
| `POST /api/cohorts/join` | 5 | Join with a code. The low limit stops code guessing |
| `DELETE /api/cohorts/{id}/membership` | 10 | Leave |
| `DELETE /api/cohorts/{id}` | 10 | Delete (owner only) |
| `GET /api/cohorts/{id}/dashboard` | 30 | Member progress (owner only) |

The dashboard returns names, counts, scores and skill averages since each member
joined. It never returns transcripts, questions or coaching.

## Account

| Endpoint | Limit/min | Purpose |
|---|---|---|
| `GET /api/account/consent` | 60 | Whether the current notice was accepted |
| `POST /api/account/consent` | 10 | Accept it: `version`, `is_adult` |
| `GET /api/account/export` | 5 | Everything held about the caller |
| `DELETE /api/account` | 3 | Erase it all |

With `REQUIRE_CONSENT=true` the stream refuses to start until consent is given.

## Reminders

`GET /api/push/public-key`, `GET /api/push/status`, `POST /api/push/subscribe`,
`POST /api/push/unsubscribe`, `POST /api/push/test`. See
[notifications.md](notifications.md).

## Stream: `/ws/stream/{session_id}`

1. Send a `hello` first. Nothing else is accepted before it.

   ```json
   {"type": "hello", "id_token": "...", "sample_rate": 16000, "format": "f32", "channels": 1, "tz_offset": 330}
   ```

2. Send audio as binary frames. In video mode, send face measurements as
   `{"type": "tensor", "data": ...}`. Images are never sent.
3. The server sends `live_vad` updates and `heartbeat`s.
4. Finish:

   ```json
   {"action": "finish", "mode": "voice", "question_prompt": "...", "session_meta": {}}
   ```

   In `finish`, a `language` other than `en` returns a transcript and no
   score.

5. The server sends `analysis_started`, then the scored result.

**After a dropped connection**, connect again with the same `session_id`, say
`hello`, and send the whole recording from the start: each connection begins with an
empty buffer. If the drop came after `finish`, ask
`GET /api/recordings/{session_id}`, which answers `working`, `done` with the stored
session, or `unknown`. A recording is scored once; finishing it twice returns
`already_sent`.

| Close code | Meaning |
|---|---|
| `4401` | Missing or invalid token |
| `4403` | Consent has not been given |
| `4410` | Not invited, or no longer |
| `4429` | Too many streams for this account |

`tests/test_stream_e2e.py` is a complete working client.
