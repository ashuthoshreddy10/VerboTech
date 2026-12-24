import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { motion as Motion, AnimatePresence } from "framer-motion";
import {
  AlertTriangle,
  Clock,
  Eye,
  EyeOff,
  Loader2,
  Mic,
  MicOff,
  Square,
  Video,
  Volume2,
  VolumeX,
  Wifi,
  WifiOff,
} from "lucide-react";

import { useAudioPipeline, PIPELINE_STATES } from "../utils/useAudioPipeline";
import { useFaceAnalyzer } from "../utils/useFaceAnalyzer";
import { auth } from "../utils/firebase";
import { api, recoverAnswer } from "../utils/apiClient";
import { toAnswer } from "../utils/session";
import { Notice } from "../components/ui";
import { hush, say, setVoiceEnabled, voiceEnabled, voiceSupported } from "../utils/voice";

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
                    : "var(--accent)"
                : "var(--bg-raised)",
              transition: "background 80ms linear",
            }}
          />
        );
      })}
    </div>
  );
}

const VISIBLE_SIGNAL = {
  Good: "On camera",
  "Expressive Communication": "Animated",
  "Facial Activity (Silent)": "Moving, not speaking",
  Flat: "Still",
};

/**
 * One question, recorded.
 *
 * `silent` is for the exercise without cues: no reassurance and nothing that
 * reacts to the voice. Faults are still shown, because a dead microphone is
 * not part of the exercise.
 */
function Speaking({ question, mode, interviewId, position, total, onFinish, onQuit, silent = false, children }) {
  const duration = question.duration ?? 90;
  const isVoiceMode = mode === "voice";
  const isFollowUp = Boolean(question.isFollowUp);

  const [timeLeft, setTimeLeft] = useState(duration);
  const [cameraEnabled, setCameraEnabled] = useState(!isVoiceMode);
  const [hasStarted, setHasStarted] = useState(false);
  const [isFinalizing, setIsFinalizing] = useState(false);
  const [sessionToken, setSessionToken] = useState(null);
  const [recovering, setRecovering] = useState(false);
  const [voiceOn, setVoiceOn] = useState(voiceEnabled);

  // Read the question before recording starts, never during it: the
  // microphone would pick the interviewer up as part of the answer.
  useEffect(() => {
    if (voiceEnabled()) say(question.text);
    return hush;
  }, [question.text]);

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
  const { eyeContact, expressiveness, videoRef, problem: cameraProblem } = useFaceAnalyzer(
    faceAnalyzerEnabled,
    sendVisionTensors,
    liveVad.speech_present
  );

  const interrupt = question.interrupt;
  // When it was shown, on the recording's own clock, so the server can split
  // the answer into before and after.
  const interruptedAtRef = useRef(null);
  const [interrupted, setInterrupted] = useState(false);
  const recordedSeconds = stats.samplesRecorded / 16000;
  // Read by the countdown without restarting it on every audio chunk.
  const recordedSecondsRef = useRef(0);
  useEffect(() => {
    recordedSecondsRef.current = recordedSeconds;
  }, [recordedSeconds]);
  const elapsed = duration - timeLeft;

  const finalizedRef = useRef(false);
  const timeLeftRef = useRef(duration);

  const isRecording = pipelineState === PIPELINE_STATES.STREAMING;
  const isBlocked = pipelineState === PIPELINE_STATES.ERROR;

  /* ---------------------------------------------------------- finalization */

  const finalizeSession = useCallback(async () => {
    if (finalizedRef.current) return;
    finalizedRef.current = true;
    setIsFinalizing(true);

    const userId = auth.currentUser?.uid || "guest";
    let analysis = { valid: false, status: "not_run", communication_score: null };
    try {
      analysis = await finishSession({
        user_id: userId,
        is_onboarding: false,
        mode,
        question_prompt: question.text,
        language: question.language || "en",
        session_meta: {
          question_id: question.id || "follow-up",
          title: question.text,
          category: question.category || "general",
          difficulty: question.difficulty || "medium",
          interview_id: interviewId || "",
          interrupted_at: interruptedAtRef.current,
        },
      });
    } catch (err) {
      console.error("Analysis request failed:", err);
      analysis = { valid: false, status: "request_failed", communication_score: null };
    }

    // The server may well have finished without us.
    if (["connection_lost", "timeout", "already_sent"].includes(analysis.status) && sessionToken) {
      setRecovering(true);
      analysis = (await recoverAnswer(sessionToken)) || analysis;
    }

    // Grab the take before the pipeline tears down: teardown releases the
    // retained frames, but the Blob produced here outlives it.
    let recording = null;
    try {
      recording = getRecording();
    } catch (err) {
      console.warn("Could not build session replay:", err);
    }

    const answer = toAnswer({ mode, ...analysis }, question, {
      recording: recording?.blob || null,
      recordingTruncated: Boolean(recording?.truncated),
    });

    // The server stores scored answers itself. This covers the case where that
    // write failed, so the session still reaches the history page.
    if (answer.valid && answer.id === null) {
      try {
        const saved = await api("/api/sessions", {
          method: "POST",
          body: {
            user_id: userId,
            question_id: question.id || "follow-up",
            scenario_title: question.text,
            category: question.category || "general",
            difficulty: question.difficulty || "medium",
            mode,
            duration: duration - timeLeftRef.current,
            silence_count: answer.pauseCount,
            silence_ratio:
              answer.speechRatio === null ? 0 : Math.max(0, Math.min(1, 1 - answer.speechRatio)),
            confidence_score: answer.score,
            delta_score: answer.delta ?? 0,
          },
        });
        answer.id = saved.session_id ?? null;
      } catch (err) {
        // Losing the history row must not block the user from seeing their result.
        console.warn("Session persistence failed (non-fatal)", err);
      }
    }

    onFinish(answer);
  }, [finishSession, getRecording, question, interviewId, mode, duration, onFinish, sessionToken]);

  /* ------------------------------------------------------------- countdown */

  // The tick drives finalization directly rather than an effect observing
  // `timeLeft === 0`: the transition happens once, inside a timer callback,
  // instead of as a synchronous cascade during render commit.
  useEffect(() => {
    if (!hasStarted || isBlocked || isFinalizing || timeLeft <= 0) return undefined;
    const timer = setTimeout(() => {
      const next = timeLeft - 1;
      setTimeLeft(next);
      timeLeftRef.current = next;
      if (interrupt && interruptedAtRef.current === null && duration - next >= interrupt.after) {
        interruptedAtRef.current = recordedSecondsRef.current;
        setInterrupted(true);
      }
      if (next <= 0) finalizeSession();
    }, 1000);
    return () => clearTimeout(timer);
  }, [timeLeft, hasStarted, isBlocked, isFinalizing, finalizeSession, interrupt, duration]);

  const endSessionNow = useCallback(() => {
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
    if (socketState === "reconnecting")
      return "The connection dropped and we are reconnecting. Keep talking: your answer is kept here and sent when it returns.";
    if (cameraProblem) return cameraProblem;
    if (socketState === "failed")
      return "The analysis server is unreachable. Your answer is not being scored.";
    if (noSignalWarning)
      return "No sound is reaching the microphone. Check that the right input device is selected and unmuted.";
    return null;
  }, [errorMessage, pipelineState, socketState, noSignalWarning, cameraProblem]);

  const heading = question.heading ? question.heading : isFollowUp
    ? "Follow-up question"
    : total > 1
      ? `Question ${position} of ${total}`
      : "Your question";

  if (!hasStarted) {
    return (
      <div className="speaking-page">
        <div className="card" style={{ width: "100%", maxWidth: 600 }}>
          <div className="row between" style={{ marginBottom: 14 }}>
            <span className="eyebrow">{heading}</span>
            {voiceSupported() && (
              <button
                className="chip"
                aria-pressed={voiceOn}
                onClick={() => {
                  setVoiceEnabled(!voiceOn);
                  setVoiceOn(!voiceOn);
                  if (voiceOn) hush();
                  else say(question.text);
                }}
              >
                {voiceOn ? <Volume2 size={14} /> : <VolumeX size={14} />} Read aloud
              </button>
            )}
          </div>
          <h1 style={{ fontSize: "clamp(1.35rem, 4vw, 1.8rem)", lineHeight: 1.3, letterSpacing: "-0.02em", marginBottom: 16 }}>
            {question.text}
          </h1>
          <p className="muted" style={{ marginBottom: 24 }}>
            Up to {duration} seconds. Your browser will ask for the microphone
            {isVoiceMode ? "" : " and camera"}.
          </p>
          {children}
          <div className="row">
            <button
              className="btn btn-primary"
              onClick={() => {
                hush();
                setSessionToken(`sess-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);
                setHasStarted(true);
              }}
            >
              <Mic size={17} /> Start recording
            </button>
            <button className="btn btn-secondary" onClick={onQuit}>
              {question.quitLabel || (position > 1 || isFollowUp ? "End interview" : "Back")}
            </button>
          </div>
        </div>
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
          <h1 style={{ marginBottom: "12px", fontSize: "1.5rem" }}>{silent ? "Saving" : question.language && question.language !== "en" ? "Writing down what you said" : "Scoring your answer"}</h1>
          {!silent && !(question.language && question.language !== "en") && (
            <p>{recovering ? "The connection dropped. Your answer may still have been scored, so we are looking for it." : "Checking what you said, how you said it, and whether it answers the question."}</p>
          )}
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
            The microphone is not working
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
              timeLeftRef.current = duration;
            }}
          >
            Try again
          </button>
        </Motion.div>
      </div>
    );
  }

  if (silent) {
    return (
      <div className="speaking-page">
        <div className="card" style={{ width: "100%", maxWidth: 640 }}>
          <h1 style={{ fontSize: "1.5rem", lineHeight: 1.35, marginBottom: 28 }}>{question.text}</h1>
          {captureWarning && <Notice kind="warn" style={{ marginBottom: 18 }}>{captureWarning}</Notice>}
          <div className="row between">
            <span className="timer-pill" role="timer"><Clock size={16} aria-hidden="true" /> {formatTime(timeLeft)}</span>
            <button className="btn btn-secondary" onClick={endSessionNow}>Finish</button>
          </div>
        </div>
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
          background: "rgba(0,0,0,0.72)",
          color: "#fff",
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
          background: "rgba(0,0,0,0.72)",
          color: "#fff",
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
          {liveVad.speech_present ? "Hearing you" : "Listening"}
        </span>
      </div>
    </Motion.div>
  );

  return (
    <div className="speaking-page">
      {interrupted && elapsed < interrupt.after + 25 && (
        <div className="interrupt" role="alert">
          <span className="eyebrow">Interviewer</span>
          <p>{interrupt.text}</p>
        </div>
      )}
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
              <h2>{heading}</h2>
            </div>
            <p>{question.text}</p>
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
                  background: "var(--warning-soft)",
                  border: "1px solid var(--warning)",
                  color: "var(--text-primary)",
                  borderRadius: "10px",
                  padding: "12px 14px",
                  fontSize: "0.88rem",
                  overflow: "hidden",
                }}
              >
                <AlertTriangle size={18} color="var(--warning)" style={{ flexShrink: 0 }} />
                <span>{captureWarning}</span>
              </Motion.div>
            )}
          </AnimatePresence>

          {isVoiceMode ? (
            <div
              className="camera-container"
              style={{
                background: "var(--bg-elevated)",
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
                    ? "var(--success-soft)"
                    : "var(--accent-soft)",
                  border: liveVad.speech_present
                    ? "2px solid var(--success, #22c55e)"
                    : "2px solid var(--accent)",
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
                      : "var(--accent)"
                  }
                />
              </Motion.div>

              <h3 style={{ margin: 0, fontSize: "1.2rem", color: "var(--text-primary)" }}>
                {liveVad.speech_present ? "Hearing you" : "Start speaking when ready"}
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
                  <p>Camera is off</p>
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
              <span className="muted">Time left</span>
              <div className="timer-pill">
                <Clock size={16} />
                {formatTime(timeLeft)}
              </div>
            </div>

            {/* Only what is actually measured live. The score needs the whole
                answer, so no running "confidence" number is shown. */}
            <div className="signal-list" style={{ marginTop: 0 }}>
              <div className="signal-item">
                <div className="signal-label">
                  <Mic size={16} /> Speech recorded
                </div>
                <div className={`signal-value ${stats.everSpoke ? "positive" : "neutral"}`}>
                  {liveVad.speech_seconds.toFixed(1)}s
                </div>
              </div>

              {!isVoiceMode && (
                <>
                  <div className="signal-item">
                    <div className="signal-label">
                      <Eye size={16} /> Eye contact
                    </div>
                    <div
                      className={`signal-value ${
                        !cameraEnabled
                          ? "neutral"
                          : eyeContact === "Good"
                            ? "positive"
                            : "neutral"
                      }`}
                    >
                      {!cameraEnabled ? "Off" : VISIBLE_SIGNAL[eyeContact] || "Looking away"}
                    </div>
                  </div>

                  <div className="signal-item">
                    <div className="signal-label">
                      <Video size={16} /> Expression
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
                      {!cameraEnabled ? "Off" : VISIBLE_SIGNAL[expressiveness] || "Not detected"}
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
                >
                  {cameraEnabled ? <EyeOff size={18} /> : <Eye size={18} />}
                  {cameraEnabled ? "Hide" : "Camera"}
                </button>
              )}
              <button
                className="btn btn-primary"
                onClick={endSessionNow}
                              >
                <Square size={16} />
                Finish answer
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
                  chunks sent: {stats.chunksSent} ({stats.samplesRecorded} samples) · vad p=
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
