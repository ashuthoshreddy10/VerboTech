import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";
import RunResult from "../components/RunResult";

const turn = (index, evaluation) => ({ index, label: null, question: `Question ${index}`, clarifications: [], transcript: "I decided.", evaluation, session_id: null });

test("an answer the AI never judged says so, and the first one says why", () => {
  const judged = { criteria: {}, feedback: "Name the result." };
  const run = { kind: "recovery", turns: [turn(0, null), turn(1, judged), turn(2, null)], result: { evaluated: true, score: 50, judged_turns: 1, criteria: {} } };
  render(<MemoryRouter><RunResult run={run} /></MemoryRouter>);
  expect(screen.getAllByText(/set the starting point/)).toHaveLength(1);
  expect(screen.getAllByText(/^Not judged: the AI did not reply/)).toHaveLength(1);
});
