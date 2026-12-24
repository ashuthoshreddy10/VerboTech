import { useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../utils/apiClient";
import { RELATIONS } from "../utils/claims";
import { Notice } from "./ui";

const day = (time) => new Date(time).toLocaleDateString([], { dateStyle: "medium" });

function Said({ claim, title }) {
  return (
    <blockquote className="said">
      &ldquo;{claim.quote}&rdquo;
      <cite>
        {title}, <Link className="link" to={`/report/${claim.session_id}`}>{day(claim.time)}</Link>
        {claim.status === "superseded" && " (no longer current)"}
      </cite>
    </blockquote>
  );
}

const OUTCOMES = [
  ["compatible", "Both are true"],
  ["current", "The later one is right"],
  ["earlier", "The earlier one is right"],
  ["dismiss", "Ignore this"],
];

/** Two statements side by side, with room to explain. Never a verdict. */
export default function ClaimLink({ link, onChange }) {
  const [note, setNote] = useState("");
  const [state, setState] = useState({ busy: false, error: "" });
  const [title, shade] = RELATIONS[link.relation] || RELATIONS.ambiguous;

  const resolve = async (outcome) => {
    setState({ busy: true, error: "" });
    try {
      onChange(await api(`/api/claims/links/${link.id}`, { method: "POST", body: { outcome, clarification: note } }));
    } catch (err) {
      setState({ busy: false, error: err.message });
    }
  };

  return (
    <div className="stack" style={{ gap: 14 }}>
      <div className="row between">
        <b>{title}</b>
        <span className={`small tone-${shade}`}>{link.status === "clarified" ? "Explained" : link.later.subject}</span>
      </div>
      <div className="grid-2">
        <Said claim={link.earlier} title="Earlier" />
        <Said claim={link.later} title="Later" />
      </div>
      {link.clarification && <p>You explained: &ldquo;{link.clarification}&rdquo;</p>}
      {link.status === "open" && (
        <>
          <div className="field">
            <label htmlFor={`note-${link.id}`}>{link.question}</label>
            <textarea id={`note-${link.id}`} className="input" style={{ minHeight: 64 }} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          {state.error && <Notice kind="bad">{state.error}</Notice>}
          <div className="chips">
            {OUTCOMES.map(([value, text]) => (
              <button key={value} type="button" className="chip" disabled={state.busy || (value === "compatible" && note.trim().length < 5)} onClick={() => resolve(value)}>
                {text}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
