import { authorizedFetch } from "./apiClient";
import { auth } from "./firebase";

const HISTORY_KEY = "confidence_sessions";
const MAX_LOCAL_SESSIONS = 200;

/**
 * Persist the rich session payload for the History screen.
 *
 * Only localStorage is written here. The backend row is created once, by
 * Speaking.jsx, as soon as the analysis returns; posting again from this
 * function inserted a second, partially-populated row for every session and
 * skewed the history and trend charts.
 */
export async function saveSession(session) {
  if (!session) return;

  try {
    const existing = JSON.parse(localStorage.getItem(HISTORY_KEY)) || [];
    const history = Array.isArray(existing) ? existing : [];
    history.push(session);
    // Bound the entry: localStorage quotas are small and a session payload
    // carries a full transcript.
    localStorage.setItem(
      HISTORY_KEY,
      JSON.stringify(history.slice(-MAX_LOCAL_SESSIONS))
    );
  } catch (err) {
    console.error("Failed to save session to local history:", err);
  }
}

function readLocalSessions() {
  try {
    const parsed = JSON.parse(localStorage.getItem(HISTORY_KEY)) || [];
    return Array.isArray(parsed) ? parsed : [];
  } catch (err) {
    console.error("Failed to parse local session history:", err);
    return [];
  }
}

/** A server history row in the shape the screens already read. */
function fromServerRow(row) {
  return {
    id: row.id,
    questionId: row.questionId,
    scenarioTitle: row.scenarioTitle,
    category: row.category,
    difficulty: row.difficulty,
    mode: row.mode,
    avgConfidence: row.avgConfidence,
    // The server calls this `deltaScore`; the screens read the local name.
    deltaConfidenceVsCasual: row.deltaScore,
    duration: row.duration,
    time: row.time,
    valid: true, // the server only stores sessions that were scored
  };
}

/**
 * Session history for the History and Trends screens.
 *
 * The server is the source of truth: it holds a row for every scored session,
 * written the moment the analysis returns. localStorage only holds the ones
 * the user explicitly saved from the report screen, and only on this device -
 * so reading it alone left the trend screens empty for anyone who finished a
 * session without pressing "Save & Exit", and on every new device.
 *
 * Local entries still win where they overlap, because they carry the richer
 * payload (transcript, telemetry) that the server row does not, and any local
 * session missing server-side - persistence failed, or the user was offline -
 * is kept rather than dropped.
 */
export async function getSessions() {
  const local = readLocalSessions();

  let remote = [];
  try {
    const uid = auth.currentUser?.uid;
    if (uid) remote = (await getRemoteSessions(uid)).map(fromServerRow);
  } catch (err) {
    console.warn("Falling back to local history:", err);
  }

  if (remote.length === 0) return local;

  const byId = new Map(remote.map((s) => [s.id, s]));
  for (const session of local) {
    if (session?.id != null && byId.has(session.id)) {
      byId.set(session.id, { ...byId.get(session.id), ...session });
    }
  }

  const merged = [...byId.values(), ...local.filter((s) => s?.id == null)];
  return merged.sort((a, b) => new Date(a.time || 0) - new Date(b.time || 0));
}

/** Server-side history, used when the user signs in on a new device. */
export async function getRemoteSessions(userId) {
  if (!userId) return [];
  try {
    // The server only ever returns the signed-in caller's own history
    // regardless of this path segment, so this only succeeds when userId is
    // the current user's own uid.
    const res = await authorizedFetch(`/api/sessions/${encodeURIComponent(userId)}`);
    if (!res.ok) return [];
    const data = await res.json();
    return Array.isArray(data) ? data : [];
  } catch (err) {
    console.warn("Remote history unavailable:", err);
    return [];
  }
}

/**
 * Mean score across low-stakes ("casual") sessions.
 *
 * Sessions the backend rejected for lack of speech carry a null score and are
 * excluded, so an aborted attempt cannot drag the personal baseline down.
 */
export async function getBaselineConfidence() {
  const sessions = await getSessions();

  const casual = sessions.filter(
    (s) =>
      s.category === "casual" &&
      s.valid !== false &&
      typeof s.avgConfidence === "number"
  );

  if (casual.length === 0) return null;
  return casual.reduce((acc, s) => acc + s.avgConfidence, 0) / casual.length;
}
