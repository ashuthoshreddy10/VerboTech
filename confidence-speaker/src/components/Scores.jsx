import { partLabel, tone } from "../utils/session";

/** An estimate drawn with its uncertainty: the bar is the range, the tick the estimate. */
export function Range({ score, low, high, max = 100, min = 0, label }) {
  const at = (v) => ((v - min) / (max - min)) * 100;
  return (
    <div className="range" role="img" aria-label={label || `${score}, likely between ${low} and ${high}`}>
      <i style={{ left: `${at(low)}%`, width: `${Math.max(1, at(high) - at(low))}%` }} />
      <b style={{ left: `${at(score)}%` }} />
    </div>
  );
}

export function Parts({ parts }) {
  if (!parts?.length) return null;
  return (
    <div className="parts">
      {parts.map((p) => <span key={p.name}>{partLabel(p.name)} <b>{Math.round(p.score)}</b></span>)}
    </div>
  );
}

const WHY_MISSING = {
  answer: "We could not check whether the question was answered.",
  communication: "We could not assess the wording this time.",
  delivery: "The recording was too short or quiet to measure.",
};

/** The dimensions one answer can show. */
export function Dimensions({ dimensions }) {
  return (
    <div className="stack" style={{ gap: 22 }}>
      {dimensions.map((d) => (
        <div key={d.name}>
          <div className="row between">
            <b>{d.label}</b>
            {d.score === null ? <span className="muted">Not scored</span> : <b className={`tone-${tone(d.score)}`}>{Math.round(d.score)}</b>}
          </div>
          {d.score === null ? (
            <p className="small">{WHY_MISSING[d.name]}</p>
          ) : (
            <>
              <div className={`meter tone-${tone(d.score)}`} style={{ marginTop: 8 }}><i style={{ width: `${Math.max(2, d.score)}%` }} /></div>
              <Parts parts={d.parts} />
            </>
          )}
        </div>
      ))}
    </div>
  );
}

const LEVELS = ["Not shown", "Attempted", "Partly shown", "Shown well", "Shown strongly"];

/** Judged criteria, each with the words behind it. */
export function Criteria({ criteria }) {
  return (
    <ul className="list">
      {Object.entries(criteria).filter(([, c]) => c.level !== null).map(([name, c]) => (
        <li key={name} className={`finding tone-${c.level >= 3 ? "good" : c.level === 2 ? "fair" : "poor"}`}>
          <b>{partLabel(name)}: {LEVELS[c.level].toLowerCase()}</b>
          <span style={{ display: "block" }}>{c.note}</span>
          {c.quote && <span style={{ display: "block", color: "var(--text-primary)" }}>&ldquo;{c.quote}&rdquo;</span>}
        </li>
      ))}
    </ul>
  );
}
