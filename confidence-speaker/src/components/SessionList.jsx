import { Link } from "react-router-dom";
import { categoryLabel, tone } from "../utils/session";
import { Change } from "./ui";

/** Newest first. */
export default function SessionList({ sessions }) {
  return sessions.map((s) => (
    <div className="session-row" key={s.id}>
      <div className="t">
        {s.hasReport ? <Link to={`/report/${s.id}`}>{s.title}</Link> : <b>{s.title}</b>}
        <div className="small" style={{ marginTop: 4 }}>
          {categoryLabel(s.category)}, {new Date(s.time).toLocaleDateString([], { dateStyle: "medium" })}
          {!s.hasReport && ", score only"}
        </div>
      </div>
      <Change value={s.delta} />
      <span className={`stat tone-${tone(s.score)}`} style={{ fontSize: "1.4rem", width: 44, textAlign: "right" }}>{Math.round(s.score)}</span>
    </div>
  ));
}
