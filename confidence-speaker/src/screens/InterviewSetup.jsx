import { useEffect, useRef, useState } from "react";
import { ArrowRight, FileUp, Loader2, RotateCcw } from "lucide-react";

import { api, authorizedFetch } from "../utils/apiClient";
import { categoryLabel } from "../utils/session";
import ModePicker from "../components/ModePicker";
import { Loading, Notice } from "../components/ui";

const TYPES = [
  ["mixed", "Mixed"],
  ["behavioral", "Behavioural"],
  ["technical", "Technical"],
  ["hr", "HR round"],
];
const LEVELS = ["Student or fresher", "1 to 3 years", "3 to 7 years", "7+ years"];
const MAX_PDF_BYTES = 3 * 1024 * 1024;

/** Describe a job, review the questions written for it, then start. */
export default function InterviewSetup({ onStart }) {
  const [form, setForm] = useState({
    role: "", company: "", level: LEVELS[0], interview_type: "mixed", job_description: "", resume: "", count: 5,
  });
  const [mode, setMode] = useState("voice");
  const [conversational, setConversational] = useState(true);
  const [persona, setPersona] = useState("neutral");
  const [past, setPast] = useState([]);
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [fileNote, setFileNote] = useState("");
  const fileRef = useRef(null);

  useEffect(() => {
    // Optional extra: without it the form still works.
    api("/api/interviews").then(setPast, () => {});
  }, []);

  const set = (key) => (event) => setForm((f) => ({ ...f, [key]: event.target.value }));
  const pick = (key, value) => () => setForm((f) => ({ ...f, [key]: value }));

  const readResume = async (file) => {
    if (!file) return;
    setError("");
    setFileNote("");
    if (file.size > MAX_PDF_BYTES) {
      setError("That file is larger than 3 MB. Paste the text instead.");
      return;
    }
    setBusy("resume");
    try {
      const body = new FormData();
      body.append("file", file);
      const res = await authorizedFetch("/api/resume/parse", { method: "POST", body });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That file could not be read. Paste the text instead.");
      setForm((f) => ({ ...f, resume: data.text }));
      setFileNote(`Read ${file.name}. Check the text below and remove anything you do not want used.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const create = async (event) => {
    event.preventDefault();
    setBusy("plan");
    setError("");
    try {
      setPlan(await api("/api/interviews", { method: "POST", body: { ...form, role: form.role.trim() } }));
      window.scrollTo(0, 0);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const start = () =>
    onStart({
      title: plan.title,
      interviewId: plan.id,
      mode,
      conversational,
      persona,
      questions: plan.questions.map((q, i) => ({ ...q, id: `${plan.id}-${i + 1}`, difficulty: "medium", duration: 120 })),
    });

  if (busy === "plan") return <Loading>Writing questions for a {form.role} interview…</Loading>;

  if (plan) {
    return (
      <div className="page narrow">
        <div className="page-head">
          <div>
            <h1>{plan.title}</h1>
            <p>{plan.questions.length} questions, about {plan.questions.length * (conversational ? 4 : 2)} minutes.</p>
          </div>
        </div>
        <div className="stack">
          {!plan.tailored && (
            <Notice kind="warn" title="These are general questions">
              Questions for your role could not be written right now, so this set comes from the standard library.
            </Notice>
          )}
          <ol className="panel list" style={{ listStyle: "none" }}>
            {plan.questions.map((q, i) => (
              <li key={i} className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}>
                <b className="tone-none" style={{ width: 22, flexShrink: 0 }}>{i + 1}</b>
                <div>
                  <div style={{ lineHeight: 1.5 }}>{q.text}</div>
                  <div className="small">{categoryLabel(q.category)}</div>
                </div>
              </li>
            ))}
          </ol>
          <ModePicker mode={mode} onMode={setMode} conversational={conversational} onConversational={setConversational} persona={persona} onPersona={setPersona} />
          <div className="row">
            <button className="btn btn-primary" onClick={start}>Start interview <ArrowRight size={17} /></button>
            <button className="btn btn-secondary" onClick={() => setPlan(null)}>Change details</button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="page narrow">
      <div className="page-head">
        <div>
          <h1>Build an interview</h1>
          <p>Add the job and your resume to get questions about your own experience.</p>
        </div>
      </div>

      <form className="panel stack" onSubmit={create}>
        <div className="grid-2">
          <div className="field">
            <label htmlFor="role">Role</label>
            <input id="role" className="input" required minLength={2} maxLength={120} placeholder="Backend engineer" value={form.role} onChange={set("role")} />
          </div>
          <div className="field">
            <label htmlFor="company">Company <span className="hint">(optional)</span></label>
            <input id="company" className="input" maxLength={120} value={form.company} onChange={set("company")} />
          </div>
        </div>
        <div className="field">
          <span className="label">Experience</span>
          <div className="chips" role="group" aria-label="Experience">
            {LEVELS.map((l) => <button type="button" key={l} className="chip" aria-pressed={form.level === l} onClick={pick("level", l)}>{l}</button>)}
          </div>
        </div>
        <div className="field">
          <span className="label">Type of interview</span>
          <div className="chips" role="group" aria-label="Type of interview">
            {TYPES.map(([v, t]) => <button type="button" key={v} className="chip" aria-pressed={form.interview_type === v} onClick={pick("interview_type", v)}>{t}</button>)}
          </div>
        </div>
        <div className="field">
          <span className="label">Number of questions</span>
          <div className="chips" role="group" aria-label="Number of questions">
            {[3, 5, 8].map((n) => <button type="button" key={n} className="chip" aria-pressed={form.count === n} onClick={pick("count", n)}>{n}</button>)}
          </div>
        </div>
        <div className="field">
          <label htmlFor="jd">Job description <span className="hint">(optional)</span></label>
          <textarea id="jd" className="input" maxLength={30000} placeholder="Paste the job post" value={form.job_description} onChange={set("job_description")} />
        </div>
        <div className="field">
          <div className="row between">
            <label htmlFor="resume" style={{ fontWeight: 600, fontSize: "0.9rem" }}>Resume <span className="hint">(optional)</span></label>
            <button type="button" className="btn btn-secondary" style={{ padding: "9px 14px", fontSize: "0.88rem" }} disabled={busy === "resume"} onClick={() => fileRef.current?.click()}>
              {busy === "resume" ? <Loader2 size={15} className="spin" /> : <FileUp size={15} />} Upload PDF
            </button>
            <input ref={fileRef} type="file" accept="application/pdf,.pdf" hidden aria-label="Resume PDF" onChange={(e) => readResume(e.target.files?.[0])} />
          </div>
          <textarea id="resume" className="input" maxLength={30000} placeholder="Or paste the text" value={form.resume} onChange={set("resume")} />
          <span className="hint" role="status">{fileNote || "Used once to write your questions. We do not save your resume or the job post."}</span>
        </div>
        {error && <Notice kind="bad">{error}</Notice>}
        <div><button className="btn btn-primary" disabled={form.role.trim().length < 2 || Boolean(busy)}>Write my questions</button></div>
      </form>

      {past.length > 0 && (
        <section className="panel" style={{ marginTop: 20 }}>
          <h2>Practise an earlier interview again</h2>
          {past.slice(0, 5).map((p) => (
            <div className="session-row" key={p.id}>
              <div className="t"><b>{p.title}</b><div className="small">{p.questions.length} questions{p.created_at ? `, ${new Date(p.created_at).toLocaleDateString()}` : ""}</div></div>
              <button className="btn btn-secondary" aria-label={`Practise ${p.title} again`} onClick={() => setPlan(p)}><RotateCcw size={15} /> Use</button>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
