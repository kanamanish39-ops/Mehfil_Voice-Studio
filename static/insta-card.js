/* global window, document, navigator, fetch, Image, File, FileReader, URL, attachDialogBehavior, showFavToast */
"use strict";

/**
 * Mehfil Voice Studio — Visual Post Studio (AI Literary Art Director + Dual Zero-Cost Fallback)
 * Renders crisp 1080px lossless PNG poetry & story cards across Devanagari Hindi,
 * RTL Urdu Nastaliq, and Hinglish/English calligraphy with unified pixel-sampled contrast,
 * Unicode-subset font preloading, and strict photo vs. transparent overlay mode isolation.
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

  const VALID_ZONES = new Set(["upper", "center", "lower"]);
  const VALID_POSITIONS = new Set(["auto", "upper", "center", "lower"]);

  const DEFAULT_POEM =
    "ख़ामोशी में भी इक ग़ज़ल छिपी होती है,\nदर्द-ए-दिल से ही शब-ए-ग़म सजी होती है।";

  const state = {
    activeTab: "ai", // "ai" | "fallback"
    aspectRatio: "1:1",
    textPositionOverride: "auto", // "auto" | "upper" | "center" | "lower"
    slideCount: 1,
    activeSlideIndex: 0,
    frameStyle: "minimal-hairline",
    includeCredit: true,
    penName: "",
    moodHint: "",
    transparentInkMode: "dark", // "dark" | "light"
    photoScrimMode: "auto", // "auto" | "dark" | "parchment"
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
        text_zone: existing?.text_zone && VALID_ZONES.has(existing.text_zone) ? existing.text_zone : "center",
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

  /**
   * Passes exact script sample characters to document.fonts.load() so
   * Google Fonts' unicode-range `.woff2` subsets (Devanagari / Urdu / Latin)
   * actually download before synchronous canvas fills.
   */
  async function _preloadCanvasFonts(eyebrowText, poemLine, signOffText) {
    if (!document.fonts || typeof document.fonts.load !== "function") return;
    const sampleAll = `${eyebrowText || ""} ${poemLine || ""} ${signOffText || ""}`;
    const latinSample = sampleAll.replace(/[^A-Za-z0-9.,!?\-—@ ]+/g, "").trim() || "Mehfil-e-Sukhan";
    const loads = [
      document.fonts.load('400 44px "Great Vibes"', latinSample),
      document.fonts.load('400 48px "Charm"', latinSample),
      document.fonts.load('700 48px "Charm"', latinSample),
    ];
    if (/[\u0900-\u097F]/.test(sampleAll)) {
      loads.push(document.fonts.load('400 64px "Tiro Devanagari Hindi"', sampleAll));
      loads.push(document.fonts.load('500 64px "Noto Serif Devanagari"', sampleAll));
      loads.push(document.fonts.load('600 64px "Noto Serif Devanagari"', sampleAll));
    }
    if (/[\u0600-\u06FF]/.test(sampleAll)) {
      loads.push(document.fonts.load('400 60px "Noto Nastaliq Urdu"', sampleAll));
      loads.push(document.fonts.load('600 60px "Noto Nastaliq Urdu"', sampleAll));
    }
    const timeoutPromise = new Promise((resolve) => setTimeout(resolve, 3500));
    try {
      await Promise.race([Promise.allSettled(loads), timeoutPromise]);
      await Promise.race([document.fonts.ready, timeoutPromise]);
    } catch {}
  }

  function _buildFontStack(script, sizePx, isDisplay) {
    if (script === "ur") {
      return `600 ${sizePx}px "Noto Nastaliq Urdu", "Amiri", "Noto Naskh Arabic", Georgia, "Times New Roman", serif`;
    }
    if (script === "hi") {
      return `400 ${sizePx}px "Tiro Devanagari Hindi", "Noto Serif Devanagari", Georgia, "Times New Roman", serif`;
    }
    if (isDisplay) {
      return `400 ${sizePx}px "Great Vibes", "Charm", Georgia, "Times New Roman", serif`;
    }
    return `700 ${sizePx}px "Charm", "Playfair Display", Georgia, "Times New Roman", serif`;
  }

  function _tokenizeParagraphKeepingPunctuation(para) {
    // Glue standalone Hindi/Urdu sentence-ending punctuation onto preceding word so । / ॥ never orphan onto a new line.
    const collapsed = String(para || "").trim().replace(/\s+([।॥?!,;:\u06D4\u061F]+)/g, "$1");
    return collapsed.split(/\s+/).filter(Boolean);
  }

  function _wrapLinesForCanvas(ctx, rawText, maxWidth, fontStr) {
    ctx.font = fontStr;
    const paragraphs = String(rawText || "").split(/\n+/);
    const wrapped = [];
    for (const para of paragraphs) {
      const words = _tokenizeParagraphKeepingPunctuation(para);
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
    const baseSize = script === "hi"
      ? (ratio === "9:16" ? 64 : 60)
      : (script === "ur" ? (ratio === "9:16" ? 62 : 58) : (ratio === "9:16" ? 68 : 64));
    const minSize = 28;
    const lineMult = script === "ur" ? 1.95 : (script === "hi" ? 1.68 : 1.6);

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

  /**
   * Samples drawn image pixels inside the target text zone to derive ONE unified
   * contrast decision (`isDarkScene`, `isHighVariance`) across scrim, border, eyebrow, and verse.
   */
  function _sampleTextZoneLuminance(bgImg, W, H, zone) {
    if (!bgImg || !(bgImg.naturalWidth || bgImg.width)) {
      return { isDarkScene: true, isHighVariance: false, mean: 0.12, p15: 0.08, p85: 0.18, stdDev: 0.04 };
    }
    const sw = 64;
    const sh = Math.max(64, Math.round((sw * H) / W));
    const sampleCanvas = document.createElement("canvas");
    sampleCanvas.width = sw;
    sampleCanvas.height = sh;
    const sctx = sampleCanvas.getContext("2d", { willReadFrequently: true });
    if (!sctx) {
      return { isDarkScene: true, isHighVariance: false, mean: 0.15, p15: 0.1, p85: 0.25, stdDev: 0.05 };
    }

    const iw = bgImg.naturalWidth || bgImg.width;
    const ih = bgImg.naturalHeight || bgImg.height;
    const scale = Math.max(sw / iw, sh / ih);
    const dw = iw * scale;
    const dh = ih * scale;
    sctx.drawImage(bgImg, (sw - dw) / 2, (sh - dh) / 2, dw, dh);

    const x0 = Math.round(sw * 0.12);
    const x1 = Math.round(sw * 0.88);
    const yFrac = zone === "upper" ? [0.10, 0.48] : (zone === "lower" ? [0.52, 0.90] : [0.28, 0.72]);
    const y0 = Math.round(sh * yFrac[0]);
    const y1 = Math.round(sh * yFrac[1]);
    const imgData = sctx.getImageData(x0, y0, Math.max(1, x1 - x0), Math.max(1, y1 - y0)).data;

    const lums = [];
    let sum = 0;
    for (let i = 0; i < imgData.length; i += 4) {
      const lum = (0.2126 * imgData[i] + 0.7152 * imgData[i + 1] + 0.0722 * imgData[i + 2]) / 255.0;
      lums.push(lum);
      sum += lum;
    }
    if (!lums.length) {
      return { isDarkScene: true, isHighVariance: false, mean: 0.15, p15: 0.1, p85: 0.25, stdDev: 0.05 };
    }
    lums.sort((a, b) => a - b);
    const mean = sum / lums.length;
    const p15 = lums[Math.floor(lums.length * 0.15)];
    const p85 = lums[Math.floor(lums.length * 0.85)];
    let sq = 0;
    for (let i = 0; i < lums.length; i++) {
      const d = lums[i] - mean;
      sq += d * d;
    }
    const stdDev = Math.sqrt(sq / lums.length);
    const isHighVariance = (p15 < 0.30 && p85 > 0.65) || stdDev > 0.24;
    const isDarkScene = mean < 0.60 || (p15 < 0.30 && p85 > 0.65);
    return { isDarkScene, isHighVariance, mean, p15, p85, stdDev };
  }

  function _drawEdgeVignette(ctx, W, H) {
    ctx.save();
    ctx.globalAlpha = 1.0;
    ctx.globalCompositeOperation = "source-over";
    const rInner = Math.round(Math.min(W, H) * 0.28);
    const rOuter = Math.round(Math.hypot(W, H) * 0.54);
    const vig = ctx.createRadialGradient(W / 2, H / 2, rInner, W / 2, H / 2, rOuter);
    vig.addColorStop(0, "rgba(6, 9, 16, 0)");
    vig.addColorStop(0.65, "rgba(6, 9, 16, 0.14)");
    vig.addColorStop(1, "rgba(6, 9, 16, 0.38)");
    ctx.fillStyle = vig;
    ctx.fillRect(0, 0, W, H);
    ctx.restore();
  }

  function _drawLocalizedFeatheredScrim(ctx, W, H, blockCenterY, blockHeight, isDarkScene, isHighVariance) {
    ctx.save();
    ctx.globalAlpha = 1.0;
    ctx.globalCompositeOperation = "source-over";
    const rx = Math.round(W * 0.52);
    const ry = Math.max(Math.round(H * 0.24), Math.round(blockHeight * 0.92 + 120));
    const scaleY = ry / Math.max(1, rx);

    ctx.translate(W / 2, blockCenterY);
    ctx.scale(1, scaleY);
    const grad = ctx.createRadialGradient(0, 0, Math.round(rx * 0.16), 0, 0, rx);
    if (isDarkScene) {
      const peak = isHighVariance ? 0.68 : 0.56;
      const mid = isHighVariance ? 0.42 : 0.32;
      grad.addColorStop(0, `rgba(8, 11, 18, ${peak})`);
      grad.addColorStop(0.55, `rgba(8, 11, 18, ${mid})`);
      grad.addColorStop(1, "rgba(8, 11, 18, 0)");
    } else {
      grad.addColorStop(0, "rgba(250, 244, 232, 0.58)");
      grad.addColorStop(0.55, "rgba(250, 244, 232, 0.28)");
      grad.addColorStop(1, "rgba(250, 244, 232, 0)");
    }
    ctx.fillStyle = grad;
    ctx.fillRect(-W, -H / Math.max(0.25, scaleY), W * 2, (H * 2) / Math.max(0.25, scaleY));
    ctx.restore();
  }

  function _drawVectorFrame(ctx, W, H, frameStyle, isDarkScene) {
    if (!frameStyle || frameStyle === "none") return;
    const strokeHex = isDarkScene ? "#F0D39A" : "#8A5E2B";
    const outerAlpha = isDarkScene ? 0.55 : 0.62;
    const innerAlpha = isDarkScene ? 0.30 : 0.34;
    const inset = 52;
    const inner = inset + 12;

    ctx.save();
    ctx.globalCompositeOperation = "source-over";
    ctx.strokeStyle = strokeHex;
    ctx.fillStyle = strokeHex;

    if (frameStyle === "minimal-hairline") {
      ctx.globalAlpha = outerAlpha;
      ctx.lineWidth = 2;
      ctx.strokeRect(inset, inset, W - inset * 2, H - inset * 2);
    } else if (frameStyle === "art-deco-brass") {
      ctx.globalAlpha = outerAlpha;
      ctx.lineWidth = 2.2;
      ctx.strokeRect(inset, inset, W - inset * 2, H - inset * 2);
      ctx.globalAlpha = innerAlpha;
      ctx.lineWidth = 1.2;
      ctx.strokeRect(inner, inner, W - inner * 2, H - inner * 2);
      ctx.globalAlpha = outerAlpha;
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
      ctx.globalAlpha = outerAlpha;
      ctx.lineWidth = 2;
      ctx.strokeRect(inset, inset, W - inset * 2, H - inset * 2);
      ctx.globalAlpha = innerAlpha;
      ctx.lineWidth = 1;
      ctx.strokeRect(inner, inner, W - inner * 2, H - inner * 2);
      ctx.globalAlpha = outerAlpha;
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
      ctx.globalAlpha = innerAlpha + 0.08;
      ctx.lineWidth = 1.5;
      ctx.strokeRect(inner, inner, W - inner * 2, H - inner * 2);
    }
    ctx.restore();
  }

  function _drawOrnamentalDivider(ctx, cx, y, accentColor, shadowColor, hasShadow) {
    ctx.save();
    ctx.strokeStyle = accentColor;
    ctx.fillStyle = accentColor;
    ctx.globalAlpha = 0.78;
    if (hasShadow) {
      ctx.shadowColor = shadowColor;
      ctx.shadowBlur = 6;
      ctx.shadowOffsetY = 1;
    }
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(cx - 96, y);
    ctx.lineTo(cx - 12, y);
    ctx.moveTo(cx + 12, y);
    ctx.lineTo(cx + 96, y);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(cx, y - 5);
    ctx.lineTo(cx + 5, y);
    ctx.lineTo(cx, y + 5);
    ctx.lineTo(cx - 5, y);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  function _drawTrackedText(ctx, text, centerX, y, trackingPx) {
    const chars = Array.from(String(text || ""));
    if (!chars.length) return;
    const widths = chars.map((ch) => ctx.measureText(ch).width);
    const totalWidth = widths.reduce((acc, w) => acc + w, 0) + trackingPx * (chars.length - 1);
    let cursorX = centerX - totalWidth / 2;
    ctx.textAlign = "left";
    for (let i = 0; i < chars.length; i++) {
      ctx.fillText(chars[i], cursorX, y);
      cursorX += widths[i] + trackingPx;
    }
  }

  async function renderCanvasToElement(canvas, { transparent = false } = {}) {
    if (!canvas) return;
    const seq = ++state.renderSeq;
    const [W, H] = CARD_DIMENSIONS[state.aspectRatio] || [1080, 1080];
    canvas.width = W;
    canvas.height = H;

    const activeScene = state.scenes[state.activeSlideIndex] || state.scenes[0] || {
      scene_index: 1,
      poem_line: DEFAULT_POEM,
      text_zone: "center",
    };
    const poemLine = String(activeScene.poem_line || DEFAULT_POEM).trim() || DEFAULT_POEM;
    const cleanPen = String(state.penName || "").trim().slice(0, 40);
    const eyebrowText = "Mehfil-e-Sukhan";

    await _preloadCanvasFonts(eyebrowText, poemLine, cleanPen);
    if (seq !== state.renderSeq && canvas.id === "instaCardCanvas") return;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const resetCtxDefaults = () => {
      ctx.globalAlpha = 1.0;
      ctx.globalCompositeOperation = "source-over";
      ctx.direction = "ltr";
      ctx.shadowBlur = 0;
      ctx.shadowOffsetX = 0;
      ctx.shadowOffsetY = 0;
      if ("filter" in ctx) ctx.filter = "none";
    };

    resetCtxDefaults();
    ctx.clearRect(0, 0, W, H);

    const renderMode = transparent ? "transparent" : "photo";
    const script = _detectScript(poemLine);
    const ratio = state.aspectRatio;
    const resolvedZone = state.textPositionOverride !== "auto"
      ? state.textPositionOverride
      : (VALID_ZONES.has(activeScene.text_zone) ? activeScene.text_zone : "center");

    const bgImg = activeScene.loadedImage || state.uploadedPhotoImg || null;
    const hasUploadedOnly = Boolean(state.uploadedPhotoImg && !activeScene.loadedImage);

    // Unified contrast source of truth
    let isDarkScene = true;
    let isHighVariance = false;
    if (renderMode === "transparent") {
      isDarkScene = state.transparentInkMode === "light";
    } else if (hasUploadedOnly && (state.photoScrimMode === "dark" || state.photoScrimMode === "parchment")) {
      isDarkScene = state.photoScrimMode !== "parchment";
      isHighVariance = false;
    } else {
      const lum = _sampleTextZoneLuminance(bgImg, W, H, resolvedZone);
      isDarkScene = lum.isDarkScene;
      isHighVariance = lum.isHighVariance;
    }

    // Compute exact text block geometry + clamp inside safe zones BEFORE drawing photo scrims
    const safeTop = ratio === "9:16" ? Math.round(H * 0.20) : Math.round(H * (ratio === "4:5" ? 0.10 : 0.11));
    const safeBottom = ratio === "9:16" ? Math.round(H * 0.74) : Math.round(H * (ratio === "4:5" ? 0.86 : 0.85));
    const padX = Math.round(W * 0.115);
    const headerReserve = 82;
    const footerReserve = (cleanPen ? 50 : 0) + (state.includeCredit ? 38 : 0) + 18;
    const usableTotalH = Math.max(260, safeBottom - safeTop);
    const maxPoemH = Math.max(170, usableTotalH - headerReserve - footerReserve);
    const maxPoemW = W - padX * 2;

    const typo = _fitPoemTypography(ctx, poemLine, script, maxPoemW, maxPoemH, ratio);
    const minPoemStartY = safeTop + headerReserve;
    const maxPoemStartY = Math.max(minPoemStartY, safeBottom - footerReserve - typo.totalHeight);

    let poemStartY;
    if (resolvedZone === "upper") {
      poemStartY = minPoemStartY + Math.min(28, Math.round((maxPoemStartY - minPoemStartY) * 0.15));
    } else if (resolvedZone === "lower") {
      poemStartY = maxPoemStartY - Math.min(24, Math.round((maxPoemStartY - minPoemStartY) * 0.12));
    } else {
      poemStartY = Math.round((minPoemStartY + maxPoemStartY) / 2);
    }
    poemStartY = Math.max(minPoemStartY, Math.min(maxPoemStartY, poemStartY));

    const eyebrowY = poemStartY - 62;
    const dividerY = poemStartY - 30;
    const poemEndY = poemStartY + typo.totalHeight;
    const blockCenterY = Math.round((eyebrowY + Math.max(poemEndY, poemEndY + footerReserve * 0.45)) / 2);
    const fullBlockHeight = (poemEndY + footerReserve) - eyebrowY;

    // ------------------------------------------------------------------------
    // Strict Z-Order Drawing (`photo` vs `transparent`)
    // ------------------------------------------------------------------------
    if (renderMode === "photo") {
      // Layer 1: Base Photo (with subtle color grade) OR calm archival dark backdrop
      if (bgImg && (bgImg.naturalWidth || bgImg.width)) {
        ctx.save();
        try {
          resetCtxDefaults();
          ctx.imageSmoothingEnabled = true;
          ctx.imageSmoothingQuality = "high";
          if ("filter" in ctx) {
            ctx.filter = "contrast(1.09) saturate(1.12) brightness(1.03)";
          }
          const iw = bgImg.naturalWidth || bgImg.width;
          const ih = bgImg.naturalHeight || bgImg.height;
          const scale = Math.max(W / iw, H / ih);
          const dw = iw * scale;
          const dh = ih * scale;
          ctx.drawImage(bgImg, (W - dw) / 2, (H - dh) / 2, dw, dh);
        } finally {
          if ("filter" in ctx) ctx.filter = "none";
          ctx.restore();
        }
        // Layer 2 & 3: Atmospheric edge vignette + localized feathered scrim behind text bounds
        _drawEdgeVignette(ctx, W, H);
        _drawLocalizedFeatheredScrim(ctx, W, H, blockCenterY, fullBlockHeight, isDarkScene, isHighVariance);
      } else {
        ctx.save();
        resetCtxDefaults();
        const grad = ctx.createLinearGradient(0, 0, 0, H);
        grad.addColorStop(0, "#241710");
        grad.addColorStop(1, "#120B07");
        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, W, H);
        ctx.restore();
      }

      // Layer 4: Unified scene-matched editorial border
      _drawVectorFrame(ctx, W, H, state.frameStyle, isDarkScene);
    }

    const accentColor = renderMode === "transparent"
      ? (state.transparentInkMode === "light" ? "#FFF9EE" : "#20140B")
      : (isDarkScene ? "#F3D598" : "#7A4E1D");
    const poemInkColor = isDarkScene ? "#FFF9EE" : "#20140B";
    const eyebrowShadow = isDarkScene ? "rgba(0, 0, 0, 0.68)" : "rgba(255, 250, 240, 0.5)";
    const poemShadow = isDarkScene ? "rgba(0, 0, 0, 0.68)" : "rgba(255, 250, 240, 0.5)";
    const hasTextShadow = renderMode === "photo";

    // Layer 5: Eyebrow + Ornamental Divider
    ctx.save();
    resetCtxDefaults();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = _buildFontStack("latin", 36, true);
    ctx.fillStyle = accentColor;
    if (hasTextShadow) {
      ctx.shadowColor = eyebrowShadow;
      ctx.shadowBlur = 10;
      ctx.shadowOffsetY = 2;
    }
    ctx.fillText(eyebrowText, W / 2, eyebrowY);
    ctx.restore();

    _drawOrnamentalDivider(ctx, W / 2, dividerY, accentColor, eyebrowShadow, hasTextShadow);

    // Carousel indicator tucked inside top safe band
    if (renderMode === "photo" && state.scenes.length > 1) {
      ctx.save();
      resetCtxDefaults();
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = '600 20px "Inter", system-ui, sans-serif';
      ctx.fillStyle = accentColor;
      ctx.globalAlpha = 0.85;
      ctx.fillText(`0${state.activeSlideIndex + 1} / 0${state.scenes.length}`, W / 2, Math.max(84, safeTop - 20));
      ctx.restore();
    }

    // Layer 6: Main Poem / Sher (single crisp fillText pass — zero double-pass nuqta blur)
    ctx.save();
    resetCtxDefaults();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.direction = script === "ur" ? "rtl" : "ltr";
    ctx.font = typo.fontStr;
    ctx.fillStyle = poemInkColor;
    if (hasTextShadow) {
      ctx.shadowColor = poemShadow;
      ctx.shadowBlur = isDarkScene ? 14 : 8;
      ctx.shadowOffsetY = isDarkScene ? 2 : 1;
    }
    typo.lines.forEach((line, idx) => {
      const ly = poemStartY + idx * typo.lineHeight + Math.round(typo.lineHeight / 2);
      ctx.fillText(line, W / 2, ly);
    });
    ctx.restore();

    // Layer 7: Sign-off & Quiet Literary Watermark (explicit LTR so Urdu RTL never flips)
    let metaY = poemEndY + 34;
    if (cleanPen) {
      ctx.save();
      resetCtxDefaults();
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = '400 32px "Charm", Georgia, "Times New Roman", serif';
      ctx.fillStyle = accentColor;
      ctx.globalAlpha = 0.88;
      if (hasTextShadow) {
        ctx.shadowColor = eyebrowShadow;
        ctx.shadowBlur = 8;
        ctx.shadowOffsetY = 1;
      }
      ctx.fillText(`— ${cleanPen}`, W / 2, metaY);
      ctx.restore();
      metaY += 42;
    }

    if (state.includeCredit) {
      ctx.save();
      resetCtxDefaults();
      ctx.textBaseline = "middle";
      ctx.font = '500 18px "Playfair Display", Georgia, "Times New Roman", serif';
      ctx.fillStyle = isDarkScene ? "#FFF9EE" : "#20140B";
      ctx.globalAlpha = 0.50;
      const creditY = Math.min(safeBottom - 10, metaY + (cleanPen ? 0 : 10));
      _drawTrackedText(ctx, "MEHFILVOICESTUDIO.COM", W / 2, creditY, 3.2);
      ctx.restore();
    }

    resetCtxDefaults();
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

    document.querySelectorAll('#instaPositionGroup [role="radio"]').forEach((btn) => {
      const val = btn.getAttribute("data-position");
      const active = val === state.textPositionOverride;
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

    document.querySelectorAll('#instaPhotoScrimGroup [role="radio"]').forEach((btn) => {
      const active = btn.getAttribute("data-scrim") === state.photoScrimMode;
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
          text_zone: VALID_ZONES.has(sc.text_zone) ? sc.text_zone : "center",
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
          _syncControlsUI();
          void _refreshCanvas();
        }
      });
    });

    document.querySelectorAll('#instaPositionGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        const pos = String(btn.getAttribute("data-position") || "auto").toLowerCase();
        if (VALID_POSITIONS.has(pos)) {
          state.textPositionOverride = pos;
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
        const next = btn.getAttribute("data-scrim") || "auto";
        state.photoScrimMode = ["dark", "parchment"].includes(next) ? next : "auto";
        _syncControlsUI();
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
    sampleTextZoneLuminance: _sampleTextZoneLuminance,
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
