import { useState } from "react";
import { Link } from "react-router-dom";
import { Trash2 } from "lucide-react";

import ClaimLink from "../components/ClaimLink";
import ProgressNav from "../components/ProgressNav";
import { Loading, Notice } from "../components/ui";
import { api } from "../utils/apiClient";
import { RELATIONS } from "../utils/claims";
import { useApi } from "../utils/useApi";

/** Everything remembered about what somebody said, and how it fits together. */
export default function Claims() {
  const { data, error, setData } = useApi("/api/claims");
  const [problem, setProblem] = useState("");
  if (error) return <div className="page narrow stack"><ProgressNav /><Notice kind="bad">{error}</Notice></div>;
  if (!data) return <Loading />;

  const open = data.links.filter((l) => l.status === "open");
  const settled = data.links.filter((l) => l.status !== "open");
  const subjects = {};
  for (const c of data.claims) (subjects[c.subject.toLowerCase()] ||= []).push(c);

  const forget = async (id) => {
    setProblem("");
    try {
      await api(`/api/claims/${id}`, { method: "DELETE" });
      setData({
        ...data,
        claims: data.claims.filter((c) => c.id !== id),
        links: data.links.filter((l) => l.earlier.id !== id && l.later.id !== id),
      });
    } catch (err) {
      setProblem(err.message);
    }
  };

  return (
    <div className="page narrow">
      <ProgressNav />
      <div className="page-head">
        <div>
          <h1>What you have said</h1>
          <p>Facts from your answers, so you can tell the same story every time. Transcription can mishear, so a difference is a question and not a fault.</p>
        </div>
      </div>
      <div className="stack">
        {problem && <Notice kind="bad">{problem}</Notice>}
        {!data.remembering && <Notice>Remembering is switched off. You can switch it on in <Link className="link" to="/account">Account</Link>.</Notice>}
        {open.map((link) => (
          <section className="panel" key={link.id}>
            <ClaimLink link={link} onChange={(next) => setData({ ...data, links: data.links.map((l) => (l.id === next.id ? next : l)) })} />
          </section>
        ))}
        {data.claims.length === 0 && data.remembering && (
          <section className="panel"><h2>Nothing yet</h2><p>Talk about your own work or studies in an answer, open its report, and the facts will be collected here.</p></section>
        )}
        {Object.entries(subjects).map(([subject, claims]) => (
          <section className="panel" key={subject}>
            <h2>{claims[0].subject[0].toUpperCase() + claims[0].subject.slice(1)}</h2>
            <ul className="list">
              {claims.map((c) => (
                <li key={c.id} className="row" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <span style={{ textDecoration: c.status === "superseded" ? "line-through" : "none" }}>&ldquo;{c.quote}&rdquo;</span>
                    <div className="small">
                      {c.kind}, <Link className="link" to={`/report/${c.session_id}`}>{new Date(c.time).toLocaleDateString([], { dateStyle: "medium" })}</Link>
                      {c.status === "superseded" && ", no longer current"}{c.clarification && `. You added: ${c.clarification}`}
                    </div>
                  </div>
                  <button type="button" className="chip" aria-label={`Forget: ${c.quote}`} onClick={() => forget(c.id)}><Trash2 size={14} /></button>
                </li>
              ))}
            </ul>
          </section>
        ))}
        {settled.length > 0 && (
          <section className="panel">
            <h2>Compared before</h2>
            <ul className="list">
              {settled.map((l) => (
                <li key={l.id} className="finding tone-none"><b>{l.status === "clarified" ? "Explained" : (RELATIONS[l.relation] || RELATIONS.ambiguous)[0]}: {l.later.subject}</b><span>{l.clarification || l.difference}</span></li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
