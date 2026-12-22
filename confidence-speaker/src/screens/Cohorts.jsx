import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { UsersRound } from "lucide-react";

import { Loading, Notice } from "../components/ui";
import { api } from "../utils/apiClient";
import { auth } from "../utils/firebase";

/** Join a group as a student, or run one as a coordinator. */
export default function Cohorts() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState(params.get("code") || "");
  const [displayName, setDisplayName] = useState(auth.currentUser?.displayName || "");
  const [name, setName] = useState("");
  const [leaving, setLeaving] = useState(null);

  const load = useCallback(
    () => api("/api/cohorts").then(setData, (err) => setError(err.message)),
    []
  );
  useEffect(() => {
    load();
  }, [load]);

  const run = async (action) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const join = (event) => {
    event.preventDefault();
    run(async () => {
      await api("/api/cohorts/join", { method: "POST", body: { code: code.trim(), display_name: displayName.trim() } });
      setCode("");
      await load();
    });
  };
  const create = (event) => {
    event.preventDefault();
    run(async () => {
      const made = await api("/api/cohorts", { method: "POST", body: { name: name.trim() } });
      navigate(`/cohorts/${made.id}`);
    });
  };
  const leave = (id) =>
    run(async () => {
      await api(`/api/cohorts/${id}/membership`, { method: "DELETE" });
      setLeaving(null);
      await load();
    });

  if (!data && !error) return <Loading />;

  return (
    <div className="page narrow">
      <div className="page-head">
        <div>
          <h1>Groups</h1>
          <p>For classes, placement cells and training batches.</p>
        </div>
      </div>

      <div className="stack">
        {error && <Notice kind="bad">{error}</Notice>}

        {data?.joined.length > 0 && (
          <section className="panel">
            <h2>Groups you are in</h2>
            {data.joined.map((c) => (
              <div className="session-row" key={c.id}>
                <div className="t"><b>{c.name}</b><div className="small">You appear as {c.display_name}</div></div>
                {leaving === c.id ? (
                  <>
                    <button className="btn btn-danger" disabled={busy} onClick={() => leave(c.id)}>Leave group</button>
                    <button className="btn btn-secondary" onClick={() => setLeaving(null)}>Stay</button>
                  </>
                ) : (
                  <button className="btn btn-secondary" onClick={() => setLeaving(c.id)}>Leave</button>
                )}
              </div>
            ))}
          </section>
        )}

        <form className="panel stack" onSubmit={join}>
          <h2>Join with a code</h2>
          <div className="grid-2">
            <div className="field">
              <label htmlFor="code">Code from your coordinator</label>
              <input id="code" className="input" required minLength={4} maxLength={20} autoCapitalize="characters" value={code} onChange={(e) => setCode(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="display">Your name, as they know it</label>
              <input id="display" className="input" required minLength={2} maxLength={80} value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
            </div>
          </div>
          <Notice title="What your coordinator will see">
            Your name, how many answers you have practised since joining, when you last practised, your scores and your skill averages.
            They cannot see your transcripts, questions, coaching or recordings. Leave at any time to stop sharing.
          </Notice>
          <div><button className="btn btn-primary" disabled={busy}>Join group</button></div>
        </form>

        {data?.owned.length > 0 && (
          <section className="panel">
            <h2>Groups you run</h2>
            {data.owned.map((c) => (
              <div className="session-row" key={c.id}>
                <UsersRound size={20} color="var(--accent)" aria-hidden="true" />
                <div className="t"><Link to={`/cohorts/${c.id}`}>{c.name}</Link><div className="small">{c.members} {c.members === 1 ? "member" : "members"}</div></div>
                <span className="code" style={{ fontSize: "1rem" }}>{c.join_code}</span>
              </div>
            ))}
          </section>
        )}

        <form className="panel stack" onSubmit={create}>
          <div>
            <h2 style={{ marginBottom: 6 }}>Run a group</h2>
            <p className="muted">See who has started, who has gone quiet, and which skills the group needs help with.</p>
          </div>
          <div className="field">
            <label htmlFor="group-name">Group name</label>
            <input id="group-name" className="input" required minLength={2} maxLength={120} placeholder="CSE final year, 2027" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div><button className="btn btn-secondary" disabled={busy}>Create group</button></div>
        </form>
      </div>
    </div>
  );
}
