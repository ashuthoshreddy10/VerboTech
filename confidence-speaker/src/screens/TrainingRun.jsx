import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, RotateCcw } from "lucide-react";

import RunResult from "../components/RunResult";
import { Loading, Notice } from "../components/ui";
import { api } from "../utils/apiClient";
import { EXERCISES } from "../utils/exercises";
import { describeFailure } from "../utils/session";
import { useApi } from "../utils/useApi";
import Speaking from "./Speaking";

/** Ask the interviewer something, in the exercise where nothing is offered. */
function Clarify({ run, turn, onAsked }) {
  const [text, setText] = useState("");
  const [state, setState] = useState({ busy: false, error: "" });
  const ask = async (event) => {
    event.preventDefault();
    setState({ busy: true, error: "" });
    try {
      const got = await api(`/api/training/${run.id}/clarify`, { method: "POST", body: { turn: turn.index, text } });
      setText("");
      setState({ busy: false, error: "" });
      onAsked(got.clarifications);
    } catch (err) {
      setState({ busy: false, error: err.message });
    }
  };
  return (
    <form onSubmit={ask} style={{ marginBottom: 20 }}>
      {turn.clarifications.map((c, i) => <p key={i} className="said" style={{ marginBottom: 12 }}>{c.reply}<cite>You asked: {c.asked}</cite></p>)}
      <div className="field">
        <label htmlFor="ask">Say something to the interviewer</label>
        <div className="row" style={{ flexWrap: "nowrap" }}>
          <input id="ask" className="input" maxLength={300} value={text} onChange={(e) => setText(e.target.value)} />
          <button className="btn btn-secondary" disabled={text.trim().length < 3 || state.busy}>Send</button>
        </div>
      </div>
      {state.error && <p className="muted" role="status" style={{ marginTop: 8 }}>{state.error}</p>}
    </form>
  );
}

/** Type an answer, or check what was heard before it is used. */
function Written({ turn, initial, note, language, onSend, onCancel }) {
  const [text, setText] = useState(initial);
  return (
    <div className="speaking-page">
      <form className="card stack" style={{ width: "100%", maxWidth: 640 }} onSubmit={(e) => { e.preventDefault(); onSend(text); }}>
        <h1 style={{ fontSize: "1.35rem", lineHeight: 1.35 }}>{turn.question}</h1>
        {note && <Notice>{note}</Notice>}
        <div className="field">
          <label htmlFor="written">Your answer{language && ` in ${language}`}</label>
          <textarea id="written" className="input" lang={turn.language} style={{ minHeight: 180 }} maxLength={8000} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <div className="row">
          <button className="btn btn-primary" disabled={text.trim().length < 10}>Use this answer</button>
          <button type="button" className="btn btn-secondary" onClick={onCancel}>Record instead</button>
        </div>
      </form>
    </div>
  );
}

export default function TrainingRun() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { data: run, error, setData, reload } = useApi(`/api/training/${encodeURIComponent(id)}`);
  const options = useApi("/api/training/options");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [writing, setWriting] = useState(null);
  const [attempt, setAttempt] = useState(0);
  // Kept so a failed request can be sent again without a new recording.
  const [pending, setPending] = useState(null);

  if (error) return <div className="page narrow stack"><Notice kind="bad">{error}</Notice><Link className="link" to="/train">Back to training</Link></div>;
  if (!run) return <Loading />;

  const exercise = EXERCISES[run.kind];
  const silent = run.kind === "zero_cue";
  const turn = run.turns[run.turns.length - 1];
  const spoken = options.data?.languages.find((l) => l.id === turn.language);

  const send = async (body) => {
    setBusy(true);
    setProblem("");
    setPending(body);
    try {
      setData(await api(`/api/training/${run.id}/answer`, { method: "POST", body: { turn: turn.index, ...body } }));
      setPending(null);
      setWriting(null);
      setAttempt((n) => n + 1);
      window.scrollTo(0, 0);
    } catch (err) {
      setProblem(err.message);
    } finally {
      setBusy(false);
    }
  };

  const finished = (answer) => {
    setAttempt((n) => n + 1);
    if (answer.valid && answer.id !== null) send({ session_id: answer.id });
    else if (answer.status === "transcribed") setWriting({ text: answer.transcript, note: "This is what we heard. Correct anything that is wrong." });
    // Scored but not stored, or too short to score: the words still count.
    else if (answer.transcript.length >= 10) send({ text: answer.transcript });
    else if (turn.language !== "en" && answer.status !== "insufficient_speech") {
      setWriting({ text: "", note: `Speech recognition for ${spoken?.name || "this language"} is not available right now. You can type your answer.` });
    } else setProblem(describeFailure(answer.status).detail);
  };

  if (busy) return <Loading>{silent ? "One moment." : run.turns.length === run.planned ? "Putting your results together…" : "The interviewer is thinking about your answer…"}</Loading>;

  if (run.status === "done") {
    return (
      <div className="page narrow">
        <Link className="row muted no-print" to="/train" style={{ gap: 6, marginBottom: 18 }}><ArrowLeft size={15} /> Training</Link>
        <div className="page-head">
          <h1>{exercise.title}{run.config.topic && `: ${run.config.topic}`}</h1>
          <button className="btn btn-secondary no-print" onClick={() => navigate("/train")}><RotateCcw size={16} /> Another exercise</button>
        </div>
        <div className="stack"><RunResult run={run} /></div>
      </div>
    );
  }

  if (problem) {
    return (
      <div className="page narrow">
        <div className="panel stack">
          <Notice kind="warn">{problem}</Notice>
          <div className="row">
            <button className="btn btn-primary" onClick={() => (pending ? send(pending) : setProblem(""))}>Try again</button>
            <button className="btn btn-secondary" onClick={() => { setProblem(""); setPending(null); reload(); }}>Reload this exercise</button>
          </div>
        </div>
      </div>
    );
  }

  if (writing) {
    return <Written turn={turn} initial={writing.text} note={writing.note} language={spoken?.name} onSend={(text) => send({ text })} onCancel={() => setWriting(null)} />;
  }

  return (
    <Speaking
      key={`${turn.index}-${attempt}`}
      mode="voice"
      silent={silent}
      interviewId={run.id}
      position={turn.index + 1}
      total={run.planned}
      question={{
        id: `${run.id}:${turn.index}`, text: turn.question, category: `training_${run.kind}`, duration: turn.duration,
        language: turn.language, interrupt: turn.interrupt, quitLabel: "Stop",
        heading: silent ? `${turn.index + 1} of ${run.planned}` : `${turn.label || "Question"}, ${turn.index + 1} of ${run.planned}`,
      }}
      onFinish={finished}
      onQuit={() => navigate("/train")}
    >
      {turn.language !== "en" && <p style={{ marginBottom: 16 }}>Answer in <b>{spoken?.name || "your language"}</b>, the way you would explain it to a friend.</p>}
      {silent && <Clarify run={run} turn={turn} onAsked={(clarifications) => setData({ ...run, turns: run.turns.map((t) => (t.index === turn.index ? { ...t, clarifications } : t)) })} />}
      <p style={{ marginBottom: 20 }}><button type="button" className="link" onClick={() => setWriting({ text: "", note: "" })}>Type the answer instead</button></p>
    </Speaking>
  );
}
