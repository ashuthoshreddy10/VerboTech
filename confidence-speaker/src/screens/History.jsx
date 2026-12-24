import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import ProgressNav from "../components/ProgressNav";
import SessionList from "../components/SessionList";
import { Loading, Notice } from "../components/ui";
import { getSessions } from "../utils/storage";

const average = (values) => values.reduce((a, b) => a + b, 0) / values.length;

export default function History() {
  const [sessions, setSessions] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    getSessions().then(
      (rows) => active && setSessions(rows),
      (err) => active && setError(err.message)
    );
    return () => {
      active = false;
    };
  }, []);

  if (error) return <div className="page narrow"><Notice kind="bad">{error} Reload to try again.</Notice></div>;
  if (!sessions) return <Loading />;

  if (sessions.length === 0) {
    return (
      <div className="center-screen">
        <div>
          <h1 style={{ fontSize: "1.6rem", marginBottom: 8 }}>No scored answers yet</h1>
          <p style={{ marginBottom: 20 }}>Answer one question and its report will be kept here.</p>
          <Link className="btn btn-primary" to="/practice">Practise a question</Link>
        </div>
      </div>
    );
  }

  // Averages only within the newest way of scoring: mixing two would be
  // like averaging marks from two different exams.
  const newest = Math.max(...sessions.map((s) => s.version));
  const scores = sessions.filter((s) => s.version === newest).map((s) => s.score);
  const stats = [
    ["Scored answers", sessions.length],
    ["Average score", Math.round(average(scores))],
    ["Best score", Math.round(Math.max(...scores))],
  ];

  return (
    <div className="page narrow">
      <ProgressNav />
      <div className="page-head"><h1>History</h1></div>
      <div className="grid-3" style={{ marginBottom: 20, gridTemplateColumns: "repeat(3, 1fr)" }}>
        {stats.map(([name, value]) => (
          <div className="panel" key={name} style={{ padding: 18 }}>
            <div className="stat">{value}</div>
            <div className="small">{name}</div>
          </div>
        ))}
      </div>
      <section className="panel"><SessionList sessions={[...sessions].reverse()} /></section>
    </div>
  );
}
