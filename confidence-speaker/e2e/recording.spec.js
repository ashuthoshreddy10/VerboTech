import { expect, test } from "@playwright/test";
import { RESULT, mockApi, mockStream, startRecording } from "./server.js";

const finish = (page) => page.getByRole("button", { name: "Finish answer" });
const reply = (extra) => (ws) => ws.send(JSON.stringify({ type: "final_result", valid: false, ...extra }));

test.beforeEach(async ({ context }) => {
  await context.grantPermissions(["microphone", "camera"]);
});

test("records, signs in before sending sound, and shows the report", async ({ page }) => {
  await mockApi(page);
  const streams = await mockStream(page);
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(16000);
  await finish(page).click();
  await expect(page.getByText("You gave a clear reason.")).toBeVisible();
  await expect(page.getByText("72")).toBeVisible();
  expect(streams).toHaveLength(1);
  expect(streams[0].first).toBe("hello");
  expect(streams[0].finishes[0].question_prompt).toBe("Tell me about a problem you solved.");
});

test("pressing finish twice sends one answer", async ({ page }) => {
  await mockApi(page);
  const streams = await mockStream(page);
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(8000);
  await finish(page).evaluate((button) => { button.click(); button.click(); });
  await expect(page.getByText("You gave a clear reason.")).toBeVisible();
  expect(streams[0].finishes).toHaveLength(1);
});

test("a blocked microphone is explained and can be tried again", async ({ page, context }) => {
  await context.clearPermissions();
  await mockApi(page);
  const streams = await mockStream(page);
  await startRecording(page);
  await expect(page.getByText(/Microphone access was blocked/)).toBeVisible();
  expect(streams).toHaveLength(0);
  await context.grantPermissions(["microphone"]);
  await page.getByRole("button", { name: "Try again" }).click();
  await page.getByRole("button", { name: "Start recording" }).click();
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(1000);
});

for (const [name, message] of [["NotFoundError", /No microphone was found/], ["NotReadableError", /in use by another application/]]) {
  test(`microphone fault ${name} is explained`, async ({ page }) => {
    await page.addInitScript((error) => {
      navigator.mediaDevices.getUserMedia = async () => { throw new DOMException("x", error); };
    }, name);
    await mockApi(page);
    await mockStream(page);
    await startRecording(page);
    await expect(page.getByText(message)).toBeVisible();
  });
}

test("a blocked camera does not stop the voice", async ({ page, context }) => {
  await context.clearPermissions();
  await context.grantPermissions(["microphone"]);
  await mockApi(page);
  const streams = await mockStream(page);
  await startRecording(page, { video: true });
  await expect(page.getByText("The camera is blocked. Your voice is still being recorded and scored.")).toBeVisible();
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(8000);
  await finish(page).click();
  await expect(page.getByText("You gave a clear reason.")).toBeVisible();
});

test("a microphone unplugged while recording is reported", async ({ page }) => {
  await page.addInitScript(() => {
    const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (want) => (window.lastStream = await real(want));
  });
  await mockApi(page);
  const streams = await mockStream(page);
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(8000);
  await page.evaluate(() => window.lastStream.getAudioTracks()[0].dispatchEvent(new Event("ended")));
  await expect(page.getByText(/The microphone was disconnected/)).toBeVisible();
});

test("a dropped connection loses nothing that was said", async ({ page }) => {
  await mockApi(page);
  let socket;
  const streams = await mockStream(page, { opened: (ws) => { socket = ws; }, refuse: (n) => n === 2 });
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(24000);
  const before = streams[0].samples;
  await socket.close({ code: 1011, reason: "gone" });
  await expect(page.getByText(/Keep talking: your answer is kept here/)).toBeVisible();
  // The first try is refused too, so sound is recorded while there is no connection.
  await expect.poll(() => streams[2]?.samples ?? 0, { timeout: 10_000 }).toBeGreaterThan(before + 16000);
  await expect(page.getByText(/Keep talking/)).toBeHidden();
  // More arrived than could have been spoken since: the earlier part was sent again.
  const live = ((Date.now() - streams[2].helloAt) / 1000) * 16000;
  expect(streams[2].samples - live).toBeGreaterThan(before * 0.9);
  await finish(page).click();
  await expect(page.getByText("You gave a clear reason.")).toBeVisible();
  expect(streams[2].url).toBe(streams[0].url);
  expect(streams[2].hello).toBe(1);
});

test("finishing while disconnected waits for the connection", async ({ page }) => {
  await mockApi(page);
  let socket;
  const streams = await mockStream(page, { opened: (ws) => { socket = ws; }, refuse: (n) => n === 2 });
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(24000);
  const before = streams[0].samples;
  await socket.close({ code: 1011, reason: "gone" });
  await finish(page).click();
  await expect(page.getByText("You gave a clear reason.")).toBeVisible({ timeout: 10_000 });
  expect(streams[2].samples).toBeGreaterThanOrEqual(before);
});

test("a server that keeps failing is not called for ever", async ({ page }) => {
  await mockApi(page);
  const streams = await mockStream(page, { refuse: () => true });
  await startRecording(page);
  await expect(page.getByText(/The connection has not come back/)).toBeVisible({ timeout: 25_000 });
  expect(streams).toHaveLength(6);
});

test("a server that accepts and then fails is not called for ever", async ({ page }) => {
  await mockApi(page);
  const streams = [];
  await page.routeWebSocket(/\/ws\/stream\//, (ws) => {
    streams.push(1);
    ws.send(JSON.stringify({ type: "ready" }));
    ws.onMessage(() => ws.close({ code: 1011, reason: "down" }));
  });
  await startRecording(page);
  await expect(page.getByText(/The connection has not come back/)).toBeVisible({ timeout: 25_000 });
  expect(streams).toHaveLength(6);
});

test("a score finished after the connection dropped is found", async ({ page }) => {
  let asked = 0;
  const { transcript, ...report } = RESULT;
  await mockApi(page, {
    "GET /api/reports/7": { id: 7, title: "Q", transcript: transcript.text, report },
  });
  const streams = await mockStream(page, { finish: (ws) => ws.close({ code: 1011, reason: "gone" }) });
  await page.route("**/api/recordings/**", (route) =>
    route.fulfill({ json: ++asked < 3 ? { state: "working", session_id: null } : { state: "done", session_id: 7 } }));
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(8000);
  await finish(page).click();
  await expect(page.getByText(/we are looking for it/)).toBeVisible();
  await expect(page.getByText("You gave a clear reason.")).toBeVisible({ timeout: 15_000 });
});

test("a lost answer says so and offers another go", async ({ page }) => {
  await mockApi(page);
  const streams = await mockStream(page, { finish: (ws) => ws.close({ code: 1011, reason: "gone" }) });
  await page.route("**/api/recordings/**", (route) => route.fulfill({ json: { state: "unknown", session_id: null } }));
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(8000);
  await finish(page).click();
  await expect(page.getByText(/no score was stored/)).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Answer it again" }).click();
  await expect(page.getByRole("button", { name: "Start recording" })).toBeVisible();
});

test("scoring that never answers is given up on", async ({ page }) => {
  await page.clock.install();
  await mockApi(page);
  const streams = await mockStream(page, { finish: () => {} });
  await page.route("**/api/recordings/**", (route) => route.fulfill({ json: { state: "unknown", session_id: null } }));
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(8000);
  await finish(page).click();
  await expect(page.getByText("Scoring your answer")).toBeVisible();
  await page.clock.fastForward(46_000);
  await expect(page.getByText(/Scoring took too long/)).toBeVisible({ timeout: 15_000 });
});

for (const [status, message] of [
  ["analysis_error", /Something went wrong on our side/], ["rate_limited", /finished several sessions very quickly/],
  ["insufficient_speech", /We could not hear enough speech/],
]) {
  test(`an answer refused as ${status} is explained`, async ({ page }) => {
    await mockApi(page);
    const streams = await mockStream(page, { finish: reply({ status }) });
    await startRecording(page);
    await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(8000);
    await finish(page).click();
    await expect(page.getByText(message)).toBeVisible();
  });
}

test("a report without the AI judge says what is missing", async ({ page }) => {
  await mockApi(page);
  const streams = await mockStream(page, {
    finish: (ws) => ws.send(JSON.stringify({ ...RESULT, score_kind: "delivery_only", metrics: { speech: {} }, critique: null, skills: null })),
  });
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(8000);
  await finish(page).click();
  await expect(page.getByText(/delivery only|only how you|how you said it/i).first()).toBeVisible();
});

test("a report with nothing but a score still opens", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await mockApi(page);
  const streams = await mockStream(page, {
    finish: (ws) => ws.send(JSON.stringify({ type: "final_result", valid: true, communication_score: 51 })),
  });
  await startRecording(page);
  await expect.poll(() => streams[0]?.samples ?? 0).toBeGreaterThan(8000);
  await finish(page).click();
  await expect(page.getByText("51").first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("losing access while recording is explained", async ({ page }) => {
  await mockApi(page);
  await mockStream(page, { opened: (ws) => ws.close({ code: 4410, reason: "not invited" }) });
  await startRecording(page);
  await expect(page.getByText(/Your access to the trial has ended/).first()).toBeVisible();
});
