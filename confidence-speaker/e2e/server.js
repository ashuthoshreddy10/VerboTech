/** A simulated VerboTech server whose every failure can be chosen. */

export const RESULT = {
  type: "final_result", valid: true, session_id: 7, mode: "voice", communication_score: 72, score_kind: "full",
  score_range: [66, 78], delta_score: 0, critique: "You gave a clear reason.", score_version: 2,
  skills: { relevance: 80, reasoning: 70, evidence: 60 },
  transcript: { text: "I found the slow query first and added an index because it blocked every other request we had.", words: [] },
  metrics: { relevance: { relevance_score: 80 }, speech: { pause_count: 1, speech_ratio: 0.8, hesitations: [] } },
};

const QUESTIONS = [{ id: "q1", text: "Tell me about a problem you solved.", category: "behavioral", difficulty: "medium", duration: 90 }];

/** `routes`: `{ "GET /api/x": body | { status, detail } | (request) => either }`. */
export async function mockApi(page, routes = {}) {
  const calls = [];
  const all = {
    "GET /health": { status: "ok", database: "ok", llm: "ok" },
    "GET /api/pilot/access": { allowed: true, admin: false, rater: false, reason: null, message: "", invite_only: true },
    "GET /api/account/consent": { accepted: true, current_version: "1" },
    "GET /api/questions": QUESTIONS,
    "POST /api/client-errors": {},
    ...routes,
  };
  await page.route((url) => url.pathname === "/health" || url.pathname.startsWith("/api/"), async (route) => {
    const request = route.request();
    const key = `${request.method()} ${new URL(request.url()).pathname}`;
    calls.push(key);
    let reply = all[key];
    if (typeof reply === "function") reply = await reply(request);
    if (reply === "offline") return route.abort();
    if (reply === undefined) reply = { status: 503, detail: "Not available in this test." };
    const failed = typeof reply?.status === "number";
    return route.fulfill({ status: failed ? reply.status : 200, json: failed ? { detail: reply.detail } : reply });
  });
  return calls;
}

/**
 * `finish(ws, connection)` runs when the browser asks for the score.
 * `opened(ws, connection)` runs once the browser has signed in to the stream.
 */
export async function mockStream(page, { finish, opened, refuse } = {}) {
  const connections = [];
  await page.routeWebSocket(/\/ws\/stream\//, (ws) => {
    const connection = { url: ws.url(), samples: 0, hello: 0, finishes: [], first: null };
    connections.push(connection);
    if (refuse?.(connections.length)) {
      ws.close({ code: 1011, reason: "down" });
      return;
    }
    ws.send(JSON.stringify({ type: "ready" }));
    ws.onMessage((message) => {
      if (typeof message !== "string") {
        connection.first ??= "audio";
        connection.samples += message.length / 4;
        ws.send(JSON.stringify({ type: "live_vad", speech_present: true, status: "speaking", prob: 0.9, speech_seconds: connection.samples / 16000 }));
        return;
      }
      const data = JSON.parse(message);
      connection.first ??= data.type;
      if (data.type === "hello") {
        connection.hello += 1;
        connection.helloAt = Date.now();
        ws.send(JSON.stringify({ type: "hello_ack", vad_model_loaded: true }));
        opened?.(ws, connection, connections.length);
      }
      if (data.action === "finish") {
        connection.finishes.push(data);
        ws.send(JSON.stringify({ type: "analysis_started" }));
        (finish || ((s) => s.send(JSON.stringify(RESULT))))(ws, connection);
      }
    });
  });
  return connections;
}

/** From the library to the "Start recording" button, and past it. */
export async function startRecording(page, { video = false } = {}) {
  await page.goto("/practice");
  if (video) await page.getByRole("button", { name: /^Voice and camera/ }).click();
  await page.getByRole("button", { name: /^Continue/ }).click();
  await page.getByRole("button", { name: "Start recording" }).click();
}
