import { useEffect, useRef, useState } from "react";
import { motion as Motion } from "framer-motion";
import { MessagesSquare } from "lucide-react";

import { fetchFollowUpQuestion } from "../utils/apiClient";

/**
 * The pause between answering and being asked the follow-up.
 *
 * This screen owns exactly one billed LLM call, so the request is guarded by a
 * ref rather than an `isMounted` flag: StrictMode double-invokes effects in
 * development, and a flag that only gates the setState still fires - and pays
 * for - two requests.
 *
 * When no question comes back the interview simply ends. That is a normal
 * outcome (the model was unreachable, or there was nothing to probe), not an
 * error worth showing the user.
 */
export default function FollowUpInterlude({ round, situation, onQuestion, onSkip }) {
  const [tooSlow, setTooSlow] = useState(false);
  const requestRef = useRef(null);

  useEffect(() => {
    // The promise is cached rather than a "already requested" boolean, and
    // every run subscribes to it. Guarding with a boolean plus an `isMounted`
    // flag deadlocks here: StrictMode tears the first run down before the
    // reply lands, the second run is blocked by the guard, and the only
    // in-flight request resolves into a closure that has been disabled - so
    // the interstitial hangs forever on a request that actually succeeded.
    if (!requestRef.current) {
      requestRef.current = fetchFollowUpQuestion({
        questionPrompt: round?.scenarioTitle || situation?.text || "",
        transcript: round?.transcript || "",
        mode: round?.mode || situation?.mode || "video",
        relevance: round?.metrics?.relevance?.relevance_score ?? null,
      });
    }

    let active = true;
    requestRef.current.then((question) => {
      if (!active) return;
      if (question) onQuestion(question);
      else onSkip();
    });

    return () => {
      active = false;
    };
  }, [round, situation, onQuestion, onSkip]);

  // Reassurance if the model is being slow; the request itself is capped
  // server-side, so this only ever precedes a resolution.
  useEffect(() => {
    const timer = setTimeout(() => setTooSlow(true), 4000);
    return () => clearTimeout(timer);
  }, []);

  return (
    <div className="speaking-page">
      <Motion.div
        className="card"
        initial={{ opacity: 0, scale: 0.96 }}
        animate={{ opacity: 1, scale: 1 }}
        style={{ maxWidth: "520px", textAlign: "center" }}
      >
        <Motion.div
          animate={{ scale: [1, 1.08, 1] }}
          transition={{ repeat: Infinity, duration: 1.6, ease: "easeInOut" }}
          style={{
            width: "72px",
            height: "72px",
            borderRadius: "50%",
            margin: "0 auto 22px",
            background: "rgba(99, 102, 241, 0.12)",
            border: "2px solid var(--accent, #6366f1)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <MessagesSquare size={30} color="var(--accent, #6366f1)" />
        </Motion.div>

        <h1 style={{ marginBottom: "12px", fontSize: "1.6rem" }}>
          The interviewer is considering your answer…
        </h1>
        <p style={{ color: "var(--text-secondary)" }}>
          They are about to follow up on what you just said.
        </p>

        {tooSlow && (
          <Motion.p
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            style={{ marginTop: "18px", fontSize: "0.85rem", color: "var(--text-tertiary)" }}
          >
            Still thinking — this takes a moment.
          </Motion.p>
        )}
      </Motion.div>
    </div>
  );
}
