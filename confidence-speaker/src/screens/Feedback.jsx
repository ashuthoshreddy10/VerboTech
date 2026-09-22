import { useState, useEffect, useRef } from "react";
import { motion as Motion } from "framer-motion";
import { saveSession } from "../utils/storage";
import { RotateCcw, BookOpen, Activity, AlertCircle, Mic, ThumbsUp, ThumbsDown, Send, CheckCircle2, Loader2, Info, TrendingUp, TrendingDown, MessagesSquare, Gauge } from "lucide-react";
import { auth } from "../utils/firebase";
import { authorizedFetch } from "../utils/apiClient";
import { StreakResult } from "../components/StreakBadge";
import { SessionReplay } from "../components/SessionReplay";

async function getAIFeedback({ finalConfidence, transcript, questionPrompt, mode }) {
  try {
    const res = await authorizedFetch("/api/ai-feedback", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        questionPrompt: questionPrompt || "General Speaking",
        finalConfidence: finalConfidence ?? 50.0,
        transcript: transcript || "",
        mode: mode || "video"
      }),
    });

    if (!res.ok) return null;
    const data = await res.json();
    return data?.feedback ?? null;
  } catch {
    return null;
  }
}

function Feedback({ result, situation, onRetry, onViewHistory }) {
  const [aiFeedback, setAiFeedback] = useState(null);
  const [loading, setLoading] = useState(true);
  const [feedbackSubmitted, setFeedbackSubmitted] = useState(false);
  const [rating, setRating] = useState(null); // 'good' or 'bad'
  const [userCorrection, setUserCorrection] = useState("");
  const [isSubmittingFeedback, setIsSubmittingFeedback] = useState(false);

  const mode = result?.mode || situation?.mode || "video";
  const isVoiceMode = mode === "voice";

  // The backend chooses between the remote NIM endpoint and the local Whisper
  // fallback at run time, so the card is labelled with whatever actually ran.
  const ASR_ENGINE_LABELS = {
    nvidia_nim: "NVIDIA NIM",
    local_whisper: "Local Whisper",
    none: "ASR disabled",
  };
  const asrEngineLabel =
    ASR_ENGINE_LABELS[result?.transcriptProvider] || "Speech Recognition";

  const isSessionValid = result?.valid !== false && result?.communication_score !== null && result?.avgConfidence !== null;
  const displayScore = isSessionValid ? Math.round(result.communication_score ?? result.avgConfidence) : null;

  const isConversation = Boolean(result?.isConversation && result?.rounds?.length > 1);

  // Quantified strengths and focus areas measured from the session itself,
  // as distinct from the LLM critique. Derived deterministically on the
  // server, so it costs nothing and is always present on a scored session.
  const profile = result?.expressionProfile || null;
  const focusAreas = profile?.focus_areas || [];
  const strengths = profile?.strengths || [];

  // How this session compares to the user's own established baseline.
  const delta = result?.deltaConfidenceVsCasual;
  const hasDelta = typeof delta === "number" && Number.isFinite(delta);
  const improved = hasDelta && delta >= 0;

  // Guards against paying for the critique twice: StrictMode double-invokes
  // effects, and a flag that only gates the setState still fires - and pays
  // for - two billed requests.
  const critiqueRequestRef = useRef(null);

  useEffect(() => {
    if (!result) return undefined;

    // The scorer now returns the critique from the same call that judged
    // relevance, so in the normal path there is nothing left to fetch.
    if (result.critique) {
      setAiFeedback(result.critique);
      setLoading(false);
      return undefined;
    }

    // Fallback only: sessions scored before the merge, or ones where the
    // assessment could not be made. The promise is cached and every run
    // subscribes, rather than a boolean guard plus an `isMounted` flag -
    // that combination deadlocks under StrictMode, because the second run is
    // blocked by the guard while the first run's handler has been disabled.
    if (!critiqueRequestRef.current) {
      critiqueRequestRef.current = getAIFeedback({
        finalConfidence: displayScore ?? 0,
        transcript: result.transcript,
        questionPrompt: situation?.text || "General Speaking",
        mode: mode,
      });
    }

    let active = true;
    critiqueRequestRef.current.then((feedback) => {
      if (!active) return;
      setAiFeedback(feedback || "Unable to acquire AI critique at this time.");
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [result, situation, displayScore, mode]);

  const handleSaveAndRetry = () => {
    saveSession({ ...result, mode, selfConfidence: rating === 'good' ? 8 : 4 });
    onRetry();
  };

  const handleSaveAndExit = () => {
    saveSession({ ...result, mode, selfConfidence: rating === 'good' ? 8 : 4 });
    onViewHistory();
  };

  const handleSubmitDataFlywheel = async () => {
    if (!rating) return;
    setIsSubmittingFeedback(true);
    try {
      await authorizedFetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          // null, not 0: a session that failed to persist has no id, and
          // 0 would point at a row that does not exist.
          session_id: result.id ?? null,
          user_id: auth.currentUser?.uid || "guest",
          perceived_score: rating === 'good' ? (displayScore || 70) : 40,
          ai_score: displayScore || 0,
          user_correction: userCorrection
        })
      });
      setFeedbackSubmitted(true);
    } catch (err) {
      console.error("Flywheel ingestion failed:", err);
    } finally {
      setIsSubmittingFeedback(false);
    }
  };

  const containerVariants = {
    hidden: { opacity: 0 },
    visible: {
      opacity: 1,
      transition: { staggerChildren: 0.1, delayChildren: 0.1 }
    }
  };

  const itemVariants = {
    hidden: { opacity: 0, y: 15 },
    visible: { opacity: 1, y: 0, transition: { duration: 0.6, ease: [0.16, 1, 0.3, 1] } }
  };

  if (!result) {
    return (
      <div className="feedback-page">
        <div className="card" style={{ textAlign: "center", padding: "48px" }}>
          <AlertCircle size={48} color="var(--danger)" style={{ margin: "0 auto 16px" }} />
          <h2>Telemetry Yielded No Data</h2>
          <p style={{ marginTop: "12px", marginBottom: "24px" }}>The acoustic engine failed to compile a session report.</p>
          <button className="btn btn-primary" onClick={onRetry}>Initialize New Session</button>
        </div>
      </div>
    );
  }

  return (
    <div className="feedback-page">
      <Motion.div
        className="report-container"
        variants={containerVariants}
        initial="hidden"
        animate="visible"
      >
        <Motion.div variants={itemVariants} className="report-header">
          <div>
            <div style={{ display: "inline-flex", alignItems: "center", gap: "6px", background: "rgba(99, 102, 241, 0.1)", border: "1px solid var(--accent, #6366f1)", padding: "4px 12px", borderRadius: "99px", marginBottom: "12px", fontSize: "0.85rem", color: "var(--accent, #6366f1)", fontWeight: 600 }}>
              <Mic size={14} />
              <span>{isVoiceMode ? "Voice Interview Analysis" : "Video Interview Analysis"}</span>
            </div>
            <div className="score-hero">
              <span className="label">
                {isConversation ? "Interview Score" : "Communication Score"}
              </span>
              <div className="value">
                {isSessionValid ? (
                  <>{displayScore}<span>/100</span></>
                ) : (
                  <span style={{ fontSize: "1.8rem", color: "var(--danger)" }}>Insufficient Speech</span>
                )}
              </div>
              {isConversation && isSessionValid && (
                <span style={{ fontSize: "0.85rem", color: "var(--text-tertiary)" }}>
                  Average across {result.rounds.length} answers
                </span>
              )}
            </div>

            {/* Whether today beat your own baseline is the number that tells
                you if practice is working, so it sits with the score rather
                than buried in the telemetry list below. */}
            {hasDelta && isSessionValid && (
              <Motion.div
                initial={{ opacity: 0, x: -8 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: 0.3 }}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "8px",
                  marginTop: "14px",
                  padding: "8px 16px",
                  borderRadius: "99px",
                  fontWeight: 600,
                  background: improved ? "rgba(34, 197, 94, 0.12)" : "rgba(239, 68, 68, 0.12)",
                  border: `1px solid ${improved ? "var(--success, #22c55e)" : "var(--danger, #ef4444)"}`,
                  color: improved ? "var(--success, #22c55e)" : "var(--danger, #ef4444)",
                }}
              >
                {improved ? <TrendingUp size={17} /> : <TrendingDown size={17} />}
                <span>
                  {improved ? "+" : ""}{delta.toFixed(1)} vs your baseline
                </span>
              </Motion.div>
            )}
          </div>

          <div className="actions-row">
            <button className="btn btn-secondary" onClick={handleSaveAndRetry}>
              <RotateCcw size={16} /> Re-calibrate
            </button>
            <button className="btn btn-primary" onClick={handleSaveAndExit}>
              <BookOpen size={16} /> Save & Exit
            </button>
          </div>
        </Motion.div>

        {/* The habit payoff, immediately after the score. */}
        {result?.streak && (
          <Motion.div variants={itemVariants}>
            <StreakResult streak={result.streak} />
          </Motion.div>
        )}

        {/* A capped score is confusing without the reason: the user delivered
            well and still scored low, because they answered a different
            question. Say so explicitly rather than showing a bare number. */}
        {isSessionValid && result?.scoreCappedBy && (
          <Motion.div
            variants={itemVariants}
            style={{
              background: "rgba(245, 166, 35, 0.1)",
              border: "1px solid var(--warning, #f5a623)",
              borderRadius: "12px",
              padding: "16px 20px",
              marginBottom: "24px",
              display: "flex",
              alignItems: "center",
              gap: "16px",
            }}
          >
            <Info size={24} color="var(--warning, #f5a623)" />
            <div>
              <h4 style={{ margin: 0, color: "var(--warning, #f5a623)" }}>
                {result.scoreCappedBy === "off_topic"
                  ? "This answered a different question"
                  : "This only partly answered the question"}
              </h4>
              <p style={{ margin: "4px 0 0", fontSize: "0.9rem", color: "var(--text-secondary)" }}>
                {result.scoreCappedBy === "off_topic"
                  ? "Your delivery was assessed, but the content did not address the prompt, so the score is capped. Answer the question directly to score above this."
                  : "Your answer stayed general rather than addressing the prompt directly. Being specific about your own experience will raise the score."}
                {result?.metrics?.relevance?.relevance_score != null && (
                  <> Relevance: {Math.round(result.metrics.relevance.relevance_score)}/100.</>
                )}
              </p>
            </div>
          </Motion.div>
        )}

        {!isSessionValid && (
          <Motion.div variants={itemVariants} style={{ background: "rgba(239, 68, 68, 0.1)", border: "1px solid var(--danger)", borderRadius: "12px", padding: "16px 20px", marginBottom: "24px", display: "flex", alignItems: "center", gap: "16px" }}>
             <Info size={24} color="var(--danger)" />
             <div>
               <h4 style={{ margin: 0, color: "var(--danger)" }}>No Audible Speech Detected</h4>
               <p style={{ margin: "4px 0 0", fontSize: "0.9rem", color: "var(--text-secondary)" }}>
                 Voice Activity Detection (VAD) found insufficient speech evidence during this session. Non-speech activities (silence, breathing, background noise, or mouth movements) do not generate confidence scores. Please verify your microphone and speak clearly.
               </p>
             </div>
          </Motion.div>
        )}

        {/* The interview as it actually went. The headline score is a mean, so
            the rounds behind it are shown rather than left unaccountable. */}
        {isConversation && (
          <Motion.div variants={itemVariants} className="panel" style={{ marginBottom: "24px" }}>
            <div className="panel-header">
              <MessagesSquare size={18} color="var(--accent, #6366f1)" />
              <h3>The Conversation</h3>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: "18px", paddingTop: "8px" }}>
              {result.rounds.map((round, i) => {
                const roundScore =
                  round?.valid && typeof round.communication_score === "number"
                    ? Math.round(round.communication_score)
                    : null;
                return (
                  <div
                    key={i}
                    style={{
                      paddingLeft: "16px",
                      borderLeft: `2px solid ${i === 0 ? "var(--accent, #6366f1)" : "var(--border-light, #27272a)"}`,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: "16px", alignItems: "flex-start" }}>
                      <div style={{ flex: 1 }}>
                        <span style={{ fontSize: "0.72rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--text-tertiary)", fontWeight: 700 }}>
                          {i === 0 ? "Opening question" : "Follow-up"}
                        </span>
                        <p style={{ margin: "4px 0 0", color: "var(--text-primary)", fontWeight: 500 }}>
                          {round.scenarioTitle}
                        </p>
                      </div>
                      <div style={{ textAlign: "right", flexShrink: 0 }}>
                        <div style={{ fontSize: "1.3rem", fontWeight: 700, color: roundScore === null ? "var(--text-tertiary)" : roundScore > 70 ? "var(--success)" : roundScore > 40 ? "var(--warning, #f5a623)" : "var(--danger)" }}>
                          {roundScore === null ? "—" : roundScore}
                        </div>
                        <div style={{ fontSize: "0.7rem", color: "var(--text-tertiary)" }}>
                          {roundScore === null ? "not scored" : "/100"}
                        </div>
                      </div>
                    </div>
                    <p style={{ margin: "8px 0 0", fontSize: "0.88rem", color: "var(--text-secondary)", fontStyle: "italic" }}>
                      &ldquo;{round.transcript}&rdquo;
                    </p>
                  </div>
                );
              })}
            </div>
          </Motion.div>
        )}

        {/* Hearing the take back is where the score becomes actionable. */}
        {result?.recordingBlob && (
          <Motion.div variants={itemVariants} className="analysis-grid" style={{ marginBottom: "24px" }}>
            <SessionReplay
              blob={result.recordingBlob}
              words={result.transcriptWords}
              transcript={result.transcript}
              truncated={result.recordingTruncated}
            />
          </Motion.div>
        )}

        {/* Measured, quantified findings. The critique below says what to do;
            this says what was observed, and shows the number behind it. */}
        {isSessionValid && profile && (focusAreas.length > 0 || strengths.length > 0) && (
          <Motion.div variants={itemVariants} className="panel" style={{ marginBottom: "24px" }}>
            <div className="panel-header">
              <Gauge size={18} color="var(--accent, #6366f1)" />
              <h3>What the session measured</h3>
            </div>

            {profile.headline && (
              <p style={{ margin: "4px 0 20px", color: "var(--text-primary)", fontSize: "1.05rem" }}>
                {profile.headline}
              </p>
            )}

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: "24px" }}>
              {focusAreas.length > 0 && (
                <div>
                  <span style={{ fontSize: "0.72rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--warning, #f5a623)", fontWeight: 700 }}>
                    Work on this
                  </span>
                  <ul style={{ listStyle: "none", margin: "12px 0 0", padding: 0, display: "flex", flexDirection: "column", gap: "12px" }}>
                    {focusAreas.map((item) => (
                      <li key={`${item.modality}-${item.signal}`} style={{ paddingLeft: "12px", borderLeft: "2px solid var(--warning, #f5a623)" }}>
                        <div style={{ color: "var(--text-primary)", fontWeight: 600, fontSize: "0.95rem" }}>
                          {item.label}
                        </div>
                        {item.evidence && (
                          <div style={{ color: "var(--text-secondary)", fontSize: "0.85rem", marginTop: "2px" }}>
                            {item.evidence}
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {strengths.length > 0 && (
                <div>
                  <span style={{ fontSize: "0.72rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--success, #22c55e)", fontWeight: 700 }}>
                    Working well
                  </span>
                  <ul style={{ listStyle: "none", margin: "12px 0 0", padding: 0, display: "flex", flexDirection: "column", gap: "12px" }}>
                    {strengths.map((item) => (
                      <li key={`${item.modality}-${item.signal}`} style={{ paddingLeft: "12px", borderLeft: "2px solid var(--success, #22c55e)" }}>
                        <div style={{ color: "var(--text-primary)", fontWeight: 600, fontSize: "0.95rem" }}>
                          {item.label}
                        </div>
                        {item.evidence && (
                          <div style={{ color: "var(--text-secondary)", fontSize: "0.85rem", marginTop: "2px" }}>
                            {item.evidence}
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            {/* Saying what was not measured matters as much as what was: a
                missing modality is a gap in evidence, not a silent zero. */}
            {profile.measured && (
              <p style={{ marginTop: "20px", paddingTop: "14px", borderTop: "1px solid var(--border-light)", fontSize: "0.78rem", color: "var(--text-tertiary)" }}>
                Measured: {profile.measured.join(", ")}. This report describes observable
                delivery and content, not emotions or personality.
              </p>
            )}
          </Motion.div>
        )}

        <Motion.div variants={itemVariants} className="analysis-grid">

          {/* Transcript Panel */}
          <div className="panel">
            <div className="panel-header">
              <Mic size={18} color="var(--text-secondary)" />
              <h3>AI ASR Transcription ({asrEngineLabel})</h3>
            </div>

            <div className="transcript-content">
              {result.transcript ? (
                `"${result.transcript}"`
              ) : (
                <span style={{ fontStyle: "italic", color: "var(--text-tertiary)" }}>
                  No actionable spoken content was transcribed by {asrEngineLabel}.
                </span>
              )}
            </div>
          </div>

          {/* AI Critique Panel */}
          <div className="panel">
            <div className="panel-header">
              <Activity size={18} color="var(--success)" />
              <h3>Executive AI Critique</h3>
            </div>

            {loading ? (
              <div>
                <div className="skeleton-line" />
                <div className="skeleton-line" />
                <div className="skeleton-line" />
              </div>
            ) : (
              <p className="ai-feedback-raw">{aiFeedback}</p>
            )}

            <div style={{ marginTop: "32px", borderTop: "1px solid var(--border-light)", paddingTop: "16px" }}>
              <span className="label" style={{ fontSize: "0.85rem", color: "var(--text-tertiary)", textTransform: "uppercase" }}>Telemetry Flags</span>
              <ul style={{ listStyle: "none", marginTop: "12px", fontSize: "0.95rem", color: "var(--text-secondary)", display: "flex", flexDirection: "column", gap: "8px" }}>
                <li style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Session Modality</span>
                  <span style={{ color: "var(--text-primary)", fontWeight: 600 }}>{isVoiceMode ? "Voice-Only (No Video)" : "Video + Audio"}</span>
                </li>
                <li style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Speech Validity Gate</span>
                  <span style={{ color: isSessionValid ? "var(--success)" : "var(--danger)", fontWeight: 600 }}>{isSessionValid ? "PASSED (Valid Speech)" : "FAILED (No Speech)"}</span>
                </li>
                <li style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>Silence Intercalation</span>
                  <span style={{ color: "var(--text-primary)", fontWeight: 500 }}>{result.silenceCount || 0} instances</span>
                </li>
                {/* The signal that used to be missing entirely: whether the
                    answer addressed the question, not just how it sounded. */}
                {/* When the judge could not run, say so. A high score that
                    silently never checked relevance is more misleading than
                    no number at all. */}
                {isSessionValid &&
                  result?.metrics?.relevance &&
                  result.metrics.relevance.relevance_score == null && (
                    <li style={{ display: "flex", justifyContent: "space-between" }}>
                      <span>Answered The Question</span>
                      <span style={{ color: "var(--text-tertiary)", fontWeight: 500 }}>
                        Not assessed
                      </span>
                    </li>
                  )}
                {result?.metrics?.relevance?.relevance_score != null && (
                  <li style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Answered The Question</span>
                    <span
                      style={{
                        fontWeight: 600,
                        color:
                          result.metrics.relevance.relevance_score >= 70
                            ? "var(--success)"
                            : result.metrics.relevance.relevance_score >= 40
                              ? "var(--warning, #f5a623)"
                              : "var(--danger)",
                      }}
                    >
                      {Math.round(result.metrics.relevance.relevance_score)}/100
                    </span>
                  </li>
                )}
              </ul>
            </div>
          </div>

        </Motion.div>

        {/* DATA FLYWHEEL PANEL */}
        <Motion.div variants={itemVariants} className="panel flywheel-panel" style={{ marginTop: "24px", border: "1px solid var(--border-light)", background: "var(--bg-dark)" }}>
          <div className="panel-header">
            <Send size={18} color="var(--text-primary)" />
            <h3>Data Flywheel: Help the AI Improve</h3>
          </div>

          {feedbackSubmitted ? (
            <div style={{ textAlign: "center", padding: "20px" }}>
              <CheckCircle2 size={32} color="var(--success)" style={{ margin: "0 auto 12px" }} />
              <p style={{ color: "var(--text-secondary)" }}>Thank you. Your behavioral session has been queued for re-training.</p>
            </div>
          ) : (
            <div style={{ padding: "10px 0" }}>
              <p style={{ fontSize: "0.95rem", color: "var(--text-secondary)", marginBottom: "20px" }}>
                How accurate was this communication report for your current state of mind?
              </p>

              <div style={{ display: "flex", gap: "16px", marginBottom: "20px" }}>
                <button
                  className={`btn ${rating === 'good' ? 'btn-primary' : 'btn-secondary'}`}
                  onClick={() => setRating('good')}
                  style={{ flex: 1, padding: "12px", gap: "8px" }}
                >
                  <ThumbsUp size={18} /> Accurate
                </button>
                <button
                  className={`btn ${rating === 'bad' ? 'btn-danger' : 'btn-secondary'}`}
                  onClick={() => setRating('bad')}
                  style={{ flex: 1, padding: "12px", gap: "8px" }}
                >
                  <ThumbsDown size={18} /> Inaccurate
                </button>
              </div>

              {rating === 'bad' && (
                <Motion.div initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }}>
                  <textarea
                    placeholder="Tell the AI what it missed (e.g., 'I was speaking fast on purpose', 'Background noise')"
                    value={userCorrection}
                    onChange={(e) => setUserCorrection(e.target.value)}
                    style={{ width: "100%", background: "var(--bg-black)", border: "1px solid var(--border-light)", borderRadius: "8px", padding: "12px", color: "white", minHeight: "80px", marginBottom: "16px" }}
                  />
                </Motion.div>
              )}

              <button
                className="btn btn-primary"
                onClick={handleSubmitDataFlywheel}
                disabled={!rating || isSubmittingFeedback}
                style={{ width: "100%", opacity: !rating ? 0.5 : 1 }}
              >
                {isSubmittingFeedback ? <Loader2 className="lucide-spin" size={18} /> : "Submit To Training Pipeline"}
              </button>
            </div>
          )}
        </Motion.div>
      </Motion.div>
    </div>
  );
}

export default Feedback;