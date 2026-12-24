import { Link } from "react-router-dom";

import { LEVEL_NAMES } from "../utils/exercises";
import { partLabel, tone } from "../utils/session";
import { Criteria } from "./Scores";
import { Notice } from "./ui";

function Bilingual({ result }) {
  const c = result.comparison;
  return (
    <>
      <section className="panel">
        <div className="grid-2">
          <div>
            <h2>Your thinking</h2>
            <div className={`big-score tone-${tone(result.thinking)}`}>{result.thinking === null ? "Not judged" : Math.round(result.thinking)}</div>
            <p className="small" style={{ margin: "8px 0 14px" }}>From your own language only.</p>
            <Criteria criteria={c.thinking} />
          </div>
          <div>
            <h2>Your English</h2>
            <div className={`big-score tone-${tone(result.expression)}`}>{result.expression === null ? "Not judged" : Math.round(result.expression)}</div>
            <p className="small" style={{ margin: "8px 0 14px" }}>Wording only. Accent is never judged.</p>
            <Criteria criteria={c.expression} />
          </div>
        </div>
      </section>
      <section className="panel stack">
        <h2>{c.meaning_kept ? `${c.meaning_kept.kept} of ${c.meaning_kept.of} ideas made it into English` : "What made it into English"}</h2>
        {c.lost.length > 0 && <div><b>Left out</b><ul className="list" style={{ marginTop: 8 }}>{c.lost.map((x) => <li key={x} className="finding tone-fair"><span>{x}</span></li>)}</ul></div>}
        {c.changed.length > 0 && <div><b>Came out differently</b><ul className="list" style={{ marginTop: 8 }}>{c.changed.map((x) => <li key={x.said} className="finding tone-poor"><b>&ldquo;{x.said}&rdquo;</b><span>You meant: {x.meant} Try: &ldquo;{x.try}&rdquo;</span></li>)}</ul></div>}
        {c.phrases.length > 0 && <div><b>Phrases to polish</b><ul className="list" style={{ marginTop: 8 }}>{c.phrases.map((x) => <li key={x.said} className="finding tone-none"><b>&ldquo;{x.said}&rdquo;</b><span>Try: &ldquo;{x.try}&rdquo;</span></li>)}</ul></div>}
        <div><b>Your first answer in plain English</b><p className="quote" style={{ marginTop: 6 }}>{c.reference}</p><p className="small" style={{ marginTop: 6 }}>Translated by an AI, which can get details wrong.</p></div>
      </section>
    </>
  );
}

const NOTES = {
  recovery: "This is about how you came back, not whether you paused. Hesitation, fillers and stammering are not counted.",
  zero_cue: "Asking is not always right: some questions were clear enough to answer.",
  transfer: "Shows whether an approach travels, not how much you know about the new field.",
  ladder: "The levels are our own. They choose your next question and cannot be compared with other people or tests.",
};

export default function RunResult({ run }) {
  const { result, kind, turns } = run;
  if (!result.evaluated) {
    return <Notice kind="warn" title="This exercise was not evaluated">The AI could not be reached, or nothing was said that could be judged. Your answers are below.</Notice>;
  }
  if (kind === "bilingual") return <Bilingual result={result} />;
  return (
    <>
      <section className="panel">
        <h2>{kind === "recovery" ? "Recovery score" : "Overall"}</h2>
        <div className={`big-score tone-${tone(result.score)}`}>{result.score === null ? "Not judged" : Math.round(result.score)}{result.score !== null && <small> / 100</small>}</div>
        <p className="small" style={{ marginTop: 8 }}>From {result.judged_turns} judged {result.judged_turns === 1 ? "answer" : "answers"}{result.judged_turns < 2 && ", so treat it as a hint"}. {NOTES[kind]}</p>
        <div className="skills" style={{ marginTop: 20 }}>
          {Object.entries(result.criteria).map(([name, c]) => (
            <div className="skill" key={name}>
              <div className="top"><span>{partLabel(name)}</span><b className={`tone-${tone(c.score)}`}>{Math.round(c.score)}</b></div>
              <div className={`meter tone-${tone(c.score)}`}><i style={{ width: `${Math.max(2, c.score)}%` }} /></div>
            </div>
          ))}
        </div>
      </section>
      {kind === "ladder" && (
        <section className="panel">
          <h2>{result.highest_level ? `Reached level ${result.highest_level}: ${LEVEL_NAMES[result.highest_level - 1].toLowerCase()}` : "Start with the first level again"}</h2>
          <ol className="list">
            {result.path.map((p, i) => (
              <li key={i} className={`finding tone-${p.outcome === null ? "none" : tone(p.outcome * 100)}`}><b>Level {p.level}, {LEVEL_NAMES[p.level - 1].toLowerCase()}</b><span>{partLabel(p.skill)}: {p.outcome === null ? "not judged" : `${Math.round(p.outcome * 100)} out of 100`}</span></li>
            ))}
          </ol>
          <Link className="link" to="/readiness">See your levels over time</Link>
        </section>
      )}
      {result.recited && (
        <Notice kind="warn" title="Parts were word for word from your first answer">Prepared lines do not fit a new situation. Keep the thinking and change the words.</Notice>
      )}
      {result.exercises?.length > 0 && (
        <section className="panel">
          <h2>Practise this before the next one</h2>
          <ul className="list">{result.exercises.map((e) => <li key={e.criterion} className="finding tone-fair"><b>{partLabel(e.criterion)}</b><span>{e.text}</span></li>)}</ul>
        </section>
      )}
      {turns.map((t, i) => (
        <section className="panel stack" key={t.index} style={{ gap: 14 }}>
          <div>{t.label && <span className="eyebrow">{t.label}</span>}<h2 style={{ marginTop: 4 }}>{t.question}</h2></div>
          {t.clarifications.map((c) => <p key={c.asked} className="muted">You asked: &ldquo;{c.asked}&rdquo; Reply: &ldquo;{c.reply}&rdquo;</p>)}
          <p className="quote" style={{ fontSize: "0.95rem" }}>{t.transcript || "The words of this answer were deleted."}</p>
          {t.evaluation && <><Criteria criteria={t.evaluation.criteria} />{t.evaluation.feedback && <p><b>Next time:</b> {t.evaluation.feedback}</p>}</>}
          {!t.evaluation && <p className="muted">{i === 0 && kind !== "ladder" && kind !== "zero_cue"
            ? "This answer set the starting point and was not judged on its own."
            : "Not judged: the AI did not reply in time. It does not count for or against your result."}</p>}
          {t.session_id && <Link className="link" to={`/report/${t.session_id}`}>Full report for this answer</Link>}
        </section>
      ))}
    </>
  );
}
