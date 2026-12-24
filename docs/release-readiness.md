# Release Readiness, version 5.0

Checked on 24 December 2026, on one Windows PC. "Live" means the real language
model and real speech recognition. "Tests" use a scripted model and prove only
that the software behaves.

**Verdict: the software is ready for a small invited trial once the
[hands-on checks](testing.md#checks-that-need-a-person) pass. Not ready for public
launch or for any claim of accuracy.** The blockers are at the end.

## The ten features

| # | Feature | Status | Evidence | What is not proven |
|---|---|---|---|---|
| 1 | Reasoning graph and gap finder | Implemented, needs live-model validation | Tests; live on synthetic answers | Whether people agree with the gaps it finds |
| 2 | Claim memory | Implemented, needs live-model validation | Tests; live: a contradiction found from two recordings, asked about, explained, and erased with its report | How often it misses or wrongly raises one |
| 3 | Answer arena | Implemented, needs live-model validation | Tests; live | Whether its ranking matches people's. Writer and judge are the same model |
| 4 | Recovery exercise | Implemented, needs live-model validation | Tests; live, with an interruption during a recording | That the recovery score measures recovery |
| 5 | Challenge ladder | Implemented, needs live-model validation | Tests; live: went up after good answers and down after weak ones | Question difficulty is assumed, not calibrated |
| 6 | Skill transfer | Implemented, needs live-model validation | Tests; live | That practice here helps in a real interview |
| 7 | Speaking habits | Fully implemented and tested | Statistics, no model judgement. Tests with known patterns and with pure noise | Usefulness to real people |
| 8 | Own language to English | **Partially implemented** | Live with typed Telugu and Hindi | Speech recognition in these languages has never been run. Nine other languages are untested |
| 9 | Interviewer with no reactions | Implemented, needs live-model validation | Tests; live | Quality of its replies over many people |
| 10 | Readiness profile | Implemented, needs live-model validation | Tests; live | **Agreement with human interviewers: no human ratings exist** |

## Test results

| Check | Result |
|---|---|
| Backend tests, SQLite | 388 of 388 |
| Backend tests, PostgreSQL 19 | 388 of 388. CI uses PostgreSQL 16 |
| Website tests, with accessibility rules and contrast in both themes | 29 of 29 |
| Browser tests, real Chrome with a pretend microphone and a simulated server | 29 of 29 |
| Every page in both themes, at computer and phone width, with accessibility rules | 100 views. Two problems found and fixed |
| Live workflows through a running server | All 13 passed, but not in one run. With everything running at once the AI service timed out on one, and the three memory steps hit the recording limit; each passed when run alone |
| Live checks of single AI calls | 32 of 32 |
| Recording through the site against the real server, with the connection cut twice | The whole answer arrived, word for word the same as without the cut. Pretend microphone |
| Upgrade of a copy of the existing database to version 0003 | 68 sessions kept, scores unchanged |
| Previous version started on the upgraded database | Refuses to start, as expected. Roll back with the copy made before updating |
| Upgrade from the old schema on PostgreSQL | Works |
| `pip-audit`, `npm audit` | No known vulnerabilities |

Live scores for spoken synthetic answers, showing that content now decides:

| Answer | Version 2 | Version 1 |
|---|---|---|
| Strong story | 92 | 87 |
| Same quality, learner English | 86 | 86 |
| Direct style | 87 | 85 |
| Short and complete | 84 | 88 |
| Incomplete | 50 | 80 |
| Fluent self-praise, no story | 24 | 29 |

These are a handful of answers written by us. They are not a benchmark.

## Security

| Area | State |
|---|---|
| Sign-in | All 59 API operations tried without a valid login. Only `/`, `/health` and the browser error reporter answer |
| Invitations | On unless switched off. Not invited, removed and unconfirmed people are refused everywhere except export and deletion |
| Retention | Fixed: expired transcripts were only erased in the Docker setup. The API now does it hourly |
| Other sites | A foreign site gets no permission to read answers from the API; checked on a running server |
| Secrets | No keys found in the whole Git history |
| Ownership | Sessions, claims, exercises and ratings are filtered by the verified user; tested with a second user |
| Test sign-in | The server now refuses to start with it outside a test environment |
| Feedback | An AI score sent by the browser is ignored; checked live |
| Camera switch | When off, the server drops the numbers even if sent; checked live |
| Headers | Fixed: the Docker site served its main page without its security headers |
| Open | No limit on script sources; tokens stay valid up to an hour after an account is disabled; no outside penetration test; an old database with 3 sessions is still in the public Git history |

## Speed and scale

Pages for one person with 500 answers and 300 claims, on local PostgreSQL:
5 to 17 ms typically, 700 ms for the first load of the habits page.

| AI step | Mean time |
|---|---|
| Scoring judgement | 5 s |
| Reasoning map | 9 s |
| Claims | 3 s |
| Exercise judgement | 5 to 8 s |
| Language comparison | 8 s |
| Arena | 22 s |

- **People finishing together.** 20-second answers, real speech recognition, no AI
  judge, one 14-thread PC, PostgreSQL. Everyone was scored, and the live meter never
  fell behind.

  | At once | Wait before | Wait now |
  |---|---|---|
  | 1 | 6 s | 6 s |
  | 10, answers that end normally | 21 s | 16 s |
  | 10, answers cut off mid-word | 78 s | 46 s |

  An ending cut mid-word makes the recogniser retry. Three recordings are now
  transcribed at once (`WHISPER_NUM_WORKERS`). With the AI judge, add about 5 s.
- 420 page requests from 40 new accounts, 20 at once: 90 ms typical, 131 ms for the slowest
  twentieth. Memory went from 426 to 470 MB over 16 recordings.
- With Redis down, answers are scored in the API process. With the database down, pages
  fail after 10 s with a clear error, and work again as soon as it returns.
- A full report costs about 4 AI calls, plus 2 for the arena. These are waits, not
  computing, so the API can hold many. The provider's rate limit comes first.
- When many AI calls run at once, NVIDIA's service sometimes takes more than 35 s. The
  answer is then scored on delivery only, or the exercise turn is left unjudged, and
  the page says so.

## Known limits

- The site is English only, apart from the language exercise.
- Delivery measures were tuned on a few voices.
- An answer to the wrong question can get quite different scores if judged twice. See
  [scoring.md](scoring.md#the-same-answer-judged-twice).
- Without the AI, delivery is still scored, content is not, and exercises finish
  without a result. The site says so each time.
- The user's own microphone, Safari, Firefox and real phones were not tested on
  this version. Phone layout was checked in an emulated screen.

## Before the trial

Follow [invited-pilot-plan.md](invited-pilot-plan.md). Nothing on a real microphone,
phone, Safari or Firefox has been tested, and the public address through Tailscale has
never been opened.

## Before public launch

1. **AI provider.** The current one allows evaluation only.
2. **Human ratings**, before any accuracy claim: [scoring.md](scoring.md).
3. **Legal review** of the privacy notice and terms, which now cover remembered
   facts, face measurements and translation.
4. **A server** with PostgreSQL, Redis and HTTPS, and new reminder keys.
5. The rest of the [launch checklist](launch-checklist.md).
