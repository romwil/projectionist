/* Projectionist app shell. Never stores API, art, or media. */
import { installableCacheDecision } from "./installable-cache.mjs";

const SHELL_CACHE = "projectionist-shell-v3";
const SHELL_URLS = [
  "/offline.html",
  "/manifest.webmanifest",
  "/favicon.svg",
  "/icon-192.png",
  "/icon-512.png",
  "/favicon.ico",
  "/favicon-16.png",
  "/favicon-32.png",
  "/favicon-48.png",
  "/apple-touch-icon.png",
  "/icon-maskable-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) => cache.addAll(SHELL_URLS))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(
          names.filter((name) => name !== SHELL_CACHE).map((name) => caches.delete(name)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

const PUSH_COPY = {
  approval_needed: "Someone needs your OK",
  something_ready: "Something you asked for is here",
  security_notice: "New sign-in on your account",
  owner_alert: "Something needs a look",
};

self.addEventListener("push", (event) => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch {
    payload = {};
  }
  const kind = typeof payload.kind === "string" ? payload.kind : "";
  const title = PUSH_COPY[kind] || "Projectionist";
  const href =
    typeof payload.href === "string" && payload.href.startsWith("/") && !payload.href.startsWith("//")
      ? payload.href
      : "/inbox";
  event.waitUntil(
    self.registration.showNotification(title, {
      body: title,
      data: { href, id: typeof payload.id === "string" ? payload.id : "" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const href = event.notification.data && event.notification.data.href ? event.notification.data.href : "/inbox";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      for (const client of clients) {
        if ("focus" in client) {
          client.navigate(href);
          return client.focus();
        }
      }
      if (self.clients.openWindow) return self.clients.openWindow(href);
      return undefined;
    }),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(() => caches.match("/offline.html")));
    return;
  }
  const decision = installableCacheDecision(request.url, request.method, self.location.origin);
  // Leave API, art, and media on the page's own request. respondWith(fetch())
  // would hide them from the document, and this worker must not store them.
  if (decision !== "static") return;
  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response && response.ok) {
          const copy = response.clone();
          caches.open(SHELL_CACHE).then((cache) => cache.put(request, copy));
        }
        return response;
      })
      .catch(() => caches.match(request)),
  );
});
