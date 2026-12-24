import { useState } from "react";
import { Link, useLocation } from "react-router-dom";

import { Notice } from "../components/ui";
import { api } from "../utils/apiClient";

const KINDS = [["problem", "Something is broken"], ["score", "A score seems wrong"], ["idea", "An idea"], ["other", "Something else"]];
const RATINGS = ["Not at all", "A little", "Somewhat", "Useful", "Very useful"];

export default function SendFeedback() {
  const about = useLocation().state?.about || "";
  const [kind, setKind] = useState(about ? "score" : "problem");
  const [text, setText] = useState("");
  const [rating, setRating] = useState(null);
  const [state, setState] = useState({ busy: false, error: "", sent: false });

  const send = async (event) => {
    event.preventDefault();
    setState({ busy: true, error: "", sent: false });
    try {
      await api("/api/pilot/feedback", { method: "POST", body: { kind, message: text, rating, page: about } });
      setText("");
      setRating(null);
      setState({ busy: false, error: "", sent: true });
    } catch (err) {
      setState({ busy: false, error: err.message, sent: false });
    }
  };

  if (state.sent) {
    return (
      <div className="page narrow stack">
        <Notice kind="good" role="status" title="Thank you">Your feedback has been sent.</Notice>
        <div className="row">
          <Link className="btn btn-primary" to="/app">Back to home</Link>
          <button className="btn btn-secondary" onClick={() => setState({ busy: false, error: "", sent: false })}>Send more</button>
        </div>
      </div>
    );
  }

  return (
    <form className="page narrow stack" onSubmit={send}>
      <div><h1>Send feedback</h1><p>The people running VerboTech read this. Leave out anything private: your transcripts and scores are not attached.</p></div>
      <section className="panel stack">
        <div className="field">
          <span className="label">What is it about?</span>
          <div className="chips" role="group" aria-label="What is it about?">
            {KINDS.map(([id, label]) => <button key={id} type="button" className="chip" aria-pressed={kind === id} onClick={() => setKind(id)}>{label}</button>)}
          </div>
        </div>
        <div className="field">
          <label htmlFor="message">What happened, and what did you expect?</label>
          <textarea id="message" className="input" style={{ minHeight: 140 }} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <div className="field">
          <span className="label">How useful has VerboTech been so far? (optional)</span>
          <div className="chips" role="group" aria-label="How useful has VerboTech been so far?">
            {RATINGS.map((label, i) => <button key={label} type="button" className="chip" aria-pressed={rating === i + 1} onClick={() => setRating(rating === i + 1 ? null : i + 1)}>{label}</button>)}
          </div>
        </div>
        {state.error && <Notice kind="bad">{state.error}</Notice>}
        <div><button className="btn btn-primary" disabled={text.trim().length < 3 || state.busy}>{state.busy ? "Sending…" : "Send"}</button></div>
      </section>
    </form>
  );
}
