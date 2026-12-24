import { useEffect, useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowRight, FileText, Search } from "lucide-react";

import { QUESTIONS as FALLBACK_QUESTIONS } from "../data/questions";
import { fetchDailyChallenge, fetchQuestions } from "../utils/apiClient";
import { categoryLabel } from "../utils/session";
import ModePicker from "../components/ModePicker";
import { Loading, Notice } from "../components/ui";

/** Pick one question from the library. */
export default function Situation({ onStart }) {
  const suggested = useLocation().state?.question || null;
  const [questions, setQuestions] = useState(null);
  const [daily, setDaily] = useState(null);
  const [offline, setOffline] = useState(false);
  const [picked, setPicked] = useState(suggested);
  const [category, setCategory] = useState("all");
  const [search, setSearch] = useState("");
  const [mode, setMode] = useState("voice");
  const [conversational, setConversational] = useState(false);
  const [persona, setPersona] = useState("neutral");

  useEffect(() => {
    let cancelled = false;
    // Loaded side by side: neither failing should block the other.
    Promise.allSettled([fetchQuestions(), fetchDailyChallenge()]).then(([library, today]) => {
      if (cancelled) return;
      const loaded = library.status === "fulfilled" && library.value.length > 0;
      setQuestions(loaded ? library.value : FALLBACK_QUESTIONS);
      setOffline(!loaded);
      if (today.status === "fulfilled") setDaily(today.value);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const categories = useMemo(
    () => [...new Set((questions || []).map((q) => q.category))].sort((a, b) => categoryLabel(a).localeCompare(categoryLabel(b))),
    [questions]
  );

  if (!questions) return <Loading>Loading the question library…</Loading>;

  const today = daily?.question;
  const current = picked || today || questions[0];
  const needle = search.trim().toLowerCase();
  const visible = questions.filter(
    (q) => (category === "all" || q.category === category) && q.text.toLowerCase().includes(needle)
  );

  const start = () =>
    onStart({ title: current.text, interviewId: null, questions: [current], mode, conversational, persona });

  const card = (q, badge) => (
    <button key={badge + q.id} type="button" className="choice" aria-pressed={current.id === q.id} onClick={() => setPicked(q)}>
      {badge && <span className="eyebrow">{badge}</span>}
      <span className="title">{q.text}</span>
      <span className="small meta">
        {categoryLabel(q.category)}, {q.duration} seconds
      </span>
    </button>
  );

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Practise one question</h1>
          <p>Pick a question, answer it out loud, and see what to change.</p>
        </div>
        <Link className="btn btn-secondary" to="/interview/new"><FileText size={17} /> Build a full interview</Link>
      </div>

      <div className="stack">
        {offline && <Notice kind="warn">The question library could not be reached, so this is a small built-in set.</Notice>}
        {suggested && card(suggested, "Suggested for you")}
        {today && today.id !== suggested?.id && card(today, "Today's challenge")}

        <div className="field" style={{ position: "relative" }}>
          <label className="sr-only" htmlFor="q-search">Search questions</label>
          <Search size={17} aria-hidden="true" style={{ position: "absolute", left: 14, top: 15, color: "var(--text-tertiary)" }} />
          <input id="q-search" className="input" style={{ paddingLeft: 40 }} placeholder={`Search ${questions.length} questions`} value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <div className="chips" role="group" aria-label="Category">
          {["all", ...categories].map((c) => (
            <button key={c} type="button" className="chip" aria-pressed={category === c} onClick={() => setCategory(c)}>
              {c === "all" ? "All" : categoryLabel(c)}
            </button>
          ))}
        </div>

        {visible.length ? (
          <div className="grid-3">{visible.map((q) => card(q, ""))}</div>
        ) : (
          <p>No question matches that search.</p>
        )}

        <h2 style={{ fontSize: "1.15rem", marginTop: 12 }}>How do you want to practise?</h2>
        <ModePicker mode={mode} onMode={setMode} conversational={conversational} onConversational={setConversational} persona={persona} onPersona={setPersona} />
      </div>

      <div className="start-bar">
        <div className="picked">
          <div className="small">Selected</div>
          <div>{current.text}</div>
        </div>
        <button className="btn btn-primary" onClick={start}>Continue <ArrowRight size={17} /></button>
      </div>
    </div>
  );
}
