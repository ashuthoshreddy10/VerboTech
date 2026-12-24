import { useEffect } from "react";
import { Link } from "react-router-dom";
import { Mic, Video } from "lucide-react";
import { useApi } from "../utils/useApi";
import { SwitchRow } from "./ui";

const MODES = [
  ["voice", Mic, "Voice only", "Scores what you say and how you say it."],
  ["video", Video, "Voice and camera", "Also shows eye contact and expression, which are not scored. Pictures stay on your device."],
];

const PERSONAS = [
  ["neutral", "Neutral"], ["supportive", "Warm"], ["skeptical", "Sceptical"], ["terse", "Terse"],
  ["technical", "Deeply technical"], ["unpredictable", "Unpredictable"],
];

/** Settings shared by library practice and tailored interviews. */
export default function ModePicker({ mode, onMode, conversational, onConversational, persona, onPersona }) {
  // If this cannot be loaded the server still drops camera data.
  const cameraOff = useApi("/api/preferences").data?.allow_visual === false;
  useEffect(() => {
    if (cameraOff && mode === "video") onMode("voice");
  }, [cameraOff, mode, onMode]);

  return (
    <div className="stack" style={{ gap: 12 }}>
      <div className="grid-2" style={{ gap: 12 }} role="group" aria-label="How to record">
        {MODES.map(([value, Icon, title, text]) => (
          <button type="button" key={value} className="choice" aria-pressed={mode === value} disabled={cameraOff && value === "video"} onClick={() => onMode(value)}>
            <span className="row title" style={{ gap: 9 }}><Icon size={18} aria-hidden="true" /> {title}</span>
            <span className="muted">{cameraOff && value === "video" ? "Camera analysis is switched off in your account." : text}</span>
          </button>
        ))}
      </div>
      <SwitchRow checked={conversational} onChange={onConversational} title="Ask me follow-up questions">
        After each answer, the interviewer asks about the biggest gap in it, or something that differs from an earlier interview.
      </SwitchRow>
      {conversational && (
        <div className="field">
          <span className="label">Interviewer</span>
          <div className="chips" role="group" aria-label="Interviewer">
            {PERSONAS.map(([id, text]) => <button key={id} type="button" className="chip" aria-pressed={persona === id} onClick={() => onPersona(id)}>{text}</button>)}
          </div>
        </div>
      )}
      {cameraOff && <Link className="link small" to="/account">Change camera settings</Link>}
    </div>
  );
}
