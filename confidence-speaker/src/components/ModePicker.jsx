import { Mic, Video } from "lucide-react";
import { SwitchRow } from "./ui";

const MODES = [
  ["voice", Mic, "Voice only", "Scores what you say and how you say it."],
  ["video", Video, "Voice and camera", "Adds eye contact and expression. Pictures stay on your device."],
];

/** Settings shared by library practice and tailored interviews. */
export default function ModePicker({ mode, onMode, conversational, onConversational }) {
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div className="grid-2" style={{ gap: 12 }} role="group" aria-label="How to record">
        {MODES.map(([value, Icon, title, text]) => (
          <button type="button" key={value} className="choice" aria-pressed={mode === value} onClick={() => onMode(value)}>
            <span className="row title" style={{ gap: 9 }}><Icon size={18} aria-hidden="true" /> {title}</span>
            <span className="muted">{text}</span>
          </button>
        ))}
      </div>
      <SwitchRow checked={conversational} onChange={onConversational} title="Ask me follow-up questions">
        After each answer, the interviewer digs into something you actually said.
      </SwitchRow>
    </div>
  );
}
