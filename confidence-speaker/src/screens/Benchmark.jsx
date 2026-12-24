import { useState } from "react";

import { Loading, Notice } from "../components/ui";
import { api } from "../utils/apiClient";
import { useApi } from "../utils/useApi";

const LEVELS = ["Absent", "Weak", "Partial", "Good", "Excellent"];
const OPTIONAL = new Set(["adaptability", "recovery"]);

/** Blind rating of prepared answers. Only invited raters can load it. */
export default function Benchmark() {
  const { data, error, reload } = useApi("/api/benchmark/next");
  const [scores, setScores] = useState({});
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  if (error) return <div className="page narrow"><Notice title="This page is for invited raters">Nothing here is linked to your practice.</Notice></div>;
  if (!data) return <Loading />;
  if (!data.total) return <div className="page narrow"><h1>Nothing to rate yet</h1><p style={{ marginTop: 8 }}>No answers have been assigned to you.</p></div>;
  if (!data.item) return <div className="page narrow"><h1>All {data.total} answers rated</h1><p style={{ marginTop: 8 }}>Thank you.</p></div>;

  const ready = Object.keys(data.rubric).every((k) => OPTIONAL.has(k) || scores[k] !== undefined);
  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setProblem("");
    try {
      await api(`/api/benchmark/${encodeURIComponent(data.item.id)}`, { method: "POST", body: { scores, note: note.trim() || null } });
      setScores({});
      setNote("");
      reload();
      window.scrollTo(0, 0);
    } catch (err) {
      setProblem(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="page narrow stack" onSubmit={submit}>
      <div><h1>Rate an answer</h1><p>{data.done} of {data.total} done. Judge only what was said. Do not discuss your ratings with other raters. A rating cannot be changed after you save it.</p></div>
      <section className="panel"><h2>{data.item.question}</h2><p className="quote">{data.item.transcript}</p></section>
      <section className="panel stack">
        {Object.entries(data.rubric).map(([name, text]) => (
          <fieldset key={name} style={{ border: 0 }}>
            <legend style={{ marginBottom: 8 }}>{text}</legend>
            <div className="chips">
              {LEVELS.map((label, level) => (
                <button key={label} type="button" className="chip" aria-pressed={scores[name] === level} onClick={() => setScores({ ...scores, [name]: scores[name] === level ? undefined : level })}>{label}</button>
              ))}
            </div>
          </fieldset>
        ))}
        <div className="field">
          <label htmlFor="note">Anything that made this hard to judge? (optional)</label>
          <textarea id="note" className="input" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
        {problem && <Notice kind="bad">{problem}</Notice>}
        <div><button className="btn btn-primary" disabled={!ready || busy}>Save and continue</button></div>
      </section>
    </form>
  );
}
