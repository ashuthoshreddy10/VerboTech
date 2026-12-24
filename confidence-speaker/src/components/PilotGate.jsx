import { useState } from "react";
import { deleteUser, sendEmailVerification, signOut } from "firebase/auth";

import { api } from "../utils/apiClient";
import { downloadFile } from "../utils/csv";
import { auth } from "../utils/firebase";
import { PilotContext } from "../utils/pilot";
import { clearLocalData } from "../utils/storage";
import { useApi } from "../utils/useApi";
import { Loading, Notice } from "./ui";

/** Someone without access can still take their data out, or have it erased. */
function YourData({ say }) {
  const [confirming, setConfirming] = useState(false);
  const run = async (action) => {
    try {
      say(await action());
    } catch (err) {
      say({ kind: "bad", text: err.message });
    }
  };
  const download = () => run(async () => {
    downloadFile("verbotech-my-data.json", JSON.stringify(await api("/api/account/export"), null, 2), "application/json");
    return { kind: "good", text: "Your data has been downloaded." };
  });
  const erase = () => run(async () => {
    await api("/api/account", { method: "DELETE" });
    clearLocalData();
    setConfirming(false);
    await deleteUser(auth.currentUser).catch((err) => console.warn("Sign-in record not removed:", err?.code));
    return { kind: "good", text: "Your data has been deleted." };
  });
  return confirming ? (
    <div className="row">
      <span className="muted">Delete everything we hold about you for good?</span>
      <button className="btn btn-danger" onClick={erase}>Delete</button>
      <button className="btn btn-secondary" onClick={() => setConfirming(false)}>Keep</button>
    </div>
  ) : (
    <div className="row">
      <button className="btn btn-secondary" onClick={download}>Download my data</button>
      <button className="btn btn-secondary" onClick={() => setConfirming(true)}>Delete my data</button>
    </div>
  );
}

/** During the trial, only invited people get past this. The server decides. */
export default function PilotGate({ children }) {
  const { data, error, reload } = useApi("/api/pilot/access");
  const [message, setMessage] = useState(null);

  if (data?.allowed) return <PilotContext.Provider value={data}>{children}</PilotContext.Provider>;
  if (!data && !error) return <Loading />;
  if (!data) {
    return (
      <div className="center-screen">
        <div style={{ maxWidth: 420 }}>
          <Notice kind="bad" title="VerboTech could not load">{error}</Notice>
          <button className="btn btn-primary" style={{ marginTop: 16 }} onClick={reload}>Try again</button>
        </div>
      </div>
    );
  }

  const user = auth.currentUser;
  const unverified = data.reason === "verify_email";
  const send = async () => {
    try {
      await sendEmailVerification(user);
      setMessage({ kind: "good", text: `Email sent to ${user.email}. Open the link in it, then come back here.` });
    } catch {
      setMessage({ kind: "bad", text: "The email could not be sent. Wait a few minutes and try again." });
    }
  };
  const again = async () => {
    setMessage(null);
    try {
      // The sign-in token still says "unverified" until it is renewed.
      await user.reload();
      await user.getIdToken(true);
    } catch (err) {
      console.warn("Could not renew the sign-in:", err?.code);
    }
    reload();
  };

  return (
    <main className="page narrow">
      <div className="panel stack">
        <div>
          <h1 style={{ fontSize: "1.6rem", marginBottom: 8 }}>
            {unverified ? "Verify your email" : data.reason === "revoked" ? "Your access has ended" : "You need an invitation"}
          </h1>
          <p>{data.message}</p>
          <p className="muted" style={{ marginTop: 8 }}>Signed in as {user?.email || "an account without an email address"}.</p>
        </div>
        {message && <Notice kind={message.kind} role="status">{message.text}</Notice>}
        <div className="row">
          {unverified && <button className="btn btn-primary" onClick={send}>Send verification email</button>}
          {data.reason !== "revoked" && <button className="btn btn-secondary" onClick={again}>{unverified ? "I have verified it" : "Check again"}</button>}
          <button className="btn btn-secondary" onClick={() => signOut(auth)}>{unverified ? "Sign out" : "Use another account"}</button>
        </div>
        {data.reason === "revoked" && <YourData say={setMessage} />}
      </div>
    </main>
  );
}
