import { useEffect, useRef, useState } from "react";
import { Loader2, Swords } from "lucide-react";

import { api } from "../utils/apiClient";
import { partLabel } from "../utils/session";
import ClaimLink from "./ClaimLink";
import ReasoningMap from "./ReasoningMap";
import WithGaps from "./WithGaps";
import { Notice } from "./ui";

/** The reasoning map, and anything that differs from earlier answers. */
export function Reasoning({ sessionId }) {
  const [state, setState] = useState({ status: "busy" });
  const [turn, setTurn] = useState(0);
  // The promise is kept so that StrictMode's second run does not pay twice.
  const request = useRef({});

  useEffect(() => {
    request.current[turn] ??= api(`/api/sessions/${sessionId}/analysis`, { method: "POST" });
    let active = true;
    request.current[turn].then(
      (result) => active && setState({ status: "done", result }),
      (err) => active && setState({ status: "error", message: err.message })
    );
    return () => {
      active = false;
    };
  }, [sessionId, turn]);

  const again = () => {
    setState({ status: "busy" });
    setTurn((n) => n + 1);
  };

  if (state.status === "busy") {
    return (
      <section className="panel">
        <h2>How your argument fits together</h2>
        <div role="status" aria-label="Reading your reasoning"><div className="skeleton-line" style={{ height: 74 }} /><div className="skeleton-line" /></div>
      </section>
    );
  }
  const { graph, links = [], memory } = state.result || {};
  if (memory === "expired") return null;
  return (
    <>
      {links.map((link) => (
        <section className="panel" key={link.id}>
          <ClaimLink link={link} onChange={(next) => setState((s) => ({ ...s, result: { ...s.result, links: s.result.links.map((l) => (l.id === next.id ? next : l)) } }))} />
        </section>
      ))}
      <section className="panel">
        <h2>How your argument fits together</h2>
        {graph ? (
          <ReasoningMap graph={graph} />
        ) : (
          <>
            <p style={{ marginBottom: 14 }}>{state.message || "Your reasoning could not be read. The answer may be too short, or the AI may be busy."}</p>
            <button className="btn btn-secondary no-print" onClick={again}>Try again</button>
          </>
        )}
      </section>
    </>
  );
}

const total = (e) => Object.values(e.judged.levels).reduce((a, b) => a + b, 0);

/** Other honest ways to give the same answer, judged beside the original. */
export function Arena({ sessionId }) {
  const [state, setState] = useState({ status: "idle" });

  const run = async () => {
    setState({ status: "busy" });
    try {
      setState({ status: "done", result: await api(`/api/sessions/${sessionId}/arena`, { method: "POST" }) });
    } catch (err) {
      setState({ status: "error", message: err.message });
    }
  };

  if (state.status !== "done") {
    return (
      <section className="panel no-print">
        <h2>Compare other ways to answer</h2>
        <p style={{ marginBottom: 16 }}>
          Your facts, told in up to six ways: shorter, evidence first, as a story and more. All are judged next to yours, without saying which is yours.
        </p>
        {state.status === "error" && <Notice kind="bad" style={{ marginBottom: 14 }}>{state.message}</Notice>}
        <button className="btn btn-secondary" onClick={run} disabled={state.status === "busy"}>
          {state.status === "busy" ? <Loader2 size={16} className="spin" /> : <Swords size={16} />}
          {state.status === "busy" ? "Writing and judging, about 20 seconds" : "Compare versions"}
        </button>
      </section>
    );
  }

  const { entries, judged } = state.result;
  const [mine, ...others] = entries;
  return (
    <section className="panel stack">
      <div>
        <h2>Ways to give this answer</h2>
        <p style={{ marginTop: 6 }}>
          {judged ? "Close totals mean no real difference. Choose the one that sounds like you." : "The versions could not be judged this time. Reload the page to try again."}
        </p>
      </div>
      {judged && (
        <div className="table-wrap" tabIndex={0} role="group" aria-label="Scores by version">
          <table>
            <thead>
              <tr>
                <th scope="col">Version</th>
                {Object.keys(mine.judged.levels).map((c) => <th scope="col" className="num" key={c}>{c === "relevance" ? "Relevance" : partLabel(c)}</th>)}
                <th scope="col" className="num">Total</th><th scope="col" className="num">Words</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((e) => (
                <tr key={e.approach}>
                  <th scope="row" style={{ color: "var(--text-primary)" }}>{e.label}</th>
                  {Object.entries(e.judged.levels).map(([c, v]) => <td className="num" key={c}>{v}</td>)}
                  <td className="num"><b>{total(e)} / 24</b></td><td className="num">{e.word_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {judged && <p><b>Yours:</b> {mine.judged.strength} {mine.judged.weakness && <>To improve: {mine.judged.weakness}</>}</p>}
      <div className="versions">
        {others.map((e) => (
          <div key={e.approach}>
            <h3 style={{ fontSize: "1rem", letterSpacing: 0, marginBottom: 6 }}>{e.label}</h3>
            <p className="quote" style={{ fontSize: "0.95rem" }}><WithGaps text={e.answer} /></p>
            <p className="small" style={{ marginTop: 8 }}>{e.tradeoff}</p>
          </div>
        ))}
      </div>
      <p className="small">
        Versions that added a number or name you did not say were thrown away. {others.some((e) => e.gaps) && "Fill the highlighted gaps with real facts. "}Check every line is true before you use it.
      </p>
    </section>
  );
}
