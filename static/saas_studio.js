// ============================================================================
// Mehfil Voice Studio - 100% Free Creator Access + Sign in with Instagram
// ============================================================================
(function () {
  "use strict";

  let saasConfig = null;
  let currentCreator = null;
  let currentQuota = null;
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
    if (igLoginOk || igErr) {
      try {
        qs.delete("ig_login");
        qs.delete("ig_auth_error");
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
    if (igErr) {
      setTimeout(() => {
        openCreatorAccountDialog(igErr);
      }, 300);
    }
  }

  async function initSaasStudio(serverSaasCfg) {
    if (serverSaasCfg) saasConfig = serverSaasCfg;
    await refreshSaasSession();
    _parseInstagramAuthRedirectParams();
  }

  async function refreshSaasSession() {
    try {
      const res = await fetch("/api/auth/me", { credentials: "same-origin" });
      if (!res.ok) return;
      const data = await res.json();
      if (data.saas) saasConfig = data.saas;
      currentCreator = data.authenticated ? (data.user || null) : null;
      currentQuota = data.daily_usage || null;
      renderNavbarCreatorState();
      renderPublishAccountStatus();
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
    if (!pill) return;
    if (isCreatorSignedIn() && currentCreator.ig_connected) {
      const handle = (currentCreator.ig_username || "mehfilvoicestudio").replace(/^@/, "");
      pill.textContent = `✅ Publishing as @${handle} (Free Forever)`;
      pill.className = "text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-emerald-700/10 border border-emerald-700/35 text-emerald-800 cursor-pointer";
    } else if (isCreatorSignedIn()) {
      pill.textContent = "📸 Link Creator Instagram to publish live";
      pill.className = "text-[10px] font-mono font-semibold px-2 py-0.5 rounded bg-[#B45309]/10 border border-[#B45309]/35 text-[#9A3412] cursor-pointer";
    } else {
      pill.textContent = "📸 Continue with Instagram to Publish";
      pill.className = "text-[10px] font-mono font-semibold px-2 py-0.5 rounded bg-[#B45309]/10 border border-[#B45309]/35 text-[#9A3412] cursor-pointer";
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

  async function signOutStudioAuth() {
    try {
      await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
    } catch (e) {}
    currentCreator = null;
    await refreshSaasSession();
    if (typeof showFavToast === "function") showFavToast("Signed out of Instagram creator session.", false);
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
  // Publish to Instagram Drawer + Caption Generator + WhatsApp Share
  // --------------------------------------------------------------------------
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
      renderPublishAccountStatus();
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

  async function submitPublishToInstagram() {
    const btn = document.getElementById("igPublishSubmitBtn");
    const statusBox = document.getElementById("igPublishProgressText");
    const resultCard = document.getElementById("igPublishResultCard");
    if (resultCard) resultCard.classList.add("hidden");

    const mediaType = document.getElementById("igPublishMediaType")?.value || "REELS";
    const caption = (document.getElementById("igPublishCaptionInput")?.value || "").trim();
    const hashtags = (document.getElementById("igPublishHashtagsInput")?.value || "").trim();
    const scheduledFor = (document.getElementById("igPublishScheduleInput")?.value || "").trim();
    const scriptText = (typeof getExportShayariText === "function" ? getExportShayariText() : "").trim();
    const aspect = getSelectedCardAspectRatio();
    const showBadge = shouldIncludeBrandBadge();

    if (mediaType === "REELS" && !(typeof currentAudioUrl !== "undefined" && currentAudioUrl)) {
      if (typeof showErrorToast === "function") showErrorToast("Recite the shayari first so voice + BGM audio exists for the Reel.");
      return;
    }

    if (btn) btn.disabled = true;
    if (statusBox) {
      statusBox.textContent = "⏳ 1/3 Rendering canvas & staging to Cloudflare R2...";
      statusBox.classList.remove("hidden");
    }

    try {
      const payload = {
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

      let stagedReelUrl = "";
      if (mediaType === "REELS" && typeof window._ensureReelExported === "function") {
        if (statusBox) {
          statusBox.textContent = "⏳ 1/3 Rendering HD Reel & staging to Cloudflare R2...";
          statusBox.classList.remove("hidden");
        }
        const reelRes = await window._ensureReelExported();
        const candidateUrl = (reelRes && (reelRes.r2_url || reelRes.reel_url)) || "";
        if (reelRes && reelRes.public_https_ready && candidateUrl.startsWith("https://")) {
          stagedReelUrl = candidateUrl;
        }
      }

      if (stagedReelUrl) {
        payload.media_url = stagedReelUrl;
      } else {
        const W = 1080;
        const H = mediaType === "REELS" ? 1920 : (aspect === "4:5" ? 1350 : 1920);
        const offscreen = document.createElement("canvas");
        await renderSocialCardCanvas(offscreen, W, H, mediaType === "REELS" ? "reel" : "card");
        payload.frame_data_url = offscreen.toDataURL("image/jpeg", 0.92);
        if (mediaType === "REELS") {
          payload.audio_url = currentAudioUrl;
        }
      }

      if (statusBox) {
        statusBox.textContent = scheduledFor
          ? "🗓️ Saving scheduled post & staging media..."
          : "📤 2/3 Pushing to Instagram & polling processing status...";
      }

      const res = await fetch("/api/instagram/publish", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        handleMehfilAuthOrQuotaError(res.status, data.detail);
        throw new Error(data.detail || `Publish failed (HTTP ${res.status})`);
      }

      if (statusBox) {
        statusBox.textContent = data.mode === "scheduled"
          ? `✅ Scheduled for ${scheduledFor}`
          : `✅ Published live to Instagram!`;
      }

      const viewLink = document.getElementById("igPublishViewLink");
      const waLink = document.getElementById("igPublishWaLink");
      const waCopyBtn = document.getElementById("igPublishCopyWaBtn");
      if (viewLink) {
        viewLink.href = data.permalink || "https://www.instagram.com/mehfilvoicestudio/";
        viewLink.textContent = data.mode === "scheduled" ? "📁 View Staged Media" : "🔗 View on Instagram";
        if (data.mode === "scheduled" && data.media_url) viewLink.href = data.media_url;
      }
      if (waLink) waLink.href = data.whatsapp_share_url || "https://wa.me/";
      if (waCopyBtn) waCopyBtn.dataset.waText = data.whatsapp_status_text || caption;
      if (resultCard) resultCard.classList.remove("hidden");

      await refreshSaasSession();
      if (typeof showFavToast === "function") {
        showFavToast(data.mode === "scheduled" ? "🗓️ Post scheduled & media staged!" : "🚀 Published to Instagram!", true);
      }
    } catch (err) {
      if (statusBox) {
        statusBox.textContent = `⚠️ ${err.message || "Publish failed."}`;
      }
      if (typeof showErrorToast === "function") showErrorToast(err.message || "Publish failed.");
    } finally {
      if (btn) btn.disabled = false;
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
  window.handleMehfilAuthOrQuotaError = handleMehfilAuthOrQuotaError;
  window.toggleIgPublishDrawer = toggleIgPublishDrawer;
  window.generateContentStudioCaption = generateContentStudioCaption;
  window.submitPublishToInstagram = submitPublishToInstagram;
  window.copyPublishedWhatsAppStatus = copyPublishedWhatsAppStatus;
})();
