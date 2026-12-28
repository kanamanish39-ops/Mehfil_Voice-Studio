/* global window, document, navigator, fetch, Image, File, FileReader, URL, attachDialogBehavior, showFavToast */
"use strict";

/**
 * Mehfil Voice Studio — Visual Post Studio (AI Literary Art Director + Dual Zero-Cost Fallback)
 * Renders high-DPI 1080px social posts & stories across Devanagari Hindi, RTL Urdu Nastaliq,
 * and Hinglish/English calligraphy, backed by quota-guarded Cloudflare Workers AI OR instant
 * personal photo upload & Canva / Adobe Express transparent overlay exports.
 */
(function initMehfilInstaCardModule() {
  const CARD_DIMENSIONS = {
    "1:1": [1080, 1080],
    "4:5": [1080, 1350],
    "9:16": [1080, 1920],
  };

  const FRAME_OPTIONS = new Set([
    "minimal-hairline",
    "mughal-filigree",
    "art-deco-brass",
    "ink-wash",
    "none",
  ]);

  const DEFAULT_POEM =
    "ख़ामोशी में भी इक ग़ज़ल छिपी होती है,\nदर्द-ए-दिल से ही शब-ए-ग़म सजी होती है।";

  const state = {
    activeTab: "ai", // "ai" | "fallback"
    aspectRatio: "1:1",
    slideCount: 1,
    activeSlideIndex: 0,
    frameStyle: "minimal-hairline",
    includeCredit: true,
    penName: "",
    moodHint: "",
    transparentInkMode: "dark", // "dark" | "light"
    photoScrimMode: "dark", // "dark" | "parchment"
    previewTransparent: false,
    isDirecting: false,
    isRenderingScene: false,
    directorRationale: "",
    directorModel: "",
    imageModel: "",
    visualMedium: "",
    diagnosticCode: "",
    diagnosticHint: "",
    fallbackReason: "",
    templateSearchQuery: "minimalist warm parchment vintage poetry",
    canvaUrl: "https://www.canva.com/templates/?query=minimalist+warm+parchment+vintage+poetry",
    adobeUrl: "https://new.express.adobe.com/search?q=minimalist+warm+parchment+vintage+poetry",
    dominantPalette: { bg_hex: "#2B1B11", accent_hex: "#D4A373", text_hex: "#F7EFE1" },
    quota: null,
    configured: false,
    scenes: [
      {
        scene_index: 1,
        poem_line: DEFAULT_POEM,
        flux_prompt: "",
        text_zone: "center",
        suggested_tint: "warm-amber",
        image_data_url: "",
        loadedImage: null,
      },
    ],
    uploadedPhotoUrl: "",
    uploadedPhotoImg: null,
    lastSeedSignature: "",
    renderSeq: 0,
  };

  const LOCAL_QUERY_RULES = [
    [["रेगिस्तान", "रेत", "क़ाफ़िला", "सहरा", "sahara", "qafila", "desert", "dune", "صحرا", "ریت"], "minimalist golden desert dunes dusk quote"],
    [["शमा", "चिराग़", "चिराग", "चराग़", "दिया", "chirag", "shama", "diya", "lamp", "candle", "شمع", "چراغ"], "vintage brass oil lamp warm dark minimal"],
    [["चाँद", "चांद", "महताब", "शब", "chand", "shab", "moon", "night", "stars", "چاند", "شب"], "editorial midnight moonlit arch literary quote"],
    [["समंदर", "साहिल", "कश्ती", "दरिया", "samandar", "sahil", "kashti", "ocean", "sea", "سمندر", "کشتی"], "moody calm sea horizon twilight aesthetic"],
    [["क़लम", "काग़ज़", "स्याही", "किताब", "qalam", "kagaz", "kitab", "ink", "paper", "قلم", "کاغذ"], "vintage parchment paper calligraphy minimalist"],
    [["गुल", "फूल", "बाग़", "चमन", "gul", "phool", "bagh", "rose", "garden", "گل", "باغ"], "pressed rose dried botanical warm paper"],
  ];

  function _inferLocalTemplateQuery(poemText, mode) {
    const low = String(poemText || "").toLowerCase();
    for (const [stems, q] of LOCAL_QUERY_RULES) {
      if (stems.some((st) => low.includes(st))) return q;
    }
    return mode === "story"
      ? "cinematic warm editorial story background"
      : "minimalist warm parchment vintage poetry";
  }

  function _byId(id) {
    return document.getElementById(id);
  }

  function _detectScript(text) {
    const s = String(text || "");
    if (/[\u0600-\u06FF]/.test(s)) return "ur";
    if (/[\u0900-\u097F]/.test(s)) return "hi";
    return "latin";
  }

  function _isUserAuthenticated() {
    return Boolean(window.MehfilAuthState?.authenticated);
  }

  function _getLiveStudioContext() {
    if (typeof window.getMehfilVisualContext === "function") {
      const ctx = window.getMehfilVisualContext();
      if (ctx && typeof ctx === "object") return ctx;
    }
    const rawVal = String(_byId("rawInput")?.value || "").trim();
    const vs = typeof window.getSelectedVoiceState === "function" ? window.getSelectedVoiceState() : {};
    const pen = String(_byId("poetHandleInput")?.value || "").trim().slice(0, 40);
    return {
      poemText: rawVal,
      mode: "poem",
      language: _detectScript(rawVal) === "ur" ? "urdu" : (_detectScript(rawVal) === "hi" ? "hindi" : "hinglish"),
      voiceName: String(vs?.name || "Mehfil Studio"),
      voiceTone: String(vs?.styleLabel || "Warm Poetic"),
      voiceGender: "neutral",
      penName: pen,
    };
  }

  function _splitPoemLocally(poemText, count) {
    const normalized = String(poemText || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n").trim();
    if (!normalized) return [DEFAULT_POEM];
    const lines = normalized.split("\n").map((ln) => ln.trim()).filter(Boolean);
    const n = Math.max(1, Math.min(3, Number(count) || 1));
    if (n === 1) {
      return [lines.slice(0, 6).join("\n")];
    }
    let chunks = lines;
    if (chunks.length === 1) {
      const parts = chunks[0].split(/[।,|;!?]+/).map((p) => p.trim()).filter(Boolean);
      if (parts.length >= n) chunks = parts;
    }
    if (chunks.length < n) {
      return Array.from({ length: n }, (_, idx) => chunks[idx % chunks.length]);
    }
    const out = [];
    for (let i = 0; i < n; i++) {
      const start = Math.floor((i * chunks.length) / n);
      const end = Math.floor(((i + 1) * chunks.length) / n);
      const slice = chunks.slice(start, Math.max(start + 1, end));
      out.push(slice.join("\n"));
    }
    return out;
  }

  function _seedScenesFromLivePoem() {
    const ctx = _getLiveStudioContext();
    const text = ctx.poemText || DEFAULT_POEM;
    const beats = _splitPoemLocally(text, state.slideCount);
    const prevScenes = state.scenes;
    state.scenes = beats.map((line, idx) => {
      const existing = prevScenes[idx];
      return {
        scene_index: idx + 1,
        poem_line: line,
        flux_prompt: existing?.flux_prompt || "",
        text_zone: state.aspectRatio === "9:16" ? "center" : (existing?.text_zone || "lower"),
        suggested_tint: existing?.suggested_tint || "warm-amber",
        image_data_url: existing?.image_data_url || "",
        loadedImage: existing?.loadedImage || null,
      };
    });
    if (state.activeSlideIndex >= state.scenes.length) {
      state.activeSlideIndex = Math.max(0, state.scenes.length - 1);
    }
    if (!state.penName && ctx.penName) {
      state.penName = ctx.penName;
      const penEl = _byId("instaPenNameInput");
      if (penEl) penEl.value = state.penName;
    }
  }

  async function _decodeDataUrlImage(dataUrl) {
    if (!dataUrl) return null;
    return new Promise((resolve) => {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.onload = async () => {
        if (typeof img.decode === "function") {
          try {
            await img.decode();
          } catch {}
        }
        resolve(img);
      };
      img.onerror = () => resolve(null);
      img.src = dataUrl;
    });
  }

  function _formatModelShortName(modelId) {
    const m = String(modelId || "").toLowerCase();
    if (!m) return "";
    if (m.includes("gemma-4")) return "Gemma 4";
    if (m.includes("llama-4")) return "Llama 4 Scout";
    if (m.includes("glm-4")) return "GLM-4.7";
    if (m.includes("flux-2-klein")) return "FLUX.2 Klein 4B";
    if (m.includes("flux-1-schnell")) return "FLUX.1 Schnell";
    return m.split("/").pop() || m;
  }

  function _buildFontStack(script, sizePx, isDisplay) {
    if (script === "ur") {
      return `600 ${sizePx}px 'Noto Nastaliq Urdu', 'Amiri', 'Noto Naskh Arabic', Georgia, 'Times New Roman', serif`;
    }
    if (script === "hi") {
      return `400 ${sizePx}px 'Tiro Devanagari Hindi', 'Noto Serif Devanagari', Georgia, 'Times New Roman', serif`;
    }
    if (isDisplay) {
      return `400 ${sizePx}px 'Great Vibes', 'Charm', Georgia, 'Times New Roman', serif`;
    }
    return `700 ${sizePx}px 'Charm', 'Playfair Display', Georgia, 'Times New Roman', serif`;
  }

  function _wrapLinesForCanvas(ctx, rawText, maxWidth, fontStr) {
    ctx.font = fontStr;
    const paragraphs = String(rawText || "").split(/\n+/);
    const wrapped = [];
    for (const para of paragraphs) {
      const words = para.trim().split(/\s+/).filter(Boolean);
      if (!words.length) continue;
      let current = "";
      for (const word of words) {
        const candidate = current ? `${current} ${word}` : word;
        if (ctx.measureText(candidate).width <= maxWidth) {
          current = candidate;
        } else {
          if (current) wrapped.push(current);
          current = word;
        }
      }
      if (current) wrapped.push(current);
    }
    return wrapped.length ? wrapped : [String(rawText || "").trim() || DEFAULT_POEM];
  }

  function _fitPoemTypography(ctx, poemLine, script, maxWidth, maxHeight, ratio) {
    const baseSize = ratio === "9:16" ? 56 : (ratio === "4:5" ? 52 : 48);
    const minSize = 28;
    const lineMult = script === "ur" ? 1.95 : (script === "hi" ? 1.65 : 1.5);

    for (let size = baseSize; size >= minSize; size -= 2) {
      const fontStr = _buildFontStack(script, size, false);
      const lines = _wrapLinesForCanvas(ctx, poemLine, maxWidth, fontStr);
      const lh = Math.round(size * lineMult);
      const totalH = lines.length * lh;
      if (totalH <= maxHeight && lines.length <= 12) {
        return { fontStr, lines, size, lineHeight: lh, totalHeight: totalH };
      }
    }
    const fallbackFont = _buildFontStack(script, minSize, false);
    const fallbackLines = _wrapLinesForCanvas(ctx, poemLine, maxWidth, fallbackFont).slice(0, 12);
    const fallbackLh = Math.round(minSize * lineMult);
    return {
      fontStr: fallbackFont,
      lines: fallbackLines,
      size: minSize,
      lineHeight: fallbackLh,
      totalHeight: fallbackLines.length * fallbackLh,
    };
  }

  function _drawVectorFrame(ctx, W, H, frameStyle, strokeColor, isLightBg) {
    if (!frameStyle || frameStyle === "none") return;
    const inset = Math.round(Math.min(W, H) * 0.044);
    const inner = inset + 12;
    ctx.save();
    ctx.strokeStyle = strokeColor;
    ctx.fillStyle = strokeColor;

    if (frameStyle === "minimal-hairline") {
      ctx.globalAlpha = isLightBg ? 0.52 : 0.45;
      ctx.lineWidth = 2;
      ctx.strokeRect(inset, inset, W - inset * 2, H - inset * 2);
    } else if (frameStyle === "art-deco-brass") {
      ctx.globalAlpha = isLightBg ? 0.65 : 0.62;
      ctx.lineWidth = 2.5;
      ctx.strokeRect(inset, inset, W - inset * 2, H - inset * 2);
      ctx.lineWidth = 1.2;
      ctx.strokeRect(inner, inner, W - inner * 2, H - inner * 2);
      const step = 28;
      for (const [cx, cy, sx, sy] of [
        [inset, inset, 1, 1],
        [W - inset, inset, -1, 1],
        [inset, H - inset, 1, -1],
        [W - inset, H - inset, -1, -1],
      ]) {
        ctx.beginPath();
        ctx.moveTo(cx + sx * step, cy);
        ctx.lineTo(cx + sx * step, cy + sy * step);
        ctx.lineTo(cx, cy + sy * step);
        ctx.stroke();
      }
    } else if (frameStyle === "mughal-filigree") {
      ctx.globalAlpha = isLightBg ? 0.6 : 0.56;
      ctx.lineWidth = 2;
      ctx.strokeRect(inset, inset, W - inset * 2, H - inset * 2);
      ctx.lineWidth = 1;
      ctx.strokeRect(inner, inner, W - inner * 2, H - inner * 2);
      // Corner scalloped diamonds (safe architectural ornament)
      for (const [cx, cy] of [
        [inner, inner],
        [W - inner, inner],
        [inner, H - inner],
        [W - inner, H - inner],
      ]) {
        ctx.beginPath();
        ctx.moveTo(cx, cy - 10);
        ctx.lineTo(cx + 10, cy);
        ctx.lineTo(cx, cy + 10);
        ctx.lineTo(cx - 10, cy);
        ctx.closePath();
        ctx.stroke();
      }
    } else if (frameStyle === "ink-wash") {
      ctx.globalAlpha = isLightBg ? 0.35 : 0.32;
      ctx.lineWidth = 1.5;
      ctx.strokeRect(inner, inner, W - inner * 2, H - inner * 2);
    }
    ctx.restore();
  }

  function _drawAdaptiveScrim(ctx, W, H, zone, scrimMode) {
    const isLight = scrimMode === "parchment";
    const peak = isLight ? "rgba(249, 241, 224, 0.86)" : "rgba(18, 11, 7, 0.78)";
    const mid = isLight ? "rgba(249, 241, 224, 0.54)" : "rgba(18, 11, 7, 0.48)";
    const edge = isLight ? "rgba(249, 241, 224, 0.16)" : "rgba(18, 11, 7, 0.18)";
    const cy = zone === "upper" ? H * 0.34 : (zone === "lower" ? H * 0.68 : H * 0.5);
    const radius = Math.max(W, H) * 0.66;
    const rad = ctx.createRadialGradient(W / 2, cy, Math.round(W * 0.08), W / 2, cy, radius);
    rad.addColorStop(0, peak);
    rad.addColorStop(0.55, mid);
    rad.addColorStop(1, edge);
    ctx.save();
    ctx.fillStyle = rad;
    ctx.fillRect(0, 0, W, H);
    ctx.restore();
  }

  async function renderCanvasToElement(canvas, { transparent = false } = {}) {
    if (!canvas) return;
    const seq = ++state.renderSeq;
    const [W, H] = CARD_DIMENSIONS[state.aspectRatio] || [1080, 1080];
    canvas.width = W;
    canvas.height = H;

    if (document.fonts && typeof document.fonts.load === "function") {
      try {
        await Promise.allSettled([
          document.fonts.ready,
          document.fonts.load("400 32px 'Great Vibes'"),
          document.fonts.load("700 44px 'Charm'"),
          document.fonts.load("400 44px 'Tiro Devanagari Hindi'"),
          document.fonts.load("600 44px 'Noto Nastaliq Urdu'"),
        ]);
      } catch {}
    }
    if (seq !== state.renderSeq && canvas.id === "instaCardCanvas") return;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, W, H);

    const activeScene = state.scenes[state.activeSlideIndex] || state.scenes[0] || {
      scene_index: 1,
      poem_line: DEFAULT_POEM,
      text_zone: "center",
    };
    const poemLine = String(activeScene.poem_line || DEFAULT_POEM).trim() || DEFAULT_POEM;
    const script = _detectScript(poemLine);
    const ratio = state.aspectRatio;
    const isReelSafe = ratio === "9:16";
    const zone = isReelSafe ? "center" : (activeScene.text_zone || "center");

    const bgImg = activeScene.loadedImage || state.uploadedPhotoImg || null;
    const useLightSurface = transparent
      ? state.transparentInkMode === "dark"
      : (bgImg && state.photoScrimMode === "parchment");

    if (!transparent) {
      if (bgImg && (bgImg.naturalWidth || bgImg.width)) {
        const iw = bgImg.naturalWidth || bgImg.width;
        const ih = bgImg.naturalHeight || bgImg.height;
        const scale = Math.max(W / iw, H / ih);
        const dw = iw * scale;
        const dh = ih * scale;
        ctx.drawImage(bgImg, (W - dw) / 2, (H - dh) / 2, dw, dh);
        const scrimStyle = state.uploadedPhotoImg && !activeScene.loadedImage ? state.photoScrimMode : "dark";
        _drawAdaptiveScrim(ctx, W, H, zone, scrimStyle);
      } else {
        // Clean archival solid/gradient slate (never fake weather/nature clichés)
        const bgHex = state.dominantPalette?.bg_hex || "#2B1B11";
        const grad = ctx.createLinearGradient(0, 0, 0, H);
        grad.addColorStop(0, bgHex);
        grad.addColorStop(1, "#180F0A");
        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, W, H);
      }

      const frameStroke = useLightSurface ? "#6D260C" : (state.dominantPalette?.accent_hex || "#D4A373");
      _drawVectorFrame(ctx, W, H, state.frameStyle, frameStroke, useLightSurface);
    }

    const inkColor = transparent
      ? (state.transparentInkMode === "light" ? "#F6EFE2" : "#24180F")
      : (useLightSurface ? "#24180F" : (state.dominantPalette?.text_hex || "#F7EFE1"));
    const accentInk = transparent
      ? (state.transparentInkMode === "light" ? "rgba(246, 239, 226, 0.86)" : "rgba(36, 24, 15, 0.82)")
      : (useLightSurface ? "#8C3515" : (state.dominantPalette?.accent_hex || "#E6C79C"));

    const safeTop = isReelSafe ? Math.round(H * 0.16) : Math.round(H * 0.12);
    const safeBottom = isReelSafe ? Math.round(H * 0.21) : Math.round(H * 0.14);
    const padX = Math.round(W * 0.11);
    const usableH = H - safeTop - safeBottom;
    const footerReserve = 120;
    const maxPoemH = Math.max(220, usableH - footerReserve);
    const maxPoemW = W - padX * 2;

    const typo = _fitPoemTypography(ctx, poemLine, script, maxPoemW, maxPoemH, ratio);
    let blockStartY;
    if (isReelSafe || zone === "center") {
      blockStartY = safeTop + Math.max(40, Math.round((usableH - footerReserve - typo.totalHeight) / 2));
    } else if (zone === "upper") {
      blockStartY = safeTop + 56;
    } else {
      blockStartY = H - safeBottom - footerReserve - typo.totalHeight;
    }

    ctx.save();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.direction = script === "ur" ? "rtl" : "ltr";

    // Subtle eyebrow calligraphy for Hinglish/Latin mode inside safe bounds
    const eyebrowY = Math.max(safeTop + 14, blockStartY - 56);
    if (!isReelSafe || eyebrowY >= safeTop) {
      ctx.font = _buildFontStack("latin", 30, true);
      ctx.fillStyle = accentInk;
      ctx.fillText("Mehfil-e-Sukhan", W / 2, eyebrowY);
    }

    ctx.font = typo.fontStr;
    ctx.fillStyle = inkColor;
    if (!transparent) {
      ctx.shadowColor = useLightSurface ? "rgba(255,253,248,0.35)" : "rgba(0,0,0,0.55)";
      ctx.shadowBlur = 10;
      ctx.shadowOffsetY = 2;
    }
    typo.lines.forEach((line, idx) => {
      const ly = blockStartY + idx * typo.lineHeight + Math.round(typo.lineHeight / 2);
      ctx.fillText(line, W / 2, ly);
    });
    ctx.shadowBlur = 0;
    ctx.shadowOffsetY = 0;

    // Pen-name sign-off & carousel badge inside safe bounds
    ctx.direction = "ltr";
    const metaStartY = Math.min(H - safeBottom + 16, blockStartY + typo.totalHeight + 48);
    const cleanPen = String(state.penName || "").trim().slice(0, 40);
    if (cleanPen) {
      ctx.font = "600 28px 'Playfair Display', Georgia, 'Times New Roman', serif";
      ctx.fillStyle = accentInk;
      ctx.fillText(`— ${cleanPen}`, W / 2, metaStartY);
    }

    if (state.scenes.length > 1) {
      ctx.font = "600 22px 'Inter', system-ui, sans-serif";
      ctx.fillStyle = accentInk;
      ctx.fillText(
        `0${state.activeSlideIndex + 1} / 0${state.scenes.length}`,
        W / 2,
        safeTop - 16
      );
    }

    if (state.includeCredit) {
      ctx.font = "500 22px 'Inter', system-ui, sans-serif";
      ctx.fillStyle = transparent
        ? (state.transparentInkMode === "light" ? "rgba(246, 239, 226, 0.72)" : "rgba(36, 24, 15, 0.68)")
        : (useLightSurface ? "rgba(76, 53, 37, 0.78)" : "rgba(247, 239, 225, 0.76)");
      const creditY = cleanPen ? Math.min(H - safeBottom + 54, metaStartY + 42) : Math.min(H - safeBottom + 28, metaStartY + 12);
      ctx.fillText("Made at mehfilvoicestudio.com", W / 2, creditY);
    }
    ctx.restore();
  }

  async function _refreshCanvas() {
    const canvas = _byId("instaCardCanvas");
    if (!canvas) return;
    const stage = _byId("instaPreviewStage");
    if (stage) {
      stage.classList.toggle("is-checkerboard", Boolean(state.previewTransparent));
      stage.setAttribute("data-aspect-ratio", state.aspectRatio);
    }
    await renderCanvasToElement(canvas, { transparent: Boolean(state.previewTransparent) });
  }

  function _syncControlsUI() {
    const authed = _isUserAuthenticated();
    const tabAi = _byId("instaTabAiBtn");
    const tabFb = _byId("instaTabFallbackBtn");
    const aiPanel = _byId("instaAiPanel");
    const fbPanel = _byId("instaFallbackPanel");
    if (tabAi && tabFb && aiPanel && fbPanel) {
      const isAi = state.activeTab === "ai";
      tabAi.setAttribute("aria-selected", isAi ? "true" : "false");
      tabAi.classList.toggle("is-active", isAi);
      tabFb.setAttribute("aria-selected", !isAi ? "true" : "false");
      tabFb.classList.toggle("is-active", !isAi);
      aiPanel.classList.toggle("hidden", !isAi);
      fbPanel.classList.toggle("hidden", isAi);
    }

    document.querySelectorAll('#instaAspectGroup [role="radio"]').forEach((btn) => {
      const val = btn.getAttribute("data-ratio");
      const active = val === state.aspectRatio;
      btn.setAttribute("aria-checked", active ? "true" : "false");
      btn.classList.toggle("is-active", active);
    });

    document.querySelectorAll('#instaSlideCountGroup [role="radio"]').forEach((btn) => {
      const n = Number(btn.getAttribute("data-slides") || "1");
      const active = n === state.slideCount;
      const locked = n > 1 && !authed;
      btn.setAttribute("aria-checked", active ? "true" : "false");
      btn.classList.toggle("is-active", active);
      btn.classList.toggle("is-guest-locked", locked);
    });

    const perkNote = _byId("instaCarouselPerkNote");
    if (perkNote) {
      perkNote.classList.toggle("hidden", authed);
    }

    document.querySelectorAll('#instaInkToneGroup [role="radio"]').forEach((btn) => {
      const active = btn.getAttribute("data-ink") === state.transparentInkMode;
      btn.setAttribute("aria-checked", active ? "true" : "false");
      btn.classList.toggle("is-active", active);
    });

    const frameSel = _byId("instaFrameSelect");
    if (frameSel && FRAME_OPTIONS.has(state.frameStyle)) {
      frameSel.value = state.frameStyle;
    }

    const creditChk = _byId("instaCreditToggle");
    if (creditChk) creditChk.checked = state.includeCredit;

    const queryInput = _byId("instaTemplateQueryInput");
    if (queryInput && document.activeElement !== queryInput) {
      queryInput.value = state.templateSearchQuery;
    }
    const canvaA = _byId("instaCanvaLink");
    const adobeA = _byId("instaAdobeLink");
    if (canvaA) canvaA.href = state.canvaUrl;
    if (adobeA) adobeA.href = state.adobeUrl;

    const clearPhotoBtn = _byId("instaClearPhotoBtn");
    const scrimWrap = _byId("instaPhotoScrimRow");
    const hasPhoto = Boolean(state.uploadedPhotoImg);
    if (clearPhotoBtn) clearPhotoBtn.classList.toggle("hidden", !hasPhoto);
    if (scrimWrap) scrimWrap.classList.toggle("hidden", !hasPhoto);

    const quotaPill = _byId("instaQuotaPill");
    if (quotaPill) {
      if (state.quota && typeof state.quota.global_remaining === "number") {
        quotaPill.textContent = state.configured
          ? `AI Pool: ${state.quota.global_remaining}/${state.quota.global_cap} · You: ${state.quota.caller_remaining}/${state.quota.caller_cap}`
          : "Free Photo & Template Mode ($0)";
      } else {
        quotaPill.textContent = state.configured ? "Cloudflare Workers AI Ready" : "Free Photo & Template Mode ($0)";
      }
    }

    const rationaleCard = _byId("instaRationaleCard");
    const rationaleTxt = _byId("instaRationaleText");
    const craftBadge = _byId("instaCraftBadge");
    if (rationaleCard && rationaleTxt) {
      const showR = Boolean(state.directorRationale);
      rationaleCard.classList.toggle("hidden", !showR);
      rationaleTxt.textContent = state.directorRationale || "";
    }
    if (craftBadge) {
      const parts = [_formatModelShortName(state.directorModel), _formatModelShortName(state.imageModel)].filter(Boolean);
      const craftText = parts.length ? parts.join(" · ") : (state.visualMedium || "");
      craftBadge.classList.toggle("hidden", !craftText);
      craftBadge.textContent = craftText;
    }

    const fbBanner = _byId("instaFallbackReasonBanner");
    if (fbBanner) {
      const showBanner = Boolean(state.fallbackReason);
      fbBanner.classList.toggle("hidden", !showBanner);
      if (showBanner) {
        fbBanner.textContent =
          state.diagnosticHint ||
          state.directorRationale ||
          "Switched cleanly to $0 Photo & Canva/Adobe Express tools.";
      }
    }

    const allBtn = _byId("instaDownloadAllBtn");
    if (allBtn) {
      allBtn.classList.toggle("hidden", state.scenes.length <= 1);
    }

    const repaintBtn = _byId("instaRepaintSlideBtn");
    const activeScene = state.scenes[state.activeSlideIndex];
    if (repaintBtn) {
      repaintBtn.classList.toggle("hidden", !activeScene?.flux_prompt);
    }

    _renderFilmstrip();
  }

  function _renderFilmstrip() {
    const strip = _byId("instaFilmstripRow");
    if (!strip) return;
    while (strip.firstChild) strip.removeChild(strip.firstChild);
    if (state.scenes.length <= 1) {
      strip.classList.add("hidden");
      return;
    }
    strip.classList.remove("hidden");
    state.scenes.forEach((sc, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `insta-filmstrip-btn${idx === state.activeSlideIndex ? " is-active" : ""}`;
      btn.setAttribute("aria-pressed", idx === state.activeSlideIndex ? "true" : "false");
      const label = document.createElement("span");
      label.className = "insta-filmstrip-label";
      label.textContent = `Slide ${idx + 1}`;
      btn.appendChild(label);
      const previewLine = document.createElement("span");
      previewLine.className = "insta-filmstrip-snippet";
      previewLine.textContent = String(sc.poem_line || "").split("\n")[0].slice(0, 28);
      btn.appendChild(previewLine);
      btn.addEventListener("click", () => {
        state.activeSlideIndex = idx;
        state.previewTransparent = false;
        _syncControlsUI();
        void _refreshCanvas();
      });
      strip.appendChild(btn);
    });
  }

  function _applyExternalUrlsFromQuery(q) {
    const clean = String(q || "").trim() || "minimalist warm parchment vintage poetry";
    state.templateSearchQuery = clean;
    const enc = encodeURIComponent(clean).replace(/%20/g, "+");
    state.canvaUrl = `https://www.canva.com/templates/?query=${enc}`;
    state.adobeUrl = `https://new.express.adobe.com/search?q=${enc}`;
  }

  function _setStageStatus(msg, isError) {
    const el = _byId("instaStageStatusMsg");
    if (!el) return;
    el.textContent = msg || "";
    el.classList.toggle("hidden", !msg);
    el.classList.toggle("is-error", Boolean(isError));
  }

  async function _renderSceneByIndex(idx, referenceDataUrl) {
    const sc = state.scenes[idx];
    if (!sc || !sc.flux_prompt) return false;
    state.isRenderingScene = true;
    const btn = _byId("instaRepaintSlideBtn");
    if (btn) btn.disabled = true;
    _setStageStatus(`Painting Slide ${idx + 1} backdrop...`, false);
    try {
      const ctx = _getLiveStudioContext();
      const refUrl = idx > 0 ? String(referenceDataUrl || state.scenes[0]?.image_data_url || "") : "";
      const res = await fetch("/api/visuals/render-scene", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" },
        body: JSON.stringify({
          flux_prompt: sc.flux_prompt,
          aspect_ratio: state.aspectRatio,
          scene_index: sc.scene_index,
          slide_count: state.scenes.length,
          poem_text: ctx.poemText || DEFAULT_POEM,
          mode: ctx.mode,
          mood_hint: state.moodHint,
          reference_image_data_url: refUrl,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        _setStageStatus(data?.detail || "Could not render AI scene.", true);
        return false;
      }
      if (data.quota) state.quota = data.quota;
      if (data.fallback_mode) {
        state.fallbackReason = String(data.fallback_reason || data.diagnostic_code || "daily_quota_exhausted_3036");
        state.diagnosticCode = String(data.diagnostic_code || state.fallbackReason);
        state.diagnosticHint = String(data.diagnostic_hint || data.director_rationale || "");
        state.directorRationale = String(data.creative_rationale || data.director_rationale || state.diagnosticHint);
        if (data.template_search_query) {
          state.templateSearchQuery = data.template_search_query;
          state.canvaUrl = data.canva_url || state.canvaUrl;
          state.adobeUrl = data.adobe_express_url || state.adobeUrl;
        }
        state.activeTab = "fallback";
        _syncControlsUI();
        _setStageStatus(state.diagnosticHint || "Switched cleanly to $0 Photo & Canva/Adobe Express tools.", false);
        await _refreshCanvas();
        return false;
      }
      if (data.image_data_url) {
        if (data.model) state.imageModel = String(data.model);
        sc.image_data_url = data.image_data_url;
        sc.loadedImage = await _decodeDataUrlImage(data.image_data_url);
        state.previewTransparent = false;
        const modelLabel = _formatModelShortName(state.imageModel);
        _setStageStatus(`Slide ${idx + 1} painted${modelLabel ? ` (${modelLabel})` : ""}!`, false);
        _syncControlsUI();
        await _refreshCanvas();
        return true;
      }
      return false;
    } catch (err) {
      _setStageStatus(err?.message || "Network error rendering scene.", true);
      return false;
    } finally {
      state.isRenderingScene = false;
      if (btn) btn.disabled = false;
    }
  }

  async function runDirectAndPaint() {
    if (state.isDirecting || state.isRenderingScene) return;
    if (state.slideCount > 1 && !_isUserAuthenticated()) {
      _setStageStatus("Sign in with Google or Instagram to unlock 2–3 slide Evolving Flow carousels.", true);
      return;
    }
    const ctx = _getLiveStudioContext();
    const poemText = (ctx.poemText || "").trim() || DEFAULT_POEM;
    state.isDirecting = true;
    const goBtn = _byId("instaDirectRenderBtn");
    if (goBtn) {
      goBtn.disabled = true;
      goBtn.textContent = "Directing Scene...";
    }
    _setStageStatus("Literary Art Director is reading your verse & tone...", false);

    try {
      const res = await fetch("/api/visuals/direct", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" },
        body: JSON.stringify({
          poem_text: poemText,
          mode: ctx.mode,
          language: ctx.language,
          aspect_ratio: state.aspectRatio,
          slide_count: state.slideCount,
          voice_name: ctx.voiceName,
          voice_tone: ctx.voiceTone,
          voice_gender: ctx.voiceGender,
          mood_hint: state.moodHint,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        if (data?.auth_required_for_carousel) {
          _setStageStatus(data.detail || "Sign in to create multi-slide carousels.", true);
          state.slideCount = 1;
          _seedScenesFromLivePoem();
          _syncControlsUI();
          return;
        }
        throw new Error(data?.detail || "Art Director request failed.");
      }

      if (data.quota) state.quota = data.quota;
      const palette = data.global_palette || data.dominant_palette;
      if (palette) state.dominantPalette = palette;
      if (data.recommended_frame && FRAME_OPTIONS.has(data.recommended_frame)) {
        state.frameStyle = data.recommended_frame;
      }
      if (data.template_search_query) {
        state.templateSearchQuery = data.template_search_query;
      }
      if (data.canva_url) state.canvaUrl = data.canva_url;
      if (data.adobe_express_url) state.adobeUrl = data.adobe_express_url;
      state.directorModel = String(data.director_model || "");
      state.visualMedium = String(data.visual_medium || "");
      state.diagnosticCode = String(data.diagnostic_code || "");
      state.diagnosticHint = String(data.diagnostic_hint || "");
      state.directorRationale = String(data.creative_rationale || data.director_rationale || "");

      const apiScenes = Array.isArray(data.scenes) ? data.scenes : [];
      if (apiScenes.length) {
        state.scenes = apiScenes.map((sc, i) => ({
          scene_index: Number(sc.scene_index || i + 1),
          poem_line: String(sc.poem_line || DEFAULT_POEM),
          flux_prompt: String(sc.flux_prompt || ""),
          text_zone: String(sc.text_zone || (state.aspectRatio === "9:16" ? "center" : "lower")),
          suggested_tint: String(sc.suggested_tint || "warm-amber"),
          image_data_url: "",
          loadedImage: null,
        }));
        state.activeSlideIndex = 0;
      }

      if (data.fallback_mode) {
        state.fallbackReason = String(data.fallback_reason || data.diagnostic_code || "unconfigured");
        state.activeTab = "fallback";
        state.previewTransparent = false;
        _syncControlsUI();
        _setStageStatus(state.diagnosticHint || "Switched cleanly to $0 Photo & Canva/Adobe Express tools.", false);
        await _refreshCanvas();
        return;
      }

      state.fallbackReason = "";
      state.diagnosticCode = "ok";
      state.diagnosticHint = "";
      state.imageModel = "";
      state.configured = true;
      _syncControlsUI();
      if (goBtn) goBtn.textContent = "Painting Backdrop...";
      for (let i = 0; i < state.scenes.length; i++) {
        const refImg = i > 0 ? (state.scenes[0]?.image_data_url || "") : "";
        const ok = await _renderSceneByIndex(i, refImg);
        if (!ok) break;
      }
    } catch (err) {
      _setStageStatus(err?.message || "Unable to reach Art Director; switched to local tools.", true);
      state.activeTab = "fallback";
      _syncControlsUI();
      void _refreshCanvas();
    } finally {
      state.isDirecting = false;
      if (goBtn) {
        goBtn.disabled = false;
        goBtn.textContent = "✨ Direct & Paint with AI";
      }
    }
  }

  async function _exportCanvasBlob(canvas) {
    return new Promise((resolve) => {
      canvas.toBlob((blob) => resolve(blob), "image/png");
    });
  }

  async function downloadCurrentPng({ transparent = false } = {}) {
    const offscreen = document.createElement("canvas");
    await renderCanvasToElement(offscreen, { transparent });
    const blob = await _exportCanvasBlob(offscreen);
    if (!blob) return;
    const tag = transparent ? "calligraphy_overlay" : `visual_slide_${state.activeSlideIndex + 1}`;
    const ratioTag = state.aspectRatio.replace(":", "x");
    const filename = `mehfil_${tag}_${ratioTag}.png`;
    if (window.MehfilPWA && typeof window.MehfilPWA.shareOrDownloadFile === "function") {
      await window.MehfilPWA.shareOrDownloadFile(blob, filename, "image/png", "Mehfil Visual Post");
    } else {
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      setTimeout(() => {
        a.remove();
        URL.revokeObjectURL(url);
      }, 3000);
    }
    if (typeof showFavToast === "function") {
      showFavToast(
        transparent ? "Downloaded Transparent Calligraphy PNG!" : "Downloaded 1080px Visual Post PNG!",
        true
      );
    }
  }

  async function downloadAllSlidesPng() {
    const prevIdx = state.activeSlideIndex;
    for (let i = 0; i < state.scenes.length; i++) {
      state.activeSlideIndex = i;
      const offscreen = document.createElement("canvas");
      await renderCanvasToElement(offscreen, { transparent: false });
      const blob = await _exportCanvasBlob(offscreen);
      if (blob) {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `mehfil_carousel_slide_${i + 1}_${state.aspectRatio.replace(":", "x")}.png`;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => {
          a.remove();
          URL.revokeObjectURL(url);
        }, 4000);
      }
    }
    state.activeSlideIndex = prevIdx;
    void _refreshCanvas();
    if (typeof showFavToast === "function") {
      showFavToast(`Downloaded all ${state.scenes.length} carousel slides!`, true);
    }
  }

  async function shareCurrentPng() {
    const offscreen = document.createElement("canvas");
    await renderCanvasToElement(offscreen, { transparent: Boolean(state.previewTransparent) });
    const blob = await _exportCanvasBlob(offscreen);
    if (!blob) return;
    const filename = `mehfil_post_${state.aspectRatio.replace(":", "x")}.png`;
    if (window.MehfilPWA && typeof window.MehfilPWA.shareOrDownloadFile === "function") {
      await window.MehfilPWA.shareOrDownloadFile(blob, filename, "image/png", "Mehfil Visual Post");
      return;
    }
    if (typeof navigator.share === "function") {
      try {
        const file = new File([blob], filename, { type: "image/png" });
        await navigator.share({ files: [file], title: "Mehfil Visual Post" });
        return;
      } catch {}
    }
    await downloadCurrentPng({ transparent: Boolean(state.previewTransparent) });
  }

  async function copyVerseAndSignature() {
    const lines = state.scenes.map((sc, i) =>
      state.scenes.length > 1 ? `[Slide ${i + 1}]\n${sc.poem_line}` : sc.poem_line
    );
    const sig = String(state.penName || "").trim();
    if (sig) lines.push(`— ${sig}`);
    const payload = lines.join("\n\n");
    try {
      await navigator.clipboard.writeText(payload);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = payload;
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
      } catch {}
      ta.remove();
    }
    const copyBtn = _byId("instaCopyVerseBtn");
    if (copyBtn) {
      copyBtn.textContent = "✓ Copied!";
      setTimeout(() => {
        copyBtn.textContent = "📋 Copy Couplet / Beats";
      }, 1800);
    }
  }

  async function fetchVisualStatus() {
    try {
      const res = await fetch("/api/visuals/status", { credentials: "same-origin", cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      state.configured = Boolean(data.configured);
      if (data.quota) state.quota = data.quota;
      _syncControlsUI();
    } catch {}
  }

  function _bindEvents() {
    const dlg = _byId("instaCardModal");
    if (!dlg || dlg.dataset.mehfilBound === "1") return;
    dlg.dataset.mehfilBound = "1";
    if (typeof attachDialogBehavior === "function") {
      attachDialogBehavior(dlg);
    }

    _byId("instaCardCloseBtn")?.addEventListener("click", () => dlg.close());
    _byId("instaTabAiBtn")?.addEventListener("click", () => {
      state.activeTab = "ai";
      state.previewTransparent = false;
      _syncControlsUI();
      void _refreshCanvas();
    });
    _byId("instaTabFallbackBtn")?.addEventListener("click", () => {
      state.activeTab = "fallback";
      _syncControlsUI();
      void _refreshCanvas();
    });

    document.querySelectorAll('#instaAspectGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        const ratio = btn.getAttribute("data-ratio") || "1:1";
        if (CARD_DIMENSIONS[ratio]) {
          state.aspectRatio = ratio;
          state.scenes.forEach((sc) => {
            if (ratio === "9:16") sc.text_zone = "center";
          });
          _syncControlsUI();
          void _refreshCanvas();
        }
      });
    });

    document.querySelectorAll('#instaSlideCountGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        const n = Number(btn.getAttribute("data-slides") || "1");
        if (n > 1 && !_isUserAuthenticated()) {
          _setStageStatus("Sign in with Google or Instagram to unlock 2–3 slide Evolving Flow carousels.", true);
          return;
        }
        state.slideCount = Math.max(1, Math.min(3, n));
        _seedScenesFromLivePoem();
        _syncControlsUI();
        void _refreshCanvas();
      });
    });

    _byId("instaFrameSelect")?.addEventListener("change", (e) => {
      const val = e.target.value;
      if (FRAME_OPTIONS.has(val)) {
        state.frameStyle = val;
        state.previewTransparent = false;
        void _refreshCanvas();
      }
    });

    _byId("instaCreditToggle")?.addEventListener("change", (e) => {
      state.includeCredit = Boolean(e.target.checked);
      void _refreshCanvas();
    });

    _byId("instaPenNameInput")?.addEventListener("input", (e) => {
      state.penName = String(e.target.value || "").slice(0, 40);
      void _refreshCanvas();
    });

    _byId("instaMoodHintInput")?.addEventListener("input", (e) => {
      state.moodHint = String(e.target.value || "").slice(0, 240);
    });

    _byId("instaDirectRenderBtn")?.addEventListener("click", () => {
      void runDirectAndPaint();
    });

    _byId("instaRepaintSlideBtn")?.addEventListener("click", () => {
      void _renderSceneByIndex(state.activeSlideIndex);
    });

    _byId("instaPhotoUploadInput")?.addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      if (!file.type.startsWith("image/")) {
        _setStageStatus("Please select a valid image file (PNG/JPG/WebP).", true);
        return;
      }
      const reader = new FileReader();
      reader.onload = async (ev) => {
        const resultUrl = String(ev.target?.result || "");
        const img = await _decodeDataUrlImage(resultUrl);
        if (!img) {
          _setStageStatus("Could not decode the selected image.", true);
          return;
        }
        state.uploadedPhotoUrl = resultUrl;
        state.uploadedPhotoImg = img;
        state.previewTransparent = false;
        _setStageStatus("Photo layered smoothly under crisp calligraphy!", false);
        _syncControlsUI();
        void _refreshCanvas();
      };
      reader.readAsDataURL(file);
    });

    _byId("instaClearPhotoBtn")?.addEventListener("click", () => {
      state.uploadedPhotoUrl = "";
      state.uploadedPhotoImg = null;
      const inp = _byId("instaPhotoUploadInput");
      if (inp) inp.value = "";
      _syncControlsUI();
      void _refreshCanvas();
    });

    document.querySelectorAll('#instaPhotoScrimGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        state.photoScrimMode = btn.getAttribute("data-scrim") === "parchment" ? "parchment" : "dark";
        document.querySelectorAll('#instaPhotoScrimGroup [role="radio"]').forEach((b) => {
          const on = b === btn;
          b.setAttribute("aria-checked", on ? "true" : "false");
          b.classList.toggle("is-active", on);
        });
        void _refreshCanvas();
      });
    });

    _byId("instaTemplateQueryInput")?.addEventListener("input", (e) => {
      _applyExternalUrlsFromQuery(e.target.value);
      const canvaA = _byId("instaCanvaLink");
      const adobeA = _byId("instaAdobeLink");
      if (canvaA) canvaA.href = state.canvaUrl;
      if (adobeA) adobeA.href = state.adobeUrl;
    });

    document.querySelectorAll('#instaInkToneGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        state.transparentInkMode = btn.getAttribute("data-ink") === "light" ? "light" : "dark";
        state.previewTransparent = true;
        _syncControlsUI();
        void _refreshCanvas();
      });
    });

    _byId("instaCopyVerseBtn")?.addEventListener("click", () => {
      void copyVerseAndSignature();
    });
    _byId("instaPreviewTransparentBtn")?.addEventListener("click", () => {
      state.previewTransparent = !state.previewTransparent;
      _setStageStatus(
        state.previewTransparent ? "Previewing Transparent Calligraphy PNG (checkerboard = alpha 0)." : "",
        false
      );
      void _refreshCanvas();
    });
    _byId("instaDownloadTransparentBtn")?.addEventListener("click", () => {
      void downloadCurrentPng({ transparent: true });
    });
    _byId("instaDownloadCurrentBtn")?.addEventListener("click", () => {
      void downloadCurrentPng({ transparent: Boolean(state.previewTransparent) });
    });
    _byId("instaDownloadAllBtn")?.addEventListener("click", () => {
      void downloadAllSlidesPng();
    });
    _byId("instaShareCurrentBtn")?.addEventListener("click", () => {
      void shareCurrentPng();
    });

    _byId("openVisualStudioBtn")?.addEventListener("click", () => openModal());
    _byId("stageVisualStudioBtn")?.addEventListener("click", () => openModal());
  }

  function openModal(opts) {
    _bindEvents();
    const dlg = _byId("instaCardModal");
    if (!dlg) return;
    const ctx = _getLiveStudioContext();
    if (!state.penName && ctx.penName) {
      state.penName = ctx.penName;
    }
    const penEl = _byId("instaPenNameInput");
    if (penEl) penEl.value = state.penName;
    if (opts?.tab === "fallback") state.activeTab = "fallback";
    const liveSig = `${ctx.poemText || DEFAULT_POEM}::${state.slideCount}`;
    if (!state.lastSeedSignature || state.lastSeedSignature !== liveSig || !state.scenes[0]?.loadedImage) {
      _seedScenesFromLivePoem();
      _applyExternalUrlsFromQuery(_inferLocalTemplateQuery(ctx.poemText || DEFAULT_POEM, ctx.mode));
      state.lastSeedSignature = liveSig;
    }
    _setStageStatus("", false);
    _syncControlsUI();
    void fetchVisualStatus();
    if (typeof dlg.showModal === "function" && !dlg.open) {
      dlg.showModal();
    }
    void _refreshCanvas();
  }

  document.addEventListener("DOMContentLoaded", () => {
    _bindEvents();
  });

  window.MehfilInstaCard = {
    openModal,
    renderCanvasToElement,
    downloadCurrentPng,
    runDirectAndPaint,
    getState: () => ({
      ...state,
      scenes: state.scenes.map((s) => ({
        scene_index: s.scene_index,
        poem_line: s.poem_line,
        text_zone: s.text_zone,
        has_image: Boolean(s.loadedImage),
      })),
    }),
  };
})();
