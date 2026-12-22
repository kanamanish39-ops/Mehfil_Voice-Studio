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

  const VALID_TTS_MODES = ["nuqta", "syllable_break", "ipa", "soft_breath"];
  const TRAILING_PUNCT_RE = /^\s*[।॥,.?!;:—–\-،؛۔؟]/;
  let teachActiveWord = "";
  let teachActiveCtx = null;
  let teachScope = "all"; // "all" | "voice"
  let teachMode = "nuqta"; // "nuqta" | "syllable_break" | "ipa" | "soft_breath"
  let auditionAudio = null;
  let activeAuditionReqSeq = 0;
  let activeAuditionAbort = null;
  let activeAuditionChipEl = null;
  let activeRefReqSeq = 0;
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
      syllableBreakFallback: e.syllableBreakFallback || "",
      ipa: e.ipa || "",
      softBreathAfter: Boolean(e.softBreathAfter),
      pronunciationMode: e.pronunciationMode || "nuqta",
      perVoiceOverrides: e.perVoiceOverrides || {},
      perVoiceModes: e.perVoiceModes || {},
      pronunciationTaught: Boolean(e.pronunciationTaught),
      aliases: Array.isArray(e.aliases) ? e.aliases : [],
      updatedAt: e.updatedAt || Date.now(),
    }));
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
      if (window.MehfilAudioBus && typeof window.MehfilAudioBus.stopAll === "function") {
        window.MehfilAudioBus.stopAll("audition");
      }
      await player.play();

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

  function auditionCandidate({ candidate, chipEl = null, buttonEl = null }) {
    if (!candidate) return null;
    const vid = getSelectedVoiceId();
    const candText = nfc(typeof candidate === "string" ? candidate : candidate.text);
    if (!candText) return null;

    const resolved = resolveCandidateSpoken(candidate, vid, { literalForSpelling: true });
    return auditionWord({
      displayWord: candText,
      spokenOverride: resolved.spoken || candText,
      literalSpelling: resolved.literalSpelling,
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

  function updateTeachModeUI() {
    const map = [
      ["teachModeNuqtaBtn", "nuqta"],
      ["teachModeSyllableBtn", "syllable_break"],
      ["teachModeIpaBtn", "ipa"],
      ["teachModeBreathBtn", "soft_breath"],
    ];
    map.forEach(([id, modeVal]) => {
      const btn = $(id);
      if (btn) btn.setAttribute("aria-pressed", teachMode === modeVal ? "true" : "false");
    });
  }

  function renderPoetryStorytellerReference(word) {
    const linkEl = $("teachHowToPronounceLink");
    const metaEl = $("teachRefMeta");
    const remoteListEl = $("teachRefRemoteList");
    const modesWrap = $("teachRefModeCards");

    const seed = typeof window.findPoeticPronunciationSeed === "function"
      ? window.findPoeticPronunciationSeed(word)
      : null;
    const lookupWord = (seed && seed.displayHindi) || word;
    const refUrl = `https://www.howtopronounce.com/hindi/${encodeURIComponent(lookupWord)}`;

    if (linkEl) {
      linkEl.href = refUrl;
      linkEl.textContent = "↗ Open in HowToPronounce (Hindi)";
    }
    if (metaEl) {
      metaEl.textContent = "Poetry / Storyteller styles only";
    }
    if (remoteListEl) {
      if (typeof remoteListEl.replaceChildren === "function") remoteListEl.replaceChildren();
      else remoteListEl.innerHTML = "";
      remoteListEl.classList.add("hidden");
    }

    const renderModeCards = (modes) => {
      if (!modesWrap) return;
      if (typeof modesWrap.replaceChildren === "function") modesWrap.replaceChildren();
      else modesWrap.innerHTML = "";
      modes.forEach((m) => {
        const card = document.createElement("div");
        card.className = `teach-ref-mode-card ${teachMode === m.mode ? "is-selected" : ""}`;

        const top = document.createElement("div");
        top.className = "flex items-center justify-between gap-1.5";
        const lbl = document.createElement("span");
        lbl.className = "text-[10px] font-mono font-bold text-[#6D260C]";
        lbl.textContent = m.label;
        const val = document.createElement("span");
        val.className = "poetry-font font-bold text-sm text-[#2B1B11]";
        val.textContent = m.mode === "ipa" && m.ipa ? `/${m.ipa}/` : (m.previewText || m.spokenHindi);
        top.appendChild(lbl);
        top.appendChild(val);

        const acts = document.createElement("div");
        acts.className = "flex items-center gap-1 mt-1";

        const playBtn = document.createElement("button");
        playBtn.type = "button";
        playBtn.className = "teach-ref-btn";
        playBtn.textContent = "🔊 Play";
        playBtn.addEventListener("click", () => {
          auditionWord({
            displayWord: word,
            spokenOverride: m.previewText || m.spokenHindi,
            pronunciationMode: m.mode,
            voiceId: getSelectedVoiceId(),
            buttonEl: playBtn,
            chipEl: card,
            toastLabel: `${m.label}: ${m.previewText || m.spokenHindi}`,
          });
        });

        const useBtn = document.createElement("button");
        useBtn.type = "button";
        useBtn.className = "teach-ref-btn teach-ref-btn--use";
        useBtn.textContent = "✓ Use This Mode";
        useBtn.addEventListener("click", () => {
          teachMode = m.mode;
          updateTeachModeUI();
          const inp = $("teachSpokenInput");
          if (inp) inp.value = m.spokenHindi;
          saveTaughtPronunciation({
            modeOverride: m.mode,
            spokenOverride: m.spokenHindi,
            syllableBreakFallback: m.mode === "syllable_break" ? m.spokenHindi : ((seed && seed.syllableBreakFallback) || ""),
            ipa: m.ipa || ((seed && seed.ipa) || ""),
            softBreathAfter: Boolean(m.softBreathAfter || m.mode === "soft_breath"),
          });
          renderModeCards(modes);
        });

        acts.appendChild(playBtn);
        acts.appendChild(useBtn);
        card.appendChild(top);
        card.appendChild(acts);
        modesWrap.appendChild(card);
      });
    };

    const builtInModes = buildBuiltInReferenceModes(word);
    renderModeCards(builtInModes);

    // Non-blocking lookup against owner-protected /api/pronunciation/reference (graceful fallback if 401/403/Cloudflare)
    const reqSeq = ++activeRefReqSeq;
    fetch(`/api/pronunciation/reference?word=${encodeURIComponent(lookupWord)}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!data || reqSeq !== activeRefReqSeq) return;
        if (linkEl && data.referenceUrl) linkEl.href = data.referenceUrl;
        if (Array.isArray(data.auditionModes) && data.auditionModes.length) {
          renderModeCards(data.auditionModes);
        }
        if (remoteListEl && Array.isArray(data.curatedEntries) && data.curatedEntries.length) {
          if (typeof remoteListEl.replaceChildren === "function") remoteListEl.replaceChildren();
          else remoteListEl.innerHTML = "";
          data.curatedEntries.slice(0, 4).forEach((clip, idx) => {
            const cBtn = document.createElement("a");
            cBtn.href = clip.audioUrl;
            cBtn.target = "_blank";
            cBtn.rel = "noopener noreferrer";
            cBtn.className = "teach-ref-btn";
            cBtn.textContent = `🎧 ${clip.style} #${idx + 1}`;
            remoteListEl.appendChild(cBtn);
          });
          remoteListEl.classList.remove("hidden");
          if (metaEl) metaEl.textContent = `${data.curatedEntries.length} Poetry/Storyteller clip(s) found`;
        } else if (metaEl) {
          metaEl.textContent = "Poetry / Storyteller modes ready (or open HowToPronounce)";
        }
      })
      .catch(() => {});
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
      : { spoken: word, mode: "nuqta", source: "display", entry: null };

    // Default to voice-specific scope if this voice already has an explicit per-voice override
    teachScope = resolved.source === "per_voice_override" ? "voice" : "all";
    teachMode = VALID_TTS_MODES.includes(resolved.mode) ? resolved.mode : "nuqta";
    updateScopeUI();
    updateTeachModeUI();

    const dispEl = $("teachDisplayWord");
    if (dispEl) dispEl.textContent = word;

    const inp = $("teachSpokenInput");
    if (inp) {
      inp.value = resolved.spoken || word;
    }

    renderSmartChips(word);
    renderPoetryStorytellerReference(word);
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

  async function saveTaughtPronunciation(opts = {}) {
    const disp = nfc(teachActiveWord || ($("teachDisplayWord") ? $("teachDisplayWord").textContent : ""));
    const inp = $("teachSpokenInput");
    const spoken = nfc(opts.spokenOverride || (inp ? inp.value : ""));
    const modeToSave = VALID_TTS_MODES.includes(opts.modeOverride) ? opts.modeOverride : teachMode;
    if (!disp || !spoken) {
      setTeachStatus("Enter how the voice agent should pronounce this word.", true);
      return;
    }
    const vid = getSelectedVoiceId();
    const seed = typeof window.findPoeticPronunciationSeed === "function"
      ? window.findPoeticPronunciationSeed(disp)
      : null;

    if (window.MehfilCrossSync && typeof window.MehfilCrossSync.teachPronunciation === "function") {
      window.MehfilCrossSync.teachPronunciation({
        displayWord: disp,
        spokenHindi: spoken,
        voiceId: vid,
        scope: teachScope,
        mode: modeToSave,
        syllableBreakFallback: opts.syllableBreakFallback || (modeToSave === "syllable_break" ? spoken : (seed && seed.syllableBreakFallback) || ""),
        ipa: opts.ipa || (seed && seed.ipa) || "",
        softBreathAfter: Boolean(opts.softBreathAfter || modeToSave === "soft_breath"),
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

    const modeLabel = modeToSave === "syllable_break"
      ? "Syllable-Break"
      : (modeToSave === "ipa" ? "IPA Lock" : (modeToSave === "soft_breath" ? "Soft Breath" : "Nuqta"));
    const scopeMsg = teachScope === "voice"
      ? `${getSelectedVoiceLabel()} learned (${modeLabel}): ${disp} → ${spoken}`
      : `Voice agents learned (${modeLabel}): ${disp} → ${spoken}`;
    setTeachStatus(scopeMsg, false);

    if (typeof window.showFavToast === "function") {
      window.showFavToast(scopeMsg, true);
    }
    renderPronunciationBankList();
  }

  function renderCalibrationCard() {
    const paraEl = $("calParagraphText");
    const pillsWrap = $("calPhonemePills");
    const calText = window.MEHFIL_MASTER_CALIBRATION_TEXT || "";
    if (paraEl && calText) paraEl.textContent = calText;
    if (pillsWrap && Array.isArray(window.MEHFIL_CALIBRATION_PHONEMES)) {
      if (typeof pillsWrap.replaceChildren === "function") pillsWrap.replaceChildren();
      else pillsWrap.innerHTML = "";
      window.MEHFIL_CALIBRATION_PHONEMES.forEach((ph) => {
        const pill = document.createElement("span");
        pill.className = "cal-phoneme-pill";
        pill.title = ph.hint || ph.label;
        pill.textContent = `✓ ${ph.label}`;
        pillsWrap.appendChild(pill);
      });
    }
  }

  async function playCalibrationTest(isRawBaseline, buttonEl) {
    const calText = window.MEHFIL_MASTER_CALIBRATION_TEXT || "";
    if (!calText) return null;
    const statusEl = $("calStatusText");
    const vName = getSelectedVoiceLabel();
    if (statusEl) {
      statusEl.textContent = isRawBaseline
        ? `Synthesizing Raw un-trained baseline in ${vName}...`
        : `Synthesizing Trained (Nuqta + IPA + Soft Pauses) in ${vName}...`;
      statusEl.classList.remove("hidden");
    }
    const res = await auditionWord({
      displayWord: calText,
      spokenOverride: "",
      voiceId: getSelectedVoiceId(),
      buttonEl,
      rawBaseline: Boolean(isRawBaseline),
      toastLabel: isRawBaseline ? "Calibration Raw Baseline" : "Calibration Trained",
    });
    if (statusEl) {
      statusEl.textContent = res
        ? (isRawBaseline
            ? `▶ Playing Raw (Un-trained Baseline) in ${vName}`
            : `▶ Playing Trained (Nuqta + IPA + Soft Pauses) in ${vName}`)
        : "Calibration preview unavailable right now.";
    }
    return res;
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
      const itemMode = item.pronunciationMode || "nuqta";
      const modeBadge = document.createElement("span");
      modeBadge.className = "pron-mode-badge";
      modeBadge.textContent = itemMode === "syllable_break"
        ? "Syllable-Break"
        : (itemMode === "ipa" ? `IPA${item.ipa ? ` /${item.ipa}/` : ""}` : (itemMode === "soft_breath" ? "Soft Breath" : "Nuqta"));
      metaLine.appendChild(modeBadge);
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

  let coachAudioPlayer = null;
  let coachStateCache = null;

  function setCoachStatus(msg, isErr) {
    const el = $("coachStatusMsg");
    if (!el) return;
    if (!msg) {
      el.classList.add("hidden");
      el.textContent = "";
      return;
    }
    el.textContent = String(msg);
    el.className = `text-[11px] font-mono m-0 ${isErr ? "text-[#9A3412] font-bold" : "text-[#6D260C]"}`;
    el.classList.remove("hidden");
  }

  function stopCoachPreview() {
    if (coachAudioPlayer && !coachAudioPlayer.paused) {
      try { coachAudioPlayer.pause(); } catch {}
    }
  }

  function playCoachPreviewClip(url) {
    if (!url) return;
    try {
      if (coachAudioPlayer) {
        coachAudioPlayer.pause();
      } else {
        coachAudioPlayer = new Audio();
        coachAudioPlayer.playsInline = true;
        if (typeof coachAudioPlayer.setAttribute === "function") {
          coachAudioPlayer.setAttribute("playsinline", "");
        }
        coachAudioPlayer.preload = "auto";
      }
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("coach-ab");
      coachAudioPlayer.src = `${url}${url.includes("?") ? "&" : "?"}t=${Date.now()}`;
      coachAudioPlayer.play().catch(() => {});
    } catch {}
  }

  function renderGeminiCoachPanel(data) {
    const drawer = $("geminiCoachDrawer");
    if (!drawer) return;
    drawer.classList.remove("hidden");
    coachStateCache = data;

    const badges = $("coachStatusBadges");
    if (badges) {
      const modelTxt = Array.isArray(data.coach_models) && data.coach_models.length ? data.coach_models[0] : "gemini";
      const lockedTotal = Object.values(data.locked_rules_summary || {}).reduce((a, b) => a + (Number(b) || 0), 0);
      badges.textContent = `${data.gemini_configured ? "Gemini Ready" : "Offline/Fallback"} · ${modelTxt} · ${lockedTotal} locked`;
    }

    const dailyEl = $("coachDailySkillsStatus");
    if (dailyEl) {
      const ds = data.daily_skills || {};
      const synced = ds.last_updated_ist || "Not synced yet";
      const sCount = Number(ds.skills_count || 0);
      const pCount = Number(ds.pending_count || 0);
      dailyEl.textContent = `Daily Skills · Last synced: ${synced} · ${sCount} active skill${sCount === 1 ? "" : "s"} · ${pCount} pending candidate${pCount === 1 ? "" : "s"}`;
    }

    const styleSel = $("coachRecitorStyleSelect");
    if (styleSel && Array.isArray(data.recitor_profiles)) {
      const prevStyle = data.active_recitor_style || styleSel.value || "auto";
      styleSel.replaceChildren();
      const autoOpt = document.createElement("option");
      autoOpt.value = "auto";
      autoOpt.textContent = "Auto (Best-Fit)";
      styleSel.appendChild(autoOpt);
      data.recitor_profiles.forEach((p) => {
        if (!p || !p.profile_id) return;
        const opt = document.createElement("option");
        opt.value = p.profile_id;
        opt.textContent = p.display_name || p.profile_id;
        styleSel.appendChild(opt);
      });
      styleSel.value = Array.from(styleSel.options).some((o) => o.value === prevStyle) ? prevStyle : "auto";
    }

    const roNote = $("coachReadonlyNote");
    if (roNote) roNote.classList.toggle("hidden", !data.readonly_fs);

    const pendingQueue = $("coachPendingQueue");
    if (pendingQueue) {
      pendingQueue.replaceChildren();
      const items = Array.isArray(data.pending_fixes) ? data.pending_fixes : [];
      if (!items.length) {
        const empty = document.createElement("div");
        empty.className = "text-[11px] font-mono text-[#785D46] italic py-1";
        empty.textContent = "No pending Gemini pronunciation fixes in queue.";
        pendingQueue.appendChild(empty);
      } else {
        items.forEach((it) => {
          const card = document.createElement("div");
          card.className = "coach-pending-item";

          const top = document.createElement("div");
          top.className = "flex items-center justify-between gap-2 flex-wrap text-xs font-mono";
          const title = document.createElement("span");
          title.className = "font-bold text-[#2B1B11]";
          title.textContent = `${it.word} → ${it.suggested_override || it.word}`;
          const scoreMeta = document.createElement("span");
          scoreMeta.className = "text-[10px] text-[#6D260C]";
          scoreMeta.textContent = `${it.engine_group || "hi-IN"} · ${it.before_score ?? "?"}→${it.after_score ?? "?"}/10 · ${it.suggested_fix_mode || "nuqta"}`;
          top.append(title, scoreMeta);
          card.appendChild(top);

          if (it.heard_as || it.needs_human_ear_check) {
            const sub = document.createElement("div");
            sub.className = "text-[10px] font-mono text-[#785D46] flex items-center gap-2 flex-wrap";
            if (it.heard_as) {
              const hs = document.createElement("span");
              hs.textContent = `Heard: ${it.heard_as} (${it.error_type || "ok"})`;
              sub.appendChild(hs);
            }
            if (it.needs_human_ear_check) {
              const warn = document.createElement("span");
              warn.className = "px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 font-bold";
              warn.textContent = "⚠️ Human Ear Check";
              sub.appendChild(warn);
            }
            card.appendChild(sub);
          }

          const actions = document.createElement("div");
          actions.className = "flex items-center gap-1.5 flex-wrap";

          if (it.raw_preview_url) {
            const rawBtn = document.createElement("button");
            rawBtn.type = "button";
            rawBtn.className = "coach-mini-btn";
            rawBtn.textContent = "▶ Listen Raw";
            rawBtn.addEventListener("click", () => playCoachPreviewClip(it.raw_preview_url));
            actions.appendChild(rawBtn);
          }
          if (it.coached_preview_url) {
            const coBtn = document.createElement("button");
            coBtn.type = "button";
            coBtn.className = "coach-mini-btn";
            coBtn.textContent = "▶ Listen Coached";
            coBtn.addEventListener("click", () => playCoachPreviewClip(it.coached_preview_url));
            actions.appendChild(coBtn);
          }

          const appBtn = document.createElement("button");
          appBtn.type = "button";
          appBtn.className = "coach-mini-btn coach-mini-btn--lock";
          appBtn.textContent = "✓ Approve & Lock";
          appBtn.disabled = Boolean(data.readonly_fs);
          appBtn.addEventListener("click", async () => {
            try {
              setCoachStatus("Locking pronunciation rule...", false);
              const r = await fetch("/api/coach/pronunciation/approve", {
                method: "POST",
                credentials: "same-origin",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ fix_id: it.fix_id }),
              });
              const d = await r.json().catch(() => ({}));
              if (!r.ok) throw new Error(d.detail || `Approve failed (HTTP ${r.status})`);
              setCoachStatus(`Locked ${it.word} for ${it.engine_group}.`, false);
              await refreshGeminiCoachPanel();
            } catch (err) {
              setCoachStatus(err.message || "Could not approve fix.", true);
            }
          });

          const disBtn = document.createElement("button");
          disBtn.type = "button";
          disBtn.className = "coach-mini-btn";
          disBtn.textContent = "✕ Dismiss";
          disBtn.disabled = Boolean(data.readonly_fs);
          disBtn.addEventListener("click", async () => {
            try {
              const r = await fetch("/api/coach/pronunciation/dismiss", {
                method: "POST",
                credentials: "same-origin",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ fix_id: it.fix_id }),
              });
              const d = await r.json().catch(() => ({}));
              if (!r.ok) throw new Error(d.detail || `Dismiss failed (HTTP ${r.status})`);
              await refreshGeminiCoachPanel();
            } catch (err) {
              setCoachStatus(err.message || "Could not dismiss fix.", true);
            }
          });

          actions.append(appBtn, disBtn);
          card.appendChild(actions);
          pendingQueue.appendChild(card);
        });
      }
    }

    const calWrap = $("coachCalibratedBadges");
    if (calWrap) {
      calWrap.replaceChildren();
      const cals = data.emotion_calibrations || {};
      const pills = [];
      Object.entries(cals).forEach(([eg, moodMap]) => {
        Object.entries(moodMap || {}).forEach(([mk, rec]) => {
          pills.push(`${eg}/${mk} (${rec?.baseline_score ?? "?"}→${rec?.calibrated_score ?? "?"})`);
        });
      });
      if (!pills.length) {
        const b = document.createElement("span");
        b.className = "italic text-[#785D46]";
        b.textContent = "All moods at locked factory baseline (no overlay active).";
        calWrap.appendChild(b);
      } else {
        pills.forEach((pText) => {
          const badge = document.createElement("span");
          badge.className = "px-2 py-0.5 rounded bg-[#FFFDF8] border border-[#C9A370]";
          badge.textContent = pText;
          calWrap.appendChild(badge);
        });
      }
    }
  }

  async function refreshGeminiCoachPanel() {
    const drawer = $("geminiCoachDrawer");
    if (!drawer) return;
    try {
      const res = await fetch("/api/coach/status", { credentials: "same-origin" });
      if (!res.ok) {
        drawer.classList.add("hidden");
        return;
      }
      const data = await res.json().catch(() => null);
      if (data && data.ok) {
        renderGeminiCoachPanel(data);
      } else {
        drawer.classList.add("hidden");
      }
    } catch {
      drawer.classList.add("hidden");
    }
  }

  function openPronunciationBank() {
    const dlg = $("pronunciationBankDialog");
    if (!dlg) return;
    renderPronunciationBankList();
    refreshGeminiCoachPanel();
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
    setTimeout(() => URL.revokeObjectURL(url), 60000);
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
    // Predictive Bar: "Listen" (keep textarea focus on mousedown; faithful to literal spelling & active Tempo)
    const updateListenTooltip = () => {
      const btn = $("predictListenBtn");
      if (!btn) return;
      const { speed } = getSelectedSpeedPitch();
      btn.title = `Hear active word in ${getSelectedVoiceLabel()} at ${speed.toFixed(2)}x tempo`;
    };
    const listenBtn = $("predictListenBtn");
    if (listenBtn) {
      updateListenTooltip();
      listenBtn.addEventListener("mousedown", (e) => e.preventDefault());
      listenBtn.addEventListener("click", () => {
        const ctx = window.MehfilCrossSync ? window.MehfilCrossSync.getActiveWordContext() : null;
        if (!ctx || !ctx.word) return;
        const vid = getSelectedVoiceId();
        const resolved = resolveCandidateSpoken(ctx.word, vid, { literalForSpelling: true });
        auditionWord({
          displayWord: ctx.word,
          spokenOverride: resolved.spoken || ctx.word,
          literalSpelling: resolved.literalSpelling,
          voiceId: vid,
          buttonEl: listenBtn,
          toastLabel: ctx.word,
        });
      });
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
    [
      ["teachModeNuqtaBtn", "nuqta"],
      ["teachModeSyllableBtn", "syllable_break"],
      ["teachModeIpaBtn", "ipa"],
      ["teachModeBreathBtn", "soft_breath"],
    ].forEach(([btnId, mVal]) => {
      $(btnId)?.addEventListener("click", () => {
        teachMode = mVal;
        updateTeachModeUI();
        const seed = typeof window.findPoeticPronunciationSeed === "function"
          ? window.findPoeticPronunciationSeed(teachActiveWord)
          : null;
        const inp = $("teachSpokenInput");
        if (inp) {
          if (mVal === "syllable_break") {
            inp.value = (seed && seed.syllableBreakFallback) || autoSyllableBreak(inp.value || teachActiveWord);
          } else if (seed && seed.spokenHindi) {
            inp.value = seed.spokenHindi;
          }
        }
      });
    });
    $("teachTestWordBtn")?.addEventListener("click", () => {
      const inp = $("teachSpokenInput");
      const proposed = nfc(inp ? inp.value : "");
      if (!proposed) {
        setTeachStatus("Enter a spoken form to test first.", true);
        return;
      }
      auditionWord({
        displayWord: teachActiveWord || proposed,
        spokenOverride: teachMode === "soft_breath" && !TRAILING_PUNCT_RE.test(proposed.slice(-1)) ? `${proposed},` : proposed,
        pronunciationMode: teachMode,
        voiceId: getSelectedVoiceId(),
        buttonEl: $("teachTestWordBtn"),
      });
    });
    $("teachSaveBtn")?.addEventListener("click", () => saveTaughtPronunciation());

    // Master Calibration Test buttons inside Pronunciation Bank
    $("calPlayTrainedBtn")?.addEventListener("click", (e) => playCalibrationTest(false, e.currentTarget));
    $("calPlayRawBtn")?.addEventListener("click", (e) => playCalibrationTest(true, e.currentTarget));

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

    // Update voice label & Listen tooltip whenever voice or tempo changes
    $("voiceQuickSelect")?.addEventListener("change", () => {
      updateScopeUI();
      updateListenTooltip();
    });
    $("voiceSelect")?.addEventListener("change", () => {
      updateScopeUI();
      updateListenTooltip();
    });
    document.addEventListener("mehfil:voicechange", () => {
      updateScopeUI();
      updateListenTooltip();
    });
    document.addEventListener("mehfil:tempochange", () => {
      updateListenTooltip();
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

    // Owner-Only Gemini Coach Actions
    $("coachRecitorStyleSelect")?.addEventListener("change", async (ev) => {
      const val = String(ev?.target?.value || "auto").trim() || "auto";
      try {
        const res = await fetch("/api/coach/style", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reciter_style: val }),
        });
        const d = await res.json().catch(() => ({}));
        if (res.ok && d.ok) {
          setCoachStatus(`Recitor Style set to: ${d.active_recitor_style || val}`, false);
        }
      } catch {}
    });

    $("coachScriptBatchBtn")?.addEventListener("click", async () => {
      const btn = $("coachScriptBatchBtn");
      const rawText = ($("rawInput")?.value || "").trim();
      if (!rawText) {
        setCoachStatus("Write or paste your poem/story first so Gemini Coach can inspect unseen words.", true);
        return;
      }
      const voiceId = getSelectedVoiceId();
      const reciterStyle = String($("coachRecitorStyleSelect")?.value || "auto").trim() || "auto";
      if (btn) btn.disabled = true;
      setCoachStatus("Auditing unseen words in active script via Gemini Coach...", false);
      try {
        const res = await fetch("/api/coach/pronunciation/batch", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: rawText, voice_id: voiceId, reciter_style: reciterStyle, max_rounds: 2 }),
        });
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.detail || `Coach audit failed (HTTP ${res.status})`);
        const rName = d.recitor_profile?.display_name ? ` (${d.recitor_profile.display_name})` : "";
        setCoachStatus(`Audited ${d.words_audited || 0} word(s)${rName} · staged ${d.staged_count || 0} suggestion(s).`, false);
        await refreshGeminiCoachPanel();
      } catch (err) {
        setCoachStatus(err.message || "Coach batch failed.", true);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    $("coachCalibrateMoodBtn")?.addEventListener("click", async () => {
      const btn = $("coachCalibrateMoodBtn");
      const moodKey = ($("emotionSelect")?.value || "neutral").trim();
      const voiceId = getSelectedVoiceId();
      const reciterStyle = String($("coachRecitorStyleSelect")?.value || "auto").trim() || "auto";
      if (btn) btn.disabled = true;
      setCoachStatus(`Calibrating '${moodKey}' mood via Gemini Audio Judge...`, false);
      try {
        const res = await fetch("/api/coach/emotion/calibrate", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mood_key: moodKey, voice_id: voiceId, reciter_style: reciterStyle, max_rounds: 2 }),
        });
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.detail || `Calibration failed (HTTP ${res.status})`);
        setCoachStatus(
          d.improved
            ? `Calibrated ${d.mood_key} (${d.baseline_score} → ${d.calibrated_score}).`
            : `Checked ${d.mood_key}: baseline (${d.baseline_score}) already optimal.`,
          false
        );
        await refreshGeminiCoachPanel();
      } catch (err) {
        setCoachStatus(err.message || "Calibration failed.", true);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    $("coachResetMoodBtn")?.addEventListener("click", async () => {
      const btn = $("coachResetMoodBtn");
      const moodKey = ($("emotionSelect")?.value || "neutral").trim();
      if (btn) btn.disabled = true;
      setCoachStatus(`Resetting '${moodKey}' mood calibration to factory baseline...`, false);
      try {
        const res = await fetch("/api/coach/emotion/reset", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mood_key: moodKey }),
        });
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.detail || `Reset failed (HTTP ${res.status})`);
        setCoachStatus(`Reset ${moodKey} to factory baseline (${d.removed || 0} overlay removed).`, false);
        await refreshGeminiCoachPanel();
      } catch (err) {
        setCoachStatus(err.message || "Reset failed.", true);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    // Keep Bank count badge & live Teach drawer synced with active word / lexicon changes
    document.addEventListener("mehfil:lexiconchange", () => {
      renderPronunciationBankList();
    });
  }

  window.MehfilPronunciationEngine = {
    applyPronunciationRules,
    generateSmartPhoneticChips,
    buildBuiltInReferenceModes,
    getActivePronunciationLexicon,
    openTeachDrawer,
    closeTeachDrawer,
    openPronunciationBank,
    auditionWord,
    auditionCandidate,
    playCalibrationTest,
    cancelActiveAudition,
    stopCoachPreview,
    startSpeakToTeach,
    stopSpeakToTeach,
  };

  document.addEventListener("DOMContentLoaded", () => {
    renderCalibrationCard();
    bindTrainerEvents();
    renderPronunciationBankList();
  });
})();
