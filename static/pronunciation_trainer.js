/* ==========================================================================
   Mehfil Voice Studio — Hindi Pronunciation Correction & "Teach Voice Agent"
   Pre-synthesis pronunciation engine (display-preserving), Listen & Teach UI,
   1-Click Smart Phonetic Fix Chips, Speak-to-Teach (hi-IN), & Pronunciation Bank
   ========================================================================== */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  // Unicode-safe word boundary helpers (mirrors backend/pronunciation_engine.py)
  const WORD_CHAR_CLASS =
    "\\u0900-\\u0963\\u0966-\\u097F\\u0610-\\u061A\\u0620-\\u065F\\u066E-\\u06D3\\u06D5-\\u06FF\\u0750-\\u077F\\u08A0-\\u08FF\\u200C\\u200DA-Za-z0-9";

  // Priority 3 built-in curated Hindi/Urdu poetic rules (nuqta + smooth izafat)
  const CURATED_RULES = [
    { match: "दर्द-ए-दिल", spokenHindi: "दर्दे दिल", category: "izafat" },
    { match: "शब-ए-ग़म", spokenHindi: "शबे ग़म", category: "izafat" },
    { match: "शब-ए-गम", spokenHindi: "शबे ग़म", category: "izafat" },
    { match: "दिल-ए-नादाँ", spokenHindi: "दिले नादाँ", category: "izafat" },
    { match: "दिल-ए-नादान", spokenHindi: "दिले नादाँ", category: "izafat" },
    { match: "हाल-ए-दिल", spokenHindi: "हाले दिल", category: "izafat" },
    { match: "ग़म-ए-दुनिया", spokenHindi: "ग़मे दुनिया", category: "izafat" },
    { match: "गम-ए-दुनिया", spokenHindi: "ग़मे दुनिया", category: "izafat" },
    { match: "सफ़र-ए-ज़िंदगी", spokenHindi: "सफ़रे ज़िंदगी", category: "izafat" },
    { match: "सफर-ए-जिंदगी", spokenHindi: "सफ़रे ज़िंदगी", category: "izafat" },
    { match: "इश्क़-ए-हक़ीक़ी", spokenHindi: "इश्क़े हक़ीक़ी", category: "izafat" },
    { match: "इश्क-ए-हकीकी", spokenHindi: "इश्क़े हक़ीक़ी", category: "izafat" },
    { match: "याद-ए-माज़ी", spokenHindi: "यादे माज़ी", category: "izafat" },
    { match: "याद-ए-माजी", spokenHindi: "यादे माज़ी", category: "izafat" },
    { match: "तह-ए-दिल", spokenHindi: "तहे दिल", category: "izafat" },
    { match: "सुकून-ए-क़ल्ब", spokenHindi: "सुकूने क़ल्ब", category: "izafat" },
    { match: "सुकून-ए-कल्ब", spokenHindi: "सुकूने क़ल्ब", category: "izafat" },
    { match: "वक्त", spokenHindi: "वक़्त", category: "nuqta" },
    { match: "खामोशी", spokenHindi: "ख़ामोशी", category: "nuqta" },
    { match: "इंतजार", spokenHindi: "इंतज़ार", category: "nuqta" },
    { match: "जिंदगी", spokenHindi: "ज़िंदगी", category: "nuqta" },
    { match: "गम", spokenHindi: "ग़म", category: "nuqta" },
    { match: "जिक्र", spokenHindi: "ज़िक्र", category: "nuqta" },
    { match: "ख्वाब", spokenHindi: "ख़्वाब", category: "nuqta" },
    { match: "नज्म", spokenHindi: "नज़्म", category: "nuqta" },
    { match: "गजल", spokenHindi: "ग़ज़ल", category: "nuqta" },
    { match: "इश्क", spokenHindi: "इश्क़", category: "nuqta" },
    { match: "लफ्ज", spokenHindi: "लफ़्ज़", category: "nuqta" },
    { match: "महफिल", spokenHindi: "महफ़िल", category: "nuqta" },
    { match: "करीब", spokenHindi: "क़रीब", category: "nuqta" },
    { match: "खुदा", spokenHindi: "ख़ुदा", category: "nuqta" },
    { match: "गुजारिश", spokenHindi: "गुज़ारिश", category: "nuqta" },
    { match: "फकत", spokenHindi: "फ़क़त", category: "nuqta" },
    { match: "आशिक", spokenHindi: "आशिक़", category: "nuqta" },
    { match: "शख्स", spokenHindi: "शख़्स", category: "nuqta" },
    { match: "जख्म", spokenHindi: "ज़ख़्म", category: "nuqta" },
    { match: "जरूरत", spokenHindi: "ज़रूरत", category: "nuqta" },
  ];

  // Explicit Schwa-Deletion & Compound examples for instant 1-click phonetic chips
  const SCHWA_EXAMPLE_HINTS = {
    "रचना": "रच्ना",
    "कमरा": "कम्रा",
    "अपना": "अप्ना",
    "सपना": "सप्ना",
    "देवनागरी": "देव्नाग्री",
    "धड़कन": "धड़्कन",
    "धड़कनें": "धड़्कनें",
    "समझा": "सम्झा",
    "उलझन": "उल्झन",
    "चमकीला": "चम्कीला",
    "लपटें": "लप्टें",
    "मजबूत": "मज़्बूत",
    "समझौता": "सम्झौता",
    "तड़पना": "तड़प्ना",
    "भटकना": "भटक्ना",
    "निकलना": "निकल्ना",
    "बदलना": "बदल्ना",
    "समझना": "समझ्ना",
    "पिघलना": "पिघल्ना",
    "बिखरना": "बिखर्ना",
    "संभलना": "संभल्ना",
    "मचलना": "मचल्ना",
  };

  const AUDITION_MODE_KEY = "mehfil_audition_mode_v1";
  let teachActiveWord = "";
  let teachActiveCtx = null;
  let teachScope = "all"; // "all" | "voice"
  let auditionMode = "line"; // "word" | "line" (In Line default for poetic flow comparison)
  let auditionAudio = null;
  let activeAuditionReqSeq = 0;
  let activeAuditionAbort = null;
  let activeAuditionChipEl = null;
  let activeSpeechRec = null;
  let isListeningMic = false;
  let confirmHideTimer = null;

  function nfc(s) {
    return String(s || "").normalize("NFC").trim();
  }

  function escapeRegex(s) {
    return String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function escapeXml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&apos;");
  }

  function isDevanagari(s) {
    return /[\u0900-\u097F]/.test(String(s || ""));
  }

  function isUrduScript(s) {
    return /[\u0600-\u06FF]/.test(String(s || ""));
  }

  function isLatinOnly(s) {
    return /[A-Za-z]/.test(String(s || "")) && !isDevanagari(s) && !isUrduScript(s);
  }

  function isUrduVoice(voiceId) {
    const v = String(voiceId || "").trim().toLowerCase();
    return v.startsWith("ur-") || v.includes("urdu");
  }

  // 1-sample silent WAV used to unlock mobile/Safari HTMLAudio synchronously inside the tap gesture
  const SILENT_UNLOCK_WAV = "data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA";

  function getSelectedVoiceId() {
    if (typeof window.getSelectedVoiceState === "function") {
      const st = window.getSelectedVoiceState();
      if (st && st.id) return String(st.id).trim();
    }
    const sel = $("voiceQuickSelect") || $("voiceSelect");
    return (sel && sel.value) ? String(sel.value).trim() : "hi-IN-MadhurNeural";
  }

  function getSelectedVoiceLabel() {
    if (typeof window.getSelectedVoiceState === "function") {
      const st = window.getSelectedVoiceState();
      if (st && st.name) return String(st.name).trim();
    }
    const sel = $("voiceQuickSelect") || $("voiceSelect");
    if (sel && sel.selectedIndex >= 0 && sel.options && sel.options[sel.selectedIndex]) {
      const txt = String(sel.options[sel.selectedIndex].textContent || "").trim();
      if (txt) return txt.split("—")[0].split("(")[0].trim();
    }
    return getSelectedVoiceId();
  }

  function getSelectedEmotion() {
    if (typeof window.getSelectedVoiceState === "function") {
      const st = window.getSelectedVoiceState();
      if (st && st.emotion) return String(st.emotion).trim();
    }
    const sel = $("emotionSelect");
    return (sel && sel.value) ? String(sel.value).trim() : "neutral";
  }

  function getSelectedSpeedPitch() {
    if (typeof window.getSelectedVoiceState === "function") {
      const st = window.getSelectedVoiceState();
      if (st) return { speed: Number(st.speed) || 1.0, pitch: Number(st.pitch) || 0 };
    }
    const spd = $("speedSlider");
    const pit = $("pitchSlider");
    return {
      speed: spd ? parseFloat(spd.value) || 1.0 : 1.0,
      pitch: pit ? parseInt(pit.value, 10) || 0 : 0,
    };
  }

  function ensureUnlockedAuditionAudio() {
    if (!auditionAudio) {
      auditionAudio = new Audio();
      auditionAudio.preload = "auto";
      auditionAudio.playsInline = true;
      if (typeof auditionAudio.setAttribute === "function") {
        auditionAudio.setAttribute("playsinline", "");
      }
    }
    // Synchronously unlock audio element inside the user's tap/click gesture before async fetch
    try {
      auditionAudio.pause();
      if (!auditionAudio._mehfilUnlocked) {
        auditionAudio.src = SILENT_UNLOCK_WAV;
        const p = auditionAudio.play();
        if (p && typeof p.then === "function") {
          p.then(() => {
            auditionAudio._mehfilUnlocked = true;
            try { auditionAudio.pause(); } catch {}
          }).catch(() => {});
        } else {
          auditionAudio._mehfilUnlocked = true;
        }
      }
    } catch {}
    return auditionAudio;
  }

  function getActivePronunciationLexicon() {
    if (!window.MehfilCrossSync || typeof window.MehfilCrossSync.getTaughtPronunciations !== "function") {
      return [];
    }
    return window.MehfilCrossSync.getTaughtPronunciations().map((e) => ({
      id: e.id || "",
      hinglish: e.hinglish || "",
      hindi: e.hindi || "",
      writtenHindi: e.writtenHindi || "",
      urdu: e.urdu || "",
      spokenHindi: e.spokenHindi || e.hindi || "",
      perVoiceOverrides: e.perVoiceOverrides || {},
      pronunciationTaught: Boolean(e.pronunciationTaught),
      aliases: Array.isArray(e.aliases) ? e.aliases : [],
      updatedAt: e.updatedAt || Date.now(),
    }));
  }

  // =========================================================================
  // 1. Pre-Synthesis Pronunciation Engine (Display-Preserving, Longest-First)
  // =========================================================================
  function applyPronunciationRules(displayText, voiceId = "", lexiconEntries = null, options = {}) {
    const original = String(displayText || "");
    if (!original.trim()) {
      return {
        displayText: original,
        spokenText: original,
        plainText: original,
        ssmlText: escapeXml(original),
        appliedRules: [],
      };
    }

    const provider = options.provider || "plain"; // "plain" | "ssml"
    const includeCurated = options.includeCuratedDefaults !== false;
    const vid = String(voiceId || "").trim();
    const urduVoice = isUrduVoice(vid);
    const entries = Array.isArray(lexiconEntries) ? lexiconEntries : getActivePronunciationLexicon();

    const bestByKey = new Map();
    const register = (key, spoken, source, priority) => {
      const k = nfc(key);
      const sp = nfc(spoken);
      if (!k || !sp) return;
      const lookup = isLatinOnly(k) ? k.toLowerCase() : k;
      const prev = bestByKey.get(lookup);
      if (!prev || priority < prev.priority) {
        bestByKey.set(lookup, { key: k, spoken: sp, source, priority });
      }
    };

    const extractKeys = (e) => {
      const out = [];
      ["hindi", "writtenHindi", "urdu", "hinglish", "word", "match"].forEach((f) => {
        const v = nfc(e[f]);
        if (v && !out.includes(v)) out.push(v);
      });
      if (Array.isArray(e.aliases)) {
        e.aliases.forEach((a) => {
          const v = nfc(a);
          if (v && !out.includes(v)) out.push(v);
        });
      }
      return out;
    };

    // Priority 1 (perVoiceOverrides[voiceId]) & Priority 2 (global spokenHindi)
    entries.forEach((e) => {
      if (!e || typeof e !== "object") return;
      const keys = extractKeys(e);
      if (!keys.length) return;
      const pv = (e.perVoiceOverrides && typeof e.perVoiceOverrides === "object") ? e.perVoiceOverrides : {};
      const voiceOverride = vid && pv[vid] ? nfc(pv[vid]) : "";
      const globalSpoken = nfc(e.spokenHindi || e.pronunciation || "");
      const isUserTaught = Boolean(
        voiceOverride ||
        e.pronunciationTaught ||
        e.learned ||
        (globalSpoken && globalSpoken !== nfc(e.hindi || ""))
      );
      if (voiceOverride) {
        keys.forEach((k) => register(k, voiceOverride, "per_voice_override", 1));
      } else if (globalSpoken && isUserTaught) {
        keys.forEach((k) => {
          if (urduVoice && isUrduScript(k) && isDevanagari(globalSpoken) && !e.pronunciationTaught) return;
          register(k, globalSpoken, "learned_global", 2);
        });
      }
    });

    // Priority 3: Built-in curated nuqta + smooth izafat rules
    if (includeCurated && !urduVoice) {
      CURATED_RULES.forEach((r) => register(r.match, r.spokenHindi, `curated_${r.category}`, 3));
    }

    const rules = Array.from(bestByKey.values()).sort((a, b) => (b.key.length - a.key.length) || (a.priority - b.priority));
    const normalized = original.normalize("NFC");
    if (!rules.length) {
      return {
        displayText: original,
        spokenText: normalized,
        plainText: normalized,
        ssmlText: escapeXml(normalized),
        appliedRules: [],
      };
    }

    const exactMap = new Map();
    const lowerMap = new Map();
    const parts = [];
    rules.forEach((r) => {
      if (isLatinOnly(r.key)) {
        lowerMap.set(r.key.toLowerCase(), r);
      } else {
        exactMap.set(r.key, r);
      }
      parts.push(escapeRegex(r.key));
    });

    // Single-pass longest-first match with explicit Unicode word-boundary validation
    const wordCharRe = new RegExp(`[${WORD_CHAR_CLASS}]`);
    const matchRe = new RegExp(`(?:${parts.join("|")})`, "gi");

    let plainOut = "";
    let ssmlOut = "";
    let lastIdx = 0;
    const appliedRules = [];
    const seenApplied = new Set();

    let m;
    while ((m = matchRe.exec(normalized)) !== null) {
      const start = m.index;
      const matched = m[0];
      const end = start + matched.length;
      const charBefore = start > 0 ? normalized[start - 1] : "";
      const charAfter = end < normalized.length ? normalized[end] : "";
      if ((charBefore && wordCharRe.test(charBefore)) || (charAfter && wordCharRe.test(charAfter))) {
        continue;
      }

      const hit = exactMap.get(matched) || lowerMap.get(matched.toLowerCase());
      plainOut += normalized.slice(lastIdx, start);
      ssmlOut += escapeXml(normalized.slice(lastIdx, start));

      if (hit && hit.spoken !== matched) {
        plainOut += hit.spoken;
        ssmlOut += `<sub alias="${escapeXml(hit.spoken)}">${escapeXml(matched)}</sub>`;
        const dk = `${matched}|${hit.spoken}|${hit.source}`;
        if (!seenApplied.has(dk)) {
          seenApplied.add(dk);
          appliedRules.push({ display: matched, spoken: hit.spoken, source: hit.source });
        }
      } else {
        plainOut += matched;
        ssmlOut += escapeXml(matched);
      }
      lastIdx = end;
    }

    plainOut += normalized.slice(lastIdx);
    ssmlOut += escapeXml(normalized.slice(lastIdx));

    return {
      displayText: original,
      spokenText: provider === "ssml" ? ssmlOut : plainOut,
      plainText: plainOut,
      ssmlText: ssmlOut,
      appliedRules,
    };
  }

  // =========================================================================
  // 2. Smart 1-Click Hindi Phonetic Fix Chips Generator
  // =========================================================================
  function generateSchwaDeletions(word) {
    const clean = nfc(word);
    const out = [];
    const seen = new Set([clean]);
    const push = (w) => {
      const s = nfc(w);
      if (s && !seen.has(s)) {
        seen.add(s);
        out.push(s);
      }
    };

    if (SCHWA_EXAMPLE_HINTS[clean]) push(SCHWA_EXAMPLE_HINTS[clean]);

    // Algorithmic Hindi medial schwa deletion:
    // Segment into consonant-clusters + optional vowel/matra/halant
    if (!isDevanagari(clean) || clean.includes("-")) return out;
    const CONS = "[\u0915-\u0939\u0958-\u095F]";
    const MATRA = "[\u093E-\u094C\u094E\u094F]";
    const DIAC = "[\u0901-\u0903]";
    const tokenRe = new RegExp(`(${CONS}\u093C?(?:\u094D${CONS}\u093C?)*)(${MATRA}?)(${DIAC}?)|([\u0904-\u0914]${DIAC}?)`, "g");
    const tokens = [];
    let tm;
    let covered = 0;
    while ((tm = tokenRe.exec(clean)) !== null) {
      if (tm.index !== covered) return out;
      covered = tm.index + tm[0].length;
      if (tm[4]) {
        tokens.push({ raw: tm[0], isCons: false, bare: false, hasMatra: true });
      } else {
        const cons = tm[1];
        const matra = tm[2] || "";
        const diac = tm[3] || "";
        const hasHalant = cons.includes("\u094D");
        tokens.push({
          raw: tm[0],
          cons,
          matra,
          diac,
          isCons: true,
          hasMatra: Boolean(matra || diac),
          bare: !matra && !diac && !hasHalant,
        });
      }
    }
    if (tokens.length >= 3) {
      // Classic pattern: C(v) + bare-C + C(matra) -> insert halant after middle bare-C (e.g. रचना -> रच्ना, कमरा -> कम्रा, अपना -> अप्ना)
      const candidatesIdx = [];
      for (let i = 1; i < tokens.length - 1; i++) {
        if (tokens[i].bare && tokens[i + 1].isCons && (tokens[i + 1].hasMatra || i === tokens.length - 2)) {
          candidatesIdx.push(i);
        }
      }
      if (candidatesIdx.length === 1) {
        const idx = candidatesIdx[0];
        push(tokens.map((t, k) => (k === idx ? `${t.cons}\u094D` : t.raw)).join(""));
      } else if (candidatesIdx.length >= 2) {
        // Insert halant on the primary medial position and also combined (e.g. देवनागरी -> देव्नाग्री)
        const lastMedial = candidatesIdx[candidatesIdx.length - 1];
        push(tokens.map((t, k) => (k === lastMedial ? `${t.cons}\u094D` : t.raw)).join(""));
        push(tokens.map((t, k) => (candidatesIdx.includes(k) ? `${t.cons}\u094D` : t.raw)).join(""));
      }
    }
    return out.slice(0, 2);
  }

  function generateSmartPhoneticChips(word) {
    const clean = nfc(word);
    if (!clean) return [];
    const chips = [];
    const seen = new Set([clean]);
    const add = (text, category, label) => {
      const s = nfc(text);
      if (!s || seen.has(s)) return;
      seen.add(s);
      chips.push({ text: s, category, label });
    };

    // 0. Check curated 50-word lexicon first for exact match
    if (window.MehfilCrossSync && typeof window.MehfilCrossSync.getCuratedLexicon === "function") {
      const low = clean.toLowerCase();
      const match = window.MehfilCrossSync.getCuratedLexicon().find(
        (e) => e.hindi === clean || e.hinglish === low || e.urdu === clean
      );
      if (match && match.spokenHindi && match.spokenHindi !== clean) {
        const catMap = { nuqta: ["nuqta", "Nuqta"], schwa: ["schwa", "Schwa"], izafat: ["izafat", "Izafat"], vowel_flow: ["vowel", "Vowel Flow"] };
        const [cat, lbl] = catMap[match.category] || ["phonetic", "Suggested"];
        add(match.spokenHindi, cat, lbl);
      }
    }

    // (a) Schwa-Deletion Fix (halant ्)
    generateSchwaDeletions(clean).forEach((sw) => add(sw, "schwa", "Schwa Fix"));

    // (b) Nuqta Restoration Fix (क़, ख़, ग़, ज़, फ़, ड़, ढ़)
    const curatedNuqta = CURATED_RULES.find((r) => r.category === "nuqta" && r.match === clean);
    if (curatedNuqta) add(curatedNuqta.spokenHindi, "nuqta", "Nuqta");
    if (isDevanagari(clean)) {
      const nfd = clean.normalize("NFD");
      const nuqtaPairs = [
        ["क", "क़"], ["ख", "ख़"], ["ग", "ग़"], ["ज", "ज़"], ["फ", "फ़"], ["ड", "ड़"], ["ढ", "ढ़"],
      ];
      for (const [plain, withNuqta] of nuqtaPairs) {
        if (clean.includes(plain) && !clean.includes(withNuqta)) {
          add(clean.replace(plain, withNuqta), "nuqta", "Nuqta");
        } else if (nfd.includes("\u093C") && clean.includes(withNuqta)) {
          add(clean.replace(withNuqta, plain), "nuqta", "Plain");
        }
        if (chips.filter((c) => c.category === "nuqta").length >= 2) break;
      }
    }

    // (c) Izafat & Compound Flow Fix (दर्द-ए-दिल -> दर्दे दिल, X-ए-Y -> Xे Y)
    const curatedIzafat = CURATED_RULES.find((r) => r.category === "izafat" && r.match === clean);
    if (curatedIzafat) add(curatedIzafat.spokenHindi, "izafat", "Izafat Flow");
    if (/-ए-/.test(clean)) {
      add(clean.replace(/-ए-/g, "े "), "izafat", "Izafat Flow");
    } else if (clean.includes("-")) {
      add(clean.replace(/-/g, " "), "izafat", "Smooth Join");
    }

    // (d) Vowel / Nasalization Tweak Chips (ि/ी, ु/ू, ं/ँ)
    if (isDevanagari(clean)) {
      const tweaks = [
        ["ि", "ी", "Long ई"],
        ["ी", "ि", "Short इ"],
        ["ु", "ू", "Long ऊ"],
        ["ू", "ु", "Short उ"],
        ["ं", "ँ", "Chandrabindu ँ"],
        ["ँ", "ं", "Anusvara ं"],
      ];
      for (const [from, to, lbl] of tweaks) {
        if (clean.includes(from)) {
          add(clean.replace(from, to), "vowel", lbl);
        }
        if (chips.filter((c) => c.category === "vowel").length >= 3) break;
      }
    }

    return chips.slice(0, 8);
  }

  // =========================================================================
  // 3. Single-Word & In-Line Audition ("Listen", Per-Chip 🔊, & "Test Word")
  // =========================================================================
  function clearAuditionHighlight() {
    if (activeAuditionChipEl) {
      activeAuditionChipEl.classList.remove("is-auditioning");
      activeAuditionChipEl = null;
    }
  }

  function cancelActiveAudition() {
    activeAuditionReqSeq++;
    if (activeAuditionAbort) {
      try { activeAuditionAbort.abort(); } catch {}
      activeAuditionAbort = null;
    }
    if (auditionAudio) {
      try {
        auditionAudio.onended = null;
        auditionAudio.onerror = null;
        auditionAudio.pause();
      } catch {}
    }
    clearAuditionHighlight();
  }

  function setAuditionMode(mode) {
    auditionMode = mode === "word" ? "word" : "line";
    const wordBtn = $("auditionModeWordBtn");
    const lineBtn = $("auditionModeLineBtn");
    if (wordBtn) wordBtn.setAttribute("aria-pressed", auditionMode === "word" ? "true" : "false");
    if (lineBtn) lineBtn.setAttribute("aria-pressed", auditionMode === "line" ? "true" : "false");
    try { localStorage.setItem(AUDITION_MODE_KEY, auditionMode); } catch {}
  }

  function resolveCandidateSpoken(candidate, voiceId) {
    const vid = voiceId || getSelectedVoiceId();
    const candText = nfc(typeof candidate === "string" ? candidate : candidate?.text);
    if (!candText) return "";
    // 1. Check user's taught lexicon (per-voice override -> global spokenHindi)
    if (window.MehfilCrossSync && typeof window.MehfilCrossSync.resolveSpokenForWord === "function") {
      const res = window.MehfilCrossSync.resolveSpokenForWord(candText, vid);
      if (res && (res.source === "per_voice_override" || res.source === "learned_global") && res.spoken) {
        return res.spoken;
      }
    }
    // 2. For Urdu voices on Urdu chip text, speak Urdu directly unless overridden
    if (isUrduVoice(vid) && isUrduScript(candText)) return candText;
    // 3. Otherwise use accurate phonetic spokenHindi attached to the candidate
    if (candidate && typeof candidate === "object" && candidate.spokenHindi) {
      return nfc(candidate.spokenHindi);
    }
    // 4. Fallback through pre-synthesis pronunciation rules
    const rulesRes = applyPronunciationRules(candText, vid, getActivePronunciationLexicon(), { provider: "plain" });
    return rulesRes.plainText || candText;
  }

  function buildInLineAuditionText(candidate, ctx, voiceId) {
    const vid = voiceId || getSelectedVoiceId();
    const candSpoken = resolveCandidateSpoken(candidate, vid);
    const candText = nfc(typeof candidate === "string" ? candidate : candidate?.text);
    if (!ctx || !ctx.lineText) return candSpoken || candText;

    // If editing Hinglish while synced Hindi pane has the matching line, substitute into Hindi line for cleanest Hindi voice flow
    if (ctx.lang === "hinglish" && !isUrduVoice(vid)) {
      const hiEl = $("convertedHindiText");
      const hiLines = hiEl && hiEl.value ? hiEl.value.split(/\r?\n/) : [];
      if (ctx.lineIdx >= 0 && ctx.lineIdx < hiLines.length) {
        const hiWords = hiLines[ctx.lineIdx].trim().split(/\s+/).filter(Boolean);
        if (ctx.wordIdx >= 0 && ctx.wordIdx < hiWords.length && candSpoken) {
          const punctTrail = hiWords[ctx.wordIdx].match(/[।॥,.?!،؛۔؟]+$/)?.[0] || "";
          hiWords[ctx.wordIdx] = candSpoken.endsWith(punctTrail) ? candSpoken : `${candSpoken}${punctTrail}`;
          const joined = hiWords.join(" ");
          return applyPronunciationRules(joined, vid, getActivePronunciationLexicon(), { provider: "plain" }).plainText || joined;
        }
      }
    }

    const relStart = Math.max(0, (ctx.start || 0) - (ctx.lineStart || 0));
    const relEnd = Math.max(relStart, (ctx.end || relStart) - (ctx.lineStart || 0));
    const replacementForVoice = (isUrduVoice(vid) && isUrduScript(candText)) ? candText : (candSpoken || candText);
    const substitutedLine = ctx.lineText.slice(0, relStart) + replacementForVoice + ctx.lineText.slice(relEnd);
    return applyPronunciationRules(substitutedLine, vid, getActivePronunciationLexicon(), { provider: "plain" }).plainText || substitutedLine;
  }

  async function auditionWord({ displayWord, spokenOverride = "", voiceId = "", buttonEl = null, chipEl = null, toastLabel = "" }) {
    const word = nfc(displayWord);
    const vid = voiceId || getSelectedVoiceId();
    const voiceLabel = getSelectedVoiceLabel();
    const emo = getSelectedEmotion();
    const { speed, pitch } = getSelectedSpeedPitch();
    if (!word && !spokenOverride) return null;

    // Immediately cancel any previous audition so rapid chip comparisons stay snappy
    cancelActiveAudition();
    const reqSeq = activeAuditionReqSeq;
    const abortCtrl = typeof AbortController === "function" ? new AbortController() : null;
    activeAuditionAbort = abortCtrl;

    if (chipEl) {
      activeAuditionChipEl = chipEl;
      chipEl.classList.add("is-auditioning");
    }

    // Unlock audio element synchronously inside user tap gesture before awaiting network fetch
    const player = ensureUnlockedAuditionAudio();

    let spokenToTest = nfc(spokenOverride);
    if (!spokenToTest) {
      spokenToTest = resolveCandidateSpoken(word, vid) || word;
    }

    if (buttonEl) {
      buttonEl.disabled = true;
      buttonEl.classList.add("is-loading");
    }

    try {
      const fetchOpts = {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          word: word || spokenToTest,
          pronunciation: spokenToTest,
          voice: vid,
          voice_id: vid,
          emotion: emo,
          speed,
          pitch,
          pronunciation_lexicon: getActivePronunciationLexicon(),
        }),
      };
      if (abortCtrl) fetchOpts.signal = abortCtrl.signal;

      const res = await fetch("/api/voice/preview-word", fetchOpts);
      if (reqSeq !== activeAuditionReqSeq) return null;
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Audio preview failed (HTTP ${res.status})`);
      }
      const data = await res.json();
      if (reqSeq !== activeAuditionReqSeq) return null;
      const src = data.audio_data_url || (data.audio_url ? `${data.audio_url}?t=${Date.now()}` : "");
      if (!src) throw new Error("No audio returned from voice preview");

      player.pause();
      player.currentTime = 0;
      player.src = src;
      player.onended = () => {
        if (reqSeq === activeAuditionReqSeq) clearAuditionHighlight();
      };
      player.onerror = () => {
        if (reqSeq === activeAuditionReqSeq) clearAuditionHighlight();
      };
      if (typeof player.load === "function") player.load();
      await player.play();

      const labelText = toastLabel || spokenToTest;
      const live = $("editorImeLiveStatus");
      if (live) live.textContent = `Playing ${labelText} in ${voiceLabel}`;
      if (typeof window.showFavToast === "function") {
        window.showFavToast(`🔊 ${voiceLabel}: ${labelText}`, true);
      }
      return data;
    } catch (err) {
      if (err && err.name === "AbortError") return null;
      if (reqSeq === activeAuditionReqSeq) clearAuditionHighlight();
      const msg = `Preview unavailable: ${err.message || err}`;
      setTeachStatus(msg, true);
      if (typeof window.showErrorToast === "function") {
        window.showErrorToast(msg);
      }
      return null;
    } finally {
      if (buttonEl) {
        buttonEl.disabled = false;
        buttonEl.classList.remove("is-loading");
      }
    }
  }

  function auditionCandidate({ candidate, ctx, chipEl = null, buttonEl = null }) {
    if (!candidate) return null;
    const vid = getSelectedVoiceId();
    const candText = nfc(typeof candidate === "string" ? candidate : candidate.text);
    if (!candText) return null;

    if (auditionMode === "line" && ctx && ctx.lineText) {
      const spokenLine = buildInLineAuditionText(candidate, ctx, vid);
      return auditionWord({
        displayWord: candText,
        spokenOverride: spokenLine,
        voiceId: vid,
        chipEl,
        buttonEl,
        toastLabel: `${candText} (In Line)`,
      });
    }

    const spokenSingle = resolveCandidateSpoken(candidate, vid);
    return auditionWord({
      displayWord: candText,
      spokenOverride: spokenSingle,
      voiceId: vid,
      chipEl,
      buttonEl,
      toastLabel: candText,
    });
  }

  // =========================================================================
  // 4. Inline "Teach Pronunciation" Drawer & Speak-to-Teach Mic (hi-IN)
  // =========================================================================
  function setTeachStatus(msg, isError = false) {
    const el = $("teachPronStatus");
    if (!el) return;
    clearTimeout(confirmHideTimer);
    if (!msg) {
      el.textContent = "";
      el.classList.add("hidden");
      return;
    }
    el.textContent = msg;
    el.classList.remove("hidden");
    el.classList.toggle("is-error", Boolean(isError));
    el.classList.toggle("is-success", !isError);
    const live = $("editorImeLiveStatus");
    if (live) live.textContent = msg;
  }

  function updateScopeUI() {
    const allBtn = $("teachScopeAllBtn");
    const voiceBtn = $("teachScopeVoiceBtn");
    const voiceName = getSelectedVoiceLabel();
    if (voiceBtn) voiceBtn.textContent = `Only ${voiceName}`;
    if (allBtn) allBtn.setAttribute("aria-pressed", teachScope === "all" ? "true" : "false");
    if (voiceBtn) voiceBtn.setAttribute("aria-pressed", teachScope === "voice" ? "true" : "false");
  }

  function renderSmartChips(word) {
    const wrap = $("teachPhoneticChips");
    if (!wrap) return;
    if (typeof wrap.replaceChildren === "function") wrap.replaceChildren();
    else wrap.innerHTML = "";

    const chips = generateSmartPhoneticChips(word);
    if (!chips.length) {
      const empty = document.createElement("span");
      empty.className = "text-[11px] font-mono text-[#785D46]";
      empty.textContent = "Type phonetic Devanagari or tap Virtual Keyboard / Speak to Teach.";
      wrap.appendChild(empty);
      return;
    }

    chips.forEach((chip) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "teach-fix-chip poetry-font";
      btn.title = `Use ${chip.text} (${chip.label})`;
      const wSpan = document.createElement("span");
      wSpan.textContent = chip.text;
      const tSpan = document.createElement("span");
      tSpan.className = "teach-fix-chip-tag";
      tSpan.textContent = chip.label;
      btn.appendChild(wSpan);
      btn.appendChild(tSpan);
      btn.addEventListener("click", () => {
        const inp = $("teachSpokenInput");
        if (inp) {
          inp.value = chip.text;
          inp.focus();
        }
        setTeachStatus(`Applied ${chip.label}: ${chip.text} — tap Test Word to hear it.`);
      });
      wrap.appendChild(btn);
    });
  }

  function openTeachDrawer(wordOverride = "", ctxOverride = null) {
    const drawer = $("teachPronunciationDrawer");
    if (!drawer) return;
    const ctx = ctxOverride || (window.MehfilCrossSync ? window.MehfilCrossSync.getActiveWordContext() : null);
    const word = nfc(wordOverride || (ctx && ctx.word) || "");
    if (!word) {
      setTeachStatus("Place your cursor on or select any word in the poem first.", true);
      return;
    }

    teachActiveWord = word;
    teachActiveCtx = ctx;

    const vid = getSelectedVoiceId();
    const resolved = window.MehfilCrossSync && typeof window.MehfilCrossSync.resolveSpokenForWord === "function"
      ? window.MehfilCrossSync.resolveSpokenForWord(word, vid)
      : { spoken: word, source: "display", entry: null };

    // Default to voice-specific scope if this voice already has an explicit per-voice override
    teachScope = resolved.source === "per_voice_override" ? "voice" : "all";
    updateScopeUI();

    const dispEl = $("teachDisplayWord");
    if (dispEl) dispEl.textContent = word;

    const inp = $("teachSpokenInput");
    if (inp) {
      inp.value = resolved.spoken || word;
    }

    renderSmartChips(word);
    setTeachStatus("");
    drawer.classList.remove("hidden");
    const teachToggle = $("predictTeachBtn");
    if (teachToggle) teachToggle.setAttribute("aria-expanded", "true");
    if (inp) inp.focus();
  }

  function closeTeachDrawer() {
    stopSpeakToTeach();
    const drawer = $("teachPronunciationDrawer");
    if (drawer) drawer.classList.add("hidden");
    const teachToggle = $("predictTeachBtn");
    if (teachToggle) teachToggle.setAttribute("aria-expanded", "false");
    if (window.MehfilCrossSync && typeof window.MehfilCrossSync.setKeyboardTargetEl === "function") {
      window.MehfilCrossSync.setKeyboardTargetEl(null);
    }
  }

  function stopSpeakToTeach() {
    if (activeSpeechRec) {
      try { activeSpeechRec.stop(); } catch {}
      activeSpeechRec = null;
    }
    isListeningMic = false;
    const micBtn = $("teachMicBtn");
    if (micBtn) {
      micBtn.setAttribute("aria-pressed", "false");
      micBtn.classList.remove("is-recording");
      const lbl = $("teachMicBtnLabel");
      if (lbl) lbl.textContent = "Speak to Teach";
    }
  }

  function startSpeakToTeach() {
    if (isListeningMic) {
      stopSpeakToTeach();
      return;
    }
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      setTeachStatus("Voice mic input isn't supported in this browser — type or tap a smart phonetic chip instead.", true);
      return;
    }

    try {
      const rec = new SpeechRec();
      rec.lang = "hi-IN";
      rec.interimResults = true;
      rec.maxAlternatives = 3;
      rec.continuous = false;
      activeSpeechRec = rec;
      isListeningMic = true;

      const micBtn = $("teachMicBtn");
      if (micBtn) {
        micBtn.setAttribute("aria-pressed", "true");
        micBtn.classList.add("is-recording");
      }
      const lbl = $("teachMicBtnLabel");
      if (lbl) lbl.textContent = "Listening (hi-IN)...";
      setTeachStatus("Speak the Hindi word clearly now...");

      rec.onresult = (event) => {
        const res = event.results && event.results[event.results.length - 1];
        if (!res || !res[0]) return;
        const transcript = nfc(res[0].transcript || "");
        const inp = $("teachSpokenInput");
        if (inp && transcript) inp.value = transcript;
        if (res.isFinal) {
          setTeachStatus(`Captured "${transcript}" — tweak if needed, then tap Test Word or Save & Teach.`);
        }
      };

      rec.onerror = (event) => {
        const code = event && event.error ? String(event.error) : "unknown";
        const msg = code === "not-allowed"
          ? "Microphone permission was denied — allow mic access or tap a phonetic chip below."
          : (code === "no-speech" ? "No speech detected — try speaking closer to the mic." : `Mic error (${code}) — type or tap a phonetic chip instead.`);
        setTeachStatus(msg, true);
        stopSpeakToTeach();
      };

      rec.onend = () => {
        stopSpeakToTeach();
      };

      rec.start();
    } catch (err) {
      setTeachStatus(`Could not start microphone: ${err.message || err}`, true);
      stopSpeakToTeach();
    }
  }

  async function saveTaughtPronunciation() {
    const disp = nfc(teachActiveWord || ($("teachDisplayWord") ? $("teachDisplayWord").textContent : ""));
    const inp = $("teachSpokenInput");
    const spoken = nfc(inp ? inp.value : "");
    if (!disp || !spoken) {
      setTeachStatus("Enter how the voice agent should pronounce this word.", true);
      return;
    }
    const vid = getSelectedVoiceId();
    if (window.MehfilCrossSync && typeof window.MehfilCrossSync.teachPronunciation === "function") {
      window.MehfilCrossSync.teachPronunciation({
        displayWord: disp,
        spokenHindi: spoken,
        voiceId: vid,
        scope: teachScope,
      });
    }

    // Best-effort server persistence for global rules (non-blocking; localStorage + request payload always work on Vercel)
    if (teachScope === "all") {
      fetch("/api/voice/teach-word", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ word: disp, pronunciation: spoken }),
      }).catch(() => {});
    }

    const scopeMsg = teachScope === "voice"
      ? `${getSelectedVoiceLabel()} learned: ${disp} → ${spoken}`
      : `Voice agents learned: ${disp} → ${spoken}`;
    setTeachStatus(scopeMsg, false);

    if (typeof window.showFavToast === "function") {
      window.showFavToast(scopeMsg, true);
    }
    renderPronunciationBankList();
  }

  // =========================================================================
  // 5. Native <dialog> Voice Pronunciation Bank Modal
  // =========================================================================
  function renderPronunciationBankList() {
    const listEl = $("pronBankList");
    const emptyEl = $("pronBankEmpty");
    const searchEl = $("pronBankSearchInput");
    const countEl = $("pronBankCountBadge");
    const allItems = window.MehfilCrossSync && typeof window.MehfilCrossSync.getTaughtPronunciations === "function"
      ? window.MehfilCrossSync.getTaughtPronunciations()
      : [];

    if (countEl) countEl.textContent = String(allItems.length);
    if (!listEl) return;

    const query = nfc(searchEl ? searchEl.value : "").toLowerCase();
    const filtered = allItems.filter((item) => {
      if (!query) return true;
      const hay = [
        item.hindi, item.writtenHindi, item.spokenHindi, item.hinglish, item.urdu,
        ...Object.keys(item.perVoiceOverrides || {}),
        ...Object.values(item.perVoiceOverrides || {}),
      ].join(" ").toLowerCase();
      return hay.includes(query);
    });

    if (typeof listEl.replaceChildren === "function") listEl.replaceChildren();
    else listEl.innerHTML = "";

    if (!filtered.length) {
      if (emptyEl) emptyEl.classList.remove("hidden");
      return;
    }
    if (emptyEl) emptyEl.classList.add("hidden");

    filtered.forEach((item) => {
      const displayLabel = item.writtenHindi || item.hindi || item.hinglish || item.urdu;
      const pv = item.perVoiceOverrides && typeof item.perVoiceOverrides === "object" ? item.perVoiceOverrides : {};
      const pvKeys = Object.keys(pv);

      const row = document.createElement("div");
      row.className = "pron-bank-row";

      const info = document.createElement("div");
      info.className = "pron-bank-info";

      const titleLine = document.createElement("div");
      titleLine.className = "flex items-center gap-1.5 flex-wrap";

      const dispSpan = document.createElement("span");
      dispSpan.className = "poetry-font font-bold text-sm text-[#2B1B11]";
      dispSpan.textContent = displayLabel;

      const arrowSpan = document.createElement("span");
      arrowSpan.className = "font-mono text-xs text-[#8C3515]";
      arrowSpan.textContent = "→";

      const spokenSpan = document.createElement("span");
      spokenSpan.className = "poetry-font font-semibold text-sm text-[#6D260C]";
      spokenSpan.textContent = item.spokenHindi || item.hindi;

      titleLine.appendChild(dispSpan);
      titleLine.appendChild(arrowSpan);
      titleLine.appendChild(spokenSpan);

      const metaLine = document.createElement("div");
      metaLine.className = "flex items-center gap-1.5 flex-wrap text-[10px] font-mono text-[#785D46]";
      const scopeBadge = document.createElement("span");
      scopeBadge.className = "pron-scope-pill";
      scopeBadge.textContent = pvKeys.length
        ? `Voice Overrides: ${pvKeys.join(", ")}`
        : "All Voice Agents";
      metaLine.appendChild(scopeBadge);
      if (item.hinglish) {
        const hgSpan = document.createElement("span");
        hgSpan.textContent = item.hinglish;
        metaLine.appendChild(hgSpan);
      }
      if (item.urdu) {
        const urSpan = document.createElement("span");
        urSpan.className = "urdu-font";
        urSpan.textContent = item.urdu;
        metaLine.appendChild(urSpan);
      }

      info.appendChild(titleLine);
      info.appendChild(metaLine);

      const btns = document.createElement("div");
      btns.className = "flex items-center gap-1.5 shrink-0";

      const playBtn = document.createElement("button");
      playBtn.type = "button";
      playBtn.className = "pron-bank-act-btn";
      playBtn.textContent = "🔊 Test";
      playBtn.addEventListener("click", () => {
        const vid = pvKeys.length === 1 && (!item.spokenHindi || item.spokenHindi === item.hindi) ? pvKeys[0] : getSelectedVoiceId();
        const spokenForPlay = (pv[vid]) || item.spokenHindi || item.hindi;
        auditionWord({ displayWord: displayLabel, spokenOverride: spokenForPlay, voiceId: vid, buttonEl: playBtn });
      });

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "pron-bank-act-btn";
      editBtn.textContent = "✏️ Edit";
      editBtn.addEventListener("click", () => {
        const dlg = $("pronunciationBankDialog");
        if (dlg && dlg.open) dlg.close();
        openTeachDrawer(displayLabel, null);
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "pron-bank-act-btn pron-bank-act-btn--danger";
      delBtn.textContent = "✕";
      delBtn.setAttribute("aria-label", `Delete pronunciation for ${displayLabel}`);
      delBtn.addEventListener("click", () => {
        if (window.MehfilCrossSync && typeof window.MehfilCrossSync.deletePronunciation === "function") {
          window.MehfilCrossSync.deletePronunciation(item.id || displayLabel);
        }
        fetch(`/api/voice/teach-word?word=${encodeURIComponent(displayLabel)}`, { method: "DELETE" }).catch(() => {});
        renderPronunciationBankList();
      });

      btns.appendChild(playBtn);
      btns.appendChild(editBtn);
      btns.appendChild(delBtn);

      row.appendChild(info);
      row.appendChild(btns);
      listEl.appendChild(row);
    });
  }

  function openPronunciationBank() {
    const dlg = $("pronunciationBankDialog");
    if (!dlg) return;
    renderPronunciationBankList();
    if (typeof dlg.showModal === "function") {
      if (!dlg.open) dlg.showModal();
    } else {
      dlg.setAttribute("open", "");
    }
  }

  function initDialogLightDismissFallback(dlg) {
    if (!dlg) return;
    dlg.addEventListener("close", () => {
      dlg.returnValue = "";
    });
    if (typeof HTMLDialogElement !== "undefined" && !("closedBy" in HTMLDialogElement.prototype)) {
      let pressedOutside = false;
      const isOutside = (e) => {
        const r = dlg.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      dlg.addEventListener("pointerdown", (e) => { pressedOutside = isOutside(e); });
      dlg.addEventListener("pointerup", (e) => {
        if (pressedOutside && isOutside(e) && dlg.open) dlg.close();
      });
    }
  }

  function handleExportJson() {
    if (!window.MehfilCrossSync || typeof window.MehfilCrossSync.exportPronunciationsJson !== "function") return;
    const jsonText = window.MehfilCrossSync.exportPronunciationsJson();
    const blob = new Blob([jsonText], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "mehfil-pronunciations.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function handleImportFile(file) {
    if (!file || !window.MehfilCrossSync || typeof window.MehfilCrossSync.importPronunciationsJson !== "function") return;
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const count = window.MehfilCrossSync.importPronunciationsJson(String(reader.result || "[]"));
        renderPronunciationBankList();
        const statusEl = $("pronBankStatus");
        if (statusEl) {
          statusEl.textContent = `Imported ${count} pronunciation rule(s).`;
          statusEl.classList.remove("hidden");
        }
      } catch (err) {
        const statusEl = $("pronBankStatus");
        if (statusEl) {
          statusEl.textContent = `Invalid JSON file: ${err.message || err}`;
          statusEl.classList.remove("hidden");
        }
      }
    };
    reader.readAsText(file, "utf-8");
  }

  // =========================================================================
  // 6. Wire UI Events & Export Public API
  // =========================================================================
  function bindTrainerEvents() {
    // Predictive Bar: "Listen" (keep textarea focus on mousedown)
    const listenBtn = $("predictListenBtn");
    if (listenBtn) {
      listenBtn.addEventListener("mousedown", (e) => e.preventDefault());
      listenBtn.addEventListener("click", () => {
        const ctx = window.MehfilCrossSync ? window.MehfilCrossSync.getActiveWordContext() : null;
        if (!ctx || !ctx.word) return;
        auditionWord({ displayWord: ctx.word, buttonEl: listenBtn });
      });
    }

    // Predictive Bar: "Word" vs "In Line" audition toggle (mousedown preventDefault keeps textarea focus)
    const modeWordBtn = $("auditionModeWordBtn");
    const modeLineBtn = $("auditionModeLineBtn");
    if (modeWordBtn) {
      modeWordBtn.addEventListener("mousedown", (e) => e.preventDefault());
      modeWordBtn.addEventListener("click", () => setAuditionMode("word"));
    }
    if (modeLineBtn) {
      modeLineBtn.addEventListener("mousedown", (e) => e.preventDefault());
      modeLineBtn.addEventListener("click", () => setAuditionMode("line"));
    }

    // Predictive Bar: "Teach Pronunciation"
    const teachBtn = $("predictTeachBtn");
    if (teachBtn) {
      teachBtn.addEventListener("mousedown", (e) => e.preventDefault());
      teachBtn.addEventListener("click", () => {
        const drawer = $("teachPronunciationDrawer");
        const ctx = window.MehfilCrossSync ? window.MehfilCrossSync.getActiveWordContext() : null;
        if (drawer && !drawer.classList.contains("hidden") && ctx && ctx.word === teachActiveWord) {
          closeTeachDrawer();
        } else {
          openTeachDrawer();
        }
      });
    }

    // Teach Drawer controls
    $("teachCloseBtn")?.addEventListener("click", closeTeachDrawer);
    $("teachMicBtn")?.addEventListener("click", startSpeakToTeach);
    $("teachTestWordBtn")?.addEventListener("click", () => {
      const inp = $("teachSpokenInput");
      const proposed = nfc(inp ? inp.value : "");
      if (!proposed) {
        setTeachStatus("Enter a spoken form to test first.", true);
        return;
      }
      auditionWord({
        displayWord: teachActiveWord || proposed,
        spokenOverride: proposed,
        voiceId: getSelectedVoiceId(),
        buttonEl: $("teachTestWordBtn"),
      });
    });
    $("teachSaveBtn")?.addEventListener("click", saveTaughtPronunciation);

    $("teachScopeAllBtn")?.addEventListener("click", () => {
      teachScope = "all";
      updateScopeUI();
    });
    $("teachScopeVoiceBtn")?.addEventListener("click", () => {
      teachScope = "voice";
      updateScopeUI();
    });

    // Virtual Hindi Keyboard support inside "How Voice Agent Should Say It" input
    const spokenInp = $("teachSpokenInput");
    if (spokenInp) {
      spokenInp.addEventListener("focus", () => {
        if (window.MehfilCrossSync && typeof window.MehfilCrossSync.setKeyboardTargetEl === "function") {
          window.MehfilCrossSync.setKeyboardTargetEl(spokenInp);
        }
      });
    }
    $("teachOpenVkbBtn")?.addEventListener("click", () => {
      if (window.MehfilCrossSync && typeof window.MehfilCrossSync.openVirtualKeyboardFor === "function") {
        window.MehfilCrossSync.openVirtualKeyboardFor($("teachSpokenInput"), "hindi");
      }
    });

    // Update voice label in scope toggle whenever voice dropdown OR voice cards change
    $("voiceQuickSelect")?.addEventListener("change", () => {
      updateScopeUI();
    });
    $("voiceSelect")?.addEventListener("change", () => {
      updateScopeUI();
    });
    document.addEventListener("mehfil:voicechange", () => {
      updateScopeUI();
    });

    // Toolbar "Pronunciations: N" button & native <dialog> Bank
    $("pronBankOpenBtn")?.addEventListener("click", openPronunciationBank);
    const bankDlg = $("pronunciationBankDialog");
    initDialogLightDismissFallback(bankDlg);
    $("pronBankCloseBtn")?.addEventListener("click", () => bankDlg && bankDlg.close());
    $("pronBankSearchInput")?.addEventListener("input", renderPronunciationBankList);
    $("pronBankExportBtn")?.addEventListener("click", handleExportJson);
    const importInput = $("pronBankImportInput");
    $("pronBankImportBtn")?.addEventListener("click", () => importInput && importInput.click());
    if (importInput) {
      importInput.addEventListener("change", () => {
        if (importInput.files && importInput.files[0]) {
          handleImportFile(importInput.files[0]);
          importInput.value = "";
        }
      });
    }

    // Keep Bank count badge & live Teach drawer synced with active word / lexicon changes
    document.addEventListener("mehfil:lexiconchange", () => {
      renderPronunciationBankList();
    });
  }

  window.MehfilPronunciationEngine = {
    applyPronunciationRules,
    generateSmartPhoneticChips,
    getActivePronunciationLexicon,
    openTeachDrawer,
    closeTeachDrawer,
    openPronunciationBank,
    auditionWord,
    auditionCandidate,
    cancelActiveAudition,
    setAuditionMode,
    getAuditionMode: () => auditionMode,
    startSpeakToTeach,
    stopSpeakToTeach,
  };

  document.addEventListener("DOMContentLoaded", () => {
    try {
      const savedMode = localStorage.getItem(AUDITION_MODE_KEY);
      auditionMode = savedMode === "word" ? "word" : "line";
    } catch {
      auditionMode = "line";
    }
    setAuditionMode(auditionMode);
    bindTrainerEvents();
    renderPronunciationBankList();
  });
})();
