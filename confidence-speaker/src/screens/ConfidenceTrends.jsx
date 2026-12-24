import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { useNavigate } from "react-router-dom";
import { motion as Motion } from "framer-motion";
import { BarChart2, TrendingUp, TrendingDown } from "lucide-react";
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

import ProgressNav from "../components/ProgressNav";
import { Loading, Notice } from "../components/ui";
import { getSessions } from "../utils/storage";
import { cssColor, shownTheme, subscribeTheme } from "../utils/theme";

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

export default function ConfidenceTrends() {
  const [sessions, setSessions] = useState(null);
  const [error, setError] = useState("");
  const navigate = useNavigate();
  // Redraw when the theme changes: a canvas cannot use CSS variables.
  useSyncExternalStore(subscribeTheme, shownTheme);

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

  const scored = useMemo(() => sessions || [], [sessions]);

  const deltas = useMemo(
    () =>
      scored
        .map((s) => s.delta)
        .filter((d) => typeof d === "number" && Number.isFinite(d)),
    [scored]
  );

  const latestDelta = deltas.length ? deltas[deltas.length - 1] : null;
  const meanDelta = deltas.length
    ? deltas.reduce((a, b) => a + b, 0) / deltas.length
    : null;

  if (error) return <div className="page narrow"><Notice kind="bad">{error} Reload to try again.</Notice></div>;
  if (sessions === null) return <Loading />;

  if (scored.length === 0) {
    return (
      <div className="page">
      <div>
          <div className="panel" style={{ textAlign: "center", padding: "64px" }}>
            <BarChart2 size={48} color="var(--text-tertiary)" style={{ margin: "0 auto 16px" }} />
            <h2>Not enough sessions yet</h2>
            <p style={{ marginTop: "8px" }}>
              Complete a scored session and your trend will appear here.
            </p>
            <button className="btn btn-primary" style={{ marginTop: "24px" }} onClick={() => navigate("/practice")}>
              Practise a question
            </button>
          </div>
        </div>
      </div>
    );
  }

  const labels = scored.map((s) => new Date(s.time).toLocaleDateString());
  const axis = cssColor("--text-secondary");
  const grid = cssColor("--border-light");
  const newest = Math.max(...scored.map((s) => s.version));
  // Two ways of scoring are two lines, never one: the jump between them is
  // ours, not the speaker's. The older one continues, for comparison.
  const hasOld = scored.some((s) => s.version < newest);

  const scoreData = {
    labels,
    datasets: [
      {
        label: hasOld ? "Score (new scoring)" : "Score",
        data: scored.map((s) => (s.version === newest ? s.score : null)),
        borderColor: cssColor("--accent"),
        backgroundColor: cssColor("--accent-soft"),
        fill: true,
        tension: 0.3,
        pointRadius: 3,
      },
      ...(hasOld
        ? [{
            label: "Earlier scoring",
            data: scored.map((s) => s.legacy ?? (s.version < newest ? s.score : null)),
            borderColor: cssColor("--text-tertiary"),
            borderDash: [5, 5],
            tension: 0.3,
            pointRadius: 2,
          }]
        : []),
    ],
  };

  // Plotted on its own axis and against zero, because the question it answers
  // is directional - better or worse than your own baseline - not absolute.
  const deltaData = {
    labels,
    datasets: [
      {
        label: "vs your baseline",
        data: scored.map((s) => s.delta),
        borderColor: cssColor("--success"),
        backgroundColor: cssColor("--success-soft"),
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
      legend: { labels: { color: axis } },
    },
    scales: {
      x: { ticks: { color: axis }, grid: { color: grid } },
      y: { ticks: { color: axis }, grid: { color: grid } },
    },
  };

  const trendUp = (meanDelta ?? 0) >= 0;

  return (
    <div className="page">
      <ProgressNav />
      <div>
        <Motion.div
          initial={{ opacity: 0, y: -16 }}
          animate={{ opacity: 1, y: 0 }}
          style={{ marginBottom: "32px", display: "flex", justifyContent: "space-between", alignItems: "center", gap: "16px", flexWrap: "wrap" }}
        >
          <div>
            <h1 style={{ marginBottom: "6px" }}>Trends</h1>
            <p>How your scores move over time, and against your own baseline.</p>
          </div>
        </Motion.div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: "20px", marginBottom: "32px" }}>
          <div className="panel" style={{ padding: "24px" }}>
            <div style={{ color: "var(--text-secondary)", marginBottom: "12px" }}>Scored sessions</div>
            <div style={{ fontSize: "2.5rem", fontWeight: 700, lineHeight: 1 }}>{scored.length}</div>
          </div>

          {latestDelta !== null && (
            <div className="panel" style={{ padding: "24px" }}>
              <div style={{ color: "var(--text-secondary)", marginBottom: "12px" }}>Latest vs baseline</div>
              <div
                style={{
                  fontSize: "2.5rem",
                  fontWeight: 700,
                  lineHeight: 1,
                  color: latestDelta >= 0 ? "var(--success)" : "var(--danger)",
                }}
              >
                {latestDelta >= 0 ? "+" : ""}
                {latestDelta.toFixed(1)}
              </div>
            </div>
          )}

          {meanDelta !== null && (
            <div className="panel" style={{ padding: "24px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", color: "var(--text-secondary)", marginBottom: "12px" }}>
                {trendUp ? <TrendingUp size={18} /> : <TrendingDown size={18} />}
                <span>Average vs baseline</span>
              </div>
              <div
                style={{
                  fontSize: "2.5rem",
                  fontWeight: 700,
                  lineHeight: 1,
                  color: trendUp ? "var(--success)" : "var(--danger)",
                }}
              >
                {meanDelta >= 0 ? "+" : ""}
                {meanDelta.toFixed(1)}
              </div>
            </div>
          )}
        </div>

        <div className="panel" style={{ padding: "24px", marginBottom: "24px" }}>
          <h2 style={{ fontSize: "1.1rem", marginBottom: "16px", color: "var(--text-secondary)" }}>Score over time</h2>
          <div style={{ height: "300px" }}>
            <Line data={scoreData} options={baseOptions} role="img" aria-label={`Line chart of ${scored.length} scores`} />
          </div>
          {hasOld && (
            <p className="small" style={{ marginTop: 14 }}>
              Scoring changed: content now counts for more and delivery for less. The dashed line continues the earlier scoring, so you can still compare.
            </p>
          )}
        </div>

        {deltas.length > 0 && (
          <div className="panel" style={{ padding: "24px" }}>
            <h2 style={{ fontSize: "1.1rem", marginBottom: "16px", color: "var(--text-secondary)" }}>
              Movement against your baseline
            </h2>
            <div style={{ height: "260px" }}>
              <Line data={deltaData} options={baseOptions} role="img" aria-label="Line chart of the change against your baseline" />
            </div>
            <p style={{ marginTop: "14px", fontSize: "0.85rem", color: "var(--text-tertiary)" }}>
              Above zero means the session beat the baseline set on your first
              recorded run; below means it fell short of it. The baseline starts
              again when scoring changes.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
