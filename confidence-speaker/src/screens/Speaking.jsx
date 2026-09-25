import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { motion as Motion, AnimatePresence } from "framer-motion";
import {
  Activity,
  AlertTriangle,
  Clock,
  Eye,
  EyeOff,
  Loader2,
  MessagesSquare,
  Mic,
  MicOff,
  StopCircle,
  TrendingUp,
  Video,
  Wifi,
  WifiOff,
} from "lucide-react";

import { useAudioPipeline, PIPELINE_STATES } from "../utils/useAudioPipeline";
import { useFaceAnalyzer } from "../utils/useFaceAnalyzer";
import { getBaselineConfidence } from "../utils/storage";
import { auth } from "../utils/firebase";
import { authorizedFetch } from "../utils/apiClient";

const SOCKET_LABELS = {
  disconnected: { text: "Offline", tone: "negative" },
  connecting: { text: "Connecting", tone: "neutral" },
  connected: { text: "Live", tone: "positive" },
  reconnecting: { text: "Reconnecting", tone: "neutral" },
  failed: { text: "Connection failed", tone: "negative" },
};

function formatTime(totalSeconds) {
  const safe = Math.max(0, totalSeconds);
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

/** Horizontal input-level meter, driven by the real RMS of the captured PCM. */
function InputLevelMeter({ level, speaking }) {
  const segments = 16;
  const lit = Math.round(level * segments);
  return (
    <div style={{ display: "flex", gap: "3px", alignItems: "flex-end", height: "28px" }}>
      {Array.from({ length: segments }, (_, i) => {
        const active = i < lit;
        const hot = i > segments * 0.85;
        return (
          <div
            key={i}
            style={{
              flex: 1,
              height: `${35 + (i / segments) * 65}%`,
              borderRadius: "2px",
              background: active
                ? hot
                  ? "var(--danger, #ef4444)"
                  : speaking
                    ? "var(--success, #22c55e)"
                    : "var(--accent, #6366f1)"
                : "rgba(148, 163, 184, 0.18)",
              transition: "background 80ms linear",
            }}
          />
        );
      })}
    </div>
  );
}

function Speaking({ situation, onFinish, roundNumber = 1 }) {
  const duration = situation?.duration ?? 90;
  const mode = situation?.mode || "video";
  const isVoiceMode = mode === "voice";
  const isFollowUp = Boolean(situation?.isFollowUp);

  const [timeLeft, setTimeLeft] = useState(duration);
  const [confidence, setConfidence] = useState(0);
  const [cameraEnabled, setCameraEnabled] = useState(!isVoiceMode);
  const [hasStarted, setHasStarted] = useState(false);
  const [isFinalizing, setIsFinalizing] = useState(false);
  const [sessionToken, setSessionToken] = useState(null);

  const {
    pipelineState,
    socketState,
    errorMessage,
    liveVad,
    inputLevel,
    micHasSignal,
    stats,
    finishSession,
    getRecording,
    sendVisionTensors,
  } = useAudioPipeline({
    enabled: hasStarted && Boolean(sessionToken),
    sessionId: sessionToken || "pending",
    mode,
  });

  const faceAnalyzerEnabled = !isVoiceMode && cameraEnabled && hasStarted;
  const { eyeContact, expressiveness, videoRef } = useFaceAnalyzer(
    faceAnalyzerEnabled,
    sendVisionTensors,
    liveVad.speech_present
  );

  const confidenceRef = useRef(35);
  const targetConfidenceRef = useRef(35);
  const lastSpeechTimeRef = useRef(0);
  const confidenceSamplesRef = useRef([]);
  const minConfidenceRef = useRef(100);
  const finalizedRef = useRef(false);

  const isRecording = pipelineState === PIPELINE_STATES.STREAMING;
  const isBlocked = pipelineState === PIPELINE_STATES.ERROR;

  /* ---------------------------------------------------------- countdown */

  // Declared below finalizeSession; see the countdown effect after it.

  /* ------------------------------------------------------- live heuristic */

  useEffect(() => {
    if (!hasStarted) return;

    const now = Date.now();
    if (liveVad.speech_present) {
      lastSpeechTimeRef.current = now;
      let score = 70;
      if (!isVoiceMode && cameraEnabled) {
        if (eyeContact === "Good") score += 15;
        if (expressiveness === "Expressive Communication") score += 15;
      }
      targetConfidenceRef.current = Math.min(95, score);
    } else if (now - (lastSpeechTimeRef.current || now) > 1500) {
      targetConfidenceRef.current = Math.max(0, targetConfidenceRef.current - 1.5);
    }

    const smoothed =
      confidenceRef.current + (targetConfidenceRef.current - confidenceRef.current) * 0.1;
    confidenceRef.current = smoothed;
    const rounded = Math.round(smoothed);

    if (liveVad.speech_present) {
      setConfidence((prev) => (prev === rounded ? prev : rounded));
      confidenceSamplesRef.current.push(rounded);
      minConfidenceRef.current = Math.min(minConfidenceRef.current, rounded);
    }
  }, [
    liveVad.speech_present,
    eyeContact,
    expressiveness,
    cameraEnabled,
    timeLeft,
    hasStarted,
    isVoiceMode,
  ]);

  /* ---------------------------------------------------------- finalization */

  const finalizeSession = useCallback(async () => {
    if (finalizedRef.current) return;
    finalizedRef.current = true;
    setIsFinalizing(true);

    const samples = confidenceSamplesRef.current;
    let variance = 0;
    if (samples.length > 0) {
      const mean = samples.reduce((a, b) => a + b, 0) / samples.length;
      variance = samples.reduce((a, b) => a + (b - mean) ** 2, 0) / samples.length;
    }

    let baseline = null;
    try {
      baseline = await Promise.race([
        getBaselineConfidence(),
        new Promise((_, reject) =>
          setTimeout(() => reject(new Error("baseline lookup timed out")), 2000)
        ),
      ]);
    } catch (err) {
      console.warn(err);
    }

    const userId = auth.currentUser?.uid || "guest";
    let analysis = { valid: false, status: "not_run", communication_score: null };
    try {
      analysis = await finishSession({
        user_id: userId,
        is_onboarding: situation?.isOnboarding || false,
        mode,
        question_prompt: situation?.text || "",
      });
    } catch (err) {
      console.error("Analysis request failed:", err);
      analysis = { valid: false, status: "request_failed", communication_score: null };
    }

    const isValid = Boolean(analysis.valid);
    const score =
      isValid && analysis.communication_score != null
        ? Math.max(0, Math.min(100, Math.round(analysis.communication_score)))
        : null;

    const deltaConfidence =
      analysis.delta_score ?? (score != null && baseline != null ? score - baseline : 0);

    let transcript = "No audible speech detected during this session.";
    if (analysis?.transcript?.text) transcript = analysis.transcript.text;
    else if (typeof analysis?.transcript === "string" && analysis.transcript.trim())
      transcript = analysis.transcript;

    // Which engine actually produced the text. The server falls back from the
    // remote NIM endpoint to local Whisper, so this cannot be hardcoded in the UI.
    const transcriptProvider = analysis?.transcript?.provider || null;
    const transcriptModel = analysis?.transcript?.model || null;
    // Word-level timings drive the synced highlight during replay.
    const transcriptWords = analysis?.transcript?.words || null;

    // Grab the take before the pipeline tears down - its teardown releases the
    // retained frames, but the Blob produced here outlives it.
    let recording = null;
    try {
      recording = getRecording();
    } catch (err) {
      console.warn("Could not build session replay:", err);
    }

    const metrics = analysis.metrics || {};
    const silenceCount = metrics.speech?.pause_count ?? stats.pauseCount ?? 0;
    const silenceRatio =
      metrics.speech?.speech_ratio != null
        ? Math.max(0, Math.min(1, 1 - metrics.speech.speech_ratio))
        : 0;

    const sessionData = {
      questionId: situation?.id,
      scenarioTitle: situation?.text,
      category: situation?.category,
      difficulty: situation?.difficulty,
      stakes: situation?.stakes,
      mode,
      valid: isValid,
      status: analysis.status || "unknown",
      avgConfidence: score,
      communication_score: score,
      minConfidence: minConfidenceRef.current,
      confidenceVariance: variance,
      silenceCount,
      silenceRatio,
      duration,
      neverSpoke: !isValid && !stats.everSpoke,
      deltaConfidenceVsCasual: deltaConfidence,
      transcript,
      transcriptProvider,
      transcriptModel,
      transcriptWords,
      // Playable WAV of this take, held only in memory for this screen.
      recordingBlob: recording?.blob || null,
      recordingTruncated: Boolean(recording?.truncated),
      // Present only when the session was scored - the server withholds the
      // streak from sessions that produced no speech evidence.
      streak: analysis.streak || null,
      evidence: analysis.evidence || {},
      modalities: analysis.modalities || {},
      // Set when relevance gated the score, so the report can say why.
      scoreCappedBy: analysis.score_capped_by || null,
      // Produced by the same LLM call that scored relevance, so the Feedback
      // screen does not pay for a second request.
      critique: analysis.critique || null,
      // Quantified strengths and focus areas derived from the measured
      // signals - no extra model call, so it is always present when scored.
      expressionProfile: analysis.expression_profile || null,
      metrics,
      time: new Date().toISOString(),
    };

    // Persisted for the History screen and the feedback flywheel. The returned
    // row id is attached to sessionData so the rating submitted on the next
    // screen references the real session instead of 0.
    let persistedId = null;
    try {
      const response = await authorizedFetch("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_id: userId,
          question_id: situation?.id || "unknown",
          scenario_title: situation?.text || "Unknown",
          category: situation?.category || "Unknown",
          difficulty: situation?.difficulty || "Unknown",
          mode,
          duration,
          silence_count: silenceCount,
          silence_ratio: silenceRatio,
          eye_contact:
            !isVoiceMode && cameraEnabled ? eyeContact || "Unknown" : "Disabled",
          expressiveness:
            !isVoiceMode && cameraEnabled ? expressiveness || "Unknown" : "Disabled",
          confidence_score: score ?? 0,
          delta_score: deltaConfidence || 0,
        }),
      });
      if (response.ok) {
        persistedId = (await response.json())?.session_id ?? null;
      }
    } catch (err) {
      // Losing the history row must not block the user from seeing their result.
      console.warn("Session persistence failed (non-fatal)", err);
    }

    onFinish({ ...sessionData, id: persistedId });
  }, [
    finishSession,
    getRecording,
    situation,
    mode,
    duration,
    isVoiceMode,
    cameraEnabled,
    eyeContact,
    expressiveness,
    stats.pauseCount,
    stats.everSpoke,
    onFinish,
  ]);

  /* ------------------------------------------------------------- countdown */

  // The tick drives finalization directly rather than an effect observing
  // `timeLeft === 0`: the transition happens once, inside a timer callback,
  // instead of as a synchronous cascade during render commit.
  useEffect(() => {
    if (!hasStarted || isBlocked || timeLeft <= 0) return undefined;
    const timer = setTimeout(() => {
      const next = timeLeft - 1;
      setTimeLeft(next);
      if (next <= 0) finalizeSession();
    }, 1000);
    return () => clearTimeout(timer);
  }, [timeLeft, hasStarted, isBlocked, finalizeSession]);

  const endSessionNow = useCallback(() => {
    setTimeLeft(0);
    finalizeSession();
  }, [finalizeSession]);

  /* ---------------------------------------------------------------- views */

  const socketLabel = SOCKET_LABELS[socketState] || SOCKET_LABELS.disconnected;

  // `micHasSignal` is a raw per-chunk RMS threshold with no hysteresis, so
  // ambient noise hovering near the floor (room hum, mic self-noise) flips it
  // on and off on nearly every audio frame - tens of times a second. Rendering
  // the warning banner straight off that flipped the whole layout below it in
  // and out of flow at the same rate, which read as the page "shaking"
  // whenever the user was quiet. The banner should only appear once silence
  // is actually sustained, and disappear once real signal returns.
  //
  // The timestamp lives in a ref rather than state, so tracking it costs no
  // render; a separate poll (setState only inside its callback, never
  // synchronously in an effect body) turns "how long has it been silent"
  // into the debounced boolean the banner actually reads.
  const silenceStartRef = useRef(null);
  const [noSignalWarning, setNoSignalWarning] = useState(false);

  useEffect(() => {
    const silentNow =
      isRecording && stats.chunksSent > 20 && !micHasSignal && !liveVad.speech_present;
    if (!silentNow) silenceStartRef.current = null;
    else if (silenceStartRef.current === null) silenceStartRef.current = Date.now();
  }, [isRecording, stats.chunksSent, micHasSignal, liveVad.speech_present]);

  useEffect(() => {
    const poll = setInterval(() => {
      const since = silenceStartRef.current;
      setNoSignalWarning(since !== null && Date.now() - since >= 1500);
    }, 250);
    return () => clearInterval(poll);
  }, []);

  const captureWarning = useMemo(() => {
    if (errorMessage) return errorMessage;
    if (pipelineState === PIPELINE_STATES.REQUESTING_PERMISSION)
      return "Waiting for microphone permission…";
    if (socketState === "failed")
      return "The analysis server is unreachable. Your answer is not being scored.";
    if (noSignalWarning)
      return "No sound is reaching the microphone. Check that the right input device is selected and unmuted.";
    return null;
  }, [errorMessage, pipelineState, socketState, noSignalWarning]);

  if (!hasStarted) {
    return (
      <div className="speaking-page">
        <Motion.div
          className="card"
          initial={{ opacity: 0, scale: 0.95 }}
          animate={{ opacity: 1, scale: 1 }}
          style={{ maxWidth: "520px", textAlign: "center" }}
        >
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              background: "rgba(99, 102, 241, 0.1)",
              border: "1px solid var(--accent, #6366f1)",
              padding: "4px 12px",
              borderRadius: "99px",
              marginBottom: "20px",
              fontSize: "0.85rem",
              color: "var(--accent, #6366f1)",
              fontWeight: 600,
            }}
          >
            {isFollowUp ? <MessagesSquare size={14} /> : isVoiceMode ? <Mic size={14} /> : <Video size={14} />}
            <span>
              {isFollowUp
                ? `Follow-up · Question ${roundNumber}`
                : isVoiceMode
                  ? "Voice-Only Mode"
                  : "Video Interview Mode"}
            </span>
          </div>

          <h1 style={{ marginBottom: "16px", fontSize: "2rem" }}>
            {isFollowUp ? "They asked:" : "Ready?"}
          </h1>
          <p style={{ marginBottom: "12px", fontSize: "1.1rem" }}>
            &ldquo;{situation?.text || "Prepare to speak confidently."}&rdquo;
          </p>
          <p
            style={{
              marginBottom: "28px",
              fontSize: "0.85rem",
              color: "var(--text-secondary)",
            }}
          >
            Your browser will ask for microphone access
            {isVoiceMode ? "" : " and camera access"} when you begin.
          </p>
          <button
            className="btn btn-primary"
            onClick={() => {
              setSessionToken(
                `sess-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
              );
              setHasStarted(true);
            }}
            style={{ width: "100%", padding: "16px" }}
          >
            Commence Recording <Mic size={18} style={{ marginLeft: "8px" }} />
          </button>
        </Motion.div>
      </div>
    );
  }

  if (isFinalizing) {
    return (
      <div className="speaking-page">
        <Motion.div
          className="card"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          style={{ maxWidth: "500px", textAlign: "center" }}
        >
          <Motion.div
            animate={{ rotate: 360 }}
            transition={{ repeat: Infinity, duration: 1, ease: "linear" }}
            style={{ display: "inline-block", marginBottom: "24px" }}
          >
            <Loader2 size={48} color="var(--success)" />
          </Motion.div>
          <h1 style={{ marginBottom: "16px" }}>Analyzing Communication</h1>
          <p>
            {isVoiceMode
              ? "Evaluating speech validity, acoustic delivery, and vocal cadence…"
              : "Evaluating speech validity, acoustic delivery, and eye alignment…"}
          </p>
        </Motion.div>
      </div>
    );
  }

  if (isBlocked) {
    return (
      <div className="speaking-page">
        <Motion.div
          className="card"
          initial={{ opacity: 0, scale: 0.95 }}
          animate={{ opacity: 1, scale: 1 }}
          style={{ maxWidth: "520px", textAlign: "center" }}
        >
          <MicOff size={44} color="var(--danger, #ef4444)" style={{ marginBottom: "18px" }} />
          <h1 style={{ marginBottom: "12px", fontSize: "1.6rem" }}>
            Microphone unavailable
          </h1>
          <p style={{ marginBottom: "28px", color: "var(--text-secondary)" }}>
            {errorMessage}
          </p>
          <button
            className="btn btn-primary"
            style={{ width: "100%", padding: "14px" }}
            onClick={() => {
              finalizedRef.current = false;
              setSessionToken(null);
              setHasStarted(false);
              setTimeLeft(duration);
            }}
          >
            Try again
          </button>
        </Motion.div>
      </div>
    );
  }

  const statusBadge = (
    <Motion.div
      style={{ position: "absolute", top: 16, right: 16, display: "flex", gap: "8px" }}
      animate={{ opacity: liveVad.speech_present ? 1 : 0.75 }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: "8px",
          background: "rgba(0,0,0,0.6)",
          padding: "6px 12px",
          borderRadius: "99px",
          backdropFilter: "blur(4px)",
        }}
      >
        {socketState === "connected" ? (
          <Wifi size={14} color="var(--success)" />
        ) : (
          <WifiOff size={14} color="var(--danger)" />
        )}
        <span style={{ fontSize: "12px", fontWeight: 600 }}>{socketLabel.text}</span>
      </div>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: "8px",
          background: "rgba(0,0,0,0.6)",
          padding: "6px 12px",
          borderRadius: "99px",
          backdropFilter: "blur(4px)",
        }}
      >
        {liveVad.speech_present ? (
          <Mic size={14} color="var(--success)" />
        ) : (
          <MicOff size={14} color="var(--danger)" />
        )}
        <span style={{ fontSize: "12px", fontWeight: 600 }}>
          {liveVad.speech_present ? "SPEAKING" : "LISTENING…"}
        </span>
      </div>
    </Motion.div>
  );

  return (
    <div className="speaking-page">
      <Motion.div
        className="dashboard-layout"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
      >
        <div className="dashboard-main">
          <div className="prompt-card">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                marginBottom: "8px",
              }}
            >
              <h2>{isFollowUp ? "Follow-up question" : "Current Scenario"}</h2>
              <span
                style={{
                  fontSize: "0.8rem",
                  color: "var(--text-tertiary)",
                  textTransform: "uppercase",
                  letterSpacing: "0.05em",
                }}
              >
                {isVoiceMode ? "Voice-Only Mode" : "Video Mode"}
              </span>
            </div>
            <p>
              &ldquo;{situation?.text || "Speak confidently without stopping."}&rdquo;
            </p>
          </div>

          <AnimatePresence>
            {captureWarning && (
              <Motion.div
                key="capture-warning"
                initial={{ opacity: 0, height: 0, marginTop: 0, marginBottom: 0 }}
                animate={{ opacity: 1, height: "auto", marginTop: 12, marginBottom: 12 }}
                exit={{ opacity: 0, height: 0, marginTop: 0, marginBottom: 0 }}
                transition={{ duration: 0.25, ease: "easeOut" }}
                style={{
                  display: "flex",
                  gap: "10px",
                  alignItems: "flex-start",
                  background: "rgba(234, 179, 8, 0.12)",
                  border: "1px solid rgba(234, 179, 8, 0.45)",
                  color: "var(--text-primary)",
                  borderRadius: "10px",
                  padding: "12px 14px",
                  fontSize: "0.88rem",
                  overflow: "hidden",
                }}
              >
                <AlertTriangle size={18} color="#eab308" style={{ flexShrink: 0 }} />
                <span>{captureWarning}</span>
              </Motion.div>
            )}
          </AnimatePresence>

          {isVoiceMode ? (
            <div
              className="camera-container"
              style={{
                background: "linear-gradient(180deg, #18181b 0%, #09090b 100%)",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "center",
                minHeight: "360px",
                position: "relative",
              }}
            >
              <Motion.div
                animate={{ scale: liveVad.speech_present ? [1, 1.12, 1] : 1 }}
                transition={{
                  repeat: liveVad.speech_present ? Infinity : 0,
                  duration: 1.2,
                  ease: "easeInOut",
                }}
                style={{
                  width: "96px",
                  height: "96px",
                  borderRadius: "50%",
                  background: liveVad.speech_present
                    ? "rgba(34, 197, 94, 0.15)"
                    : "rgba(99, 102, 241, 0.15)",
                  border: liveVad.speech_present
                    ? "2px solid var(--success, #22c55e)"
                    : "2px solid var(--accent, #6366f1)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  marginBottom: "20px",
                }}
              >
                <Mic
                  size={42}
                  color={
                    liveVad.speech_present
                      ? "var(--success, #22c55e)"
                      : "var(--accent, #6366f1)"
                  }
                />
              </Motion.div>

              <h3 style={{ margin: 0, fontSize: "1.2rem", color: "var(--text-primary)" }}>
                {liveVad.speech_present
                  ? "Capturing Vocal Delivery"
                  : "Listening for Speech…"}
              </h3>

              <div style={{ width: "60%", maxWidth: "320px", marginTop: "20px" }}>
                <InputLevelMeter level={inputLevel} speaking={liveVad.speech_present} />
              </div>

              {statusBadge}
            </div>
          ) : (
            <div className="camera-container">
              {cameraEnabled ? (
                <video ref={videoRef} autoPlay muted playsInline className="camera-feed" />
              ) : (
                <div className="camera-off-state">
                  <Video size={48} strokeWidth={1} />
                  <p>Telemetry disabled</p>
                </div>
              )}
              {statusBadge}
              <div
                style={{
                  position: "absolute",
                  bottom: 16,
                  left: 16,
                  right: 16,
                  maxWidth: "260px",
                }}
              >
                <InputLevelMeter level={inputLevel} speaking={liveVad.speech_present} />
              </div>
            </div>
          )}
        </div>

        <div className="dashboard-side">
          <div className="metrics-panel">
            <div className="metric-header">
              <span
                style={{
                  fontSize: "0.9rem",
                  color: "var(--text-secondary)",
                  textTransform: "uppercase",
                  letterSpacing: "0.05em",
                }}
              >
                Session Timer
              </span>
              <div className="timer-pill">
                <Clock size={16} />
                {formatTime(timeLeft)}
              </div>
            </div>

            <div className="confidence-widget">
              <div className="confidence-header">
                <span style={{ fontSize: "0.9rem", color: "var(--text-secondary)" }}>
                  Acoustic Delivery
                </span>
                <span className="confidence-score">
                  {liveVad.speech_present ? `${confidence}%` : "—"}
                </span>
              </div>
              <div className="progress-track">
                <Motion.div
                  className="progress-fill"
                  initial={{ width: 0 }}
                  animate={{ width: `${liveVad.speech_present ? confidence : 0}%` }}
                />
              </div>
            </div>

            <div className="signal-list">
              <div className="signal-item">
                <div className="signal-label">
                  <Activity size={16} /> Speech Status
                </div>
                <div
                  className={`signal-value ${liveVad.speech_present ? "positive" : "neutral"}`}
                >
                  {liveVad.speech_present ? "Optimal" : "Waiting for speech"}
                </div>
              </div>

              <div className="signal-item">
                <div className="signal-label">
                  <Mic size={16} /> Speech Captured
                </div>
                <div className={`signal-value ${stats.everSpoke ? "positive" : "neutral"}`}>
                  {liveVad.speech_seconds.toFixed(1)}s
                </div>
              </div>

              {!isVoiceMode && (
                <>
                  <div className="signal-item">
                    <div className="signal-label">
                      <Eye size={16} /> Visual Contact
                    </div>
                    <div
                      className={`signal-value ${
                        !cameraEnabled
                          ? "neutral"
                          : eyeContact === "Good"
                            ? "positive"
                            : "negative"
                      }`}
                    >
                      {!cameraEnabled ? "Disabled" : eyeContact}
                    </div>
                  </div>

                  <div className="signal-item">
                    <div className="signal-label">
                      <TrendingUp size={16} /> Expressiveness
                    </div>
                    <div
                      className={`signal-value ${
                        !cameraEnabled
                          ? "neutral"
                          : (expressiveness || "").includes("Expressive")
                            ? "positive"
                            : "neutral"
                      }`}
                    >
                      {!cameraEnabled ? "Disabled" : expressiveness}
                    </div>
                  </div>
                </>
              )}
            </div>

            <div className="controls-panel">
              {!isVoiceMode && (
                <button
                  className={`btn ${cameraEnabled ? "btn-secondary" : "btn-primary"}`}
                  onClick={() => setCameraEnabled((value) => !value)}
                  title="Toggle Video Telemetry"
                >
                  {cameraEnabled ? <EyeOff size={18} /> : <Eye size={18} />}
                  {cameraEnabled ? "Disable" : "Enable"}
                </button>
              )}
              <button
                className="btn btn-danger"
                onClick={endSessionNow}
                style={{ flex: isVoiceMode ? 1 : "unset" }}
              >
                <StopCircle size={18} />
                End Session
              </button>
            </div>

            {import.meta.env.DEV && (
              <div
                style={{
                  marginTop: "14px",
                  fontSize: "0.72rem",
                  color: "var(--text-tertiary)",
                  lineHeight: 1.6,
                }}
              >
                <div>
                  capture: {stats.usingWorklet ? "AudioWorklet" : "ScriptProcessor"} @{" "}
                  {stats.contextSampleRate || "?"} Hz → 16000 Hz
                </div>
                <div>
                  chunks sent: {stats.chunksSent} ({stats.samplesSent} samples) · vad p=
                  {liveVad.prob}
                </div>
              </div>
            )}
          </div>
        </div>
      </Motion.div>
    </div>
  );
}

export default Speaking;
