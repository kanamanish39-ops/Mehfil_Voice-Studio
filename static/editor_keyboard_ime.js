/* ==========================================================================
   Mehfil Voice Studio — Unified Script Switcher, Hindi/Urdu Virtual Keyboard,
   Cross-Sync Spelling Lexicon ({hinglish, hindi, urdu}) & Cursor Predictions
   ========================================================================== */
(function () {
  "use strict";

  const LEXICON_STORAGE_KEY = "mehfil_cross_sync_lexicon_v1";
  const $ = (id) => document.getElementById(id);

  // Curated baseline poetic/nuqta triplets (always merged with user-learned entries)
  const SEED_TRIPLETS = [
    { hinglish: "khamoshi", hindi: "ख़ामोशी", urdu: "خاموشی" },
    { hinglish: "ghazal", hindi: "ग़ज़ल", urdu: "غزل" },
    { hinglish: "waqt", hindi: "वक़्त", urdu: "وقت" },
    { hinglish: "zindagi", hindi: "ज़िंदगी", urdu: "زندگی" },
    { hinglish: "intezaar", hindi: "इंतज़ार", urdu: "انتظار" },
    { hinglish: "wafa", hindi: "वफ़ा", urdu: "وفا" },
    { hinglish: "khud", hindi: "ख़ुद", urdu: "خود" },
    { hinglish: "khaas", hindi: "ख़ास", urdu: "خاص" },
    { hinglish: "aaine", hindi: "आइने", urdu: "آئینے" },
    { hinglish: "aayine", hindi: "आइने", urdu: "آئینے" },
    { hinglish: "chhupna", hindi: "छुपना", urdu: "چھپنا" },
    { hinglish: "chupna", hindi: "छुपना", urdu: "چھپنا" },
    { hinglish: "chhupi", hindi: "छुपी", urdu: "چھپی" },
    { hinglish: "mohabbat", hindi: "मोहब्बत", urdu: "محبت" },
    { hinglish: "ishq", hindi: "इश्क़", urdu: "عشق" },
    { hinglish: "dard", hindi: "दर्द", urdu: "درد" },
    { hinglish: "gham", hindi: "ग़म", urdu: "غم" },
    { hinglish: "raaz", hindi: "राज़", urdu: "راز" },
    { hinglish: "mehfil", hindi: "महफ़िल", urdu: "محفل" },
    { hinglish: "nazar", hindi: "नज़र", urdu: "نظر" },
    { hinglish: "khwab", hindi: "ख़्वाब", urdu: "خواب" },
    { hinglish: "sukoon", hindi: "सुकून", urdu: "سکون" },
    { hinglish: "yaad", hindi: "याद", urdu: "یاد" },
    { hinglish: "dil", hindi: "दिल", urdu: "دل" },
    { hinglish: "raat", hindi: "रात", urdu: "رات" },
    { hinglish: "shab", hindi: "शब", urdu: "شب" },
    { hinglish: "husn", hindi: "हुस्न", urdu: "حسن" },
    { hinglish: "alfaaz", hindi: "अल्फ़ाज़", urdu: "الفاظ" },
    { hinglish: "fursat", hindi: "फ़ुर्सत", urdu: "فرصت" },
    { hinglish: "qareeb", hindi: "क़रीब", urdu: "قریب" },
    { hinglish: "khuda", hindi: "ख़ुदा", urdu: "خدا" },
    { hinglish: "zikr", hindi: "ज़िक्र", urdu: "ذکر" },
    { hinglish: "zaroor", hindi: "ज़रूर", urdu: "ضرور" },
    { hinglish: "dastoor", hindi: "दस्तूर", urdu: "دستور" },
    { hinglish: "ghuroor", hindi: "ग़ुरूर", urdu: "غرور" },
    { hinglish: "zidd", hindi: "ज़िद्द", urdu: "ضد" },
    { hinglish: "jigar", hindi: "जिगर", urdu: "جگر" },
    { hinglish: "tanhai", hindi: "तन्हाई", urdu: "تنہائی" },
    { hinglish: "guzarish", hindi: "गुज़ारिश", urdu: "گزارش" },
    { hinglish: "faqat", hindi: "फ़क़त", urdu: "فقط" },
    { hinglish: "nazm", hindi: "नज़्म", urdu: "نظم" },
    { hinglish: "aashiq", hindi: "आशिक़", urdu: "عاشق" },
    { hinglish: "taareekh", hindi: "तारीख़", urdu: "تاریخ" },
    { hinglish: "khidmat", hindi: "ख़िदमत", urdu: "خدمت" },
    { hinglish: "nabz", hindi: "नब्ज़", urdu: "نبض" },
    { hinglish: "mohtaaj", hindi: "मोहताज", urdu: "محتاج" },
    { hinglish: "ehsaas", hindi: "एहसास", urdu: "احساس" },
    { hinglish: "saji", hindi: "सजी", urdu: "سجی" },
    { hinglish: "hausla", hindi: "हौसला", urdu: "حوصلہ" },
  ];

  // Common poetic Hindi misspellings / nuqta-stripped variants -> preferred canonical form
  const POETIC_SPELLING_HINTS = {
    "चुपना": ["छुपना", "छिपना"],
    "आयिने": ["आइने", "आईने"],
    "आइने": ["आईने", "आयिने"],
    "वक्त": ["वक़्त"],
    "खामोशी": ["ख़ामोशी"],
    "गजल": ["ग़ज़ल"],
    "जिंदगी": ["ज़िंदगी", "ज़िन्दगी"],
    "इंतजार": ["इंतज़ार", "इन्तिज़ार"],
    "वफा": ["वफ़ा"],
    "खुद": ["ख़ुद"],
    "खास": ["ख़ास"],
    "इश्क": ["इश्क़"],
    "गम": ["ग़म"],
    "राज": ["राज़"],
    "महफिल": ["महफ़िल"],
    "नजर": ["नज़र"],
    "ख्वाब": ["ख़्वाब"],
    "अल्फाज": ["अल्फ़ाज़"],
    "फुर्सत": ["फ़ुर्सत"],
    "करीब": ["क़रीब"],
    "खुदा": ["ख़ुदा"],
    "जिक्र": ["ज़िक्र"],
    "जरूर": ["ज़रूर"],
    "गुरूर": ["ग़ुरूर"],
    "फकत": ["फ़क़त"],
    "नज्म": ["नज़्म"],
    "आशिक": ["आशिक़"],
    "गुजारिश": ["गुज़ारिश"],
    "हुस्न": ["हुस्न", "हुस्न-ए-यार"],
    "मोहब्बत": ["मोहब्बत", "मुहब्बत"],
    "मैं": ["में", "मैं"],
    "में": ["मैं", "में"],
    "है": ["हैं", "है"],
    "हैं": ["है", "हैं"],
    "तुम्हारे": ["तुम्हारे", "तुम्हारी"],
  };

  // Virtual Keyboard Layouts
  const HINDI_ROWS = [
    {
      label: "Nuqta & Diacritics (नुक़्ता / हलन्त)",
      cls: "vkb-key--nuqta",
      keys: ["क़", "ख़", "ग़", "ज़", "फ़", "ड़", "ढ़", "़", "ँ", "ं", "ः", "्", "।"],
    },
    {
      label: "Vowels & Matras (स्वर व मात्राएँ)",
      cls: "vkb-key--matra",
      keys: ["अ", "आ", "इ", "ई", "उ", "ऊ", "ए", "ऐ", "ओ", "औ", "ा", "ि", "ी", "ु", "ू", "ृ", "े", "ै", "ो", "ौ"],
    },
    {
      label: "Consonants (व्यंजन)",
      cls: "",
      keys: [
        "क", "ख", "ग", "घ", "च", "छ", "ज", "झ", "ट", "ठ", "ड", "ढ", "ण",
        "त", "थ", "द", "ध", "न", "प", "फ", "ब", "भ", "म",
        "य", "र", "ल", "व", "श", "ष", "स", "ह", "क्ष", "त्र", "ज्ञ",
      ],
    },
  ];

  const URDU_ROWS = [
    {
      label: "اردو حروف (Row 1)",
      cls: "vkb-key--urdu",
      keys: ["ا", "آ", "ب", "پ", "ت", "ٹ", "ث", "ج", "چ", "ح", "خ", "د", "ڈ", "ذ"],
    },
    {
      label: "اردو حروف (Row 2)",
      cls: "vkb-key--urdu",
      keys: ["ر", "ڑ", "ز", "ژ", "س", "ش", "ص", "ض", "ط", "ظ", "ع", "غ", "ف", "ق"],
    },
    {
      label: "اردو حروف و علامات (Row 3)",
      cls: "vkb-key--urdu",
      keys: ["ک", "گ", "ل", "م", "ن", "ں", "و", "ہ", "ھ", "ء", "ی", "ے", "ِ", "،", "۔", "؟"],
    },
  ];

  const EDITOR_IDS = ["rawInput", "convertedHindiText", "convertedUrduText", "convertedHinglishText"];
  const WORD_CHAR_RE = /[\u0900-\u097F\u0600-\u06FFA-Za-z0-9'-]/;

  let activeEditorEl = null;
  let activeVkbLang = "hindi";
  let userLexicon = []; // [{ hinglish, hindi, urdu, count, learned, updatedAt }]
  let currentPredictions = [];
  let currentWordCtx = null; // { el, start, end, word, lang }
  let crossSyncDebounce = null;

  // =========================================================================
  // 1. Persistent Cross-Sync Triplet Lexicon ({ hinglish, hindi, urdu })
  // =========================================================================
  function loadLexicon() {
    let saved = [];
    try {
      const raw = localStorage.getItem(LEXICON_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) saved = parsed;
      }
    } catch {}

    const merged = [];
    const byKey = new Map();
    const pushEntry = (e, isLearned) => {
      const hg = String(e.hinglish || "").trim().toLowerCase();
      const hi = String(e.hindi || "").trim();
      const ur = String(e.urdu || "").trim();
      if (!hg && !hi && !ur) return;
      const key = `${hg}|${hi}|${ur}`;
      if (byKey.has(key)) return;
      const rec = {
        hinglish: hg,
        hindi: hi,
        urdu: ur,
        count: Number(e.count || (isLearned ? 2 : 1)),
        learned: Boolean(e.learned || isLearned),
        updatedAt: Number(e.updatedAt || Date.now()),
      };
      byKey.set(key, rec);
      merged.push(rec);
    };

    saved.forEach((e) => pushEntry(e, true));
    SEED_TRIPLETS.forEach((e) => pushEntry(e, false));
    userLexicon = merged;
    updateLexiconBadges();
  }

  function saveUserLexicon() {
    const learnedOnly = userLexicon
      .filter((e) => e.learned)
      .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))
      .slice(0, 400);
    try {
      localStorage.setItem(LEXICON_STORAGE_KEY, JSON.stringify(learnedOnly));
    } catch {}
    updateLexiconBadges();
  }

  function updateLexiconBadges() {
    const learnedCount = userLexicon.filter((e) => e.learned).length;
    const kbBadge = $("vkbLexiconCount");
    if (kbBadge) kbBadge.textContent = `${learnedCount} learned`;
    const syncBadge = $("crossSyncLearnedBadge");
    if (syncBadge) {
      syncBadge.textContent = learnedCount > 0 ? `Cross-Sync • ${learnedCount} learned` : "Cross-Sync Active";
    }
  }

  function learnTriplet({ hinglish = "", hindi = "", urdu = "" }) {
    const hg = String(hinglish || "").trim().toLowerCase().replace(/^[^a-z0-9]+|[^a-z0-9'-]+$/gi, "");
    const hi = String(hindi || "").trim();
    const ur = String(urdu || "").trim();
    if (!hg && !hi && !ur) return null;

    // Update existing matching entry if any field aligns cleanly
    let entry = userLexicon.find(
      (e) => (hg && e.hinglish === hg) || (hi && e.hindi === hi) || (ur && e.urdu === ur)
    );
    if (entry) {
      if (hg) entry.hinglish = hg;
      if (hi) entry.hindi = hi;
      if (ur) entry.urdu = ur;
      entry.count = (entry.count || 1) + 1;
      entry.learned = true;
      entry.updatedAt = Date.now();
    } else {
      entry = { hinglish: hg, hindi: hi, urdu: ur, count: 2, learned: true, updatedAt: Date.now() };
      userLexicon.unshift(entry);
    }
    saveUserLexicon();
    return entry;
  }

  function findTripletByWord(word) {
    const raw = String(word || "").trim();
    if (!raw) return null;
    const low = raw.toLowerCase();
    // Prioritize user-learned entries first
    const sorted = [...userLexicon].sort((a, b) => {
      if (a.learned !== b.learned) return a.learned ? -1 : 1;
      return (b.count || 0) - (a.count || 0);
    });
    return sorted.find((e) => e.hinglish === low || e.hindi === raw || e.urdu === raw) || null;
  }

  // Called automatically by app.js after /api/transliterate so learned spellings persist!
  function applyLearnedToText(sourceHinglish, convertedText, targetLang) {
    if (!sourceHinglish || !convertedText) return convertedText;
    const learnedEntries = userLexicon.filter((e) => e.learned && e.hinglish && e[targetLang]);
    if (!learnedEntries.length) return convertedText;

    const mapByHg = new Map();
    learnedEntries.forEach((e) => mapByHg.set(e.hinglish.toLowerCase(), e[targetLang]));

    const srcLines = String(sourceHinglish).split(/\r?\n/);
    const outLines = String(convertedText).split(/\r?\n/);
    for (let li = 0; li < Math.min(srcLines.length, outLines.length); li++) {
      const srcWords = srcLines[li].trim().split(/\s+/).filter(Boolean);
      const outWords = outLines[li].trim().split(/\s+/).filter(Boolean);
      if (!srcWords.length || srcWords.length !== outWords.length) continue;
      let changed = false;
      for (let wi = 0; wi < srcWords.length; wi++) {
        const cleanSrc = srcWords[wi].toLowerCase().replace(/^[^a-z0-9]+|[^a-z0-9'-]+$/gi, "");
        if (cleanSrc && mapByHg.has(cleanSrc)) {
          const punctTrail = outWords[wi].match(/[।,.?!،۔؟]+$/)?.[0] || "";
          const learnedWord = mapByHg.get(cleanSrc);
          outWords[wi] = learnedWord.endsWith(punctTrail) ? learnedWord : `${learnedWord}${punctTrail}`;
          changed = true;
        }
      }
      if (changed) outLines[li] = outWords.join(" ");
    }
    return outLines.join("\n");
  }

  // =========================================================================
  // 2. Editor Helpers, Cursor Word Extraction & Exact Cursor Insertion
  // =========================================================================
  function detectEditorLang(el) {
    if (!el) return "hindi";
    if (el.id === "convertedUrduText") return "urdu";
    if (el.id === "convertedHindiText") return "hindi";
    if (el.id === "convertedHinglishText") return "hinglish";
    const val = el.value || "";
    if (/[\u0600-\u06FF]/.test(val) && !/[\u0900-\u097F]/.test(val)) return "urdu";
    if (/[\u0900-\u097F]/.test(val)) return "hindi";
    if (/[A-Za-z]/.test(val)) return "hinglish";
    return activeVkbLang === "urdu" ? "urdu" : "hindi";
  }

  function getActiveEditor() {
    if (activeEditorEl && !activeEditorEl.classList.contains("hidden") && activeEditorEl.offsetParent !== null) {
      return activeEditorEl;
    }
    // Fall back to visible converted textarea if split, else rawInput
    const convertedPane = $("hinglishConvertedPane");
    if (convertedPane && !convertedPane.classList.contains("hidden")) {
      for (const id of ["convertedHindiText", "convertedUrduText", "convertedHinglishText"]) {
        const el = $(id);
        if (el && !el.classList.contains("hidden")) return el;
      }
    }
    return $("rawInput");
  }

  function getWordAtCursor(el) {
    if (!el) return null;
    const text = el.value || "";
    const selStart = el.selectionStart ?? text.length;
    const selEnd = el.selectionEnd ?? selStart;

    let start = selStart;
    let end = selEnd;

    // If user selected a span explicitly (single word), use that; otherwise expand around caret
    if (selStart === selEnd) {
      while (start > 0 && WORD_CHAR_RE.test(text[start - 1])) start--;
      while (end < text.length && WORD_CHAR_RE.test(text[end])) end++;
    } else {
      const sel = text.slice(selStart, selEnd).trim();
      if (!sel || /\s/.test(sel)) return null;
    }

    const word = text.slice(start, end).trim();
    if (!word) return null;

    // Compute line index and word index on that line for cross-sync alignment
    const before = text.slice(0, start);
    const linesBefore = before.split(/\r?\n/);
    const lineIdx = linesBefore.length - 1;
    const linePrefix = linesBefore[lineIdx] || "";
    const wordIdx = linePrefix.trim() ? linePrefix.trim().split(/\s+/).length : 0;

    return { el, start, end, word, lineIdx, wordIdx, lang: detectEditorLang(el) };
  }

  function insertTextAtCursor(textToInsert) {
    const el = getActiveEditor();
    if (!el) return;
    el.focus();
    const start = el.selectionStart ?? el.value.length;
    const end = el.selectionEnd ?? start;
    if (typeof el.setRangeText === "function") {
      el.setRangeText(textToInsert, start, end, "end");
    } else {
      el.value = el.value.slice(0, start) + textToInsert + el.value.slice(end);
      const nextPos = start + textToInsert.length;
      el.setSelectionRange(nextPos, nextPos);
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    scheduleCrossSyncFromEditor(el);
    refreshPredictionsForEditor(el);
  }

  function backspaceAtCursor() {
    const el = getActiveEditor();
    if (!el) return;
    el.focus();
    const start = el.selectionStart ?? el.value.length;
    const end = el.selectionEnd ?? start;
    if (start !== end) {
      el.setRangeText("", start, end, "end");
    } else if (start > 0) {
      // Handle combining nuqta / matra deletion cleanly
      el.setRangeText("", start - 1, start, "end");
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    scheduleCrossSyncFromEditor(el);
    refreshPredictionsForEditor(el);
  }

  function announceStatus(msg) {
    const live = $("editorImeLiveStatus");
    if (live) live.textContent = msg;
  }

  // =========================================================================
  // 3. Auto Cross-Sync Across Hinglish <-> Hindi <-> Urdu
  // =========================================================================
  function replaceWordAtPosition(textarea, lineIdx, wordIdx, newWord) {
    if (!textarea || !newWord) return false;
    const lines = (textarea.value || "").split(/\r?\n/);
    if (lineIdx < 0 || lineIdx >= lines.length) return false;
    const words = lines[lineIdx].trim().split(/\s+/).filter(Boolean);
    if (wordIdx < 0 || wordIdx >= words.length) return false;
    const punctTrail = words[wordIdx].match(/[।,.?!،۔؟]+$/)?.[0] || "";
    const cleanNew = newWord.endsWith(punctTrail) ? newWord : `${newWord}${punctTrail}`;
    if (words[wordIdx] === cleanNew) return false;
    words[wordIdx] = cleanNew;
    lines[lineIdx] = words.join(" ");
    textarea.value = lines.join("\n");
    return true;
  }

  function getWordAtLineIndex(textarea, lineIdx, wordIdx) {
    if (!textarea) return "";
    const lines = (textarea.value || "").split(/\r?\n/);
    if (lineIdx < 0 || lineIdx >= lines.length) return "";
    const words = lines[lineIdx].trim().split(/\s+/).filter(Boolean);
    if (wordIdx < 0 || wordIdx >= words.length) return "";
    return words[wordIdx].replace(/[।,.?!،۔؟]+$/g, "").trim();
  }

  function crossSyncWordEdit(ctx, editedWord) {
    if (!ctx || !editedWord) return;
    const rawEl = $("rawInput");
    const hiEl = $("convertedHindiText");
    const urEl = $("convertedUrduText");

    const cleanEdited = editedWord.replace(/[।,.?!،۔؟]+$/g, "").trim();
    if (!cleanEdited) return;

    const existing = findTripletByWord(cleanEdited);
    let hgWord = ctx.lang === "hinglish" ? cleanEdited : getWordAtLineIndex(rawEl, ctx.lineIdx, ctx.wordIdx);
    let hiWord = ctx.lang === "hindi" ? cleanEdited : getWordAtLineIndex(hiEl, ctx.lineIdx, ctx.wordIdx);
    let urWord = ctx.lang === "urdu" ? cleanEdited : getWordAtLineIndex(urEl, ctx.lineIdx, ctx.wordIdx);

    // Only keep hgWord if it's actually Roman/Hinglish
    if (hgWord && !/[A-Za-z]/.test(hgWord)) hgWord = existing?.hinglish || "";
    if (!hiWord && existing?.hindi) hiWord = existing.hindi;
    if (!urWord && existing?.urdu) urWord = existing.urdu;

    // Cross-sync sibling panes when split view is active
    const splitOpen = $("hinglishConvertedPane") && !$("hinglishConvertedPane").classList.contains("hidden");
    if (splitOpen) {
      if (ctx.lang === "hindi" && urEl && existing?.urdu) {
        replaceWordAtPosition(urEl, ctx.lineIdx, ctx.wordIdx, existing.urdu);
        urWord = existing.urdu;
      } else if (ctx.lang === "urdu" && hiEl && existing?.hindi) {
        replaceWordAtPosition(hiEl, ctx.lineIdx, ctx.wordIdx, existing.hindi);
        hiWord = existing.hindi;
      } else if (ctx.lang === "hinglish") {
        if (hiEl && existing?.hindi) replaceWordAtPosition(hiEl, ctx.lineIdx, ctx.wordIdx, existing.hindi);
        if (urEl && existing?.urdu) replaceWordAtPosition(urEl, ctx.lineIdx, ctx.wordIdx, existing.urdu);
      }
    }

    // Learn & persist the updated triplet
    if (hgWord || (hiWord && urWord) || (ctx.lang !== "hinglish" && cleanEdited)) {
      learnTriplet({ hinglish: hgWord, hindi: hiWord, urdu: urWord });
    }
  }

  function scheduleCrossSyncFromEditor(el) {
    clearTimeout(crossSyncDebounce);
    crossSyncDebounce = setTimeout(() => {
      const ctx = getWordAtCursor(el);
      if (ctx && (ctx.lang === "hindi" || ctx.lang === "urdu")) {
        crossSyncWordEdit(ctx, ctx.word);
      }
    }, 320);
  }

  // =========================================================================
  // 4. Cursor-Based Predictive Word & Spelling Suggestions
  // =========================================================================
  function generateNuqtaAndMatraVariants(word) {
    const out = [];
    const seen = new Set([word]);
    const push = (w, tag) => {
      if (w && !seen.has(w)) {
        seen.add(w);
        out.push({ text: w, tag, learned: false });
      }
    };

    // Curated poetic hints first
    if (POETIC_SPELLING_HINTS[word]) {
      POETIC_SPELLING_HINTS[word].forEach((v) => push(v, "Poetic"));
    }

    // Single-character Hindi nuqta toggles (क↔क़, ख↔ख़, ग↔ग़, ज↔ज़, फ↔फ़, ड↔ड़, ढ↔ढ़)
    const nuqtaPairs = [
      ["क", "क़"], ["ख", "ख़"], ["ग", "ग़"], ["ज", "ज़"], ["फ", "फ़"], ["ड", "ड़"], ["ढ", "ढ़"],
    ];
    for (const [plain, nuqta] of nuqtaPairs) {
      if (word.includes(nuqta)) {
        push(word.replace(nuqta, plain), "Nuqta");
      } else if (word.includes(plain)) {
        push(word.replace(plain, nuqta), "Nuqta");
      }
    }

    // Common matra & ch/chh swaps
    if (word.startsWith("चु")) push("छु" + word.slice(2), "Spelling");
    if (word.startsWith("छु")) push("चु" + word.slice(2), "Spelling");
    if (word.includes("ि")) push(word.replace("ि", "ी"), "Matra");
    else if (word.includes("ी")) push(word.replace("ी", "ि"), "Matra");
    if (word.includes("ु")) push(word.replace("ु", "ू"), "Matra");
    else if (word.includes("ू")) push(word.replace("ू", "ु"), "Matra");

    return out;
  }

  function buildPredictionsForContext(ctx) {
    if (!ctx || !ctx.word) return [];
    const word = ctx.word;
    const low = word.toLowerCase();
    const targetLang = ctx.lang; // "hindi" | "urdu" | "hinglish"
    const candidates = [];
    const seen = new Set();

    const add = (text, tag, learned, triplet = null) => {
      const clean = String(text || "").trim();
      if (!clean || clean === word || seen.has(clean)) return;
      seen.add(clean);
      candidates.push({ text: clean, tag, learned: Boolean(learned), triplet });
    };

    // Priority 1: Exact & prefix/fuzzy matches from learned & seeded cross-sync lexicon
    const sortedLex = [...userLexicon].sort((a, b) => {
      if (a.learned !== b.learned) return a.learned ? -1 : 1;
      return (b.count || 0) - (a.count || 0);
    });

    for (const e of sortedLex) {
      const exactMatch =
        (e.hinglish && e.hinglish === low) ||
        (e.hindi && e.hindi === word) ||
        (e.urdu && e.urdu === word);
      const strippedHi = e.hindi ? e.hindi.replace(/\u093C/g, "") : "";
      const nuqtaLooseMatch = targetLang === "hindi" && strippedHi && strippedHi === word.replace(/\u093C/g, "");
      const prefixMatch =
        (low.length >= 2 && e.hinglish && e.hinglish.startsWith(low)) ||
        (word.length >= 2 && e.hindi && e.hindi.startsWith(word)) ||
        (word.length >= 2 && e.urdu && e.urdu.startsWith(word));

      if (exactMatch || nuqtaLooseMatch || prefixMatch) {
        const preferred =
          targetLang === "urdu"
            ? (e.urdu || e.hindi)
            : targetLang === "hinglish"
              ? (e.hindi || e.urdu || e.hinglish)
              : (e.hindi || e.urdu);
        const tag = e.learned ? "★ Learned" : (targetLang === "hinglish" ? "हिंदी" : "Nuqta");
        add(preferred, tag, e.learned, e);
        if (targetLang === "hinglish" && e.urdu) {
          add(e.urdu, e.learned ? "★ اردو" : "اردو", e.learned, e);
        }
      }
      if (candidates.length >= 6) break;
    }

    // Priority 2: Poetic nuqta & matra variants for Hindi words
    if (targetLang === "hindi" && candidates.length < 6) {
      for (const v of generateNuqtaAndMatraVariants(word)) {
        add(v.text, v.tag, false, null);
        if (candidates.length >= 6) break;
      }
    }

    return candidates.slice(0, 6);
  }

  function applyPrediction(index) {
    const pick = currentPredictions[index];
    const ctx = currentWordCtx;
    if (!pick || !ctx || !ctx.el) return;

    const el = ctx.el;
    el.focus();
    const replacement = pick.text;
    if (typeof el.setRangeText === "function") {
      el.setRangeText(replacement, ctx.start, ctx.end, "end");
    } else {
      el.value = el.value.slice(0, ctx.start) + replacement + el.value.slice(ctx.end);
      const nextPos = ctx.start + replacement.length;
      el.setSelectionRange(nextPos, nextPos);
    }

    el.dispatchEvent(new Event("input", { bubbles: true }));

    // Learn & cross-sync the chosen correction
    if (pick.triplet) {
      learnTriplet(pick.triplet);
    }
    crossSyncWordEdit(ctx, replacement);
    announceStatus(`Replaced ${ctx.word} with ${replacement}`);
    refreshPredictionsForEditor(el);
  }

  function renderPredictionBar(ctx, predictions) {
    const bar = $("predictiveSuggestionBar");
    const badge = $("predictActiveWordBadge");
    const list = $("predictChipList");
    if (!bar || !list) return;

    if (!ctx || !predictions.length) {
      bar.classList.add("hidden");
      currentPredictions = [];
      currentWordCtx = null;
      return;
    }

    currentWordCtx = ctx;
    currentPredictions = predictions;
    if (badge) badge.textContent = ctx.word;
    list.innerHTML = "";

    predictions.forEach((cand, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `predict-chip ${cand.learned ? "predict-chip--learned" : ""} ${/[\u0600-\u06FF]/.test(cand.text) ? "urdu-font" : "poetry-font"}`;
      btn.title = `Replace "${ctx.word}" with "${cand.text}" (Alt+${idx + 1})`;
      btn.innerHTML = `<span>${cand.text}</span><span class="predict-chip-tag">${cand.tag}</span>`;
      btn.addEventListener("mousedown", (e) => e.preventDefault());
      btn.addEventListener("click", () => applyPrediction(idx));
      list.appendChild(btn);
    });

    bar.classList.remove("hidden");
  }

  function refreshPredictionsForEditor(el) {
    const target = el || getActiveEditor();
    if (!target) return;
    const ctx = getWordAtCursor(target);
    if (!ctx) {
      renderPredictionBar(null, []);
      return;
    }
    const preds = buildPredictionsForContext(ctx);
    renderPredictionBar(ctx, preds);
  }

  // =========================================================================
  // 5. Collapsible Hindi & Urdu Virtual Keyboard Renderer
  // =========================================================================
  function renderVirtualKeyboard(lang) {
    activeVkbLang = lang === "urdu" ? "urdu" : "hindi";
    const tabHi = $("vkbTabHindi");
    const tabUr = $("vkbTabUrdu");
    if (tabHi) tabHi.setAttribute("aria-pressed", activeVkbLang === "hindi" ? "true" : "false");
    if (tabUr) tabUr.setAttribute("aria-pressed", activeVkbLang === "urdu" ? "true" : "false");

    const container = $("vkbKeysContainer");
    if (!container) return;
    container.innerHTML = "";

    const rows = activeVkbLang === "urdu" ? URDU_ROWS : HINDI_ROWS;
    rows.forEach((row) => {
      const sec = document.createElement("div");
      const lbl = document.createElement("div");
      lbl.className = "vkb-row-label";
      lbl.textContent = row.label;
      sec.appendChild(lbl);

      const grid = document.createElement("div");
      grid.className = `vkb-keys-grid ${activeVkbLang === "urdu" ? "is-rtl" : ""}`;
      row.keys.forEach((ch) => {
        const k = document.createElement("button");
        k.type = "button";
        k.className = `vkb-key ${row.cls}`;
        k.textContent = ch;
        k.setAttribute("aria-label", `Insert ${ch}`);
        // Prevent focus theft so textarea caret never moves
        k.addEventListener("mousedown", (e) => e.preventDefault());
        k.addEventListener("click", () => insertTextAtCursor(ch));
        grid.appendChild(k);
      });
      sec.appendChild(grid);
      container.appendChild(sec);
    });

    // Bottom Action Row (Space, Backspace, New Line)
    const actRow = document.createElement("div");
    actRow.className = "vkb-keys-grid pt-1";
    const actions = [
      { label: "Space", aria: "Insert space", fn: () => insertTextAtCursor(" ") },
      { label: activeVkbLang === "urdu" ? "۔ (Stop)" : "। (विराम)", aria: "Insert sentence stop", fn: () => insertTextAtCursor(activeVkbLang === "urdu" ? "۔" : "।") },
      { label: "↵ Line", aria: "Insert new line", fn: () => insertTextAtCursor("\n") },
      { label: "⌫ Delete", aria: "Delete character before cursor", fn: () => backspaceAtCursor() },
    ];
    actions.forEach((act) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "vkb-key vkb-key--action";
      b.textContent = act.label;
      b.setAttribute("aria-label", act.aria);
      b.addEventListener("mousedown", (e) => e.preventDefault());
      b.addEventListener("click", act.fn);
      actRow.appendChild(b);
    });
    container.appendChild(actRow);
  }

  function setVirtualKeyboardOpen(isOpen) {
    const dock = $("virtualKeyboardDock");
    const toggleBtn = $("virtualKbToggleBtn");
    if (!dock || !toggleBtn) return;
    dock.classList.toggle("hidden", !isOpen);
    toggleBtn.setAttribute("aria-pressed", isOpen ? "true" : "false");
    if (isOpen) renderVirtualKeyboard(activeVkbLang);
  }

  // =========================================================================
  // 6. Single-Row Script Switcher Controller (Hindi | Urdu | Hinglish)
  // =========================================================================
  function handleScriptModeClick(mode) {
    const rawEl = $("rawInput");
    const rawVal = rawEl ? rawEl.value.trim() : "";

    // Always sync active target mode in app.js
    if (typeof window.setHinglishReciteTarget === "function") {
      window.setHinglishReciteTarget(mode);
    }

    // Auto-match virtual keyboard layout to selected script
    if (mode === "urdu") {
      renderVirtualKeyboard("urdu");
    } else if (mode === "hindi") {
      renderVirtualKeyboard("hindi");
    }

    // If user clicked Hinglish on empty/non-Hinglish text, focus rawInput cleanly so they can type Roman Hinglish
    if (mode === "hinglish" && rawEl) {
      rawEl.dir = "ltr";
      rawEl.classList.remove("poetry-editor-urdu");
      rawEl.focus();
      announceStatus("Hinglish mode active");
      return;
    }

    // If raw text is Roman Hinglish, ensure live conversion is up to date & focus the converted editor
    if (rawVal && typeof window.isHinglishInputText === "function" && window.isHinglishInputText(rawVal)) {
      if (typeof window.transliterateHinglishNow === "function") {
        window.transliterateHinglishNow(rawVal);
      }
      const targetBox = mode === "urdu" ? $("convertedUrduText") : $("convertedHindiText");
      if (targetBox && !targetBox.classList.contains("hidden")) {
        activeEditorEl = targetBox;
        targetBox.focus();
      }
    } else if (rawEl) {
      rawEl.dir = mode === "urdu" ? "rtl" : "auto";
      rawEl.classList.toggle("poetry-editor-urdu", mode === "urdu");
      activeEditorEl = rawEl;
      rawEl.focus();
    }
    announceStatus(`${mode === "urdu" ? "Urdu" : "Hindi"} script active`);
  }

  // Toolbar roving-tabindex fallback when native `focusgroup` is unsupported (Modern Web Guidance)
  function initToolbarFocusFallback() {
    const bar = $("scriptModeToolbar");
    if (!bar || "focusGroup" in HTMLElement.prototype) return;
    const items = Array.from(bar.querySelectorAll("button"));
    if (!items.length) return;
    items.forEach((b, i) => { b.tabIndex = i === 0 ? 0 : -1; });
    bar.addEventListener("focusin", ({ target }) => {
      if (items.includes(target)) {
        items.forEach((b) => { b.tabIndex = b === target ? 0 : -1; });
      }
    });
    bar.addEventListener("keydown", (e) => {
      const idx = items.indexOf(document.activeElement);
      if (idx < 0) return;
      const rtl = getComputedStyle(bar).direction === "rtl";
      let nextIdx = null;
      if (e.key === "ArrowRight") nextIdx = (idx + (rtl ? -1 : 1) + items.length) % items.length;
      else if (e.key === "ArrowLeft") nextIdx = (idx + (rtl ? 1 : -1) + items.length) % items.length;
      else if (e.key === "Home") nextIdx = 0;
      else if (e.key === "End") nextIdx = items.length - 1;
      if (nextIdx !== null) {
        e.preventDefault();
        items[nextIdx].focus();
      }
    });
  }

  // =========================================================================
  // 7. Wire Events & Public Cross-Sync API
  // =========================================================================
  function bindEditorEvents() {
    EDITOR_IDS.forEach((id) => {
      const el = $(id);
      if (!el) return;
      el.addEventListener("focus", () => {
        activeEditorEl = el;
        refreshPredictionsForEditor(el);
      });
      el.addEventListener("click", () => {
        activeEditorEl = el;
        refreshPredictionsForEditor(el);
      });
      el.addEventListener("keyup", (e) => {
        if (e.isComposing || e.keyCode === 229) return;
        activeEditorEl = el;
        refreshPredictionsForEditor(el);
      });
      el.addEventListener("select", () => {
        activeEditorEl = el;
        refreshPredictionsForEditor(el);
      });
      el.addEventListener("input", () => {
        activeEditorEl = el;
        if (id === "convertedHindiText" || id === "convertedUrduText") {
          scheduleCrossSyncFromEditor(el);
        }
        refreshPredictionsForEditor(el);
      });
      // IME-safe Alt+1..Alt+5 quick accept for predictive chips
      el.addEventListener("keydown", (e) => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.altKey && !e.ctrlKey && !e.metaKey && e.key >= "1" && e.key <= "5") {
          const pickIdx = parseInt(e.key, 10) - 1;
          if (currentPredictions[pickIdx]) {
            e.preventDefault();
            applyPrediction(pickIdx);
          }
        }
      });
    });

    // Single unified script switcher buttons
    ["scriptModeBtnHindi", "scriptModeBtnUrdu", "scriptModeBtnHinglish"].forEach((id) => {
      const btn = $(id);
      if (!btn) return;
      btn.addEventListener("click", () => handleScriptModeClick(btn.dataset.scriptMode || "hindi"));
    });

    // Virtual Keyboard toggle & tabs
    $("virtualKbToggleBtn")?.addEventListener("click", () => {
      const dock = $("virtualKeyboardDock");
      const openNow = dock ? dock.classList.contains("hidden") : false;
      setVirtualKeyboardOpen(openNow);
    });
    $("vkbCloseBtn")?.addEventListener("click", () => setVirtualKeyboardOpen(false));
    $("vkbTabHindi")?.addEventListener("click", () => renderVirtualKeyboard("hindi"));
    $("vkbTabUrdu")?.addEventListener("click", () => renderVirtualKeyboard("urdu"));
  }

  window.MehfilCrossSync = {
    applyLearnedToText,
    learnTriplet,
    getLexicon: () => [...userLexicon],
    onScriptModeChanged: (mode) => {
      if (mode === "urdu" || mode === "hindi") {
        activeVkbLang = mode;
        const dock = $("virtualKeyboardDock");
        if (dock && !dock.classList.contains("hidden")) renderVirtualKeyboard(mode);
      }
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    loadLexicon();
    bindEditorEvents();
    initToolbarFocusFallback();
    renderVirtualKeyboard("hindi");
  });
})();
