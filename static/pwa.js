/* Mehfil Voice Studio — Cross-OS Progressive Web App Controller (P3, P5, P6) */
(function () {
  "use strict";

  const IOS_DISMISS_STORAGE_KEY = "mehfil_pwa_ios_dismissed_v1";
  const WEBVIEW_DISMISS_STORAGE_KEY = "mehfil_pwa_webview_dismissed_v1";
  const THEME_COLOR_MAP = {
    parchment: "#f6eedc",
    twilight: "#121726",
    akashvani: "#1c1814",
  };

  let deferredInstallPrompt = null;
  let waitingServiceWorker = null;
  let userRequestedSwUpdate = false;
  let isSwReloading = false;
  let hiddenAtMs = 0;

  const $ = (id) => document.getElementById(id);

  function _setVisible(el, visible) {
    if (!el) return;
    el.hidden = !visible;
    el.classList.toggle("hidden", !visible);
  }

  function isStandalone() {
    try {
      return Boolean(
        (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
        window.navigator.standalone === true
      );
    } catch {
      return false;
    }
  }

  function isIosDevice() {
    try {
      const ua = String(navigator.userAgent || "");
      const iDevice = /iPad|iPhone|iPod/.test(ua);
      const iPadDesktopUa = navigator.platform === "MacIntel" && Number(navigator.maxTouchPoints || 0) > 1;
      return Boolean(iDevice || iPadDesktopUa);
    } catch {
      return false;
    }
  }

  function isIosSafari() {
    if (!isIosDevice()) return false;
    const ua = String(navigator.userAgent || "");
    const otherIosBrowser = /CriOS|FxiOS|OPiOS|EdgiOS|GSA\//.test(ua);
    return !otherIosBrowser;
  }

  function isEmbeddedSocialWebView() {
    const ua = String(navigator.userAgent || "");
    return /Instagram|FBAN|FBAV|FB_IAB|WhatsApp|Line\//i.test(ua);
  }

  function isMobileOrTouchDevice() {
    try {
      if (window.matchMedia && window.matchMedia("(pointer: coarse)").matches) return true;
    } catch {}
    return /Android|iPhone|iPad|iPod|Mobile/i.test(String(navigator.userAgent || ""));
  }

  function resolveActiveThemeKey() {
    const root = document.documentElement;
    const body = document.body;
    const attr = String(
      root?.getAttribute("data-theme") || body?.getAttribute("data-theme") || ""
    ).trim().toLowerCase();
    if (attr && THEME_COLOR_MAP[attr]) return attr;
    const checkList = [root?.classList, body?.classList];
    for (const cl of checkList) {
      if (!cl) continue;
      if (cl.contains("theme-twilight")) return "twilight";
      if (cl.contains("theme-akashvani")) return "akashvani";
      if (cl.contains("theme-parchment")) return "parchment";
    }
    return "parchment";
  }

  function syncThemeColor() {
    const meta = $("pwaThemeColorMeta") || document.querySelector('meta[name="theme-color"]');
    if (!meta) return;
    const key = resolveActiveThemeKey();
    meta.setAttribute("content", THEME_COLOR_MAP[key] || THEME_COLOR_MAP.parchment);
  }

  function _observeThemeChanges() {
    syncThemeColor();
    if (typeof MutationObserver !== "function") return;
    const obs = new MutationObserver(() => syncThemeColor());
    if (document.documentElement) {
      obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class"] });
    }
    if (document.body) {
      obs.observe(document.body, { attributes: true, attributeFilter: ["data-theme", "class"] });
    }
  }

  function syncInstallUi() {
    const installBtn = $("pwaInstallBtn");
    if (!installBtn) return;
    if (isStandalone()) {
      _setVisible(installBtn, false);
      return;
    }
    const canPromptNative = Boolean(deferredInstallPrompt);
    const canShowIosGuide = isIosSafari();
    _setVisible(installBtn, canPromptNative || canShowIosGuide);
  }

  function openIosInstallDialog() {
    const dlg = $("pwaIosInstallDialog");
    if (!dlg) return;
    if (!dlg.open) {
      if (typeof dlg.showModal === "function") dlg.showModal();
      else dlg.setAttribute("open", "");
    }
  }

  function closeIosInstallDialog({ persistDismiss = false } = {}) {
    if (persistDismiss) {
      try { localStorage.setItem(IOS_DISMISS_STORAGE_KEY, "1"); } catch {}
    }
    const dlg = $("pwaIosInstallDialog");
    if (!dlg) return;
    if (typeof dlg.close === "function" && dlg.open) {
      dlg.close();
    } else {
      dlg.removeAttribute("open");
    }
  }

  async function triggerInstallFlow() {
    if (isStandalone()) {
      syncInstallUi();
      return;
    }
    if (deferredInstallPrompt) {
      try {
        await deferredInstallPrompt.prompt();
        await deferredInstallPrompt.userChoice;
      } catch {}
      deferredInstallPrompt = null;
      syncInstallUi();
      return;
    }
    if (isIosSafari()) {
      openIosInstallDialog();
    }
  }

  function syncWebViewHint({ force = false } = {}) {
    const box = $("pwaWebViewHint");
    const msg = $("pwaWebViewHintText");
    if (!box || !msg) return;
    let dismissed = false;
    try { dismissed = localStorage.getItem(WEBVIEW_DISMISS_STORAGE_KEY) === "1"; } catch {}
    if (isEmbeddedSocialWebView() && (force || !dismissed)) {
      msg.textContent = "In-app browser detected — open in Safari or Chrome for 1-tap Install and reliable Google Sign-In.";
      _setVisible(box, true);
      return;
    }
    _setVisible(box, false);
  }

  function checkAuthEnvironmentHint() {
    if (isEmbeddedSocialWebView()) {
      syncWebViewHint({ force: true });
      return "Open mehfilvoicestudio.com in Safari or Chrome if Google Sign-In popups are blocked here.";
    }
    if (isStandalone() && isIosDevice()) {
      return "If Google Sign-In cannot open a popup in Home Screen mode, open Safari or sign in via Instagram Publish.";
    }
    return "";
  }

  function _showSwUpdateToast(worker) {
    waitingServiceWorker = worker || waitingServiceWorker;
    const toast = $("pwaUpdateToast");
    _setVisible(toast, Boolean(waitingServiceWorker));
  }

  function applyPendingUpdate() {
    if (!waitingServiceWorker) return;
    const btn = $("pwaUpdateRefreshBtn");
    if (btn) btn.disabled = true;
    userRequestedSwUpdate = true;
    try {
      waitingServiceWorker.postMessage({ type: "SKIP_WAITING" });
    } catch {
      userRequestedSwUpdate = false;
      if (btn) btn.disabled = false;
    }
  }

  async function clearRuntimeCache() {
    try {
      if ("serviceWorker" in navigator) {
        if (navigator.serviceWorker.controller) {
          navigator.serviceWorker.controller.postMessage({ type: "CLEAR_RUNTIME_CACHE" });
        }
        const reg = await navigator.serviceWorker.getRegistration("/");
        if (reg && reg.active) {
          reg.active.postMessage({ type: "CLEAR_RUNTIME_CACHE" });
        }
      }
      if (typeof window.caches !== "undefined" && typeof window.caches.keys === "function") {
        const keys = await window.caches.keys();
        await Promise.all(keys.map((k) => window.caches.delete(k)));
      }
    } catch {}
  }

  function _watchInstallingWorker(worker) {
    if (!worker) return;
    worker.addEventListener("statechange", () => {
      if (worker.state === "installed" && navigator.serviceWorker.controller) {
        _showSwUpdateToast(worker);
      }
    });
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (!userRequestedSwUpdate || isSwReloading) return;
      isSwReloading = true;
      window.location.reload();
    });
    navigator.serviceWorker
      .register("/sw.js", { scope: "/", updateViaCache: "none" })
      .then((reg) => {
        if (!reg) return;
        if (reg.waiting && navigator.serviceWorker.controller) {
          _showSwUpdateToast(reg.waiting);
        }
        if (reg.installing) {
          _watchInstallingWorker(reg.installing);
        }
        reg.addEventListener("updatefound", () => {
          _watchInstallingWorker(reg.installing);
        });
      })
      .catch(() => {});
  }

  function preserveDraft() {
    try {
      const raw = $("rawInput");
      if (!raw) return;
      const val = String(raw.value || "");
      if (typeof window.saveRawScriptDraft === "function") {
        window.saveRawScriptDraft(val);
      } else {
        localStorage.setItem("mehfil_raw_script", val);
      }
    } catch {}
  }

  function _refreshSessionAfterResume() {
    if (navigator.onLine === false) return;
    if (typeof window.refreshAuthStatus === "function") {
      Promise.resolve(window.refreshAuthStatus())
        .then(() => {
          if (typeof window.loadStudioVoicesCatalog === "function") {
            return window.loadStudioVoicesCatalog({ preserveChoice: true });
          }
          return null;
        })
        .catch(() => {});
    } else if (typeof window.loadStudioVoicesCatalog === "function") {
      Promise.resolve(window.loadStudioVoicesCatalog({ preserveChoice: true })).catch(() => {});
    }
  }

  function updateMediaSession({
    title = "",
    artist = "Mehfil Voice Studio",
    album = "Voice to Verse (V2V)",
    playbackState = "none",
    duration = 0,
    position = 0,
    onPlay = null,
    onPause = null,
    onStop = null,
  } = {}) {
    if (!("mediaSession" in navigator)) return;
    const ms = navigator.mediaSession;
    try {
      if (typeof window.MediaMetadata === "function") {
        const cleanTitle = String(title || "").trim() || "Mehfil Recitation";
        ms.metadata = new window.MediaMetadata({
          title: cleanTitle,
          artist: String(artist || "Mehfil Voice Studio"),
          album: String(album || "Voice to Verse (V2V)"),
          artwork: [
            { src: "/static/icons/icon-192.png", sizes: "192x192", type: "image/png" },
            { src: "/static/icons/icon-512.png", sizes: "512x512", type: "image/png" },
          ],
        });
      }
    } catch {}

    try {
      ms.playbackState = playbackState === "playing" || playbackState === "paused" ? playbackState : "none";
    } catch {}

    const setAction = (name, fn) => {
      try {
        ms.setActionHandler(name, typeof fn === "function" ? fn : null);
      } catch {}
    };
    setAction("play", onPlay);
    setAction("pause", onPause);
    setAction("stop", onStop);

    try {
      const dur = Number(duration);
      const pos = Number(position);
      if (
        typeof ms.setPositionState === "function" &&
        Number.isFinite(dur) &&
        dur > 0 &&
        Number.isFinite(pos) &&
        pos >= 0 &&
        pos <= dur
      ) {
        ms.setPositionState({ duration: dur, playbackRate: 1.0, position: pos });
      }
    } catch {}
  }

  function _fallbackAnchorDownload(blobOrUrl, filename) {
    let tempUrl = "";
    let href = "";
    if (blobOrUrl instanceof Blob) {
      tempUrl = URL.createObjectURL(blobOrUrl);
      href = tempUrl;
    } else {
      href = String(blobOrUrl || "").trim();
    }
    if (!href) return;
    const a = document.createElement("a");
    a.href = href;
    a.download = filename || "mehfil_download";
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      a.remove();
      if (tempUrl) {
        try { URL.revokeObjectURL(tempUrl); } catch {}
      }
    }, 60000);
  }

  async function _resolveSafeSameOriginBlob(blobOrUrl, mimeType) {
    if (blobOrUrl instanceof Blob) return blobOrUrl;
    const raw = String(blobOrUrl || "").trim();
    if (!raw) return null;
    if (raw.startsWith("blob:") || raw.startsWith("data:")) {
      const r = await fetch(raw);
      return await r.blob();
    }
    let parsed;
    try {
      parsed = new URL(raw, window.location.origin);
    } catch {
      return null;
    }
    if (parsed.origin !== window.location.origin) {
      return null;
    }
    const res = await fetch(parsed.href, { credentials: "same-origin" });
    if (!res.ok) return null;
    const fetched = await res.blob();
    if (mimeType && !fetched.type) {
      return new Blob([fetched], { type: mimeType });
    }
    return fetched;
  }

  async function shareOrDownloadFile(blobOrUrl, filename, mimeType = "", title = "Mehfil Voice Studio") {
    const safeName = String(filename || "mehfil_export").trim() || "mehfil_export";
    const activeBlobUrl = !blobOrUrl && window.__mehfilActiveAudio?.blobUrl
      ? String(window.__mehfilActiveAudio.blobUrl)
      : "";
    const target = blobOrUrl || activeBlobUrl;

    if (
      isMobileOrTouchDevice() &&
      typeof navigator.share === "function" &&
      typeof navigator.canShare === "function" &&
      typeof window.File === "function"
    ) {
      try {
        const blob = await _resolveSafeSameOriginBlob(target, mimeType);
        if (blob && blob.size > 0) {
          const effMime = mimeType || blob.type || "application/octet-stream";
          const file = new window.File([blob], safeName, { type: effMime });
          if (navigator.canShare({ files: [file] })) {
            await navigator.share({
              files: [file],
              title: String(title || "Mehfil Voice Studio"),
            });
            return { shared: true, cancelled: false };
          }
        }
      } catch (err) {
        if (err && err.name === "AbortError") {
          return { shared: false, cancelled: true };
        }
      }
    }

    _fallbackAnchorDownload(target, safeName);
    return { shared: false, cancelled: false };
  }

  function _bindEvents() {
    window.addEventListener("beforeinstallprompt", (ev) => {
      ev.preventDefault();
      deferredInstallPrompt = ev;
      syncInstallUi();
    });

    window.addEventListener("appinstalled", () => {
      deferredInstallPrompt = null;
      syncInstallUi();
    });

    window.addEventListener("online", () => {
      preserveDraft();
      _refreshSessionAfterResume();
    });

    window.addEventListener("offline", preserveDraft);
    window.addEventListener("pagehide", preserveDraft);

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        hiddenAtMs = Date.now();
        preserveDraft();
        return;
      }
      if (hiddenAtMs > 0 && Date.now() - hiddenAtMs >= 60000) {
        hiddenAtMs = 0;
        _refreshSessionAfterResume();
      }
    });

    $("pwaInstallBtn")?.addEventListener("click", triggerInstallFlow);
    $("pwaIosDismissBtn")?.addEventListener("click", () => closeIosInstallDialog({ persistDismiss: true }));
    $("pwaIosCloseBtn")?.addEventListener("click", () => closeIosInstallDialog({ persistDismiss: false }));
    $("pwaUpdateRefreshBtn")?.addEventListener("click", applyPendingUpdate);
    $("pwaUpdateDismissBtn")?.addEventListener("click", () => _setVisible($("pwaUpdateToast"), false));
    $("pwaWebViewDismissBtn")?.addEventListener("click", () => {
      try { localStorage.setItem(WEBVIEW_DISMISS_STORAGE_KEY, "1"); } catch {}
      _setVisible($("pwaWebViewHint"), false);
    });

    const iosDlg = $("pwaIosInstallDialog");
    if (iosDlg) {
      iosDlg.addEventListener("close", () => {
        iosDlg.returnValue = "";
      });
      if (!("closedBy" in window.HTMLDialogElement.prototype)) {
        const outside = (ev) => {
          const r = iosDlg.getBoundingClientRect();
          return ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom;
        };
        let pressedOutside = false;
        iosDlg.addEventListener("pointerdown", (ev) => { pressedOutside = outside(ev); });
        iosDlg.addEventListener("pointerup", (ev) => {
          if (pressedOutside && outside(ev)) closeIosInstallDialog({ persistDismiss: false });
        });
      }
    }
  }

  window.MehfilPWA = {
    isStandalone,
    isIosDevice,
    isIosSafari,
    isEmbeddedSocialWebView,
    syncThemeColor,
    triggerInstallFlow,
    openIosInstallDialog,
    closeIosInstallDialog,
    checkAuthEnvironmentHint,
    updateMediaSession,
    shareOrDownloadFile,
    clearRuntimeCache,
    preserveDraft,
    dismissIosPromptNotice: () => Boolean(localStorage.getItem(IOS_DISMISS_STORAGE_KEY)),
  };

  document.addEventListener("DOMContentLoaded", () => {
    _observeThemeChanges();
    _bindEvents();
    syncInstallUi();
    syncWebViewHint();
    registerServiceWorker();
  });
})();
