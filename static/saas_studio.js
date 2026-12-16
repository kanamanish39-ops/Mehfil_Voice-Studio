// ============================================================================
// Mehfil Voice Studio - 100% Free Creator Access + Sign in with Instagram
// ============================================================================
(function () {
  "use strict";

  let saasConfig = null;
  let currentCreator = null;
  let isOwnerSession = false;
  let currentQuota = null;
  let youtubeStatus = { connected: false, configured: false };
  let whatsappStatus = { configured: false, authorized: false, connected: false };
  let ytUserToggledManually = false;
  let starterScriptsCache = null;
  let selectedCardAspectRatio = "9:16"; // "9:16" (1080x1920) | "4:5" (1080x1350)

  // Clean up any leftover legacy token from prior builds
  try {
    localStorage.removeItem("mehfil_supabase_access_token");
  } catch (e) {}

  function _esc(s) {
    return String(s || "").replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  }

  function getAuthHeaders() {
    // Session authentication now uses HttpOnly SameSite=Lax cookie (`mehfil_session`) automatically.
    return {};
  }

  function isCreatorSignedIn() {
    return Boolean(currentCreator && currentCreator.ig_user_id);
  }

  function shouldIncludeBrandBadge() {
    const toggle = document.getElementById("brandCreditBadgeToggle");
    return toggle ? Boolean(toggle.checked) : true;
  }

  function shouldApplyFreeWatermark() {
    return shouldIncludeBrandBadge();
  }

  function onBrandBadgeToggleChange() {
    if (typeof cachedReelExport !== "undefined") {
      cachedReelExport = { key: "", data: null };
    }
    if (typeof renderStagePostThumbnail === "function") {
      renderStagePostThumbnail().catch(() => {});
    }
  }

  function getSelectedCardAspectRatio() {
    return selectedCardAspectRatio === "4:5" ? "4:5" : "9:16";
  }

  function _parseInstagramAuthRedirectParams() {
    const qs = new URLSearchParams(window.location.search || "");
    const igLoginOk = qs.get("ig_login") === "1";
    const igErr = qs.get("ig_auth_error");
    const ytConnected = qs.get("yt_connected") === "1";
    const ytErr = qs.get("yt_error");
    if (igLoginOk || igErr || ytConnected || ytErr) {
      try {
        qs.delete("ig_login");
        qs.delete("ig_auth_error");
        qs.delete("yt_connected");
        qs.delete("yt_error");
        const clean = window.location.pathname + (qs.toString() ? `?${qs.toString()}` : "");
        history.replaceState(null, "", clean);
      } catch (e) {}
    }
    if (igLoginOk) {
      setTimeout(() => {
        if (typeof showFavToast === "function") {
          const handle = currentCreator?.ig_username ? `@${currentCreator.ig_username}` : "Instagram";
          showFavToast(`🎉 Signed in with ${handle} • Free Forever Creator Access active!`, true);
        }
      }, 450);
    }
    if (ytConnected) {
      ytUserToggledManually = false;
      setTimeout(() => {
        if (typeof showFavToast === "function") {
          const chTitle = youtubeStatus?.channelTitle ? ` (${youtubeStatus.channelTitle})` : "";
          showFavToast(`▶ YouTube channel connected${chTitle}! Ready for 1-click Shorts publishing.`, true);
        }
        const ytChk = document.getElementById("publishDestYtCheckbox");
        if (ytChk) {
          ytChk.checked = true;
          onPublishDestinationToggle();
        }
      }, 500);
    }
    if (igErr) {
      setTimeout(() => {
        openCreatorAccountDialog(igErr);
      }, 300);
    }
    if (ytErr) {
      setTimeout(() => {
        const msg = ytErr === "access_denied"
          ? "YouTube sign-in was cancelled."
          : `YouTube sign-in notice: ${ytErr}`;
        if (typeof showErrorToast === "function") showErrorToast(msg);
      }, 350);
    }
  }

  async function initSaasStudio(serverSaasCfg) {
    if (serverSaasCfg) saasConfig = serverSaasCfg;
    await refreshSaasSession();
    if (isOwnerSession) {
      refreshWhatsAppStatus();
    }
    _parseInstagramAuthRedirectParams();
  }

  async function refreshYouTubeStatus() {
    try {
      const res = await fetch("/api/auth/youtube/status", { credentials: "same-origin" });
      if (!res.ok) return youtubeStatus;
      const data = await res.json();
      youtubeStatus = data || { connected: false };
      renderYouTubeStatusUI();
      return youtubeStatus;
    } catch (err) {
      return youtubeStatus;
    }
  }

  async function refreshWhatsAppStatus() {
    if (!isOwnerSession) {
      whatsappStatus = { configured: false, authorized: false, connected: false };
      renderWhatsAppStatusUI();
      return whatsappStatus;
    }
    try {
      const res = await fetch("/api/whatsapp/status", { credentials: "same-origin" });
      if (!res.ok) {
        whatsappStatus = { configured: false, authorized: false, connected: false };
        renderWhatsAppStatusUI();
        return whatsappStatus;
      }
      const data = await res.json();
      whatsappStatus = data || { configured: false, authorized: false, connected: false };
      renderWhatsAppStatusUI();
      return whatsappStatus;
    } catch (err) {
      whatsappStatus = { configured: false, authorized: false, connected: false };
      renderWhatsAppStatusUI();
      return whatsappStatus;
    }
  }

  async function refreshSaasSession() {
    try {
      const res = await fetch("/api/auth/me", { credentials: "same-origin" });
      if (!res.ok) return;
      const data = await res.json();
      if (data.saas) saasConfig = data.saas;
      currentCreator = data.authenticated ? (data.user || null) : null;
      isOwnerSession = Boolean(data.authenticated && data.isOwner === true);
      currentQuota = data.daily_usage || null;
      if (data.youtube && typeof data.youtube === "object") {
        youtubeStatus = data.youtube;
      }
      if (isOwnerSession && data.saas?.whatsapp && typeof data.saas.whatsapp === "object") {
        whatsappStatus = { ...whatsappStatus, ...data.saas.whatsapp };
      } else {
        whatsappStatus = { configured: false, authorized: false, connected: false };
      }
      renderNavbarCreatorState();
      renderPublishAccountStatus();
      renderYouTubeStatusUI();
      renderWhatsAppStatusUI();
    } catch (err) {
      console.warn("[STUDIO-AUTH] Session refresh note:", err);
    }
  }

  function renderNavbarCreatorState() {
    const authPillText = document.getElementById("headerAuthPillText");
    const authPill = document.getElementById("headerAuthPill");
    const authAvatar = document.getElementById("headerAuthAvatar");
    const modalSubtext = document.getElementById("creatorModalEmailText");
    const loggedOutBox = document.getElementById("authLoggedOutSection");
    const loggedInBox = document.getElementById("authLoggedInSection");
    const modalAvatar = document.getElementById("creatorProfileAvatar");
    const modalFallbackBadge = document.getElementById("creatorProfileFallbackBadge");
    const modalHandle = document.getElementById("creatorProfileHandle");
    const modalName = document.getElementById("creatorProfileName");
    const modalAcctType = document.getElementById("creatorAccountTypeBadge");
    const ttsText = document.getElementById("quotaTtsText");
    const renderText = document.getElementById("quotaRenderText");
    const igQuick = document.getElementById("quickDrawerIgStatus");

    const signedIn = isCreatorSignedIn();
    const ttsUsed = Number(currentQuota?.tts_used ?? 0);
    const ttsLim = Number(currentQuota?.tts_limit ?? 50);
    const renUsed = Number(currentQuota?.render_used ?? 0);
    const renLim = Number(currentQuota?.render_limit ?? 15);

    if (ttsText) ttsText.textContent = `${ttsUsed} / ${ttsLim} used`;
    if (renderText) renderText.textContent = `${renUsed} / ${renLim} used`;

    if (signedIn) {
      const handle = `@${(currentCreator.ig_username || "creator").replace(/^@/, "")}`;
      const isLocalOnly = String(currentCreator.ig_user_id || "").startsWith("local_") && !currentCreator.ig_connected;

      if (authPillText) {
        const longText = isLocalOnly ? "✨ Free Studio" : `${handle} • Free Forever`;
        const shortText = isLocalOnly ? "✨ Free" : handle;
        authPillText.innerHTML = `<span class="sm:hidden">${_esc(shortText)}</span><span class="hidden sm:inline">${_esc(longText)}</span>`;
      }
      if (authPill) {
        authPill.title = `${handle} — Free Forever Creator Access (Audio: ${ttsUsed}/${ttsLim}, Exports: ${renUsed}/${renLim} today)`;
      }
      if (authAvatar) {
        if (currentCreator.avatar_url) {
          authAvatar.src = currentCreator.avatar_url;
          authAvatar.alt = handle;
          authAvatar.classList.remove("hidden");
        } else {
          authAvatar.classList.add("hidden");
        }
      }
      if (modalSubtext) {
        modalSubtext.textContent = isLocalOnly
          ? "Local Creator Studio • 100% Free Forever"
          : `Signed in as ${handle} • Free Forever Creator Access`;
      }
      if (modalHandle) modalHandle.textContent = handle;
      if (modalName) modalName.textContent = currentCreator.full_name || "Mehfil Creator";
      if (modalAcctType) {
        const acctType = (currentCreator.account_type || "").replace("MEDIA_", "").trim();
        modalAcctType.textContent = acctType ? `Free Forever • ${acctType}` : "Free Forever • Creator Access";
      }
      if (modalAvatar && modalFallbackBadge) {
        if (currentCreator.avatar_url) {
          modalAvatar.src = currentCreator.avatar_url;
          modalAvatar.classList.remove("hidden");
          modalFallbackBadge.classList.add("hidden");
        } else {
          modalAvatar.classList.add("hidden");
          modalFallbackBadge.classList.remove("hidden");
        }
      }
      if (igQuick) igQuick.textContent = isLocalOnly ? "Free Local Studio" : `${handle} (Free Forever)`;
      if (loggedOutBox) loggedOutBox.classList.toggle("hidden", !isLocalOnly);
      if (loggedInBox) loggedInBox.classList.toggle("hidden", false);
    } else {
      if (authPillText) authPillText.innerHTML = '<span class="sm:hidden">📸 Sign in</span><span class="hidden sm:inline">📸 Continue with Instagram</span>';
      if (authPill) authPill.title = "Sign in with Instagram (100% Free Forever)";
      if (authAvatar) authAvatar.classList.add("hidden");
      if (modalSubtext) modalSubtext.textContent = "100% free audio recitations, HD cards, Reels & Instagram publishing";
      if (igQuick) igQuick.textContent = "Sign in with Instagram";
      if (loggedOutBox) loggedOutBox.classList.remove("hidden");
      if (loggedInBox) loggedInBox.classList.add("hidden");
    }
  }

  function renderPublishAccountStatus() {
    const pill = document.getElementById("igPublishAccountStatus");
    const igBtn = document.getElementById("igPublishConnectBtn");
    if (pill) {
      if (isCreatorSignedIn() && currentCreator.ig_connected) {
        const handle = (currentCreator.ig_username || "mehfilvoicestudio").replace(/^@/, "");
        pill.textContent = `✅ @${handle}`;
        pill.className = "text-[10px] font-mono font-bold text-emerald-800 truncate cursor-pointer";
      } else if (isCreatorSignedIn()) {
        pill.textContent = "Link Creator IG";
        pill.className = "text-[10px] font-mono font-semibold text-[#9A3412] truncate underline cursor-pointer";
      } else {
        pill.textContent = "Connect Instagram";
        pill.className = "text-[10px] font-mono font-semibold text-[#9A3412] truncate underline cursor-pointer";
      }
    }
    if (igBtn) {
      const connected = Boolean(isCreatorSignedIn() && currentCreator.ig_connected);
      igBtn.classList.toggle("hidden", connected);
    }
  }

  function isYouTubeConnected() {
    return Boolean(youtubeStatus && youtubeStatus.connected && youtubeStatus.channelId);
  }

  function renderYouTubeStatusUI() {
    const connected = isYouTubeConnected();
    const title = (youtubeStatus && youtubeStatus.channelTitle) || "YouTube Channel";
    const thumb = (youtubeStatus && youtubeStatus.thumbnailUrl) || "";

    const drawerStatus = document.getElementById("ytPublishAccountStatus");
    const drawerBtn = document.getElementById("ytPublishConnectBtn");
    const drawerAvatar = document.getElementById("ytPublishAvatar");
    const quickStatus = document.getElementById("quickDrawerYtStatus");
    const quickBtn = document.getElementById("quickDrawerYtActionBtn");
    const quickAvatar = document.getElementById("quickDrawerYtAvatar");
    const acctTitle = document.getElementById("creatorYtTitle");
    const acctSub = document.getElementById("creatorYtSubtitle");
    const acctBtn = document.getElementById("creatorYtActionBtn");
    const acctAvatar = document.getElementById("creatorYtAvatar");
    const acctFallback = document.getElementById("creatorYtFallbackBadge");
    const ytChk = document.getElementById("publishDestYtCheckbox");

    if (drawerStatus) {
      drawerStatus.textContent = connected ? `✅ ${title}` : "Not connected";
      drawerStatus.className = connected
        ? "text-[10px] font-mono font-bold text-emerald-800 truncate"
        : "text-[10px] font-mono text-[#7A6858] truncate";
    }
    if (drawerBtn) {
      drawerBtn.textContent = connected ? "Disconnect" : "Connect YouTube";
      drawerBtn.className = connected
        ? "px-2 py-1 rounded-lg bg-[#F2E8DA] hover:bg-red-50 text-[#7A6858] hover:text-red-700 border border-[#D6C7B2] text-[10px] font-mono font-semibold cursor-pointer shrink-0 transition"
        : "px-2 py-1 rounded-lg bg-red-700/10 hover:bg-red-700 text-red-900 hover:text-white border border-red-700/35 text-[10px] font-mono font-bold cursor-pointer shrink-0 transition";
    }
    if (drawerAvatar) {
      if (connected && thumb) {
        drawerAvatar.src = thumb;
        drawerAvatar.alt = title;
        drawerAvatar.classList.remove("hidden");
      } else {
        drawerAvatar.classList.add("hidden");
      }
    }

    if (quickStatus) quickStatus.textContent = connected ? `✅ ${title}` : "Connect YouTube Channel";
    if (quickBtn) quickBtn.textContent = connected ? "Disconnect" : "Connect";
    if (quickAvatar) {
      if (connected && thumb) {
        quickAvatar.src = thumb;
        quickAvatar.alt = title;
        quickAvatar.classList.remove("hidden");
      } else {
        quickAvatar.classList.add("hidden");
      }
    }

    if (acctTitle) acctTitle.textContent = connected ? title : "YouTube Shorts Channel";
    if (acctSub) acctSub.textContent = connected ? `Connected (${youtubeStatus.channelId})` : "Connect once to publish 9:16 YouTube Shorts alongside Reels";
    if (acctBtn) {
      acctBtn.textContent = connected ? "Disconnect" : "Connect YouTube";
      acctBtn.className = connected
        ? "px-3 py-1.5 rounded-lg bg-[var(--studio-surface)] border border-[var(--studio-border)] text-xs font-mono font-semibold text-red-700 hover:border-red-500 cursor-pointer transition shrink-0"
        : "px-3 py-1.5 rounded-lg bg-red-700 hover:bg-red-800 text-white text-xs font-mono font-bold cursor-pointer transition shrink-0";
    }
    if (acctAvatar && acctFallback) {
      if (connected && thumb) {
        acctAvatar.src = thumb;
        acctAvatar.classList.remove("hidden");
        acctFallback.classList.add("hidden");
      } else {
        acctAvatar.classList.add("hidden");
        acctFallback.classList.remove("hidden");
      }
    }

    if (ytChk && connected && !ytUserToggledManually) {
      ytChk.checked = true;
    }
    onPublishDestinationToggle({ skipUserFlag: true });
  }

  function startYouTubeLogin() {
    window.location.href = "/api/auth/youtube/login?next=/";
  }

  async function disconnectYouTube() {
    try {
      const res = await fetch("/api/auth/youtube/disconnect", {
        method: "POST",
        credentials: "same-origin",
      });
      if (res.ok) {
        youtubeStatus = { connected: false, configured: youtubeStatus?.configured ?? true };
        const ytChk = document.getElementById("publishDestYtCheckbox");
        if (ytChk) ytChk.checked = false;
        renderYouTubeStatusUI();
        if (typeof showFavToast === "function") {
          showFavToast("Disconnected YouTube channel.", false);
        }
      }
    } catch (e) {}
  }

  function connectOrDisconnectYouTube() {
    if (isYouTubeConnected()) {
      disconnectYouTube();
    } else {
      startYouTubeLogin();
    }
  }

  // --------------------------------------------------------------------------
  // Card Aspect Ratio Toggle (9:16 vs 4:5)
  // --------------------------------------------------------------------------
  function setCardAspectRatio(ratio) {
    selectedCardAspectRatio = ratio === "4:5" ? "4:5" : "9:16";
    const b916 = document.getElementById("cardRatioBtn-916");
    const b45 = document.getElementById("cardRatioBtn-45");
    if (b916) b916.classList.toggle("bg-[#9A3412]", selectedCardAspectRatio === "9:16");
    if (b916) b916.classList.toggle("text-[#FAF6EE]", selectedCardAspectRatio === "9:16");
    if (b45) b45.classList.toggle("bg-[#9A3412]", selectedCardAspectRatio === "4:5");
    if (b45) b45.classList.toggle("text-[#FAF6EE]", selectedCardAspectRatio === "4:5");
    const btnText = document.getElementById("downloadCardLabelText");
    if (btnText) {
      btnText.textContent = selectedCardAspectRatio === "4:5" ? "Download Card (4:5 .PNG)" : "Download Card (9:16 .PNG)";
    }
  }

  // --------------------------------------------------------------------------
  // Starter Mehfil Library (5 Curated Launch Scripts)
  // --------------------------------------------------------------------------
  async function openStarterKalamDialog() {
    const dlg = document.getElementById("starterKalamDialog");
    if (dlg && typeof dlg.showModal === "function" && !dlg.open) dlg.showModal();
    await loadStarterKalamScripts();
  }

  function closeStarterKalamDialog() {
    const dlg = document.getElementById("starterKalamDialog");
    if (dlg && dlg.open) dlg.close();
  }

  async function loadStarterKalamScripts() {
    const listBox = document.getElementById("starterKalamList");
    if (!starterScriptsCache) {
      if (listBox) listBox.innerHTML = `<div class="text-xs font-mono text-[#7A6858] p-4 text-center">Loading 5 curated Mehfil scripts...</div>`;
      try {
        const res = await fetch("/api/content/starter-scripts");
        const data = await res.json();
        starterScriptsCache = data.scripts || [];
      } catch (err) {
        if (listBox) listBox.innerHTML = `<div class="text-xs font-mono text-red-700 p-4">Failed loading starter scripts.</div>`;
        return;
      }
    }
    if (!listBox) return;
    listBox.innerHTML = (starterScriptsCache || []).map((item, idx) => {
      const slideNote = (item.slides && item.slides.length)
        ? `<div class="mt-1.5 text-[10px] font-mono text-[#7C2D12] bg-[#FAF6EE] px-2 py-1 rounded border border-[#D6C7B2]">📑 ${item.slides.length}-Slide Carousel + Micro-Recitation</div>`
        : "";
      return `
        <div class="p-3 rounded-xl bg-[#FCF9F2] border border-[#D6C7B2] hover:border-[#9A3412]/60 transition space-y-2">
          <div class="flex items-start justify-between gap-2 flex-wrap">
            <div>
              <h3 class="text-sm font-bold text-[#1F1A17] font-serif-brand">${idx + 1}. ${_esc(item.title)}</h3>
              <p class="text-[11px] font-mono text-[#9A3412] font-semibold">${_esc(item.subtitle)}</p>
            </div>
            <button type="button" onclick="loadStarterKalamIntoStage('${_esc(item.id)}')"
              class="px-3 py-1.5 rounded-lg bg-[#9A3412] hover:bg-[#7C2D12] text-[#FAF6EE] text-xs font-bold font-serif-brand cursor-pointer shadow-sm shrink-0">
              📥 Load into Stage
            </button>
          </div>
          <p class="text-xs poetry-font text-[#4A3D33] whitespace-pre-line leading-relaxed bg-[#FAF6EE] p-2 rounded-lg border border-[#D6C7B2]/60">${_esc(item.script)}</p>
          ${slideNote}
          <div class="flex flex-wrap items-center gap-1.5 text-[10px] font-mono text-[#7A6858]">
            <span class="px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2]">🌐 ${_esc(item.language)}</span>
            <span class="px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2]">🎵 ${_esc(item.soundscape_label || item.soundscape_id)}</span>
            <span class="px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2]">🎭 ${_esc(item.recommended_emotion)}</span>
            <span class="px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2]">📐 ${_esc(item.aspect_ratio)}</span>
          </div>
        </div>
      `;
    }).join("");
  }

  function loadStarterKalamIntoStage(scriptId) {
    const item = (starterScriptsCache || []).find(s => s.id === scriptId);
    if (!item) return;

    const rawInput = document.getElementById("rawInput");
    const textToLoad = item.script_mode === "hinglish" && item.hinglish_script ? item.hinglish_script : item.script;
    if (rawInput) {
      rawInput.value = textToLoad;
      rawInput.dispatchEvent(new Event("input", { bubbles: true }));
    }

    if (typeof selectSoundscape === "function" && item.soundscape_id) {
      selectSoundscape(item.soundscape_id);
    }
    if (typeof selectEmotion === "function" && item.recommended_emotion) {
      selectEmotion(item.recommended_emotion);
    }
    if (typeof selectVoice === "function" && item.recommended_voice && Array.isArray(allVoices)) {
      if (allVoices.some(v => v.id === item.recommended_voice)) {
        selectVoice(item.recommended_voice);
      }
    }
    if (item.aspect_ratio) {
      setCardAspectRatio(item.aspect_ratio);
    }

    const igCap = document.getElementById("igPublishCaptionInput");
    const igTags = document.getElementById("igPublishHashtagsInput");
    const igMediaSel = document.getElementById("igPublishMediaType");
    if (igCap) igCap.value = item.instagram_caption || "";
    if (igTags) igTags.value = item.hashtags || "";
    if (igMediaSel) igMediaSel.value = item.format === "CAROUSEL" ? "CARD" : "REELS";
    const seoBox = document.getElementById("igSeoCaptionBox");
    if (seoBox) seoBox.value = `${item.instagram_caption || ""}\n\n${item.hashtags || ""}`.trim();

    closeStarterKalamDialog();
    if (typeof showFavToast === "function") {
      showFavToast(`📚 Loaded "${item.title}" with matching voice, theme & IG caption!`, true);
    }
  }

  // --------------------------------------------------------------------------
  // Sign in with Instagram Modal, Logout & Recent Posts
  // --------------------------------------------------------------------------
  async function openCreatorAccountDialog(optionalNotice) {
    const dlg = document.getElementById("creatorAccountDialog");
    const notice = document.getElementById("authFormNotice");
    if (notice) {
      if (optionalNotice) {
        notice.textContent = `⚠️ ${optionalNotice}`;
        notice.classList.remove("hidden");
      } else {
        notice.classList.add("hidden");
        notice.textContent = "";
      }
    }
    if (dlg && typeof dlg.showModal === "function" && !dlg.open) dlg.showModal();
    await refreshSaasSession();
    await loadRecentPostsInDialog();
  }

  function closeCreatorAccountDialog() {
    const dlg = document.getElementById("creatorAccountDialog");
    if (dlg && dlg.open) dlg.close();
  }

  function startInstagramLogin() {
    window.location.href = "/api/auth/instagram/login";
  }

  async function _clearClientRuntimeCaches() {
    try {
      if (navigator.serviceWorker && navigator.serviceWorker.controller) {
        navigator.serviceWorker.controller.postMessage({ type: "MEHFIL_CLEAR_RUNTIME_CACHES" });
      }
      if (typeof caches !== "undefined" && typeof caches.keys === "function") {
        const keys = await caches.keys();
        await Promise.all(keys.map((k) => caches.delete(k)));
      }
    } catch (e) {}
  }

  async function signOutStudioAuth() {
    try {
      await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
    } catch (e) {}
    currentCreator = null;
    isOwnerSession = false;
    currentQuota = null;
    youtubeStatus = { connected: false, configured: youtubeStatus?.configured ?? false };
    whatsappStatus = { configured: false, authorized: false, connected: false };
    await _clearClientRuntimeCaches();
    await refreshSaasSession();
    if (typeof showFavToast === "function") showFavToast("Signed out of creator session.", false);
  }

  async function deleteMyAccountData() {
    const ok = window.confirm(
      "Permanently delete your Mehfil creator profile, connected social tokens, post logs, and staged media?"
    );
    if (!ok) return;
    try {
      const res = await fetch("/api/auth/delete-account", {
        method: "POST",
        credentials: "same-origin",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        throw new Error(data.detail || `Account deletion failed (HTTP ${res.status})`);
      }
      currentCreator = null;
      isOwnerSession = false;
      currentQuota = null;
      youtubeStatus = { connected: false, configured: false };
      whatsappStatus = { configured: false, authorized: false, connected: false };
      try {
        localStorage.removeItem("mehfil_custom_bg_dataurl");
        localStorage.removeItem("mehfil_custom_overlay");
      } catch (e) {}
      await _clearClientRuntimeCaches();
      await refreshSaasSession();
      closeCreatorAccountDialog();
      if (typeof showFavToast === "function") {
        showFavToast("Your account data, tokens, and media have been deleted.", true);
      }
    } catch (err) {
      if (typeof showErrorToast === "function") showErrorToast(err.message || "Could not delete account data.");
    }
  }

  function handleMehfilAuthOrQuotaError(status, detail) {
    if (status === 401) {
      openCreatorAccountDialog(detail || "Please continue with Instagram to access free audio generation and exports.");
      return true;
    }
    if (status === 429) {
      if (typeof showErrorToast === "function") {
        showErrorToast(detail || "Daily fair-use limit reached. Your free quota resets within 24 hours.");
      }
      openCreatorAccountDialog(detail || "Daily fair-use quota reached.");
      return true;
    }
    return false;
  }

  async function loadRecentPostsInDialog() {
    const box = document.getElementById("recentPublishedPostsList");
    if (!box) return;
    try {
      const res = await fetch("/api/posts", { credentials: "same-origin" });
      if (!res.ok) {
        box.innerHTML = `<span class="text-[10px] font-mono text-[var(--studio-muted)]">Sign in with Instagram to view your published Reels &amp; Cards.</span>`;
        return;
      }
      const data = await res.json();
      const posts = data.posts || [];
      if (!posts.length) {
        box.innerHTML = `<span class="text-[10px] font-mono text-[var(--studio-muted)]">No Instagram posts published from this studio yet.</span>`;
        return;
      }
      box.innerHTML = posts.slice(0, 5).map(p => `
        <div class="flex items-center justify-between gap-2 text-[10px] font-mono bg-[var(--studio-well)] p-2 rounded-lg border border-[var(--studio-border)]">
          <span class="truncate text-[var(--studio-text)]">${_esc(p.media_type)} • ${_esc(p.title || (p.script_text || "").slice(0, 36))}</span>
          <span class="shrink-0 font-bold text-[var(--studio-accent)]">${_esc(p.status)}</span>
        </div>
      `).join("");
    } catch (e) {}
  }

  // --------------------------------------------------------------------------
  // 1-Click Dual Publish Drawer (Instagram Reels + YouTube Shorts)
  // --------------------------------------------------------------------------
  function autoPopulateYouTubeTitle(opts = {}) {
    const titleEl = document.getElementById("ytPublishTitleInput");
    if (!titleEl) return "";
    if (!opts.force && titleEl.dataset.userEdited === "true" && titleEl.value.trim()) {
      onYtTitleInputChanged({ preserveUserFlag: true });
      return titleEl.value.trim();
    }
    const rawTxt = (
      (typeof getExportShayariText === "function" ? getExportShayariText() : "") ||
      document.getElementById("rawInput")?.value ||
      ""
    ).trim();
    const firstLine = (rawTxt.split(/\r?\n/).map(l => l.trim()).find(Boolean) || "Mehfil Voice Studio").replace(/\s+/g, " ");
    const suffix = " #Shorts";
    const maxLead = 100 - suffix.length;
    const lead = firstLine.length > maxLead ? firstLine.slice(0, maxLead).trim() : firstLine;
    const computed = lead.toLowerCase().includes("#shorts") ? lead.slice(0, 100) : `${lead}${suffix}`;
    titleEl.value = computed;
    onYtTitleInputChanged({ preserveUserFlag: true });
    return computed;
  }

  function onYtTitleInputChanged(opts = {}) {
    const titleEl = document.getElementById("ytPublishTitleInput");
    const countEl = document.getElementById("ytTitleCharCount");
    if (!titleEl) return;
    if (!opts.preserveUserFlag) {
      titleEl.dataset.userEdited = titleEl.value.trim() ? "true" : "false";
    }
    if (titleEl.value.length > 100) {
      titleEl.value = titleEl.value.slice(0, 100);
    }
    if (countEl) {
      const len = titleEl.value.length;
      countEl.textContent = `${len} / 100`;
      countEl.classList.toggle("text-red-700", len >= 95);
    }
  }

  function renderWhatsAppStatusUI() {
    const allowedOwner = Boolean(isOwnerSession);
    const configured = Boolean(allowedOwner && whatsappStatus && whatsappStatus.configured && whatsappStatus.authorized);
    const connected = Boolean(configured && whatsappStatus && whatsappStatus.connected);
    const card = document.getElementById("whatsappPublishDestCard");
    const chk = document.getElementById("publishDestWaCheckbox");
    const statusEl = document.getElementById("waPublishAccountStatus");
    const badgeEl = document.getElementById("waPublishChannelBadge");

    if (card) card.classList.toggle("hidden", !configured);
    if (!configured && chk && chk.checked) {
      chk.checked = false;
    }
    if (statusEl) {
      if (!configured) {
        statusEl.textContent = "Owner broadcast restricted";
        statusEl.className = "text-[10px] font-mono text-[#7A6858] truncate";
      } else if (connected) {
        statusEl.textContent = "✅ Owner gateway connected • 9:16 MP4 (<16 MB)";
        statusEl.className = "text-[10px] font-mono font-bold text-emerald-800 truncate";
      } else {
        statusEl.textContent = "⚠️ Channel configured (Gateway offline)";
        statusEl.className = "text-[10px] font-mono font-semibold text-amber-800 truncate";
      }
    }
    if (badgeEl) {
      badgeEl.textContent = "Owner • 9:16 MP4";
    }
    onPublishDestinationToggle({ skipUserFlag: true });
  }

  function onPublishDestinationToggle(opts = {}) {
    const igChk = document.getElementById("publishDestIgCheckbox");
    const ytChk = document.getElementById("publishDestYtCheckbox");
    const waChk = document.getElementById("publishDestWaCheckbox");
    const ytFields = document.getElementById("ytPublishFieldsWrap");
    const btn = document.getElementById("igPublishSubmitBtn");
    const btnText = document.getElementById("publishSubmitBtnText");
    if (!opts.skipUserFlag && ytChk) {
      ytUserToggledManually = true;
    }

    const useIg = Boolean(igChk && igChk.checked);
    const useYt = Boolean(ytChk && ytChk.checked);
    const useWa = Boolean(isOwnerSession && waChk && waChk.checked && whatsappStatus?.configured && whatsappStatus?.authorized);

    if (ytFields) ytFields.classList.toggle("hidden", !useYt);
    if (useYt) autoPopulateYouTubeTitle({ force: false });

    const targets = [];
    if (useIg) targets.push("Instagram");
    if (useYt) targets.push("YouTube");
    if (useWa) targets.push("WhatsApp");

    if (btnText) {
      if (targets.length === 0) btnText.textContent = "Select a Destination";
      else if (targets.length === 1) {
        btnText.textContent = useWa ? "Publish to WhatsApp Channel" : (useYt ? "Publish to YouTube Short" : "Publish to Instagram");
      } else if (targets.length === 2) {
        btnText.textContent = `Publish to ${targets[0]} & ${targets[1]}`;
      } else {
        btnText.textContent = `Publish to ${targets[0]}, ${targets[1]} & ${targets[2]}`;
      }
    }
    if (btn) btn.disabled = targets.length === 0;
  }

  function toggleIgPublishDrawer(forceOpen) {
    const drawer = document.getElementById("igPublishDrawer");
    if (!drawer) return;
    const shouldOpen = typeof forceOpen === "boolean" ? forceOpen : drawer.classList.contains("hidden");
    drawer.classList.toggle("hidden", !shouldOpen);
    if (shouldOpen) {
      const capEl = document.getElementById("igPublishCaptionInput");
      if (capEl && !capEl.value.trim()) {
        generateContentStudioCaption({ silent: true });
      }
      autoPopulateYouTubeTitle({ force: false });
      renderPublishAccountStatus();
      renderYouTubeStatusUI();
      renderWhatsAppStatusUI();
      refreshYouTubeStatus();
      if (isOwnerSession) refreshWhatsAppStatus();
    }
  }

  async function generateContentStudioCaption(opts = {}) {
    const scriptText = (typeof getExportShayariText === "function" ? getExportShayariText() : (document.getElementById("rawInput")?.value || "")).trim();
    if (!scriptText) {
      if (!opts.silent && typeof showErrorToast === "function") showErrorToast("Paste or recite a shayari first.");
      return;
    }
    const preset = document.getElementById("igPublishPresetSelect")?.value || "late_night";
    const emotion = (typeof currentEmotion !== "undefined" && currentEmotion) || "neutral";
    const poet = document.getElementById("poetHandleInput")?.value || "";
    const voiceObj = (typeof allVoices !== "undefined" ? allVoices : []).find(v => v.id === (typeof selectedVoiceId !== "undefined" ? selectedVoiceId : ""));

    try {
      const res = await fetch("/api/content/generate-caption", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          script: scriptText,
          emotion,
          voice_name: voiceObj?.name || "",
          poet_handle: poet,
          preset,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) throw new Error(data.detail || "Caption generation failed.");

      const capEl = document.getElementById("igPublishCaptionInput");
      const tagsEl = document.getElementById("igPublishHashtagsInput");
      if (capEl) capEl.value = data.caption_body || "";
      if (tagsEl) tagsEl.value = data.hashtags_str || "";
      if (!opts.silent && typeof showFavToast === "function") {
        showFavToast(`✨ Generated ${data.language} caption + ${(data.hashtags || []).length} hashtags!`, true);
      }
    } catch (err) {
      if (!opts.silent && typeof showErrorToast === "function") showErrorToast(err.message);
    }
  }

  function _extractTagsFromHashtagString(hashtagsStr) {
    const tokens = String(hashtagsStr || "")
      .split(/[\s,]+/)
      .map(s => s.replace(/^#+/, "").trim())
      .filter(Boolean);
    return tokens.length ? tokens.slice(0, 15) : ["shayari", "urdupoetry", "hindipoetry", "shorts", "mehfilvoicestudio"];
  }

  async function submitDualPublish() {
    const btn = document.getElementById("igPublishSubmitBtn");
    const statusBox = document.getElementById("igPublishProgressText");
    const resultCard = document.getElementById("igPublishResultCard");
    const igRow = document.getElementById("igPublishResultRow");
    const ytRow = document.getElementById("ytPublishResultRow");
    const waRow = document.getElementById("waPublishResultRow");
    const igBadge = document.getElementById("igResultBadge");
    const ytBadge = document.getElementById("ytResultBadge");
    const waBadge = document.getElementById("waResultBadge");
    const waMsgBadge = document.getElementById("waMessageIdBadge");
    const ytLink = document.getElementById("ytPublishViewLink");
    const ytReauthBtn = document.getElementById("ytReauthQuickBtn");

    if (resultCard) resultCard.classList.add("hidden");
    if (igRow) igRow.classList.add("hidden");
    if (ytRow) ytRow.classList.add("hidden");
    if (waRow) waRow.classList.add("hidden");
    if (waMsgBadge) {
      waMsgBadge.classList.add("hidden");
      waMsgBadge.textContent = "";
    }

    const pubIg = Boolean(document.getElementById("publishDestIgCheckbox")?.checked);
    const pubYt = Boolean(document.getElementById("publishDestYtCheckbox")?.checked);
    const pubWa = Boolean(isOwnerSession && document.getElementById("publishDestWaCheckbox")?.checked && whatsappStatus?.configured && whatsappStatus?.authorized);
    if (!pubIg && !pubYt && !pubWa) {
      if (typeof showErrorToast === "function") showErrorToast("Select Instagram Reels, YouTube Shorts, or WhatsApp Channel to publish.");
      return;
    }

    const mediaType = document.getElementById("igPublishMediaType")?.value || "REELS";
    const caption = (document.getElementById("igPublishCaptionInput")?.value || "").trim();
    const hashtags = (document.getElementById("igPublishHashtagsInput")?.value || "").trim();
    const scheduledFor = (document.getElementById("igPublishScheduleInput")?.value || "").trim();
    const ytTitle = (document.getElementById("ytPublishTitleInput")?.value || autoPopulateYouTubeTitle({ force: false })).trim();
    const ytPrivacy = (document.getElementById("ytPublishPrivacySelect")?.value || "public").trim();
    const scriptText = (typeof getExportShayariText === "function" ? getExportShayariText() : "").trim();
    const aspect = getSelectedCardAspectRatio();
    const showBadge = shouldIncludeBrandBadge();

    const needsVideoReel = pubYt || pubWa || mediaType === "REELS";
    if (needsVideoReel && !(typeof currentAudioUrl !== "undefined" && currentAudioUrl)) {
      if (typeof showErrorToast === "function") showErrorToast("Recite the shayari first so voice + BGM audio exists for the Reel / Video.");
      return;
    }

    if (pubYt && !isYouTubeConnected()) {
      if (typeof showErrorToast === "function") {
        showErrorToast("Please click 'Connect YouTube' first (or uncheck YouTube Shorts).");
      }
      return;
    }

    if (btn) btn.disabled = true;
    if (statusBox) {
      statusBox.textContent = "⏳ 1/2 Rendering 9:16 video & staging once to Cloudflare R2...";
      statusBox.classList.remove("hidden");
    }

    try {
      let stagedVideoUrl = "";
      let stagedCoverUrl = "";
      let cardFrameDataUrl = "";

      if (needsVideoReel && typeof window._ensureReelExported === "function") {
        const reelRes = await window._ensureReelExported();
        stagedVideoUrl = (reelRes && (reelRes.r2_url || reelRes.reel_url)) || "";
        stagedCoverUrl = (reelRes && (reelRes.coverUrl || reelRes.cover_r2_url || reelRes.cover_url)) || "";
      }

      if (pubIg && (!stagedVideoUrl || (mediaType === "REELS" && (!stagedCoverUrl || !/^https:\/\//i.test(stagedCoverUrl))))) {
        const W = 1080;
        const H = mediaType === "REELS" ? 1920 : (aspect === "4:5" ? 1350 : 1920);
        const offscreen = document.createElement("canvas");
        await renderSocialCardCanvas(offscreen, W, H, mediaType === "REELS" ? "reel" : "card");
        cardFrameDataUrl = typeof window._canvasToJpegDataUrl === "function"
          ? await window._canvasToJpegDataUrl(offscreen, 0.92)
          : offscreen.toDataURL("image/jpeg", 0.92);
      }

      if (statusBox) {
        const targets = [
          pubIg ? "Instagram Reels" : "",
          pubYt ? "YouTube Shorts" : "",
          pubWa ? "WhatsApp Channel" : "",
        ].filter(Boolean).join(" • ");
        statusBox.textContent = `📤 2/2 Publishing concurrently to ${targets}...`;
      }

      const publishJobs = [];

      if (pubIg) {
        const igPayload = {
          media_type: mediaType,
          aspect_ratio: aspect,
          include_waveform: document.getElementById("reelWaveformToggle")?.checked ?? true,
          accent_color: typeof getActiveAccentHex === "function" ? getActiveAccentHex() : "#9A3412",
          caption,
          hashtags,
          script_text: scriptText,
          title: (scriptText.split("\n")[0] || "Mehfil Kalam").slice(0, 60),
          scheduled_for: scheduledFor,
          show_brand_badge: showBadge,
        };
        if (mediaType === "REELS" && stagedVideoUrl) {
          igPayload.media_url = stagedVideoUrl;
          if (stagedCoverUrl && /^https:\/\//i.test(stagedCoverUrl)) {
            igPayload.cover_url = stagedCoverUrl;
            igPayload.coverUrl = stagedCoverUrl;
          } else if (cardFrameDataUrl) {
            igPayload.frame_data_url = cardFrameDataUrl;
          }
        } else if (cardFrameDataUrl) {
          igPayload.frame_data_url = cardFrameDataUrl;
          if (mediaType === "REELS") igPayload.audio_url = currentAudioUrl;
        }

        publishJobs.push({
          platform: "instagram",
          promise: fetch("/api/instagram/publish", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(igPayload),
          }).then(async (res) => {
            const data = await res.json().catch(() => ({}));
            if (!res.ok || !data.success) {
              const err = new Error(data.detail || `Instagram failed (HTTP ${res.status})`);
              err.status = res.status;
              throw err;
            }
            return data;
          }),
        });
      }

      if (pubYt) {
        const ytDescription = [caption, hashtags, "#Shorts"].filter(Boolean).join("\n\n");
        const ytPayload = {
          videoUrl: stagedVideoUrl,
          title: ytTitle,
          description: ytDescription,
          tags: _extractTagsFromHashtagString(hashtags),
          privacyStatus: ytPrivacy,
          script_text: scriptText,
        };
        publishJobs.push({
          platform: "youtube",
          promise: fetch("/api/youtube/publish", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(ytPayload),
          }).then(async (res) => {
            const data = await res.json().catch(() => ({}));
            if (!res.ok || (!data.ok && !data.success)) {
              const err = new Error(data.detail || `YouTube failed (HTTP ${res.status})`);
              err.status = res.status;
              err.code = data.code || "";
              throw err;
            }
            return data;
          }),
        });
      }

      if (pubWa) {
        const waCaptionParts = [];
        if (caption) waCaptionParts.push(caption);
        if (hashtags) waCaptionParts.push(hashtags);
        if (!caption && scriptText) waCaptionParts.push(scriptText.slice(0, 600));
        waCaptionParts.push("🎙️ Mehfil Voice Studio • https://mehfilvoicestudio.com");
        const waPayload = {
          videoUrl: stagedVideoUrl,
          caption: waCaptionParts.filter(Boolean).join("\n\n"),
          script_text: scriptText,
          title: (scriptText.split("\n")[0] || "Mehfil Kalam").slice(0, 60),
        };
        publishJobs.push({
          platform: "whatsapp",
          promise: fetch("/api/whatsapp/publish", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(waPayload),
          }).then(async (res) => {
            const data = await res.json().catch(() => ({}));
            if (!res.ok || (!data.ok && !data.success)) {
              const err = new Error(data.detail || `WhatsApp failed (HTTP ${res.status})`);
              err.status = res.status;
              err.code = data.code || "";
              throw err;
            }
            return data;
          }),
        });
      }

      const settled = await Promise.allSettled(publishJobs.map(j => j.promise));
      let successCount = 0;
      let failCount = 0;

      settled.forEach((resItem, idx) => {
        const plat = publishJobs[idx].platform;
        if (plat === "instagram") {
          if (igRow) igRow.classList.remove("hidden");
          if (resItem.status === "fulfilled") {
            successCount += 1;
            const data = resItem.value;
            if (igBadge) {
              igBadge.textContent = data.mode === "scheduled" ? `🗓️ Scheduled on Instagram (${scheduledFor})` : "🎉 Published live on Instagram!";
              igBadge.className = "text-xs font-mono font-bold text-emerald-900";
            }
            const viewLink = document.getElementById("igPublishViewLink");
            const waLink = document.getElementById("igPublishWaLink");
            const waCopyBtn = document.getElementById("igPublishCopyWaBtn");
            if (viewLink) {
              viewLink.classList.remove("hidden");
              viewLink.href = data.permalink || "https://www.instagram.com/mehfilvoicestudio/";
              viewLink.textContent = data.mode === "scheduled" ? "📁 View Staged Media" : "🔗 View on Instagram";
              if (data.mode === "scheduled" && data.media_url) viewLink.href = data.media_url;
            }
            if (waLink) {
              waLink.classList.remove("hidden");
              waLink.href = data.whatsapp_share_url || "https://wa.me/";
            }
            if (waCopyBtn) {
              waCopyBtn.classList.remove("hidden");
              waCopyBtn.dataset.waText = data.whatsapp_status_text || caption;
            }
          } else {
            failCount += 1;
            const msg = resItem.reason?.message || "Instagram publish failed.";
            if (igBadge) {
              igBadge.textContent = `⚠️ Instagram: ${msg}`;
              igBadge.className = "text-xs font-mono font-bold text-red-700";
            }
            document.getElementById("igPublishViewLink")?.classList.add("hidden");
            document.getElementById("igPublishWaLink")?.classList.add("hidden");
            document.getElementById("igPublishCopyWaBtn")?.classList.add("hidden");
            if (resItem.reason?.status === 401) {
              handleMehfilAuthOrQuotaError(401, msg);
            }
          }
        } else if (plat === "youtube") {
          if (ytRow) ytRow.classList.remove("hidden");
          if (resItem.status === "fulfilled") {
            successCount += 1;
            const data = resItem.value;
            if (ytBadge) {
              ytBadge.textContent = `🎉 YouTube Short uploaded (${data.privacyStatus || ytPrivacy})!`;
              ytBadge.className = "text-xs font-mono font-bold text-emerald-900";
            }
            if (ytLink) {
              ytLink.classList.remove("hidden");
              ytLink.href = data.shortsUrl || `https://youtube.com/shorts/${data.videoId || ""}`;
            }
            if (ytReauthBtn) ytReauthBtn.classList.add("hidden");
          } else {
            failCount += 1;
            const msg = resItem.reason?.message || "YouTube publish failed.";
            const isReauth = resItem.reason?.code === "REAUTH_REQUIRED" || resItem.reason?.status === 401;
            if (ytBadge) {
              ytBadge.textContent = `⚠️ YouTube: ${msg}`;
              ytBadge.className = "text-xs font-mono font-bold text-red-700";
            }
            if (ytLink) ytLink.classList.add("hidden");
            if (ytReauthBtn) ytReauthBtn.classList.toggle("hidden", !isReauth);
          }
        } else if (plat === "whatsapp") {
          if (waRow) waRow.classList.remove("hidden");
          if (resItem.status === "fulfilled") {
            successCount += 1;
            const data = resItem.value;
            if (waBadge) {
              waBadge.textContent = "🎉 Broadcasted to WhatsApp Channel!";
              waBadge.className = "text-xs font-mono font-bold text-emerald-900";
            }
            if (waMsgBadge) {
              waMsgBadge.textContent = data.messageId ? `ID: ${data.messageId}` : "Broadcast sent";
              waMsgBadge.classList.remove("hidden");
            }
          } else {
            failCount += 1;
            const msg = resItem.reason?.message || "WhatsApp publish failed.";
            if (waBadge) {
              waBadge.textContent = `⚠️ WhatsApp: ${msg}`;
              waBadge.className = "text-xs font-mono font-bold text-red-700";
            }
            if (waMsgBadge) waMsgBadge.classList.add("hidden");
            if (resItem.reason?.status === 401) {
              handleMehfilAuthOrQuotaError(401, msg);
            }
          }
        }
      });

      if (resultCard) resultCard.classList.remove("hidden");
      if (statusBox) {
        if (successCount > 0 && failCount === 0) {
          statusBox.textContent = successCount > 1
            ? `✅ Published cleanly across all ${successCount} selected platforms!`
            : "✅ Published cleanly to selected platform!";
        } else if (successCount > 0) {
          statusBox.textContent = "⚠️ Completed with partial success — check status badges below.";
        } else {
          statusBox.textContent = "⚠️ Publish failed — check details below.";
        }
      }

      await refreshSaasSession();
      if (successCount > 0 && typeof showFavToast === "function") {
        showFavToast(
          successCount > 1 ? `🚀 Published live to ${successCount} platforms!` : "🚀 Publish completed!",
          true
        );
      } else if (failCount > 0 && successCount === 0 && typeof showErrorToast === "function") {
        showErrorToast("Publish did not succeed. Review status details below.");
      }
    } catch (err) {
      if (statusBox) {
        statusBox.textContent = `⚠️ ${err.message || "Publish failed."}`;
      }
      if (typeof showErrorToast === "function") showErrorToast(err.message || "Publish failed.");
    } finally {
      if (btn) onPublishDestinationToggle({ skipUserFlag: true });
    }
  }

  function copyPublishedWhatsAppStatus() {
    const btn = document.getElementById("igPublishCopyWaBtn");
    const txt = btn?.dataset?.waText || "";
    if (!txt) return;
    navigator.clipboard?.writeText(txt).then(() => {
      if (typeof showFavToast === "function") showFavToast("📋 Copied WhatsApp Status / Channel caption!", true);
    }).catch(() => {});
  }

  // Expose cleanly for HTML onclicks & app.js hooks
  window.initSaasStudio = initSaasStudio;
  window.refreshSaasSession = refreshSaasSession;
  window.getSaasAuthHeaders = getAuthHeaders;
  window.isCreatorSignedIn = isCreatorSignedIn;
  window.shouldIncludeBrandBadge = shouldIncludeBrandBadge;
  window.shouldApplyFreeWatermark = shouldApplyFreeWatermark;
  window.onBrandBadgeToggleChange = onBrandBadgeToggleChange;
  window.getSelectedCardAspectRatio = getSelectedCardAspectRatio;
  window.setCardAspectRatio = setCardAspectRatio;
  window.openStarterKalamDialog = openStarterKalamDialog;
  window.closeStarterKalamDialog = closeStarterKalamDialog;
  window.loadStarterKalamIntoStage = loadStarterKalamIntoStage;
  window.openCreatorAccountDialog = openCreatorAccountDialog;
  window.closeCreatorAccountDialog = closeCreatorAccountDialog;
  window.startInstagramLogin = startInstagramLogin;
  window.signOutStudioAuth = signOutStudioAuth;
  window.deleteMyAccountData = deleteMyAccountData;
  window.handleMehfilAuthOrQuotaError = handleMehfilAuthOrQuotaError;
  window.toggleIgPublishDrawer = toggleIgPublishDrawer;
  window.generateContentStudioCaption = generateContentStudioCaption;
  window.submitPublishToInstagram = submitDualPublish;
  window.submitDualPublish = submitDualPublish;
  window.refreshYouTubeStatus = refreshYouTubeStatus;
  window.refreshWhatsAppStatus = refreshWhatsAppStatus;
  window.isYouTubeConnected = isYouTubeConnected;
  window.startYouTubeLogin = startYouTubeLogin;
  window.disconnectYouTube = disconnectYouTube;
  window.connectOrDisconnectYouTube = connectOrDisconnectYouTube;
  window.onPublishDestinationToggle = onPublishDestinationToggle;
  window.onYtTitleInputChanged = onYtTitleInputChanged;
  window.autoPopulateYouTubeTitle = autoPopulateYouTubeTitle;
  window.copyPublishedWhatsAppStatus = copyPublishedWhatsAppStatus;
  window.copyPublishedWhatsAppStatus = copyPublishedWhatsAppStatus;
})();
