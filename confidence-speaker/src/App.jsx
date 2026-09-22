import { Routes, Route } from "react-router-dom";

import Landing from "./screens/Landing";
import Situation from "./screens/Situation";
import Speaking from "./screens/Speaking";
import FollowUpInterlude from "./screens/FollowUpInterlude";
import Feedback from "./screens/Feedback";
import History from "./screens/History";
import ConfidenceTrends from "./screens/ConfidenceTrends";
import Login from "./screens/Login";

import AuthGate from "./utils/AuthGate";
import { buildInterviewResult, shouldAskFollowUp } from "./utils/interview";
import { useCallback, useState } from "react";
import { useNavigate } from "react-router-dom";

function HomeFlow() {
  const [screen, setScreen] = useState("landing");
  const [result, setResult] = useState(null);
  const [situation, setSituation] = useState(null);
  // Every answer given in the current interview. A single-question session
  // ends with one entry; conversational mode adds the follow-up round.
  const [rounds, setRounds] = useState([]);
  const navigate = useNavigate();

  const startOver = useCallback(() => {
    setRounds([]);
    setResult(null);
    setScreen("situation");
  }, []);

  const endInterview = useCallback((allRounds) => {
    setResult(buildInterviewResult(allRounds));
    setScreen("feedback");
  }, []);

  const handleRoundFinished = useCallback(
    (data) => {
      const allRounds = [...rounds, data];
      setRounds(allRounds);
      if (shouldAskFollowUp(allRounds, situation?.conversational)) {
        setScreen("interlude");
      } else {
        endInterview(allRounds);
      }
    },
    [rounds, situation, endInterview]
  );

  const handleFollowUpQuestion = useCallback((question) => {
    // The follow-up inherits the scenario's settings and replaces only the
    // prompt, so the next round records under the same mode and duration.
    setSituation((current) => ({
      ...current,
      text: question,
      isFollowUp: true,
    }));
    setScreen("speaking");
  }, []);

  const skipFollowUp = useCallback(() => endInterview(rounds), [endInterview, rounds]);

  if (screen === "landing") {
    return (
      <Landing
        onStart={() => startOver()}
        onViewHistory={() => navigate("/history")}
      />
    );
  }

  if (screen === "situation") {
    return (
      <Situation
        onCountdownComplete={(selected) => {
          setSituation(selected);
          setRounds([]);
          setScreen("speaking");
        }}
      />
    );
  }

  if (screen === "speaking") {
    return (
      <Speaking
        // Remounts for the follow-up round, so the timer, the capture
        // pipeline and the finalize guard all start clean.
        key={`round-${rounds.length}`}
        situation={situation}
        roundNumber={rounds.length + 1}
        onFinish={handleRoundFinished}
      />
    );
  }

  if (screen === "interlude") {
    return (
      <FollowUpInterlude
        round={rounds[rounds.length - 1]}
        situation={situation}
        onQuestion={handleFollowUpQuestion}
        onSkip={skipFollowUp}
      />
    );
  }

  if (screen === "feedback") {
    return (
      <Feedback
        result={result}
        situation={situation}
        onRetry={startOver}
        onViewHistory={() => navigate("/history")}
      />
    );
  }

  return null;
}

function App() {
  return (
    <Routes>
      {/* 🔐 LOGIN PAGE */}
      <Route path="/login" element={<Login />} />

      {/* 🔒 PROTECTED APP */}
      <Route
        path="/"
        element={
          <AuthGate>
            <HomeFlow />
          </AuthGate>
        }
      />

      <Route
        path="/history"
        element={
          <AuthGate>
            <History />
          </AuthGate>
        }
      />

      <Route
        path="/trends"
        element={
          <AuthGate>
            <ConfidenceTrends />
          </AuthGate>
        }
      />
    </Routes>
  );
}

export default App;
