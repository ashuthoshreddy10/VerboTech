import { useState } from "react";
import { Link } from "react-router-dom";
import { Printer, RotateCcw } from "lucide-react";

import AnswerReport from "../components/AnswerReport";
import { StreakResult } from "../components/StreakBadge";
import { Change, Notice } from "../components/ui";
import { summarise } from "../utils/interview";
import { tone } from "../utils/session";

/** The report at the end of a practice session of one or more answers. */
export default function Feedback({ rounds, title, onAgain, onNew }) {
  const [selected, setSelected] = useState(0);
  const { score, delta, scored, total } = summarise(rounds);
  const streak = [...rounds].reverse().find((r) => r.streak)?.streak;
  const several = total > 1;
  const partlyUnchecked = several && rounds.some((r) => r.deliveryOnly);

  return (
    <div className="page narrow">
      <div className="page-head">
        <div>
          <h1 style={{ fontSize: "1.45rem", lineHeight: 1.35 }}>{title}</h1>
        </div>
        <div className="row no-print">
          <button className="btn btn-secondary" onClick={() => window.print()}><Printer size={16} /> Save as PDF</button>
          <button className="btn btn-secondary" onClick={onAgain}><RotateCcw size={16} /> Try again</button>
          <button className="btn btn-primary" onClick={onNew}>New practice</button>
        </div>
      </div>

      <div className="stack">
        {several && (
          <>
            {score === null ? (
              <Notice kind="warn" title="None of these answers could be scored">Open an answer below to see why.</Notice>
            ) : (
              <div>
                <div className={`big-score tone-${tone(score)}`}>{score}<small> / 100</small></div>
                <p style={{ marginTop: 8 }}>
                  Average of {scored} scored {scored === 1 ? "answer" : "answers"}
                  {scored < total && `, ${total - scored} not scored`}. <Change value={delta} suffix=" against your baseline" />
                </p>
              </div>
            )}
            {partlyUnchecked && (
              <Notice kind="warn">Some scores cover delivery only, because we could not check whether the question was answered.</Notice>
            )}
          </>
        )}
        {streak && <StreakResult streak={streak} />}

        {several && (
          <div className="answer-tabs" role="group" aria-label="Answers">
            {rounds.map((r, i) => (
              <button key={i} type="button" className={`answer-tab ${r.isFollowUp ? "follow-up" : ""}`} aria-pressed={selected === i} onClick={() => setSelected(i)}>
                <span className="q">
                  {r.isFollowUp && <span className="small" style={{ display: "block" }}>Follow-up</span>}
                  {r.question}
                </span>
                <span className={`s tone-${tone(r.score)}`}>{r.score ?? "Not scored"}</span>
              </button>
            ))}
          </div>
        )}

        <AnswerReport key={selected} answer={rounds[selected]} live showScore />
        <p className="small no-print">Saved to your <Link className="link" to="/history">history</Link>. The recording is gone once you leave this page.</p>
      </div>
    </div>
  );
}
