/* Mehfil Voice Studio — Illuminated Parchment Sign-In & 4-Platform Publish Controller */
(function () {
  "use strict";

  let authState = {
    authenticated: false,
    isOwner: false,
    user: null,
    youtube: { connected: false, configured: false },
    whatsapp: { configured: false, authorized: false, connected: false },
    facebook: { connected: false, page_name: "" },
  };
  let customBgDataUrl = "";

  const $ = (id) => document.getElementById(id);

  function getActivePoemText() {
    const el = $("rawInput") || $("scriptInput") || $("shayariInput") || $("poetryInput");
    return el ? String(el.value || "").trim() : "";
  }

  function getActiveAudioUrl() {
    const audio = $("audioPlayer");
    if (!audio) return "";
    const raw = audio.getAttribute("src") || audio.currentSrc || "";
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

  function syncUiFromAuthState() {
    const headerAuth = $("headerAuthBtn");
    const headerLabel = $("headerAuthLabel");
    const subtitle = $("publishAccountSubtitle");
    const signOutBtn = $("publishSignOutBtn");

    if (authState.authenticated && authState.user) {
      const handle = authState.user.ig_username ? `@${authState.user.ig_username}` : (authState.user.full_name || "Signed in");
      if (headerAuth) {
        headerAuth.href = "#publish";
        headerAuth.title = `Signed in as ${handle}`;
      }
      if (headerLabel) headerLabel.textContent = handle;
      if (subtitle) subtitle.textContent = authState.isOwner ? `${handle} · Owner Studio Access` : `Signed in as ${handle}`;
      if (signOutBtn) signOutBtn.classList.remove("hidden");
    } else {
      if (headerAuth) {
        headerAuth.href = "/api/auth/instagram/login";
        headerAuth.title = "Sign in with Instagram";
      }
      if (headerLabel) headerLabel.textContent = "Sign in";
      if (subtitle) subtitle.textContent = "Sign in with Instagram to publish directly";
      if (signOutBtn) signOutBtn.classList.add("hidden");
    }

    // Instagram
    const igConnected = Boolean(authState.authenticated && authState.user?.ig_username);
    const igStatus = $("pubIgStatus");
    const igLink = $("pubIgConnectLink");
    const igChk = $("pubDestIg");
    if (igStatus) igStatus.textContent = igConnected ? `@${authState.user.ig_username}` : "Not signed in";
    if (igLink) igLink.classList.toggle("hidden", igConnected);
    if (igChk) {
      igChk.disabled = !igConnected;
      if (!igConnected) igChk.checked = false;
    }

    // YouTube
    const ytConnected = Boolean(authState.youtube?.connected);
    const ytStatus = $("pubYtStatus");
    const ytLink = $("pubYtConnectLink");
    const ytDisc = $("pubYtDisconnectBtn");
    const ytChk = $("pubDestYt");
    if (ytStatus) ytStatus.textContent = ytConnected ? (authState.youtube.channelTitle || authState.youtube.channel_title || "Connected") : "Not connected";
    if (ytLink) ytLink.classList.toggle("hidden", ytConnected);
    if (ytDisc) ytDisc.classList.toggle("hidden", !ytConnected);
    if (ytChk) {
      ytChk.disabled = !ytConnected;
      if (!ytConnected) ytChk.checked = false;
    }

    // WhatsApp Channel (Owner-only backend lock; always show clear status in UI without leaking JID/token)
    const waCard = $("pubWaCard");
    const waChk = $("pubDestWa");
    const waStatus = $("pubWaStatus");
    const waConfigured = Boolean(authState.whatsapp?.configured);
    const waAuthorized = Boolean(authState.isOwner && authState.whatsapp?.authorized);
    const waConnected = Boolean(authState.whatsapp?.connected);
    const waReady = Boolean(waAuthorized && waConfigured);

    if (waCard) waCard.classList.remove("hidden");
    if (waChk) {
      waChk.disabled = !waReady;
      if (!waReady) waChk.checked = false;
    }
    if (waStatus) {
      if (waReady && waConnected) {
        waStatus.textContent = "Channel broadcast ready";
      } else if (waReady) {
        waStatus.textContent = "Configured (gateway offline / check Whapi)";
      } else if (authState.isOwner && !waConfigured) {
        const missing = Array.isArray(authState.whatsapp?.missing_keys) ? authState.whatsapp.missing_keys : [];
        waStatus.textContent = missing.length
          ? `Missing on Vercel: ${missing.join(", ")}`
          : "Missing WhatsApp env vars on Vercel";
      } else if (authState.authenticated) {
        waStatus.textContent = "Owner Instagram account required";
      } else {
        waStatus.textContent = "Sign in with owner Instagram to unlock";
      }
    }

    // Facebook Page (Owner-only when linked)
    const fbReady = Boolean(authState.isOwner && authState.facebook?.connected);
    const fbCard = $("pubFbCard");
    const fbStatus = $("pubFbStatus");
    const fbChk = $("pubDestFb");
    if (fbCard) fbCard.classList.toggle("hidden", !fbReady);
    if (fbStatus && fbReady) fbStatus.textContent = authState.facebook.page_name || "Connected Page";
    if (fbChk && !fbReady) fbChk.checked = false;

    updateSubmitButtonLabel();
  }

  async function refreshAuthStatus() {
    try {
      const res = await fetch("/api/auth/me", { credentials: "same-origin", cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      authState.authenticated = Boolean(data.authenticated);
      authState.isOwner = Boolean(data.isOwner);
      authState.user = data.user || null;
      authState.youtube = data.youtube || { connected: false };
      authState.whatsapp = data.saas?.whatsapp || { configured: false, authorized: false };

      if (authState.isOwner) {
        const [waRes, fbRes] = await Promise.allSettled([
          fetch("/api/whatsapp/status", { credentials: "same-origin", cache: "no-store" }),
          fetch("/api/facebook/status", { credentials: "same-origin", cache: "no-store" }),
        ]);
        if (waRes.status === "fulfilled" && waRes.value.ok) {
          authState.whatsapp = await waRes.value.json();
        }
        if (fbRes.status === "fulfilled" && fbRes.value.ok) {
          authState.facebook = await fbRes.value.json();
        }
      }
      syncUiFromAuthState();
    } catch {
      /* offline or local without auth */
    }
  }

  function prefillFromPoem() {
    const poem = getActivePoemText();
    const captionEl = $("pubCaption");
    if (captionEl && !captionEl.value.trim() && poem) {
      captionEl.value = `${poem}\n\n#shayari #urdupoetry #hindipoetry #mehfilvoicestudio`;
    }
    const ytTitleEl = $("pubYtTitle");
    if (ytTitleEl && !ytTitleEl.value.trim() && poem) {
      const firstLine = poem.split(/\r?\n/).find((l) => l.trim()) || "Mehfil Shayari";
      const suffix = " #Shorts";
      const trimmed = firstLine.trim().slice(0, 100 - suffix.length).trim();
      ytTitleEl.value = `${trimmed}${suffix}`;
      updateYtTitleCount();
    }
    const audioHint = $("pubAudioHint");
    if (audioHint) audioHint.classList.toggle("hidden", Boolean(getActiveAudioUrl()));
  }

  async function renderBrightCardFrame916() {
    const W = 1080;
    const H = 1920;
    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext("2d");

    if (document.fonts && document.fonts.ready) {
      try { await document.fonts.ready; } catch {}
    }

    // Solid warm parchment base so Frame 0 is NEVER dark/transparent
    const grad = ctx.createLinearGradient(0, 0, 0, H);
    grad.addColorStop(0, "#FAF1DF");
    grad.addColorStop(0.5, "#F2E2C4");
    grad.addColorStop(1, "#E8D1AB");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    // Optional uploaded EXIF-stripped background image (cover fill 9:16)
    let hasDarkBg = false;
    if (customBgDataUrl) {
      const img = new Image();
      img.src = customBgDataUrl;
      await img.decode();
      const scale = Math.max(W / img.width, H / img.height);
      const dw = img.width * scale;
      const dh = img.height * scale;
      ctx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);
      // Soft readability veil
      ctx.fillStyle = "rgba(25, 16, 11, 0.42)";
      ctx.fillRect(0, 0, W, H);
      hasDarkBg = true;
    } else {
      // Ornamental double gold border inside safe zone
      ctx.strokeStyle = "rgba(174, 114, 40, 0.52)";
      ctx.lineWidth = 4;
      ctx.strokeRect(86, 140, W - 172, H - 280);
      ctx.strokeStyle = "rgba(140, 53, 21, 0.28)";
      ctx.lineWidth = 2;
      ctx.strokeRect(102, 156, W - 204, H - 312);
    }

    // Poem text centered inside IG 3:4 & Story safe margins (12% sides, 18% top/bottom)
    const poem = getActivePoemText() || "ख़ामोशी में भी इक ग़ज़ल छुपी होती है,\nमगर दर्द-ए-दिल से शब-ए-ग़म सजी होती है।";
    const lines = poem.split(/\r?\n/).filter((l) => l.trim().length > 0);
    const maxW = W * 0.76;
    const fontSize = lines.length > 6 ? 44 : (lines.length > 4 ? 52 : 60);
    const lineHeight = Math.round(fontSize * 1.65);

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
    let y = (H / 2) - (totalH / 2) + (lineHeight / 2) - 40;
    for (const line of wrapped) {
      ctx.fillText(line, W / 2, y, maxW);
      y += lineHeight;
    }

    // Subtle @mehfilvoicestudio watermark at bottom safe edge
    ctx.font = `600 30px Georgia, serif`;
    ctx.fillStyle = hasDarkBg ? "rgba(255, 253, 248, 0.85)" : "rgba(140, 53, 21, 0.78)";
    ctx.fillText("@mehfilvoicestudio", W / 2, H - 300);

    return canvas.toDataURL("image/jpeg", 0.92);
  }

  function appendStatus(label, ok, message, url) {
    const box = $("pubStatusBox");
    if (!box) return;
    box.classList.remove("hidden");
    const row = document.createElement("div");
    row.className = `px-2.5 py-1.5 rounded-lg border ${ok ? "bg-emerald-50 border-emerald-300 text-emerald-900" : "bg-red-50 border-red-300 text-red-900"} flex items-center justify-between gap-2 flex-wrap`;
    const linkHtml = url ? ` <a href="${escapeHtml(url)}" target="_blank" rel="noopener" class="underline font-bold">Open ↗</a>` : "";
    row.innerHTML = `<span class="font-bold">${ok ? "✅" : "⚠️"} ${escapeHtml(label)}</span><span class="truncate">${escapeHtml(message)}${linkHtml}</span>`;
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
      const caption = ($("pubCaption")?.value || "").trim();
      const poem = getActivePoemText();
      const audioUrl = getActiveAudioUrl();
      const needsVideo = ig || yt || fb || (wa && $("pubWaFormat")?.value !== "status_image_and_text");

      setProgress("Rendering bright Frame 0 (9:16) & staging on Cloudflare R2…");
      const frameDataUrl = await renderBrightCardFrame916();

      let videoUrl = "";
      let coverUrl = "";
      if (needsVideo) {
        if (!audioUrl) {
          throw new Error("Please recite your poem first before publishing a video Reel/Short.");
        }
        const renderRes = await fetch("/api/export/reel", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            frame_data_url: frameDataUrl,
            audio_url: audioUrl,
            accent_color: "#8C3515",
            include_waveform: true,
          }),
        });
        const renderData = await renderRes.json().catch(() => ({}));
        if (!renderRes.ok || !renderData.success) {
          throw new Error(renderData.detail || `Reel render failed (HTTP ${renderRes.status})`);
        }
        videoUrl = renderData.r2_url || renderData.reel_url || "";
        coverUrl = renderData.cover_url || "";
      }

      if (!coverUrl && (wa || !videoUrl)) {
        const cardRes = await fetch("/api/media/stage-card", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            frame_data_url: frameDataUrl,
            aspect_ratio: "9:16",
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
            }),
          }).then(async (r) => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) })),
        });
      }
      if (yt) {
        tasks.push({
          label: "YouTube Shorts",
          promise: fetch("/api/youtube/publish", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              videoUrl,
              title: ($("pubYtTitle")?.value || "Mehfil Shayari #Shorts").trim(),
              description: caption,
              privacyStatus: $("pubYtPrivacy")?.value || "public",
              format: "shorts",
              script_text: poem,
            }),
          }).then(async (r) => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) })),
        });
      }
      if (wa) {
        const waFmt = $("pubWaFormat")?.value || "status_image_and_text";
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
              statusText: poem,
              script_text: poem,
            }),
          }).then(async (r) => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) })),
        });
      }
      if (fb) {
        tasks.push({
          label: "Facebook Page",
          promise: fetch("/api/facebook/publish", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              media_type: "REELS",
              media_url: videoUrl,
              caption,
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
          appendStatus(label, true, "Published!", link);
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

  function openPublishDialog() {
    const dlg = $("publishDialog");
    if (!dlg) return;
    prefillFromPoem();
    if (typeof dlg.showModal === "function") dlg.showModal();
    else dlg.setAttribute("open", "");
    refreshAuthStatus();
  }

  function bindEvents() {
    $("headerPublishBtn")?.addEventListener("click", openPublishDialog);
    $("publishCloseBtn")?.addEventListener("click", () => $("publishDialog")?.close());
    $("headerAuthBtn")?.addEventListener("click", (ev) => {
      if (authState.authenticated) {
        ev.preventDefault();
        openPublishDialog();
      }
    });

    ["pubDestIg", "pubDestYt", "pubDestWa", "pubDestFb"].forEach((id) => {
      $(id)?.addEventListener("change", updateSubmitButtonLabel);
    });
    $("pubYtTitle")?.addEventListener("input", updateYtTitleCount);
    $("pubSubmitBtn")?.addEventListener("click", handlePublish);

    $("pubDownloadCardBtn")?.addEventListener("click", async () => {
      const url = await renderBrightCardFrame916();
      const a = document.createElement("a");
      a.href = url;
      a.download = "mehfil_9x16_card.jpg";
      a.click();
    });

    $("pubCardBgInput")?.addEventListener("change", async (ev) => {
      const file = ev.target.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = async () => {
        // Re-encode via canvas to strip EXIF/GPS metadata immediately in the browser
        try {
          const img = new Image();
          img.src = String(reader.result);
          await img.decode();
          const c = document.createElement("canvas");
          c.width = Math.min(1440, img.width);
          c.height = Math.round(img.height * (c.width / img.width));
          c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
          customBgDataUrl = c.toDataURL("image/jpeg", 0.9);
          $("pubCardBgPreviewRow")?.classList.remove("hidden");
        } catch {
          customBgDataUrl = "";
        }
      };
      reader.readAsDataURL(file);
    });

    $("pubCardBgClearBtn")?.addEventListener("click", () => {
      customBgDataUrl = "";
      const inp = $("pubCardBgInput");
      if (inp) inp.value = "";
      $("pubCardBgPreviewRow")?.classList.add("hidden");
    });

    $("pubYtDisconnectBtn")?.addEventListener("click", async () => {
      await fetch("/api/auth/youtube/disconnect", { method: "POST", credentials: "same-origin" });
      refreshAuthStatus();
    });

    $("publishSignOutBtn")?.addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
      refreshAuthStatus();
    });

    // Auto-open dialog after OAuth redirect back from Instagram/YouTube
    const params = new URLSearchParams(window.location.search);
    if (params.has("ig_connected") || params.has("yt_connected") || params.has("ig_error") || params.has("yt_error")) {
      openPublishDialog();
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    refreshAuthStatus();
  });
})();
