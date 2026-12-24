import { auth } from "./firebase";
import { BACKEND_URL } from "../config";

/**
 * Every REST endpoint that touches session/feedback data or triggers an LLM
 * call now requires a Firebase ID token; the backend verifies it against
 * Google's public certs and rejects anything else with 401. This is the one
 * place that attaches it, so no call site can forget.
 *
 * `getIdToken()` (no force-refresh) is intentional: the Firebase SDK already
 * refreshes the cached token transparently as it nears expiry, so this never
 * makes an extra network round-trip for a token that is still valid.
 */
async function getAuthHeader() {
  const user = auth.currentUser;
  if (!user) {
    throw new Error("Not signed in.");
  }
  const token = await user.getIdToken();
  return { Authorization: `Bearer ${token}` };
}

/**
 * fetch() wrapper that attaches the current user's ID token.
 * Throws before making a request if nobody is signed in, so callers get a
 * clear error instead of a confusing 401 from the server.
 */
export async function authorizedFetch(path, options = {}) {
  const authHeader = await getAuthHeader();
  return fetch(`${BACKEND_URL}${path}`, {
    ...options,
    headers: {
      ...(options.headers || {}),
      ...authHeader,
    },
  });
}

/**
 * JSON request that returns the parsed body, or throws an Error whose message
 * is fit to show the user.
 */
export async function api(path, { method = "GET", body } = {}) {
  let res;
  try {
    res = await authorizedFetch(path, {
      method,
      ...(body !== undefined && {
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    });
  } catch (err) {
    console.warn(`${method} ${path} failed`, err);
    throw new Error("The server could not be reached. Check your connection and try again.", { cause: err });
  }
  if (res.ok) return res.json();
  if (res.status === 429) throw new Error("That was a lot of requests. Wait a minute and try again.");
  const detail = (await res.json().catch(() => null))?.detail;
  throw new Error(
    typeof detail === "string" ? detail : `Something went wrong (${res.status}). Please try again.`
  );
}

/**
 * The browser's UTC offset in minutes, in the sign convention the server
 * expects (positive east of Greenwich).
 *
 * `Date.getTimezoneOffset()` returns the opposite sign to everything else -
 * it is minutes to ADD to local time to reach UTC, so India (UTC+5:30)
 * reports -330. Negating it here keeps the wire format conventional and the
 * server's clamp to real-world offsets meaningful.
 */
export function utcOffsetMinutes() {
  return -new Date().getTimezoneOffset();
}

/** The practice library, optionally filtered. */
export async function fetchQuestions({ category, difficulty } = {}) {
  const params = new URLSearchParams();
  if (category) params.set("category", category);
  if (difficulty) params.set("difficulty", difficulty);
  const qs = params.toString();
  const res = await authorizedFetch(`/api/questions${qs ? `?${qs}` : ""}`);
  if (!res.ok) throw new Error(`Could not load questions (${res.status})`);
  return res.json();
}

/** Today's challenge plus the user's streak state. */
export async function fetchDailyChallenge() {
  const res = await authorizedFetch(`/api/daily?tz_offset=${utcOffsetMinutes()}`);
  if (!res.ok) throw new Error(`Could not load the daily challenge (${res.status})`);
  return res.json();
}

/** The signed-in user's streak state on its own. */
export async function fetchStreak() {
  const res = await authorizedFetch(`/api/streak?tz_offset=${utcOffsetMinutes()}`);
  if (!res.ok) throw new Error(`Could not load streak (${res.status})`);
  return res.json();
}

/**
 * The interviewer's follow-up question for conversational mode.
 *
 * Resolves to null whenever no follow-up could be written - the LLM was
 * unreachable, or there was nothing in the answer to probe. The caller ends
 * the interview in that case rather than asking something generic.
 */
export async function fetchFollowUpQuestion({ questionPrompt, transcript, mode, relevance, sessionId, persona }) {
  try {
    const res = await authorizedFetch("/api/follow-up", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        questionPrompt: questionPrompt || "",
        transcript: transcript || "",
        mode: mode || "video",
        relevance: typeof relevance === "number" ? relevance : null,
        session_id: sessionId ?? null,
        persona: persona || "neutral",
      }),
    });
    if (!res.ok) return null;
    const data = await res.json();
    return data?.question ? data : null;
  } catch (err) {
    console.warn("Follow-up question unavailable:", err);
    return null;
  }
}

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * The stored report of a recording whose connection dropped while it was being
 * scored, or null. The server finishes scoring whether or not anyone listens.
 */
export async function recoverAnswer(recordingId, { waitMs = 60000, everyMs = 2500 } = {}) {
  const until = Date.now() + waitMs;
  let unknown = 0;
  while (Date.now() < until) {
    try {
      const { state, session_id: id } = await api(`/api/recordings/${encodeURIComponent(recordingId)}`);
      if (state === "done") {
        const row = await api(`/api/reports/${id}`);
        return { ...row.report, valid: true, session_id: id, transcript: row.transcript };
      }
      // Never arrived, or could not be scored. Asked twice, in case it is
      // being handled by another copy of the server.
      if (state === "unknown" && ++unknown >= 3) return null;
    } catch (err) {
      console.warn("Could not ask about the recording yet:", err.message);
    }
    await pause(everyMs);
  }
  return null;
}

/** ID token for the WebSocket handshake, or null if nobody is signed in. */
export async function getCurrentIdToken() {
  const user = auth.currentUser;
  if (!user) return null;
  try {
    return await user.getIdToken();
  } catch (err) {
    console.error("Failed to fetch ID token:", err);
    return null;
  }
}
