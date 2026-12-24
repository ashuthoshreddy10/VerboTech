import { useEffect, useRef, useState } from "react";
import { Loader2, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";

import { api, authorizedFetch } from "../utils/apiClient";
import { SKILL_LABELS, describeFailure, tone } from "../utils/session";
import { Arena, Reasoning } from "./Analysis";
import { Dimensions } from "./Scores";
import { SessionReplay } from "./SessionReplay";
import WithGaps from "./WithGaps";
import { Change, Notice, SkillMeters } from "./ui";

const CAP_TEXT = {
  off_topic: [
    "This answered a different question",
    "Your delivery was measured, but the content did not address the question, so the score is capped.",
  ],
  default: [
    "This only partly answered the question",
    "Some of it was relevant. Answer the question directly in your first sentence to raise the score.",
  ],
};

function StrongerAnswer({ answer }) {
  const [state, setState] = useState({ status: "idle" });

  const write = async () => {
    setState({ status: "busy" });
    try {
      const result = await api("/api/improve-answer", {
        method: "POST",
        body: { question: answer.question, transcript: answer.transcript },
      });
      setState({ status: "done", result });
    } catch (err) {
      setState({ status: "error", message: err.message });
    }
  };

  if (state.status === "done") {
    const { answer: text, changes } = state.result;
    return (
      <section className="panel">
        <h2>A stronger version of your answer</h2>
        <p className="quote"><WithGaps text={text} /></p>
        {changes.length > 0 && (
          <ul className="list" style={{ marginTop: 18, gap: 8 }}>
            {changes.map((c) => <li key={c} className="muted finding tone-good" style={{ color: undefined }}><span>{c}</span></li>)}
          </ul>
        )}
        <p className="small" style={{ marginTop: 16 }}>
          {text.includes("[") && "Fill the highlighted gaps with real facts. "}An AI wrote this from your transcript, so check every line is true before you use it.
        </p>
      </section>
    );
  }
  return (
    <section className="panel no-print">
      <h2>Hear how it could sound</h2>
      <p style={{ marginBottom: 16 }}>Rewrites your answer from what you said, and marks the facts it needs from you.</p>
      {state.status === "error" && <Notice kind="bad" style={{ marginBottom: 14 }}>{state.message}</Notice>}
      <button className="btn btn-secondary" onClick={write} disabled={state.status === "busy"}>
        {state.status === "busy" ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />}
        {state.status === "busy" ? "Writing…" : "Write a stronger version"}
      </button>
    </section>
  );
}

/** Coaching normally arrives with the score; this asks once more if it did not. */
function Coaching({ answer, live }) {
  const [text, setText] = useState(answer.critique);
  const [loading, setLoading] = useState(live && !answer.critique && Boolean(answer.transcript));
  // Caching the promise stops StrictMode's double effect paying for two calls.
  const request = useRef(null);

  useEffect(() => {
    if (!loading) return undefined;
    request.current ??= authorizedFetch("/api/ai-feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        questionPrompt: answer.question,
        finalConfidence: answer.score ?? 50,
        transcript: answer.transcript,
        mode: answer.mode,
      }),
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => data?.feedback || "")
      .catch(() => "");
    let active = true;
    request.current.then((feedback) => {
      if (!active) return;
      setText(feedback);
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [loading, answer]);

  return (
    <section className="panel">
      <h2>What to do next time</h2>
      {loading ? (
        <div role="status" aria-label="Loading coaching"><div className="skeleton-line" /><div className="skeleton-line" /></div>
      ) : (
        <p style={{ color: "var(--text-primary)", fontSize: "1.03rem" }}>
          {text || "Coaching is not available for this answer. The measurements below still apply."}
        </p>
      )}
    </section>
  );
}

function RateScore({ answer }) {
  const [value, setValue] = useState(null);
  const [note, setNote] = useState("");
  const [state, setState] = useState("idle");

  if (state === "sent") return <Notice kind="good">Thanks. Your rating helps us check how accurate scores are.</Notice>;

  const send = async (event) => {
    event.preventDefault();
    setState("busy");
    try {
      await api("/api/feedback", {
        method: "POST",
        body: { session_id: answer.id, perceived_score: value, user_correction: note },
      });
      setState("sent");
    } catch {
      setState("error");
    }
  };

  return (
    <form className="panel no-print" onSubmit={send}>
      <h2>What would you have scored it?</h2>
      <label htmlFor="rating" className="muted">
        {value === null ? "Move the slider to give your own score out of 100." : `Your score: ${value}`}
      </label>
      <input id="rating" type="range" min="0" max="100" value={value ?? 50} onChange={(e) => setValue(Number(e.target.value))} />
      {value !== null && (
        <div className="stack" style={{ marginTop: 10, gap: 12 }}>
          <div className="field">
            <label htmlFor="rating-note">What did we get wrong? <span className="hint">(optional)</span></label>
            <textarea id="rating-note" className="input" style={{ minHeight: 70 }} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          {state === "error" && <Notice kind="bad">Your rating could not be sent. Please try again.</Notice>}
          <div><button className="btn btn-secondary" disabled={state === "busy"}>Send rating</button></div>
        </div>
      )}
    </form>
  );
}

/**
 * Everything known about one answer.
 *
 * `live` marks the report shown right after recording, which can still replay
 * the take and ask for a rating.
 */
export default function AnswerReport({ answer, live = false, showScore = true }) {
  if (!answer.valid) {
    const failure = describeFailure(answer.status);
    return <Notice kind="warn" title={failure.title}>{failure.detail}</Notice>;
  }

  const skills = Object.keys(SKILL_LABELS)
    .filter((k) => typeof answer.skills[k] === "number")
    .map((k) => ({ skill: k, score: answer.skills[k] }));
  const cap = answer.cappedBy && (CAP_TEXT[answer.cappedBy] || CAP_TEXT.default);
  const focus = answer.profile?.focus_areas || [];
  const strengths = answer.profile?.strengths || [];

  return (
    <div className="stack">
      {showScore && (
        <div className="row" style={{ gap: 20, alignItems: "flex-end" }}>
          <div className={`big-score tone-${tone(answer.score)}`}>{answer.score}<small> / 100</small></div>
          <div>
            {answer.range && <div className="muted">Likely between {answer.range[0]} and {answer.range[1]}</div>}
            {answer.delta !== null && <Change value={answer.delta} suffix=" against your baseline" />}
          </div>
        </div>
      )}

      {answer.deliveryOnly && (
        <Notice kind="warn" title="This score covers delivery only">
          We could not check whether you answered the question, so a confident answer about something else would score the same.
        </Notice>
      )}
      {cap && (
        <Notice kind="warn" title={cap[0]}>
          {cap[1]}{answer.relevance !== null && ` Relevance: ${Math.round(answer.relevance)} out of 100.`}
        </Notice>
      )}

      <Coaching key={answer.id ?? answer.question} answer={answer} live={live} />

      {answer.dimensions ? (
        <section className="panel">
          <h2>What the score is made of</h2>
          <Dimensions dimensions={answer.dimensions} />
          <p className="small" style={{ marginTop: 18 }}>
            Content counts for most of the score and delivery for 15%. Camera signals and answer length count for nothing. Scores come from an AI and have not been checked against human interviewers yet.
          </p>
        </section>
      ) : (
        skills.length > 0 && (
          <section className="panel">
            <h2>Skill by skill</h2>
            <SkillMeters skills={skills} />
          </section>
        )
      )}

      {(answer.evidence.strongest || answer.evidence.weakest) && (
        <section className="panel">
          <h2>In your own words</h2>
          <ul className="list">
            {answer.evidence.strongest && <li className="finding tone-good"><b>Most convincing</b><span>&ldquo;{answer.evidence.strongest}&rdquo;</span></li>}
            {answer.evidence.weakest && <li className="finding tone-fair"><b>Least convincing</b><span>&ldquo;{answer.evidence.weakest}&rdquo;</span></li>}
          </ul>
        </section>
      )}

      {answer.id !== null && answer.transcript.length >= 10 && <Reasoning key={`g-${answer.id}`} sessionId={answer.id} />}

      {(focus.length > 0 || strengths.length > 0) && (
        <section className="panel">
          <h2>What was measured</h2>
          <div className="grid-2">
            {[["Work on", focus, "fair"], ["Working well", strengths, "good"]].map(
              ([heading, items, shade]) =>
                items.length > 0 && (
                  <div key={heading}>
                    <h3 className="muted" style={{ marginBottom: 12, letterSpacing: 0 }}>{heading}</h3>
                    <ul className="list">
                      {items.map((item) => (
                        <li key={`${item.modality}-${item.signal}`} className={`finding tone-${shade}`}>
                          <b>{item.label}</b>
                          {item.evidence && <span>{item.evidence}</span>}
                        </li>
                      ))}
                    </ul>
                  </div>
                )
            )}
          </div>
          <p className="small" style={{ marginTop: 18 }}>
            {answer.profile.measured && `Measured: ${answer.profile.measured.join(", ")}. `}
            This describes what could be heard and seen, not your emotions or personality.
          </p>
        </section>
      )}

      {answer.hesitations.some((h) => h.mid_sentence) && (
        <section className="panel">
          <h2>Where you stopped to think</h2>
          <ul className="list">
            {answer.hesitations.filter((h) => h.mid_sentence).slice(0, 5).map((h) => (
              <li key={h.at} className="finding tone-none"><b>{h.seconds} seconds, after &ldquo;{h.after}&rdquo;</b></li>
            ))}
          </ul>
          <p className="small" style={{ marginTop: 14 }}>A pause is not a mistake. Several in one place can show which part of the story to prepare.</p>
        </section>
      )}

      {answer.recording ? (
        <SessionReplay blob={answer.recording} words={answer.words} transcript={answer.transcript} truncated={answer.recordingTruncated} />
      ) : (
        <section className="panel">
          <h2>What you said</h2>
          <p className="quote">{answer.transcript || "No transcript was kept for this answer."}</p>
        </section>
      )}

      {answer.transcript.length >= 10 && <StrongerAnswer key={`s-${answer.id ?? answer.question}`} answer={answer} />}
      {answer.id !== null && answer.transcript.split(/\s+/).length >= 15 && <Arena key={`a-${answer.id}`} sessionId={answer.id} />}
      {live && answer.id !== null && <RateScore key={`r-${answer.id ?? answer.question}`} answer={answer} />}
      <p className="small no-print">Does something here look wrong? <Link className="link" to="/tell-us" state={{ about: answer.id !== null ? `/report/${answer.id}` : "a new report" }}>Tell us</Link></p>
    </div>
  );
}
