import { AlertTriangle, CheckCircle2, Info, Loader2, OctagonAlert } from "lucide-react";
import { SKILL_LABELS, tone } from "../utils/session";

export function Loading({ children = "Loading…" }) {
  return (
    <div className="center-screen" role="status">
      <div>
        <Loader2 size={30} className="spin" color="var(--accent)" />
        <p style={{ marginTop: 14 }}>{children}</p>
      </div>
    </div>
  );
}

const ICONS = { info: Info, warn: AlertTriangle, bad: OctagonAlert, good: CheckCircle2 };

export function Notice({ kind = "info", title, children, ...rest }) {
  const Icon = ICONS[kind];
  return (
    <div className={`notice ${kind}`} role={kind === "bad" ? "alert" : undefined} {...rest}>
      <Icon size={18} aria-hidden="true" />
      <div>
        {title && <strong>{title}</strong>}
        {children}
      </div>
    </div>
  );
}

/** An on/off setting where the whole row is the button. */
export function SwitchRow({ checked, onChange, title, children }) {
  return (
    <button type="button" role="switch" aria-checked={checked} className="switch-row" onClick={() => onChange(!checked)}>
      <span className="text">
        <span style={{ fontWeight: 600 }}>{title}</span>
        <span className="muted" style={{ display: "block", marginTop: 3, lineHeight: 1.5 }}>{children}</span>
      </span>
      <span className="switch" aria-hidden="true" />
    </button>
  );
}

export function Change({ value, suffix = "" }) {
  // "0.0" says nothing, and the first session is its own baseline.
  if (typeof value !== "number" || Math.abs(value) < 0.05) return null;
  return (
    <span className={value > 0 ? "tone-good" : "tone-poor"} style={{ fontSize: "0.88rem", fontWeight: 600 }}>
      {value > 0 ? "+" : ""}
      {value.toFixed(1)}
      {suffix}
    </span>
  );
}

/** Rows of `{skill, label, score, change}`. */
export function SkillMeters({ skills }) {
  return (
    <div className="skills">
      {skills.map(({ skill, label, score, change }) => (
        <div className="skill" key={skill}>
          <div className="top">
            <span>{label || SKILL_LABELS[skill] || skill}</span>
            <span className="row" style={{ gap: 8 }}>
              <Change value={change} />
              <b className={`tone-${tone(score)}`}>{Math.round(score)}</b>
            </span>
          </div>
          <div className={`meter tone-${tone(score)}`}>
            <i style={{ width: `${Math.max(2, Math.min(100, score))}%` }} />
          </div>
        </div>
      ))}
    </div>
  );
}
