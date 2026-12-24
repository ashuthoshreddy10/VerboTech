import { expect, test, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Arena, Reasoning } from "../components/Analysis";
import AnswerReport from "../components/AnswerReport";
import Account from "../screens/Account";
import Benchmark from "../screens/Benchmark";
import Claims from "../screens/Claims";
import Habits from "../screens/Habits";
import Readiness from "../screens/Readiness";
import Train from "../screens/Train";
import TrainingRun from "../screens/TrainingRun";
import { toAnswer } from "../utils/session";
import { expectAccessible, serve } from "./setup";

// The microphone screen is replaced by buttons that finish in known ways.
vi.mock("../screens/Speaking", () => ({
  default: ({ question, silent, onFinish, children }) => (
    <div>
      <h1>{question.text}</h1>
      {silent && <span>silent</span>}
      {children}
      <button onClick={() => onFinish({ valid: true, id: 7, transcript: "a long enough answer", status: "ok" })}>finish</button>
      <button onClick={() => onFinish({ valid: false, id: null, transcript: "", status: "transcription_failed" })}>no speech model</button>
      <button onClick={() => onFinish({ valid: false, id: null, transcript: "heard words here", status: "transcribed" })}>transcribed</button>
    </div>
  ),
}));

const show = (element, path = "/", at = "/") =>
  render(<MemoryRouter initialEntries={[at]}><main><Routes><Route path={path} element={element} /><Route path="*" element={<p>elsewhere</p>} /></Routes></main></MemoryRouter>);

const claim = (id, quote) => ({ id, session_id: id, kind: "contribution", subject: "Billing app", quote, status: "active", clarification: null, time: "2026-12-01T00:00:00+00:00" });
const LINK = { id: 5, relation: "contradiction", difference: "Alone, then four.", question: "Who else worked on it?", status: "open", clarification: null, earlier: claim(1, "I built it alone"), later: claim(2, "Four of us built it") };
const GRAPH = {
  nodes: [{ id: "n1", type: "decision", label: "Chose Postgres", quote: "I chose Postgres" }, { id: "n2", type: "reason", label: "Transactions", quote: "we needed transactions" }],
  edges: [{ source: "n2", target: "n1", type: "supports" }], unsupported: [],
  gaps: [{ kind: "incomplete", node: "n1", missing: "You did not name an alternative.", question: "What else did you consider?", importance: 3 }],
};

test("reasoning: loads once, shows the words behind a box and the open question", async () => {
  const calls = serve({ "POST /api/sessions/2/analysis": { graph: GRAPH, links: [LINK], memory: "ok" } });
  const { container } = show(<Reasoning sessionId={2} />);
  expect(screen.getByRole("status")).toBeTruthy();
  await userEvent.click(await screen.findByRole("button", { name: /Decision/ }));
  expect(screen.getByText(/supported by/)).toBeTruthy();
  expect(screen.getByText("What else did you consider?")).toBeTruthy();
  expect(screen.getByText("These two do not seem to match")).toBeTruthy();
  expect(calls).toHaveLength(1);
  await expectAccessible(container);
});

test("reasoning: a failure can be retried", async () => {
  let turn = 0;
  serve({ "POST /api/sessions/2/analysis": () => (turn++ ? { graph: GRAPH, links: [], memory: "ok" } : { graph: null, links: [], memory: "unavailable" }) });
  show(<Reasoning sessionId={2} />);
  await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("button", { name: /Decision/ })).toBeTruthy();
});

test("claims: both quotes, neutral wording, and an explanation is sent", async () => {
  const calls = serve({ "GET /api/claims": { remembering: true, claims: [LINK.earlier, LINK.later], links: [LINK] }, "POST /api/claims/links/5": { ...LINK, status: "clarified", clarification: "The team joined later" } });
  const { container } = show(<Claims />);
  expect((await screen.findAllByText(/I built it alone/)).length).toBeGreaterThan(0);
  expect(container.textContent).not.toMatch(/\b(lie|lying|dishonest|false)\b/i);
  await expectAccessible(container);
  const both = screen.getByRole("button", { name: "Both are true" });
  expect(both.disabled).toBe(true);
  await userEvent.type(screen.getByLabelText("Who else worked on it?"), "The team joined later");
  await userEvent.click(both);
  expect(await screen.findByText("Compared before")).toBeTruthy();
  expect(calls.at(-1)[1]).toEqual({ outcome: "compatible", clarification: "The team joined later" });
});

test("arena: shows the original beside others and marks gaps", async () => {
  const levels = { relevance: 3, reasoning: 2, evidence: 3, clarity: 3, specificity: 3, conciseness: 2 };
  const entry = (approach, label, answer) => ({ approach, label, answer, tradeoff: "Shorter.", word_count: 9, gaps: 1, judged: { levels, strength: "Clear.", weakness: "" } });
  serve({ "POST /api/sessions/2/arena": { judged: true, entries: [entry("original", "What you said", "x"), entry("concise", "Concise", "We saved [how much]."), entry("star", "STAR story", "First")] } });
  const { container } = show(<Arena sessionId={2} />);
  await userEvent.click(screen.getByRole("button", { name: /Compare versions/ }));
  expect((await screen.findByRole("rowheader", { name: "What you said" })).closest("tr").textContent).toContain("16 / 24");
  expect(container.querySelector("mark").textContent).toBe("[how much]");
  await expectAccessible(container);
});

test("report: a range, separate dimensions, and never a browser-supplied AI score", async () => {
  const calls = serve({ "POST /api/sessions/9/analysis": { graph: null, links: [], memory: "off" }, "POST /api/feedback": { status: "ok" } });
  const answer = toAnswer({
    valid: true, session_id: 9, communication_score: 72, score_range: [66, 78], critique: "Name the result.", transcript: { text: "I fixed the build in three days." },
    readiness: { dimensions: [{ name: "answer", label: "Answer intelligence", score: 70, parts: [{ name: "reasoning", score: 60, weight: 1 }], missing: [] }, { name: "delivery", label: "Delivery quality", score: null, parts: [], missing: [] }] },
    metrics: { speech: { hesitations: [{ at: 4, seconds: 2.1, after: "and then the", mid_sentence: true }] } },
  }, { text: "Q" });
  const { container } = show(<AnswerReport answer={answer} live />);
  expect(screen.getByText("Likely between 66 and 78")).toBeTruthy();
  expect(screen.getByText("Not scored")).toBeTruthy();
  expect(screen.getByText(/2.1 seconds, after/)).toBeTruthy();
  await expectAccessible(container);
  const slider = screen.getByRole("slider");
  const { fireEvent } = await import("@testing-library/react");
  fireEvent.change(slider, { target: { value: "40" } });
  await userEvent.click(screen.getByRole("button", { name: "Send rating" }));
  await screen.findByText(/Thanks/);
  expect(Object.keys(calls.find(([k]) => k === "POST /api/feedback")[1]).sort()).toEqual(["perceived_score", "session_id", "user_correction"]);
});

const DIM = (name, extra) => ({ name, label: name, score: null, low: null, high: null, samples: 0, status: "not_measured", parts: [], ...extra });
test("readiness: unmeasured is said, never drawn as zero", async () => {
  serve({ "GET /api/readiness": {
    dimensions: [DIM("answer", { score: 70, low: 60, high: 80, samples: 2, status: "early" }), DIM("communication"), DIM("delivery"), DIM("adaptive"), DIM("recovery")],
    mastery: [{ skill: "evidence", label: "Backing up claims", level: 2.4, low: 1.8, high: 3, observations: 3, confidence: "low" }], evidence: [], missing: { content: 0, camera: 2 }, answers: 2 } });
  const { container } = show(<Readiness />);
  expect(await screen.findByText(/Too few to rely on yet/)).toBeTruthy();
  expect(screen.getByRole("img", { name: "70, likely between 60 and 80" })).toBeTruthy();
  expect(screen.getAllByText(/to measure this|measures? this/)).toHaveLength(4);
  expect(screen.getByText(/have not been compared with human interviewers/)).toBeTruthy();
  await expectAccessible(container);
});

test("habits: asks for more answers instead of guessing", async () => {
  serve({ "GET /api/twin": { answers: 3, needed: 2, contexts: [], trends: [], baselines: [], phrases: [], recommendations: [] } });
  show(<Habits />);
  expect(await screen.findByText("2 more answers needed")).toBeTruthy();
});

test("habits: every pattern shows its sample and confidence", async () => {
  serve({ "GET /api/twin": {
    answers: 16, needed: 0, trends: [], phrases: [{ phrase: "basically", answers: 6, of: 16 }], baselines: [{ feature: "wpm", label: "Pace", unit: "wpm", typical: 130, low: 120, high: 140, samples: 16 }],
    contexts: [{ category: "leadership", feature: "words", label: "Answer length", unit: "words", here: 220, usual: 120, samples: 8, compared_with: 8, worse: null, confidence: "medium" }],
    recommendations: [{ category: "leadership", features: ["words"], text: "answers get longer", advice: "Prove it once.", samples: 8, confidence: "medium" }] } });
  const { container } = show(<Habits />);
  expect(await screen.findByText(/From 8 answers, medium confidence/)).toBeTruthy();
  await expectAccessible(container);
});

const OPTIONS = { personas: [{ id: "neutral", label: "Neutral" }, { id: "terse", label: "Terse" }], languages: [{ id: "te", name: "Telugu", native: "\u0c24\u0c46\u0c32\u0c41\u0c17\u0c41", speech_is_rough: true }], intensities: [] };
const turn = (index, extra) => ({ index, question: `Question ${index}`, duration: 90, language: "en", interrupt: null, clarifications: [], label: "Challenged", answered: false, ...extra });
const run = (extra) => ({ id: "r1", kind: "recovery", status: "active", config: {}, planned: 2, result: null, turns: [turn(0)], ...extra });

test("train: settings match the exercise and start it", async () => {
  const calls = serve({ "GET /api/training/options": OPTIONS, "GET /api/training": [], "POST /api/training": { id: "r1" } });
  const { container } = show(<Train />);
  await userEvent.click(await screen.findByRole("button", { name: /challenge ladder/ }));
  await userEvent.type(screen.getByLabelText("Topic"), "Caching");
  await userEvent.click(screen.getByRole("button", { name: "Terse" }));
  await expectAccessible(container);
  await userEvent.click(screen.getByRole("button", { name: /Start/ }));
  await screen.findByText("elsewhere");
  expect(calls.at(-1)[1]).toMatchObject({ kind: "ladder", topic: "Caching", persona: "terse" });
});

test("a run sends the recording's id, moves on, and shows the result at the end", async () => {
  const judged = { criteria: { composure: { level: 3, quote: "let me check", note: "You stayed with it." } }, feedback: "Say it once." };
  const done = run({ status: "done", turns: [turn(0, { transcript: "first", evaluation: null }), turn(1, { transcript: "second", evaluation: judged })], result: { evaluated: true, score: 75, judged_turns: 1, criteria: { composure: { score: 75, times: 1 } }, exercises: [] } });
  let sent = 0;
  const calls = serve({ "GET /api/training/options": OPTIONS, "GET /api/training/r1": run(), "POST /api/training/r1/answer": () => (sent++ ? done : run({ turns: [turn(0, { answered: true }), turn(1)] })) });
  const { container } = show(<TrainingRun />, "/train/:id", "/train/r1");
  await userEvent.click(await screen.findByRole("button", { name: "finish" }));
  await screen.findByRole("heading", { name: "Question 1" });
  await userEvent.click(screen.getByRole("button", { name: "finish" }));
  expect(await screen.findByText("Recovery score")).toBeTruthy();
  expect(screen.getByText(/so treat it as a hint/)).toBeTruthy();
  expect(calls.filter(([k]) => k.startsWith("POST")).map(([, b]) => b)).toEqual([{ turn: 0, session_id: 7 }, { turn: 1, session_id: 7 }]);
  await expectAccessible(container);
});

test("a failed request is retried without recording again", async () => {
  let sent = 0;
  const calls = serve({ "GET /api/training/options": OPTIONS, "GET /api/training/r1": run(), "POST /api/training/r1/answer": () => (sent++ ? run({ turns: [turn(0), turn(1)] }) : new Error("Busy")) });
  show(<TrainingRun />, "/train/:id", "/train/r1");
  await userEvent.click(await screen.findByRole("button", { name: "finish" }));
  await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
  await screen.findByRole("heading", { name: "Question 1" });
  expect(calls.filter(([k]) => k.startsWith("POST"))).toHaveLength(2);
});

test("another language: what was heard can be corrected, and typing always works", async () => {
  const native = run({ kind: "bilingual", turns: [turn(0, { language: "te" })] });
  const calls = serve({ "GET /api/training/options": OPTIONS, "GET /api/training/r1": native, "POST /api/training/r1/answer": native });
  show(<TrainingRun />, "/train/:id", "/train/r1");
  await userEvent.click(await screen.findByRole("button", { name: "no speech model" }));
  expect(screen.getByText(/You can type your answer/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Record instead" }));
  await userEvent.click(screen.getByRole("button", { name: "transcribed" }));
  const box = screen.getByLabelText("Your answer in Telugu");
  await userEvent.type(box, " fixed");
  await userEvent.click(screen.getByRole("button", { name: "Use this answer" }));
  await waitFor(() => expect(calls.at(-1)[1]).toEqual({ turn: 0, text: "heard words here fixed" }));
});

test("no reactions: the exercise is silent but takes questions", async () => {
  serve({ "GET /api/training/options": OPTIONS, "GET /api/training/r1": run({ kind: "zero_cue", turns: [turn(0, { label: null })] }), "POST /api/training/r1/clarify": { clarifications: [{ asked: "Which one?", reply: "The report." }] } });
  const { container } = show(<TrainingRun />, "/train/:id", "/train/r1");
  expect(await screen.findByText("silent")).toBeTruthy();
  await userEvent.type(screen.getByLabelText("Say something to the interviewer"), "Which one?");
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByText("The report.")).toBeTruthy();
  await expectAccessible(container);
});

test("account: a privacy change that fails is undone", async () => {
  serve({ "GET /api/preferences": { allow_visual: true, remember_claims: true, retention_days: null } });
  const { container } = show(<Account />);
  const toggle = await screen.findByRole("switch", { name: /camera analysis/ });
  await expectAccessible(container);
  await userEvent.click(toggle);
  await screen.findByRole("alert");
  expect(screen.getByRole("switch", { name: /camera analysis/ }).getAttribute("aria-checked")).toBe("true");
});

test("benchmark: needs every required criterion", async () => {
  const calls = serve({ "GET /api/benchmark/next": { rubric: { relevance: "On topic?", recovery: "Back on track?" }, done: 0, total: 1, item: { id: "a", question: "Q", transcript: "T" } }, "POST /api/benchmark/a": {} });
  const { container } = show(<Benchmark />);
  const save = await screen.findByRole("button", { name: "Save and continue" });
  expect(save.disabled).toBe(true);
  await expectAccessible(container);
  await userEvent.click(within(screen.getByRole("group", { name: "On topic?" })).getByRole("button", { name: "Good" }));
  await userEvent.click(save);
  await waitFor(() => expect(calls.some(([k, b]) => k === "POST /api/benchmark/a" && b.scores.relevance === 3)).toBe(true));
});
