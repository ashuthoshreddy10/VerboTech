import { useState } from "react";

import { Loading, Notice } from "../components/ui";
import { api } from "../utils/apiClient";
import { describeFailure } from "../utils/session";
import { useApi } from "../utils/useApi";

const ROLES = [["participant", "Participant"], ["rater", "Rater"], ["admin", "Admin"]];
const KINDS = { problem: "Something is broken", score: "A score seems wrong", idea: "An idea", other: "Something else" };
const day = (value) => (value ? new Date(value).toLocaleDateString([], { dateStyle: "medium" }) : "Not yet");
const seconds = (value) => (value === null ? "No data" : `${value} s`);
const REASONS = { rate_limited: "Too many in one minute", insufficient_speech: "Too little speech" };

function Row({ label, children }) {
  return <div className="signal-item"><div className="signal-label">{label}</div><div className="signal-value neutral">{children}</div></div>;
}

function Health({ data }) {
  const { people, answers, exercises, server, feedback } = data;
  const failures = Object.entries(answers.not_scored);
  return (
    <>
      {server.ai !== "ok" && (
        <Notice kind="warn" title="The AI judge is not answering">
          Answers are scored on delivery only until it returns. It is checked every minute.
        </Notice>
      )}
      <section className="panel">
        <h2>Last {data.days} days</h2>
        <div className="signal-list" style={{ marginTop: 12 }}>
          <Row label="People who practised">{people.active} of {people.joined} who joined</Row>
          <Row label="Answers scored">{answers.scored} of {answers.attempted}</Row>
          <Row label="Scored without the AI judge">{answers.without_judge}</Row>
          <Row label="Usual wait for a score">{seconds(answers.median_seconds)}</Row>
          <Row label="Slowest tenth wait at least">{seconds(answers.slowest_tenth_seconds)}</Row>
          <Row label="Exercises finished">{exercises.finished} of {exercises.started}</Row>
          <Row label="How useful, from 1 to 5">{feedback.ratings ? `${feedback.median_rating} (${feedback.ratings} replies)` : "No data"}</Row>
        </div>
      </section>
      {failures.length > 0 && (
        <section className="panel">
          <h2>Why answers were not scored</h2>
          <ul className="list">{failures.map(([status, n]) => <li key={status}><b>{n}</b> {REASONS[status] || describeFailure(status).detail}</li>)}</ul>
        </section>
      )}
      {data.browser_errors.length > 0 && (
        <section className="panel">
          <h2>Errors in people&rsquo;s browsers</h2>
          <ul className="list">{data.browser_errors.map((e) => <li key={e.message + e.page}><b>{e.count}</b> {e.message} <span className="muted">on {e.page}</span></li>)}</ul>
        </section>
      )}
    </>
  );
}

function People({ data, reload }) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("participant");
  const [removing, setRemoving] = useState(null);
  const [state, setState] = useState({ busy: false, message: null });

  const act = async (path, body, done) => {
    setState({ busy: true, message: null });
    try {
      await api(path, { method: "POST", body });
      setState({ busy: false, message: { kind: "good", text: done } });
      setRemoving(null);
      reload();
      return true;
    } catch (err) {
      setState({ busy: false, message: { kind: "bad", text: err.message } });
      return false;
    }
  };
  const invite = async (event) => {
    event.preventDefault();
    const address = email.trim();
    if (await act("/api/pilot/members", { email: address, role }, `${address} can now join. Nothing was emailed: send them the website address and tell them to sign in with exactly this email.`)) setEmail("");
  };

  return (
    <section className="panel stack">
      <h2>People</h2>
      <p className="muted">{data.members.filter((m) => m.status !== "removed").length} of {data.limit} places used.</p>
      <form className="stack" onSubmit={invite}>
        <div className="field">
          <label htmlFor="invite">Email address to invite</label>
          <input id="invite" className="input" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="chips" role="group" aria-label="Role">
          {ROLES.map(([id, text]) => <button key={id} type="button" className="chip" aria-pressed={role === id} onClick={() => setRole(id)}>{text}</button>)}
        </div>
        <div><button className="btn btn-primary" disabled={!email.includes("@") || state.busy}>Invite</button></div>
      </form>
      {state.message && <Notice kind={state.message.kind} role="status">{state.message.text}</Notice>}
      <ul className="list">
        {data.members.map((m) => (
          <li key={m.email}>
            <div className="row between">
              <span style={{ overflowWrap: "anywhere" }}>
                <b>{m.email}</b>
                <span className="muted" style={{ display: "block" }}>
                  {ROLES.find(([id]) => id === m.role)?.[1]}. {m.status === "removed" ? "Removed" : m.status === "invited" ? `Invited ${day(m.invited_at)}, not joined` : `Joined ${day(m.joined_at)}, last active ${m.last_active ? day(m.last_active) : "never"}`}
                </span>
              </span>
              {m.status !== "removed" && (removing === m.email ? (
                <span className="row">
                  <button className="btn btn-danger" disabled={state.busy} onClick={() => act("/api/pilot/members/remove", { email: m.email }, `${m.email} no longer has access. Their data is kept until they delete it or it expires.`)}>Remove</button>
                  <button className="btn btn-secondary" onClick={() => setRemoving(null)}>Keep</button>
                </span>
              ) : <button className="btn btn-secondary" aria-label={`Remove ${m.email}`} onClick={() => setRemoving(m.email)}>Remove</button>)}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** For the people running the trial. The server refuses everyone else. */
export default function Pilot() {
  const health = useApi("/api/pilot/health");
  const members = useApi("/api/pilot/members");
  const feedback = useApi("/api/pilot/feedback");

  if (health.error) return <div className="page narrow"><Notice title="This page could not be opened">{health.error === "Not found." ? "It is only for the people running the trial." : health.error}</Notice></div>;
  if (!health.data) return <Loading />;
  return (
    <div className="page narrow stack">
      <div><h1>Run the trial</h1><p>Counts and timings only. Nobody&rsquo;s answers or scores are shown here.</p></div>
      <Health data={health.data} />
      {members.data ? <People data={members.data} reload={members.reload} /> : members.error && <Notice kind="bad">{members.error}</Notice>}
      <section className="panel">
        <h2>Feedback</h2>
        {feedback.error && <Notice kind="bad">{feedback.error}</Notice>}
        {feedback.data?.length === 0 && <p>Nothing yet.</p>}
        <ul className="list">
          {feedback.data?.map((f) => (
            <li key={f.id}><b>{KINDS[f.kind]}</b> <span className="muted">{day(f.at)}</span><p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{f.message}</p></li>
          ))}
        </ul>
      </section>
    </div>
  );
}
