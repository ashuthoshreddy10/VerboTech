/**
 * The order of an interview, as pure functions over the answers so far.
 *
 * `rounds` holds every answer given, follow-ups included. `questions` is the
 * planned list: one entry for a library question, several for a mock interview.
 */

/** The next planned question, ignoring follow-ups. */
export function nextPlanned(rounds, questions) {
  const asked = rounds.filter((r) => !r.isFollowUp).length;
  return asked < questions.length
    ? { kind: "question", question: questions[asked] }
    : { kind: "done" };
}

/**
 * What happens after the latest answer.
 *
 * Each planned question gets at most one follow-up, and only when there is
 * something to follow up on: asking after silence would spend a model call on
 * a generic prompt.
 */
export function nextStep(rounds, { questions, conversational }) {
  const last = rounds[rounds.length - 1];
  const probeable = Boolean(last?.valid && last.transcript?.trim());
  if (conversational && probeable && !last.isFollowUp) return { kind: "follow-up" };
  return nextPlanned(rounds, questions);
}

const mean = (values) => values.reduce((a, b) => a + b, 0) / values.length;

/**
 * The headline for a set of answers.
 *
 * Answers without usable speech are left out of the average rather than
 * counted as zero, matching how the server treats them.
 */
export function summarise(rounds) {
  const scored = rounds.filter((r) => r.valid && typeof r.score === "number");
  const deltas = scored.map((r) => r.delta).filter((d) => typeof d === "number");
  return {
    score: scored.length ? Math.round(mean(scored.map((r) => r.score))) : null,
    delta: deltas.length ? mean(deltas) : null,
    scored: scored.length,
    total: rounds.length,
  };
}
