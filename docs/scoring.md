# Scoring

What each number means, where it comes from, and how far to trust it. The code
is `ml/scoring/readiness.py`; this page explains the choices in it.

**No score here has been compared with human interviewers.** Every payload says
`validated: false`, and the site says so next to the number. The weights are
editorial: they state what we think matters. They were not fitted to data.

## One answer (version 2)

| Dimension | Weight | Parts |
|---|---|---|
| Answer intelligence | 0.60 | relevance 0.22, reasoning 0.20, evidence 0.16, specificity 0.12, impact 0.12, correctness 0.10, structure 0.08 |
| Communication quality | 0.25 | clarity 0.35, explanation 0.25, organization 0.20, conciseness 0.20 |
| Delivery quality | 0.15 | pace 0.35, pauses 0.25, fillers 0.20, vocal variety 0.20 |

- Content parts are judged by the language model from the transcript. Delivery
  parts are measured from audio.
- A part that was not measured is listed as `missing` and the others are
  renormalised. It is never counted as zero.
- If relevance could not be judged, content is not scored at all.
- An off-topic answer is still capped; see [ml-pipeline.md](ml-pipeline.md).
- After calibration, the range is the score plus or minus 6 points, and 5 more for
  each missing dimension. The 6 is a rounded working value for how far the same
  answer moved when its transcript changed slightly (mean 3.5 to 3.8 points; worst 7.5 to 12.7
  across two small runs). It is not a confidence interval against human opinion.

### Deliberately not scored

| Signal | Why |
|---|---|
| Articulation | The cheap proxy, speech-recognition confidence, marks down accents |
| Eye contact, expression | Vary with culture, disability and camera position. Shown, not scored |
| Answer length | Longer is not better. It counted for 9% in version 1 |

### Version 1

In version 1, delivery carried about 69% of a video answer, and structure,
specificity, impact and clarity carried nothing. It is still calculated and
stored as `legacy_score`. Charts draw the two versions as separate lines and
never join them.

## Readiness profile

`GET /api/readiness` adds two dimensions one answer cannot show:

| Dimension | Source |
|---|---|
| Adaptive thinking | Follow-ups, the challenge ladder, skill transfer |
| Recovery | The recovery exercise |

Each has a range from the spread and number of recent results, and a status:
`not_measured`, `early` or `measured`. There is no total, because one number
would hide what to work on.

## Exercises

Each criterion is judged from 0 (not shown) to 4 (shown strongly), and must come
with words from the transcript. A quote that is not in the transcript is thrown
away. The score is the mean of the criteria that applied, times 25.

The challenge ladder estimates a level from 1 to 5 per skill with a Gaussian
Rasch update (`intelligence/mastery.py`). Question difficulty is assumed from the
level it was written for. It has **not** been calibrated on real answers, so
levels choose the next question and mean nothing compared with other people.

## Speaking habits

`intelligence/twin.py` uses counts and averages only. A pattern is shown after at
least 5 answers, at least 3 of that kind, and a permutation test (or Kendall's
test for trends) with p at most 0.10. That is a loose threshold for a hint, so
each one is shown with its sample size and confidence.

## The same answer, judged twice

On 24 December 2026 one answer was judged repeatedly by the live model. Against a
question it fits, relevance was 90 to 95 in all 6 tries. Against a question it does
not fit, it was 10 in 7 of 8 tries and 40 in the other, which moved the total from
29 to 58. When relevance is what limits a score, the range shown is therefore wider
(`answer_range` in `workers/tasks.py`). This is one answer, not a study of
reliability.

## Checking against people

```bash
python -m jobs.benchmark import evals/benchmark_items.json
python -m jobs.benchmark score
python -m jobs.benchmark assign --per-answer 2   # to people invited as raters
python -m jobs.benchmark status                  # they rate at /benchmark
python -m jobs.benchmark report
python -m jobs.benchmark export ratings.csv      # or .json
```

Raters never see an AI score, a name or each other's ratings. Below 50 answers with
two raters each, the report gives counts and no agreement figures. It also lists
answers where two people differ by two levels or more.

The report gives agreement between raters (weighted kappa and reliability),
agreement between the AI and people, calibration error, and bias by group and
recording condition. Rater scores live in their own tables and never train
anything. The 12 included answers are synthetic and only prove that the process
works.

Before changing `VALIDATED` to true: at least 100 real answers with written
permission, 20 or more per language group, two or more raters each, reliability
between raters of 0.7 or more, and AI agreement close to agreement between
people. These thresholds are common practice, not law.

## Calibration

`ml/calibration.py` learns only from ratings that a user gave to their own
stored session, scored by the current version. The AI score is always read from
the database; one sent by the browser is ignored. At most
`CALIBRATION_MAX_PER_USER` ratings count per person, so one account cannot move
everybody's score. It does nothing below `CALIBRATION_MIN_SAMPLES`.
