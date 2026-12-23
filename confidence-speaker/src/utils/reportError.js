import { BACKEND_URL } from "../config";

const MAX_REPORTS = 5;
const sent = new Set();

/**
 * Tell the server about a crash in this browser. Never throws, and stops after
 * a few so a crash loop cannot flood it. Ids are stripped from the address.
 */
export function reportError(error, where = "") {
  const message = String(error?.message || error || "Unknown error").slice(0, 300);
  if (sent.has(message) || sent.size >= MAX_REPORTS) return;
  sent.add(message);
  fetch(`${BACKEND_URL}/api/client-errors`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      message,
      where: String(where || error?.stack || "").slice(0, 1500),
      page: window.location.pathname.replace(/\/\d+/g, "/:id").slice(0, 200),
    }),
    keepalive: true,
  }).catch(() => {});
}

export function watchForErrors() {
  window.addEventListener("error", (event) => {
    if (event.error) reportError(event.error);
  });
  window.addEventListener("unhandledrejection", (event) => reportError(event.reason));
}
