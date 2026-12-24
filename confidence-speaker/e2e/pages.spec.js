import { expect, test } from "@playwright/test";
import { mockApi } from "./server.js";

const blocked = (reason, message) => ({ allowed: false, admin: false, rater: false, reason, message, invite_only: true });

test("nobody records before accepting the privacy notice", async ({ page }) => {
  let accepted = false;
  await mockApi(page, {
    "GET /api/account/consent": () => ({ accepted, current_version: "1" }),
    "POST /api/account/consent": () => { accepted = true; return { status: "accepted" }; },
  });
  await page.goto("/practice");
  await expect(page.getByRole("heading", { name: "Before you record" })).toBeVisible();
  const go = page.getByRole("button", { name: "Continue" });
  await expect(go).toBeDisabled();
  await page.getByLabel(/18 or older/).check();
  await expect(go).toBeDisabled();
  await page.getByLabel(/I agree/).check();
  await go.click();
  await expect(page.getByRole("heading", { name: "Practise one question" })).toBeVisible();
});

test("someone without an invitation sees why and nothing else loads", async ({ page }) => {
  const calls = await mockApi(page, { "GET /api/pilot/access": blocked("not_invited", "This address has not been invited.") });
  await page.goto("/practice");
  await expect(page.getByText("This address has not been invited.")).toBeVisible();
  await expect(page.getByText("Signed in as person@example.com.")).toBeVisible();
  expect(calls.filter((c) => c.includes("/api/") && !c.includes("pilot/access"))).toEqual([]);
});

test("an unverified person can verify and come in", async ({ page }) => {
  let verified = false;
  await mockApi(page, {
    "GET /api/pilot/access": () => (verified ? { allowed: true, admin: false, rater: false } : blocked("verify_email", "Verify your email address first.")),
  });
  await page.goto("/practice");
  await page.getByRole("button", { name: "Send verification email" }).click();
  await expect(page.getByText(/Email sent to person@example.com/)).toBeVisible();
  verified = true;
  await page.getByRole("button", { name: "I have verified it" }).click();
  await expect(page.getByRole("heading", { name: "Practise one question" })).toBeVisible();
});

test("someone removed can still delete their data", async ({ page }) => {
  const calls = await mockApi(page, {
    "GET /api/pilot/access": blocked("revoked", "Your access to the trial has ended."), "DELETE /api/account": { status: "deleted" },
  });
  await page.goto("/app");
  await page.getByRole("button", { name: "Delete my data" }).click();
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByText("Your data has been deleted.")).toBeVisible();
  expect(calls).toContain("DELETE /api/account");
});

test("a server that cannot be reached is explained, and trying again works", async ({ page }) => {
  let up = false;
  await mockApi(page, { "GET /api/pilot/access": () => (up ? { allowed: true } : "offline") });
  await page.goto("/practice");
  await expect(page.getByText(/The server could not be reached/)).toBeVisible();
  up = true;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: "Practise one question" })).toBeVisible();
});

test("a slow page shows that it is loading", async ({ page }) => {
  let release;
  const wait = new Promise((resolve) => { release = resolve; });
  await mockApi(page, { "GET /api/reports/5": async () => { await wait; return { status: 404, detail: "Report not found." }; } });
  await page.goto("/report/5");
  await expect(page.getByRole("status").first()).toContainText("Loading");
  release();
  await expect(page.getByText("Report not found.")).toBeVisible();
});

test("a report whose transcript expired still opens", async ({ page }) => {
  await mockApi(page, {
    "GET /api/reports/5": { id: 5, title: "Old question", category: "general", duration: 30, time: "2026-01-01T10:00:00Z", transcript: "", report: { communication_score: 64 } },
  });
  await page.goto("/report/5");
  await expect(page.getByText("No transcript was kept for this answer.")).toBeVisible();
});

test("feedback is sent, and kept on the page if it fails", async ({ page }) => {
  let ok = false;
  await mockApi(page, { "POST /api/pilot/feedback": () => (ok ? { status: "recorded" } : { status: 503, detail: "Persistence layer error." }) });
  await page.goto("/tell-us");
  const box = page.getByLabel(/What happened/);
  await box.fill("The score did not change.");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("Persistence layer error.")).toBeVisible();
  await expect(box).toHaveValue("The score did not change.");
  ok = true;
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("Your feedback has been sent.")).toBeVisible();
});

const HEALTH = {
  days: 7, people: { invited: 3, joined: 2, active: 1, limit: 50 },
  answers: { attempted: 9, scored: 7, without_judge: 1, not_scored: { insufficient_speech: 2 }, median_seconds: 6.2, slowest_tenth_seconds: 21, by_day: {} },
  exercises: { started: 2, finished: 1 }, browser_errors: [{ message: "x is undefined", page: "/practice", count: 2 }],
  feedback: { count: 1, median_rating: 4, ratings: 1 }, server: { ai: "unavailable", queue: "not used", stored_answers: 7 },
};

test("an admin sees health and invites someone", async ({ page }) => {
  const members = [{ email: "a.person.with.a.long.address@department.example.com", role: "participant", status: "joined", invited_at: "2026-12-20T10:00:00Z", joined_at: "2026-12-21T10:00:00Z", last_active: null, consented: true }];
  await mockApi(page, {
    "GET /api/pilot/access": { allowed: true, admin: true, rater: false },
    "GET /api/pilot/health": HEALTH,
    "GET /api/pilot/members": () => ({ limit: 50, members }),
    "GET /api/pilot/feedback": [{ id: 1, kind: "idea", message: "Shorter questions", at: "2026-12-21T10:00:00Z" }],
    "POST /api/pilot/members": (request) => {
      members.push({ ...request.postDataJSON(), status: "invited", invited_at: "2026-12-22T10:00:00Z", joined_at: null, last_active: null });
      return { status: "invited" };
    },
  });
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/pilot");
  await expect(page.getByText("The AI judge is not answering")).toBeVisible();
  await expect(page.getByText("7 of 9")).toBeVisible();
  await page.getByLabel("Email address to invite").fill("new@example.com");
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await expect(page.getByText(/new@example.com can now join/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
