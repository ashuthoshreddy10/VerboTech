import { Link } from "react-router-dom";

import ProgressNav from "../components/ProgressNav";
import { Parts, Range } from "../components/Scores";
import { Loading, Notice } from "../components/ui";
import { tone } from "../utils/session";
import { useApi } from "../utils/useApi";

const HOW_TO_MEASURE = {
  answer: ["Answer a question to measure this.", "/practice", "Practise"],
  communication: ["Answer a question to measure this.", "/practice", "Practise"],
  delivery: ["Answer a question to measure this.", "/practice", "Practise"],
  adaptive: ["Follow-up questions, the challenge ladder and new situations measure this.", "/train", "Train"],
  recovery: ["The recovery exercise measures this.", "/train", "Train"],
};

function Dimension({ d }) {
  const [text, to, action] = HOW_TO_MEASURE[d.name];
  if (d.status === "not_measured") {
    return (
      <section className="panel">
        <h2>{d.label}</h2>
        <div className="row between"><p>{text}</p><Link className="btn btn-secondary" to={to}>{action}</Link></div>
      </section>
    );
  }
  return (
    <section className="panel">
      <div className="row between" style={{ marginBottom: 12 }}>
        <h2>{d.label}</h2>
        <span><b className={`tone-${tone(d.score)}`} style={{ fontSize: "1.5rem" }}>{d.score}</b> <span className="muted">likely {d.low} to {d.high}</span></span>
      </div>
      <div className={`tone-${tone(d.score)}`}><Range score={d.score} low={d.low} high={d.high} /></div>
      <Parts parts={d.parts} />
      <p className="small" style={{ marginTop: 10 }}>
        From {d.samples} {d.samples === 1 ? "answer or exercise" : "answers or exercises"}{d.status === "early" && ". Too few to rely on yet"}.
      </p>
    </section>
  );
}

function Mastery({ skills }) {
  if (skills.every((s) => s.level === null)) return null;
  return (
    <section className="panel">
      <h2>Levels from the challenge ladder</h2>
      <div className="stack" style={{ gap: 18 }}>
        {skills.map((s) => (
          <div key={s.skill}>
            <div className="row between" style={{ marginBottom: 8 }}>
              <span>{s.label}</span>
              {s.level === null ? <span className="muted">Not asked yet</span> : <span className="muted">about level {s.level}, {s.confidence} confidence</span>}
            </div>
            {s.level !== null && (
              <div style={{ color: "var(--accent)" }}>
                <Range score={s.level} low={s.low} high={s.high} min={1} max={5} label={`Level ${s.level} of 5, likely between ${s.low} and ${s.high}`} />
              </div>
            )}
          </div>
        ))}
      </div>
      <p className="small" style={{ marginTop: 16 }}>Used to choose your next question. The levels are our own and cannot be compared with other people or tests.</p>
    </section>
  );
}

export default function Readiness() {
  const { data, error } = useApi("/api/readiness");
  if (error) return <div className="page narrow stack"><ProgressNav /><Notice kind="bad">{error}</Notice></div>;
  if (!data) return <Loading />;
  return (
    <div className="page narrow">
      <ProgressNav />
      <div className="page-head">
        <div>
          <h1>Readiness</h1>
          <p>Five things interviewers notice, kept separate. There is no single number, because one would hide what to work on.</p>
        </div>
      </div>
      <div className="stack">
        {data.dimensions.map((d) => <Dimension key={d.name} d={d} />)}
        <Mastery skills={data.mastery} />
        {data.evidence.length > 0 && (
          <section className="panel">
            <h2>Where this comes from</h2>
            <ul className="list" style={{ gap: 20 }}>
              {data.evidence.map((e) => (
                <li key={e.session_id}>
                  <Link className="link" to={`/report/${e.session_id}`}>{e.question}</Link>
                  {e.strongest && <p style={{ marginTop: 6 }}>Strongest: &ldquo;{e.strongest}&rdquo;</p>}
                  {e.weakest && <p>Weakest: &ldquo;{e.weakest}&rdquo;</p>}
                </li>
              ))}
            </ul>
          </section>
        )}
        <Notice title="How far to trust this">
          Scores come from an AI judge and have not been compared with human interviewers yet. Use them to choose what to practise, not to predict a result.
          {data.missing.content > 0 && ` In ${data.missing.content} of your last ${data.answers} answers, only delivery could be measured.`}
          {" "}Eye contact and expression are never part of these scores.
        </Notice>
      </div>
    </div>
  );
}
