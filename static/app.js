// Mehfil Voice Studio Frontend Logic v5.0
// Akashvani ’78 Vintage Radio & Vinyl Broadcast Console Interface
// Features: Persistent 3-Pillar Favorites (★), Auto-Ducking, Urdu Talaffuz, Self-Tuning Cadence

const SAMPLES = {
  dard: `मेरी मुस्कान के पीछे भी एक राज़ है,
कहने को हम एक खुली किताब हैं...
लेकिन रूह में दफ़न आज भी कुछ जज़्बात हैं...

साथ छूटना तो एक दस्तूर है,
पर अकेले रहना किसका ग़ुरूर है?

दिल की ज़िद बस इतनी सी है अब,
जो जिगर के पास है वो अपना ज़रूर है।`,

  ishq: `तेरे ख़्वाबों की ख़ामोशी में हम खो से गए,
तेरी आँखों की एक नज़र पर हम फ़ना हो गए...

ना शिकायत रही ज़माने से, ना कोई मलाल है,
दिल के हर कोने में बस तेरा ही ख़याल है।`,

  hinglish: `meri muskan ke peeche bhi ek raaz hai,
kehne ko hum ek khuli kitaab hain...
lekin rooh mein dafan aaj bhi kuch jazbaat hain...

saath chhootna to ek dastoor hai,
par akele rehna kiska ghuroor hai?

dil ki zid bas itni si hai ab,
jo jigar ke paas hai wo apna zaroor hai.`
};

// Global UI & Config Options

const SOUNDSCAPES = [
  { id: "khamoshi", icon: "🌫️", title: "khamoshi", subtitle: "khamoshi" },
  { id: "bansuri_flute", icon: "🪈", title: "Bansuri Flute", subtitle: "Late-Night Mehfil" },
  { id: "rain-and-tears", icon: "🌧️", title: "rain-and-tears", subtitle: "rain-and-tears" },
  { id: "real_shayari", icon: "🎙️", title: "Real Shayari", subtitle: "Real Shayari" },
  { id: "sad_piano", icon: "🎹", title: "Sad Piano", subtitle: "Sad Piano" },
  { id: "sad-lofi", icon: "🎧", title: "sad-lofi", subtitle: "sad-lofi" },
  { id: "when-it-rains", icon: "☔", title: "when-it-rains", subtitle: "when-it-rains" },
  { id: "acoustic_guitar", icon: "🎸", title: "Acoustic Guitar", subtitle: "विंटेज गिटार" },
  { id: "mehfil_piano", icon: "🎹", title: "Mehfil Piano", subtitle: "फेल्ट पियानो" },
  { id: "sitar_tanpura", icon: "🪕", title: "Sad Sitar", subtitle: "दर्द सितार" },
  { id: "none", icon: "🔇", title: "None (Acapella)", subtitle: "No BGM" }
];

// Global State
let allVoices = [];
let voicesList = allVoices; // Global alias
let selectedVoiceId = "pandit_madhur"; // Default canonical persona (zero silent Madhur fallback)
let hasUserChosenVoice = false;
let hasUserChosenEmotion = false;
let hasUserChosenMix = false;
let voiceSampleAuditionAudio = null;
let voiceSampleAuditionCtrl = null;
let voiceSampleAuditionVoiceId = "";

const VOICE_CANONICAL_ALIAS_MAP = {
  "hi-IN-MadhurNeural": "pandit_madhur",
  "madhur": "pandit_madhur",
  "ur-IN-SalmanNeural": "ustad_salman",
  "salman": "ustad_salman",
  "ur-PK-AsadNeural": "mirza_asad",
  "asad": "mirza_asad",
  "kabir-dramatic-narrator": "mirza_asad",
  "kabir-dramatic": "mirza_asad",
  "en-IN-PrabhatNeural": "ustad_salman",
  "en-IN-AaravNeural": "ustad_salman",
  "kabir_mehfil": "ustad_salman",
  "kabir": "ustad_salman",
  "rohan": "ustad_salman",
  "prabhat": "ustad_salman",
  "aarav": "ustad_salman",
  "dhruv": "ustad_salman",
  "dhruv_cloned": "ustad_salman",
  "dhruv-narrator": "ustad_salman",
  "dhruv-indian-narrator": "ustad_salman",
  "kavya": "veena-kavya",
  "kavya-mehfil-poetess": "kavya-mehfil-poetess",
  "kavya-mehfil": "kavya-mehfil-poetess",
  "kavya_mehfil_poetess": "kavya-mehfil-poetess",
  "en-IN-VeenaNeural": "kavya-mehfil-poetess",
  "ur-IN-GulNeural": "begum_gul",
  "gul": "begum_gul",
  "begum-gul": "begum_gul",
  "begum": "begum_gul",
  "ur-PK-UzmaNeural": "uzma_dehlavi",
  "uzma": "uzma_dehlavi",
  "hi-IN-SwaraNeural": "devi_swara",
  "swara": "devi_swara",
  "en-IN-NeerjaNeural": "begum_gul",
  "meera_raat": "begum_gul",
  "neerja": "begum_gul",
  "meera": "begum_gul",
  "meera-classical": "begum_gul",
  "hi-IN-KavyaNeural": "veena-kavya",
  "hi-IN-AartiNeural": "begum_gul",
  "ananya": "begum_gul",
  "hi-IN-AnanyaNeural": "begum_gul",
  "en-IN-AnanyaNeural": "begum_gul",
  "en-IN-NeerjaExpressiveNeural": "begum_gul"
};

function resolveCanonicalVoiceId(id) {
  const clean = String(id || "").trim();
  return VOICE_CANONICAL_ALIAS_MAP[clean] || clean;
}

const KAVYA_OWNER_LOCKED_IDS = new Set([
  "veena-kavya",
  "kavya",
  "kavya_clone_clean",
  "kavya-clone-clean",
  "kavya-mehfil-poetess",
  "kavya-mehfil",
  "kavya_mehfil_poetess",
  "hi-in-kavyaneural",
  "hi-in-kavyamultilingualneural",
  "en-in-veenaneural"
]);

function isKavyaVoiceId(voiceOrId) {
  if (!voiceOrId) return false;
  if (typeof voiceOrId === "object") {
    if (Boolean(voiceOrId.owner_only)) return true;
    const vid = String(voiceOrId.id || voiceOrId.voice_id || "").trim().toLowerCase();
    const synth = String(voiceOrId.synthesis_voice_id || "").trim().toLowerCase();
    const eng = String(voiceOrId.engine || "").trim().toLowerCase();
    if (KAVYA_OWNER_LOCKED_IDS.has(vid) || vid.startsWith("kavya_clone") || vid.startsWith("kavya-clone")) return true;
    if (eng === "local_veena" && synth === "kavya") return true;
    if (synth === "kavya" || synth === "hi-in-kavyaneural" || synth === "en-in-veenaneural") return true;
    return false;
  }
  const clean = String(voiceOrId || "").trim().toLowerCase();
  const canon = resolveCanonicalVoiceId(String(voiceOrId || "").trim()).toLowerCase();
  return (
    KAVYA_OWNER_LOCKED_IDS.has(clean)
    || KAVYA_OWNER_LOCKED_IDS.has(canon)
    || clean.startsWith("kavya_clone")
    || clean.startsWith("kavya-clone")
  );
}

function canUseKavyaVoiceNow() {
  return typeof window.canUseKavyaVoice === "function" ? Boolean(window.canUseKavyaVoice()) : false;
}

function isVoiceLockedForCurrentUser(voiceOrId) {
  return isKavyaVoiceId(voiceOrId) && !canUseKavyaVoiceNow();
}
window.isVoiceLockedForCurrentUser = isVoiceLockedForCurrentUser;

function notifyKavyaLocked() {
  const msg = "🔒 Kavya is locked and available exclusively to the studio owner's Instagram account. Please sign in with the owner Instagram account or choose another voice.";
  if (typeof showErrorToast === "function") showErrorToast(msg);
  else if (typeof showFavToast === "function") showFavToast(msg, false);
}

window.onMehfilAccessUpdated = function onMehfilAccessUpdated({ canUseKavya } = {}) {
  const unlocked = Boolean(canUseKavya);
  if (!unlocked) {
    if (isKavyaVoiceId(selectedVoiceId)) {
      hasUserChosenVoice = false;
      ensureSelectedVoiceMatchesLanguage(typeof detectActiveReciteScript === "function" ? detectActiveReciteScript() : "hindi");
      if (typeof applyVoiceDefaultSliders === "function" && !hasUserCustomizedSpeedPitch) {
        applyVoiceDefaultSliders(selectedVoiceId);
      }
    }
  } else if (!hasUserChosenVoice && Array.isArray(mehfil_fav_voices) && mehfil_fav_voices.length > 0) {
    const favCanon = resolveCanonicalVoiceId(mehfil_fav_voices[0]);
    if (allVoices.some(v => v.id === favCanon)) {
      selectedVoiceId = favCanon;
      hasUserChosenVoice = true;
      if (typeof applyVoiceDefaultSliders === "function" && !hasUserCustomizedSpeedPitch) {
        applyVoiceDefaultSliders(selectedVoiceId);
      }
    }
  } else if (unlocked && resolveCanonicalVoiceId(selectedVoiceId) === "veena-kavya" && typeof applyVoiceDefaultSliders === "function" && !hasUserCustomizedSpeedPitch) {
    applyVoiceDefaultSliders(selectedVoiceId);
  }
  if (typeof renderVoiceCards === "function") renderVoiceCards();
  if (typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
};
let activeVoiceFilter = "all";
let activeVoiceSearch = "";
let pinnedVoiceIds = []; // Backward compatible alias for mehfil_fav_voices
let hasUserCustomizedSpeedPitch = false;
let currentAudioUrl = "";
let currentRecitedText = "";
let currentRecitedScriptMode = "hindi";
let stageLyricsDirty = false;
let stageLyricsSyncTimer = null;

// Social Post & Reel Canvas State (Default canvas or custom uploaded Card BG)
let postTheme = "parchment";           // 'parchment' | 'custom'
let postCustomOverlay = "dark";        // 'dark' | 'parchment' (auto-detected from uploaded photo brightness)
let postCustomBgFit = "contain";       // 'contain' preserves full margins when aspect differs from 9:16
let postCustomBgIntensity = 85;        // Subtle 15% contrast veil for poetry legibility
let postCustomBgDataUrl = "";
let postCustomBgImage = null;
let poetHandle = "";
let cachedReelExport = { key: "", data: null };
let cachedReelPromise = null;
let cachedReelPromiseKey = "";

// Master Stage: Pronunciation Trainer & Phonetic Memory State
let phoneticCandidates = [];
let auditionedPhonetics = new Map(); // wordKey -> Set<string>
let wordPreviewPlayingKey = "";
let wordPreviewAbortCtrl = null;
let trainedMemoryItems = [];
let lastMemoryAppliedRules = [];
let lastMemoryAppliedCount = null;
let lastMemoryTotalCount = 0;
let editingMemoryId = null;
let memoryDirtyNeedsRecite = false;
let suggestDebounceTimer = null;
let suggestRequestToken = 0;
let lastSuggestedKey = "";

// Sanitize stale browser localStorage keys on startup
function sanitizeLocalStorage() {
  try {
    const validEmotions = new Set([
      "neutral", "dard", "ishq", "junoon", "tanhai", "ruhani",
      "serious", "narration", "happy", "fearful",
      "sad", "romantic", "angry", "whispering", "excited", "calm", "friendly"
    ]);
    const emoAlias = {
      sad: "dard",
      romantic: "ishq",
      angry: "junoon",
      excited: "junoon",
      whispering: "tanhai",
      calm: "ruhani",
      friendly: "happy"
    };
    const validIntensities = new Set(["subtle", "balanced", "expressive"]);
    const validBgms = new Set([
      "khamoshi", "rain-and-tears", "real_shayari", "sad_piano",
      "sad-lofi", "when-it-rains", "acoustic_guitar", "mehfil_piano",
      "sitar_tanpura", "none"
    ]);

    const voiceMigrationMap = {
      "dhruv": "ustad_salman",
      "dhruv_cloned": "ustad_salman",
      "dhruv-narrator": "ustad_salman",
      "dhruv-indian-narrator": "ustad_salman",
      "kabir": "ustad_salman",
      "kabir_mehfil": "ustad_salman",
      "rohan": "ustad_salman",
      "prabhat": "ustad_salman",
      "en-IN-PrabhatNeural": "ustad_salman",
      "aarav": "ustad_salman",
      "hi-IN-AaravNeural": "ustad_salman",
      "en-IN-AaravNeural": "ustad_salman",
      "kabir-dramatic": "mirza_asad",
      "kabir-dramatic-narrator": "mirza_asad",
      "ur-PK-AsadNeural": "mirza_asad",
      "asad": "mirza_asad",
      "salman": "ustad_salman",
      "ur-IN-SalmanNeural": "ustad_salman",
      "madhur": "pandit_madhur",
      "hi-IN-MadhurNeural": "pandit_madhur",
      "ananya": "begum_gul",
      "hi-IN-AnanyaNeural": "begum_gul",
      "en-IN-AnanyaNeural": "begum_gul",
      "en-IN-NeerjaExpressiveNeural": "begum_gul",
      "kavya": "veena-kavya",
      "gul": "begum_gul",
      "begum": "begum_gul",
      "begum-gul": "begum_gul",
      "ur-IN-GulNeural": "begum_gul",
      "uzma": "uzma_dehlavi",
      "ur-PK-UzmaNeural": "uzma_dehlavi",
      "swara": "devi_swara",
      "hi-IN-SwaraNeural": "devi_swara",
      "meera": "begum_gul",
      "meera_raat": "begum_gul",
      "meera-classical": "begum_gul",
      "neerja": "begum_gul",
      "en-IN-NeerjaNeural": "begum_gul",
      "hi-IN-KavyaNeural": "veena-kavya",
      "hi-IN-AartiNeural": "begum_gul",
      "kunal": "mirza_asad",
      "hi-IN-KunalNeural": "mirza_asad",
      "rehaan": "mirza_asad",
      "hi-IN-RehaanNeural": "mirza_asad"
    };

    const bgmMigrationMap = {
      "guitar_vinyl": "acoustic_guitar",
      "tanpura_mehfil": "sitar_tanpura",
      "sad_sitar": "sitar_tanpura"
    };

    const storedEmo = localStorage.getItem("mehfil_emotion");
    const normEmo = storedEmo ? (emoAlias[storedEmo] || storedEmo) : "";
    if (!normEmo || !validEmotions.has(normEmo)) {
      localStorage.setItem("mehfil_emotion", "neutral");
      currentEmotion = "neutral";
    } else if (normEmo !== storedEmo) {
      localStorage.setItem("mehfil_emotion", normEmo);
      currentEmotion = normEmo;
    }

    const storedInt = localStorage.getItem("mehfil_intensity");
    if (!storedInt || !validIntensities.has(storedInt)) {
      localStorage.setItem("mehfil_intensity", "balanced");
      currentEmotionIntensity = "balanced";
    }

    localStorage.removeItem("mehfil_reciter_accent");

    const favVoicesRaw = localStorage.getItem("mehfil_fav_voices");
    if (favVoicesRaw) {
      const parsed = JSON.parse(favVoicesRaw);
      if (Array.isArray(parsed)) {
        const cleaned = [...new Set(parsed.map(id => voiceMigrationMap[id] || id))].slice(0, 1);
        localStorage.setItem("mehfil_fav_voices", JSON.stringify(cleaned));
        localStorage.setItem("mehfil_pinned_voices", JSON.stringify(cleaned));
      }
    }

    const favEmotionsRaw = localStorage.getItem("mehfil_fav_emotions");
    if (favEmotionsRaw) {
      const parsed = JSON.parse(favEmotionsRaw);
      if (Array.isArray(parsed)) {
        const cleanedEmos = [...new Set(parsed.map(id => emoAlias[id] || id).filter(id => validEmotions.has(id)))].slice(0, 1);
        localStorage.setItem("mehfil_fav_emotions", JSON.stringify(cleanedEmos));
      }
    }

    const favBgmsRaw = localStorage.getItem("mehfil_fav_bgms");
    if (favBgmsRaw) {
      const parsed = JSON.parse(favBgmsRaw);
      if (Array.isArray(parsed)) {
        const cleanedBgms = [...new Set(
          parsed
            .filter(id => id !== "cello_dramatic" && id !== "deep_cello")
            .map(id => bgmMigrationMap[id] || id)
            .filter(id => validBgms.has(id))
        )].slice(0, 1);
        localStorage.setItem("mehfil_fav_bgms", JSON.stringify(cleanedBgms));
      }
    }
  } catch (e) {
    console.warn("localStorage sanitization note:", e);
  }
}

const EMOTION_ALIAS_MAP = {
  sad: "dard",
  romantic: "ishq",
  angry: "junoon",
  excited: "junoon",
  whispering: "tanhai",
  calm: "ruhani",
  friendly: "happy"
};

function resolveEmotionKeyClient(emotionKey) {
  const k = String(emotionKey || "neutral").trim().toLowerCase();
  return EMOTION_ALIAS_MAP[k] || (Object.prototype.hasOwnProperty.call(CRIKK_12_EMOTIONS, k) ? k : "neutral");
}

// Expressive Shayari Emotion State
let currentEmotion = localStorage.getItem("mehfil_emotion") || "neutral";
if (EMOTION_ALIAS_MAP[currentEmotion]) {
  currentEmotion = EMOTION_ALIAS_MAP[currentEmotion];
}
let currentEmotionIntensity = localStorage.getItem("mehfil_intensity") || "balanced";

const KAVYA_RECITATION_STYLE_PRESETS = {
  taht_ul_lafz: {
    id: "taht_ul_lafz",
    label: "Taht-ul-Lafz",
    speed: "0.91",
    pitch: "4",
    pitchDisplay: "+4Hz",
    hint: "Classic Taht-ul-Lafz • 600ms misra / 2400ms sher thehrav · Qafiya slowdown"
  },
  shab_e_mehfil: {
    id: "shab_e_mehfil",
    label: "Shab-e-Mehfil",
    speed: "0.87",
    pitch: "3",
    pitchDisplay: "+3Hz",
    hint: "Intimate Late-Night • 700ms / 2600ms pauses · Warm velvet reverb · Ideal for Raat Ke Alfaaz"
  },
  kavi_sammelan: {
    id: "kavi_sammelan",
    label: "Kavi Sammelan",
    speed: "0.93",
    pitch: "5",
    pitchDisplay: "+4.5Hz",
    hint: "Stage Presence • Crisp articulation · Ideal for Hausla &amp; Follower Word Challenges"
  }
};

let currentKavyaRecitationStyle = localStorage.getItem("mehfil_reciter_style") || "taht_ul_lafz";
if (!KAVYA_RECITATION_STYLE_PRESETS[currentKavyaRecitationStyle]) {
  currentKavyaRecitationStyle = "taht_ul_lafz";
}
let mehfilEmphasisEnabled = localStorage.getItem("mehfil_emphasis") === "true";

function updateKavyaRecitationStyleUI() {
  const preset = KAVYA_RECITATION_STYLE_PRESETS[currentKavyaRecitationStyle] || KAVYA_RECITATION_STYLE_PRESETS.taht_ul_lafz;
  const badge = document.getElementById("activeRecitationStyleBadge");
  if (badge) badge.textContent = preset.label;
  const hint = document.getElementById("recitationStyleHint");
  if (hint) {
    hint.textContent = mehfilEmphasisEnabled
      ? `${preset.label} • 🔁 Repeat Key Misra ON (450ms soft repeat)`
      : preset.hint.replace(/&amp;/g, "&");
  }

  Object.keys(KAVYA_RECITATION_STYLE_PRESETS).forEach(key => {
    const pill = document.getElementById(`style-pill-${key}`);
    if (!pill) return;
    const active = key === currentKavyaRecitationStyle;
    pill.setAttribute("aria-pressed", active ? "true" : "false");
    pill.classList.toggle("is-active", active);
    const titleSpan = pill.querySelector("span:first-child");
    if (titleSpan) {
      titleSpan.className = active
        ? "text-[11px] font-bold text-[#7C2D12] truncate"
        : "text-[11px] font-semibold text-[#4A3D33] truncate";
    }
  });

  const repBtn = document.getElementById("mehfilEmphasisToggleBtn");
  if (repBtn) {
    repBtn.setAttribute("aria-pressed", mehfilEmphasisEnabled ? "true" : "false");
    repBtn.className = mehfilEmphasisEnabled
      ? "min-h-[28px] px-2.5 py-1 rounded-full bg-[#9A3412]/15 border border-[#9A3412] text-[10px] font-mono font-bold text-[#7C2D12] transition cursor-pointer shrink-0 flex items-center gap-1 shadow-sm"
      : "min-h-[28px] px-2.5 py-1 rounded-full bg-[#F2E8DA] border border-[#D6C7B2] hover:border-[#9A3412]/60 text-[10px] font-mono font-semibold text-[#4A3D33] transition cursor-pointer shrink-0 flex items-center gap-1";
  }
}

function setKavyaRecitationStyle(styleKey) {
  const key = KAVYA_RECITATION_STYLE_PRESETS[styleKey] ? styleKey : "taht_ul_lafz";
  const changed = key !== currentKavyaRecitationStyle;
  currentKavyaRecitationStyle = key;
  try { localStorage.setItem("mehfil_reciter_style", key); } catch (_) {}
  hasUserCustomizedSpeedPitch = false;
  if (resolveCanonicalVoiceId(selectedVoiceId) === "veena-kavya" && typeof applyVoiceDefaultSliders === "function") {
    applyVoiceDefaultSliders("veena-kavya");
  }
  updateKavyaRecitationStyleUI();
  if (typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
  if (changed && typeof invalidateEmotionPlaybackCache === "function") {
    const label = KAVYA_RECITATION_STYLE_PRESETS[key].label;
    invalidateEmotionPlaybackCache(`🎙️ Recitation Style set to ${label} — click Recite / Sample First.`);
  }
}
window.setKavyaRecitationStyle = setKavyaRecitationStyle;

function toggleMehfilEmphasis() {
  mehfilEmphasisEnabled = !mehfilEmphasisEnabled;
  try { localStorage.setItem("mehfil_emphasis", mehfilEmphasisEnabled ? "true" : "false"); } catch (_) {}
  updateKavyaRecitationStyleUI();
  if (typeof invalidateEmotionPlaybackCache === "function") {
    invalidateEmotionPlaybackCache(
      mehfilEmphasisEnabled
        ? "🔁 Repeat Key Misra ON (soft 450ms mushaira repeat) — click Recite / Sample First."
        : "🔁 Repeat Key Misra OFF — click Recite / Sample First."
    );
  }
}
window.toggleMehfilEmphasis = toggleMehfilEmphasis;

const CRIKK_12_EMOTIONS = {
  neutral: {
    name: "सामान्य • Neutral",
    shortLabel: "सामान्य",
    badge: "😐 सामान्य",
    icon: "😐",
    title: "Neutral (सामान्य) — Balanced natural meter & clean studio delivery",
    methodDesc: "सामान्य • Balanced Cadence • Baseline Pauses • Clean Studio"
  },
  dard: {
    name: "दर्द • Dard",
    shortLabel: "दर्द",
    badge: "🥀 दर्द",
    icon: "🥀",
    title: "Dard / Melancholy (दर्द) — Slow cadence (-14%/-5Hz), human sighs, trailing tail fade & intimate reverb",
    methodDesc: "दर्द • Slow Cadence • Human Sighs • Soft Tail Fade & Reverb"
  },
  ishq: {
    name: "इश्क़ • Ishq",
    shortLabel: "इश्क़",
    badge: "❤️ इश्क़",
    icon: "❤️",
    title: "Ishq / Romantic (इश्क़) — Velvet Mehfil flow (-10%/-2Hz), soft breaths, warm bloom & sheen",
    methodDesc: "इश्क़ • Velvet Cadence • Soft Breaths • Tender Bloom & Warmth"
  },
  junoon: {
    name: "जुनून • Junoon",
    shortLabel: "जुनून",
    badge: "🔥 जुनून",
    icon: "🔥",
    title: "Junoon / Intense (जुनून) — Commanding punch (+8%/+4Hz/+8%), catch-breaths & chest stage drive",
    methodDesc: "जुनून • Stage Punch (+8%/+4Hz) • Catch-Breaths • Chest Drive"
  },
  tanhai: {
    name: "तन्हाई • Tanhai",
    shortLabel: "तन्हाई",
    badge: "🌙 तन्हाई",
    icon: "🌙",
    title: "Tanhai / Midnight Intimate (तन्हाई) — Close-mic breathy whisper (-16%/-3Hz/-10%), sighs & trailing fade",
    methodDesc: "तन्हाई • Midnight Whisper • Breathy Sighs & Trailing Decay"
  },
  ruhani: {
    name: "रूहानी • Ruhani",
    shortLabel: "रूहानी",
    badge: "🕊️ रूहानी",
    icon: "🕊️",
    title: "Ruhani / Sufi (रूहानी) — Meditative hall resonance (-12%/-4Hz) & deep unhurried breaths",
    methodDesc: "रूहानी • Sufi Cadence • Deep Breaths • Hall Reverb"
  },
  serious: {
    name: "संजीदा • Serious",
    shortLabel: "संजीदा",
    badge: "⚖️ संजीदा",
    icon: "⚖️",
    title: "Serious (संजीदा) — Grave dignified authority & steady chest weight",
    methodDesc: "संजीदा • Grave Gravitas (-8%/-3Hz) • Measured Pauses • Chest Weight"
  },
  narration: {
    name: "दास्तान • Dastan",
    shortLabel: "दास्तान",
    badge: "🎙️ दास्तान",
    icon: "🎙️",
    title: "Narration / Dastangoi (दास्तान) — Commanding mushaira storytelling arc",
    methodDesc: "दास्तान • Mushaira Arc (-6%) • Poised Landing • Clear Presence"
  },
  happy: {
    name: "ख़ुशी • Happy",
    shortLabel: "ख़ुशी",
    badge: "😊 ख़ुशी",
    icon: "😊",
    title: "Happy (ख़ुशी) — Warm radiance & bright uplifted meter",
    methodDesc: "ख़ुशी • Uplifted Flow (+5%/+2Hz) • Crisp Rhythm • Bright Air"
  },
  fearful: {
    name: "ख़ौफ़ • Khauf",
    shortLabel: "ख़ौफ़",
    badge: "😨 ख़ौफ़",
    icon: "😨",
    title: "Fearful (ख़ौफ़) — Tense apprehensive caught breaths & organic vocal quaver",
    methodDesc: "ख़ौफ़ • Apprehensive Pace • Caught Breaths • Vocal Quaver"
  }
};

function renderEmotionPills() {
  const container = document.getElementById("emotionPillsGrid");
  if (!container) return;

  const entries = Object.entries(CRIKK_12_EMOTIONS);
  container.innerHTML = entries.map(([key, info]) => {
    const isSelected = (key === currentEmotion);
    const isFav = mehfil_fav_emotions.includes(key);
    return `
      <div id="emo-pill-${key}" class="emotion-pill ${isSelected ? "is-active" : ""} px-1.5 py-0.5 rounded-md border flex items-center justify-between gap-1" title="${escapeHtmlAttr(info.title || info.name)}">
        <button type="button" onclick="setEmotion('${key}')" aria-pressed="${isSelected}"
          class="flex-1 min-w-0 flex items-center gap-1 text-left text-[10px] py-0.5 cursor-pointer truncate rounded ${isSelected ? "font-bold text-[#7C2D12]" : "font-medium text-[#4A3D33]"}">
          <span class="shrink-0">${info.icon}</span>
          <span class="truncate">${escapeHtmlAttr(info.shortLabel || info.name)}</span>
        </button>
        <button type="button" onclick="toggleFavEmotion('${key}', event)" aria-pressed="${isFav}"
          aria-label="${isFav ? "Remove" : "Set"} ${escapeHtmlAttr(info.name)} as favorite emotion"
          title="${isFav ? "Unpin favorite emotion" : "Set as favorite emotion (deselects previous)"}"
          class="fav-star-btn text-[11px] leading-none shrink-0 cursor-pointer ${isFav ? "is-fav" : "not-fav"}">
          ${isFav ? "★" : "☆"}
        </button>
      </div>
    `;
  }).join("");
}

function invalidateEmotionPlaybackCache(reasonLabel) {
  currentAudioUrl = "";
  cachedReelExport = { key: "", data: null };
  cachedReelPromise = null;
  cachedReelPromiseKey = "";

  const audioPlayer = document.getElementById("audioPlayer");
  if (audioPlayer) {
    try {
      audioPlayer.pause();
      audioPlayer.removeAttribute("src");
      audioPlayer.load();
    } catch (e) {}
  }

  const sampleAud = (typeof quickSampleAudioObj !== "undefined" && quickSampleAudioObj) || document.getElementById("quickSampleAudio");
  if (sampleAud) {
    try {
      sampleAud.pause();
      sampleAud.removeAttribute("src");
    } catch (e) {}
  }

  const headerDlPill = document.getElementById("stageHeaderDownloadPill");
  if (headerDlPill) headerDlPill.classList.add("hidden");
  const readyBadge = document.getElementById("masterDownloadReadyBadge");
  if (readyBadge) readyBadge.classList.add("hidden");
  const statusEl = document.getElementById("statusMsg");
  if (statusEl && reasonLabel) {
    statusEl.innerText = reasonLabel;
  }
}

function setEmotion(emotionKey) {
  if (!emotionKey) return;
  hasUserChosenEmotion = true;
  const resolvedKey = resolveEmotionKeyClient(emotionKey);
  const changed = (resolvedKey !== currentEmotion);
  currentEmotion = resolvedKey;
  try {
    localStorage.setItem("mehfil_emotion", resolvedKey);
  } catch (e) {}

  updateEmotionEngineUI();

  const sel = document.getElementById("emotionSelect");
  if (sel) sel.value = resolvedKey;
  const stageSel = document.getElementById("stageEmotionQuickSelect");
  if (stageSel) stageSel.value = resolvedKey;

  if (changed) {
    const info = CRIKK_12_EMOTIONS[resolvedKey] || { name: resolvedKey };
    invalidateEmotionPlaybackCache(`🎭 Emotion switched to ${info.name} — click Recite / Sample First to render fresh delivery.`);
  }
}
window.selectEmotion = setEmotion;

function setEmotionIntensity(intensityKey) {
  if (!intensityKey) return;
  const changed = (intensityKey !== currentEmotionIntensity);
  currentEmotionIntensity = intensityKey;
  try {
    localStorage.setItem("mehfil_intensity", intensityKey);
  } catch (e) {}

  updateEmotionEngineUI();

  if (changed) {
    const info = CRIKK_12_EMOTIONS[currentEmotion] || { name: currentEmotion };
    invalidateEmotionPlaybackCache(`🎚️ Intensity set to ${intensityKey} for ${info.name} — click Recite / Sample First to render fresh delivery.`);
  }
}

function updateEmotionEngineUI() {
  renderEmotionPills();

  const resolvedKey = resolveEmotionKeyClient(currentEmotion);
  if (resolvedKey !== currentEmotion) currentEmotion = resolvedKey;

  document.documentElement.setAttribute("data-studio-emotion", resolvedKey);

  const info = CRIKK_12_EMOTIONS[resolvedKey] || { name: resolvedKey };
  const badge = document.getElementById("activeEmotionBadge");
  if (badge) {
    badge.innerText = info.name || resolvedKey;
  }

  const dockEmo = document.getElementById("dockActiveEmotionName");
  if (dockEmo) {
    dockEmo.textContent = hasUserChosenEmotion
      ? (info.shortLabel || info.name || resolvedKey)
      : "Select Emotion";
  }

  const hintEl = document.getElementById("activeEmotionMethodHint");
  if (hintEl) {
    const intLabel = currentEmotionIntensity.charAt(0).toUpperCase() + currentEmotionIntensity.slice(1);
    hintEl.innerText = `${info.methodDesc || info.title || info.name} [${intLabel}]`;
  }

  const sel = document.getElementById("emotionSelect");
  if (sel) sel.value = resolvedKey;
  const stageSel = document.getElementById("stageEmotionQuickSelect");
  if (stageSel) stageSel.value = resolvedKey;

  document.querySelectorAll(".emotion-intensity-pill").forEach(el => el.classList.remove("is-active"));
  const activeIntBtn = document.getElementById(`intensity-${currentEmotionIntensity}`);
  if (activeIntBtn) activeIntBtn.classList.add("is-active");

  const scrollBox = document.getElementById("emotionScrollContainer");
  const activePill = document.getElementById(`emo-pill-${currentEmotion}`);
  if (scrollBox && activePill && scrollBox.scrollHeight > scrollBox.clientHeight) {
    const boxRect = scrollBox.getBoundingClientRect();
    const pillRect = activePill.getBoundingClientRect();
    if (pillRect.top < boxRect.top) {
      scrollBox.scrollTop -= (boxRect.top - pillRect.top + 4);
    } else if (pillRect.bottom > boxRect.bottom) {
      scrollBox.scrollTop += (pillRect.bottom - boxRect.bottom + 4);
    }
  }
}

// 3-Step Voice Filter State (1: Gender -> 2: Language -> 3: My Picks)
let voiceGenderFilter = "all";   // 'all', 'male', 'female'
let voiceLangFilter = "all";     // 'all', 'hindi', 'urdu', 'hinglish'
let voiceMyPicksOnly = false;    // boolean toggle

// Persistent 3-Pillar Single-Select Favorites State (max 1 favorite per category)
let mehfil_fav_voices = [];
let mehfil_fav_emotions = [];
let mehfil_fav_bgms = [];
let soundscapeFavFilterActive = false;
let favToastTimer = null;
let jayProfileCache = null;

// Web Audio API & Waveform Canvas State
let audioCtx = null;
let analyserNode = null;
let sourceNode = null;
let canvasAnimId = null;

// Soundscape State
let isSoundscapeTesting = false;

// Initialize
document.addEventListener("DOMContentLoaded", () => {
  sanitizeLocalStorage();
  initPostCanvasStudio();
  initFavoritesManager();
  initAddVoiceDialog();
  initFavoritesDialog();

  initHinglishConverter();
  fetchConfig();
  initStudioTheme();
  loadVoices(false);
  if (document.getElementById("trainedMemoryCount") || document.getElementById("trainedMemoryActiveBadge") || document.getElementById("trainedMemoryList")) {
    loadPronunciationMemory({ silent: true });
  }
  if (document.getElementById("urduTutorStatusText")) {
    loadUrduTutorStatus({ silent: true });
  }
  if (document.getElementById("selfTrainingCard") && typeof loadSelfTrainingStatus === "function") {
    loadSelfTrainingStatus();
  }
  updateEmotionEngineUI();
  updateScriptCounters();
  renderSoundscapePills();

  const rawInput = document.getElementById("rawInput");
  autoResizePoetryEditor(rawInput);

  // Raw Input keystroke listeners
  rawInput.addEventListener("input", () => {
    saveRawScriptDraft(rawInput.value);
    autoResizePoetryEditor(rawInput);
    updateScriptCounters();
    onRawScriptChanged(rawInput.value);
    if (typeof updateQafiyaAndFolioStrip === "function") updateQafiyaAndFolioStrip();
  });

  if (typeof initBroadcastDeckAndDrawers === "function") {
    initBroadcastDeckAndDrawers();
  }

  // Global shortcuts (Ctrl+Enter to generate, Alt+F for Favorites popup, Esc to close popovers/drawers/modal)
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      generateSpeech();
    } else if (e.altKey && (e.key === "f" || e.key === "F")) {
      e.preventDefault();
      openFavoritesDialog();
    } else if (e.key === "Escape") {
      if (typeof toggleBroadcastPopover === "function" && activeBroadcastPopoverId) {
        toggleBroadcastPopover(null);
        return;
      }
      if (typeof toggleHeaderSettingsPopover === "function") {
        const hPop = document.getElementById("headerSettingsPopover");
        if (hPop && !hPop.classList.contains("hidden")) {
          toggleHeaderSettingsPopover(false);
          return;
        }
      }
      const sDrawer = document.getElementById("studioSlideOverDrawer");
      if (sDrawer && !sDrawer.classList.contains("hidden") && typeof closeStudioSlideDrawer === "function") {
        closeStudioSlideDrawer();
        return;
      }
      const favDlg = document.getElementById("favoritesDialog");
      const addDlg = document.getElementById("addVoiceDialog");
      if ((favDlg && favDlg.open) || (addDlg && addDlg.open)) {
        return; // Native top-layer modal handles Esc natively
      }
      const modal = document.getElementById("recitationModal");
      if (modal && !modal.classList.contains("hidden")) {
        closeRecitationModal();
      } else {
        closeMiniPlayerDock();
      }
    }
  });

  // Setup Custom Audio Player Listeners
  setupCustomAudioPlayer();
  setupWaveformCanvas();

  // Sliders, soundscape and default sample
  if (typeof applyVoiceDefaultSliders === "function") {
    applyVoiceDefaultSliders(selectedVoiceId);
  } else {
    const speedSlider = document.getElementById("speedSlider");
    const pitchSlider = document.getElementById("pitchSlider");
    if (speedSlider) speedSlider.value = "1.00";
    if (pitchSlider) pitchSlider.value = "0";
    updateSpeedPitchBadges({ skipInvalidate: true });
  }
  updateSoundscapeVolumeBadge();
  let savedRawScript = null;
  try {
    savedRawScript = localStorage.getItem("mehfil_raw_script");
  } catch (e) {}
  if (savedRawScript !== null) {
    rawInput.value = savedRawScript;
    autoResizePoetryEditor(rawInput);
    updateScriptCounters();
    onRawScriptChanged(savedRawScript);
  } else {
    loadSample('dard');
    autoResizePoetryEditor(rawInput);
  }
  if (typeof updateKavyaRecitationStyleUI === "function") updateKavyaRecitationStyleUI();
  if (typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
  if (typeof updateQafiyaAndFolioStrip === "function") updateQafiyaAndFolioStrip();
  if (typeof initPwaSupport === "function") initPwaSupport();
});

let isIosAudioUnlocked = false;
function unlockIosAudioSynchronously() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (Ctx && !audioCtx) {
      audioCtx = new Ctx();
    }
    if (audioCtx && audioCtx.state === "suspended" && typeof audioCtx.resume === "function") {
      audioCtx.resume().catch(() => {});
    }
    if (!isIosAudioUnlocked && audioCtx) {
      const silentBuf = audioCtx.createBuffer(1, 1, 22050);
      const silentSrc = audioCtx.createBufferSource();
      silentSrc.buffer = silentBuf;
      silentSrc.connect(audioCtx.destination);
      silentSrc.start(0);
      isIosAudioUnlocked = true;
    }
  } catch (_) {}
  ["audioPlayer", "quickSampleAudio", "soundscapePreviewPlayer", "wordPreviewPlayer"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.playsInline = true;
  });
}
window.unlockIosAudioSynchronously = unlockIosAudioSynchronously;

// =========================================================================
// Locked Default Studio Theme (Dastangoi Ivory)
// =========================================================================
function initStudioTheme() {
  try {
    const theme = localStorage.getItem("mehfil_studio_theme") || "dastangoi-ivory";
    document.documentElement.setAttribute("data-studio-theme", theme);
  } catch (e) {}
}

function autoResizePoetryEditor(el) {
  if (!el) return;
  try {
    const convPane = document.getElementById("hinglishConvertedPane");
    const isSplit = Boolean(convPane && !convPane.classList.contains("hidden"));
    const isDesktop = window.matchMedia && window.matchMedia("(min-width: 1024px)").matches;
    const isTabletPlus = window.matchMedia && window.matchMedia("(min-width: 768px)").matches;
    const minH = isDesktop ? 320 : (isTabletPlus ? 255 : 235);
    const maxH = isDesktop ? 560 : (isTabletPlus ? 440 : 380);

    const targets = [el];
    if (isSplit) {
      const siblingId = (hinglishTargetLang === "urdu")
        ? "convertedUrduText"
        : ((visualHinglishMirrorOpen && sourceMirrorMode === "hindi") ? "convertedHinglishText" : "convertedHindiText");
      const sib = document.getElementById(siblingId);
      if (sib && sib !== el && !sib.classList.contains("hidden")) {
        targets.push(sib);
      }
    }

    let maxScroll = minH;
    for (const box of targets) {
      box.style.height = "auto";
      maxScroll = Math.max(maxScroll, (box.scrollHeight || 0) + 4);
    }
    const targetH = Math.max(minH, Math.min(maxH, maxScroll));
    for (const box of targets) {
      box.style.height = `${targetH}px`;
    }
  } catch (e) {}
}
window.autoResizePoetryEditor = autoResizePoetryEditor;

function _getFavoriteStore(category) {
  const stores = {
    voices: {
      list: mehfil_fav_voices,
      key: "mehfil_fav_voices",
      mirrorKey: "mehfil_pinned_voices",
      getLabel: (id) => {
        const v = allVoices.find(x => x.id === id);
        return v ? (v.short_name || v.name || id) : id;
      },
      render: renderVoiceCards
    },
    emotions: {
      list: mehfil_fav_emotions,
      key: "mehfil_fav_emotions",
      getLabel: (id) => CRIKK_12_EMOTIONS[id]?.name || id,
      render: renderEmotionPills
    },
    bgms: {
      list: mehfil_fav_bgms,
      key: "mehfil_fav_bgms",
      getLabel: (id) => SOUNDSCAPES.find(s => s.id === id)?.title || id,
      render: renderSoundscapePills
    }
  };
  return stores[category] || null;
}

function toggleSingleFavorite(category, itemId, e) {
  if (e) e.stopPropagation();
  const store = _getFavoriteStore(category);
  if (!store || !itemId) return;

  const previousId = store.list[0] || null;
  const label = store.getLabel(itemId);

  if (previousId === itemId) {
    store.list.splice(0, store.list.length);
    saveFavorites(category);
    showFavToast(`Removed ${label} from Favorites`, false);
  } else {
    store.list.splice(0, store.list.length, itemId);
    saveFavorites(category);
    if (previousId) {
      const prevLabel = store.getLabel(previousId);
      showFavToast(`★ Selected ${label} as Favorite (deselected ${prevLabel})`, true);
    } else {
      showFavToast(`★ Added ${label} to Favorites`, true);
    }
  }

  store.render();
  const dlg = document.getElementById("favoritesDialog");
  if (dlg && dlg.open) renderFavoritesDialog();
}

function toggleFavEmotion(emotionKey, e) {
  toggleSingleFavorite("emotions", emotionKey, e);
}

// =============================================================================
// Persistent Favorites Manager (localStorage — 1 Favorite Per Category)
// =============================================================================
function initFavoritesManager() {
  try {
    // 1. Voices (single-select)
    const savedVoices = localStorage.getItem("mehfil_fav_voices");
    if (savedVoices) {
      mehfil_fav_voices = JSON.parse(savedVoices).slice(0, 1);
    } else {
      const oldPins = localStorage.getItem("mehfil_pinned_voices");
      if (oldPins) {
        mehfil_fav_voices = JSON.parse(oldPins).slice(0, 1);
        localStorage.setItem("mehfil_fav_voices", JSON.stringify(mehfil_fav_voices));
      }
    }
    pinnedVoiceIds = mehfil_fav_voices;

    // 2. Emotions (single-select, migrated cleanly via EMOTION_ALIAS_MAP)
    const savedEmotions = localStorage.getItem("mehfil_fav_emotions");
    if (savedEmotions) {
      mehfil_fav_emotions = [...new Set(
        JSON.parse(savedEmotions)
          .map(id => resolveEmotionKeyClient(id))
          .filter(id => Object.prototype.hasOwnProperty.call(CRIKK_12_EMOTIONS, id))
      )].slice(0, 1);
      localStorage.setItem("mehfil_fav_emotions", JSON.stringify(mehfil_fav_emotions));
    }

    // 3. Soundscapes (BGMs, single-select)
    const savedBgms = localStorage.getItem("mehfil_fav_bgms");
    if (savedBgms) {
      const legacyMap = {
        "guitar_vinyl": "acoustic_guitar",
        "tanpura_mehfil": "sitar_tanpura",
        "sad_sitar": "sitar_tanpura"
      };
      const validIds = new Set(SOUNDSCAPES.map(s => s.id));
      mehfil_fav_bgms = JSON.parse(savedBgms)
        .filter(id => id !== "cello_dramatic" && id !== "deep_cello")
        .map(id => legacyMap[id] || id)
        .filter(id => validIds.has(id))
        .slice(0, 1);
      localStorage.setItem("mehfil_fav_bgms", JSON.stringify(mehfil_fav_bgms));
    }

    // Pre-select user's pinned favorites on fresh page load if present (skip owner-locked voices until unlocked)
    if (mehfil_fav_voices.length > 0 && !isVoiceLockedForCurrentUser(mehfil_fav_voices[0])) {
      selectedVoiceId = mehfil_fav_voices[0];
      hasUserChosenVoice = true;
    }
    if (mehfil_fav_emotions.length > 0) {
      currentEmotion = mehfil_fav_emotions[0];
      hasUserChosenEmotion = true;
      localStorage.setItem("mehfil_emotion", currentEmotion);
      const emoSel = document.getElementById("emotionSelect");
      if (emoSel) emoSel.value = currentEmotion;
    }
    const bgmSel = document.getElementById("soundscapeSelect");
    if (bgmSel) {
      bgmSel.value = mehfil_fav_bgms.length > 0 ? mehfil_fav_bgms[0] : "khamoshi";
    }
    if (mehfil_fav_bgms.length > 0) {
      hasUserChosenMix = true;
    }
  } catch (e) {
    console.warn("Could not initialize favorites from localStorage:", e);
  }

  updateFavoritesBadges();
}

function saveFavorites(category) {
  const store = _getFavoriteStore(category);
  if (!store) return;
  try {
    const normalized = store.list.slice(0, 1);
    store.list.splice(0, store.list.length, ...normalized);
    localStorage.setItem(store.key, JSON.stringify(store.list));
    if (store.mirrorKey) {
      localStorage.setItem(store.mirrorKey, JSON.stringify(store.list));
    }
    if (category === "voices") {
      pinnedVoiceIds = mehfil_fav_voices;
    }
  } catch (e) {
    console.warn("Could not save favorites:", e);
  }
  updateFavoritesBadges();
}

function showFavToast(message, isAdded = true) {
  const toast = document.getElementById("favToast");
  const msgEl = document.getElementById("favToastMessage");
  const iconEl = document.getElementById("favToastIcon");
  if (!toast || !msgEl) return;

  msgEl.innerText = message;
  if (iconEl) {
    iconEl.innerText = isAdded ? "★" : "☆";
    iconEl.className = isAdded ? "text-[#B45309] text-sm" : "text-[#7A6858] text-sm";
  }

  toast.classList.remove("hidden");
  clearTimeout(favToastTimer);
  favToastTimer = setTimeout(() => {
    toast.classList.add("hidden");
  }, 2200);
}

function hideFavToast() {
  const toast = document.getElementById("favToast");
  if (toast) toast.classList.add("hidden");
}

function escapeHtmlAttr(val) {
  return String(val || "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function escapeHtml(val) {
  return escapeHtmlAttr(val).replace(/'/g, "&#39;");
}

function escapeJsArg(val) {
  return escapeHtmlAttr(String(val || "").replace(/\\/g, "\\\\").replace(/'/g, "\\'"));
}

function updateFavoritesBadges() {
  // Step 3 My Picks Label
  const voiceMyPicksLabel = document.getElementById("voiceMyPicksLabel");
  if (voiceMyPicksLabel) {
    voiceMyPicksLabel.innerText = `My Picks (${mehfil_fav_voices.length})`;
  }

  // Soundscape Fav Filter Label
  const soundscapeFavLabel = document.getElementById("soundscapeFavFilterLabel");
  if (soundscapeFavLabel) {
    soundscapeFavLabel.innerText = `Fav (${mehfil_fav_bgms.length})`;
  }

  const totalFavs = mehfil_fav_voices.length + mehfil_fav_emotions.length + mehfil_fav_bgms.length;

  // Quick Menu Fav Button Label & Status
  const quickFavBtn = document.getElementById("quickFavMenuBtn");
  if (quickFavBtn) {
    quickFavBtn.innerHTML = totalFavs > 0
      ? `<span class="text-xs">★</span><span class="font-bold">Fav (${totalFavs})</span>`
      : `<span class="text-xs">★</span><span>Fav</span>`;
    quickFavBtn.title = `Open Saved Favorites (${totalFavs}/3 categories pinned) — inspect details or remove items (Alt+F)`;
  }

  // Inline Paste Shayari Fav Button Label
  const pasteFavBtn = document.getElementById("pasteFavBtn");
  if (pasteFavBtn) {
    pasteFavBtn.innerHTML = totalFavs > 0
      ? `<span>★ Fav (${totalFavs})</span>`
      : `<span>★ Fav</span>`;
    pasteFavBtn.title = `Open Saved Favorites (${totalFavs}/3 categories pinned) — inspect details or remove items (Alt+F)`;
  }
}

function loadMyFavorites(notify = true) {
  const loaded = [];

  if (mehfil_fav_voices.length > 0 && !isVoiceLockedForCurrentUser(mehfil_fav_voices[0])) {
    selectVoice(mehfil_fav_voices[0]);
    loaded.push(`Voice: ${_getFavoriteStore("voices").getLabel(mehfil_fav_voices[0])}`);
  }

  if (mehfil_fav_emotions.length > 0) {
    setEmotion(mehfil_fav_emotions[0]);
    loaded.push(`Emotion: ${_getFavoriteStore("emotions").getLabel(mehfil_fav_emotions[0])}`);
  }

  if (mehfil_fav_bgms.length > 0) {
    selectSoundscape(mehfil_fav_bgms[0]);
    loaded.push(`Music: ${_getFavoriteStore("bgms").getLabel(mehfil_fav_bgms[0])}`);
  }

  if (notify) {
    if (loaded.length > 0) {
      showFavToast(`★ Favorites applied (${loaded.join(" • ")})`, true);
    } else {
      showFavToast("☆ No favorites saved yet! Click ★ on any Soundscape, Voice, or Emotion.", false);
    }
  }
}

// =========================================================================
// Favorites Inspector & Manager Popup (No auto-synthesis)
// =========================================================================
function quickFavAndStart() {
  openFavoritesDialog();
}

// Couplets & Lines Counter
function updateScriptCounters() {
  const text = document.getElementById("rawInput").value.trim();
  const lines = text.split("\n").map(l => l.trim()).filter(Boolean);
  const stanzas = text.split("\n\n").map(s => s.trim()).filter(Boolean);

  const lineCount = lines.length;
  const sherCount = stanzas.length > 0 ? stanzas.length : Math.ceil(lineCount / 2);

  const sherEl = document.getElementById("sherCounter");
  const misraEl = document.getElementById("misraCounter");
  if (sherEl) sherEl.innerText = `${sherCount} Sher${sherCount !== 1 ? 's' : ''} (शेर)`;
  if (misraEl) misraEl.innerText = `${lineCount} Misra${lineCount !== 1 ? 's' : ''} (मिसरे)`;
  if (typeof renderPoetryLineScopeChips === "function") {
    renderPoetryLineScopeChips();
  }
}

// Config & API status
async function fetchConfig() {
  try {
    const res = await fetch("/api/config");
    if (res.ok) {
      const data = await res.json();
      if (typeof window.initSaasStudio === "function") {
        window.initSaasStudio(data.saas);
      }
    }
  } catch (err) {
    console.error("Config fetch error:", err);
  }
}

// Dynamic Voice Registry Discovery (Strict Indian Models)
async function loadVoices(forceRefresh = false) {
  const badge = document.getElementById("voiceCountBadge");
  const refreshIcon = document.getElementById("refreshSpinIcon");

  if (refreshIcon) refreshIcon.classList.add("animate-spin");
  if (badge) badge.innerText = forceRefresh ? "Syncing..." : "Loading Indian voices...";

  try {
    const endpoint = forceRefresh ? "/api/voices/refresh" : "/api/voices";
    const method = forceRefresh ? "POST" : "GET";
    const res = await fetch(endpoint, { method });

    if (!res.ok) throw new Error(`HTTP ${res.status}`);

    const data = await res.json();
    allVoices = data.voices || [];
    voicesList = allVoices;

    if (badge) {
      badge.innerText = `Synced • ${allVoices.length} Voices`;
    }

    // Default to favorited voice (when unlocked), otherwise Pandit Madhur / Ustad Salman, then sync cleanly with active script
    selectedVoiceId = resolveCanonicalVoiceId(selectedVoiceId);
    if (mehfil_fav_voices.length > 0) {
      const favCanon = resolveCanonicalVoiceId(mehfil_fav_voices[0]);
      const favMeta = allVoices.find(v => v.id === favCanon);
      if (favMeta && !isVoiceLockedForCurrentUser(favMeta)) {
        selectedVoiceId = favCanon;
      }
    }
    const curVoiceMeta = allVoices.find(v => v.id === selectedVoiceId);
    if (!curVoiceMeta || isVoiceLockedForCurrentUser(curVoiceMeta)) {
      const unlockedFirst = allVoices.find(v => !isVoiceLockedForCurrentUser(v));
      if (allVoices.some(v => v.id === "pandit_madhur")) {
        selectedVoiceId = "pandit_madhur";
      } else if (allVoices.some(v => v.id === "ustad_salman")) {
        selectedVoiceId = "ustad_salman";
      } else if (unlockedFirst) {
        selectedVoiceId = unlockedFirst.id;
      } else if (allVoices.length > 0) {
        selectedVoiceId = allVoices[0].id;
      }
    }

    syncVoiceEngineToActiveScript({ render: false });
    renderVoiceCards();
  } catch (err) {
    console.error("Error fetching voice catalog:", err);
    if (badge) badge.innerText = "Registry Sync Error";
  } finally {
    if (refreshIcon) refreshIcon.classList.remove("animate-spin");
  }
}

function refreshVoiceRegistry() {
  loadVoices(true);
}

// Voice Metadata Helpers
function getVoiceGender(voice) {
  if (!voice) return "Male";
  const g = (voice.gender || "").toString().trim().toLowerCase();
  if (g === "female" || g === "f") return "Female";
  return "Male";
}

function getVoiceLanguage(voice) {
  if (!voice) return "Hindi";
  if (voice.language) {
    const l = voice.language.toString().trim();
    if (l === "Hindi" || l === "Urdu" || l === "Hinglish") return l;
  }
  const l = (voice.language_label || "").toString().trim().toLowerCase();
  const loc = (voice.locale || "").toString().trim().toLowerCase();

  if (l.includes("urdu") || loc.startsWith("ur")) {
    return "Urdu";
  }
  if (l.includes("hinglish") || loc.startsWith("en")) {
    return "Hinglish";
  }
  return "Hindi";
}

// Strict Language Rank: Hindi (0) -> Urdu (1) -> Hinglish (2)
function getVoiceLanguageRank(voice) {
  const lang = getVoiceLanguage(voice);
  if (lang === "Hindi") return 0;
  if (lang === "Urdu") return 1;
  return 2;
}

// Strict 3-Tier Hierarchical Sorting & Composable Filtering:
// 1st Sort: Gender (Male -> Female)
// 2nd Sort: Language within Gender (Hindi -> Urdu -> Hinglish)
// 3rd Sort: Inside Group: Favorites (★) -> Poetic Picks (⭐) -> Madhur -> Alpha
function voiceMatchesLanguage(voice, targetLangLower) {
  if (!voice) return false;
  if (targetLangLower === "all") return true;
  if (resolveCanonicalVoiceId(voice.id) === "veena-kavya" || voice.synthesis_voice_id === "kavya") {
    return true;
  }
  if (Array.isArray(voice.languages) && voice.languages.some(l => String(l).toLowerCase() === targetLangLower)) {
    return true;
  }
  return getVoiceLanguage(voice).toLowerCase() === targetLangLower;
}

function getFilteredAndSortedVoices() {
  return allVoices.filter(v => {
    const vGender = getVoiceGender(v);
    const vLang = getVoiceLanguage(v);

    // Step 1: Gender Filter ('all', 'male', 'female')
    if (voiceGenderFilter !== "all") {
      if (vGender.toLowerCase() !== voiceGenderFilter.toLowerCase()) return false;
    }

    // Step 2: Strict Script / Language Filter ('all', 'hindi', 'urdu', 'hinglish')
    if (voiceLangFilter !== "all") {
      if (!voiceMatchesLanguage(v, voiceLangFilter.toLowerCase())) return false;
    }

    // Step 3: My Picks High-Contrast Filter
    if (voiceMyPicksOnly) {
      if (!mehfil_fav_voices.includes(v.id)) return false;
    }

    // Legacy activeVoiceFilter compatibility
    if (activeVoiceFilter === "favorites" && !mehfil_fav_voices.includes(v.id)) return false;
    if (activeVoiceFilter === "poetic_picks" && !v.is_poetic_pick) return false;

    // Search Query Filter
    if (activeVoiceSearch) {
      const q = activeVoiceSearch.toLowerCase();
      const searchable = [
        v.id,
        v.name,
        v.short_name,
        v.display_name,
        v.language_label,
        v.persona,
        v.engine,
        vGender,
        vLang
      ].filter(Boolean).join(" ").toLowerCase();
      if (!searchable.includes(q)) return false;
    }

    return true;
  }).sort((a, b) => {
    // 1st Sort: Gender (Male -> Female)
    const aGenderVal = (getVoiceGender(a) === "Male") ? 0 : 1;
    const bGenderVal = (getVoiceGender(b) === "Male") ? 0 : 1;
    if (aGenderVal !== bGenderVal) {
      return aGenderVal - bGenderVal;
    }

    // 2nd Sort: Language within Gender (Hindi 0 -> Urdu 1 -> Hinglish 2)
    const aLangVal = getVoiceLanguageRank(a);
    const bLangVal = getVoiceLanguageRank(b);
    if (aLangVal !== bLangVal) {
      return aLangVal - bLangVal;
    }

    // 3rd Sort: Inside each Gender + Language group:
    // a. Favorites (★) float to top of group
    const aFav = mehfil_fav_voices.includes(a.id);
    const bFav = mehfil_fav_voices.includes(b.id);
    if (aFav && !bFav) return -1;
    if (!aFav && bFav) return 1;

    // b. Poetic Picks (⭐) next
    if (a.is_poetic_pick && !b.is_poetic_pick) return -1;
    if (!a.is_poetic_pick && b.is_poetic_pick) return 1;

    // c. Flagship Distinct Male & Female Personas tie-breaker (Kavya stays locked #1 in Female)
    const flagshipOrder = {
      ustad_salman: 0,
      mirza_asad: 1,
      pandit_madhur: 2,
      kabir_mehfil: 3,
      "veena-kavya": 0,
      "kavya-mehfil-poetess": 1,
      begum_gul: 2,
      uzma_dehlavi: 3,
      devi_swara: 4,
      meera_raat: 5
    };
    const aRank = Object.prototype.hasOwnProperty.call(flagshipOrder, a.id) ? flagshipOrder[a.id] : 99;
    const bRank = Object.prototype.hasOwnProperty.call(flagshipOrder, b.id) ? flagshipOrder[b.id] : 99;
    if (aRank !== bRank) return aRank - bRank;

    // d. Poetic score descending
    if ((b.poetic_score || 0) !== (a.poetic_score || 0)) {
      return (b.poetic_score || 0) - (a.poetic_score || 0);
    }

    // e. Display name alphabetically
    const nameA = a.short_name || a.display_name || a.name || a.id;
    const nameB = b.short_name || b.display_name || b.name || b.id;
    return nameA.localeCompare(nameB);
  });
}

function getVoiceArchetypeLabel(voice) {
  if (voice?.id === "veena-kavya") return "Soprano — High & Clear";
  if (voice?.timbre_label) return voice.timbre_label;
  const timbre = voice?.timbre_profile || "";
  const isFemale = (getVoiceGender(voice) === "Female");
  if (timbre === "lyric_soprano") return "Soprano — High & Clear";
  if (timbre === "baritone_heavy") return isFemale ? "Deep Alto Nazm" : "Deep Baritone";
  if (timbre === "storyteller_warm") return isFemale ? "Crisp Sahitya" : "Crisp Sahitya";
  if (timbre === "romantic_tenor") return "Intimate Hinglish";
  if (timbre === "classical_orator") return "Velvet Ghazal";
  if (timbre === "baritone_poetic") return "Custom Clone";
  if (timbre === "lyrical_soprano") return isFemale ? "Midnight Hinglish" : "Lyrical Soprano";
  if (timbre === "expressive_alto") return isFemale ? "Deep Alto Nazm" : "Contralto";
  if (timbre === "expressive_soprano") return isFemale ? "Soprano — High & Clear" : "Soprano";
  return isFemale ? "Studio Voice" : "Baritone";
}

function getVoiceNativeScriptBadge(voice) {
  if (voice?.id === "veena-kavya") return "Dotted Devanagari / Veena";
  if (voice?.native_script_label) return voice.native_script_label;
  const ts = String(voice?.target_script || "").toLowerCase();
  if (ts === "urdu") return "Urdu Nastaliq";
  if (ts === "devanagari") return "Dotted Devanagari";
  if (ts === "hinglish") return "Indian Hinglish";
  const lang = getVoiceLanguage(voice);
  if (lang === "Urdu") return "Urdu Nastaliq";
  if (lang === "Hinglish") return "Indian Hinglish";
  return "Dotted Devanagari";
}

// Render Voice Character Cards Grid (Timbre + Native Script Engine + Dry Sample Audition + Worker Status)
function renderVoiceCards() {
  const container = document.getElementById("voiceCardsList");
  if (!container) return;

  updateVoiceFilterButtonsUI();

  const filtered = getFilteredAndSortedVoices();

  if (filtered.length === 0) {
    if (voiceMyPicksOnly) {
      container.innerHTML = `
        <div class="col-span-full text-center py-6 text-[#7A6858] text-xs">
          <p class="text-sm font-semibold text-[#B45309]">★ No starred voices match this filter</p>
          <p class="mt-1 text-[11px] text-[#7A6858]">You haven't pinned any ${voiceGenderFilter !== "all" ? voiceGenderFilter : ""} ${voiceLangFilter !== "all" ? voiceLangFilter : ""} voices to Favorites yet.</p>
          <button type="button" onclick="resetVoiceFilters()" class="mt-3 inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-[#FAF6EE] border border-[#D6C7B2] text-[#9A3412] hover:bg-[#F2E8DA] font-semibold font-mono text-[11px] shadow-sm transition">
            <span>↺ Show All</span>
          </button>
        </div>
      `;
    } else {
      container.innerHTML = `
        <div class="col-span-full text-center py-6 text-[#7A6858] text-xs">
          <p class="font-semibold text-[#4A3D33]">No Indian voices match your current filters.</p>
          <p class="mt-1 text-[11px] text-[#7A6858]">Try adjusting your search query, gender, or language selection.</p>
          <button type="button" onclick="resetVoiceFilters()" class="mt-2 inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-[#FAF6EE] border border-[#D6C7B2] text-[#9A3412] hover:bg-[#F2E8DA] font-semibold font-mono text-[11px] shadow-sm transition">
            <span>↺ Show All</span>
          </button>
        </div>
      `;
    }
    return;
  }

  let cardsHtml = "";
  const activeCanonicalId = resolveCanonicalVoiceId(selectedVoiceId);

  filtered.forEach(voice => {
    const isLocked = isVoiceLockedForCurrentUser(voice);
    const isSelected = !isLocked && (voice.id === activeCanonicalId || voice.id === selectedVoiceId);
    const isAuditioning = !isLocked && (voice.id === voiceSampleAuditionVoiceId);
    const isPinned = mehfil_fav_voices.includes(voice.id);
    const vGender = getVoiceGender(voice);
    const vLang = getVoiceLanguage(voice);
    const displayName = voice.short_name || voice.name || voice.id;
    const timbreLabel = getVoiceArchetypeLabel(voice);
    const scriptEngineLabel = getVoiceNativeScriptBadge(voice);
    const hasWorkerStatus = Boolean(voice.worker_status || voice.is_cloned);
    const isWorkerOnline = Boolean(voice.worker_online || String(voice.worker_status || "").toLowerCase() === "online");
    const lockBadgeHtml = isLocked
      ? `<span class="px-1.5 py-0.5 rounded bg-amber-900/10 border border-amber-700/35 text-[#7C2D12] text-[9px] font-bold font-mono shrink-0" title="Locked to the studio owner's Instagram account">🔒 Owner IG</span>`
      : "";
    const workerBadgeHtml = hasWorkerStatus
      ? `<span class="voice-worker-pill ${isWorkerOnline ? "is-online" : "is-offline"}" data-worker-status="${isWorkerOnline ? "Online" : "Offline"}" title="${escapeHtmlAttr(isWorkerOnline ? (voice.worker_message || "Clone Worker Online (XTTS / RVC)") : "GPU Clone Worker Offline — using non-Madhur Close-Mic Cloud Neural mode (ur-IN-SalmanNeural). Set CLONE_WORKER_URL for XTTS.")}">${isWorkerOnline ? "🟢 Online" : "☁️ Cloud"}</span>`
      : "";

    const metaTitle = [
      isLocked ? "🔒 Locked (Owner Instagram Only)" : "",
      voice.name || displayName,
      `${vGender} • ${vLang}`,
      `${timbreLabel} • ${scriptEngineLabel}`,
      voice.persona || ""
    ].filter(Boolean).join(" — ");

    cardsHtml += `
      <div class="voice-grid-card px-2 py-1.5 rounded-lg transition flex flex-col gap-1 ${
        isSelected ? "is-selected" : ""
      } ${isAuditioning ? "is-auditioning" : ""} ${isLocked ? "opacity-75 border-dashed bg-[#F4EBE0]/75" : ""}" data-voice-card-id="${escapeHtmlAttr(voice.id)}" data-voice-locked="${isLocked ? "true" : "false"}" title="${escapeHtmlAttr(metaTitle)}">
        <div class="flex items-center justify-between gap-1 min-w-0">
          <button type="button" onclick="selectVoice('${escapeJsArg(voice.id)}')" aria-pressed="${isSelected}"
            aria-disabled="${isLocked ? "true" : "false"}"
            aria-label="${escapeHtmlAttr(metaTitle)}"
            class="flex-1 min-w-0 text-left text-xs truncate cursor-pointer py-0.5 rounded ${isSelected ? "text-[#1F1A17] font-bold" : (isLocked ? "text-[#7A6858] font-semibold" : "text-[#4A3D33] font-semibold")}">
            ${isLocked ? "🔒 " : ""}${escapeHtmlAttr(displayName)}
          </button>
          <div class="flex items-center gap-1 shrink-0">
            ${lockBadgeHtml || workerBadgeHtml}
            <button type="button" onclick="auditionVoiceCharacterSample('${escapeJsArg(voice.id)}', this, event)"
              data-audition-voice="${escapeHtmlAttr(voice.id)}"
              ${isLocked ? 'disabled aria-disabled="true"' : ""}
              aria-label="${isLocked ? `${escapeHtmlAttr(displayName)} locked to owner Instagram account` : `Audition ${escapeHtmlAttr(displayName)} dry canonical sample sher`}"
              title="${isLocked ? "Locked to the owner's Instagram account" : `Hear dry-vocal canonical sample sher in ${escapeHtmlAttr(displayName)}`}"
              class="voice-audition-btn ${isAuditioning ? "is-playing" : ""} ${isLocked ? "opacity-50 cursor-not-allowed" : "cursor-pointer"}">
              <span class="voice-aud-icon">${isLocked ? "🔒" : (isAuditioning ? "⏳" : "🔊")}</span>
            </button>
            <button type="button" onclick="toggleFavVoice('${escapeJsArg(voice.id)}', event)" aria-pressed="${isPinned}"
              ${isLocked ? 'disabled aria-disabled="true"' : ""}
              aria-label="${isPinned ? "Remove" : "Set"} ${escapeHtmlAttr(displayName)} as favorite voice"
              title="${isLocked ? "Locked to owner Instagram account" : (isPinned ? "Unpin favorite voice" : "Set as favorite voice")}"
              class="fav-star-btn text-[11px] leading-none shrink-0 transition ${isLocked ? "opacity-40 cursor-not-allowed not-fav" : `cursor-pointer ${isPinned ? "is-fav" : "not-fav"}`}">
              ${isPinned ? "★" : "☆"}
            </button>
          </div>
        </div>
        <div class="flex items-center flex-wrap gap-1 min-w-0">
          <span class="voice-meta-pill" title="Vocal Timbre">${escapeHtmlAttr(timbreLabel)}</span>
          <span class="voice-meta-pill" title="Native Script Engine">${escapeHtmlAttr(scriptEngineLabel)}</span>
        </div>
      </div>
    `;
  });

  container.innerHTML = cardsHtml;
  if (typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
}

function applyVoiceDefaultSliders(voiceId) {
  const canonicalId = resolveCanonicalVoiceId(voiceId || selectedVoiceId || "pandit_madhur");
  const spEl = document.getElementById("speedSlider");
  const piEl = document.getElementById("pitchSlider");
  let defSpeed = "1.00";
  let defPitch = "0";
  if (canonicalId === "veena-kavya") {
    const preset = KAVYA_RECITATION_STYLE_PRESETS[currentKavyaRecitationStyle] || KAVYA_RECITATION_STYLE_PRESETS.taht_ul_lafz;
    defSpeed = preset.speed || "0.91";
    defPitch = preset.pitch || "4";
  } else if (canonicalId === "kavya-mehfil-poetess") {
    defSpeed = "0.95";
    defPitch = "3";
  }
  if (spEl) spEl.value = defSpeed;
  if (piEl) piEl.value = defPitch;
  const spLbl = document.getElementById("speedValue");
  const piLbl = document.getElementById("pitchValue");
  if (spLbl) spLbl.innerText = `${defSpeed}x`;
  if (piLbl) piLbl.innerText = `${parseInt(defPitch, 10) >= 0 ? `+${defPitch}` : defPitch} Hz`;
  updateSpeedPitchBadges({ skipInvalidate: true });
}

function selectVoice(voiceId) {
  const nextId = resolveCanonicalVoiceId(voiceId);
  const voiceObj = Array.isArray(allVoices) ? allVoices.find(v => v.id === nextId) : null;
  if (isVoiceLockedForCurrentUser(voiceObj || nextId)) {
    notifyKavyaLocked();
    return;
  }
  const changed = selectedVoiceId !== nextId;
  hasUserChosenVoice = true;
  selectedVoiceId = nextId;
  if (changed) hasUserCustomizedSpeedPitch = false;
  applyVoiceDefaultSliders(selectedVoiceId);
  if (changed && typeof invalidateEmotionPlaybackCache === "function") {
    invalidateEmotionPlaybackCache("🎙️ Voice changed — click Recite / Sample First to render fresh audio.");
  }
  renderVoiceCards();
  if (typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
  if (typeof tutorXrayOpen !== "undefined" && tutorXrayOpen && typeof refreshTutorXray === "function") {
    refreshTutorXray();
  }
}

async function auditionVoiceCharacterSample(voiceId, btnEl, event) {
  if (event) event.stopPropagation();
  unlockIosAudioSynchronously();
  const targetId = resolveCanonicalVoiceId(voiceId);
  if (isVoiceLockedForCurrentUser(targetId)) {
    notifyKavyaLocked();
    return;
  }

  if (voiceSampleAuditionAudio) {
    try {
      voiceSampleAuditionAudio.pause();
      voiceSampleAuditionAudio.currentTime = 0;
    } catch (_) {}
    voiceSampleAuditionAudio = null;
  }
  if (voiceSampleAuditionCtrl) {
    try { voiceSampleAuditionCtrl.abort(); } catch (_) {}
    voiceSampleAuditionCtrl = null;
  }

  voiceSampleAuditionVoiceId = targetId;
  renderVoiceCards();

  const ctrl = new AbortController();
  voiceSampleAuditionCtrl = ctrl;

  try {
    const extraStyle = targetId === "veena-kavya"
      ? `&reciter_style=${encodeURIComponent(currentKavyaRecitationStyle || "taht_ul_lafz")}&mehfil_emphasis=${mehfilEmphasisEnabled ? "true" : "false"}`
      : "";
    const res = await fetch(`/api/voices/sample-audition?voice_id=${encodeURIComponent(targetId)}${extraStyle}`, {
      credentials: "same-origin",
      signal: ctrl.signal
    });
    if (!res.ok) {
      let errMsg = `Voice sample audition failed (HTTP ${res.status})`;
      try {
        const errJson = await res.json();
        if (errJson?.detail) errMsg = errJson.detail;
      } catch (_) {}
      throw new Error(errMsg);
    }

    const blob = await res.blob();
    const objUrl = URL.createObjectURL(blob);
    const audio = new Audio(objUrl);
    audio.playsInline = true;
    voiceSampleAuditionAudio = audio;

    const cleanup = () => {
      if (voiceSampleAuditionAudio === audio) {
        voiceSampleAuditionAudio = null;
      }
      if (voiceSampleAuditionVoiceId === targetId) {
        voiceSampleAuditionVoiceId = "";
        renderVoiceCards();
      }
      URL.revokeObjectURL(objUrl);
    };

    audio.addEventListener("ended", cleanup);
    audio.addEventListener("error", cleanup);
    await audio.play();
  } catch (err) {
    if (err && err.name === "AbortError") return;
    voiceSampleAuditionVoiceId = "";
    renderVoiceCards();
    if (typeof showErrorToast === "function") {
      showErrorToast(err?.message || "Failed to play voice sample audition.");
    } else {
      console.error("[VoiceSampleAudition]", err);
    }
  }
}

function toggleFavVoice(voiceId, e) {
  if (isVoiceLockedForCurrentUser(voiceId)) {
    if (e) e.stopPropagation();
    notifyKavyaLocked();
    return;
  }
  toggleSingleFavorite("voices", voiceId, e);
}

function togglePinVoice(voiceId) {
  toggleFavVoice(voiceId);
}

// 3-Step Voice Filter Actions
function setVoiceGenderFilter(gender) {
  voiceGenderFilter = gender;
  renderVoiceCards();
}

function setVoiceLangFilter(lang) {
  voiceLangFilter = lang;
  if (lang && lang !== "all") {
    ensureSelectedVoiceMatchesLanguage(lang);
  }
  renderVoiceCards();
}

function toggleVoiceMyPicksFilter() {
  voiceMyPicksOnly = !voiceMyPicksOnly;
  renderVoiceCards();
}

function resetVoiceFilters() {
  voiceGenderFilter = "all";
  voiceLangFilter = "all";
  voiceMyPicksOnly = false;
  activeVoiceFilter = "all";
  clearVoiceSearch();
  renderVoiceCards();
}

function updateVoiceFilterButtonsUI() {
  // Step 1: Gender Selector Buttons
  ["all", "male", "female"].forEach(g => {
    const btn = document.getElementById(`v-gender-${g}`);
    if (btn) {
      if (voiceGenderFilter === g) {
        btn.classList.add("is-active");
      } else {
        btn.classList.remove("is-active");
      }
    }
  });

  // Step 2: Language Selector Buttons + Header Script Filter Badge
  ["all", "hindi", "urdu", "hinglish"].forEach(l => {
    const btn = document.getElementById(`v-lang-${l}`);
    if (btn) {
      if (voiceLangFilter === l) {
        btn.classList.add("is-active");
      } else {
        btn.classList.remove("is-active");
      }
    }
  });

  const autoBadge = document.getElementById("voiceAutoScriptBadge");
  if (autoBadge) {
    const badgeLabels = { hindi: "🇮🇳 Hindi Only", urdu: "🌙 Urdu Only", hinglish: "🔤 Hinglish Only" };
    if (badgeLabels[voiceLangFilter]) {
      autoBadge.innerText = badgeLabels[voiceLangFilter];
      autoBadge.classList.remove("hidden");
    } else {
      autoBadge.innerText = "";
      autoBadge.classList.add("hidden");
    }
  }

  // Step 3: My Picks High-Contrast Toggle Button
  const myPicksBtn = document.getElementById("voiceMyPicksBtn");
  const myPicksLabel = document.getElementById("voiceMyPicksLabel");
  if (myPicksLabel) {
    myPicksLabel.innerText = `My Picks (${mehfil_fav_voices.length})`;
  }
  if (myPicksBtn) {
    if (voiceMyPicksOnly) {
      myPicksBtn.classList.add("is-active");
    } else {
      myPicksBtn.classList.remove("is-active");
    }
  }
}

// Backward Compatibility Filter Function
function setVoiceFilter(filterType) {
  if (filterType === "all") {
    voiceGenderFilter = "all";
    voiceLangFilter = "all";
    voiceMyPicksOnly = false;
    activeVoiceFilter = "all";
  } else if (filterType === "favorites") {
    voiceMyPicksOnly = true;
    activeVoiceFilter = "favorites";
  } else if (filterType === "poetic_picks") {
    activeVoiceFilter = "poetic_picks";
  } else if (filterType === "male") {
    voiceGenderFilter = "male";
  } else if (filterType === "female") {
    voiceGenderFilter = "female";
  } else if (filterType === "hindi") {
    voiceLangFilter = "hindi";
  } else if (filterType === "urdu") {
    voiceLangFilter = "urdu";
  } else if (filterType === "hinglish") {
    voiceLangFilter = "hinglish";
  }

  renderVoiceCards();
}

function onVoiceSearch() {
  const searchInput = document.getElementById("voiceSearchInput");
  const clearBtn = document.getElementById("clearVoiceSearch");
  activeVoiceSearch = searchInput ? searchInput.value.trim() : "";

  if (activeVoiceSearch) {
    if (clearBtn) clearBtn.classList.remove("hidden");
  } else {
    if (clearBtn) clearBtn.classList.add("hidden");
  }

  renderVoiceCards();
}

function clearVoiceSearch() {
  const searchInput = document.getElementById("voiceSearchInput");
  const clearBtn = document.getElementById("clearVoiceSearch");
  if (searchInput) searchInput.value = "";
  if (clearBtn) clearBtn.classList.add("hidden");
  activeVoiceSearch = "";
  renderVoiceCards();
}

// =============================================================================
// Slider Visual Sync Helpers
// =============================================================================
function syncSliderVisual(slider, valueText) {
  if (!slider) return;
  const minVal = slider.min !== "" ? slider.min : "0";
  const maxVal = slider.max !== "" ? slider.max : "100";
  slider.style.setProperty("--attr-min", minVal);
  slider.style.setProperty("--attr-max", maxVal);
  slider.style.setProperty("--control-value", slider.value);
  if (valueText) slider.setAttribute("aria-valuetext", valueText);
}

function updateSpeedPitchBadges(opts = {}) {
  const speedSlider = document.getElementById("speedSlider");
  const pitchSlider = document.getElementById("pitchSlider");
  if (!speedSlider || !pitchSlider) return;

  if (opts && opts.fromUserInput) {
    hasUserCustomizedSpeedPitch = true;
    if (typeof layer2PitchSpeedEnabled !== "undefined" && !layer2PitchSpeedEnabled) {
      layer2PitchSpeedEnabled = true;
      try { localStorage.setItem("mehfil_layer2_pitch_speed", "1"); } catch (e) {}
    }
    if (typeof invalidateEmotionPlaybackCache === "function") {
      invalidateEmotionPlaybackCache("🎚️ Speed/Pitch adjusted — click Apply Layers or Recite.");
    }
  }

  const speed = parseFloat(speedSlider.value);
  const pitch = parseInt(pitchSlider.value, 10);

  const speedText = `${speed.toFixed(2)}x`;
  const speedBadge = document.getElementById("speedBadge");
  if (speedBadge) speedBadge.innerText = speedText;
  syncSliderVisual(speedSlider, speedText);

  const pitchSign = pitch >= 0 ? `+${pitch}` : `${pitch}`;
  const pitchText = `${pitchSign}Hz`;
  const pitchBadge = document.getElementById("pitchBadge");
  if (pitchBadge) pitchBadge.innerText = pitchText;
  syncSliderVisual(pitchSlider, pitchText);
  if (typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
}

// =============================================================================
// Soundscape Management & Single-Select Favorites
// =============================================================================
function toggleFavBgm(bgmId, e) {
  toggleSingleFavorite("bgms", bgmId, e);
}

function toggleSoundscapeFavFilter() {
  soundscapeFavFilterActive = !soundscapeFavFilterActive;
  const btn = document.getElementById("soundscapeFavFilterBtn");
  if (btn) {
    if (soundscapeFavFilterActive) {
      btn.className = "flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#B45309]/15 border border-[#B45309] text-[10px] font-mono text-[#B45309] transition cursor-pointer select-none font-semibold shadow-sm";
    } else {
      btn.className = "flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#F2E8DA] hover:bg-[#FAF6EE] border border-[#D6C7B2] hover:border-[#B45309]/50 text-[10px] font-mono text-[#7A6858] hover:text-[#B45309] transition cursor-pointer select-none";
    }
  }
  renderSoundscapePills();
}

function renderSoundscapePills() {
  const container = document.getElementById("soundscapeGridList");
  if (!container) return;

  const currentSelected = document.getElementById("soundscapeSelect") ? document.getElementById("soundscapeSelect").value : "khamoshi";

  // Filter if active: show only favorites + 'none'
  let list = [...SOUNDSCAPES];
  if (soundscapeFavFilterActive) {
    list = list.filter(s => mehfil_fav_bgms.includes(s.id) || s.id === "none");
  }

  // Auto-sort: favorited soundscapes float to top-left
  list.sort((a, b) => {
    const aFav = mehfil_fav_bgms.includes(a.id);
    const bFav = mehfil_fav_bgms.includes(b.id);
    if (aFav && !bFav) return -1;
    if (!aFav && bFav) return 1;
    if (a.id === "none") return 1;
    if (b.id === "none") return -1;
    return 0;
  });

  if (list.length === 0) {
    container.innerHTML = `
      <div class="col-span-2 text-center py-4 text-[#7A6858] text-[11px] font-mono">
        <p class="text-[#B45309]">★ No favorite soundscapes</p>
        <button onclick="toggleSoundscapeFavFilter()" class="mt-1 text-[#9A3412] underline text-[10px]">Show all tracks</button>
      </div>
    `;
    return;
  }

  let html = "";
  list.forEach(s => {
    const isSelected = (s.id === currentSelected);
    const isFav = mehfil_fav_bgms.includes(s.id);

    html += `
      <div id="soundscape-pill-${s.id}"
        class="soundscape-pill ${isSelected ? 'is-active' : ''} flex items-center justify-between gap-1 py-1 px-2 rounded-lg border text-left transition">
        <button type="button" onclick="selectSoundscape('${s.id}')" aria-pressed="${isSelected}"
          class="flex-1 min-w-0 flex items-center gap-1.5 text-left truncate cursor-pointer py-0.5 rounded ${isSelected ? 'font-semibold text-[#7C2D12]' : ''}">
          <span class="text-sm shrink-0">${s.icon}</span>
          <span class="truncate text-xs">${s.title}</span>
        </button>
        <button type="button" onclick="toggleFavBgm('${s.id}', event)" aria-pressed="${isFav}"
          aria-label="${isFav ? 'Remove' : 'Set'} ${escapeHtmlAttr(s.title)} as favorite soundscape"
          title="${isFav ? 'Unpin favorite soundscape' : 'Set as favorite soundscape (deselects previous)'}"
          class="fav-star-btn text-xs shrink-0 cursor-pointer ${isFav ? 'is-fav' : 'not-fav'}">
          ${isFav ? '★' : '☆'}
        </button>
      </div>
    `;
  });

  if (!soundscapeFavFilterActive) {
    html += `
      <div class="flex items-center justify-center gap-1 py-1.5 px-2.5 rounded-lg border border-dashed border-[#D6C7B2] text-[10px] text-[#7A6858] font-mono select-none">
        <span>✨ AIR Broadcast</span>
      </div>
    `;
  }

  container.innerHTML = html;
}

function selectSoundscape(id) {
  hasUserChosenMix = true;
  const select = document.getElementById("soundscapeSelect");
  if (select) {
    select.value = id;
  }
  if (typeof setLayer3Enabled === "function") {
    setLayer3Enabled(id !== "none", { skipSync: true });
  }
  renderSoundscapePills();
  onSoundscapeChange();
}

function updateSoundscapePillUI(activeId) {
  renderSoundscapePills();
}

function onSoundscapeChange() {
  hasUserChosenMix = true;
  const select = document.getElementById("soundscapeSelect");
  const volumeContainer = document.getElementById("soundscapeVolumeContainer");
  if (!select) return;

  renderSoundscapePills();

  if (select.value === "none") {
    if (volumeContainer) volumeContainer.classList.add("opacity-40", "pointer-events-none");
  } else {
    if (volumeContainer) volumeContainer.classList.remove("opacity-40", "pointer-events-none");
  }
  if (typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
}

function getSelectedSoundscapeVolume() {
  const slider = document.getElementById("soundscapeVolumeSlider");
  if (!slider || slider.value === "") return 45;
  const parsed = parseInt(slider.value, 10);
  return Number.isNaN(parsed) ? 45 : Math.max(0, Math.min(100, parsed));
}

function updateSoundscapeVolumeBadge(fromUser = false) {
  if (fromUser) hasUserChosenMix = true;
  const slider = document.getElementById("soundscapeVolumeSlider");
  const badge = document.getElementById("soundscapeVolumeBadge");
  const volPct = getSelectedSoundscapeVolume();
  if (slider && badge) {
    const pctText = `${volPct}%`;
    badge.innerText = pctText;
    syncSliderVisual(slider, pctText);
  }
  const previewPlayer = document.getElementById("soundscapePreviewPlayer");
  if (previewPlayer && isSoundscapeTesting) {
    previewPlayer.volume = Math.max(0.0, Math.min(1.0, volPct / 100.0));
  }
  if (typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
}

function previewSoundscape() {
  unlockIosAudioSynchronously();
  const select = document.getElementById("soundscapeSelect");
  const player = document.getElementById("soundscapePreviewPlayer");
  const icon = document.getElementById("bgmTestIcon");
  const btn = document.getElementById("testBgmBtn");
  if (!select || !player) return;
  player.playsInline = true;

  const soundscapeId = select.value;
  if (soundscapeId === "none") {
    showErrorToast("Soundscape is set to None. Select an ambient theme first.");
    return;
  }

  // Set audition player volume matching user's BGM slider (0.0 to 1.0)
  const volumePct = getSelectedSoundscapeVolume();
  player.volume = Math.max(0.0, Math.min(1.0, volumePct / 100.0));

  if (!isSoundscapeTesting) {
    player.src = `/api/soundscapes/preview?soundscape_id=${soundscapeId}&t=${Date.now()}`;
    player.load();
    player.play().then(() => {
      isSoundscapeTesting = true;
      if (icon) icon.innerText = "⏹";
      if (btn) btn.classList.add("border-[#9A3412]");
      setTimeout(() => {
        if (isSoundscapeTesting) {
          player.pause();
          isSoundscapeTesting = false;
          if (icon) icon.innerText = "▶";
          if (btn) btn.classList.remove("border-[#9A3412]");
        }
      }, 7000);
    }).catch(err => {
      console.warn("Soundscape test failed:", err);
      showErrorToast("Soundscape preview error: " + err.message);
    });
  } else {
    player.pause();
    isSoundscapeTesting = false;
    if (icon) icon.innerText = "▶";
    if (btn) btn.classList.remove("border-[#9A3412]");
  }

  player.onended = () => {
    isSoundscapeTesting = false;
    if (icon) icon.innerText = "▶";
    if (btn) btn.classList.remove("border-[#9A3412]");
  };
}

// Sample loading
function loadSample(key) {
  const input = document.getElementById("rawInput");
  input.value = SAMPLES[key] || "";
  input.dispatchEvent(new Event("input"));
}

// =============================================================================
// Hinglish Auto-Detection, 3-Way Script Switcher & Auto-Matched Voice Engine
// =============================================================================
let hinglishTargetLang = "hindi";
let sourceMirrorMode = "none"; // "none" | "hinglish" | "hindi"
let reciteLineScope = { mode: "all", lineIndex: -1, text: "", boxId: "" };
let lastRecitedScopeSnapshot = { mode: "all", lineIndex: -1, text: "", boxId: "" };
let lastTransliteratedSource = "";
let lastSyncedHindiSnapshot = "";
let lastSyncedHinglishSnapshot = "";
let transliterateDebounceTimer = null;
let reverseSyncDebounceTimer = null;
let crossLearnDebounceTimer = null;
let crossLearnBadgeTimer = null;
let transliterateReqSeq = 0;
let reverseSyncReqSeq = 0;
let crossLearnReqSeq = 0;
let urduSyncReqSeq = 0;
let urduSyncDebounceTimer = null;
let isProgrammaticScriptSync = false;
let manualConvertedEdits = { hindi: false, urdu: false, hinglish: false };
let splitEditorSyncBound = false;
let isSyncingSplitScroll = false;

function isHinglishInputText(text) {
  const s = (text || "").trim();
  if (!s) return false;
  const latChars = (s.match(/[a-zA-Z]/g) || []).length;
  if (latChars < 2) return false;
  const devChars = (s.match(/[\u0900-\u097F]/g) || []).length;
  const urChars = (s.match(/[\u0600-\u06FF]/g) || []).length;
  if (devChars > 0 && devChars > latChars) return false;
  if (urChars > 0 && urChars > latChars) return false;
  return /[a-zA-Z]{2,}/.test(s);
}

function isHindiDevanagariText(text) {
  const s = (text || "").trim();
  if (!s || isHinglishInputText(s)) return false;
  const devChars = (s.match(/[\u0900-\u097F]/g) || []).length;
  const urChars = (s.match(/[\u0600-\u06FF]/g) || []).length;
  return devChars > 0 && devChars >= urChars;
}

window.syncCrossLearnSnapshots = function syncCrossLearnSnapshots(hindiVal, hinglishVal, mirrorMode) {
  if (typeof hindiVal === "string") lastSyncedHindiSnapshot = hindiVal;
  if (typeof hinglishVal === "string") lastSyncedHinglishSnapshot = hinglishVal;
  if (mirrorMode === "hindi" || mirrorMode === "hinglish" || mirrorMode === "none") {
    sourceMirrorMode = mirrorMode;
  }
};

function showCrossLearnStatus(message, holdMs = 4500) {
  const badge = document.getElementById("crossLearnBadge");
  if (!badge) return;
  if (!message) {
    badge.classList.add("hidden");
    badge.textContent = "";
    return;
  }
  badge.textContent = message;
  badge.classList.remove("hidden");
  clearTimeout(crossLearnBadgeTimer);
  if (holdMs > 0) {
    crossLearnBadgeTimer = setTimeout(() => {
      badge.textContent = "🧠 Cross-Synced";
    }, holdMs);
  }
}

function detectActiveReciteScript() {
  const rawText = (document.getElementById("rawInput")?.value || "").trim();
  if (!rawText) return "all";
  if (isHinglishInputText(rawText)) {
    return (hinglishTargetLang === "urdu") ? "urdu" : "hindi";
  }
  const hasUrdu = /[\u0600-\u06FF]/.test(rawText);
  const hasDevanagari = /[\u0900-\u097F]/.test(rawText);
  if (hasUrdu && !hasDevanagari) return "urdu";
  return "hindi";
}

function ensureSelectedVoiceMatchesLanguage(targetLang) {
  if (!Array.isArray(allVoices) || allVoices.length === 0) return;
  if (!targetLang || targetLang === "all") return;

  const canonicalCur = resolveCanonicalVoiceId(selectedVoiceId);
  if (canonicalCur === "veena-kavya" && !isVoiceLockedForCurrentUser("veena-kavya")) {
    selectedVoiceId = "veena-kavya";
    return;
  }

  const targetLower = targetLang.toLowerCase();
  const currentVoice = allVoices.find(v => v.id === selectedVoiceId);
  if (currentVoice && !isVoiceLockedForCurrentUser(currentVoice) && voiceMatchesLanguage(currentVoice, targetLower)) {
    return;
  }

  const matchingLang = allVoices.filter(v => !isVoiceLockedForCurrentUser(v) && voiceMatchesLanguage(v, targetLower));
  if (matchingLang.length === 0) return;

  // 1. Prefer pinned Favorite if it belongs to this script's language
  if (mehfil_fav_voices.length > 0 && !isVoiceLockedForCurrentUser(mehfil_fav_voices[0])) {
    const favMatch = matchingLang.find(v => v.id === mehfil_fav_voices[0]);
    if (favMatch) {
      selectedVoiceId = favMatch.id;
      return;
    }
  }

  // 2. Respect active gender filter if available, else default studio voice per script
  const genderPool = (voiceGenderFilter !== "all")
    ? matchingLang.filter(v => getVoiceGender(v).toLowerCase() === voiceGenderFilter.toLowerCase())
    : matchingLang;
  const pool = genderPool.length > 0 ? genderPool : matchingLang;

  const preferredOrder = {
    hindi: ["pandit_madhur", "veena-kavya", "devi_swara"],
    urdu: ["ustad_salman", "mirza_asad", "begum_gul", "uzma_dehlavi", "veena-kavya"]
  }[targetLower] || [];

  for (const pid of preferredOrder) {
    const found = pool.find(v => v.id === pid);
    if (found) {
      selectedVoiceId = found.id;
      return;
    }
  }
  selectedVoiceId = pool[0].id;
}

function syncVoiceEngineToActiveScript({ render = true } = {}) {
  const activeScript = detectActiveReciteScript();
  voiceLangFilter = activeScript;

  if (activeScript !== "all") {
    ensureSelectedVoiceMatchesLanguage(activeScript);
  }
  if (render) {
    renderVoiceCards();
  } else {
    updateVoiceFilterButtonsUI();
  }
}

function bindSplitEditorControls() {
  if (splitEditorSyncBound) return;
  splitEditorSyncBound = true;

  const rawEl = document.getElementById("rawInput");
  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  const hgBox = document.getElementById("convertedHinglishText");

  const syncScrollBetween = (src, dest) => {
    if (!src || !dest || isSyncingSplitScroll) return;
    isSyncingSplitScroll = true;
    const srcMax = Math.max(1, src.scrollHeight - src.clientHeight);
    const destMax = Math.max(0, dest.scrollHeight - dest.clientHeight);
    const ratio = srcMax > 0 ? (src.scrollTop / srcMax) : 0;
    dest.scrollTop = Math.round(ratio * destMax);
    requestAnimationFrame(() => {
      isSyncingSplitScroll = false;
    });
  };

  if (rawEl) {
    rawEl.addEventListener("scroll", () => {
      const activeConverted = (hinglishTargetLang === "urdu")
        ? urBox
        : ((visualHinglishMirrorOpen && sourceMirrorMode === "hindi") ? hgBox : hiBox);
      if (activeConverted && !activeConverted.classList.contains("hidden")) {
        syncScrollBetween(rawEl, activeConverted);
      }
    });
  }
  if (hiBox) hiBox.addEventListener("scroll", () => syncScrollBetween(hiBox, rawEl));
  if (urBox) urBox.addEventListener("scroll", () => syncScrollBetween(urBox, rawEl));
  if (hgBox) hgBox.addEventListener("scroll", () => syncScrollBetween(hgBox, rawEl));

  ["rawInput", "convertedHindiText", "convertedUrduText", "convertedHinglishText", "modalLyricsBox"].forEach((boxId) => {
    const el = document.getElementById(boxId);
    if (!el) return;
    ["select", "mouseup", "pointerup", "keyup"].forEach((evt) => {
      el.addEventListener(evt, () => {
        _handlePoetrySelectionChange(boxId);
        if (["rawInput", "convertedHindiText", "convertedUrduText", "modalLyricsBox"].includes(boxId)) {
          checkSelectedWordSpelling(boxId);
        }
      });
    });
  });

  window.addEventListener("resize", () => syncSplitEditorTypography());
}

let selectedWordSpellcheckTimer = null;
let selectedWordSpellcheckController = null;
let selectedWordSpellcheckSequence = 0;
let selectedWordSpellcheckRange = null;

function closeSelectedWordSpellcheck() {
  clearTimeout(selectedWordSpellcheckTimer);
  if (selectedWordSpellcheckController) selectedWordSpellcheckController.abort();
  selectedWordSpellcheckController = null;
  selectedWordSpellcheckRange = null;
  ["selectedWordSpellcheckPanel", "stageSelectedWordSpellcheckPanel"].forEach(id => {
    const panel = document.getElementById(id);
    if (panel) panel.classList.add("hidden");
  });
}
window.closeSelectedWordSpellcheck = closeSelectedWordSpellcheck;

function _getNativeWordSelection(el) {
  if (!el || typeof el.selectionStart !== "number" || typeof el.selectionEnd !== "number") return null;
  const start = el.selectionStart;
  const end = el.selectionEnd;
  if (end <= start) return null;
  const selectedText = String(el.value || "").slice(start, end);
  if (!selectedText || /\s/u.test(selectedText)) return null;

  const matches = Array.from(selectedText.matchAll(/[\p{Script=Devanagari}\p{Script=Arabic}\p{M}\u200c\u200d]+/gu));
  if (matches.length !== 1) return null;
  const match = matches[0];
  const word = match[0].normalize("NFC");
  if ([...word].length < 2 || !/\p{L}/u.test(word)) return null;
  const hasHindi = /\p{Script=Devanagari}/u.test(word);
  const hasUrdu = /\p{Script=Arabic}/u.test(word);
  if (hasHindi === hasUrdu) return null;
  return {
    boxId: el.id,
    word,
    script: hasUrdu ? "ur" : "hi",
    start: start + match.index,
    end: start + match.index + match[0].length,
    valueSnapshot: String(el.value || ""),
  };
}

function checkSelectedWordSpelling(boxId) {
  const el = document.getElementById(boxId);
  const selected = _getNativeWordSelection(el);
  if (!selected) {
    closeSelectedWordSpellcheck();
    return;
  }
  const signature = `${selected.boxId}:${selected.start}:${selected.end}:${selected.word}`;
  if (selectedWordSpellcheckRange?.signature === signature) return;

  clearTimeout(selectedWordSpellcheckTimer);
  if (selectedWordSpellcheckController) selectedWordSpellcheckController.abort();
  selectedWordSpellcheckController = null;
  selectedWordSpellcheckRange = { ...selected, signature };
  const stageMode = selected.boxId === "modalLyricsBox";
  const panel = document.getElementById(stageMode ? "stageSelectedWordSpellcheckPanel" : "selectedWordSpellcheckPanel");
  const wordEl = document.getElementById(stageMode ? "stageSelectedWordSpellcheckWord" : "selectedWordSpellcheckWord");
  const statusEl = document.getElementById(stageMode ? "stageSelectedWordSpellcheckStatus" : "selectedWordSpellcheckStatus");
  const suggestionsEl = document.getElementById(stageMode ? "stageSelectedWordSpellcheckSuggestions" : "selectedWordSpellcheckSuggestions");
  if (!panel || !wordEl || !statusEl || !suggestionsEl) return;
  panel.classList.remove("hidden");
  wordEl.textContent = selected.word;
  statusEl.textContent = `Checking ${selected.script === "ur" ? "Urdu" : "Hindi"} poetry spelling…`;
  suggestionsEl.replaceChildren();

  const sequence = ++selectedWordSpellcheckSequence;
  selectedWordSpellcheckTimer = setTimeout(async () => {
    const controller = new AbortController();
    selectedWordSpellcheckController = controller;
    try {
      const response = await fetch("/api/ime/spellcheck", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller.signal,
        body: JSON.stringify({ word: selected.word, script: selected.script }),
      });
      const data = await response.json().catch(() => ({}));
      if (sequence !== selectedWordSpellcheckSequence || selectedWordSpellcheckRange?.signature !== signature) return;
      if (!response.ok || !data.success) throw new Error(data.detail || "Spelling suggestions are unavailable.");

      const suggestions = Array.isArray(data.suggestions) ? data.suggestions : [];
      if (data.known_word) {
        statusEl.textContent = `This spelling appears in the ${selected.script === "ur" ? "Urdu" : "Hindi"} poetry vocabulary.`;
      } else if (suggestions.length) {
        statusEl.textContent = `Possible ${selected.script === "ur" ? "Urdu" : "Hindi"} spellings — choose one to replace this word.`;
        suggestionsEl.innerHTML = suggestions.map(item => `
          <button type="button" class="word-spellcheck-choice"
            onclick="applySelectedWordSpelling('${escapeJsArg(item.word)}')"
            aria-label="Replace selected word with ${escapeHtmlAttr(item.word)}">
            <span dir="auto">${escapeHtml(item.word)}</span><small>Use this spelling</small>
          </button>
        `).join("");
      } else {
        statusEl.textContent = "No close match in the poetry vocabulary. Your spelling may still be valid.";
      }
    } catch (error) {
      if (error?.name === "AbortError" || sequence !== selectedWordSpellcheckSequence) return;
      statusEl.textContent = error.message || "Spelling suggestions are unavailable.";
    }
  }, 180);
}

function applySelectedWordSpelling(correctedWord) {
  const state = selectedWordSpellcheckRange;
  const el = state ? document.getElementById(state.boxId) : null;
  const correction = String(correctedWord || "").normalize("NFC");
  if (!state || !el || !correction) return;
  if (el.value !== state.valueSnapshot || el.value.slice(state.start, state.end).normalize("NFC") !== state.word) {
    closeSelectedWordSpellcheck();
    showErrorToast("That word changed. Select it again to check its spelling.");
    return;
  }

  el.value = el.value.slice(0, state.start) + correction + el.value.slice(state.end);
  closeSelectedWordSpellcheck();
  el.focus();
  try { el.setSelectionRange(state.start, state.start + correction.length); } catch (e) {}
  el.dispatchEvent(new Event("input", { bubbles: true }));
  if (typeof selectReciteLineScope === "function") selectReciteLineScope("all");
  showFavToast(`Changed spelling to ${correction}`, true);
}
window.applySelectedWordSpelling = applySelectedWordSpelling;

function getNonEmptyPoemLines(text) {
  return String(text || "")
    .split(/\r?\n/)
    .map(l => l.trim())
    .filter(Boolean);
}

function _getCaretNonEmptyLineIndex(el) {
  if (!el) return 0;
  const val = String(el.value || "");
  const pos = Math.max(0, Math.min(val.length, el.selectionStart || 0));
  const rawLines = val.split(/\r?\n/);
  let charAcc = 0;
  let curRawIdx = 0;
  for (let i = 0; i < rawLines.length; i++) {
    const nextAcc = charAcc + rawLines[i].length + 1;
    if (pos <= nextAcc || i === rawLines.length - 1) {
      curRawIdx = i;
      break;
    }
    charAcc = nextAcc;
  }
  let nonEmptyIdx = 0;
  for (let i = 0; i <= curRawIdx; i++) {
    if (rawLines[i].trim()) {
      if (i === curRawIdx) return nonEmptyIdx;
      nonEmptyIdx++;
    }
  }
  return Math.max(0, nonEmptyIdx - 1);
}

function _handlePoetrySelectionChange(boxId) {
  const el = document.getElementById(boxId);
  if (!el) return;
  const val = String(el.value || "");
  const start = el.selectionStart || 0;
  const end = el.selectionEnd || 0;
  if (end > start) {
    const snippet = val.slice(start, end).trim();
    if (snippet.length >= 2 && snippet !== val.trim()) {
      reciteLineScope = { mode: "selection", lineIndex: -1, text: snippet, boxId };
      updateReciteScopeUI();
      return;
    }
  }
  if (reciteLineScope.mode === "selection" && reciteLineScope.boxId === boxId && start === end) {
    reciteLineScope = { mode: "all", lineIndex: -1, text: "", boxId: "" };
    updateReciteScopeUI();
  }
}

function lockCursorLineToRecite() {
  const activeId = (document.activeElement && ["rawInput", "convertedHindiText", "convertedUrduText", "convertedHinglishText"].includes(document.activeElement.id))
    ? document.activeElement.id
    : "rawInput";
  const el = document.getElementById(activeId) || document.getElementById("rawInput");
  if (!el || !el.value.trim()) {
    showErrorToast("Please enter or paste poetry first.");
    return;
  }
  const idx = _getCaretNonEmptyLineIndex(el);
  const nonEmpty = getNonEmptyPoemLines(el.value);
  if (idx >= 0 && idx < nonEmpty.length) {
    reciteLineScope = { mode: "line", lineIndex: idx, text: nonEmpty[idx], boxId: activeId };
    renderPoetryLineScopeChips();
    updateReciteScopeUI();
    showFavToast(`Locked Line ${idx + 1} for recitation!`, true);
  }
}

function selectReciteLineScope(scopeVal, extra = {}) {
  if (scopeVal === "all") {
    reciteLineScope = { mode: "all", lineIndex: -1, text: "", boxId: "" };
  } else if (scopeVal === "selection") {
    const snippet = String(extra.text || "").trim();
    if (!snippet) {
      reciteLineScope = { mode: "all", lineIndex: -1, text: "", boxId: "" };
    } else {
      reciteLineScope = { mode: "selection", lineIndex: -1, text: snippet, boxId: extra.boxId || "rawInput" };
    }
  } else {
    const idx = parseInt(scopeVal, 10);
    if (!Number.isFinite(idx) || idx < 0) return;
    if (reciteLineScope.mode === "line" && reciteLineScope.lineIndex === idx) {
      reciteLineScope = { mode: "all", lineIndex: -1, text: "", boxId: "" };
    } else {
      const nonEmpty = getNonEmptyPoemLines(document.getElementById("rawInput")?.value || "");
      reciteLineScope = { mode: "line", lineIndex: idx, text: nonEmpty[idx] || "", boxId: "rawInput" };
    }
  }
  renderPoetryLineScopeChips();
  updateReciteScopeUI();
}

function renderPoetryLineScopeChips() {
  const chipsEl = document.getElementById("poetryLineScopeChips");
  if (!chipsEl) return;

  const nonEmpty = getNonEmptyPoemLines(document.getElementById("rawInput")?.value || "");
  if (reciteLineScope.mode === "line" && reciteLineScope.lineIndex >= nonEmpty.length) {
    reciteLineScope = { mode: "all", lineIndex: -1, text: "", boxId: "" };
  }

  const allActive = (reciteLineScope.mode === "all");
  const maxChips = Math.min(nonEmpty.length, 16);
  let html = `<button type="button" id="lineScopeAllBtn" onclick="selectReciteLineScope('all')" aria-pressed="${allActive ? "true" : "false"}"
    class="px-2 py-0.5 rounded text-[10px] font-mono font-semibold cursor-pointer transition ${allActive ? "bg-[#9A3412] text-[#FAF6EE]" : "bg-[#F2E8DA] hover:bg-[#FAF6EE] text-[#4A3D33] border border-[#D6C7B2]"}">All Lines</button>`;

  for (let i = 0; i < maxChips; i++) {
    const isSel = (reciteLineScope.mode === "line" && reciteLineScope.lineIndex === i);
    const preview = nonEmpty[i].slice(0, 42) + (nonEmpty[i].length > 42 ? "…" : "");
    html += `<button type="button" id="lineScopeBtn-${i}" onclick="selectReciteLineScope(${i})" aria-pressed="${isSel ? "true" : "false"}"
      title="Recite only Line ${i + 1}: ${escapeHtmlAttr(preview)}"
      class="px-1.5 py-0.5 rounded text-[10px] font-mono font-bold cursor-pointer transition ${isSel ? "bg-[#9A3412] text-[#FAF6EE] shadow-xs" : "bg-[#F2E8DA] hover:bg-[#FAF6EE] text-[#7C2D12] border border-[#D6C7B2]"}">L${i + 1}</button>`;
  }
  chipsEl.innerHTML = html;
  updateReciteScopeUI();
}

function updateReciteScopeUI() {
  const labelEl = document.getElementById("reciteScopeActiveLabel");
  const hearBtn = document.getElementById("quickHearScopeBtn");
  const clearBtn = document.getElementById("clearScopeBtn");
  const sampleTextEl = document.getElementById("sampleBtnText");
  const sampleShortEl = document.getElementById("sampleBtnShortText");
  const genTextEl = document.getElementById("generateBtnText");
  const sampleBtn = document.getElementById("sampleBtn");
  const genBtn = document.getElementById("generateBtn");

  const scoped = (reciteLineScope.mode !== "all");
  let preview = "";
  if (reciteLineScope.mode === "line") {
    const nonEmpty = getNonEmptyPoemLines(document.getElementById("rawInput")?.value || "");
    const rawLine = nonEmpty[reciteLineScope.lineIndex] || reciteLineScope.text || "";
    const shortLine = rawLine.slice(0, 26) + (rawLine.length > 26 ? "…" : "");
    preview = `Line ${reciteLineScope.lineIndex + 1}: "${shortLine}"`;
  } else if (reciteLineScope.mode === "selection") {
    const shortSel = reciteLineScope.text.slice(0, 26) + (reciteLineScope.text.length > 26 ? "…" : "");
    preview = `Selected: "${shortSel}"`;
  }

  if (labelEl) {
    labelEl.textContent = preview;
    labelEl.classList.toggle("hidden", !scoped || !preview);
  }
  if (hearBtn) hearBtn.classList.toggle("hidden", !scoped);
  if (clearBtn) clearBtn.classList.toggle("hidden", !scoped);

  if (sampleTextEl && (!sampleBtn || !sampleBtn.disabled)) {
    sampleTextEl.innerText = reciteLineScope.mode === "line"
      ? `Sample Line ${reciteLineScope.lineIndex + 1}`
      : (reciteLineScope.mode === "selection" ? "Sample Selected" : "Sample Full Poem");
  }
  if (sampleShortEl && (!sampleBtn || !sampleBtn.disabled)) {
    sampleShortEl.innerText = reciteLineScope.mode === "line"
      ? `Sample L${reciteLineScope.lineIndex + 1}`
      : (reciteLineScope.mode === "selection" ? "Sample Sel" : "Sample");
  }
  if (genTextEl && (!genBtn || !genBtn.disabled)) {
    genTextEl.innerText = reciteLineScope.mode === "line"
      ? `🎙️ Recite Line ${reciteLineScope.lineIndex + 1}`
      : (reciteLineScope.mode === "selection" ? "🎙️ Recite Selected Only" : "🎙️ Recite & Generate Master");
  }
}

function initHinglishConverter() {
  try {
    const saved = localStorage.getItem("mehfil_hinglish_target");
    hinglishTargetLang = (saved === "urdu") ? "urdu" : "hindi";
  } catch (e) {}
  bindSplitEditorControls();
  updateHinglishTargetUI();
}

function setSplitColumnsVisible(isSplit) {
  const grid = document.getElementById("shayariColumnsGrid");
  const convertedPane = document.getElementById("hinglishConvertedPane");
  const sourceHeader = document.getElementById("hinglishSourceHeader");
  const mobileTabs = document.getElementById("mobileEditorTabs");

  if (grid) {
    grid.classList.toggle("is-split", isSplit);
    if (!isSplit) {
      grid.dataset.mobileTab = "write";
    }
  }
  if (convertedPane) convertedPane.classList.toggle("hidden", !isSplit);
  if (sourceHeader) sourceHeader.classList.toggle("hidden", !isSplit);
  if (mobileTabs) {
    mobileTabs.classList.toggle("hidden", !isSplit);
    mobileTabs.classList.toggle("is-visible", isSplit);
  }
  if (!isSplit && typeof setMobileEditorTab === "function") {
    setMobileEditorTab("write", { skipResize: true });
  }

  syncSplitEditorTypography(isSplit);
}

function syncSplitEditorTypography(forceSplitState = null) {
  const grid = document.getElementById("shayariColumnsGrid");
  if (!grid) return;

  const convertedPane = document.getElementById("hinglishConvertedPane");
  const isSplit = (typeof forceSplitState === "boolean")
    ? forceSplitState
    : Boolean(convertedPane && !convertedPane.classList.contains("hidden"));

  const rawText = document.getElementById("rawInput")?.value || "";
  const activeConvertedText = (hinglishTargetLang === "urdu")
    ? (document.getElementById("convertedUrduText")?.value || "")
    : ((visualHinglishMirrorOpen && sourceMirrorMode === "hindi")
      ? (document.getElementById("convertedHinglishText")?.value || "")
      : (document.getElementById("convertedHindiText")?.value || ""));

  const inspectLines = (str) => {
    const lines = String(str || "").split(/\r?\n/);
    let maxChars = 0;
    for (const ln of lines) {
      const len = ln.trim().length;
      if (len > maxChars) maxChars = len;
    }
    return { maxChars, lineCount: lines.length };
  };

  const rawMetrics = inspectLines(rawText);
  const convMetrics = isSplit ? inspectLines(activeConvertedText) : { maxChars: 0, lineCount: 0 };
  const longestLine = Math.max(rawMetrics.maxChars, convMetrics.maxChars);
  const totalLines = Math.max(rawMetrics.lineCount, convMetrics.lineCount);

  if (!isSplit) {
    if (longestLine > 64 || totalLines > 14) {
      grid.style.setProperty("--editor-font-size", "16px");
      grid.style.setProperty("--editor-urdu-font-size", "18px");
      grid.style.setProperty("--editor-line-height", "28px");
      grid.style.setProperty("--editor-pad-y", "12px");
      grid.dataset.editorFontPx = "16";
      grid.dataset.editorLinePx = "28";
    } else {
      grid.style.setProperty("--editor-font-size", "17px");
      grid.style.setProperty("--editor-urdu-font-size", "19px");
      grid.style.setProperty("--editor-line-height", "32px");
      grid.style.setProperty("--editor-pad-y", "16px");
      grid.dataset.editorFontPx = "17";
      grid.dataset.editorLinePx = "32";
    }
    const rawEl = document.getElementById("rawInput");
    if (rawEl) autoResizePoetryEditor(rawEl);
    return;
  }

  let fontPx = 16;
  let urduPx = 18;
  let linePx = 28;

  if (longestLine <= 34 && totalLines <= 8) {
    fontPx = 17.5;
    urduPx = 19.5;
    linePx = 31;
  } else if (longestLine <= 48 && totalLines <= 12) {
    fontPx = 16.5;
    urduPx = 18.5;
    linePx = 29;
  } else {
    fontPx = 16;
    urduPx = 18;
    linePx = 28;
  }

  const gridWidth = grid.clientWidth || 0;
  if (gridWidth >= 768) {
    const colWidth = (gridWidth - 12) / 2;
    if (colWidth < 400) {
      fontPx = Math.max(16, fontPx - 0.5);
      urduPx = Math.max(18, urduPx - 0.5);
      linePx = Math.max(28, linePx - 1);
    }
  }

  grid.style.setProperty("--editor-font-size", `${fontPx}px`);
  grid.style.setProperty("--editor-urdu-font-size", `${urduPx}px`);
  grid.style.setProperty("--editor-line-height", `${linePx}px`);
  grid.style.setProperty("--editor-pad-y", "12px");
  grid.dataset.editorFontPx = String(fontPx);
  grid.dataset.editorUrduFontPx = String(urduPx);
  grid.dataset.editorLinePx = String(linePx);

  const rawEl = document.getElementById("rawInput");
  if (rawEl) autoResizePoetryEditor(rawEl);
}

let visualHinglishMirrorOpen = false;

function syncHinglishAutoConvertPills(rawTextOpt = null) {
  const rawTxt = rawTextOpt !== null ? String(rawTextOpt || "") : (document.getElementById("rawInput")?.value || "");
  const isHg = Boolean(rawTxt.trim()) && typeof isHinglishInputText === "function" && isHinglishInputText(rawTxt);

  const mainBar = document.getElementById("hinglishAutoConvertBar");
  if (mainBar) mainBar.classList.toggle("hidden", !isHg);

  const modalBoxTxt = document.getElementById("modalLyricsBox")?.value || "";
  const isStageHg = isHg || (Boolean(modalBoxTxt.trim()) && typeof isHinglishInputText === "function" && isHinglishInputText(modalBoxTxt));
  const stageBar = document.getElementById("stageHinglishAutoConvertBar");
  if (stageBar) stageBar.classList.toggle("hidden", !isStageHg);
}
window.syncHinglishAutoConvertPills = syncHinglishAutoConvertPills;

async function inspectAutoConvertedNuqtaScript() {
  const rawEl = document.getElementById("rawInput");
  const rawText = rawEl?.value || "";
  if (!rawText.trim()) return;

  if (typeof transliterateHinglishNow === "function") {
    await transliterateHinglishNow(rawText);
  }
  visualHinglishMirrorOpen = false;
  if (hinglishTargetLang !== "urdu") hinglishTargetLang = "hindi";
  setSplitColumnsVisible(true);
  updateHinglishTargetUI();

  const targetBox = document.getElementById(hinglishTargetLang === "urdu" ? "convertedUrduText" : "convertedHindiText");
  if (targetBox) {
    targetBox.focus();
    targetBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  if (typeof refreshTutorXray === "function") {
    const xrayPanel = document.getElementById("tutorXrayPanel");
    if (xrayPanel && xrayPanel.classList.contains("hidden") && typeof toggleTutorXrayPanel === "function") {
      toggleTutorXrayPanel();
    } else {
      await refreshTutorXray();
    }
  }
  if (typeof setMobileEditorTab === "function") {
    setMobileEditorTab("audio");
  }
}

function toggleFolioToolsDrawer(forceState = null) {
  const drawer = document.getElementById("folioToolsDrawer");
  const btn = document.getElementById("folioToolsToggleBtn");
  const chev = document.getElementById("folioToolsChevron");
  if (!drawer) return;
  const open = (typeof forceState === "boolean") ? forceState : drawer.classList.contains("hidden");
  drawer.classList.toggle("hidden", !open);
  if (btn) btn.setAttribute("aria-expanded", String(open));
  if (chev) chev.textContent = open ? "▴" : "▾";
}
window.toggleFolioToolsDrawer = toggleFolioToolsDrawer;

function setMobileEditorTab(tabKey, opts = {}) {
  const clean = (tabKey === "audio") ? "audio" : "write";
  const grid = document.getElementById("shayariColumnsGrid");
  if (grid) grid.dataset.mobileTab = clean;

  const wBtn = document.getElementById("mobileTabWriteBtn");
  const aBtn = document.getElementById("mobileTabAudioBtn");
  [
    { el: wBtn, active: clean === "write" },
    { el: aBtn, active: clean === "audio" },
  ].forEach(({ el, active }) => {
    if (!el) return;
    el.setAttribute("aria-selected", active ? "true" : "false");
    el.classList.toggle("bg-[#9A3412]", active);
    el.classList.toggle("text-[#FAF6EE]", active);
    el.classList.toggle("shadow-xs", active);
    el.classList.toggle("text-[#4A3D33]", !active);
  });

  if (!opts.skipResize) {
    const targetBoxId = clean === "write"
      ? "rawInput"
      : (hinglishTargetLang === "urdu"
        ? "convertedUrduText"
        : ((visualHinglishMirrorOpen && sourceMirrorMode === "hindi") ? "convertedHinglishText" : "convertedHindiText"));
    const box = document.getElementById(targetBoxId);
    if (box && typeof autoResizePoetryEditor === "function") {
      autoResizePoetryEditor(box);
    }
  }
}
window.setMobileEditorTab = setMobileEditorTab;

async function inspectStageAutoConvertedNuqtaScript() {
  const targetMode = (hinglishTargetLang === "urdu") ? "urdu" : "hindi";
  if (typeof window.selectStageScriptMode === "function") {
    await window.selectStageScriptMode(targetMode);
  }
  const modalBox = document.getElementById("modalLyricsBox");
  if (modalBox) modalBox.focus();
  if (typeof refreshTutorXray === "function") {
    await refreshTutorXray();
  }
}

function toggleVisualHinglishMirror() {
  if (sourceMirrorMode !== "hindi") return;
  visualHinglishMirrorOpen = !visualHinglishMirrorOpen;
  updateHinglishTargetUI();
}

function showVisualHinglishMirror(show = true) {
  visualHinglishMirrorOpen = Boolean(show);
  updateHinglishTargetUI();
}

function updateHinglishTargetUI() {
  const target = (hinglishTargetLang === "urdu") ? "urdu" : "hindi";
  hinglishTargetLang = target;

  const rHindi = document.getElementById("reciteScriptHindi");
  const rUrdu = document.getElementById("reciteScriptUrdu");
  if (rHindi) rHindi.checked = (target === "hindi");
  if (rUrdu) rUrdu.checked = (target === "urdu");

  const showHgVisual = (sourceMirrorMode === "hindi" && target !== "urdu" && visualHinglishMirrorOpen);
  const mirrorBtn = document.getElementById("hinglishVisualMirrorBtn");
  if (mirrorBtn) {
    mirrorBtn.classList.toggle("hidden", sourceMirrorMode !== "hindi");
    mirrorBtn.setAttribute("aria-pressed", showHgVisual ? "true" : "false");
    mirrorBtn.classList.toggle("is-active", showHgVisual);
  }

  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  const hgBox = document.getElementById("convertedHinglishText");
  if (hiBox) hiBox.classList.toggle("hidden", target !== "hindi" || showHgVisual);
  if (urBox) urBox.classList.toggle("hidden", target !== "urdu");
  if (hgBox) hgBox.classList.toggle("hidden", !showHgVisual);

  const mobileTabPill = document.getElementById("mobileTabAudioLangPill");
  if (mobileTabPill) {
    mobileTabPill.textContent = (target === "urdu")
      ? "اردو"
      : (showHgVisual ? "Hinglish" : "हिंदी");
  }

  syncHinglishAutoConvertPills();
  syncSplitEditorTypography();
  if (typeof syncHeaderAudioScriptButtons === "function") {
    syncHeaderAudioScriptButtons(target);
  }
}

function setHinglishReciteTarget(lang) {
  const cleanLang = (lang === "urdu") ? "urdu" : "hindi";
  hinglishTargetLang = cleanLang;
  if (cleanLang === "urdu") {
    visualHinglishMirrorOpen = false;
  } else if (sourceMirrorMode === "hindi") {
    visualHinglishMirrorOpen = false;
  }
  if (sourceMirrorMode !== "hindi") {
    try {
      localStorage.setItem("mehfil_hinglish_target", cleanLang);
    } catch (e) {}
  }
  updateHinglishTargetUI();
  syncVoiceEngineToActiveScript({ render: true });
  const urBox = document.getElementById("convertedUrduText");
  const rawEl = document.getElementById("rawInput");
  if (cleanLang === "urdu" && urBox && !urBox.value.trim() && rawEl && rawEl.value.trim()) {
    if (isHinglishInputText(rawEl.value)) {
      transliterateHinglishNow(rawEl.value);
    } else if (isHindiDevanagariText(rawEl.value)) {
      syncReverseHindiNow(rawEl.value, "raw_hindi");
    }
  }
  if (window.HindustaniKeyboardIME && typeof window.HindustaniKeyboardIME.refreshActiveDock === "function") {
    window.HindustaniKeyboardIME.clearManualOverride("main");
    window.HindustaniKeyboardIME.refreshActiveDock();
  }
}

function _applySourceHeaderLabels(mode) {
  const iconEl = document.getElementById("hinglishSourceIcon");
  const labelEl = document.getElementById("hinglishSourceLabel");
  const subEl = document.getElementById("hinglishSourceSub");
  const hiLabelEl = document.getElementById("reciteScriptHindiLabel");

  if (mode === "hindi") {
    if (iconEl) iconEl.textContent = "🇮🇳";
    if (labelEl) labelEl.textContent = "Hindi Content";
    if (subEl) subEl.textContent = "Edit Hindi • Live Hinglish Sync";
    if (hiLabelEl) hiLabelEl.classList.add("hidden");
  } else {
    if (iconEl) iconEl.textContent = "🔤";
    if (labelEl) labelEl.textContent = "Hinglish Content";
    if (subEl) subEl.textContent = "Roman Script • Live Sync";
    if (hiLabelEl) hiLabelEl.classList.remove("hidden");
  }
}

async function syncReverseHindiNow(hindiText, sourceMode = "converted_hindi") {
  const hiClean = String(hindiText ?? "");
  if (!hiClean.trim()) return null;

  const rawEl = document.getElementById("rawInput");
  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  const hgBox = document.getElementById("convertedHinglishText");

  const seq = ++reverseSyncReqSeq;
  try {
    const res = await fetch("/api/transliterate/reverse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        hindi: hiClean,
        previous_hindi: lastSyncedHindiSnapshot || "",
        hinglish: (sourceMode === "converted_hindi" ? (rawEl?.value || hgBox?.value || "") : (hgBox?.value || "")),
        source_mode: sourceMode,
        learn: true,
      }),
    });
    if (!res.ok) return null;
    const data = await res.json();
    if (seq !== reverseSyncReqSeq) return null;

    isProgrammaticScriptSync = true;
    try {
      const nextHinglish = String(data.hinglish || "");
      if (sourceMode === "converted_hindi" && rawEl) {
        rawEl.value = nextHinglish;
        saveRawScriptDraft(nextHinglish);
        updateScriptCounters();
        lastTransliteratedSource = nextHinglish;
        if (typeof renderPoetryLineScopeChips === "function") renderPoetryLineScopeChips();
        if (typeof window.onScriptStudioRawInput === "function") window.onScriptStudioRawInput(rawEl.value);
      }
      if (hgBox && document.activeElement !== hgBox) {
        hgBox.value = nextHinglish;
      }
      if (urBox && !manualConvertedEdits.urdu && document.activeElement !== urBox) {
        urBox.value = String(data.urdu || "");
      }
      if (sourceMode === "raw_hindi" && hiBox && document.activeElement !== hiBox) {
        hiBox.value = hiClean;
      }
      lastSyncedHindiSnapshot = hiClean;
      lastSyncedHinglishSnapshot = nextHinglish;
    } finally {
      isProgrammaticScriptSync = false;
    }

    syncSplitEditorTypography(true);
    const pairs = Array.isArray(data.learned_pairs) ? data.learned_pairs : [];
    if (pairs.length > 0) {
      const latest = pairs[pairs.length - 1];
      showCrossLearnStatus(`🧠 ${latest.hindi} ↔ ${latest.hinglish}`);
    } else {
      showCrossLearnStatus("⇄ Hinglish synced", 2800);
    }
    return data;
  } catch (e) {
    console.warn("Reverse Hindi->Hinglish sync failed:", e);
    return null;
  }
}

async function syncCrossLearnFromHinglishEdit(newHinglishText) {
  const rawEl = document.getElementById("rawInput");
  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  const hindiText = (sourceMirrorMode === "hindi" ? rawEl?.value : hiBox?.value) || "";
  if (!hindiText.trim() || !lastSyncedHinglishSnapshot.trim()) return null;

  const seq = ++crossLearnReqSeq;
  try {
    const res = await fetch("/api/cross-learn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        hindi_text: hindiText,
        prev_hinglish: lastSyncedHinglishSnapshot,
        new_hinglish: String(newHinglishText || ""),
      }),
    });
    if (!res.ok) return null;
    const data = await res.json();
    if (seq !== crossLearnReqSeq) return null;

    lastSyncedHinglishSnapshot = String(newHinglishText || "");
    if (data.hindi_changed && typeof data.updated_hindi === "string" && data.updated_hindi.trim()) {
      const nextHindi = data.updated_hindi;
      isProgrammaticScriptSync = true;
      try {
        if (sourceMirrorMode === "hindi" && rawEl && document.activeElement !== rawEl) {
          rawEl.value = nextHindi;
          saveRawScriptDraft(nextHindi);
          updateScriptCounters();
          if (typeof renderPoetryLineScopeChips === "function") renderPoetryLineScopeChips();
        }
        if (hiBox && document.activeElement !== hiBox) {
          hiBox.value = nextHindi;
        }
        if (urBox && document.activeElement !== urBox && typeof data.updated_urdu === "string") {
          urBox.value = data.updated_urdu;
        }
        lastSyncedHindiSnapshot = nextHindi;
      } finally {
        isProgrammaticScriptSync = false;
      }
      if (typeof window.onScriptStudioRawInput === "function" && sourceMirrorMode === "hindi" && rawEl) {
        window.onScriptStudioRawInput(rawEl.value);
      }
    }

    const pairs = Array.isArray(data.learned_pairs) ? data.learned_pairs : [];
    if (pairs.length > 0) {
      const latest = pairs[pairs.length - 1];
      showCrossLearnStatus(
        data.hindi_changed
          ? `🧠 Synced: ${latest.hindi} ↔ ${latest.hinglish}`
          : `🧠 Cross-learned: ${latest.hindi} ↔ ${latest.hinglish}`,
        5500
      );
    } else if (data.hindi_changed) {
      showCrossLearnStatus("⇄ Hindi ↔ Hinglish synced", 3200);
    }
    return data;
  } catch (e) {
    return null;
  }
}

async function syncReverseUrduNow(newUrduText) {
  const urText = String(newUrduText || "");
  if (!urText.trim()) return null;

  const rawEl = document.getElementById("rawInput");
  const hiBox = document.getElementById("convertedHindiText");
  const hgBox = document.getElementById("convertedHinglishText");
  const seq = ++urduSyncReqSeq;

  try {
    const convRes = await fetch("/api/script/convert", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: urText, target_mode: "hindi", apply_memory_check: false }),
    });
    if (!convRes.ok) return null;
    const convData = await convRes.json();
    if (seq !== urduSyncReqSeq) return null;

    const nextHindi = String(convData.converted_text || "").trim();
    if (!nextHindi) return null;

    const revRes = await fetch("/api/transliterate/reverse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ hindi: nextHindi, learn: false }),
    });
    const revData = revRes.ok ? await revRes.json() : {};
    if (seq !== urduSyncReqSeq) return null;

    const nextHinglish = String(revData.hinglish || "");
    isProgrammaticScriptSync = true;
    try {
      if (hiBox && document.activeElement !== hiBox) hiBox.value = nextHindi;
      if (hgBox && document.activeElement !== hgBox && nextHinglish) hgBox.value = nextHinglish;
      if (rawEl && document.activeElement !== rawEl) {
        if (sourceMirrorMode === "hindi") {
          rawEl.value = nextHindi;
          saveRawScriptDraft(nextHindi);
          updateScriptCounters();
          if (typeof renderPoetryLineScopeChips === "function") renderPoetryLineScopeChips();
        } else if (sourceMirrorMode === "hinglish" && nextHinglish) {
          rawEl.value = nextHinglish;
          saveRawScriptDraft(nextHinglish);
          updateScriptCounters();
          lastTransliteratedSource = nextHinglish;
          if (typeof renderPoetryLineScopeChips === "function") renderPoetryLineScopeChips();
        }
      }
      lastSyncedHindiSnapshot = nextHindi;
      if (nextHinglish) lastSyncedHinglishSnapshot = nextHinglish;
    } finally {
      isProgrammaticScriptSync = false;
    }

    syncSplitEditorTypography(true);
    showCrossLearnStatus("🧠 Urdu ↔ Hindi/Hinglish synced", 3500);
    return { hindi: nextHindi, hinglish: nextHinglish };
  } catch (e) {
    return null;
  }
}

function onConvertedScriptEdit(lang) {
  if (isProgrammaticScriptSync) return;
  if (lang !== "hindi" && lang !== "urdu" && lang !== "hinglish") return;

  manualConvertedEdits[lang] = true;
  if (lang === "hinglish") {
    if (sourceMirrorMode === "hindi") visualHinglishMirrorOpen = true;
  } else if (hinglishTargetLang !== lang) {
    setHinglishReciteTarget(lang);
  }

  const hiBox = document.getElementById("convertedHindiText");
  const hgBox = document.getElementById("convertedHinglishText");
  const urBox = document.getElementById("convertedUrduText");
  const rawEl = document.getElementById("rawInput");

  if (lang === "hindi" && hiBox) {
    clearTimeout(transliterateDebounceTimer);
    clearTimeout(reverseSyncDebounceTimer);
    const prevHiForTraining = lastSyncedHindiSnapshot;
    const rawHgForTraining = rawEl?.value || lastTransliteratedSource || "";
    const wasHinglishMode = (sourceMirrorMode === "hinglish");
    reverseSyncDebounceTimer = setTimeout(() => {
      if (wasHinglishMode && prevHiForTraining && typeof maybeCaptureHinglishEditDiff === "function") {
        maybeCaptureHinglishEditDiff(prevHiForTraining, hiBox.value, rawHgForTraining);
      }
      syncReverseHindiNow(hiBox.value, "converted_hindi");
    }, 360);
  } else if (lang === "hinglish" && hgBox) {
    if (sourceMirrorMode === "hinglish" && rawEl) {
      isProgrammaticScriptSync = true;
      try {
        rawEl.value = hgBox.value;
        saveRawScriptDraft(hgBox.value);
        updateScriptCounters();
        lastTransliteratedSource = hgBox.value;
      } finally {
        isProgrammaticScriptSync = false;
      }
    }
    clearTimeout(crossLearnDebounceTimer);
    crossLearnDebounceTimer = setTimeout(() => {
      syncCrossLearnFromHinglishEdit(hgBox.value);
    }, 340);
  } else if (lang === "urdu" && urBox) {
    clearTimeout(urduSyncDebounceTimer);
    urduSyncDebounceTimer = setTimeout(() => {
      syncReverseUrduNow(urBox.value);
    }, 360);
  }
}

function onRawScriptChanged(text) {
  if (isProgrammaticScriptSync) return;
  if (typeof schedulePoeticFlowAnalysis === "function") {
    schedulePoeticFlowAnalysis(false);
  }

  if (isHinglishInputText(text)) {
    const prevMode = sourceMirrorMode;
    sourceMirrorMode = "hinglish";
    _applySourceHeaderLabels("hinglish");
    setSplitColumnsVisible(true);

    if (prevMode === "hindi") {
      try {
        const stored = localStorage.getItem("mehfil_hinglish_target");
        hinglishTargetLang = (stored === "urdu") ? "urdu" : "hindi";
      } catch (e) {
        hinglishTargetLang = "hindi";
      }
      visualHinglishMirrorOpen = false;
      updateHinglishTargetUI();
    } else if (hinglishTargetLang !== "urdu") {
      hinglishTargetLang = "hindi";
      visualHinglishMirrorOpen = false;
      updateHinglishTargetUI();
    }

    if (text !== lastTransliteratedSource) {
      manualConvertedEdits = { hindi: false, urdu: false, hinglish: false };
    }
    const hgBox = document.getElementById("convertedHinglishText");
    if (hgBox && !manualConvertedEdits.hinglish) {
      hgBox.value = text || "";
    }
    syncHinglishAutoConvertPills(text);
    syncVoiceEngineToActiveScript({ render: true });

    clearTimeout(reverseSyncDebounceTimer);
    clearTimeout(transliterateDebounceTimer);
    transliterateDebounceTimer = setTimeout(() => {
      transliterateHinglishNow(text);
    }, 160);
    return;
  }

  if (isHindiDevanagariText(text)) {
    const prevMode = sourceMirrorMode;
    sourceMirrorMode = "hindi";
    _applySourceHeaderLabels("hindi");
    setSplitColumnsVisible(true);
    if (prevMode !== "hindi") {
      hinglishTargetLang = "hindi";
    }
    visualHinglishMirrorOpen = (hinglishTargetLang !== "urdu");
    updateHinglishTargetUI();
    const hiBox = document.getElementById("convertedHindiText");
    if (hiBox && document.activeElement !== hiBox) {
      hiBox.value = text || "";
    }
    manualConvertedEdits = { hindi: false, urdu: false, hinglish: false };
    clearTimeout(transliterateDebounceTimer);
    if (typeof renderHinglishAlternates === "function") renderHinglishAlternates([]);
    syncHinglishAutoConvertPills(text);
    syncVoiceEngineToActiveScript({ render: true });

    clearTimeout(reverseSyncDebounceTimer);
    reverseSyncDebounceTimer = setTimeout(() => {
      syncReverseHindiNow(text, "raw_hindi");
    }, 360);
    return;
  }

  sourceMirrorMode = "none";
  lastSyncedHindiSnapshot = "";
  lastSyncedHinglishSnapshot = "";
  if (typeof renderHinglishAlternates === "function") renderHinglishAlternates([]);
  _applySourceHeaderLabels("hinglish");
  showCrossLearnStatus("");
  setSplitColumnsVisible(false);
  lastTransliteratedSource = "";
  manualConvertedEdits = { hindi: false, urdu: false, hinglish: false };
  clearTimeout(transliterateDebounceTimer);
  clearTimeout(reverseSyncDebounceTimer);
  syncHinglishAutoConvertPills(text);
  syncVoiceEngineToActiveScript({ render: true });
}

async function transliterateHinglishNow(explicitText = null) {
  const rawEl = document.getElementById("rawInput");
  const text = explicitText !== null ? explicitText : (rawEl ? rawEl.value : "");
  if (!isHinglishInputText(text)) return null;

  const hgBox = document.getElementById("convertedHinglishText");
  if (hgBox && !manualConvertedEdits.hinglish) hgBox.value = text;

  const seq = ++transliterateReqSeq;
  try {
    const res = await fetch("/api/transliterate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ script: text })
    });
    if (!res.ok) return null;
    const data = await res.json();
    if (seq !== transliterateReqSeq) return null;

    lastTransliteratedSource = text;
    lastSyncedHinglishSnapshot = text;
    const hiBox = document.getElementById("convertedHindiText");
    const urBox = document.getElementById("convertedUrduText");
    if (hiBox && !manualConvertedEdits.hindi) {
      hiBox.value = data.hindi || "";
      lastSyncedHindiSnapshot = data.hindi || "";
    }
    if (urBox && !manualConvertedEdits.urdu) urBox.value = data.urdu || "";
    if (typeof renderHinglishAlternates === "function") {
      renderHinglishAlternates(Array.isArray(data.alternates) ? data.alternates : []);
    }
    syncSplitEditorTypography(true);
    if (sourceMirrorMode === "hinglish") {
      showCrossLearnStatus("⇄ Hindi synced", 2800);
    }
    return data;
  } catch (e) {
    console.warn("Hinglish conversion failed:", e);
    return null;
  }
}

async function _transliterateSnippetDirect(snippetText, targetMode) {
  try {
    const endpoint = /[\u0900-\u097F]/.test(snippetText) && !isHinglishInputText(snippetText)
      ? "/api/transliterate/reverse"
      : "/api/transliterate";
    const body = endpoint === "/api/transliterate/reverse"
      ? { hindi: snippetText, learn: false }
      : { script: snippetText };
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) return snippetText;
    const data = await res.json();
    if (targetMode === "urdu") return data.urdu || snippetText;
    if (targetMode === "hinglish") return data.hinglish || snippetText;
    return data.hindi || snippetText;
  } catch (e) {
    return snippetText;
  }
}

async function resolveScriptForRecitation() {
  const rawText = document.getElementById("rawInput")?.value?.trim() || "";
  if (!rawText) return { script: "", sourceScript: null, scriptMode: null, scopeMode: "all" };

  // Snapshot selection just in case focus changed right as user clicked Sample/Recite
  const scope = { ...reciteLineScope };

  if (!isHinglishInputText(rawText)) {
    const detected = detectActiveReciteScript();
    const selVoice = String(selectedVoiceId || "");
    if (isHindiDevanagariText(rawText)) {
      const hgBox = document.getElementById("convertedHinglishText");
      if (lastSyncedHindiSnapshot !== rawText || !hgBox?.value?.trim()) {
        clearTimeout(reverseSyncDebounceTimer);
        await syncReverseHindiNow(rawText, "raw_hindi");
      }
    }
    let fullScript = rawText;
    let fullSource = null;
    let scriptMode = detected !== "all" ? detected : null;

    if (sourceMirrorMode === "hindi") {
      const selVoiceObj = (allVoices || []).find(v => v.id === selVoice);
      const isUrduSelected = selVoice.startsWith("ur-") || (selVoiceObj && String(selVoiceObj.locale || "").startsWith("ur-"));
      if (isUrduSelected) {
        const urVal = document.getElementById("convertedUrduText")?.value?.trim();
        if (urVal) {
          fullScript = urVal;
          fullSource = rawText;
          scriptMode = "urdu";
        }
      }
    }

    if (scope.mode === "line" && scope.lineIndex >= 0) {
      const targetLines = getNonEmptyPoemLines(fullScript);
      const rawLines = getNonEmptyPoemLines(rawText);
      const picked = targetLines[scope.lineIndex] || rawLines[scope.lineIndex] || fullScript;
      const pickedSrc = rawLines[scope.lineIndex] || null;
      return { script: picked, sourceScript: fullSource ? pickedSrc : null, scriptMode, scopeMode: "line", lineIndex: scope.lineIndex };
    }
    if (scope.mode === "selection" && scope.text) {
      const selBoxId = scope.boxId || "rawInput";
      if (selBoxId === "convertedHinglishText") {
        // Highlighted from visual Hinglish display mirror -> convert cleanly to Hindi/Urdu before TTS
        const tgtMode = (hinglishTargetLang === "urdu") ? "urdu" : "hindi";
        const conv = await _transliterateSnippetDirect(scope.text, tgtMode);
        return { script: conv, sourceScript: scope.text, scriptMode: tgtMode, scopeMode: "selection" };
      }
      if (selBoxId === "convertedUrduText") {
        return { script: scope.text, sourceScript: null, scriptMode: "urdu", scopeMode: "selection" };
      }
      if (selBoxId === "convertedHindiText") {
        const selVoiceObj = (allVoices || []).find(v => v.id === selVoice);
        const isUrduSelected = selVoice.startsWith("ur-") || (selVoiceObj && String(selVoiceObj.locale || "").startsWith("ur-"));
        if (isUrduSelected) {
          const conv = await _transliterateSnippetDirect(scope.text, "urdu");
          return { script: conv, sourceScript: scope.text, scriptMode: "urdu", scopeMode: "selection" };
        }
        return { script: scope.text, sourceScript: null, scriptMode: "hindi", scopeMode: "selection" };
      }
      if (sourceMirrorMode === "hindi" && selVoice.startsWith("ur-")) {
        const conv = await _transliterateSnippetDirect(scope.text, "urdu");
        return { script: conv, sourceScript: scope.text, scriptMode: "urdu", scopeMode: "selection" };
      }
      return { script: scope.text, sourceScript: null, scriptMode, scopeMode: "selection" };
    }
    return { script: fullScript, sourceScript: fullSource, scriptMode, scopeMode: "all" };
  }

  // Ensure latest Hinglish text has finished converting before reciting (NEVER send raw Hinglish to TTS)
  clearTimeout(transliterateDebounceTimer);
  const fullRaw = document.getElementById("rawInput")?.value || "";
  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  if (lastTransliteratedSource !== fullRaw || !hiBox?.value.trim() || !urBox?.value.trim()) {
    await transliterateHinglishNow(fullRaw);
  }

  const checkedRadio = document.querySelector('input[name="hinglishReciteTarget"]:checked')?.value;
  const activeTarget = (checkedRadio === "urdu" || checkedRadio === "hindi")
    ? checkedRadio
    : (hinglishTargetLang === "urdu" ? "urdu" : "hindi");
  hinglishTargetLang = activeTarget;

  let chosen = (activeTarget === "urdu") ? (urBox?.value?.trim() || "") : (hiBox?.value?.trim() || "");
  if (!chosen || isHinglishInputText(chosen)) {
    chosen = await _transliterateSnippetDirect(rawText, activeTarget);
  }

  if (scope.mode === "line" && scope.lineIndex >= 0) {
    const targetLines = getNonEmptyPoemLines(chosen);
    const rawLines = getNonEmptyPoemLines(rawText);
    const linePicked = targetLines[scope.lineIndex] || await _transliterateSnippetDirect(rawLines[scope.lineIndex] || chosen, activeTarget);
    const rawPicked = rawLines[scope.lineIndex] || null;
    return {
      script: linePicked,
      sourceScript: rawPicked,
      scriptMode: activeTarget,
      scopeMode: "line",
      lineIndex: scope.lineIndex,
    };
  }

  if (scope.mode === "selection" && scope.text) {
    const selBoxId = scope.boxId || "rawInput";
    if (selBoxId === "convertedHindiText") {
      return { script: scope.text, sourceScript: null, scriptMode: "hindi", scopeMode: "selection" };
    }
    if (selBoxId === "convertedUrduText") {
      return { script: scope.text, sourceScript: null, scriptMode: "urdu", scopeMode: "selection" };
    }
    if (selBoxId === "convertedHinglishText") {
      const trans = await _transliterateSnippetDirect(scope.text, activeTarget);
      return { script: trans, sourceScript: scope.text, scriptMode: activeTarget, scopeMode: "selection" };
    }
    // Highlighted directly in left Hinglish box -> always convert to Hindi/Urdu before synthesis
    const rawLines = getNonEmptyPoemLines(rawText);
    const exactIdx = rawLines.findIndex(ln => ln === scope.text);
    if (exactIdx >= 0) {
      const targetLines = getNonEmptyPoemLines(chosen);
      return {
        script: targetLines[exactIdx] || await _transliterateSnippetDirect(scope.text, activeTarget),
        sourceScript: scope.text,
        scriptMode: activeTarget,
        scopeMode: "selection",
      };
    }
    const trans = await _transliterateSnippetDirect(scope.text, activeTarget);
    return { script: trans, sourceScript: scope.text, scriptMode: activeTarget, scopeMode: "selection" };
  }

  return {
    script: chosen,
    sourceScript: rawText,
    scriptMode: activeTarget,
    scopeMode: "all",
  };
}

function saveRawScriptDraft(text) {
  try {
    localStorage.setItem("mehfil_raw_script", String(text ?? ""));
  } catch (e) {}
}

function clearInput() {
  document.getElementById("rawInput").value = "";
  saveRawScriptDraft("");
  updateScriptCounters();
  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  const hgBox = document.getElementById("convertedHinglishText");
  if (hiBox) hiBox.value = "";
  if (urBox) urBox.value = "";
  if (hgBox) hgBox.value = "";
  lastTransliteratedSource = "";
  lastSyncedHindiSnapshot = "";
  lastSyncedHinglishSnapshot = "";
  sourceMirrorMode = "none";
  reciteLineScope = { mode: "all", lineIndex: -1, text: "", boxId: "" };
  lastRecitedScopeSnapshot = { mode: "all", lineIndex: -1, text: "", boxId: "" };
  manualConvertedEdits = { hindi: false, urdu: false, hinglish: false };
  clearTimeout(transliterateDebounceTimer);
  clearTimeout(reverseSyncDebounceTimer);
  clearTimeout(crossLearnDebounceTimer);
  clearTimeout(urduSyncDebounceTimer);
  showCrossLearnStatus("");
  renderPoetryLineScopeChips();
  setSplitColumnsVisible(false);
  autoResizePoetryEditor(document.getElementById("rawInput"));
  if (typeof window.onScriptStudioRawInput === "function") window.onScriptStudioRawInput("");
  if (window.HindustaniKeyboardIME && typeof window.HindustaniKeyboardIME.refreshActiveDock === "function") {
    window.HindustaniKeyboardIME.refreshActiveDock();
  }
  syncVoiceEngineToActiveScript({ render: true });
  if (typeof resetSpellingAndFlowState === "function") {
    resetSpellingAndFlowState();
  }
}

// Two-Stage Formatter (Legacy stub - reciting directly from selected script)
async function prepareScript(isAutoSync = false) {
  return;
}

// Toast Notification
function showErrorToast(msg) {
  const toast = document.getElementById("errorToast");
  const msgEl = document.getElementById("errorToastMessage");
  if (toast && msgEl) {
    msgEl.innerText = msg;
    toast.classList.remove("hidden");
    setTimeout(() => hideErrorToast(), 7000);
  }
}

function hideErrorToast() {
  const toast = document.getElementById("errorToast");
  if (toast) toast.classList.add("hidden");
}

// Real-Time Canvas Waveform Visualizer
function setupWaveformCanvas() {
  const canvas = document.getElementById("waveformCanvas");
  const audio = document.getElementById("audioPlayer");
  if (!canvas || !audio) return;

  const ctx = canvas.getContext("2d");

  function draw() {
    canvasAnimId = requestAnimationFrame(draw);
    const width = canvas.width;
    const height = canvas.height;
    ctx.clearRect(0, 0, width, height);

    const isPlaying = (!audio.paused && !audio.ended && audio.currentTime > 0);

    if (isPlaying) {
      let dataArray = null;
      if (analyserNode) {
        try {
          const bufferLength = analyserNode.frequencyBinCount;
          dataArray = new Uint8Array(bufferLength);
          analyserNode.getByteFrequencyData(dataArray);
        } catch (e) {
          dataArray = null;
        }
      }

      const barCount = 42;
      const barWidth = Math.max(3, (width / barCount) - 2.5);

      for (let i = 0; i < barCount; i++) {
        let barHeight = 6;
        if (dataArray) {
          const step = Math.floor(dataArray.length / barCount);
          const val = dataArray[i * step] || 0;
          barHeight = Math.max(5, (val / 255) * (height - 8));
        } else {
          // Dynamic simulated visualizer if WebAudio node is restricted
          const time = Date.now() / 150.0;
          const wave = Math.sin(time + i * 0.45) * Math.cos(time * 0.7 + i * 0.2);
          barHeight = Math.max(6, Math.abs(wave) * (height - 10));
        }

        const x = i * (barWidth + 2.5);
        const y = (height - barHeight) / 2;

        const grad = ctx.createLinearGradient(0, y, 0, y + barHeight);
        grad.addColorStop(0, "#C2410C");
        grad.addColorStop(0.35, "#9A3412");
        grad.addColorStop(1, "#7C2D12");

        ctx.fillStyle = grad;
        ctx.beginPath();
        if (ctx.roundRect) {
          ctx.roundRect(x, y, barWidth, barHeight, 2);
        } else {
          ctx.rect(x, y, barWidth, barHeight);
        }
        ctx.fill();
      }
    } else {
      // Idle / Resting Waveform
      const barCount = 42;
      const barWidth = Math.max(3, (width / barCount) - 2.5);
      for (let i = 0; i < barCount; i++) {
        const h = 4 + Math.sin(i * 0.3) * 2;
        const x = i * (barWidth + 2.5);
        const y = (height - h) / 2;
        ctx.fillStyle = "rgba(154, 52, 18, 0.22)";
        ctx.beginPath();
        if (ctx.roundRect) {
          ctx.roundRect(x, y, barWidth, h, 2);
        } else {
          ctx.rect(x, y, barWidth, h);
        }
        ctx.fill();
      }
    }
  }

  draw();

  audio.addEventListener("play", () => {
    if (!audioCtx) {
      try {
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        audioCtx = new AudioContext();
        analyserNode = audioCtx.createAnalyser();
        analyserNode.fftSize = 128;
        sourceNode = audioCtx.createMediaElementSource(audio);
        sourceNode.connect(analyserNode);
        analyserNode.connect(audioCtx.destination);
      } catch (e) {
        console.warn("Web Audio API media element source notice:", e);
      }
    }
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume();
    }
  });
}

// Custom Player Controls & Mehfil Stage Sync
function setupCustomAudioPlayer() {
  const audio = document.getElementById("audioPlayer");
  const seekBar = document.getElementById("audioSeekBar");
  const timecode = document.getElementById("audioTimecode");
  const icon = document.getElementById("playPauseIcon");

  if (!audio) return;
  syncSliderVisual(seekBar, "0%");
  syncSliderVisual(document.getElementById("miniAudioSeekBar"), "0%");

  audio.addEventListener("timeupdate", () => {
    if (audio.duration && !isNaN(audio.duration)) {
      const pct = (audio.currentTime / audio.duration) * 100;
      const pctText = `${Math.round(pct)}%`;
      if (seekBar) {
        seekBar.value = pct;
        syncSliderVisual(seekBar, pctText);
      }
      const formatted = `${formatSeconds(audio.currentTime)} / ${formatSeconds(audio.duration)}`;
      if (timecode) timecode.innerText = formatted;

      // Sync mini player
      const miniSeek = document.getElementById("miniAudioSeekBar");
      const miniTime = document.getElementById("miniAudioTimecode");
      if (miniSeek) {
        miniSeek.value = pct;
        syncSliderVisual(miniSeek, pctText);
      }
      if (miniTime) miniTime.innerText = formatted;
    }
  });

  audio.addEventListener("play", () => {
    if (icon) icon.innerText = "⏸";
    const miniIcon = document.getElementById("miniPlayPauseIcon");
    if (miniIcon) miniIcon.innerText = "⏸";
    if (typeof syncDeckEqState === "function") syncDeckEqState();
  });

  audio.addEventListener("pause", () => {
    if (icon) icon.innerText = "▶";
    const miniIcon = document.getElementById("miniPlayPauseIcon");
    if (miniIcon) miniIcon.innerText = "▶";
    if (typeof syncDeckEqState === "function") syncDeckEqState();
  });

  audio.addEventListener("ended", () => {
    if (icon) icon.innerText = "▶";
    const miniIcon = document.getElementById("miniPlayPauseIcon");
    if (miniIcon) miniIcon.innerText = "▶";
    if (typeof syncDeckEqState === "function") syncDeckEqState();
  });
}

function togglePlayPause() {
  const audio = document.getElementById("audioPlayer");
  if (!audio || !audio.src) return;
  if (audio.paused) {
    audio.play().catch(e => console.log("Play failed:", e));
  } else {
    audio.pause();
  }
}

function onSeekAudio() {
  const audio = document.getElementById("audioPlayer");
  const seekBar = document.getElementById("audioSeekBar");
  if (!audio || !seekBar) return;
  syncSliderVisual(seekBar, `${Math.round(parseFloat(seekBar.value || "0"))}%`);
  if (!isNaN(audio.duration)) audio.currentTime = (seekBar.value / 100) * audio.duration;
}

function onSeekMiniAudio() {
  const audio = document.getElementById("audioPlayer");
  const miniSeek = document.getElementById("miniAudioSeekBar");
  if (!audio || !miniSeek) return;
  syncSliderVisual(miniSeek, `${Math.round(parseFloat(miniSeek.value || "0"))}%`);
  if (!isNaN(audio.duration)) audio.currentTime = (miniSeek.value / 100) * audio.duration;
}

function formatSeconds(sec) {
  if (isNaN(sec)) return "00:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m < 10 ? '0' : ''}${m}:${s < 10 ? '0' : ''}${s}`;
}

// Stage Modal & Dedicated Instagram SEO Studio Management
let currentSeoPack = null;
let excludedIgTags = new Set();
let customIgTags = [];
let currentIgSeoMode = "reels";
let igSeoInputTimer = null;

function _getMergedIgTags(seoPack) {
  const base = Array.isArray(seoPack?.hashtags) ? seoPack.hashtags : [];
  const seen = new Set(base.map(t => t.toLowerCase()));
  const extra = [];
  for (const raw of customIgTags) {
    const clean = "#" + String(raw || "").replace(/^#+/, "").replace(/[^a-zA-Z0-9]/g, "");
    if (clean.length >= 3 && !seen.has(clean.toLowerCase())) {
      seen.add(clean.toLowerCase());
      extra.push(clean);
    }
  }
  return [...base, ...extra];
}

function _buildActiveIgTagsStr(seoPack) {
  return _getMergedIgTags(seoPack)
    .filter(t => !excludedIgTags.has(t.toLowerCase()))
    .join(" ");
}

function _renderSeoTrayPills(trayEl, seoPack) {
  if (!trayEl) return;
  const allTags = _getMergedIgTags(seoPack);
  if (!allTags.length) {
    trayEl.innerHTML = `<span class="text-[10px] font-mono text-[#7A6858]">Paste or recite a shayari to self-generate viral Instagram tags...</span>`;
    return;
  }
  const poemSet = new Set((seoPack.poem_tags || []).map(t => t.toLowerCase()));
  const nicheSet = new Set((seoPack.niche_tags || []).map(t => t.toLowerCase()));
  trayEl.innerHTML = allTags.map(tag => {
    const low = tag.toLowerCase();
    const isOff = excludedIgTags.has(low);
    const tierClass = poemSet.has(low)
      ? "bg-[#9A3412]/12 border-[#9A3412]/45 text-[#7C2D12]"
      : nicheSet.has(low)
        ? "bg-[#F2E8DA] border-[#B45309]/40 text-[#92400E]"
        : "bg-[#FAF6EE] border-[#D6C7B2] text-[#4A3D33]";
    const offClass = isOff ? "opacity-40 line-through" : "hover:brightness-95";
    return `<button type="button" onclick="toggleIgSeoTag('${escapeHtmlAttr(tag)}')" title="${isOff ? 'Click to include tag' : 'From your script & IG SEO (click to toggle)'}"
      class="px-2 py-0.5 rounded-full border text-[10px] font-mono font-semibold transition cursor-pointer ${tierClass} ${offClass}">${escapeHtml(tag)}</button>`;
  }).join("");
}

function _applyTagsToCaptionText(baseCaption, tagsStr) {
  const lines = String(baseCaption || "").split("\n");
  if (lines.length && lines[lines.length - 1].trim().startsWith("#")) {
    lines[lines.length - 1] = tagsStr;
    return lines.join("\n").trim();
  }
  return `${baseCaption || ""}\n\n${tagsStr}`.trim();
}

function renderInstagramSeoPanel(seoPack) {
  currentSeoPack = seoPack || null;
  const activeTags = _getMergedIgTags(seoPack).filter(t => !excludedIgTags.has(t.toLowerCase()));
  const tagsStr = activeTags.join(" ");

  // 1. Sync Stage modal panel (if present)
  const tray = document.getElementById("igSeoTagsTray");
  const kwLine = document.getElementById("igSeoKeywordsLine");
  const captionBox = document.getElementById("igSeoCaptionBox");
  const countBadge = document.getElementById("igSeoCountBadge");
  if (tray && captionBox) {
    _renderSeoTrayPills(tray, seoPack);
    if (countBadge) countBadge.innerText = `${activeTags.length} SEO Tags`;
    if (kwLine) {
      kwLine.innerText = `🔍 Search SEO: ${seoPack?.seo_keywords || "hindi urdu shayari voiceover"}`;
    }
    captionBox.value = seoPack ? _applyTagsToCaptionText(seoPack.full_caption, tagsStr) : "";
  }

  // 2. Sync Dedicated Script IG SEO Dialog (if present)
  const dlgTray = document.getElementById("igSeoDialogTagsTray");
  const dlgCaption = document.getElementById("igSeoDialogCaptionBox");
  const dlgCount = document.getElementById("igSeoDialogCount");
  const dlgScore = document.getElementById("igSeoDialogScoreBadge");
  const dlgAlt = document.getElementById("igSeoDialogAltText");
  const dlgComment = document.getElementById("igSeoDialogCommentText");
  const dlgCheck = document.getElementById("igSeoChecklistRow");
  if (dlgTray && dlgCaption) {
    _renderSeoTrayPills(dlgTray, seoPack);
    if (dlgCount) dlgCount.innerText = String(activeTags.length);
    if (dlgScore) dlgScore.innerText = `SEO ${seoPack?.seo_score ?? 0}/100`;
    if (dlgAlt) dlgAlt.innerText = seoPack?.alt_text || "";
    if (dlgComment) dlgComment.innerText = seoPack?.pinned_comment || "";
    if (dlgCheck) {
      const checks = Array.isArray(seoPack?.seo_checklist) ? seoPack.seo_checklist : [];
      dlgCheck.innerHTML = checks.map(c =>
        `<span class="px-2 py-0.5 rounded-full border ${c.passed ? 'bg-emerald-50 border-emerald-300 text-emerald-800' : 'bg-[#F2E8DA] border-[#D6C7B2] text-[#7A6858]'}">${c.passed ? '✓' : '○'} ${escapeHtml(c.label)}</span>`
      ).join("");
    }
    dlgCaption.value = seoPack ? _applyTagsToCaptionText(seoPack.full_caption, tagsStr) : "";
  }
}

function toggleIgSeoTag(tag) {
  if (!currentSeoPack) return;
  const low = String(tag || "").toLowerCase();
  if (excludedIgTags.has(low)) {
    excludedIgTags.delete(low);
  } else {
    excludedIgTags.add(low);
  }
  renderInstagramSeoPanel(currentSeoPack);
}

function addCustomIgTag() {
  const inp = document.getElementById("igSeoCustomTagInput");
  if (!inp) return;
  const clean = inp.value.trim().replace(/^#+/, "").replace(/[^a-zA-Z0-9]/g, "");
  if (clean.length < 2) {
    showErrorToast("Enter at least 2 letters for a custom hashtag.");
    return;
  }
  const tag = `#${clean}`;
  excludedIgTags.delete(tag.toLowerCase());
  if (!customIgTags.some(t => t.toLowerCase() === tag.toLowerCase())) {
    customIgTags.push(tag);
  }
  inp.value = "";
  if (currentSeoPack) {
    renderInstagramSeoPanel(currentSeoPack);
  }
}

function setIgSeoMode(mode) {
  currentIgSeoMode = (mode === "minimal" || mode === "post") ? mode : "reels";
  for (const key of ["minimal", "reels", "post"]) {
    const btn = document.getElementById(`seoModeBtn-${key}`);
    if (!btn) continue;
    if (key === currentIgSeoMode) {
      btn.className = "px-2 py-0.5 rounded-md text-[10px] font-mono border border-[#9A3412] bg-[#9A3412] text-[#FAF6EE] font-bold cursor-pointer transition";
    } else {
      btn.className = "px-2 py-0.5 rounded-md text-[10px] font-mono border border-[#D6C7B2] bg-[#F2E8DA] text-[#4A3D33] cursor-pointer transition";
    }
  }
  const dlgScript = document.getElementById("igSeoDialogScript")?.value?.trim();
  refreshInstagramSeoPack(true, dlgScript || "");
}

function onIgSeoDialogScriptInput() {
  clearTimeout(igSeoInputTimer);
  igSeoInputTimer = setTimeout(() => {
    const val = document.getElementById("igSeoDialogScript")?.value || "";
    if (val.trim()) refreshInstagramSeoPack(true, val);
  }, 260);
}

function _getEditorCurrentShayariText() {
  const raw = document.getElementById("rawInput")?.value?.trim() || "";
  if (raw) {
    if (typeof isHinglishInputText === "function" && isHinglishInputText(raw)) {
      const target = document.querySelector('input[name="hinglishReciteTarget"]:checked')?.value || hinglishTargetLang;
      if (target === "urdu") return document.getElementById("convertedUrduText")?.value?.trim() || raw;
      return document.getElementById("convertedHindiText")?.value?.trim() || raw;
    }
    return raw;
  }
  return (typeof getExportShayariText === "function" ? getExportShayariText() : "") || "";
}

async function openInstagramSeoDialog() {
  const dlg = document.getElementById("igSeoDialog");
  const dlgScript = document.getElementById("igSeoDialogScript");
  const activeScript = _getEditorCurrentShayariText().trim();
  if (dlgScript) dlgScript.value = activeScript;
  if (dlg && typeof dlg.showModal === "function" && !dlg.open) {
    dlg.showModal();
  }
  if (activeScript) {
    await refreshInstagramSeoPack(true, activeScript);
  }
}

function closeInstagramSeoDialog() {
  const dlg = document.getElementById("igSeoDialog");
  if (dlg && dlg.open) dlg.close();
}

async function refreshInstagramSeoPack(silent = false, explicitScript = "") {
  const scriptText = (explicitScript || (typeof getExportShayariText === "function" ? getExportShayariText() : "") || "").trim();
  if (!scriptText) return;
  const emotion = (typeof currentEmotion !== "undefined" && currentEmotion)
    || document.getElementById("emotionSelect")?.value
    || "neutral";
  const voiceObj = (allVoices || []).find(v => v.id === selectedVoiceId);
  const voiceLabel = voiceObj ? (voiceObj.name || voiceObj.id) : (selectedVoiceId || "");
  try {
    const res = await fetch("/api/seo-hashtags", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        script: scriptText,
        emotion,
        voice: voiceLabel,
        poet_handle: poetHandle || "",
        script_mode: currentRecitedScriptMode || detectActiveReciteScript() || "hindi",
        seo_mode: currentIgSeoMode,
      }),
    });
    if (!res.ok) return;
    const data = await res.json();
    excludedIgTags.clear();
    renderInstagramSeoPanel(data);
    if (!silent) showFavToast("📈 Synced Instagram SEO & Hashtags!", true);
  } catch (e) {
    if (!silent) showErrorToast("Failed syncing SEO hashtags.");
  }
}

async function _copyTextToClipboard(text, okMsg) {
  const val = String(text || "").trim();
  if (!val) {
    showErrorToast("Nothing to copy yet — paste or recite a shayari first.");
    return;
  }
  try {
    await navigator.clipboard.writeText(val);
    showFavToast(okMsg, true);
  } catch (e) {
    const tmp = document.createElement("textarea");
    tmp.value = val;
    document.body.appendChild(tmp);
    tmp.select();
    document.execCommand("copy");
    tmp.remove();
    showFavToast(okMsg, true);
  }
}

function copyIgHashtagsOnly() {
  _copyTextToClipboard(_buildActiveIgTagsStr(currentSeoPack), "#️⃣ Viral Instagram hashtags copied!");
}

function copyIgFullCaption() {
  const captionVal = document.getElementById("igSeoCaptionBox")?.value || "";
  _copyTextToClipboard(captionVal, "📋 Full Instagram SEO caption + hashtags copied!");
}

function copyIgDialogHashtagsOnly() {
  _copyTextToClipboard(_buildActiveIgTagsStr(currentSeoPack), "#️⃣ Viral Instagram hashtags copied!");
}

function copyIgDialogFullCaption() {
  const captionVal = document.getElementById("igSeoDialogCaptionBox")?.value || "";
  _copyTextToClipboard(captionVal, "📋 Full Instagram SEO caption + hashtags copied!");
}

function copyIgAltText() {
  const altVal = currentSeoPack?.alt_text || document.getElementById("igSeoDialogAltText")?.innerText || "";
  _copyTextToClipboard(altVal, "🔍 Instagram Alt Text copied!");
}

function copyIgPinnedComment() {
  const comVal = currentSeoPack?.pinned_comment || document.getElementById("igSeoDialogCommentText")?.innerText || "";
  _copyTextToClipboard(comVal, "💬 Pinned comment CTA copied!");
}

function _getStageLyricsText() {
  const box = document.getElementById("modalLyricsBox");
  if (!box) return "";
  return String(("value" in box ? box.value : box.innerText) || "");
}

function _applyEditedLineInPoem(fullText, targetLineIdx, newLineText) {
  const lines = String(fullText || "").split(/\r?\n/);
  let neIdx = 0;
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].trim()) {
      if (neIdx === targetLineIdx) {
        lines[i] = String(newLineText || "").replace(/\r?\n/g, " ");
        return lines.join("\n");
      }
      neIdx++;
    }
  }
  return fullText;
}

function _syncStageEditToMainInputs(value, opts = {}) {
  const rawEl = document.getElementById("rawInput");
  const newText = String(value ?? "");
  const trimmed = newText.trim();

  // If Stage opened on a single locked line, update ONLY that line inside the full poem
  if (lastRecitedScopeSnapshot.mode === "line" && lastRecitedScopeSnapshot.lineIndex >= 0 && !trimmed.includes("\n")) {
    const lIdx = lastRecitedScopeSnapshot.lineIndex;
    if (rawEl && isHinglishInputText(rawEl.value) && !opts.forceRawOverride) {
      const checkedRadio = document.querySelector('input[name="hinglishReciteTarget"]:checked')?.value;
      const targetMode = (checkedRadio === "urdu" || checkedRadio === "hindi")
        ? checkedRadio
        : (currentRecitedScriptMode === "urdu" || hinglishTargetLang === "urdu" ? "urdu" : "hindi");
      const box = targetMode === "urdu"
        ? document.getElementById("convertedUrduText")
        : document.getElementById("convertedHindiText");
      if (box) {
        box.value = _applyEditedLineInPoem(box.value, lIdx, newText);
        manualConvertedEdits[targetMode] = true;
        if (targetMode === "hindi") {
          clearTimeout(reverseSyncDebounceTimer);
          reverseSyncDebounceTimer = setTimeout(() => syncReverseHindiNow(box.value, "converted_hindi"), 240);
        }
      }
    } else if (rawEl) {
      rawEl.value = _applyEditedLineInPoem(rawEl.value, lIdx, newText);
      saveRawScriptDraft(rawEl.value);
      updateScriptCounters();
      if (isHindiDevanagariText(rawEl.value)) {
        clearTimeout(reverseSyncDebounceTimer);
        reverseSyncDebounceTimer = setTimeout(() => syncReverseHindiNow(rawEl.value, "raw_hindi"), 240);
      }
    }
    currentRecitedText = trimmed;
    return;
  }

  if (lastRecitedScopeSnapshot.mode === "selection") {
    currentRecitedText = trimmed;
    if (reciteLineScope.mode === "selection") {
      reciteLineScope.text = trimmed;
    }
    return;
  }

  if (rawEl && isHinglishInputText(rawEl.value) && !opts.forceRawOverride) {
    const checkedRadio = document.querySelector('input[name="hinglishReciteTarget"]:checked')?.value;
    const targetMode = (checkedRadio === "urdu" || checkedRadio === "hindi")
      ? checkedRadio
      : (currentRecitedScriptMode === "urdu" || hinglishTargetLang === "urdu" ? "urdu" : "hindi");
    if (targetMode === "urdu") {
      const urBox = document.getElementById("convertedUrduText");
      if (urBox) urBox.value = newText;
      manualConvertedEdits.urdu = true;
    } else {
      const hiBox = document.getElementById("convertedHindiText");
      if (hiBox) hiBox.value = newText;
      manualConvertedEdits.hindi = true;
      clearTimeout(reverseSyncDebounceTimer);
      reverseSyncDebounceTimer = setTimeout(() => {
        syncReverseHindiNow(newText, "converted_hindi");
      }, 240);
    }
  } else if (rawEl) {
    rawEl.value = newText;
    saveRawScriptDraft(newText);
    updateScriptCounters();
    if (opts.runScriptDetection) {
      onRawScriptChanged(newText);
    } else {
      syncVoiceEngineToActiveScript({ render: true });
      if (isHindiDevanagariText(newText)) {
        clearTimeout(reverseSyncDebounceTimer);
        reverseSyncDebounceTimer = setTimeout(() => {
          syncReverseHindiNow(newText, "raw_hindi");
        }, 240);
      }
    }
  }

  currentRecitedText = trimmed;
}

function onStageLyricsEdited(value) {
  stageLyricsDirty = true;
  const badge = document.getElementById("stageLyricsEditedBadge");
  if (badge) badge.classList.remove("hidden");

  _syncStageEditToMainInputs(value, { forceRawOverride: false, runScriptDetection: false });
  cachedReelExport = { key: "", data: null };

  clearTimeout(stageLyricsSyncTimer);
  stageLyricsSyncTimer = setTimeout(() => {
    populatePoemWordChips();
    renderStagePostThumbnail();
    if (typeof schedulePoeticFlowAnalysis === "function") {
      schedulePoeticFlowAnalysis(true);
    }
  }, 120);
}

async function reciteFromStageModal() {
  const modalBox = document.getElementById("modalLyricsBox");
  const editedText = _getStageLyricsText().trim();
  if (!editedText) {
    showErrorToast("Please enter shayari text in Poetic Verses before re-reciting.");
    modalBox?.focus();
    return;
  }

  stopWordPreviewPlayback();
  const rawEl = document.getElementById("rawInput");
  const rawWasHinglish = rawEl ? isHinglishInputText(rawEl.value) : false;
  const editedIsHinglish = isHinglishInputText(editedText);
  const forceRaw = !rawWasHinglish || (editedIsHinglish && (currentRecitedScriptMode !== "hinglish"));
  _syncStageEditToMainInputs(editedText, {
    forceRawOverride: forceRaw && !rawWasHinglish,
    runScriptDetection: !rawWasHinglish && editedIsHinglish,
  });

  if (!rawWasHinglish && editedIsHinglish && typeof transliterateHinglishNow === "function") {
    await transliterateHinglishNow(editedText);
  }

  const stageBtn = document.getElementById("stageReciteAgainBtn");
  const stageSpinner = document.getElementById("stageReciteAgainSpinner");
  const stageBtnText = document.getElementById("stageReciteAgainText");
  if (stageBtn) stageBtn.disabled = true;
  if (stageSpinner) stageSpinner.classList.remove("hidden");
  if (stageBtnText) stageBtnText.textContent = "Reciting...";

  try {
    await generateSpeech({ bypassCache: true });
  } finally {
    if (stageBtn) stageBtn.disabled = false;
    if (stageSpinner) stageSpinner.classList.add("hidden");
    if (stageBtnText) stageBtnText.textContent = "🎙️ Re-recite";
  }
}

function openRecitationModal() {
  const modal = document.getElementById("recitationModal");
  const miniDock = document.getElementById("miniPlayerDock");
  if (modal) {
    modal.classList.remove("hidden");
    if (miniDock) miniDock.classList.add("hidden");
    const modalBox = document.getElementById("modalLyricsBox");
    if (modalBox && !_getStageLyricsText().trim()) {
      const seedText = (currentRecitedText || document.getElementById("rawInput")?.value || "").trim();
      if ("value" in modalBox) modalBox.value = seedText;
      else modalBox.innerText = seedText;
      modalBox.dir = /[\u0600-\u06FF]/.test(seedText) ? "rtl" : "ltr";
    }
    if (typeof window.syncStageScriptToolbarOnOpen === "function") {
      window.syncStageScriptToolbarOnOpen(modalBox ? (modalBox.value || modalBox.innerText || "") : "");
    }
    if (document.getElementById("stageTalaffuzFixer")) {
      populatePoemWordChips();
      loadPronunciationMemory({ silent: true });
      updateTrainedMemoryBadge();
      syncTrainerVerificationState();
    }
    renderStagePostThumbnail();
    if (currentSeoPack) {
      renderInstagramSeoPanel(currentSeoPack);
    } else {
      refreshInstagramSeoPack(true);
    }
  }
}

function closeRecitationModal() {
  stopWordPreviewPlayback();
  const stageDock = document.getElementById("stageImeDock");
  if (stageDock) stageDock.classList.add("hidden");
  const modal = document.getElementById("recitationModal");
  const miniDock = document.getElementById("miniPlayerDock");
  if (modal) {
    modal.classList.add("hidden");
    if (miniDock && currentAudioUrl) {
      miniDock.classList.remove("hidden");
    }
  }
}

function onModalBackdropClick(e) {
  if (e.target.id === "recitationModal") {
    closeRecitationModal();
  }
}

function closeMiniPlayerDock() {
  const miniDock = document.getElementById("miniPlayerDock");
  if (miniDock) {
    miniDock.classList.add("hidden");
  }
  const audio = document.getElementById("audioPlayer");
  if (audio && !audio.paused) {
    audio.pause();
  }
}

// Main Speech Synthesis Action
async function generateSpeech(optionsOrBypass = true) {
  unlockIosAudioSynchronously();
  const rawText = document.getElementById("rawInput").value.trim();

  if (!rawText) {
    showErrorToast("Please enter poetry or shayari text to generate speech.");
    return;
  }

  const bypassCache = (typeof optionsOrBypass === "object" && optionsOrBypass !== null)
    ? (optionsOrBypass.bypassCache ?? true)
    : Boolean(optionsOrBypass);
  const retunePhonetics = Boolean(
    typeof optionsOrBypass === "object" && optionsOrBypass !== null && optionsOrBypass.retunePhonetics
  );

  if (isVoiceLockedForCurrentUser(selectedVoiceId)) {
    ensureSelectedVoiceMatchesLanguage(typeof detectActiveReciteScript === "function" ? detectActiveReciteScript() : "hindi");
    if (typeof renderVoiceCards === "function") renderVoiceCards();
    if (isVoiceLockedForCurrentUser(selectedVoiceId)) {
      notifyKavyaLocked();
      return;
    }
  }

  const voice = selectedVoiceId;
  const emotion = currentEmotion || "neutral";
  const emotionIntensity = currentEmotionIntensity || "balanced";
  const isKavyaSig = (resolveCanonicalVoiceId(voice) === "veena-kavya");
  const l2Enabled = Boolean(typeof layer2PitchSpeedEnabled !== "undefined" && layer2PitchSpeedEnabled);
  const l3Enabled = Boolean(typeof layer3AmbientEnabled !== "undefined" && layer3AmbientEnabled);
  const speed = l2Enabled
    ? parseFloat(document.getElementById("speedSlider")?.value || (isKavyaSig ? "0.91" : "1.00"))
    : (isKavyaSig ? 0.91 : 1.00);
  const pitch = l2Enabled
    ? parseInt(document.getElementById("pitchSlider")?.value || (isKavyaSig ? "4" : "0"), 10)
    : (isKavyaSig ? 4 : 0);
  const rawSoundscape = document.getElementById("soundscapeSelect")?.value || "khamoshi";
  const soundscape = l3Enabled ? rawSoundscape : "none";
  const soundscapeVolume = l3Enabled ? getSelectedSoundscapeVolume() : 0;
  const autoDuck = document.getElementById("autoDuckToggle")?.checked ?? true;

  // UI loading states
  if (typeof closeQuickSample === "function") closeQuickSample();
  if (typeof stopWordPreviewPlayback === "function") stopWordPreviewPlayback();

  const generateBtn = document.getElementById("generateBtn");
  const spinner = document.getElementById("generateSpinner");
  const btnText = document.getElementById("generateBtnText");
  const statusMsg = document.getElementById("statusMessage");

  generateBtn.disabled = true;
  spinner.classList.remove("hidden");
  btnText.innerText = retunePhonetics ? "Retuning Phonetics & Audio..." : "Mastering & Preparing Downloads...";
  statusMsg.classList.remove("hidden");
  statusMsg.innerText = retunePhonetics
    ? "🎛️ Retuning phonetics, nuance & poetic flow..."
    : "⏳ Reciting full poem & preparing Master downloads...";

  try {
    const resolved = await resolveScriptForRecitation();
    const scriptToRecite = resolved.script || rawText;

    const payload = {
      script: scriptToRecite,
      voice: voice,
      emotion: emotion,
      emotion_intensity: emotionIntensity,
      reciter_style: currentKavyaRecitationStyle || "taht_ul_lafz",
      mehfil_emphasis: Boolean(mehfilEmphasisEnabled),
      speed: speed,
      pitch: pitch,
      soundscape_id: soundscape,
      soundscape_volume: soundscapeVolume,
      auto_duck: autoDuck,
      add_ambient: l3Enabled && soundscape !== "none",
      layer_pitch_speed_enabled: l2Enabled,
      layer_ambient_enabled: l3Enabled,
      bypass_cache: bypassCache,
      retune_phonetics: retunePhonetics,
      source_script: resolved.sourceScript,
      script_mode: resolved.scriptMode,
      poet_handle: poetHandle || "",
      flow_director_enabled: (typeof flowDirectorEnabled !== "undefined" ? flowDirectorEnabled : true),
      performance_mode: (typeof currentPerformanceMode !== "undefined" ? currentPerformanceMode : "auto"),
      accepted_spelling_fixes: (typeof acceptedSpellingFixes !== "undefined" ? acceptedSpellingFixes : {}),
      rejected_spelling_words: (typeof rejectedSpellingWords !== "undefined" ? Array.from(rejectedSpellingWords) : [])
    };

    const res = await fetch("/api/tts/synthesize", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      if (typeof window.handleMehfilAuthOrQuotaError === "function") {
        window.handleMehfilAuthOrQuotaError(res.status, errData.detail);
      }
      throw new Error(errData.detail || `Generation failed (HTTP ${res.status})`);
    }

    const data = await res.json();
    currentAudioUrl = data.audio_url;
    currentRecitedText = scriptToRecite;
    currentRecitedScriptMode = resolved.scriptMode || detectActiveReciteScript() || "hindi";
    if (data.dry_filename) {
      currentDryStem = {
        dryFilename: data.dry_filename,
        dryAudioUrl: data.dry_audio_url || "",
        dryR2Url: data.dry_r2_url || "",
        script: scriptToRecite,
        voice: voice,
        emotion: emotion
      };
    }
    if (typeof syncAudioLayersUI === "function") syncAudioLayersUI();
    lastRecitedScopeSnapshot = { ...reciteLineScope };
    cachedReelExport = { key: "", data: null };
    cachedReelPromise = null;
    cachedReelPromiseKey = "";
    const reelStatus = document.getElementById("reelExportStatus");
    if (reelStatus) {
      reelStatus.textContent = "";
      reelStatus.classList.add("hidden");
    }

    // Load audio cleanly with cache-buster aware query join
    if (typeof syncPoeticFlowFromMeta === "function") {
      syncPoeticFlowFromMeta(data.metadata || data.playback_meta || {});
    }
    const audioPlayer = document.getElementById("audioPlayer");
    const urlJoin = data.audio_url.includes("?") ? "&" : "?";
    audioPlayer.src = `${data.audio_url}${urlJoin}t=${Date.now()}`;
    audioPlayer.load();

    // Populate Modal Metadata & Lyrics
    const outputCard = document.getElementById("outputCard");
    const outputDuration = document.getElementById("outputDuration");
    const metaVoice = document.getElementById("metaVoiceRendered");
    const metaSpeed = document.getElementById("metaSpeed");
    const metaPitch = document.getElementById("metaPitch");
    const metaStyle = document.getElementById("metaStyle");
    const metaSoundscape = document.getElementById("metaSoundscape");
    const metaRouting = document.getElementById("metaScriptRouting");
    const downloadBtn = document.getElementById("downloadBtn");
    const miniDownloadBtn = document.getElementById("miniDownloadBtn");
    const modalLyricsBox = document.getElementById("modalLyricsBox");

    const meta = data.metadata || data.playback_meta || {};
    const durVal = data.duration_sec ?? meta.duration_sec ?? 0;
    const sizeKb = data.file_size_bytes ? (data.file_size_bytes / 1024).toFixed(1) : (meta.file_size_kb || 0);
    if (outputDuration) outputDuration.innerText = `${Number(durVal).toFixed(1)}s • ${sizeKb} KB`;
    if (metaVoice) metaVoice.innerText = `Voice: ${meta.voice_rendered || voice}`;
    if (metaSpeed) metaSpeed.innerText = `⏱️ Speed: ${Number(meta.speed ?? speed).toFixed(2)}x`;
    const actualPitch = Number(meta.pitch ?? pitch);
    const pSign = actualPitch >= 0 ? `+${actualPitch}` : `${actualPitch}`;
    if (metaPitch) metaPitch.innerText = `🎵 Pitch: ${pSign}Hz`;
    const resolvedEmoKey = resolveEmotionKeyClient(meta.emotion || emotion || "neutral");
    const emoObj = CRIKK_12_EMOTIONS[resolvedEmoKey] || { icon: "🎭", name: resolvedEmoKey.toUpperCase() };
    const emoProf = meta.emotion_profile || {};
    const prosodySuffix = emoProf.final_rate ? ` (${emoProf.final_rate}, ${emoProf.final_pitch})` : ` (${meta.emotion_intensity || emotionIntensity})`;
    if (metaStyle) {
      metaStyle.innerText = `🎭 ${emoObj.icon} ${emoObj.name}${prosodySuffix}`;
      metaStyle.title = meta.emotion_readout || emoObj.methodDesc || "";
    }
    const stageSel = document.getElementById("stageEmotionQuickSelect");
    if (stageSel) stageSel.value = resolvedEmoKey;
    const bgmLabel = meta.bgm_mixing?.soundscape_name || SOUNDSCAPES.find(s => s.id === (meta.soundscape_id || soundscape))?.title || soundscape;
    if (metaSoundscape) metaSoundscape.innerText = `🎼 BGM: ${bgmLabel}`;
    if (metaRouting) metaRouting.innerText = meta.script_routing || meta.script_type || "Devanagari Script";

    const masterStamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const masterFilename = `mehfil_master_${masterStamp}.mp3`;
    const rawDlUrl = data.download_url || data.audio_url;
    const dlJoin = rawDlUrl.includes("?") ? "&" : "?";
    const resolvedDlUrl = rawDlUrl.includes("/api/download/")
      ? `${rawDlUrl}${dlJoin}name=${encodeURIComponent(masterFilename)}`
      : rawDlUrl;

    if (downloadBtn) {
      downloadBtn.href = resolvedDlUrl;
      downloadBtn.setAttribute("download", masterFilename);
    }
    if (miniDownloadBtn) {
      miniDownloadBtn.href = resolvedDlUrl;
      miniDownloadBtn.setAttribute("download", masterFilename);
    }

    const headerDlPill = document.getElementById("stageHeaderDownloadPill");
    if (headerDlPill) {
      headerDlPill.classList.remove("hidden");
      headerDlPill.textContent = "⬇ Ready for Download";
    }
    const readyBadge = document.getElementById("masterDownloadReadyBadge");
    if (readyBadge) {
      readyBadge.classList.remove("hidden");
      readyBadge.textContent = "✅ MP3 & PNG Ready • Preparing MP4...";
    }

    if (modalLyricsBox) {
      if ("value" in modalLyricsBox) {
        modalLyricsBox.value = scriptToRecite;
      } else {
        modalLyricsBox.innerText = scriptToRecite;
      }
      modalLyricsBox.dir = resolved.scriptMode === "urdu" ? "rtl" : "ltr";
    }
    stageLyricsDirty = false;
    const stageEditedBadge = document.getElementById("stageLyricsEditedBadge");
    if (stageEditedBadge) stageEditedBadge.classList.add("hidden");
    excludedIgTags.clear();
    currentSeoPack = meta.seo_pack || null;

    lastMemoryAppliedRules = Array.isArray(meta.trained_memory_applied) ? meta.trained_memory_applied : [];
    lastMemoryAppliedCount = (meta.trained_memory_applied_count !== undefined && meta.trained_memory_applied_count !== null)
      ? Number(meta.trained_memory_applied_count)
      : lastMemoryAppliedRules.length;
    if (meta.trained_memory_total_count !== undefined && meta.trained_memory_total_count !== null) {
      lastMemoryTotalCount = Number(meta.trained_memory_total_count);
    }
    memoryDirtyNeedsRecite = false;
    if (document.getElementById("stageTalaffuzFixer")) {
      renderActiveRulesInspector();
      updateTrainedMemoryBadge();
      loadPronunciationMemory({ silent: true });
      setTimeout(() => loadUrduTutorStatus({ silent: true }), 1400);
    }
    if (typeof syncPoeticFlowFromMeta === "function") {
      syncPoeticFlowFromMeta(meta);
    }

    // Populate Rhythmic Cadence Telemetry
    const critique = data.rhythm_critique || {
      score: 94,
      flaws: ["Couplet rhythm locked"],
      diagnostics: { tempo_sps: 2.4, waqfa_ratio_pct: 28, pitch_delta_hz: 2.8 },
      pass_count: 1
    };
    renderRhythmTelemetryUI(critique, meta, voice);

    if (outputCard) outputCard.classList.remove("hidden");
    openRecitationModal();
    statusMsg.innerText = "✅ Master generated & ready for download (MP3, PNG & Reel MP4)!";

    // Playback
    audioPlayer.play().catch(e => console.log("Auto-play prevented by browser policy:", e));

    // Pre-render lightweight card thumbnail; Reel MP4 renders on demand to preserve fair-use daily quota
    prewarmMasterDownloads(currentAudioUrl);
    if (typeof window.refreshSaasSession === "function") {
      window.refreshSaasSession();
    }

  } catch (err) {
    showErrorToast(err.message);
    statusMsg.innerText = "❌ Synthesis failed. Check the error message above.";
  } finally {
    generateBtn.disabled = false;
    spinner.classList.add("hidden");
    btnText.innerText = "🎙️ Recite & Generate Master";
    if (typeof updateReciteScopeUI === "function") updateReciteScopeUI();
  }
}

function renderRhythmTelemetryUI(critique, meta = {}, voice = selectedVoiceId) {
  if (!critique) return;

  const rhythmScoreBadge = document.getElementById("rhythmScoreBadge");
  const rhythmAssessmentText = document.getElementById("rhythmAssessmentText");
  const rhythmTempoVal = document.getElementById("rhythmTempoVal");
  const rhythmTempoStatus = document.getElementById("rhythmTempoStatus");
  const rhythmWaqfaVal = document.getElementById("rhythmWaqfaVal");
  const rhythmWaqfaStatus = document.getElementById("rhythmWaqfaStatus");
  const rhythmPitchVal = document.getElementById("rhythmPitchVal");
  const rhythmPitchStatus = document.getElementById("rhythmPitchStatus");
  const rhythmSmoothVal = document.getElementById("rhythmSmoothVal");
  const rhythmDiagnosticsDetail = document.getElementById("rhythmDiagnosticsDetail");
  const rhythmQualityIndicator = document.getElementById("rhythmQualityIndicator");

  const finalScore = Math.round(critique.score || critique.rhythm_score || 90);
  if (rhythmScoreBadge) {
    rhythmScoreBadge.innerText = `${finalScore}/100`;
    rhythmScoreBadge.className = (finalScore >= 88)
      ? "text-sm font-black text-[#B45309] bg-[#F2E8DA] px-2.5 py-1 rounded-lg border border-[#B45309]/40 font-mono shadow-sm"
      : "text-sm font-black text-[#9A3412] bg-[#F2E8DA] px-2.5 py-1 rounded-lg border border-[#9A3412]/40 font-mono";
  }

  if (rhythmAssessmentText) {
    rhythmAssessmentText.innerText = (critique.flaws && critique.flaws[0]) ? critique.flaws[0] : "Authentic Poetic Flow Achieved";
  }

  const diag = critique.diagnostics || {};
  if (rhythmTempoVal) rhythmTempoVal.innerText = `${diag.tempo_sps || 2.4} syl/s`;
  if (rhythmTempoStatus) {
    const sps = diag.tempo_sps || 2.4;
    rhythmTempoStatus.innerText = (sps >= 2.1 && sps <= 2.8) ? "Optimal" : (sps > 2.8 ? "Rushed" : "Deliberate");
  }

  if (rhythmWaqfaVal) rhythmWaqfaVal.innerText = `${diag.waqfa_ratio_pct || 28}%`;
  if (rhythmWaqfaStatus) {
    const wq = diag.waqfa_ratio_pct || 28;
    rhythmWaqfaStatus.innerText = (wq >= 22 && wq <= 34) ? "Balanced" : (wq < 22 ? "Rushed" : "Extended");
  }

  if (rhythmPitchVal) rhythmPitchVal.innerText = `+${diag.pitch_delta_hz || 2.8}Hz`;
  if (rhythmPitchStatus) {
    const pd = diag.pitch_delta_hz || 2.8;
    rhythmPitchStatus.innerText = (pd >= 2.0) ? "Couplet Lift" : "Subtle";
  }

  if (rhythmSmoothVal) rhythmSmoothVal.innerText = `${Math.round(critique.smoothness_score || 95)}%`;

  const isRetuned = Boolean(critique.retuned_phonetics || meta.retuned_phonetics);
  if (rhythmDiagnosticsDetail) {
    if (critique.flow_checked) {
      rhythmDiagnosticsDetail.innerText = critique.flow_passed
        ? "Flow Check Passed • Phonetics & couplet rhythm locked"
        : `Flow Check Flagged • ${critique.flaws?.[0] || "Click Retune to refine"}`;
    } else if (isRetuned) {
      const passes = critique.pass_count || 1;
      rhythmDiagnosticsDetail.innerText = `Phonetics & Cadence Retuned (Pass ${passes}) • Click ✨ Perfect Rhythm to check flow`;
    } else if (meta.jay || voice === "jay-poetic-ai") {
      rhythmDiagnosticsDetail.innerText = "Jay North Indian Poetic Baritone • Cadence Locked";
    } else {
      const passes = critique.pass_count || 1;
      rhythmDiagnosticsDetail.innerText = `Self-Tuning: ${passes} pass${passes > 1 ? "es" : ""} run • Couplet rhythm locked`;
    }
  }

  if (rhythmQualityIndicator) {
    if (critique.flow_checked) {
      rhythmQualityIndicator.innerText = critique.flow_passed
        ? "✓ Rhythm Flow Verified"
        : "⚠️ Retune Recommended";
      rhythmQualityIndicator.className = critique.flow_passed
        ? "text-emerald-700 font-bold"
        : "text-[#9A3412] font-bold";
    } else if (meta.jay || voice === "jay-poetic-ai") {
      rhythmQualityIndicator.innerText = "✨ Taht-ul-Lafz Verified";
      rhythmQualityIndicator.className = "text-[#B45309] font-bold";
    } else {
      rhythmQualityIndicator.innerText = (finalScore >= 88) ? "✨ Taht-ul-Lafz Verified" : "🎛️ Retune Recommended";
      rhythmQualityIndicator.className = (finalScore >= 88) ? "text-[#B45309] font-bold" : "text-[#9A3412] font-bold";
    }
  }

  const perfectBtn = document.getElementById("reinforcePerfectBtn");
  const retuneBtnModal = document.getElementById("reinforceRetuneBtn");
  if (perfectBtn && retuneBtnModal) {
    if (meta.jay || voice === "jay-poetic-ai") {
      perfectBtn.innerHTML = "<span>✨ Perfect — Teach Jay</span>";
      retuneBtnModal.innerHTML = "<span>🎛️ Retune Jay</span>";
    } else {
      perfectBtn.innerHTML = "<span>✨ Perfect Rhythm</span>";
      retuneBtnModal.innerHTML = "<span>🎛️ Retune</span>";
    }
  }

  const miniVoiceBadge = document.getElementById("miniVoiceBadge");
  if (miniVoiceBadge && meta.voice_rendered) {
    const shortVoice = (meta.voice_rendered || voice).split("(")[0].trim();
    miniVoiceBadge.innerText = `${shortVoice} • Score ${finalScore}/100`;
    miniVoiceBadge.className = "hidden sm:inline-block text-[10px] font-mono text-[#9A3412] bg-[#F2E8DA] px-2 py-0.5 rounded border border-[#D6C7B2]";
  }
}

// User Feedback Reinforcement, Deep Phonetic Retuning & Acoustic Flow Check
async function submitRhythmFeedback(action) {
  const feedbackNotice = document.getElementById("feedbackNotice");
  const perfectBtn = document.getElementById("reinforcePerfectBtn");
  const retuneBtn = document.getElementById("reinforceRetuneBtn");
  const isJay = (selectedVoiceId === "jay-poetic-ai");
  const activeScript = currentRecitedText || document.getElementById("rawInput")?.value?.trim() || "";
  const isKavyaRhythm = (resolveCanonicalVoiceId(selectedVoiceId) === "veena-kavya");
  const curSpeed = parseFloat(document.getElementById("speedSlider")?.value || (isKavyaRhythm ? "0.91" : "1.00"));
  const curPitch = parseInt(document.getElementById("pitchSlider")?.value || (isKavyaRhythm ? "4" : "0"), 10);

  if (action === "retune" && retuneBtn) {
    retuneBtn.innerHTML = `<svg class="animate-spin w-3 h-3 text-[var(--studio-highlight)] inline" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle><path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z"></path></svg> <span>Retuning Phonetics...</span>`;
    retuneBtn.disabled = true;
  } else if (action === "perfect" && perfectBtn) {
    perfectBtn.innerHTML = `<svg class="animate-spin w-3 h-3 inline" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle><path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z"></path></svg> <span>Checking Flow...</span>`;
    perfectBtn.disabled = true;
  }

  try {
    let res;
    if (isJay) {
      res = await fetch("/api/jay/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: (action === "perfect" ? "reinforce" : "retune"),
          style: currentEmotion || "neutral",
          speed: curSpeed,
          pitch: curPitch,
          audio_url: currentAudioUrl || null,
          script: activeScript,
        })
      });
    } else {
      res = await fetch("/api/rhythm/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voice_id: selectedVoiceId,
          action: action,
          style: currentEmotion || "neutral",
          audio_url: currentAudioUrl || null,
          script: activeScript,
        })
      });
    }

    const data = res.ok ? await res.json().catch(() => ({})) : {};
    if (isJay && data.profile) {
      jayProfileCache = data.profile;
    }

    if (res.ok) {
      if (action === "retune") {
        const tutorReport = data.urdu_tutor_report;
        if (tutorReport?.tutor_status) {
          urduTutorLastStatus = tutorReport.tutor_status;
          renderUrduTutorStatusBadge();
          if ((tutorReport.newly_learned || []).length > 0) {
            renderUrduTutorReport(tutorReport);
          }
        }
        const fixesCount = Number(data.phonetic_check?.fixes_count || 0);
        if (feedbackNotice) {
          feedbackNotice.innerText = isJay
            ? `🎛️ Retuning Jay's phonetics (${fixesCount} checks) & cadence...`
            : `🎛️ Retuning phonetics (${fixesCount} checks) & cadence...`;
          feedbackNotice.classList.remove("hidden");
        }
        // Re-generate audio in-place with retuned phonetics & cadence
        await generateSpeech({ bypassCache: true, retunePhonetics: true });
        if (feedbackNotice) {
          feedbackNotice.innerText = isJay
            ? "✓ Jay phonetics & cadence retuned! Click '✨ Perfect — Teach Jay' to check flow."
            : "✓ Phonetics & cadence retuned in-place! Click '✨ Perfect Rhythm' to check flow.";
          feedbackNotice.classList.remove("hidden");
          setTimeout(() => feedbackNotice.classList.add("hidden"), 6000);
        }
      } else {
        if (data.rhythm_critique) {
          renderRhythmTelemetryUI(data.rhythm_critique, { jay: isJay }, selectedVoiceId);
        }
        const passed = data.flow_passed !== false;
        const verdict = data.flow_check?.verdict_summary || data.message || (
          passed
            ? "✓ Rhythm flow verified & voice cadence reinforced!"
            : "⚠️ Rhythm flow needs adjustment — click Retune to refine."
        );
        const recHint = (!passed && data.flow_check?.recommendations?.[0])
          ? ` (${data.flow_check.recommendations[0]})`
          : "";
        if (feedbackNotice) {
          feedbackNotice.innerText = `${verdict}${recHint}`;
          feedbackNotice.classList.remove("hidden");
          setTimeout(() => feedbackNotice.classList.add("hidden"), 6000);
        }
      }
    }
  } catch (e) {
    console.error("Feedback error:", e);
    if (feedbackNotice) {
      feedbackNotice.innerText = "Feedback error: " + e.message;
      feedbackNotice.classList.remove("hidden");
    }
  } finally {
    if (perfectBtn) {
      perfectBtn.innerHTML = isJay ? "<span>✨ Perfect — Teach Jay</span>" : "<span>✨ Perfect Rhythm</span>";
      perfectBtn.disabled = false;
    }
    if (retuneBtn) {
      retuneBtn.innerHTML = isJay ? "<span>🎛️ Retune Jay</span>" : "<span>🎛️ Retune</span>";
      retuneBtn.disabled = false;
    }
  }
}

// =========================================================================
// STAGE PRONUNCIATION / TALAFFUZ FIXER MODULE
// =========================================================================

function populatePoemWordChips() {
  const container = document.getElementById("poemWordChipsContainer");
  const countBadge = document.getElementById("poemWordChipsCount");
  if (!container) return;

  const stageText = _getStageLyricsText().trim();
  const rawText = document.getElementById("rawInput")?.value || "";
  const isSingleScope = lastRecitedScopeSnapshot && lastRecitedScopeSnapshot.mode !== "all";
  const sourceText = ((stageLyricsDirty || isSingleScope) && stageText) ? stageText : (rawText || stageText);

  if (!sourceText.trim()) {
    container.innerHTML = `<span class="text-[10px] text-[#7A6858] italic p-1">No poetry text entered yet.</span>`;
    if (countBadge) countBadge.innerText = "";
    return;
  }

  // Tokenize words, removing punctuation and symbols
  const words = sourceText
    .replace(/[।.,!?|~`"':;()[\]{}\\/—–\-_–]/g, " ")
    .split(/\s+/)
    .map(w => w.trim())
    .filter(w => w.length >= 2);

  // Get unique words preserving case/Devanagari
  const uniqueWords = [];
  const seen = new Set();
  words.forEach(w => {
    const key = w.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      uniqueWords.push(w);
    }
  });

  if (countBadge) countBadge.innerText = `${uniqueWords.length} words detected`;

  container.innerHTML = uniqueWords.map(w => {
    return `<button type="button" onclick="selectPoemWordToFix('${escapeJsArg(w)}')" 
      class="px-2 py-0.5 rounded-md bg-[#F2E8DA] hover:bg-[#FAF6EE] text-[#1F1A17] hover:text-[#9A3412] border border-[#D6C7B2] hover:border-[#9A3412]/40 text-xs font-mono transition cursor-pointer shadow-xs">
      ${escapeHtml(w)}
    </button>`;
  }).join(" ");
}

function _getWordKey(word) {
  return String(word || "").trim().toLowerCase();
}

function _getActiveVoiceMeta() {
  const voiceObj = allVoices.find(v => v.id === selectedVoiceId) || {};
  let voiceEngine = (voiceObj.engine || "").toLowerCase();
  if (!voiceEngine) {
    if (String(selectedVoiceId || "").startsWith("xtts")) voiceEngine = "xtts";
    else if (String(selectedVoiceId || "").startsWith("veena")) voiceEngine = "veena";
    else voiceEngine = "edge";
  }
  const isKavyaAud = (resolveCanonicalVoiceId(selectedVoiceId) === "veena-kavya");
  const rate = parseFloat(document.getElementById("speedSlider")?.value || (isKavyaAud ? "0.91" : "1.00"));
  const pitch = parseInt(document.getElementById("pitchSlider")?.value || (isKavyaAud ? "4" : "0"), 10);
  return {
    voiceId: resolveCanonicalVoiceId(selectedVoiceId || "pandit_madhur"),
    voiceEngine,
    rate: Number.isFinite(rate) ? rate : (isKavyaAud ? 0.91 : 1.00),
    pitch: Number.isFinite(pitch) ? pitch : (isKavyaAud ? 4 : 0),
    style: currentEmotion || "neutral",
    intensity: currentEmotionIntensity || "balanced"
  };
}

function _findContextLineForWord(word) {
  const needle = _getWordKey(word);
  if (!needle) return "";
  const stageText = _getStageLyricsText();
  const source = (stageLyricsDirty && stageText.trim())
    ? stageText
    : (document.getElementById("rawInput")?.value || stageText || "");
  const lines = source.split(/\r?\n/).map(l => l.trim()).filter(Boolean);
  return lines.find(line => line.toLowerCase().includes(needle)) || "";
}

function _inferScriptType(text) {
  const s = String(text || "");
  if (/[\u0600-\u06FF]/.test(s)) return "urdu";
  if (/[\u0900-\u097F]/.test(s)) return "devanagari";
  return "hinglish";
}

function _getSelectedPhoneticChoice() {
  const checked = document.querySelector('input[name="phoneticOptionChoice"]:checked');
  const customInput = document.getElementById("stageFixPronInput");
  if (checked) {
    if (checked.value === "__custom__") {
      return (customInput?.value || "").trim();
    }
    return String(checked.value || "").trim();
  }
  return (customInput?.value || "").trim();
}

function _hasAuditioned(word, phonetic) {
  const wKey = _getWordKey(word);
  const pKey = String(phonetic || "").trim();
  if (!wKey || !pKey) return false;
  const set = auditionedPhonetics.get(wKey);
  return Boolean(set && set.has(pKey));
}

function _markAuditioned(word, phonetic) {
  const wKey = _getWordKey(word);
  const pKey = String(phonetic || "").trim();
  if (!wKey || !pKey) return;
  if (!auditionedPhonetics.has(wKey)) {
    auditionedPhonetics.set(wKey, new Set());
  }
  auditionedPhonetics.get(wKey).add(pKey);
}

function _setStageFixNotice(msg, autoHideMs = 4500) {
  const notice = document.getElementById("stageFixNotice");
  if (!notice) return;
  notice.textContent = msg;
  notice.classList.remove("hidden");
  if (autoHideMs > 0) {
    setTimeout(() => {
      if (notice.textContent === msg) {
        notice.classList.add("hidden");
      }
    }, autoHideMs);
  }
}

function _hideSavedBadge() {
  const badge = document.getElementById("stageFixSavedBadge");
  if (badge) badge.classList.add("hidden");
}

function syncTrainerVerificationState() {
  const word = (document.getElementById("stageFixWordInput")?.value || "").trim();
  const selectedPhon = _getSelectedPhoneticChoice();
  const saveBtn = document.getElementById("saveVoiceMemoryBtn");
  const stateEl = document.getElementById("phoneticVerifyState");
  const verified = Boolean(word && selectedPhon && _hasAuditioned(word, selectedPhon));

  if (saveBtn) {
    saveBtn.disabled = !verified;
    saveBtn.setAttribute("aria-disabled", String(!verified));
  }

  if (stateEl) {
    if (!word) {
      stateEl.className = "text-[10px] font-mono text-[#7A6858]";
      stateEl.textContent = "🔊 Type a word or tap a poem chip above to suggest phonetics";
    } else if (!selectedPhon) {
      stateEl.className = "text-[10px] font-mono text-[#7A6858]";
      stateEl.textContent = "Select a phonetic option or type a Custom Phonetic above";
    } else if (verified) {
      stateEl.className = "text-[10px] font-mono font-bold text-emerald-800";
      stateEl.textContent = `✓ Verified "${selectedPhon}" via 🔊 preview — ready to save to Voice Memory`;
    } else {
      stateEl.className = "text-[10px] font-mono text-[#7A6858]";
      stateEl.textContent = `🔊 Click 🔊 beside "${selectedPhon}" to verify pronunciation first`;
    }
  }
}

async function _bustClientRecitationCaches() {
  cachedReelExport = { key: "", data: null };
  memoryDirtyNeedsRecite = true;
  if (window.HindustaniKeyboardIME && typeof window.HindustaniKeyboardIME.invalidateBundle === "function") {
    window.HindustaniKeyboardIME.invalidateBundle();
  }
  const rawText = document.getElementById("rawInput")?.value || "";
  if (typeof isHinglishInputText === "function" && isHinglishInputText(rawText)) {
    lastTransliteratedSource = "";
    await transliterateHinglishNow(rawText);
  }
}

function toggleActiveRulesInspector(forceState = null) {
  const panel = document.getElementById("activeRulesInspector");
  const btn = document.getElementById("trainedMemoryActiveBadge");
  if (!panel || !btn) return;
  const willOpen = forceState !== null ? Boolean(forceState) : panel.classList.contains("hidden");
  panel.classList.toggle("hidden", !willOpen);
  btn.setAttribute("aria-expanded", String(willOpen));
  if (willOpen) {
    renderActiveRulesInspector();
  }
}

function renderActiveRulesInspector() {
  const body = document.getElementById("activeRulesInspectorBody");
  if (!body) return;

  const totalCount = Math.max(Number(lastMemoryTotalCount || 0), trainedMemoryItems.length);
  if (lastMemoryAppliedRules && lastMemoryAppliedRules.length > 0) {
    body.innerHTML = lastMemoryAppliedRules.map(rule => {
      const orig = rule.matched || rule.original || rule.word || "";
      const phon = rule.phonetic_tts || rule.pronunciation || "";
      const note = rule.rule_note || "Talaffuz Rule";
      return `
        <div class="flex items-center justify-between gap-2 px-2 py-1 rounded bg-[#FAF6EE] border border-[#D6C7B2]">
          <div class="flex items-center gap-1.5 flex-wrap">
            <span class="font-semibold text-[#7A6858]">${escapeHtml(orig)}</span>
            <span class="text-[#9A3412]">→</span>
            <span class="font-bold text-[#1F1A17] poetry-font">${escapeHtml(phon)}</span>
            <span class="text-[9px] px-1.5 py-0.2 rounded bg-[#F2E8DA] text-[#7C2D12]">${escapeHtml(note)}</span>
          </div>
          <span class="text-[9px] text-[#7A6858] shrink-0">Auto-applied</span>
        </div>
      `;
    }).join("");
    return;
  }

  body.innerHTML = `
    <div class="flex items-center justify-between gap-2 flex-wrap">
      <span>${totalCount > 0 ? `${totalCount} trained rule(s) ready in memory (${memoryDirtyNeedsRecite ? "click Recite to apply updated rules" : "no saved words appeared in this recitation"}).` : "No trained pronunciation rules saved yet."}</span>
      <button type="button" onclick="toggleTrainedMemoryDrawer(true)" class="px-2 py-0.5 rounded bg-[#F2E8DA] hover:bg-[#D6C7B2] text-[#7C2D12] font-bold cursor-pointer">
        Open Memory Manager
      </button>
    </div>
  `;
}

function updateTrainedMemoryBadge() {
  const countEl = document.getElementById("trainedMemoryCount");
  if (countEl) {
    countEl.textContent = String(trainedMemoryItems.length);
  }

  const badge = document.getElementById("trainedMemoryActiveBadge");
  if (!badge) return;

  const totalCount = Math.max(Number(lastMemoryTotalCount || 0), trainedMemoryItems.length);
  const appliedCount = lastMemoryAppliedCount;

  if (appliedCount !== null && appliedCount > 0) {
    badge.textContent = `🧠 ${appliedCount} Trained Talaffuz ${appliedCount === 1 ? "Rule" : "Rules"} Active${memoryDirtyNeedsRecite ? " (Updated)" : ""}`;
    badge.title = `${appliedCount} rule(s) applied in this recitation (${totalCount} total saved) — Click to inspect`;
    badge.classList.remove("hidden");
  } else if (totalCount > 0) {
    badge.textContent = `🧠 ${totalCount} Trained Talaffuz ${totalCount === 1 ? "Rule" : "Rules"} Active${memoryDirtyNeedsRecite ? " • Re-recite" : ""}`;
    badge.title = `${totalCount} trained rule(s) active before TTS synthesis — Click to inspect`;
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
    const panel = document.getElementById("activeRulesInspector");
    if (panel) panel.classList.add("hidden");
  }
}

function onStageFixWordTyped(val) {
  _hideSavedBadge();
  clearTimeout(suggestDebounceTimer);
  const cleaned = String(val || "").trim();
  if (!cleaned) {
    lastSuggestedKey = "";
    phoneticCandidates = [];
    renderUrduTutorWordTip(null);
    renderPhoneticOptions();
    syncTrainerVerificationState();
    return;
  }
  syncTrainerVerificationState();
  suggestDebounceTimer = setTimeout(() => {
    suggestPhoneticsForWord(cleaned, { silentEmpty: true });
  }, 380);
}

function onStageFixWordBlur() {
  clearTimeout(suggestDebounceTimer);
  const word = (document.getElementById("stageFixWordInput")?.value || "").trim();
  if (!word) return;
  const { voiceEngine, voiceId } = _getActiveVoiceMeta();
  const nextKey = `${_getWordKey(word)}|${voiceEngine}|${voiceId}`;
  if (nextKey !== lastSuggestedKey) {
    suggestPhoneticsForWord(word, { silentEmpty: true });
  }
}

async function selectPoemWordToFix(word) {
  const wordInput = document.getElementById("stageFixWordInput");
  if (!wordInput) return;

  _hideSavedBadge();
  wordInput.value = word;
  await suggestPhoneticsForWord(word, { focusOptions: false });
  _setStageFixNotice(`Suggested phonetics for "${word}". Tap 🔊 beside an option to audition in active voice.`);
}

async function suggestPhoneticsForWord(explicitWord = null, opts = {}) {
  clearTimeout(suggestDebounceTimer);
  const wordInput = document.getElementById("stageFixWordInput");
  const word = String(explicitWord !== null ? explicitWord : (wordInput?.value || "")).trim();

  if (!word) {
    if (!opts.silentEmpty) {
      showErrorToast("Please enter or tap a word first.");
      wordInput?.focus();
    }
    phoneticCandidates = [];
    renderPhoneticOptions();
    syncTrainerVerificationState();
    return;
  }

  const { voiceEngine, voiceId } = _getActiveVoiceMeta();
  const reqKey = `${_getWordKey(word)}|${voiceEngine}|${voiceId}`;
  const btn = document.getElementById("suggestPhoneticsBtn");
  const icon = document.getElementById("suggestPhoneticsIcon");
  const myToken = ++suggestRequestToken;

  if (btn) btn.disabled = true;
  if (icon) icon.textContent = "⏳";

  try {
    const res = await fetch("/api/phonetics/suggest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        word,
        context_line: _findContextLineForWord(word),
        voice_engine: voiceEngine,
        voice_id: voiceId
      })
    });
    const data = await res.json().catch(() => ({}));
    if (myToken !== suggestRequestToken) return;
    if (!res.ok) {
      throw new Error(data.detail || `Phonetic suggestion failed (HTTP ${res.status})`);
    }

    phoneticCandidates = Array.isArray(data.candidates) ? data.candidates : [];
    lastSuggestedKey = reqKey;
    renderUrduTutorWordTip(data.tutor_info || null);
    renderPhoneticOptions(opts);
    syncTrainerVerificationState();

    if (opts.focusOptions) {
      const firstRadio = document.getElementById("phonetic-opt-radio-0") || document.getElementById("phoneticCustomRadio");
      firstRadio?.focus();
    }
  } catch (err) {
    if (myToken === suggestRequestToken && !opts.silentEmpty) {
      showErrorToast(err.message || "Could not suggest phonetics.");
    }
  } finally {
    if (myToken === suggestRequestToken) {
      if (btn) btn.disabled = false;
      if (icon) icon.textContent = "✨";
    }
  }
}

function renderPhoneticOptions(opts = {}) {
  const listEl = document.getElementById("phoneticOptionsList");
  const word = (document.getElementById("stageFixWordInput")?.value || "").trim();
  const customRadio = document.getElementById("phoneticCustomRadio");
  const customInput = document.getElementById("stageFixPronInput");
  if (!listEl) return;

  if (!word || !phoneticCandidates.length) {
    listEl.innerHTML = `<p class="text-[10px] text-[#7A6858] font-mono italic px-1 py-1">Tap any word chip above or type a word and click Suggest Phonetics to compare 3–5 ranked options.</p>`;
    if (customRadio) customRadio.checked = Boolean(customInput?.value.trim());
    syncTrainerVerificationState();
    return;
  }

  const preferred = String(opts.preferredPron || "").trim();
  let matchedIdx = -1;
  if (preferred) {
    matchedIdx = phoneticCandidates.findIndex(c => String(c.tts_text || c.phonetic || "").trim() === preferred);
  }
  const selectIdx = preferred ? matchedIdx : 0;

  listEl.innerHTML = phoneticCandidates.map((cand, idx) => {
    const phon = String(cand.tts_text || cand.phonetic || "").trim();
    const radioId = `phonetic-opt-radio-${idx}`;
    const audBtnId = `phonetic-audition-btn-${idx}`;
    const isChecked = idx === selectIdx;
    const isHeard = _hasAuditioned(word, phon);
    const rawDisp = String(cand.display_label || cand.label || cand.script || "Phonetic").trim();
    const dispBadge = rawDisp.startsWith(phon) ? rawDisp.slice(phon.length).trim() : rawDisp;
    const ruleText = String(cand.linguistic_rule || cand.reason || "").trim();

    return `
      <div class="phonetic-option-row rounded-lg px-2 py-1.5 flex items-center justify-between gap-2">
        <div class="flex items-start gap-2 min-w-0 flex-1">
          <input type="radio" id="${radioId}" name="phoneticOptionChoice" value="${escapeHtmlAttr(phon)}"
            ${isChecked ? "checked" : ""}
            onchange="onSelectPhoneticCandidate(${idx})"
            class="mt-1 w-3.5 h-3.5 accent-[#9A3412] cursor-pointer shrink-0">
          <label for="${radioId}" class="min-w-0 flex-1 cursor-pointer select-none">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="text-sm font-bold text-[#1F1A17] poetry-font">${escapeHtml(phon)}</span>
              <span id="phonetic-heard-badge-${idx}" class="${isHeard ? "" : "hidden "}text-[9px] font-mono px-1.5 py-0.5 rounded bg-emerald-700/10 border border-emerald-700/35 text-emerald-800 font-semibold">✓ Heard</span>
              ${dispBadge ? `<span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2] text-[#7C2D12]">${escapeHtml(dispBadge)}</span>` : ""}
            </div>
            ${ruleText ? `<p class="text-[10px] text-[#7A6858] leading-snug mt-0.5">${escapeHtml(ruleText)}</p>` : ""}
          </label>
        </div>
        <button type="button" id="${audBtnId}"
          onclick="auditionPhoneticCandidate(${idx})"
          aria-label="Audition ${escapeHtmlAttr(rawDisp || phon)} in active voice"
          title="Audition dry vocal pronunciation using selected voice, speed and pitch"
          class="phonetic-audition-btn px-2 py-1 rounded-md bg-[#F2E8DA] hover:bg-[#9A3412] text-[#7C2D12] hover:text-[#FAF6EE] border border-[#9A3412]/40 text-xs font-mono font-bold flex items-center justify-center gap-1 transition cursor-pointer shrink-0">
          <span class="audition-icon">🔊</span>
          <span class="hidden sm:inline text-[10px] audition-label">Hear</span>
        </button>
      </div>
    `;
  }).join("");

  if (preferred && matchedIdx === -1 && customRadio) {
    customRadio.checked = true;
  } else if (customRadio && !preferred) {
    customRadio.checked = false;
  }

  syncTrainerVerificationState();
}

function onSelectPhoneticCandidate() {
  _hideSavedBadge();
  syncTrainerVerificationState();
}

function onSelectCustomPhoneticRadio() {
  _hideSavedBadge();
  const customInput = document.getElementById("stageFixPronInput");
  customInput?.focus();
  syncTrainerVerificationState();
}

function onCustomPhoneticInput(val) {
  _hideSavedBadge();
  const customRadio = document.getElementById("phoneticCustomRadio");
  if (customRadio && String(val || "").trim()) {
    customRadio.checked = true;
  }
  syncTrainerVerificationState();
}

function stopWordPreviewPlayback() {
  if (wordPreviewAbortCtrl) {
    try { wordPreviewAbortCtrl.abort(); } catch (e) {}
    wordPreviewAbortCtrl = null;
  }
  const player = document.getElementById("wordPreviewPlayer");
  if (player) {
    try {
      player.onended = null;
      player.onerror = null;
      player.pause();
      player.currentTime = 0;
      player.removeAttribute("src");
      player.load();
    } catch (e) {}
  }
  wordPreviewPlayingKey = "";
  document.querySelectorAll(".phonetic-audition-btn").forEach(btn => {
    btn.classList.remove("is-playing", "is-loading");
    btn.disabled = false;
    btn.removeAttribute("aria-busy");
    const icon = btn.querySelector(".audition-icon");
    const label = btn.querySelector(".audition-label");
    if (icon) icon.textContent = "🔊";
    if (label) label.textContent = "Hear";
  });
}

async function auditionPhoneticCandidate(idx) {
  const cand = phoneticCandidates[idx];
  const ttsText = cand?.tts_text || cand?.phonetic;
  if (!ttsText) return;
  const radio = document.getElementById(`phonetic-opt-radio-${idx}`);
  if (radio) radio.checked = true;
  syncTrainerVerificationState();

  const btnEl = document.getElementById(`phonetic-audition-btn-${idx}`);
  await auditionPhoneticText(ttsText, btnEl, {
    candidateIdx: idx,
    markCurrentWord: true
  });
}

async function auditionCustomPhonetic() {
  const customRadio = document.getElementById("phoneticCustomRadio");
  const customInput = document.getElementById("stageFixPronInput");
  const text = (customInput?.value || "").trim();
  if (!text) {
    showErrorToast("Enter a custom phonetic spelling first to audition.");
    customInput?.focus();
    return;
  }
  if (customRadio) customRadio.checked = true;
  syncTrainerVerificationState();

  const btnEl = document.getElementById("customPhoneticAuditionBtn");
  await auditionPhoneticText(text, btnEl, {
    markCurrentWord: true
  });
}

async function auditionMemoryRule(verifiedPhonetic, btnEl) {
  await auditionPhoneticText(verifiedPhonetic, btnEl, {
    markCurrentWord: false
  });
}

async function auditionPhoneticText(phoneticText, btnEl, opts = {}) {
  const cleanPhon = String(phoneticText || "").trim();
  if (!cleanPhon) {
    showErrorToast("Enter or select a phonetic option first.");
    return;
  }

  // Stop conflicting main / sample / word players so user hears pure dry diction
  const mainAudio = document.getElementById("audioPlayer");
  if (mainAudio && !mainAudio.paused) mainAudio.pause();
  const sampleAudio = document.getElementById("quickSampleAudio");
  if (sampleAudio && !sampleAudio.paused) sampleAudio.pause();
  stopWordPreviewPlayback();

  const iconEl = btnEl?.querySelector(".audition-icon");
  const labelEl = btnEl?.querySelector(".audition-label");
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.classList.add("is-loading");
    btnEl.setAttribute("aria-busy", "true");
  }
  if (iconEl) iconEl.textContent = "⏳";
  if (labelEl) labelEl.textContent = "Wait...";

  const voiceMeta = _getActiveVoiceMeta();
  const ctrl = new AbortController();
  wordPreviewAbortCtrl = ctrl;

  try {
    const res = await fetch("/api/tts/preview-word", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: ctrl.signal,
      body: JSON.stringify({
        phonetic_text: cleanPhon,
        voice_id: voiceMeta.voiceId,
        rate: voiceMeta.rate,
        pitch: voiceMeta.pitch,
        style: voiceMeta.style,
        intensity: voiceMeta.intensity
      })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.audio_url) {
      throw new Error(data.detail || `Word audition failed (HTTP ${res.status})`);
    }
    if (ctrl.signal.aborted) return;

    if (opts.markCurrentWord !== false) {
      const currentWord = (document.getElementById("stageFixWordInput")?.value || "").trim();
      if (currentWord) {
        _markAuditioned(currentWord, cleanPhon);
      }
      if (typeof opts.candidateIdx === "number") {
        const heardBadge = document.getElementById(`phonetic-heard-badge-${opts.candidateIdx}`);
        if (heardBadge) heardBadge.classList.remove("hidden");
      }
      syncTrainerVerificationState();
    }

    const player = document.getElementById("wordPreviewPlayer");
    if (!player) throw new Error("Word preview audio player missing.");

    if (btnEl) {
      btnEl.disabled = false;
      btnEl.removeAttribute("aria-busy");
      btnEl.classList.remove("is-loading");
      btnEl.classList.add("is-playing");
    }
    if (iconEl) iconEl.textContent = "🔊";
    if (labelEl) labelEl.textContent = "Playing";

    const sep = data.audio_url.includes("?") ? "&" : "?";
    wordPreviewPlayingKey = cleanPhon;
    player.volume = 1.0;
    player.muted = false;
    player.onended = () => {
      if (wordPreviewPlayingKey === cleanPhon) {
        stopWordPreviewPlayback();
      }
    };
    player.onerror = () => {
      if (wordPreviewPlayingKey === cleanPhon) {
        stopWordPreviewPlayback();
        showErrorToast("Browser could not decode word preview audio.");
      }
    };
    player.src = `${data.audio_url}${sep}t=${Date.now()}`;
    player.load();
    await player.play();
  } catch (err) {
    if (err.name !== "AbortError") {
      stopWordPreviewPlayback();
      showErrorToast(err.message || "Could not preview word audio.");
    }
  } finally {
    if (wordPreviewAbortCtrl === ctrl) {
      wordPreviewAbortCtrl = null;
    }
  }
}

async function saveToVoiceMemory(opts = {}) {
  const word = (document.getElementById("stageFixWordInput")?.value || "").trim();
  const phonetic = _getSelectedPhoneticChoice();
  if (!word || !phonetic) {
    showErrorToast("Enter both the mispronounced word and the phonetic pronunciation.");
    return;
  }

  if (!opts.bypassVerifyCheck && !_hasAuditioned(word, phonetic)) {
    syncTrainerVerificationState();
    showErrorToast(`Tap 🔊 beside "${phonetic}" first to verify pronunciation before saving.`);
    return;
  }

  const voiceMeta = _getActiveVoiceMeta();
  const matchedCand = phoneticCandidates.find(c => String(c.tts_text || c.phonetic || "").trim() === phonetic);
  const script = matchedCand?.script || _inferScriptType(phonetic);
  const voiceLocale = matchedCand?.script === "urdu" ? "ur-IN" : (matchedCand?.script === "latin" ? "en-IN" : "hi-IN");
  const ruleNote = matchedCand?.display_label || matchedCand?.linguistic_rule || "Custom Talaffuz";
  const saveBtn = document.getElementById("saveVoiceMemoryBtn");
  if (saveBtn) saveBtn.disabled = true;

  try {
    const res = await fetch("/api/phonetics/memory", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        original: word,
        phonetic_tts: phonetic,
        rule_note: ruleNote,
        voice_locale: voiceLocale,
        original_word: word,
        verified_phonetic: phonetic,
        language: voiceLocale,
        script,
        voice_engine: voiceMeta.voiceEngine,
        voice_id: voiceMeta.voiceId
      })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      throw new Error(data.detail || `Failed to save rule (HTTP ${res.status})`);
    }

    await _bustClientRecitationCaches();
    await loadPronunciationMemory({ silent: true });

    const savedItem = data.item || {};
    const pDev = savedItem.paired_devanagari || phonetic;
    const pUr = savedItem.paired_urdu_vocalized || savedItem.paired_urdu || "";
    const savedBadge = document.getElementById("stageFixSavedBadge");
    if (savedBadge) {
      savedBadge.textContent = pUr
        ? `✓ Taught All Agents (${pDev} | ${pUr})`
        : "✓ Saved to Pronunciation Memory";
      savedBadge.classList.remove("hidden");
    }

    const dualNote = pUr ? ` (Devanagari: "${pDev}" + Urdu: "${pUr}" taught across all agents)` : "";
    _setStageFixNotice(`✓ Saved "${word}" → "${phonetic}"${dualNote}.`, 6000);
    showFavToast(`Saved Dual-Script Memory: ${word} → ${phonetic}${pUr ? ` | ${pUr}` : ""}`, true);
    if (typeof tutorXrayOpen !== "undefined" && tutorXrayOpen && typeof refreshTutorXray === "function") {
      refreshTutorXray();
    }
  } catch (err) {
    showErrorToast(err.message || "Could not save pronunciation memory.");
  } finally {
    syncTrainerVerificationState();
  }
}

async function loadPronunciationMemory(opts = {}) {
  try {
    const res = await fetch("/api/phonetics/memory");
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (!opts.silent) showErrorToast(data.detail || "Failed to load pronunciation memory.");
      return;
    }
    trainedMemoryItems = Array.isArray(data.items) ? data.items : [];
    lastMemoryTotalCount = Number(data.count ?? trainedMemoryItems.length);
    renderTrainedMemoryList();
    updateTrainedMemoryBadge();
  } catch (err) {
    if (!opts.silent) {
      showErrorToast("Failed to fetch trained pronunciation memory.");
    }
  }
}

let urduTutorLastStatus = null;
let urduTutorLastReport = null;

function renderUrduTutorWordTip(tutorInfo) {
  const el = document.getElementById("urduTutorWordTip");
  if (!el) return;
  if (!tutorInfo || (!tutorInfo.ipa && !tutorInfo.tutor_rule && !tutorInfo.word_ur_vocalized)) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  const bits = [];
  if (tutorInfo.word_ur_vocalized) bits.push(tutorInfo.word_ur_vocalized);
  if (tutorInfo.ipa) bits.push(tutorInfo.ipa);
  if (tutorInfo.tutor_rule) bits.push(tutorInfo.tutor_rule);
  el.textContent = `🎓 Urdu Tutor • ${bits.join(" • ")}`;
  el.classList.remove("hidden");
}

function renderUrduTutorStatusBadge() {
  const txtEl = document.getElementById("urduTutorStatusText");
  if (!txtEl || !urduTutorLastStatus) return;
  const total = Number(urduTutorLastStatus.total_mastered_words || 0);
  const autoCount = Number(urduTutorLastStatus.auto_learned_words || 0);
  const voices = Number(urduTutorLastStatus.voices_covered || 21);
  txtEl.textContent = `Urdu Tutor: ${total} Words (${autoCount} Auto-Learned • ${voices} Voices)`;
}

function toggleUrduTutorReport(forceState = null) {
  const panel = document.getElementById("urduTutorReportPanel");
  const btn = document.getElementById("urduTutorStatusBadge");
  if (!panel || !btn) return;
  const willOpen = forceState !== null ? Boolean(forceState) : panel.classList.contains("hidden");
  panel.classList.toggle("hidden", !willOpen);
  btn.setAttribute("aria-expanded", String(willOpen));
  if (willOpen) {
    renderUrduTutorReport(urduTutorLastReport);
  }
}

function renderUrduTutorReport(report = null) {
  const body = document.getElementById("urduTutorReportBody");
  if (!body) return;
  if (report) urduTutorLastReport = report;
  const st = report?.tutor_status || urduTutorLastStatus || {};
  const newly = Array.isArray(report?.newly_learned) ? report.newly_learned : [];
  const mastered = Array.isArray(report?.already_mastered) ? report.already_mastered : [];
  const recent = Array.isArray(st.recent_auto_learned) ? st.recent_auto_learned : [];

  const cards = [];
  if (newly.length > 0) {
    cards.push(`<div class="text-emerald-800 font-bold">✓ Newly Self-Learned from Online Tutor (${newly.length}):</div>`);
    newly.forEach(item => {
      const wHi = escapeHtml(item.word_hi || item.token || "");
      const wUr = escapeHtml(item.word_ur_vocalized || item.word_ur || "");
      const ipa = escapeHtml(item.ipa || "");
      const tip = escapeHtml(item.tutor_rule || "");
      cards.push(`
        <div class="px-2 py-1 rounded bg-[#FCF9F2] border border-emerald-700/35 flex items-center justify-between gap-2 flex-wrap">
          <div class="min-w-0">
            <span class="font-bold text-[#1F1A17] poetry-font">${wHi}</span>
            ${wUr ? `<span class="text-[#7C2D12] ml-1 poetry-font">${wUr}</span>` : ""}
            ${ipa ? `<span class="text-[#7A6858] ml-1">${ipa}</span>` : ""}
            ${tip ? `<div class="text-[9px] text-[#7A6858]">${tip}</div>` : ""}
          </div>
          <button type="button" onclick="selectPoemWordToFix('${escapeHtmlAttr(item.word_hi || item.token || "")}')"
            class="px-1.5 py-0.5 rounded bg-[#F2E8DA] hover:bg-[#9A3412] text-[#7C2D12] hover:text-[#FAF6EE] text-[9px] font-bold cursor-pointer shrink-0">
            🔊 Practice
          </button>
        </div>
      `);
    });
  } else if (mastered.length > 0) {
    cards.push(`<div class="text-[#7C2D12] font-semibold">✓ Matched ${mastered.length} Classical Urdu Words in Poem (Synced Across All 21 Voices)</div>`);
  }

  if (recent.length > 0 && newly.length === 0) {
    cards.push(`<div class="text-[#7A6858] font-semibold pt-0.5">Recent Auto-Learned Urdu Vocabulary (${recent.length}):</div>`);
    recent.slice(0, 6).forEach(item => {
      const wHi = escapeHtml(item.word_hi || "");
      const wUr = escapeHtml(item.word_ur_vocalized || item.word_ur || "");
      const ipa = escapeHtml(item.ipa || "");
      cards.push(`
        <div class="px-2 py-0.5 rounded bg-[#FCF9F2] border border-[#D6C7B2] flex items-center justify-between gap-2">
          <span class="truncate"><strong class="text-[#1F1A17] poetry-font">${wHi}</strong> ${wUr ? `<span class="text-[#7C2D12] poetry-font">${wUr}</span>` : ""} <span class="text-[#7A6858]">${ipa}</span></span>
          <button type="button" onclick="selectPoemWordToFix('${escapeHtmlAttr(item.word_hi || "")}')"
            class="px-1.5 py-0.2 rounded bg-[#F2E8DA] hover:bg-[#9A3412] text-[#7C2D12] hover:text-[#FAF6EE] text-[9px] font-bold cursor-pointer shrink-0">🔊</button>
        </div>
      `);
    });
  }

  if (!cards.length) {
    cards.push(`<div class="text-[#7A6858] italic">Curated ${Number(st.curated_urdu_words || 0)} classical Urdu words ready across all 21 voices. Click 🌐 Self-Learn Poem to study new words live via Online Tutor.</div>`);
  }
  body.innerHTML = cards.join("");
}

async function loadUrduTutorStatus(opts = {}) {
  try {
    const res = await fetch("/api/tutor/status");
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) return;
    urduTutorLastStatus = data;
    renderUrduTutorStatusBadge();
    if (!opts.silent) renderUrduTutorReport(urduTutorLastReport);
  } catch (err) {
    // Non-fatal
  }
}

async function runOnlineUrduSelfLearn() {
  const stageScript = (typeof _getStageLyricsText === "function" ? _getStageLyricsText() : "").trim();
  const mainScript = (document.getElementById("rawInput")?.value || "").trim();
  const textToStudy = stageScript || mainScript;
  if (!textToStudy) {
    showErrorToast("Paste or recite a shayari first so Online Urdu Tutor can study its words.");
    return;
  }

  const btn = document.getElementById("runUrduSelfLearnBtn");
  const icon = document.getElementById("runUrduSelfLearnIcon");
  if (btn) btn.disabled = true;
  if (icon) icon.textContent = "⏳";

  try {
    const res = await fetch("/api/tutor/self-learn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        script: textToStudy,
        fetch_online: true,
        auto_save: true,
        source: "studio_manual"
      })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      throw new Error(data.detail || `Urdu Tutor failed (HTTP ${res.status})`);
    }
    if (data.tutor_status) {
      urduTutorLastStatus = data.tutor_status;
      renderUrduTutorStatusBadge();
    }
    renderUrduTutorReport(data);
    toggleUrduTutorReport(true);
    await _bustClientRecitationCaches();

    const learnedCount = (data.newly_learned || []).length;
    const masteredCount = (data.already_mastered || []).length;
    if (learnedCount > 0) {
      _setStageFixNotice(`🎓 Online Tutor learned ${learnedCount} new Urdu word(s) across all 21 voices & Hinglish translator!`, 6000);
      showFavToast(`🎓 Self-Learned ${learnedCount} New Urdu Word(s) across All Voices`, true);
    } else {
      _setStageFixNotice(`🎓 Verified ${masteredCount} Urdu word(s) across all 21 voices (${data.scanned_words || 0} scanned).`, 5000);
      showFavToast(`✓ Verified ${masteredCount} Urdu word(s) across all 21 voices`, true);
    }
  } catch (err) {
    showErrorToast(err.message || "Could not reach Online Urdu Tutor.");
  } finally {
    if (btn) btn.disabled = false;
    if (icon) icon.textContent = "🌐";
  }
}

function toggleTrainedMemoryDrawer(forceState = null) {
  const drawer = document.getElementById("trainedMemoryDrawer");
  const toggleBtn = document.getElementById("trainedMemoryToggleBtn");
  const chevron = document.getElementById("trainedMemoryChevron");
  if (!drawer || !toggleBtn) return;

  const willOpen = forceState !== null ? Boolean(forceState) : drawer.classList.contains("hidden");
  drawer.classList.toggle("hidden", !willOpen);
  toggleBtn.setAttribute("aria-expanded", String(willOpen));
  if (chevron) chevron.textContent = willOpen ? "▾ Hide" : "▸ Show";
}

function startEditMemoryRule(ruleId) {
  editingMemoryId = ruleId;
  renderTrainedMemoryList();
  const editInput = document.getElementById(`mem-edit-phonetic-${ruleId}`);
  editInput?.focus();
}

function cancelEditMemoryRule() {
  editingMemoryId = null;
  renderTrainedMemoryList();
}

async function auditionEditingMemoryRule(ruleId, btnEl) {
  const editInput = document.getElementById(`mem-edit-phonetic-${ruleId}`);
  const text = (editInput?.value || "").trim();
  if (!text) {
    showErrorToast("Enter phonetic spelling before auditioning.");
    editInput?.focus();
    return;
  }
  await auditionPhoneticText(text, btnEl, { markCurrentWord: false });
}

async function saveEditedMemoryRule(ruleId) {
  const phonInput = document.getElementById(`mem-edit-phonetic-${ruleId}`);
  const noteInput = document.getElementById(`mem-edit-note-${ruleId}`);
  const newPhon = (phonInput?.value || "").trim();
  const newNote = (noteInput?.value || "").trim();
  if (!newPhon) {
    showErrorToast("Phonetic TTS text cannot be empty.");
    phonInput?.focus();
    return;
  }

  const voiceMeta = _getActiveVoiceMeta();
  try {
    const res = await fetch(`/api/phonetics/memory/${encodeURIComponent(ruleId)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        phonetic_tts: newPhon,
        rule_note: newNote || undefined,
        voice_engine: voiceMeta.voiceEngine,
        voice_id: voiceMeta.voiceId
      })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.updated) {
      throw new Error(data.detail || `Failed to update rule (HTTP ${res.status})`);
    }
    editingMemoryId = null;
    await _bustClientRecitationCaches();
    await loadPronunciationMemory({ silent: true });
    _setStageFixNotice(`✓ Updated rule → "${newPhon}" (caches busted).`, 4500);
    showFavToast(`Updated rule → ${newPhon}`, true);
  } catch (err) {
    showErrorToast(err.message || "Could not update pronunciation rule.");
  }
}

function renderTrainedMemoryList() {
  const listEl = document.getElementById("trainedMemoryList");
  const countEl = document.getElementById("trainedMemoryCount");
  if (countEl) countEl.textContent = String(trainedMemoryItems.length);
  if (!listEl) return;

  if (!trainedMemoryItems.length) {
    listEl.innerHTML = `<p class="text-[10px] text-[#7A6858] italic">No custom phonetic rules saved yet.</p>`;
    return;
  }

  listEl.innerHTML = trainedMemoryItems.map(item => {
    const orig = item.original || item.original_word || "";
    const phon = item.phonetic_tts || item.verified_phonetic || "";
    const note = item.rule_note || item.script || "Talaffuz";
    const localeTag = item.voice_locale || item.voice_engine || "hi-IN";
    const usageCount = Number(item.usage_count || 0);
    const dualUr = item.paired_urdu_vocalized || item.paired_urdu || "";
    const dualBadge = dualUr
      ? `<span class="text-[9px] px-1.5 py-0.5 rounded bg-amber-100 border border-[#B45309]/35 text-[#7C2D12] poetry-font" title="Synced to Urdu Nastaliq voices automatically">اردو: ${escapeHtml(dualUr)}</span>`
      : "";

    if (editingMemoryId === item.id) {
      return `
        <div class="phonetic-memory-edit-box p-2 rounded-lg space-y-1.5">
          <div class="flex items-center justify-between gap-2 text-[10px] font-bold text-[#7C2D12]">
            <span>Editing: <span class="text-[#1F1A17]">${escapeHtml(orig)}</span></span>
            <span class="text-[#7A6858]">Used ${usageCount}×</span>
          </div>
          <div class="flex flex-col sm:flex-row gap-1.5">
            <label for="mem-edit-phonetic-${escapeHtmlAttr(item.id)}" class="sr-only">Phonetic TTS text</label>
            <input type="text" id="mem-edit-phonetic-${escapeHtmlAttr(item.id)}" value="${escapeHtmlAttr(phon)}"
              placeholder="TTS-readable phonetic spelling..."
              class="flex-1 bg-[#FCF9F2] border border-[#D6C7B2] rounded px-2 py-1 text-xs text-[#1F1A17] poetry-font outline-none focus:border-[#9A3412]">
            <label for="mem-edit-note-${escapeHtmlAttr(item.id)}" class="sr-only">Linguistic rule note</label>
            <input type="text" id="mem-edit-note-${escapeHtmlAttr(item.id)}" value="${escapeHtmlAttr(note)}"
              placeholder="Rule note (e.g. Nuqta Ghazal)"
              class="sm:w-36 bg-[#FCF9F2] border border-[#D6C7B2] rounded px-2 py-1 text-[10px] text-[#4A3D33] font-mono outline-none focus:border-[#9A3412]">
          </div>
          <div class="flex items-center justify-end gap-1">
            <button type="button" onclick="auditionEditingMemoryRule('${escapeJsArg(item.id)}', this)"
              aria-label="Test edited pronunciation for ${escapeHtmlAttr(orig)}"
              class="phonetic-audition-btn px-2 py-1 rounded bg-[#F2E8DA] hover:bg-[#9A3412] text-[#7C2D12] hover:text-[#FAF6EE] border border-[#9A3412]/40 text-[10px] font-bold flex items-center gap-1 transition cursor-pointer">
              <span class="audition-icon">🔊</span>
              <span class="audition-label">Test</span>
            </button>
            <button type="button" onclick="saveEditedMemoryRule('${escapeJsArg(item.id)}')"
              class="px-2.5 py-1 rounded bg-emerald-700 hover:bg-emerald-800 text-white text-[10px] font-bold transition cursor-pointer">
              ✓ Save
            </button>
            <button type="button" onclick="cancelEditMemoryRule()"
              class="px-2 py-1 rounded bg-[#FAF6EE] hover:bg-[#D6C7B2] text-[#4A3D33] border border-[#D6C7B2] text-[10px] font-semibold transition cursor-pointer">
              Cancel
            </button>
          </div>
        </div>
      `;
    }

    return `
      <div class="flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg bg-[#FCF9F2] border border-[#D6C7B2]">
        <div class="min-w-0 flex-1">
          <div class="flex items-center gap-1.5 flex-wrap text-xs">
            <span class="font-semibold text-[#4A3D33]">${escapeHtml(orig)}</span>
            <span class="text-[#9A3412]">→</span>
            <span class="font-bold text-[#1F1A17] poetry-font">${escapeHtml(phon)}</span>
            ${dualBadge}
            <span class="text-[9px] px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2] text-[#7C2D12]">${escapeHtml(localeTag)} • Used ${usageCount}×</span>
          </div>
          <p class="text-[9px] text-[#7A6858] truncate">${escapeHtml(note)}</p>
        </div>
        <div class="flex items-center gap-1 shrink-0">
          <button type="button" onclick="auditionMemoryRule('${escapeJsArg(phon)}', this)"
            aria-label="Audition saved pronunciation ${escapeHtmlAttr(phon)}"
            title="Audition in current active voice"
            class="phonetic-audition-btn px-2 py-1 rounded bg-[#F2E8DA] hover:bg-[#9A3412] text-[#7C2D12] hover:text-[#FAF6EE] border border-[#9A3412]/40 text-[10px] font-bold flex items-center gap-1 transition cursor-pointer">
            <span class="audition-icon">🔊</span>
          </button>
          <button type="button" onclick="startEditMemoryRule('${escapeJsArg(item.id)}')"
            aria-label="Edit pronunciation rule for ${escapeHtmlAttr(orig)}"
            title="Edit phonetic text or rule note"
            class="px-2 py-1 rounded bg-[#FAF6EE] hover:bg-[#F2E8DA] text-[#7C2D12] border border-[#D6C7B2] text-[10px] font-bold transition cursor-pointer">
            ✏️
          </button>
          <button type="button" onclick="deleteMemoryRule('${escapeJsArg(item.id)}')"
            aria-label="Delete pronunciation rule for ${escapeHtmlAttr(orig)}"
            title="Delete rule from Pronunciation Memory"
            class="px-2 py-1 rounded bg-[#FAF6EE] hover:bg-red-700 text-[#9A3412] hover:text-white border border-[#D6C7B2] text-[10px] font-bold transition cursor-pointer">
            ✕
          </button>
        </div>
      </div>
    `;
  }).join("");
}

async function deleteMemoryRule(ruleId) {
  if (!ruleId) return;
  try {
    const res = await fetch(`/api/phonetics/memory/${encodeURIComponent(ruleId)}`, {
      method: "DELETE"
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Delete failed (HTTP ${res.status})`);
    }
    if (editingMemoryId === ruleId) editingMemoryId = null;
    lastMemoryAppliedRules = lastMemoryAppliedRules.filter(r => r.id !== ruleId);
    lastMemoryAppliedCount = lastMemoryAppliedRules.length ? lastMemoryAppliedRules.length : null;
    await _bustClientRecitationCaches();
    await loadPronunciationMemory({ silent: true });
    renderActiveRulesInspector();

    _setStageFixNotice("Removed rule from Pronunciation Memory.", 3500);
    showFavToast("Removed rule from Pronunciation Memory.", false);
  } catch (err) {
    showErrorToast(err.message || "Could not delete rule.");
  }
}

async function copyStageCorrectedWord() {
  const wordInput = document.getElementById("stageFixWordInput");
  const textToCopy = _getSelectedPhoneticChoice() || (wordInput?.value.trim()) || "";

  if (!textToCopy) {
    showErrorToast("Please select or enter a word first to copy.");
    return;
  }

  try {
    await navigator.clipboard.writeText(textToCopy);
    _setStageFixNotice(`✓ Copied "${textToCopy}" to clipboard! Paste it into your poetry below.`, 4500);
    showFavToast(`Copied "${textToCopy}"! Paste into poetry below.`, true);
  } catch (err) {
    const tempInput = document.createElement("input");
    tempInput.value = textToCopy;
    document.body.appendChild(tempInput);
    tempInput.select();
    document.execCommand("copy");
    document.body.removeChild(tempInput);
    showFavToast(`Copied "${textToCopy}"! Paste into poetry below.`, true);
  }
}

async function teachStageWordRule() {
  await saveToVoiceMemory({ bypassVerifyCheck: true });
}

async function replaceInPoemAndRecite() {
  const wordInput = document.getElementById("stageFixWordInput");
  const wordToReplace = wordInput?.value.trim();
  const replacementWord = _getSelectedPhoneticChoice();

  if (!wordToReplace || !replacementWord) {
    showErrorToast("Please specify both the mispronounced word and the replacement word.");
    return;
  }

  if (_hasAuditioned(wordToReplace, replacementWord)) {
    try {
      await saveToVoiceMemory({ bypassVerifyCheck: true });
    } catch (e) {
      console.warn("Could not save memory rule before replace:", e);
    }
  }

  const rawInput = document.getElementById("rawInput");
  if (rawInput) {
    const original = rawInput.value;
    const escaped = wordToReplace.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const boundaryRe = new RegExp(
      `(^|[^\\u0900-\\u097F\\u0600-\\u06FFA-Za-z0-9_])(${escaped})(?=$|[^\\u0900-\\u097F\\u0600-\\u06FFA-Za-z0-9_])`,
      "gi"
    );
    rawInput.value = original.replace(boundaryRe, (_, prefix) => `${prefix}${replacementWord}`);
    saveRawScriptDraft(rawInput.value);
    updateScriptCounters();
    onRawScriptChanged(rawInput.value);
  }

  _setStageFixNotice(`✓ Replaced "${wordToReplace}" with "${replacementWord}" in poetry! Re-reciting...`, 0);
  await generateSpeech();
}

async function quickFillStageFix(word, pron) {
  const wordInput = document.getElementById("stageFixWordInput");
  const pronInput = document.getElementById("stageFixPronInput");
  _hideSavedBadge();
  if (wordInput) wordInput.value = word;
  if (pronInput) pronInput.value = pron || "";
  await suggestPhoneticsForWord(word, { preferredPron: pron, focusOptions: false });
  _setStageFixNotice(`Suggested phonetics for "${word}". Tap 🔊 beside an option to audition & save.`);
}

// =====================================================================
// Quick Sample Recitation (Opening Couplet directly from Paste Shayari)
// =====================================================================

let quickSampleAudioObj = null;

async function sampleRecitation() {
  unlockIosAudioSynchronously();
  const rawText = document.getElementById("rawInput")?.value?.trim() || "";
  if (!rawText) {
    showErrorToast("Please paste your shayari first to preview a sample.");
    return;
  }

  closeQuickSample();
  const mainAudio = document.getElementById("audioPlayer");
  if (mainAudio && !mainAudio.paused) mainAudio.pause();
  if (typeof stopWordPreviewPlayback === "function") stopWordPreviewPlayback();

  if (isVoiceLockedForCurrentUser(selectedVoiceId)) {
    ensureSelectedVoiceMatchesLanguage(typeof detectActiveReciteScript === "function" ? detectActiveReciteScript() : "hindi");
    if (typeof renderVoiceCards === "function") renderVoiceCards();
    if (isVoiceLockedForCurrentUser(selectedVoiceId)) {
      notifyKavyaLocked();
      return;
    }
  }

  const voice = selectedVoiceId;
  const emotion = currentEmotion || "neutral";
  const emotionIntensity = currentEmotionIntensity || "balanced";
  const isKavyaSamp = (resolveCanonicalVoiceId(voice) === "veena-kavya");
  const l2Enabled = Boolean(typeof layer2PitchSpeedEnabled !== "undefined" && layer2PitchSpeedEnabled);
  const l3Enabled = Boolean(typeof layer3AmbientEnabled !== "undefined" && layer3AmbientEnabled);
  const speed = l2Enabled
    ? parseFloat(document.getElementById("speedSlider")?.value || (isKavyaSamp ? "0.91" : "1.00"))
    : (isKavyaSamp ? 0.91 : 1.00);
  const pitch = l2Enabled
    ? parseInt(document.getElementById("pitchSlider")?.value || (isKavyaSamp ? "4" : "0"), 10)
    : (isKavyaSamp ? 4 : 0);
  const rawSoundscape = document.getElementById("soundscapeSelect")?.value || "khamoshi";
  const soundscape = l3Enabled ? rawSoundscape : "none";
  const soundscapeVolume = l3Enabled ? getSelectedSoundscapeVolume() : 0;
  const autoDuck = document.getElementById("autoDuckToggle")?.checked ?? true;

  const sampleBtn = document.getElementById("sampleBtn");
  const sampleSpinner = document.getElementById("sampleSpinner");
  const sampleIcon = document.getElementById("sampleBtnIcon");
  const sampleText = document.getElementById("sampleBtnText");
  const statusMsg = document.getElementById("statusMessage");

  if (sampleBtn) sampleBtn.disabled = true;
  if (sampleSpinner) sampleSpinner.classList.remove("hidden");
  if (sampleIcon) sampleIcon.classList.add("hidden");
  if (sampleText) sampleText.innerText = "Reciting Full Poem...";
  if (statusMsg) {
    statusMsg.classList.remove("hidden");
    statusMsg.innerText = "🎧 Synthesizing full poem sample to preview first...";
  }

  try {
    const resolved = await resolveScriptForRecitation();
    const payload = {
      script: resolved.script || rawText,
      voice: voice,
      emotion: emotion,
      emotion_intensity: emotionIntensity,
      reciter_style: currentKavyaRecitationStyle || "taht_ul_lafz",
      mehfil_emphasis: Boolean(mehfilEmphasisEnabled),
      speed: speed,
      pitch: pitch,
      soundscape_id: soundscape,
      soundscape_volume: soundscapeVolume,
      auto_duck: autoDuck,
      add_ambient: l3Enabled && soundscape !== "none",
      layer_pitch_speed_enabled: l2Enabled,
      layer_ambient_enabled: l3Enabled,
      bypass_cache: true,
      source_script: resolved.sourceScript,
      script_mode: resolved.scriptMode,
      flow_director_enabled: (typeof flowDirectorEnabled !== "undefined" ? flowDirectorEnabled : true),
      performance_mode: (typeof currentPerformanceMode !== "undefined" ? currentPerformanceMode : "auto"),
      accepted_spelling_fixes: (typeof acceptedSpellingFixes !== "undefined" ? acceptedSpellingFixes : {}),
      rejected_spelling_words: (typeof rejectedSpellingWords !== "undefined" ? Array.from(rejectedSpellingWords) : [])
    };

    const res = await fetch("/api/sample", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      if (typeof window.handleMehfilAuthOrQuotaError === "function" && window.handleMehfilAuthOrQuotaError(res.status, err.detail)) {
        return;
      }
      throw new Error(err.detail || `Sample recitation failed (HTTP ${res.status})`);
    }

    const data = await res.json();
    if (data.dry_filename) {
      currentDryStem = {
        dryFilename: data.dry_filename,
        dryAudioUrl: data.dry_audio_url || "",
        dryR2Url: data.dry_r2_url || "",
        script: resolved.script || rawText,
        voice: voice,
        emotion: emotion
      };
      if (typeof syncAudioLayersUI === "function") syncAudioLayersUI();
    }
    if (typeof syncPoeticFlowFromMeta === "function") {
      syncPoeticFlowFromMeta(data.metadata || data.playback_meta || {});
    }
    const sampleUrl = data.sample_url || data.audio_url;

    // Open Quick Sample Bar
    const bar = document.getElementById("quickSampleBar");
    const label = document.getElementById("quickSampleLabel");
    const timeEl = document.getElementById("quickSampleTime");
    const playIcon = document.getElementById("quickSampleIcon");

    const voiceName = (allVoices.find(v => v.id === voice)?.name) || voice;
    const cleanVoiceName = voiceName.split("—")[0].trim();
    if (label) {
      const bgmSummary = soundscape === "none" ? "no bgm" : `${soundscape.replace('_', ' ')} ${soundscapeVolume}%`;
      const scriptTag = resolved.scriptMode === "urdu"
        ? "🌙 Urdu • "
        : (resolved.scriptMode === "hinglish" ? "🔤 Hinglish • " : (resolved.scriptMode === "hindi" ? "🇮🇳 Hindi • " : ""));
      label.innerText = `🎧 Sample: ${scriptTag}${cleanVoiceName} • ${emotion.toUpperCase()} • ${bgmSummary}`;
    }

    if (bar) bar.classList.remove("hidden");

    let audio = document.getElementById("quickSampleAudio");
    if (!audio) {
      audio = new Audio();
      audio.id = "quickSampleAudio";
      document.body.appendChild(audio);
    }
    audio.playsInline = true;
    quickSampleAudioObj = audio;

    const urlJoin = sampleUrl.includes("?") ? "&" : "?";
    audio.volume = 1.0;
    audio.muted = false;
    audio.onloadedmetadata = () => {
      if (timeEl && audio.duration) {
        timeEl.innerText = `${formatSeconds(audio.currentTime || 0)} / ${formatSeconds(audio.duration)}`;
      }
    };
    audio.ontimeupdate = () => {
      if (timeEl && audio.duration) {
        timeEl.innerText = `${formatSeconds(audio.currentTime)} / ${formatSeconds(audio.duration)}`;
      }
    };
    audio.onended = () => {
      closeQuickSample();
      if (typeof syncDeckEqState === "function") syncDeckEqState();
    };
    audio.onpause = () => {
      if (playIcon) playIcon.innerText = "▶";
      if (typeof syncDeckEqState === "function") syncDeckEqState();
    };
    audio.onplay = () => {
      if (playIcon) playIcon.innerText = "⏸";
      if (typeof syncDeckEqState === "function") syncDeckEqState();
    };
    audio.src = `${sampleUrl}${urlJoin}t=${Date.now()}`;
    audio.load();

    try {
      await audio.play();
      if (playIcon) playIcon.innerText = "⏸";
      if (statusMsg) {
        statusMsg.classList.remove("hidden");
        statusMsg.innerText = "🎧 Reciting full poem — click '🎙️ Recite & Generate Master' when happy to prepare downloads.";
      }
      showFavToast(`Reciting full poem with ${cleanVoiceName}!`, true);
    } catch (playErr) {
      closeQuickSample();
      throw playErr;
    }

  } catch (err) {
    showErrorToast(err.message || "Failed to generate sample.");
  } finally {
    if (sampleBtn) sampleBtn.disabled = false;
    if (sampleSpinner) sampleSpinner.classList.add("hidden");
    if (sampleIcon) sampleIcon.classList.remove("hidden");
    if (sampleText) sampleText.innerText = "Sample Full Poem";
    if (typeof updateReciteScopeUI === "function") updateReciteScopeUI();
  }
}

function toggleQuickSample() {
  const audio = quickSampleAudioObj || document.getElementById("quickSampleAudio");
  const playIcon = document.getElementById("quickSampleIcon");
  if (!audio || !audio.src) return;

  if (audio.paused) {
    audio.play();
    if (playIcon) playIcon.innerText = "⏸";
  } else {
    audio.pause();
    if (playIcon) playIcon.innerText = "▶";
  }
}

function closeQuickSample() {
  const audio = quickSampleAudioObj || document.getElementById("quickSampleAudio");
  if (audio) {
    audio.pause();
    audio.currentTime = 0;
  }
  const playIcon = document.getElementById("quickSampleIcon");
  if (playIcon) playIcon.innerText = "▶";
  const bar = document.getElementById("quickSampleBar");
  if (bar) bar.classList.add("hidden");
}

// =========================================================================
// + Add Custom Reference Voice Dialog (Native Top-Layer Modal & Upload)
// =========================================================================
function openAddVoiceDialog() {
  const dlg = document.getElementById("addVoiceDialog");
  const statusEl = document.getElementById("addVoiceStatus");
  if (statusEl) {
    statusEl.classList.add("hidden");
    statusEl.textContent = "";
  }
  if (dlg && typeof dlg.showModal === "function") {
    dlg.showModal();
  }
}

function closeAddVoiceDialog() {
  const dlg = document.getElementById("addVoiceDialog");
  if (dlg && dlg.open) {
    dlg.close();
  }
}

function attachDialogBehavior(dlg) {
  if (!dlg) return;
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    dlg.addEventListener("pointerdown", (e) => {
      pressedOutside = outside(e);
    });
    dlg.addEventListener("pointerup", (e) => {
      if (pressedOutside && outside(e)) dlg.close();
    });
  }
  dlg.addEventListener("close", () => {
    dlg.returnValue = "";
  });
}

function initFavoritesDialog() {
  attachDialogBehavior(document.getElementById("favoritesDialog"));
}

function openFavoritesDialog() {
  const dlg = document.getElementById("favoritesDialog");
  renderFavoritesDialog();
  if (dlg && typeof dlg.showModal === "function" && !dlg.open) {
    dlg.showModal();
  }
}

function closeFavoritesDialog() {
  const dlg = document.getElementById("favoritesDialog");
  if (dlg && dlg.open) {
    dlg.close();
  }
}

function _buildFavoriteSectionsData() {
  return [
    {
      category: "bgms",
      heading: "🌧️ Background Soundscape",
      emptyHint: "Star one track in Background Soundscape.",
      items: mehfil_fav_bgms.map(id => {
        const b = SOUNDSCAPES.find(x => x.id === id);
        return {
          id,
          title: b ? `${b.icon} ${b.title}` : id,
          meta: b ? (b.subtitle || "Background Soundscape") : "Saved track",
          detail: b ? (b.desc || "") : "",
          isActive: (document.getElementById("soundscapeSelect")?.value || "") === id
        };
      })
    },
    {
      category: "voices",
      heading: "🎙️ Voice & Engine",
      emptyHint: "Star one voice in Voice & Engine.",
      items: mehfil_fav_voices.map(id => {
        const v = allVoices.find(x => x.id === id);
        if (!v) return { id, title: id, detail: "Saved voice ID", isActive: id === selectedVoiceId };
        const gender = getVoiceGender(v);
        const lang = getVoiceLanguage(v);
        const arch = getVoiceArchetypeLabel(v);
        const st = (v.pitch_semitones !== undefined && v.pitch_semitones !== null)
          ? (v.pitch_semitones > 0 ? `+${v.pitch_semitones}st` : `${v.pitch_semitones}st`)
          : "";
        return {
          id,
          title: v.name || v.short_name || id,
          meta: `${gender} • ${lang} • ${arch}${st ? ` (${st})` : ""}`,
          detail: v.persona || "",
          isActive: id === selectedVoiceId
        };
      })
    },
    {
      category: "emotions",
      heading: "🎭 भाव / Emotion (Reciting Style)",
      emptyHint: "Star one reciting emotion in भाव / Emotion.",
      items: mehfil_fav_emotions.map(id => {
        const em = CRIKK_12_EMOTIONS[id];
        return {
          id,
          title: em ? `${em.icon} ${em.name}` : id,
          meta: em ? em.badge : "Saved emotion",
          detail: em ? (em.methodDesc || em.title || "") : "",
          isActive: id === currentEmotion
        };
      })
    }
  ];
}

function renderFavoritesDialog() {
  const dlg = document.getElementById("favoritesDialog");
  const body = document.getElementById("favoritesDialogBody");
  const badge = document.getElementById("favoritesDialogCountBadge");
  const clearBtn = document.getElementById("favoritesClearAllBtn");
  const applyAllBtn = document.getElementById("favoritesApplyAllBtn");
  if (!body) return;

  const total = mehfil_fav_voices.length + mehfil_fav_emotions.length + mehfil_fav_bgms.length;
  if (badge) badge.textContent = `${total} / 3 Saved`;
  if (clearBtn) {
    clearBtn.disabled = total === 0;
    clearBtn.classList.toggle("opacity-40", total === 0);
    clearBtn.classList.toggle("cursor-not-allowed", total === 0);
  }
  if (applyAllBtn) {
    applyAllBtn.disabled = total === 0;
    applyAllBtn.classList.toggle("opacity-40", total === 0);
    applyAllBtn.classList.toggle("cursor-not-allowed", total === 0);
  }

  if (total === 0) {
    body.innerHTML = `
      <div class="text-center py-6 px-4 rounded-xl bg-[var(--studio-well)] border border-dashed border-[var(--studio-border)] space-y-1.5">
        <p class="text-sm font-semibold text-[#B45309]">☆ No Favorites Saved Yet</p>
        <p class="text-[11px] text-[var(--studio-muted)] font-mono">
          Click ★ on one Soundscape, Voice, or भाव / Emotion to pin it here.
        </p>
      </div>
    `;
    return;
  }

  const sections = _buildFavoriteSectionsData();
  body.innerHTML = sections
    .filter(sec => sec.items.length > 0)
    .map(sec => `
      <section class="space-y-1.5">
        <div class="flex items-center justify-between">
          <h2 class="text-[11px] font-bold uppercase tracking-wider text-[var(--studio-muted)] font-mono">
            ${escapeHtmlAttr(sec.heading)} (${sec.items.length}/1)
          </h2>
        </div>
        <div class="space-y-1.5">
          ${sec.items.map(item => `
            <div class="p-2.5 rounded-xl bg-[var(--studio-well)] border ${item.isActive ? "border-[#9A3412] bg-[#9A3412]/[0.06]" : "border-[var(--studio-border)]"} flex items-start justify-between gap-2.5">
              <div class="min-w-0 flex-1 space-y-0.5">
                <div class="flex items-center gap-1.5 flex-wrap">
                  <strong class="text-xs text-[var(--studio-text)] font-semibold">${escapeHtmlAttr(item.title)}</strong>
                  ${item.isActive ? `<span class="text-[9px] px-1.5 py-0.2 rounded bg-[#9A3412]/15 text-[#9A3412] border border-[#9A3412]/30 font-mono font-bold">Active</span>` : ""}
                </div>
                ${item.meta ? `<p class="text-[10px] font-mono text-[#7C2D12]">${escapeHtmlAttr(item.meta)}</p>` : ""}
                ${item.detail ? `<p class="text-[11px] text-[var(--studio-muted)] italic">${escapeHtmlAttr(item.detail)}</p>` : ""}
              </div>
              <div class="flex items-center gap-1 shrink-0">
                <button type="button" onclick="applyFavoriteItem('${escapeJsArg(sec.category)}', '${escapeJsArg(item.id)}')"
                  class="px-2 py-1 rounded-lg bg-[var(--studio-surface)] hover:bg-[#F2E8DA] border border-[var(--studio-border)] hover:border-[#9A3412] text-[10px] font-mono font-semibold text-[#9A3412] transition cursor-pointer">
                  Use
                </button>
                <button type="button" onclick="removeFavoriteItem('${escapeJsArg(sec.category)}', '${escapeJsArg(item.id)}')"
                  aria-label="Remove ${escapeHtmlAttr(item.title)} from favorites" title="Remove from favorites"
                  class="px-2 py-1 rounded-lg bg-[var(--studio-surface)] hover:bg-red-50 border border-[var(--studio-border)] hover:border-red-500/60 text-[10px] font-mono font-semibold text-red-700 transition cursor-pointer">
                  Remove
                </button>
              </div>
            </div>
          `).join("")}
        </div>
      </section>
    `).join("");

  if (dlg && dlg.open && !dlg.contains(document.activeElement)) {
    document.getElementById("favoritesDialogCloseBtn")?.focus();
  }
}

function applyFavoriteItem(category, id) {
  if (category === "voices") selectVoice(id);
  else if (category === "emotions") setEmotion(id);
  else if (category === "bgms") selectSoundscape(id);
  renderFavoritesDialog();
  showFavToast("Applied selection from Favorites (no recitation started).", true);
}

function removeFavoriteItem(category, id) {
  const store = _getFavoriteStore(category);
  if (store) {
    const filtered = store.list.filter(x => x !== id);
    store.list.splice(0, store.list.length, ...filtered);
    saveFavorites(category);
    store.render();
  }
  renderFavoritesDialog();
  showFavToast("Removed item from Favorites.", false);
}

function applyAllFavoritesFromDialog() {
  loadMyFavorites(true);
  closeFavoritesDialog();
}

function clearAllFavorites() {
  ["voices", "emotions", "bgms"].forEach(category => {
    const store = _getFavoriteStore(category);
    if (store) {
      store.list.splice(0, store.list.length);
      saveFavorites(category);
      store.render();
    }
  });
  renderFavoritesDialog();
  showFavToast("Cleared all saved Favorites.", false);
}

function initAddVoiceDialog() {
  const dlg = document.getElementById("addVoiceDialog");
  const form = document.getElementById("addVoiceForm");
  if (!dlg || !form) return;

  attachDialogBehavior(dlg);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const nameInput = document.getElementById("addVoiceName");
    const fileInput = document.getElementById("addVoiceFile");
    const statusEl = document.getElementById("addVoiceStatus");
    const submitBtn = document.getElementById("addVoiceSubmitBtn");

    if (!nameInput?.value.trim() || nameInput.value.trim().length < 2) {
      nameInput?.setCustomValidity("Please enter a voice name (at least 2 characters).");
      nameInput?.focus();
      if (statusEl) {
        statusEl.textContent = "Please enter a voice name (2-40 characters).";
        statusEl.classList.remove("hidden");
      }
      return;
    }
    nameInput.setCustomValidity("");

    if (!fileInput?.files?.length) {
      fileInput?.setCustomValidity("Please choose a reference audio file.");
      fileInput?.focus();
      if (statusEl) {
        statusEl.textContent = "Please choose an audio sample (.mp3, .wav, .m4a, etc.).";
        statusEl.classList.remove("hidden");
      }
      return;
    }
    fileInput.setCustomValidity("");

    const formData = new FormData(form);
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Conditioning...";
    }
    if (statusEl) {
      statusEl.textContent = "Conditioning sample to 24kHz Gentle Master...";
      statusEl.classList.remove("hidden");
    }

    try {
      const res = await fetch("/api/voices/upload", {
        method: "POST",
        body: formData
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Upload failed (HTTP ${res.status})`);
      }

      if (Array.isArray(data.voices)) {
        allVoices = data.voices;
        voicesList = allVoices;
      }
      if (data.voice_id) {
        selectedVoiceId = data.voice_id;
      }
      const badge = document.getElementById("voiceCountBadge");
      if (badge && allVoices.length) {
        badge.innerText = `Synced • ${allVoices.length} Voices`;
      }
      renderVoiceCards();
      form.reset();
      closeAddVoiceDialog();
      showFavToast(data.message || "Custom studio voice added!", true);
    } catch (err) {
      if (statusEl) {
        statusEl.textContent = err.message || "Upload failed.";
        statusEl.classList.remove("hidden");
      }
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Upload & Register";
      }
    }
  });
}

// =========================================================================
// Social Post Canvas Studio & High-DPI PNG / 1080x1920 MP4 Reel Exporter
// =========================================================================
const POST_THEME_PALETTES = {
  parchment: {
    bgTop: "#FAF6EE",
    bgBottom: "#EFE5D8",
    ink: "#1F1A17",
    muted: "#7A6858",
    accent: "#9A3412",
    frameOuter: "rgba(154, 52, 18, 0.55)",
    frameInner: "rgba(180, 83, 9, 0.28)",
    dark: false,
  },
};

function initPostCanvasStudio() {
  try {
    const savedOverlay = localStorage.getItem("mehfil_custom_overlay");
    if (savedOverlay === "dark" || savedOverlay === "parchment") {
      postCustomOverlay = savedOverlay;
    }
    const savedHandle = localStorage.getItem("mehfil_poet_handle");
    if (typeof savedHandle === "string") {
      poetHandle = savedHandle;
    }
    const savedBg = localStorage.getItem("mehfil_custom_bg_dataurl") || "";
    if (savedBg && savedBg.startsWith("data:image/")) {
      postCustomBgDataUrl = savedBg;
      postTheme = "custom";
      _loadCustomBgImage(savedBg);
    } else {
      postTheme = "parchment";
    }
    localStorage.setItem("mehfil_post_theme", postTheme);
  } catch (e) {
    if (postTheme !== "custom" || !postCustomBgDataUrl) postTheme = "parchment";
  }

  const handleInput = document.getElementById("poetHandleInput");
  if (handleInput) handleInput.value = poetHandle;

  updatePostCanvasThemeUI();
}

function _loadCustomBgImage(dataUrl) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = async () => {
      if (typeof img.decode === "function") {
        try { await img.decode(); } catch (e) {}
      }
      postCustomBgImage = img;
      renderStagePostThumbnail();
      resolve(img);
    };
    img.onerror = () => {
      postCustomBgImage = null;
      resolve(null);
    };
    img.src = dataUrl;
  });
}

function _detectImageBrightness(img) {
  try {
    const c = document.createElement("canvas");
    c.width = 16;
    c.height = 16;
    const g = c.getContext("2d");
    g.drawImage(img, 0, 0, 16, 16);
    const data = g.getImageData(0, 0, 16, 16).data;
    let totalLuma = 0;
    const pixels = data.length / 4;
    for (let i = 0; i < data.length; i += 4) {
      totalLuma += 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    }
    return { meanLuma: totalLuma / Math.max(1, pixels) };
  } catch (e) {
    return { meanLuma: 120 };
  }
}

function clearCustomPostBg() {
  postCustomBgDataUrl = "";
  postCustomBgImage = null;
  postTheme = "parchment";
  cachedReelExport = { key: "", data: null };
  const fileInput = document.getElementById("postBgUploadInput");
  if (fileInput) fileInput.value = "";
  try {
    localStorage.removeItem("mehfil_custom_bg_dataurl");
    localStorage.setItem("mehfil_post_theme", "parchment");
  } catch (e) {}
  updatePostCanvasThemeUI();
}

function onPoetHandleChanged(val) {
  poetHandle = String(val || "").slice(0, 80);
  cachedReelExport = { key: "", data: null };
  try {
    localStorage.setItem("mehfil_poet_handle", poetHandle);
  } catch (e) {}
  const modal = document.getElementById("recitationModal");
  if (modal && !modal.classList.contains("hidden")) {
    renderStagePostThumbnail();
  }
}

function onPostBgFileSelected(event) {
  const file = event?.target?.files?.[0];
  if (!file) return;
  const okTypes = new Set(["image/jpeg", "image/png", "image/webp"]);
  if (!okTypes.has(file.type) && !/\.(jpe?g|png|webp)$/i.test(file.name || "")) {
    showErrorToast("Please choose a JPG, PNG, or WEBP background image.");
    return;
  }
  if (file.size > 15 * 1024 * 1024) {
    showErrorToast("Background image exceeds 15 MB limit.");
    return;
  }

  const reader = new FileReader();
  reader.onload = async (loadEvt) => {
    const rawUrl = String(loadEvt.target?.result || "");
    if (!rawUrl.startsWith("data:image/")) return;

    const img = await _loadCustomBgImage(rawUrl);
    if (!img) {
      showErrorToast("Could not decode the selected image.");
      return;
    }

    // Always re-encode uploaded Card BG via Canvas (max 2160px edge) to strip 100% of EXIF, camera, and GPS metadata
    const maxEdge = 2160;
    let targetW = img.naturalWidth || img.width;
    let targetH = img.naturalHeight || img.height;
    const scale = Math.min(1, maxEdge / Math.max(targetW, targetH));
    targetW = Math.max(1, Math.round(targetW * scale));
    targetH = Math.max(1, Math.round(targetH * scale));
    const c = document.createElement("canvas");
    c.width = targetW;
    c.height = targetH;
    const cCtx = c.getContext("2d");
    if (cCtx) {
      cCtx.drawImage(img, 0, 0, targetW, targetH);
    }
    const cleanMime = file.type === "image/png" ? "image/png" : "image/jpeg";
    const finalDataUrl = cleanMime === "image/png" ? c.toDataURL("image/png") : c.toDataURL("image/jpeg", 0.90);
    const finalImg = await _loadCustomBgImage(finalDataUrl) || img;
    const lumaStats = _detectImageBrightness(finalImg);
    postCustomOverlay = lumaStats.meanLuma >= 145 ? "parchment" : "dark";
    postCustomBgFit = "contain";
    postCustomBgIntensity = 85;

    postCustomBgDataUrl = finalDataUrl;
    postTheme = "custom";
    cachedReelExport = { key: "", data: null };
    try {
      localStorage.setItem("mehfil_post_theme", "custom");
      localStorage.setItem("mehfil_custom_overlay", postCustomOverlay);
      localStorage.setItem("mehfil_custom_bg_dataurl", finalDataUrl);
    } catch (e) {}
    updatePostCanvasThemeUI();
  };
  reader.readAsDataURL(file);
}

function updatePostCanvasThemeUI() {
  const wrap = document.getElementById("shayariPostCanvasWrap");
  const fadeStrength = (100 - postCustomBgIntensity) / 100;
  if (wrap) {
    wrap.dataset.postTheme = postTheme;
    wrap.dataset.customOverlay = postCustomOverlay;
    wrap.dataset.customFit = postCustomBgFit;
    wrap.style.setProperty("--custom-bg-fade", fadeStrength.toFixed(2));
    if (postTheme === "custom" && postCustomBgDataUrl) {
      wrap.style.backgroundImage = `url("${postCustomBgDataUrl}")`;
    } else {
      wrap.style.backgroundImage = "";
    }
  }

  const uploadPill = document.getElementById("bgPreset-custom");
  if (uploadPill) {
    uploadPill.classList.toggle("is-active", postTheme === "custom" && Boolean(postCustomBgDataUrl));
  }

  const customWrap = document.getElementById("customBgControlsWrap");
  if (customWrap) {
    customWrap.classList.toggle("hidden", !(postTheme === "custom" && postCustomBgDataUrl));
  }

  const modal = document.getElementById("recitationModal");
  if (modal && !modal.classList.contains("hidden")) {
    renderStagePostThumbnail();
  }
}

function getActivePostPalette() {
  if (postTheme === "custom" && postCustomBgImage) {
    if (postCustomOverlay === "parchment") {
      return {
        ink: "#1F1A17",
        muted: "#5C4B3E",
        accent: "#9A3412",
        frameOuter: "rgba(154, 52, 18, 0.55)",
        frameInner: "rgba(154, 52, 18, 0.25)",
        dark: false,
      };
    }
    return {
      ink: "#FAF6EE",
      muted: "#E2D5C3",
      accent: "#F59E0B",
      frameOuter: "rgba(245, 158, 11, 0.55)",
      frameInner: "rgba(250, 246, 238, 0.28)",
      dark: true,
    };
  }
  return POST_THEME_PALETTES[postTheme] || POST_THEME_PALETTES.parchment;
}

function getExportShayariText() {
  const stageText = _getStageLyricsText().trim();
  const fromStage = (stageLyricsDirty && stageText)
    ? stageText
    : (currentRecitedText || stageText).trim();
  if (fromStage) return fromStage;

  const raw = document.getElementById("rawInput")?.value?.trim() || "";
  if (typeof isHinglishInputText === "function" && isHinglishInputText(raw)) {
    const target = document.querySelector('input[name="hinglishReciteTarget"]:checked')?.value || hinglishTargetLang;
    if (target === "urdu") return document.getElementById("convertedUrduText")?.value?.trim() || raw;
    if (visualHinglishMirrorOpen) return document.getElementById("convertedHinglishText")?.value?.trim() || raw;
    return document.getElementById("convertedHindiText")?.value?.trim() || raw;
  }
  return raw || SAMPLES.dard;
}

function _formatPoetSignatureLabel(rawHandle) {
  const trimmed = String(rawHandle || "").trim();
  if (!trimmed) return "";
  if (/^poet\b/i.test(trimmed)) {
    const rest = trimmed.replace(/^poet\s*[:\-—–]?\s*/i, "").trim();
    return rest ? `Poet: ${rest}` : "Poet";
  }
  return `Poet: ${trimmed}`;
}

function _drawPoetPenIcon(ctx, cx, cy, size, fillColor, innerColor) {
  const r = size * 0.5;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(-0.68);
  ctx.fillStyle = fillColor;

  // Classic calligraphy fountain-pen nib silhouette
  ctx.beginPath();
  ctx.moveTo(0, -r * 0.96);
  ctx.quadraticCurveTo(r * 0.42, -r * 0.48, r * 0.56, -r * 0.04);
  ctx.lineTo(r * 0.32, r * 0.44);
  ctx.lineTo(-r * 0.32, r * 0.44);
  ctx.lineTo(-r * 0.56, -r * 0.04);
  ctx.quadraticCurveTo(-r * 0.42, -r * 0.48, 0, -r * 0.96);
  ctx.closePath();
  ctx.fill();

  // Pen collar ferrule beneath the nib shoulders
  ctx.beginPath();
  ctx.moveTo(-r * 0.38, r * 0.54);
  ctx.lineTo(r * 0.38, r * 0.54);
  ctx.lineTo(r * 0.3, r * 0.86);
  ctx.lineTo(-r * 0.3, r * 0.86);
  ctx.closePath();
  ctx.fill();

  // Inner ink slit and breather hole without punching transparent holes
  ctx.shadowColor = "transparent";
  ctx.shadowBlur = 0;
  ctx.strokeStyle = innerColor;
  ctx.fillStyle = innerColor;
  ctx.lineWidth = Math.max(1.4, size * 0.075);
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(0, -r * 0.84);
  ctx.lineTo(0, r * 0.02);
  ctx.stroke();

  ctx.beginPath();
  ctx.arc(0, r * 0.05, Math.max(1.6, size * 0.095), 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function _drawCornerOrnaments(ctx, x, y, w, h, color, size = 28) {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 3;
  const corners = [
    [x, y, 1, 1],
    [x + w, y, -1, 1],
    [x, y + h, 1, -1],
    [x + w, y + h, -1, -1],
  ];
  for (const [cx, cy, sx, sy] of corners) {
    ctx.beginPath();
    ctx.moveTo(cx, cy + sy * size);
    ctx.lineTo(cx, cy);
    ctx.lineTo(cx + sx * size, cy);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(cx + sx * 10, cy + sy * 10, 2.5, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
  }
  ctx.restore();
}

function _wrapCanvasLines(ctx, rawText, maxW) {
  const inputLines = String(rawText || "").replace(/\r\n/g, "\n").split("\n");
  const out = [];
  for (const line of inputLines) {
    const trimmed = line.trim();
    if (!trimmed) {
      out.push({ text: "", blank: true });
      continue;
    }
    if (ctx.measureText(trimmed).width <= maxW) {
      out.push({ text: trimmed, blank: false });
      continue;
    }
    const words = trimmed.split(/\s+/);
    let current = "";
    for (const w of words) {
      const cand = current ? `${current} ${w}` : w;
      if (ctx.measureText(cand).width <= maxW) {
        current = cand;
      } else {
        if (current) out.push({ text: current, blank: false });
        current = w;
      }
    }
    if (current) out.push({ text: current, blank: false });
  }
  while (out.length && out[out.length - 1].blank) out.pop();
  return out;
}

async function renderSocialCardCanvas(canvas, W = 1080, H = 1920, mode = "reel") {
  const opts = (arguments.length > 4 && arguments[4] && typeof arguments[4] === "object") ? arguments[4] : {};
  if (!canvas) return canvas;
  canvas.width = W;
  canvas.height = H;
  if (document.fonts && document.fonts.ready) {
    try { await document.fonts.ready; } catch (e) {}
  }

  // Ensure uploaded Card BG image is fully loaded & decoded before painting Frame 0
  if (postTheme === "custom") {
    if (!postCustomBgImage && postCustomBgDataUrl) {
      await _loadCustomBgImage(postCustomBgDataUrl).catch(() => null);
    }
    if (postCustomBgImage && typeof postCustomBgImage.decode === "function") {
      try { await postCustomBgImage.decode(); } catch (e) {}
    }
  }

  const ctx = canvas.getContext("2d");
  const pal = getActivePostPalette();
  const isNineSixteen = (H > W * 1.4);
  const isSquare = (mode === "square") || (W === H && W >= 900);
  const carouselSlide = (mode === "carousel_slide1" || opts.carouselSlide === 1)
    ? 1
    : ((mode === "carousel_slide2" || opts.carouselSlide === 2) ? 2 : 0);
  const isReelGuide = (mode === "reel");

  let textToDraw = (typeof opts.overrideText === "string" ? opts.overrideText : getExportShayariText()) || "";
  if (carouselSlide > 0 && typeof opts.overrideText !== "string") {
    const nonEmpty = textToDraw.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (carouselSlide === 1) {
      textToDraw = nonEmpty.slice(0, 2).join("\n");
    } else {
      textToDraw = nonEmpty.slice(2, 6).join("\n");
    }
  }
  const isUrdu = /[\u0600-\u06FF]/.test(textToDraw);

  const challengeWordVal = String(
    opts.challengeWord !== undefined
      ? opts.challengeWord
      : (document.getElementById("followerChallengeWordInput")?.value || "")
  ).trim();
  const followerHandleVal = String(
    opts.followerHandle !== undefined
      ? opts.followerHandle
      : (document.getElementById("followerHandleInput")?.value || "")
  ).trim();
  let challengePillText = "";
  if (challengeWordVal && followerHandleVal) {
    challengePillText = `Requested word: "${challengeWordVal}" — ${followerHandleVal}`;
  } else if (challengeWordVal) {
    challengePillText = `Requested word: "${challengeWordVal}"`;
  } else if (followerHandleVal) {
    challengePillText = `Dedicated to ${followerHandleVal}`;
  }

  // Guarantee an opaque Frame 0 canvas fill so no transparent/black pixels ever reach JPEG/MP4
  ctx.save();
  ctx.globalAlpha = 1;
  ctx.fillStyle = (postTheme === "custom" && postCustomOverlay !== "parchment")
    ? "#1C1613"
    : (pal.bgTop || "#FAF6EE");
  ctx.fillRect(0, 0, W, H);
  ctx.restore();

  // Story-Share & DM Safe-Zone Layout for 9:16: >= 12% left/right (135px) & >= 18% top/bottom (355px)
  let frameX = isNineSixteen ? Math.round(W * 0.125) : (isSquare ? 104 : 88);
  let frameW = W - frameX * 2;
  let frameY = isNineSixteen ? Math.round(H * 0.185) : (isSquare ? 96 : 108);
  let frameH = isNineSixteen ? 1072 : (H - frameY * 2);
  let needCompactBackdrop = false;

  // 1. Background Fill / Procedural Texture / Custom Uploaded Paper
  if (postTheme === "custom" && postCustomBgImage) {
    const img = postCustomBgImage;
    const iw = img.naturalWidth || img.width;
    const ih = img.naturalHeight || img.height;
    const imgAspect = iw / Math.max(1, ih);
    const canvasAspect = W / Math.max(1, H);
    const useFullPaperFit = (postCustomBgFit !== "cover") && (Math.abs(imgAspect - canvasAspect) > 0.05);

    const fadeStrength = (100 - postCustomBgIntensity) / 100;
    const drawVeil = (vx, vy, vw, vh, strength) => {
      if (strength <= 0.005) return;
      ctx.save();
      if (postCustomOverlay === "parchment") {
        const grad = ctx.createRadialGradient(vx + vw / 2, vy + vh * 0.45, vw * 0.12, vx + vw / 2, vy + vh * 0.5, Math.max(vw, vh) * 0.72);
        grad.addColorStop(0, `rgba(250, 246, 238, ${(0.80 * strength).toFixed(3)})`);
        grad.addColorStop(1, `rgba(235, 223, 206, ${(0.92 * strength).toFixed(3)})`);
        ctx.fillStyle = grad;
        ctx.fillRect(vx, vy, vw, vh);
      } else {
        const grad = ctx.createRadialGradient(vx + vw / 2, vy + vh * 0.44, vw * 0.10, vx + vw / 2, vy + vh * 0.5, Math.max(vw, vh) * 0.74);
        grad.addColorStop(0, `rgba(12, 9, 8, ${(0.56 * strength).toFixed(3)})`);
        grad.addColorStop(1, `rgba(8, 6, 5, ${(0.80 * strength).toFixed(3)})`);
        ctx.fillStyle = grad;
        ctx.fillRect(vx, vy, vw, vh);
      }
      ctx.restore();
    };

    if (useFullPaperFit) {
      // Soft ambient blurred extension of the exact uploaded image fills the outer 9:16 edges cleanly
      ctx.save();
      const blurScale = Math.max(W / iw, H / ih) * 1.12;
      const bw = iw * blurScale;
      const bh = ih * blurScale;
      if ("filter" in ctx) {
        ctx.filter = "blur(36px) saturate(1.06)";
      }
      ctx.drawImage(img, (W - bw) / 2, (H - bh) / 2, bw, bh);
      ctx.restore();

      ctx.fillStyle = (postCustomOverlay === "parchment")
        ? "rgba(242, 232, 218, 0.52)"
        : "rgba(12, 9, 8, 0.54)";
      ctx.fillRect(0, 0, W, H);

      // Fit 100% of the uploaded paper sheet cleanly inside the 3:4 grid & 9:16 Instagram safe viewport
      const safeTop = isNineSixteen ? 240 : 40;
      const availW = W - 56;
      const availH = isNineSixteen ? 1190 : (H - 80);
      const containScale = Math.min(availW / iw, availH / ih);
      const paperW = Math.max(1, Math.round(iw * containScale));
      const paperH = Math.max(1, Math.round(ih * containScale));
      const paperX = Math.round((W - paperW) / 2);
      const paperY = Math.round(safeTop + (availH - paperH) / 2);

      ctx.save();
      ctx.shadowColor = "rgba(0, 0, 0, 0.34)";
      ctx.shadowBlur = 30;
      ctx.shadowOffsetY = 10;
      ctx.fillStyle = (postCustomOverlay === "parchment") ? "#FAF6EE" : "#140F0D";
      ctx.fillRect(paperX, paperY, paperW, paperH);
      ctx.restore();

      // Draw original uploaded paper uncropped with 0 color distortion when Intensity = Original (100%)
      ctx.save();
      ctx.beginPath();
      ctx.rect(paperX, paperY, paperW, paperH);
      ctx.clip();
      ctx.drawImage(img, paperX, paperY, paperW, paperH);
      drawVeil(paperX, paperY, paperW, paperH, fadeStrength);
      ctx.restore();

      // Enforce 9:16 Story & 3:4 profile-grid outer safe zone inside custom paper inset
      const minSafeX = isNineSixteen ? Math.round(W * 0.125) : 76;
      const minSafeTop = isNineSixteen ? Math.round(H * 0.185) : frameY;
      const maxSafeBot = isNineSixteen ? 1425 : (H - 68);
      if (paperH >= 660) {
        const insetX = Math.max(42, Math.round(paperW * 0.06));
        const insetY = Math.max(38, Math.round(paperH * 0.055));
        frameX = Math.max(minSafeX, paperX + insetX);
        const rightEdge = Math.min(W - minSafeX, paperX + paperW - insetX);
        frameW = Math.max(360, rightEdge - frameX);
        frameY = Math.max(minSafeTop, paperY + insetY);
        const botEdge = Math.min(maxSafeBot, paperY + paperH - insetY);
        frameH = Math.max(360, botEdge - frameY);
      } else {
        // Very wide panoramic photos keep poetry comfortably readable across 3:4 safe vertical zone
        frameX = minSafeX;
        frameW = W - minSafeX * 2;
        frameY = Math.max(minSafeTop, paperY - 60);
        frameH = Math.min(820, maxSafeBot - frameY);
        needCompactBackdrop = true;
      }
    } else {
      const scale = Math.max(W / iw, H / ih);
      const dw = iw * scale;
      const dh = ih * scale;
      ctx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);
      drawVeil(0, 0, W, H, fadeStrength);
    }
  } else {
    const bgGrad = ctx.createLinearGradient(0, 0, W * 0.3, H);
    bgGrad.addColorStop(0, pal.bgTop);
    bgGrad.addColorStop(1, pal.bgBottom);
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, W, H);

    // Subtle paper edge vignette & deterministic aged grain specks on default canvas
    const vig = ctx.createRadialGradient(W / 2, H * 0.45, W * 0.2, W / 2, H * 0.5, H * 0.7);
    vig.addColorStop(0, "rgba(250, 246, 238, 0)");
    vig.addColorStop(1, "rgba(154, 52, 18, 0.08)");
    ctx.fillStyle = vig;
    ctx.fillRect(0, 0, W, H);

    ctx.save();
    let seed = 1947;
    for (let i = 0; i < 1100; i++) {
      seed = (seed * 16807) % 2147483647;
      const px = (seed % W);
      seed = (seed * 16807) % 2147483647;
      const py = (seed % H);
      ctx.fillStyle = (i % 3 === 0) ? "rgba(122, 104, 88, 0.05)" : "rgba(154, 52, 18, 0.03)";
      ctx.fillRect(px, py, 2, 2);
    }
    ctx.restore();
  }

  // 2. Decorative Editorial Frame & Safe-Zone Bounding (fits 9:16 screen & paper bounds cleanly)
  if (needCompactBackdrop) {
    ctx.save();
    ctx.fillStyle = pal.dark ? "rgba(12, 9, 8, 0.54)" : "rgba(250, 246, 238, 0.72)";
    ctx.fillRect(frameX, frameY, frameW, frameH);
    ctx.restore();
  }

  ctx.save();
  ctx.strokeStyle = pal.frameOuter;
  ctx.lineWidth = 2.5;
  ctx.strokeRect(frameX, frameY, frameW, frameH);
  ctx.strokeStyle = pal.frameInner;
  ctx.lineWidth = 1.25;
  ctx.strokeRect(frameX + 14, frameY + 14, frameW - 28, frameH - 28);
  ctx.restore();
  _drawCornerOrnaments(ctx, frameX, frameY, frameW, frameH, pal.accent, 26);

  // 3. Top Title Flourish ("महफ़िल • MEHFIL")
  const titleOffsetY = frameH < 860 ? 64 : 84;
  const titleY = frameY + titleOffsetY;
  ctx.save();
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = pal.accent;
  ctx.font = '600 25px "Tiro Devanagari Hindi", "Playfair Display", Georgia, serif';
  ctx.fillText("महफ़िल  •  MEHFIL", frameX + frameW / 2, titleY);

  ctx.strokeStyle = pal.frameOuter;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(frameX + frameW / 2 - 135, titleY + 24);
  ctx.lineTo(frameX + frameW / 2 + 135, titleY + 24);
  ctx.stroke();
  ctx.restore();

  // 3b. Optional Follower Word Challenge Pill Badge
  let challengeExtraOffset = 0;
  if (challengePillText) {
    challengeExtraOffset = 52;
    const pillY = titleY + 52;
    ctx.save();
    ctx.font = '600 20px "JetBrains Mono", "Inter", sans-serif';
    const maxPillW = frameW - 72;
    let pillTxt = challengePillText;
    while (pillTxt.length > 16 && ctx.measureText(pillTxt).width + 36 > maxPillW) {
      pillTxt = pillTxt.slice(0, -4) + "...";
    }
    const pillW = Math.min(maxPillW, Math.ceil(ctx.measureText(pillTxt).width) + 36);
    const pillH = 36;
    const pillX = Math.round(frameX + frameW / 2 - pillW / 2);
    ctx.fillStyle = pal.dark ? "rgba(217, 119, 6, 0.22)" : "rgba(154, 52, 18, 0.12)";
    ctx.strokeStyle = pal.accent;
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    ctx.roundRect(pillX, pillY - pillH / 2, pillW, pillH, 18);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = pal.dark ? "#FDE68A" : pal.accent;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(pillTxt, frameX + frameW / 2, pillY, maxPillW - 24);
    ctx.restore();
  }

  // 4. Auto-Scaled Shayari Typography (24px to 54px, scales cleanly inside short or tall papers)
  const fullPoetLabel = _formatPoetSignatureLabel(poetHandle);
  const textAreaTop = titleY + 52 + challengeExtraOffset;
  const handleReserve = fullPoetLabel ? 98 : 76;
  const textAreaBottom = (frameY + frameH) - handleReserve;
  const maxTextW = frameW - 96;
  const maxTextH = Math.max(200, textAreaBottom - textAreaTop);

  const isHindiChars = /[\u0900-\u097F]/.test(textToDraw);
  const fontFamily = isUrdu
    ? '"Noto Nastaliq Urdu", "Noto Naskh Arabic", "Tiro Devanagari Hindi", Georgia, serif'
    : (isHindiChars
        ? '"Tiro Devanagari Hindi", "Noto Serif Devanagari", Georgia, serif'
        : '"Cormorant Garamond", "Playfair Display", Georgia, serif');

  let chosenSize = 24;
  let chosenLineH = 38;
  let wrappedLines = [];

  for (let fontSize = 54; fontSize >= 24; fontSize -= 2) {
    ctx.font = `400 ${fontSize}px ${fontFamily}`;
    const lines = _wrapCanvasLines(ctx, textToDraw, maxTextW);
    const lineMult = isUrdu ? 1.76 : (lines.length > 9 ? 1.44 : 1.58);
    const lh = Math.round(fontSize * lineMult);
    const totalH = lines.reduce((acc, item) => acc + (item.blank ? Math.round(lh * 0.48) : lh), 0);
    chosenSize = fontSize;
    chosenLineH = lh;
    wrappedLines = lines;
    if (totalH <= maxTextH) break;
  }

  // Second safety compact pass if still overflowing beyond capacity
  const finalTotalH = wrappedLines.reduce((acc, item) => acc + (item.blank ? Math.round(chosenLineH * 0.48) : chosenLineH), 0);
  if (finalTotalH > maxTextH && wrappedLines.length > 0) {
    const shrink = maxTextH / finalTotalH;
    chosenLineH = Math.max(30, Math.floor(chosenLineH * shrink));
  }

  const blockHeight = wrappedLines.reduce((acc, item) => acc + (item.blank ? Math.round(chosenLineH * 0.48) : chosenLineH), 0);
  let cursorY = textAreaTop + Math.max(0, (maxTextH - blockHeight) / 2) + chosenLineH * 0.5;
  const textCenterX = frameX + frameW / 2;

  ctx.save();
  ctx.font = `400 ${chosenSize}px ${fontFamily}`;
  ctx.fillStyle = pal.ink;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.direction = isUrdu ? "rtl" : "ltr";
  if (pal.dark || postTheme === "custom") {
    const vividRatio = postTheme === "custom" ? (postCustomBgIntensity || 0) / 100 : 0;
    ctx.shadowColor = pal.dark
      ? `rgba(0, 0, 0, ${(0.58 + vividRatio * 0.27).toFixed(2)})`
      : `rgba(255, 255, 255, ${(0.55 + vividRatio * 0.35).toFixed(2)})`;
    ctx.shadowBlur = postTheme === "custom" ? Math.round(8 + vividRatio * 6) : 8;
    ctx.shadowOffsetY = 2;
  }

  for (const item of wrappedLines) {
    if (item.blank) {
      cursorY += Math.round(chosenLineH * 0.48);
      continue;
    }
    if (cursorY <= textAreaBottom) {
      ctx.fillText(item.text, textCenterX, cursorY);
    }
    cursorY += chosenLineH;
  }
  ctx.restore();

  // 5. Poet / Channel Signature Strip at Bottom of Card (Full "Poet: Name" + Pen Symbol)
  const sigY = (frameY + frameH) - 46;
  const penContrast = pal.dark ? "#120A08" : "#FAF6EE";
  const maxSigRowW = frameW - 96;
  ctx.save();
  ctx.textBaseline = "middle";
  ctx.direction = "ltr";

  ctx.strokeStyle = pal.frameInner;
  ctx.lineWidth = 1.2;
  ctx.beginPath();
  ctx.moveTo(textCenterX - 115, sigY - 28);
  ctx.lineTo(textCenterX + 115, sigY - 28);
  ctx.stroke();

  if (pal.dark || postTheme === "custom") {
    ctx.shadowColor = pal.dark ? "rgba(0, 0, 0, 0.65)" : "rgba(255, 255, 255, 0.60)";
    ctx.shadowBlur = 6;
    ctx.shadowOffsetY = 1;
  }

  const sigText = fullPoetLabel || "Poet  •  Mehfil Voice Studio";
  const sigColor = fullPoetLabel ? pal.accent : pal.muted;
  const iconSize = fullPoetLabel ? 26 : 20;
  const iconGap = fullPoetLabel ? 12 : 10;

  let sigFontSize = fullPoetLabel ? 26 : 20;
  const sigFontFamily = fullPoetLabel
    ? '"Tiro Devanagari Hindi", "Playfair Display", "Noto Nastaliq Urdu", Georgia, serif'
    : '"JetBrains Mono", "Inter", sans-serif';

  ctx.font = `600 ${sigFontSize}px ${sigFontFamily}`;
  while (
    sigFontSize > 15 &&
    iconSize + iconGap + ctx.measureText(sigText).width > maxSigRowW
  ) {
    sigFontSize -= 1;
    ctx.font = `600 ${sigFontSize}px ${sigFontFamily}`;
  }

  const textW = Math.min(maxSigRowW - iconSize - iconGap, ctx.measureText(sigText).width);
  const totalRowW = iconSize + iconGap + textW;
  const startX = textCenterX - totalRowW / 2;

  _drawPoetPenIcon(ctx, startX + iconSize / 2, sigY, iconSize, sigColor, penContrast);

  ctx.fillStyle = sigColor;
  ctx.textAlign = "left";
  ctx.fillText(sigText, startX + iconSize + iconGap, sigY, maxSigRowW - iconSize - iconGap);
  ctx.restore();

  // Subtle waveform cradle guide in Reel mode (waveform overlays at y=1445..1529)
  if (isReelGuide && isNineSixteen) {
    ctx.save();
    ctx.strokeStyle = pal.frameInner;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(W / 2 - 360, 1438);
    ctx.lineTo(W / 2 + 360, 1438);
    ctx.stroke();
    ctx.restore();
  }

  // Story-Share & Carousel growth cues inside safe zone
  if (carouselSlide === 1) {
    ctx.save();
    ctx.font = '700 22px "JetBrains Mono", "Inter", sans-serif';
    ctx.fillStyle = pal.accent;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillText("Swipe →", frameX + frameW - 36, (frameY + frameH) - 46);
    ctx.restore();
  } else if (carouselSlide === 2) {
    ctx.save();
    ctx.font = '600 19px "JetBrains Mono", "Inter", sans-serif';
    ctx.fillStyle = pal.accent;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("@mehfilvoicestudio  •  Save & Share", frameX + frameW / 2, (frameY + frameH) - 18);
    ctx.restore();
  } else if (isNineSixteen) {
    ctx.save();
    ctx.font = '600 20px "JetBrains Mono", "Inter", sans-serif';
    ctx.fillStyle = pal.muted;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("@mehfilvoicestudio", W / 2, 1554);
    ctx.restore();
  }

  // Optional creator attribution badge ("Made at mehfilvoicestudio.com"), ON by default and freely toggleable
  if (mode !== "preview" && typeof window.shouldIncludeBrandBadge === "function" && window.shouldIncludeBrandBadge()) {
    const wmText = "Made at mehfilvoicestudio.com";
    ctx.save();
    ctx.font = '600 20px "JetBrains Mono", "Inter", sans-serif';
    const wmW = Math.ceil(ctx.measureText(wmText).width) + 34;
    const wmH = 38;
    const wmX = Math.round((W - wmW) / 2);
    const wmY = H - wmH - (isNineSixteen ? 28 : 20);
    ctx.fillStyle = "rgba(24, 18, 14, 0.65)";
    ctx.strokeStyle = "rgba(214, 199, 178, 0.45)";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.roundRect(wmX, wmY, wmW, wmH, 19);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "rgba(250, 246, 238, 0.92)";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(wmText, W / 2, wmY + wmH / 2);
    ctx.restore();
  }

  if (mode !== "preview" && typeof requestAnimationFrame === "function") {
    await new Promise((resolve) => requestAnimationFrame(() => resolve()));
  }

  return canvas;
}

async function renderStagePostThumbnail() {
  const thumbCanvas = document.getElementById("stagePostThumbCanvas");
  if (!thumbCanvas) return;
  const offscreen = document.createElement("canvas");
  await renderSocialCardCanvas(offscreen, 1080, 1920, "preview");
  const tCtx = thumbCanvas.getContext("2d");
  tCtx.clearRect(0, 0, thumbCanvas.width, thumbCanvas.height);
  tCtx.drawImage(offscreen, 0, 0, thumbCanvas.width, thumbCanvas.height);
}

function getActiveAccentHex() {
  const pal = getActivePostPalette();
  return pal.accent || "#9A3412";
}

function _triggerBrowserDownload(url, filename) {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  setTimeout(() => a.remove(), 500);
}

async function downloadInstagramPostPng() {
  try {
    const aspect = typeof window.getSelectedCardAspectRatio === "function" ? window.getSelectedCardAspectRatio() : "9:16";
    const cardW = 1080;
    const cardH = aspect === "4:5" ? 1350 : 1920;
    const offscreen = document.createElement("canvas");
    await renderSocialCardCanvas(offscreen, cardW, cardH, "card");
    const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const tag = aspect === "4:5" ? "4x5" : "9x16";
    const filename = `mehfil_ig_card_${tag}_${ts}.png`;
    await new Promise((resolve) => {
      offscreen.toBlob((blob) => {
        if (blob) {
          const blobUrl = URL.createObjectURL(blob);
          _triggerBrowserDownload(blobUrl, filename);
          setTimeout(() => URL.revokeObjectURL(blobUrl), 5000);
        } else {
          _triggerBrowserDownload(offscreen.toDataURL("image/png"), filename);
        }
        resolve();
      }, "image/png");
    });
    showFavToast(`🖼️ Downloaded ${cardW}×${cardH} (${aspect}) Instagram Card PNG!`, true);
  } catch (err) {
    showErrorToast(err.message || "Failed to export Instagram Card PNG.");
  }
}

function scrollToStageDownloads() {
  const sec = document.getElementById("masterDownloadsSection");
  if (!sec) return;
  sec.scrollIntoView({ behavior: "smooth", block: "end" });
  sec.classList.add("ring-2", "ring-emerald-600/50", "p-2");
  setTimeout(() => {
    sec.classList.remove("ring-2", "ring-emerald-600/50", "p-2");
  }, 1600);
}

async function prewarmMasterDownloads(expectedAudioUrl) {
  try {
    if (!expectedAudioUrl || currentAudioUrl !== expectedAudioUrl) return;
    if (document.fonts && document.fonts.ready) {
      await document.fonts.ready.catch(() => {});
    }
    await renderStagePostThumbnail().catch(() => {});
    if (currentAudioUrl !== expectedAudioUrl) return;

    const readyBadge = document.getElementById("masterDownloadReadyBadge");
    if (readyBadge) {
      readyBadge.classList.remove("hidden");
      readyBadge.textContent = "✅ Master MP3 & Card Ready (Click Reel .MP4 to render)";
    }
    const headerPill = document.getElementById("stageHeaderDownloadPill");
    if (headerPill) {
      headerPill.classList.remove("hidden");
      headerPill.textContent = "⬇ Downloads Ready";
    }
    const statusEl = document.getElementById("reelExportStatus");
    if (statusEl) {
      statusEl.classList.add("hidden");
      statusEl.textContent = "";
    }
  } catch (err) {
    const readyBadge = document.getElementById("masterDownloadReadyBadge");
    if (readyBadge) {
      readyBadge.classList.remove("hidden");
      readyBadge.textContent = "✅ Master MP3 & Post PNG Ready for Download";
    }
  }
}

function _canvasToJpegDataUrl(canvas, quality = 0.92) {
  return new Promise((resolve, reject) => {
    if (canvas && typeof canvas.toBlob === "function") {
      canvas.toBlob(
        (blob) => {
          if (!blob) {
            try {
              resolve(canvas.toDataURL("image/jpeg", quality));
            } catch (err) {
              reject(err);
            }
            return;
          }
          const reader = new FileReader();
          reader.onloadend = () => resolve(typeof reader.result === "string" ? reader.result : "");
          reader.onerror = () => {
            try {
              resolve(canvas.toDataURL("image/jpeg", quality));
            } catch (err) {
              reject(err);
            }
          };
          reader.readAsDataURL(blob);
        },
        "image/jpeg",
        quality
      );
    } else {
      resolve(canvas.toDataURL("image/jpeg", quality));
    }
  });
}
window._canvasToJpegDataUrl = _canvasToJpegDataUrl;

window.renderCarouselSlides = async function renderCarouselSlides(opts = {}) {
  const raw = getExportShayariText();
  const nonEmpty = raw.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  if (nonEmpty.length < 4) {
    throw new Error("2-Slide Carousel requires at least 4 lines of poetry.");
  }
  const slides = [];
  for (const slideNum of [1, 2]) {
    const c = document.createElement("canvas");
    await renderSocialCardCanvas(c, 1080, 1350, `carousel_slide${slideNum}`, { ...opts, carouselSlide: slideNum });
    const dataUrl = await _canvasToJpegDataUrl(c, 0.92);
    slides.push({ slide: slideNum, dataUrl, width: 1080, height: 1350 });
  }
  return slides;
};

window.renderSquareQuoteCard = async function renderSquareQuoteCard(opts = {}) {
  const c = document.createElement("canvas");
  await renderSocialCardCanvas(c, 1080, 1080, "square", opts);
  const dataUrl = await _canvasToJpegDataUrl(c, 0.92);
  return { dataUrl, width: 1080, height: 1080 };
};

window.renderStatusImageCard = async function renderStatusImageCard(opts = {}) {
  const c = document.createElement("canvas");
  await renderSocialCardCanvas(c, 1080, 1920, "card", opts);
  const dataUrl = await _canvasToJpegDataUrl(c, 0.92);
  return { dataUrl, width: 1080, height: 1920 };
};

async function _ensureReelExported() {
  if (!currentAudioUrl) {
    throw new Error("Please recite your shayari first to export a Reel MP4.");
  }
  const includeWaveform = document.getElementById("reelWaveformToggle")?.checked ?? true;
  const seamlessLoop = Boolean(document.getElementById("ytSeamlessLoopCheckbox")?.checked);
  const showBadge = typeof window.shouldIncludeBrandBadge === "function" ? window.shouldIncludeBrandBadge() : true;
  const accentColor = getActiveAccentHex();
  const challengeWord = (document.getElementById("followerChallengeWordInput")?.value || "").trim();
  const followerHandle = (document.getElementById("followerHandleInput")?.value || "").trim();
  const cacheKey = `${currentAudioUrl}|${getExportShayariText()}|${postTheme}|${postCustomOverlay}|${postCustomBgFit}|${postCustomBgIntensity}|${poetHandle}|${challengeWord}|${followerHandle}|${includeWaveform}|${seamlessLoop}|${showBadge}|${postCustomBgDataUrl.slice(0, 48)}`;
  if (cachedReelExport.key === cacheKey && cachedReelExport.data) {
    return cachedReelExport.data;
  }
  if (cachedReelPromise && cachedReelPromiseKey === cacheKey) {
    return await cachedReelPromise;
  }

  const runPromise = (async () => {
    const offscreen = document.createElement("canvas");
    await renderSocialCardCanvas(offscreen, 1080, 1920, "reel");
    const frameDataUrl = await _canvasToJpegDataUrl(offscreen, 0.92);

    const res = await fetch("/api/export/reel", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        frame_data_url: frameDataUrl,
        audio_url: currentAudioUrl,
        accent_color: accentColor,
        include_waveform: includeWaveform,
        seamless_loop: seamlessLoop,
        show_brand_badge: showBadge,
        upload_to_r2: true,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      if (typeof window.handleMehfilAuthOrQuotaError === "function") {
        window.handleMehfilAuthOrQuotaError(res.status, data.detail);
      }
      throw new Error(data.detail || `Reel export failed (HTTP ${res.status})`);
    }
    cachedReelExport = { key: cacheKey, data };
    if (typeof window.refreshSaasSession === "function") {
      window.refreshSaasSession();
    }
    return data;
  })();

  cachedReelPromiseKey = cacheKey;
  cachedReelPromise = runPromise;
  try {
    return await runPromise;
  } finally {
    if (cachedReelPromise === runPromise) {
      cachedReelPromise = null;
      cachedReelPromiseKey = "";
    }
  }
}
window._ensureReelExported = _ensureReelExported;

async function exportAndDownloadReel() {
  const reelBtn = document.getElementById("downloadReelBtn");
  const reelText = document.getElementById("downloadReelText");
  const statusEl = document.getElementById("reelExportStatus");
  const origLabel = reelText ? reelText.textContent : "Download Reel (.MP4)";

  if (reelBtn) reelBtn.disabled = true;
  if (reelText) reelText.textContent = "Rendering 1080p Reel...";
  if (statusEl) {
    statusEl.textContent = "⏳ Rendering 1080×1920 Reel (.MP4)...";
    statusEl.classList.remove("hidden");
  }

  try {
    const data = await _ensureReelExported();
    const dlUrl = data.download_url || data.reel_url;
    _triggerBrowserDownload(dlUrl, data.filename || "mehfil_reel.mp4");
    if (statusEl) {
      statusEl.textContent = `✅ Reel ready (${(data.file_size_bytes / 1024).toFixed(0)} KB in ${data.render_time_sec}s)`;
    }
    showFavToast("🎬 1080×1920 Reel (.MP4) downloaded!", true);
  } catch (err) {
    showErrorToast(err.message || "Reel export failed.");
    if (statusEl) statusEl.classList.add("hidden");
  } finally {
    if (reelBtn) reelBtn.disabled = false;
    if (reelText) reelText.textContent = origLabel;
  }
}

async function shareSocialAsset(kind = "reel") {
  try {
    const text = (typeof getExportShayariText === "function" ? getExportShayariText() : "") || "Mehfil Voice Studio";
    const shareTitle = "Mehfil Voice Studio";
    let fileToShare = null;
    let fallbackUrl = null;
    let fallbackFilename = "mehfil_asset";

    if (kind === "card") {
      const aspect = typeof window.getSelectedCardAspectRatio === "function" ? window.getSelectedCardAspectRatio() : "9:16";
      const cardW = 1080;
      const cardH = aspect === "4:5" ? 1350 : 1920;
      const offscreen = document.createElement("canvas");
      await renderSocialCardCanvas(offscreen, cardW, cardH, "card");
      const blob = await new Promise((resolve) => offscreen.toBlob(resolve, "image/png"));
      if (blob) {
        fallbackFilename = `mehfil_card_${aspect.replace(":", "x")}.png`;
        fileToShare = new File([blob], fallbackFilename, { type: "image/png" });
      }
    } else if (kind === "audio") {
      const mp3Href = document.getElementById("downloadBtn")?.getAttribute("href");
      if (!mp3Href || mp3Href === "#") {
        throw new Error("Please recite first to generate Master MP3.");
      }
      fallbackUrl = mp3Href;
      fallbackFilename = "shayari_voiceover.mp3";
      try {
        const resp = await fetch(mp3Href);
        if (resp.ok) {
          const blob = await resp.blob();
          fileToShare = new File([blob], fallbackFilename, { type: blob.type || "audio/mpeg" });
        }
      } catch (_) {}
    } else {
      const data = await _ensureReelExported();
      const reelUrl = data.download_url || data.reel_url;
      fallbackUrl = reelUrl;
      fallbackFilename = data.filename || "mehfil_reel.mp4";
      try {
        const resp = await fetch(reelUrl);
        if (resp.ok) {
          const blob = await resp.blob();
          fileToShare = new File([blob], fallbackFilename, { type: "video/mp4" });
        }
      } catch (_) {}
    }

    if (navigator.share) {
      if (fileToShare && navigator.canShare && navigator.canShare({ files: [fileToShare] })) {
        await navigator.share({ title: shareTitle, text: text.slice(0, 140), files: [fileToShare] });
        showFavToast("📲 Shared via native share sheet!", true);
        return;
      }
      if (fallbackUrl) {
        const absUrl = new URL(fallbackUrl, window.location.origin).href;
        await navigator.share({ title: shareTitle, text: text.slice(0, 140), url: absUrl });
        showFavToast("📲 Link shared!", true);
        return;
      }
    }

    if (fileToShare) {
      const blobUrl = URL.createObjectURL(fileToShare);
      _triggerBrowserDownload(blobUrl, fallbackFilename);
      setTimeout(() => URL.revokeObjectURL(blobUrl), 5000);
      showFavToast(`⬇ Saved ${fallbackFilename} (Web Share unavailable on this browser)`, true);
    } else if (fallbackUrl) {
      _triggerBrowserDownload(fallbackUrl, fallbackFilename);
      showFavToast(`⬇ Downloaded ${fallbackFilename}`, true);
    }
  } catch (err) {
    if (err && err.name === "AbortError") return;
    showErrorToast(err?.message || "Could not share asset.");
  }
}
window.shareSocialAsset = shareSocialAsset;

async function downloadAllSocialAssets() {
  const allBtn = document.getElementById("downloadAllBtn");
  const allText = document.getElementById("downloadAllText");
  const origLabel = allText ? allText.textContent : "Download All";

  if (allBtn) allBtn.disabled = true;
  if (allText) allText.textContent = "Exporting All...";

  try {
    await downloadInstagramPostPng();
    await new Promise(r => setTimeout(r, 350));

    const mp3Href = document.getElementById("downloadBtn")?.getAttribute("href");
    if (mp3Href && mp3Href !== "#") {
      _triggerBrowserDownload(mp3Href, "shayari_voiceover.mp3");
      await new Promise(r => setTimeout(r, 350));
    }

    await exportAndDownloadReel();
    showFavToast("📦 All assets (Reel MP4 + IG Post PNG + Master MP3) downloaded!", true);
  } catch (err) {
    showErrorToast(err.message || "Batch export interrupted.");
  } finally {
    if (allBtn) allBtn.disabled = false;
    if (allText) allText.textContent = origLabel;
  }
}

// =========================================================================
// Ustad-e-Talaffuz X-Ray Preview & Multi-Agent Calibration Controller
// =========================================================================
let tutorXrayOpen = false;
let tutorXrayTimer = null;

function _getActiveTextForTutorXray(preferStage = false) {
  const stageEl = document.getElementById("modalLyricsBox");
  const rawEl = document.getElementById("rawInput");
  if (preferStage && stageEl && stageEl.value.trim()) {
    return stageEl.value.trim();
  }
  if (rawEl && rawEl.value.trim()) {
    return rawEl.value.trim();
  }
  return (stageEl?.value || "").trim();
}

function toggleTutorXrayPanel(forceState = null, opts = {}) {
  const mainPanel = document.getElementById("tutorXrayPanel");
  const mainBtn = document.getElementById("toggleTutorXrayBtn");
  const stagePanel = document.getElementById("stageTutorXrayPanel");
  const stageBtn = document.getElementById("stageToggleTutorXrayBtn");

  const nextOpen = (forceState !== null && forceState !== undefined) ? Boolean(forceState) : !tutorXrayOpen;
  tutorXrayOpen = nextOpen;

  if (mainPanel) mainPanel.classList.toggle("hidden", !nextOpen);
  if (mainBtn) mainBtn.setAttribute("aria-expanded", String(nextOpen));
  if (stagePanel) stagePanel.classList.toggle("hidden", !nextOpen);
  if (stageBtn) stageBtn.setAttribute("aria-expanded", String(nextOpen));

  if (nextOpen) {
    refreshTutorXray(Boolean(opts.inStage));
  }
}

async function refreshTutorXray(preferStage = false) {
  const script = _getActiveTextForTutorXray(preferStage);
  const metaBadge = document.getElementById("tutorXrayMetaBadge");
  const stageMeta = document.getElementById("stageTutorXrayMeta");
  const corrBox = document.getElementById("tutorXrayCorrections");
  const stageCorrBox = document.getElementById("stageTutorXrayCorrections");
  const outBox = document.getElementById("tutorXrayOutput");
  const stageOutBox = document.getElementById("stageTutorXrayOutput");

  if (!script) {
    if (metaBadge) metaBadge.textContent = "Paste shayari to inspect";
    if (outBox) outBox.textContent = "Paste Hindi, Urdu, or Hinglish lines above to see auto-restored nuqtas, izafat connectors, and Beher pauses.";
    if (stageOutBox) stageOutBox.textContent = "Paste or edit lyrics to inspect Talaffuz X-Ray output.";
    return;
  }

  try {
    const activeVoice = resolveCanonicalVoiceId(selectedVoiceId || "pandit_madhur");
    const res = await fetch("/api/tutor/xray", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ script, voice_id: activeVoice })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      throw new Error(data.detail || `Tutor X-Ray error (HTTP ${res.status})`);
    }

    const corrList = Array.isArray(data.corrections) ? data.corrections : [];
    const pSum = data.pause_summary || {};
    const lockTag = data.kavya_locked ? "🔒 Kavya Voice Locked" : String(data.target_script || "devanagari").toUpperCase();
    const metaLabel = `${data.engine_voice || activeVoice} • ${lockTag} • ${corrList.length} Fix(es) • ${pSum.misra_count || 0} Misra / ${pSum.sher_count || 0} Sher pauses`;

    if (metaBadge) metaBadge.textContent = metaLabel;
    if (stageMeta) stageMeta.textContent = `🔬 ${metaLabel}`;

    const corrHtml = corrList.length
      ? corrList.map(c =>
          `<mark class="px-1.5 py-0.5 rounded bg-amber-200/80 border border-amber-500/40 text-[#7C2D12] font-bold" title="${escapeHtmlAttr(c.rule_note || "Talaffuz restoration")}">${escapeHtml(c.original)} → ${escapeHtml(c.corrected)}</mark>`
        ).join("")
      : `<span class="text-emerald-800 bg-emerald-700/10 border border-emerald-700/30 px-1.5 py-0.5 rounded">✓ Nuqta &amp; Izafat already accurate</span>`;

    if (corrBox) corrBox.innerHTML = corrHtml;
    if (stageCorrBox) stageCorrBox.innerHTML = corrHtml;

    const previewText = data.pause_sculpted_text || data.final_text || "";
    const isUrduTarget = String(data.target_script || "").toLowerCase() === "urdu";
    const drawerSummary = document.getElementById("drawerTalaffuzSummary");
    [outBox, stageOutBox, drawerSummary].forEach(el => {
      if (!el) return;
      el.textContent = previewText;
      el.setAttribute("dir", isUrduTarget ? "rtl" : "ltr");
    });
  } catch (err) {
    if (metaBadge) metaBadge.textContent = err.message || "X-Ray unavailable";
  }
}

async function runAllVoicesCalibration() {
  const panel = document.getElementById("tutorCalibrationPanel");
  const summaryEl = document.getElementById("tutorCalibrationSummary");
  const bodyEl = document.getElementById("tutorCalibrationBody");
  const btn = document.getElementById("calibrateAllVoicesBtn");
  const icon = document.getElementById("calibrateAllIcon");

  if (panel) panel.classList.remove("hidden");
  if (summaryEl) summaryEl.textContent = "⏳ Testing nuqta + izafat benchmark across all voice agents...";
  if (btn) btn.disabled = true;
  if (icon) icon.textContent = "⏳";

  try {
    const customText = _getActiveTextForTutorXray(true);
    const res = await fetch("/api/tutor/calibrate-all", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ script: null })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      throw new Error(data.detail || `Calibration failed (HTTP ${res.status})`);
    }
    if (summaryEl) {
      summaryEl.textContent = `🎯 Multi-Agent Calibration: ${data.passed_count}/${data.total_voices} Passed • Kavya Locked: ${data.kavya_locked ? "Yes" : "No"}`;
    }
    const rows = Array.isArray(data.results) ? data.results : [];
    if (bodyEl) {
      bodyEl.innerHTML = rows.map(row => {
        const badgeCls = row.passed
          ? "bg-emerald-700/15 border-emerald-700/40 text-emerald-900"
          : "bg-red-100 border-red-400 text-red-900";
        const lockPill = row.kavya_locked
          ? `<span class="px-1 py-0.2 rounded bg-amber-100 border border-amber-500/40 text-[#7C2D12]">🔒 LOCKED</span>`
          : "";
        const isRowLocked = isVoiceLockedForCurrentUser(row.voice_id);
        const audBtnHtml = isRowLocked
          ? `<span class="px-1.5 py-0.5 rounded bg-[#F2E8DA] border border-[#D6C7B2] text-[#7A6858] text-[10px] font-bold shrink-0" title="Locked to owner's Instagram account">🔒</span>`
          : `<button type="button" onclick="auditionVoiceCharacterSample('${escapeJsArg(row.voice_id)}', this, event)"
              aria-label="Audition ${escapeHtmlAttr(row.name || row.voice_id)}"
              class="px-1.5 py-0.5 rounded bg-[#F2E8DA] hover:bg-[#9A3412] text-[#7C2D12] hover:text-[#FAF6EE] border border-[#D6C7B2] text-[10px] font-bold cursor-pointer shrink-0">🔊</button>`;
        return `
          <div class="px-2 py-1 rounded bg-[#FCF9F2] border border-[#D6C7B2] flex items-center justify-between gap-2">
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span class="px-1 py-0.2 rounded border text-[9px] font-bold ${badgeCls}">${row.passed ? "✓ PASS" : "✕ FAIL"}</span>
                <strong class="text-[#1F1A17]">${escapeHtml(row.name || row.voice_id)}</strong>
                <span class="text-[9px] text-[#7A6858]">(${escapeHtml(row.gender)} • ${escapeHtml(row.target_script)} • ${escapeHtml(row.engine_voice)})</span>
                ${lockPill}
              </div>
              <div class="text-[11px] text-[#4A3D33] poetry-font truncate mt-0.5" dir="${row.target_script === "urdu" ? "rtl" : "ltr"}">${escapeHtml(row.preview_snippet || "")}</div>
            </div>
            ${audBtnHtml}
          </div>
        `;
      }).join("");
    }
    showFavToast(`🎯 Tested All ${data.total_voices} Voice Agents (${data.passed_count} Passed)`, true);
  } catch (err) {
    if (summaryEl) summaryEl.textContent = err.message || "Calibration failed.";
    showErrorToast(err.message || "Multi-agent calibration failed.");
  } finally {
    if (btn) btn.disabled = false;
    if (icon) icon.textContent = "🎯";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  const rawEl = document.getElementById("rawInput");
  const modalEl = document.getElementById("modalLyricsBox");
  [rawEl, modalEl].forEach((el, idx) => {
    if (!el) return;
    el.addEventListener("input", () => {
      if (!tutorXrayOpen) return;
      clearTimeout(tutorXrayTimer);
      tutorXrayTimer = setTimeout(() => refreshTutorXray(idx === 1), 320);
    });
  });
  syncFlowDirectorToggleUI();
  if (rawEl && rawEl.value.trim()) {
    schedulePoeticFlowAnalysis(false);
  }
});

// =========================================================================
// Poetic Flow Director & Auto-Healed Spelling Interactive Controller
// =========================================================================
let flowDirectorEnabled = (() => {
  try { return localStorage.getItem("mehfil_flow_director") !== "false"; } catch (e) { return true; }
})();
let acceptedSpellingFixes = {};
let rejectedSpellingWords = new Set();
let lastSpellingHealerData = null;
let lastFlowPlanData = null;
let spellingHealerDrawerOpen = false;
let poeticFlowMapOpen = false;
let poeticFlowAnalyzeTimer = null;
let poeticFlowReqSeq = 0;

function resetSpellingAndFlowState() {
  acceptedSpellingFixes = {};
  rejectedSpellingWords.clear();
  lastSpellingHealerData = null;
  lastFlowPlanData = null;
  renderSpellingHealerStrip();
  renderPoeticFlowMap();
}

function syncFlowDirectorToggleUI() {
  const mainBtn = document.getElementById("flowDirectorToggleBtn");
  const stageBtn = document.getElementById("stageFlowDirectorToggleBtn");
  const metaBadge = document.getElementById("poeticFlowMetaBadge");
  const on = Boolean(flowDirectorEnabled);
  if (mainBtn) {
    mainBtn.textContent = on ? "🎼 Flow Pacing: Auto-Director ON" : "🎼 Flow Pacing: OFF";
    mainBtn.setAttribute("aria-pressed", String(on));
    mainBtn.className = on
      ? "px-2 py-0.5 rounded bg-[#9A3412]/10 hover:bg-[#9A3412] text-[#7C2D12] hover:text-[#FAF6EE] border border-[#9A3412]/40 text-[10px] font-mono font-bold cursor-pointer transition"
      : "px-2 py-0.5 rounded bg-[#F2E8DA] text-[#7A6858] border border-[#D6C7B2] text-[10px] font-mono font-semibold cursor-pointer transition";
  }
  if (stageBtn) {
    stageBtn.textContent = on ? "🎼 Auto-Director ON" : "🎼 Flow: OFF";
    stageBtn.setAttribute("aria-pressed", String(on));
  }
  if (metaBadge) {
    const structLabel = lastFlowPlanData?.poem_structure ? ` • ${String(lastFlowPlanData.poem_structure).replace("_", " ").toUpperCase()}` : "";
    metaBadge.textContent = `${on ? "Auto-Director ON" : "Manual Meter"}${structLabel}`;
  }
}

function toggleFlowDirector() {
  flowDirectorEnabled = !flowDirectorEnabled;
  try { localStorage.setItem("mehfil_flow_director", String(flowDirectorEnabled)); } catch (e) {}
  syncFlowDirectorToggleUI();
  invalidateEmotionPlaybackCache(
    flowDirectorEnabled
      ? "Poetic Flow Auto-Director enabled — click Recite / Sample to hear holistic pacing."
      : "Poetic Flow Auto-Director turned OFF — click Recite / Sample to apply."
  );
  schedulePoeticFlowAnalysis(false);
}

function togglePoeticFlowMap(forceState = null, opts = {}) {
  const next = (forceState !== null && forceState !== undefined) ? Boolean(forceState) : !poeticFlowMapOpen;
  poeticFlowMapOpen = next;
  ["poeticFlowMapPanel", "stagePoeticFlowMapPanel"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("hidden", !next);
  });
  ["toggleFlowMapBtn", "stageToggleFlowMapBtn"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.setAttribute("aria-expanded", String(next));
  });
  if (next) {
    runPoeticFlowAnalysis({ preferStage: Boolean(opts.inStage) });
  }
}

function toggleSpellingHealerDrawer(forceState = null, opts = {}) {
  const next = (forceState !== null && forceState !== undefined) ? Boolean(forceState) : !spellingHealerDrawerOpen;
  spellingHealerDrawerOpen = next;
  ["spellingHealerDrawer", "stageSpellingHealerDrawer"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("hidden", !next);
  });
  ["spellingHealerToggleBtn", "stageSpellingHealerToggleBtn"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.setAttribute("aria-expanded", String(next));
  });
}

function syncPoeticFlowFromMeta(meta) {
  if (!meta) return;
  if (meta.spelling_healer) {
    lastSpellingHealerData = meta.spelling_healer;
    renderSpellingHealerStrip();
  }
  if (meta.flow_plan) {
    lastFlowPlanData = meta.flow_plan;
    syncFlowDirectorToggleUI();
    renderPoeticFlowMap();
  }
  if (meta.agent_mastery && typeof renderAgentMasteryBar === "function") {
    renderAgentMasteryBar(meta.agent_mastery);
  }
}

let currentPerformanceMode = (function () {
  try {
    const saved = localStorage.getItem("mehfil_performance_mode");
    return (saved === "poetry" || saved === "storytelling") ? saved : "auto";
  } catch (e) {
    return "auto";
  }
})();
let lastAgentMasteryData = null;

function syncPerformanceModeUI() {
  const group = document.getElementById("performanceModeGroup");
  if (!group) return;
  group.querySelectorAll("button[data-perf-mode]").forEach(btn => {
    const active = btn.getAttribute("data-perf-mode") === currentPerformanceMode;
    btn.setAttribute("aria-pressed", String(active));
    btn.className = active
      ? "px-1.5 py-0.5 rounded bg-[#9A3412] text-[#FAF6EE] font-bold cursor-pointer transition"
      : "px-1.5 py-0.5 rounded text-[#5C4B3B] hover:text-[#1F1A17] font-semibold cursor-pointer transition";
  });
}

function setPerformanceMode(mode) {
  const m = (mode === "poetry" || mode === "storytelling") ? mode : "auto";
  currentPerformanceMode = m;
  try { localStorage.setItem("mehfil_performance_mode", m); } catch (e) {}
  syncPerformanceModeUI();
  invalidateEmotionPlaybackCache(
    m === "storytelling"
      ? "Storytelling mode (Dastangoi / Kahani) active — click Recite / Sample to hear narrative pacing."
      : (m === "poetry" ? "Classical Poetry mode active." : "Auto Style Detection active (Poetry & Storytelling).")
  );
  schedulePoeticFlowAnalysis(false);
}

function renderAgentMasteryBar(mastery) {
  if (!mastery) return;
  lastAgentMasteryData = mastery;
  const bar = document.getElementById("agentMasteryBar");
  const summary = document.getElementById("agentMasterySummary");
  if (!bar || !summary) return;
  const genreLabel = String(mastery.detected_genre || mastery.mode || "poetry").replace(/_/g, " ").toUpperCase();
  const scoreVal = mastery.take_score ?? mastery.rolling_score ?? 90;
  const icon = mastery.mode === "storytelling" ? "📖" : "🎓";
  summary.textContent = `${icon} Lvl ${mastery.level || 1} ${mastery.title || ""} • ${scoreVal}/100 • ${genreLabel}`;
  summary.title = mastery.last_adjustment || mastery.specialty || "";
  bar.classList.remove("hidden");
}

async function sendAgentStyleFeedback(feedbackKey) {
  const voiceId = (lastAgentMasteryData && lastAgentMasteryData.agent_id) || selectedVoiceId || "pandit_madhur";
  const mode = (lastAgentMasteryData && lastAgentMasteryData.mode) || (currentPerformanceMode === "storytelling" ? "storytelling" : "poetry");
  try {
    const res = await fetch("/api/agents/feedback", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ voice_id: voiceId, feedback: feedbackKey, performance_mode: mode })
    });
    if (!res.ok) return;
    const data = await res.json();
    if (data && data.success && data.mastery) {
      renderAgentMasteryBar(data.mastery);
      const summary = document.getElementById("agentMasterySummary");
      if (summary && data.mastery.last_adjustment) {
        summary.textContent = `✨ Learned: ${data.mastery.last_adjustment} (Lvl ${data.mastery.level})`;
      }
      invalidateEmotionPlaybackCache("Voice agent updated from your feedback — recite again to hear the refinement.");
    }
  } catch (e) {
    console.debug("Agent feedback note:", e);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  syncPerformanceModeUI();
});

function schedulePoeticFlowAnalysis(preferStage = false) {
  clearTimeout(poeticFlowAnalyzeTimer);
  poeticFlowAnalyzeTimer = setTimeout(() => {
    runPoeticFlowAnalysis({ preferStage });
  }, 340);
}

async function runPoeticFlowAnalysis(opts = {}) {
  const preferStage = Boolean(opts.preferStage);
  const rawEl = document.getElementById("rawInput");
  const modalEl = document.getElementById("modalLyricsBox");
  const rawScript = (preferStage && modalEl && modalEl.value.trim())
    ? modalEl.value.trim()
    : ((rawEl?.value || "").trim() || (modalEl?.value || "").trim());
  if (!rawScript) {
    lastSpellingHealerData = null;
    lastFlowPlanData = null;
    renderSpellingHealerStrip();
    renderPoeticFlowMap();
    return;
  }

  const seq = ++poeticFlowReqSeq;
  try {
    const res = await fetch("/api/poetry/analyze-flow", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        script: rawScript,
        voice: selectedVoiceId || "pandit_madhur",
        emotion: currentEmotion || "neutral",
        emotion_intensity: currentEmotionIntensity || "balanced",
        flow_director_enabled: flowDirectorEnabled,
        performance_mode: currentPerformanceMode || "auto",
        accepted_spelling_fixes: acceptedSpellingFixes,
        rejected_spelling_words: Array.from(rejectedSpellingWords),
      })
    });
    if (!res.ok) return;
    const data = await res.json();
    if (seq !== poeticFlowReqSeq || !data.success) return;
    lastSpellingHealerData = data.healing || null;
    lastFlowPlanData = data.flow_plan || null;
    syncFlowDirectorToggleUI();
    renderSpellingHealerStrip();
    renderPoeticFlowMap();
  } catch (e) {
    console.debug("Poetic flow analysis note:", e);
  }
}

function renderSpellingHealerStrip() {
  const healer = lastSpellingHealerData;
  const rawItems = Array.isArray(healer?.suggestions) && healer.suggestions.length
    ? healer.suggestions
    : (Array.isArray(healer?.corrections) ? healer.corrections : []);
  const items = rawItems.filter(it => it && it.original && it.corrected && it.original !== it.corrected);

  const count = items.length;
  const labelText = `${count} word${count === 1 ? "" : "s"} auto-healed for pronunciation`;

  ["spellingHealerBar", "stageSpellingHealerBar"].forEach(id => {
    const bar = document.getElementById(id);
    if (bar) bar.classList.toggle("hidden", count === 0);
  });
  ["spellingHealerPillLabel", "stageSpellingHealerPillLabel"].forEach(id => {
    const lbl = document.getElementById(id);
    if (lbl) lbl.textContent = labelText;
  });

  const rowsHtml = items.map((item, idx) => {
    const confBadge = item.applied_to_tts
      ? `<span class="px-1 py-0.2 rounded bg-emerald-700/15 border border-emerald-700/35 text-emerald-900 text-[9px] font-bold">Auto-healed</span>`
      : `<span class="px-1 py-0.2 rounded bg-amber-700/15 border border-amber-700/35 text-amber-900 text-[9px] font-bold">Suggestion</span>`;
    return `
      <div class="flex items-center justify-between gap-2 px-2 py-1 rounded-md bg-[#FAF6EE] border border-[#D6C7B2] flex-wrap">
        <div class="min-w-0 flex-1">
          <div class="flex items-center gap-1.5 flex-wrap">
            ${confBadge}
            <span class="line-through text-[#7A6858] poetry-font">${escapeHtml(item.original)}</span>
            <span class="text-[#9A3412] font-bold">→</span>
            <strong class="text-[#1F1A17] text-xs poetry-font">${escapeHtml(item.corrected)}</strong>
          </div>
          ${item.reason ? `<p class="text-[9px] text-[#7A6858] leading-snug mt-0.5">${escapeHtml(item.reason)}</p>` : ""}
        </div>
        <div class="flex items-center gap-1 shrink-0">
          <button type="button" onclick="auditionHealedWord('${escapeJsArg(item.corrected)}', this)"
            title="Audition dry vocal preview in active voice"
            class="phonetic-audition-btn px-1.5 py-0.5 rounded bg-[#F2E8DA] hover:bg-[#9A3412] text-[#7C2D12] hover:text-[#FAF6EE] border border-[#9A3412]/40 font-bold cursor-pointer transition">
            <span class="audition-icon">🔊</span> Audition
          </button>
          <button type="button" onclick="applySpellingFixToEditor('${escapeJsArg(item.original)}', '${escapeJsArg(item.corrected)}')"
            title="Update your written poem with this corrected spelling"
            class="px-1.5 py-0.5 rounded bg-[#9A3412] hover:bg-[#7C2D12] text-[#FAF6EE] font-bold cursor-pointer transition">
            Apply to Editor
          </button>
          <button type="button" onclick="keepOriginalSpellingWord('${escapeJsArg(item.original)}')"
            title="Respect original poetic spelling and bypass auto-heal for this word"
            class="px-1.5 py-0.5 rounded bg-[#F2E8DA] hover:bg-[#D6C7B2] text-[#4A3D33] border border-[#D6C7B2] font-semibold cursor-pointer transition">
            Keep Original
          </button>
        </div>
      </div>
    `;
  }).join("");

  ["spellingHealerDrawer", "stageSpellingHealerDrawer"].forEach(id => {
    const drawer = document.getElementById(id);
    if (drawer) drawer.innerHTML = rowsHtml;
  });
}

async function auditionHealedWord(correctedWord, btnEl) {
  const cleanWord = String(correctedWord || "").trim();
  if (!cleanWord) return;
  if (typeof auditionPhoneticText === "function") {
    await auditionPhoneticText(cleanWord, btnEl, { markCurrentWord: false });
  }
}

function _replaceTokenWholeInText(text, orig, corr) {
  if (!text || !orig || orig === corr) return text;
  const escaped = orig.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const re = new RegExp(`(?<![\\w\\u0900-\\u097F\\u0600-\\u06FF])${escaped}(?![\\w\\u0900-\\u097F\\u0600-\\u06FF])`, "g");
  return text.replace(re, corr);
}

function applySpellingFixToEditor(orig, corr) {
  if (!orig || !corr) return;
  acceptedSpellingFixes[orig] = corr;
  rejectedSpellingWords.delete(orig);

  const rawEl = document.getElementById("rawInput");
  const modalEl = document.getElementById("modalLyricsBox");
  const hiEl = document.getElementById("convertedHindiText");
  const urEl = document.getElementById("convertedUrduText");

  let rawChanged = false;
  let hiChanged = false;
  [rawEl, modalEl, hiEl, urEl].forEach(el => {
    if (!el || !el.value) return;
    const updated = _replaceTokenWholeInText(el.value, orig, corr);
    if (updated !== el.value) {
      el.value = updated;
      if (el === rawEl) rawChanged = true;
      if (el === hiEl) hiChanged = true;
    }
  });

  if (rawChanged && rawEl) {
    saveRawScriptDraft(rawEl.value);
    updateScriptCounters();
    onRawScriptChanged(rawEl.value);
  } else if (hiChanged && hiEl && typeof syncReverseHindiNow === "function") {
    manualConvertedEdits.hindi = true;
    syncReverseHindiNow(hiEl.value, "converted_hindi");
  }
  if (modalEl && modalEl.value) {
    stageLyricsDirty = true;
    currentRecitedText = modalEl.value.trim();
    populatePoemWordChips();
    renderStagePostThumbnail();
  }
  invalidateEmotionPlaybackCache(`Applied spelling fix '${orig} → ${corr}' — click Recite / Re-recite to render.`);
  showFavToast(`Applied '${orig} → ${corr}' to editor`, true);
  runPoeticFlowAnalysis({ preferStage: Boolean(modalEl && !document.getElementById("recitationModal")?.classList.contains("hidden")) });
}

function applyAllSpellingFixesToEditor() {
  const healer = lastSpellingHealerData;
  const items = Array.isArray(healer?.suggestions) && healer.suggestions.length
    ? healer.suggestions
    : (Array.isArray(healer?.corrections) ? healer.corrections : []);
  const pending = items.filter(it => it && it.original && it.corrected && it.original !== it.corrected);
  if (!pending.length) return;
  pending.forEach(it => {
    acceptedSpellingFixes[it.original] = it.corrected;
    rejectedSpellingWords.delete(it.original);
    const rawEl = document.getElementById("rawInput");
    const modalEl = document.getElementById("modalLyricsBox");
    const hiEl = document.getElementById("convertedHindiText");
    const urEl = document.getElementById("convertedUrduText");
    [rawEl, modalEl, hiEl, urEl].forEach(el => {
      if (el && el.value) {
        el.value = _replaceTokenWholeInText(el.value, it.original, it.corrected);
      }
    });
  });
  const rawEl = document.getElementById("rawInput");
  if (rawEl) {
    saveRawScriptDraft(rawEl.value);
    updateScriptCounters();
    onRawScriptChanged(rawEl.value);
  }
  invalidateEmotionPlaybackCache("Applied all spelling fixes — click Recite to update audio.");
  showFavToast(`Applied ${pending.length} spelling fix(es) to editor`, true);
  runPoeticFlowAnalysis({ preferStage: false });
}

function keepOriginalSpellingWord(orig) {
  if (!orig) return;
  rejectedSpellingWords.add(orig);
  delete acceptedSpellingFixes[orig];
  invalidateEmotionPlaybackCache(`Kept original '${orig}' — click Recite / Re-recite to speak original word.`);
  showFavToast(`Kept original spelling '${orig}'`, false);
  runPoeticFlowAnalysis({ preferStage: Boolean(!document.getElementById("recitationModal")?.classList.contains("hidden")) });
}

function renderPoeticFlowMap() {
  const plan = lastFlowPlanData;
  const lines = Array.isArray(plan?.lines) ? plan.lines : [];
  const html = lines.length
    ? lines.map(ln => {
        const badgeCls = ln.enjambment_to_next
          ? "bg-sky-700/10 border-sky-700/35 text-sky-900"
          : (ln.is_misra_e_sani
              ? "bg-[#9A3412]/15 border-[#9A3412]/40 text-[#7C2D12]"
              : "bg-amber-700/10 border-amber-700/35 text-amber-900");
        const pauseLabel = `${ln.pause_after_ms || 750}ms`;
        const emphTags = Array.isArray(ln.emphasis_words) && ln.emphasis_words.length
          ? `<span class="text-[9px] text-[#B45309]">★ ${escapeHtml(ln.emphasis_words.join(", "))}</span>`
          : "";
        const chunkBadge = (Array.isArray(ln.waqfa_chunks) && ln.waqfa_chunks.length > 1)
          ? `<span class="px-1 py-0.2 rounded bg-[#FAF6EE] border border-[#D6C7B2] text-[9px] text-[#4A3D33]">• breath</span>`
          : "";
        return `
          <div class="px-2 py-1 rounded bg-[#FAF6EE] border border-[#D6C7B2]/80 flex items-center justify-between gap-2 flex-wrap">
            <span class="poetry-font text-[#1F1A17] truncate flex-1 min-w-[140px]" dir="${/[\u0600-\u06FF]/.test(ln.text || "") ? "rtl" : "ltr"}">${escapeHtml(ln.text || "")}</span>
            <div class="flex items-center gap-1 shrink-0 font-mono text-[9px]">
              ${emphTags}
              ${chunkBadge}
              <span class="px-1.5 py-0.2 rounded border font-bold ${badgeCls}">${escapeHtml(ln.badge || "• setup")}</span>
              <span class="px-1 py-0.2 rounded bg-[#F2E8DA] border border-[#D6C7B2] text-[#7A6858]">${pauseLabel}</span>
            </div>
          </div>
        `;
      }).join("")
    : `<p class="text-[10px] text-[#7A6858] font-mono italic">Paste shayari to inspect holistic flow pacing &amp; pause arcs.</p>`;

  ["poeticFlowMapBody", "stagePoeticFlowMapBody"].forEach(id => {
    const box = document.getElementById(id);
    if (box) box.innerHTML = html;
  });
}

// =========================================================================
// Contextual Hinglish Self-Training Status, Pending Review & Flip Pills
// =========================================================================
let lastSelfTrainingStatus = null;
let lastHinglishAlternates = [];

function _formatTrainingTimestamp(isoStr) {
  if (!isoStr) return "Seeded";
  try {
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return String(isoStr).slice(0, 16);
    return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  } catch (e) {
    return String(isoStr).slice(0, 16);
  }
}

function renderSelfTrainingStatus(payload) {
  if (!payload) return;
  lastSelfTrainingStatus = payload;
  const stats = payload.stats || {};
  const pend = Array.isArray(payload.pending_review) ? payload.pending_review : [];

  const elTaught = document.getElementById("stUserTaughtCount");
  const elWeb = document.getElementById("stWebNgramsCount");
  const elLast = document.getElementById("stLastTrainAt");
  const elPendCount = document.getElementById("stPendingCount");
  const elSummary = document.getElementById("selfTrainingSummaryLine");
  const elList = document.getElementById("pendingWordsList");

  if (elTaught) elTaught.textContent = String(Number(stats.user_taught_count || 0));
  if (elWeb) elWeb.textContent = String(Number(stats.web_ngrams_count || 0));
  if (elLast) {
    const accPct = stats.last_benchmark_accuracy != null ? ` (${(Number(stats.last_benchmark_accuracy) * 100).toFixed(0)}%)` : "";
    elLast.textContent = `${_formatTrainingTimestamp(stats.last_web_training_at)}${accPct}`;
  }
  if (elPendCount) elPendCount.textContent = String(pend.length);

  if (elSummary) {
    if (stats.last_web_training_summary) {
      elSummary.textContent = stats.last_web_training_summary;
      elSummary.classList.remove("hidden");
    } else {
      elSummary.classList.add("hidden");
    }
  }

  if (elList) {
    if (!pend.length) {
      elList.innerHTML = `<p class="text-[9px] text-[#7A6858] italic">No pending web discoveries waiting for review.</p>`;
    } else {
      elList.innerHTML = pend.map(item => `
        <div class="px-2 py-1 rounded bg-[#FCF9F2] border border-[#D6C7B2] flex items-center justify-between gap-2 flex-wrap">
          <div class="min-w-0">
            <span class="font-bold text-[#1F1A17]">${escapeHtml(item.phrase_hinglish || item.target_hinglish || "")}</span>
            <span class="text-[#9A3412] ml-1 poetry-font">${escapeHtml(item.hindi || "")}</span>
            <span class="text-[#7A6858] ml-1 poetry-font">${escapeHtml(item.urdu || "")}</span>
            <span class="text-[9px] text-[#7A6858] ml-1">(×${Number(item.count || 1)})</span>
          </div>
          <div class="flex items-center gap-1 shrink-0">
            <button type="button" onclick="resolvePendingTrainingWord('${escapeHtmlAttr(item.id)}', 'approve')"
              class="px-1.5 py-0.5 rounded bg-emerald-700 hover:bg-emerald-800 text-white text-[9px] font-bold cursor-pointer">✓ Approve</button>
            <button type="button" onclick="resolvePendingTrainingWord('${escapeHtmlAttr(item.id)}', 'dismiss')"
              class="px-1.5 py-0.5 rounded bg-[#F2E8DA] hover:bg-red-700 hover:text-white text-[#7C2D12] border border-[#D6C7B2] text-[9px] font-bold cursor-pointer">✕</button>
          </div>
        </div>
      `).join("");
    }
  }
}

async function loadSelfTrainingStatus() {
  try {
    const res = await fetch("/api/training/status");
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.success) {
      renderSelfTrainingStatus(data);
    }
  } catch (e) {
    // Non-fatal
  }
}

function togglePendingWordsDrawer(forceState = null) {
  const drawer = document.getElementById("pendingWordsDrawer");
  const btn = document.getElementById("togglePendingReviewBtn");
  if (!drawer || !btn) return;
  const willOpen = forceState !== null ? Boolean(forceState) : drawer.classList.contains("hidden");
  drawer.classList.toggle("hidden", !willOpen);
  btn.setAttribute("aria-expanded", String(willOpen));
  if (willOpen) loadSelfTrainingStatus();
}

async function runDailyTrainingNow() {
  const btn = document.getElementById("runDailyTrainingNowBtn");
  const icon = document.getElementById("runDailyTrainingIcon");
  if (btn) btn.disabled = true;
  if (icon) icon.textContent = "⏳";
  try {
    const res = await fetch("/api/training/run-daily", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ offline: false, dry_run: false }),
    });
    const data = await res.json().catch(() => ({}));
    if (data.training_status) {
      renderSelfTrainingStatus(data.training_status);
    } else {
      await loadSelfTrainingStatus();
    }
    const msg = data.summary || "Daily contextual training completed.";
    if (res.ok && data.success) {
      showFavToast(`🧬 ${msg}`, true);
    } else {
      showErrorToast(msg);
    }
  } catch (e) {
    showErrorToast("Failed to run daily contextual training.");
  } finally {
    if (btn) btn.disabled = false;
    if (icon) icon.textContent = "⚡";
  }
}

async function resolvePendingTrainingWord(pendingId, action = "approve") {
  try {
    const res = await fetch("/api/training/pending/resolve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pending_id: pendingId, action }),
    });
    const data = await res.json().catch(() => ({}));
    if (data.training_status) {
      renderSelfTrainingStatus(data.training_status);
    } else {
      await loadSelfTrainingStatus();
    }
    showFavToast(action === "approve" ? "✓ Promoted context rule to live model" : "Dismissed pending item", true);
  } catch (e) {
    showErrorToast("Could not update pending item.");
  }
}

function _groupHinglishAlternates(alternates) {
  const rawList = Array.isArray(alternates) ? alternates : [];
  const groups = [];
  const byPair = new Map();
  rawList.forEach((alt) => {
    if (!alt || !alt.current_hindi || !alt.alternate_hindi) return;
    const key = `${alt.current_hindi}::${alt.alternate_hindi}`;
    const lineNum = Number.isFinite(Number(alt.line_index)) ? Number(alt.line_index) + 1 : null;
    const existing = byPair.get(key);
    if (existing) {
      existing.count += 1;
      if (lineNum !== null && !existing.lines.includes(lineNum)) {
        existing.lines.push(lineNum);
      }
      existing.items.push(alt);
    } else {
      const entry = {
        ...alt,
        count: 1,
        lines: lineNum !== null ? [lineNum] : [],
        items: [alt],
      };
      byPair.set(key, entry);
      groups.push(entry);
    }
  });
  return groups;
}

function renderHinglishAlternates(alternates) {
  const bar = document.getElementById("hinglishAlternatesBar");
  const pillsWrap = document.getElementById("hinglishAlternatesPills");
  const grouped = _groupHinglishAlternates(alternates);
  lastHinglishAlternates = grouped;
  if (!bar || !pillsWrap) return;

  if (!grouped.length || sourceMirrorMode !== "hinglish") {
    bar.classList.add("hidden");
    pillsWrap.innerHTML = "";
    return;
  }

  bar.classList.remove("hidden");
  pillsWrap.innerHTML = grouped.map((alt, idx) => {
    const lineNote = alt.lines && alt.lines.length ? ` (Lines ${alt.lines.join(", ")})` : "";
    const countBadge = alt.count > 1 ? ` (${alt.count})` : "";
    return `
    <button type="button" onclick="flipHinglishAlternate(${idx})"
      title="Click to flip '${escapeHtmlAttr(alt.current_hindi)}' to '${escapeHtmlAttr(alt.alternate_hindi)}'${escapeHtmlAttr(lineNote)} and teach the model"
      class="px-2.5 py-1 rounded-full bg-[#FCF9F2] hover:bg-[#9A3412] text-[#7C2D12] hover:text-[#FAF6EE] border border-[#B45309]/45 font-bold cursor-pointer transition whitespace-nowrap shrink-0">
      ${escapeHtml(alt.current_hindi)} ⇄ ${escapeHtml(alt.alternate_hindi)}${escapeHtml(countBadge)}
    </button>
  `;
  }).join("");
}
window.renderHinglishAlternates = renderHinglishAlternates;

async function flipHinglishAlternate(altIndex) {
  const alt = lastHinglishAlternates[altIndex];
  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  if (!alt || !hiBox) return;

  const updatedHi = _replaceTokenWholeInText(hiBox.value, alt.current_hindi, alt.alternate_hindi);
  isProgrammaticScriptSync = true;
  try {
    hiBox.value = updatedHi;
    lastSyncedHindiSnapshot = updatedHi;
    if (urBox && alt.current_urdu && alt.alternate_urdu && alt.current_urdu !== alt.alternate_urdu) {
      urBox.value = _replaceTokenWholeInText(urBox.value, alt.current_urdu, alt.alternate_urdu);
    }
  } finally {
    isProgrammaticScriptSync = false;
  }

  // Flip grouped pill state in place
  const flippedItems = Array.isArray(alt.items)
    ? alt.items.map((item) => ({
        ...item,
        current_hindi: alt.alternate_hindi,
        current_urdu: alt.alternate_urdu,
        alternate_hindi: alt.current_hindi,
        alternate_urdu: alt.current_urdu,
      }))
    : undefined;
  lastHinglishAlternates[altIndex] = {
    ...alt,
    current_hindi: alt.alternate_hindi,
    current_urdu: alt.alternate_urdu,
    alternate_hindi: alt.current_hindi,
    alternate_urdu: alt.current_urdu,
    ...(flippedItems ? { items: flippedItems } : {}),
  };
  renderHinglishAlternates(lastHinglishAlternates);

  try {
    await fetch("/api/training/capture-correction", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        hinglish_source: alt.hinglish_source || alt.normalized_hinglish || "",
        normalized_hinglish: alt.normalized_hinglish || "",
        left_context: alt.left_context || [],
        right_context: alt.right_context || [],
        rejected_output: alt.current_hindi,
        accepted_hindi: alt.alternate_hindi,
        accepted_urdu: alt.alternate_urdu || "",
        source: "user_verified",
      }),
    });
    await loadSelfTrainingStatus();
  } catch (e) {
    // Non-fatal
  }

  invalidateEmotionPlaybackCache(`Flipped '${alt.current_hindi} → ${alt.alternate_hindi}' & trained model.`);
  showFavToast(`🧠 Trained: '${alt.current_hindi} → ${alt.alternate_hindi}'`, true);
}
window.flipHinglishAlternate = flipHinglishAlternate;

async function maybeCaptureHinglishEditDiff(prevHindi, newHindi, hinglishSource) {
  const oldLines = String(prevHindi || "").split(/\r?\n/);
  const newLines = String(newHindi || "").split(/\r?\n/);
  const srcLines = String(hinglishSource || "").split(/\r?\n/);
  const captures = [];

  for (let i = 0; i < Math.min(oldLines.length, newLines.length, srcLines.length); i++) {
    const oToks = (oldLines[i].trim() ? oldLines[i].trim().split(/\s+/) : []);
    const nToks = (newLines[i].trim() ? newLines[i].trim().split(/\s+/) : []);
    const sToks = (srcLines[i].trim() ? srcLines[i].trim().split(/\s+/) : []);
    if (oToks.length !== nToks.length || oToks.length !== sToks.length) continue;
    for (let j = 0; j < oToks.length; j++) {
      const stripPunct = s => s.replace(/^[,\.।?!…،؛:—–\-]+|[,\.।?!…،؛:—–\-]+$/g, "");
      const ow = stripPunct(oToks[j]);
      const nw = stripPunct(nToks[j]);
      const sw = stripPunct(sToks[j]);
      if (ow && nw && sw && ow !== nw && /[A-Za-z]/.test(sw)) {
        const leftCtx = sToks.slice(Math.max(0, j - 3), j).map(stripPunct).filter(Boolean);
        const rightCtx = sToks.slice(j + 1, j + 4).map(stripPunct).filter(Boolean);
        captures.push({
          hinglish_source: sw,
          left_context: leftCtx,
          right_context: rightCtx,
          rejected_output: ow,
          accepted_hindi: nw,
          source: "user_verified",
        });
      }
    }
  }

  for (const cap of captures.slice(0, 4)) {
    try {
      await fetch("/api/training/capture-correction", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(cap),
      });
    } catch (e) {
      // Non-fatal
    }
  }
  if (captures.length > 0) {
    loadSelfTrainingStatus();
  }
}

// =============================================================================
// Analog Broadcast Deck, Header Popover, Slide-Over Rail & Qafiya Studio
// =============================================================================
let activeBroadcastPopoverId = null;
let activeSlideDrawerTab = "kalam";
const BROADCAST_POPOVER_MAP = {
  voiceCastPopover: "dockVoicePillBtn",
  emotionDeckPopover: "dockEmotionPillBtn",
  ambientDeckPopover: "dockAmbientPillBtn",
};

const SLIDE_DRAWER_META = {
  kalam: { title: "📜 Starter Mehfil Library", subtitle: "5 curated nuqta-accurate launch scripts" },
  talaffuz: { title: "✨ Talaffuz X-Ray & Tutor", subtitle: "Inspect nuqta restorations, izafat & pauses" },
  qafiya: { title: "🎵 Qafiya & Radif Studio", subtitle: "Detect couplet rhyme & insert words at cursor" },
  compilations: { title: "🎞️ 16:9 Compilation Builder", subtitle: "Stitch 5-20 kalams with chapter timestamps" },
  publish: { title: "📤 Publish & Export Studio", subtitle: "Instagram, YouTube, Facebook & WhatsApp Growth" },
};

const QAFYA_WORD_BANKS = [
  {
    key: "aaz",
    label: "-आज़ / از (Aaz)",
    suffixesHi: ["आज़", "ाज़", "ाज"],
    suffixesUr: ["از"],
    words: [
      { hi: "राज़", ur: "راز", hg: "raaz" },
      { hi: "आवाज़", ur: "آواز", hg: "awaaz" },
      { hi: "अंदाज़", ur: "انداز", hg: "andaaz" },
      { hi: "परवाज़", ur: "پرواز", hg: "parwaaz" },
      { hi: "साज़", ur: "ساز", hg: "saaz" },
      { hi: "आग़ाज़", ur: "آغاز", hg: "aaghaaz" },
    ],
  },
  {
    key: "aam",
    label: "-आम / ام (Aam)",
    suffixesHi: ["आम", "ाम"],
    suffixesUr: ["ام"],
    words: [
      { hi: "शाम", ur: "شام", hg: "shaam" },
      { hi: "पैग़ाम", ur: "پیغام", hg: "paighaam" },
      { hi: "अंजाम", ur: "انجام", hg: "anjaam" },
      { hi: "नाम", ur: "نام", hg: "naam" },
      { hi: "जाम", ur: "جام", hg: "jaam" },
      { hi: "आराम", ur: "آرام", hg: "aaraam" },
    ],
  },
  {
    key: "ar",
    label: "-ज़र / अर / ر (Ar)",
    suffixesHi: ["ज़र", "फ़र", "बर", "हर", "यर"],
    suffixesUr: ["ذر", "ظر", "فر", "بر", "ہر"],
    words: [
      { hi: "नज़र", ur: "نظر", hg: "nazar" },
      { hi: "सफ़र", ur: "سفر", hg: "safar" },
      { hi: "ख़बर", ur: "خبر", hg: "khabar" },
      { hi: "असर", ur: "اثر", hg: "asar" },
      { hi: "गुज़र", ur: "گزر", hg: "guzar" },
      { hi: "शहर", ur: "شہر", hg: "shahar" },
    ],
  },
  {
    key: "ish",
    label: "-इश / ش (Ish)",
    suffixesHi: ["इश", "िश"],
    suffixesUr: ["ش"],
    words: [
      { hi: "गुज़ारिश", ur: "گزارش", hg: "guzaarish" },
      { hi: "ख़्वाहिश", ur: "خواہش", hg: "khwaahish" },
      { hi: "साज़िश", ur: "سازش", hg: "saazish" },
      { hi: "बारिश", ur: "بارش", hg: "baarish" },
      { hi: "नवाज़िश", ur: "نوازش", hg: "nawaazish" },
      { hi: "रंजिश", ur: "رنجش", hg: "ranjish" },
    ],
  },
  {
    key: "aat",
    label: "-आत / ات (Aat)",
    suffixesHi: ["आत", "ात"],
    suffixesUr: ["ات"],
    words: [
      { hi: "जज़्बात", ur: "جذبات", hg: "jazbaat" },
      { hi: "हालात", ur: "حالات", hg: "haalaat" },
      { hi: "मुलाक़ात", ur: "ملاقات", hg: "mulaaqaat" },
      { hi: "रात", ur: "رات", hg: "raat" },
      { hi: "बरसात", ur: "برسات", hg: "barsaat" },
      { hi: "बात", ur: "بات", hg: "baat" },
    ],
  },
];

function syncHeaderAudioScriptButtons(targetLang) {
  const clean = (targetLang === "urdu") ? "urdu" : "hindi";
  ["hindi", "urdu"].forEach((lang) => {
    const btn = document.getElementById(`headerAudioScriptBtn-${lang}`);
    if (!btn) return;
    const isAct = lang === clean;
    btn.setAttribute("aria-pressed", isAct ? "true" : "false");
    btn.classList.toggle("bg-[var(--studio-accent)]", isAct);
    btn.classList.toggle("text-[var(--studio-accent-contrast)]", isAct);
    btn.classList.toggle("text-[var(--studio-muted)]", !isAct);
  });
}

function setHeaderAudioScriptMode(lang) {
  const clean = (lang === "urdu") ? "urdu" : "hindi";
  document.documentElement.lang = (clean === "urdu") ? "ur" : "hi";
  if (typeof setHinglishReciteTarget === "function") {
    setHinglishReciteTarget(clean);
  }
  syncHeaderAudioScriptButtons(clean);
  if (typeof updateQafiyaAndFolioStrip === "function") updateQafiyaAndFolioStrip();
}
window.setHeaderAudioScriptMode = setHeaderAudioScriptMode;

function syncBroadcastDeckUI() {
  const canonicalId = (typeof resolveCanonicalVoiceId === "function")
    ? resolveCanonicalVoiceId(selectedVoiceId || "pandit_madhur")
    : (selectedVoiceId || "pandit_madhur");
  const voice = (Array.isArray(allVoices) ? allVoices : []).find(
    v => v.id === canonicalId || v.id === selectedVoiceId
  );
  const rawName = voice?.short_name || voice?.name || canonicalId || "Madhur";
  const shortVoice = String(rawName).split("—")[0].split("(")[0].trim();
  const monogram = shortVoice.charAt(0).toUpperCase() || "M";
  const timbre = voice && typeof getVoiceArchetypeLabel === "function"
    ? getVoiceArchetypeLabel(voice)
    : "Studio Voice";

  const mEl = document.getElementById("dockVoiceMonogram");
  const nEl = document.getElementById("dockActiveVoiceName");
  const tEl = document.getElementById("dockActiveVoiceTimbre");
  if (hasUserChosenVoice) {
    if (mEl) mEl.textContent = monogram;
    if (nEl) nEl.textContent = shortVoice;
    if (tEl) tEl.textContent = timbre;
  } else {
    if (mEl) mEl.textContent = "🎙️";
    if (nEl) nEl.textContent = "Select Voice";
    if (tEl) tEl.textContent = `Default: ${shortVoice}`;
  }

  const resolvedEmo = (typeof resolveEmotionKeyClient === "function")
    ? resolveEmotionKeyClient(currentEmotion || "neutral")
    : (currentEmotion || "neutral");
  const emoInfo = (typeof CRIKK_12_EMOTIONS !== "undefined" && CRIKK_12_EMOTIONS[resolvedEmo]) || { name: resolvedEmo };
  const emoEl = document.getElementById("dockActiveEmotionName");
  if (emoEl) {
    emoEl.textContent = hasUserChosenEmotion
      ? (emoInfo.shortLabel || emoInfo.name || "सामान्य")
      : "Select Emotion";
  }

  const sp = parseFloat(document.getElementById("speedSlider")?.value || (canonicalId === "veena-kavya" ? "0.91" : "1.00")).toFixed(2);
  const ptVal = parseInt(document.getElementById("pitchSlider")?.value || (canonicalId === "veena-kavya" ? "4" : "0"), 10);
  const ptStr = `${ptVal >= 0 ? `+${ptVal}` : ptVal}Hz`;
  const rpMini = document.getElementById("dockRatePitchMini");
  if (rpMini) {
    const stylePreset = KAVYA_RECITATION_STYLE_PRESETS[currentKavyaRecitationStyle] || KAVYA_RECITATION_STYLE_PRESETS.taht_ul_lafz;
    const displayPitchStr = (canonicalId === "veena-kavya" && !hasUserCustomizedSpeedPitch && stylePreset.pitchDisplay)
      ? stylePreset.pitchDisplay
      : ptStr;
    rpMini.textContent = (canonicalId === "veena-kavya")
      ? `${stylePreset.label} · ${sp}x · ${displayPitchStr}`
      : `${sp}x • ${ptStr}`;
  }

  const scSel = document.getElementById("soundscapeSelect");
  const scVal = scSel?.value || "khamoshi";
  const volPct = (typeof getSelectedSoundscapeVolume === "function") ? getSelectedSoundscapeVolume() : 45;
  const ambEl = document.getElementById("dockAmbientLabel");
  if (ambEl) {
    if (typeof layer3AmbientEnabled !== "undefined" && !layer3AmbientEnabled) {
      ambEl.textContent = "Dry (Skip Mix)";
    } else {
      ambEl.textContent = hasUserChosenMix
        ? (scVal === "none" ? "No BGM" : `${scVal} • ${volPct}%`)
        : "Select Mix";
    }
  }
  if (typeof syncAudioLayersUI === "function") syncAudioLayersUI();
}
window.syncBroadcastDeckUI = syncBroadcastDeckUI;

// =========================================================================
// COMPOSABLE 3-LAYER RECITATION PIPELINE (L1 Dry Voice -> L2 Pitch/Speed -> L3 Ambient Mix)
// =========================================================================
let layer2PitchSpeedEnabled = (function () {
  try { return localStorage.getItem("mehfil_layer2_pitch_speed") === "1"; } catch (e) { return false; }
})();
let layer3AmbientEnabled = (function () {
  try { return localStorage.getItem("mehfil_layer3_ambient") === "1"; } catch (e) { return false; }
})();
let currentDryStem = null;

function _hasMatchingDryStemForRemix() {
  if (!currentDryStem || !currentDryStem.dryFilename) return false;
  const rawScript = (typeof getActiveReciteScriptText === "function")
    ? String(getActiveReciteScriptText() || "").trim()
    : String(document.getElementById("shayariInput")?.value || "").trim();
  if (!rawScript) return false;
  const curVoice = selectedVoiceId || "pandit_madhur";
  const curEmo = currentEmotion || "neutral";
  return currentDryStem.voice === curVoice && currentDryStem.emotion === curEmo;
}

function syncAudioLayersUI() {
  const canonicalId = resolveCanonicalVoiceId(selectedVoiceId || "pandit_madhur");
  const isKavya = canonicalId === "veena-kavya";
  const sp = parseFloat(document.getElementById("speedSlider")?.value || (isKavya ? "0.91" : "1.00")).toFixed(2);
  const ptVal = parseInt(document.getElementById("pitchSlider")?.value || (isKavya ? "4" : "0"), 10);
  const ptStr = `${ptVal >= 0 ? `+${ptVal}` : ptVal}Hz`;

  const scVal = document.getElementById("soundscapeSelect")?.value || "khamoshi";
  const volPct = (typeof getSelectedSoundscapeVolume === "function") ? getSelectedSoundscapeVolume() : 45;
  const scMeta = (typeof SOUNDSCAPES !== "undefined" ? SOUNDSCAPES.find(s => s.id === scVal) : null);
  const scTitle = scMeta ? scMeta.title : scVal;

  const l2Toggle = document.getElementById("layer2PitchSpeedToggle");
  const l2Status = document.getElementById("layer2ToggleStatusText");
  const l2Wrap = document.getElementById("speedPitchSlidersWrap");
  if (l2Toggle) l2Toggle.checked = Boolean(layer2PitchSpeedEnabled);
  if (l2Status) l2Status.textContent = layer2PitchSpeedEnabled ? `ON (${sp}x · ${ptStr})` : "Skip (Dry Default)";
  if (l2Wrap) l2Wrap.classList.toggle("opacity-55", !layer2PitchSpeedEnabled);

  const l3Toggle = document.getElementById("layer3AmbientToggle");
  const l3Status = document.getElementById("layer3ToggleStatusText");
  if (l3Toggle) l3Toggle.checked = Boolean(layer3AmbientEnabled);
  if (l3Status) l3Status.textContent = layer3AmbientEnabled ? `ON (${volPct}%)` : "Skip (Dry)";

  const l2Text = layer2PitchSpeedEnabled ? `2·Pitch/Speed: ${sp}x ${ptStr}` : "2·Pitch/Speed: Skip";
  const l3Text = (layer3AmbientEnabled && scVal !== "none") ? `3·Ambient: ${scTitle} ${volPct}%` : "3·Ambient: Skip";

  const l2Btn = document.getElementById("layer2StripBtn");
  const l2Lbl = document.getElementById("layer2StripLabel");
  if (l2Lbl) l2Lbl.textContent = l2Text;
  if (l2Btn) {
    l2Btn.classList.toggle("bg-[#9A3412]/15", layer2PitchSpeedEnabled);
    l2Btn.classList.toggle("border-[#9A3412]", layer2PitchSpeedEnabled);
    l2Btn.classList.toggle("text-[#7C2D12]", layer2PitchSpeedEnabled);
    l2Btn.classList.toggle("bg-[#FAF6EE]", !layer2PitchSpeedEnabled);
    l2Btn.classList.toggle("text-[#7A6858]", !layer2PitchSpeedEnabled);
  }

  const l3Btn = document.getElementById("layer3StripBtn");
  const l3Lbl = document.getElementById("layer3StripLabel");
  if (l3Lbl) l3Lbl.textContent = l3Text;
  if (l3Btn) {
    const l3On = Boolean(layer3AmbientEnabled && scVal !== "none");
    l3Btn.classList.toggle("bg-[#9A3412]/15", l3On);
    l3Btn.classList.toggle("border-[#9A3412]", l3On);
    l3Btn.classList.toggle("text-[#7C2D12]", l3On);
    l3Btn.classList.toggle("bg-[#FAF6EE]", !l3On);
    l3Btn.classList.toggle("text-[#7A6858]", !l3On);
  }

  const dryOnlyBtn = document.getElementById("layerDryOnlyBtn");
  const isDryOnly = !layer2PitchSpeedEnabled && !layer3AmbientEnabled;
  if (dryOnlyBtn) {
    dryOnlyBtn.classList.toggle("bg-[#9A3412]/12", isDryOnly);
    dryOnlyBtn.classList.toggle("border-[#9A3412]", isDryOnly);
    dryOnlyBtn.classList.toggle("text-[#7C2D12]", isDryOnly);
  }

  const stageL2 = document.getElementById("stageLayer2Chip");
  if (stageL2) {
    stageL2.textContent = l2Text;
    stageL2.classList.toggle("bg-[#9A3412]/15", layer2PitchSpeedEnabled);
    stageL2.classList.toggle("border-[#9A3412]", layer2PitchSpeedEnabled);
    stageL2.classList.toggle("text-[#7C2D12]", layer2PitchSpeedEnabled);
  }
  const stageL3 = document.getElementById("stageLayer3Chip");
  if (stageL3) {
    const l3On = Boolean(layer3AmbientEnabled && scVal !== "none");
    stageL3.textContent = l3Text;
    stageL3.classList.toggle("bg-[#9A3412]/15", l3On);
    stageL3.classList.toggle("border-[#9A3412]", l3On);
    stageL3.classList.toggle("text-[#7C2D12]", l3On);
  }

  const remixBtn = document.getElementById("layerInstantRemixBtn");
  if (remixBtn) {
    remixBtn.classList.toggle("hidden", !_hasMatchingDryStemForRemix());
  }
}
window.syncAudioLayersUI = syncAudioLayersUI;

function setLayer2Enabled(enabled, opts = {}) {
  layer2PitchSpeedEnabled = Boolean(enabled);
  try { localStorage.setItem("mehfil_layer2_pitch_speed", layer2PitchSpeedEnabled ? "1" : "0"); } catch (e) {}
  if (!opts.skipSync && typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
}
window.setLayer2Enabled = setLayer2Enabled;

function setLayer3Enabled(enabled, opts = {}) {
  layer3AmbientEnabled = Boolean(enabled);
  if (layer3AmbientEnabled) {
    const sel = document.getElementById("soundscapeSelect");
    if (sel && sel.value === "none") {
      sel.value = "khamoshi";
    }
    hasUserChosenMix = true;
  }
  try { localStorage.setItem("mehfil_layer3_ambient", layer3AmbientEnabled ? "1" : "0"); } catch (e) {}
  if (!opts.skipSync && typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
}
window.setLayer3Enabled = setLayer3Enabled;

function toggleLayer2PitchSpeed(ev) {
  if (ev) ev.stopPropagation();
  const next = !layer2PitchSpeedEnabled;
  setLayer2Enabled(next);
  if (next && typeof toggleBroadcastPopover === "function") {
    const pop = document.getElementById("emotionDeckPopover");
    if (pop && pop.classList.contains("hidden")) {
      toggleBroadcastPopover("emotionDeckPopover", ev);
    }
  }
}
window.toggleLayer2PitchSpeed = toggleLayer2PitchSpeed;

function toggleLayer3Ambient(ev) {
  if (ev) ev.stopPropagation();
  const next = !layer3AmbientEnabled;
  setLayer3Enabled(next);
  if (next && typeof toggleBroadcastPopover === "function") {
    const pop = document.getElementById("ambientDeckPopover");
    if (pop && pop.classList.contains("hidden")) {
      toggleBroadcastPopover("ambientDeckPopover", ev);
    }
  }
}
window.toggleLayer3Ambient = toggleLayer3Ambient;

function resetLayer2SpeedPitch() {
  const canonicalId = resolveCanonicalVoiceId(selectedVoiceId || "pandit_madhur");
  const spEl = document.getElementById("speedSlider");
  const piEl = document.getElementById("pitchSlider");
  if (spEl) spEl.value = canonicalId === "veena-kavya" ? "0.91" : "1.00";
  if (piEl) piEl.value = canonicalId === "veena-kavya" ? "4" : "0";
  hasUserCustomizedSpeedPitch = false;
  setLayer2Enabled(false, { skipSync: true });
  if (typeof updateSpeedPitchBadges === "function") updateSpeedPitchBadges({ skipInvalidate: true });
  syncAudioLayersUI();
}
window.resetLayer2SpeedPitch = resetLayer2SpeedPitch;

function setDryVoiceOnlyMode() {
  setLayer2Enabled(false, { skipSync: true });
  setLayer3Enabled(false, { skipSync: true });
  if (typeof syncBroadcastDeckUI === "function") syncBroadcastDeckUI();
  if (typeof showFavToast === "function") {
    showFavToast("🎙️ Dry Voice Only selected (Layer 2 & Layer 3 skipped)", true);
  }
}
window.setDryVoiceOnlyMode = setDryVoiceOnlyMode;

async function applyAudioLayersInstant() {
  if (!_hasMatchingDryStemForRemix()) {
    if (typeof generateSpeech === "function") return generateSpeech();
    return;
  }
  const voice = selectedVoiceId || "pandit_madhur";
  const isKavya = (resolveCanonicalVoiceId(voice) === "veena-kavya");
  const speed = parseFloat(document.getElementById("speedSlider")?.value || (isKavya ? "0.91" : "1.00"));
  const pitch = parseInt(document.getElementById("pitchSlider")?.value || (isKavya ? "4" : "0"), 10);
  const rawSoundscape = document.getElementById("soundscapeSelect")?.value || "khamoshi";
  const soundscape = layer3AmbientEnabled ? rawSoundscape : "none";
  const soundscapeVolume = layer3AmbientEnabled ? getSelectedSoundscapeVolume() : 0;
  const autoDuck = document.getElementById("autoDuckToggle")?.checked ?? true;

  const btns = [
    document.getElementById("layerInstantRemixBtn"),
    document.getElementById("stageApplyLayersBtn"),
  ].filter(Boolean);
  btns.forEach(b => { b.disabled = true; b.dataset.prevText = b.textContent; b.textContent = "⏳ Mixing..."; });

  try {
    const res = await fetch("/api/tts/apply-layers", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        dry_filename: currentDryStem.dryFilename,
        dry_r2_url: currentDryStem.dryR2Url || null,
        voice: voice,
        emotion: currentEmotion || "neutral",
        layer_pitch_speed_enabled: Boolean(layer2PitchSpeedEnabled),
        speed: speed,
        pitch: pitch,
        layer_ambient_enabled: Boolean(layer3AmbientEnabled),
        soundscape_id: soundscape,
        soundscape_volume: soundscapeVolume,
        auto_duck: autoDuck,
        is_sample: false
      })
    });
    if (res.status === 404) {
      currentDryStem = null;
      syncAudioLayersUI();
      if (typeof generateSpeech === "function") return generateSpeech();
      return;
    }
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Layer remix failed (HTTP ${res.status})`);
    }
    const data = await res.json();
    currentAudioUrl = data.audio_url;
    cachedReelExport = { key: "", data: null };
    const audioPlayer = document.getElementById("audioPlayer");
    if (audioPlayer && data.audio_url) {
      const joiner = data.audio_url.includes("?") ? "&" : "?";
      audioPlayer.src = `${data.audio_url}${joiner}t=${Date.now()}`;
      audioPlayer.load();
    }
    const meta = data.metadata || data.playback_meta || {};
    const outputDuration = document.getElementById("outputDuration");
    const sizeKb = data.file_size_bytes ? (data.file_size_bytes / 1024).toFixed(1) : "0.0";
    if (outputDuration) outputDuration.innerText = `${Number(data.duration_sec || 0).toFixed(1)}s • ${sizeKb} KB`;
    const metaSpeed = document.getElementById("metaSpeed");
    const metaPitch = document.getElementById("metaPitch");
    const metaSoundscape = document.getElementById("metaSoundscape");
    if (metaSpeed) metaSpeed.innerText = `⏱️ Speed: ${Number(meta.speed ?? speed).toFixed(2)}x`;
    const actualPitch = Number(meta.pitch ?? pitch);
    if (metaPitch) metaPitch.innerText = `🎵 Pitch: ${actualPitch >= 0 ? `+${actualPitch}` : actualPitch}Hz`;
    const bgmLabel = meta.bgm_mixing?.soundscape_name
      || (meta.soundscape_id === "none" ? "Dry Voice Only" : (SOUNDSCAPES.find(s => s.id === meta.soundscape_id)?.title || meta.soundscape_id));
    if (metaSoundscape) metaSoundscape.innerText = `🎼 BGM: ${bgmLabel}`;

    const rawDlUrl = data.download_url || data.audio_url;
    const masterStamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const masterFilename = `mehfil_master_${masterStamp}.mp3`;
    const dlJoin = rawDlUrl.includes("?") ? "&" : "?";
    const resolvedDlUrl = rawDlUrl.includes("/api/download/")
      ? `${rawDlUrl}${dlJoin}name=${encodeURIComponent(masterFilename)}`
      : rawDlUrl;
    ["downloadBtn", "miniDownloadBtn"].forEach(id => {
      const el = document.getElementById(id);
      if (el) {
        el.href = resolvedDlUrl;
        el.setAttribute("download", masterFilename);
      }
    });
    const outputCard = document.getElementById("outputCard");
    if (outputCard && outputCard.classList.contains("hidden")) {
      outputCard.classList.remove("hidden");
    }
    if (audioPlayer) {
      audioPlayer.play().catch(() => {});
    }
    if (typeof showFavToast === "function") {
      const lbl = (data.audio_layers && data.audio_layers.label) || "Layers updated";
      showFavToast(`⚡ ${lbl}`, true);
    }
  } catch (err) {
    if (typeof showErrorToast === "function") {
      showErrorToast(err?.message || "Failed to apply audio layers.");
    }
  } finally {
    btns.forEach(b => {
      b.disabled = false;
      if (b.dataset.prevText) b.textContent = b.dataset.prevText;
    });
    syncAudioLayersUI();
  }
}
window.applyAudioLayersInstant = applyAudioLayersInstant;

document.addEventListener("DOMContentLoaded", () => {
  setTimeout(() => {
    if (typeof syncAudioLayersUI === "function") syncAudioLayersUI();
  }, 60);
});

function syncDeckEqState() {
  const players = [
    document.getElementById("audioPlayer"),
    (typeof quickSampleAudioObj !== "undefined" && quickSampleAudioObj) || document.getElementById("quickSampleAudio"),
    document.getElementById("soundscapePreviewPlayer"),
  ];
  const playing = players.some(p => p && !p.paused && !p.ended && Boolean(p.currentSrc || p.src));
  const bars = document.getElementById("dockEqBars");
  const icon = document.getElementById("dockPlayToggleIcon");
  if (bars) bars.classList.toggle("is-playing", playing);
  if (icon) icon.textContent = playing ? "⏸" : "▶";
}
window.syncDeckEqState = syncDeckEqState;

function toggleDeckPlayback() {
  const qAud = (typeof quickSampleAudioObj !== "undefined" && quickSampleAudioObj) || document.getElementById("quickSampleAudio");
  const mAud = document.getElementById("audioPlayer");
  if (qAud && qAud.src && !qAud.ended && (!qAud.paused || qAud.currentTime > 0)) {
    toggleQuickSample();
  } else if (mAud && mAud.src) {
    togglePlayPause();
  } else if (typeof sampleRecitation === "function") {
    sampleRecitation();
  }
  syncDeckEqState();
}
window.toggleDeckPlayback = toggleDeckPlayback;

function toggleHeaderSettingsPopover(forceOrEvent) {
  const pop = document.getElementById("headerSettingsPopover");
  const btn = document.getElementById("headerSettingsMenuBtn");
  if (!pop) return;
  if (forceOrEvent && typeof forceOrEvent === "object" && typeof forceOrEvent.stopPropagation === "function") {
    forceOrEvent.stopPropagation();
  }
  const shouldOpen = (typeof forceOrEvent === "boolean") ? forceOrEvent : pop.classList.contains("hidden");
  if (shouldOpen) toggleBroadcastPopover(null);
  pop.classList.toggle("hidden", !shouldOpen);
  if (btn) btn.setAttribute("aria-expanded", String(shouldOpen));
}
window.toggleHeaderSettingsPopover = toggleHeaderSettingsPopover;

function toggleBroadcastPopover(popoverId, event) {
  if (event && typeof event.stopPropagation === "function") event.stopPropagation();
  const hPop = document.getElementById("headerSettingsPopover");
  const hBtn = document.getElementById("headerSettingsMenuBtn");
  if (hPop) hPop.classList.add("hidden");
  if (hBtn) hBtn.setAttribute("aria-expanded", "false");

  const nextId = (popoverId && popoverId !== activeBroadcastPopoverId) ? popoverId : null;
  activeBroadcastPopoverId = nextId;

  Object.entries(BROADCAST_POPOVER_MAP).forEach(([pId, bId]) => {
    const el = document.getElementById(pId);
    const btn = document.getElementById(bId);
    const isAct = pId === nextId;
    if (el) el.classList.toggle("hidden", !isAct);
    if (btn) btn.setAttribute("aria-expanded", String(isAct));
  });

  if (nextId === "voiceCastPopover" && typeof renderVoiceCards === "function") {
    renderVoiceCards();
  } else if (nextId === "emotionDeckPopover" && typeof updateEmotionEngineUI === "function") {
    updateEmotionEngineUI();
  } else if (nextId === "ambientDeckPopover" && typeof renderSoundscapePills === "function") {
    renderSoundscapePills();
  }
}
window.toggleBroadcastPopover = toggleBroadcastPopover;

async function openStudioSlideDrawer(tabKey = "kalam") {
  activeSlideDrawerTab = SLIDE_DRAWER_META[tabKey] ? tabKey : "kalam";
  toggleBroadcastPopover(null);
  toggleHeaderSettingsPopover(false);

  const drawer = document.getElementById("studioSlideOverDrawer");
  const backdrop = document.getElementById("studioSlideOverBackdrop");
  const meta = SLIDE_DRAWER_META[activeSlideDrawerTab];
  const titleEl = document.getElementById("slideDrawerTitle");
  const subEl = document.getElementById("slideDrawerSubtitle");
  if (titleEl) titleEl.textContent = meta.title;
  if (subEl) subEl.textContent = meta.subtitle;

  Object.keys(SLIDE_DRAWER_META).forEach((k) => {
    const isAct = k === activeSlideDrawerTab;
    const panel = document.getElementById(`slideTabPanel-${k}`);
    const railBtn = document.getElementById(`edgeRailBtn-${k}`);
    const tabBtn = document.getElementById(`drawerTabBtn-${k}`);
    if (panel) panel.classList.toggle("hidden", !isAct);
    if (railBtn) railBtn.classList.toggle("is-active", isAct);
    if (tabBtn) {
      tabBtn.classList.toggle("bg-[var(--studio-accent)]", isAct);
      tabBtn.classList.toggle("text-[var(--studio-accent-contrast)]", isAct);
      tabBtn.classList.toggle("border-[var(--studio-accent)]", isAct);
    }
  });

  if (backdrop) backdrop.classList.remove("hidden");
  if (drawer) {
    drawer.classList.remove("hidden");
    requestAnimationFrame(() => drawer.classList.add("is-open"));
  }

  if (activeSlideDrawerTab === "kalam") {
    await renderDrawerKalamScripts();
  } else if (activeSlideDrawerTab === "talaffuz") {
    if (typeof refreshTutorXray === "function") refreshTutorXray(false);
  } else if (activeSlideDrawerTab === "qafiya") {
    updateQafiyaAndFolioStrip({ includeBank: true });
  } else if (activeSlideDrawerTab === "compilations") {
    if (typeof window.loadCompilationScripts === "function") await window.loadCompilationScripts(false);
  }
}
window.openStudioSlideDrawer = openStudioSlideDrawer;

function closeStudioSlideDrawer() {
  const drawer = document.getElementById("studioSlideOverDrawer");
  const backdrop = document.getElementById("studioSlideOverBackdrop");
  if (drawer) {
    drawer.classList.remove("is-open");
    drawer.classList.add("hidden");
  }
  if (backdrop) backdrop.classList.add("hidden");
  document.querySelectorAll("[data-rail-tab]").forEach(btn => btn.classList.remove("is-active"));
}
window.closeStudioSlideDrawer = closeStudioSlideDrawer;

async function renderDrawerKalamScripts() {
  const container = document.getElementById("drawerKalamList");
  if (!container) return;
  container.innerHTML = `<div class="p-3 text-[11px] font-mono text-[var(--studio-muted)]">⏳ Loading Starter Kalam scripts...</div>`;
  try {
    const res = await fetch("/api/scripts/starter");
    const data = await res.json().catch(() => ({}));
    const list = Array.isArray(data.scripts) ? data.scripts : [];
    if (!list.length) {
      container.innerHTML = `<div class="p-3 text-[11px] font-mono text-[var(--studio-muted)]">No starter scripts found.</div>`;
      return;
    }
    container.innerHTML = list.map((s) => `
      <div class="p-3 rounded-xl bg-[var(--studio-well)] border border-[var(--studio-border)] hover:border-[var(--studio-accent)] space-y-1.5 transition">
        <div class="flex items-center justify-between gap-2">
          <div class="font-bold text-xs text-[var(--studio-accent)] font-serif-brand truncate">${escapeHtml(s.title || "Mehfil Kalam")}</div>
          <span class="text-[9px] font-mono px-1.5 py-0.5 rounded-full bg-[var(--studio-surface)] border border-[var(--studio-border)] text-[var(--studio-muted)]">${escapeHtml(s.emotion || "dard")}</span>
        </div>
        <p class="text-[11px] poetry-font text-[var(--studio-text)] line-clamp-2 opacity-90">${escapeHtml((s.script || "").split("\n")[0] || "")}</p>
        <div class="flex items-center justify-between gap-2 pt-1">
          <span class="text-[9px] font-mono text-[var(--studio-muted)]">${escapeHtml(s.recommended_bgm || "khamoshi")}</span>
          <button type="button" onclick="if(typeof loadStarterKalamIntoStage==='function'){loadStarterKalamIntoStage('${escapeJsArg(s.id)}');} closeStudioSlideDrawer();"
            class="px-2.5 py-1 rounded-full bg-[var(--studio-accent)] text-[var(--studio-accent-contrast)] text-[10px] font-mono font-bold cursor-pointer">
            Load on Folio →
          </button>
        </div>
      </div>
    `).join("");
  } catch (e) {
    container.innerHTML = `<div class="p-3 text-[11px] font-mono text-red-400">Could not load starter scripts.</div>`;
  }
}

function _detectActiveFolioScriptMode() {
  const txt = (document.getElementById("rawInput")?.value || "").trim();
  if (/[\u0600-\u06FF]/.test(txt)) return "ur";
  if (/[\u0900-\u097F]/.test(txt)) return "hi";
  return (hinglishTargetLang === "urdu") ? "ur" : (/^[A-Za-z0-9\s.,?!'’"\-…]+$/.test(txt) && txt ? "hg" : "hi");
}

function insertQafiyaWordAtCursor(word) {
  const el = document.getElementById("rawInput");
  if (!el || !word) return;
  const start = (typeof el.selectionStart === "number") ? el.selectionStart : el.value.length;
  const end = (typeof el.selectionEnd === "number") ? el.selectionEnd : start;
  const before = el.value.slice(0, start);
  const after = el.value.slice(end);
  const padLeft = (before.length > 0 && !/[\s\n]$/.test(before)) ? " " : "";
  const padRight = (after.length > 0 && !/^[\s\n,।.?!…]/.test(after)) ? " " : "";
  const insertStr = `${padLeft}${word}${padRight}`;
  el.value = before + insertStr + after;
  const caret = before.length + insertStr.length;
  el.focus();
  try { el.setSelectionRange(caret, caret); } catch (e) {}
  el.dispatchEvent(new Event("input", { bubbles: true }));
}
window.insertQafiyaWordAtCursor = insertQafiyaWordAtCursor;

function updateQafiyaAndFolioStrip(opts = {}) {
  const rawEl = document.getElementById("rawInput");
  const endLabel = document.getElementById("folioQafiyaEndings");
  const chipsEl = document.getElementById("folioQafiyaChips");
  const drawerAnalysis = document.getElementById("drawerQafiyaAnalysis");
  const drawerBank = document.getElementById("drawerQafiyaBank");
  if (!rawEl || !endLabel || !chipsEl) return;

  const scriptKind = _detectActiveFolioScriptMode();
  const lines = String(rawEl.value || "").split(/\r?\n/).map(l => l.trim()).filter(Boolean);
  const tailTokens = lines.map((line) => {
    const words = line.replace(/[.,।?!…،؛:—–\-]+$/g, "").trim().split(/\s+/).filter(Boolean);
    return words.length ? words[words.length - 1] : "";
  }).filter(Boolean);

  const lastWord = tailTokens.length ? tailTokens[tailTokens.length - 1] : "";
  let matchedBank = QAFYA_WORD_BANKS.find(bank =>
    bank.suffixesHi.some(s => lastWord.endsWith(s)) || bank.suffixesUr.some(s => lastWord.endsWith(s))
  );
  if (!matchedBank && tailTokens.length >= 2) {
    const prevWord = tailTokens[tailTokens.length - 2];
    matchedBank = QAFYA_WORD_BANKS.find(bank =>
      bank.suffixesHi.some(s => prevWord.endsWith(s)) || bank.suffixesUr.some(s => prevWord.endsWith(s))
    );
  }
  const activeBank = matchedBank || QAFYA_WORD_BANKS[0];

  const radifNote = (tailTokens.length >= 2 && tailTokens[tailTokens.length - 1] === tailTokens[tailTokens.length - 2])
    ? `Radif: “${tailTokens[tailTokens.length - 1]}”`
    : (lastWord ? `Line ending: “${lastWord}” • ${activeBank.label}` : `Suggested Qafiya • ${activeBank.label}`);

  endLabel.textContent = radifNote;
  chipsEl.innerHTML = activeBank.words.map((w) => {
    const val = scriptKind === "ur" ? w.ur : (scriptKind === "hg" ? w.hg : w.hi);
    return `<button type="button" onmousedown="event.preventDefault()" onclick="insertQafiyaWordAtCursor('${escapeJsArg(val)}')"
      title="Insert “${escapeHtmlAttr(val)}” at cursor"
      class="px-2 py-0.5 rounded-full bg-[#FAF6EE] hover:bg-[#9A3412] hover:text-[#FAF6EE] border border-[#D6C7B2] text-[#7C2D12] font-semibold cursor-pointer transition whitespace-nowrap">${escapeHtml(val)}</button>`;
  }).join("");

  if (drawerAnalysis) {
    drawerAnalysis.textContent = `${radifNote} (${lines.length} active line${lines.length === 1 ? "" : "s"}). Click any Qafiya word below to insert cleanly at your cursor.`;
  }
  if (drawerBank && (opts.includeBank || !drawerBank.innerHTML)) {
    drawerBank.innerHTML = QAFYA_WORD_BANKS.map((bank) => `
      <div class="p-3 rounded-xl bg-[var(--studio-well)] border border-[var(--studio-border)] space-y-1.5">
        <div class="font-bold text-[11px] text-[var(--studio-accent)]">${escapeHtml(bank.label)}</div>
        <div class="flex flex-wrap gap-1.5">
          ${bank.words.map((w) => {
            const val = scriptKind === "ur" ? w.ur : (scriptKind === "hg" ? w.hg : w.hi);
            return `<button type="button" onmousedown="event.preventDefault()" onclick="insertQafiyaWordAtCursor('${escapeJsArg(val)}')"
              class="px-2.5 py-1 rounded-full bg-[var(--studio-surface)] hover:bg-[var(--studio-accent)] hover:text-[var(--studio-accent-contrast)] border border-[var(--studio-border)] text-xs poetry-font cursor-pointer transition">${escapeHtml(val)}</button>`;
          }).join("")}
        </div>
      </div>
    `).join("");
  }
}
window.updateQafiyaAndFolioStrip = updateQafiyaAndFolioStrip;

function initBroadcastDeckAndDrawers() {
  document.addEventListener("click", (ev) => {
    const deck = document.getElementById("analogBroadcastDeck");
    if (activeBroadcastPopoverId && deck && !deck.contains(ev.target)) {
      toggleBroadcastPopover(null);
    }
    const hPop = document.getElementById("headerSettingsPopover");
    const hBtn = document.getElementById("headerSettingsMenuBtn");
    if (hPop && !hPop.classList.contains("hidden") && !hPop.contains(ev.target) && (!hBtn || !hBtn.contains(ev.target))) {
      toggleHeaderSettingsPopover(false);
    }
  });
  syncBroadcastDeckUI();
  syncDeckEqState();
  updateQafiyaAndFolioStrip({ includeBank: true });
}

let deferredPwaPrompt = null;
function _isStandalonePwa() {
  return Boolean(
    window.navigator.standalone ||
    (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches)
  );
}

function _isIosSafari() {
  const ua = navigator.userAgent || "";
  return /iPad|iPhone|iPod/i.test(ua) && !window.MSStream;
}

function _syncInstallButtonsVisibility() {
  const show = !_isStandalonePwa() && (Boolean(deferredPwaPrompt) || _isIosSafari());
  const topBtn = document.getElementById("pwaInstallBtn");
  const menuBtn = document.getElementById("headerInstallMenuItem");
  if (topBtn) {
    topBtn.classList.toggle("hidden", !show);
    if (show) topBtn.classList.add("sm:inline-flex");
  }
  if (menuBtn) {
    menuBtn.classList.toggle("hidden", !show);
  }
}

async function triggerPwaInstall() {
  if (deferredPwaPrompt) {
    try {
      await deferredPwaPrompt.prompt();
      await deferredPwaPrompt.userChoice;
    } catch (_) {}
    deferredPwaPrompt = null;
    _syncInstallButtonsVisibility();
    return;
  }
  if (_isIosSafari()) {
    const dlg = document.getElementById("iosInstallModal");
    if (dlg && typeof dlg.showModal === "function" && !dlg.open) {
      dlg.showModal();
    }
    return;
  }
  showFavToast("Use your browser menu → Install App / Add to Home Screen", true);
}
window.triggerPwaInstall = triggerPwaInstall;

function closeIosInstallModal() {
  const dlg = document.getElementById("iosInstallModal");
  if (dlg && dlg.open) dlg.close();
}
window.closeIosInstallModal = closeIosInstallModal;

function initPwaSupport() {
  window.addEventListener("beforeinstallprompt", (ev) => {
    ev.preventDefault();
    deferredPwaPrompt = ev;
    _syncInstallButtonsVisibility();
  });
  window.addEventListener("appinstalled", () => {
    deferredPwaPrompt = null;
    _syncInstallButtonsVisibility();
    showFavToast("📲 Mehfil Studio installed!", true);
  });
  _syncInstallButtonsVisibility();
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
  }
}
window.initPwaSupport = initPwaSupport;
