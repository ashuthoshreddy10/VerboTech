import { useState } from "react";
import { Link } from "react-router-dom";
import { deleteUser, sendEmailVerification, signOut } from "firebase/auth";
import { Download, LogOut } from "lucide-react";

import { ReminderToggle } from "../components/ReminderToggle";
import { Notice, SwitchRow } from "../components/ui";
import { api } from "../utils/apiClient";
import { downloadFile } from "../utils/csv";
import { auth } from "../utils/firebase";
import { unsubscribeFromPush } from "../utils/pushNotifications";
import { usePilot } from "../utils/pilot";
import { clearLocalData } from "../utils/storage";
import { getTheme, setTheme } from "../utils/theme";
import { useApi } from "../utils/useApi";

const THEMES = [["device", "Same as my device"], ["light", "Light"], ["dark", "Dark"]];
const KEEP = [[null, "Until our limit"], [30, "30 days"], [90, "90 days"], [180, "180 days"]];

function Appearance() {
  const [theme, pick] = useState(getTheme);
  return (
    <section className="panel">
      <h2>Appearance</h2>
      <div className="chips" role="group" aria-label="Appearance">
        {THEMES.map(([id, text]) => <button key={id} type="button" className="chip" aria-pressed={theme === id} onClick={() => { setTheme(id); pick(id); }}>{text}</button>)}
      </div>
    </section>
  );
}

function Privacy() {
  const { data, error, setData } = useApi("/api/preferences");
  const [problem, setProblem] = useState("");
  if (error || !data) return error ? <Notice kind="bad">{error}</Notice> : null;

  const save = async (change) => {
    setProblem("");
    const before = data;
    setData({ ...data, ...change });
    try {
      setData(await api("/api/preferences", { method: "POST", body: { ...data, ...change } }));
    } catch (err) {
      setData(before);
      setProblem(err.message);
    }
  };

  return (
    <section className="panel stack">
      <h2>Privacy</h2>
      {problem && <Notice kind="bad">{problem}</Notice>}
      <SwitchRow checked={data.allow_visual} onChange={(allow_visual) => save({ allow_visual })} title="Allow camera analysis">
        Lets video practice measure gaze and expression. When off, the server throws those numbers away even if they are sent.
      </SwitchRow>
      <SwitchRow checked={data.remember_claims} onChange={(remember_claims) => save({ remember_claims })} title="Remember what I say about my work">
        Compares your answers across interviews. Switching this off erases everything remembered so far.
      </SwitchRow>
      <div className="field">
        <span className="label">Keep my transcripts for</span>
        <div className="chips" role="group" aria-label="Keep my transcripts for">
          {KEEP.map(([days, text]) => <button key={text} type="button" className="chip" aria-pressed={data.retention_days === days} onClick={() => save({ retention_days: days })}>{text}</button>)}
        </div>
        <span className="hint">Older transcripts, reasoning maps, exercises and remembered facts are then deleted. Scores and speaking averages stay until you delete them.</span>
      </div>
    </section>
  );
}

export default function Account() {
  const user = auth.currentUser;
  const pilot = usePilot();
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState("");

  const run = async (action) => {
    setBusy(true);
    setMessage(null);
    try {
      setMessage(await action());
    } catch (err) {
      setMessage({ kind: "bad", text: err.message });
    } finally {
      setBusy(false);
    }
  };

  const verify = () =>
    run(async () => {
      try {
        await sendEmailVerification(user);
      } catch {
        throw new Error("The email could not be sent. Wait a few minutes and try again.");
      }
      return { kind: "good", text: `Verification email sent to ${user.email}.` };
    });

  const download = () =>
    run(async () => {
      const data = await api("/api/account/export");
      downloadFile("verbotech-my-data.json", JSON.stringify(data, null, 2), "application/json");
      return { kind: "good", text: "Your data has been downloaded." };
    });

  const erase = () =>
    run(async () => {
      // This browser's subscription is dropped first, while it still can be.
      await unsubscribeFromPush().catch(() => {});
      await api("/api/account", { method: "DELETE" });
      clearLocalData();
      try {
        await deleteUser(user);
      } catch (err) {
        // Firebase insists on a recent sign-in for this one step.
        console.warn("Sign-in record not removed:", err?.code);
        setConfirm("");
        return {
          kind: "warn",
          text: "All your practice data has been deleted, but your sign-in still exists. To remove it too, sign out, sign in again, and repeat this step.",
        };
      }
      return null;
    });

  return (
    <div className="page narrow">
      <div className="page-head">
        <div>
          <h1>Account</h1>
          <p>{user?.email || user?.displayName || "Signed in"}</p>
        </div>
        <button className="btn btn-secondary" onClick={() => signOut(auth)}><LogOut size={16} /> Sign out</button>
      </div>

      <div className="stack">
        {message && <Notice kind={message.kind} role="status">{message.text}</Notice>}

        {user?.email && !user.emailVerified && (
          <section className="panel">
            <h2>Verify your email</h2>
            <p style={{ marginBottom: 14 }}>So you can always reset your password.</p>
            <button className="btn btn-secondary" onClick={verify} disabled={busy}>Send verification email</button>
          </section>
        )}

        <section className="panel">
          <h2>Help us improve</h2>
          <p style={{ marginBottom: 14 }}>Something broken, a score that seems wrong, or an idea: tell us in a few words.</p>
          <div className="row">
            <Link className="btn btn-secondary" to="/tell-us">Send feedback</Link>
            {pilot.rater && <Link className="btn btn-secondary" to="/benchmark">Rate answers</Link>}
            {pilot.admin && <Link className="btn btn-secondary" to="/pilot">Run the trial</Link>}
          </div>
        </section>

        <ReminderToggle />
        <Appearance />
        <Privacy />

        <section className="panel">
          <h2>Your data</h2>
          <p style={{ marginBottom: 14 }}>
            Everything we hold about you, as one file: transcripts, scores, exercises, remembered facts and settings. The{" "}
            <Link className="link" to="/privacy">privacy notice</Link> explains how each is used.
          </p>
          <button className="btn btn-secondary" onClick={download} disabled={busy}><Download size={16} /> Download my data</button>
        </section>

        <section className="panel">
          <h2>Delete account</h2>
          <p style={{ marginBottom: 14 }}>
            Permanently removes your transcripts, scores, exercises, remembered facts, interviews, streak and any groups you run. This cannot be undone.
          </p>
          <div className="field" style={{ maxWidth: 320, marginBottom: 14 }}>
            <label htmlFor="confirm">Type DELETE to confirm</label>
            <input id="confirm" className="input" autoComplete="off" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          </div>
          <button className="btn btn-danger" disabled={confirm.trim() !== "DELETE" || busy} onClick={erase}>
            {busy ? "Working…" : "Delete my account"}
          </button>
        </section>
      </div>
    </div>
  );
}
