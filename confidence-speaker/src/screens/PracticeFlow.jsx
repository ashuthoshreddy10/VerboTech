import { useCallback, useState } from "react";
import { useNavigate } from "react-router-dom";

import Situation from "./Situation";
import InterviewSetup from "./InterviewSetup";
import Speaking from "./Speaking";
import FollowUpInterlude from "./FollowUpInterlude";
import Feedback from "./Feedback";
import { nextPlanned, nextStep } from "../utils/interview";
import { describeFailure } from "../utils/session";
import { Notice } from "../components/ui";

/**
 * Set up, answer each question, read the report.
 *
 * `plan` is `{ title, interviewId, questions, mode, conversational }`; a
 * library question is simply a plan with one question in it.
 */
export default function PracticeFlow({ setup }) {
  const navigate = useNavigate();
  const [plan, setPlan] = useState(null);
  const [rounds, setRounds] = useState([]);
  const [step, setStep] = useState(null);
  // An answer that could not be scored, waiting for "try again" or "move on".
  const [unscored, setUnscored] = useState(null);
  const [attempt, setAttempt] = useState(0);

  const begin = useCallback((newPlan) => {
    setPlan(newPlan);
    setRounds([]);
    setUnscored(null);
    setAttempt((n) => n + 1);
    setStep(nextPlanned([], newPlan.questions));
  }, []);

  const advance = useCallback(
    (answer) => {
      const all = [...rounds, answer];
      setRounds(all);
      setUnscored(null);
      setAttempt((n) => n + 1);
      setStep(nextStep(all, plan));
    },
    [rounds, plan]
  );

  const handleFinish = useCallback(
    (answer) => (answer.valid ? advance(answer) : setUnscored(answer)),
    [advance]
  );

  const askFollowUp = useCallback(
    ({ question: text, reason }) => {
      const parent = rounds[rounds.length - 1];
      setStep({
        kind: "question",
        question: {
          text,
          category: parent.category,
          duration: 90,
          isFollowUp: true,
          heading: reason === "memory" ? "About something you said before" : undefined,
        },
      });
    },
    [rounds]
  );

  const skipFollowUp = useCallback(
    () => setStep(nextPlanned(rounds, plan.questions)),
    [rounds, plan]
  );

  if (!plan) {
    return setup === "tailored" ? <InterviewSetup onStart={begin} /> : <Situation onStart={begin} />;
  }

  if (unscored) {
    const failure = describeFailure(unscored.status);
    return (
      <div className="page narrow">
        <div className="panel stack">
          <Notice kind="warn" title={failure.title}>{failure.detail}</Notice>
          <p>&ldquo;{unscored.question}&rdquo;</p>
          <div className="row">
            <button
              className="btn btn-primary"
              onClick={() => {
                setUnscored(null);
                setAttempt((n) => n + 1);
              }}
            >
              Answer it again
            </button>
            {plan.questions.length > 1 || rounds.length > 0 ? (
              <button className="btn btn-secondary" onClick={() => advance(unscored)}>Skip this question</button>
            ) : (
              <button className="btn btn-secondary" onClick={() => setPlan(null)}>Choose another question</button>
            )}
          </div>
        </div>
      </div>
    );
  }

  if (step.kind === "follow-up") {
    return (
      <FollowUpInterlude round={rounds[rounds.length - 1]} persona={plan.persona} onQuestion={askFollowUp} onSkip={skipFollowUp} />
    );
  }

  if (step.kind === "done") {
    return (
      <Feedback
        rounds={rounds}
        title={plan.title}
        onAgain={() => begin(plan)}
        onNew={() => {
          setPlan(null);
          // A finished drill must not be preselected again.
          navigate(".", { replace: true, state: null });
        }}
      />
    );
  }

  return (
    <Speaking
      // A new key gives every take a clean timer, socket and finish guard.
      key={attempt + (step.question.isFollowUp ? "-follow-up" : "")}
      question={step.question}
      mode={plan.mode}
      interviewId={plan.interviewId}
      position={rounds.filter((r) => !r.isFollowUp).length + (step.question.isFollowUp ? 0 : 1)}
      total={plan.questions.length}
      onFinish={handleFinish}
      onQuit={() => (rounds.length ? setStep({ kind: "done" }) : setPlan(null))}
    />
  );
}
