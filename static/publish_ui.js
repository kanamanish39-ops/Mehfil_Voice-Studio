/* Mehfil Voice Studio — Illuminated Parchment Sign-In, Self-Learning Viral SEO & 4-Platform Publish Controller */
(function () {
  "use strict";

  const TOP_TAGS_STORAGE_KEY = "mehfil_top3_reel_tags_v1";
  const CREATOR_BRANDING_STORAGE_KEY = "mehfil_creator_branding_v1";
  const memoryStorageFallback = new Map();

  function safeStorageGet(key) {
    try {
      const st = window.localStorage;
      if (st && typeof st.getItem === "function") {
        const val = st.getItem(key);
        if (val !== null) return val;
      }
    } catch {}
    return memoryStorageFallback.has(key) ? memoryStorageFallback.get(key) : null;
  }

  function safeStorageSet(key, val) {
    const strVal = String(val ?? "");
    memoryStorageFallback.set(key, strVal);
    try {
      const st = window.localStorage;
      if (st && typeof st.setItem === "function") {
        st.setItem(key, strVal);
        return true;
      }
    } catch {}
    return false;
  }

  function safeStorageRemove(key) {
    memoryStorageFallback.delete(key);
    try {
      const st = window.localStorage;
      if (st && typeof st.removeItem === "function") {
        st.removeItem(key);
        return true;
      }
    } catch {}
    return false;
  }
  const MAX_CREATOR_WEBSITES = 5;
  let creatorWebsites = [];

  let authState = {
    authenticated: false,
    provider: "none",
    studio_uid: "",
    isOwner: false,
    auth_source: "none",
    email: "",
    name: "",
    picture: "",
    byok_configured: false,
    byok: null,
    google_signin_enabled: false,
    google_client_id: "",
    saas: null,
    user: null,
    instagram_publish: { connected: false, ig_username: "", account_type: "", separate_from_login: false },
    youtube: { connected: false, configured: false },
    whatsapp: { configured: false, authorized: false, connected: false },
    facebook: { connected: false, page_name: "" },
  };
  let _lastAuthChooserTriggerEl = null;
  let _authChooserBackdropBound = false;
  let _gisScriptPromise = null;
  let _gisInitializedClientId = "";
  let _byokBusy = false;
  let _byokBackdropBound = false;
  let oauthPopupRef = null;
  let oauthPollTimer = 0;
  let oauthPopupResultSeen = null;
  let oauthPopupHandled = false;
  let oauthBroadcastChannel = null;
  let oauthListenerBound = false;
  let authRefreshPromise = null;
  let authRefreshAttempts = 0;
  const COVER_SYNC_PREF_KEY = "mehfil_cover_sync_mode_v1";
  let customBgDataUrl = "";
  let customCoverDataUrl = "";
  let coverMode = "auto"; // "auto" | "custom" | "scene"
  let coverSyncMode = "visualCard"; // "visualCard" | "bgArt" | "unlinked"
  let syncedCoverPayload = null;
  let syncedCoverBitmap = null;
  let syncedCoverFallbackUrl = "";
  let syncedCoverBlobRef = null;
  let coverRenderSeq = 0;
  let _coverDecodePromise = Promise.resolve(null);
  let _latestSyncUpdatedAt = 0;
  let _manualOverrideNote = false;
  let coverHeadlineManual = false;
  let showSafeZoneOverlay = true;
  let showIgUiOverlay = false;
  let _lastPublishTriggerEl = null;
  let activePreviewTab = "post"; // "post" | "reel" (used on viewports < 900px)
  let activePreviewSlideIdx = 0;
  let hasRenderedReelVideo = false;
  let lastRenderedReelCoverSig = "";
  let lastRenderedReelAssets = { sig: "", ratio: "", videoUrl: "", coverUrl: "" };
  let cachedSlideEntries = []; // <= 3 pre-baked slide canvases matching export dimensions
  let cachedFrame0Canvas = null;
  let slideBakeSeq = 0;
  let currentSeoPack = null;
  let currentYtTags = [];
  let lastSeoPoem = "";
  let seoInFlight = null;

  const $ = (id) => document.getElementById(id);

  function getActivePoemText() {
    const el = $("rawInput");
    return el ? String(el.value || "").trim() : "";
  }

  function getActiveEmotion() {
    if (typeof window.currentEmotion === "string" && window.currentEmotion) return window.currentEmotion;
    return "neutral";
  }

  function getActiveAudioUrl() {
    const direct = typeof window.getActiveRecitedAudioUrl === "function" ? window.getActiveRecitedAudioUrl() : "";
    const activeFallback = window.__mehfilActiveAudio?.fallbackUrl || window.__mehfilActiveAudio?.url || "";
    const mainAudio = $("audioPlayer");
    const sampleAudio = $("mainVerseAudioPlayer");
    const raw = (direct || activeFallback || mainAudio?.getAttribute("src") || mainAudio?.currentSrc || sampleAudio?.getAttribute("src") || sampleAudio?.currentSrc || "");
    if (!raw || raw.startsWith("blob:")) return "";
    try {
      const u = new URL(raw, window.location.origin);
      u.searchParams.delete("t");
      return u.origin === window.location.origin ? (u.pathname + (u.search || "")) : u.toString();
    } catch {
      return raw.split("?")[0];
    }
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function cleanHandle(raw) {
    return String(raw || "").trim().replace(/^@+/, "").replace(/[^A-Za-z0-9._]/g, "").slice(0, 30).toLowerCase();
  }

  function getTop3Handles() {
    const out = [];
    const seen = new Set();
    ["pubTag1", "pubTag2", "pubTag3"].forEach((id) => {
      const h = cleanHandle($(id)?.value || "");
      if (h && !seen.has(h)) {
        seen.add(h);
        out.push(h);
      }
    });
    return out.slice(0, 3);
  }

  function setTop3Handles(handles) {
    const list = Array.isArray(handles) ? handles.map(cleanHandle).filter(Boolean).slice(0, 3) : [];
    ["pubTag1", "pubTag2", "pubTag3"].forEach((id, idx) => {
      const el = $(id);
      if (el) el.value = list[idx] ? `@${list[idx]}` : "";
    });
    try {
      safeStorageSet(TOP_TAGS_STORAGE_KEY, JSON.stringify(list));
    } catch {}
  }

  function loadSavedTop3Handles() {
    try {
      const raw = safeStorageGet(TOP_TAGS_STORAGE_KEY);
      if (raw) {
        const arr = JSON.parse(raw);
        if (Array.isArray(arr) && arr.length) setTop3Handles(arr);
      }
    } catch {}
  }

  function persistHandlesFromInputs() {
    try {
      safeStorageSet(TOP_TAGS_STORAGE_KEY, JSON.stringify(getTop3Handles()));
    } catch {}
  }

  function _clampWebsites(raw) {
    if (!Array.isArray(raw)) return [];
    const out = [];
    const seen = new Set();
    for (const item of raw) {
      if (!item || typeof item !== "object") continue;
      const url = String(item.url || "").trim().slice(0, 240);
      if (!url) continue;
      const key = url.toLowerCase().replace(/\/+$/, "");
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({
        url,
        description: String(item.description || "").trim().slice(0, 120),
      });
      if (out.length >= MAX_CREATOR_WEBSITES) break;
    }
    return out;
  }

  function getCreatorWebsites() {
    return _clampWebsites(creatorWebsites);
  }

  function getPenName() {
    return String($("poetHandleInput")?.value || "").trim().slice(0, 40);
  }

  function persistCreatorBranding({ syncRemote = true } = {}) {
    const cleanSites = _clampWebsites(creatorWebsites);
    const poetName = getPenName();
    try {
      safeStorageSet(CREATOR_BRANDING_STORAGE_KEY, JSON.stringify({ poet_name: poetName, websites: cleanSites }));
    } catch {}
    if (syncRemote && window.MehfilPreferences && typeof window.MehfilPreferences.setBranding === "function") {
      window.MehfilPreferences.setBranding({ poet_name: poetName, websites: cleanSites }, { save: true });
    }
  }

  function renderWebsitesList() {
    const listEl = $("pubWebsitesList");
    const addBtn = $("pubAddWebsiteBtn");
    if (!listEl) return;
    listEl.replaceChildren();

    creatorWebsites.forEach((site, idx) => {
      const row = document.createElement("div");
      row.className = "pub-website-row";

      const urlInp = document.createElement("input");
      urlInp.type = "url";
      urlInp.className = "pub-website-input";
      urlInp.placeholder = "https://yourwebsite.com";
      urlInp.value = site.url || "";
      urlInp.maxLength = 240;
      urlInp.setAttribute("aria-label", `Website URL ${idx + 1}`);
      urlInp.addEventListener("input", () => {
        creatorWebsites[idx] = { ...creatorWebsites[idx], url: urlInp.value };
        persistCreatorBranding({ syncRemote: false });
      });
      urlInp.addEventListener("change", () => {
        persistCreatorBranding({ syncRemote: true });
      });

      const descInp = document.createElement("input");
      descInp.type = "text";
      descInp.className = "pub-website-input pub-website-desc";
      descInp.placeholder = "Short description (optional)";
      descInp.value = site.description || "";
      descInp.maxLength = 120;
      descInp.setAttribute("aria-label", `Website description ${idx + 1}`);
      descInp.addEventListener("input", () => {
        creatorWebsites[idx] = { ...creatorWebsites[idx], description: descInp.value };
        persistCreatorBranding({ syncRemote: false });
      });
      descInp.addEventListener("change", () => {
        persistCreatorBranding({ syncRemote: true });
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "pub-website-del-btn";
      delBtn.setAttribute("aria-label", `Remove website ${idx + 1}`);
      delBtn.title = "Remove website";
      delBtn.textContent = "×";
      delBtn.addEventListener("click", () => {
        creatorWebsites.splice(idx, 1);
        renderWebsitesList();
        persistCreatorBranding({ syncRemote: true });
      });

      row.append(urlInp, descInp, delBtn);
      listEl.appendChild(row);
    });

    if (addBtn) {
      addBtn.disabled = creatorWebsites.length >= MAX_CREATOR_WEBSITES;
      addBtn.textContent = creatorWebsites.length >= MAX_CREATOR_WEBSITES ? "Max 5 Added" : "+ Add Website";
    }
  }

  function addWebsiteRow() {
    if (creatorWebsites.length >= MAX_CREATOR_WEBSITES) return;
    creatorWebsites.push({ url: "", description: "" });
    renderWebsitesList();
  }

  function loadCreatorBrandingLocal() {
    try {
      const raw = safeStorageGet(CREATOR_BRANDING_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") {
          if (typeof parsed.poet_name === "string" && $("poetHandleInput") && !$("poetHandleInput").value.trim()) {
            $("poetHandleInput").value = parsed.poet_name.slice(0, 40);
            if (typeof window.onPoetHandleChanged === "function") window.onPoetHandleChanged(parsed.poet_name);
          }
          if (Array.isArray(parsed.websites)) {
            creatorWebsites = parsed.websites.slice(0, MAX_CREATOR_WEBSITES);
          }
        }
      }
    } catch {}
    renderWebsitesList();
  }

  window.MehfilPublishBranding = {
    getPenName,
    getWebsites: getCreatorWebsites,
    setFromPreferences: (prefs) => {
      if (!prefs || typeof prefs !== "object") return;
      if (typeof prefs.poet_name === "string") {
        const inp = $("poetHandleInput");
        if (inp) inp.value = prefs.poet_name.slice(0, 40);
      }
      if (Array.isArray(prefs.websites)) {
        creatorWebsites = prefs.websites.slice(0, MAX_CREATOR_WEBSITES);
        renderWebsitesList();
      }
    },
  };

  function renderSuggestedHandles(list) {
    const wrap = $("pubSuggestedHandles");
    if (!wrap || !Array.isArray(list)) return;
    wrap.innerHTML = "";
    list.forEach((item) => {
      const handle = cleanHandle(item.handle || item);
      if (!handle) return;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "px-2 py-0.5 rounded-md bg-[#FFFDF8] hover:bg-[#8C3515] hover:text-[#FFFDF8] border border-[#C9A370] text-[10px] font-mono text-[#6D260C] cursor-pointer transition";
      btn.textContent = `+ @${handle}`;
      btn.title = item.label || `Tag @${handle}`;
      btn.addEventListener("click", () => {
        const cur = getTop3Handles();
        if (cur.includes(handle)) return;
        if (cur.length < 3) cur.push(handle);
        else cur[2] = handle;
        setTop3Handles(cur);
      });
      wrap.appendChild(btn);
    });
  }

  function renderLearningInsights(info) {
    const box = $("pubLearningInsights");
    if (!box || !info) return;
    const parts = [];
    if (info.winning_hook || info.winning_cta) {
      parts.push(`<div><strong>🧠 Learned Winners:</strong> ${escapeHtml(info.winning_hook || "")}${info.winning_cta ? ` · ${escapeHtml(info.winning_cta)}` : ""}</div>`);
    }
    if (Array.isArray(info.top_learned_hashtags) && info.top_learned_hashtags.length) {
      parts.push(`<div><strong>🏷️ Top Tags:</strong> ${escapeHtml(info.top_learned_hashtags.slice(0, 5).join(" "))}</div>`);
    }
    if (Array.isArray(info.live_trends) && info.live_trends.length) {
      parts.push(`<div><strong>🔥 Live Search Trends:</strong> ${escapeHtml(info.live_trends.slice(0, 5).join(" · "))}</div>`);
    }
    if (typeof info.synced_ig_posts === "number" || typeof info.synced_yt_videos === "number") {
      parts.push(`<div class="text-[#785D46]">Synced: ${info.synced_ig_posts || 0} IG posts · ${info.synced_yt_videos || 0} YT Shorts${info.best_ist_window ? ` · Peak: ${escapeHtml(info.best_ist_window)}` : ""}</div>`);
    }
    if (parts.length) {
      box.innerHTML = parts.join("");
      box.classList.remove("hidden");
    }
  }

  function updateYtTitleCount() {
    const input = $("pubYtTitle");
    const counter = $("pubYtTitleCount");
    if (input && counter) counter.textContent = `${input.value.length}/100`;
  }

  function updateSubmitButtonLabel() {
    const btn = $("pubSubmitBtn");
    if (!btn) return;
    const picked = [];
    if ($("pubDestIg")?.checked) picked.push("Instagram");
    if ($("pubDestYt")?.checked) picked.push("YouTube");
    if ($("pubDestWa")?.checked) picked.push("WhatsApp");
    if ($("pubDestFb")?.checked) picked.push("Facebook");
    if (picked.length === 0) {
      btn.textContent = "Select a Platform";
      btn.disabled = true;
    } else if (picked.length === 1) {
      btn.textContent = `Publish to ${picked[0]}`;
      btn.disabled = false;
    } else if (picked.length === 2) {
      btn.textContent = `Publish to ${picked[0]} & ${picked[1]}`;
      btn.disabled = false;
    } else {
      btn.textContent = `Publish to ${picked.length} Platforms`;
      btn.disabled = false;
    }
    const ytOpts = $("pubYtOptions");
    if (ytOpts) ytOpts.classList.toggle("hidden", !$("pubDestYt")?.checked);
    const waOpts = $("pubWaOptions");
    if (waOpts) waOpts.classList.toggle("hidden", !$("pubDestWa")?.checked);
  }

  function _resetAuthStateClean() {
    authState.authenticated = false;
    authState.provider = "none";
    authState.studio_uid = "";
    authState.isOwner = false;
    authState.auth_source = "none";
    authState.email = "";
    authState.name = "";
    authState.picture = "";
    authState.byok_configured = false;
    authState.byok = null;
    authState.user = null;
    authState.instagram_publish = { connected: false, ig_username: "", account_type: "", separate_from_login: false };
    authState.youtube = { connected: false };
    authState.whatsapp = { configured: false, authorized: false };
    authState.facebook = { connected: false };
  }

  function _clearByokDialogInputs() {
    [
      ["byokGoogleKeyInput", "byokGoogleRevealBtn", "Show Google API key"],
      ["byokAzureKeyInput", "byokAzureRevealBtn", "Show Azure Speech key"],
    ].forEach(([inpId, revId, showLbl]) => {
      const inp = $(inpId);
      if (inp) {
        inp.value = "";
        inp.type = "password";
      }
      const rev = $(revId);
      if (rev) {
        rev.setAttribute("aria-pressed", "false");
        rev.setAttribute("aria-label", showLbl);
        rev.textContent = "Show";
      }
    });
  }

  function _setByokStatusMsg(msg, isError = false, isSuccess = false) {
    const el = $("byokVaultStatusMsg");
    if (!el) return;
    if (!msg) {
      el.textContent = "";
      el.classList.add("hidden");
      el.classList.remove("is-error", "is-success");
      return;
    }
    el.textContent = String(msg);
    el.classList.remove("hidden");
    el.classList.toggle("is-error", Boolean(isError));
    el.classList.toggle("is-success", Boolean(isSuccess && !isError));
  }

  function _renderByokStatusBadges(byok, allowedRegions = null) {
    const st = byok || authState.byok || {};
    const ch = st.chirp3_hd || {};
    const az = st.azure_f0 || {};
    const chBadge = $("byokGoogleStatusBadge");
    const azBadge = $("byokAzureStatusBadge");
    const chRem = $("byokGoogleRemoveBtn");
    const azRem = $("byokAzureRemoveBtn");
    const regSel = $("byokAzureRegionSelect");

    if (Array.isArray(allowedRegions) && allowedRegions.length && regSel) {
      const curReg = String(az.region || regSel.value || "centralindia");
      regSel.replaceChildren();
      allowedRegions.forEach((r) => {
        const opt = document.createElement("option");
        opt.value = String(r);
        opt.textContent = String(r);
        regSel.appendChild(opt);
      });
      if (allowedRegions.includes(curReg)) {
        regSel.value = curReg;
      }
    } else if (regSel && az.region && Array.from(regSel.options).some((o) => o.value === az.region)) {
      regSel.value = az.region;
    }

    if (chBadge) {
      chBadge.textContent = ch.configured
        ? `Configured (${String(ch.masked || "••••")})`
        : "Not set";
    }
    if (azBadge) {
      azBadge.textContent = az.configured
        ? `Configured · ${String(az.region || "centralindia")} (${String(az.masked || "••••")})`
        : "Not set";
    }
    if (chRem) chRem.classList.toggle("hidden", !ch.configured);
    if (azRem) azRem.classList.toggle("hidden", !az.configured);
  }

  async function refreshByokVaultStatus() {
    if (!authState.authenticated) return;
    try {
      const res = await fetch("/api/byok/status", { credentials: "same-origin", cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json().catch(() => ({}));
      if (data && data.byok) {
        authState.byok = data.byok;
        authState.byok_configured = Boolean(
          data.byok.chirp3_hd?.configured || data.byok.azure_f0?.configured
        );
        _renderByokStatusBadges(data.byok, data.allowed_azure_regions || null);
        renderUnifiedAccountHeader();
      }
    } catch {
      /* offline */
    }
  }

  function closeByokVaultModal() {
    _clearByokDialogInputs();
    _setByokStatusMsg("");
    const dlg = $("byokVaultDialog");
    if (dlg && dlg.open) {
      dlg.close();
    }
  }

  async function openByokVaultModal() {
    if (!authState.authenticated) {
      promptGoogleSignIn();
      return;
    }
    const dlg = $("byokVaultDialog");
    if (!dlg) return;
    _clearByokDialogInputs();
    _setByokStatusMsg("");
    _renderByokStatusBadges(authState.byok);
    if (!dlg.open) {
      if (typeof dlg.showModal === "function") dlg.showModal();
      else dlg.setAttribute("open", "");
    }
    await refreshByokVaultStatus();
    $("byokGoogleKeyInput")?.focus();
  }
  window.openByokVaultModal = openByokVaultModal;

  async function _handleGoogleCredentialCallback(response) {
    const cred = String(response?.credential || "").trim();
    if (!cred) return;
    window.MehfilTabSession?.setOAuthInProgress?.(true);
    _setAuthChooserStatus("Signing in with Google…", false);
    try {
      const res = await fetch("/api/auth/google", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify({ credential: cred }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Google sign-in failed (HTTP ${res.status})`);
      }
      if (typeof window.invalidateMehfilAudioPreviewCache === "function") {
        window.invalidateMehfilAudioPreviewCache();
      }
      window.MehfilTabSession?.setOAuthInProgress?.(false);
      closeAuthChooserDialog({ restoreFocus: false });
      await refreshAuthStatus();
      if (typeof window.loadStudioVoicesCatalog === "function") {
        await window.loadStudioVoicesCatalog({ preserveChoice: true });
      }
      if (typeof window.showFavToast === "function") {
        window.showFavToast(`Signed in with Google (${data.name || data.email || "Member"})`, true);
      }
    } catch (err) {
      window.MehfilTabSession?.setOAuthInProgress?.(false);
      const errMsg = err?.message || "Google sign-in failed.";
      _setAuthChooserStatus(errMsg, true);
      if (typeof window.showErrorToast === "function") {
        window.showErrorToast(errMsg);
      }
    }
  }

  function _setElVisible(el, visible) {
    if (!el) return;
    el.hidden = !visible;
    el.classList.toggle("hidden", !visible);
  }

  function _setAuthChooserStatus(message, isError = false) {
    const el = $("authChooserStatus");
    if (!el) return;
    const text = String(message || "").trim();
    if (!text) {
      el.textContent = "";
      el.classList.remove("is-error");
      _setElVisible(el, false);
      return;
    }
    el.textContent = text;
    el.classList.toggle("is-error", Boolean(isError));
    _setElVisible(el, true);
  }

  function openAuthChooserDialog(triggerEl = null) {
    const dlg = $("authChooserDialog");
    if (!dlg) return;
    _lastAuthChooserTriggerEl = triggerEl || document.activeElement || $("googleSignInFallbackBtn");
    _setAuthChooserStatus("", false);
    _ensureGoogleGsiLoadedAndRendered();
    if (!dlg.open) {
      if (typeof dlg.showModal === "function") dlg.showModal();
      else dlg.setAttribute("open", "");
    }
    const focusTarget = ($("authChooserGoogleBtn") && !$("authChooserGoogleBtn").hidden)
      ? $("authChooserGoogleBtn")
      : $("authChooserInstagramBtn");
    try { focusTarget?.focus(); } catch {}
  }
  window.openAuthChooserDialog = openAuthChooserDialog;

  function closeAuthChooserDialog({ restoreFocus = true } = {}) {
    _setAuthChooserStatus("", false);
    const dlg = $("authChooserDialog");
    if (dlg && dlg.open) {
      if (typeof dlg.close === "function") dlg.close();
      else dlg.removeAttribute("open");
    }
    if (restoreFocus && _lastAuthChooserTriggerEl && document.contains(_lastAuthChooserTriggerEl)) {
      try { _lastAuthChooserTriggerEl.focus({ preventScroll: true }); } catch {}
    }
    _lastAuthChooserTriggerEl = null;
  }

  function _resolvedActiveProvider() {
    const p = String(authState.provider || authState.auth_source || "").trim().toLowerCase();
    if (p === "google" || p === "instagram" || p === "youtube" || p === "instagram_publish") return p;
    if (authState.user && authState.user.ig_username) return "instagram";
    if (authState.email) return "google";
    if (authState.youtube?.connected) return "youtube";
    if (authState.instagram_publish?.connected) return "instagram_publish";
    return "none";
  }

  function renderUnifiedAccountHeader() {
    const wrap = $("googleSignInBtn");
    const fallbackSignInBtn = $("googleSignInFallbackBtn");
    const googleFallbackOptBtn = $("authChooserGoogleBtn");
    const userBadge = $("userBadge");
    const openKeysBtn = $("openByokVaultBtn");
    const byokDot = $("byokStatusDot");
    const barSignOutBtn = $("userSignOutBtn");

    const activeProvider = _resolvedActiveProvider();
    const isIgSignedIn = Boolean(activeProvider === "instagram" && authState.user?.ig_username);
    const isAnySignedIn = Boolean(authState.authenticated || isIgSignedIn);
    const isOwnerSession = Boolean(authState.isOwner);

    if (!isAnySignedIn) {
      _setElVisible(userBadge, false);
      if (userBadge) {
        userBadge.textContent = "";
        userBadge.title = "Signed-in account";
      }
      _setElVisible(openKeysBtn, false);
      if (byokDot) byokDot.hidden = true;
      _setElVisible(barSignOutBtn, false);
      _setElVisible(fallbackSignInBtn, true);

      const cid = String(authState.google_client_id || "").trim();
      const gsiReady = Boolean(
        authState.google_signin_enabled && cid && wrap && wrap.childElementCount > 0 && window.google?.accounts?.id
      );
      _setElVisible(wrap, gsiReady);
      _setElVisible(googleFallbackOptBtn, !gsiReady);
      return;
    }

    _setElVisible(wrap, false);
    _setElVisible(googleFallbackOptBtn, true);
    _setElVisible(fallbackSignInBtn, false);

    let handle = "Signed in";
    if (activeProvider === "instagram" && authState.user?.ig_username) {
      handle = `Instagram · @${authState.user.ig_username}`;
    } else if (activeProvider === "instagram_publish" && authState.instagram_publish?.ig_username) {
      handle = `Instagram · @${authState.instagram_publish.ig_username}`;
    } else if (activeProvider === "google") {
      const gLabel = authState.name || authState.email || authState.user?.full_name || "Member";
      handle = `Google · ${gLabel}`;
    } else if (activeProvider === "youtube") {
      const ytLabel = authState.youtube?.channelTitle || authState.user?.full_name || "Channel";
      handle = `YouTube · ${ytLabel}`;
    } else {
      handle = authState.name || authState.user?.full_name || authState.email || "Signed in";
    }
    if (userBadge) {
      userBadge.textContent = handle;
      userBadge.title = isOwnerSession ? `${handle} (Owner Studio Access)` : handle;
    }
    _setElVisible(userBadge, true);

    const showKeys = !isOwnerSession && activeProvider !== "instagram_publish" && activeProvider !== "youtube";
    _setElVisible(openKeysBtn, showKeys);
    if (openKeysBtn) {
      openKeysBtn.classList.toggle("is-configured", Boolean(authState.byok_configured));
      openKeysBtn.title = authState.byok_configured
        ? "Studio Keys connected — manage encrypted Google Chirp 3: HD & Azure F0 keys"
        : "Manage encrypted Studio AI keys (Google Chirp 3: HD / Azure F0)";
    }
    if (byokDot) {
      byokDot.hidden = !authState.byok_configured;
    }
    _setElVisible(barSignOutBtn, true);
  }
  window.renderUnifiedAccountHeader = renderUnifiedAccountHeader;

  function _ensureGoogleGsiLoadedAndRendered() {
    const cid = String(authState.google_client_id || "").trim();
    const wrap = $("googleSignInBtn");
    const isAnySignedIn = Boolean(authState.authenticated || (authState.user && authState.user.ig_username));
    if (!authState.google_signin_enabled || !cid || isAnySignedIn) {
      renderUnifiedAccountHeader();
      return;
    }

    const mountBtn = () => {
      if (!window.google?.accounts?.id || authState.authenticated || (authState.user && authState.user.ig_username)) {
        renderUnifiedAccountHeader();
        return;
      }
      if (_gisInitializedClientId !== cid) {
        window.google.accounts.id.initialize({
          client_id: cid,
          callback: _handleGoogleCredentialCallback,
        });
        _gisInitializedClientId = cid;
      }
      if (wrap) {
        wrap.replaceChildren();
        window.google.accounts.id.renderButton(wrap, {
          type: "standard",
          theme: "outline",
          size: "large",
          shape: "pill",
          text: "continue_with",
          width: 320,
        });
      }
      renderUnifiedAccountHeader();
    };

    if (window.google?.accounts?.id) {
      mountBtn();
      return;
    }

    renderUnifiedAccountHeader();
    if (!_gisScriptPromise) {
      _gisScriptPromise = new Promise((resolve) => {
        const existing = document.querySelector('script[src="https://accounts.google.com/gsi/client"]');
        if (existing) {
          existing.addEventListener("load", () => resolve(true), { once: true });
          return;
        }
        const s = document.createElement("script");
        s.src = "https://accounts.google.com/gsi/client";
        s.async = true;
        s.defer = true;
        s.onload = () => resolve(true);
        s.onerror = () => resolve(false);
        document.head.appendChild(s);
      });
    }
    _gisScriptPromise.then((ok) => {
      if (ok) mountBtn();
      else renderUnifiedAccountHeader();
    });
  }

  function promptGoogleSignIn() {
    openAuthChooserDialog();
  }
  window.promptGoogleSignIn = promptGoogleSignIn;

  function _startGoogleFromChooser() {
    if (!authState.google_signin_enabled || !authState.google_client_id) {
      const envHint = window.MehfilPWA?.checkAuthEnvironmentHint?.() || "";
      _setAuthChooserStatus(
        envHint || "Google Sign-In is currently unavailable on this server. Choose Continue with Instagram or configure GOOGLE_OAUTH_CLIENT_ID.",
        true
      );
      window.MehfilTabSession?.setOAuthInProgress?.(false);
      return;
    }
    window.MehfilTabSession?.setOAuthInProgress?.(true);
    _ensureGoogleGsiLoadedAndRendered();
    if (window.google?.accounts?.id) {
      _setAuthChooserStatus("Opening Google Sign-In prompt…", false);
      try {
        window.google.accounts.id.prompt((notification) => {
          if (notification && (notification.isNotDisplayed?.() || notification.isSkippedMoment?.())) {
            window.MehfilTabSession?.setOAuthInProgress?.(false);
            _setAuthChooserStatus(
              "Google popup was suppressed by browser settings. Use the Continue with Instagram option or allow popups for this site.",
              true
            );
          }
        });
      } catch {
        window.MehfilTabSession?.setOAuthInProgress?.(false);
        _setAuthChooserStatus("Could not launch Google Sign-In prompt.", true);
      }
    } else {
      window.MehfilTabSession?.setOAuthInProgress?.(false);
      _setAuthChooserStatus(
        "Google Sign-In script could not load (blocked or offline). Try Continue with Instagram.",
        true
      );
    }
  }

  function _startInstagramFromChooser() {
    if (authState.saas?.instagram?.configured === false) {
      window.MehfilTabSession?.setOAuthInProgress?.(false);
      _setAuthChooserStatus("Instagram Login is currently unavailable on this server. Choose Continue with Google.", true);
      return;
    }
    window.MehfilTabSession?.setOAuthInProgress?.(true);
    _setAuthChooserStatus("Redirecting to Instagram Login…", false);
    const targetUrl = `/api/auth/instagram/login?next=${encodeURIComponent(buildStudioReturnPath())}`;
    window.location.assign(targetUrl);
  }

  async function performUserLogout() {
    try {
      await fetch("/api/auth/logout", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
    } finally {
      window.MehfilTabSession?.setOAuthInProgress?.(false);
      if (window.MehfilTabSession && typeof window.MehfilTabSession.performFreshStartReset === "function") {
        await window.MehfilTabSession.performFreshStartReset({ clearComposer: true, callLogout: false });
      } else {
        window.MehfilPWA?.clearRuntimeCache?.();
        try {
          safeStorageRemove("mehfil_studio_voice_id");
          safeStorageRemove("mehfil_studio_fav_voices");
          safeStorageRemove("mehfil_engine_mode");
        } catch {}
      }
      _resetAuthStateClean();
      renderUnifiedAccountHeader();
      closeByokVaultModal();
      closeAuthChooserDialog({ restoreFocus: false });
      if (typeof window.setEngineMode === "function") {
        window.setEngineMode("manual", { persist: true, silent: true });
      }
      if (typeof window.MehfilInstaCard?.clearDraft === "function") {
        try { await window.MehfilInstaCard.clearDraft(); } catch {}
      }
      syncUiFromAuthState();
      await refreshAuthStatus();
      if (typeof window.loadStudioVoicesCatalog === "function") {
        await window.loadStudioVoicesCatalog({ preserveChoice: false });
      }
    }
  }

  function buildStudioReturnPath() {
    try {
      const sp = new URLSearchParams(window.location.search);
      return sp.get("source") === "pwa" ? "/studio?source=pwa" : "/studio";
    } catch {
      return "/studio";
    }
  }

  function showPublishOauthNotice(message, isError = false) {
    const box = $("pubOauthAlert");
    if (box) {
      if (!message) {
        box.textContent = "";
        box.hidden = true;
        box.classList.add("hidden");
      } else {
        box.textContent = String(message);
        box.hidden = false;
        box.classList.remove("hidden");
        box.style.borderColor = isError ? "var(--danger-accent, #b91c1c)" : "var(--accent-solid, #8c3515)";
        box.style.color = isError ? "var(--danger-accent, #991b1b)" : "var(--studio-text, #2b1b11)";
      }
    }
    if (!message) return;
    if (isError && typeof window.showErrorToast === "function") {
      window.showErrorToast(String(message));
    } else if (!isError && typeof window.showFavToast === "function") {
      window.showFavToast(String(message), true);
    }
  }

  function syncConnectLinksHref() {
    const nextParam = encodeURIComponent(buildStudioReturnPath());
    const igLink = $("pubIgConnectLink");
    if (igLink) igLink.setAttribute("href", `/api/auth/instagram/login?next=${nextParam}&purpose=publish`);
    const ytLink = $("pubYtConnectLink");
    if (ytLink) ytLink.setAttribute("href", `/api/auth/youtube/login?next=${nextParam}`);
  }

  function syncUiFromAuthState() {
    const subtitle = $("publishAccountSubtitle");
    const signOutBtn = $("publishSignOutBtn");
    syncConnectLinksHref();

    const igPubObj = authState.instagram_publish || null;
    const igHandlePub = String(
      igPubObj ? (igPubObj.ig_username || "") : (authState.user?.ig_username || "")
    ).replace(/^@+/, "");
    const igConnected = Boolean(igPubObj ? igPubObj.connected : (authState.authenticated && igHandlePub));
    const ytConnected = Boolean(authState.youtube?.connected);

    if (authState.authenticated) {
      const p = _resolvedActiveProvider();
      const loginIgLabel = authState.user?.ig_username ? `@${authState.user.ig_username}` : "";
      const handle = p === "instagram" && loginIgLabel
        ? `Instagram · ${loginIgLabel}`
        : (p === "google"
            ? `Google · ${authState.name || authState.email || "Member"}`
            : (p === "instagram_publish" && igHandlePub
                ? `Channel · @${igHandlePub}`
                : (authState.name || authState.user?.full_name || authState.email || "Signed in")));
      const hasSocial = Boolean(igConnected || ytConnected);
      if (subtitle) {
        if (authState.isOwner) {
          subtitle.textContent = hasSocial
            ? `${handle} · Owner Studio Access`
            : `${handle} · Owner Studio Access (connect Instagram/YouTube below to publish)`;
        } else {
          subtitle.textContent = hasSocial
            ? `Signed in as ${handle} · Separate publishing channels active`
            : `Signed in as ${handle} · Connect Instagram or YouTube below to publish`;
        }
      }
      if (signOutBtn) signOutBtn.classList.remove("hidden");
    } else {
      if (subtitle) subtitle.textContent = "Sign In with Google or Instagram to render & publish";
      if (signOutBtn) signOutBtn.classList.add("hidden");
    }
    _ensureGoogleGsiLoadedAndRendered();

    // Instagram (independent publishing channel)
    const igStatus = $("pubIgStatus");
    const igLink = $("pubIgConnectLink");
    const igDisc = $("pubIgDisconnectBtn");
    const igChk = $("pubDestIg");
    if (igStatus) {
      igStatus.textContent = igConnected
        ? `@${igHandlePub}`
        : (authState.authenticated ? "Not connected" : "Not signed in");
    }
    if (igLink) {
      igLink.classList.remove("hidden");
      igLink.textContent = igConnected ? "Switch" : "Connect";
    }
    if (igDisc) igDisc.classList.toggle("hidden", !igConnected);
    if (igChk) {
      igChk.disabled = !igConnected;
      if (!igConnected) igChk.checked = false;
    }

    // YouTube (independent publishing channel)
    const ytStatus = $("pubYtStatus");
    const ytLink = $("pubYtConnectLink");
    const ytDisc = $("pubYtDisconnectBtn");
    const ytChk = $("pubDestYt");
    if (ytStatus) ytStatus.textContent = ytConnected ? (authState.youtube.channelTitle || authState.youtube.channel_title || "Connected") : "Not connected";
    if (ytLink) {
      ytLink.classList.remove("hidden");
      ytLink.textContent = ytConnected ? "Switch" : "Connect";
    }
    if (ytDisc) ytDisc.classList.toggle("hidden", !ytConnected);
    if (ytChk) {
      ytChk.disabled = !ytConnected;
      if (!ytConnected) ytChk.checked = false;
    }

    // WhatsApp Channel (Owner-only Website Webhook Feed `/api/webhook/content`)
    const waCard = $("pubWaCard");
    const waChk = $("pubDestWa");
    const waStatus = $("pubWaStatus");
    const waConfigured = Boolean(authState.whatsapp?.configured ?? true);
    const waAuthorized = Boolean(authState.isOwner && authState.whatsapp?.authorized);
    const waSecretReady = Boolean(authState.whatsapp?.secretConfigured);
    const waWebhookPath = authState.whatsapp?.webhookPath || "/api/webhook/content";
    const waReady = Boolean(waAuthorized && waConfigured);

    const whInput = $("pubWebhookUrlInput");
    if (whInput) whInput.value = `${window.location.origin}${waWebhookPath}`;
    const whHint = $("pubWebhookSecretHint");
    if (whHint) {
      whHint.textContent = waSecretReady
        ? "Protected by WEBSITE_WEBHOOK_SECRET"
        : "Set WEBSITE_WEBHOOK_SECRET on Vercel";
    }

    if (waCard) waCard.classList.remove("hidden");
    if (waChk) {
      waChk.disabled = !waReady;
      if (!waReady) waChk.checked = false;
    }
    if (waStatus) {
      if (waReady && waSecretReady) {
        waStatus.textContent = `Website Webhook ready · ${waWebhookPath}`;
      } else if (waReady) {
        waStatus.textContent = `Saves to ${waWebhookPath} (add WEBSITE_WEBHOOK_SECRET on Vercel)`;
      } else if (authState.authenticated) {
        waStatus.textContent = "Studio Owner sign-in required";
      } else {
        waStatus.textContent = "Sign in as Studio Owner to unlock";
      }
    }

    // Facebook Page (Owner-only when linked)
    const fbReady = Boolean(authState.isOwner && authState.facebook?.connected);
    const fbCard = $("pubFbCard");
    const fbStatus = $("pubFbStatus");
    const fbChk = $("pubDestFb");
    if (fbCard) fbCard.classList.toggle("hidden", !fbReady);
    if (fbStatus && fbReady) fbStatus.textContent = authState.facebook.pageName || authState.facebook.page_name || "Connected Page";
    if (fbChk && !fbReady) fbChk.checked = false;

    updateSubmitButtonLabel();

    window.MehfilAuthState = {
      authenticated: Boolean(authState.authenticated),
      provider: _resolvedActiveProvider(),
      studio_uid: String(authState.studio_uid || ""),
      isOwner: Boolean(authState.isOwner),
      auth_source: authState.auth_source || "none",
      email: authState.email || "",
      name: authState.name || "",
      byok_configured: Boolean(authState.byok_configured),
      byok: authState.byok || null,
      google_signin_enabled: Boolean(authState.google_signin_enabled),
      google_client_id: authState.google_client_id || "",
      user: authState.user || null,
      instagram_publish: authState.instagram_publish || { connected: false, ig_username: "" },
    };
    document.dispatchEvent(new CustomEvent("mehfil:authchange", { detail: window.MehfilAuthState }));
  }

  function ensureOauthPopupListeners() {
    if (oauthListenerBound) return;
    oauthListenerBound = true;
    window.addEventListener("message", (ev) => {
      if (ev.origin !== window.location.origin) return;
      const msg = ev.data;
      if (!msg || msg.type !== "mehfil_oauth_result") return;
      if (oauthPopupHandled) return;
      oauthPopupResultSeen = msg;
      void finalizePopupOauth(msg.provider, msg);
    });
    try {
      if (typeof BroadcastChannel === "function") {
        oauthBroadcastChannel = new BroadcastChannel("mehfil_oauth_v1");
        oauthBroadcastChannel.addEventListener("message", (ev) => {
          const msg = ev.data;
          if (!msg || msg.type !== "mehfil_oauth_result") return;
          if (oauthPopupHandled) return;
          oauthPopupResultSeen = msg;
          void finalizePopupOauth(msg.provider, msg);
        });
      }
    } catch {
      /* BroadcastChannel unsupported */
    }
  }

  async function finalizePopupOauth(providerHint, signalResult) {
    if (oauthPopupHandled) return;
    oauthPopupHandled = true;
    window.MehfilTabSession?.setOAuthInProgress?.(false);
    if (oauthPollTimer) {
      window.clearInterval(oauthPollTimer);
      oauthPollTimer = 0;
    }
    if (oauthPopupRef && !oauthPopupRef.closed) {
      try { oauthPopupRef.close(); } catch {}
    }
    oauthPopupRef = null;
    const prevStudioUid = String(authState.studio_uid || "").trim();
    const latest = await refreshAuthStatus({ maxAttempts: 3 });
    const nextStudioUid = String(latest?.studio_uid || "").trim();
    if (prevStudioUid !== nextStudioUid && typeof window.invalidateMehfilAudioPreviewCache === "function") {
      window.invalidateMehfilAudioPreviewCache();
    }
    if (typeof window.loadStudioVoicesCatalog === "function") {
      await window.loadStudioVoicesCatalog({ preserveChoice: true });
    }
    if (!latest) {
      showPublishOauthNotice(
        "Could not verify connection status with the server. Refresh the page and check Publish status.",
        true
      );
      return;
    }
    const targetProvider = String(signalResult?.provider || providerHint || "instagram");
    const igHandleNow = String(latest?.instagram_publish?.ig_username || latest?.user?.ig_username || "").replace(/^@+/, "");
    const isNowConnected = targetProvider === "youtube"
      ? Boolean(latest?.youtube?.connected)
      : Boolean(latest?.instagram_publish?.connected || (latest?.authenticated && igHandleNow));
    if (signalResult && !signalResult.ok) {
      showPublishOauthNotice(
        signalResult.error || signalResult.detail || `Could not connect ${targetProvider}.`,
        true
      );
      return;
    }
    if (isNowConnected) {
      const label = targetProvider === "youtube"
        ? `Connected YouTube (${latest.youtube.channelTitle || "Ready"})`
        : `Connected Instagram (@${igHandleNow})`;
      showPublishOauthNotice(label, false);
      return;
    }
    if (signalResult && signalResult.ok) {
      showPublishOauthNotice(
        "Authorization finished in the popup window, but this app window uses an isolated cookie session. Open https://mehfilvoicestudio.com/studio in a regular browser tab in this same profile, or re-install the app from this profile.",
        true
      );
    }
  }

  async function refreshAuthStatus(opts = {}) {
    const maxAttempts = Math.min(3, Math.max(1, Number(opts?.maxAttempts || 2)));
    if (!opts?.force && authRefreshPromise && authRefreshAttempts >= maxAttempts) {
      return authRefreshPromise;
    }
    const run = (async () => {
      if (window.__mehfilPendingLogoutPromise) {
        try { await window.__mehfilPendingLogoutPromise; } catch {}
      }
      for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
        try {
          const res = await fetch("/api/auth/me", { credentials: "same-origin", cache: "no-store" });
          if (!res.ok) {
            if ((res.status >= 500 || res.status === 429) && attempt < maxAttempts) {
              await new Promise((r) => window.setTimeout(r, 450 * attempt));
              continue;
            }
            return null;
          }
          const data = await res.json();
          authState.authenticated = Boolean(data.authenticated);
          authState.provider = String(data.provider || data.auth_source || (data.user ? "instagram" : "none"));
          authState.studio_uid = String(data.studio_uid || "");
          authState.isOwner = Boolean(data.is_owner ?? data.isOwner);
          authState.auth_source = String(data.auth_source || (data.user ? "instagram" : "none"));
          authState.email = String(data.email || "");
          authState.name = String(data.name || data.displayName || "");
          authState.picture = String(data.picture || "");
          authState.byok_configured = Boolean(data.byok_configured);
          authState.byok = data.byok || null;
          authState.google_signin_enabled = Boolean(data.google_signin_enabled);
          authState.google_client_id = String(data.google_client_id || "");
          authState.saas = data.saas || null;
          authState.user = data.user || null;
          authState.instagram_publish = data.instagram_publish || {
            connected: Boolean(data.user && data.user.ig_username),
            ig_username: String(data.user?.ig_username || ""),
            account_type: String(data.user?.account_type || ""),
            separate_from_login: false,
          };
          authState.youtube = data.youtube || { connected: false };
          authState.whatsapp = data.saas?.whatsapp || { configured: false, authorized: false };

          if (authState.isOwner) {
            const [waRes, fbRes] = await Promise.allSettled([
              fetch("/api/whatsapp/status", { credentials: "same-origin", cache: "no-store" }),
              fetch("/api/facebook/status", { credentials: "same-origin", cache: "no-store" }),
            ]);
            if (waRes.status === "fulfilled" && waRes.value.ok) {
              authState.whatsapp = await waRes.value.json().catch(() => ({}));
            }
            if (fbRes.status === "fulfilled" && fbRes.value.ok) {
              authState.facebook = await fbRes.value.json().catch(() => ({}));
            }
          }
          syncUiFromAuthState();
          return authState;
        } catch {
          if (attempt < maxAttempts) {
            await new Promise((r) => window.setTimeout(r, 450 * attempt));
            continue;
          }
        }
      }
      return null;
    })();
    authRefreshPromise = run;
    authRefreshAttempts = maxAttempts;
    try {
      return await run;
    } finally {
      if (authRefreshPromise === run) {
        authRefreshPromise = null;
        authRefreshAttempts = 0;
      }
    }
  }
  window.refreshAuthStatus = refreshAuthStatus;

  async function loadSeoLearningProfile() {
    try {
      const res = await fetch("/api/seo/learning-profile", { credentials: "same-origin", cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      if (Array.isArray(data.suggested_handles)) renderSuggestedHandles(data.suggested_handles);
      if (Array.isArray(data.saved_top_handles) && data.saved_top_handles.length && getTop3Handles().length === 0) {
        setTop3Handles(data.saved_top_handles);
      }
      renderLearningInsights(data);
    } catch {}
  }

  async function generateViralSeo(opts = {}) {
    const { preserveManual = false, silent = false } = opts || {};
    const poem = getActivePoemText();
    const btn = $("pubGenSeoBtn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Optimizing…";
    }
    const task = (async () => {
      try {
        persistHandlesFromInputs();
        const res = await fetch("/api/seo/generate", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            script: poem,
            emotion: getActiveEmotion(),
            top_handles: getTop3Handles(),
            poet_name: getPenName() || undefined,
            websites: getCreatorWebsites(),
            include_live_trends: true,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.success) {
          throw new Error(data.detail || `SEO generation failed (HTTP ${res.status})`);
        }
        currentSeoPack = data;
        currentYtTags = Array.isArray(data.youtube?.tags) ? data.youtube.tags : [];
        lastSeoPoem = poem;

        const hookEl = $("pubHookInput");
        const capEl = $("pubCaption");
        const ytEl = $("pubYtTitle");
        if (hookEl && data.on_screen_hook && (!preserveManual || !hookEl.value.trim())) {
          hookEl.value = data.on_screen_hook;
        }
        if (capEl && data.instagram?.caption && (!preserveManual || !capEl.value.trim())) {
          capEl.value = data.instagram.caption;
        }
        if (ytEl && data.youtube?.title && (!preserveManual || !ytEl.value.trim())) {
          ytEl.value = data.youtube.title;
          updateYtTitleCount();
        }
        if ($("pubBestTimeBadge") && data.best_ist_window) {
          $("pubBestTimeBadge").textContent = `⏰ Best: ${data.best_ist_window}`;
        }
        const scoreBadge = $("pubViralScoreBadge");
        if (scoreBadge) {
          scoreBadge.textContent = `Score ${data.viral_score || 0}/100`;
          scoreBadge.classList.remove("hidden");
        }
        const metaLine = $("pubSeoMetaLine");
        if (metaLine) {
          metaLine.textContent = `${data.theme_label || "Shayari SEO"} · ${(data.instagram?.hashtags || []).length} Niche Tags · ${currentYtTags.length} YT Tags`;
        }
        if (Array.isArray(data.suggested_handles)) renderSuggestedHandles(data.suggested_handles);
        renderLearningInsights({
          winning_hook: data.selected_strategy?.hook_label,
          winning_cta: data.selected_strategy?.cta_label,
          top_learned_hashtags: data.instagram?.hashtags || [],
          live_trends: data.live_trends || [],
          synced_ig_posts: data.selected_strategy?.synced_ig_posts,
          synced_yt_videos: data.selected_strategy?.synced_yt_videos,
          best_ist_window: data.best_ist_window,
        });
      } catch (err) {
        if (!silent) appendStatus("Viral SEO", false, err?.message || String(err));
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = "⚡ Auto SEO";
        }
        seoInFlight = null;
      }
    })();
    seoInFlight = task;
    return task;
  }

  async function syncAndLearnTrends() {
    const btn = $("pubSyncLearnBtn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Learning…";
    }
    try {
      persistHandlesFromInputs();
      const res = await fetch("/api/seo/sync-insights", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ saved_handles: getTop3Handles() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        throw new Error(data.detail || `Sync failed (HTTP ${res.status}) — sign in first`);
      }
      renderLearningInsights(data);
      appendStatus(
        "Self-Learning SEO",
        true,
        `Adapted from ${data.synced_ig_posts || 0} IG + ${data.synced_yt_videos || 0} YT posts & ${data.live_trends_count || 0} live trends`,
        ""
      );
    } catch (err) {
      appendStatus("Self-Learning SEO", false, err?.message || String(err));
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "🧠 Sync & Learn";
      }
    }
  }

  function _supportsNativeShare() {
    return typeof navigator !== "undefined" && typeof navigator.share === "function";
  }

  function _formatDurationClock(sec) {
    if (!Number.isFinite(sec) || sec <= 0) return "";
    const total = Math.round(sec);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function _getPayloadSlideSignature(slide) {
    if (!slide) return "";
    return [
      slide.slideIndex ?? 0,
      slide.sourceType || "",
      slide.overlayMode || "",
      slide.textZone || "",
      slide.frameStyle || "",
      slide.photoScrimMode || "",
      slide.poemText || "",
      slide.signOff || "",
      slide.blobSize || slide.sourceBlob?.size || 0,
      slide.updatedAt || 0,
    ].join(":");
  }

  function getCurrentCoverSignature() {
    const ratio = getSelectedAspectRatio();
    const head = ($("pubCoverHeadline")?.value || "").trim();
    const sub = ($("pubCoverSubtitle")?.value || "").trim();
    const wm = ($("pubCoverWatermarkToggle")?.checked ?? true) ? 1 : 0;
    const useReelBg = ($("pubAlsoUseReelBgToggle")?.checked ?? true) ? 1 : 0;
    const readyList = Array.isArray(syncedCoverPayload?.readySlides) && syncedCoverPayload.readySlides.length
      ? syncedCoverPayload.readySlides
      : (syncedCoverPayload && !syncedCoverPayload.cleared ? [syncedCoverPayload] : []);
    const slidesSig = readyList.map(_getPayloadSlideSignature).join(";");
    return [
      syncedCoverPayload?.updatedAt || 0,
      syncedCoverPayload?.coverSlideIndex ?? 0,
      slidesSig,
      coverSyncMode,
      coverMode,
      ratio,
      head,
      sub,
      wm,
      useReelBg,
      customBgDataUrl ? customBgDataUrl.length : 0,
      customCoverDataUrl ? customCoverDataUrl.length : 0,
      window.postTheme || "parchment",
    ].join("|");
  }

  function invalidateReelCache({ showStaleNotice = true } = {}) {
    window.__mehfilLastRenderedReelValid = false;
    window.__mehfilLastRenderedReelBlob = null;
    if (typeof window.invalidateReelExportCache === "function") {
      window.invalidateReelExportCache();
    }
    if (hasRenderedReelVideo) {
      lastRenderedReelCoverSig = "__invalidated__";
      const renderBtn = $("pubRenderReelBtn");
      if (renderBtn && !renderBtn.disabled) {
        renderBtn.textContent = "🎬 Render / Update Reel (.MP4)";
      }
      const statusEl = $("reelExportStatus");
      if (statusEl && showStaleNotice) {
        statusEl.textContent = "Visual updated — click Render to rebuild Reel (.MP4)";
        statusEl.classList.remove("hidden");
      }
    } else {
      lastRenderedReelCoverSig = "";
    }
    syncReelStaleState();
  }

  function syncAudioReadinessUi() {
    const audioUrl = getActiveAudioUrl();
    const hasAudio = Boolean(audioUrl);
    const audioEl = $("audioPlayer") || $("mainVerseAudioPlayer");
    const durStr = hasAudio ? _formatDurationClock(audioEl?.duration) : "";

    const bar = $("pubAudioReadinessBar");
    if (bar) bar.classList.toggle("is-ready", hasAudio);

    const statusBadge = $("pubAudioStatusBadge");
    if (statusBadge) {
      statusBadge.textContent = hasAudio
        ? (durStr ? `Audio Ready · ${durStr}` : "Audio Ready")
        : "No audio yet — Visual Post PNG is ready";
    }

    const goBtn = $("pubGoToVoiceStageBtn");
    if (goBtn) {
      goBtn.hidden = hasAudio;
      goBtn.classList.toggle("hidden", hasAudio);
    }

    const mp3Link = $("pubDownloadMp3Link");
    if (mp3Link) {
      if (hasAudio) {
        mp3Link.setAttribute("href", audioUrl);
        mp3Link.removeAttribute("aria-disabled");
        mp3Link.classList.remove("opacity-50");
      } else {
        mp3Link.setAttribute("href", "#");
        mp3Link.setAttribute("aria-disabled", "true");
        mp3Link.classList.add("opacity-50");
      }
    }
  }

  function setPreviewTab(tab) {
    const next = tab === "reel" ? "reel" : "post";
    activePreviewTab = next;
    const grid = $("pubPreviewGrid");
    if (grid) grid.setAttribute("data-mobile-tab", next);

    const postPane = $("pubPostCoverPreviewPane");
    const reelPane = $("pubReelPreviewPane");
    if (postPane) postPane.classList.toggle("is-tab-hidden", next !== "post");
    if (reelPane) reelPane.classList.toggle("is-tab-hidden", next !== "reel");

    const postBtn = $("pubTabPostCoverBtn");
    const reelBtn = $("pubTabReelBtn");
    if (postBtn) {
      const active = next === "post";
      postBtn.setAttribute("aria-selected", active ? "true" : "false");
      postBtn.classList.toggle("is-active", active);
    }
    if (reelBtn) {
      const active = next === "reel";
      reelBtn.setAttribute("aria-selected", active ? "true" : "false");
      reelBtn.classList.toggle("is-active", active);
    }

    if (next !== "reel") {
      const pubVid = $("pubReelVideo");
      if (pubVid && !pubVid.paused) {
        try { pubVid.pause(); } catch {}
      }
    }
  }

  function syncReelStaleState() {
    const staleEl = $("pubReelStaleBadge");
    const currentSig = getCurrentCoverSignature();
    const isStale = Boolean(hasRenderedReelVideo && lastRenderedReelCoverSig && lastRenderedReelCoverSig !== currentSig);
    if (staleEl) {
      staleEl.hidden = !isStale;
      staleEl.classList.toggle("hidden", !isStale);
    }
    const reelDot = $("pubTabReelDot");
    if (reelDot) reelDot.classList.toggle("is-ready", Boolean(hasRenderedReelVideo));
  }

  function syncPostCoverPreviewPane() {
    const postData = window.MehfilInstaCard?.getAttachedPostSlides?.() || {
      readyCount: 0,
      totalSlides: 1,
      aspectRatio: getSelectedAspectRatio(),
      coverSlideIndex: 0,
      slides: [],
    };
    const slides = Array.isArray(postData.slides) ? postData.slides : [];
    if (activePreviewSlideIdx >= slides.length) activePreviewSlideIdx = 0;

    const hasAttached = slides.length > 0;
    const showVisualCard = hasAttached && coverSyncMode === "visualCard";

    const img = $("pubAttachedPreviewImg");
    const safeWrap = $("pubSafePreviewWrap");
    const emptyState = $("pubPostEmptyState");
    const carouselNav = $("pubCarouselNav");
    const slideCounter = $("pubSlideCounter");
    const coverPinnedBadge = $("pubCoverPinnedBadge");
    const editBtn = $("pubAttachedEditBtn");
    const clearBtn = $("pubAttachedClearBtn");
    const sourceBadge = $("pubPreviewSourceBadge");
    const resBadge = $("pubPreviewResolutionBadge");
    const postDot = $("pubTabPostDot");

    const activeRatio = getSelectedAspectRatio();
    const [ratioW, ratioH] = RATIO_DIMENSIONS[activeRatio] || [1080, 1920];

    if (showVisualCard) {
      const cur = slides[activePreviewSlideIdx] || slides[0];
      if (img && cur?.objectUrl) {
        img.src = cur.objectUrl;
        img.width = cur.width || ratioW;
        img.height = cur.height || ratioH;
        img.hidden = false;
        img.classList.remove("hidden");
      }
      if (safeWrap) {
        safeWrap.hidden = true;
        safeWrap.classList.add("hidden");
      }
      if (emptyState) {
        emptyState.hidden = true;
        emptyState.classList.add("hidden");
      }
      if (editBtn) editBtn.textContent = "🎨 Edit / Change Visual";
      if (clearBtn) {
        clearBtn.hidden = false;
        clearBtn.classList.remove("hidden");
      }
      if (sourceBadge) {
        const modeTag = cur.overlayMode === "asIs" ? " · As-Is" : "";
        sourceBadge.textContent = `${cur.sourceLabel || "Visual Post"}${modeTag}`;
      }
      if (resBadge) {
        resBadge.textContent = `${cur.width || ratioW}×${cur.height || ratioH}`;
      }
      if (carouselNav) {
        const multi = slides.length > 1;
        carouselNav.hidden = !multi;
        carouselNav.classList.toggle("hidden", !multi);
        if (multi) {
          if (slideCounter) slideCounter.textContent = `Slide ${activePreviewSlideIdx + 1} / ${slides.length}`;
          if (coverPinnedBadge) {
            const pinnedIdx = Number(postData.coverSlideIndex) || 0;
            coverPinnedBadge.textContent = `Cover Frame 0: Slide ${pinnedIdx + 1}`;
          }
        }
      }
    } else {
      if (img) {
        img.removeAttribute("src");
        img.hidden = true;
        img.classList.add("hidden");
      }
      if (safeWrap) {
        safeWrap.hidden = false;
        safeWrap.classList.remove("hidden");
      }
      if (emptyState) {
        emptyState.hidden = hasAttached;
        emptyState.classList.toggle("hidden", hasAttached);
      }
      if (editBtn) editBtn.textContent = hasAttached ? "🎨 Edit / Change Visual" : "🎨 Create Visual Post";
      if (clearBtn) {
        clearBtn.hidden = !hasAttached;
        clearBtn.classList.toggle("hidden", !hasAttached);
      }
      if (carouselNav) {
        carouselNav.hidden = true;
        carouselNav.classList.add("hidden");
      }
      if (sourceBadge) {
        if (coverMode === "custom") sourceBadge.textContent = "Manual Cover";
        else if (hasAttached && coverSyncMode === "bgArt") sourceBadge.textContent = "Bg Art + Cover Text";
        else sourceBadge.textContent = "Cover Default";
      }
      if (resBadge) resBadge.textContent = `${ratioW}×${ratioH}`;
    }

    if (postDot) postDot.classList.toggle("is-ready", hasAttached);

    const allSlidesBtn = $("pubDownloadAllSlidesBtn");
    if (allSlidesBtn) {
      const showAll = slides.length > 1;
      allSlidesBtn.hidden = !showAll;
      allSlidesBtn.classList.toggle("hidden", !showAll);
      allSlidesBtn.textContent = `📦 Download All Slides (${slides.length})`;
    }

    const shareBtn = $("pubShareBtn");
    if (shareBtn) {
      const showShare = _supportsNativeShare() && hasAttached;
      shareBtn.hidden = !showShare;
      shareBtn.classList.toggle("hidden", !showShare);
    }
  }

  function prefillFromPoem() {
    const poem = getActivePoemText();
    const captionEl = $("pubCaption");
    if (captionEl && !captionEl.value.trim() && poem) {
      const pen = getPenName();
      const signLine = pen ? `\n✍️ — ${pen}` : "";
      captionEl.value = `Jo lafz dil mein reh jaate hain, wahi raat ko yaad aate hain.\n\nSave & share with someone who needs these words 🤍${signLine}\n\n#hindishayari #urdushayari #ghazal #shayari #mehfilvoicestudio`;
    }
    const ytTitleEl = $("pubYtTitle");
    if (ytTitleEl && !ytTitleEl.value.trim() && poem) {
      const firstLine = poem.split(/\r?\n/).find((l) => l.trim()) || "Mehfil Shayari";
      const suffix = " #Shorts";
      const trimmed = firstLine.trim().slice(0, 100 - suffix.length).trim();
      ytTitleEl.value = `${trimmed}${suffix}`;
      updateYtTitleCount();
    }

    const headEl = $("pubCoverHeadline");
    if (headEl && !coverHeadlineManual && !headEl.value.trim() && poem) {
      const firstLine = poem.split(/\r?\n/).find((l) => l.trim()) || "";
      const words = firstLine.trim().split(/\s+/).slice(0, 4).join(" ").replace(/[,।.?!]+$/, "");
      if (words) headEl.value = words.slice(0, 44);
    }
    syncAudioReadinessUi();
    syncPostCoverPreviewPane();
    renderCoverAndGridPreviews();
  }

  function _wrapTextBlock(ctx, text, maxW, maxLines = 4) {
    const lines = [];
    const paras = String(text || "").split(/\r?\n/);
    for (const para of paras) {
      const clean = para.trim();
      if (!clean) continue;
      const words = clean.split(/\s+/);
      let cur = "";
      for (const word of words) {
        const cand = cur ? `${cur} ${word}` : word;
        if (ctx.measureText(cand).width > maxW && cur) {
          lines.push(cur);
          cur = word;
          if (lines.length >= maxLines) return lines;
        } else {
          cur = cand;
        }
      }
      if (cur && lines.length < maxLines) lines.push(cur);
    }
    return lines;
  }

  const RATIO_DIMENSIONS = {
    "9:16": [1080, 1920],
    "3:4": [1080, 1440],
    "16:9": [1920, 1080],
    "1:1": [1080, 1080],
  };

  function getSelectedAspectRatio() {
    if (window.MehfilPreferences && typeof window.MehfilPreferences.getAspectRatio === "function") {
      return window.MehfilPreferences.getAspectRatio();
    }
    return "9:16";
  }

  function _getLockedUploadedBgUrl() {
    const shared = typeof window.getActiveUploadedBgDataUrl === "function" ? window.getActiveUploadedBgDataUrl() : "";
    return (customBgDataUrl || shared || (window.postTheme === "custom" ? (window.postCustomBgDataUrl || "") : "") || "").trim();
  }

  function syncAspectRatioButtons(ratio) {
    const clean = RATIO_DIMENSIONS[ratio] ? ratio : "9:16";
    document.querySelectorAll("#pubAspectRatioGroup .pub-ratio-btn").forEach((btn) => {
      const act = btn.getAttribute("data-ratio") === clean;
      btn.classList.toggle("is-active", act);
      btn.setAttribute("aria-pressed", act ? "true" : "false");
    });
    const stage = $("pubSafePreviewWrap") || $("pubSafePreviewCanvas")?.closest(".cover-preview-stage");
    if (stage) stage.setAttribute("data-ratio", clean);
    const canvas = $("pubSafePreviewCanvas");
    if (canvas) {
      if (clean === "16:9") { canvas.width = 480; canvas.height = 270; }
      else if (clean === "3:4") { canvas.width = 360; canvas.height = 480; }
      else if (clean === "1:1") { canvas.width = 360; canvas.height = 360; }
      else { canvas.width = 360; canvas.height = 640; }
    }
    const reelShell = $("pubReelMediaShell");
    if (reelShell) reelShell.setAttribute("data-ratio", clean);
    const reelFrameCanvas = $("pubReelFrame0Canvas");
    if (reelFrameCanvas && canvas) {
      reelFrameCanvas.width = canvas.width;
      reelFrameCanvas.height = canvas.height;
    }
    const vidDims = clean === "16:9" ? [384, 216] : (clean === "3:4" ? [270, 360] : (clean === "1:1" ? [320, 320] : [270, 480]));
    const reelVid = $("pubReelVideo");
    if (reelVid) {
      reelVid.width = vidDims[0];
      reelVid.height = vidDims[1];
    }
    const reelOv = $("pubReelPosterOverlay");
    if (reelOv) {
      reelOv.width = vidDims[0];
      reelOv.height = vidDims[1];
    }
  }

  async function _drawBaseThemeBackdrop(ctx, W, H, customBgUrl = "") {
    const activeTheme = (window.postTheme && ["parchment", "midnight", "mehfil", "custom"].includes(window.postTheme))
      ? window.postTheme
      : "parchment";
    const bgSrc = customBgUrl || _getLockedUploadedBgUrl();

    // Bright default parchment base (never transparent/black)
    const grad = ctx.createLinearGradient(0, 0, 0, H);
    if (activeTheme === "midnight") {
      grad.addColorStop(0, "#1D2434");
      grad.addColorStop(0.55, "#171D2B");
      grad.addColorStop(1, "#121722");
    } else if (activeTheme === "mehfil") {
      grad.addColorStop(0, "#331C12");
      grad.addColorStop(0.5, "#26140C");
      grad.addColorStop(1, "#180D08");
    } else {
      grad.addColorStop(0, "#FAF1DF");
      grad.addColorStop(0.5, "#F2E2C4");
      grad.addColorStop(1, "#E8D1AB");
    }
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    let hasDarkBg = activeTheme === "midnight" || activeTheme === "mehfil";
    if (hasDarkBg) {
      const glow = ctx.createRadialGradient(W / 2, H * 0.42, 40, W / 2, H * 0.46, W * 0.72);
      glow.addColorStop(0, activeTheme === "mehfil" ? "rgba(245, 158, 11, 0.24)" : "rgba(147, 197, 253, 0.18)");
      glow.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, W, H);
    }

    if (bgSrc) {
      const img = new Image();
      img.src = bgSrc;
      await img.decode();
      const scale = Math.max(W / img.width, H / img.height);
      const dw = img.width * scale;
      const dh = img.height * scale;
      ctx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);
      ctx.fillStyle = window.postCustomOverlay === "parchment" ? "rgba(250, 246, 238, 0.74)" : "rgba(20, 13, 9, 0.46)";
      ctx.fillRect(0, 0, W, H);
      hasDarkBg = window.postCustomOverlay !== "parchment";
    } else {
      const fx = W > H ? 105 : 72;
      const fy = W > H ? 75 : Math.round(H * 0.125);
      const fh = W > H ? (H - 150) : Math.round(H * 0.62);
      const fw = W > H ? (W - 210) : (W - 184);
      ctx.strokeStyle = hasDarkBg ? "rgba(245, 195, 110, 0.48)" : "rgba(174, 114, 40, 0.55)";
      ctx.lineWidth = 4;
      ctx.strokeRect(fx, fy, fw, fh);
      ctx.strokeStyle = hasDarkBg ? "rgba(255, 253, 248, 0.22)" : "rgba(140, 53, 21, 0.28)";
      ctx.lineWidth = 2;
      ctx.strokeRect(fx + 14, fy + 14, fw - 28, fh - 28);
    }
    return hasDarkBg;
  }

  function _loadCoverSyncModePref() {
    try {
      const saved = String(safeStorageGet(COVER_SYNC_PREF_KEY) || "").trim();
      if (saved === "visualCard" || saved === "bgArt" || saved === "unlinked") {
        coverSyncMode = saved;
      }
    } catch {}
  }

  function _saveCoverSyncModePref(mode) {
    const clean = ["visualCard", "bgArt", "unlinked"].includes(mode) ? mode : "visualCard";
    coverSyncMode = clean;
    if (clean !== "unlinked") _manualOverrideNote = false;
    try {
      safeStorageSet(COVER_SYNC_PREF_KEY, clean);
    } catch {}
    window.MehfilInstaCard?.setCoverSyncModePref?.(clean);
    try {
      document.dispatchEvent(new CustomEvent("mehfil:cover-sync-mode-changed", { detail: { coverSyncMode: clean } }));
    } catch {}
  }

  function _closeBitmapSafely(bmp, fbUrl) {
    if (bmp && typeof bmp.close === "function") {
      try {
        bmp.close();
      } catch {}
    }
    if (fbUrl && typeof fbUrl === "string" && fbUrl.startsWith("blob:")) {
      try {
        URL.revokeObjectURL(fbUrl);
      } catch {}
    }
  }

  async function _decodePayloadBitmap(payload) {
    if (!payload || payload.cleared || !payload.sourceBlob) {
      const oldBmp = syncedCoverBitmap;
      const oldUrl = syncedCoverFallbackUrl;
      syncedCoverBitmap = null;
      syncedCoverFallbackUrl = "";
      syncedCoverBlobRef = null;
      _closeBitmapSafely(oldBmp, oldUrl);
      return null;
    }
    if (syncedCoverBlobRef === payload.sourceBlob && syncedCoverBitmap) {
      return syncedCoverBitmap;
    }
    const tokenTs = Number(payload.updatedAt || Date.now());
    let nextBmp = null;
    let nextUrl = "";
    if (typeof createImageBitmap === "function") {
      try {
        nextBmp = await createImageBitmap(payload.sourceBlob, { imageOrientation: "from-image" });
      } catch {
        try {
          nextBmp = await createImageBitmap(payload.sourceBlob);
        } catch {
          nextBmp = null;
        }
      }
    }
    if (!nextBmp) {
      nextUrl = URL.createObjectURL(payload.sourceBlob);
      nextBmp = await new Promise((resolve) => {
        const im = new Image();
        im.onload = async () => {
          if (typeof im.decode === "function") {
            try { await im.decode(); } catch {}
          }
          resolve(im);
        };
        im.onerror = () => resolve(null);
        im.src = nextUrl;
      });
      if (!nextBmp) {
        _closeBitmapSafely(null, nextUrl);
        return null;
      }
    }

    if (
      tokenTs < _latestSyncUpdatedAt ||
      !syncedCoverPayload ||
      syncedCoverPayload.cleared ||
      syncedCoverPayload.sourceBlob !== payload.sourceBlob
    ) {
      _closeBitmapSafely(nextBmp, nextUrl);
      return syncedCoverBitmap;
    }

    const oldBmp = syncedCoverBitmap;
    const oldUrl = syncedCoverFallbackUrl;
    syncedCoverBitmap = nextBmp;
    syncedCoverFallbackUrl = nextUrl;
    syncedCoverBlobRef = payload.sourceBlob;
    _closeBitmapSafely(oldBmp, oldUrl);
    return syncedCoverBitmap;
  }

  function _drawAmbientSoftBleedAsIs(ctx, img, W, H) {
    ctx.save();
    ctx.globalAlpha = 1.0;
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = "#121622";
    ctx.fillRect(0, 0, W, H);

    const iw = img.naturalWidth || img.width;
    const ih = img.naturalHeight || img.height;
    if (!iw || !ih) {
      ctx.restore();
      return;
    }

    const srcAspect = iw / ih;
    const targetAspect = W / H;
    if (Math.abs(srcAspect - targetAspect) <= 0.03) {
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = "high";
      const sc = Math.max(W / iw, H / ih);
      const dw = iw * sc;
      const dh = ih * sc;
      ctx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);
      ctx.restore();
      return;
    }

    // 2-step offscreen soft bleed (zero ctx.filter dependency — Safari & Chrome identical)
    const bleedW = 24;
    const bleedH = Math.max(24, Math.round((bleedW * H) / W));
    const tiny = document.createElement("canvas");
    tiny.width = bleedW;
    tiny.height = bleedH;
    const tctx = tiny.getContext("2d");
    if (tctx) {
      const coverScale = Math.max(bleedW / iw, bleedH / ih);
      const bw = iw * coverScale;
      const bh = ih * coverScale;
      tctx.drawImage(img, (bleedW - bw) / 2, (bleedH - bh) / 2, bw, bh);
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(tiny, 0, 0, W, H);
    }

    ctx.fillStyle = "rgba(14, 18, 28, 0.34)";
    ctx.fillRect(0, 0, W, H);

    const fitScale = Math.min((W * 0.94) / iw, (H * 0.94) / ih);
    const fgW = iw * fitScale;
    const fgH = ih * fitScale;
    ctx.shadowColor = "rgba(0, 0, 0, 0.45)";
    ctx.shadowBlur = 24;
    ctx.shadowOffsetX = 0;
    ctx.shadowOffsetY = 8;
    ctx.drawImage(img, (W - fgW) / 2, (H - fgH) / 2, fgW, fgH);
    ctx.restore();
  }

  function _syncCoverBridgeUi() {
    const pill = $("pubVisualSyncPill");
    const resyncBtn = $("pubCoverResyncBtn");
    const hasSyncedPayload = Boolean(syncedCoverPayload && !syncedCoverPayload.cleared && syncedCoverPayload.sourceBlob);
    if (pill) {
      if (_manualOverrideNote && coverSyncMode === "unlinked") {
        pill.textContent = "Manual cover active · Re-sync";
      } else if (!hasSyncedPayload) {
        pill.textContent = "No Visual Post attached — using Cover default";
      } else if (coverSyncMode === "unlinked") {
        pill.textContent = "Visual Post unlinked — keeping manual Cover";
      } else {
        const modeTag = syncedCoverPayload.overlayMode === "asIs" && coverSyncMode === "visualCard" ? " · As-Is" : "";
        pill.textContent = `Synced from Visual Post · ${syncedCoverPayload.sourceLabel || "Visual"}${modeTag}`;
      }
      pill.classList.toggle("is-active", hasSyncedPayload && coverSyncMode !== "unlinked");
    }
    if (resyncBtn) {
      resyncBtn.classList.toggle("hidden", !(hasSyncedPayload && (coverSyncMode === "unlinked" || coverMode === "custom")));
    }
    document.querySelectorAll('#pubCoverSyncModeGroup [role="radio"]').forEach((btn) => {
      const m = btn.getAttribute("data-sync-mode");
      const active = m === coverSyncMode;
      btn.setAttribute("aria-checked", active ? "true" : "false");
      btn.classList.toggle("is-active", active);
    });
  }

  async function _preloadFontsForCover(sampleText) {
    if (!document.fonts || typeof document.fonts.ready === "undefined") return;
    const loads = [];
    if (typeof document.fonts.load === "function") {
      const s = String(sampleText || "").trim() || "ख़ामोशी Mehfil";
      loads.push(document.fonts.load('700 44px "Noto Serif Devanagari"', s));
      if (/[\u0600-\u06FF]/.test(s)) {
        loads.push(document.fonts.load('600 44px "Noto Nastaliq Urdu"', s));
      }
    }
    const timer = new Promise((res) => setTimeout(res, 3500));
    try {
      if (loads.length) await Promise.race([Promise.allSettled(loads), timer]);
      await Promise.race([document.fonts.ready, timer]);
    } catch {}
  }

  function _sampleRawImageDarkness(img, W = 1080, H = 1920) {
    if (!img || !(img.naturalWidth || img.width)) {
      return { isDarkScene: true, isGenuinelyBrightPaper: false, mean: 0.14, stdDev: 0.05 };
    }
    if (window.MehfilInstaCard && typeof window.MehfilInstaCard.sampleTextZoneLuminance === "function") {
      const lum = window.MehfilInstaCard.sampleTextZoneLuminance(img, W, H, "center");
      const genuinelyBright = lum.mean >= 0.62 && lum.stdDev <= 0.18;
      return {
        isDarkScene: !genuinelyBright,
        isGenuinelyBrightPaper: genuinelyBright,
        mean: lum.mean,
        stdDev: lum.stdDev,
      };
    }
    try {
      const sw = 64;
      const sh = 64;
      const c = document.createElement("canvas");
      c.width = sw;
      c.height = sh;
      const ctx = c.getContext("2d", { willReadFrequently: true });
      if (!ctx) return { isDarkScene: true, isGenuinelyBrightPaper: false, mean: 0.2, stdDev: 0.1 };
      ctx.drawImage(img, 0, 0, sw, sh);
      const data = ctx.getImageData(0, 0, sw, sh).data;
      let sum = 0;
      const lums = [];
      for (let i = 0; i < data.length; i += 4) {
        const lum = (0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2]) / 255.0;
        sum += lum;
        lums.push(lum);
      }
      const mean = sum / Math.max(1, lums.length);
      let sq = 0;
      for (let i = 0; i < lums.length; i++) {
        const d = lums[i] - mean;
        sq += d * d;
      }
      const stdDev = Math.sqrt(sq / Math.max(1, lums.length));
      const genuinelyBright = mean >= 0.62 && stdDev <= 0.18;
      return { isDarkScene: !genuinelyBright, isGenuinelyBrightPaper: genuinelyBright, mean, stdDev };
    } catch {
      return { isDarkScene: true, isGenuinelyBrightPaper: false, mean: 0.2, stdDev: 0.1 };
    }
  }

  function _drawPublishZeroTofuSignOff(ctx, rawName, centerX, y, hasDarkBg, maxW) {
    if (window.MehfilInstaCard && typeof window.MehfilInstaCard.drawZeroTofuSignOff === "function") {
      window.MehfilInstaCard.drawZeroTofuSignOff(ctx, rawName, centerX, y, {
        isDark: hasDarkBg,
        dashColor: hasDarkBg ? "#F0D39A" : "#8A5E2B",
        textColor: hasDarkBg ? "#F3D598" : "#8C3515",
        fontSize: 30,
        dashWidth: 22,
        dashLineWidth: 1.6,
        gap: 12,
        maxWidth: maxW,
        alpha: 0.90,
        hasShadow: hasDarkBg,
      });
      return;
    }
    const clean = String(rawName || "")
      .replace(/[\r\n\t]+/g, " ")
      .replace(/[\u2600-\u27BF]|\uFE0F/g, "")
      .replace(/^[\s—–\-\u2010-\u2015]+/, "")
      .trim()
      .slice(0, 40);
    if (!clean) return;
    ctx.save();
    ctx.direction = "ltr";
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    ctx.font = '400 30px "Charm", Georgia, serif';
    const textW = Math.min(maxW || 800, ctx.measureText(clean).width);
    const dashW = 22;
    const gap = 12;
    const startX = Math.round(centerX - (dashW + gap + textW) / 2);
    ctx.strokeStyle = hasDarkBg ? "#F0D39A" : "#8A5E2B";
    ctx.lineWidth = 1.6;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(startX, Math.round(y));
    ctx.lineTo(startX + dashW, Math.round(y));
    ctx.stroke();
    ctx.fillStyle = hasDarkBg ? "#F3D598" : "#8C3515";
    ctx.fillText(clean, startX + dashW + gap, y, maxW || undefined);
    ctx.restore();
  }

  function _computeBgArtWaveformBox(W, H) {
    const safeBot = W > H ? (H - 95) : Math.round(H * 0.65);
    const boxH = Math.max(48, Math.round(Math.min(72, Math.max(52, H * 0.035)) / 2) * 2);
    const boxW = Math.max(360, Math.round((W * 0.64) / 2) * 2);
    const boxX = Math.round(((W - boxW) / 2) / 2) * 2;
    const boxY = Math.round(Math.min(H - boxH - 120, safeBot + 24) / 2) * 2;
    return { x: boxX, y: boxY, width: boxW, height: boxH };
  }

  function _releaseExcessSlideEntries(keepCount = 0) {
    for (let i = keepCount; i < cachedSlideEntries.length; i++) {
      const c = cachedSlideEntries[i]?.canvas;
      if (c) {
        c.width = 0;
        c.height = 0;
      }
    }
    if (cachedSlideEntries.length > keepCount) {
      cachedSlideEntries.length = keepCount;
    }
    if (keepCount === 0) {
      cachedFrame0Canvas = null;
    }
  }

  async function _decodeSingleSlideBitmap(blob) {
    if (!blob) return { bmp: null, url: "" };
    if (typeof createImageBitmap === "function") {
      try {
        const b = await createImageBitmap(blob, { imageOrientation: "from-image" });
        return { bmp: b, url: "" };
      } catch {
        try {
          const b = await createImageBitmap(blob);
          return { bmp: b, url: "" };
        } catch {}
      }
    }
    const objUrl = URL.createObjectURL(blob);
    const img = await new Promise((resolve) => {
      const im = new Image();
      im.onload = async () => {
        if (typeof im.decode === "function") {
          try { await im.decode(); } catch {}
        }
        resolve(im);
      };
      im.onerror = () => resolve(null);
      im.src = objUrl;
    });
    if (!img) {
      try { URL.revokeObjectURL(objUrl); } catch {}
      return { bmp: null, url: "" };
    }
    return { bmp: img, url: objUrl };
  }

  async function bakeAllSyncedSlides(ratioOverride = null, opts = {}) {
    const seq = ++slideBakeSeq;
    const activeRatio = RATIO_DIMENSIONS[ratioOverride] ? ratioOverride : getSelectedAspectRatio();
    const [W, H] = RATIO_DIMENSIONS[activeRatio] || [1080, 1920];
    const stampSignature = opts?.stampSignature !== false;
    const payload = syncedCoverPayload || window.MehfilInstaCard?.getCoverSyncPayload?.() || null;
    const readyList = Array.isArray(payload?.readySlides) && payload.readySlides.length
      ? payload.readySlides.slice(0, 3)
      : (payload && !payload.cleared && payload.sourceBlob ? [payload] : []);

    if (coverSyncMode === "visualCard" && readyList.length > 0 && coverMode !== "custom" && coverMode !== "scene") {
      const nextEntries = [];
      for (let idx = 0; idx < readyList.length; idx++) {
        const sl = readyList[idx];
        const decoded = await _decodeSingleSlideBitmap(sl.sourceBlob);
        if (seq !== slideBakeSeq) {
          _closeBitmapSafely(decoded.bmp, decoded.url);
          return cachedSlideEntries;
        }
        try {
          const canvas = document.createElement("canvas");
          canvas.width = W;
          canvas.height = H;
          let meta = { isDarkScene: true, overlayMode: sl.overlayMode || "calligraphy", waveformBox: null };
          if (sl.overlayMode === "asIs" && decoded.bmp && !(window.MehfilInstaCard?.renderVisualToCanvas)) {
            _drawAmbientSoftBleedAsIs(canvas.getContext("2d"), decoded.bmp, W, H);
            meta.overlayMode = "asIs";
          } else if (window.MehfilInstaCard && typeof window.MehfilInstaCard.renderVisualToCanvas === "function") {
            meta = await window.MehfilInstaCard.renderVisualToCanvas(canvas, sl, {
              width: W,
              height: H,
              bitmap: decoded.bmp,
              stampSignature,
              reelSafeMargins: true,
              reserveBottomForWaveform: true,
              showFooter: sl.showFooter,
            });
          }
          nextEntries.push({
            canvas,
            isDarkScene: Boolean(meta?.isDarkScene ?? true),
            overlayMode: meta?.overlayMode === "asIs" ? "asIs" : "calligraphy",
            waveformBox: meta?.waveformBox || null,
            poemText: String(sl.poemText || ""),
            charWeight: meta?.overlayMode === "asIs" ? 0 : String(sl.poemText || "").trim().length,
            slideIndex: sl.slideIndex ?? idx,
            scene_index: sl.scene_index ?? (idx + 1),
          });
        } finally {
          _closeBitmapSafely(decoded.bmp, decoded.url);
        }
      }
      _releaseExcessSlideEntries(0);
      cachedSlideEntries = nextEntries;
      cachedFrame0Canvas = nextEntries[0]?.canvas || null;
      return cachedSlideEntries;
    }

    // Fallback: Bg Art + Cover Text OR Unlinked / Manual Default
    const f0Canvas = document.createElement("canvas");
    const renderMeta = await _renderCoverToCanvas(f0Canvas, activeRatio, {
      stampSignature,
      forceFallback: Boolean(opts?.forceFallback),
    });
    if (seq !== slideBakeSeq) return cachedSlideEntries;
    _releaseExcessSlideEntries(0);
    const activePoem = getActivePoemText();
    cachedSlideEntries = [
      {
        canvas: f0Canvas,
        isDarkScene: Boolean(renderMeta?.isDarkScene ?? true),
        overlayMode: "calligraphy",
        waveformBox: renderMeta?.waveformBox || _computeBgArtWaveformBox(W, H),
        poemText: activePoem,
        charWeight: activePoem.length,
        slideIndex: 0,
        scene_index: 1,
      },
    ];
    cachedFrame0Canvas = f0Canvas;
    return cachedSlideEntries;
  }

  function computeSlideTimeline(entries, totalDurationSec) {
    const list = Array.isArray(entries) && entries.length ? entries : [{}];
    const totalDur = Math.max(0.5, Number(totalDurationSec) || 0.5);
    const n = list.length;
    if (n === 1) {
      return {
        intervals: [{ index: 0, startSec: 0, endSec: Number(totalDur.toFixed(4)) }],
        crossfadeSec: 0,
      };
    }
    const rawWeights = list.map((e) =>
      String(e?.overlayMode || "").toLowerCase() === "asis"
        ? 0
        : Math.max(0, Number(e?.charWeight ?? String(e?.poemText || "").trim().length) || 0)
    );
    const sumW = rawWeights.reduce((a, b) => a + b, 0);
    const baseShares = sumW > 0 ? rawWeights.map((w) => w / sumW) : list.map(() => 1 / n);
    const minShare = Math.min(0.22, 1 / n);
    const clamped = baseShares.map((s) => Math.max(minShare, s));
    const clampedSum = clamped.reduce((a, b) => a + b, 0) || 1;
    const normShares = clamped.map((c) => c / clampedSum);

    const intervals = [];
    let cursor = 0;
    for (let i = 0; i < n; i++) {
      const endSec = i === n - 1 ? totalDur : Math.min(totalDur, cursor + totalDur * normShares[i]);
      intervals.push({
        index: i,
        startSec: Number(cursor.toFixed(4)),
        endSec: Number(endSec.toFixed(4)),
      });
      cursor = endSec;
    }
    const minDur = intervals.reduce((acc, iv) => Math.min(acc, Math.max(0.05, iv.endSec - iv.startSec)), totalDur);
    const crossfadeSec = Number(Math.min(0.38, minDur * 0.35).toFixed(3));
    return { intervals, crossfadeSec };
  }

  function _drawAdaptiveWaveformBar(ctx, box, isDarkScene, elapsedSec, audioEnergy = 0.5) {
    if (!ctx || !box || !box.width || !box.height) return;
    const barCount = 36;
    const stepX = box.width / barCount;
    const barW = Math.max(3, Math.round(stepX * 0.52));
    const midY = box.y + box.height / 2;
    const energy = Math.max(0.15, Math.min(1.0, Number(audioEnergy) || 0.5));
    ctx.save();
    ctx.globalAlpha = 0.78;
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = isDarkScene ? "#F0D39A" : "#8A5E2B";
    for (let i = 0; i < barCount; i++) {
      const env = Math.sin(((i + 0.5) / barCount) * Math.PI);
      const wave = 0.35 + 0.65 * Math.abs(Math.sin(elapsedSec * 5.2 + i * 0.55));
      const bh = Math.max(4, Math.round(box.height * 0.84 * env * wave * energy));
      const bx = Math.round(box.x + i * stepX + (stepX - barW) / 2);
      const by = Math.round(midY - bh / 2);
      ctx.fillRect(bx, by, barW, bh);
    }
    ctx.restore();
  }

  function drawSyncedReelFrame(ctx, elapsedSec, audioEnergy = 0.5, totalDurationSec = null) {
    if (!ctx || !cachedSlideEntries.length) return false;
    const W = ctx.canvas?.width || cachedSlideEntries[0].canvas.width;
    const H = ctx.canvas?.height || cachedSlideEntries[0].canvas.height;
    const totalDur = Number(totalDurationSec) || Number(window.__mehfilCurrentAudioDurSec) || Math.max(4.5, cachedSlideEntries.length * 2.5);
    const { intervals, crossfadeSec } = computeSlideTimeline(cachedSlideEntries, totalDur);
    const t = Math.max(0, Math.min(totalDur, Number(elapsedSec) || 0));

    let activeIdx = intervals.length - 1;
    for (let i = 0; i < intervals.length; i++) {
      if (t <= intervals[i].endSec || i === intervals.length - 1) {
        activeIdx = i;
        break;
      }
    }
    const activeIv = intervals[activeIdx];
    const activeEntry = cachedSlideEntries[activeIdx];
    if (!activeEntry?.canvas) return false;

    ctx.save();
    ctx.globalAlpha = 1.0;
    ctx.globalCompositeOperation = "source-over";
    ctx.drawImage(activeEntry.canvas, 0, 0, W, H);

    if (crossfadeSec > 0 && activeIdx < cachedSlideEntries.length - 1) {
      const fadeStart = activeIv.endSec - crossfadeSec;
      if (t >= fadeStart && cachedSlideEntries[activeIdx + 1]?.canvas) {
        const p = Math.max(0, Math.min(1, (t - fadeStart) / crossfadeSec));
        const eased = 0.5 - 0.5 * Math.cos(Math.PI * p);
        ctx.globalAlpha = eased;
        ctx.drawImage(cachedSlideEntries[activeIdx + 1].canvas, 0, 0, W, H);
        ctx.globalAlpha = 1.0;
      }
    }
    ctx.restore();

    if (activeEntry.overlayMode !== "asIs" && activeEntry.waveformBox) {
      _drawAdaptiveWaveformBar(ctx, activeEntry.waveformBox, activeEntry.isDarkScene, t, audioEnergy);
    }
    return true;
  }

  function getSlideEntriesForExport(quality = 0.90) {
    return cachedSlideEntries
      .filter((e) => e?.canvas && e.canvas.width > 0 && e.canvas.height > 0)
      .map((e) => ({
        image_b64: e.canvas.toDataURL("image/jpeg", quality),
        char_weight: e.overlayMode === "asIs" ? 0 : Math.max(0, Number(e.charWeight) || 0),
        overlay_mode: e.overlayMode === "asIs" ? "asIs" : "calligraphy",
        is_dark_scene: Boolean(e.isDarkScene),
        waveform_box: e.waveformBox || null,
      }));
  }

  async function _renderCoverToCanvas(canvas, ratioOverride = null, opts = {}) {
    const stampSignature = opts?.stampSignature !== false;
    const forceFallback = Boolean(opts?.forceFallback);
    const activeRatio = RATIO_DIMENSIONS[ratioOverride] ? ratioOverride : getSelectedAspectRatio();
    const [W, H] = RATIO_DIMENSIONS[activeRatio] || [1080, 1920];
    const isLandscape = W > H;
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext("2d");
    if (!ctx) return { width: W, height: H, isDarkScene: true };

    try {
      await _coverDecodePromise;
    } catch {}

    const rawHeadlineSample = ($("pubCoverHeadline")?.value || "").trim() || getActivePoemText() || "ख़ामोशी";
    await _preloadFontsForCover(
      `${rawHeadlineSample} ${syncedCoverPayload?.poemText || ""} ${syncedCoverPayload?.signOff || ""}`
    );

    // Always paint an opaque base layer so Frame 0 never leaks alpha < 255
    ctx.save();
    ctx.globalAlpha = 1.0;
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = "#121622";
    ctx.fillRect(0, 0, W, H);
    ctx.restore();

    const hasSyncedArt = Boolean(syncedCoverPayload && !syncedCoverPayload.cleared && syncedCoverPayload.sourceBlob);
    const canUseSynced = !forceFallback && hasSyncedArt && coverSyncMode !== "unlinked" && coverMode !== "custom" && coverMode !== "scene";

    if (canUseSynced) {
      let bmp = syncedCoverBitmap;
      if (!bmp || syncedCoverBlobRef !== syncedCoverPayload.sourceBlob) {
        bmp = await _decodePayloadBitmap(syncedCoverPayload);
      }
      if (bmp) {
        if (coverSyncMode === "visualCard") {
          if (syncedCoverPayload.overlayMode === "asIs") {
            _drawAmbientSoftBleedAsIs(ctx, bmp, W, H);
            return { width: W, height: H, syncedMode: "visualCard-asIs", isDarkScene: true, waveformBox: null };
          }
          if (window.MehfilInstaCard && typeof window.MehfilInstaCard.renderVisualToCanvas === "function") {
            const meta = await window.MehfilInstaCard.renderVisualToCanvas(canvas, syncedCoverPayload, {
              width: W,
              height: H,
              bitmap: bmp,
              stampSignature,
              reelSafeMargins: true,
              reserveBottomForWaveform: Boolean(opts?.reserveBottomForWaveform),
              showFooter: syncedCoverPayload.showFooter,
            });
            return {
              width: W,
              height: H,
              syncedMode: "visualCard-calligraphy",
              isDarkScene: Boolean(meta?.isDarkScene ?? true),
              waveformBox: meta?.waveformBox || null,
            };
          }
        } else if (coverSyncMode === "bgArt") {
          const activeTheme = (window.postTheme && ["parchment", "midnight", "mehfil", "custom"].includes(window.postTheme))
            ? window.postTheme
            : "parchment";
          const lum = _sampleRawImageDarkness(bmp, W, H);
          const hasDarkBg = (activeTheme === "midnight" || activeTheme === "mehfil")
            ? true
            : !lum.isGenuinelyBrightPaper;

          const iw = bmp.naturalWidth || bmp.width;
          const ih = bmp.naturalHeight || bmp.height;
          if (iw && ih) {
            const sc = Math.max(W / iw, H / ih);
            const dw = iw * sc;
            const dh = ih * sc;
            ctx.save();
            ctx.imageSmoothingEnabled = true;
            ctx.imageSmoothingQuality = "high";
            ctx.drawImage(bmp, (W - dw) / 2, (H - dh) / 2, dw, dh);
            ctx.restore();
          }

          const fx = W > H ? 105 : 72;
          const fy = W > H ? 75 : Math.round(H * 0.125);
          const fh = W > H ? (H - 150) : Math.round(H * 0.62);
          const fw = W > H ? (W - 210) : (W - 184);
          ctx.save();
          ctx.strokeStyle = hasDarkBg ? "rgba(240, 211, 154, 0.50)" : "rgba(138, 94, 43, 0.55)";
          ctx.lineWidth = 3;
          ctx.strokeRect(fx, fy, fw, fh);
          ctx.strokeStyle = hasDarkBg ? "rgba(255, 249, 238, 0.22)" : "rgba(138, 94, 43, 0.28)";
          ctx.lineWidth = 1.5;
          ctx.strokeRect(fx + 14, fy + 14, fw - 28, fh - 28);
          ctx.restore();

          _drawCoverTypographyOverlay(ctx, W, H, isLandscape, activeRatio, hasDarkBg, stampSignature, { singleScrim: true });
          return {
            width: W,
            height: H,
            syncedMode: "bgArt",
            isDarkScene: hasDarkBg,
            waveformBox: _computeBgArtWaveformBox(W, H),
          };
        }
      }
    }

    // Mode 2: Custom Cover upload (center-cropped sRGB)
    if (!forceFallback && coverMode === "custom" && customCoverDataUrl) {
      const img = new Image();
      img.src = customCoverDataUrl;
      await img.decode();
      ctx.fillStyle = "#FAF1DF";
      ctx.fillRect(0, 0, W, H);
      const scale = Math.max(W / img.width, H / img.height);
      const dw = img.width * scale;
      const dh = img.height * scale;
      ctx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);
      return { width: W, height: H, syncedMode: "manualCustom", isDarkScene: true, waveformBox: _computeBgArtWaveformBox(W, H) };
    }

    // Mode 3: Scene Frame (Intro Story Card if active, else main Shayari card)
    if (!forceFallback && coverMode === "scene") {
      if (typeof window.getIntroStoryState === "function") {
        const intro = window.getIntroStoryState();
        if (intro?.enabled && intro?.text && typeof window.renderIntroStoryCard1080x1920 === "function") {
          const dataUrl = await window.renderIntroStoryCard1080x1920({ quality: 0.88, aspectRatio: activeRatio });
          const scImg = new Image();
          scImg.src = dataUrl;
          await scImg.decode();
          ctx.drawImage(scImg, 0, 0, W, H);
          return { width: W, height: H, syncedMode: "sceneIntro", isDarkScene: false, waveformBox: _computeBgArtWaveformBox(W, H) };
        }
      }
      const brightUrl = await renderBrightCardFrame916(activeRatio, opts);
      const brImg = new Image();
      brImg.src = brightUrl;
      await brImg.decode();
      ctx.drawImage(brImg, 0, 0, W, H);
      return { width: W, height: H, syncedMode: "sceneCard", isDarkScene: false, waveformBox: _computeBgArtWaveformBox(W, H) };
    }

    // Default / Fallback: Built-in non-black literary backdrop + bold typography
    const hasDarkBg = await _drawBaseThemeBackdrop(ctx, W, H, forceFallback ? "" : _getLockedUploadedBgUrl());
    _drawCoverTypographyOverlay(ctx, W, H, isLandscape, activeRatio, hasDarkBg, stampSignature, { singleScrim: false });
    return { width: W, height: H, syncedMode: forceFallback ? "fallbackDefault" : "autoDefault", isDarkScene: hasDarkBg, waveformBox: _computeBgArtWaveformBox(W, H) };
  }

  function _drawCoverTypographyOverlay(ctx, W, H, isLandscape, activeRatio, hasDarkBg, stampSignature, opts = {}) {
    const safeLeft = isLandscape ? 120 : 65;
    const safeRight = isLandscape ? (W - 120) : (W - 120);
    const safeCenterX = Math.round((safeLeft + safeRight) / 2);
    const maxSafeW = safeRight - safeLeft - 56;
    const safeTop = isLandscape ? 95 : Math.round(H * 0.155);
    const safeBot = isLandscape ? (H - 95) : Math.round(H * 0.65);
    const inkColor = hasDarkBg ? "#FFF9EE" : "#20140B";
    const accentColor = hasDarkBg ? "#F3D598" : "#8A5E2B";

    ctx.save();
    // Single localized radial scrim directly behind typography (never doubly-stacked)
    const scrimGrad = ctx.createRadialGradient(
      safeCenterX,
      (safeTop + safeBot) / 2,
      Math.round(Math.min(W, H) * 0.08),
      safeCenterX,
      (safeTop + safeBot) / 2,
      Math.round(Math.max(W, H) * 0.44)
    );
    if (hasDarkBg) {
      scrimGrad.addColorStop(0, opts.singleScrim ? "rgba(8, 11, 18, 0.72)" : "rgba(10, 6, 4, 0.66)");
      scrimGrad.addColorStop(1, opts.singleScrim ? "rgba(8, 11, 18, 0.22)" : "rgba(10, 6, 4, 0.14)");
    } else {
      scrimGrad.addColorStop(0, opts.singleScrim ? "rgba(255, 251, 242, 0.68)" : "rgba(255, 251, 242, 0.82)");
      scrimGrad.addColorStop(1, opts.singleScrim ? "rgba(250, 241, 223, 0.08)" : "rgba(250, 241, 223, 0.12)");
    }
    ctx.fillStyle = scrimGrad;
    ctx.fillRect(safeLeft, safeTop, safeRight - safeLeft, safeBot - safeTop);

    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = accentColor;
    ctx.font = '800 30px "JetBrains Mono", Georgia, serif';
    ctx.fillText("महफ़िल  •  SHAYARI", safeCenterX, safeTop + 56, maxSafeW);

    ctx.strokeStyle = hasDarkBg ? "rgba(240, 211, 154, 0.65)" : "rgba(138, 94, 43, 0.55)";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(safeCenterX - 150, safeTop + 94);
    ctx.lineTo(safeCenterX + 150, safeTop + 94);
    ctx.stroke();

    const rawHeadline = ($("pubCoverHeadline")?.value || "").trim()
      || (getActivePoemText().split(/\r?\n/).find((l) => l.trim()) || "ख़ामोशी का सच").trim().split(/\s+/).slice(0, 4).join(" ");
    const rawSubtitle = ($("pubCoverSubtitle")?.value || "").trim();
    const isUrduHead = /[\u0600-\u06FF]/.test(rawHeadline);
    ctx.direction = isUrduHead ? "rtl" : "ltr";
    const headSize = isLandscape
      ? (rawHeadline.length > 26 ? 68 : 82)
      : (activeRatio === "1:1" ? (rawHeadline.length > 26 ? 66 : 80) : (rawHeadline.length > 26 ? 78 : 94));
    ctx.font = `900 ${headSize}px "Noto Serif Devanagari", "Playfair Display", "Inter", "Noto Nastaliq Urdu", Georgia, serif`;
    const headLines = _wrapTextBlock(ctx, rawHeadline, maxSafeW, 4);
    const lineH = Math.round(headSize * 1.38);
    const totalH = headLines.length * lineH + (rawSubtitle ? 44 : 0);
    let yCursor = Math.max(safeTop + 145, Math.min(safeBot - totalH - 40, (safeTop + safeBot) / 2 - totalH / 2 + lineH / 2));

    ctx.lineJoin = "round";
    ctx.miterLimit = 2;
    ctx.lineWidth = Math.max(4, Math.round(headSize * 0.055));
    ctx.strokeStyle = hasDarkBg ? "rgba(12, 7, 4, 0.90)" : "rgba(255, 252, 245, 0.92)";
    ctx.shadowColor = hasDarkBg ? "rgba(0, 0, 0, 0.72)" : "rgba(43, 27, 17, 0.28)";
    ctx.shadowBlur = hasDarkBg ? 18 : 10;
    ctx.shadowOffsetY = 4;
    ctx.fillStyle = inkColor;

    for (const line of headLines) {
      if (yCursor <= safeBot - 68) {
        ctx.strokeText(line, safeCenterX, yCursor, maxSafeW);
        ctx.fillText(line, safeCenterX, yCursor, maxSafeW);
        ctx.fillText(line, safeCenterX + 0.7, yCursor, maxSafeW);
      }
      yCursor += lineH;
    }

    if (rawSubtitle && yCursor <= safeBot - 48) {
      ctx.direction = /[\u0600-\u06FF]/.test(rawSubtitle) ? "rtl" : "ltr";
      ctx.font = '600 28px "Noto Serif Devanagari", Georgia, serif';
      ctx.shadowBlur = hasDarkBg ? 10 : 4;
      ctx.fillStyle = hasDarkBg ? "#F3D598" : "#6D260C";
      ctx.fillText(rawSubtitle, safeCenterX, yCursor + 8, maxSafeW);
    }

    const showWm = ($("pubCoverWatermarkToggle")?.checked ?? true) && stampSignature;
    const penName = getPenName();
    if (showWm && penName) {
      _drawPublishZeroTofuSignOff(ctx, penName, safeCenterX, safeBot - 24, hasDarkBg, maxSafeW);
    }
    ctx.restore();
  }

  async function renderCoverCard1080x1920(ratioOverride = null, opts = {}) {
    const canvas = document.createElement("canvas");
    await _renderCoverToCanvas(canvas, ratioOverride, opts);
    return canvas.toDataURL("image/jpeg", 0.88);
  }

  function _verifyFrameZeroPixels(srcCanvas) {
    try {
      const checkCanvas = document.createElement("canvas");
      checkCanvas.width = 32;
      checkCanvas.height = 32;
      const cctx = checkCanvas.getContext("2d", { willReadFrequently: true });
      if (!cctx) return { ok: true, minAlpha: 255, maxChannel: 255 };
      cctx.drawImage(srcCanvas, 0, 0, 32, 32);
      const data = cctx.getImageData(0, 0, 32, 32).data;
      let minAlpha = 255;
      let maxChannel = 0;
      for (let i = 0; i < data.length; i += 4) {
        if (data[i + 3] < minAlpha) minAlpha = data[i + 3];
        const mx = Math.max(data[i], data[i + 1], data[i + 2]);
        if (mx > maxChannel) maxChannel = mx;
      }
      return { ok: minAlpha === 255 && maxChannel > 2, minAlpha, maxChannel };
    } catch {
      return { ok: true, minAlpha: 255, maxChannel: 255 };
    }
  }

  async function ensureFrameZeroReady(exportCanvasOrCtx = null, opts = {}) {
    const activeRatio = RATIO_DIMENSIONS[opts?.ratio] ? opts.ratio : getSelectedAspectRatio();
    await bakeAllSyncedSlides(activeRatio, { stampSignature: opts?.stampSignature !== false });
    let offscreen = cachedFrame0Canvas || document.createElement("canvas");
    let sanity = _verifyFrameZeroPixels(offscreen);
    let usedFallback = false;
    if (!sanity.ok || offscreen.width === 0) {
      usedFallback = true;
      await bakeAllSyncedSlides(activeRatio, {
        stampSignature: opts?.stampSignature !== false,
        forceFallback: true,
      });
      offscreen = cachedFrame0Canvas || offscreen;
      sanity = _verifyFrameZeroPixels(offscreen);
    }

    const paintIntoTarget = (target) => {
      if (!target) return;
      let targetCtx = null;
      let targetW = offscreen.width;
      let targetH = offscreen.height;
      if (typeof target.getContext === "function") {
        if (opts?.preserveTargetSize !== true && (target.width !== offscreen.width || target.height !== offscreen.height)) {
          target.width = offscreen.width;
          target.height = offscreen.height;
        }
        targetW = target.width || offscreen.width;
        targetH = target.height || offscreen.height;
        targetCtx = target.getContext("2d");
      } else if (target.canvas && typeof target.drawImage === "function") {
        targetCtx = target;
        targetW = target.canvas.width || offscreen.width;
        targetH = target.canvas.height || offscreen.height;
      }
      if (targetCtx) {
        targetCtx.save();
        targetCtx.globalAlpha = 1.0;
        targetCtx.globalCompositeOperation = "source-over";
        targetCtx.fillStyle = "#121622";
        targetCtx.fillRect(0, 0, targetW, targetH);
        targetCtx.drawImage(offscreen, 0, 0, targetW, targetH);
        targetCtx.restore();
      }
    };

    if (exportCanvasOrCtx) {
      paintIntoTarget(exportCanvasOrCtx);
      if (opts?.holdFrames !== false && typeof window.requestAnimationFrame === "function") {
        await new Promise((resolve) => {
          window.requestAnimationFrame(() => {
            paintIntoTarget(exportCanvasOrCtx);
            window.requestAnimationFrame(() => {
              paintIntoTarget(exportCanvasOrCtx);
              resolve();
            });
          });
        });
      }
    }

    const dataUrl = offscreen.toDataURL("image/jpeg", 0.90);
    return {
      canvas: offscreen,
      dataUrl,
      width: offscreen.width,
      height: offscreen.height,
      alphaOk: sanity.minAlpha === 255,
      minAlpha: sanity.minAlpha,
      maxChannel: sanity.maxChannel,
      usedFallback,
      slideCount: cachedSlideEntries.length,
      entries: cachedSlideEntries,
    };
  }

  async function renderCoverAndGridPreviews() {
    const seq = ++coverRenderSeq;
    const activeRatio = getSelectedAspectRatio();
    syncAspectRatioButtons(activeRatio);
    _syncCoverBridgeUi();
    const previewCanvas = $("pubSafePreviewCanvas");
    const gridCanvas = $("pubGridThumbCanvas");
    const reelFrameCanvas = $("pubReelFrame0Canvas");
    const offscreen = document.createElement("canvas");
    await _renderCoverToCanvas(offscreen, activeRatio, {});
    if (seq !== coverRenderSeq) return "";

    if (previewCanvas) {
      const pCtx = previewCanvas.getContext("2d");
      if (pCtx) {
        pCtx.clearRect(0, 0, previewCanvas.width, previewCanvas.height);
        pCtx.drawImage(offscreen, 0, 0, previewCanvas.width, previewCanvas.height);
      }
    }
    if (reelFrameCanvas) {
      const rCtx = reelFrameCanvas.getContext("2d");
      if (rCtx) {
        rCtx.clearRect(0, 0, reelFrameCanvas.width, reelFrameCanvas.height);
        rCtx.drawImage(offscreen, 0, 0, reelFrameCanvas.width, reelFrameCanvas.height);
      }
    }
    if (gridCanvas) {
      const gCtx = gridCanvas.getContext("2d");
      if (gCtx) {
        gCtx.clearRect(0, 0, gridCanvas.width, gridCanvas.height);
        const iw = offscreen.width || 1080;
        const ih = offscreen.height || 1920;
        const cropW = Math.min(iw, Math.round(ih * 0.75));
        const cropH = Math.min(ih, Math.round(cropW / 0.75));
        gCtx.drawImage(offscreen, (iw - cropW) / 2, (ih - cropH) / 2, cropW, cropH, 0, 0, gridCanvas.width, gridCanvas.height);
      }
    }
    const coverDataUrl = offscreen.toDataURL("image/jpeg", 0.88);
    const reelVid = $("pubReelVideo");
    if (reelVid && reelVid.getAttribute("src")) {
      reelVid.setAttribute("poster", coverDataUrl);
    }
    syncPostCoverPreviewPane();
    syncReelStaleState();
    syncAudioReadinessUi();
    return coverDataUrl;
  }

  function applyVisualCoverSyncPayload(payload, { forceResync = false } = {}) {
    if (!payload || typeof payload !== "object") return Promise.resolve();
    const nextTs = Number(payload.updatedAt || Date.now());
    _latestSyncUpdatedAt = Math.max(_latestSyncUpdatedAt, nextTs);
    window.__mehfilCoverRevision = (window.__mehfilCoverRevision || 0) + 1;

    if (payload.cleared || !payload.sourceBlob) {
      syncedCoverPayload = null;
      _releaseExcessSlideEntries(0);
      invalidateReelCache({ showStaleNotice: true });
      const clearTask = _decodePayloadBitmap(null);
      _coverDecodePromise = clearTask;
      return clearTask.then(() => renderCoverAndGridPreviews());
    }

    syncedCoverPayload = payload;
    if (forceResync) {
      _saveCoverSyncModePref("visualCard");
    }
    invalidateReelCache({ showStaleNotice: true });
    _syncCoverBridgeUi();
    const decodeTask = _decodePayloadBitmap(payload);
    _coverDecodePromise = decodeTask;
    return decodeTask.then(() => {
      if (coverSyncMode !== "unlinked" || forceResync) {
        return renderCoverAndGridPreviews();
      }
      return "";
    });
  }

  function bindZeroBlackVideo(videoEl, overlayImgEl, videoUrl, coverPosterUrl) {
    if (!videoEl) return;
    if (coverPosterUrl) {
      videoEl.setAttribute("poster", coverPosterUrl);
    } else {
      videoEl.removeAttribute("poster");
    }
    if (overlayImgEl) {
      if (coverPosterUrl && videoUrl) {
        overlayImgEl.src = coverPosterUrl;
        overlayImgEl.hidden = false;
        overlayImgEl.classList.remove("hidden");
      } else {
        overlayImgEl.removeAttribute("src");
        overlayImgEl.hidden = true;
        overlayImgEl.classList.add("hidden");
      }
    }
    videoEl.setAttribute("playsinline", "");
    videoEl.setAttribute("preload", "metadata");
    if (!videoEl.dataset.zeroBlackBound) {
      videoEl.dataset.zeroBlackBound = "true";
      const showOverlay = () => {
        if (overlayImgEl && overlayImgEl.getAttribute("src") && videoEl.getAttribute("src")) {
          overlayImgEl.classList.remove("is-hidden");
        }
      };
      const hideOverlay = () => {
        if (videoEl.getAttribute("src")) overlayImgEl?.classList.add("is-hidden");
      };
      videoEl.addEventListener("playing", hideOverlay);
      videoEl.addEventListener("pause", showOverlay);
      videoEl.addEventListener("ended", showOverlay);
      videoEl.addEventListener("error", showOverlay);
      videoEl.addEventListener("emptied", showOverlay);
    }
    if (videoUrl) {
      videoEl.src = videoUrl;
      videoEl.hidden = false;
      videoEl.classList.remove("hidden");
      overlayImgEl?.classList.remove("is-hidden");
    } else {
      try { videoEl.pause(); } catch {}
      videoEl.removeAttribute("src");
      videoEl.hidden = true;
      videoEl.classList.add("hidden");
      overlayImgEl?.classList.add("is-hidden");
    }
  }

  window.MehfilCoverStudio = {
    renderCoverCard1080x1920,
    renderCoverAndGridPreviews,
    bindZeroBlackVideo,
    ensureFrameZeroReady,
    getSyncedBgBitmap: () => syncedCoverBitmap,
    setAutoHeadlineFromStory: (headline) => {
      const headEl = $("pubCoverHeadline");
      if (headEl && headline && !coverHeadlineManual) {
        headEl.value = String(headline).trim().slice(0, 44);
        renderCoverAndGridPreviews();
      }
    },
    setRenderedReelPreview: (videoUrl, coverUrl, ratioUsed = "") => {
      const frame0Canvas = $("pubReelFrame0Canvas");
      const vid = $("pubReelVideo");
      const ov = $("pubReelPosterOverlay");
      const hint = $("pubReelHintNote");
      hasRenderedReelVideo = Boolean(videoUrl);
      window.__mehfilLastRenderedReelValid = hasRenderedReelVideo;
      lastRenderedReelCoverSig = hasRenderedReelVideo ? getCurrentCoverSignature() : "";
      lastRenderedReelAssets = hasRenderedReelVideo
        ? {
            sig: lastRenderedReelCoverSig,
            ratio: String(ratioUsed || getSelectedAspectRatio() || "9:16"),
            videoUrl: String(videoUrl || ""),
            coverUrl: String(coverUrl || ""),
          }
        : { sig: "", ratio: "", videoUrl: "", coverUrl: "" };
      if (frame0Canvas) {
        frame0Canvas.hidden = hasRenderedReelVideo;
        frame0Canvas.classList.toggle("hidden", hasRenderedReelVideo);
      }
      const renderBtn = $("pubRenderReelBtn");
      if (renderBtn && !renderBtn.disabled) {
        renderBtn.textContent = hasRenderedReelVideo ? "🎬 Download Updated Reel (.MP4)" : "🎬 Render / Update Reel (.MP4)";
      }
      if (hint) {
        hint.textContent = hasRenderedReelVideo
          ? "Zero-Black Frame 0 synced · Click Play to preview or click Render again to download .MP4"
          : "Live synced Cover Frame 0 preview. Render MP4 when your recitation audio is ready.";
      }
      bindZeroBlackVideo(vid, ov, videoUrl, coverUrl);
      syncReelStaleState();
    },
  };

  window.MehfilCoverSync = {
    ensureFrameZeroReady,
    bakeAllSyncedSlides,
    computeSlideTimeline,
    drawSyncedReelFrame,
    getSlideEntriesForExport,
    getCachedFrame0Canvas: () => cachedFrame0Canvas,
    getCachedSlideEntries: () => cachedSlideEntries,
    setSyncMode: (mode) => {
      const prevMode = coverMode;
      _saveCoverSyncModePref(mode);
      invalidateReelCache({ showStaleNotice: true });
      if (mode !== "unlinked" && prevMode !== "auto") {
        const autoBtn = $("pubCoverModeAuto");
        autoBtn?.click();
      } else {
        _syncCoverBridgeUi();
        void renderCoverAndGridPreviews();
      }
    },
    resyncFromVisualPost: () => {
      const latest = window.MehfilInstaCard?.getCoverSyncPayload?.();
      if (coverMode !== "auto") {
        $("pubCoverModeAuto")?.click();
      }
      _saveCoverSyncModePref("visualCard");
      invalidateReelCache({ showStaleNotice: true });
      if (latest) {
        return applyVisualCoverSyncPayload(latest, { forceResync: true });
      }
      return renderCoverAndGridPreviews();
    },
    getSyncState: () => ({
      coverSyncMode,
      coverMode,
      hasSyncedPayload: Boolean(syncedCoverPayload && !syncedCoverPayload.cleared && syncedCoverPayload.sourceBlob),
      readySlideCount: Array.isArray(syncedCoverPayload?.readySlides) ? syncedCoverPayload.readySlides.length : (syncedCoverPayload?.sourceBlob ? 1 : 0),
      sourceType: syncedCoverPayload?.sourceType || null,
      sourceLabel: syncedCoverPayload?.sourceLabel || "",
      overlayMode: syncedCoverPayload?.overlayMode || null,
      coverSlideIndex: syncedCoverPayload?.coverSlideIndex ?? 0,
      hasBitmap: Boolean(syncedCoverBitmap),
    }),
  };

  async function renderBrightCardFrame916(ratioOverride = null, opts = {}) {
    const stampSignature = opts?.stampSignature !== false;
    const activeRatio = RATIO_DIMENSIONS[ratioOverride] ? ratioOverride : getSelectedAspectRatio();
    const [W, H] = RATIO_DIMENSIONS[activeRatio] || [1080, 1920];
    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext("2d");

    if (document.fonts && document.fonts.ready) {
      try { await document.fonts.ready; } catch {}
    }

    // Lock active uploaded background image (or selected dark/parchment theme) across ALL cards
    const hasDarkBg = await _drawBaseThemeBackdrop(ctx, W, H, _getLockedUploadedBgUrl());

    // Optional 0-3s On-Screen OCR Hook pill inside top safe zone
    const hookText = ($("pubHookInput")?.value || "").trim();
    const isLandscape = W > H;
    if (hookText) {
      ctx.font = `600 28px Georgia, serif`;
      const hookMaxW = W * 0.72;
      const hookDisplay = hookText.length > 68 ? `${hookText.slice(0, 65)}…` : hookText;
      const tw = Math.min(hookMaxW, ctx.measureText(hookDisplay).width);
      const pillW = tw + 56;
      const pillH = 62;
      const px = (W - pillW) / 2;
      const py = isLandscape ? 92 : Math.round(H * 0.165);
      ctx.fillStyle = hasDarkBg ? "rgba(250, 241, 223, 0.18)" : "rgba(140, 53, 21, 0.11)";
      ctx.strokeStyle = hasDarkBg ? "rgba(250, 241, 223, 0.45)" : "rgba(174, 114, 40, 0.55)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      if (typeof ctx.roundRect === "function") ctx.roundRect(px, py, pillW, pillH, 31);
      else ctx.rect(px, py, pillW, pillH);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = hasDarkBg ? "#FFFDF8" : "#6D260C";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(hookDisplay, W / 2, py + pillH / 2, hookMaxW);
    }

    // Poem text centered inside safe margins across all ratios
    const poem = getActivePoemText() || "ख़ामोशी में भी इक ग़ज़ल छुपी होती है,\nमगर दर्द-ए-दिल से शब-ए-ग़म सजी होती है।";
    const lines = poem.split(/\r?\n/).filter((l) => l.trim().length > 0);
    const maxW = W * 0.76;
    const fontSize = isLandscape
      ? (lines.length > 5 ? 36 : 44)
      : (lines.length > 6 ? 44 : (lines.length > 4 ? 52 : 60));
    const lineHeight = Math.round(fontSize * 1.62);

    ctx.fillStyle = hasDarkBg ? "#FFFDF8" : "#2B1B11";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = `600 ${fontSize}px "Noto Serif Devanagari", "Noto Nastaliq Urdu", Georgia, serif`;

    const wrapped = [];
    for (const rawLine of lines) {
      const words = rawLine.trim().split(/\s+/);
      let cur = "";
      for (const word of words) {
        const test = cur ? `${cur} ${word}` : word;
        if (ctx.measureText(test).width > maxW && cur) {
          wrapped.push(cur);
          cur = word;
        } else {
          cur = test;
        }
      }
      if (cur) wrapped.push(cur);
    }

    const totalH = wrapped.length * lineHeight;
    let y = (H / 2) - (totalH / 2) + (lineHeight / 2) - 30;
    for (const line of wrapped) {
      ctx.fillText(line, W / 2, y, maxW);
      y += lineHeight;
    }

    const penSig = getPenName();
    const showSig = ($("pubCoverWatermarkToggle")?.checked ?? true) && stampSignature && penSig;
    if (showSig) {
      const sigYPos = isLandscape ? (H - 96) : (H - 510);
      _drawPublishZeroTofuSignOff(ctx, penSig, W / 2, sigYPos, hasDarkBg, W * 0.72);
    }

    return canvas.toDataURL("image/jpeg", 0.86);
  }

  function appendStatus(label, ok, message, url) {
    const box = $("pubStatusBox");
    if (!box) return;
    box.classList.remove("hidden");
    const row = document.createElement("div");
    row.className = `px-2.5 py-1.5 rounded-lg border ${ok ? "bg-emerald-50 border-emerald-300 text-emerald-900" : "bg-red-50 border-red-300 text-red-900"} flex items-center justify-between gap-2 flex-wrap`;
    const linkHtml = url ? ` <a href="${escapeHtml(url)}" target="_blank" rel="noopener" class="underline font-bold">Open ↗</a>` : "";
    const msgCls = ok ? "truncate" : "break-words min-w-0";
    row.innerHTML = `<span class="font-bold shrink-0">${ok ? "✅" : "⚠️"} ${escapeHtml(label)}</span><span class="${msgCls}">${escapeHtml(message)}${linkHtml}</span>`;
    box.appendChild(row);
  }

  function setProgress(msg) {
    const box = $("pubStatusBox");
    if (!box) return;
    box.classList.remove("hidden");
    box.innerHTML = `<div class="text-[#6D260C] font-semibold">⏳ ${escapeHtml(msg)}</div>`;
  }

  async function handlePublish() {
    const ig = Boolean($("pubDestIg")?.checked);
    const yt = Boolean($("pubDestYt")?.checked);
    const wa = Boolean($("pubDestWa")?.checked);
    const fb = Boolean($("pubDestFb")?.checked);
    if (!ig && !yt && !wa && !fb) return;

    const btn = $("pubSubmitBtn");
    btn.disabled = true;

    try {
      persistHandlesFromInputs();
      const poem = getActivePoemText();
      // Always guarantee Viral SEO + live trends + YT tags are prepared before rendering Frame 0 & publishing
      if (seoInFlight) {
        setProgress("Finishing automatic Viral SEO & live trend optimization…");
        await seoInFlight;
      } else if (poem && poem !== lastSeoPoem) {
        setProgress("Preparing automatic Viral SEO, Hook & live trends…");
        await generateViralSeo({ preserveManual: true, silent: true });
      }
      const topHandles = getTop3Handles();
      const caption = ($("pubCaption")?.value || "").trim();
      if (typeof window.ensureIntroStoryReadyBeforeRecite === "function" && poem) {
        await window.ensureIntroStoryReadyBeforeRecite(poem);
      }
      const audioUrl = getActiveAudioUrl();
      const audioFallbackUrl = typeof window.getActiveRecitedAudioR2Url === "function" ? window.getActiveRecitedAudioR2Url() : "";
      const needsVideo = ig || yt || fb || (wa && $("pubWaFormat")?.value !== "status_image_and_text");

      const selectedRatio = getSelectedAspectRatio();
      // Auto-match export video ratio when vertical-strict platforms (IG Reels / YT Shorts / WA Status) are chosen
      const exportRatio = (ig || (yt && selectedRatio !== "16:9") || (wa && $("pubWaFormat")?.value === "video_only"))
        ? "9:16"
        : selectedRatio;

      setProgress(`Rendering bright Cover Page & ${exportRatio} Visual Story frames on Cloudflare R2…`);
      const penNameForExport = ($("pubCoverWatermarkToggle")?.checked ?? true) ? getPenName() : "";
      const introState = typeof window.getIntroStoryState === "function" ? window.getIntroStoryState() : null;
      let introCardB64 = "";
      if (introState?.enabled && introState?.text && typeof window.renderIntroStoryCard1080x1920 === "function") {
        introCardB64 = await window.renderIntroStoryCard1080x1920({ quality: 0.86, aspectRatio: exportRatio });
      }
      const timeline = (typeof window.getActiveSynthesizeTimeline === "function" ? window.getActiveSynthesizeTimeline() : null) || null;
      const syncStateNow = window.MehfilCoverSync?.getSyncState?.();
      const useUnifiedVisualSlides = Boolean(
        !introCardB64 &&
        syncStateNow?.coverSyncMode !== "unlinked" &&
        (syncStateNow?.hasSyncedPayload || coverSyncMode === "bgArt")
      );

      let frameDataUrl = "";
      let coverImageB64 = "";
      let slideExports = [];
      let accentHex = "#8C3515";
      if (useUnifiedVisualSlides) {
        const f0Res = await ensureFrameZeroReady(null, { ratio: exportRatio, stampSignature: true, holdFrames: false });
        coverImageB64 = f0Res.dataUrl;
        slideExports = getSlideEntriesForExport(0.90);
        const approxTotal = slideExports.reduce((acc, s) => acc + (s.image_b64?.length || 0), 0);
        if (approxTotal > 3_100_000) {
          slideExports = getSlideEntriesForExport(0.84);
        }
        frameDataUrl = slideExports[0]?.image_b64 || coverImageB64;
        accentHex = slideExports[0]?.is_dark_scene ? "#F0D39A" : "#8A5E2B";
      } else {
        frameDataUrl = await renderBrightCardFrame916(exportRatio, { stampSignature: false });
        const f0Res = await ensureFrameZeroReady(null, { ratio: exportRatio, stampSignature: false, holdFrames: false });
        coverImageB64 = f0Res.dataUrl;
      }

      let videoUrl = "";
      let coverUrl = "";
      if (needsVideo) {
        if (!audioUrl) {
          throw new Error("Please recite your poem first before publishing a video Reel/Short.");
        }
        const canReuseRendered = Boolean(
          hasRenderedReelVideo &&
          window.__mehfilLastRenderedReelValid &&
          !introCardB64 &&
          lastRenderedReelAssets.sig &&
          lastRenderedReelAssets.sig === getCurrentCoverSignature() &&
          lastRenderedReelAssets.ratio === exportRatio &&
          lastRenderedReelAssets.videoUrl.startsWith("https://")
        );
        if (canReuseRendered) {
          videoUrl = lastRenderedReelAssets.videoUrl;
          coverUrl = lastRenderedReelAssets.coverUrl || "";
        } else {
          const omitDupCover = Boolean(useUnifiedVisualSlides && coverImageB64 && coverImageB64 === frameDataUrl);
          const renderRes = await fetch("/api/export/reel", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              frame_data_url: frameDataUrl,
              cover_image_b64: omitDupCover ? undefined : coverImageB64,
              intro_card_b64: introCardB64 || undefined,
              timeline: timeline || undefined,
              audio_url: audioUrl,
              audio_fallback_url: audioFallbackUrl || undefined,
              accent_color: accentHex,
              include_waveform: true,
              aspect_ratio: exportRatio,
              poet_name: useUnifiedVisualSlides ? undefined : (penNameForExport || undefined),
              slides: slideExports.length ? slideExports : undefined,
              pre_stamped: useUnifiedVisualSlides,
            }),
          });
          const renderData = await renderRes.json().catch(() => ({}));
          if (!renderRes.ok || !renderData.success) {
            const fallbackMsg = (renderRes.status === 502 || renderRes.status === 504)
              ? `Server Reel encoder timed out or ran out of memory (HTTP ${renderRes.status}). Please retry once.`
              : `Reel render failed (HTTP ${renderRes.status})`;
            throw new Error(renderData.detail || fallbackMsg);
          }
          videoUrl = renderData.r2_url || renderData.reel_url || "";
          coverUrl = renderData.cover_url || "";
          window.MehfilCoverStudio?.setRenderedReelPreview(videoUrl, coverUrl || coverImageB64, exportRatio);
        }
      }

      if (!coverUrl && (wa || !videoUrl)) {
        const cardRes = await fetch("/api/media/stage-card", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            frame_data_url: coverImageB64 || frameDataUrl,
            aspect_ratio: exportRatio,
            output_format: "JPEG",
            upload_to_r2: true,
          }),
        });
        const cardData = await cardRes.json().catch(() => ({}));
        if (cardRes.ok && cardData.url) coverUrl = cardData.url;
      }

      setProgress("Publishing to selected platforms in parallel…");
      const box = $("pubStatusBox");
      box.innerHTML = "";

      const tasks = [];
      if (ig) {
        tasks.push({
          label: "Instagram Reels",
          promise: fetch("/api/instagram/publish", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              media_type: "REELS",
              media_url: videoUrl,
              cover_url: coverUrl,
              caption,
              script_text: poem,
              user_tags: topHandles,
              aspect_ratio: "9:16",
            }),
          }).then(async (r) => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) })),
        });
      }
      if (yt) {
        const ytDesc = currentSeoPack?.youtube?.description || caption;
        const ytFormat = selectedRatio === "16:9" ? "long_form" : "shorts";
        tasks.push({
          label: "YouTube Shorts",
          promise: fetch("/api/youtube/publish", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              videoUrl,
              title: ($("pubYtTitle")?.value || "Mehfil Shayari #Shorts").trim(),
              description: ytDesc,
              tags: currentYtTags.length ? currentYtTags : undefined,
              privacyStatus: $("pubYtPrivacy")?.value || "public",
              format: ytFormat,
              aspect_ratio: ytFormat === "long_form" ? "16:9" : "9:16",
              script_text: poem,
            }),
          }).then(async (r) => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) })),
        });
      }
      if (wa) {
        const waFmt = $("pubWaFormat")?.value || "status_image_and_text";
        const waStatusText = currentSeoPack?.whatsapp?.status_text || caption || poem;
        tasks.push({
          label: "WhatsApp Channel",
          promise: fetch("/api/whatsapp/publish", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              videoUrl,
              imageUrl: coverUrl,
              broadcast_format: waFmt,
              caption,
              statusText: waStatusText,
              aspect_ratio: selectedRatio,
              script_text: poem,
            }),
          }).then(async (r) => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) })),
        });
      }
      if (fb) {
        const fbCaption = currentSeoPack?.facebook?.caption || caption;
        tasks.push({
          label: "Facebook Page",
          promise: fetch("/api/facebook/publish", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              media_type: "REELS",
              media_url: videoUrl,
              cover_url: coverUrl,
              caption: fbCaption,
              aspect_ratio: selectedRatio,
              script_text: poem,
            }),
          }).then(async (r) => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) })),
        });
      }

      const results = await Promise.allSettled(tasks.map((t) => t.promise));
      results.forEach((res, idx) => {
        const label = tasks[idx].label;
        if (res.status === "fulfilled" && res.value.ok) {
          const d = res.value.data || {};
          const link = d.permalink || d.shortsUrl || d.post_url || d.url || "";
          const ratioNote = d.ratio_used ? ` [${d.ratio_used}]` : "";
          const tagNote = Array.isArray(d.tagged_users) && d.tagged_users.length
            ? ` (tagged ${d.tagged_users.map((u) => `@${u}`).join(", ")})`
            : "";
          appendStatus(label, true, `Published!${ratioNote}${tagNote}`, link);
        } else if (res.status === "fulfilled") {
          const d = res.value.data || {};
          appendStatus(label, false, d.detail || d.error || `HTTP ${res.value.status}`);
        } else {
          appendStatus(label, false, String(res.reason?.message || res.reason || "Network error"));
        }
      });
    } catch (err) {
      const box = $("pubStatusBox");
      if (box) box.innerHTML = "";
      appendStatus("Publish", false, err?.message || String(err));
    } finally {
      updateSubmitButtonLabel();
    }
  }

  function _stopPublishMedia({ returnFocus = false } = {}) {
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
    const pubVid = $("pubReelVideo");
    if (pubVid) {
      try { pubVid.pause(); } catch {}
    }
    if (returnFocus && _lastPublishTriggerEl && document.contains(_lastPublishTriggerEl)) {
      const instaOpen = Boolean($("instaCardModal")?.open);
      if (!instaOpen) {
        try { _lastPublishTriggerEl.focus({ preventScroll: true }); } catch {}
      }
    }
  }

  function openPublishDialog(opts = {}) {
    const dlg = $("publishDialog");
    if (!dlg) return;
    const activeBefore = document.activeElement;
    if (activeBefore && activeBefore !== document.body) {
      _lastPublishTriggerEl = opts?.triggerEl || activeBefore;
    } else if (opts?.triggerEl) {
      _lastPublishTriggerEl = opts.triggerEl;
    }
    const recitDlg = $("recitationModal");
    if (recitDlg && typeof recitDlg.close === "function" && recitDlg.open) {
      try { recitDlg.close(); } catch {}
    }
    loadSavedTop3Handles();
    loadCreatorBrandingLocal();
    prefillFromPoem();
    setPreviewTab(opts?.previewTab === "reel" ? "reel" : "post");
    if (typeof window.setStudioWizardStep === "function") {
      window.setStudioWizardStep(3, { allowDirect: true, skipPublishSync: true });
    } else if (typeof dlg.showModal === "function" && !dlg.open) {
      dlg.showModal();
    } else if (!dlg.open) {
      dlg.setAttribute("open", "");
    }
    refreshAuthStatus();
    loadSeoLearningProfile();
    const poem = getActivePoemText();
    if (poem && poem !== lastSeoPoem) {
      generateViralSeo({ preserveManual: false, silent: true });
    }
    void (async () => {
      await window.MehfilInstaCard?.syncPoemEditsIfNeeded?.({ reRenderIfAttached: true });
      await renderCoverAndGridPreviews();
    })();
    if (opts?.focusCover) {
      setTimeout(() => {
        $("pubCoverStudio")?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 60);
    } else if (opts?.scrollToStep) {
      setTimeout(() => {
        $("wizardStep3Panel")?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 30);
    }
  }

  window.MehfilPublishUI = {
    openPublishDialog,
    setPreviewTab,
    invalidateReelCache,
    refreshPreview: () => {
      prefillFromPoem();
      return renderCoverAndGridPreviews();
    },
  };

  function bindEvents() {
    const pubDlg = $("publishDialog");
    if (pubDlg && typeof pubDlg.showModal === "function" && typeof window.attachDialogBehavior === "function") {
      window.attachDialogBehavior(pubDlg);
    }
    $("headerPublishBtn")?.addEventListener("click", (e) => openPublishDialog({ triggerEl: e.currentTarget, scrollToStep: true }));
    $("masterPublishBtn")?.addEventListener("click", (e) => openPublishDialog({ triggerEl: e.currentTarget, scrollToStep: true }));
    $("publishCloseBtn")?.addEventListener("click", () => {
      _stopPublishMedia({ returnFocus: false });
      if (typeof window.setStudioWizardStep === "function") {
        window.setStudioWizardStep(2);
      } else {
        $("publishDialog")?.close?.();
      }
    });
    pubDlg?.addEventListener("close", () => {
      _stopPublishMedia({ returnFocus: true });
    });

    [$("pubTabPostCoverBtn"), $("pubTabReelBtn")].forEach((tabBtn) => {
      tabBtn?.addEventListener("click", () => {
        setPreviewTab(tabBtn.getAttribute("data-preview-tab") || "post");
      });
      tabBtn?.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
          ev.preventDefault();
          const nextTab = activePreviewTab === "post" ? "reel" : "post";
          setPreviewTab(nextTab);
          (nextTab === "reel" ? $("pubTabReelBtn") : $("pubTabPostCoverBtn"))?.focus();
        }
      });
    });

    $("pubAttachedEditBtn")?.addEventListener("click", (e) => {
      window.MehfilInstaCard?.openModal?.({ triggerEl: e.currentTarget });
    });
    $("pubAttachedClearBtn")?.addEventListener("click", async () => {
      activePreviewSlideIdx = 0;
      await window.MehfilInstaCard?.clearDraft?.();
      await renderCoverAndGridPreviews();
    });
    $("pubSlidePrevBtn")?.addEventListener("click", () => {
      const slides = window.MehfilInstaCard?.getAttachedPostSlides?.()?.slides || [];
      if (slides.length <= 1) return;
      activePreviewSlideIdx = (activePreviewSlideIdx - 1 + slides.length) % slides.length;
      syncPostCoverPreviewPane();
    });
    $("pubSlideNextBtn")?.addEventListener("click", () => {
      const slides = window.MehfilInstaCard?.getAttachedPostSlides?.()?.slides || [];
      if (slides.length <= 1) return;
      activePreviewSlideIdx = (activePreviewSlideIdx + 1) % slides.length;
      syncPostCoverPreviewPane();
    });

    window.addEventListener("mehfil:post-asset-updated", () => {
      syncPostCoverPreviewPane();
      invalidateReelCache({ showStaleNotice: true });
      syncAudioReadinessUi();
    });
    document.addEventListener("mehfil:audio-ready", syncAudioReadinessUi);
    document.querySelectorAll("#pubAspectRatioGroup .pub-ratio-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const r = btn.getAttribute("data-ratio") || "9:16";
        if (window.MehfilPreferences && typeof window.MehfilPreferences.setAspectRatio === "function") {
          window.MehfilPreferences.setAspectRatio(r, { save: true });
        }
        invalidateReelCache({ showStaleNotice: true });
        syncAspectRatioButtons(r);
        renderCoverAndGridPreviews();
      });
    });
    document.addEventListener("mehfil:ratiochange", (ev) => {
      const r = ev?.detail?.aspect_ratio || getSelectedAspectRatio();
      invalidateReelCache({ showStaleNotice: true });
      syncAspectRatioButtons(r);
      renderCoverAndGridPreviews();
    });

    ["pubDestIg", "pubDestYt", "pubDestWa", "pubDestFb"].forEach((id) => {
      $(id)?.addEventListener("change", updateSubmitButtonLabel);
    });
    ["pubTag1", "pubTag2", "pubTag3"].forEach((id) => {
      $(id)?.addEventListener("change", persistHandlesFromInputs);
    });
    $("pubYtTitle")?.addEventListener("input", updateYtTitleCount);
    $("pubSubmitBtn")?.addEventListener("click", handlePublish);
    $("pubCopyWebhookBtn")?.addEventListener("click", async () => {
      const inp = $("pubWebhookUrlInput");
      const btn = $("pubCopyWebhookBtn");
      const urlVal = (inp?.value || `${window.location.origin}/api/webhook/content`).trim();
      try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          await navigator.clipboard.writeText(urlVal);
        } else if (inp) {
          inp.select();
          document.execCommand("copy");
        }
        if (btn) {
          const orig = btn.textContent;
          btn.textContent = "Copied!";
          setTimeout(() => { btn.textContent = orig || "Copy"; }, 1600);
        }
      } catch {
        if (inp) inp.select();
      }
    });
    $("pubGenSeoBtn")?.addEventListener("click", generateViralSeo);
    $("pubSyncLearnBtn")?.addEventListener("click", syncAndLearnTrends);
    $("pubAddWebsiteBtn")?.addEventListener("click", addWebsiteRow);
    loadCreatorBrandingLocal();

    $("pubCopyCaptionBtn")?.addEventListener("click", async () => {
      const capEl = $("pubCaption");
      const btn = $("pubCopyCaptionBtn");
      const txt = String(capEl?.value || "").trim();
      if (!txt) return;
      try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          await navigator.clipboard.writeText(txt);
        } else if (capEl) {
          capEl.select();
          document.execCommand("copy");
        }
        if (btn) {
          const orig = btn.textContent;
          btn.textContent = "✓ Copied!";
          setTimeout(() => { btn.textContent = orig || "📋 Copy Caption"; }, 1600);
        }
      } catch {}
    });

    $("pubGoToVoiceStageBtn")?.addEventListener("click", () => {
      _stopPublishMedia({ returnFocus: false });
      if (typeof $("publishDialog")?.close === "function" && $("publishDialog")?.open) {
        $("publishDialog").close();
      }
      if (typeof window.setStudioWizardStep === "function") {
        window.setStudioWizardStep(1, { allowDirect: true });
      } else if (typeof window.setStudioNavView === "function") {
        window.setStudioNavView("studio");
      }
      const focusTarget = $("generateBtn") || $("sampleBtn") || $("rawInput");
      try { focusTarget?.focus(); } catch {}
    });

    $("pubDownloadPostPngBtn")?.addEventListener("click", async () => {
      const attached = window.MehfilInstaCard?.getAttachedPostSlides?.();
      if (attached && attached.readyCount > 0 && coverSyncMode === "visualCard") {
        window.MehfilInstaCard?.setActiveSlideIndex?.(activePreviewSlideIdx);
        await window.MehfilInstaCard.downloadCurrentPng({ transparent: false });
        return;
      }
      const canvas = document.createElement("canvas");
      await _renderCoverToCanvas(canvas, getSelectedAspectRatio(), {});
      const pngUrl = canvas.toDataURL("image/png");
      const a = document.createElement("a");
      a.href = pngUrl;
      a.download = "mehfil_visual_post.png";
      a.click();
    });

    $("pubDownloadAllSlidesBtn")?.addEventListener("click", () => {
      void window.MehfilInstaCard?.downloadAllSlidesPng?.();
    });

    $("pubRenderReelBtn")?.addEventListener("click", async () => {
      setPreviewTab("reel");
      if (!getActiveAudioUrl()) {
        const statusEl = $("reelExportStatus");
        if (statusEl) {
          statusEl.textContent = "Recite your poem on the Voice stage first to render a Reel video.";
          statusEl.classList.remove("hidden");
        }
        if (typeof window.showErrorToast === "function") {
          window.showErrorToast("No audio yet — recite your poem first to render a Reel MP4.");
        }
        $("pubGoToVoiceStageBtn")?.focus();
        return;
      }
      const isUpToDate = Boolean(
        hasRenderedReelVideo &&
        window.__mehfilLastRenderedReelValid &&
        lastRenderedReelCoverSig &&
        lastRenderedReelCoverSig === getCurrentCoverSignature()
      );
      if (typeof window.exportAndDownloadReel === "function") {
        const res = await window.exportAndDownloadReel({ download: isUpToDate });
        if (res && window.innerWidth < 900) {
          $("pubUnifiedPreviewSection")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      }
    });

    $("pubDownloadMp3Link")?.addEventListener("click", (ev) => {
      const audioUrl = getActiveAudioUrl();
      if (!audioUrl) {
        ev.preventDefault();
        if (typeof window.showErrorToast === "function") {
          window.showErrorToast("No recitation audio yet — generate voice first.");
        }
        $("pubGoToVoiceStageBtn")?.focus();
      } else {
        $("pubDownloadMp3Link")?.setAttribute("href", audioUrl);
      }
    });

    $("pubShareBtn")?.addEventListener("click", async () => {
      const slides = window.MehfilInstaCard?.getAttachedPostSlides?.()?.slides || [];
      const cur = slides[activePreviewSlideIdx] || slides[0];
      if (!cur?.pngBlob || !_supportsNativeShare()) return;
      try {
        const file = new File([cur.pngBlob], `mehfil_slide_${activePreviewSlideIdx + 1}.png`, { type: "image/png" });
        if (typeof navigator.canShare === "function" && navigator.canShare({ files: [file] })) {
          await navigator.share({
            files: [file],
            title: "Mehfil Voice Studio",
            text: String($("pubCaption")?.value || "").trim(),
          });
        } else {
          await navigator.share({
            title: "Mehfil Voice Studio",
            text: String($("pubCaption")?.value || "").trim(),
          });
        }
      } catch {}
    });

    $("pubAlsoUseReelBgToggle")?.addEventListener("change", (ev) => {
      window.__mehfilUseVisualAsReelBg = Boolean(ev.target?.checked);
      invalidateReelCache({ showStaleNotice: true });
    });

    $("pubCoverSubtitle")?.addEventListener("input", () => {
      invalidateReelCache({ showStaleNotice: true });
      renderCoverAndGridPreviews();
    });

    $("pubCardBgInput")?.addEventListener("change", async (ev) => {
      const file = ev.target.files?.[0];
      if (!file) return;
      if (file.size > 3_500_000) {
        if (typeof window.showErrorToast === "function") {
          window.showErrorToast("Background photo must be 3.5 MB or smaller.");
        }
        ev.target.value = "";
        return;
      }
      const reader = new FileReader();
      reader.onload = async () => {
        try {
          const img = new Image();
          img.src = String(reader.result);
          await img.decode();
          const c = document.createElement("canvas");
          c.width = Math.min(1440, img.width);
          c.height = Math.round(img.height * (c.width / img.width));
          c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
          customBgDataUrl = c.toDataURL("image/jpeg", 0.9);
          window.setSharedUploadedBgDataUrl?.(customBgDataUrl);
          $("pubCardBgPreviewRow")?.classList.remove("hidden");
          _manualOverrideNote = true;
          _saveCoverSyncModePref("unlinked");
          _syncCoverBridgeUi();
          renderCoverAndGridPreviews();
        } catch {
          customBgDataUrl = "";
        }
      };
      reader.readAsDataURL(file);
    });

    // Cover Page Sync Mode Pill Bar (Visual Post Card | Bg Art + Cover Text | Unlink + Re-sync)
    document.querySelectorAll('#pubCoverSyncModeGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.getAttribute("data-sync-mode");
        if (mode) window.MehfilCoverSync?.setSyncMode(mode);
      });
    });
    $("pubCoverResyncBtn")?.addEventListener("click", () => {
      void window.MehfilCoverSync?.resyncFromVisualPost();
    });

    document.addEventListener("mehfil:visual-cover-sync", (ev) => {
      void applyVisualCoverSyncPayload(ev?.detail);
    });

    $("pubCardBgClearBtn")?.addEventListener("click", () => {
      customBgDataUrl = "";
      window.setSharedUploadedBgDataUrl?.("");
      const inp = $("pubCardBgInput");
      if (inp) inp.value = "";
      $("pubCardBgPreviewRow")?.classList.add("hidden");
      invalidateReelCache({ showStaleNotice: true });
      renderCoverAndGridPreviews();
    });

    // Cover Page Studio Controls (Auto / Custom / Scene + Safe Zone & IG UI Toggles)
    const setCoverModeUi = (mode) => {
      coverMode = ["auto", "custom", "scene"].includes(mode) ? mode : "auto";
      [
        ["pubCoverModeAuto", "auto"],
        ["pubCoverModeCustom", "custom"],
        ["pubCoverModeScene", "scene"],
      ].forEach(([id, key]) => {
        const el = $(id);
        if (!el) return;
        const active = key === coverMode;
        el.setAttribute("aria-pressed", active ? "true" : "false");
        el.classList.add("pub-cover-mode-btn", "min-h-[44px]", "px-2", "py-1", "rounded-lg", "text-xs", "font-mono", "cursor-pointer");
        el.classList.toggle("is-active", active);
        el.classList.toggle("font-bold", active);
        el.classList.toggle("font-semibold", !active);
      });
      $("pubAutoCoverControls")?.classList.toggle("hidden", coverMode !== "auto");
      $("pubCustomCoverUploadWrap")?.classList.toggle("hidden", coverMode !== "custom");
      invalidateReelCache({ showStaleNotice: true });
      renderCoverAndGridPreviews();
    };
    $("pubCoverModeAuto")?.addEventListener("click", () => setCoverModeUi("auto"));
    $("pubCoverModeCustom")?.addEventListener("click", () => setCoverModeUi("custom"));
    $("pubCoverModeScene")?.addEventListener("click", () => setCoverModeUi("scene"));

    $("pubCoverHeadline")?.addEventListener("input", () => {
      coverHeadlineManual = Boolean($("pubCoverHeadline")?.value.trim());
      invalidateReelCache({ showStaleNotice: true });
      renderCoverAndGridPreviews();
    });
    $("pubCoverWatermarkToggle")?.addEventListener("change", () => {
      invalidateReelCache({ showStaleNotice: true });
      renderCoverAndGridPreviews();
    });

    $("pubCustomCoverInput")?.addEventListener("change", async (ev) => {
      const file = ev.target.files?.[0];
      const errEl = $("pubCustomCoverError");
      if (errEl) errEl.classList.add("hidden");
      if (!file) return;
      const validTypes = new Set(["image/jpeg", "image/png", "image/webp"]);
      if (!validTypes.has(file.type) && !/\.(jpe?g|png|webp)$/i.test(file.name || "")) {
        if (errEl) {
          errEl.textContent = "Unsupported format. Choose JPG, PNG, or WEBP.";
          errEl.classList.remove("hidden");
        }
        return;
      }
      if (file.size > 3.5 * 1024 * 1024) {
        if (errEl) {
          errEl.textContent = "Custom cover exceeds 3.5 MB limit — choose a smaller image.";
          errEl.classList.remove("hidden");
        }
        ev.target.value = "";
        return;
      }
      const reader = new FileReader();
      reader.onload = async () => {
        try {
          const img = new Image();
          img.src = String(reader.result);
          await img.decode();
          // Center-crop/scale cleanly onto sRGB 1080x1920 JPEG (strips EXIF)
          const c = document.createElement("canvas");
          c.width = 1080;
          c.height = 1920;
          const ctx = c.getContext("2d");
          ctx.fillStyle = "#FAF1DF";
          ctx.fillRect(0, 0, 1080, 1920);
          const sc = Math.max(1080 / img.width, 1920 / img.height);
          const dw = img.width * sc;
          const dh = img.height * sc;
          ctx.drawImage(img, (1080 - dw) / 2, (1920 - dh) / 2, dw, dh);
          customCoverDataUrl = c.toDataURL("image/jpeg", 0.86);
          _manualOverrideNote = true;
          _saveCoverSyncModePref("unlinked");
          setCoverModeUi("custom");
        } catch {
          if (errEl) {
            errEl.textContent = "Could not decode uploaded cover image.";
            errEl.classList.remove("hidden");
          }
        }
      };
      reader.readAsDataURL(file);
    });

    $("pubCustomCoverClearBtn")?.addEventListener("click", () => {
      customCoverDataUrl = "";
      const inp = $("pubCustomCoverInput");
      if (inp) inp.value = "";
      $("pubCustomCoverError")?.classList.add("hidden");
      setCoverModeUi("auto");
    });

    $("pubToggleSafeZoneBtn")?.addEventListener("click", () => {
      showSafeZoneOverlay = !showSafeZoneOverlay;
      const btn = $("pubToggleSafeZoneBtn");
      $("pubSafeZoneOverlay")?.classList.toggle("hidden", !showSafeZoneOverlay);
      if (btn) {
        btn.setAttribute("aria-pressed", showSafeZoneOverlay ? "true" : "false");
        btn.classList.add("pub-cover-overlay-btn", "min-h-[44px]", "px-3", "py-1", "rounded-lg", "text-xs", "font-mono", "font-semibold", "cursor-pointer");
        btn.classList.toggle("is-active", showSafeZoneOverlay);
      }
    });

    $("pubToggleIgUiBtn")?.addEventListener("click", () => {
      showIgUiOverlay = !showIgUiOverlay;
      const btn = $("pubToggleIgUiBtn");
      $("pubIgUiOverlay")?.classList.toggle("hidden", !showIgUiOverlay);
      if (btn) {
        btn.setAttribute("aria-pressed", showIgUiOverlay ? "true" : "false");
        btn.classList.add("pub-cover-overlay-btn", "min-h-[44px]", "px-3", "py-1", "rounded-lg", "text-xs", "font-mono", "font-semibold", "cursor-pointer");
        btn.classList.toggle("is-active", showIgUiOverlay);
      }
    });

    $("pubIgDisconnectBtn")?.addEventListener("click", async () => {
      await fetch("/api/auth/instagram/disconnect", { method: "POST", credentials: "same-origin" });
      showPublishOauthNotice("");
      await refreshAuthStatus();
    });

    $("pubYtDisconnectBtn")?.addEventListener("click", async () => {
      await fetch("/api/auth/youtube/disconnect", { method: "POST", credentials: "same-origin" });
      showPublishOauthNotice("");
      await refreshAuthStatus();
    });

    const bindOAuthConnectLink = (elId, provider) => {
      const el = $(elId);
      if (!el) return;
      el.addEventListener("click", (ev) => {
        syncConnectLinksHref();
        if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
        ensureOauthPopupListeners();
        oauthPopupResultSeen = null;
        oauthPopupHandled = false;
        showPublishOauthNotice("");
        window.MehfilTabSession?.setOAuthInProgress?.(true);
        const basePath = provider === "youtube" ? "/api/auth/youtube/login" : "/api/auth/instagram/login";
        const purposeParam = provider === "instagram" ? "&purpose=publish" : "";
        const targetUrl = `${basePath}?next=${encodeURIComponent(buildStudioReturnPath())}&popup=1${purposeParam}`;
        const w = 540;
        const h = 720;
        const left = Math.max(0, Math.round((window.screenX || 0) + ((window.outerWidth || 1024) - w) / 2));
        const top = Math.max(0, Math.round((window.screenY || 0) + ((window.outerHeight || 768) - h) / 2));
        const popupFeatures = `popup=yes,width=${w},height=${h},left=${left},top=${top},resizable=yes,scrollbars=yes`;
        let win = null;
        try {
          win = window.open(targetUrl, `mehfil_oauth_${provider}`, popupFeatures);
        } catch {
          win = null;
        }
        if (!win || win.closed) {
          // Popup blocked: fall back to same-window navigation with ?source=pwa preserved
          return;
        }
        ev.preventDefault();
        oauthPopupRef = win;
        try { win.focus(); } catch {}
        if (oauthPollTimer) window.clearInterval(oauthPollTimer);
        let ticks = 0;
        oauthPollTimer = window.setInterval(() => {
          ticks += 1;
          if (!oauthPopupRef || oauthPopupRef.closed || ticks > 750) {
            const seen = oauthPopupResultSeen;
            if (seen) return;
            window.clearInterval(oauthPollTimer);
            oauthPollTimer = 0;
            oauthPopupRef = null;
            void finalizePopupOauth(provider, null);
          }
        }, 400);
      });
    };

    bindOAuthConnectLink("pubIgConnectLink", "instagram");
    bindOAuthConnectLink("pubYtConnectLink", "youtube");
    syncConnectLinksHref();

    $("publishSignOutBtn")?.addEventListener("click", performUserLogout);
    $("userSignOutBtn")?.addEventListener("click", performUserLogout);
    $("openByokVaultBtn")?.addEventListener("click", openByokVaultModal);
    $("autoUnlockByokBtn")?.addEventListener("click", openByokVaultModal);
    $("autoUnlockSignInBtn")?.addEventListener("click", (e) => openAuthChooserDialog(e.currentTarget));
    $("googleSignInFallbackBtn")?.addEventListener("click", (e) => openAuthChooserDialog(e.currentTarget));
    $("authChooserCloseBtn")?.addEventListener("click", () => closeAuthChooserDialog({ restoreFocus: true }));
    $("authChooserGoogleBtn")?.addEventListener("click", _startGoogleFromChooser);
    $("authChooserInstagramBtn")?.addEventListener("click", _startInstagramFromChooser);
    $("authChooserGoogleWrap")?.addEventListener("pointerdown", () => {
      window.MehfilTabSession?.setOAuthInProgress?.(true);
    });

    const authDlg = $("authChooserDialog");
    if (authDlg) {
      authDlg.addEventListener("close", () => {
        authDlg.returnValue = "";
        _setAuthChooserStatus("", false);
        if (!authState.authenticated) {
          window.MehfilTabSession?.setOAuthInProgress?.(false);
        }
        if (_lastAuthChooserTriggerEl && document.contains(_lastAuthChooserTriggerEl)) {
          try { _lastAuthChooserTriggerEl.focus({ preventScroll: true }); } catch {}
        }
        _lastAuthChooserTriggerEl = null;
      });
      if (!_authChooserBackdropBound && !("closedBy" in HTMLDialogElement.prototype)) {
        _authChooserBackdropBound = true;
        const outsideAuth = (ev) => {
          const r = authDlg.getBoundingClientRect();
          return ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom;
        };
        let pressedOutsideAuth = false;
        authDlg.addEventListener("pointerdown", (ev) => {
          pressedOutsideAuth = outsideAuth(ev);
        });
        authDlg.addEventListener("pointerup", (ev) => {
          if (pressedOutsideAuth && outsideAuth(ev)) closeAuthChooserDialog({ restoreFocus: true });
          pressedOutsideAuth = false;
        });
      }
    }

    const byokDlg = $("byokVaultDialog");
    if (byokDlg) {
      $("byokVaultCloseBtn")?.addEventListener("click", closeByokVaultModal);
      byokDlg.addEventListener("close", () => {
        byokDlg.returnValue = "";
        _clearByokDialogInputs();
        _setByokStatusMsg("");
      });
      if (!_byokBackdropBound && !("closedBy" in HTMLDialogElement.prototype)) {
        _byokBackdropBound = true;
        const outside = (ev) => {
          const r = byokDlg.getBoundingClientRect();
          return ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom;
        };
        let pressedOutside = false;
        byokDlg.addEventListener("pointerdown", (ev) => {
          pressedOutside = outside(ev);
        });
        byokDlg.addEventListener("pointerup", (ev) => {
          if (pressedOutside && outside(ev)) closeByokVaultModal();
          pressedOutside = false;
        });
      }

      const wireRevealToggle = (btnId, inputId, fieldLabel) => {
        $(btnId)?.addEventListener("click", () => {
          const inp = $(inputId);
          const btn = $(btnId);
          if (!inp || !btn) return;
          const nextShow = inp.type === "password";
          inp.type = nextShow ? "text" : "password";
          btn.setAttribute("aria-pressed", nextShow ? "true" : "false");
          btn.setAttribute("aria-label", nextShow ? `Hide ${fieldLabel}` : `Show ${fieldLabel}`);
          btn.textContent = nextShow ? "Hide" : "Show";
        });
      };
      wireRevealToggle("byokGoogleRevealBtn", "byokGoogleKeyInput", "Google API key");
      wireRevealToggle("byokAzureRevealBtn", "byokAzureKeyInput", "Azure Speech key");

      const setByokButtonsBusy = (busy) => {
        _byokBusy = Boolean(busy);
        [
          "byokGoogleTestBtn",
          "byokGoogleSaveBtn",
          "byokGoogleRemoveBtn",
          "byokAzureTestBtn",
          "byokAzureSaveBtn",
          "byokAzureRemoveBtn",
        ].forEach((bid) => {
          const el = $(bid);
          if (el) el.disabled = _byokBusy;
        });
      };

      const runByokTest = async (provider, inputId, regionSelectId = "") => {
        if (_byokBusy) return;
        const keyVal = String($(inputId)?.value || "").trim();
        const regionVal = regionSelectId ? String($(regionSelectId)?.value || "centralindia").trim() : undefined;
        setByokButtonsBusy(true);
        _setByokStatusMsg("Verifying key cleanly (0 characters billed)…");
        try {
          const res = await fetch("/api/byok/test", {
            method: "POST",
            credentials: "same-origin",
            headers: {
              "Content-Type": "application/json",
              "X-Requested-With": "XMLHttpRequest",
            },
            body: JSON.stringify({
              provider,
              api_key: keyVal || undefined,
              region: regionVal,
            }),
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            throw new Error(data.detail || `Key verification failed (HTTP ${res.status})`);
          }
          _setByokStatusMsg(
            data.detail || (data.valid ? "Key verified cleanly." : "Key verification rejected."),
            !data.valid,
            Boolean(data.valid)
          );
        } catch (err) {
          _setByokStatusMsg(err?.message || "Could not verify key.", true, false);
        } finally {
          setByokButtonsBusy(false);
        }
      };

      const runByokSave = async (provider, inputId, regionSelectId = "") => {
        if (_byokBusy) return;
        const inp = $(inputId);
        const keyVal = String(inp?.value || "").trim();
        const regionVal = regionSelectId ? String($(regionSelectId)?.value || "centralindia").trim() : undefined;
        if (!keyVal) {
          _setByokStatusMsg("Paste your API key before saving.", true, false);
          inp?.focus();
          return;
        }
        setByokButtonsBusy(true);
        _setByokStatusMsg("Encrypting with AES-256-GCM & saving to your vault…");
        try {
          const res = await fetch("/api/byok/keys", {
            method: "POST",
            credentials: "same-origin",
            headers: {
              "Content-Type": "application/json",
              "X-Requested-With": "XMLHttpRequest",
            },
            body: JSON.stringify({
              provider,
              api_key: keyVal,
              region: regionVal,
            }),
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            throw new Error(data.detail || `Failed saving encrypted key (HTTP ${res.status})`);
          }
          if (inp) {
            inp.value = "";
            inp.type = "password";
          }
          authState.byok = data.byok || authState.byok;
          _renderByokStatusBadges(data.byok);
          await refreshAuthStatus();
          if (typeof window.loadStudioVoicesCatalog === "function") {
            await window.loadStudioVoicesCatalog({ preserveChoice: true });
          }
          _setByokStatusMsg("Encrypted key saved cleanly. Auto Studio AI unlocked!", false, true);
          if (typeof window.showFavToast === "function") {
            window.showFavToast("Studio AI key saved encrypted — Auto mode ready", true);
          }
        } catch (err) {
          _setByokStatusMsg(err?.message || "Failed saving encrypted key.", true, false);
        } finally {
          setByokButtonsBusy(false);
        }
      };

      const runByokDelete = async (provider) => {
        if (_byokBusy) return;
        setByokButtonsBusy(true);
        _setByokStatusMsg("Removing saved key from vault…");
        try {
          const res = await fetch(`/api/byok/keys/${encodeURIComponent(provider)}`, {
            method: "DELETE",
            credentials: "same-origin",
            headers: { "X-Requested-With": "XMLHttpRequest" },
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            throw new Error(data.detail || `Failed removing key (HTTP ${res.status})`);
          }
          _clearByokDialogInputs();
          authState.byok = data.byok || authState.byok;
          _renderByokStatusBadges(data.byok);
          await refreshAuthStatus();
          if (typeof window.loadStudioVoicesCatalog === "function") {
            await window.loadStudioVoicesCatalog({ preserveChoice: true });
          }
          _setByokStatusMsg("Saved key removed cleanly.", false, true);
        } catch (err) {
          _setByokStatusMsg(err?.message || "Failed removing key.", true, false);
        } finally {
          setByokButtonsBusy(false);
        }
      };

      $("byokGoogleTestBtn")?.addEventListener("click", () => runByokTest("chirp3_hd", "byokGoogleKeyInput"));
      $("byokGoogleSaveBtn")?.addEventListener("click", () => runByokSave("chirp3_hd", "byokGoogleKeyInput"));
      $("byokGoogleRemoveBtn")?.addEventListener("click", () => runByokDelete("chirp3_hd"));
      $("byokAzureTestBtn")?.addEventListener("click", () => runByokTest("azure_f0", "byokAzureKeyInput", "byokAzureRegionSelect"));
      $("byokAzureSaveBtn")?.addEventListener("click", () => runByokSave("azure_f0", "byokAzureKeyInput", "byokAzureRegionSelect"));
      $("byokAzureRemoveBtn")?.addEventListener("click", () => runByokDelete("azure_f0"));
      $("byokVaultForm")?.addEventListener("submit", (ev) => ev.preventDefault());
    }

    const params = new URLSearchParams(window.location.search);
    const igErrParam = params.get("ig_error") || params.get("ig_auth_error") || "";
    const ytErrParam = params.get("yt_error") || "";
    const isHeaderIgLogin = params.has("ig_login");
    const igPubOkParam = params.has("ig_connected") && !isHeaderIgLogin;
    const ytOkParam = params.has("yt_connected");
    const igPubErrParam = !isHeaderIgLogin ? igErrParam : "";

    const stripOAuthQueryParams = () => {
      if (window.history && typeof window.history.replaceState === "function") {
        const cleanReturn = buildStudioReturnPath();
        if (cleanReturn === "/studio") {
          window.history.replaceState(null, "", "/studio");
        } else {
          window.history.replaceState(null, "", cleanReturn);
        }
      }
    };

    window.addEventListener("pagehide", (ev) => {
      if (ev && ev.persisted) return;
      if (oauthPollTimer) {
        window.clearInterval(oauthPollTimer);
        oauthPollTimer = 0;
      }
    });

    if (isHeaderIgLogin) {
      if (typeof window.setStudioWizardStep === "function") {
        window.setStudioWizardStep(1, { allowDirect: true, skipPublishSync: true });
      }
      void refreshAuthStatus({ maxAttempts: 2 });
      if (igErrParam && typeof window.showErrorToast === "function") {
        window.showErrorToast(`Instagram sign-in notice: ${igErrParam}`);
      } else if (!igErrParam && typeof window.showFavToast === "function") {
        window.showFavToast("Signed in with Instagram.", true);
      }
      stripOAuthQueryParams();
      return true;
    } else if (
      igPubOkParam ||
      ytOkParam ||
      igPubErrParam ||
      ytErrParam
    ) {
      openPublishDialog();
      if (igPubErrParam) {
        showPublishOauthNotice(`Instagram publish notice: ${igPubErrParam}`, true);
      } else if (ytErrParam) {
        showPublishOauthNotice(`YouTube connection notice: ${ytErrParam}`, true);
      } else if (igPubOkParam) {
        showPublishOauthNotice("Instagram connected for publishing.", false);
      } else if (ytOkParam) {
        showPublishOauthNotice("YouTube connected for publishing.", false);
      }
      stripOAuthQueryParams();
    }
    return false;
  }

  document.addEventListener("DOMContentLoaded", () => {
    _loadCoverSyncModePref();
    const skippedDefaultRefresh = bindEvents();
    renderUnifiedAccountHeader();
    if (!skippedDefaultRefresh) {
      refreshAuthStatus();
    }

    const pullInitial = window.MehfilInstaCard?.getCoverSyncPayload?.();
    if (pullInitial && !pullInitial.cleared && pullInitial.sourceBlob) {
      void applyVisualCoverSyncPayload(pullInitial);
    } else {
      _syncCoverBridgeUi();
    }
    if (window.MehfilInstaCard && typeof window.MehfilInstaCard.ready === "function") {
      void window.MehfilInstaCard.ready().then(() => {
        const afterHydrate = window.MehfilInstaCard?.getCoverSyncPayload?.();
        if (afterHydrate) {
          void applyVisualCoverSyncPayload(afterHydrate);
        }
      });
    }
  });
})();
