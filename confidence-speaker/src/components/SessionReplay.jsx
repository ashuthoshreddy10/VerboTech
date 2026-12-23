import { useEffect, useMemo, useRef, useState } from "react";
import { Play, Pause, RotateCcw, AudioLines } from "lucide-react";

/**
 * Plays the session back with the transcript highlighting in time.
 *
 * Hearing your own filler words is the moment the score stops being an
 * abstract number, so this is the highest-value part of the feedback screen.
 *
 * The audio is a Blob held in memory by the Feedback screen - the
 * server keeps no copy, and the object URL is revoked on unmount so the recording is not
 * pinned for the life of the document.
 */
function formatTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function SessionReplay({ blob, words, transcript, truncated }) {
  const audioRef = useRef(null);
  const rafRef = useRef(null);
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);

  // Creation and revocation are paired inside one effect and the source is
  // assigned imperatively.
  //
  // Splitting them (a useMemo that creates, an effect that revokes) breaks
  // under StrictMode's double-invoked effects: the simulated unmount revokes
  // the URL, the memo does not recompute, and the <audio> element is left
  // pointing at a dead blob - which shows up as ERR_FILE_NOT_FOUND. Revoking
  // still matters, since an un-revoked blob URL pins the whole recording in
  // memory for the lifetime of the document.
  useEffect(() => {
    const el = audioRef.current;
    if (!blob || !el) return undefined;

    const objectUrl = URL.createObjectURL(blob);
    el.src = objectUrl;

    return () => {
      el.removeAttribute("src");
      el.load(); // drop the decoded buffer before releasing the URL
      URL.revokeObjectURL(objectUrl);
    };
  }, [blob]);

  // requestAnimationFrame rather than timeupdate: the latter fires roughly
  // 4x/second, which makes word highlighting visibly lag the audio.
  // A function declaration (not useCallback) so the loop can reschedule
  // itself - a memoised arrow cannot reference itself before it is declared.
  function tick() {
    const el = audioRef.current;
    if (el && !el.paused) {
      setCurrentTime(el.currentTime);
      rafRef.current = requestAnimationFrame(tick);
    }
  }

  useEffect(() => () => cancelAnimationFrame(rafRef.current), []);

  const toggle = () => {
    const el = audioRef.current;
    if (!el) return;
    if (el.paused) {
      el.play();
      setPlaying(true);
      rafRef.current = requestAnimationFrame(tick);
    } else {
      el.pause();
      setPlaying(false);
      cancelAnimationFrame(rafRef.current);
    }
  };

  const restart = () => {
    const el = audioRef.current;
    if (!el) return;
    el.currentTime = 0;
    setCurrentTime(0);
    if (el.paused) toggle();
  };

  const seekTo = (seconds) => {
    const el = audioRef.current;
    if (!el) return;
    el.currentTime = seconds;
    setCurrentTime(seconds);
  };

  const activeIndex = useMemo(() => {
    if (!words?.length) return -1;
    // Linear scan is fine: a 90s answer is a couple of hundred words.
    for (let i = words.length - 1; i >= 0; i--) {
      if (currentTime >= words[i].start) return i;
    }
    return -1;
  }, [words, currentTime]);

  if (!blob) return null;

  const progress = duration > 0 ? (currentTime / duration) * 100 : 0;
  const hasWords = Boolean(words?.length);

  return (
    <div className="panel" style={{ gridColumn: "1 / -1" }}>
      <div className="panel-header">
        <AudioLines size={18} color="var(--text-secondary)" />
        <h2>Listen back</h2>
      </div>

      <audio
        ref={audioRef}
        preload="metadata"
        onLoadedMetadata={(e) => {
          const d = e.currentTarget.duration;
          // A WAV built from streamed frames can report Infinity until it is
          // fully buffered; fall back to the last word's end time.
          if (Number.isFinite(d)) setDuration(d);
          else if (hasWords) setDuration(words[words.length - 1].end);
        }}
        onEnded={() => {
          setPlaying(false);
          cancelAnimationFrame(rafRef.current);
        }}
      />

      <div style={{ display: "flex", alignItems: "center", gap: "12px", marginBottom: "14px" }}>
        <button
          onClick={toggle}
          aria-label={playing ? "Pause" : "Play"}
          style={{
            width: "44px",
            height: "44px",
            borderRadius: "50%",
            border: "none",
            cursor: "pointer",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            background: "var(--accent)",
            // --accent is white in this theme; white-on-white would hide the icon.
            color: "var(--bg-dark, #000)",
            flexShrink: 0,
          }}
        >
          {playing ? <Pause size={19} /> : <Play size={19} style={{ marginLeft: "2px" }} />}
        </button>

        <button
          onClick={restart}
          aria-label="Restart"
          title="Restart"
          style={{
            width: "34px",
            height: "34px",
            borderRadius: "50%",
            border: "1px solid var(--border-light, #27272a)",
            background: "transparent",
            color: "var(--text-secondary)",
            cursor: "pointer",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            flexShrink: 0,
          }}
        >
          <RotateCcw size={15} />
        </button>

        {/* Scrub bar */}
        <div
          onClick={(e) => {
            if (!duration) return;
            const rect = e.currentTarget.getBoundingClientRect();
            seekTo(((e.clientX - rect.left) / rect.width) * duration);
          }}
          style={{
            flex: 1,
            height: "8px",
            borderRadius: "4px",
            background: "rgba(148,163,184,0.2)",
            cursor: "pointer",
            position: "relative",
          }}
        >
          <div
            style={{
              width: `${Math.min(100, progress)}%`,
              height: "100%",
              borderRadius: "4px",
              background: "var(--accent)",
              transition: "width 60ms linear",
            }}
          />
        </div>

        <span
          style={{
            fontSize: "0.8rem",
            color: "var(--text-secondary)",
            fontVariantNumeric: "tabular-nums",
            flexShrink: 0,
          }}
        >
          {formatTime(currentTime)} / {formatTime(duration)}
        </span>
      </div>

      {/* Transcript: word-synced when timings exist, plain text otherwise. */}
      <div
        style={{
          lineHeight: 1.9,
          fontSize: "0.95rem",
          maxHeight: "180px",
          overflowY: "auto",
          padding: "12px 14px",
          borderRadius: "10px",
          background: "rgba(148,163,184,0.06)",
        }}
      >
        {hasWords ? (
          words.map((w, i) => {
            const isActive = i === activeIndex;
            // Whisper's per-word confidence is a useful signal in its own
            // right: a word it barely caught is often one that was mumbled.
            const unsure = (w.confidence ?? 1) < 0.5;
            return (
              <span
                key={`${w.start}-${i}`}
                onClick={() => seekTo(w.start)}
                title={unsure ? "Low recognition confidence - possibly unclear" : undefined}
                style={{
                  cursor: "pointer",
                  padding: "1px 2px",
                  borderRadius: "3px",
                  background: isActive ? "var(--accent)" : "transparent",
                  color: isActive
                    ? "var(--bg-dark, #000)"
                    : unsure
                      ? "var(--warning, #f59e0b)"
                      : "var(--text-primary)",
                  textDecoration: unsure && !isActive ? "underline dotted" : "none",
                  transition: "background 80ms linear",
                }}
              >
                {w.word}{" "}
              </span>
            );
          })
        ) : (
          <span style={{ color: "var(--text-secondary)" }}>
            {transcript || "No transcript available for this session."}
          </span>
        )}
      </div>

      <p style={{ margin: "10px 0 0", fontSize: "0.75rem", color: "var(--text-tertiary)" }}>
        {truncated
          ? "This take was long enough that only the first few minutes are replayable. "
          : ""}
        This recording is only in this browser tab. Our server scores the audio and keeps no copy.
      </p>
    </div>
  );
}
