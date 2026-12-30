/* global self, caches, Response, URL, fetch */
"use strict";

const CACHE_VERSION = "mehfil-shell-v19";
const OFFLINE_URL = "/static/offline.html";
const PRECACHE_SHELL = [
  OFFLINE_URL,
  "/static/icons/icon-192.png"
];

function _isNeverCachedPath(pathname) {
  return (
    pathname.startsWith("/api/") ||
    pathname.startsWith("/audio/") ||
    pathname.startsWith("/media/") ||
    pathname.startsWith("/exports/") ||
    pathname.startsWith("/static/output/") ||
    pathname.startsWith("/static/media/") ||
    pathname.endsWith(".mp4") ||
    pathname.endsWith(".vtt")
  );
}

function _isCacheableResponse(res) {
  if (!res || res.status !== 200 || res.type !== "basic") return false;
  const cc = (res.headers.get("cache-control") || "").toLowerCase();
  if (cc.includes("no-store") || cc.includes("private")) return false;
  const ct = (res.headers.get("content-type") || "").toLowerCase();
  if (ct.startsWith("video/") || ct.startsWith("audio/")) return false;
  return true;
}

async function _pruneOlderVersionedStaticEntries(cache, requestUrl) {
  const keys = await cache.keys();
  const targetPath = requestUrl.pathname;
  const targetHref = requestUrl.href;
  await Promise.all(
    keys.map((req) => {
      try {
        const cachedUrl = new URL(req.url);
        if (cachedUrl.origin === self.location.origin && cachedUrl.pathname === targetPath && cachedUrl.href !== targetHref) {
          return cache.delete(req);
        }
      } catch (_err) {
        return false;
      }
      return false;
    })
  );
}

async function _handleNavigate(request) {
  try {
    return await fetch(request);
  } catch (_err) {
    const cache = await caches.open(CACHE_VERSION);
    const offlinePage = await cache.match(OFFLINE_URL);
    if (offlinePage) return offlinePage;
    return new Response("Offline — please check your internet connection and retry.", {
      status: 503,
      headers: { "Content-Type": "text/plain; charset=utf-8" }
    });
  }
}

async function _handleStaticShellAsset(request, requestUrl) {
  const cache = await caches.open(CACHE_VERSION);
  const cached = await cache.match(request);

  const networkPromise = fetch(request)
    .then(async (netRes) => {
      if (_isCacheableResponse(netRes)) {
        await cache.put(request, netRes.clone());
        await _pruneOlderVersionedStaticEntries(cache, requestUrl);
      }
      return netRes;
    })
    .catch(() => null);

  if (cached) {
    return cached;
  }
  const fresh = await networkPromise;
  return fresh || Response.error();
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION).then(async (cache) => {
      await Promise.all(
        PRECACHE_SHELL.map((url) =>
          fetch(url, { cache: "no-store" })
            .then((res) => (_isCacheableResponse(res) ? cache.put(url, res) : null))
            .catch(() => null)
        )
      );
    })
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_VERSION).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  const payload = event && event.data ? event.data : {};
  if (payload.type === "SKIP_WAITING") {
    self.skipWaiting();
    return;
  }
  if (payload.type === "CLEAR_RUNTIME_CACHE") {
    event.waitUntil(
      caches.keys().then((keys) => Promise.all(keys.map((k) => caches.delete(k))))
    );
  }
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (!req || req.method !== "GET") return;
  if (req.headers && req.headers.get("range")) return;

  let reqUrl;
  try {
    reqUrl = new URL(req.url);
  } catch (_err) {
    return;
  }

  if (reqUrl.origin !== self.location.origin) return;
  if (_isNeverCachedPath(reqUrl.pathname)) return;

  if (req.mode === "navigate") {
    event.respondWith(_handleNavigate(req));
    return;
  }

  if (reqUrl.pathname.startsWith("/static/")) {
    event.respondWith(_handleStaticShellAsset(req, reqUrl));
  }
});
