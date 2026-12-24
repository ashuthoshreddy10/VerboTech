import { useState } from "react";
import { KINDS, layout, relations } from "../utils/graph";

/** The argument in one answer, and what is missing from it. */
export default function ReasoningMap({ graph }) {
  const [picked, setPicked] = useState(null);
  const { nodes, height } = layout(graph.nodes, graph.edges);
  const at = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const node = picked && at[picked];
  const incomplete = new Set([...graph.unsupported, ...graph.gaps.map((g) => g.node)]);

  return (
    <div className="stack">
      <div className="map-scroll" tabIndex={0} role="group" aria-label="Reasoning map">
        <div className="map" style={{ height }}>
          <svg viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" aria-hidden="true">
            {graph.edges.map((e) => {
              const a = at[e.source], b = at[e.target];
              const forward = a.x < b.x;
              const x1 = forward ? a.x + a.width : a.x + a.width / 2, x2 = forward ? b.x : b.x + b.width / 2;
              const y1 = forward ? a.y + a.height / 2 : a.y < b.y ? a.y + a.height : a.y;
              const y2 = forward ? b.y + b.height / 2 : a.y < b.y ? b.y : b.y + b.height;
              const lit = picked === e.source || picked === e.target;
              return (
                <path
                  key={`${e.source}-${e.target}`}
                  d={forward ? `M${x1} ${y1} C${(x1 + x2) / 2} ${y1} ${(x1 + x2) / 2} ${y2} ${x2} ${y2}` : `M${x1} ${y1} L${x2} ${y2}`}
                  fill="none" vectorEffect="non-scaling-stroke"
                  stroke={lit ? "var(--accent)" : "var(--border-strong)"} strokeWidth={lit ? 2.5 : 1.5}
                  strokeDasharray={e.type === "contrasts" || e.type === "assumes" ? "5 4" : undefined}
                />
              );
            })}
          </svg>
          {nodes.map((n) => (
            <button
              key={n.id} type="button" className={`map-node ${incomplete.has(n.id) ? "missing" : ""}`} aria-pressed={picked === n.id}
              onClick={() => setPicked(picked === n.id ? null : n.id)}
              style={{ left: `${n.x}%`, width: `${n.width}%`, top: n.y, height: n.height, "--kind": `var(--node-${KINDS[n.type][1]})` }}
            >
              <span className="kind">{KINDS[n.type][0]}</span>
              <span className="label">{n.label}</span>
            </button>
          ))}
        </div>
      </div>
      {node ? (
        <div className="said" aria-live="polite">
          &ldquo;{node.quote}&rdquo;
          <cite>
            {relations(node.id, graph.nodes, graph.edges).join("; ") || "Not linked to anything else you said."}
            {graph.unsupported.includes(node.id) && " You gave no reason or evidence for this."}
          </cite>
        </div>
      ) : (
        <p className="small">Select a box to see your words. A dashed border means something is missing there.</p>
      )}
      {graph.gaps.length > 0 && (
        <div>
          <h3 style={{ fontSize: "1rem", letterSpacing: 0, marginBottom: 12 }}>What a listener would still ask</h3>
          <ul className="list">
            {graph.gaps.map((g) => (
              <li key={g.question} className={`finding tone-${g.kind === "invalid" ? "poor" : "fair"}`}>
                <b>{g.question}</b>
                <span>{g.kind === "invalid" ? "This may not follow. " : ""}{g.missing}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
