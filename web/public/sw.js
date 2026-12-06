// Offline shell for ASHA Didi. The build replaces the list below with every file in dist (see vite.config.ts).
const PRECACHE = self.__PRECACHE__ || [];
const VERSION = self.__VERSION__ || "dev";
const SHELL = `asha-shell-${VERSION}`;
const DATA = "asha-data";
// Reads the app needs to work without network; everything else under /api is network only.
const CACHED_API = ["/api/households", "/api/today", "/api/rules", "/api/hisaab"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((cache) => cache.addAll(["/", ...PRECACHE])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((key) => key.startsWith("asha-shell-") && key !== SHELL).map((key) => caches.delete(key))))
    .then(() => self.clients.claim()));
});

async function networkFirst(request, cacheName, fallback) {
  try {
    const response = await fetch(request);
    if (response.ok && cacheName) {
      const copy = response.clone();
      void caches.open(cacheName).then((cache) => cache.put(request.url.split("?")[0], copy));
    }
    return response;
  } catch (error) {
    const cached = await caches.match(cacheName ? request.url.split("?")[0] : request, { ignoreSearch: !cacheName })
      ?? (fallback && await caches.match(fallback));
    if (cached) return cached;
    throw error;
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  // POSTs (visits, sync, STT) are never cached; the page keeps its own queue.
  if (request.method !== "GET") return;
  if (/^fonts\.(googleapis|gstatic)\.com$/.test(url.hostname)) {
    event.respondWith(caches.match(request).then((cached) => cached ?? fetch(request).then((response) => {
      const copy = response.clone();
      void caches.open(DATA).then((cache) => cache.put(request, copy));
      return response;
    })));
    return;
  }
  if (url.origin !== self.location.origin) return;
  if (request.mode === "navigate") {
    event.respondWith(networkFirst(request, null, "/"));
    return;
  }
  if (url.pathname.startsWith("/api/")) {
    if (CACHED_API.includes(url.pathname)) event.respondWith(networkFirst(request, DATA));
    return;
  }
  event.respondWith(caches.match(request, { ignoreSearch: true }).then((cached) => cached ?? fetch(request)));
});

// One-off Background Sync: wake an open page so it flushes its IndexedDB queue.
self.addEventListener("sync", (event) => {
  if (event.tag !== "visits") return;
  event.waitUntil(self.clients.matchAll({ type: "window" })
    .then((clients) => clients.forEach((client) => client.postMessage({ type: "sync" }))));
});
