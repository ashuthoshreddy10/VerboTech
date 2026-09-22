import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { motion as Motion } from "framer-motion";
import { ArrowLeft, BarChart2, TrendingUp, TrendingDown } from "lucide-react";
import {
  CategoryScale,
  Chart as ChartJS,
  Filler,
  Legend,
  LinearScale,
  LineElement,
  PointElement,
  Title,
  Tooltip,
} from "chart.js";
import { Line } from "react-chartjs-2";

import { getSessions } from "../utils/storage";

// Chart.js v4 ships nothing registered by default: a <Line> rendered without
// this throws "category is not a registered scale".
ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Filler,
  Title,
  Tooltip,
  Legend
);

const AXIS_COLOR = "rgba(148, 163, 184, 0.7)";
const GRID_COLOR = "rgba(148, 163, 184, 0.12)";

export default function ConfidenceTrends() {
  const [sessions, setSessions] = useState(null);
  const navigate = useNavigate();

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const data = await getSessions();
      if (!cancelled) setSessions(data || []);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Sessions the backend rejected for lack of speech carry no score, and
  // plotting them as zero would invent a crash that never happened.
  const scored = useMemo(
    () =>
      (sessions || []).filter(
        (s) => s.valid !== false && typeof (s.avgConfidence ?? s.confidence) === "number"
      ),
    [sessions]
  );

  const deltas = useMemo(
    () =>
      scored
        .map((s) => s.deltaConfidenceVsCasual)
        .filter((d) => typeof d === "number" && Number.isFinite(d)),
    [scored]
  );

  const latestDelta = deltas.length ? deltas[deltas.length - 1] : null;
  const meanDelta = deltas.length
    ? deltas.reduce((a, b) => a + b, 0) / deltas.length
    : null;

  if (sessions === null) {
    return (
      <div className="app-page" style={{ background: "var(--bg-dark)", minHeight: "100vh", padding: "40px 24px" }}>
        <div className="container" style={{ maxWidth: "960px", margin: "0 auto" }}>
          <p style={{ color: "var(--text-secondary)" }}>Loading your sessions…</p>
        </div>
      </div>
    );
  }

  if (scored.length === 0) {
    return (
      <div className="app-page" style={{ background: "var(--bg-dark)", minHeight: "100vh", padding: "40px 24px" }}>
        <div className="container" style={{ maxWidth: "960px", margin: "0 auto" }}>
          <div className="card" style={{ textAlign: "center", padding: "64px" }}>
            <BarChart2 size={48} color="var(--text-tertiary)" style={{ margin: "0 auto 16px" }} />
            <h2>Not enough sessions yet</h2>
            <p style={{ marginTop: "8px" }}>
              Complete a scored session and your trend will appear here.
            </p>
            <button className="btn btn-primary" style={{ marginTop: "24px" }} onClick={() => navigate("/")}>
              Start Session
            </button>
          </div>
        </div>
      </div>
    );
  }

  const labels = scored.map((s) => new Date(s.time).toLocaleDateString());

  const scoreData = {
    labels,
    datasets: [
      {
        label: "Communication score",
        data: scored.map((s) => s.avgConfidence ?? s.confidence ?? 0),
        borderColor: "#6366f1",
        backgroundColor: "rgba(99, 102, 241, 0.18)",
        fill: true,
        tension: 0.3,
        pointRadius: 3,
      },
    ],
  };

  // Plotted on its own axis and against zero, because the question it answers
  // is directional - better or worse than your own baseline - not absolute.
  const deltaData = {
    labels,
    datasets: [
      {
        label: "vs your baseline",
        data: scored.map((s) =>
          typeof s.deltaConfidenceVsCasual === "number" ? s.deltaConfidenceVsCasual : null
        ),
        borderColor: "#22c55e",
        backgroundColor: "rgba(34, 197, 94, 0.15)",
        fill: true,
        tension: 0.3,
        pointRadius: 3,
        spanGaps: true,
      },
    ],
  };

  const baseOptions = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { labels: { color: AXIS_COLOR } },
    },
    scales: {
      x: { ticks: { color: AXIS_COLOR }, grid: { color: GRID_COLOR } },
      y: { ticks: { color: AXIS_COLOR }, grid: { color: GRID_COLOR } },
    },
  };

  const trendUp = (meanDelta ?? 0) >= 0;

  return (
    <div className="app-page" style={{ background: "var(--bg-dark)", minHeight: "100vh", padding: "40px 24px" }}>
      <div className="container" style={{ maxWidth: "960px", margin: "0 auto" }}>
        <Motion.div
          initial={{ opacity: 0, y: -16 }}
          animate={{ opacity: 1, y: 0 }}
          style={{ marginBottom: "32px", display: "flex", justifyContent: "space-between", alignItems: "center", gap: "16px", flexWrap: "wrap" }}
        >
          <div>
            <h1 style={{ fontSize: "2.5rem", marginBottom: "8px" }}>Confidence Trends</h1>
            <p>How your score moves against your own baseline over time.</p>
          </div>
          <div style={{ display: "flex", gap: "12px" }}>
            <button className="btn btn-secondary" onClick={() => navigate("/history")}>
              <ArrowLeft size={16} /> History
            </button>
          </div>
        </Motion.div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: "20px", marginBottom: "32px" }}>
          <div className="card" style={{ padding: "24px" }}>
            <div style={{ color: "var(--text-secondary)", marginBottom: "12px" }}>Scored sessions</div>
            <div style={{ fontSize: "2.5rem", fontWeight: 700, lineHeight: 1 }}>{scored.length}</div>
          </div>

          {latestDelta !== null && (
            <div className="card" style={{ padding: "24px" }}>
              <div style={{ color: "var(--text-secondary)", marginBottom: "12px" }}>Latest vs baseline</div>
              <div
                style={{
                  fontSize: "2.5rem",
                  fontWeight: 700,
                  lineHeight: 1,
                  color: latestDelta >= 0 ? "var(--success, #22c55e)" : "var(--danger, #ef4444)",
                }}
              >
                {latestDelta >= 0 ? "+" : ""}
                {latestDelta.toFixed(1)}
              </div>
            </div>
          )}

          {meanDelta !== null && (
            <div className="card" style={{ padding: "24px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", color: "var(--text-secondary)", marginBottom: "12px" }}>
                {trendUp ? <TrendingUp size={18} /> : <TrendingDown size={18} />}
                <span>Average vs baseline</span>
              </div>
              <div
                style={{
                  fontSize: "2.5rem",
                  fontWeight: 700,
                  lineHeight: 1,
                  color: trendUp ? "var(--success, #22c55e)" : "var(--danger, #ef4444)",
                }}
              >
                {meanDelta >= 0 ? "+" : ""}
                {meanDelta.toFixed(1)}
              </div>
            </div>
          )}
        </div>

        <div className="card" style={{ padding: "24px", marginBottom: "24px" }}>
          <h2 style={{ fontSize: "1.1rem", marginBottom: "16px", color: "var(--text-secondary)" }}>Score over time</h2>
          <div style={{ height: "300px" }}>
            <Line data={scoreData} options={baseOptions} />
          </div>
        </div>

        {deltas.length > 0 && (
          <div className="card" style={{ padding: "24px" }}>
            <h2 style={{ fontSize: "1.1rem", marginBottom: "16px", color: "var(--text-secondary)" }}>
              Movement against your baseline
            </h2>
            <div style={{ height: "260px" }}>
              <Line data={deltaData} options={baseOptions} />
            </div>
            <p style={{ marginTop: "14px", fontSize: "0.85rem", color: "var(--text-tertiary)" }}>
              Above zero means the session beat the baseline set on your first
              recorded run; below means it fell short of it.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
