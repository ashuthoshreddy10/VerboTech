# Invited Pilot Plan

A small trial with people you know and invite. It is not a launch. Until people
have rated answers, nobody may be told that the scores are accurate.

## Objectives

1. Find out whether people finish a recording and understand the report.
2. Find what breaks on real microphones, phones and browsers.
3. Collect ratings from people, so the AI's scores can be checked.
4. Learn whether anyone comes back without being asked.

## Before you invite anyone

- [ ] `ADMIN_EMAILS` holds your own sign-in address (`confidence-backend/.env`).
- [ ] You have made one recording on a real microphone and one on a phone.
- [ ] `VITE_SUPPORT_EMAIL` is set and somebody reads it.
- [ ] You have read the privacy notice and it is true for your setup.
- [ ] The AI provider's terms allow what you are doing. NVIDIA's hosted service is
      for evaluation only.
- [ ] You restored a backup once ([steps](deployment.md#backups)).
- [ ] The [hands-on checks](testing.md#checks-that-need-a-person) are done.

## Who and how many

Start with 3 people for three days, then up to 15 for two weeks. The server stops
at `PILOT_MAX_MEMBERS` (50). Adults only. Include different accents, at least three
phones, and one person who uses a screen reader or the keyboard if you can.

## Inviting people

Sign in, open **Account**, then **Run the trial**. Or on the server:

```bash
python -m jobs.pilot invite person@example.com
python -m jobs.pilot invite coach@example.com --role rater
python -m jobs.pilot list
python -m jobs.pilot remove person@example.com
```

VerboTech does not email anyone. Send the site address yourself with
[the tester instructions](pilot-user-guide.md). People must confirm their email
address before they get in. Removing someone works on their next request; a
recording already running can go on for up to 15 minutes. They can still sign in to
download or delete their data.

| Role | Can do |
|---|---|
| Participant | Use the app, send feedback |
| Rater | The same, and rate the answers assigned to them |
| Admin | The same, and invite people and see the trial's health. Never sees answers or scores |

## What to ask them to try

| # | Task | What you learn |
|---|---|---|
| 1 | Sign up, accept the notice, record one 60-second answer | Whether the start works alone |
| 2 | Open the report and say in one sentence what to do next | Whether the advice is clear |
| 3 | Open the reasoning map and correct one thing that is wrong | How often it is wrong |
| 4 | Do an interview from a real job post | Whether the questions fit |
| 5 | Do one recovery exercise, on purpose badly | Whether the interruption is fair |
| 6 | Turn Wi-Fi off for five seconds during a recording | Whether reconnecting works on real devices |
| 7 | Turn off memory, then delete one session | Whether people find the controls |
| 8 | Send feedback from a report | Whether the feedback form is used |

Watch at least three people do tasks 1 and 2 without helping.

## Rating answers

Raters see the question and the words, never a name, an AI score or another
person's rating. Each criterion is scored 0 to 4:

| Level | Meaning |
|---|---|
| 0 | Absent |
| 1 | Weak |
| 2 | Partial |
| 3 | Good |
| 4 | Excellent |

Six criteria are required and explained on the rating page; the rest are optional. Two people rate each answer, without talking about it.

```bash
python -m jobs.benchmark import answers.json
python -m jobs.benchmark assign --per-answer 2
python -m jobs.benchmark status
python -m jobs.benchmark score      # may run before or after rating
python -m jobs.benchmark report
python -m jobs.benchmark export ratings.csv
```

- Import an answer only with that person's written permission, and take names out
  first. The program refuses emails and phone numbers but cannot spot a name.
- No agreement figures appear below 50 answers with two raters each. See
  [scoring.md](scoring.md) for what is needed before claiming accuracy.
- Discuss disagreements of two levels or more only after both people have rated.
- **State on 24 December 2026: no human has rated anything.**

## Collecting feedback

- **Tell us** in the app: what kind, 1 to 5 for usefulness, and free text.
- A 10-minute call with each person after a week. Ask what they expected the score
  to mean.
- **Run the trial** shows counts, waiting times, failures and feedback. Usage counts
  hold no answers and are deleted after 90 days.

## Success measures

These targets are our own choice, set before the trial. They are not standards.

| Measure | Target | Where |
|---|---|---|
| Invited people who finish one scored answer | 70% | Run the trial |
| Recordings that end in a score | 95% | Run the trial |
| Usual wait for a score | Under 15 s | Run the trial |
| Slowest tenth | Under 45 s | Run the trial |
| Scored without the AI judge | Under 5% | Run the trial |
| Usefulness, 1 to 5 | 3.5 or more, from 8 people or more | Run the trial |
| Active again in week two | 40% | Last active, in the list of people |
| Privacy or data-loss incidents | 0 | You |

Stop and fix before inviting more people if recordings fail more than 1 time in 10,
anyone sees someone else's data, or a score upsets someone and we cannot explain it.

## Known limitations to tell people

- Scores are an AI's opinion and have not been checked against people.
- English only, apart from one exercise whose speech recognition was never tested.
- An answer on the wrong question can get noticeably different scores if judged twice.
- One computer scores about three answers at a time. When ten people finish
  together the last waits 20 to 50 seconds.
- Safari, Firefox and real phones were not tested by us.

The full list is in [release-readiness.md](release-readiness.md#known-limits).

## Rollback

| Problem | Do this | Effect |
|---|---|---|
| Stop everything now | Close the `share-with-testers` window, or `docker compose stop api worker` | Site says practice is unavailable. No data lost |
| One person must leave | `python -m jobs.pilot remove EMAIL` | Next request is refused |
| Bad website release | Vercel, Deployments, pick the previous one, Promote | About a minute |
| Bad server release | Stop, `git checkout` the previous commit, start | See the database note |
| Damaged database | Stop, [restore the last backup](deployment.md#backups), start | Loses what came after the backup |
| AI provider down | Nothing. Delivery is still scored and reports say content was not | Exercises finish without a result |

**Database note.** Version `0003` only adds tables and two columns, but older code
stops at a database version it does not know. Copy the database before updating.
To go back, stop the server and restore that copy with the older code. Do not run
`alembic downgrade` on real data: it deletes the trial's members and feedback.

If data may have leaked: stop the server, keep the logs, write down when and what,
and get legal advice the same day. Notification deadlines can be as short as 72 hours.
