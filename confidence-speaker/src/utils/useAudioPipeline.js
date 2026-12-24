import { useCallback, useEffect, useRef, useState } from "react";
import { buildWebSocketUrl } from "../config";
import { getCurrentIdToken, utcOffsetMinutes } from "./apiClient";
import { getWorkletUrl, WORKLET_PROCESSOR_NAME } from "./audio/captureWorklet";
import {
  FRAME_SAMPLES,
  PcmResampler,
  TARGET_SAMPLE_RATE,
  dbfsToMeter,
  rmsDbfs,
} from "./audio/pcmResampler";
import { MAX_REPLAY_BYTES, encodeWav } from "./audio/wavEncoder";

/**
 * Owns the entire capture path: microphone -> AudioContext -> 16 kHz PCM ->
 * WebSocket. Exactly one AudioContext and one MediaStreamAudioSourceNode exist
 * per session.
 *
 * That single-owner rule is the fix for the original "voice is not detected"
 * failure. The old code built two AudioContexts over the same MediaStream (one
 * at the hardware rate for the level meter, one pinned to 16 kHz for the
 * stream). Chrome routes a MediaStream to one source node reliably; the second
 * node - the one feeding the WebSocket - produced digital silence, so every
 * frame that reached Silero was zeros and `speech_present` never flipped true.
 */

export const PIPELINE_STATES = {
  IDLE: "idle",
  REQUESTING_PERMISSION: "requesting-permission",
  CONNECTING: "connecting",
  STREAMING: "streaming",
  FINALIZING: "finalizing",
  ERROR: "error",
  CLOSED: "closed",
};

const SOCKET_STATES = {
  DISCONNECTED: "disconnected",
  CONNECTING: "connecting",
  CONNECTED: "connected",
  RECONNECTING: "reconnecting",
  FAILED: "failed",
};

const MIC_CONSTRAINTS = {
  audio: {
    channelCount: { ideal: 1 },
    // Browser DSP helps far more than it hurts for interview-style speech in a
    // room; VAD thresholds on the server are tuned against processed audio.
    echoCancellation: { ideal: true },
    noiseSuppression: { ideal: true },
    autoGainControl: { ideal: true },
  },
  video: false,
};

// Server frames that are progress/keep-alive signals, never a final verdict.
const CONTROL_MESSAGE_TYPES = new Set([
  "ready",
  "hello_ack",
  "heartbeat",
  "pong",
  "live_vad",
  "analysis_started",
]);

const MAX_RECONNECT_ATTEMPTS = 5;
const FINALIZE_TIMEOUT_MS = 45000;
// How long "finish" waits for a dropped connection to come back.
const RECONNECT_WAIT_MS = 20000;
// Kept audio is sent again a second at a time.
const RESEND_SAMPLES = TARGET_SAMPLE_RATE;
const SILENCE_METER_FLOOR_DB = -55;

// Matches the server's WS_CLOSE_UNAUTHORIZED / WS_CLOSE_RATE_LIMITED in
// main.py - both are terminal for this connection attempt, since retrying
// immediately with the same (or an equally invalid) token would just repeat
// the rejection.
const WS_CLOSE_UNAUTHORIZED = 4401;
const WS_CLOSE_RATE_LIMITED = 4429;
const WS_CLOSE_CONSENT_REQUIRED = 4403;
const WS_CLOSE_NOT_INVITED = 4410;

const REJECTIONS = {
  [WS_CLOSE_UNAUTHORIZED]: {
    status: "unauthorized",
    message: "Your session has expired. Please sign in again.",
  },
  [WS_CLOSE_RATE_LIMITED]: {
    status: "rate_limited",
    message: "Too many active practice sessions. Close another tab and try again.",
  },
  [WS_CLOSE_CONSENT_REQUIRED]: {
    status: "consent_required",
    message: "Please reload the page and accept the privacy notice before recording.",
  },
  [WS_CLOSE_NOT_INVITED]: {
    status: "not_invited",
    message: "Your access to the trial has ended, so this answer cannot be scored.",
  },
};

function permissionErrorMessage(err) {
  switch (err?.name) {
    case "NotAllowedError":
    case "PermissionDeniedError":
      return "Microphone access was blocked. Allow it in your browser's site settings and start again.";
    case "NotFoundError":
    case "DevicesNotFoundError":
      return "No microphone was found. Connect an input device and retry.";
    case "NotReadableError":
    case "TrackStartError":
      return "Your microphone is in use by another application. Close it and retry.";
    case "OverconstrainedError":
      return "The selected microphone does not support the required settings.";
    case "SecurityError":
      return "Microphone capture requires a secure context (https:// or localhost).";
    default:
      return err?.message || "Microphone could not be started.";
  }
}

export function useAudioPipeline({ enabled, sessionId, mode = "video" }) {
  const [pipelineState, setPipelineState] = useState(PIPELINE_STATES.IDLE);
  const [socketState, setSocketState] = useState(SOCKET_STATES.DISCONNECTED);
  const [errorMessage, setErrorMessage] = useState(null);
  const [liveVad, setLiveVad] = useState({
    speech_present: false,
    status: "listening",
    prob: 0,
    speech_seconds: 0,
  });
  const [inputLevel, setInputLevel] = useState(0);
  const [stats, setStats] = useState({
    chunksSent: 0,
    samplesRecorded: 0,
    contextSampleRate: 0,
    usingWorklet: false,
    everSpoke: false,
    pauseCount: 0,
  });

  // Mutable transport/graph handles. Kept in refs so re-renders never restart
  // the capture graph.
  const wsRef = useRef(null);
  const streamRef = useRef(null);
  const audioCtxRef = useRef(null);
  const sourceRef = useRef(null);
  const nodeRef = useRef(null);
  const sinkRef = useRef(null);
  const resamplerRef = useRef(null);
  const teardownRef = useRef(false);
  const reconnectAttemptsRef = useRef(0);
  const reconnectTimerRef = useRef(null);
  const finalizeResolveRef = useRef(null);
  const finalizeTimerRef = useRef(null);
  // The server refused this account. Trying again would only repeat it.
  const rejectedRef = useRef(null);

  const statsRef = useRef({
    chunksSent: 0,
    samplesRecorded: 0,
    contextSampleRate: 0,
    usingWorklet: false,
    everSpoke: false,
    pauseCount: 0,
  });
  const lastSpeakingRef = useRef(false);
  const lastStatsFlushRef = useRef(0);

  // A copy of the captured audio, kept in memory so the user can play their
  // own take back on the Feedback screen. Never uploaded - see wavEncoder.js.
  const recordingRef = useRef([]);
  const recordingBytesRef = useRef(0);
  const recordingTruncatedRef = useRef(false);

  const flushStats = useCallback((force = false) => {
    const now = performance.now();
    if (!force && now - lastStatsFlushRef.current < 250) return;
    lastStatsFlushRef.current = now;
    setStats({ ...statsRef.current });
  }, []);

  /* ------------------------------------------------------------- transport */

  const sendJson = useCallback((payload) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
      return true;
    }
    return false;
  }, []);

  const handleServerMessage = useCallback((raw) => {
    let data;
    try {
      data = JSON.parse(raw);
    } catch {
      return;
    }

    if (data.type === "live_vad") {
      const speaking = Boolean(data.speech_present);
      if (speaking && !lastSpeakingRef.current) {
        statsRef.current.everSpoke = true;
      } else if (!speaking && lastSpeakingRef.current) {
        statsRef.current.pauseCount += 1;
      }
      lastSpeakingRef.current = speaking;
      flushStats(true);

      setLiveVad({
        speech_present: speaking,
        status: data.status || (speaking ? "speaking" : "listening"),
        prob: data.prob ?? 0,
        speech_seconds: data.speech_seconds ?? 0,
      });
      return;
    }

    if (data.type === "hello_ack" || data.type === "ready") {
      // Not when the socket opens: a server that accepts and then fails would
      // be tried again for ever.
      if (data.type === "hello_ack") reconnectAttemptsRef.current = 0;
      if (data.vad_model_loaded === false) {
        setErrorMessage(
          "Speech detection is running in reduced-accuracy mode on the server."
        );
      }
      return;
    }

    // Every non-terminal frame must be listed here. Treating an unrecognised
    // control frame as the result would resolve finishSession() with a payload
    // that has no `valid` field, which renders as "Insufficient Speech" even
    // when the server went on to score the session successfully.
    if (CONTROL_MESSAGE_TYPES.has(data.type)) return;

    // The terminal analysis payload is the only message carrying a verdict.
    if (finalizeResolveRef.current) {
      const resolve = finalizeResolveRef.current;
      finalizeResolveRef.current = null;
      clearTimeout(finalizeTimerRef.current);
      resolve(data);
    }
  }, [flushStats]);

  const closeSocket = useCallback((code = 1000, reason = "client closing") => {
    const ws = wsRef.current;
    wsRef.current = null;
    if (!ws) return;
    ws.onmessage = null;
    ws.onopen = null;
    ws.onerror = null;
    ws.onclose = null;
    // CONNECTING sockets must still be closed or they leak once they open.
    if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
      try {
        ws.close(code, reason);
      } catch {
        /* already closing */
      }
    }
  }, []);

  // Reconnection re-enters this callback from its own `onclose` handler, so the
  // latest instance is kept in a ref instead of being captured recursively.
  const connectSocketRef = useRef(null);

  /**
   * Send everything recorded so far. The server starts every connection with an
   * empty recording, so without this an answer interrupted by a dropped
   * connection would be scored on its second half alone.
   */
  const resendRecording = useCallback((ws) => {
    let block = [];
    let size = 0;
    const flush = () => {
      if (!size) return;
      const joined = new Float32Array(size);
      let at = 0;
      for (const part of block) {
        joined.set(part, at);
        at += part.length;
      }
      ws.send(joined.buffer);
      block = [];
      size = 0;
    };
    for (const part of recordingRef.current) {
      block.push(part);
      size += part.length;
      if (size >= RESEND_SAMPLES) flush();
    }
    flush();
  }, []);

  const connectSocket = useCallback(async () => {
    if (teardownRef.current) return;

    // Fetched before the socket even opens: the first message the server
    // will accept is the authenticated `hello`, so there is no point opening
    // the connection at all without a token in hand.
    const idToken = await getCurrentIdToken();
    if (teardownRef.current) return; // teardown may have run during the await
    if (!idToken) {
      setSocketState(SOCKET_STATES.FAILED);
      setErrorMessage("You are not signed in. Please sign in again to start a session.");
      return;
    }

    const url = buildWebSocketUrl(`/ws/stream/${encodeURIComponent(sessionId)}`);
    setSocketState(
      reconnectAttemptsRef.current > 0
        ? SOCKET_STATES.RECONNECTING
        : SOCKET_STATES.CONNECTING
    );

    let ws;
    try {
      ws = new WebSocket(url);
    } catch (err) {
      setSocketState(SOCKET_STATES.FAILED);
      setErrorMessage(`Could not open the analysis stream: ${err.message}`);
      return;
    }
    // Without this, binary frames arrive as Blobs and any read path breaks.
    ws.binaryType = "arraybuffer";
    wsRef.current = ws;

    ws.onopen = () => {
      if (teardownRef.current) {
        closeSocket();
        return;
      }
      setSocketState(SOCKET_STATES.CONNECTED);
      setErrorMessage(null);
      // The server treats this first message as the auth handshake: it must
      // carry id_token, or the connection is closed before anything else is
      // processed. See docs/security.md.
      sendJson({
        type: "hello",
        id_token: idToken,
        sample_rate: TARGET_SAMPLE_RATE,
        format: "f32",
        channels: 1,
        frame_samples: FRAME_SAMPLES,
        mode,
        // Lets the server resolve the streak against this user's local
        // midnight rather than the server's own.
        tz_offset: utcOffsetMinutes(),
      });
      resendRecording(ws);
    };

    ws.onmessage = (event) => handleServerMessage(event.data);

    // No `onerror`: `onclose` always follows, and handles both.

    ws.onclose = (event) => {
      if (wsRef.current === ws) wsRef.current = null;
      if (teardownRef.current) {
        setSocketState(SOCKET_STATES.DISCONNECTED);
        return;
      }

      const rejection = REJECTIONS[event.code];
      if (rejection) {
        // Retrying immediately would just repeat the same rejection - the
        // token was invalid/expired, or this account already has too many
        // sessions running. No auto-reconnect for any of these.
        rejectedRef.current = rejection.status;
        setSocketState(SOCKET_STATES.FAILED);
        if (finalizeResolveRef.current) {
          const resolve = finalizeResolveRef.current;
          finalizeResolveRef.current = null;
          clearTimeout(finalizeTimerRef.current);
          resolve({
            valid: false,
            communication_score: null,
            status: rejection.status,
          });
        } else {
          setErrorMessage(rejection.message);
        }
        return;
      }

      // A clean close after `finish` is expected; anything else is a drop.
      if (event.code === 1000 && !finalizeResolveRef.current) {
        setSocketState(SOCKET_STATES.DISCONNECTED);
        return;
      }
      if (finalizeResolveRef.current) {
        const resolve = finalizeResolveRef.current;
        finalizeResolveRef.current = null;
        clearTimeout(finalizeTimerRef.current);
        resolve({
          valid: false,
          communication_score: null,
          status: "connection_lost",
        });
        return;
      }
      if (reconnectAttemptsRef.current < MAX_RECONNECT_ATTEMPTS) {
        const attempt = ++reconnectAttemptsRef.current;
        const delay = Math.min(500 * 2 ** (attempt - 1), 8000);
        setSocketState(SOCKET_STATES.RECONNECTING);
        reconnectTimerRef.current = setTimeout(
          () => connectSocketRef.current?.(),
          delay
        );
      } else {
        setSocketState(SOCKET_STATES.FAILED);
        setErrorMessage(
          "The connection has not come back. Your answer is still being recorded here. When you finish, we will try to send it once more."
        );
      }
    };
  }, [sessionId, mode, sendJson, handleServerMessage, closeSocket, resendRecording]);

  /* ---------------------------------------------------------- audio frames */

  const emitPcm = useCallback(
    (pcm, rms) => {
      const ws = wsRef.current;
      const db = rms !== undefined ? (rms <= 1e-9 ? -120 : 20 * Math.log10(rms)) : rmsDbfs(pcm);
      setInputLevel(dbfsToMeter(db));

      // Retain a copy for replay before the buffer is transferred to the
      // socket. `pcm.buffer` is neutered by send(), so this must come first.
      if (recordingBytesRef.current < MAX_REPLAY_BYTES) {
        recordingRef.current.push(pcm.slice());
        recordingBytesRef.current += pcm.byteLength;
      } else if (!recordingTruncatedRef.current) {
        recordingTruncatedRef.current = true;
        console.warn("Replay buffer full; the rest of this session will not be replayable.");
      }

      // The recording's own clock, which runs on while disconnected.
      statsRef.current.samplesRecorded += pcm.length;
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        flushStats();
        return;
      }
      // `pcm` is already a private copy; send its buffer directly.
      ws.send(pcm.buffer);

      statsRef.current.chunksSent += 1;
      statsRef.current.contextSampleRate = audioCtxRef.current?.sampleRate || 0;
      flushStats();
    },
    [flushStats]
  );

  /* ---------------------------------------------------------------- start */

  useEffect(() => {
    if (!enabled) return undefined;

    teardownRef.current = false;
    // Reconnect timers call through this ref so they always reach the current
    // closure rather than one captured before the last re-render.
    connectSocketRef.current = connectSocket;
    reconnectAttemptsRef.current = 0;
    rejectedRef.current = null;
    let cancelled = false;

    const start = async () => {
      setPipelineState(PIPELINE_STATES.REQUESTING_PERMISSION);
      setErrorMessage(null);

      if (!navigator.mediaDevices?.getUserMedia) {
        setPipelineState(PIPELINE_STATES.ERROR);
        setErrorMessage(
          "This browser cannot capture audio. Use a recent Chrome, Edge, Firefox or Safari over https://."
        );
        return;
      }

      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia(MIC_CONSTRAINTS);
      } catch (err) {
        if (cancelled) return;
        setPipelineState(PIPELINE_STATES.ERROR);
        setErrorMessage(permissionErrorMessage(err));
        return;
      }

      // React 18/19 StrictMode runs effects twice in development; the cleanup
      // for the first run fires while this await is still pending, so the
      // stream we just opened must be released here or the mic stays hot.
      if (cancelled || teardownRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      stream.getAudioTracks().forEach((track) => {
        // Unplugged, or permission taken away, while recording.
        track.onended = () => {
          if (!teardownRef.current) {
            setErrorMessage("The microphone was disconnected. Finish now to have what you said so far scored.");
          }
        };
      });

      setPipelineState(PIPELINE_STATES.CONNECTING);
      connectSocket();

      const Ctx = window.AudioContext || window.webkitAudioContext;
      // No `sampleRate` override: the context runs at the device rate and the
      // worklet resamples. Pinning 16 kHz here is what silenced the old graph.
      const audioContext = new Ctx({ latencyHint: "interactive" });
      audioCtxRef.current = audioContext;
      statsRef.current.contextSampleRate = audioContext.sampleRate;

      if (audioContext.state === "suspended") {
        try {
          await audioContext.resume();
        } catch {
          /* resumed again on the next user gesture below */
        }
      }
      if (cancelled || teardownRef.current) return;

      const source = audioContext.createMediaStreamSource(stream);
      sourceRef.current = source;

      // A muted sink keeps the graph pulling without echoing the mic to the
      // speakers. ScriptProcessorNode in particular emits nothing unless its
      // output is connected to something.
      const sink = audioContext.createGain();
      sink.gain.value = 0;
      sink.connect(audioContext.destination);
      sinkRef.current = sink;

      let usingWorklet = false;
      if (audioContext.audioWorklet) {
        try {
          await audioContext.audioWorklet.addModule(getWorkletUrl());
          if (cancelled || teardownRef.current) return;

          const node = new AudioWorkletNode(audioContext, WORKLET_PROCESSOR_NAME, {
            numberOfInputs: 1,
            numberOfOutputs: 1,
            channelCount: 1,
            processorOptions: { framesPerChunk: 2 },
          });
          node.port.onmessage = (event) => {
            const msg = event.data;
            if (msg?.type === "chunk") {
              emitPcm(new Float32Array(msg.pcm), msg.rms);
            }
          };
          source.connect(node);
          node.connect(sink);
          nodeRef.current = node;
          usingWorklet = true;
        } catch (err) {
          console.warn("AudioWorklet unavailable, falling back to ScriptProcessor", err);
        }
      }

      if (!usingWorklet) {
        // Deprecated but universally supported; resampling runs on the main
        // thread in this path.
        const processor = audioContext.createScriptProcessor(4096, 1, 1);
        const resampler = new PcmResampler(audioContext.sampleRate, 2);
        resamplerRef.current = resampler;
        processor.onaudioprocess = (event) => {
          const input = event.inputBuffer.getChannelData(0);
          // Copy: the AudioBuffer is recycled by the next callback.
          const chunks = resampler.push(new Float32Array(input));
          for (const chunk of chunks) emitPcm(chunk);
        };
        source.connect(processor);
        processor.connect(sink);
        nodeRef.current = processor;
      }

      statsRef.current.usingWorklet = usingWorklet;
      flushStats(true);

      if (cancelled || teardownRef.current) return;
      setPipelineState(PIPELINE_STATES.STREAMING);
    };

    start();

    return () => {
      cancelled = true;
      teardownRef.current = true;

      clearTimeout(reconnectTimerRef.current);
      clearTimeout(finalizeTimerRef.current);

      const node = nodeRef.current;
      if (node) {
        if (node.port) {
          node.port.postMessage({ type: "stop" });
          node.port.onmessage = null;
        }
        if ("onaudioprocess" in node) node.onaudioprocess = null;
        try {
          node.disconnect();
        } catch {
          /* already detached */
        }
        nodeRef.current = null;
      }

      try {
        sourceRef.current?.disconnect();
      } catch {
        /* already detached */
      }
      sourceRef.current = null;

      try {
        sinkRef.current?.disconnect();
      } catch {
        /* already detached */
      }
      sinkRef.current = null;

      const ctx = audioCtxRef.current;
      audioCtxRef.current = null;
      if (ctx && ctx.state !== "closed") ctx.close().catch(() => {});

      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;

      // Several MB of retained audio; drop it rather than let it outlive the
      // session that produced it.
      recordingRef.current = [];
      recordingBytesRef.current = 0;
      recordingTruncatedRef.current = false;

      closeSocket(1000, "component unmounted");
      setPipelineState(PIPELINE_STATES.CLOSED);
      setSocketState(SOCKET_STATES.DISCONNECTED);
      setInputLevel(0);
    };
  }, [enabled, sessionId, connectSocket, closeSocket, emitPcm, flushStats]);

  /* -------------------------------------------------------------- finalize */

  /** Resolves true once connected, false if that does not happen in time. */
  const waitForConnection = useCallback(async () => {
    const isOpen = () => wsRef.current?.readyState === WebSocket.OPEN;
    const until = Date.now() + RECONNECT_WAIT_MS;
    if (!isOpen() && !rejectedRef.current && reconnectAttemptsRef.current >= MAX_RECONNECT_ATTEMPTS) {
      reconnectAttemptsRef.current = MAX_RECONNECT_ATTEMPTS - 1;
      connectSocketRef.current?.();
    }
    while (!isOpen() && !teardownRef.current && !rejectedRef.current && Date.now() < until) {
      await new Promise((resolve) => setTimeout(resolve, 150));
    }
    return isOpen();
  }, []);

  const finishSession = useCallback(
    async ({
      user_id: userId,
      is_onboarding: isOnboarding,
      mode: sessionMode,
      question_prompt: questionPrompt,
      session_meta: sessionMeta,
      language,
    } = {}) => {
      setPipelineState(PIPELINE_STATES.FINALIZING);

      // Stop feeding the socket so the server's buffer matches what was heard.
      const node = nodeRef.current;
      if (node?.port) node.port.postMessage({ type: "stop" });
      if (node && "onaudioprocess" in node) node.onaudioprocess = null;

      if (!(await waitForConnection())) {
        return { valid: false, communication_score: null, status: rejectedRef.current || "socket_closed" };
      }

      return new Promise((resolve) => {
        finalizeResolveRef.current = resolve;
        finalizeTimerRef.current = setTimeout(() => {
          if (finalizeResolveRef.current) {
            finalizeResolveRef.current = null;
            resolve({
              valid: false,
              communication_score: null,
              status: "timeout",
            });
          }
          // The multilingual model may have to be loaded first.
        }, language && language !== "en" ? 4 * FINALIZE_TIMEOUT_MS : FINALIZE_TIMEOUT_MS);

        sendJson({
          type: "finish",
          action: "finish",
          user_id: userId || "anonymous",
          is_onboarding: Boolean(isOnboarding),
          mode: sessionMode || mode,
          // Scored against this; without it the backend can only judge delivery.
          question_prompt: questionPrompt || "",
          // Labels for the stored report; the server scores without them.
          session_meta: sessionMeta || null,
          language: language || "en",
        });
      });
    },
    [sendJson, mode, waitForConnection]
  );

  const sendVisionTensors = useCallback(
    (tensorArray) => {
      sendJson({ type: "tensor", data: tensorArray });
    },
    [sendJson]
  );

  /** True once the input meter has ever risen above the noise floor. */
  const micHasSignal = inputLevel > dbfsToMeter(SILENCE_METER_FLOOR_DB);

  /**
   * The completed take as a playable WAV, or null if nothing was captured.
   *
   * The caller owns the returned Blob and the object URL it makes from it -
   * an un-revoked blob URL pins the whole recording in memory for the life of
   * the document.
   */
  const getRecording = useCallback(() => {
    const blob = encodeWav(recordingRef.current, TARGET_SAMPLE_RATE);
    if (!blob) return null;
    return {
      blob,
      durationSeconds: recordingBytesRef.current / (TARGET_SAMPLE_RATE * 4),
      truncated: recordingTruncatedRef.current,
    };
  }, []);

  return {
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
  };
}
