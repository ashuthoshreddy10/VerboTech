import { authorizedFetch } from "./apiClient";
import { auth } from "./firebase";

/** Older versions kept transcripts here, unencrypted and shared by accounts. */
const LEGACY_HISTORY_KEY = "confidence_sessions";

export function clearLocalData() {
  try {
    localStorage.removeItem(LEGACY_HISTORY_KEY);
  } catch {
    // Storage is unavailable, so nothing is stored in it.
  }
}

/**
 * Scored sessions from the server, oldest first.
 *
 * Throws when they cannot be loaded: showing "no sessions yet" to someone
 * whose history failed to load would tell them their work was lost.
 */
export async function getSessions() {
  const uid = auth.currentUser?.uid;
  if (!uid) return [];
  const res = await authorizedFetch(`/api/sessions/${encodeURIComponent(uid)}`);
  if (!res.ok) throw new Error("Your history could not be loaded.");
  const rows = await res.json();
  return (
    rows
      // Earlier versions saved attempts with no speech as a score of 0.
      .filter((r) => typeof r.avgConfidence === "number" && r.avgConfidence > 0)
      .map((r) => ({
        id: r.id,
        title: r.scenarioTitle || "Practice question",
        category: r.category,
        mode: r.mode,
        score: r.avgConfidence,
        version: r.scoreVersion || 1,
        legacy: typeof r.legacyScore === "number" ? r.legacyScore : null,
        delta: typeof r.deltaScore === "number" ? r.deltaScore : null,
        duration: r.duration,
        time: r.time,
        hasReport: Boolean(r.hasReport),
      }))
  );
}
