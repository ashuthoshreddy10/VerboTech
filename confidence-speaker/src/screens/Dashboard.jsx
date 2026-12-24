import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, Dumbbell, FileText, Mic } from "lucide-react";

import SessionList from "../components/SessionList";
import { ReminderToggle } from "../components/ReminderToggle";
import { StreakBadge } from "../components/StreakBadge";
import { Loading, Notice, SkillMeters } from "../components/ui";
import { api, fetchDailyChallenge } from "../utils/apiClient";
import { getSessions } from "../utils/storage";

/** What to do next, and whether practice is working. */
export default function Dashboard() {
  const navigate = useNavigate();
  const [data, setData] = useState(null);

  useEffect(() => {
    let active = true;
    Promise.allSettled([api("/api/insights"), getSessions(), fetchDailyChallenge()]).then((results) => {
      if (!active) return;
      const [insights, sessions, daily] = results.map((r) => (r.status === "fulfilled" ? r.value : null));
      setData({ insights, sessions, daily, failed: results.some((r) => r.status === "rejected") });
    });
    return () => {
      active = false;
    };
  }, []);

  if (!data) return <Loading />;

  const { insights, sessions, daily, failed } = data;
  const focus = insights?.focus;
  const today = daily?.question;
  const drill = (question) => navigate("/practice", { state: { question } });
  const isNew = sessions?.length === 0;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>{isNew ? "Start with one question" : "Your practice"}</h1>
          <p>{isNew ? "It takes about two minutes, and there is nothing to prepare." : "Pick up where you left off."}</p>
        </div>
      </div>

      <div className="stack">
        {failed && <Notice kind="warn">Some of this page could not be loaded. Reload to try again.</Notice>}

        <div className="grid-3">
          <Link className="choice" to="/interview/new">
            <FileText size={22} color="var(--accent)" aria-hidden="true" />
            <span className="title">Interview for a specific job</span>
            <span className="muted">Paste the job post and your resume. Get questions about your own experience.</span>
          </Link>
          <Link className="choice" to="/practice">
            <Mic size={22} color="var(--accent)" aria-hidden="true" />
            <span className="title">Practise one question</span>
            <span className="muted">Choose from the library and answer in 60 to 120 seconds.</span>
          </Link>
          <Link className="choice" to="/train">
            <Dumbbell size={22} color="var(--accent)" aria-hidden="true" />
            <span className="title">Train one hard thing</span>
            <span className="muted">Surprises, harder questions, silence, new situations, or your own language to English.</span>
          </Link>
        </div>

        {focus ? (
          <section className="panel">
            <h2>Work on: {focus.label.toLowerCase()}</h2>
            <p>{focus.tip}</p>
            {focus.question && (
              <div className="row between" style={{ marginTop: 16 }}>
                <span style={{ flex: 1, minWidth: 220 }}>&ldquo;{focus.question.text}&rdquo;</span>
                <button className="btn btn-primary" onClick={() => drill(focus.question)}>Practise it <ArrowRight size={16} /></button>
              </div>
            )}
          </section>
        ) : (
          today && (
            <section className="panel">
              <h2>Today&rsquo;s question</h2>
              <div className="row between">
                <span style={{ flex: 1, minWidth: 220 }}>&ldquo;{today.text}&rdquo;</span>
                <button className="btn btn-primary" onClick={() => drill(today)}>Answer it <ArrowRight size={16} /></button>
              </div>
            </section>
          )
        )}

        {insights?.skills?.length > 0 && (
          <section className="panel">
            <h2>Your skills</h2>
            <SkillMeters skills={insights.skills} />
            <p className="small" style={{ marginTop: 16 }}>
              Average of your last five scored answers.{" "}
              {insights.skills.some((s) => s.change !== null) ? "The change compares recent answers with earlier ones." : "Changes appear after four answers."}
            </p>
          </section>
        )}

        <div className="grid-2">
          {daily?.streak && <StreakBadge streak={daily.streak} />}
          {!isNew && <ReminderToggle streak={daily?.streak} />}
        </div>

        {sessions?.length > 0 && (
          <section className="panel">
            <div className="row between">
              <h2>Recent answers</h2>
              <Link className="link" to="/history">See all</Link>
            </div>
            <SessionList sessions={sessions.slice(-4).reverse()} />
          </section>
        )}
      </div>
    </div>
  );
}
