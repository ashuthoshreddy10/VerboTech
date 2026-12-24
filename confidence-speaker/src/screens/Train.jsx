import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight } from "lucide-react";

import { Loading, Notice } from "../components/ui";
import { api } from "../utils/apiClient";
import { EXERCISES, LEVEL_NAMES } from "../utils/exercises";
import { useApi } from "../utils/useApi";

const INTENSITY = {
  gentle: ["Gentle", "Two mild surprises"],
  standard: ["Standard", "Three, including a challenge"],
  intense: ["Intense", "Five, including being interrupted while you speak"],
};

function Choices({ label, options, value, onPick }) {
  return (
    <div className="field">
      <span className="label">{label}</span>
      <div className="chips" role="group" aria-label={label}>
        {options.map(([id, text]) => (
          <button key={id} type="button" className="chip" aria-pressed={value === id} onClick={() => onPick(id)}>{text}</button>
        ))}
      </div>
    </div>
  );
}

export default function Train() {
  const navigate = useNavigate();
  const options = useApi("/api/training/options");
  const past = useApi("/api/training");
  const [kind, setKind] = useState(null);
  const [form, setForm] = useState({ intensity: "standard", persona: "neutral", topic: "", question: "", language: "te", length: 5 });
  const [state, setState] = useState({ busy: false, error: "" });
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));

  if (options.error) return <div className="page narrow"><Notice kind="bad">{options.error}</Notice></div>;
  if (!options.data) return <Loading />;
  if (state.busy) return <Loading>Preparing your first question…</Loading>;

  const start = async (event) => {
    event.preventDefault();
    setState({ busy: true, error: "" });
    try {
      const run = await api("/api/training", { method: "POST", body: { ...form, kind } });
      navigate(`/train/${run.id}`);
    } catch (err) {
      setState({ busy: false, error: err.message });
    }
  };

  const personas = options.data.personas.map((p) => [p.id, p.label]);
  const language = options.data.languages.find((l) => l.id === form.language);
  const unfinished = past.data?.find((r) => r.status === "active" && r.answered > 0);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Train</h1>
          <p>Short exercises for the hard parts of an interview. Feedback comes at the end, so nothing breaks your flow.</p>
        </div>
      </div>
      <div className="stack">
        {unfinished && !kind && (
          <Notice title={`Unfinished: ${EXERCISES[unfinished.kind].title.toLowerCase()}`}>
            You answered {unfinished.answered} of {unfinished.planned}. <Link className="link" to={`/train/${unfinished.id}`}>Continue</Link>
          </Notice>
        )}
        <div className="grid-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 300px), 1fr))" }}>
          {Object.entries(EXERCISES).map(([id, { icon: Icon, title, text, time }]) => (
            <button key={id} type="button" className="choice" aria-pressed={kind === id} onClick={() => setKind(id)}>
              <Icon size={22} color="var(--accent)" aria-hidden="true" />
              <span className="title">{title}</span>
              <span className="muted">{text}</span>
              <span className="small meta">{time}</span>
            </button>
          ))}
        </div>

        {kind && (
          <form className="panel stack" onSubmit={start} key={kind}>
            <h2>{EXERCISES[kind].title}</h2>
            <p>{EXERCISES[kind].before}</p>
            {kind === "recovery" && (
              <>
                <Choices label="How hard" value={form.intensity} onPick={set("intensity")} options={Object.entries(INTENSITY).map(([id, [text]]) => [id, text])} />
                <p className="small">{INTENSITY[form.intensity][1]}.</p>
              </>
            )}
            {kind === "ladder" && (
              <>
                <div className="field">
                  <label htmlFor="topic">Topic</label>
                  <input id="topic" className="input" required minLength={2} maxLength={120} placeholder="Database indexing, pricing, classroom management" value={form.topic} onChange={(e) => set("topic")(e.target.value)} />
                </div>
                <Choices label="Questions" value={form.length} onPick={set("length")} options={[3, 5, 8].map((n) => [n, n])} />
                <p className="small">Levels: {LEVEL_NAMES.join(", ").toLowerCase()}.</p>
              </>
            )}
            {kind === "bilingual" && (
              <>
                <Choices label="Your language" value={form.language} onPick={set("language")} options={options.data.languages.map((l) => [l.id, `${l.name} ${l.native}`])} />
                {language?.speech_is_rough && <p className="small">Speech recognition for {language.name} makes mistakes. You will be able to correct the text, or type instead.</p>}
              </>
            )}
            {(kind === "recovery" || kind === "transfer" || kind === "bilingual") && (
              <div className="field">
                <label htmlFor="own-question">Opening question <span className="hint">(optional)</span></label>
                <input id="own-question" className="input" maxLength={400} placeholder="We will choose one if you leave this empty" value={form.question} onChange={(e) => set("question")(e.target.value)} />
              </div>
            )}
            {(kind === "recovery" || kind === "ladder") && <Choices label="Interviewer" value={form.persona} onPick={set("persona")} options={personas} />}
            {state.error && <Notice kind="bad">{state.error}</Notice>}
            <div><button className="btn btn-primary">Start <ArrowRight size={16} /></button></div>
          </form>
        )}

        {past.data?.length > 0 && (
          <section className="panel">
            <h2>Earlier exercises</h2>
            {past.data.slice(0, 8).map((r) => (
              <div className="session-row" key={r.id}>
                <div className="t">
                  <Link to={`/train/${r.id}`}>{EXERCISES[r.kind].title}{r.topic && `: ${r.topic}`}</Link>
                  <div className="small">{new Date(r.created_at).toLocaleDateString([], { dateStyle: "medium" })}{r.status === "active" && `, ${r.answered} of ${r.planned} answered`}</div>
                </div>
                {typeof r.score === "number" && <b>{Math.round(r.score)}</b>}
              </div>
            ))}
          </section>
        )}
      </div>
    </div>
  );
}
