// Offline shell + per-file versioned audio cache for ASHA Didi (populated by vite.config.ts).
const SHELL_FILES = self.__SHELL__ || self.__PRECACHE__ || [];
const AUDIO_FILES = self.__AUDIO__ || {};
const VERSION = self.__VERSION__ || "dev";
const SHELL = `asha-shell-${VERSION}`;
const AUDIO = "asha-audio-v1";
const DATA = "asha-data";
const NAMES = "asha-names";
const AUDIO_BATCH_SIZE = 6;
// Reads the app needs to work without network; everything else under /api is network only.
const CACHED_API = ["/api/households", "/api/today", "/api/rules", "/api/hisaab"];

function audioCacheKey(url, hash) {
  return hash ? `${url}?v=${hash}` : url;
}

// Resilient, non-atomic audio precache: downloads only missing/changed clips in small batches
// so one slow clip on 3G/venue Wi-Fi never breaks Service Worker install and deploys never
// re-download unchanged MP3s.
async function cacheAudioClips() {
  const entries = Object.entries(AUDIO_FILES);
  if (!entries.length) return;
  const cache = await caches.open(AUDIO);
  const missing = [];
  for (const [url, hash] of entries) {
    const keyed = audioCacheKey(url, hash);
    if (!(await cache.match(keyed))) missing.push([url, keyed]);
  }
  for (let i = 0; i < missing.length; i += AUDIO_BATCH_SIZE) {
    const batch = missing.slice(i, i + AUDIO_BATCH_SIZE);
    await Promise.allSettled(batch.map(async ([url, keyed]) => {
      const response = await fetch(url, { cache: "no-cache" });
      if (response.ok) await cache.put(keyed, response);
    }));
  }
}

async function pruneAudioCache() {
  const cache = await caches.open(AUDIO);
  const valid = new Set(
    Object.entries(AUDIO_FILES).map(([url, hash]) => new URL(audioCacheKey(url, hash), self.location.origin).href),
  );
  const keys = await cache.keys();
  await Promise.all(keys.filter((req) => !valid.has(req.url)).map((req) => cache.delete(req)));
}

async function clearUserLocalStorage() {
  await Promise.allSettled([
    caches.delete(DATA),
    caches.delete(NAMES),
    ...["asha-didi", "asha-didi-faces"].map((name) => new Promise((resolve) => {
      try {
        const req = indexedDB.deleteDatabase(name);
        req.onsuccess = () => resolve();
        req.onerror = () => resolve();
        req.onblocked = () => resolve();
      } catch {
        resolve();
      }
    })),
  ]);
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL)
      .then((cache) => cache.addAll(["/", ...SHELL_FILES]))
      .then(() => cacheAudioClips().catch(() => {}))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key.startsWith("asha-shell-") && key !== SHELL).map((key) => caches.delete(key))))
      .then(() => pruneAudioCache().catch(() => {}))
      .then(() => self.clients.claim()),
  );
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
  // DPDP erasure: when the user deletes their workspace, also purge cached PHI and IndexedDB queue.
  if (url.origin === self.location.origin && request.method === "DELETE" && url.pathname === "/api/workspace") {
    event.respondWith(
      fetch(request).then(async (response) => {
        if (response.ok || response.status === 404) await clearUserLocalStorage();
        return response;
      }),
    );
    return;
  }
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
  event.respondWith(
    caches.match(request, { ignoreSearch: true }).then((cached) => cached ?? fetch(request).then((response) => {
      const hash = AUDIO_FILES[url.pathname];
      if (response.ok && hash) {
        const copy = response.clone();
        void caches.open(AUDIO).then((cache) => cache.put(audioCacheKey(url.pathname, hash), copy));
      }
      return response;
    })),
  );
});

// One-off Background Sync: wake an open page so it flushes its IndexedDB queue.
self.addEventListener("sync", (event) => {
  if (event.tag !== "visits") return;
  event.waitUntil(self.clients.matchAll({ type: "window" })
    .then((clients) => clients.forEach((client) => client.postMessage({ type: "sync" }))));
});
