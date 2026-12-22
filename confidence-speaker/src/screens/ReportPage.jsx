import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Printer, RotateCcw, Trash2 } from "lucide-react";

import AnswerReport from "../components/AnswerReport";
import { Loading, Notice } from "../components/ui";
import { api } from "../utils/apiClient";
import { categoryLabel, toAnswer } from "../utils/session";

/** A stored report, reopened on any device. */
export default function ReportPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [row, setRow] = useState(null);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    let active = true;
    api(`/api/reports/${encodeURIComponent(id)}`).then(
      (data) => active && setRow(data),
      (err) => active && setError(err.message)
    );
    return () => {
      active = false;
    };
  }, [id]);

  if (!row && !error) return <Loading />;
  if (!row) {
    return (
      <div className="page narrow stack">
        <Notice kind="bad">{error}</Notice>
        <Link className="link" to="/history">Back to history</Link>
      </div>
    );
  }

  const question = { text: row.title, category: row.category };
  const answer = toAnswer({ ...row.report, valid: true, session_id: row.id, transcript: row.transcript }, question);

  const remove = async () => {
    try {
      await api(`/api/reports/${row.id}`, { method: "DELETE" });
      navigate("/history", { replace: true });
    } catch (err) {
      setError(err.message);
      setConfirming(false);
    }
  };

  return (
    <div className="page narrow">
      <Link className="row muted no-print" to="/history" style={{ gap: 6, marginBottom: 18 }}><ArrowLeft size={15} /> History</Link>
      <h1 style={{ fontSize: "1.45rem", lineHeight: 1.35, marginBottom: 6 }}>{row.title}</h1>
      <p className="small" style={{ marginBottom: 22 }}>
        {categoryLabel(row.category)}, {new Date(row.time).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}, {row.duration} seconds
      </p>
      {error && <Notice kind="bad" style={{ marginBottom: 20 }}>{error}</Notice>}
      <AnswerReport answer={answer} />
      <div className="row no-print" style={{ marginTop: 24 }}>
        <button
          className="btn btn-primary"
          onClick={() => navigate("/practice", { state: { question: { id: row.question_id, text: row.title, category: row.category, difficulty: row.difficulty, duration: 90 } } })}
        >
          <RotateCcw size={16} /> Practise this again
        </button>
        <button className="btn btn-secondary" onClick={() => window.print()}><Printer size={16} /> Save as PDF</button>
        {confirming ? (
          <>
            <span className="muted">Delete this report and its score for good?</span>
            <button className="btn btn-danger" onClick={remove}>Delete</button>
            <button className="btn btn-secondary" onClick={() => setConfirming(false)}>Keep</button>
          </>
        ) : (
          <button className="btn btn-secondary" onClick={() => setConfirming(true)}><Trash2 size={16} /> Delete</button>
        )}
      </div>
    </div>
  );
}
