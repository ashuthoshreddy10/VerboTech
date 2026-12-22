import assert from "node:assert/strict";
import { test } from "node:test";

import { nextStep, summarise } from "./interview.js";
import { describeFailure, toAnswer } from "./session.js";
import { toCsv } from "./csv.js";

const said = (extra = {}) => ({ valid: true, transcript: "an answer", score: 60, ...extra });
const questions = [{ text: "one" }, { text: "two" }];

test("a single question ends after one answer", () => {
  assert.equal(nextStep([said()], { questions: [{}], conversational: false }).kind, "done");
});

test("each planned question gets one follow-up, then moves on", () => {
  const plan = { questions, conversational: true };
  const rounds = [said()];
  assert.equal(nextStep(rounds, plan).kind, "follow-up");
  rounds.push(said({ isFollowUp: true }));
  assert.equal(nextStep(rounds, plan).question.text, "two");
  rounds.push(said());
  assert.equal(nextStep(rounds, plan).kind, "follow-up");
  rounds.push(said({ isFollowUp: true }));
  assert.equal(nextStep(rounds, plan).kind, "done");
});

test("silence gets no follow-up but does not end a longer interview", () => {
  const step = nextStep([{ valid: false, transcript: "" }], { questions, conversational: true });
  assert.equal(step.question.text, "two");
});

test("unscored answers do not count as zero", () => {
  const s = summarise([said({ delta: 4 }), { valid: false, score: null }, said({ score: 80 })]);
  assert.deepEqual(s, { score: 70, delta: 4, scored: 2, total: 3 });
  assert.equal(summarise([{ valid: false }]).score, null);
});

test("an analysis becomes an answer, and a failed one carries no score", () => {
  const ok = toAnswer(
    { valid: true, communication_score: 71.6, session_id: 9, transcript: { text: "hi" } },
    { text: "Q" }
  );
  assert.deepEqual([ok.score, ok.id, ok.transcript], [72, 9, "hi"]);
  assert.equal(toAnswer({ valid: false, communication_score: 50 }, {}).score, null);
});

test("a server failure is not blamed on the speaker", () => {
  assert.equal(describeFailure("timeout").technical, true);
  assert.equal(describeFailure("insufficient_speech").technical, false);
});

test("csv escapes quotes and disarms spreadsheet formulas", () => {
  assert.equal(toCsv([["a,b", 'say "hi"', '=HYPERLINK("x")', -3]]), `"a,b","say ""hi""","'=HYPERLINK(""x"")",-3`);
});
