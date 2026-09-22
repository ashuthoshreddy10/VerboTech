# Multimodal Expression Analysis

A design for the facial and vocal analysis module: what it measures, what it
deliberately refuses to measure, and how it gets built in stages that each
ship something usable.

---

## 1. What exists today

An audit of the running system, because the design has to start from what is
actually there rather than from `ml/README.md`, which describes a system that
was never wired up.

### The score is entirely heuristic

Every number the user sees comes from `workers/tasks.py`:

| Modality | Weight | What it actually computes |
|---|---|---|
| `acoustic` | 35 | Mean RMS volume, plus a 3-tier bonus for pitch variance |
| `fluency` | 20 | Pause count and speech ratio |
| `relevance` | 30 | The LLM assessment — the only signal that reads content |
| `vision` | 25 | `np.std()` of the landmark array, bucketed into 85 / 65 / 60 |
| `semantic` | 12 | `40 + word_count * 2` — a word count |

The weight-renormalisation logic that drops unmeasured modalities rather than
scoring them zero is genuinely good and should survive into the new design.

### The deep-learning stack is dead code

`MultimodalConfidenceNetwork` in `ml/models/fusion.py` — HuBERT + TCN + fusion
head — was **never called** (it has since been deleted; see below). `get_multimodal_predictor()` has no callers, and
`load_state_dict` appears nowhere in the repository. Its `fusion_layer` is
randomly initialised, so even if it were invoked it would emit a random number
scaled to 0–100. `train.py` writes `confidence_model.joblib`, which nothing
ever loads.

This is not a criticism of the scaffolding — it is a reasonable skeleton. But
no part of the "multimodal fusion" described in the blueprint is currently
influencing a score, and any plan has to account for that rather than assume a
working model to extend.

### The vision feed is broken in a specific, fixable way

```js
const tensor = lm.map(p => [p.x, p.y, p.z]).flat().slice(0, 52);
```

MediaPipe returns 478 landmarks — 1434 floats. `slice(0, 52)` keeps landmarks
0–16 and one stray x-coordinate. The mouth, brows and irises are discarded:
precisely the regions that carry expression. 52 is not divisible by 3, so the
feature vector does not even align to whole points.

Worse, these are raw normalised image coordinates. Leaning toward the camera
rescales every value; turning your head translates all of them. Rigid head
motion and camera distance dominate the signal, which is why the only
statistic the backend can extract is a jitter proxy.

**The fix is already implied by the code.** `TemporalConvNet(num_features=52)`
is not an arbitrary number: MediaPipe's FaceLandmarker emits exactly **52
ARKit blendshape coefficients** when `outputFaceBlendshapes` is enabled. The
TCN was written for blendshapes and wired to truncated coordinates by mistake.

Blendshapes are solved from the pose-aligned canonical mesh, so they are
inherently invariant to head rotation, translation and camera distance — they
fix the normalisation problem for free. They are also semantically named
(`jawOpen`, `browInnerUp`, `mouthSmileLeft`, `eyeSquintLeft`) and map closely
onto FACS Action Units, which makes every downstream signal explainable.

Enabling one flag and sending the coefficients instead of sliced coordinates
is the single highest-value change in this document.

---

## 2. The central design decision

The brief asks for micro-expression detection and personality inference. Both
should be declined, for reasons that are technical first and ethical second.

### Micro-expressions are not reachable from this capture path

A micro-expression is 40–200 ms. The research corpora that define the task —
CASME II, SAMM — are recorded at **200 fps** for that reason. This pipeline
runs landmark detection on `requestAnimationFrame` (~30 fps) and **throttles
transmission to 10 Hz**. At a 100 ms sampling interval a 40 ms event can fall
entirely between two samples. This is a sampling-theorem problem, not an
engineering-effort problem: no model downstream can recover what was never
captured.

Raising capture to 200 fps would require a dedicated camera path, would not
survive typical webcam hardware or browser throttling, and would still rest on
a contested literature linking micro-expressions to concealed emotion.

### Personality inference from voice is the wrong thing to ship

Predicting Big Five traits or "intent" from vocal timbre is not supported by
evidence that would survive scrutiny, and in interview software it is actively
dangerous. This is the exact class of system that drew an FTC complaint
against HireVue, which withdrew its facial analysis in 2021. Jurisdictions
have since moved: NYC Local Law 144 requires bias audits of automated
employment decision tools, and the EU AI Act restricts emotion inference in
employment contexts.

The distinction that matters for VerboTech: a user analysing **their own**
practice session with consent is a different product from an employer
screening candidates. The first is defensible. If the system ever grows a B2B
screening story, shipped personality inference becomes a liability that is far
cheaper to never build than to remove.

### What to build instead: observable behaviour

Replace inferred internal states with measured behaviour.

| Instead of | Measure | Why it is better |
|---|---|---|
| "You seemed anxious" | Pitch instability, speech-rate variance, long pauses | Observable, reproducible, and the user can act on it |
| "Detected: contempt" | Asymmetric mouth activation, brow-lowering frequency | States the evidence rather than a diagnosis |
| "Low conscientiousness" | Filler-word rate, hedging language, sentence completion | Coachable in a way a trait score never is |
| "Happy: 0.82" | Duchenne-smile proportion, expression variability | Describes the face, not the mind behind it |

This is not a watered-down version of the brief. It is more useful for
coaching, because "you were monotone for 40 seconds" tells someone what to
change and "arousal: 0.3" does not. It is also the version that can be
validated, since every signal has a ground truth you can point a human at.

**Dimensional affect (arousal / valence) stays in scope** as a secondary,
clearly-labelled signal, because it is measurable, well-benchmarked, and does
not claim to name an emotion or a trait.

---

## 3. Architecture

```mermaid
flowchart TB
  subgraph Client["Browser — real time"]
    Cam[Camera] --> MP["MediaPipe FaceLandmarker<br/>blendshapes + transform matrix"]
    MP --> FF["52 blendshapes + head pose<br/>@ 15 Hz"]
    Mic[Microphone] --> WL["AudioWorklet → PCM 16 kHz"]
    WL --> VAD["Silero VAD (existing)"]
  end

  FF -->|WebSocket| Ingest
  VAD -->|WebSocket| Ingest[FastAPI stream handler]

  subgraph Worker["Celery worker — post-session"]
    Ingest --> FA["Facial analyser<br/>AU proxies, gaze, variability"]
    Ingest --> VA["Vocal analyser<br/>eGeMAPS + prosody"]
    Ingest --> ASR["ASR (existing)"]
    ASR --> LX["Lexical<br/>fillers, hedging, pace"]
    VA --> AFF["Dimensional affect<br/>arousal/valence (optional)"]
    FA --> FUSE
    VA --> FUSE
    LX --> FUSE
    AFF --> FUSE
    FUSE["Late fusion + per-modality<br/>confidence weighting"] --> OUT["ExpressionProfile JSON v1"]
  end
```

Three principles carried from the existing code:

1. **Nothing unmeasured is scored zero.** A modality that could not be
   measured is dropped and the remaining weights renormalise. `tasks.py`
   already does this; the new module keeps it per-signal rather than
   per-modality.
2. **The WebSocket path stays cheap.** Heavy models run in the Celery worker
   after `finish`, never in the streaming handler.
3. **Every score carries its evidence.** The UI already explains a capped
   score; every new signal ships with the numbers that produced it.

---

## 4. Facial pipeline

### Capture (client)

```js
FaceLandmarker.createFromOptions(resolver, {
  baseOptions: { modelAssetPath: FACE_LANDMARKER_TASK },
  runningMode: "VIDEO",
  numFaces: 1,
  outputFaceBlendshapes: true,              // the 52 coefficients
  outputFacialTransformationMatrixes: true, // real head pose
});
```

Per sampled frame, send:

- **52 blendshape coefficients** — pose-invariant, AU-aligned, already the
  TCN's declared input width.
- **Head pose** as yaw/pitch/roll decomposed from the 4×4 transform matrix.
  This replaces the current nose-x heuristic, which conflates turning your
  head with sitting off-centre.
- **Gaze offset** from the iris landmarks already being read.

56 floats at 15 Hz is ~3.4 KB/s — cheaper than today's 52-float feed is
worth, and actually meaningful.

Raise the throttle from 10 Hz to 15 Hz. Blink detection needs it (a blink is
100–400 ms) and the bandwidth is negligible.

### Derived signals (worker)

All computed from the blendshape sequence, all explainable:

| Signal | Computation | Coaching value |
|---|---|---|
| `expression_variability` | Mean σ across expressive blendshapes | Distinguishes animated from frozen — the single best predictor of perceived engagement |
| `duchenne_smile_ratio` | Frames where `mouthSmile*` **and** `cheekSquint*` co-activate, over frames with `mouthSmile*` | Separates felt from social smiling; the cheek raiser is the classic marker |
| `brow_activity` | Rate of `browInnerUp` / `browDown*` excursions | Emphasis and emotional punctuation |
| `blink_rate` | `eyeBlink*` peaks per minute | Deviation from the 15–20/min baseline is a recognised cognitive-load correlate |
| `jaw_tension` | `jawForward` + `mouthPress*` sustained activation | Tension proxy, reported as behaviour not as "stress" |
| `gaze_on_camera_pct` | Head pose within cone **and** iris centred | Replaces today's binary label with a proportion |
| `asymmetry_index` | Mean abs difference between L/R pairs | Flagged, never diagnosed — asymmetry has many benign causes |
| `smile_authenticity` | Onset/offset duration of smile events | Genuine smiles have slower, smoother onsets |

The TCN then becomes optional rather than load-bearing: these signals are
directly computable and interpretable. The TCN earns its place only once
there is labelled data to train it on (§6).

### Robustness

Honest position: MediaPipe's landmarker is trained on a broad dataset and is
the most robust option available client-side, but **demographic performance
gaps in face analysis are well documented and must be measured, not asserted**.
The deliverable is therefore an evaluation harness, not a claim:

- A held-out evaluation set stratified by skin tone (Fitzpatrick I–VI),
  age band, glasses, facial hair, and lighting condition.
- Per-stratum reporting of landmark-detection failure rate and signal
  variance, published in the repo.
- A hard rule: any signal whose failure rate varies by more than an agreed
  margin across strata is not allowed to affect the score until fixed.

Low-light and off-angle handling: MediaPipe returns a per-frame confidence;
frames below threshold are excluded from aggregation and counted. If the
excluded fraction is high, the facial modality is marked `unavailable` and
dropped from the weighting — the existing mechanism, reused.

---

## 5. Vocal pipeline

Four layers over the same PCM the VAD already produces.

### Layer 1 — Prosody (deterministic, fast, ships first)

| Signal | Method |
|---|---|
| F0 contour, median, range | `librosa.pyin` (probabilistic YIN — far better than the current `piptrack`) |
| Pitch variability | Semitone σ of voiced F0. Semitones, not Hz, so it is comparable across voices |
| Monotone detection | Sustained low pitch variance over a rolling window |
| Terminal contour | F0 slope over final 300 ms of each utterance — detects uptalk on statements |
| Loudness | RMS in dBFS with a speech-only mask (already done) |
| Jitter / shimmer | Cycle-to-cycle F0 and amplitude perturbation — vocal-tension proxies |
| Speaking rate | Words per minute from **ASR word timings, already captured** in `transcriptWords` |
| Rate variance | Rolling WPM σ — rushing under pressure is visible here |
| Pause structure | Distribution, not just count: rhetorical pauses vs. hesitation, separated by position relative to clause boundaries |

Measuring pitch in **semitones relative to the speaker's own median** matters:
it removes the sex- and voice-dependent baseline that makes raw Hz variance a
biased feature.

### Layer 2 — Spectral / paralinguistic

The **eGeMAPS v02** feature set (88 features) is the standard for
computational paralinguistics and is the right target. Two routes:

- `opensmile` Python package — reference implementation. **Verify the
  commercial licence terms before shipping**; openSMILE has historically been
  free for research with separate commercial licensing.
- Reimplement the eGeMAPS subset over `librosa` / `torchaudio` (permissive
  licences). More work, no licensing question, and only ~20 of the 88
  features carry most of the signal for this use case.

Plus MFCCs (13 + Δ + ΔΔ) and log-mel spectrograms as model inputs.

### Layer 3 — Learned embeddings (optional, gated on value)

`wav2vec2` gives embeddings, not emotions — a pretrained checkpoint alone
produces nothing interpretable. Useful variants:

- **Dimensional affect**: a wav2vec2 model fine-tuned for
  arousal/valence/dominance (e.g. the audEERING MSP-Podcast checkpoints).
  Dimensional output is materially more defensible than discrete emotion
  labels and is reported as a *vocal* measurement, never as a claim about
  what the person felt.
- **Discrete emotion classifiers are excluded.** Accuracy on acted corpora
  does not transfer to spontaneous speech, and the labels invite exactly the
  over-claiming this design avoids.

Cost note: `wav2vec2-large` inference on CPU is roughly real-time, i.e. ~60 s
for a 60 s answer. That is acceptable in a Celery task and unacceptable in the
WebSocket path. Gate it behind a flag and measure before enabling by default.

### Layer 4 — Lexical (free; the transcript already exists)

Filler rate (`um`, `uh`, `like`, `you know`), hedging density ("sort of", "I
think maybe"), sentence completion rate, vocabulary diversity, and STAR-shape
detection for behavioural answers. This is high-value and nearly free, since
the ASR transcript with word timings is already produced.

---

## 6. Fusion and the path to a learned model

### Why not end-to-end now

The existing fusion network is untrained because there is no labelled dataset
— that is the real blocker, and no architecture choice removes it. Shipping a
randomly-initialised network that emits plausible-looking numbers is strictly
worse than a transparent heuristic.

### Stage 1 — Interpretable late fusion (ship now)

Extend the existing weighted scheme with the new signals, keeping
renormalisation over available modalities. Every sub-score carries a
`confidence` derived from measurement quality (frames usable, voiced-frame
proportion, ASR confidence). Low-confidence signals contribute proportionally
less rather than being trusted equally.

### Stage 2 — Calibration from the data flywheel

**The labelling mechanism already exists and is collecting data.** The
`SessionFeedback` table stores `perceived_score`, `ai_score` and
`user_correction` from the Feedback screen's thumbs-up/down panel. That is a
supervision signal for learning a calibration layer that maps measured signals
onto perceived communication quality.

This is the honest route to a learned model: a small ridge or gradient-boosted
regressor over the interpretable features, trained on accumulated feedback,
with the heuristic retained as a fallback and as a sanity bound. It needs on
the order of a few thousand rated sessions — a concrete, reachable target that
gives the flywheel a purpose beyond collecting rows.

### Stage 3 — Temporal modelling

Only once Stage 2 shows the features carry signal. The TCN over correctly-fed
blendshapes is the natural first temporal model, trained against the same
labels, evaluated against Stage 2 as the baseline it has to beat.

---

## 7. Output contract

Versioned, null-honest, evidence-carrying. Nulls mean *not measured* and are
distinct from zero.

```json
{
  "schema_version": "expression.v1",
  "session_id": "sess-1790008104-a3f9",
  "modalities": {
    "facial": "available",
    "vocal": "available",
    "lexical": "available",
    "dimensional_affect": "disabled"
  },
  "facial": {
    "frames_analysed": 842,
    "frames_rejected": 31,
    "confidence": 0.96,
    "signals": {
      "expression_variability": { "value": 0.34, "percentile": 62, "unit": "sigma" },
      "duchenne_smile_ratio":   { "value": 0.71, "events": 7 },
      "gaze_on_camera_pct":     { "value": 78.4 },
      "blink_rate_per_min":     { "value": 22.1, "reference_range": [15, 20] },
      "brow_activity":          { "value": 0.18, "events_per_min": 11 },
      "jaw_tension":            { "value": 0.09 },
      "asymmetry_index":        { "value": 0.04 },
      "head_stability":         { "value": 0.81 }
    },
    "timeline": [
      { "t": 12.4, "signal": "gaze_away", "duration_s": 3.1 },
      { "t": 31.0, "signal": "smile_onset", "duration_s": 1.8, "duchenne": true }
    ]
  },
  "vocal": {
    "voiced_frames_pct": 63.2,
    "confidence": 0.91,
    "signals": {
      "pitch_median_hz":        { "value": 142.0 },
      "pitch_variability_st":   { "value": 2.4, "unit": "semitones" },
      "monotone_segments":      { "count": 2, "total_s": 41.3 },
      "speaking_rate_wpm":      { "value": 168 },
      "rate_variance":          { "value": 0.22 },
      "loudness_dbfs":          { "value": -21.3 },
      "jitter_pct":             { "value": 1.1 },
      "shimmer_db":             { "value": 0.42 },
      "terminal_rise_ratio":    { "value": 0.38, "note": "uptalk on statements" },
      "pause_structure":        { "rhetorical": 4, "hesitation": 9, "longest_s": 2.8 }
    }
  },
  "lexical": {
    "filler_rate_per_min":  { "value": 7.2, "instances": ["um", "like"] },
    "hedging_density":      { "value": 0.06 },
    "vocabulary_diversity": { "value": 0.61 },
    "answer_structure":     { "detected": "partial_STAR", "missing": ["result"] }
  },
  "dimensional_affect": null,
  "summary": {
    "headline": "Clear and well-paced, but vocally flat in the middle third.",
    "strengths": ["steady_gaze", "consistent_pace"],
    "focus_areas": ["pitch_variability", "filler_rate"],
    "evidence_refs": ["vocal.monotone_segments", "lexical.filler_rate_per_min"]
  },
  "not_measured": {
    "micro_expressions": "out_of_scope_sampling_rate",
    "personality_traits": "out_of_scope_by_design",
    "discrete_emotion": "out_of_scope_by_design"
  }
}
```

The `not_measured` block is deliberate. It documents the boundary in the
payload itself, so a future integrator cannot mistake absence for an
unimplemented feature and "fix" it.

---

## 8. Open-source components

| Component | Use | Assessment |
|---|---|---|
| **MediaPipe Tasks Vision** | Landmarks, blendshapes, head pose | Already a dependency. Apache-2.0. Real-time in-browser, no server GPU. The right foundation. |
| **OpenFace 2.0** | FACS AU intensities | Gold standard for AU research, **but licensed for academic/non-commercial use** — likely a blocker for a commercial product. Verify with CMU before any use. Blendshape-derived AU proxies avoid the question. |
| **py-feat** | AU detection in Python | Permissively licensed and actively maintained; the realistic alternative if server-side AUs are needed. |
| **DeepFace** | Emotion classification | MIT-licensed, but the emotion head is a small CNN trained on FER2013 — noisy labels, modest accuracy, documented demographic gaps. Not suitable as a scoring input. |
| **openSMILE** | eGeMAPS features | Reference implementation. **Confirm commercial licence terms.** |
| **librosa / torchaudio** | Prosody, MFCC, spectrograms | Permissive, already a dependency. Safe default. |
| **Silero VAD** | Voice activity | Already integrated and working. Keep. |
| **wav2vec2 (audEERING A/V/D)** | Dimensional affect | Optional, flag-gated. Check checkpoint licence individually. |

Licence notes are a starting point for review, not legal advice — confirm each
before shipping commercially.

---

## 9. Delivery plan

Each phase ships something usable on its own.

**Phase 1 — Fix the feed. ✅ Delivered.** `outputFaceBlendshapes` and
`outputFacialTransformationMatrixes` are enabled; the client sends 52
coefficients plus head pose at 15 Hz (`src/utils/blendshapes.js`); the
`np.std` bucket score is replaced by `ml/vision/blendshapes.py`. Head pose
now comes from the transformation matrix rather than the nose's horizontal
position, which could not tell a turned head from someone sitting
off-centre.

Covered by `tests/test_vision_blendshapes.py`, including a test that the two
copies of the wire contract stay in sync, and one pinning the property that
motivated the change: rotating the head must not alter what the expression
measures, while still changing the gaze measurement.

Two caveats carried forward. The `visual_score` cut points are reasoned from
the range the coefficients occupy, not fitted to rated sessions — Phase 6.
And the blendshape output itself has not been exercised against a real face:
headless Chromium's fake camera is a colour pattern, so MediaPipe finds no
face in it. The API surface is confirmed present in the pinned version and
the frame construction and pose decomposition are verified numerically, but
a human in front of a webcam is still the outstanding check.

**Phase 2 — Vocal prosody. ✅ Delivered.** `ml/audio/prosody.py` replaces the
RMS-plus-bonus acoustic score, which was 35% of the total weight.

Two changes to what is measured, both correctness rather than resolution:

*Loudness is no longer graded.* Absolute level is a property of the
microphone, its gain and the distance from it, so the old
`clip(avg_volume / 0.04 * 75, 35, 90)` marked down a quiet setup and rewarded
a hot one. Level now only decides whether the recording is analysable — too
quiet to measure, or clipping — and the graded signals are all relative.

*Pitch is measured in semitones relative to the speaker's own median.* In Hz
the same musical interval measures roughly twice as large for a high voice as
for a low one, so the old scale was systematically biased by vocal register.
`tests/test_prosody.py` pins both properties: changing the gain must not
change the score, and a low and a high voice moving over the same interval
must score the same.

Signals: pitch median, variability and range in semitones; monotone stretches
over a rolling 2 s window; speaking rate from ASR word timings with rolling
variability; loudness dynamics; clipping.

*Jitter and shimmer are deliberately absent.* Both are cycle-to-cycle
measures needing glottal period extraction. A frame-level approximation would
mostly re-measure pitch movement under a clinical-sounding name, and doing
them properly means Praat via parselmouth, which is GPL and needs a licensing
decision first.

*Cost.* Pitch tracking is the expensive step: ~3.7 s for a 90 s session at a
64 ms hop, measured. Halving the hop doubles that for the same median pitch,
so 64 ms is the floor that matters; librosa rejects a larger one. This sits
inside a 25 s Celery result timeout shared with ASR and the LLM assessment,
and **overrunning it re-runs the entire pipeline in-process**, LLM call
included — so `warmup_prosody()` runs at API and worker startup to keep
pyin's several-second JIT compilation off the first session after a deploy.

**Phase 3 — Lexical. ✅ Delivered.** `ml/text/lexical.py`, wired in as its own
modality at weight 15. It runs on the transcript that relevance judging
already produces, so it adds no model call and no measurable latency - the
whole test module runs in 0.016 s.

Three measurement decisions shape it, each guarding against a way this kind
of analysis goes wrong:

*Fillers only ever penalise.* ASR normalises disfluencies to varying degrees
and Whisper often drops them, so a transcript with no "um" may mean a fluent
speaker or a tidy decoder - indistinguishable from here. A clean transcript
therefore earns nothing, and the payload reports
`filler_detection: none_found_may_be_asr_normalised` rather than
congratulating the user on fluency that may never have been measured.

*Only unambiguous markers are counted.* "Um" and "you know" are never
anything else. "Like", "actually" and "basically" are ordinary words at least
as often as they are tics, and separating the two needs part-of-speech
tagging. Counting them would mean confident false positives on good answers,
so they are excluded - pinned by a test that "I like the approach" scores
zero fillers.

*Vocabulary diversity is length-corrected.* A plain type-token ratio falls
as a text grows for purely mechanical reasons, so scoring it raw would mark
down every long answer. A moving-average ratio over a fixed 50-word window is
comparable across lengths, and a test asserts that a text five times longer
measures the same.

Signals: filler and tic counts with examples; hedging density with the
phrases found; concrete detail (numbers, dates, proper nouns); vocabulary
diversity; first-person share; and STAR structure. The last two apply only to
behavioural prompts, detected from the question text - asking "where is your
Result?" of a salary question would be nonsense.

Proper nouns are skipped entirely when the decoder emits lowercase, since
counting zero would read as vagueness rather than as a missing signal.

On a worked example the separation is wide and every point is traceable: a
specific STAR answer scores 93 (`specificity +14`, `vocabulary +4`), a hedged
one 32 (`fillers -11`, `hedging -12`, `specificity -8`, `structure -12`),
each adjustment naming the phrases behind it.

**Phase 4 — Unified output + UI. ✅ Delivered.** `ml/profile.py` assembles a
versioned summary shipped as `expression_profile`, and the report screen now
shows it. Until this phase every signal from Phases 1-3 was computed and
displayed nowhere.

It deviates from the schema sketched in §7 in one way, deliberately. That
sketch re-nested every signal under `facial` / `vocal` / `lexical`, which
would have duplicated the whole `metrics` block in each payload and given the
same number two places to drift. What was actually missing was the
*interpretation* layer, so the profile adds a version, a headline, ranked
strengths and focus areas, and an explicit `not_measured` block - and points
at `metrics` rather than copying it.

Every finding carries the measurement behind it, because that is what makes
it actionable: "10 hedges - \"sort of\", \"kind of\", \"i think\"" can be worked
on, "hedging language" cannot. The headline leads with relevance when the
score was capped, since telling someone they answered a different question
matters more than praising their pacing. Components in the ordinary middle
band are mentioned neither way - a report that lists everything says nothing.

It is derived deterministically, so it costs no model call and is testable.

**Phase 5 — Fairness harness. ⚠️ Not delivered; blocked on data.** The
deliverable is a stratified evaluation set - real recordings across skin
tones, ages, glasses and lighting conditions - and that has to be collected,
not coded. Building the reporting harness against a dataset that does not
exist would produce a green dashboard measuring nothing, which is worse than
an honest gap.

What is needed: recordings labelled by stratum, per-stratum reporting of
landmark-detection failure rate and signal variance, and the rule that any
signal whose failure rate varies materially across strata does not affect the
score until fixed. Until then, **no claim of demographic robustness should be
made about this system**, in documentation or marketing.

**Phase 6 — Learned calibration. ◐ Pipeline delivered, model blocked on
data.** `ml/calibration.py` plus `python -m jobs.fit_calibration`. Against the
live database it currently reports `insufficient_data: 0 rated sessions; 200
needed`, and scoring runs uncalibrated - which is the correct behaviour, not a
failure.

Scope is narrower than §6 sketched, for a concrete reason: `SessionFeedback`
stores only `(ai_score, perceived_score)`, so the per-modality signals that
produced a score cannot be recovered afterwards. That supports calibrating
the score *scale*, which is what the roadmap asked for, but not re-weighting
the modalities. **Persisting the signals alongside each session is the
prerequisite** for learned weights, and is a schema change.

Four gates keep it safe to leave switched on: it refuses to fit below a
minimum sample count; it only replaces the identity mapping if it beats it on
held-out feedback; it refuses a fit that wins on error by flattening every
score towards the mean; and isotonic regression cannot reorder sessions, so a
better delivery can never calibrate below a worse one.

That third gate exists because a test caught the fit being *accepted* on pure
noise. With ratings unrelated to the score, predicting the mean for everything
genuinely beats the identity on error - roughly 25 against 33 - while
collapsing every session onto the same number. Error alone was not a
sufficient gate.

**Phase 7 — Temporal models. Not started, and correctly so.** It was always
gated on Phase 6 showing the features carry signal, and Phase 6 is gated on
feedback data. Training a TCN now would mean fitting a model with no way to
tell whether it beat the heuristic it replaced.

Dead code to remove or fix along the way: `MultimodalConfidenceNetwork` and
`train.py`/`confidence_model.joblib` are both unreferenced and currently
imply capability that does not exist.

---

## 10. What this deliberately does not do

- **Micro-expression detection** — unreachable at 10–30 Hz; would need a
  200 fps capture path and rests on contested science.
- **Personality or trait inference** — not evidentially supported, and a
  serious liability in anything adjacent to hiring.
- **Discrete emotion labels** — the face-to-emotion mapping is not reliable
  across people and contexts; dimensional affect is offered instead.
- **Deception or honesty signals** — no credible basis; explicitly excluded.
- **Any claim of demographic robustness before it is measured.**

If the product later targets employers screening candidates rather than
individuals practising, this module needs a fresh legal review before it goes
anywhere near a hiring decision.
