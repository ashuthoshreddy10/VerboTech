/** One scored answer, in the shape every report component reads. */

export const SKILL_LABELS = {
  relevance: "Answered the question",
  structure: "Structure",
  specificity: "Specific detail",
  impact: "Showing impact",
  clarity: "Clarity",
  reasoning: "Reasoning",
  evidence: "Evidence",
  explanation: "Explaining",
  organization: "Order of ideas",
  conciseness: "Conciseness",
  correctness: "Factual accuracy",
  delivery: "Vocal delivery",
  fluency: "Flow and pauses",
  language: "Word choice",
  presence: "On-camera presence",
};

/** Names for the parts of a score that are not skills in their own right. */
export const PART_LABELS = {
  ...SKILL_LABELS,
  pace: "Pace",
  pauses: "Pauses",
  fillers: "Filler words",
  vocal_variety: "Vocal variety",
  // exercises
  recognition: "Noticing the challenge",
  composure: "Staying with the question",
  clarification: "Clarifying",
  reconstruction: "Rebuilding the reasoning",
  return: "Returning to the point",
  response_quality: "Final response",
  concepts: "Explaining ideas",
  tradeoffs: "Weighing alternatives",
  adaptability: "Adapting",
  transfer: "Using the approach again",
  generalisation: "Naming the principle",
  decomposition: "Breaking it down",
  constraints: "Noticing constraints",
  decision: "Reaching a decision",
  clarification_decision: "Knowing when to ask",
  assumptions: "Stating assumptions",
  uncertainty: "Handling uncertainty",
  judgment: "Independent judgement",
  fluency_english: "Fluency",
  vocabulary: "Vocabulary",
  professional_expression: "Professional phrasing",
};

export const partLabel = (name) => PART_LABELS[name] || name.replaceAll("_", " ");

export const CATEGORY_LABELS = {
  casual: "Warm-up",
  personal: "About you",
  introduction: "Introduction",
  behavioral: "Behavioural",
  behavioural: "Behavioural",
  self_evaluation: "Self-assessment",
  weakness: "Weaknesses",
  situational: "Situational",
  leadership: "Leadership",
  pitch: "Pitch",
  closing: "Closing",
  growth: "Growth",
  "role-specific": "Role-specific",
};

export function categoryLabel(category) {
  if (!category) return "General";
  return CATEGORY_LABELS[category] || category.charAt(0).toUpperCase() + category.slice(1).replaceAll("_", " ");
}

/** good / fair / poor, for colour. Always shown next to the number itself. */
export function tone(score) {
  if (typeof score !== "number") return "none";
  if (score >= 70) return "good";
  return score >= 40 ? "fair" : "poor";
}

const TECHNICAL = {
  timeout: "Scoring took too long and was stopped.",
  socket_closed: "The connection to the server dropped before your answer could be scored.",
  request_failed: "Your answer could not be sent for scoring.",
  analysis_error: "Something went wrong on our side while scoring your answer.",
  error: "Something went wrong on our side while scoring your answer.",
  rate_limited: "You have finished several sessions very quickly. Wait a minute and try again.",
  unauthorized: "Your sign-in expired. Sign in again to continue.",
  connection_lost: "The connection dropped while your answer was being scored, and no score was stored.",
  already_sent: "This answer was already sent. Look for it in your history.",
  not_invited: "Your access to the trial has ended.",
  not_run: "Your answer could not be sent for scoring.",
  consent_required: "Accept the privacy notice before recording.",
};

/** Why an answer has no score, keeping our failures apart from silence. */
export function describeFailure(status) {
  if (TECHNICAL[status]) {
    return { technical: true, title: "This answer was not scored", detail: TECHNICAL[status] };
  }
  return {
    technical: false,
    title: "We could not hear enough speech",
    detail:
      "Silence and background noise are never scored. Check that the right microphone is selected, then speak for at least a few seconds.",
  };
}

/** From a live analysis frame, or a stored report with `valid: true` added. */
export function toAnswer(analysis, question, extra = {}) {
  const valid = Boolean(analysis.valid) && typeof analysis.communication_score === "number";
  const transcript = analysis.transcript;
  const relevance = analysis.metrics?.relevance || {};
  return {
    id: analysis.session_id ?? null,
    question: question?.text || "Practice question",
    category: question?.category || null,
    isFollowUp: Boolean(question?.isFollowUp),
    mode: analysis.mode || "voice",
    valid,
    status: analysis.status || "unknown",
    score: valid ? Math.max(0, Math.min(100, Math.round(analysis.communication_score))) : null,
    delta: typeof analysis.delta_score === "number" ? analysis.delta_score : null,
    // Without a relevance check the score covers delivery alone.
    deliveryOnly: valid && analysis.score_kind === "delivery_only",
    cappedBy: analysis.score_capped_by || null,
    // The range the score would fall in if it were judged again, and why.
    range: valid && Array.isArray(analysis.score_range) ? analysis.score_range : null,
    dimensions: analysis.readiness?.dimensions || null,
    evidence: analysis.answer_evidence || {},
    hesitations: analysis.metrics?.speech?.hesitations || [],
    critique: analysis.critique || "",
    skills: analysis.skills || {},
    relevance: relevance.relevance_score ?? null,
    profile: analysis.expression_profile || null,
    pauseCount: analysis.metrics?.speech?.pause_count ?? 0,
    speechRatio: analysis.metrics?.speech?.speech_ratio ?? null,
    transcript: (typeof transcript === "string" ? transcript : transcript?.text) || "",
    words: transcript?.words || null,
    streak: analysis.streak || null,
    ...extra,
  };
}
