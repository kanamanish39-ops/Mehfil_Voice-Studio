/* global window, document, navigator, fetch, Image, File, Blob, URL, CustomEvent, indexedDB, createImageBitmap, showFavToast, attachDialogBehavior */
"use strict";

/**
 * Mehfil Voice Studio — Visual Post Studio (Explicit 3-Way Source Chooser + Auto-Attach Publish Tray)
 * Supports:
 *  1) AI Art Director (Cloudflare Workers AI Gemma 4 + FLUX.2 Klein 4B / FLUX.1 Schnell)
 *  2) My Own Picture (safe raster upload, drag-drop, modal-scoped Ctrl+V paste, EXIF fix, <=1800px)
 *  3) Fallback · Canva / Adobe Express Free Tier (matched search, transparent PNG overlay, import back as-is)
 * Zero unrequested AI calls, per-slide Overlay Mode ("calligraphy" vs "asIs"), monotonic renderSeq guard,
 * lean IndexedDB draft persistence, and synced publish tray inside modal + main /studio composer.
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
  const VALID_SOURCES = new Set(["ai", "custom", "templateImport"]);
  const VALID_OVERLAY_MODES = new Set(["calligraphy", "asIs"]);

  const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;
  const MAX_STORED_IMAGE_DIM = 1800;
  const ALLOWED_RASTER_MIMES = new Set(["image/png", "image/jpeg", "image/jpg", "image/webp"]);

  const IDB_NAME = "mehfil_visual_posts_v1";
  const IDB_VERSION = 1;
  const IDB_STORE = "drafts";
  const IDB_DRAFT_KEY = "activePostDraft";

  const DEFAULT_POEM =
    "ख़ामोशी में भी इक ग़ज़ल छिपी होती है,\nदर्द-ए-दिल से ही शब-ए-ग़म सजी होती है।";

  const SOURCE_LABELS = {
    ai: "AI Art",
    custom: "Own Picture",
    templateImport: "Imported Template",
  };

  const OVERLAY_LABELS = {
    calligraphy: "Mehfil Calligraphy",
    asIs: "As-Is (Finished Graphic)",
  };

  function _createEmptySlide(idx, poemLine) {
    return {
      scene_index: idx + 1,
      poem_line: String(poemLine || DEFAULT_POEM),
      flux_prompt: "",
      text_zone: "center",
      suggested_tint: "warm-amber",
      activeSource: null,
      overlayMode: "calligraphy",
      unseenAiReady: false,
      renderSeq: 0,
      sources: {
        ai: null,
        custom: null,
        templateImport: null,
      },
      attachedPost: null,
    };
  }

  const state = {
    activeTab: "ai", // "ai" | "custom" | "fallback"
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
    dominantPalette: { bg_hex: "#2B1B11", accent_hex: "#D4A373" },
    quota: null,
    configured: false,
    scenes: [_createEmptySlide(0, DEFAULT_POEM)],
    coverSlideIndex: 0,
    preferredCoverSyncMode: "visualCard",
    lastCoverSyncPayload: null,
    caption: "",
    captionDirty: false,
    lastSeedSignature: "",
    rawInputEditedSinceLoad: false,
    hydratedFromDb: false,
    canvasPreviewSeq: 0,
  };

  let _persistTimer = null;
  let _batchRenderTimer = null;
  let _readyPromise = null;
  let _lastTriggerEl = null;

  function _dataUrlToBlob(dataUrl) {
    const raw = String(dataUrl || "");
    const commaIdx = raw.indexOf(",");
    if (!raw.startsWith("data:") || commaIdx === -1) return null;
    try {
      const header = raw.slice(5, commaIdx);
      const mime = header.split(";")[0] || "image/png";
      const b64 = raw.slice(commaIdx + 1);
      const bin = window.atob(b64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) {
        bytes[i] = bin.charCodeAt(i);
      }
      return new Blob([bytes], { type: mime });
    } catch {
      return null;
    }
  }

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

  function _revokeUrl(url) {
    if (url && typeof url === "string" && url.startsWith("blob:")) {
      try {
        URL.revokeObjectURL(url);
      } catch {}
    }
  }

  function _revokeSlideUrls(slide) {
    if (!slide) return;
    _revokeUrl(slide.attachedPost?.objectUrl);
    if (slide.sources) {
      _revokeUrl(slide.sources.custom?.objectUrl);
      _revokeUrl(slide.sources.templateImport?.objectUrl);
    }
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

  function _hasAnyAttachedSlide() {
    return state.scenes.some((sc) => Boolean(sc?.activeSource && sc?.attachedPost?.pngBlob));
  }

  function _getAttachedSlidesList() {
    const out = [];
    state.scenes.forEach((sc, idx) => {
      if (sc?.activeSource && sc?.attachedPost?.pngBlob) {
        out.push({
          slideIndex: idx,
          scene_index: sc.scene_index,
          sourceType: sc.attachedPost.sourceType,
          sourceLabel: sc.attachedPost.sourceLabel || SOURCE_LABELS[sc.activeSource] || "Visual",
          overlayMode: sc.attachedPost.overlayMode || sc.overlayMode || "calligraphy",
          width: sc.attachedPost.width,
          height: sc.attachedPost.height,
          ratio: sc.attachedPost.ratio || state.aspectRatio,
          objectUrl: sc.attachedPost.objectUrl || "",
          pngBlob: sc.attachedPost.pngBlob,
          poem_line: sc.poem_line,
        });
      }
    });
    return out;
  }

  function _getSlideActiveSourceEntry(slide) {
    if (!slide || !slide.activeSource || !VALID_SOURCES.has(slide.activeSource)) return null;
    return slide.sources?.[slide.activeSource] || null;
  }

  function _getSlideBgImg(slide) {
    const entry = _getSlideActiveSourceEntry(slide);
    return entry?.img || null;
  }

  function _seedScenesFromLivePoem({ forceKeepExisting = false } = {}) {
    const ctx = _getLiveStudioContext();
    const text = ctx.poemText || DEFAULT_POEM;
    const beats = _splitPoemLocally(text, state.slideCount);
    const prevScenes = state.scenes;
    const nextScenes = beats.map((line, idx) => {
      const existing = prevScenes[idx];
      if (!existing) return _createEmptySlide(idx, line);
      return {
        ...existing,
        scene_index: idx + 1,
        poem_line: forceKeepExisting ? (existing.poem_line || line) : line,
      };
    });
    if (prevScenes.length > nextScenes.length) {
      for (let i = nextScenes.length; i < prevScenes.length; i++) {
        _revokeSlideUrls(prevScenes[i]);
      }
    }
    state.scenes = nextScenes;
    if (state.activeSlideIndex >= state.scenes.length) {
      state.activeSlideIndex = Math.max(0, state.scenes.length - 1);
    }
    if (!state.penName && ctx.penName) {
      state.penName = ctx.penName;
      const penEl = _byId("instaPenNameInput");
      if (penEl) penEl.value = state.penName;
    }
  }

  async function _decodeUrlImage(url) {
    if (!url) return null;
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
      img.src = url;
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
   * Only exact available weights (Tiro Devanagari Hindi: 400; Noto Serif Devanagari: 500/600) are loaded.
   */
  function sanitizeSignOffText(raw) {
    let clean = String(raw || "").replace(/[\r\n\t]+/g, " ").trim();
    try {
      clean = clean.replace(/\p{Extended_Pictographic}/gu, "");
    } catch {}
    clean = clean
      .replace(/[\u2600-\u27BF]|\uFE0F/g, "")
      .replace(/^[\s—–\-\u2010-\u2015]+/, "")
      .trim();
    return clean.slice(0, 40);
  }

  function drawZeroTofuSignOff(ctx, rawText, centerX, y, opts = {}) {
    const clean = sanitizeSignOffText(rawText);
    if (!ctx || !clean) return 0;
    const isDark = opts.isDark !== false;
    const fontSize = Number(opts.fontSize || 32);
    const fontStr = opts.fontStr || `400 ${fontSize}px "Charm", Georgia, "Times New Roman", serif`;
    const dashHex = opts.dashColor || (isDark ? "#F0D39A" : "#8A5E2B");
    const textHex = opts.textColor || (isDark ? "#F3D598" : "#7A4E1D");
    const hasShadow = Boolean(opts.hasShadow);
    const shadowColor = opts.shadowColor || (isDark ? "rgba(0, 0, 0, 0.68)" : "rgba(255, 250, 240, 0.5)");
    const dashW = Math.round(Number(opts.dashWidth || 22));
    const gap = Math.round(Number(opts.gap || 12));
    const maxW = opts.maxWidth ? Number(opts.maxWidth) : 0;

    ctx.save();
    ctx.globalCompositeOperation = "source-over";
    ctx.direction = "ltr";
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    ctx.font = fontStr;
    const measuredW = ctx.measureText(clean).width;
    const textW = maxW > 0 ? Math.min(maxW, measuredW) : measuredW;
    const totalW = dashW + gap + textW;
    const startX = Math.round(centerX - totalW / 2);

    ctx.globalAlpha = typeof opts.alpha === "number" ? opts.alpha : 0.90;
    if (hasShadow) {
      ctx.shadowColor = shadowColor;
      ctx.shadowBlur = 8;
      ctx.shadowOffsetX = 0;
      ctx.shadowOffsetY = 1;
    }
    ctx.strokeStyle = dashHex;
    ctx.lineWidth = Number(opts.dashLineWidth || 1.6);
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(startX, Math.round(y));
    ctx.lineTo(startX + dashW, Math.round(y));
    ctx.stroke();

    ctx.fillStyle = textHex;
    if (maxW > 0) {
      ctx.fillText(clean, startX + dashW + gap, y, maxW);
    } else {
      ctx.fillText(clean, startX + dashW + gap, y);
    }
    ctx.restore();
    return clean.length;
  }

  async function _preloadCanvasFonts(eyebrowText, poemLine, signOffText) {
    if (!document.fonts || typeof document.fonts.load !== "function") return;
    const cleanSign = sanitizeSignOffText(signOffText);
    const sampleAll = `${eyebrowText || ""} ${poemLine || ""} ${cleanSign}`;
    const latinSample = sampleAll.replace(/[^A-Za-z0-9.,!? \-@]+/g, "").trim() || "Mehfil-e-Sukhan";
    const loads = [
      document.fonts.load('400 44px "Great Vibes"', latinSample),
      document.fonts.load('400 34px "Charm"', cleanSign || latinSample),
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
    // Glue trailing Hindi/Urdu/Latin sentence punctuation onto preceding word so punctuation never orphans alone.
    const collapsed = String(para || "").trim().replace(/\s+([।॥?!,;:\u06D4\u061F\u060C.]+)/g, "$1");
    return collapsed.split(/\s+/).filter(Boolean);
  }

  function _wrapParagraphGreedy(ctx, words, maxWidth) {
    const out = [];
    let current = "";
    for (const word of words) {
      const candidate = current ? `${current} ${word}` : word;
      if (ctx.measureText(candidate).width <= maxWidth) {
        current = candidate;
      } else {
        if (current) out.push(current);
        current = word;
      }
    }
    if (current) out.push(current);
    return out;
  }

  function _lineHasOrphanTrailingWord(ctx, lines, words, maxWidth) {
    if (!words || words.length < 3 || !lines || lines.length < 2) return false;
    const last = String(lines[lines.length - 1] || "").trim();
    const lastWords = last.split(/\s+/).filter(Boolean);
    if (lastWords.length <= 1) return true;
    return ctx.measureText(last).width < maxWidth * 0.22;
  }

  function _rebalanceOrphanParagraph(ctx, lines, maxWidth) {
    if (!lines || lines.length < 2) return lines;
    const head = lines.slice(0, -2);
    const tailWords = [...lines[lines.length - 2].split(/\s+/), ...lines[lines.length - 1].split(/\s+/)].filter(Boolean);
    if (tailWords.length < 3) return lines;

    let bestPair = null;
    let bestScore = Infinity;
    for (let splitAt = tailWords.length - 2; splitAt >= 1; splitAt--) {
      const left = tailWords.slice(0, splitAt).join(" ");
      const right = tailWords.slice(splitAt).join(" ");
      const lw = ctx.measureText(left).width;
      const rw = ctx.measureText(right).width;
      if (lw > maxWidth || rw > maxWidth) continue;
      const rightCount = tailWords.length - splitAt;
      const rightThin = rightCount <= 1 || rw < maxWidth * 0.22;
      const leftThin = splitAt <= 1 && tailWords.length >= 4;
      const penalty = (rightThin ? 100000 : 0) + (leftThin ? 20000 : 0);
      const score = penalty + Math.abs(lw - rw);
      if (score < bestScore) {
        bestScore = score;
        bestPair = [left, right];
      }
    }
    return bestPair ? [...head, bestPair[0], bestPair[1]] : lines;
  }

  function _wrapLinesForCanvas(ctx, rawText, maxWidth, fontStr, script = "hi", options = {}) {
    ctx.font = fontStr;
    ctx.direction = script === "ur" ? "rtl" : "ltr";
    const rebalanceOrphans = options.rebalanceOrphans !== false;
    const paragraphs = String(rawText || "").split(/\n+/);
    const wrapped = [];
    let orphanCount = 0;

    for (const para of paragraphs) {
      const words = _tokenizeParagraphKeepingPunctuation(para);
      if (!words.length) continue;
      let pLines = _wrapParagraphGreedy(ctx, words, maxWidth);
      if (_lineHasOrphanTrailingWord(ctx, pLines, words, maxWidth)) {
        if (rebalanceOrphans) {
          pLines = _rebalanceOrphanParagraph(ctx, pLines, maxWidth);
        }
        if (_lineHasOrphanTrailingWord(ctx, pLines, words, maxWidth)) {
          orphanCount += 1;
        }
      }
      wrapped.push(...pLines);
    }
    return {
      lines: wrapped.length ? wrapped : [String(rawText || "").trim() || DEFAULT_POEM],
      orphanCount,
    };
  }

  function _fitPoemTypography(ctx, poemLine, script, maxWidth, maxHeight, ratio) {
    const baseSize = script === "hi"
      ? (ratio === "9:16" ? 64 : 60)
      : (script === "ur" ? (ratio === "9:16" ? 62 : 58) : (ratio === "9:16" ? 68 : 64));
    const minSize = 28;
    const stepFloor = Math.max(48, baseSize - 6);
    const lineMult = script === "ur" ? 1.95 : (script === "hi" ? 1.68 : 1.6);

    for (let size = baseSize; size >= minSize; size -= 2) {
      const fontStr = _buildFontStack(script, size, false);
      const rawGreedy = _wrapLinesForCanvas(ctx, poemLine, maxWidth, fontStr, script, { rebalanceOrphans: false });
      const lh = Math.round(size * lineMult);
      const greedyH = rawGreedy.lines.length * lh;
      if (greedyH <= maxHeight && rawGreedy.lines.length <= 12) {
        if (rawGreedy.orphanCount === 0) {
          return { fontStr, lines: rawGreedy.lines, size, lineHeight: lh, totalHeight: greedyH };
        }
        // First try uniform step-down up to 6px (>=48px) so all lines keep the exact same size cleanly without rebalancing
        for (let trySz = size - 2; trySz >= stepFloor; trySz -= 2) {
          const tryFont = _buildFontStack(script, trySz, false);
          const stepped = _wrapLinesForCanvas(ctx, poemLine, maxWidth, tryFont, script, { rebalanceOrphans: false });
          const steppedLh = Math.round(trySz * lineMult);
          const steppedH = stepped.lines.length * steppedLh;
          if (stepped.orphanCount === 0 && steppedH <= maxHeight && stepped.lines.length <= rawGreedy.lines.length) {
            return { fontStr: tryFont, lines: stepped.lines, size: trySz, lineHeight: steppedLh, totalHeight: steppedH };
          }
        }
        // Otherwise apply clean midpoint word re-balance at uniform size
        const balanced = _wrapLinesForCanvas(ctx, poemLine, maxWidth, fontStr, script, { rebalanceOrphans: true });
        const balH = balanced.lines.length * lh;
        if (balH <= maxHeight && balanced.lines.length <= 12) {
          return { fontStr, lines: balanced.lines, size, lineHeight: lh, totalHeight: balH };
        }
      }
    }
    const fallbackFont = _buildFontStack(script, minSize, false);
    const fallbackWrap = _wrapLinesForCanvas(ctx, poemLine, maxWidth, fallbackFont, script, { rebalanceOrphans: true });
    const fallbackLines = fallbackWrap.lines.slice(0, 12);
    const fallbackLh = Math.round(minSize * lineMult);
    return {
      fontStr: fallbackFont,
      lines: fallbackLines,
      size: minSize,
      lineHeight: fallbackLh,
      totalHeight: fallbackLines.length * fallbackLh,
    };
  }

  function _computeSampleCanvas(bgImg, W, H) {
    const sw = 90;
    const sh = Math.max(90, Math.round((sw * H) / W));
    const sampleCanvas = document.createElement("canvas");
    sampleCanvas.width = sw;
    sampleCanvas.height = sh;
    const sctx = sampleCanvas.getContext("2d", { willReadFrequently: true });
    if (!sctx) return null;
    const iw = bgImg.naturalWidth || bgImg.width;
    const ih = bgImg.naturalHeight || bgImg.height;
    const scale = Math.max(sw / iw, sh / ih);
    const dw = iw * scale;
    const dh = ih * scale;
    sctx.drawImage(bgImg, (sw - dw) / 2, (sh - dh) / 2, dw, dh);
    return { sctx, sw, sh };
  }

  function _sampleZoneFromContext(sctx, sw, sh, zone) {
    const x0 = Math.round(sw * 0.12);
    const x1 = Math.round(sw * 0.88);
    const yFrac = zone === "upper" ? [0.10, 0.46] : (zone === "lower" ? [0.54, 0.90] : [0.28, 0.72]);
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

  /**
   * Samples drawn image pixels inside the target text zone on a 90px-wide offscreen canvas
   * to derive ONE unified contrast decision (`isDarkScene`, `isHighVariance`).
   */
  function _sampleTextZoneLuminance(bgImg, W, H, zone) {
    if (!bgImg || !(bgImg.naturalWidth || bgImg.width)) {
      return { isDarkScene: true, isHighVariance: false, mean: 0.12, p15: 0.08, p85: 0.18, stdDev: 0.04 };
    }
    const sampled = _computeSampleCanvas(bgImg, W, H);
    if (!sampled) {
      return { isDarkScene: true, isHighVariance: false, mean: 0.15, p15: 0.1, p85: 0.25, stdDev: 0.05 };
    }
    return _sampleZoneFromContext(sampled.sctx, sampled.sw, sampled.sh, zone);
  }

  function _chooseCalmestTextZone(bgImg, W, H) {
    if (!bgImg || !(bgImg.naturalWidth || bgImg.width)) return "center";
    const sampled = _computeSampleCanvas(bgImg, W, H);
    if (!sampled) return "center";
    let bestZone = "center";
    let bestScore = Infinity;
    for (const candidate of ["center", "upper", "lower"]) {
      const stats = _sampleZoneFromContext(sampled.sctx, sampled.sw, sampled.sh, candidate);
      const calmScore = stats.stdDev + (stats.p85 - stats.p15) * 0.45;
      if (calmScore < bestScore - 0.015) {
        bestScore = calmScore;
        bestZone = candidate;
      }
    }
    return bestZone;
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

  async function _composeVisualToCanvas(canvas, cfg) {
    const {
      width: W,
      height: H,
      bgImg = null,
      renderMode = "photo", // "photo" | "asIs" | "transparent"
      poemLine = DEFAULT_POEM,
      eyebrowText = "Mehfil-e-Sukhan",
      signOff = "",
      includeCredit = true,
      stampSignature = true,
      resolvedZone = "center",
      frameStyle = "minimal-hairline",
      photoScrimMode = "auto",
      transparentInkMode = "dark",
      sourceType = null,
      slideBadgeText = "",
      reelSafeMargins = false,
      reserveBottomForWaveform = false,
      abortCheck = null,
    } = cfg || {};

    canvas.width = W;
    canvas.height = H;

    if (renderMode !== "asIs") {
      await _preloadCanvasFonts(eyebrowText, poemLine, signOff);
      if (abortCheck && abortCheck()) return { width: W, height: H, isDarkScene: true, overlayMode: renderMode, waveformBox: null };
    }

    const ctx = canvas.getContext("2d");
    if (!ctx) return { width: W, height: H, isDarkScene: true, overlayMode: renderMode, waveformBox: null };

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

    // Strict As-Is mode: zero Mehfil calligraphy, zero scrims, zero borders, zero watermark;
    // applies 2-step smooth ambient blurred bleed when aspect ratios differ (> 0.03).
    if (renderMode === "asIs" && bgImg && (bgImg.naturalWidth || bgImg.width)) {
      ctx.save();
      resetCtxDefaults();
      ctx.fillStyle = "#121622";
      ctx.fillRect(0, 0, W, H);
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = "high";
      const iw = bgImg.naturalWidth || bgImg.width;
      const ih = bgImg.naturalHeight || bgImg.height;
      const srcAspect = iw / ih;
      const targetAspect = W / H;
      if (Math.abs(srcAspect - targetAspect) <= 0.03) {
        const scale = Math.max(W / iw, H / ih);
        const dw = iw * scale;
        const dh = ih * scale;
        ctx.drawImage(bgImg, (W - dw) / 2, (H - dh) / 2, dw, dh);
      } else {
        const bleedW = 24;
        const bleedH = Math.max(24, Math.round((bleedW * H) / W));
        const tiny = document.createElement("canvas");
        tiny.width = bleedW;
        tiny.height = bleedH;
        const tctx = tiny.getContext("2d");
        if (tctx) {
          const covScale = Math.max(bleedW / iw, bleedH / ih);
          const bw = iw * covScale;
          const bh = ih * covScale;
          tctx.drawImage(bgImg, (bleedW - bw) / 2, (bleedH - bh) / 2, bw, bh);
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
        ctx.drawImage(bgImg, (W - fgW) / 2, (H - fgH) / 2, fgW, fgH);
      }
      ctx.restore();
      resetCtxDefaults();
      return { width: W, height: H, isDarkScene: true, overlayMode: "asIs", waveformBox: null };
    }

    const script = _detectScript(poemLine);
    const ratioKey = W > H ? "16:9" : (Math.abs(W - H) < 4 ? "1:1" : (H / W >= 1.65 ? "9:16" : "4:5"));
    let finalZone = "center";
    if (VALID_ZONES.has(resolvedZone)) {
      finalZone = resolvedZone;
    } else if (bgImg && (bgImg.naturalWidth || bgImg.width)) {
      finalZone = _chooseCalmestTextZone(bgImg, W, H);
    }

    // Unified contrast source of truth
    let isDarkScene = true;
    let isHighVariance = false;
    const isCustomSource = sourceType === "custom";
    if (renderMode === "transparent") {
      isDarkScene = transparentInkMode === "light";
    } else if (isCustomSource && (photoScrimMode === "dark" || photoScrimMode === "parchment")) {
      isDarkScene = photoScrimMode !== "parchment";
      isHighVariance = false;
    } else {
      const lum = _sampleTextZoneLuminance(bgImg, W, H, finalZone);
      isDarkScene = lum.isDarkScene;
      isHighVariance = lum.isHighVariance;
    }

    let safeTop;
    let safeBottom;
    if (reelSafeMargins) {
      safeTop = W > H ? Math.round(H * 0.12) : Math.round(H * 0.185);
      safeBottom = W > H ? Math.round(H * 0.86) : Math.round(H * 0.78);
    } else {
      safeTop = ratioKey === "9:16" ? Math.round(H * 0.20) : Math.round(H * (ratioKey === "4:5" ? 0.10 : 0.11));
      safeBottom = ratioKey === "9:16" ? Math.round(H * 0.74) : Math.round(H * (ratioKey === "4:5" ? 0.86 : 0.85));
    }
    const padX = Math.round(W * 0.115);
    const visiblePen = stampSignature ? sanitizeSignOffText(signOff) : "";
    const reserveWave = Boolean(reserveBottomForWaveform) && renderMode !== "asIs";
    const waveSlotH = reserveWave ? Math.round(Math.max(52, Math.min(76, H * 0.036))) + 18 : 0;
    const headerReserve = 82;
    const footerReserve = (visiblePen ? 46 : 0) + waveSlotH + (includeCredit ? 36 : 0) + 18;
    const usableTotalH = Math.max(260, safeBottom - safeTop);
    const maxPoemH = Math.max(150, usableTotalH - headerReserve - footerReserve);
    const maxPoemW = W - padX * 2;

    const typo = _fitPoemTypography(ctx, poemLine, script, maxPoemW, maxPoemH, ratioKey);
    const minPoemStartY = safeTop + headerReserve;
    const maxPoemStartY = Math.max(minPoemStartY, safeBottom - footerReserve - typo.totalHeight);

    let poemStartY;
    if (finalZone === "upper") {
      poemStartY = minPoemStartY + Math.min(28, Math.round((maxPoemStartY - minPoemStartY) * 0.15));
    } else if (finalZone === "lower") {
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

    if (renderMode === "photo") {
      // Opaque base guarantees zero alpha=0 pixels even with transparent user assets
      ctx.save();
      resetCtxDefaults();
      const baseGrad = ctx.createLinearGradient(0, 0, 0, H);
      baseGrad.addColorStop(0, "#241710");
      baseGrad.addColorStop(1, "#121622");
      ctx.fillStyle = baseGrad;
      ctx.fillRect(0, 0, W, H);
      ctx.restore();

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
        _drawEdgeVignette(ctx, W, H);
        _drawLocalizedFeatheredScrim(ctx, W, H, blockCenterY, fullBlockHeight, isDarkScene, isHighVariance);
      }
      _drawVectorFrame(ctx, W, H, frameStyle, isDarkScene);
    }

    const accentColor = renderMode === "transparent"
      ? (transparentInkMode === "light" ? "#FFF9EE" : "#20140B")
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

    if (renderMode === "photo" && slideBadgeText) {
      ctx.save();
      resetCtxDefaults();
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = '600 20px "Inter", system-ui, sans-serif';
      ctx.fillStyle = accentColor;
      ctx.globalAlpha = 0.85;
      ctx.fillText(slideBadgeText, W / 2, Math.max(84, safeTop - 20));
      ctx.restore();
    }

    // Layer 6: Main Poem / Sher (single crisp pass — zero nuqta blur)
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

    // Layer 7: Sign-off (Zero-Tofu Vector Hairline Dash) & Quiet Waveform-Safe Literary Watermark
    let cursorMetaY = poemEndY + (visiblePen ? 32 : 18);
    if (visiblePen) {
      drawZeroTofuSignOff(ctx, visiblePen, W / 2, cursorMetaY, {
        isDark: isDarkScene,
        dashColor: isDarkScene ? "#F0D39A" : "#8A5E2B",
        textColor: accentColor,
        fontSize: 32,
        dashWidth: 22,
        dashLineWidth: 1.6,
        gap: 12,
        alpha: 0.90,
        hasShadow: hasTextShadow,
        shadowColor: eyebrowShadow,
      });
      cursorMetaY += 34;
    }

    let waveformBox = null;
    if (reserveWave) {
      const boxH = Math.max(48, Math.round(Math.min(74, Math.max(52, H * 0.035)) / 2) * 2);
      const boxW = Math.max(360, Math.round((W * 0.64) / 2) * 2);
      const boxX = Math.round(((W - boxW) / 2) / 2) * 2;
      const boxY = Math.round((cursorMetaY + 4) / 2) * 2;
      waveformBox = { x: boxX, y: boxY, width: boxW, height: boxH };
      cursorMetaY = boxY + boxH + 14;
    }

    if (includeCredit) {
      ctx.save();
      resetCtxDefaults();
      ctx.textBaseline = "middle";
      ctx.font = '500 18px "Playfair Display", Georgia, "Times New Roman", serif';
      ctx.fillStyle = isDarkScene ? "#FFF9EE" : "#20140B";
      ctx.globalAlpha = 0.50;
      const creditY = Math.min(safeBottom - 10, cursorMetaY + 12);
      _drawTrackedText(ctx, "MEHFILVOICESTUDIO.COM", W / 2, creditY, 3.2);
      ctx.restore();
    }

    resetCtxDefaults();
    return { width: W, height: H, isDarkScene, overlayMode: renderMode, waveformBox };
  }

  async function renderCanvasToElement(canvas, opts = {}) {
    if (!canvas) return;
    const isLivePreview = canvas.id === "instaCardCanvas";
    const previewSeq = isLivePreview ? ++state.canvasPreviewSeq : 0;

    const slideIdx = typeof opts.slideIndex === "number" ? opts.slideIndex : state.activeSlideIndex;
    const activeScene = state.scenes[slideIdx] || state.scenes[0] || _createEmptySlide(0, DEFAULT_POEM);
    const bgImg = _getSlideBgImg(activeScene);

    let renderMode = "photo";
    if (opts.transparent) {
      renderMode = "transparent";
    } else if ((opts.asIs || activeScene.overlayMode === "asIs") && bgImg && (bgImg.naturalWidth || bgImg.width)) {
      renderMode = "asIs";
    }

    const [W, H] = CARD_DIMENSIONS[state.aspectRatio] || [1080, 1080];
    let resolvedZone = "auto";
    if (state.textPositionOverride !== "auto") {
      resolvedZone = state.textPositionOverride;
    } else if (activeScene.activeSource === "ai" && VALID_ZONES.has(activeScene.sources?.ai?.textZone || activeScene.text_zone)) {
      resolvedZone = activeScene.sources?.ai?.textZone || activeScene.text_zone;
    } else if (!bgImg && VALID_ZONES.has(activeScene.text_zone)) {
      resolvedZone = activeScene.text_zone;
    }

    await _composeVisualToCanvas(canvas, {
      width: W,
      height: H,
      bgImg,
      renderMode,
      poemLine: String(activeScene.poem_line || DEFAULT_POEM).trim() || DEFAULT_POEM,
      eyebrowText: "Mehfil-e-Sukhan",
      signOff: String(state.penName || "").trim().slice(0, 40),
      includeCredit: Boolean(state.includeCredit),
      stampSignature: true,
      resolvedZone,
      frameStyle: state.frameStyle,
      photoScrimMode: state.photoScrimMode,
      transparentInkMode: state.transparentInkMode,
      sourceType: activeScene.activeSource,
      slideBadgeText: state.scenes.length > 1 ? `0${slideIdx + 1} / 0${state.scenes.length}` : "",
      reelSafeMargins: false,
      abortCheck: () => isLivePreview && previewSeq !== state.canvasPreviewSeq,
    });
  }

  /**
   * Reusable target-size renderer for Cover Page Studio (`1080×1920`, `1080×1440`, `1920×1080`, `1080×1080`).
   * Reuses cached caller bitmap when passed or safely decodes & closes payload.sourceBlob internally.
   */
  async function renderVisualToCanvas(targetCanvas, payload, options = {}) {
    if (!targetCanvas || !payload) return { width: 1080, height: 1920, isDarkScene: true };
    const W = Math.max(64, Number(options.width || targetCanvas.width || 1080));
    const H = Math.max(64, Number(options.height || targetCanvas.height || 1920));
    let ownedBitmap = null;
    let ownedUrl = "";
    let drawImg = options.bitmap || null;

    try {
      if (!drawImg && payload.sourceBlob) {
        if (typeof createImageBitmap === "function") {
          try {
            ownedBitmap = await createImageBitmap(payload.sourceBlob, { imageOrientation: "from-image" });
            drawImg = ownedBitmap;
          } catch {
            try {
              ownedBitmap = await createImageBitmap(payload.sourceBlob);
              drawImg = ownedBitmap;
            } catch {
              ownedBitmap = null;
            }
          }
        }
        if (!drawImg) {
          ownedUrl = URL.createObjectURL(payload.sourceBlob);
          drawImg = await _decodeUrlImage(ownedUrl);
        }
      }

      const mode = payload.overlayMode === "asIs" && drawImg ? "asIs" : "photo";
      return await _composeVisualToCanvas(targetCanvas, {
        width: W,
        height: H,
        bgImg: drawImg,
        renderMode: mode,
        poemLine: String(payload.poemText || DEFAULT_POEM).trim() || DEFAULT_POEM,
        eyebrowText: String(payload.eyebrow || "Mehfil-e-Sukhan"),
        signOff: String(payload.signOff || "").trim().slice(0, 40),
        includeCredit: typeof options.showFooter === "boolean" ? options.showFooter : Boolean(payload.showFooter),
        stampSignature: options.stampSignature !== false,
        resolvedZone: VALID_ZONES.has(payload.textZone) ? payload.textZone : "auto",
        frameStyle: options.frameStyle || payload.frameStyle || state.frameStyle || "minimal-hairline",
        photoScrimMode: options.photoScrimMode || payload.photoScrimMode || state.photoScrimMode || "auto",
        transparentInkMode: state.transparentInkMode,
        sourceType: payload.sourceType,
        slideBadgeText: options.slideBadgeText || "",
        reelSafeMargins: Boolean(options.reelSafeMargins),
        reserveBottomForWaveform: Boolean(options.reserveBottomForWaveform),
      });
    } finally {
      if (ownedBitmap && typeof ownedBitmap.close === "function") {
        try {
          ownedBitmap.close();
        } catch {}
      }
      _revokeUrl(ownedUrl);
    }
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

  async function _exportCanvasBlob(canvas) {
    return new Promise((resolve) => {
      canvas.toBlob((blob) => resolve(blob), "image/png");
    });
  }

  function _serializeSingleSlideSync(slide, idx) {
    const srcKey = slide?.activeSource && VALID_SOURCES.has(slide.activeSource) ? slide.activeSource : null;
    const srcEntry = srcKey ? slide.sources?.[srcKey] : null;
    if (!slide || !srcKey || !srcEntry) return null;
    if (!srcEntry.blob && srcEntry.dataUrl) {
      srcEntry.blob = _dataUrlToBlob(srcEntry.dataUrl);
    }
    if (!srcEntry.blob) return null;

    let textZone = "auto";
    if (state.textPositionOverride !== "auto") {
      textZone = state.textPositionOverride;
    } else if (srcKey === "ai" && VALID_ZONES.has(srcEntry.textZone || slide.text_zone)) {
      textZone = srcEntry.textZone || slide.text_zone;
    }

    return {
      slideIndex: idx,
      scene_index: slide.scene_index,
      sourceType: srcKey,
      sourceLabel: SOURCE_LABELS[srcKey] || "Visual",
      overlayMode: slide.overlayMode === "asIs" ? "asIs" : "calligraphy",
      sourceBlob: srcEntry.blob,
      blobSize: srcEntry.blob.size || 0,
      frameStyle: state.frameStyle,
      photoScrimMode: state.photoScrimMode,
      textZone,
      poemText: String(slide.poem_line || DEFAULT_POEM).trim() || DEFAULT_POEM,
      eyebrow: "Mehfil-e-Sukhan",
      signOff: sanitizeSignOffText(state.penName),
      showFooter: Boolean(state.includeCredit),
      slideCount: state.scenes.length,
      slideNumber: slide.scene_index,
    };
  }

  function _buildCoverSyncPayload() {
    const safeCoverIdx = Math.max(0, Math.min(state.scenes.length - 1, Number(state.coverSlideIndex) || 0));
    state.coverSlideIndex = safeCoverIdx;
    const readySlides = [];
    state.scenes.forEach((sc, idx) => {
      const sObj = _serializeSingleSlideSync(sc, idx);
      if (sObj) readySlides.push(sObj);
    });

    const preferredCover = _serializeSingleSlideSync(state.scenes[safeCoverIdx], safeCoverIdx);
    const lead = preferredCover || readySlides[0] || null;
    const nowTs = Date.now();
    if (!lead) {
      return {
        cleared: true,
        coverSlideIndex: safeCoverIdx,
        readySlides: [],
        sourceType: null,
        sourceLabel: "",
        overlayMode: "calligraphy",
        sourceBlob: null,
        frameStyle: state.frameStyle,
        photoScrimMode: state.photoScrimMode,
        textZone: "auto",
        poemText: "",
        eyebrow: "Mehfil-e-Sukhan",
        signOff: "",
        showFooter: Boolean(state.includeCredit),
        updatedAt: nowTs,
      };
    }

    return {
      ...lead,
      cleared: false,
      coverSlideIndex: safeCoverIdx,
      readySlides: readySlides.map((s) => ({ ...s, updatedAt: nowTs })),
      slideCount: state.scenes.length,
      updatedAt: nowTs,
    };
  }

  function _emitCoverSync() {
    const payload = _buildCoverSyncPayload();
    state.lastCoverSyncPayload = payload;
    _syncCoverBadgeUi();
    try {
      document.dispatchEvent(new CustomEvent("mehfil:visual-cover-sync", { detail: payload }));
    } catch {}
    return payload;
  }

  function _syncCoverBadgeUi() {
    const pill = _byId("instaCoverSyncBadge");
    const pinBtn = _byId("instaPinCoverSlideBtn");
    const safeCoverIdx = Math.max(0, Math.min(state.scenes.length - 1, Number(state.coverSlideIndex) || 0));
    const coverSlide = state.scenes[safeCoverIdx];
    const hasCoverSource = Boolean(coverSlide?.activeSource && _getSlideBgImg(coverSlide));
    const syncState = window.MehfilCoverSync?.getSyncState?.();
    const isUnlinked = syncState?.coverSyncMode === "unlinked";

    if (pill) {
      if (!hasCoverSource) {
        pill.textContent = "Attach an image above to auto-sync Cover Page Studio (Frame 0)";
        pill.classList.remove("is-ready");
      } else if (isUnlinked) {
        pill.textContent = `Visual Slide ${safeCoverIdx + 1} ready · Cover Studio currently Unlinked`;
        pill.classList.remove("is-ready");
      } else {
        const srcText = SOURCE_LABELS[coverSlide.activeSource] || "Visual";
        pill.textContent = `🖼️ Slide ${safeCoverIdx + 1} (${srcText}) Synced to Cover Page Studio (Frame 0)`;
        pill.classList.add("is-ready");
      }
    }

    if (pinBtn) {
      const showPin = state.scenes.length > 1;
      pinBtn.classList.toggle("hidden", !showPin);
      if (showPin) {
        const isCurrentPinned = state.activeSlideIndex === safeCoverIdx;
        pinBtn.setAttribute("aria-pressed", isCurrentPinned ? "true" : "false");
        pinBtn.classList.toggle("is-active", isCurrentPinned);
        pinBtn.textContent = isCurrentPinned
          ? `📌 Slide ${state.activeSlideIndex + 1} Pinned as Cover (Frame 0)`
          : `📌 Set Slide ${state.activeSlideIndex + 1} as Cover (Frame 0)`;
      }
    }
  }

  async function renderAndAttachSlide(idx, { syncAfter = true, syncCover = true } = {}) {
    const slide = state.scenes[idx];
    if (!slide) return null;
    if (!slide.activeSource || !_getSlideBgImg(slide)) {
      _revokeUrl(slide.attachedPost?.objectUrl);
      slide.attachedPost = null;
      if (idx === state.activeSlideIndex) {
        await _refreshCanvas();
      }
      if (syncAfter) {
        _syncControlsUI();
        _syncPublishTrayAndMainCard();
        _schedulePersistDraft();
      }
      if (syncCover && idx === state.coverSlideIndex) {
        _emitCoverSync();
      }
      return null;
    }

    const seq = ++slide.renderSeq;
    const offscreen = document.createElement("canvas");
    const effectiveMode = slide.overlayMode === "asIs" ? "asIs" : "photo";
    await renderCanvasToElement(offscreen, {
      transparent: false,
      asIs: effectiveMode === "asIs",
      slideIndex: idx,
    });
    if (seq !== slide.renderSeq) return null;

    const blob = await _exportCanvasBlob(offscreen);
    if (!blob || seq !== slide.renderSeq) return null;

    const [W, H] = CARD_DIMENSIONS[state.aspectRatio] || [1080, 1080];
    const objectUrl = URL.createObjectURL(blob);
    if (seq !== slide.renderSeq) {
      _revokeUrl(objectUrl);
      return null;
    }

    _revokeUrl(slide.attachedPost?.objectUrl);
    slide.attachedPost = {
      pngBlob: blob,
      objectUrl,
      width: W,
      height: H,
      sourceType: slide.activeSource,
      overlayMode: effectiveMode,
      sourceLabel: SOURCE_LABELS[slide.activeSource] || "Visual",
      ratio: state.aspectRatio,
      updatedAt: Date.now(),
    };

    if (idx === state.activeSlideIndex && !state.previewTransparent) {
      const liveCanvas = _byId("instaCardCanvas");
      if (liveCanvas) {
        liveCanvas.width = W;
        liveCanvas.height = H;
        const lctx = liveCanvas.getContext("2d");
        if (lctx) {
          lctx.clearRect(0, 0, W, H);
          lctx.drawImage(offscreen, 0, 0);
        }
      }
      const stage = _byId("instaPreviewStage");
      if (stage) {
        stage.classList.remove("is-checkerboard");
        stage.setAttribute("data-aspect-ratio", state.aspectRatio);
      }
    }

    if (syncAfter) {
      _syncControlsUI();
      _syncPublishTrayAndMainCard();
      _schedulePersistDraft();
    }
    if (syncCover && idx === state.coverSlideIndex) {
      _emitCoverSync();
    }
    return slide.attachedPost;
  }

  async function renderAndAttachAllActiveSlides() {
    for (let i = 0; i < state.scenes.length; i++) {
      if (state.scenes[i]?.activeSource && _getSlideBgImg(state.scenes[i])) {
        await renderAndAttachSlide(i, { syncAfter: false, syncCover: false });
      }
    }
    if (!state.scenes[state.activeSlideIndex]?.activeSource || state.previewTransparent) {
      await _refreshCanvas();
    }
    _syncControlsUI();
    _syncPublishTrayAndMainCard();
    _schedulePersistDraft();
    _emitCoverSync();
  }

  function _scheduleReattachActiveSlides() {
    if (_batchRenderTimer) clearTimeout(_batchRenderTimer);
    _batchRenderTimer = setTimeout(() => {
      _batchRenderTimer = null;
      void renderAndAttachAllActiveSlides();
    }, 180);
  }

  function _buildAutoCaption() {
    const lines = state.scenes
      .map((sc) => String(sc?.poem_line || "").trim())
      .filter(Boolean);
    const body = lines.join("\n\n").slice(0, 1400) || DEFAULT_POEM;
    const pen = String(state.penName || "").trim();
    const sigPart = pen ? `\n— ${pen}` : "";
    const script = _detectScript(body);
    let tags = "#MehfilVoiceStudio #Shayari #HindiPoetry #PoetryCommunity";
    if (script === "ur") {
      tags = "#MehfilVoiceStudio #UrduShayari #Ghazal #UrduPoetry";
    } else if (_getLiveStudioContext().mode === "story") {
      tags = "#MehfilVoiceStudio #Kahani #AudioStory #HindiLiterature";
    }
    return `${body}${sigPart}\n\nCreated with Mehfil Voice Studio\n${tags}`;
  }

  function _supportsNativeFileShare() {
    if (typeof navigator.share !== "function") return false;
    if (typeof navigator.canShare !== "function") return false;
    try {
      const dummy = new File([new Uint8Array(4)], "test.png", { type: "image/png" });
      return Boolean(navigator.canShare({ files: [dummy] }));
    } catch {
      return false;
    }
  }

  function _dispatchPostAssetUpdated() {
    const attached = _getAttachedSlidesList();
    try {
      window.dispatchEvent(
        new CustomEvent("mehfil:post-asset-updated", {
          detail: {
            readyCount: attached.length,
            totalSlides: state.scenes.length,
            aspectRatio: state.aspectRatio,
            activeSlideIndex: state.activeSlideIndex,
            caption: state.caption,
            slides: attached,
          },
        })
      );
    } catch {}
  }

  function _syncPublishTrayAndMainCard({ skipTextareaWrite = false } = {}) {
    const attachedList = _getAttachedSlidesList();
    const readyCount = attachedList.length;
    const totalSlides = state.scenes.length;
    const activeSlide = state.scenes[state.activeSlideIndex];
    const activeAttached = activeSlide?.attachedPost || null;

    if (!state.captionDirty && !state.caption) {
      state.caption = _buildAutoCaption();
    }

    const readyPill = _byId("instaReadyCountPill");
    if (readyPill) {
      readyPill.textContent = `${readyCount} / ${totalSlides} slide${totalSlides === 1 ? "" : "s"} ready`;
      readyPill.classList.toggle("is-ready", readyCount > 0);
    }

    const summaryEl = _byId("instaAttachedSummary");
    if (summaryEl) {
      if (activeAttached) {
        const srcText = activeAttached.sourceLabel || SOURCE_LABELS[activeSlide.activeSource] || "Visual";
        const modeText = OVERLAY_LABELS[activeAttached.overlayMode] || "Mehfil Calligraphy";
        summaryEl.textContent = `Slide ${state.activeSlideIndex + 1} attached · ${srcText} · ${modeText} · ${activeAttached.width}×${activeAttached.height} PNG`;
      } else if (readyCount > 0) {
        summaryEl.textContent = `Slide ${state.activeSlideIndex + 1} has no image attached yet (${readyCount} other slide${readyCount > 1 ? "s" : ""} ready).`;
      } else {
        summaryEl.textContent =
          "Pick AI Art, upload your own picture, or import an exported template to attach a 1080px PNG.";
      }
    }

    const captionInput = _byId("instaCaptionInput");
    if (captionInput && !skipTextareaWrite && document.activeElement !== captionInput) {
      captionInput.value = state.caption;
    }

    const allBtn = _byId("instaDownloadAllBtn");
    if (allBtn) {
      const showAll = readyCount >= 1 && (totalSlides > 1 || readyCount > 1);
      allBtn.classList.toggle("hidden", !showAll);
      allBtn.textContent = `📦 Download All Ready Slides (${readyCount})`;
    }

    const shareBtn = _byId("instaShareCurrentBtn");
    if (shareBtn) {
      const showShare = _supportsNativeFileShare();
      shareBtn.hidden = !showShare;
      shareBtn.classList.toggle("hidden", !showShare);
    }

    _dispatchPostAssetUpdated();
  }

  function _clearCandidateDom(container) {
    while (container.firstChild) container.removeChild(container.firstChild);
  }

  function _renderCandidateStrip() {
    const section = _byId("instaCandidateSection");
    const strip = _byId("instaCandidateStrip");
    if (!section || !strip) return;
    _clearCandidateDom(strip);

    const activeSlide = state.scenes[state.activeSlideIndex];
    if (!activeSlide || !activeSlide.sources) {
      section.classList.add("hidden");
      return;
    }

    const keys = ["ai", "custom", "templateImport"].filter((k) => Boolean(activeSlide.sources[k]));
    if (!keys.length) {
      section.classList.add("hidden");
      return;
    }

    section.classList.remove("hidden");
    keys.forEach((kind) => {
      const srcEntry = activeSlide.sources[kind];
      const isSelected = activeSlide.activeSource === kind;
      const isUnseenAi = kind === "ai" && Boolean(activeSlide.unseenAiReady) && !isSelected;

      const wrap = document.createElement("div");
      wrap.className = `insta-candidate-card${isSelected ? " is-selected" : ""}`;

      const selectBtn = document.createElement("button");
      selectBtn.type = "button";
      selectBtn.className = "insta-candidate-btn";
      selectBtn.setAttribute("data-candidate-source", kind);
      selectBtn.setAttribute("aria-pressed", isSelected ? "true" : "false");

      const thumbUrl = srcEntry.objectUrl || srcEntry.dataUrl || "";
      if (thumbUrl) {
        const img = document.createElement("img");
        img.src = thumbUrl;
        img.alt = `${SOURCE_LABELS[kind]} candidate thumbnail`;
        img.className = "insta-candidate-thumb";
        selectBtn.appendChild(img);
      }

      const infoCol = document.createElement("div");
      infoCol.className = "insta-candidate-info";

      const title = document.createElement("span");
      title.className = "insta-candidate-title";
      title.textContent =
        kind === "ai"
          ? "✨ AI Art"
          : (kind === "custom" ? "🖼️ Own Pic" : "🎨 Imported");
      infoCol.appendChild(title);

      const badge = document.createElement("span");
      badge.className = `insta-candidate-badge${isSelected ? " is-selected" : (isUnseenAi ? " is-new-ai" : "")}`;
      if (isSelected) {
        badge.textContent = "Selected for Post";
      } else if (isUnseenAi) {
        badge.textContent = "New AI option — click to use";
      } else {
        badge.textContent = "Click to use";
      }
      infoCol.appendChild(badge);
      selectBtn.appendChild(infoCol);

      selectBtn.addEventListener("click", () => {
        const slide = state.scenes[state.activeSlideIndex];
        if (!slide || !slide.sources?.[kind]) return;
        slide.activeSource = kind;
        slide.overlayMode = slide.sources[kind].overlayMode || (kind === "templateImport" ? "asIs" : "calligraphy");
        if (kind === "ai") slide.unseenAiReady = false;
        state.previewTransparent = false;
        _setStageStatus(`Switched Slide ${state.activeSlideIndex + 1} to ${SOURCE_LABELS[kind]}.`, false);
        _syncControlsUI();
        void renderAndAttachSlide(state.activeSlideIndex);
      });

      wrap.appendChild(selectBtn);

      if (kind === "custom" || kind === "templateImport") {
        const rmBtn = document.createElement("button");
        rmBtn.type = "button";
        rmBtn.className = "insta-candidate-remove";
        rmBtn.setAttribute("aria-label", `Remove ${SOURCE_LABELS[kind]}`);
        rmBtn.textContent = "×";
        rmBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          void _removeSlideSource(state.activeSlideIndex, kind);
        });
        wrap.appendChild(rmBtn);
      }

      strip.appendChild(wrap);
    });
  }

  async function _removeSlideSource(slideIdx, kind) {
    const slide = state.scenes[slideIdx];
    if (!slide || !slide.sources?.[kind]) return;
    _revokeUrl(slide.sources[kind].objectUrl);
    slide.sources[kind] = null;

    if (slide.activeSource === kind) {
      const fallbackOrder = ["custom", "templateImport", "ai"].filter((k) => Boolean(slide.sources[k]));
      if (fallbackOrder.length) {
        const nextKind = fallbackOrder[0];
        slide.activeSource = nextKind;
        slide.overlayMode = slide.sources[nextKind].overlayMode || (nextKind === "templateImport" ? "asIs" : "calligraphy");
        if (nextKind === "ai") slide.unseenAiReady = false;
      } else {
        slide.activeSource = null;
        slide.overlayMode = "calligraphy";
      }
    }
    if (kind === "custom") {
      const inp = _byId("instaPhotoUploadInput");
      if (inp) inp.value = "";
    }
    if (kind === "templateImport") {
      const imp = _byId("instaTemplateImportInput");
      if (imp) imp.value = "";
    }
    _setStageStatus(`Removed ${SOURCE_LABELS[kind]} from Slide ${slideIdx + 1}.`, false);
    await renderAndAttachSlide(slideIdx);
  }

  function _syncControlsUI() {
    const authed = _isUserAuthenticated();
    const activeSlide = state.scenes[state.activeSlideIndex] || state.scenes[0];
    const hasBg = Boolean(_getSlideBgImg(activeSlide));

    const tabBtns = [
      [_byId("instaTabAiBtn"), "ai", _byId("instaAiPanel")],
      [_byId("instaTabCustomBtn"), "custom", _byId("instaCustomPanel")],
      [_byId("instaTabFallbackBtn"), "fallback", _byId("instaFallbackPanel")],
    ];
    tabBtns.forEach(([btn, key, panel]) => {
      const active = state.activeTab === key;
      if (btn) {
        btn.setAttribute("aria-selected", active ? "true" : "false");
        btn.classList.toggle("is-active", active);
      }
      if (panel) {
        panel.classList.toggle("hidden", !active);
      }
    });

    const isAsIs = Boolean(activeSlide?.overlayMode === "asIs" && hasBg);
    document.querySelectorAll('#instaOverlayModeGroup [role="radio"]').forEach((btn) => {
      const val = btn.getAttribute("data-overlay");
      const active = (val === "asIs" && isAsIs) || (val === "calligraphy" && !isAsIs);
      btn.setAttribute("aria-checked", active ? "true" : "false");
      btn.classList.toggle("is-active", active);
    });

    const typoWrap = _byId("instaTypographyControlsWrap");
    if (typoWrap) {
      typoWrap.classList.toggle("is-overlay-disabled", isAsIs);
      typoWrap.querySelectorAll("button, input, select").forEach((el) => {
        el.disabled = isAsIs;
      });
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
    const hasCustomPic = Boolean(activeSlide?.sources?.custom?.img);
    if (clearPhotoBtn) clearPhotoBtn.classList.toggle("hidden", !hasCustomPic);
    if (scrimWrap) scrimWrap.classList.toggle("hidden", !(activeSlide?.activeSource === "custom" && !isAsIs));

    const clearImportBtn = _byId("instaClearTemplateImportBtn");
    if (clearImportBtn) {
      clearImportBtn.classList.toggle("hidden", !activeSlide?.sources?.templateImport?.img);
    }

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

    const repaintBtn = _byId("instaRepaintSlideBtn");
    if (repaintBtn) {
      repaintBtn.classList.toggle("hidden", !activeSlide?.flux_prompt);
    }

    _renderFilmstrip();
    _renderCandidateStrip();
    _syncCoverBadgeUi();
  }

  function _renderFilmstrip() {
    const strip = _byId("instaFilmstripRow");
    if (!strip) return;
    _clearCandidateDom(strip);
    if (state.scenes.length <= 1) {
      strip.classList.add("hidden");
      return;
    }
    strip.classList.remove("hidden");
    state.scenes.forEach((sc, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      const hasAttached = Boolean(sc?.attachedPost?.pngBlob);
      const isCoverPinned = idx === state.coverSlideIndex;
      btn.className = `insta-filmstrip-btn${idx === state.activeSlideIndex ? " is-active" : ""}${hasAttached ? " is-attached" : ""}`;
      btn.setAttribute("aria-pressed", idx === state.activeSlideIndex ? "true" : "false");

      const topRow = document.createElement("span");
      topRow.className = "insta-filmstrip-top";
      const label = document.createElement("span");
      label.className = "insta-filmstrip-label";
      label.textContent = isCoverPinned ? `Slide ${idx + 1} · Cover` : `Slide ${idx + 1}`;
      topRow.appendChild(label);

      if (sc.unseenAiReady && sc.activeSource !== "ai") {
        const dot = document.createElement("span");
        dot.className = "insta-filmstrip-tag";
        dot.textContent = "New AI";
        topRow.appendChild(dot);
      } else if (hasAttached) {
        const tick = document.createElement("span");
        tick.className = "insta-filmstrip-tag";
        tick.textContent = "✓ Ready";
        topRow.appendChild(tick);
      }

      btn.appendChild(topRow);
      const previewLine = document.createElement("span");
      previewLine.className = "insta-filmstrip-snippet";
      previewLine.textContent = String(sc.poem_line || "").split("\n")[0].slice(0, 28);
      btn.appendChild(previewLine);
      btn.addEventListener("click", () => {
        state.activeSlideIndex = idx;
        state.previewTransparent = false;
        _syncControlsUI();
        _syncPublishTrayAndMainCard();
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

  // ---------------------------------------------------------------------------
  // Safe Raster Upload / EXIF Fix / Offscreen Downscale (<= 1800px)
  // ---------------------------------------------------------------------------
  function _validateRasterFile(file) {
    if (!file || !(file instanceof File || file instanceof Blob)) {
      return { ok: false, error: "No image file provided." };
    }
    const typeLow = String(file.type || "").toLowerCase();
    const nameLow = String(file.name || "").toLowerCase();
    if (typeLow.includes("svg") || nameLow.endsWith(".svg") || nameLow.endsWith(".svgz")) {
      return {
        ok: false,
        error: "SVG files are blocked for security. Please use a PNG, JPG, or WebP raster image.",
      };
    }
    const hasRasterExt = /\.(png|jpe?g|webp)$/i.test(nameLow);
    if (!ALLOWED_RASTER_MIMES.has(typeLow) && !(typeLow === "" && hasRasterExt)) {
      return {
        ok: false,
        error: "Unsupported file format. Please choose a valid PNG, JPG, or WebP image.",
      };
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      return {
        ok: false,
        error: "Image is larger than 15 MB. Please select a smaller PNG, JPG, or WebP file.",
      };
    }
    if (file.size <= 0) {
      return {
        ok: false,
        error: "The selected image file appears to be empty.",
      };
    }
    return { ok: true, error: "" };
  }

  async function _normalizeUploadedImage(file, targetKind) {
    let rawUrl = "";
    try {
      let drawSource = null;
      let srcW = 0;
      let srcH = 0;

      if (typeof createImageBitmap === "function") {
        try {
          drawSource = await createImageBitmap(file, { imageOrientation: "from-image" });
          srcW = drawSource.width;
          srcH = drawSource.height;
        } catch {
          try {
            drawSource = await createImageBitmap(file);
            srcW = drawSource.width;
            srcH = drawSource.height;
          } catch {
            drawSource = null;
          }
        }
      }

      if (!drawSource) {
        rawUrl = URL.createObjectURL(file);
        const fallbackImg = await _decodeUrlImage(rawUrl);
        if (!fallbackImg) return null;
        drawSource = fallbackImg;
        srcW = fallbackImg.naturalWidth || fallbackImg.width;
        srcH = fallbackImg.naturalHeight || fallbackImg.height;
      }

      if (!srcW || !srcH) {
        if (drawSource && typeof drawSource.close === "function") drawSource.close();
        return null;
      }

      const scale = Math.min(1, MAX_STORED_IMAGE_DIM / Math.max(srcW, srcH));
      const outW = Math.max(1, Math.round(srcW * scale));
      const outH = Math.max(1, Math.round(srcH * scale));
      const offscreen = document.createElement("canvas");
      offscreen.width = outW;
      offscreen.height = outH;
      const octx = offscreen.getContext("2d");
      if (!octx) {
        if (drawSource && typeof drawSource.close === "function") drawSource.close();
        return null;
      }
      octx.imageSmoothingEnabled = true;
      octx.imageSmoothingQuality = "high";
      octx.drawImage(drawSource, 0, 0, outW, outH);
      if (drawSource && typeof drawSource.close === "function") drawSource.close();

      const srcType = String(file.type || "").toLowerCase();
      const outMime =
        targetKind === "custom" && (srcType === "image/jpeg" || srcType === "image/jpg")
          ? "image/jpeg"
          : "image/png";
      const outQuality = outMime === "image/jpeg" ? 0.92 : undefined;

      const outBlob = await new Promise((resolve) => {
        offscreen.toBlob((b) => resolve(b), outMime, outQuality);
      });
      if (!outBlob) return null;

      const objectUrl = URL.createObjectURL(outBlob);
      const img = await _decodeUrlImage(objectUrl);
      if (!img) {
        _revokeUrl(objectUrl);
        return null;
      }
      return {
        blob: outBlob,
        objectUrl,
        img,
        fileName: String(file.name || `${targetKind}.png`).slice(0, 80),
        width: outW,
        height: outH,
        mime: outMime,
      };
    } finally {
      _revokeUrl(rawUrl);
    }
  }

  async function handleRasterFileForSlide(file, targetKind = "custom") {
    const valid = _validateRasterFile(file);
    if (!valid.ok) {
      _setStageStatus(valid.error, true);
      if (typeof showFavToast === "function") showFavToast(valid.error, false);
      return false;
    }
    const kind = targetKind === "templateImport" ? "templateImport" : "custom";
    _setStageStatus(
      kind === "templateImport" ? "Importing exported template cleanly..." : "Preparing picture cleanly...",
      false
    );
    const normalized = await _normalizeUploadedImage(file, kind);
    if (!normalized) {
      const msg = "Could not decode image file. Please try another PNG, JPG, or WebP image.";
      _setStageStatus(msg, true);
      return false;
    }

    const slideIdx = state.activeSlideIndex;
    const slide = state.scenes[slideIdx];
    if (!slide) {
      _revokeUrl(normalized.objectUrl);
      return false;
    }

    _revokeUrl(slide.sources[kind]?.objectUrl);
    const defaultOverlay = kind === "templateImport" ? "asIs" : "calligraphy";
    slide.sources[kind] = {
      ...normalized,
      overlayMode: defaultOverlay,
    };
    slide.activeSource = kind;
    slide.overlayMode = defaultOverlay;
    state.previewTransparent = false;
    state.activeTab = kind === "templateImport" ? "fallback" : "custom";

    await renderAndAttachSlide(slideIdx);
    _setStageStatus(
      kind === "templateImport"
        ? `Slide ${slideIdx + 1}: Exported template imported in As-Is mode (zero duplicate text) and attached to Post!`
        : `Slide ${slideIdx + 1}: Your picture (${normalized.width}×${normalized.height}) layered cleanly and attached to Post!`,
      false
    );
    return true;
  }

  // ---------------------------------------------------------------------------
  // Cloudflare Workers AI Direction & Scene Painting (Explicit User Trigger Only)
  // ---------------------------------------------------------------------------
  async function _renderSceneByIndex(idx, referenceDataUrl, { forceUseAi = false } = {}) {
    const sc = state.scenes[idx];
    if (!sc || !sc.flux_prompt) return false;
    state.isRenderingScene = true;
    const btn = _byId("instaRepaintSlideBtn");
    if (btn) btn.disabled = true;
    _setStageStatus(`Painting Slide ${idx + 1} AI artwork...`, false);
    try {
      const ctx = _getLiveStudioContext();
      const refUrl = idx > 0 ? String(referenceDataUrl || state.scenes[0]?.sources?.ai?.dataUrl || "") : "";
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
        const img = await _decodeUrlImage(data.image_data_url);
        if (!img) {
          _setStageStatus("Could not decode AI scene image.", true);
          return false;
        }
        sc.sources.ai = {
          dataUrl: data.image_data_url,
          blob: _dataUrlToBlob(data.image_data_url),
          img,
          model: state.imageModel,
          visualMedium: state.visualMedium || "",
          width: Number(data.width || 1024),
          height: Number(data.height || 1024),
          fluxPrompt: sc.flux_prompt,
          textZone: sc.text_zone,
          overlayMode: sc.sources.ai?.overlayMode || "calligraphy",
        };
        const modelLabel = _formatModelShortName(state.imageModel);

        // Non-overwrite protection: if user already selected Own Pic or Imported Template, keep it!
        if (!forceUseAi && (sc.activeSource === "custom" || sc.activeSource === "templateImport")) {
          sc.unseenAiReady = true;
          _syncControlsUI();
          _schedulePersistDraft();
          _setStageStatus(
            `New AI option ready for Slide ${idx + 1}${modelLabel ? ` (${modelLabel})` : ""} — click its thumbnail above to compare or switch.`,
            false
          );
          return true;
        }

        sc.activeSource = "ai";
        sc.overlayMode = sc.sources.ai.overlayMode || "calligraphy";
        sc.unseenAiReady = false;
        state.previewTransparent = false;
        await renderAndAttachSlide(idx);
        _setStageStatus(`Slide ${idx + 1} painted${modelLabel ? ` (${modelLabel})` : ""} and attached to Post!`, false);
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
        const prev = state.scenes;
        state.scenes = apiScenes.map((sc, i) => {
          const old = prev[i] || _createEmptySlide(i, DEFAULT_POEM);
          return {
            ...old,
            scene_index: Number(sc.scene_index || i + 1),
            poem_line: String(sc.poem_line || old.poem_line || DEFAULT_POEM),
            flux_prompt: String(sc.flux_prompt || ""),
            text_zone: VALID_ZONES.has(sc.text_zone) ? sc.text_zone : "center",
            suggested_tint: String(sc.suggested_tint || "warm-amber"),
          };
        });
        if (prev.length > state.scenes.length) {
          for (let i = state.scenes.length; i < prev.length; i++) _revokeSlideUrls(prev[i]);
        }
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
        const refImg = i > 0 ? (state.scenes[0]?.sources?.ai?.dataUrl || "") : "";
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

  // ---------------------------------------------------------------------------
  // Exports & Sharing (Staggered Multi-Slide Download Skipping Empty Slides)
  // ---------------------------------------------------------------------------
  function _triggerBlobDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      a.remove();
      URL.revokeObjectURL(url);
    }, 3500);
  }

  async function downloadCurrentPng({ transparent = false } = {}) {
    if (transparent) {
      // Strictly non-clobbering: renders isolated alpha=0 overlay PNG without touching slide.attachedPost!
      const offscreen = document.createElement("canvas");
      await renderCanvasToElement(offscreen, { transparent: true });
      const blob = await _exportCanvasBlob(offscreen);
      if (!blob) return;
      const filename = `mehfil_calligraphy_overlay_${state.aspectRatio.replace(":", "x")}.png`;
      if (window.MehfilPWA && typeof window.MehfilPWA.shareOrDownloadFile === "function") {
        await window.MehfilPWA.shareOrDownloadFile(blob, filename, "image/png", "Mehfil Calligraphy Overlay");
      } else {
        _triggerBlobDownload(blob, filename);
      }
      if (typeof showFavToast === "function") {
        showFavToast("Downloaded Transparent Calligraphy PNG!", true);
      }
      return;
    }

    const idx = state.activeSlideIndex;
    const activeSlide = state.scenes[idx];
    let blob = activeSlide?.attachedPost?.pngBlob || null;
    if (!blob) {
      const offscreen = document.createElement("canvas");
      await renderCanvasToElement(offscreen, { transparent: false, slideIndex: idx });
      blob = await _exportCanvasBlob(offscreen);
    }
    if (!blob) return;
    const filename = `mehfil_post_slide_${idx + 1}_${state.aspectRatio.replace(":", "x")}.png`;
    if (window.MehfilPWA && typeof window.MehfilPWA.shareOrDownloadFile === "function") {
      await window.MehfilPWA.shareOrDownloadFile(blob, filename, "image/png", "Mehfil Visual Post");
    } else {
      _triggerBlobDownload(blob, filename);
    }
    if (typeof showFavToast === "function") {
      showFavToast("Downloaded 1080px Visual Post PNG!", true);
    }
  }

  async function downloadAllSlidesPng() {
    const readyIndices = [];
    for (let i = 0; i < state.scenes.length; i++) {
      if (state.scenes[i]?.activeSource && _getSlideBgImg(state.scenes[i])) {
        readyIndices.push(i);
      }
    }
    if (!readyIndices.length) {
      _setStageStatus("Choose an image source for at least one slide before exporting all slides.", true);
      return;
    }
    for (let k = 0; k < readyIndices.length; k++) {
      const idx = readyIndices[k];
      const sc = state.scenes[idx];
      let blob = sc?.attachedPost?.pngBlob || null;
      if (!blob) {
        const res = await renderAndAttachSlide(idx, { syncAfter: false });
        blob = res?.pngBlob || null;
      }
      if (blob) {
        const filename = `mehfil_carousel_slide_${idx + 1}_${state.aspectRatio.replace(":", "x")}.png`;
        _triggerBlobDownload(blob, filename);
      }
      if (k < readyIndices.length - 1) {
        await new Promise((r) => setTimeout(r, 300));
      }
    }
    _syncPublishTrayAndMainCard();
    if (typeof showFavToast === "function") {
      showFavToast(`Downloaded ${readyIndices.length} ready slide PNG${readyIndices.length > 1 ? "s" : ""}!`, true);
    }
  }

  async function shareCurrentPng() {
    const activeSlide = state.scenes[state.activeSlideIndex];
    let blob = (!state.previewTransparent && activeSlide?.attachedPost?.pngBlob) ? activeSlide.attachedPost.pngBlob : null;
    if (!blob) {
      const offscreen = document.createElement("canvas");
      await renderCanvasToElement(offscreen, { transparent: Boolean(state.previewTransparent) });
      blob = await _exportCanvasBlob(offscreen);
    }
    if (!blob) return;
    const filename = `mehfil_post_${state.aspectRatio.replace(":", "x")}.png`;
    if (window.MehfilPWA && typeof window.MehfilPWA.shareOrDownloadFile === "function") {
      await window.MehfilPWA.shareOrDownloadFile(blob, filename, "image/png", "Mehfil Visual Post");
      return;
    }
    if (typeof navigator.share === "function") {
      try {
        const file = new File([blob], filename, { type: "image/png" });
        await navigator.share({ files: [file], title: "Mehfil Visual Post", text: state.caption || undefined });
        return;
      } catch {}
    }
    await downloadCurrentPng({ transparent: Boolean(state.previewTransparent) });
  }

  async function _copyTextClean(text, btnEl, defaultLabel) {
    const val = String(text || "");
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = val;
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
      } catch {}
      ta.remove();
    }
    if (btnEl) {
      btnEl.textContent = "✓ Copied!";
      setTimeout(() => {
        btnEl.textContent = defaultLabel;
      }, 1800);
    }
  }

  async function copyVerseAndSignature() {
    const lines = state.scenes.map((sc, i) =>
      state.scenes.length > 1 ? `[Slide ${i + 1}]\n${sc.poem_line}` : sc.poem_line
    );
    const sig = String(state.penName || "").trim();
    if (sig) lines.push(`— ${sig}`);
    await _copyTextClean(lines.join("\n\n"), _byId("instaCopyVerseBtn"), "📋 Copy Couplet / Beats");
  }

  async function copyCaptionText(triggerBtn) {
    const text = state.caption || _buildAutoCaption();
    await _copyTextClean(text, triggerBtn || _byId("instaCopyCaptionBtn"), "📋 Copy Caption");
  }

  // ---------------------------------------------------------------------------
  // Lean IndexedDB Persistence (Private-Mode Safe, Zero LocalStorage Images)
  // ---------------------------------------------------------------------------
  function _openDraftDb() {
    return new Promise((resolve) => {
      try {
        if (typeof indexedDB === "undefined") {
          resolve(null);
          return;
        }
        const req = indexedDB.open(IDB_NAME, IDB_VERSION);
        req.onupgradeneeded = () => {
          try {
            const db = req.result;
            if (!db.objectStoreNames.contains(IDB_STORE)) {
              db.createObjectStore(IDB_STORE, { keyPath: "id" });
            }
          } catch {}
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
  }

  function _serializeSlideForDb(sc) {
    return {
      scene_index: sc.scene_index,
      poem_line: sc.poem_line,
      flux_prompt: sc.flux_prompt,
      text_zone: sc.text_zone,
      suggested_tint: sc.suggested_tint,
      activeSource: sc.activeSource,
      overlayMode: sc.overlayMode,
      unseenAiReady: Boolean(sc.unseenAiReady),
      sources: {
        ai: sc.sources?.ai
          ? {
              dataUrl: sc.sources.ai.dataUrl,
              model: sc.sources.ai.model,
              visualMedium: sc.sources.ai.visualMedium,
              width: sc.sources.ai.width,
              height: sc.sources.ai.height,
              fluxPrompt: sc.sources.ai.fluxPrompt,
              textZone: sc.sources.ai.textZone,
              overlayMode: sc.sources.ai.overlayMode || "calligraphy",
            }
          : null,
        custom: sc.sources?.custom
          ? {
              blob: sc.sources.custom.blob,
              fileName: sc.sources.custom.fileName,
              width: sc.sources.custom.width,
              height: sc.sources.custom.height,
              mime: sc.sources.custom.mime,
              overlayMode: sc.sources.custom.overlayMode || "calligraphy",
            }
          : null,
        templateImport: sc.sources?.templateImport
          ? {
              blob: sc.sources.templateImport.blob,
              fileName: sc.sources.templateImport.fileName,
              width: sc.sources.templateImport.width,
              height: sc.sources.templateImport.height,
              mime: sc.sources.templateImport.mime,
              overlayMode: sc.sources.templateImport.overlayMode || "asIs",
            }
          : null,
      },
      attachedPost: sc.attachedPost?.pngBlob
        ? {
            pngBlob: sc.attachedPost.pngBlob,
            width: sc.attachedPost.width,
            height: sc.attachedPost.height,
            sourceType: sc.attachedPost.sourceType,
            overlayMode: sc.attachedPost.overlayMode,
            sourceLabel: sc.attachedPost.sourceLabel,
            ratio: sc.attachedPost.ratio,
            updatedAt: sc.attachedPost.updatedAt,
          }
        : null,
    };
  }

  async function persistDraftToDb() {
    const db = await _openDraftDb();
    if (!db) return false;
    try {
      const payload = {
        id: IDB_DRAFT_KEY,
        version: 2,
        updatedAt: Date.now(),
        prefs: {
          activeTab: state.activeTab,
          aspectRatio: state.aspectRatio,
          textPositionOverride: state.textPositionOverride,
          frameStyle: state.frameStyle,
          includeCredit: state.includeCredit,
          penName: state.penName,
          moodHint: state.moodHint,
          photoScrimMode: state.photoScrimMode,
          transparentInkMode: state.transparentInkMode,
          slideCount: state.slideCount,
          activeSlideIndex: state.activeSlideIndex,
          coverSlideIndex: state.coverSlideIndex,
          preferredCoverSyncMode: state.preferredCoverSyncMode,
          caption: state.caption,
          captionDirty: state.captionDirty,
          templateSearchQuery: state.templateSearchQuery,
          directorRationale: state.directorRationale,
          directorModel: state.directorModel,
          imageModel: state.imageModel,
          visualMedium: state.visualMedium,
        },
        slides: state.scenes.map(_serializeSlideForDb),
      };
      await new Promise((resolve) => {
        const tx = db.transaction(IDB_STORE, "readwrite");
        tx.objectStore(IDB_STORE).put(payload);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(false);
        tx.onabort = () => resolve(false);
      });
      return true;
    } catch {
      return false;
    } finally {
      try {
        db.close();
      } catch {}
    }
  }

  function _schedulePersistDraft() {
    if (_persistTimer) clearTimeout(_persistTimer);
    _persistTimer = setTimeout(() => {
      _persistTimer = null;
      void persistDraftToDb();
    }, 150);
  }

  async function restoreDraftFromDb() {
    const db = await _openDraftDb();
    if (!db) return false;
    try {
      const saved = await new Promise((resolve) => {
        const tx = db.transaction(IDB_STORE, "readonly");
        const req = tx.objectStore(IDB_STORE).get(IDB_DRAFT_KEY);
        req.onsuccess = () => resolve(req.result || null);
        req.onerror = () => resolve(null);
      });
      if (!saved || !Array.isArray(saved.slides) || !saved.slides.length) {
        return false;
      }

      const prefs = saved.prefs || {};
      if (["ai", "custom", "fallback"].includes(prefs.activeTab)) state.activeTab = prefs.activeTab;
      if (CARD_DIMENSIONS[prefs.aspectRatio]) state.aspectRatio = prefs.aspectRatio;
      if (VALID_POSITIONS.has(prefs.textPositionOverride)) state.textPositionOverride = prefs.textPositionOverride;
      if (FRAME_OPTIONS.has(prefs.frameStyle)) state.frameStyle = prefs.frameStyle;
      if (typeof prefs.includeCredit === "boolean") state.includeCredit = prefs.includeCredit;
      if (typeof prefs.penName === "string") state.penName = prefs.penName.slice(0, 40);
      if (typeof prefs.moodHint === "string") state.moodHint = prefs.moodHint.slice(0, 240);
      if (["auto", "dark", "parchment"].includes(prefs.photoScrimMode)) state.photoScrimMode = prefs.photoScrimMode;
      if (["dark", "light"].includes(prefs.transparentInkMode)) state.transparentInkMode = prefs.transparentInkMode;
      state.slideCount = Math.max(1, Math.min(3, Number(prefs.slideCount) || saved.slides.length));
      state.activeSlideIndex = Math.max(0, Math.min(state.slideCount - 1, Number(prefs.activeSlideIndex) || 0));
      state.coverSlideIndex = Math.max(0, Math.min(state.slideCount - 1, Number(prefs.coverSlideIndex) || 0));
      if (["visualCard", "bgArt", "unlinked"].includes(prefs.preferredCoverSyncMode)) {
        state.preferredCoverSyncMode = prefs.preferredCoverSyncMode;
      }
      state.caption = String(prefs.caption || "");
      state.captionDirty = Boolean(prefs.captionDirty);
      if (prefs.templateSearchQuery) _applyExternalUrlsFromQuery(prefs.templateSearchQuery);
      state.directorRationale = String(prefs.directorRationale || "");
      state.directorModel = String(prefs.directorModel || "");
      state.imageModel = String(prefs.imageModel || "");
      state.visualMedium = String(prefs.visualMedium || "");

      const hydratedSlides = [];
      for (let i = 0; i < saved.slides.length; i++) {
        const raw = saved.slides[i];
        const sc = _createEmptySlide(i, raw.poem_line);
        sc.flux_prompt = String(raw.flux_prompt || "");
        sc.text_zone = VALID_ZONES.has(raw.text_zone) ? raw.text_zone : "center";
        sc.suggested_tint = String(raw.suggested_tint || "warm-amber");
        sc.activeSource = VALID_SOURCES.has(raw.activeSource) ? raw.activeSource : null;
        sc.overlayMode = VALID_OVERLAY_MODES.has(raw.overlayMode) ? raw.overlayMode : "calligraphy";
        sc.unseenAiReady = Boolean(raw.unseenAiReady);

        if (raw.sources?.ai?.dataUrl) {
          const aiImg = await _decodeUrlImage(raw.sources.ai.dataUrl);
          if (aiImg) {
            sc.sources.ai = {
              ...raw.sources.ai,
              blob: raw.sources.ai.blob || _dataUrlToBlob(raw.sources.ai.dataUrl),
              img: aiImg,
            };
          }
        }
        for (const blobKey of ["custom", "templateImport"]) {
          const savedSrc = raw.sources?.[blobKey];
          if (savedSrc?.blob) {
            const objUrl = URL.createObjectURL(savedSrc.blob);
            const decImg = await _decodeUrlImage(objUrl);
            if (decImg) {
              sc.sources[blobKey] = {
                ...savedSrc,
                objectUrl: objUrl,
                img: decImg,
              };
            } else {
              _revokeUrl(objUrl);
            }
          }
        }
        if (raw.attachedPost?.pngBlob) {
          sc.attachedPost = {
            ...raw.attachedPost,
            objectUrl: URL.createObjectURL(raw.attachedPost.pngBlob),
          };
        }
        if (sc.activeSource && !sc.sources[sc.activeSource]?.img) {
          sc.activeSource = null;
          _revokeUrl(sc.attachedPost?.objectUrl);
          sc.attachedPost = null;
        }
        hydratedSlides.push(sc);
      }

      state.scenes.forEach(_revokeSlideUrls);
      state.scenes = hydratedSlides;
      state.hydratedFromDb = _hasAnyAttachedSlide();
      const penEl = _byId("instaPenNameInput");
      if (penEl) penEl.value = state.penName;
      _syncControlsUI();
      _syncPublishTrayAndMainCard();
      _emitCoverSync();
      return true;
    } catch {
      return false;
    } finally {
      try {
        db.close();
      } catch {}
    }
  }

  async function clearDraft() {
    if (_persistTimer) {
      clearTimeout(_persistTimer);
      _persistTimer = null;
    }
    state.scenes.forEach(_revokeSlideUrls);
    state.scenes = [_createEmptySlide(0, _getLiveStudioContext().poemText || DEFAULT_POEM)];
    state.slideCount = 1;
    state.activeSlideIndex = 0;
    state.coverSlideIndex = 0;
    state.previewTransparent = false;
    state.captionDirty = false;
    state.caption = "";
    state.hydratedFromDb = false;

    const customInp = _byId("instaPhotoUploadInput");
    if (customInp) customInp.value = "";
    const impInp = _byId("instaTemplateImportInput");
    if (impInp) impInp.value = "";

    const db = await _openDraftDb();
    if (db) {
      try {
        await new Promise((resolve) => {
          const tx = db.transaction(IDB_STORE, "readwrite");
          tx.objectStore(IDB_STORE).delete(IDB_DRAFT_KEY);
          tx.oncomplete = () => resolve(true);
          tx.onerror = () => resolve(false);
          tx.onabort = () => resolve(false);
        });
      } catch {} finally {
        try {
          db.close();
        } catch {}
      }
    }
    _syncControlsUI();
    _syncPublishTrayAndMainCard();
    _emitCoverSync();
    void _refreshCanvas();
    _setStageStatus("Visual post draft cleared.", false);
    if (typeof showFavToast === "function") {
      showFavToast("Visual post draft cleared.", true);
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

  function _bindDropZone(zoneId, targetKind) {
    const zone = _byId(zoneId);
    if (!zone) return;
    zone.addEventListener("dragover", (e) => {
      e.preventDefault();
      zone.classList.add("is-drag-over");
    });
    zone.addEventListener("dragleave", (e) => {
      if (e.currentTarget === zone && !zone.contains(e.relatedTarget)) {
        zone.classList.remove("is-drag-over");
      }
    });
    zone.addEventListener("drop", (e) => {
      e.preventDefault();
      zone.classList.remove("is-drag-over");
      const file = e.dataTransfer?.files?.[0];
      if (file) {
        void handleRasterFileForSlide(file, targetKind);
      }
    });
  }

  function _isTextEditingElement(el) {
    if (!el) return false;
    const tag = String(el.tagName || "").toUpperCase();
    if (tag === "TEXTAREA" || tag === "SELECT") return true;
    if (tag === "INPUT") {
      const t = String(el.type || "text").toLowerCase();
      return !["file", "checkbox", "radio", "button", "submit"].includes(t);
    }
    return Boolean(el.isContentEditable);
  }

  function _returnFocusOnModalClose() {
    const pubDlg = _byId("publishDialog");
    const step3Panel = _byId("wizardStep3Panel");
    const inPublishStep = Boolean(pubDlg?.open || (step3Panel && !step3Panel.hidden && !step3Panel.classList.contains("hidden")));
    if (!pubDlg?.open) {
      document.body.style.overflow = "";
    }
    const candidates = [];
    if (inPublishStep) {
      const editBtn = _byId("pubAttachedEditBtn");
      if (editBtn && !editBtn.hidden && !editBtn.classList.contains("hidden")) {
        candidates.push(editBtn);
      }
      if (_lastTriggerEl && pubDlg?.contains(_lastTriggerEl)) {
        candidates.push(_lastTriggerEl);
      }
      candidates.push(_byId("wizardStep3EditVisualsBtn"));
      candidates.push(_byId("openVisualStudioBtn"));
    } else if (_lastTriggerEl && document.contains(_lastTriggerEl)) {
      candidates.push(_lastTriggerEl);
    }
    for (const el of candidates) {
      if (el && !el.disabled && el.offsetParent !== null) {
        try {
          el.focus({ preventScroll: true });
          return;
        } catch {}
      }
    }
  }

  async function syncPoemEditsIfNeeded({ reRenderIfAttached = true } = {}) {
    const ctx = _getLiveStudioContext();
    const poemText = String(ctx.poemText || DEFAULT_POEM).trim() || DEFAULT_POEM;
    const liveSig = `${poemText}::${state.slideCount}`;
    const hasAttached = _hasAnyAttachedSlide();
    const hasBg = state.scenes.some((sc) => Boolean(_getSlideBgImg(sc)));
    const shouldReseed =
      state.rawInputEditedSinceLoad ||
      ((!state.hydratedFromDb || !hasAttached) && state.lastSeedSignature !== liveSig);
    if (!shouldReseed || (state.lastSeedSignature === liveSig && !state.rawInputEditedSinceLoad)) {
      return false;
    }
    _seedScenesFromLivePoem({ forceKeepExisting: false });
    _applyExternalUrlsFromQuery(_inferLocalTemplateQuery(poemText, ctx.mode));
    state.lastSeedSignature = liveSig;
    state.rawInputEditedSinceLoad = false;
    if (!state.captionDirty) {
      state.caption = _buildAutoCaption();
    }
    _syncControlsUI();
    _schedulePersistDraft();
    if (reRenderIfAttached && (hasAttached || hasBg)) {
      await renderAndAttachAllActiveSlides();
    } else {
      _emitCoverSync();
      _dispatchPostAssetUpdated();
    }
    return true;
  }

  function _bindEvents() {
    const dlg = _byId("instaCardModal");
    if (!dlg || dlg.dataset.mehfilBound === "1") return;
    dlg.dataset.mehfilBound = "1";
    if (typeof attachDialogBehavior === "function") {
      attachDialogBehavior(dlg);
    }

    _byId("instaCardCloseBtn")?.addEventListener("click", () => dlg.close());
    dlg.addEventListener("close", () => {
      _syncPublishTrayAndMainCard();
      _emitCoverSync();
      _returnFocusOnModalClose();
    });

    // Track explicit edits inside composer rawInput so persisted drafts aren't clobbered before editing
    _byId("rawInput")?.addEventListener("input", () => {
      state.rawInputEditedSinceLoad = true;
    });

    // 3-way Background Source tabs
    [
      ["instaTabAiBtn", "ai"],
      ["instaTabCustomBtn", "custom"],
      ["instaTabFallbackBtn", "fallback"],
    ].forEach(([id, key]) => {
      _byId(id)?.addEventListener("click", () => {
        state.activeTab = key;
        if (key !== "fallback") state.previewTransparent = false;
        _syncControlsUI();
        void _refreshCanvas();
      });
    });

    // Per-slide Overlay Mode toggle
    document.querySelectorAll('#instaOverlayModeGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextMode = btn.getAttribute("data-overlay") === "asIs" ? "asIs" : "calligraphy";
        const activeSlide = state.scenes[state.activeSlideIndex];
        if (!activeSlide) return;
        if (nextMode === "asIs" && !_getSlideBgImg(activeSlide)) {
          _setStageStatus("Choose AI Art, Own Picture, or Imported Template first to use As-Is mode.", true);
          return;
        }
        activeSlide.overlayMode = nextMode;
        if (activeSlide.activeSource && activeSlide.sources[activeSlide.activeSource]) {
          activeSlide.sources[activeSlide.activeSource].overlayMode = nextMode;
        }
        state.previewTransparent = false;
        _syncControlsUI();
        void renderAndAttachSlide(state.activeSlideIndex);
      });
    });

    // Format Ratio (re-renders ALL attached slides so carousel deck stays aspect-locked!)
    document.querySelectorAll('#instaAspectGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        const ratio = btn.getAttribute("data-ratio") || "1:1";
        if (CARD_DIMENSIONS[ratio] && ratio !== state.aspectRatio) {
          state.aspectRatio = ratio;
          _syncControlsUI();
          void renderAndAttachAllActiveSlides();
        }
      });
    });

    document.querySelectorAll('#instaPositionGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        const pos = String(btn.getAttribute("data-position") || "auto").toLowerCase();
        if (VALID_POSITIONS.has(pos)) {
          state.textPositionOverride = pos;
          _syncControlsUI();
          if (state.scenes[state.activeSlideIndex]?.activeSource) {
            void renderAndAttachSlide(state.activeSlideIndex);
          } else {
            void _refreshCanvas();
          }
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
        if (!state.captionDirty) state.caption = _buildAutoCaption();
        _syncControlsUI();
        void renderAndAttachAllActiveSlides();
      });
    });

    _byId("instaFrameSelect")?.addEventListener("change", (e) => {
      const val = e.target.value;
      if (FRAME_OPTIONS.has(val)) {
        state.frameStyle = val;
        state.previewTransparent = false;
        void renderAndAttachAllActiveSlides();
      }
    });

    _byId("instaCreditToggle")?.addEventListener("change", (e) => {
      state.includeCredit = Boolean(e.target.checked);
      void renderAndAttachAllActiveSlides();
    });

    _byId("instaPenNameInput")?.addEventListener("input", (e) => {
      state.penName = String(e.target.value || "").slice(0, 40);
      if (!state.captionDirty) {
        state.caption = _buildAutoCaption();
        _syncPublishTrayAndMainCard();
      }
      void _refreshCanvas();
      _scheduleReattachActiveSlides();
    });

    _byId("instaMoodHintInput")?.addEventListener("input", (e) => {
      state.moodHint = String(e.target.value || "").slice(0, 240);
    });

    _byId("instaDirectRenderBtn")?.addEventListener("click", () => {
      void runDirectAndPaint();
    });

    _byId("instaRepaintSlideBtn")?.addEventListener("click", () => {
      void _renderSceneByIndex(state.activeSlideIndex, "", { forceUseAi: true });
    });

    // Own Picture upload, clear, scrim, drag-drop
    _byId("instaPhotoUploadInput")?.addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (file) void handleRasterFileForSlide(file, "custom");
    });
    _byId("instaClearPhotoBtn")?.addEventListener("click", () => {
      void _removeSlideSource(state.activeSlideIndex, "custom");
    });
    _bindDropZone("instaCustomDropZone", "custom");

    // Canva / Adobe Express Template Import upload, clear, drag-drop
    _byId("instaTemplateImportInput")?.addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (file) void handleRasterFileForSlide(file, "templateImport");
    });
    _byId("instaClearTemplateImportBtn")?.addEventListener("click", () => {
      void _removeSlideSource(state.activeSlideIndex, "templateImport");
    });
    _bindDropZone("instaTemplateImportDropZone", "templateImport");

    // Modal-scoped Clipboard Image Paste (Ctrl+V) — strictly ignored when modal closed or focus in text inputs
    document.addEventListener("paste", (e) => {
      const dialog = _byId("instaCardModal");
      if (!dialog || !dialog.open) return;
      if (_isTextEditingElement(document.activeElement) || _isTextEditingElement(e.target)) {
        return;
      }
      const items = e.clipboardData?.items;
      if (!items || !items.length) return;
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        if (item.kind === "file" && String(item.type || "").startsWith("image/")) {
          const blobFile = item.getAsFile();
          if (blobFile) {
            e.preventDefault();
            const targetKind = state.activeTab === "fallback" ? "templateImport" : "custom";
            void handleRasterFileForSlide(blobFile, targetKind);
          }
          break;
        }
      }
    });

    document.querySelectorAll('#instaPhotoScrimGroup [role="radio"]').forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = btn.getAttribute("data-scrim") || "auto";
        state.photoScrimMode = ["dark", "parchment"].includes(next) ? next : "auto";
        if (state.scenes[state.activeSlideIndex]?.activeSource === "custom") {
          void renderAndAttachSlide(state.activeSlideIndex);
        } else {
          _syncControlsUI();
          void _refreshCanvas();
        }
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

    _byId("instaCaptionInput")?.addEventListener("input", (e) => {
      state.caption = String(e.target.value || "").slice(0, 2200);
      state.captionDirty = true;
      _syncPublishTrayAndMainCard({ skipTextareaWrite: true });
      _schedulePersistDraft();
    });
    _byId("instaResetCaptionBtn")?.addEventListener("click", () => {
      state.captionDirty = false;
      state.caption = _buildAutoCaption();
      _syncPublishTrayAndMainCard();
      _schedulePersistDraft();
    });
    _byId("instaCopyCaptionBtn")?.addEventListener("click", (e) => {
      void copyCaptionText(e.currentTarget);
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

    _byId("instaPinCoverSlideBtn")?.addEventListener("click", () => {
      if (state.scenes.length <= 1) return;
      state.coverSlideIndex = state.activeSlideIndex;
      _syncControlsUI();
      _schedulePersistDraft();
      _emitCoverSync();
      _setStageStatus(`Slide ${state.coverSlideIndex + 1} pinned as Cover Page Studio (Frame 0)!`, false);
    });

    const applyPublishHandler = async (focusCover) => {
      const hasAnyBg = state.scenes.some((sc) => Boolean(_getSlideBgImg(sc)));
      if (hasAnyBg) {
        await renderAndAttachAllActiveSlides();
      } else {
        await renderAndAttachSlide(state.activeSlideIndex, { syncAfter: true, syncCover: true });
      }
      dlg.close();
      if (window.MehfilPublishUI && typeof window.MehfilPublishUI.openPublishDialog === "function") {
        window.MehfilPublishUI.openPublishDialog({ focusCover: Boolean(focusCover), refresh: true });
      } else {
        window.MehfilPublishUI?.refreshPreview?.();
      }
    };

    _byId("instaJumpCoverStudioBtn")?.addEventListener("click", () => {
      void applyPublishHandler(true);
    });

    _byId("instaApplyPublishStudioBtn")?.addEventListener("click", () => {
      void applyPublishHandler(false);
    });

    document.addEventListener("mehfil:cover-sync-mode-changed", () => {
      _syncCoverBadgeUi();
    });

    _byId("openVisualStudioBtn")?.addEventListener("click", (e) => {
      openModal({ triggerEl: e.currentTarget });
    });
  }

  function openModal(opts) {
    _bindEvents();
    const dlg = _byId("instaCardModal");
    if (!dlg) return;
    const activeBefore = document.activeElement;
    _lastTriggerEl = opts?.triggerEl || (activeBefore && activeBefore !== document.body ? activeBefore : null);
    const ctx = _getLiveStudioContext();
    if (!state.penName && ctx.penName) {
      state.penName = ctx.penName;
    }
    const penEl = _byId("instaPenNameInput");
    if (penEl) penEl.value = state.penName;
    if (opts?.tab && ["ai", "custom", "fallback"].includes(opts.tab)) {
      state.activeTab = opts.tab;
    }

    const liveSig = `${ctx.poemText || DEFAULT_POEM}::${state.slideCount}`;
    const hasAttached = _hasAnyAttachedSlide();
    if ((!state.hydratedFromDb || state.rawInputEditedSinceLoad || !hasAttached) && state.lastSeedSignature !== liveSig) {
      _seedScenesFromLivePoem({ forceKeepExisting: false });
      _applyExternalUrlsFromQuery(_inferLocalTemplateQuery(ctx.poemText || DEFAULT_POEM, ctx.mode));
      state.lastSeedSignature = liveSig;
      if (hasAttached && state.rawInputEditedSinceLoad) {
        void renderAndAttachAllActiveSlides();
      }
    } else if (!state.templateSearchQuery) {
      _applyExternalUrlsFromQuery(_inferLocalTemplateQuery(ctx.poemText || DEFAULT_POEM, ctx.mode));
    }

    if (!state.captionDirty) {
      state.caption = _buildAutoCaption();
    }

    _setStageStatus("", false);
    _syncControlsUI();
    _syncPublishTrayAndMainCard();
    void fetchVisualStatus();
    if (typeof dlg.showModal === "function" && !dlg.open) {
      dlg.showModal();
    }
    void _refreshCanvas();
  }

  document.addEventListener("DOMContentLoaded", () => {
    _bindEvents();
    _readyPromise = restoreDraftFromDb();
  });

  window.MehfilInstaCard = {
    openModal,
    syncPoemEditsIfNeeded,
    setActiveSlideIndex: (idx) => {
      const clamped = Math.max(0, Math.min(state.scenes.length - 1, Number(idx) || 0));
      state.activeSlideIndex = clamped;
      _syncControlsUI();
      return state.activeSlideIndex;
    },
    renderCanvasToElement,
    renderVisualToCanvas,
    renderAndAttachSlide,
    sanitizeSignOffText,
    drawZeroTofuSignOff,
    wrapLinesBalanced: (ctx, text, maxW, fontStr, script) => _wrapLinesForCanvas(ctx, text, maxW, fontStr, script),
    computePoemTypography: (ctx, poemLine, script, maxW, maxH, ratio) => _fitPoemTypography(ctx, poemLine, script, maxW, maxH, ratio),
    downloadCurrentPng,
    downloadAllSlidesPng,
    runDirectAndPaint,
    clearDraft,
    handleRasterFileForSlide,
    sampleTextZoneLuminance: _sampleTextZoneLuminance,
    getCoverSyncPayload: () => state.lastCoverSyncPayload || _buildCoverSyncPayload(),
    setCoverSyncModePref: (mode) => {
      if (["visualCard", "bgArt", "unlinked"].includes(mode)) {
        state.preferredCoverSyncMode = mode;
        _schedulePersistDraft();
      }
    },
    setCoverSlideIndex: (idx) => {
      const clamped = Math.max(0, Math.min(state.scenes.length - 1, Number(idx) || 0));
      state.coverSlideIndex = clamped;
      _syncControlsUI();
      _schedulePersistDraft();
      return _emitCoverSync();
    },
    ready: () => _readyPromise || Promise.resolve(false),
    getAttachedPostSlides: () => ({
      readyCount: _getAttachedSlidesList().length,
      totalSlides: state.scenes.length,
      aspectRatio: state.aspectRatio,
      coverSlideIndex: state.coverSlideIndex,
      caption: state.caption,
      slides: _getAttachedSlidesList(),
    }),
    getState: () => ({
      ...state,
      scenes: state.scenes.map((s) => ({
        scene_index: s.scene_index,
        poem_line: s.poem_line,
        text_zone: s.text_zone,
        activeSource: s.activeSource,
        overlayMode: s.overlayMode,
        unseenAiReady: Boolean(s.unseenAiReady),
        has_image: Boolean(_getSlideBgImg(s)),
        has_attached: Boolean(s.attachedPost?.pngBlob),
        available_sources: Object.keys(s.sources || {}).filter((k) => Boolean(s.sources[k])),
      })),
    }),
  };
})();
