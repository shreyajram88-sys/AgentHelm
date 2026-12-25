"use strict";

// Shows a friendly page when the installed app has no connection. Everything else always comes from
// the server: accounts, runs and answers are never kept on the device.
const CACHE = "agenthelm-offline-1"; // Raise the number when one of these files changes.
const KEPT = ["/offline", "/static/workspace.css", "/static/backdrop.svg", "/static/logo-192.png"];

self.addEventListener("install", (event) => {
  const files = KEPT.map((path) => new Request(path, { cache: "reload" }));
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(files)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const { origin, pathname } = new URL(request.url);
  if (request.method !== "GET" || origin !== self.location.origin) return;
  if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(() => caches.match("/offline")));
  } else if (KEPT.includes(pathname)) {
    event.respondWith(fetch(request).catch(() => caches.match(pathname)));
  }
});
