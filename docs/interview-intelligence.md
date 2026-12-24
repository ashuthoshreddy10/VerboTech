# Interview Intelligence

How the ten version 2 features work. Status and evidence for each is in the
[release readiness report](release-readiness.md).

| Feature | Code | Where it is on the site |
|---|---|---|
| Reasoning graph and gap finder | `intelligence/reasoning.py` | Report |
| Claim memory | `intelligence/claims.py` | Report, "What you have said", follow-up questions |
| Answer arena | `intelligence/arena.py` | Report |
| Recovery, ladder, transfer, zero-cue | `intelligence/training.py`, `mastery.py` | Train |
| Speaking habits | `intelligence/twin.py` | Speaking habits |
| Own language to English | `intelligence/multilingual.py` | Train |
| Readiness profile | `intelligence/service.py`, `ml/scoring/readiness.py` | Readiness |

## Rules every feature follows

1. **Work from the stored transcript**, never from text the browser claims was said.
2. **Quote or drop.** Anything the model says about an answer must come with words
   that are in the transcript (`grounding.py`). Unsupported findings are removed.
3. **Never invent.** A rewritten answer with a number or name the speaker did not
   say is rejected. Missing facts become `[gaps]`.
4. **Say when it failed.** No feature returns a made-up result when the model is
   unavailable. It returns nothing, and the site says so.
5. **Pay once.** Results are stored per answer, and one lock per answer and task
   stops two tabs from paying twice.
6. **Judge content, not people.** Accent, hesitation, stammering and grammar are
   never content faults, and a difference between answers is a question, not a lie.

## Claim memory

Up to 8 facts are taken from an answer, each with its quote. New facts are
matched to earlier ones by word overlap, and at most 6 pairs go to the model,
which labels them consistent, clarification, evolution, ambiguous or
contradiction. Only the last two are raised, in neutral words. The person can say
that both are true, which one is right, or ignore it. Deleting a report, a fact or
the setting deletes the memory.

## Choices, and what was left out

| Considered | Decision | Reason |
|---|---|---|
| Vector database or pgvector for claims | Not used | One person has a few hundred claims. Word overlap on subjects takes milliseconds and can be explained |
| Mem0, Graphiti or Zep | Not used | A second service and more model calls for what two tables do ([comparison](https://vectorize.io/articles/mem0-vs-zep)) |
| Bayesian knowledge tracing ([pyBKT](https://arxiv.org/abs/2105.00385)) | Not used | Needs many learners' data to fit. An [Elo-like update](https://arxiv.org/pdf/1910.12581) works from the first answer |
| Training our own argument model | Not now | No labelled interview data. Language models already do well with a fixed schema ([COLING 2025](https://aclanthology.org/2025.coling-main.442.pdf)) |
| One prompt that writes and judges alternatives | Split in two | Judges prefer text by position and by themselves ([2506.22316](https://arxiv.org/html/2506.22316v2)). Versions are shuffled and judged unlabelled |
| Kafka, Kubernetes, microservices | Not used | One API, one worker and one database are far from their limits |
| Moving the site to TypeScript | Not done | Large risk to working screens for no user benefit now |

The arena judge is the same model that writes the versions, so some self-preference
may remain. In live runs the original often ties with the rewrites, which is a
good sign but not proof.

## Languages

Telugu, Hindi, Tamil, Kannada, Malayalam, Marathi, Bengali, Gujarati, Urdu,
Spanish and French. To add one, add an entry to `LANGUAGES`. Reasoning is judged
from the first language only; the English answer is judged for wording only.

Speech in these languages needs the multilingual Whisper model
(`WHISPER_MULTILINGUAL_MODEL`, about 480 MB for `small`), downloaded on first use.
Typing always works. General models are much weaker on Indian languages than on
English ([Vistaar](https://github.com/AI4Bharat/vistaar)), so the person checks the
text before it is used.
