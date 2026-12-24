import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { PublicFooter, PublicNav } from "../components/PublicPage";
import { SkillMeters } from "../components/ui";

const SAMPLE = [
  { skill: "relevance", score: 91 },
  { skill: "structure", score: 78 },
  { skill: "specificity", score: 64 },
  { skill: "impact", score: 38 },
];

export default function Landing() {
  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <PublicNav />
      <main id="main">
        <section className="hero">
          <div>
            <h1>Practise the interview you are about to have</h1>
            <p className="lead">
              Add the job post and your resume. VerboTech asks about your own experience, finds the gap in your reasoning and asks about that,
              then shows you what to change.
            </p>
            <Link className="btn btn-primary" to="/app" style={{ padding: "16px 26px", fontSize: "1.02rem" }}>
              Start practising <ArrowRight size={18} />
            </Link>
          </div>
          <div className="sample" role="group" aria-label="Sample report">
            <p className="small" style={{ marginBottom: 10 }}>Sample report</p>
            <p style={{ color: "var(--text-primary)", marginBottom: 20 }}>&ldquo;Tell me about a time a project went wrong.&rdquo;</p>
            <SkillMeters skills={SAMPLE} />
            <p style={{ marginTop: 20, color: "var(--text-primary)" }}>
              You explained the delay clearly, then stopped. Finish with what changed: how much time the fix saved, and what you do
              differently now.
            </p>
          </div>
        </section>

        <section className="band">
          <div>
            <h2>From job post to better answers in one sitting</h2>
            <p className="lead">No scheduling and no interviewer to find.</p>
            <ol className="steps">
              <li><h3>Tell it the job</h3><p>Role, company, job post and resume. Only the role is required.</p></li>
              <li><h3>Answer out loud</h3><p>Questions are read to you. Turn on follow-ups and it digs into what you just said.</p></li>
              <li><h3>Fix one thing</h3><p>See your weakest skill, a stronger version of your own answer, and the next question to practise.</p></li>
            </ol>
          </div>
        </section>

        <section className="band">
          <div>
            <h2>Practise the parts that go wrong</h2>
            <p className="lead">Most people can answer a question they prepared for. These are for the others.</p>
            <div className="grid-3" style={{ gap: 28 }}>
              <div><h3>Being challenged</h3><p>Get interrupted, doubted or asked for a detail you forgot, then see how well you got back to your point.</p></div>
              <div><h3>Questions that keep getting harder</h3><p>Explain it, justify it, compare it, adapt it, defend it. The next question depends on your last answer.</p></div>
              <div><h3>Thinking in another language</h3><p>Answer in Telugu, Hindi, Tamil, Kannada or seven others, then in English, and see which ideas got lost.</p></div>
            </div>
          </div>
        </section>

        <section className="band">
          <div>
            <h2>Feedback you can check</h2>
            <p className="lead">A score is only useful if you know where it came from.</p>
            <div className="grid-3" style={{ gap: 28 }}>
              <div><h3>Off-topic answers score low</h3><p>A confident answer to a different question does not pass. If we could not check relevance, the report says so.</p></div>
              <div><h3>No invented results</h3><p>Rewritten answers never add a number you did not say. Where a fact is missing, you get a gap to fill.</p></div>
              <div><h3>Your story stays straight</h3><p>If two answers tell the same project differently, you see both quotes and can explain. No accusations.</p></div>
              <div><h3>Your recording is not kept</h3><p>Audio is scored and discarded. Camera pictures never leave your device. Delete any report, or everything.</p></div>
            </div>
          </div>
        </section>

        <section className="band">
          <div>
            <h2>For placement cells and training teams</h2>
            <p className="lead">
              Share one code with your batch. See who has not started, who has gone quiet, and which skills need a workshop, then export it to a
              spreadsheet. Students&rsquo; answers stay private to them.
            </p>
            <Link className="btn btn-secondary" to="/cohorts">Set up a group</Link>
          </div>
        </section>
      </main>
      <PublicFooter />
    </>
  );
}
