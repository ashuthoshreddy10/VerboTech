import { Flame, Trophy, CalendarCheck } from "lucide-react";

/**
 * The habit signal. Renders the current streak, whether today is already
 * banked, and the personal best.
 *
 * The flame is deliberately grey until the streak is actually alive - a
 * permanently lit badge stops carrying information, and the whole point of
 * the mechanic is that the state is worth protecting.
 */
export function StreakBadge({ streak, compact = false }) {
  if (!streak) return null;

  const current = streak.current_streak ?? 0;
  const longest = streak.longest_streak ?? 0;
  const practicedToday = Boolean(streak.practiced_today);
  const alive = current > 0;

  const flameColor = alive ? "var(--warning, #f59e0b)" : "var(--text-tertiary, #71717a)";

  if (compact) {
    return (
      <div
        title={
          practicedToday
            ? "Practised today - streak is safe"
            : alive
              ? "Practise today to keep your streak"
              : "Start a streak by practising today"
        }
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: "6px",
          padding: "4px 10px",
          borderRadius: "99px",
          background: alive ? "rgba(245, 158, 11, 0.12)" : "rgba(113, 113, 122, 0.12)",
          border: `1px solid ${alive ? "rgba(245,158,11,0.4)" : "rgba(113,113,122,0.3)"}`,
          fontSize: "0.85rem",
          fontWeight: 600,
          color: alive ? "var(--warning, #f59e0b)" : "var(--text-tertiary, #71717a)",
        }}
      >
        <Flame size={14} color={flameColor} />
        {current}
      </div>
    );
  }

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: "18px",
        padding: "16px 20px",
        borderRadius: "14px",
        background: "var(--surface, #18181b)",
        border: "1px solid var(--border-light, #27272a)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
        <Flame size={28} color={flameColor} />
        <div>
          <div style={{ fontSize: "1.6rem", fontWeight: 700, lineHeight: 1 }}>{current}</div>
          <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}>
            day{current === 1 ? "" : "s"}
          </div>
        </div>
      </div>

      <div style={{ width: "1px", alignSelf: "stretch", background: "var(--border-light, #27272a)" }} />

      <div style={{ display: "flex", flexDirection: "column", gap: "6px", fontSize: "0.82rem" }}>
        <span
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: "6px",
            color: practicedToday ? "var(--success, #22c55e)" : "var(--text-secondary)",
          }}
        >
          <CalendarCheck size={14} />
          {practicedToday ? "Practised today" : "Not practised today"}
        </span>
        <span
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: "6px",
            color: "var(--text-secondary)",
          }}
        >
          <Trophy size={14} />
          Best: {longest} day{longest === 1 ? "" : "s"}
        </span>
      </div>
    </div>
  );
}

/**
 * Post-session streak result, shown on the Feedback screen.
 *
 * Distinguishes three outcomes that a single number cannot: the streak grew,
 * it was already banked today, or it lapsed and restarted. Celebrating a
 * restart as though it were progress is how a streak mechanic loses trust.
 */
export function StreakResult({ streak }) {
  if (!streak) return null;

  const current = streak.current_streak ?? 0;
  const resetFrom = streak.reset_from;
  const extended = Boolean(streak.extended_today);
  const alreadyToday = Boolean(streak.already_practiced_today);

  let headline;
  let detail;
  let tone = "var(--warning, #f59e0b)";

  if (resetFrom) {
    headline = "Streak restarted";
    detail = `Your ${resetFrom}-day streak lapsed. You're back on day 1 - practise tomorrow to build it again.`;
    tone = "var(--text-secondary)";
  } else if (alreadyToday) {
    headline = `${current}-day streak`;
    detail = "Already banked today. Extra practice still sharpens the score.";
  } else if (extended) {
    headline = `${current}-day streak`;
    detail =
      current === 1
        ? "Day one. Come back tomorrow to make it two."
        : "Extended today. Keep it going tomorrow.";
  } else {
    return null;
  }

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: "14px",
        padding: "14px 18px",
        borderRadius: "12px",
        background: resetFrom ? "rgba(113,113,122,0.10)" : "rgba(245, 158, 11, 0.10)",
        border: `1px solid ${resetFrom ? "rgba(113,113,122,0.3)" : "rgba(245,158,11,0.35)"}`,
        marginBottom: "20px",
      }}
    >
      <Flame size={26} color={tone} />
      <div>
        <div style={{ fontWeight: 700, color: tone }}>{headline}</div>
        <div style={{ fontSize: "0.85rem", color: "var(--text-secondary)", marginTop: "2px" }}>
          {detail}
        </div>
      </div>
    </div>
  );
}
