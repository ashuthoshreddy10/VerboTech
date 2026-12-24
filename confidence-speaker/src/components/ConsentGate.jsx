import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { signOut } from "firebase/auth";
import { auth } from "../utils/firebase";
import { api } from "../utils/apiClient";
import { Loading, Notice } from "./ui";

/** Nothing is recorded until the person has read what happens to it. */
export default function ConsentGate({ children }) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const [adult, setAdult] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setError("");
    api("/api/account/consent").then(setStatus, (err) => setError(err.message));
  }, []);
  useEffect(() => {
    api("/api/account/consent").then(setStatus, (err) => setError(err.message));
  }, []);

  if (status?.accepted) return children;
  if (!status && !error) return <Loading />;

  if (!status) {
    return (
      <div className="center-screen">
        <div style={{ maxWidth: 420 }}>
          <Notice kind="bad" title="VerboTech could not load">{error}</Notice>
          <button className="btn btn-primary" style={{ marginTop: 16 }} onClick={load}>Try again</button>
        </div>
      </div>
    );
  }

  const accept = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/account/consent", {
        method: "POST",
        body: { version: status.current_version, is_adult: adult },
      });
      setStatus({ ...status, accepted: true });
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  return (
    <main className="page narrow">
      <form className="panel stack" onSubmit={accept}>
        <div>
          <h1 style={{ fontSize: "1.6rem", marginBottom: 8 }}>Before you record</h1>
          <p>VerboTech listens to you speak, so here is what happens to it.</p>
        </div>
        <ul className="list">
          <li className="finding tone-good"><b>Your voice is scored, then discarded</b><span>The recording you can replay stays in this browser tab. We never save audio or video files.</span></li>
          <li className="finding tone-good"><b>Camera pictures stay on your device</b><span>Only in video mode, numbers describing your face movement and gaze are sent. They are personal too: they never affect your score, and you can switch them off in Account.</span></li>
          <li className="finding tone-fair"><b>Transcripts and scores are kept</b><span>So you can reopen reports and see progress. You can delete any report, or everything, at any time.</span></li>
          <li className="finding tone-fair"><b>What you say about your work is remembered</b><span>So answers can be compared across interviews. You can switch this off or delete any of it.</span></li>
          <li className="finding tone-fair"><b>AI providers process your words</b><span>Speech recognition and coaching may run on an outside AI service.</span></li>
          <li className="finding tone-fair"><b>We count how the app is doing</b><span>When you practised, whether scoring worked and how long it took. The people running VerboTech have a page with these counts. It does not show what you said or your scores.</span></li>
        </ul>
        <label className="check">
          <input type="checkbox" checked={adult} onChange={(e) => setAdult(e.target.checked)} />
          <span>I am 18 or older.</span>
        </label>
        <label className="check">
          <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
          <span>
            I agree to the <Link className="link" to="/terms" target="_blank">terms</Link> and to my voice, transcripts and scores being
            processed as described in the <Link className="link" to="/privacy" target="_blank">privacy notice</Link>.
          </span>
        </label>
        {error && <Notice kind="bad">{error}</Notice>}
        <div className="row">
          <button className="btn btn-primary" disabled={!adult || !agreed || busy}>{busy ? "Saving…" : "Continue"}</button>
          <button type="button" className="btn btn-secondary" onClick={() => signOut(auth)}>Sign out</button>
        </div>
      </form>
    </main>
  );
}
