// ============================================================================
// Mehfil Voice Studio - Hindustani Editor Virtual Keyboard & Predictive IME
// (`HindustaniKeyboardIME`)
//
// Features:
// 1. Script-Aware Auto-Open (Hindi Devanagari LTR <-> Urdu Nastaliq RTL)
// 2. Modes: "on" | "predictions_only" | "off" (persisted & synced everywhere)
// 3. Zero-Steal Focus & Caret-Exact Insertion / Backspace with NFC Normalization
// 4. Physical Phonetic IME (Google Input Tools: Space/Enter, 1-5, Left/Right, Esc)
// 5. Client-Side Prefix + Phonetic Trie backed by /api/ime/lexicon-bundle & /api/ime/predict
// 6. Full Devanagari (incl. Nuqta row क़ ख़ ग़ ज़ ड़ ढ़ फ़ य़) + Full Urdu + Toggleable Aerab
// ============================================================================
(function () {
  "use strict";

  const MODE_STORAGE_KEY = "mehfil_ime_mode";
  const POS_STORAGE_PREFIX = "mehfil_ime_pos_";
  const SIZE_STORAGE_PREFIX = "mehfil_ime_size_";
  const VALID_MODES = new Set(["on", "predictions_only", "off"]);
  const MIN_DOCK_SCALE = 0.78;
  const MAX_DOCK_SCALE = 1.55;
  const MIN_DOCK_WIDTH = 300;

  const DEV_RE = /[\u0900-\u097F]/;
  const UR_RE = /[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]/;
  const LAT_RE = /[A-Za-z]/;
  const UR_AERAAB_RE = /[\u064B-\u065F\u0670]/g;
  const DEV_NUQTA_STRIP = {
    "\u0958": "\u0915",
    "\u0959": "\u0916",
    "\u095A": "\u0917",
    "\u095B": "\u091C",
    "\u095C": "\u0921",
    "\u095D": "\u0922",
    "\u095E": "\u092B",
    "\u095F": "\u092F",
  };

  function toNFC(s) {
    return String(s || "").normalize("NFC");
  }

  function stripHiNuqta(s) {
    return toNFC(s)
      .replace(/\u093C/g, "")
      .replace(/[\u0958-\u095F]/g, ch => DEV_NUQTA_STRIP[ch] || ch);
  }

  function stripUrAerab(s) {
    return toNFC(s).replace(UR_AERAAB_RE, "");
  }

  function escapeAttr(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  // Keyboard Layouts (Complete Devanagari + Urdu Nastaliq + Aerab, Categorized by Type)
  const HINDI_LAYOUT = {
    nuqta: [
      { ch: "क़", note: "Nuqta Qaf (/q/)" },
      { ch: "ख़", note: "Nuqta Kh (/x/)" },
      { ch: "ग़", note: "Nuqta Gh (/ɣ/)" },
      { ch: "ज़", note: "Nuqta Z (/z/)" },
      { ch: "ड़", note: "Retroflex Rha" },
      { ch: "ढ़", note: "Aspirated Rha" },
      { ch: "फ़", note: "Nuqta F (/f/)" },
      { ch: "य़", note: "Nuqta Y" },
    ],
    punct: [
      { ch: "।", note: "पूर्ण विराम (Purna Viram)" },
      { ch: ",", note: "अल्प विराम (Comma)" },
      { ch: "—", note: "Caesura Dash" },
      { ch: "…", note: "Pause Ellipsis" },
      { ch: "?", note: "Question Mark" },
      { ch: "!", note: "Exclamation" },
    ],
    vowels: ["अ", "आ", "इ", "ई", "उ", "ऊ", "ऋ", "ए", "ऐ", "ओ", "औ", "अं", "अः", "ऑ"],
    matras: [
      { ch: "ा", label: "ा", note: "आ मात्रा", kind: "matra" },
      { ch: "ि", label: "ि", note: "इ मात्रा", kind: "matra" },
      { ch: "ी", label: "ी", note: "ई मात्रा", kind: "matra" },
      { ch: "ु", label: "ु", note: "उ मात्रा", kind: "matra" },
      { ch: "ू", label: "ू", note: "ऊ मात्रा", kind: "matra" },
      { ch: "ृ", label: "ृ", note: "ऋ मात्रा", kind: "matra" },
      { ch: "े", label: "े", note: "ए मात्रा", kind: "matra" },
      { ch: "ै", label: "ै", note: "ऐ मात्रा", kind: "matra" },
      { ch: "ो", label: "ो", note: "ओ मात्रा", kind: "matra" },
      { ch: "ौ", label: "ौ", note: "औ मात्रा", kind: "matra" },
      { ch: "ॉ", label: "ॉ", note: "ऑ मात्रा", kind: "matra" },
      { ch: "ं", label: "ं", note: "अनुस्वार (Bindu)", kind: "sign" },
      { ch: "ँ", label: "ँ", note: "चन्द्रबिन्दु (Nasal)", kind: "sign" },
      { ch: "ः", label: "ः", note: "विसर्ग", kind: "sign" },
      { ch: "्", label: "्", note: "हलन्त (Half-letter)", kind: "sign" },
      { ch: "़", label: "़", note: "नक़्ता चिह्न (Nuqta)", kind: "sign" },
    ],
    consonantGroups: [
      { tag: "क–ञ", title: "स्पर्श व्यंजन (कंठ्य व तालव्य)", chars: ["क", "ख", "ग", "घ", "ङ", "च", "छ", "ज", "झ", "ञ"] },
      { tag: "ट–न", title: "स्पर्श व्यंजन (मूर्धन्य व दन्त्य)", chars: ["ट", "ठ", "ड", "ढ", "ण", "त", "थ", "द", "ध", "न"] },
      { tag: "प–व", title: "ओष्ठ्य व अंतःस्थ", chars: ["प", "फ", "ब", "भ", "म", "य", "र", "ल", "व"] },
      { tag: "ऊष्म+संयुक्त", title: "ऊष्म व्यंजन एवं संयुक्ताक्षर", chars: ["श", "ष", "स", "ह", "क्ष", "त्र", "ज्ञ", "श्र"] },
    ],
    conjuncts: new Set(["क्ष", "त्र", "ज्ञ", "श्र"]),
  };

  const URDU_VOWEL_SET = new Set(["ا", "و", "ی", "ے", "ء", "ہ", "ھ", "آ", "أ", "ؤ", "ئ", "ۂ"]);
  const URDU_SPECIAL_SET = new Set(["پ", "ٹ", "ث", "چ", "ح", "خ", "ڈ", "ذ", "ڑ", "ز", "ژ", "ش", "ص", "ض", "ط", "ظ", "ع", "غ", "ف", "ق", "گ", "ں"]);

  const URDU_LAYOUT = {
    rows: [
      { tag: "الف–ذال", chars: ["ا", "ب", "پ", "ت", "ٹ", "ث", "ج", "چ", "ح", "خ", "د", "ڈ", "ذ"] },
      { tag: "رے–فے", chars: ["ر", "ڑ", "ز", "ژ", "س", "ش", "ص", "ض", "ط", "ظ", "ع", "غ", "ف"] },
      { tag: "قاف–ے", chars: ["ق", "ک", "گ", "ل", "م", "ن", "ں", "و", "ہ", "ھ", "ء", "ی", "ے"] },
    ],
    aerab: [
      { ch: "َ", label: "َ زبر", note: "Zabar", kind: "aerab" },
      { ch: "ِ", label: "ِ زیر", note: "Zer / Izafat", kind: "aerab" },
      { ch: "ُ", label: "ُ پیش", note: "Pesh", kind: "aerab" },
      { ch: "ّ", label: "ّ تشدید", note: "Tashdeed", kind: "aerab" },
      { ch: "ْ", label: "ْ جزم", note: "Jazm", kind: "aerab" },
      { ch: "ً", label: "ً دو زبر", note: "Do Zabar", kind: "aerab" },
      { ch: "ٰ", label: "ٰ کھڑی زبر", note: "Khadi Zabar", kind: "aerab" },
      { ch: "ٔ", label: "ٔ ہمزہ", note: "Hamza", kind: "aerab" },
      { ch: "آ", label: "آ", note: "Alif Madda (Vowel)", kind: "vowel" },
      { ch: "أ", label: "أ", note: "Alif Hamza (Vowel)", kind: "vowel" },
      { ch: "ؤ", label: "ؤ", note: "Wao Hamza (Vowel)", kind: "vowel" },
      { ch: "ئ", label: "ئ", note: "Ye Hamza (Vowel)", kind: "vowel" },
      { ch: "ۂ", label: "ۂ", note: "He Hamza (Vowel)", kind: "vowel" },
      { ch: "،", label: "،", note: "Sakta", kind: "punct" },
      { ch: "۔", label: "۔", note: "Khatma", kind: "punct" },
      { ch: "؟", label: "؟", note: "Sawal", kind: "punct" },
      { ch: "؛", label: "؛", note: "Waqfa", kind: "punct" },
      { ch: "—", label: "—", note: "Dash", kind: "punct" },
      { ch: "…", label: "…", note: "Silence", kind: "punct" },
    ],
  };

  // Client-side Trie Node for instant keystroke lookups (< 1ms)
  function createTrieNode() {
    return { c: Object.create(null), items: [] };
  }

  function insertTrieWord(root, key, entry) {
    if (!key) return;
    let node = root;
    const len = Math.min(key.length, 20);
    for (let i = 0; i < len; i += 1) {
      const ch = key[i];
      if (!node.c[ch]) node.c[ch] = createTrieNode();
      node = node.c[ch];
      if (node.items.length < 18 && !node.items.includes(entry)) {
        node.items.push(entry);
      }
    }
  }

  function queryTrie(root, prefix, maxOut) {
    if (!prefix) return [];
    let node = root;
    for (let i = 0; i < prefix.length; i += 1) {
      const ch = prefix[i];
      if (!node.c[ch]) return [];
      node = node.c[ch];
    }
    return node.items.slice(0, maxOut || 12);
  }

  // Runtime state
  let imeMode = "on";
  try {
    const savedMode = localStorage.getItem(MODE_STORAGE_KEY);
    if (savedMode && VALID_MODES.has(savedMode)) {
      imeMode = savedMode;
    } else if (
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(max-width: 767px) and (pointer: coarse)").matches
    ) {
      imeMode = "predictions_only";
    }
  } catch (e) {}

  let bundleLoaded = false;
  let bundlePromise = null;
  let lexiconData = {
    hi: [],
    ur: [],
    memory_rules: [],
    izafat_hi: {},
    izafat_ur: {},
    next_hi: {},
    next_ur: {},
  };

  let tries = {
    hiNative: createTrieNode(),
    hiStripped: createTrieNode(),
    hiRoman: createTrieNode(),
    urNative: createTrieNode(),
    urRoman: createTrieNode(),
  };

  const sessionApiCache = new Map();
  let aerabExpanded = true;
  let activeDock = null;        // "stage" | "main"
  let activeTextarea = null;    // HTMLTextAreaElement
  let blurCloseTimers = { stage: null, main: null };

  const dockStates = {
    stage: {
      dockId: "stageImeDock",
      open: false,
      script: "hi",
      manualScriptOverride: null,
      passiveHinglishSource: false,
      predictions: [],
      selectedIndex: 0,
      dismissedKey: "",
      tokenInfo: null,
      navigatedNative: false,
      fetchSeq: 0,
      floatingPos: null,
      customSize: null,
    },
    main: {
      dockId: "mainImeDock",
      open: false,
      script: "hi",
      manualScriptOverride: null,
      passiveHinglishSource: false,
      predictions: [],
      selectedIndex: 0,
      dismissedKey: "",
      tokenInfo: null,
      navigatedNative: false,
      fetchSeq: 0,
      floatingPos: null,
      customSize: null,
    },
  };

  function _setCssVar(el, prop, val) {
    if (!el || !el.style) return;
    if (typeof el.style.setProperty === "function") {
      if (val === null || val === undefined || val === "") el.style.removeProperty(prop);
      else el.style.setProperty(prop, String(val));
    } else {
      el.style[prop] = val == null ? "" : String(val);
    }
  }

  function _clampScale(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return 1.0;
    return Math.round(Math.max(MIN_DOCK_SCALE, Math.min(MAX_DOCK_SCALE, n)) * 1000) / 1000;
  }

  function loadSavedSize(dockKey) {
    try {
      const raw = localStorage.getItem(`${SIZE_STORAGE_PREFIX}${dockKey}`);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed && (typeof parsed.width === "number" || typeof parsed.scale === "number")) {
        return {
          width: typeof parsed.width === "number" ? Math.round(parsed.width) : null,
          scale: _clampScale(parsed.scale ?? 1.0),
        };
      }
    } catch (e) {}
    return null;
  }

  function saveDockSize(dockKey, sizeObj) {
    try {
      if (!sizeObj) {
        localStorage.removeItem(`${SIZE_STORAGE_PREFIX}${dockKey}`);
      } else {
        localStorage.setItem(`${SIZE_STORAGE_PREFIX}${dockKey}`, JSON.stringify(sizeObj));
      }
    } catch (e) {}
  }

  function applyDockSize(dockKey) {
    const state = dockStates[dockKey];
    const dockEl = document.getElementById(state?.dockId);
    if (!state || !dockEl) return;

    const vp = _getViewportSize();
    const cs = state.customSize;
    const scale = _clampScale(cs?.scale ?? 1.0);
    const keyH = Math.round(30 * scale);
    const keyFont = (14.5 * scale).toFixed(1);
    const matraFont = (13.5 * scale).toFixed(1);
    const ctrlFont = Math.max(9.5, 11 * Math.min(1.25, scale)).toFixed(1);
    const rowGap = Math.max(2, Math.round(3.5 * scale));

    _setCssVar(dockEl, "--ime-scale", scale.toFixed(3));
    _setCssVar(dockEl, "--ime-key-h", `${keyH}px`);
    _setCssVar(dockEl, "--ime-key-font", `${keyFont}px`);
    _setCssVar(dockEl, "--ime-matra-font", `${matraFont}px`);
    _setCssVar(dockEl, "--ime-ctrl-font", `${ctrlFont}px`);
    _setCssVar(dockEl, "--ime-row-gap", `${rowGap}px`);

    const isCustom = Boolean(cs && (cs.width !== null || Math.abs(scale - 1.0) > 0.015));
    dockEl.classList.toggle("is-resized", isCustom);

    const sizeBadge = dockEl.querySelector(`[data-ime-size-label="${dockKey}"]`);
    if (sizeBadge) sizeBadge.textContent = `${Math.round(scale * 100)}%`;
    const resetSizeBtn = dockEl.querySelector(`[data-ime-reset-size="${dockKey}"]`);
    if (resetSizeBtn) resetSizeBtn.classList.toggle("hidden", !isCustom);

    if (!state.floatingPos) {
      if (cs && typeof cs.width === "number" && cs.width > 0) {
        const clampedW = Math.max(MIN_DOCK_WIDTH, Math.min(vp.w - 16, Math.round(cs.width)));
        dockEl.style.width = `${clampedW}px`;
        dockEl.style.maxWidth = "calc(100vw - 16px)";
        dockEl.style.alignSelf = "center";
        dockEl.style.marginInline = "auto";
      } else {
        dockEl.style.width = "";
        dockEl.style.maxWidth = "";
        dockEl.style.alignSelf = "";
        dockEl.style.marginInline = "";
      }
    }
  }

  function setSize(dockKey, widthPx, scale) {
    const state = dockStates[dockKey];
    if (!state) return null;
    const vp = _getViewportSize();
    const nextW = (typeof widthPx === "number" && Number.isFinite(widthPx) && widthPx > 0)
      ? Math.max(MIN_DOCK_WIDTH, Math.min(vp.w - 16, Math.round(widthPx)))
      : (state.customSize?.width ?? null);
    const nextScale = _clampScale(typeof scale === "number" ? scale : (state.customSize?.scale ?? 1.0));
    state.customSize = { width: nextW, scale: nextScale };
    if (state.floatingPos && nextW) {
      state.floatingPos.width = nextW;
    }
    applyDockSize(dockKey);
    if (state.floatingPos) {
      applyFloatingPosition(dockKey);
      saveFloatingPosition(dockKey, state.floatingPos);
    }
    saveDockSize(dockKey, state.customSize);
    return { ...state.customSize };
  }

  function stepSize(dockKey, deltaScale) {
    const state = dockStates[dockKey];
    if (!state) return null;
    const curScale = state.customSize?.scale ?? 1.0;
    const nextScale = _clampScale(curScale + Number(deltaScale || 0));
    const res = setSize(dockKey, state.customSize?.width ?? null, nextScale);
    if (activeTextarea && document.body.contains(activeTextarea)) {
      activeTextarea.focus({ preventScroll: true });
    }
    return res;
  }

  function resetSize(dockKey) {
    const state = dockStates[dockKey];
    if (!state) return;
    state.customSize = null;
    saveDockSize(dockKey, null);
    if (state.floatingPos) {
      const vp = _getViewportSize();
      state.floatingPos.width = Math.min(vp.w - 16, 620);
      saveFloatingPosition(dockKey, state.floatingPos);
      applyFloatingPosition(dockKey);
    }
    applyDockSize(dockKey);
    const el = getTargetTextareaForDock(dockKey);
    if (el && document.activeElement !== el) {
      el.focus({ preventScroll: true });
    }
  }

  function _getPreferredMainAudioScript() {
    const rUrdu = document.getElementById("reciteScriptUrdu");
    if (rUrdu && rUrdu.checked) return "ur";
    const mainUrBtn = document.getElementById("scriptModeBtn-urdu");
    if (mainUrBtn && mainUrBtn.getAttribute("aria-pressed") === "true") return "ur";
    if (typeof getSelectedVoiceObj === "function") {
      const vo = getSelectedVoiceObj();
      if (vo && typeof voiceMatchesLanguage === "function" && voiceMatchesLanguage(vo, "urdu")) {
        return "ur";
      }
    }
    return "hi";
  }

  function _getDefaultDockForPage() {
    const modal = document.getElementById("recitationModal");
    if (modal && modal.classList && !modal.classList.contains("hidden")) {
      return "stage";
    }
    return "main";
  }

  function _getViewportSize() {
    return {
      w: Math.max(320, Number(window.innerWidth || document.documentElement?.clientWidth || 1024)),
      h: Math.max(240, Number(window.innerHeight || document.documentElement?.clientHeight || 768)),
    };
  }

  function loadSavedPosition(dockKey) {
    try {
      const raw = localStorage.getItem(`${POS_STORAGE_PREFIX}${dockKey}`);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed.x === "number" && typeof parsed.y === "number") {
        return {
          x: parsed.x,
          y: parsed.y,
          width: typeof parsed.width === "number" ? parsed.width : null,
        };
      }
    } catch (e) {}
    return null;
  }

  function saveFloatingPosition(dockKey, pos) {
    try {
      if (!pos) {
        localStorage.removeItem(`${POS_STORAGE_PREFIX}${dockKey}`);
      } else {
        localStorage.setItem(`${POS_STORAGE_PREFIX}${dockKey}`, JSON.stringify(pos));
      }
    } catch (e) {}
  }

  function applyFloatingPosition(dockKey) {
    const state = dockStates[dockKey];
    const dockEl = document.getElementById(state?.dockId);
    if (!state || !dockEl) return;

    const resetBtn = dockEl.querySelector(`[data-ime-reset-pos="${dockKey}"]`);
    if (!state.floatingPos) {
      dockEl.classList.remove("is-floating");
      dockEl.style.position = "";
      dockEl.style.left = "";
      dockEl.style.top = "";
      dockEl.style.width = "";
      dockEl.style.zIndex = "";
      if (resetBtn) resetBtn.classList.add("hidden");
      return;
    }

    const vp = _getViewportSize();
    dockEl.classList.add("is-floating");
    dockEl.style.position = "fixed";
    dockEl.style.zIndex = "95";

    const targetW = state.floatingPos.width
      ? Math.min(vp.w - 16, Math.max(MIN_DOCK_WIDTH, Math.round(state.floatingPos.width)))
      : (state.customSize?.width ? Math.min(vp.w - 16, Math.max(MIN_DOCK_WIDTH, Math.round(state.customSize.width))) : Math.min(vp.w - 16, 620));
    dockEl.style.width = `${targetW}px`;
    dockEl.style.maxWidth = "calc(100vw - 16px)";
    dockEl.style.alignSelf = "";
    dockEl.style.marginInline = "";

    const rect = typeof dockEl.getBoundingClientRect === "function"
      ? dockEl.getBoundingClientRect()
      : { width: targetW, height: 220 };
    const actualW = Math.min(vp.w - 16, rect.width || targetW);
    const actualH = Math.max(48, rect.height || 220);

    const maxX = Math.max(8, vp.w - actualW - 8);
    const maxY = Math.max(8, vp.h - Math.min(actualH, vp.h - 16) - 8);
    const clampedX = Math.max(8, Math.min(maxX, Math.round(state.floatingPos.x)));
    const clampedY = Math.max(8, Math.min(maxY, Math.round(state.floatingPos.y)));

    state.floatingPos.x = clampedX;
    state.floatingPos.y = clampedY;
    state.floatingPos.width = targetW;

    dockEl.style.left = `${clampedX}px`;
    dockEl.style.top = `${clampedY}px`;
    if (resetBtn) resetBtn.classList.remove("hidden");
  }

  function setPosition(dockKey, x, y, width) {
    const state = dockStates[dockKey];
    if (!state) return;
    state.floatingPos = {
      x: Number(x) || 8,
      y: Number(y) || 8,
      width: typeof width === "number" ? width : (state.floatingPos?.width || null),
    };
    applyFloatingPosition(dockKey);
    saveFloatingPosition(dockKey, state.floatingPos);
    return { ...state.floatingPos };
  }

  function resetPosition(dockKey) {
    const state = dockStates[dockKey];
    if (!state) return;
    state.floatingPos = null;
    saveFloatingPosition(dockKey, null);
    applyFloatingPosition(dockKey);
    const el = getTargetTextareaForDock(dockKey);
    if (el && document.activeElement !== el) {
      el.focus({ preventScroll: true });
    }
  }

  function bindDragHandle(dockKey) {
    const state = dockStates[dockKey];
    const dockEl = document.getElementById(state?.dockId);
    if (!dockEl) return;
    const handle = dockEl.querySelector(`[data-ime-drag-handle="${dockKey}"]`) || dockEl.querySelector(".ime-dock-topbar");
    if (!handle || handle.dataset.imeDragBound === "true") return;
    handle.dataset.imeDragBound = "true";

    let dragCtx = null;

    function getPt(ev) {
      if (ev.touches && ev.touches[0]) {
        return { x: ev.touches[0].clientX, y: ev.touches[0].clientY };
      }
      return { x: Number(ev.clientX || 0), y: Number(ev.clientY || 0) };
    }

    function onStart(ev) {
      if (ev.button !== undefined && ev.button !== 0) return;
      const tgt = ev.target;
      if (tgt && typeof tgt.closest === "function" && tgt.closest("button, a, input, select")) {
        return;
      }
      if (typeof ev.preventDefault === "function") ev.preventDefault();

      const pt = getPt(ev);
      const rect = typeof dockEl.getBoundingClientRect === "function"
        ? dockEl.getBoundingClientRect()
        : { left: 24, top: 24, width: 520, height: 220 };
      const vp = _getViewportSize();
      const widthPx = state.floatingPos?.width || Math.min(vp.w - 16, Math.max(300, Math.round(rect.width || 520)));
      const startLeft = state.floatingPos ? state.floatingPos.x : Math.round(rect.left || 24);
      const startTop = state.floatingPos ? state.floatingPos.y : Math.round(rect.top || 24);

      state.floatingPos = { x: startLeft, y: startTop, width: widthPx };
      applyFloatingPosition(dockKey);
      dockEl.classList.add("is-dragging");

      dragCtx = {
        startClientX: pt.x,
        startClientY: pt.y,
        origX: state.floatingPos.x,
        origY: state.floatingPos.y,
      };
    }

    function onMove(ev) {
      if (!dragCtx) return;
      if (typeof ev.preventDefault === "function") ev.preventDefault();
      const pt = getPt(ev);
      const nextX = dragCtx.origX + (pt.x - dragCtx.startClientX);
      const nextY = dragCtx.origY + (pt.y - dragCtx.startClientY);
      state.floatingPos.x = nextX;
      state.floatingPos.y = nextY;
      applyFloatingPosition(dockKey);
    }

    function onEnd() {
      if (!dragCtx) return;
      dragCtx = null;
      dockEl.classList.remove("is-dragging");
      saveFloatingPosition(dockKey, state.floatingPos);
      if (activeTextarea && document.body.contains(activeTextarea)) {
        activeTextarea.focus({ preventScroll: true });
      }
    }

    // Preserve textarea focus on mousedown before pointer/drag
    handle.addEventListener("mousedown", (ev) => {
      if (typeof ev.preventDefault === "function") ev.preventDefault();
      if (!window.PointerEvent) onStart(ev);
    });

    if (window.PointerEvent) {
      handle.addEventListener("pointerdown", onStart);
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onEnd);
      window.addEventListener("pointercancel", onEnd);
    } else {
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onEnd);
      handle.addEventListener("touchstart", onStart, { passive: false });
      window.addEventListener("touchmove", onMove, { passive: false });
      window.addEventListener("touchend", onEnd);
    }

    handle.addEventListener("dblclick", (ev) => {
      const tgt = ev.target;
      if (tgt && typeof tgt.closest === "function" && tgt.closest("button, a, input, select")) return;
      resetPosition(dockKey);
    });
  }

  function bindResizeHandles(dockKey) {
    const state = dockStates[dockKey];
    const dockEl = document.getElementById(state?.dockId);
    if (!dockEl) return;

    const handles = [
      { el: dockEl.querySelector(`[data-ime-resize-handle="${dockKey}"]`), axis: "both" },
      { el: dockEl.querySelector(`[data-ime-resize-edge="right"]`), axis: "x" },
      { el: dockEl.querySelector(`[data-ime-resize-edge="bottom"]`), axis: "y" },
    ].filter(h => Boolean(h.el));

    if (!handles.length) return;

    let resizeCtx = null;
    function getPt(ev) {
      if (ev.touches && ev.touches[0]) {
        return { x: ev.touches[0].clientX, y: ev.touches[0].clientY };
      }
      return { x: Number(ev.clientX || 0), y: Number(ev.clientY || 0) };
    }

    function onStart(axis, ev) {
      if (ev.button !== undefined && ev.button !== 0) return;
      if (typeof ev.preventDefault === "function") ev.preventDefault();
      if (typeof ev.stopPropagation === "function") ev.stopPropagation();

      const pt = getPt(ev);
      const rect = typeof dockEl.getBoundingClientRect === "function"
        ? dockEl.getBoundingClientRect()
        : { width: 560, height: 260 };

      resizeCtx = {
        axis,
        startX: pt.x,
        startY: pt.y,
        origWidth: Math.max(MIN_DOCK_WIDTH, Math.round(rect.width || state.customSize?.width || 560)),
        origScale: _clampScale(state.customSize?.scale ?? 1.0),
        isFloating: Boolean(state.floatingPos),
      };
      dockEl.classList.add("is-resizing");
    }

    function onMove(ev) {
      if (!resizeCtx) return;
      if (typeof ev.preventDefault === "function") ev.preventDefault();
      const pt = getPt(ev);
      const dx = pt.x - resizeCtx.startX;
      const dy = pt.y - resizeCtx.startY;
      // Centered docked container grows on both sides (+2*dx) when dragging right edge outward; floating grows +dx
      const multX = resizeCtx.isFloating ? 1 : 2;
      const nextW = (resizeCtx.axis === "y")
        ? (state.customSize?.width ?? null)
        : Math.round(resizeCtx.origWidth + dx * multX);
      const nextScale = (resizeCtx.axis === "x")
        ? resizeCtx.origScale
        : _clampScale(resizeCtx.origScale + dy / 220);
      setSize(dockKey, nextW, nextScale);
    }

    function onEnd() {
      if (!resizeCtx) return;
      resizeCtx = null;
      dockEl.classList.remove("is-resizing");
      if (activeTextarea && document.body.contains(activeTextarea)) {
        activeTextarea.focus({ preventScroll: true });
      }
    }

    handles.forEach(({ el, axis }) => {
      if (el.dataset.imeResizeBound === "true") return;
      el.dataset.imeResizeBound = "true";
      el.addEventListener("mousedown", (ev) => {
        if (typeof ev.preventDefault === "function") ev.preventDefault();
        if (!window.PointerEvent) onStart(axis, ev);
      });
      if (window.PointerEvent) {
        el.addEventListener("pointerdown", (ev) => onStart(axis, ev));
      } else {
        el.addEventListener("touchstart", (ev) => onStart(axis, ev), { passive: false });
      }
      el.addEventListener("dblclick", (ev) => {
        if (typeof ev.preventDefault === "function") ev.preventDefault();
        resetSize(dockKey);
      });
    });

    if (dockEl.dataset.imeResizeWinBound !== "true") {
      dockEl.dataset.imeResizeWinBound = "true";
      if (window.PointerEvent) {
        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onEnd);
        window.addEventListener("pointercancel", onEnd);
      } else {
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onEnd);
        window.addEventListener("touchmove", onMove, { passive: false });
        window.addEventListener("touchend", onEnd);
      }
    }
  }

  function buildClientTries() {
    tries = {
      hiNative: createTrieNode(),
      hiStripped: createTrieNode(),
      hiRoman: createTrieNode(),
      urNative: createTrieNode(),
      urRoman: createTrieNode(),
    };

    const sortedHi = [...(lexiconData.hi || [])].sort((a, b) => {
      if ((a.t || 2) !== (b.t || 2)) return (a.t || 2) - (b.t || 2);
      if ((b.s || 0) !== (a.s || 0)) return (b.s || 0) - (a.s || 0);
      return (a.w || "").length - (b.w || "").length;
    });
    for (const item of sortedHi) {
      const w = toNFC(item.w);
      insertTrieWord(tries.hiNative, w, item);
      const sw = stripHiNuqta(w);
      if (sw && sw !== w) insertTrieWord(tries.hiStripped, sw, item);
      else insertTrieWord(tries.hiStripped, w, item);
      const aliases = Array.isArray(item.a) ? item.a : (item.r ? [item.r] : []);
      for (const al of aliases) {
        if (al) insertTrieWord(tries.hiRoman, String(al).toLowerCase(), item);
      }
    }

    const sortedUr = [...(lexiconData.ur || [])].sort((a, b) => {
      if ((a.t || 2) !== (b.t || 2)) return (a.t || 2) - (b.t || 2);
      if ((b.s || 0) !== (a.s || 0)) return (b.s || 0) - (a.s || 0);
      return (a.w || "").length - (b.w || "").length;
    });
    for (const item of sortedUr) {
      const w = stripUrAerab(item.w);
      insertTrieWord(tries.urNative, w, item);
      const aliases = Array.isArray(item.a) ? item.a : (item.r ? [item.r] : []);
      for (const al of aliases) {
        if (al) insertTrieWord(tries.urRoman, String(al).toLowerCase(), item);
      }
    }
  }

  async function ensureLexiconBundle(forceRefresh) {
    if (bundleLoaded && !forceRefresh) return lexiconData;
    if (bundlePromise && !forceRefresh) return bundlePromise;

    bundlePromise = fetch("/api/ime/lexicon-bundle")
      .then(r => (r.ok ? r.json() : null))
      .then(data => {
        if (data && data.success) {
          lexiconData = data;
          buildClientTries();
          bundleLoaded = true;
        }
        return lexiconData;
      })
      .catch(() => lexiconData)
      .finally(() => {
        bundlePromise = null;
      });
    return bundlePromise;
  }

  function resolveEditorScript(textarea, dockKey) {
    const state = dockStates[dockKey];
    if (state) state.passiveHinglishSource = false;
    if (state && state.manualScriptOverride) {
      return state.manualScriptOverride;
    }
    if (!textarea) return "hi";
    const id = textarea.id || "";
    if (id === "convertedUrduText") return "ur";
    if (id === "convertedHindiText") return "hi";

    const val = String(textarea.value || "");
    if (id === "modalLyricsBox") {
      const urBtn = document.getElementById("stageScriptBtn-urdu");
      const hiBtn = document.getElementById("stageScriptBtn-hindi");
      if (urBtn && urBtn.getAttribute("aria-pressed") === "true") return "ur";
      if (hiBtn && hiBtn.getAttribute("aria-pressed") === "true") return "hi";
      if (textarea.getAttribute("dir") === "rtl" || UR_RE.test(val)) return "ur";
      if (DEV_RE.test(val)) return "hi";
      if (typeof getSelectedVoiceObj === "function") {
        const vo = getSelectedVoiceObj();
        if (vo && typeof voiceMatchesLanguage === "function" && voiceMatchesLanguage(vo, "urdu")) {
          return "ur";
        }
      }
      return "hi";
    }

    // #rawInput handling
    const mainUrBtn = document.getElementById("scriptModeBtn-urdu");
    const mainHiBtn = document.getElementById("scriptModeBtn-hindi");
    const mainHgBtn = document.getElementById("scriptModeBtn-hinglish");
    if (mainUrBtn && mainUrBtn.getAttribute("aria-pressed") === "true") return "ur";
    if (mainHiBtn && mainHiBtn.getAttribute("aria-pressed") === "true") return "hi";
    if (mainHgBtn && mainHgBtn.getAttribute("aria-pressed") === "true") return "hinglish_skip";

    if (UR_RE.test(val) && !DEV_RE.test(val)) return "ur";
    if (DEV_RE.test(val)) return "hi";

    // When split columns show Roman Hinglish on the left (#rawInput) with Keep Original,
    // still open the Virtual Keyboard + Prediction Bar in the active audio script (Hindi/Urdu),
    // while marking passiveHinglishSource so physical Space/Enter doesn't overwrite Roman typing.
    const convPane = document.getElementById("hinglishConvertedPane");
    const isSplitHinglish = Boolean(convPane && !convPane.classList.contains("hidden") && LAT_RE.test(val));
    if (isSplitHinglish) {
      if (state) state.passiveHinglishSource = true;
      return _getPreferredMainAudioScript();
    }

    return _getPreferredMainAudioScript();
  }

  function extractTokenContext(textarea, scriptKey) {
    const val = String(textarea?.value || "");
    const caret = typeof textarea?.selectionStart === "number" ? textarea.selectionStart : val.length;
    const beforeCaret = val.slice(0, caret);

    // 1. Check Latin phonetic word right before caret (`khamoshi`, `ghazal`, or after hyphen `-`)
    const latM = beforeCaret.match(/([A-Za-z][A-Za-z']*)$/);
    if (latM) {
      const tok = latM[1];
      const tokenStart = caret - tok.length;
      const contextBefore = beforeCaret.slice(0, tokenStart);
      return {
        token: tok,
        tokenStart,
        caret,
        contextBefore,
        isLatin: true,
        isNative: false,
      };
    }

    // 2. Check Devanagari word right before caret (keep trailing -ए- in contextBefore so izafat completes cleanly)
    if (scriptKey === "hi") {
      const devM = beforeCaret.match(/([\u0900-\u097F]+)$/);
      if (devM) {
        const tok = toNFC(devM[1]);
        const tokenStart = caret - devM[1].length;
        const contextBefore = beforeCaret.slice(0, tokenStart);
        return {
          token: tok,
          tokenStart,
          caret,
          contextBefore,
          isLatin: false,
          isNative: true,
        };
      }
    }

    // 3. Check Urdu word right before caret (excluding standalone space so `دردِ ` checks contextBefore)
    if (scriptKey === "ur") {
      const urM = beforeCaret.match(/([\u0600-\u06FF]+)$/);
      if (urM) {
        const tok = toNFC(urM[1]);
        // If word ends with izafat zer (\u0650), don't treat it as a bare word token—treat next space as izafat stem
        const tokenStart = caret - urM[1].length;
        const contextBefore = beforeCaret.slice(0, tokenStart);
        return {
          token: tok,
          tokenStart,
          caret,
          contextBefore,
          isLatin: false,
          isNative: true,
        };
      }
    }

    // 4. Empty token (e.g. right after `दर्द-ए-`, `دردِ `, or space after stem)
    return {
      token: "",
      tokenStart: caret,
      caret,
      contextBefore: beforeCaret,
      isLatin: false,
      isNative: false,
    };
  }

  function detectClientIzafatOrNextWord(contextBefore, script) {
    const ctx = toNFC(contextBefore || "");
    if (!ctx) return { isIzafat: false, words: [] };

    if (script === "ur") {
      const map = lexiconData.izafat_ur || {};
      const nextMap = lexiconData.next_ur || {};
      const m = ctx.match(/([\u0600-\u06FF]+)\s*$/);
      const stem = m ? m[1] : "";
      if (stem && map[stem]) return { isIzafat: true, words: map[stem] };
      if (ctx.trimEnd().endsWith("\u0650") || (stem.endsWith("\u0650") && stem.length >= 2)) {
        const stripped = stripUrAerab(stem);
        for (const [k, vals] of Object.entries(map)) {
          if (k !== "_default" && stripUrAerab(k) === stripped) {
            return { isIzafat: true, words: vals };
          }
        }
        return { isIzafat: true, words: map._default || [] };
      }
      if (/[ \n]$/.test(ctx) && stem && nextMap[stem]) {
        return { isIzafat: false, words: nextMap[stem] };
      }
      return { isIzafat: false, words: [] };
    }

    const map = lexiconData.izafat_hi || {};
    const nextMap = lexiconData.next_hi || {};
    if (/(?:-\u090f|-ए|-\u0947)-?\s*$/i.test(ctx.trimEnd())) {
      const fullM = ctx.match(/([\u0900-\u097F]+(?:-[\u0900-\u097F]+)*)-?\s*$/);
      const rawStem = fullM ? toNFC(fullM[1]).replace(/-$/, "") : "";
      const baseStem = rawStem.replace(/-ए$/, "");
      for (const k of [rawStem, `${baseStem}-ए`]) {
        if (k && map[k]) return { isIzafat: true, words: map[k] };
      }
      return { isIzafat: true, words: map._default || [] };
    }
    if (/[ \n]$/.test(ctx)) {
      const lwM = ctx.match(/([\u0900-\u097F]+)\s+$/);
      const lw = lwM ? toNFC(lwM[1]) : "";
      if (lw && nextMap[lw]) return { isIzafat: false, words: nextMap[lw] };
    }
    return { isIzafat: false, words: [] };
  }

  function predictLocalInstant(tokenInfo, script) {
    const out = [];
    const seen = new Set();
    const tok = toNFC(tokenInfo.token || "").trim();
    const ctxRes = detectClientIzafatOrNextWord(tokenInfo.contextBefore, script);

    function pushCand(word, tier, source, hint, roman) {
      const w = toNFC(word).trim();
      if (!w) return;
      const dedupeKey = script === "ur" ? stripUrAerab(w) : w;
      if (seen.has(dedupeKey)) return;
      seen.add(dedupeKey);
      out.push({
        word: w,
        display: w,
        tier: tier || 2,
        source: source || "talaffuz_lexicon",
        hint: hint || "",
        roman: roman || "",
      });
    }

    if (ctxRes.words && ctxRes.words.length) {
      for (const cw of ctxRes.words) {
        const cwN = toNFC(cw);
        if (!tok) {
          pushCand(cwN, 2, ctxRes.isIzafat ? "izafat_poetic" : "poetic_next", ctxRes.isIzafat ? "इज़ाफ़त / اِضافت" : "Poetic Flow", "");
        } else if (script === "hi" && (cwN.startsWith(tok) || stripHiNuqta(cwN).startsWith(stripHiNuqta(tok)))) {
          pushCand(cwN, 2, "izafat_poetic", "इज़ाफ़त Match", "");
        } else if (script === "ur" && stripUrAerab(cwN).startsWith(stripUrAerab(tok))) {
          pushCand(cwN, 2, "izafat_poetic", "اضافت Match", "");
        }
        if (out.length >= 5) return { isIzafat: ctxRes.isIzafat, suggestions: out.slice(0, 5) };
      }
    }

    if (!tok) {
      return { isIzafat: ctxRes.isIzafat, suggestions: out.slice(0, 5) };
    }

    if (tokenInfo.isLatin) {
      const tokL = tok.toLowerCase();
      const romanTrie = script === "ur" ? tries.urRoman : tries.hiRoman;
      const hits = queryTrie(romanTrie, tokL, 14);
      // Prioritize exact Roman match first, then Tier 1 Memory, then shortest/highest-score prefix match
      hits.sort((a, b) => {
        const aExact = (a.a || [a.r]).includes(tokL) ? 0 : 1;
        const bExact = (b.a || [b.r]).includes(tokL) ? 0 : 1;
        if (aExact !== bExact) return aExact - bExact;
        if ((a.t || 2) !== (b.t || 2)) return (a.t || 2) - (b.t || 2);
        return (a.w || "").length - (b.w || "").length;
      });
      for (const rec of hits) {
        pushCand(rec.w, rec.t, rec.t === 1 ? "pronunciation_memory" : "talaffuz_lexicon", rec.n || rec.r, rec.r);
        if (out.length >= 5) break;
      }
    } else if (script === "hi") {
      const tokS = stripHiNuqta(tok);
      const exactHits = queryTrie(tries.hiNative, tok, 10);
      const looseHits = queryTrie(tries.hiStripped, tokS, 14);
      for (const bucket of [exactHits, looseHits]) {
        for (const rec of bucket) {
          pushCand(rec.w, rec.t, rec.t === 1 ? "pronunciation_memory" : "talaffuz_lexicon", rec.n || rec.r, rec.r);
          if (out.length >= 5) break;
        }
        if (out.length >= 5) break;
      }
    } else {
      const tokU = stripUrAerab(tok);
      const urHits = queryTrie(tries.urNative, tokU, 12);
      for (const rec of urHits) {
        pushCand(rec.w, rec.t, rec.t === 1 ? "pronunciation_memory" : "talaffuz_lexicon", rec.n || rec.r, rec.r);
        if (out.length >= 5) break;
      }
    }

    return { isIzafat: ctxRes.isIzafat, suggestions: out.slice(0, 5) };
  }

  async function fetchBackendPredictions(dockKey, tokenInfo, script, seq) {
    const cacheKey = `${script}|${(tokenInfo.token || "").toLowerCase()}|${tokenInfo.contextBefore.slice(-30)}`;
    if (sessionApiCache.has(cacheKey)) {
      return sessionApiCache.get(cacheKey);
    }
    try {
      const res = await fetch("/api/ime/predict", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          token: tokenInfo.token || "",
          context_before: tokenInfo.contextBefore.slice(-80),
          script,
          limit: 5,
        }),
      });
      if (!res.ok) return null;
      const data = await res.json();
      if (data && data.success && Array.isArray(data.suggestions)) {
        if (sessionApiCache.size > 300) sessionApiCache.clear();
        sessionApiCache.set(cacheKey, data);
        return data;
      }
    } catch (e) {}
    return null;
  }

  function applyDirectionAndTypography(dockKey) {
    const state = dockStates[dockKey];
    const dockEl = document.getElementById(state.dockId);
    if (!dockEl) return;

    const isUr = state.script === "ur";
    dockEl.setAttribute("dir", isUr ? "rtl" : "ltr");
    dockEl.dataset.imeScript = state.script;

    const predBar = dockEl.querySelector("[data-ime-pred-bar]");
    if (predBar) {
      predBar.setAttribute("dir", isUr ? "rtl" : "ltr");
    }

    const keysWrap = dockEl.querySelector("[data-ime-keys-wrap]");
    if (keysWrap) {
      keysWrap.setAttribute("dir", isUr ? "rtl" : "ltr");
    }

    // Apply matching direction/font cleanly on active textarea when inside stage or main
    if (activeTextarea && (dockKey === "stage" || activeTextarea.id === "convertedHindiText" || activeTextarea.id === "convertedUrduText" || activeTextarea.id === "rawInput")) {
      const curText = String(activeTextarea.value || "");
      const keepHinglish = activeTextarea.id === "rawInput" && state.script === "hinglish_skip";
      if (!keepHinglish && (state.script === "ur" || (!curText.trim() && state.script === "hi"))) {
        activeTextarea.setAttribute("dir", isUr ? "rtl" : "ltr");
        activeTextarea.setAttribute("lang", isUr ? "ur" : "hi");
        activeTextarea.classList.toggle("poetry-editor-urdu", isUr);
        if (isUr) {
          activeTextarea.style.fontFamily = '"Noto Nastaliq Urdu", "Noto Naskh Arabic", "Tiro Devanagari Hindi", Georgia, serif';
          activeTextarea.style.lineHeight = "2.45";
        } else {
          activeTextarea.style.fontFamily = '"Tiro Devanagari Hindi", "Noto Serif Devanagari", Georgia, serif';
          activeTextarea.style.lineHeight = "";
        }
      }
    }
  }

  function renderPredictionStrip(dockKey) {
    const state = dockStates[dockKey];
    const dockEl = document.getElementById(state.dockId);
    if (!dockEl) return;
    const bar = dockEl.querySelector("[data-ime-pred-bar]");
    if (!bar) return;

    if (imeMode === "off" || state.script === "hinglish_skip") {
      bar.innerHTML = "";
      bar.classList.add("hidden");
      return;
    }

    const list = state.predictions || [];
    const tokenKey = `${state.script}:${state.tokenInfo?.caret || 0}:${state.tokenInfo?.token || ""}`;
    const dismissed = state.dismissedKey && state.dismissedKey === tokenKey;

    if (!list.length || dismissed) {
      const isUr = state.script === "ur";
      bar.classList.remove("hidden");
      bar.innerHTML = `
        <div class="ime-pred-empty">
          <span class="ime-pred-badge">${isUr ? "اُردو IME" : "हिंदी IME"}</span>
          <span class="ime-pred-hint">${
            isUr
              ? "ٹائپ کریں یا کی بورڈ سے منتخب کریں (مثلاً waqt, ghazal, دردِ ...)"
              : "Type Roman phonetic (e.g. ghazal, khamoshi, दर्द-ए-) or tap Devanagari keys"
          }</span>
        </div>
      `;
      return;
    }

    bar.classList.remove("hidden");
    const isUr = state.script === "ur";
    const itemsHtml = list.map((cand, idx) => {
      const isSel = idx === state.selectedIndex;
      const isMem = cand.tier === 1 || cand.source === "pronunciation_memory";
      const isIz = cand.source === "izafat_poetic";
      return `
        <button type="button"
          class="ime-pred-chip ${isSel ? "is-selected" : ""} ${isMem ? "is-memory" : ""} ${isIz ? "is-izafat" : ""} ${isUr ? "ime-font-ur" : "ime-font-hi"}"
          data-ime-cand-idx="${idx}"
          onmousedown="event.preventDefault()"
          onclick="HindustaniKeyboardIME.commitCandidate('${dockKey}', ${idx})"
          title="${escapeAttr(cand.hint || cand.roman || cand.word)}">
          <span class="ime-pred-num">${idx + 1}.</span>
          <span class="ime-pred-word">${escapeAttr(cand.display || cand.word)}</span>
          ${isMem ? '<span class="ime-pred-tier" title="Trained Pronunciation Memory (#1)">★</span>' : ""}
        </button>
      `;
    }).join("");

    const shortcutNote = state.tokenInfo?.isLatin
      ? `<span class="ime-shortcut-pill" title="Space / Enter commits #1 • 1-5 / Arrows pick • Esc dismisses">Space/↵ Commit • 1-5</span>`
      : `<span class="ime-shortcut-pill" title="Click or press 1-5 to insert">1-5 Pick • Esc</span>`;

    bar.innerHTML = `<div class="ime-pred-list">${itemsHtml}</div>${shortcutNote}`;
  }

  function renderVirtualKeyboard(dockKey) {
    const state = dockStates[dockKey];
    const dockEl = document.getElementById(state.dockId);
    if (!dockEl) return;

    const showFullKeys = imeMode === "on" && state.script !== "hinglish_skip";
    const keysWrap = dockEl.querySelector("[data-ime-keys-wrap]");
    const scriptLabelHiBtn = dockEl.querySelector("[data-ime-script-btn='hi']");
    const scriptLabelUrBtn = dockEl.querySelector("[data-ime-script-btn='ur']");
    if (scriptLabelHiBtn) {
      const act = state.script === "hi";
      scriptLabelHiBtn.classList.toggle("is-active", act);
      scriptLabelHiBtn.setAttribute("aria-pressed", act ? "true" : "false");
    }
    if (scriptLabelUrBtn) {
      const act = state.script === "ur";
      scriptLabelUrBtn.classList.toggle("is-active", act);
      scriptLabelUrBtn.setAttribute("aria-pressed", act ? "true" : "false");
    }

    if (!keysWrap) return;
    if (!showFullKeys) {
      keysWrap.classList.add("hidden");
      keysWrap.innerHTML = "";
      return;
    }

    keysWrap.classList.remove("hidden");

    if (state.script === "ur") {
      const aerabBtns = URDU_LAYOUT.aerab.map(k => {
        const cls = k.kind === "punct"
          ? "ime-key-punct"
          : (k.kind === "vowel" ? "ime-key-vowel" : "ime-key-aerab");
        return `
        <button type="button" class="ime-key ime-font-ur ${cls}" data-ime-type="${escapeAttr(k.kind || "aerab")}"
          onmousedown="event.preventDefault()"
          onclick="HindustaniKeyboardIME.insertChar('${dockKey}', '${escapeAttr(k.ch)}')"
          title="${escapeAttr(k.note)}">${escapeAttr(k.label)}</button>
      `;
      }).join("");

      const rowsHtml = URDU_LAYOUT.rows.map(row => `
        <div class="ime-key-row ime-key-row-ur ime-key-row-fill" dir="rtl">
          <span class="ime-row-tag ime-tag-core">${escapeAttr(row.tag)}</span>
          ${row.chars.map(ch => {
            const urType = URDU_VOWEL_SET.has(ch) ? "vowel" : (URDU_SPECIAL_SET.has(ch) ? "special" : "core");
            const typeCls = urType === "vowel" ? "ime-key-vowel" : (urType === "special" ? "ime-key-ur-special" : "ime-key-core");
            const hint = urType === "vowel" ? "مصوّت / ہمزہ (Vowel)" : (urType === "special" ? "مخصوص اُردو / نُقطہ حرف" : "حرفِ صحیح (Consonant)");
            return `
            <button type="button" class="ime-key ime-font-ur ${typeCls}" data-ime-type="${urType}"
              onmousedown="event.preventDefault()"
              onclick="HindustaniKeyboardIME.insertChar('${dockKey}', '${escapeAttr(ch)}')"
              title="${hint}">${escapeAttr(ch)}</button>`;
          }).join("")}
        </div>
      `).join("");

      keysWrap.innerHTML = `
        <div class="ime-section-bar" dir="rtl">
          <div class="flex items-center gap-1.5 flex-wrap">
            <button type="button" class="ime-aerab-toggle ${aerabExpanded ? "is-open" : ""}"
              onmousedown="event.preventDefault()"
              onclick="HindustaniKeyboardIME.toggleAerab('${dockKey}')">
              ${aerabExpanded ? "▾ اعراب و علامات (Aerab / Punct)" : "▸ اعراب و علامات (Aerab)"}
            </button>
            <div class="ime-type-legend" aria-label="Urdu character categories">
              <span class="ime-leg-item"><i class="ime-dot ime-dot-core"></i>حروف</span>
              <span class="ime-leg-item"><i class="ime-dot ime-dot-nuqta"></i>نُقطہ/مخصوص</span>
              <span class="ime-leg-item"><i class="ime-dot ime-dot-vowel"></i>مصوّت</span>
              <span class="ime-leg-item"><i class="ime-dot ime-dot-matra"></i>اعراب</span>
              <span class="ime-leg-item"><i class="ime-dot ime-dot-punct"></i>اوقاف</span>
            </div>
          </div>
          <span class="ime-layout-caption ime-font-ur">اُردو نستعلیق کی بورڈ</span>
        </div>
        ${aerabExpanded ? `<div class="ime-key-row ime-aerab-row ime-key-row-fill" dir="rtl"><span class="ime-row-tag ime-tag-matra">اعراب</span>${aerabBtns}</div>` : ""}
        ${rowsHtml}
        <div class="ime-key-row ime-control-row" dir="rtl">
          <button type="button" class="ime-key ime-key-ctrl" onmousedown="event.preventDefault()"
            onclick="HindustaniKeyboardIME.backspace('${dockKey}')" title="Backspace">⌫ مٹائیں</button>
          <button type="button" class="ime-key ime-key-space" onmousedown="event.preventDefault()"
            onclick="HindustaniKeyboardIME.space('${dockKey}')">سپیس • Space</button>
          <button type="button" class="ime-key ime-key-izafat ime-font-ur" onmousedown="event.preventDefault()"
            onclick="HindustaniKeyboardIME.insertChar('${dockKey}', 'ِ ')" title="Insert Urdu Izafat (ـِ )">ِ  اضافت</button>
          <button type="button" class="ime-key ime-key-ctrl" onmousedown="event.preventDefault()"
            onclick="HindustaniKeyboardIME.enter('${dockKey}')">↵ سطر</button>
        </div>
      `;
      return;
    }

    // Hindi Devanagari Full Panel (All Types Color-Distinguished & Full-Width Fit)
    const nuqtaRow = HINDI_LAYOUT.nuqta.map(k => `
      <button type="button" class="ime-key ime-font-hi ime-key-nuqta" data-ime-type="nuqta"
        onmousedown="event.preventDefault()"
        onclick="HindustaniKeyboardIME.insertChar('${dockKey}', '${escapeAttr(k.ch)}')"
        title="${escapeAttr(k.note)}">${escapeAttr(k.ch)}</button>
    `).join("");

    const punctRow = HINDI_LAYOUT.punct.map(k => `
      <button type="button" class="ime-key ime-font-hi ime-key-punct" data-ime-type="punct"
        onmousedown="event.preventDefault()"
        onclick="HindustaniKeyboardIME.insertChar('${dockKey}', '${escapeAttr(k.ch)}')"
        title="${escapeAttr(k.note)}">${escapeAttr(k.ch)}</button>
    `).join("");

    const vowelRow = HINDI_LAYOUT.vowels.map(ch => `
      <button type="button" class="ime-key ime-key-vowel ime-font-hi" data-ime-type="vowel"
        onmousedown="event.preventDefault()"
        onclick="HindustaniKeyboardIME.insertChar('${dockKey}', '${escapeAttr(ch)}')"
        title="स्वर (Vowel)">${escapeAttr(ch)}</button>
    `).join("");

    const matraRow = HINDI_LAYOUT.matras.map(m => {
      const cls = m.kind === "sign" ? "ime-key-sign" : "ime-key-matra";
      return `
      <button type="button" class="ime-key ${cls} ime-font-hi" data-ime-type="${escapeAttr(m.kind || "matra")}"
        onmousedown="event.preventDefault()"
        onclick="HindustaniKeyboardIME.insertChar('${dockKey}', '${escapeAttr(m.ch)}')"
        title="${escapeAttr(m.note || "मात्रा")}">◌${escapeAttr(m.label)}</button>
    `;
    }).join("");

    const consonantRows = HINDI_LAYOUT.consonantGroups.map(grp => `
      <div class="ime-key-row ime-key-row-fill" dir="ltr">
        <span class="ime-row-tag ${grp.tag.includes("संयुक्त") ? "ime-tag-conjunct" : "ime-tag-core"}" title="${escapeAttr(grp.title)}">${escapeAttr(grp.tag)}</span>
        ${grp.chars.map(ch => {
          const isConj = HINDI_LAYOUT.conjuncts.has(ch);
          return `
          <button type="button" class="ime-key ime-font-hi ${isConj ? "ime-key-conjunct" : "ime-key-core"}" data-ime-type="${isConj ? "conjunct" : "consonant"}"
            onmousedown="event.preventDefault()"
            onclick="HindustaniKeyboardIME.insertChar('${dockKey}', '${escapeAttr(ch)}')"
            title="${isConj ? "संयुक्ताक्षर (Conjunct)" : "व्यंजन (Consonant)"}">${escapeAttr(ch)}</button>`;
        }).join("")}
      </div>
    `).join("");

    keysWrap.innerHTML = `
      <div class="ime-section-bar" dir="ltr">
        <div class="ime-type-legend" aria-label="Hindi character categories">
          <span class="ime-leg-item"><i class="ime-dot ime-dot-nuqta"></i>नक़्ता</span>
          <span class="ime-leg-item"><i class="ime-dot ime-dot-vowel"></i>स्वर</span>
          <span class="ime-leg-item"><i class="ime-dot ime-dot-matra"></i>मात्रा</span>
          <span class="ime-leg-item"><i class="ime-dot ime-dot-sign"></i>चिह्न/हलन्त</span>
          <span class="ime-leg-item"><i class="ime-dot ime-dot-core"></i>व्यंजन</span>
          <span class="ime-leg-item"><i class="ime-dot ime-dot-conjunct"></i>संयुक्त</span>
          <span class="ime-leg-item"><i class="ime-dot ime-dot-punct"></i>विराम</span>
        </div>
      </div>
      <div class="ime-key-row ime-nuqta-row ime-key-row-fill" dir="ltr">
        <span class="ime-row-tag ime-tag-nuqta" title="Nuqta Urdu-origin Poetry Sounds">नक़्ता ✨</span>
        ${nuqtaRow}
        <span class="ime-row-tag ime-tag-punct" title="Caesura &amp; Poetry Punctuation">विराम</span>
        ${punctRow}
      </div>
      <div class="ime-key-row ime-vowel-row ime-key-row-fill" dir="ltr">
        <span class="ime-row-tag ime-tag-vowel" title="स्वर (Vowels)">स्वर</span>
        ${vowelRow}
      </div>
      <div class="ime-key-row ime-matra-row ime-key-row-fill" dir="ltr">
        <span class="ime-row-tag ime-tag-matra" title="मात्राएँ एवं चिह्न">मात्रा</span>
        ${matraRow}
      </div>
      ${consonantRows}
      <div class="ime-key-row ime-control-row" dir="ltr">
        <button type="button" class="ime-key ime-key-ctrl" onmousedown="event.preventDefault()"
          onclick="HindustaniKeyboardIME.backspace('${dockKey}')" title="Backspace">⌫ Backspace</button>
        <button type="button" class="ime-key ime-key-space" onmousedown="event.preventDefault()"
          onclick="HindustaniKeyboardIME.space('${dockKey}')">Space • स्पेस</button>
        <button type="button" class="ime-key ime-key-izafat ime-font-hi" onmousedown="event.preventDefault()"
          onclick="HindustaniKeyboardIME.insertChar('${dockKey}', '-ए-')" title="Insert Poetry Izafat (-ए-)">-ए- इज़ाफ़त</button>
        <button type="button" class="ime-key ime-key-ctrl" onmousedown="event.preventDefault()"
          onclick="HindustaniKeyboardIME.enter('${dockKey}')">↵ Enter</button>
      </div>
    `;
  }

  function renderDockVisibility(dockKey) {
    const state = dockStates[dockKey];
    const dockEl = document.getElementById(state.dockId);
    if (!dockEl) return;

    const shouldShow = Boolean(
      state.open &&
      imeMode !== "off" &&
      state.script !== "hinglish_skip"
    );
    dockEl.classList.toggle("hidden", !shouldShow);
    if (!shouldShow) return;

    applyDirectionAndTypography(dockKey);
    applyDockSize(dockKey);
    renderPredictionStrip(dockKey);
    renderVirtualKeyboard(dockKey);
    if (state.floatingPos) {
      applyFloatingPosition(dockKey);
    } else {
      const resetBtn = dockEl.querySelector(`[data-ime-reset-pos="${dockKey}"]`);
      if (resetBtn) resetBtn.classList.add("hidden");
    }
  }

  function updatePredictionsForEditor(dockKey, textarea) {
    const state = dockStates[dockKey];
    if (!state || !textarea) return;

    const script = resolveEditorScript(textarea, dockKey);
    state.script = script;

    if (imeMode === "off" || script === "hinglish_skip") {
      state.predictions = [];
      state.tokenInfo = null;
      renderDockVisibility(dockKey);
      return;
    }

    const tokenInfo = extractTokenContext(textarea, script);
    state.tokenInfo = tokenInfo;
    state.selectedIndex = 0;
    state.navigatedNative = false;

    const localRes = predictLocalInstant(tokenInfo, script);
    state.predictions = localRes.suggestions || [];
    renderDockVisibility(dockKey);

    // Fetch backend Tier 3 fallback / enrichment when Latin token >= 2 chars or local suggestions < 5
    const tok = tokenInfo.token || "";
    const shouldQueryBackend = (
      (tokenInfo.isLatin && tok.length >= 2) ||
      (tok.length >= 2 && state.predictions.length < 3) ||
      (localRes.isIzafat && state.predictions.length === 0)
    );
    if (!shouldQueryBackend) return;

    const seq = ++state.fetchSeq;
    fetchBackendPredictions(dockKey, tokenInfo, script, seq).then(apiRes => {
      if (!apiRes || seq !== state.fetchSeq || activeTextarea !== textarea) return;
      // Merge local Tier1/2 results cleanly with backend Tier3 fallback up to 5 unique items
      const merged = [];
      const seen = new Set();
      function addItem(it) {
        const w = toNFC(it.word);
        const k = script === "ur" ? stripUrAerab(w) : w;
        if (!w || seen.has(k)) return;
        seen.add(k);
        merged.push({ ...it, word: w, display: toNFC(it.display || w) });
      }
      // Prefer backend ranking when Tier 1 Memory or Tier 3 fallback exists, else merge
      for (const s of apiRes.suggestions || []) addItem(s);
      for (const l of state.predictions || []) addItem(l);
      state.predictions = merged.slice(0, 5);
      renderPredictionStrip(dockKey);
    });
  }

  // Caret-exact mutation helper preserving focus & NFC Unicode normalization
  function mutateTextareaAtSelection(textarea, replaceStart, replaceEnd, insertText) {
    if (!textarea) return;
    const val = String(textarea.value || "");
    const before = val.slice(0, replaceStart);
    const after = val.slice(replaceEnd);
    const updatedBefore = toNFC(before + insertText);
    const nextValue = updatedBefore + after;
    const newCaret = updatedBefore.length;

    textarea.value = nextValue;
    textarea.focus({ preventScroll: true });
    try {
      textarea.setSelectionRange(newCaret, newCaret);
    } catch (e) {}

    // Fire native input event so studio counters, line focus chips & thumbnail preview sync
    textarea.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function insertChar(dockKey, ch) {
    const state = dockStates[dockKey];
    const el = getTargetTextareaForDock(dockKey);
    if (!el) return;

    const start = typeof el.selectionStart === "number" ? el.selectionStart : el.value.length;
    const end = typeof el.selectionEnd === "number" ? el.selectionEnd : start;
    state.dismissedKey = "";
    mutateTextareaAtSelection(el, start, end, toNFC(ch));
    updatePredictionsForEditor(dockKey, el);
  }

  function backspace(dockKey) {
    const state = dockStates[dockKey];
    const el = getTargetTextareaForDock(dockKey);
    if (!el) return;

    const start = typeof el.selectionStart === "number" ? el.selectionStart : el.value.length;
    const end = typeof el.selectionEnd === "number" ? el.selectionEnd : start;
    state.dismissedKey = "";
    if (start !== end) {
      mutateTextareaAtSelection(el, start, end, "");
    } else if (start > 0) {
      const before = el.value.slice(0, start);
      const codeUnits = /[\uDC00-\uDFFF]$/.test(before) ? 2 : 1;
      mutateTextareaAtSelection(el, start - codeUnits, start, "");
    } else {
      el.focus({ preventScroll: true });
    }
    updatePredictionsForEditor(dockKey, el);
  }

  function space(dockKey) {
    const el = getTargetTextareaForDock(dockKey);
    if (!el) return;
    const state = dockStates[dockKey];
    if (!state.passiveHinglishSource && state.tokenInfo?.isLatin && state.predictions.length > 0 && !isDismissed(state)) {
      commitCandidate(dockKey, state.selectedIndex, { appendSpace: true });
      return;
    }
    insertChar(dockKey, " ");
  }

  function enter(dockKey) {
    const el = getTargetTextareaForDock(dockKey);
    if (!el) return;
    const state = dockStates[dockKey];
    if (!state.passiveHinglishSource && state.tokenInfo?.isLatin && state.predictions.length > 0 && !isDismissed(state)) {
      commitCandidate(dockKey, state.selectedIndex, { appendSpace: false });
      return;
    }
    insertChar(dockKey, "\n");
  }

  function isDismissed(state) {
    const tokenKey = `${state.script}:${state.tokenInfo?.caret || 0}:${state.tokenInfo?.token || ""}`;
    return Boolean(state.dismissedKey && state.dismissedKey === tokenKey);
  }

  function commitCandidate(dockKey, idx, opts) {
    const state = dockStates[dockKey];
    const el = getTargetTextareaForDock(dockKey);
    const list = state.predictions || [];
    if (!el || !list.length) return;

    const safeIdx = Math.max(0, Math.min(list.length - 1, Number(idx) || 0));
    const cand = list[safeIdx];
    const chosenWord = toNFC(cand.word || "");
    if (!chosenWord) return;

    const tokenInfo = extractTokenContext(el, state.script);
    const suffix = opts && opts.appendSpace ? " " : "";
    const start = tokenInfo.tokenStart;
    const end = typeof el.selectionEnd === "number" ? Math.max(el.selectionEnd, tokenInfo.caret) : tokenInfo.caret;

    state.dismissedKey = "";
    state.navigatedNative = false;
    mutateTextareaAtSelection(el, start, end, chosenWord + suffix);
    updatePredictionsForEditor(dockKey, el);
  }

  function getTargetTextareaForDock(dockKey) {
    if (dockKey === "stage") {
      const box = document.getElementById("modalLyricsBox");
      if (box) activeTextarea = box;
      return box;
    }
    if (activeTextarea && ["rawInput", "convertedHindiText", "convertedUrduText"].includes(activeTextarea.id)) {
      return activeTextarea;
    }
    return document.getElementById("rawInput");
  }

  function syncModeSwitchUI() {
    document.querySelectorAll("[data-ime-mode]").forEach(btn => {
      const m = btn.getAttribute("data-ime-mode");
      const active = m === imeMode;
      btn.setAttribute("aria-pressed", active ? "true" : "false");
      btn.classList.toggle("is-active", active);
    });
    document.querySelectorAll("[data-ime-mode-status]").forEach(el => {
      const labelMap = {
        on: "On",
        predictions_only: "Predictions Only",
        off: "Off",
      };
      el.textContent = labelMap[imeMode] || "On";
    });
  }

  function setMode(nextMode) {
    if (!VALID_MODES.has(nextMode)) return;
    imeMode = nextMode;
    try {
      localStorage.setItem(MODE_STORAGE_KEY, imeMode);
    } catch (e) {}
    syncModeSwitchUI();

    const targetDock = activeDock || _getDefaultDockForPage();
    if (targetDock && dockStates[targetDock]) {
      const state = dockStates[targetDock];
      const el = getTargetTextareaForDock(targetDock);
      if (imeMode === "off") {
        state.open = false;
        renderDockVisibility(targetDock);
      } else if (el) {
        activeDock = targetDock;
        activeTextarea = el;
        // If user explicitly turned Keyboard On / Predictions Only while Hinglish Display skipped IME, switch into native script cleanly
        if (resolveEditorScript(el, targetDock) === "hinglish_skip") {
          state.manualScriptOverride = _getPreferredMainAudioScript();
        }
        state.open = true;
        updatePredictionsForEditor(targetDock, el);
        el.focus({ preventScroll: true });
      }
    } else if (activeTextarea && document.body.contains(activeTextarea)) {
      activeTextarea.focus({ preventScroll: true });
    }
  }

  function setDockScript(dockKey, scriptKey) {
    if (!dockStates[dockKey]) return;
    const norm = scriptKey === "ur" ? "ur" : "hi";
    dockStates[dockKey].manualScriptOverride = norm;
    dockStates[dockKey].script = norm;
    dockStates[dockKey].open = imeMode !== "off";
    const el = getTargetTextareaForDock(dockKey);
    if (el) {
      updatePredictionsForEditor(dockKey, el);
      el.focus({ preventScroll: true });
    } else {
      renderDockVisibility(dockKey);
    }
  }

  function clearManualOverride(dockKey) {
    if (dockStates[dockKey]) {
      dockStates[dockKey].manualScriptOverride = null;
    }
  }

  function toggleAerab(dockKey) {
    aerabExpanded = !aerabExpanded;
    renderVirtualKeyboard(dockKey);
    if (activeTextarea && document.body.contains(activeTextarea)) {
      activeTextarea.focus({ preventScroll: true });
    }
  }

  function onTextareaFocus(dockKey, textarea) {
    clearTimeout(blurCloseTimers[dockKey]);
    activeDock = dockKey;
    activeTextarea = textarea;
    ensureLexiconBundle(false);

    const state = dockStates[dockKey];
    const resolved = resolveEditorScript(textarea, dockKey);
    state.script = resolved;
    state.open = imeMode !== "off" && resolved !== "hinglish_skip";
    updatePredictionsForEditor(dockKey, textarea);
  }

  function onTextareaBlur(dockKey) {
    clearTimeout(blurCloseTimers[dockKey]);
    blurCloseTimers[dockKey] = setTimeout(() => {
      const state = dockStates[dockKey];
      const dockEl = document.getElementById(state.dockId);
      const ae = document.activeElement;
      if (dockEl && ae && dockEl.contains(ae)) return;
      if (dockKey === "main" && ae && ["rawInput", "convertedHindiText", "convertedUrduText"].includes(ae.id)) return;
      if (dockKey === "stage" && ae && ae.id === "modalLyricsBox") return;
      state.open = false;
      renderDockVisibility(dockKey);
    }, 150);
  }

  function onTextareaKeyDown(dockKey, textarea, e) {
    const state = dockStates[dockKey];
    if (!state || imeMode === "off" || state.script === "hinglish_skip") return;

    const list = state.predictions || [];
    const activeTokenInfo = extractTokenContext(textarea, state.script);
    state.tokenInfo = activeTokenInfo;

    const dismissed = isDismissed(state);

    if (e.key === "Escape") {
      if (list.length > 0 && !dismissed) {
        e.preventDefault();
        e.stopPropagation();
        state.dismissedKey = `${state.script}:${activeTokenInfo.caret}:${activeTokenInfo.token}`;
        renderPredictionStrip(dockKey);
      }
      return;
    }

    if (!list.length || dismissed) return;

    // 1..5 picks candidate immediately when active token has suggestions
    if (/^[1-5]$/.test(e.key) && !e.ctrlKey && !e.altKey && !e.metaKey && !state.passiveHinglishSource && (activeTokenInfo.token || state.predictions.length)) {
      const idx = Number(e.key) - 1;
      if (idx < list.length && (activeTokenInfo.isLatin || activeTokenInfo.token.length >= 1)) {
        e.preventDefault();
        commitCandidate(dockKey, idx, { appendSpace: false });
        return;
      }
    }

    // Left / Right Arrow navigation across predictions during phonetic typing
    if ((e.key === "ArrowRight" || e.key === "ArrowLeft") && !state.passiveHinglishSource && activeTokenInfo.isLatin && list.length > 1) {
      e.preventDefault();
      const delta = (e.key === "ArrowRight") ? (state.script === "ur" ? -1 : 1) : (state.script === "ur" ? 1 : -1);
      state.selectedIndex = (state.selectedIndex + delta + list.length) % list.length;
      renderPredictionStrip(dockKey);
      return;
    }

    // Space / Enter auto-commit for Google Input Tools style phonetic typing (bypassed in passive Roman Hinglish split)
    if ((e.key === " " || e.key === "Enter") && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
      if (activeTokenInfo.isLatin && !state.passiveHinglishSource) {
        e.preventDefault();
        e.stopPropagation();
        commitCandidate(dockKey, state.selectedIndex, { appendSpace: e.key === " " });
        return;
      }
      if (e.key === "Enter" && state.navigatedNative) {
        e.preventDefault();
        e.stopPropagation();
        commitCandidate(dockKey, state.selectedIndex, { appendSpace: false });
      }
    }
  }

  function bindEditor(dockKey, textarea) {
    if (!textarea || textarea.dataset.imeBound === "true") return;
    textarea.dataset.imeBound = "true";

    textarea.addEventListener("focus", () => onTextareaFocus(dockKey, textarea));
    textarea.addEventListener("blur", () => onTextareaBlur(dockKey));
    textarea.addEventListener("keydown", (e) => onTextareaKeyDown(dockKey, textarea, e));
    textarea.addEventListener("input", () => {
      if (document.activeElement === textarea || dockStates[dockKey].open) {
        dockStates[dockKey].dismissedKey = "";
        updatePredictionsForEditor(dockKey, textarea);
      }
    });
    textarea.addEventListener("click", () => {
      if (document.activeElement === textarea) {
        updatePredictionsForEditor(dockKey, textarea);
      }
    });
    textarea.addEventListener("keyup", (e) => {
      if (document.activeElement === textarea && !["ArrowLeft", "ArrowRight", "Escape", "1", "2", "3", "4", "5"].includes(e.key)) {
        updatePredictionsForEditor(dockKey, textarea);
      }
    });
  }

  function refreshActiveDock(opts) {
    const dk = activeDock || _getDefaultDockForPage();
    const el = activeTextarea || getTargetTextareaForDock(dk);
    if (!dk || !el) return;
    if (document.activeElement === el || dockStates[dk]?.open || (opts && opts.reopen && imeMode !== "off")) {
      activeDock = dk;
      activeTextarea = el;
      if (opts && opts.reopen && imeMode !== "off") {
        dockStates[dk].open = true;
      }
      updatePredictionsForEditor(dk, el);
    }
  }

  function init() {
    syncModeSwitchUI();
    ensureLexiconBundle(false);

    ["stage", "main"].forEach(dockKey => {
      dockStates[dockKey].floatingPos = loadSavedPosition(dockKey);
      dockStates[dockKey].customSize = loadSavedSize(dockKey);
      const dockEl = document.getElementById(dockStates[dockKey].dockId);
      if (dockEl && !dockEl.dataset.imeFocusGuardBound) {
        dockEl.dataset.imeFocusGuardBound = "true";
        dockEl.addEventListener("mousedown", (ev) => {
          const tgt = ev.target;
          if (!tgt || typeof tgt.closest !== "function" || !tgt.closest("input, select, textarea")) {
            if (typeof ev.preventDefault === "function") ev.preventDefault();
          }
        });
      }
      bindDragHandle(dockKey);
      bindResizeHandles(dockKey);
      applyDockSize(dockKey);
    });

    if (typeof window.addEventListener === "function") {
      window.addEventListener("resize", () => {
        ["stage", "main"].forEach(dockKey => {
          if (dockStates[dockKey].open) {
            applyDockSize(dockKey);
            if (dockStates[dockKey].floatingPos) {
              applyFloatingPosition(dockKey);
            }
          }
        });
      });
    }

    const stageBox = document.getElementById("modalLyricsBox");
    if (stageBox) bindEditor("stage", stageBox);

    ["rawInput", "convertedHindiText", "convertedUrduText"].forEach(id => {
      const el = document.getElementById(id);
      if (el) bindEditor("main", el);
    });
  }

  document.addEventListener("DOMContentLoaded", init);

  window.HindustaniKeyboardIME = {
    init,
    setMode,
    getMode: () => imeMode,
    setDockScript,
    clearManualOverride,
    toggleAerab,
    insertChar,
    backspace,
    space,
    enter,
    commitCandidate,
    refreshActiveDock,
    setPosition,
    resetPosition,
    setSize,
    stepSize,
    resetSize,
    invalidateBundle: () => {
      sessionApiCache.clear();
      return ensureLexiconBundle(true);
    },
    getState: (dockKey) => dockStates[dockKey || activeDock || "stage"],
  };
})();
