# Release Readiness, version 5.0

Checked on 24 December 2026, on one Windows PC. "Live" means the real language
model and real speech recognition. "Tests" use a scripted model and prove only
that the software behaves.

**Verdict: ready for a small, invited test. Not ready for public launch or for
any claim of accuracy.** The blockers are at the end.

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
| Backend tests, SQLite | 366 of 366 |
| Backend tests, PostgreSQL 19 | 365 of 365, run just before the last test was added. CI uses PostgreSQL 16 |
| Website tests, with accessibility rules and contrast in both themes | 28 of 28 |
| Live workflows through a running server | 13 of 13, over two runs. The claim memory steps ran separately because the test hit the recording limit |
| Live checks of single AI calls | 31 of 32. The miss was a measured result labelled outcome instead of evidence. The check now accepts both and has not been rerun |
| Recording through the site in a browser | Works, with a simulated microphone playing a computer voice |
| Upgrade of a copy of the existing database | 68 sessions kept, scores unchanged |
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
| Sign-in | All 51 API operations tried without a valid login. Only `/`, `/health` and the browser error reporter answer |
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

- Speech recognition on the processor is the first limit: roughly one answer at a
  time per worker. Add workers, or a hosted recogniser, before more users.
- A full report costs about 4 AI calls, plus 2 for the arena. These are waits, not
  computing, so the API can hold many. The provider's rate limit comes first.
- No load test with many people at once was done on this version.

## Known limits

- The site is English only, apart from the language exercise.
- Delivery measures were tuned on a few voices.
- Without the AI, delivery is still scored, content is not, and exercises finish
  without a result. The site says so each time.
- The user's own microphone, Safari, Firefox and real phones were not tested on
  this version. Phone layout was checked in an emulated screen.

## Before public launch

1. **AI provider.** The current one allows evaluation only.
2. **Human ratings**, before any accuracy claim: [scoring.md](scoring.md).
3. **Legal review** of the privacy notice and terms, which now cover remembered
   facts, face measurements and translation.
4. **A server** with PostgreSQL, Redis and HTTPS, and new reminder keys.
5. The rest of the [launch checklist](launch-checklist.md).
