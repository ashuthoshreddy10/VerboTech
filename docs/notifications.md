# Notifications & Session Replay

The two halves of the retention loop: a reason to come back, and a way to be
reminded.

## Session replay

After a scored session the Feedback screen plays the take back with the
transcript highlighting in time. Clicking a word seeks to it.

**The audio never leaves the browser.** `useAudioPipeline` retains the same
16 kHz float32 frames it streams to the server, `wavEncoder.js` turns them into
a WAV Blob, and the Feedback screen plays that Blob from an object URL. There
is no upload, no storage, and no retention policy to get wrong - which is what
`docs/security.md` asks for when it says to minimise raw biometric artifact
retention.

The trade-off is honest and worth stating: a session is replayable only while
its Feedback screen is open. This is a review tool, not an archive. Retention
is capped at `MAX_REPLAY_SECONDS` (300s) so a long session cannot balloon
browser memory.

Word timings come from the ASR provider (`word_timestamps=True` in
`local_whisper.py`). Words Whisper was unsure of - confidence below 0.5 - are
underlined in amber, which is a useful signal in itself: a word the recogniser
barely caught is often one that was mumbled.

## Push reminders

### Why Web Push

No third-party sending service, no deliverability reputation to maintain, and
no email address on file. The only setup is a VAPID keypair.

### Setup

```bash
python -m jobs.generate_vapid_keys      # or: docker compose run --rm api python -m jobs.generate_vapid_keys
```

Put the output in `confidence-backend/.env`. The public key is handed to every
browser that subscribes and is not secret; the private key signs those
subscriptions. **Rotating the private key invalidates every existing
subscription** and forces users to grant permission again.

Leaving both empty disables notifications cleanly - the UI hides the control
and the job exits without sending.

### When a reminder fires

A notification is sent only when **all** of these hold:

| Condition | Why |
|---|---|
| The user explicitly subscribed | Permission is never requested on load |
| Local time is 18:00-22:00 | `REMINDER_START_HOUR` / `REMINDER_END_HOUR`; no 3am buzzing |
| They have not practised today | Nothing at risk means nothing to say |
| They were not already nudged today | One per local day, tracked per subscription |

The window is evaluated in **the user's** timezone, captured at subscribe
time. That is why the job runs hourly: each pass catches whichever timezones
have just entered their evening.

A reminder that fires when there is nothing to defend trains people to turn
notifications off - and once a browser permission is denied, it is never
requested again. That is the reasoning behind every condition above.

### Running the job

```bash
python -m jobs.send_reminders --dry-run   # report who would be nudged
python -m jobs.send_reminders             # send
```

Schedule it hourly one of three ways:

- **Docker** - the `reminders` service in `docker-compose.yml` already loops hourly.
- **cron** - `0 * * * * cd /app && python -m jobs.send_reminders`
- **Celery Beat** - schedule `workers.tasks.send_streak_reminders`.

### Endpoint lifecycle

A push service replying `404` or `410` means the browser dropped the
subscription (cleared site data, uninstalled). Those rows are deleted rather
than retried. An endpoint that fails `MAX_PUSH_FAILURES` times consecutively
is dropped too.

### What cannot be tested automatically

Headless Chromium refuses notification permission, so the browser half - the
permission prompt and the rendered notification - has to be checked by hand.
Everything the server is responsible for is covered by
`tests/test_push_delivery.py`, which runs a real mock push service and asserts
the request arriving at it is AES128GCM ciphertext carrying a VAPID
`Authorization` header.
