// Mehfil Voice Studio - Safe Minimal App-Shell Service Worker
// Strictly bypasses /api/auth/**, /api/instagram/**, /api/**, HTML navigation,
// POST/non-GET requests, and R2/audio/video media streams.
const CACHE_NAME = "mehfil-shell-v5";
const PRECACHE_URLS = [
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/apple-touch-icon.png",
  "/static/style.css?v=14.0",
  "/static/app.js?v=16.6",
  "/static/saas_studio.js?v=2.9",
  "/static/script_studio.js?v=1.5",
  "/static/ime_keyboard.js?v=1.4"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE_URLS).catch(() => {}))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function _isShellCacheEligible(requestUrl, sameOrigin) {
  if (!sameOrigin) return false;
  const p = requestUrl.pathname;
  if (
    p === "/" ||
    p === "/login" ||
    p === "/static/index.html" ||
    p === "/data-deletion-status" ||
    p.startsWith("/privacy") ||
    p.startsWith("/terms") ||
    p.startsWith("/api/auth/youtube/") ||
    p.startsWith("/api/youtube/") ||
    p.startsWith("/api/whatsapp/") ||
    p.startsWith("/api/facebook/") ||
    p.startsWith("/api/compilations/") ||
    p.startsWith("/api/scripts") ||
    p.startsWith("/api/growth/") ||
    p.startsWith("/api/auth/") ||
    p.startsWith("/api/instagram/") ||
    p.startsWith("/api/r2/") ||
    p.startsWith("/api/") ||
    p.startsWith("/exports/") ||
    p.startsWith("/static/output/")
  ) {
    return false;
  }
  if (p === "/manifest.webmanifest" || p.startsWith("/icons/") || p === "/apple-touch-icon.png") {
    return true;
  }
  return p.startsWith("/static/") && /\.(css|js|png|jpg|webp|svg|woff2?)$/i.test(p);
}

self.addEventListener("message", (event) => {
  if (event && event.data && event.data.type === "MEHFIL_CLEAR_RUNTIME_CACHES") {
    event.waitUntil(
      caches.keys().then((keys) => Promise.all(keys.map((k) => caches.delete(k)))).catch(() => {})
    );
  }
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (!req || req.method !== "GET") return;
  if (req.mode === "navigate") return; // Keep HTML document & OAuth callbacks strictly network-only
  const accept = (req.headers && req.headers.get && req.headers.get("accept")) || "";
  if (accept.includes("text/html")) return;

  let parsed;
  try {
    parsed = new URL(req.url);
  } catch (e) {
    return;
  }

  const sameOrigin = parsed.origin === self.location.origin;
  if (!_isShellCacheEligible(parsed, sameOrigin)) {
    return; // Strict network bypass for auth, instagram, APIs, R2 media & third-party hosts
  }

  event.respondWith(
    caches.match(req).then((cached) => {
      if (cached) return cached;
      return fetch(req).then((networkRes) => {
        if (networkRes && networkRes.ok && networkRes.type === "basic") {
          const clone = networkRes.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone)).catch(() => {});
        }
        return networkRes;
      });
    })
  );
});
