/* ==========================================================================
   Mehfil Voice Studio — Hindi Pronunciation Correction & "Teach Voice Agent"
   Pre-synthesis pronunciation engine (display-preserving), Listen & Teach UI,
   1-Click Smart Phonetic Fix Chips, Speak-to-Teach (hi-IN), & Pronunciation Bank
   ========================================================================== */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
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

  // Unicode-safe word boundary helpers (mirrors backend/pronunciation_engine.py, excludes । ॥ ॰ ، ؛ ؟ ۔)
  const WORD_CHAR_CLASS =
    "\\u0900-\\u0963\\u0966-\\u096F\\u0971-\\u097F\\u0610-\\u061A\\u0620-\\u065F\\u066E-\\u06D3\\u06D5-\\u06DC\\u06DF-\\u06E8\\u06EA-\\u06FC\\u0750-\\u077F\\u08A0-\\u08FF\\u200C\\u200DA-Za-z0-9_";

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

  const TRAILING_PUNCT_RE = /^\s*[।॥,.?!;:—–\-،؛۔؟]/;
  const VALID_TTS_MODES = ["nuqta", "syllable_break", "ipa", "soft_breath"];
  const LISTEN_AUDIO_CACHE_MAX = 50;
  const listenAudioCache = new Map();
  let listenAudioCtx = null;
  let activeWebAudioSource = null;
  let activeListenInFlightKey = "";
  let listenSlowMode = false;
  let auditionAudio = null;
  let dictAudioPlayer = null;
  let activeAuditionReqSeq = 0;
  let activeAuditionAbort = null;
  let activeAuditionChipEl = null;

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
    return /[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]/.test(String(s || ""));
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
    const sel = $("voiceQuickSelect");
    return (sel && sel.value) ? String(sel.value).trim() : "hi-IN-MadhurNeural";
  }

  function getSelectedVoiceLabel() {
    if (typeof window.getSelectedVoiceState === "function") {
      const st = window.getSelectedVoiceState();
      if (st && st.name) return String(st.name).trim();
    }
    const sel = $("voiceQuickSelect");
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
    return "neutral";
  }

  function getSelectedEmotionIntensity() {
    if (typeof window.getSelectedVoiceState === "function") {
      const st = window.getSelectedVoiceState();
      if (st && st.emotionIntensity) return String(st.emotionIntensity).trim();
    }
    return "balanced";
  }

  function getSelectedSpeedPitch() {
    const spd = $("speedSlider");
    const pit = $("pitchSlider");
    if (spd || pit) {
      return {
        speed: spd ? (parseFloat(spd.value) || 0.96) : 0.96,
        pitch: pit ? Math.max(-6, Math.min(6, parseInt(pit.value, 10) || 0)) : 0,
      };
    }
    if (typeof window.getSelectedVoiceState === "function") {
      const st = window.getSelectedVoiceState();
      if (st) return { speed: Number(st.speed) || 0.96, pitch: Math.max(-6, Math.min(6, Number(st.pitch) || 0)) };
    }
    return { speed: 0.96, pitch: 0 };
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

  const SYNCED_DICT_STORAGE_KEY = "mehfil_dict_synced_entries_v1";

  function _readSyncedDictEntries() {
    try {
      const parsed = JSON.parse(safeStorageGet(SYNCED_DICT_STORAGE_KEY) || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function getActivePronunciationLexicon() {
    const taught = (window.MehfilCrossSync && typeof window.MehfilCrossSync.getTaughtPronunciations === "function")
      ? window.MehfilCrossSync.getTaughtPronunciations()
      : [];
    const synced = _readSyncedDictEntries();
    const mappedTaught = taught.map((e) => ({
      id: e.id || "",
      hinglish: e.hinglish || "",
      hindi: e.hindi || "",
      writtenHindi: e.writtenHindi || "",
      urdu: e.urdu || "",
      spokenHindi: e.spokenHindi || e.hindi || "",
      syllableBreakFallback: e.syllableBreakFallback || "",
      ipa: e.ipa || "",
      softBreathAfter: Boolean(e.softBreathAfter),
      pronunciationMode: e.pronunciationMode || "nuqta",
      perVoiceOverrides: e.perVoiceOverrides || {},
      perVoiceModes: e.perVoiceModes || {},
      perEngineOverrides: e.perEngineOverrides || {},
      pronunciationTaught: Boolean(e.pronunciationTaught),
      aliases: Array.isArray(e.aliases) ? e.aliases : [],
      updatedAt: e.updatedAt || Date.now(),
    }));
    const seenWords = new Set(mappedTaught.map((x) => String(x.hindi || x.hinglish || "").trim().toLowerCase()).filter(Boolean));
    synced.forEach((s) => {
      if (!s || typeof s !== "object") return;
      const wKey = String(s.word || s.hindi || s.display || "").trim().toLowerCase();
      if (wKey && !seenWords.has(wKey)) {
        mappedTaught.push(s);
        seenWords.add(wKey);
      }
    });
    return mappedTaught;
  }

  function autoSyllableBreak(word) {
    const w = nfc(word);
    if (!w || w.includes("-") || w.includes(" ") || w.length < 4) return w;
    let mid = Math.max(2, Math.floor(w.length / 2));
    while (mid < w.length && w[mid] >= "\u0901" && w[mid] <= "\u0963" && !(w[mid] >= "\u0904" && w[mid] <= "\u0939")) {
      mid++;
    }
    return mid >= w.length ? w : `${w.slice(0, mid)}-${w.slice(mid)}`;
  }

  function stripNuqtaSimple(s) {
    return String(s || "").normalize("NFD").replace(/\u093C/g, "").normalize("NFC");
  }

  // =========================================================================
  // 1. Pre-Synthesis 3-Mode Pronunciation Engine (Nuqta / Syllable / IPA / Breath)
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
    const forcedMode = VALID_TTS_MODES.includes(options.forcedMode) ? options.forcedMode : null;
    if (options.rawBaseline) {
      const flat = stripNuqtaSimple(original);
      return {
        displayText: original,
        spokenText: provider === "ssml" ? escapeXml(flat) : flat,
        plainText: flat,
        ssmlText: escapeXml(flat),
        appliedRules: [{ display: "raw_baseline", spoken: "nuqta_stripped", source: "calibration_raw" }],
      };
    }

    const vid = String(voiceId || "").trim();
    const urduVoice = isUrduVoice(vid);
    const entries = Array.isArray(lexiconEntries) ? lexiconEntries : getActivePronunciationLexicon();

    const bestByKey = new Map();
    const register = (key, spoken, source, priority, meta = {}) => {
      const k = nfc(key);
      const sp = nfc(spoken);
      if (!k || !sp) return;
      const lookup = isLatinOnly(k) ? k.toLowerCase() : k;
      const prev = bestByKey.get(lookup);
      if (!prev || priority < prev.priority) {
        const mode = forcedMode || (VALID_TTS_MODES.includes(meta.mode) ? meta.mode : "nuqta");
        bestByKey.set(lookup, {
          key: k,
          spoken: sp,
          source,
          priority,
          mode,
          syllableFallback: nfc(meta.syllableFallback || ""),
          ipa: nfc(meta.ipa || ""),
          softBreathAfter: Boolean(meta.softBreathAfter) || mode === "soft_breath",
        });
      }
    };

    const extractKeys = (e) => {
      const out = [];
      ["hindi", "displayHindi", "writtenHindi", "urdu", "hinglish", "word", "match"].forEach((f) => {
        const v = nfc(e[f]);
        if (v && !out.includes(v)) out.push(v);
      });
      ["aliases", "wrongHindi", "hinglishVariants"].forEach((lf) => {
        if (Array.isArray(e[lf])) {
          e[lf].forEach((a) => {
            const v = nfc(a);
            if (v && !out.includes(v)) out.push(v);
          });
        }
      });
      return out;
    };

    // Priority 1 (perVoiceOverrides / perVoiceModes) & Priority 2 (global taught spokenHindi / mode)
    entries.forEach((e) => {
      if (!e || typeof e !== "object") return;
      const keys = extractKeys(e);
      if (!keys.length) return;
      const seedRef = typeof window.findPoeticPronunciationSeed === "function"
        ? window.findPoeticPronunciationSeed(e.hindi || e.hinglish || keys[0])
        : null;
      const pv = (e.perVoiceOverrides && typeof e.perVoiceOverrides === "object") ? e.perVoiceOverrides : {};
      const pvModes = (e.perVoiceModes && typeof e.perVoiceModes === "object") ? e.perVoiceModes : {};
      const voiceOverride = vid && pv[vid] ? nfc(pv[vid]) : "";
      const voiceMode = vid && VALID_TTS_MODES.includes(pvModes[vid]) ? pvModes[vid] : "";
      const effMode = voiceMode || (VALID_TTS_MODES.includes(e.pronunciationMode) ? e.pronunciationMode : "nuqta");
      const globalSpoken = nfc(e.spokenHindi || e.pronunciation || "");
      const meta = {
        mode: effMode,
        syllableFallback: e.syllableBreakFallback || (seedRef && seedRef.syllableBreakFallback) || "",
        ipa: e.ipa || (seedRef && seedRef.ipa) || "",
        softBreathAfter: Boolean(e.softBreathAfter || effMode === "soft_breath" || (seedRef && seedRef.softBreathAfter)),
      };
      const isUserTaught = Boolean(
        voiceOverride ||
        voiceMode ||
        e.pronunciationTaught ||
        e.learned ||
        effMode !== "nuqta" ||
        (globalSpoken && globalSpoken !== nfc(e.hindi || ""))
      );
      if (voiceOverride || voiceMode) {
        const sp = voiceOverride || globalSpoken || nfc(e.hindi || "");
        keys.forEach((k) => register(k, sp, "per_voice_override", 1, meta));
      } else if (globalSpoken && isUserTaught) {
        keys.forEach((k) => {
          if (urduVoice && isUrduScript(k) && isDevanagari(globalSpoken) && !e.pronunciationTaught) return;
          register(k, globalSpoken, "learned_global", 2, meta);
        });
      }
    });

    // Priority 3: Built-in POETIC_PRONUNCIATION_SEED + Smooth Izafat rules
    if (includeCurated && !urduVoice) {
      CURATED_RULES.forEach((r) => register(r.match, r.spokenHindi, `curated_${r.category}`, 3, { mode: "nuqta" }));
      const seedList = Array.isArray(window.MEHFIL_POETIC_PRONUNCIATION_SEED) ? window.MEHFIL_POETIC_PRONUNCIATION_SEED : [];
      seedList.forEach((seed) => {
        const allKeys = [
          seed.displayHindi,
          seed.hinglish,
          ...(Array.isArray(seed.wrongHindi) ? seed.wrongHindi : []),
          ...(Array.isArray(seed.hinglishVariants) ? seed.hinglishVariants : []),
        ].filter(Boolean);
        allKeys.forEach((k) => {
          register(k, seed.spokenHindi, `seed_${seed.category}`, 3, {
            mode: seed.softBreathAfter ? "soft_breath" : "nuqta",
            syllableFallback: seed.syllableBreakFallback || "",
            ipa: seed.ipa || "",
            softBreathAfter: Boolean(seed.softBreathAfter),
          });
        });
      });
    }

    const rules = Array.from(bestByKey.values()).sort((a, b) => (b.key.length - a.key.length) || (a.priority - b.priority));
    const normalized = original.normalize("NFC");
    if (!rules.length) {
      return {
        displayText: original,
        spokenText: provider === "ssml" ? escapeXml(normalized) : normalized,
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

      if (hit) {
        const mode = hit.mode;
        const spokenNuqta = hit.spoken;
        const sylFb = hit.syllableFallback || autoSyllableBreak(spokenNuqta);
        const ipaStr = hit.ipa;
        const hasTrailingPunct = TRAILING_PUNCT_RE.test(normalized.slice(end));
        const addBreath = Boolean(hit.softBreathAfter) && !hasTrailingPunct;

        let plainWord = spokenNuqta;
        let ssmlWord = spokenNuqta !== matched
          ? `<sub alias="${escapeXml(spokenNuqta)}">${escapeXml(matched)}</sub>`
          : escapeXml(matched);

        if (mode === "syllable_break") {
          plainWord = sylFb;
          ssmlWord = `<sub alias="${escapeXml(sylFb)}">${escapeXml(matched)}</sub>`;
        } else if (mode === "ipa" && ipaStr) {
          // Safe non-SSML fallback in plainText; true SSML <phoneme> in ssmlText
          plainWord = spokenNuqta;
          ssmlWord = `<phoneme alphabet="ipa" ph="${escapeXml(ipaStr)}">${escapeXml(spokenNuqta)}</phoneme>`;
        }

        if (addBreath) {
          plainWord = `${plainWord},`;
          ssmlWord = `${ssmlWord}<break time="160ms"/>`;
        }

        plainOut += plainWord;
        ssmlOut += ssmlWord;

        if (plainWord !== matched || ssmlWord !== escapeXml(matched)) {
          const dk = `${matched}|${plainWord}|${mode}|${hit.source}`;
          if (!seenApplied.has(dk)) {
            seenApplied.add(dk);
            appliedRules.push({ display: matched, spoken: plainWord, mode, ipa: ipaStr, source: hit.source });
          }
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

  function buildBuiltInReferenceModes(word) {
    const clean = nfc(word);
    if (!clean) return [];
    const seed = typeof window.findPoeticPronunciationSeed === "function"
      ? window.findPoeticPronunciationSeed(clean)
      : null;
    const spoken = (seed && seed.spokenHindi) || clean;
    const syl = (seed && seed.syllableBreakFallback) || autoSyllableBreak(spoken);
    const ipa = (seed && seed.ipa) || "";
    const modes = [
      { mode: "nuqta", label: "Poetry (Nuqta)", spokenHindi: spoken, previewText: spoken, ipa, description: "Nuqta-accurate poetic Devanagari" },
      { mode: "syllable_break", label: "Syllable-Break", spokenHindi: syl, previewText: syl, ipa, description: "Separates syllables when voices flatten nuqta" },
    ];
    if (ipa) {
      modes.push({
        mode: "ipa",
        label: "IPA Lock (SSML)",
        spokenHindi: spoken,
        previewText: spoken,
        ipa,
        description: `IPA /${ipa}/ (safe fallback on non-SSML voices)`,
      });
    }
    modes.push({
      mode: "soft_breath",
      label: "Storyteller (Soft Breath)",
      spokenHindi: spoken,
      previewText: `${spoken},`,
      ipa,
      softBreathAfter: true,
      description: "Gentle trailing breath pause for soft endings",
    });
    return modes;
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
    activeListenInFlightKey = "";
    if (activeAuditionAbort) {
      try { activeAuditionAbort.abort(); } catch {}
      activeAuditionAbort = null;
    }
    if (activeWebAudioSource) {
      try {
        activeWebAudioSource.onended = null;
        activeWebAudioSource.stop(0);
      } catch {}
      try { activeWebAudioSource.disconnect(); } catch {}
      activeWebAudioSource = null;
    }
    if (auditionAudio) {
      try {
        auditionAudio.onended = null;
        auditionAudio.onerror = null;
        auditionAudio.pause();
      } catch {}
    }
    if (dictAudioPlayer) {
      try {
        dictAudioPlayer.onended = null;
        dictAudioPlayer.onerror = null;
        dictAudioPlayer.pause();
      } catch {}
    }
    clearAuditionHighlight();
  }

  function _getOrUnlockListenAudioContext() {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (typeof AudioCtx !== "function") return null;
    try {
      if (!listenAudioCtx || listenAudioCtx.state === "closed") {
        listenAudioCtx = new AudioCtx();
      }
      if (listenAudioCtx.state === "suspended" && typeof listenAudioCtx.resume === "function") {
        const resP = listenAudioCtx.resume();
        if (resP && typeof resP.catch === "function") resP.catch(() => {});
      }
      return listenAudioCtx;
    } catch {
      return null;
    }
  }

  function _base64DataUrlToUint8Array(dataUrl) {
    const raw = String(dataUrl || "");
    const commaIdx = raw.indexOf(",");
    if (commaIdx < 0 || typeof atob !== "function") return null;
    try {
      const bin = atob(raw.slice(commaIdx + 1));
      const out = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
      return out;
    } catch {
      return null;
    }
  }

  function _getCachedListenAudio(cacheKey, expectedOverride = "") {
    if (!listenAudioCache.has(cacheKey)) return null;
    const hit = listenAudioCache.get(cacheKey);
    if (!hit) return null;
    const exp = String(expectedOverride || "").trim();
    if (exp && exp !== String(hit.spokenOverride || "").trim() && exp !== String(hit.resolvedSpoken || "").trim()) {
      return null;
    }
    listenAudioCache.delete(cacheKey);
    listenAudioCache.set(cacheKey, hit);
    return hit;
  }

  function _setCachedListenAudio(cacheKey, entry) {
    if (listenAudioCache.has(cacheKey)) {
      const prev = listenAudioCache.get(cacheKey);
      if (prev && prev.objectUrl && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
        try { URL.revokeObjectURL(prev.objectUrl); } catch {}
      }
      listenAudioCache.delete(cacheKey);
    }
    while (listenAudioCache.size >= LISTEN_AUDIO_CACHE_MAX) {
      const oldestKey = listenAudioCache.keys().next().value;
      if (oldestKey === undefined) break;
      const oldestVal = listenAudioCache.get(oldestKey);
      if (oldestVal && oldestVal.objectUrl && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
        try { URL.revokeObjectURL(oldestVal.objectUrl); } catch {}
      }
      listenAudioCache.delete(oldestKey);
    }
    listenAudioCache.set(cacheKey, entry);
  }

  function invalidateListenAudioCache(word = "") {
    const clean = nfc(word).toLowerCase();
    if (!clean) {
      for (const entry of listenAudioCache.values()) {
        if (entry && entry.objectUrl && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
          try { URL.revokeObjectURL(entry.objectUrl); } catch {}
        }
      }
      listenAudioCache.clear();
      return;
    }
    const prefix = `${clean}|`;
    for (const [k, entry] of Array.from(listenAudioCache.entries())) {
      const kLow = String(k || "").toLowerCase();
      const entryWord = nfc(entry?.word || entry?.meta?.display_word || "").toLowerCase();
      if (kLow.startsWith(prefix) || entryWord === clean) {
        if (entry && entry.objectUrl && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
          try { URL.revokeObjectURL(entry.objectUrl); } catch {}
        }
        listenAudioCache.delete(k);
      }
    }
  }

  async function _playListenEntry({ entry, audioCtx, fallbackPlayer, reqSeq }) {
    if (reqSeq !== activeAuditionReqSeq) return false;
    if (activeWebAudioSource) {
      try {
        activeWebAudioSource.onended = null;
        activeWebAudioSource.stop(0);
      } catch {}
      try { activeWebAudioSource.disconnect(); } catch {}
      activeWebAudioSource = null;
    }
    if (audioCtx && (entry.audioBuffer || (entry.rawBytes && typeof audioCtx.decodeAudioData === "function"))) {
      try {
        if (!entry.audioBuffer && entry.rawBytes) {
          const decoded = await audioCtx.decodeAudioData(entry.rawBytes.buffer.slice(0));
          if (reqSeq !== activeAuditionReqSeq) return false;
          entry.audioBuffer = decoded;
        }
        if (entry.audioBuffer && typeof audioCtx.createBufferSource === "function") {
          if (audioCtx.state === "suspended" && typeof audioCtx.resume === "function") {
            await audioCtx.resume();
          }
          if (reqSeq !== activeAuditionReqSeq) return false;
          const srcNode = audioCtx.createBufferSource();
          srcNode.buffer = entry.audioBuffer;
          srcNode.connect(audioCtx.destination);
          activeWebAudioSource = srcNode;
          srcNode.onended = () => {
            if (activeWebAudioSource === srcNode) activeWebAudioSource = null;
          };
          if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("audition");
          srcNode.start(0);
          return true;
        }
      } catch {
        // Fall back to HTMLAudioElement below if Web Audio decode/play fails
      }
    }
    fallbackPlayer.pause();
    fallbackPlayer.currentTime = 0;
    fallbackPlayer.src = entry.dataUrl;
    if (typeof fallbackPlayer.load === "function") fallbackPlayer.load();
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("audition");
    await fallbackPlayer.play();
    return true;
  }

  function isEnglishVoice(voiceId) {
    const v = String(voiceId || "").trim().toLowerCase();
    return v.startsWith("en-");
  }

  function resolveCandidateSpoken(candidate, voiceId, opts = {}) {
    const vid = voiceId || getSelectedVoiceId();
    const candText = nfc(typeof candidate === "string" ? candidate : candidate?.text);
    const literalForSpelling = Boolean(opts.literalForSpelling);
    if (!candText) return { spoken: "", literalSpelling: literalForSpelling };

    // 1. Always honor an explicitly user-taught pronunciation override matching this exact word
    if (window.MehfilCrossSync && typeof window.MehfilCrossSync.resolveSpokenForWord === "function") {
      const res = window.MehfilCrossSync.resolveSpokenForWord(candText, vid);
      if (res && (res.source === "per_voice_override" || res.source === "learned_global") && res.spoken) {
        const entry = res.entry || null;
        const candLow = candText.toLowerCase();
        const isExactEntryMatch = !literalForSpelling || !entry || (
          nfc(entry.hindi) === candText ||
          nfc(entry.writtenHindi) === candText ||
          nfc(entry.urdu) === candText ||
          String(entry.hinglish || "").toLowerCase() === candLow ||
          (Array.isArray(entry.aliases) && entry.aliases.includes(candLow))
        );
        if (isExactEntryMatch) {
          return { spoken: res.spoken, literalSpelling: false };
        }
      }
    }

    // 2. Spelling comparison mode (Listen button & prediction chips):
    //    Speak the exact spelling of THIS word/chip without silently auto-correcting it so the
    //    user hears the true pronunciation difference between competing spellings at active Tempo.
    if (literalForSpelling) {
      if (isUrduVoice(vid) && isUrduScript(candText)) {
        return { spoken: candText, literalSpelling: true };
      }
      if (isDevanagari(candText)) {
        return { spoken: candText, literalSpelling: true };
      }
      if (isLatinOnly(candText)) {
        if (isEnglishVoice(vid)) {
          return { spoken: candText, literalSpelling: true };
        }
        // Dictionary chip in Hinglish carries its canonical Hindi spelling (e.g. khamoshi -> ख़ामोशी)
        if (candidate && typeof candidate === "object" && (candidate.triplet?.hindi || candidate.spokenHindi)) {
          const chipDev = nfc(candidate.triplet?.hindi || candidate.spokenHindi);
          if (chipDev) return { spoken: chipDev, literalSpelling: true };
        }
        // Typed Hinglish word (possibly misspelled like khamosi / mohabat / sukun):
        // transliterate literally without auto-correcting so typo vs dictionary fix sound distinct!
        if (window.MehfilCrossSync && typeof window.MehfilCrossSync.hinglishToDevanagariApprox === "function") {
          const litDev = nfc(window.MehfilCrossSync.hinglishToDevanagariApprox(candText));
          if (litDev) return { spoken: litDev, literalSpelling: true };
        }
        return { spoken: candText, literalSpelling: false };
      }
      return { spoken: candText, literalSpelling: false };
    }

    // 3. Standard non-comparison mode (Teach / Bank / Calibration)
    if (isUrduVoice(vid) && isUrduScript(candText)) return { spoken: candText, literalSpelling: false };
    if (candidate && typeof candidate === "object" && candidate.spokenHindi) {
      return { spoken: nfc(candidate.spokenHindi), literalSpelling: false };
    }
    const rulesRes = applyPronunciationRules(candText, vid, getActivePronunciationLexicon(), { provider: "plain" });
    return { spoken: rulesRes.plainText || candText, literalSpelling: false };
  }

  async function auditionWord({
    displayWord,
    spokenOverride = "",
    voiceId = "",
    buttonEl = null,
    chipEl = null,
    toastLabel = "",
    pronunciationMode = null,
    rawBaseline = false,
    literalSpelling = false,
    candidateMeta = null,
  }) {
    const word = nfc(displayWord);
    const vid = voiceId || getSelectedVoiceId();
    const voiceLabel = getSelectedVoiceLabel();
    const emo = getSelectedEmotion();
    const emotionIntensity = getSelectedEmotionIntensity();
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
    let useLiteral = Boolean(literalSpelling);
    if (!spokenToTest && !rawBaseline && !pronunciationMode) {
      const resolved = resolveCandidateSpoken(word, vid, { literalForSpelling: useLiteral });
      spokenToTest = resolved.spoken || word;
      useLiteral = resolved.literalSpelling;
    }

    if (buttonEl) {
      buttonEl.disabled = true;
      buttonEl.classList.add("is-loading");
    }

    try {
      const fetchOpts = {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          word: word || spokenToTest,
          pronunciation: rawBaseline ? "" : spokenToTest,
          voice: vid,
          voice_id: vid,
          emotion: emo,
          emotion_intensity: emotionIntensity,
          speed,
          pitch,
          pronunciation_mode: pronunciationMode || undefined,
          raw_baseline: Boolean(rawBaseline),
          literal_spelling: Boolean(useLiteral && !rawBaseline && !pronunciationMode),
          pronunciation_lexicon: rawBaseline ? [] : getActivePronunciationLexicon(),
        }),
      };
      if (abortCtrl) fetchOpts.signal = abortCtrl.signal;

      const res = await fetch("/api/voice/preview-word", fetchOpts);
      if (reqSeq !== activeAuditionReqSeq) return null;
      const rawText = await res.text();
      let data = {};
      try {
        data = rawText ? JSON.parse(rawText) : {};
      } catch {
        data = {};
      }
      if (!res.ok) {
        if (res.status === 401 || res.status === 403) {
          throw new Error(data.detail || "Please sign in with your Creator account to preview word pronunciations.");
        }
        throw new Error(data.detail || `Audio preview failed (HTTP ${res.status})`);
      }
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
      if (window.MehfilAudioBus && typeof window.MehfilAudioBus.stopAll === "function") {
        window.MehfilAudioBus.stopAll("audition");
      }
      await player.play();

      const spokenFinal = nfc(spokenToTest || data.spoken || word);
      const detScript = isUrduVoice(vid) || isUrduScript(word) ? "urdu" : (isEnglishVoice(vid) || isLatinOnly(word) ? "hinglish" : "hindi");
      try {
        document.dispatchEvent(new CustomEvent("mehfil:audition-played", {
          detail: {
            word: word || spokenToTest,
            display_word: nfc(candidateMeta?.display_word || candidateMeta?.text || word || spokenToTest),
            spoken_used: spokenFinal,
            spoken_hi: nfc(candidateMeta?.spoken_hi || candidateMeta?.triplet?.spokenHindi || (detScript === "hindi" ? spokenFinal : "")),
            spoken_ur: nfc(candidateMeta?.spoken_ur || candidateMeta?.triplet?.urdu || (detScript === "urdu" ? spokenFinal : "")),
            spoken_en: nfc(candidateMeta?.spoken_en || candidateMeta?.triplet?.hinglish || (detScript === "hinglish" ? spokenFinal : "")),
            ipa: String(candidateMeta?.ipa || ""),
            script: detScript,
            voice_id: vid,
            tts_engine: data.tts_engine || "",
          },
        }));
      } catch {}

      const labelText = toastLabel || word || spokenToTest;
      const speedDisp = `${Number(data.speed_applied ?? speed).toFixed(2)}x`;
      const live = $("editorImeLiveStatus");
      if (live) live.textContent = `Playing ${labelText} in ${voiceLabel} at ${speedDisp}`;
      if (typeof window.showFavToast === "function") {
        window.showFavToast(`🔊 ${voiceLabel} · ${speedDisp}: ${labelText}`, true);
      }
      return data;
    } catch (err) {
      if (err && err.name === "AbortError") return null;
      if (reqSeq === activeAuditionReqSeq) clearAuditionHighlight();
      const msg = `Preview unavailable: ${err.message || err}`;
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

  function auditionCandidate({ candidate, chipEl = null, buttonEl = null }) {
    if (!candidate) return null;
    const vid = getSelectedVoiceId();
    const candText = nfc(typeof candidate === "string" ? candidate : candidate.text);
    if (!candText) return null;

    if (candidate && typeof candidate === "object") {
      const explicitPhonetic = isUrduVoice(vid)
        ? nfc(candidate.spoken_ur || "")
        : isEnglishVoice(vid)
          ? nfc(candidate.spoken_en || "")
          : nfc(candidate.spoken_hi || "");
      if (explicitPhonetic) {
        return auditionWord({
          displayWord: candText,
          spokenOverride: explicitPhonetic,
          literalSpelling: false,
          voiceId: vid,
          chipEl,
          buttonEl,
          toastLabel: candText,
          candidateMeta: candidate,
        });
      }
    }

    const resolved = resolveCandidateSpoken(candidate, vid, { literalForSpelling: true });
    return auditionWord({
      displayWord: candText,
      spokenOverride: resolved.spoken || candText,
      literalSpelling: resolved.literalSpelling,
      voiceId: vid,
      chipEl,
      buttonEl,
      toastLabel: candText,
      candidateMeta: (candidate && typeof candidate === "object") ? candidate : null,
    });
  }

  // =========================================================================
  // 4. Wire UI Events & Export Public API (Legacy drawer dialogs removed cleanly)
  // =========================================================================
  function bindTrainerEvents() {
    // Rewrite Bar: "Listen" -> script-specific phonetic dictionary pronunciation
    const updateListenTooltip = () => {
      const btn = $("rewriteListenBtn");
      if (!btn) return;
      btn.title = listenSlowMode
        ? "Slow pronunciation active (-22%) — hear nuanced nuqta / aerab"
        : "Listen to spoken phonetic pronunciation (Shift-click for slow -22%)";
    };
    const refreshSpokenHint = () => {
      if (window.MehfilCrossSync && typeof window.MehfilCrossSync.updateSpokenHint === "function") {
        window.MehfilCrossSync.updateSpokenHint();
      }
    };
    const syncSlowBtnUi = () => {
      const slowBtn = $("rewriteListenSlowBtn");
      if (!slowBtn) return;
      slowBtn.setAttribute("aria-pressed", listenSlowMode ? "true" : "false");
      slowBtn.classList.toggle("is-active", listenSlowMode);
      updateListenTooltip();
    };
    const slowBtn = $("rewriteListenSlowBtn");
    if (slowBtn) {
      syncSlowBtnUi();
      slowBtn.addEventListener("mousedown", (e) => e.preventDefault());
      slowBtn.addEventListener("click", () => {
        listenSlowMode = !listenSlowMode;
        syncSlowBtnUi();
        if (activeListenInFlightKey) {
          cancelActiveAudition();
          const lBtn = $("rewriteListenBtn");
          if (lBtn) {
            lBtn.classList.remove("is-loading");
            lBtn.setAttribute("aria-busy", "false");
          }
        }
      });
    }
    const listenBtn = $("rewriteListenBtn");
    if (listenBtn) {
      updateListenTooltip();
      listenBtn.addEventListener("mousedown", (e) => e.preventDefault());
      listenBtn.addEventListener("click", async (ev) => {
        let ctx = window.MehfilCrossSync ? window.MehfilCrossSync.getActiveWordContext() : null;
        if ((!ctx || !ctx.word) && window.MehfilCrossSync && typeof window.MehfilCrossSync.refreshAndGetActiveWordContext === "function") {
          ctx = window.MehfilCrossSync.refreshAndGetActiveWordContext();
        }
        if (!ctx || !ctx.word) {
          if (typeof window.showErrorToast === "function") {
            window.showErrorToast("Place your cursor on a word in the editor first to listen.");
          }
          return;
        }
        const scriptMode = (ctx.el && ctx.el.id === "convertedUrduText")
          ? "urdu"
          : (ctx.el && ctx.el.id === "convertedHinglishText")
            ? "hinglish"
            : (ctx.lang || "auto");
        const activeVoiceId = getSelectedVoiceId();
        const lp = (window.MehfilCrossSync && typeof window.MehfilCrossSync.getActiveListenPayload === "function")
          ? (window.MehfilCrossSync.getActiveListenPayload() || {})
          : {};
        const targetWord = String(lp.word || ctx.word || "").trim();
        const useSlow = Boolean(listenSlowMode || (ev && ev.shiftKey));
        const poemOvMap = (window.__mehfilPoemOverrides && typeof window.__mehfilPoemOverrides === "object")
          ? window.__mehfilPoemOverrides
          : {};
        const poemMetaMap = (window.__mehfilPoemOverrideMeta && typeof window.__mehfilPoemOverrideMeta === "object")
          ? window.__mehfilPoemOverrideMeta
          : {};
        const poemOvList = (typeof window.getMehfilPoemOverridesList === "function")
          ? window.getMehfilPoemOverridesList()
          : Object.entries(poemOvMap).map(([k, v]) => (typeof v === "string" ? { word: k, spoken: v } : v)).filter(Boolean);
        const lexHash = String(window.__mehfilLexiconHash || "");
        const cacheKey = `${targetWord.toLowerCase()}|${scriptMode}|${activeVoiceId}|${useSlow ? "slow" : "norm"}|${lexHash}`;
        const localPoemOv = poemOvMap[targetWord] || poemOvList.find((o) => nfc(o?.word || "").toLowerCase() === targetWord.toLowerCase());
        const localPoemMeta = poemMetaMap[targetWord] || {};
        const overrideVal = String(
          (typeof localPoemOv === "string"
            ? localPoemOv
            : (scriptMode === "urdu" ? (localPoemOv?.spoken_ur || localPoemOv?.spoken) : (scriptMode === "hinglish" ? (localPoemOv?.spoken_en || localPoemOv?.spoken) : (localPoemOv?.spoken_hi || localPoemOv?.spoken))))
          || lp.spoken_override
          || ""
        ).trim();
        const inFlightKey = `${cacheKey}|${overrideVal}`;

        // Ignore duplicate clicks while the exact same word + mode request is already in flight
        if (activeListenInFlightKey && activeListenInFlightKey === inFlightKey && activeAuditionAbort) {
          return;
        }

        // Abort stale different-word/mode requests & synchronously unlock Web Audio / <audio> inside click gesture
        cancelActiveAudition();
        const reqSeq = activeAuditionReqSeq;
        const abortCtrl = typeof AbortController === "function" ? new AbortController() : null;
        activeAuditionAbort = abortCtrl;
        activeListenInFlightKey = inFlightKey;
        const audioCtx = _getOrUnlockListenAudioContext();
        const player = ensureUnlockedAuditionAudio();

        listenBtn.classList.add("is-loading");
        listenBtn.setAttribute("aria-busy", "true");
        try {
          if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("audition");
          let entry = _getCachedListenAudio(cacheKey, overrideVal);
          let meta;
          if (!entry) {
            const fetchOpts = {
              method: "POST",
              credentials: "same-origin",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                word: targetWord,
                script: scriptMode,
                voice_id: activeVoiceId,
                slow: useSlow,
                spoken_override: overrideVal,
                spoken_hi: (localPoemOv?.spoken_hi || localPoemMeta?.spoken_hi || lp.spoken_hi || ""),
                spoken_ur: (localPoemOv?.spoken_ur || localPoemMeta?.spoken_ur || lp.spoken_ur || ""),
                spoken_en: (localPoemOv?.spoken_en || localPoemMeta?.spoken_en || lp.spoken_en || ""),
                expected_lexicon_hash: lexHash || undefined,
                poem_overrides: poemOvList.length ? poemOvList : undefined,
              }),
            };
            if (abortCtrl) fetchOpts.signal = abortCtrl.signal;
            const res = await fetch("/api/dictionary/listen", fetchOpts);
            if (reqSeq !== activeAuditionReqSeq) return;
            const data = await res.json().catch(() => ({}));
            if (!res.ok || !data.audio_data_url) {
              throw new Error(data.detail || "Dictionary listen failed");
            }
            if (reqSeq !== activeAuditionReqSeq) return;
            meta = data;
            if (data.lexicon_hash) {
              if (typeof window.setMehfilLexiconHash === "function") {
                window.setMehfilLexiconHash(data.lexicon_hash);
              } else {
                window.__mehfilLexiconHash = String(data.lexicon_hash);
                safeStorageSet("mehfil_lexicon_hash", String(data.lexicon_hash));
              }
            }
            const rawBytes = _base64DataUrlToUint8Array(data.audio_data_url);
            let decodedBuffer = null;
            if (audioCtx && rawBytes && typeof audioCtx.decodeAudioData === "function") {
              try {
                decodedBuffer = await audioCtx.decodeAudioData(rawBytes.buffer.slice(0));
              } catch {
                decodedBuffer = null;
              }
              if (reqSeq !== activeAuditionReqSeq) return;
            }
            entry = {
              word: targetWord,
              spokenOverride: overrideVal,
              resolvedSpoken: String(meta.spoken_used || overrideVal || "").trim(),
              rawBytes,
              audioBuffer: decodedBuffer,
              dataUrl: data.audio_data_url,
              objectUrl: "",
              meta,
            };
            _setCachedListenAudio(cacheKey, entry);
          } else {
            meta = entry.meta || {};
          }

          const hintEl = $("rewriteSpokenHint");
          if (hintEl && meta.spoken_used) {
            hintEl.textContent = `Spoken as: ${meta.spoken_used}`;
            hintEl.classList.remove("hidden");
          }
          const played = await _playListenEntry({
            entry,
            audioCtx,
            fallbackPlayer: player,
            reqSeq,
          });
          if (!played || reqSeq !== activeAuditionReqSeq) return;
          try {
            document.dispatchEvent(new CustomEvent("mehfil:audition-played", {
              detail: {
                word: targetWord,
                display_word: meta.display_word || lp.display_word || ctx.word,
                spoken_used: meta.spoken_used || overrideVal || "",
                spoken_hi: meta.spoken_hi || lp.spoken_hi || "",
                spoken_ur: meta.spoken_ur || lp.spoken_ur || "",
                spoken_en: meta.spoken_en || lp.spoken_en || "",
                ipa: String(lp.ipa || ""),
                script: scriptMode,
                voice_id: activeVoiceId,
                tts_engine: meta.tts_engine || "",
              },
            }));
          } catch {}
        } catch (err) {
          if (err && err.name === "AbortError") return;
          const isAutoplayBlocked = Boolean(
            err && (err.name === "NotAllowedError" || /notallowed|gesture|autoplay/i.test(String(err.message || "")))
          );
          if (typeof window.showErrorToast === "function") {
            window.showErrorToast(
              isAutoplayBlocked
                ? "Tap Listen once more to play"
                : (err?.message || "Could not play dictionary pronunciation.")
            );
          }
        } finally {
          if (activeAuditionAbort === abortCtrl) activeAuditionAbort = null;
          if (reqSeq === activeAuditionReqSeq) {
            activeListenInFlightKey = "";
            listenBtn.classList.remove("is-loading");
            listenBtn.setAttribute("aria-busy", "false");
          }
        }
      });
    }

    // Update Listen tooltip & spoken hint whenever voice or tempo changes
    $("voiceQuickSelect")?.addEventListener("change", () => {
      updateListenTooltip();
      refreshSpokenHint();
    });
    document.addEventListener("mehfil:voicechange", () => {
      updateListenTooltip();
      refreshSpokenHint();
    });
    document.addEventListener("mehfil:tempochange", () => {
      updateListenTooltip();
    });
  }

  function mergeSyncedEntries(entries) {
    if (!Array.isArray(entries) || !entries.length) return;
    const cur = _readSyncedDictEntries();
    const byWord = new Map();
    cur.forEach((item) => {
      if (item && typeof item === "object") {
        const k = String(item.word || item.display || item.hindi || "").trim().toLowerCase();
        if (k) byWord.set(k, item);
      }
    });
    entries.forEach((item) => {
      if (item && typeof item === "object") {
        const k = String(item.word || item.display || item.hindi || "").trim().toLowerCase();
        if (k) byWord.set(k, { ...byWord.get(k), ...item });
      }
    });
    safeStorageSet(SYNCED_DICT_STORAGE_KEY, JSON.stringify(Array.from(byWord.values()).slice(-300)));
  }

  window.MehfilPronunciationEngine = {
    applyPronunciationRules,
    generateSmartPhoneticChips,
    buildBuiltInReferenceModes,
    getActivePronunciationLexicon,
    mergeSyncedEntries,
    openTeachDrawer: () => {},
    closeTeachDrawer: () => {},
    openPronunciationBank: () => {},
    auditionWord,
    auditionCandidate,
    playCalibrationTest: () => {},
    cancelActiveAudition,
    invalidateListenAudioCache,
    startSpeakToTeach: () => {},
    stopSpeakToTeach: () => {},
  };

  document.addEventListener("DOMContentLoaded", () => {
    bindTrainerEvents();
  });
})();
