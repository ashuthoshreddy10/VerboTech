import { useEffect, useMemo, useState } from "react";
import { motion as Motion, AnimatePresence } from "framer-motion";
import { Mic, Video, Clock, ChevronRight, Flame, Loader2, Sparkles, MessagesSquare } from "lucide-react";

import { QUESTIONS as FALLBACK_QUESTIONS } from "../data/questions";
import { fetchDailyChallenge, fetchQuestions } from "../utils/apiClient";
import { StreakBadge } from "../components/StreakBadge";
import { ReminderToggle } from "../components/ReminderToggle";

const CATEGORY_LABELS = {
  casual: "Warm-up",
  personal: "About you",
  behavioral: "Behavioural",
  self_evaluation: "Self-assessment",
  weakness: "Weaknesses",
  situational: "Situational",
  leadership: "Leadership",
  pitch: "Pitch",
  closing: "Closing",
  growth: "Growth",
};

const label = (category) => CATEGORY_LABELS[category] || category;

function Situation({ onCountdownComplete }) {
  const [questions, setQuestions] = useState(null);
  const [daily, setDaily] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [selected, setSelected] = useState(null);
  const [activeCategory, setActiveCategory] = useState("all");
  const [mode, setMode] = useState("video");
  const [conversational, setConversational] = useState(false);
  const [countdown, setCountdown] = useState(null);

  /* ------------------------------------------------------------ load library */

  useEffect(() => {
    let cancelled = false;

    (async () => {
      // The daily challenge is the hook, so it is fetched alongside the
      // library and neither failing should block the other.
      const [libraryResult, dailyResult] = await Promise.allSettled([
        fetchQuestions(),
        fetchDailyChallenge(),
      ]);
      if (cancelled) return;

      if (libraryResult.status === "fulfilled" && libraryResult.value.length) {
        setQuestions(libraryResult.value);
      } else {
        // Degrade to the bundled set rather than showing an empty screen.
        console.warn("Question library unavailable; using bundled fallback", libraryResult.reason);
        setQuestions(FALLBACK_QUESTIONS);
        setLoadError("Showing offline practice set - the library could not be reached.");
      }

      if (dailyResult.status === "fulfilled") {
        setDaily(dailyResult.value);
      } else {
        console.warn("Daily challenge unavailable", dailyResult.reason);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, []);

  // Derived rather than synchronised into state: until the user picks
  // something, the selection *is* today's challenge (falling back to the first
  // prompt). An effect that setState'd this would just cascade a second render.
  const effectiveSelected = useMemo(() => {
    if (selected) return selected;
    if (!questions?.length) return null;
    const dailyId = daily?.question?.id;
    const match = dailyId ? questions.find((q) => q.id === dailyId) : null;
    return match || daily?.question || questions[0];
  }, [selected, questions, daily]);

  /* ------------------------------------------------------------- countdown */

  useEffect(() => {
    if (countdown === null) return;
    if (countdown === 0) {
      onCountdownComplete({ ...effectiveSelected, mode, conversational });
      return;
    }
    const timer = setTimeout(() => setCountdown((c) => c - 1), 1000);
    return () => clearTimeout(timer);
  }, [countdown, effectiveSelected, mode, conversational, onCountdownComplete]);

  /* ------------------------------------------------------------- filtering */

  const categories = useMemo(() => {
    if (!questions) return [];
    const counts = new Map();
    for (const q of questions) counts.set(q.category, (counts.get(q.category) || 0) + 1);
    return [...counts.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [questions]);

  const visible = useMemo(() => {
    if (!questions) return [];
    return activeCategory === "all"
      ? questions
      : questions.filter((q) => q.category === activeCategory);
  }, [questions, activeCategory]);

  const dailyQuestion = daily?.question;
  const dailyIsSelected = Boolean(dailyQuestion && effectiveSelected?.id === dailyQuestion.id);

  const containerVariants = {
    hidden: { opacity: 0 },
    visible: { opacity: 1, transition: { staggerChildren: 0.03, delayChildren: 0.05 } },
  };
  const itemVariants = {
    hidden: { opacity: 0, y: 12 },
    visible: { opacity: 1, y: 0, transition: { duration: 0.3, ease: "easeOut" } },
  };

  if (!questions) {
    return (
      <div className="situation-page" style={{ textAlign: "center", paddingTop: "80px" }}>
        <Motion.div
          animate={{ rotate: 360 }}
          transition={{ repeat: Infinity, duration: 1, ease: "linear" }}
          style={{ display: "inline-block" }}
        >
          <Loader2 size={36} color="var(--accent, #6366f1)" />
        </Motion.div>
        <p style={{ marginTop: "16px", color: "var(--text-secondary)" }}>
          Loading your practice library…
        </p>
      </div>
    );
  }

  return (
    <div className="situation-page">
      <Motion.div
        className="situation-header"
        initial={{ opacity: 0, y: -16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
      >
        <h1>Select Scenario</h1>
        <p>
          {questions.length} prompts across {categories.length} categories.
        </p>
      </Motion.div>

      {daily?.streak && (
        <Motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.05 }}
          style={{ maxWidth: "680px", margin: "0 auto 24px" }}
        >
          <StreakBadge streak={daily.streak} />
          <div style={{ marginTop: "12px" }}>
            <ReminderToggle streak={daily.streak} />
          </div>
        </Motion.div>
      )}

      {/* Today's challenge - the reason to come back tomorrow. */}
      {dailyQuestion && (
        <Motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.1 }}
          onClick={() => setSelected(dailyQuestion)}
          className={`scenario-card ${dailyIsSelected ? "active" : ""}`}
          style={{
            maxWidth: "680px",
            margin: "0 auto 28px",
            cursor: "pointer",
            border: dailyIsSelected
              ? "2px solid var(--warning, #f59e0b)"
              : "1px solid rgba(245,158,11,0.45)",
            background: "rgba(245, 158, 11, 0.07)",
          }}
        >
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              fontSize: "0.72rem",
              fontWeight: 700,
              letterSpacing: "0.06em",
              textTransform: "uppercase",
              color: "var(--warning, #f59e0b)",
              marginBottom: "8px",
            }}
          >
            <Sparkles size={13} />
            Today&rsquo;s challenge
            {daily.streak?.practiced_today && (
              <span style={{ color: "var(--success, #22c55e)", marginLeft: "6px" }}>· done</span>
            )}
          </div>
          <h3 style={{ marginBottom: "6px" }}>{dailyQuestion.text}</h3>
          <div className="scenario-meta">
            <span>
              <Clock size={14} /> {dailyQuestion.duration}s capture
            </span>
            <span style={{ textTransform: "capitalize" }}>
              {label(dailyQuestion.category)} · {dailyQuestion.difficulty}
            </span>
            {dailyIsSelected && <ChevronRight size={16} color="var(--text-primary)" />}
          </div>
        </Motion.div>
      )}

      {loadError && (
        <p
          style={{
            maxWidth: "680px",
            margin: "0 auto 18px",
            fontSize: "0.85rem",
            color: "var(--warning, #f59e0b)",
            textAlign: "center",
          }}
        >
          {loadError}
        </p>
      )}

      {/* Category filter - 68 prompts is too many to scroll blind. */}
      {categories.length > 1 && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: "8px",
            justifyContent: "center",
            maxWidth: "760px",
            margin: "0 auto 22px",
          }}
        >
          {[["all", questions.length], ...categories].map(([cat, count]) => {
            const active = activeCategory === cat;
            return (
              <button
                key={cat}
                onClick={() => setActiveCategory(cat)}
                style={{
                  padding: "6px 14px",
                  borderRadius: "99px",
                  fontSize: "0.82rem",
                  fontWeight: 600,
                  cursor: "pointer",
                  border: active
                    ? "1px solid var(--accent, #6366f1)"
                    : "1px solid var(--border-light, #27272a)",
                  background: active ? "rgba(99,102,241,0.15)" : "transparent",
                  color: active ? "var(--accent, #6366f1)" : "var(--text-secondary)",
                }}
              >
                {cat === "all" ? "All" : label(cat)} ({count})
              </button>
            );
          })}
        </div>
      )}

      <Motion.div
        className="scenario-grid"
        variants={containerVariants}
        initial="hidden"
        animate="visible"
        key={activeCategory}
      >
        {visible.map((q) => (
          <Motion.div
            key={q.id}
            variants={itemVariants}
            className={`scenario-card ${effectiveSelected?.id === q.id ? "active" : ""}`}
            onClick={() => setSelected(q)}
            whileHover={{ y: -3 }}
            whileTap={{ scale: 0.98 }}
          >
            <div className="scenario-icon">
              {dailyQuestion?.id === q.id ? <Flame size={20} /> : <Mic size={20} />}
            </div>
            <h3>{q.text}</h3>
            <div className="scenario-meta">
              <span>
                <Clock size={14} /> {q.duration}s
              </span>
              <span style={{ textTransform: "capitalize" }}>{q.difficulty}</span>
              {effectiveSelected?.id === q.id && <ChevronRight size={16} color="var(--text-primary)" />}
            </div>
          </Motion.div>
        ))}
      </Motion.div>

      {/* Mode selection */}
      <Motion.div
        initial={{ opacity: 0, y: 15 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 0.2 }}
        style={{ margin: "32px auto 0", maxWidth: "680px" }}
      >
        <span
          style={{
            display: "block",
            fontSize: "0.85rem",
            color: "var(--text-secondary)",
            marginBottom: "12px",
            textTransform: "uppercase",
            letterSpacing: "0.05em",
            textAlign: "center",
          }}
        >
          Select Practice Modality
        </span>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "16px" }}>
          <div
            className={`scenario-card ${mode === "video" ? "active" : ""}`}
            onClick={() => setMode("video")}
            style={{
              padding: "18px",
              cursor: "pointer",
              display: "flex",
              flexDirection: "column",
              gap: "8px",
              border:
                mode === "video"
                  ? "2px solid var(--accent, #6366f1)"
                  : "1px solid var(--border-light, #27272a)",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: "8px",
                color: "var(--text-primary)",
                fontWeight: 600,
              }}
            >
              <Video
                size={18}
                color={mode === "video" ? "var(--accent, #6366f1)" : "var(--text-secondary)"}
              />
              <span>Video Interview</span>
            </div>
            <p style={{ margin: 0, fontSize: "0.85rem", color: "var(--text-secondary)" }}>
              Camera + Voice — Practice with facial and communication analysis.
            </p>
          </div>

          <div
            className={`scenario-card ${mode === "voice" ? "active" : ""}`}
            onClick={() => setMode("voice")}
            style={{
              padding: "18px",
              cursor: "pointer",
              display: "flex",
              flexDirection: "column",
              gap: "8px",
              border:
                mode === "voice"
                  ? "2px solid var(--accent, #6366f1)"
                  : "1px solid var(--border-light, #27272a)",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: "8px",
                color: "var(--text-primary)",
                fontWeight: 600,
              }}
            >
              <Mic
                size={18}
                color={mode === "voice" ? "var(--accent, #6366f1)" : "var(--text-secondary)"}
              />
              <span>Record Your Voice</span>
            </div>
            <p style={{ margin: 0, fontSize: "0.85rem", color: "var(--text-secondary)" }}>
              Voice-Only — Practice your spoken response without using the camera.
            </p>
          </div>
        </div>

        {/* A real interviewer probes what you just said. Opt-in, because it
            makes the session longer and costs an extra model call. */}
        <div
          className={`scenario-card ${conversational ? "active" : ""}`}
          onClick={() => setConversational((on) => !on)}
          role="switch"
          aria-checked={conversational}
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              setConversational((on) => !on);
            }
          }}
          style={{
            marginTop: "16px",
            padding: "18px",
            cursor: "pointer",
            display: "flex",
            alignItems: "center",
            gap: "14px",
            border: conversational
              ? "2px solid var(--accent, #6366f1)"
              : "1px solid var(--border-light, #27272a)",
          }}
        >
          <MessagesSquare
            size={20}
            color={conversational ? "var(--accent, #6366f1)" : "var(--text-secondary)"}
            style={{ flexShrink: 0 }}
          />
          <div style={{ flex: 1 }}>
            <div style={{ color: "var(--text-primary)", fontWeight: 600 }}>
              Conversational interview
            </div>
            <p style={{ margin: "4px 0 0", fontSize: "0.85rem", color: "var(--text-secondary)" }}>
              After your answer, the interviewer asks one follow-up based on what
              you actually said — the part a fixed question list never rehearses.
            </p>
          </div>
          <div
            aria-hidden="true"
            style={{
              width: "44px",
              height: "26px",
              borderRadius: "99px",
              flexShrink: 0,
              background: conversational
                ? "var(--accent, #6366f1)"
                : "var(--border-light, #3f3f46)",
              position: "relative",
              transition: "background 150ms ease",
            }}
          >
            <div
              style={{
                position: "absolute",
                top: "3px",
                left: conversational ? "21px" : "3px",
                width: "20px",
                height: "20px",
                borderRadius: "50%",
                background: "#fff",
                transition: "left 150ms ease",
              }}
            />
          </div>
        </div>
      </Motion.div>

      <Motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 0.25 }}
        style={{ marginTop: "40px", textAlign: "center" }}
      >
        {countdown === null ? (
          <button
            className="btn btn-primary"
            onClick={() => setCountdown(3)}
            disabled={!effectiveSelected}
            style={{ padding: "16px 48px", fontSize: "1.1rem" }}
          >
            Initialize {mode === "voice" ? "Voice Session" : "Environment"}
          </button>
        ) : (
          <div style={{ height: "56px" }} />
        )}
      </Motion.div>

      <AnimatePresence>
        {countdown !== null && (
          <Motion.div
            className="countdown-overlay"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
          >
            <Motion.div
              key={countdown}
              initial={{ scale: 0.5, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              exit={{ scale: 1.5, opacity: 0 }}
              transition={{ duration: 0.5 }}
              className="countdown-number"
            >
              {countdown > 0 ? countdown : "Go"}
            </Motion.div>
            {countdown > 0 && (
              <Motion.div
                className="countdown-text"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{ delay: 0.2 }}
              >
                Calibrating microphone array…
              </Motion.div>
            )}
          </Motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export default Situation;
