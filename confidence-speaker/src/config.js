/**
 * Runtime configuration.
 *
 * `VITE_BACKEND_URL` is baked in at build time, so production images must be
 * built with it set. When it is absent the app targets the backend on the same
 * host it was served from, which is what a reverse-proxy deployment wants; the
 * localhost default only applies while running `vite dev`.
 */

function resolveBackendUrl() {
  const configured = import.meta.env.VITE_BACKEND_URL;
  if (configured) return configured.replace(/\/+$/, "");

  if (import.meta.env.DEV) return "http://localhost:8000";

  if (typeof window !== "undefined") return window.location.origin;
  return "http://localhost:8000";
}

export const BACKEND_URL = resolveBackendUrl();

/**
 * Build an absolute WebSocket URL for a backend path.
 *
 * Upgrading the scheme by string replacement matters: an `https://` origin must
 * become `wss://`, and a page served over https that opens a `ws://` socket is
 * blocked outright by the browser as mixed content.
 */
export function buildWebSocketUrl(path) {
  const base = BACKEND_URL.replace(/^http(s?):\/\//i, (_match, secure) =>
    secure ? "wss://" : "ws://"
  );
  const suffix = path.startsWith("/") ? path : `/${path}`;
  return `${base}${suffix}`;
}
