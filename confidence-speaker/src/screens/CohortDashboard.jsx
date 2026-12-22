import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Check, Copy, Download } from "lucide-react";

import { Change, Loading, Notice, SkillMeters } from "../components/ui";
import { api } from "../utils/apiClient";
import { downloadFile, toCsv } from "../utils/csv";
import { tone } from "../utils/session";

const STATUS = {
  not_started: ["Not started", "poor"],
  inactive: ["Gone quiet", "fair"],
  active: ["Active", "good"],
};

/** A coordinator's view: progress, never the answers themselves. */
export default function CohortDashboard() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("all");
  const [copied, setCopied] = useState(false);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    let active = true;
    api(`/api/cohorts/${encodeURIComponent(id)}/dashboard`).then(
      (body) => active && setData(body),
      (err) => active && setError(err.message)
    );
    return () => {
      active = false;
    };
  }, [id]);

  const members = useMemo(
    () => (data?.members || []).filter((m) => filter === "all" || m.status === filter),
    [data, filter]
  );

  if (!data) {
    return error ? <div className="page narrow stack"><Notice kind="bad">{error}</Notice><Link className="link" to="/cohorts">Back to groups</Link></div> : <Loading />;
  }

  const { summary } = data;
  const count = (status) => data.members.filter((m) => m.status === status).length;
  const lastSeen = (m) => (m.last_active ? new Date(m.last_active).toLocaleDateString([], { dateStyle: "medium" }) : "Never");

  const copy = async () => {
    const link = `${window.location.origin}/cohorts?code=${data.join_code}`;
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError(`The link could not be copied. Share this instead: ${link}`);
    }
  };

  const exportCsv = () =>
    downloadFile(
      `${data.name.replace(/[^\w-]+/g, "-")}.csv`,
      // The byte-order mark makes Excel read non-English names correctly.
      "\ufeff" +
        toCsv([
          ["Name", "Status", "Answers", "Last practised", "Score", "Change", "Weakest skill"],
          ...data.members.map((m) => [m.name, STATUS[m.status][0], m.sessions, m.last_active?.slice(0, 10) || "", m.score ?? "", m.change ?? "", m.focus || ""]),
        ]),
      "text/csv;charset=utf-8"
    );

  const remove = async () => {
    try {
      await api(`/api/cohorts/${data.id}`, { method: "DELETE" });
      navigate("/cohorts", { replace: true });
    } catch (err) {
      setError(err.message);
      setConfirming(false);
    }
  };

  return (
    <div className="page">
      <Link className="row muted" to="/cohorts" style={{ gap: 6, marginBottom: 18 }}><ArrowLeft size={15} /> Groups</Link>
      <div className="page-head">
        <div>
          <h1>{data.name}</h1>
          <p>Join code <span className="code">{data.join_code}</span></p>
        </div>
        <div className="row">
          <button className="btn btn-secondary" onClick={copy}>{copied ? <Check size={16} /> : <Copy size={16} />} {copied ? "Copied" : "Copy invite link"}</button>
          <button className="btn btn-secondary" onClick={exportCsv} disabled={!data.members.length}><Download size={16} /> Export CSV</button>
        </div>
      </div>

      <div className="stack">
        {error && <Notice kind="bad">{error}</Notice>}
        {data.members.length === 0 ? (
          <Notice title="Nobody has joined yet">Share the invite link or the code. Members appear here as soon as they join.</Notice>
        ) : (
          <>
            <div className="grid-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))" }}>
              {[
                ["Members", summary.members],
                ["Practised in the last week", summary.active],
                ["Not started", summary.not_started],
                ["Average score", summary.average_score === null ? "None yet" : Math.round(summary.average_score)],
              ].map(([label, value]) => (
                <div className="panel" key={label} style={{ padding: 18 }}><div className="stat">{value}</div><div className="small">{label}</div></div>
              ))}
            </div>

            {data.skills.length > 0 && (
              <section className="panel">
                <h2>Where the group needs help</h2>
                <SkillMeters skills={data.skills} />
              </section>
            )}

            <section className="panel">
              <div className="row between" style={{ marginBottom: 14 }}>
                <h2>Members</h2>
                <div className="chips" role="group" aria-label="Filter members">
                  <button className="chip" aria-pressed={filter === "all"} onClick={() => setFilter("all")}>All</button>
                  {Object.entries(STATUS).map(([key, [label]]) => (
                    <button key={key} className="chip" aria-pressed={filter === key} onClick={() => setFilter(key)}>{label} ({count(key)})</button>
                  ))}
                </div>
              </div>
              {members.length ? (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr><th>Name</th><th>Status</th><th className="num">Answers</th><th>Last practised</th><th className="num">Score</th><th className="num">Change</th><th>Weakest skill</th></tr>
                    </thead>
                    <tbody>
                      {members.map((m, i) => (
                        <tr key={i}>
                          <td><b>{m.name}</b></td>
                          <td className={`tone-${STATUS[m.status][1]}`}>{STATUS[m.status][0]}</td>
                          <td className="num">{m.sessions}</td>
                          <td>{lastSeen(m)}</td>
                          <td className={`num tone-${tone(m.score)}`}>{m.score === null ? "None" : Math.round(m.score)}</td>
                          <td className="num"><Change value={m.change} /></td>
                          <td>{m.focus || ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p>No members match this filter.</p>
              )}
              <p className="small" style={{ marginTop: 14 }}>
                Score is the average of a member&rsquo;s last three answers since joining. Only answers scored by our server count.
              </p>
            </section>
          </>
        )}

        <div className="row">
          {confirming ? (
            <>
              <span className="muted">Delete this group? Members keep their own practice.</span>
              <button className="btn btn-danger" onClick={remove}>Delete group</button>
              <button className="btn btn-secondary" onClick={() => setConfirming(false)}>Keep</button>
            </>
          ) : (
            <button className="btn btn-secondary" onClick={() => setConfirming(true)}>Delete group</button>
          )}
        </div>
      </div>
    </div>
  );
}
