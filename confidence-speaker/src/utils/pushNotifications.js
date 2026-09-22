import { authorizedFetch, utcOffsetMinutes } from "./apiClient";

/**
 * Web Push subscription management.
 *
 * Push is the half of the habit loop that reaches the user; a streak nobody
 * is reminded of is defended only by people who would have opened the app
 * anyway.
 *
 * Permission is never requested on load. A prompt fired before the user knows
 * what the app does is the fastest way to a permanent "block", after which
 * there is no second chance - the browser will not ask again.
 */

const SW_PATH = "/sw.js";

export function pushIsSupported() {
  return (
    typeof window !== "undefined" &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  );
}

/** "default" (never asked), "granted", "denied", or "unsupported". */
export function permissionState() {
  if (!pushIsSupported()) return "unsupported";
  return Notification.permission;
}

/** base64url (what VAPID uses) -> Uint8Array (what PushManager wants). */
function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = window.atob(base64);
  const output = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) output[i] = raw.charCodeAt(i);
  return output;
}

async function registerServiceWorker() {
  const existing = await navigator.serviceWorker.getRegistration(SW_PATH);
  if (existing) return existing;
  return navigator.serviceWorker.register(SW_PATH);
}

/** How many devices this account currently has subscribed. */
export async function fetchPushStatus() {
  const res = await authorizedFetch("/api/push/status");
  if (!res.ok) throw new Error(`Could not read notification status (${res.status})`);
  return res.json();
}

/**
 * Ask for permission and register this browser.
 *
 * Must be called from a user gesture - browsers reject a permission request
 * that is not tied to one.
 *
 * @returns {Promise<{ok: boolean, reason?: string}>}
 */
export async function subscribeToPush() {
  if (!pushIsSupported()) {
    return { ok: false, reason: "unsupported" };
  }

  const keyRes = await authorizedFetch("/api/push/public-key");
  if (!keyRes.ok) return { ok: false, reason: "server_error" };
  const { public_key: publicKey, configured } = await keyRes.json();
  if (!configured || !publicKey) return { ok: false, reason: "not_configured" };

  const permission = await Notification.requestPermission();
  if (permission !== "granted") {
    return { ok: false, reason: permission === "denied" ? "denied" : "dismissed" };
  }

  const registration = await registerServiceWorker();
  await navigator.serviceWorker.ready;

  // Reuse an existing subscription rather than creating a second one for the
  // same browser; re-subscribing with a different key would silently orphan
  // the old endpoint on the push service.
  let subscription = await registration.pushManager.getSubscription();
  if (!subscription) {
    subscription = await registration.pushManager.subscribe({
      // Chrome requires this: it refuses subscriptions that could be used to
      // push data without showing the user anything.
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(publicKey),
    });
  }

  const json = subscription.toJSON();
  const res = await authorizedFetch("/api/push/subscribe", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      endpoint: subscription.endpoint,
      p256dh: json.keys?.p256dh,
      auth: json.keys?.auth,
      tz_offset: utcOffsetMinutes(),
    }),
  });

  if (!res.ok) return { ok: false, reason: "server_error" };
  return { ok: true };
}

/** Unregister this browser, both locally and on the server. */
export async function unsubscribeFromPush() {
  if (!pushIsSupported()) return { ok: false, reason: "unsupported" };

  const registration = await navigator.serviceWorker.getRegistration(SW_PATH);
  const subscription = await registration?.pushManager.getSubscription();
  if (!subscription) return { ok: true };

  const endpoint = subscription.endpoint;
  await subscription.unsubscribe();

  // Tell the server too: an endpoint left behind keeps receiving pushes that
  // the browser will simply discard.
  await authorizedFetch("/api/push/unsubscribe", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ endpoint }),
  }).catch(() => {});

  return { ok: true };
}

/** Fire a notification to this account's devices, to prove it works. */
export async function sendTestNotification() {
  const res = await authorizedFetch("/api/push/test", { method: "POST" });
  if (!res.ok) return { ok: false, reason: res.status === 404 ? "no_devices" : "error" };
  return { ok: true, ...(await res.json()) };
}
