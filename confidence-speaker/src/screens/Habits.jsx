import { Link } from "react-router-dom";

import ProgressNav from "../components/ProgressNav";
import { Loading, Notice } from "../components/ui";
import { categoryLabel } from "../utils/session";
import { useApi } from "../utils/useApi";

const sure = (c) => `${c.confidence} confidence`;

/** Patterns in how this person speaks, each with the numbers behind it. */
export default function Habits() {
  const { data, error } = useApi("/api/twin");
  if (error) return <div className="page narrow stack"><ProgressNav /><Notice kind="bad">{error}</Notice></div>;
  if (!data) return <Loading />;
  const { contexts, trends, baselines, phrases, recommendations } = data;

  return (
    <div className="page narrow">
      <ProgressNav />
      <div className="page-head">
        <div>
          <h1>Speaking habits</h1>
          <p>Where you speak differently from your own normal. You are only ever compared with yourself.</p>
        </div>
      </div>
      {data.needed > 0 ? (
        <section className="panel">
          <h2>{data.needed} more {data.needed === 1 ? "answer" : "answers"} needed</h2>
          <p style={{ marginBottom: 16 }}>Patterns from fewer answers would mostly be chance. Different kinds of question help most.</p>
          <Link className="btn btn-primary" to="/practice">Practise a question</Link>
        </section>
      ) : (
        <div className="stack">
          {recommendations.length > 0 && (
            <section className="panel">
              <h2>Try this</h2>
              <ul className="list" style={{ gap: 20 }}>
                {recommendations.map((r) => (
                  <li key={r.category + r.features} className="finding tone-fair">
                    <b>{r.advice}</b>
                    <span>In {categoryLabel(r.category).toLowerCase()} questions, {r.text}. From {r.samples} answers, {sure(r)}.</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section className="panel">
            <h2>By kind of question</h2>
            {contexts.length ? (
              <div className="table-wrap" tabIndex={0} role="group" aria-label="Differences by kind of question">
                <table>
                  <thead><tr><th scope="col">Question</th><th scope="col">What changes</th><th scope="col" className="num">Here</th><th scope="col" className="num">Elsewhere</th><th scope="col" className="num">Answers</th><th scope="col">Confidence</th></tr></thead>
                  <tbody>
                    {contexts.map((c) => (
                      <tr key={c.category + c.feature}>
                        <td>{categoryLabel(c.category)}</td>
                        <td>{c.label} <span className="small">({c.unit})</span></td>
                        <td className={`num ${c.worse === null ? "" : c.worse ? "tone-fair" : "tone-good"}`}><b>{c.here}</b></td>
                        <td className="num">{c.usual}</td><td className="num">{c.samples}</td><td>{c.confidence}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>No kind of question stands out. That can mean you are consistent, or that there are too few answers of each kind.</p>
            )}
          </section>
          {trends.length > 0 && (
            <section className="panel">
              <h2>Changing over time</h2>
              <ul className="list">
                {trends.map((t) => (
                  <li key={t.feature} className={`finding tone-${t.improving === null ? "none" : t.improving ? "good" : "fair"}`}>
                    <b>{t.label}: {t.before} to {t.after} {t.unit}</b>
                    <span>{t.improving === null ? "" : t.improving ? "Improving. " : "Worth watching. "}Over {t.samples} answers, {sure(t)}.</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {phrases.length > 0 && (
            <section className="panel">
              <h2>Phrases you lean on</h2>
              <div className="chips">{phrases.map((p) => <span key={p.phrase} className="chip" style={{ cursor: "default" }}>&ldquo;{p.phrase}&rdquo; in {p.answers} of {p.of}</span>)}</div>
            </section>
          )}
          <section className="panel">
            <h2>Your normal</h2>
            <div className="table-wrap" tabIndex={0} role="group" aria-label="Your usual values">
              <table>
                <thead><tr><th scope="col">Measure</th><th scope="col" className="num">Typical</th><th scope="col" className="num">Usual range</th><th scope="col" className="num">Answers</th></tr></thead>
                <tbody>
                  {baselines.map((b) => (
                    <tr key={b.feature}><td>{b.label} <span className="small">({b.unit})</span></td><td className="num"><b>{b.typical}</b></td><td className="num">{b.low} to {b.high}</td><td className="num">{b.samples}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <p className="small">
            These are counts and averages, not a model of your mind. Pauses and fillers are ordinary parts of speech, and a speech difference is not a fault. When transcripts expire, these numbers stay; deleting a report removes its numbers too.
          </p>
        </div>
      )}
    </div>
  );
}
