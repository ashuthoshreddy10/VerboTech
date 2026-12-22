/* VerboTech push service worker.
 *
 * Lives in public/ so it is served from the site root. Scope matters: a
 * worker served from /assets/ could only control /assets/, so Vite must not
 * hash or relocate this file - which is why it is a static public asset
 * rather than a bundled module.
 */

self.addEventListener("install", () => {
  // Take over immediately rather than waiting for existing tabs to close;
  // otherwise a freshly granted subscription has no active worker to receive
  // its first notification.
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("push", (event) => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch {
    payload = { title: "VerboTech", body: event.data ? event.data.text() : "" };
  }

  const title = payload.title || "VerboTech";
  const options = {
    body: payload.body || "",
    // A stable tag collapses repeat reminders into one entry instead of
    // stacking a column of identical notifications.
    tag: payload.tag || "verbotech",
    renotify: false,
    requireInteraction: false,
    data: { url: payload.url || "/app" },
  };

  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = event.notification.data?.url || "/app";

  // Focus an existing tab if the app is already open; only open a new one as
  // a fallback, so clicking a reminder never produces a duplicate window.
  event.waitUntil(
    self.clients
      .matchAll({ type: "window", includeUncontrolled: true })
      .then((clientList) => {
        for (const client of clientList) {
          if ("focus" in client) {
            client.navigate?.(target);
            return client.focus();
          }
        }
        return self.clients.openWindow(target);
      })
  );
});
