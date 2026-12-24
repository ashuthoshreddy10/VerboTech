# ML Pipeline

VerboTech’s ML pipeline is designed for multimodal confidence scoring. It blends audio-based speech analysis with visual engagement signals, then calibrates the result against personalized user baselines.

## Model Inference Flow Explanation

```mermaid
flowchart TD
  A[Browser Audio] --> B[Audio Serializer]
  C[Vision Tensors] --> D[Vision Formatter]
  B --> E[Celery Worker]
  D --> E
  E --> F[VAD + ASR + prosody]
  E --> G[Blendshape + lexical analysis]
  F --> H[Weighted fusion]
  G --> H
  H --> I[Calibration & Personalization]
  I --> J[Confidence Score]
  J --> K[Session Persistence]
```

### Step 1: Audio Capture and Preprocessing

The frontend captures raw audio at 16 kHz and streams it as binary chunks. On the worker side:

- Raw bytes are deserialized into a `Float32` array.
- A minimal quality check verifies signal length.
- The signal is standardized for the audio encoder.

### Step 2: Vision Tensor Formatting

The browser sends MediaPipe-derived facial and posture tensors in JSON form. The worker:

- Validates the frame width against the blendshape wire contract.
- Drops the modality outright when frames are missing or malformed, rather
  than padding with zeros that would read as a motionless face.

### Step 3: Prosody

> Prosody is measured directly from the signal by `ml/audio/prosody.py`.
> There is no learned audio encoder in the scoring path.

Pitch is tracked with probabilistic YIN and reported in **semitones relative
to the speaker's own median**, so vocal register cancels out - in Hz the same
musical interval measures about twice as large for a high voice as a low one.

Signals:

- pitch median, variability and range (semitones)
- monotone stretches, over a rolling 2 s window
- speaking rate and its variability, from ASR word timings
- loudness dynamics, and whether the recording clips

Absolute loudness is measured but **not graded**: it is a property of the
microphone and the distance from it, not of the speaker. It decides only
whether the audio is analysable at all.

### Step 4: Facial behaviour from blendshapes

> What runs is the deterministic analysis below. A TCN over these
> blendshapes is the natural first temporal model, but it is Phase 7 in
> [Expression Analysis](expression-analysis.md) — gated on having enough
> rated sessions to show the features carry signal.

The client streams 52 MediaPipe blendshape coefficients plus head pose at
15 Hz. Because blendshapes are solved from the pose-aligned canonical mesh,
they are invariant to head rotation and camera distance - unlike the raw
landmark coordinates previously sent, where leaning toward the camera
rescaled every value.

`ml/vision/blendshapes.py` derives named, observable signals:

- expression variability, over the most active channels
- gaze on camera, from real head pose rather than nose position
- smile events, and whether the cheek raiser co-activates
- brow activity and blink rate, counted as events rather than frames
- jaw tension, symmetry, head steadiness

These are behaviours, not inferred emotional states. The module deliberately
does not attempt micro-expression detection, personality inference or
discrete emotion labels, for reasons set out in the design document.

### Step 4b: Lexical signals

`ml/text/lexical.py` reads the transcript that relevance judging already
produces, so it costs no extra model call:

- filler and verbal-tic counts, with the phrases found
- hedging density ("sort of", "I think", "maybe")
- concrete detail: numbers, dates, proper nouns
- vocabulary diversity, length-corrected
- first-person share, and STAR structure - behavioural prompts only

Fillers only ever count against an answer. ASR normalises disfluencies
unevenly, so an empty filler count may be a fluent speaker or a tidy decoder,
and the payload says which it cannot distinguish rather than treating silence
as success.

### Step 5: Weighted fusion

> This describes the version 1 score, still stored as `legacy_score`. The score
> people see is version 2: see [scoring.md](scoring.md).

The per-modality scores are combined by `workers/tasks.py` as a weighted mean,
renormalised over whichever modalities were actually measured, then passed
through the learned calibration in `ml/calibration.py`.

There is no neural fusion head. A HuBERT + TCN + fusion network was scaffolded
early on but never trained and never called, so it was removed rather than
left implying a capability the system did not have; see
[Expression Analysis](expression-analysis.md). The temporal model that would
replace this weighted mean is Phase 7 there, gated on having enough rated
sessions to prove the features carry signal.

### Step 6: Calibration and Personalization

The score is mapped onto the perceived scale by `ml/calibration.py`, which is
an identity until enough user ratings exist to fit anything, and which
refuses a fit that does not beat leaving the score alone. A personalization
delta is then computed against the user's stored `UserBaseline`.

## Training vs Inference

In the current repository, the pipeline is optimized for inference. A production version should split training into:

- data ingestion pipeline
- supervised learning for the calibration layer, and later the weights
- periodic evaluation against a labeled public-speaking corpus

## Quality Assurance

Key quality controls:

- verify audio sample rate and frame length
- ensure vision tensors are not empty before inference
- clamp final confidence scores to `[0, 100]`
- preserve a fallback path when visual or audio data is missing

## Future ML Enhancements

- Add transformer-based temporal attention on visual embeddings
- Export inference graphs to ONNX for low-latency deployment
- Replace heuristic calibration with learned normalization
- Add a semantic layer with ASR and transcript-level speaking quality

## Relevance: does the answer address the question?

Scoring originally measured only *how* someone spoke - vocal energy, pause
structure, and word count. It never looked at *what* they said, because the
question was never sent to the scorer at all: the WebSocket `finish` payload
carried `user_id`, `is_onboarding` and `mode`, and nothing else.

The "semantic" component was `50 + word_count * 2.5`, capped at 95, so roughly
eighteen words of anything scored full marks for meaning. A fluent recital of
an unrelated encyclopedia passage scored **85/100**. The LLM critique on the
same session correctly described it as having "drifted from the prompt" - the
system understood the problem, the number just did not reflect it.

### How it works now

The question travels with the `finish` frame, and `ml/llm/assessment.py` asks
the configured LLM to rate 0-100 how well the answer addresses it - returning
the coaching critique from the same call.

Lexical methods were considered and rejected. Interview prompts are short and
generic ("Tell me about yourself"), so a genuinely excellent answer shares
almost no vocabulary with the question - TF-IDF or keyword overlap would
punish good answers and pass any sufficiently long off-topic one.

### Relevance gates the score, it does not merely average into it

A weighted mean let excellent delivery carry an off-topic answer into the 60s.
Since answering a different question well is not a good answer, low relevance
caps the total:

| Relevance | Highest possible score | `score_capped_by` |
|---|---|---|
| 0 | 20 | `off_topic` |
| 40 | 58 | `partially_off_topic` |
| 70 | 86 | `null` |
| ≥ 85 | 100 | `null` |

The ceiling is a straight line between those points (`RELEVANCE_MIN_CAP`,
`RELEVANCE_FULL_AT`). It used to be two fixed bands, which let an answer about
blue whales score 55 and made one point of judge noise worth twenty points of
score. The report explains any cap in words, because an unexplained low score
after a well-delivered answer is more confusing than a wrong high one.

### When it cannot be judged

Relevance is reported as **unavailable**, never as zero - the weights
renormalise over the remaining modalities so an outage never costs a user
marks, and the report says "Not assessed" rather than implying the content was
checked.

One transient `503 Service temporarily overloaded` from the provider was
enough to drop the signal and let an off-topic answer score 96.2 in a live
session, so `judge_relevance` retries a bounded number of times
(`RELEVANCE_ATTEMPTS`, default 3) before giving up.

### LLM cost per session

Relevance and the coaching critique take the same two inputs - the question and
the transcript - and differ only in what they return, so they are produced by a
**single request** rather than two.

| | LLM calls per scored session |
|---|---|
| Originally | 2 (relevance during scoring, critique from the Feedback screen) |
| In development | 3 - StrictMode double-invoked the critique effect, and `isMounted` only guarded the `setState`, not the request |
| Now | **1** |

The Feedback screen reads the critique straight off the scoring result and only
falls back to `POST /api/ai-feedback` for sessions scored before the merge, or
where the assessment could not be made.

Input tokens dominate the bill on a request of this shape, so the transcript is
capped at `MAX_TRANSCRIPT_CHARS` (3000) and truncated *from the middle* - the
opening establishes whether the question was engaged with and the close carries
the conclusion, so the middle is the cheapest part to drop. Output is capped at
`ASSESSMENT_MAX_TOKENS` (320), enough for a two-sentence critique plus the JSON
envelope.

Sessions with no speech never reach this stage at all: the validity gate
returns before any content scoring, so a silent session costs nothing.

Conversational mode adds **one** further call per session, and only when the
user opted in: the follow-up question (`ml/llm/followup.py`). It reuses the
same input bounds, and short-circuits without calling the model when there is
no answer to probe. A failed request returns no completion, so its retries
cost latency rather than spend.

### Reading a reasoning model's replies

Both the assessment and the follow-up ask for **JSON**, because the configured
model reasons in plain prose rather than `<think>` tags. Asked for "the
question only", it replied with its own scratchpad - *"We need to ask a
follow-up question that steers back to..."* - and told to keep the question
"under 30 words" it numbered them inline: *"Can(1) you2 share3 a4..."*. Both
reached the interview screen during testing.

The parser therefore prefers the JSON contract, falls back to the last quoted
question (reasoning models narrate, then quote the answer), and rejects a
candidate that describes itself, counts its own words, or was cut off
mid-sentence by the token ceiling. A rejected reply is retried; if none
survives, the round is skipped rather than shown.
