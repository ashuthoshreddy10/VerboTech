import { useCallback, useEffect, useState } from "react";
import { Bell, BellOff, BellRing, Loader2 } from "lucide-react";

import {
  fetchPushStatus,
  permissionState,
  pushIsSupported,
  sendTestNotification,
  subscribeToPush,
  unsubscribeFromPush,
} from "../utils/pushNotifications";

/**
 * Opt-in control for evening streak reminders.
 *
 * Deliberately a control the user presses, not a prompt on load. A permission
 * request fired before someone knows what the app does is the fastest route
 * to a permanent block - and once blocked, the browser never asks again, so
 * there is no recovering that user through the UI.
 */
export function ReminderToggle({ streak }) {
  const [supported] = useState(() => pushIsSupported());
  const [permission, setPermission] = useState(() => permissionState());
  const [devices, setDevices] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);

  const refresh = useCallback(async () => {
    try {
      const status = await fetchPushStatus();
      setDevices(status.subscribed_devices);
      if (!status.configured) setMessage("Reminders are not configured on this server.");
    } catch {
      setDevices(null);
    }
  }, []);

  useEffect(() => {
    if (!supported) return;
    refresh();
  }, [supported, refresh]);

  if (!supported) return null;

  const enabled = permission === "granted" && devices > 0;

  const handleEnable = async () => {
    setBusy(true);
    setMessage(null);
    try {
      const result = await subscribeToPush();
      setPermission(permissionState());
      if (result.ok) {
        await refresh();
        setMessage("Reminders on. You'll get a nudge in the evening if your streak is at risk.");
      } else if (result.reason === "denied") {
        setMessage(
          "Notifications are blocked for this site. You'll need to re-allow them in your browser's site settings."
        );
      } else if (result.reason === "not_configured") {
        setMessage("Reminders are not configured on this server.");
      } else if (result.reason === "dismissed") {
        setMessage("No problem - you can turn reminders on any time.");
      } else {
        setMessage("Could not enable reminders. Please try again.");
      }
    } catch (err) {
      console.error("Enabling reminders failed:", err);
      setMessage("Could not enable reminders. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const handleDisable = async () => {
    setBusy(true);
    setMessage(null);
    try {
      await unsubscribeFromPush();
      await refresh();
      setMessage("Reminders off.");
    } catch (err) {
      console.error("Disabling reminders failed:", err);
    } finally {
      setBusy(false);
    }
  };

  const handleTest = async () => {
    setBusy(true);
    const result = await sendTestNotification();
    setMessage(
      result.ok ? "Test notification sent." : "Could not send a test notification."
    );
    setBusy(false);
  };

  const atRisk = streak?.current_streak > 0 && !streak?.practiced_today;

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: "12px",
        flexWrap: "wrap",
        padding: "12px 16px",
        borderRadius: "12px",
        border: "1px solid var(--border-light, #27272a)",
        background: "var(--bg-elevated, #111)",
      }}
    >
      {enabled ? (
        <BellRing size={18} color="var(--success, #1dd1a1)" />
      ) : (
        <Bell size={18} color="var(--text-secondary)" />
      )}

      <div style={{ flex: 1, minWidth: "200px" }}>
        <div style={{ fontSize: "0.9rem", fontWeight: 600 }}>
          {enabled ? "Evening reminders on" : "Evening reminders"}
        </div>
        <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)", marginTop: "2px" }}>
          {message ||
            (enabled
              ? `Watching ${devices} device${devices === 1 ? "" : "s"}.${
                  atRisk ? " Your streak is at risk today." : ""
                }`
              : "Get a nudge if your streak is about to lapse.")}
        </div>
      </div>

      {busy ? (
        <Loader2 size={18} className="spin" color="var(--text-secondary)" />
      ) : enabled ? (
        <div style={{ display: "flex", gap: "8px" }}>
          <button className="btn btn-secondary" onClick={handleTest} style={{ padding: "6px 12px", fontSize: "0.8rem" }}>
            Test
          </button>
          <button
            className="btn btn-secondary"
            onClick={handleDisable}
            style={{ padding: "6px 12px", fontSize: "0.8rem" }}
            aria-label="Turn off reminders"
          >
            <BellOff size={14} /> Off
          </button>
        </div>
      ) : (
        <button
          className="btn btn-primary"
          onClick={handleEnable}
          disabled={permission === "denied"}
          style={{ padding: "8px 16px", fontSize: "0.85rem" }}
        >
          {permission === "denied" ? "Blocked" : "Turn on"}
        </button>
      )}
    </div>
  );
}
