/** The opening question plus one follow-up. */
export const MAX_INTERVIEW_ROUNDS = 2;

/**
 * Whether the interview should continue after this round.
 *
 * A round with no usable speech ends it: there is nothing for the interviewer
 * to follow up on, and asking anyway would spend a model call to produce a
 * generic prompt.
 */
export function shouldAskFollowUp(rounds, conversational) {
  if (!conversational) return false;
  if (rounds.length >= MAX_INTERVIEW_ROUNDS) return false;
  const last = rounds[rounds.length - 1];
  return Boolean(last?.valid && last?.transcript && last.transcript.trim().length > 0);
}

/**
 * Collapse the rounds of an interview into the single result the report reads.
 *
 * A one-round session is returned untouched, so nothing about the existing
 * single-question flow changes. For a real conversation the headline score is
 * the mean of the rounds that were actually scored - a strong opening answer
 * should not carry a follow-up the candidate fumbled, and vice versa. The
 * per-round scores travel alongside it so the mean is always decomposable in
 * the report rather than being a number the user cannot account for.
 *
 * Rounds the backend rejected for lack of speech are excluded from the mean
 * rather than counted as zero, matching how the baseline treats them.
 */
export function buildInterviewResult(rounds) {
  if (!rounds || rounds.length === 0) return null;
  if (rounds.length === 1) return rounds[0];

  const scored = rounds.filter(
    (r) => r?.valid && typeof r.communication_score === "number"
  );

  // The final round carries the state the report needs as-is: the streak the
  // server awarded, the replay of the take still in memory, and the telemetry
  // of the answer the user just gave.
  const base = rounds[rounds.length - 1];
  if (scored.length === 0) {
    return { ...base, rounds, isConversation: true };
  }

  const mean = (values) => values.reduce((a, b) => a + b, 0) / values.length;
  const meanScore = Math.round(mean(scored.map((r) => r.communication_score)));
  const deltas = scored
    .map((r) => r.deltaConfidenceVsCasual)
    .filter((d) => typeof d === "number");

  return {
    ...base,
    communication_score: meanScore,
    avgConfidence: meanScore,
    deltaConfidenceVsCasual: deltas.length ? mean(deltas) : base.deltaConfidenceVsCasual,
    rounds,
    isConversation: true,
  };
}
