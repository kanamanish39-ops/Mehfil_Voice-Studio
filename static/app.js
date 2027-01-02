// Mehfil Voice Studio Frontend Logic v5.0
// Akashvani ’78 Vintage Radio & Vinyl Broadcast Console Interface
// Features: Persistent 3-Pillar Favorites (★), Auto-Ducking, Urdu Talaffuz, Self-Tuning Cadence

const SAMPLES = {
  dard: `ख़ामोशी में भी इक ग़ज़ल छिपी होती है,
मगर दर्द-दिल से शबे-ग़म सजी होती है।`,

  ishq: `तेरे ख़्वाबों की ख़ामोशी में, हम खो से गए,
तेरी आँखों की एक नज़र पर, हम फ़ना हो गए...

ना शिकायत रही ज़माने से, ना कोई मलाल है,
दिल के हर कोने में बस, तेरा ही ख़याल है।`,

  hinglish: `khamoshi mein bhi ek ghazal chhupi hoti hai,
magar dard-e-dil se shab-e-gham saji hoti hai...

saath chhootna to ek dastoor hai,
par akele rehna kiska ghuroor hai?`
};

// Strict allowlist map for `/studio?sample=...` deep-links from `/` (never inject raw URL text)
const MEHFIL_SAMPLE_PRESETS = Object.freeze({
  "nuqta-ghazal": {
    mode: "poem",
    text: `ख़ामोशी में भी इक ग़ज़ल छिपी होती है,\nमगर दर्द-ए-दिल से शब-ए-ग़म सजी होती है।`,
  },
  "hinglish-couplet": {
    mode: "poem",
    text: `khamoshi mein bhi ek ghazal chhupi hoti hai,\nmagar dard-e-dil se shab-e-gham saji hoti hai...`,
  },
  "hindi-story": {
    mode: "story",
    text: `बारिश की उस शाम, खिड़की के पास रखी पुरानी किताब खुल गई...\n"कुछ कहानियाँ वक़्त के साथ और गहरी हो जाती हैं।"`,
  },
});

const SEEDED_MEHFIL_DRAFTS = [
  {
    id: "seed-1",
    title: "ख़ामोशी में भी इक ग़ज़ल...",
    text: "ख़ामोशी में भी इक ग़ज़ल छिपी होती है,\nमगर दर्द-दिल से शबे-ग़म सजी होती है।",
    minsAgo: 5
  },
  {
    id: "seed-2",
    title: "तेरी याद का मौसम आज...",
    text: "तेरी याद का मौसम आज फिर लौट आया है,\nतन्हाई के आँगन में एक दीप जल आया है।",
    minsAgo: 17
  },
  {
    id: "seed-3",
    title: "दिल की वीरानी में फिर...",
    text: "दिल की वीरानी में फिर से कोई नक़्श उभरा है,\nख़ामोश लबों पर आज फिर तेरा नाम ठहरा है।",
    minsAgo: 41
  },
  {
    id: "seed-4",
    title: "khamoshi mein bhi ek ghazal...",
    text: "khamoshi mein bhi ek ghazal chhupi hoti hai,\nmagar dard-e-dil se shab-e-gham saji hoti hai.",
    minsAgo: 60
  }
];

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

function safeStorageRemove(key) {
  memoryStorageFallback.delete(key);
  try {
    const st = window.localStorage;
    if (st && typeof st.removeItem === "function") {
      st.removeItem(key);
      return true;
    }
  } catch {}
  return false;
}

// Unified Tab-Scoped Session Lifecycle & Fresh-Start Wipe (Option 1: Reload keeps login; Tab Close -> New Tab starts fresh)
const MehfilTabSession = (() => {
  const TAB_ALIVE_KEY = "mehfil_tab_alive";
  const OAUTH_IN_PROGRESS_KEY = "mehfil_oauth_in_progress";
  // Documented user/session/draft/auth keys cleared on fresh-tab boot and explicit Sign Out.
  // Preserves only non-sensitive display/PWA keys (mehfil_theme, mehfil_ui_lang, pwa dismiss flags).
  const USER_SESSION_STORAGE_KEYS = [
    "mehfil_raw_script",
    "mehfil_recent_drafts",
    "mehfil_intro_story_text",
    "mehfil_custom_bg_dataurl",
    "mehfil_post_theme",
    "mehfil_custom_overlay",
    "mehfil_poet_handle",
    "mehfil_engine_mode",
    "mehfil_studio_voice_id",
    "mehfil_studio_fav_voices",
    "mehfil_studio_gender_filter",
    "mehfil_user_preferences_v1",
    "mehfil_studio_favorites_v1",
    "mehfil_creator_branding_v1",
    "mehfil_top3_reel_tags_v1",
    "mehfil_cover_sync_mode_v1",
    "mehfil_lexicon_hash",
    "mehfil_dict_synced_entries_v1",
    "mehfil_cross_sync_lexicon_v1",
    "mehfil_fav_voices",
    "mehfil_pinned_voices",
    "mehfil_fav_bgms",
    "mehfil_pitch_hz",
    "mehfil_tempo",
    "mehfil_auto_match_tempo",
    "mehfil_pause_preset",
    "mehfil_content_mode",
    "mehfil_hinglish_target",
  ];

  let _skipDraftSave = false;

  function canUseSessionStorage() {
    try {
      const ss = window.sessionStorage;
      if (!ss || typeof ss.getItem !== "function" || typeof ss.setItem !== "function") return false;
      ss.getItem(TAB_ALIVE_KEY);
      return true;
    } catch {
      return false;
    }
  }

  function safeSessionGet(key) {
    try {
      const ss = window.sessionStorage;
      return ss && typeof ss.getItem === "function" ? ss.getItem(key) : null;
    } catch {
      return null;
    }
  }

  function safeSessionSet(key, val) {
    try {
      const ss = window.sessionStorage;
      if (ss && typeof ss.setItem === "function") {
        ss.setItem(key, String(val ?? ""));
        return true;
      }
    } catch {}
    return false;
  }

  function safeSessionRemove(key) {
    try {
      const ss = window.sessionStorage;
      if (ss && typeof ss.removeItem === "function") {
        ss.removeItem(key);
        return true;
      }
    } catch {}
    return false;
  }

  function isOAuthCallbackReturn() {
    try {
      const sp = new URLSearchParams(window.location.search || "");
      return (
        sp.has("ig_connected") ||
        sp.has("ig_login") ||
        sp.has("ig_error") ||
        sp.has("ig_auth_error") ||
        sp.has("yt_connected") ||
        sp.has("yt_error")
      );
    } catch {
      return false;
    }
  }

  function setOAuthInProgress(active) {
    if (active) safeSessionSet(OAUTH_IN_PROGRESS_KEY, "1");
    else safeSessionRemove(OAUTH_IN_PROGRESS_KEY);
  }

  function isOAuthInProgress() {
    return safeSessionGet(OAUTH_IN_PROGRESS_KEY) === "1";
  }

  function clearUserLocalStorageKeys() {
    for (const k of USER_SESSION_STORAGE_KEYS) {
      safeStorageRemove(k);
    }
  }

  async function clearUserClientCaches() {
    try {
      if (window.MehfilPWA && typeof window.MehfilPWA.clearRuntimeCache === "function") {
        await window.MehfilPWA.clearRuntimeCache();
      } else if (typeof window !== "undefined" && window.caches && typeof window.caches.keys === "function") {
        const keys = await window.caches.keys();
        await Promise.all(keys.map((k) => window.caches.delete(k)));
      }
    } catch {}
    try {
      if (typeof window !== "undefined" && window.indexedDB && typeof window.indexedDB.deleteDatabase === "function") {
        window.indexedDB.deleteDatabase("mehfilInstaPostDraft_v1");
      }
    } catch {}
  }

  function clearComposerUi() {
    try {
      if (window.MehfilAudioBus && typeof window.MehfilAudioBus.stopAll === "function") {
        window.MehfilAudioBus.stopAll("fresh_start");
      }
    } catch {}
    try {
      if (typeof window.invalidateMehfilAudioPreviewCache === "function") {
        window.invalidateMehfilAudioPreviewCache();
      }
    } catch {}
    window.__mehfilActiveAudio = null;
    ["audioPlayer", "mainVerseAudioPlayer"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        try { el.pause(); } catch {}
        el.removeAttribute("src");
        try { el.load(); } catch {}
      }
    });
    const rawEl = document.getElementById("rawInput");
    if (rawEl) rawEl.value = "";
    const introEl = document.getElementById("introStoryInput");
    if (introEl) introEl.value = "";
    ["quickSampleBar", "statusMessage", "ownerSpokenInspector"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        el.classList.add("hidden");
        if (id === "ownerSpokenInspector") el.removeAttribute("open");
      }
    });
  }

  function performFreshStartReset({ clearComposer = true, callLogout = true } = {}) {
    _skipDraftSave = Boolean(clearComposer);
    clearUserLocalStorageKeys();
    const cacheTask = clearUserClientCaches();
    if (clearComposer) {
      clearComposerUi();
    }
    let logoutTask = Promise.resolve(true);
    if (callLogout && typeof fetch === "function") {
      logoutTask = fetch("/api/auth/logout", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "X-Requested-With": "XMLHttpRequest" },
      })
        .then(() => true)
        .catch(() => false);
    }
    const combined = Promise.allSettled([logoutTask, cacheTask]);
    window.__mehfilPendingLogoutPromise = combined;
    return combined;
  }

  function markEdited() {
    _skipDraftSave = false;
  }

  function shouldSkipDraftSave() {
    return _skipDraftSave;
  }

  const hasSS = canUseSessionStorage();
  const prevTabAlive = hasSS ? safeSessionGet(TAB_ALIVE_KEY) === "1" : true;
  const prevOauthPending = hasSS ? isOAuthInProgress() : false;
  const oauthReturn = isOAuthCallbackReturn();

  if (hasSS) {
    safeSessionSet(TAB_ALIVE_KEY, "1");
    if (prevOauthPending || oauthReturn) {
      safeSessionRemove(OAUTH_IN_PROGRESS_KEY);
    }
  }

  const isFreshTabStart = Boolean(hasSS && !prevTabAlive && !prevOauthPending && !oauthReturn);
  window.__mehfilFreshTabStart = isFreshTabStart;
  if (isFreshTabStart) {
    performFreshStartReset({ clearComposer: false, callLogout: true });
  }

  return {
    USER_SESSION_STORAGE_KEYS,
    isFreshTabStart,
    setOAuthInProgress,
    isOAuthInProgress,
    clearUserLocalStorageKeys,
    clearUserClientCaches,
    clearComposerUi,
    performFreshStartReset,
    markEdited,
    shouldSkipDraftSave,
  };
})();
window.MehfilTabSession = MehfilTabSession;

// Global UI & Config Options

const SOUNDSCAPES = [
  { id: "khamoshi", icon: "🌫️", title: "khamoshi", subtitle: "khamoshi" },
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
let selectedVoiceId = "hi-IN-MadhurNeural"; // Default to Madhur
let _sampleSynthesisAbort = null;
let _mainSynthesisAbort = null;

function setSynthesisStopBtnVisible(scope, active) {
  if (scope === "all" || scope === "sample") {
    const sBtn = document.getElementById("sampleStopBtn");
    if (sBtn) {
      sBtn.hidden = !active;
      sBtn.classList.toggle("hidden", !active);
    }
  }
  if (scope === "all" || scope === "main") {
    const gBtn = document.getElementById("generateStopBtn");
    if (gBtn) {
      gBtn.hidden = !active;
      gBtn.classList.toggle("hidden", !active);
    }
  }
}

function cancelActiveSynthesis(scope = "all") {
  const hadSample = Boolean(_sampleSynthesisAbort);
  const hadMain = Boolean(_mainSynthesisAbort);
  abortPendingAudioFetches(scope);
  setSynthesisStopBtnVisible(scope, false);

  if (scope === "all" || scope === "sample") {
    const sampleBtn = document.getElementById("sampleBtn");
    const sampleSpinner = document.getElementById("sampleSpinner");
    const sampleIcon = document.getElementById("sampleBtnIcon");
    const sampleText = document.getElementById("sampleBtnText");
    if (sampleBtn) sampleBtn.disabled = false;
    if (sampleSpinner) sampleSpinner.classList.add("hidden");
    if (sampleIcon) sampleIcon.classList.remove("hidden");
    if (sampleText) sampleText.innerText = typeof tUi === "function" ? tUi("sampleBtn") : "Give Voice to Verse";
    if (hadSample && typeof showFavToast === "function") {
      showFavToast("Voice preview cancelled.", true);
    }
  }

  if (scope === "all" || scope === "main") {
    const generateBtn = document.getElementById("generateBtn");
    const spinner = document.getElementById("generateSpinner");
    const btnText = document.getElementById("generateBtnText");
    const statusMsg = document.getElementById("statusMessage");
    const audioPlayerEl = document.getElementById("audioPlayer");
    if (audioPlayerEl) {
      const curAttr = String(audioPlayerEl.getAttribute("src") || "").trim();
      const curSrc = String(audioPlayerEl.currentSrc || "").trim();
      if (curAttr === _SILENT_WAV_DATA_URI || curSrc === _SILENT_WAV_DATA_URI) {
        try { audioPlayerEl.pause(); } catch {}
        audioPlayerEl.removeAttribute("src");
        try { audioPlayerEl.load(); } catch {}
      }
    }
    if (generateBtn) generateBtn.disabled = false;
    if (spinner) spinner.classList.add("hidden");
    if (btnText && typeof tUi === "function") btnText.innerText = tUi("reciteMasterBtn");
    if (hadMain && statusMsg) {
      statusMsg.classList.remove("hidden");
      statusMsg.innerText = "⏹ Synthesis cancelled — ready when you are.";
    }
    if (typeof syncStudioWizardUi === "function") syncStudioWizardUi();
  }
}

function abortPendingAudioFetches(scope = "all") {
  if (scope === "all" || scope === "sample") {
    if (_sampleSynthesisAbort) {
      try { _sampleSynthesisAbort.abort(); } catch {}
      _sampleSynthesisAbort = null;
    }
    setSynthesisStopBtnVisible("sample", false);
  }
  if (scope === "all" || scope === "main") {
    if (_mainSynthesisAbort) {
      try { _mainSynthesisAbort.abort(); } catch {}
      _mainSynthesisAbort = null;
    }
    setSynthesisStopBtnVisible("main", false);
  }
}
let activeVoiceFilter = "all";
let activeVoiceSearch = "";
let currentAudioUrl = "";
let currentAudioR2Url = "";
let currentAudioExpectedDuration = 0;
let currentRecitedText = "";
window.getActiveRecitedAudioUrl = () => currentAudioUrl || "";
window.getActiveRecitedAudioR2Url = () => currentAudioR2Url || "";
let currentRecitedScriptMode = "hindi";
let currentUiLang = "hi"; // 'en' | 'hi'

// Bilingual UI Copy / Microcopy Dictionary (English + Hindi)
const UI_COPY = {
  en: {
    brandTagline: "Voice to Verse (V2V) • Hindi, Urdu & Hinglish Studio",
    navStudio: "Studio",
    navSaved: "Saved",
    quickTemplatesLabel: "Quick Templates",
    templateHinglish: "🔤 Hinglish",
    templateGhazal: "🕯️ Ghazal",
    syncingLabel: "⚡ Syncing...",
    favShort: "★ Fav",
    clearBtn: "Clear",
    hinglishInputTitle: "Hinglish Input",
    hinglishAutoConvert: "Auto-Converting Live",
    rawInputPlaceholder: "Write or paste your shayari in Hindi, Urdu, or Roman Hinglish (e.g. khamoshi mein bhi ek ghazal chhupi hoti hai)...",
    sampleBtn: "Give Voice to Verse",
    samplingBtn: "Combining & Reciting...",
    reciteMasterBtn: "🎙️ Recite & Master",
    generatingMasterBtn: "Mastering Recitation...",
    rightPanelTitle: "Voice & Delivery",
    voiceLabel: "Voice",
    addMyVoiceShort: "+ Add My Voice",
    exploreAllVoices: "Explore all voices →",
    readyToRecite: "Ready to recite",
    autoMatchTempoLabel: "Auto-match",
    tempoLabel: "Tempo (Speed)",
    pitchLabel: "🎵 Pitch (Voice Tone)",
    accPauseBgmTitle: "Pauses & Soundscape",
    resetDefaultsBtn: "↺ Reset defaults",
    pauseLabel: "Waqfa:",
    pauseTight: "Tight",
    pauseNormal: "Normal",
    pauseDeep: "Deep",
    bgmSectionLabel: "Ambient Soundscape (BGM)",
    testBgmBtn: "Test BGM",
    autoDuckLabel: "⚡ Duck -6dB",
    bgmLevelLabel: "BGM Level",
    voicesGalleryTitle: "🎙️ Studio Voices Roster",
    addYourVoiceBtn: "+ Add Your Voice",
    syncBtn: "Sync",
    backToStudioBtn: "← Back to Studio",
    voiceSearchPlaceholder: "Search Kavya, Swara, Madhur, Agastya, Jay, Urdu, Hinglish...",
    filterGenderLabel: "Gender:",
    filterLangLabel: "Lang:",
    filterAll: "All",
    filterMale: "Male",
    filterFemale: "Female",
    filterHindi: "Hindi",
    filterUrdu: "Urdu",
    filterHinglish: "Hinglish",
    stageModalTitle: "🎙️ Master Recitation Stage (Ready)",
    favoritesDialogTitle: "Saved Studio Favorites",
    favoritesDialogDesc: "Save up to 2 custom Studio Presets (Voice, Pitch, Speed & BGM) and switch in 1 click.",
    saveCurrentFavBtn: "+ Save Current",
    resetStudioFavBtn: "↺ Reset",
    clearAllBtn: "Clear Saved",
    applyTopPicksBtn: "Apply Top Picks",
    closeBtn: "Close",
    hinglishIdleBadge: "Hinglish → हिंदी / اردو",
    hinglishHindiActive: "Hinglish → Hindi Active",
    hinglishUrduActive: "Hinglish → Urdu Active",
    hinglishModeActive: "Hinglish Mode Active",
    syncedVoicesPrefix: "Synced •",
    voicesUnit: "Voices",
    myPicksPrefix: "My Picks",
    favsPrefix: "Favs",
    hinglishToast: "Hinglish → Hindi & Urdu live conversion active!",
    langSwitchedToast: "Interface switched to English"
  },
  hi: {
    brandTagline: "Voice to Verse (V2V) • हिंदी, उर्दू व हिंग्लिश स्टूडियो",
    navStudio: "स्टूडियो",
    navSaved: "सहेजे गए",
    quickTemplatesLabel: "त्वरित नमूने",
    templateHinglish: "🔤 हिंग्लिश",
    templateGhazal: "🕯️ ग़ज़ल",
    syncingLabel: "⚡ सिंक हो रहा है...",
    favShort: "★ पसंदीदा",
    clearBtn: "साफ़ करें",
    hinglishInputTitle: "हिंग्लिश लेखन",
    hinglishAutoConvert: "लाइव रूपांतरण चालू",
    rawInputPlaceholder: "अपनी शायरी यहाँ लिखें या हिंग्लिश टाइप करें (जैसे: khamoshi mein bhi ek ghazal chhupi hoti hai)...",
    sampleBtn: "शायरी को आवाज़ दें",
    samplingBtn: "कहानी व शायरी तैयार हो रही है...",
    reciteMasterBtn: "🎙️ सस्वर पाठ व मास्टर बनाएँ",
    generatingMasterBtn: "मास्टर पाठ तैयार हो रहा है...",
    rightPanelTitle: "आवाज़ और अंदाज़",
    voiceLabel: "Voice",
    addMyVoiceShort: "+ मेरी आवाज़",
    exploreAllVoices: "सभी आवाज़ें देखें →",
    readyToRecite: "पाठ के लिए तैयार",
    autoMatchTempoLabel: "ऑटो-मैच",
    tempoLabel: "गति (Tempo)",
    pitchLabel: "🎵 स्वर-पिच (Pitch)",
    accPauseBgmTitle: "ठहराव (Pause) व संगीत",
    resetDefaultsBtn: "↺ डिफ़ॉल्ट रीसेट",
    pauseLabel: "ठहराव:",
    pauseTight: "संक्षिप्त",
    pauseNormal: "संतुलित",
    pauseDeep: "गहरा",
    bgmSectionLabel: "संगीत वातावरण (BGM)",
    testBgmBtn: "संगीत सुनें",
    autoDuckLabel: "⚡ ऑटो-डक -6dB",
    bgmLevelLabel: "संगीत स्तर",
    voicesGalleryTitle: "🎙️ स्टूडियो आवाज़ें चुनें",
    addYourVoiceBtn: "+ अपनी आवाज़ जोड़ें",
    syncBtn: "सिंक",
    backToStudioBtn: "← स्टूडियो पर लौटें",
    voiceSearchPlaceholder: "काव्या, स्वरा, मधुर, अगस्त्य, जय, उर्दू, हिंग्लिश खोजें...",
    filterGenderLabel: "लिंग:",
    filterLangLabel: "भाषा:",
    filterAll: "सभी",
    filterMale: "पुरुष",
    filterFemale: "महिला",
    filterHindi: "हिंदी",
    filterUrdu: "उर्दू",
    filterHinglish: "हिंग्लिश",
    stageModalTitle: "🎙️ सस्वर पाठ मंच (शायरी तैयार है)",
    favoritesDialogTitle: "सहेजे गए पसंदीदा",
    favoritesDialogDesc: "अधिकतम 2 कस्टम स्टूडियो प्रीसेट (Voice, पिच, गति व BGM) सहेजें और 1 क्लिक में बदलें।",
    saveCurrentFavBtn: "+ वर्तमान सहेजें",
    resetStudioFavBtn: "↺ रीसेट",
    clearAllBtn: "सहेजे हटाएँ",
    applyTopPicksBtn: "पसंदीदा लागू करें",
    closeBtn: "बंद करें",
    hinglishIdleBadge: "हिंग्लिश → हिंदी / اردو",
    hinglishHindiActive: "हिंग्लिश → हिंदी सक्रिय",
    hinglishUrduActive: "हिंग्लिश → उर्दू सक्रिय",
    hinglishModeActive: "हिंग्लिश मोड सक्रिय",
    syncedVoicesPrefix: "सिंक •",
    voicesUnit: "आवाज़ें",
    myPicksPrefix: "मेरी पसंद",
    favsPrefix: "पसंदीदा",
    hinglishToast: "हिंग्लिश → हिंदी व उर्दू लाइव रूपांतरण चालू!",
    langSwitchedToast: "इंटरफ़ेस भाषा हिंदी में बदल दी गई"
  }
};

function tUi(key) {
  const pack = UI_COPY[currentUiLang] || UI_COPY.hi;
  return pack[key] || UI_COPY.en[key] || key;
}

function initUiLanguage() {
  let saved = "hi";
  try {
    const stored = safeStorageGet("mehfil_ui_lang");
    if (stored === "en" || stored === "hi") saved = stored;
  } catch (e) {}
  setUiLanguage(saved, { silent: true });
}

function setUiLanguage(lang, opts = {}) {
  const safeLang = (lang === "en") ? "en" : "hi";
  currentUiLang = safeLang;
  try {
    safeStorageSet("mehfil_ui_lang", safeLang);
  } catch (e) {}

  document.documentElement.lang = safeLang;

  const btnEn = document.getElementById("uiLangBtnEn");
  const btnHi = document.getElementById("uiLangBtnHi");
  if (btnEn) {
    btnEn.classList.toggle("is-active", safeLang === "en");
    btnEn.setAttribute("aria-pressed", safeLang === "en" ? "true" : "false");
  }
  if (btnHi) {
    btnHi.classList.toggle("is-active", safeLang === "hi");
    btnHi.setAttribute("aria-pressed", safeLang === "hi" ? "true" : "false");
  }

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (key) el.textContent = tUi(key);
  });
  const vLabel = document.getElementById("voiceLabelEl");
  if (vLabel) {
    vLabel.textContent = "Voice";
  }

  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key) el.setAttribute("placeholder", tUi(key));
  });

  // Sync dynamic counters & badges
  updateHinglishTargetUI();
  updateVoiceFilterButtonsUI();
  updateFavoritesBadges();
  updatePitchDeliveryUI();

  const vcBadge = document.getElementById("voiceCountBadge");
  if (vcBadge && Array.isArray(allVoices) && allVoices.length > 0) {
    vcBadge.innerText = `${tUi("syncedVoicesPrefix")} ${allVoices.length} ${tUi("voicesUnit")}`;
  }

  const favSoundLabel = document.getElementById("soundscapeFavFilterLabel");
  if (favSoundLabel) {
    favSoundLabel.innerText = `${tUi("favsPrefix")} (${mehfil_fav_bgms.length})`;
  }

  if (typeof _syncComposerMiniPlayer === "function") _syncComposerMiniPlayer();

  if (!opts.silent) {
    showFavToast(tUi("langSwitchedToast"), true);
  }
}

// Social Post & Reel Canvas State
let postTheme = "parchment";           // 'parchment' | 'midnight' | 'mehfil' | 'custom'
let postCustomOverlay = "dark";        // 'dark' | 'parchment'
let postCustomBgDataUrl = "";
let postCustomBgImage = null;
let poetHandle = "";
let cachedReelExport = { key: "", data: null };
let reelExportReqSeq = 0;
let introStoryAbortController = null;
let introStoryReqSeq = 0;

// Sanitize stale browser localStorage keys on startup
function sanitizeLocalStorage() {
  try {
    const validBgms = new Set([
      "khamoshi", "rain-and-tears", "real_shayari", "sad_piano",
      "sad-lofi", "when-it-rains", "acoustic_guitar", "mehfil_piano",
      "sitar_tanpura", "none"
    ]);

    const voiceMigrationMap = {
      "dhruv": "dhruv-indian-narrator",
      "dhruv-narrator": "dhruv-indian-narrator",
      "kabir": "kabir-dramatic-narrator",
      "kabir-dramatic": "kabir-dramatic-narrator",
      "ur-PK-AsadNeural": "kabir-dramatic-narrator",
      "asad": "kabir-dramatic-narrator",
      "rohan": "en-IN-PrabhatNeural",
      "prabhat": "en-IN-PrabhatNeural",
      "aarav": "en-IN-AaravNeural",
      "hi-IN-AaravNeural": "en-IN-AaravNeural",
      "ananya": "en-IN-AnanyaNeural",
      "hi-IN-AnanyaNeural": "en-IN-AnanyaNeural",
      "en-IN-NeerjaExpressiveNeural": "en-IN-AnanyaNeural",
      "meera": "meera-classical",
      "kavya": "meera-classical",
      "hi-IN-KavyaNeural": "meera-classical",
      "kunal": "jay-poetic-ai",
      "hi-IN-KunalNeural": "jay-poetic-ai",
      "rehaan": "kabir-dramatic-narrator",
      "hi-IN-RehaanNeural": "kabir-dramatic-narrator"
    };

    const bgmMigrationMap = {
      "guitar_vinyl": "acoustic_guitar",
      "tanpura_mehfil": "sitar_tanpura",
      "sad_sitar": "sitar_tanpura"
    };

    safeStorageRemove("mehfil_emotion");
    safeStorageRemove("mehfil_intensity");
    safeStorageRemove("mehfil_fav_emotions");
    safeStorageRemove("mehfil_reciter_accent");

    const storedPitch = parseInt(safeStorageGet("mehfil_pitch_hz") || "0", 10);
    if (!Number.isFinite(storedPitch) || storedPitch < -6 || storedPitch > 6) {
      safeStorageSet("mehfil_pitch_hz", "0");
    }
    const storedTempo = parseFloat(safeStorageGet("mehfil_tempo") || "0.96");
    if (!Number.isFinite(storedTempo) || storedTempo < 0.80 || storedTempo > 1.20) {
      safeStorageSet("mehfil_tempo", "0.96");
    }

    const favVoicesRaw = safeStorageGet("mehfil_fav_voices");
    if (favVoicesRaw) {
      const parsed = JSON.parse(favVoicesRaw);
      if (Array.isArray(parsed)) {
        const cleaned = [...new Set(parsed.map(id => voiceMigrationMap[id] || id))].slice(0, 1);
        safeStorageSet("mehfil_fav_voices", JSON.stringify(cleaned));
        safeStorageSet("mehfil_pinned_voices", JSON.stringify(cleaned));
      }
    }

    const favBgmsRaw = safeStorageGet("mehfil_fav_bgms");
    if (favBgmsRaw) {
      const parsed = JSON.parse(favBgmsRaw);
      if (Array.isArray(parsed)) {
        const cleanedBgms = [...new Set(
          parsed
            .filter(id => id !== "cello_dramatic" && id !== "deep_cello")
            .map(id => bgmMigrationMap[id] || id)
            .filter(id => validBgms.has(id))
        )].slice(0, 1);
        safeStorageSet("mehfil_fav_bgms", JSON.stringify(cleanedBgms));
      }
    }
  } catch (e) {
    console.warn("localStorage sanitization note:", e);
  }
}

// Pitch-Driven Delivery & Pause State
let currentEmotion = "neutral";
const PAUSE_SCALE_MAP = { tight: 0.70, normal: 1.00, deep: 1.45 };
let currentPausePreset = (() => {
  try {
    const raw = (safeStorageGet("mehfil_pause_preset") || "normal").toLowerCase();
    return Object.prototype.hasOwnProperty.call(PAUSE_SCALE_MAP, raw) ? raw : "normal";
  } catch (e) {
    return "normal";
  }
})();

function getSelectedPauseScale() {
  return PAUSE_SCALE_MAP[currentPausePreset] || 1.00;
}

function updatePausePresetUI() {
  ["tight", "normal", "deep"].forEach((key) => {
    const btn = document.getElementById(`pause-${key}`);
    if (!btn) return;
    const isAct = (key === currentPausePreset);
    btn.classList.toggle("is-active", isAct);
    btn.setAttribute("aria-pressed", isAct ? "true" : "false");
  });
}

function setPauseScale(presetKey) {
  const safeKey = Object.prototype.hasOwnProperty.call(PAUSE_SCALE_MAP, presetKey) ? presetKey : "normal";
  currentPausePreset = safeKey;
  try {
    safeStorageSet("mehfil_pause_preset", safeKey);
  } catch (e) {}
  updatePausePresetUI();
}

const PITCH_MIN_HZ = -6;
const PITCH_MAX_HZ = 6;
const TEMPO_MIN = 0.80;
const TEMPO_MAX = 1.20;
const TEMPO_DEFAULT = 0.96;

let isAutoMatchTempoEnabled = safeStorageGet("mehfil_auto_match_tempo") !== "false";

let PITCH_ZONES = [
  {
    zone_id: "deep_mushaira",
    min_hz: -6,
    max_hz: -4,
    style_label: "Deep Mushaira · Serious Ghazal",
    style_hint: "Heavy gravity & baritone poise",
    recommended_tempo: 0.88,
    sweet_spot: [0.86, 0.90]
  },
  {
    zone_id: "soulful_mehfil",
    min_hz: -3,
    max_hz: -2,
    style_label: "Soulful Mehfil · Dard & Sufi",
    style_hint: "Tender, intimate late-night ache",
    recommended_tempo: 0.92,
    sweet_spot: [0.90, 0.94]
  },
  {
    zone_id: "natural_shayari",
    min_hz: -1,
    max_hz: 1,
    style_label: "Natural Intimate Shayari",
    style_hint: "Balanced, human & crystal-clear",
    recommended_tempo: 0.96,
    sweet_spot: [0.94, 0.98]
  },
  {
    zone_id: "warm_romantic",
    min_hz: 2,
    max_hz: 3,
    style_label: "Warm Romantic · Expressive Nazm",
    style_hint: "Soft emotional lift & flowing grace",
    recommended_tempo: 1.00,
    sweet_spot: [0.98, 1.02]
  },
  {
    zone_id: "bright_story",
    min_hz: 4,
    max_hz: 6,
    style_label: "Bright Youthful · Crisp Story",
    style_hint: "Lively light lift, airy & vivid",
    recommended_tempo: 1.04,
    sweet_spot: [1.02, 1.08]
  }
];

let DEEP_VOICE_IDS = new Set([
  "jay-poetic-ai", "kabir-dramatic-narrator", "kabir", "kabir-dramatic",
  "ur-pk-asadneural", "veena-agastya", "meera-classical", "ur-pk-uzmaneural", "en-in-neerjaneural"
]);
let BRIGHT_VOICE_IDS = new Set([
  "hi-in-swaraneural", "veena-kavya", "veena-kavya-fast", "svara-hi-female", "svara-en-in-female",
  "en-in-ananyaneural", "en-in-aaravneural", "ur-in-gulneural", "ur-in-salmanneural", "dhruv-indian-narrator"
]);

function clampPitchHz(val) {
  const num = parseInt(val, 10);
  if (!Number.isFinite(num)) return 0;
  return Math.max(PITCH_MIN_HZ, Math.min(PITCH_MAX_HZ, num));
}

function clampTempo(val) {
  const num = parseFloat(val);
  if (!Number.isFinite(num)) return TEMPO_DEFAULT;
  return Math.round(Math.max(TEMPO_MIN, Math.min(TEMPO_MAX, num)) * 100) / 100;
}

function classifyVoicePitchFamily(voiceId) {
  const vid = String(voiceId || selectedVoiceId || "").trim().toLowerCase();
  if (DEEP_VOICE_IDS.has(vid)) return "deep";
  if (BRIGHT_VOICE_IDS.has(vid)) return "bright";
  const vObj = Array.isArray(allVoices) ? allVoices.find(v => v.id === voiceId || v.id === selectedVoiceId) : null;
  if (vObj) {
    const bp = parseInt(vObj.pitch_offset ?? vObj.base_pitch ?? 0, 10) || 0;
    if (bp <= -2) return "deep";
    if (bp >= 2) return "bright";
  }
  return "balanced";
}

function getPitchDeliveryProfile(pitchHz = 0, voiceId = selectedVoiceId, tempo = null) {
  const safePitch = clampPitchHz(pitchHz);
  const zone = PITCH_ZONES.find(z => safePitch >= z.min_hz && safePitch <= z.max_hz) || PITCH_ZONES[2];
  const family = classifyVoicePitchFamily(voiceId);
  let recTempo = Number(zone.recommended_tempo);
  let sweetLo = Number(zone.sweet_spot[0]);
  let sweetHi = Number(zone.sweet_spot[1]);
  let familyNote = "";

  if (family === "deep" && safePitch < -3) {
    recTempo = clampTempo(Math.max(0.88, Math.round((recTempo + 0.02) * 100) / 100));
    sweetLo = clampTempo(sweetLo + 0.02);
    sweetHi = clampTempo(sweetHi + 0.02);
    familyNote = currentUiLang === "hi"
      ? "गहरी आवाज़ स्पष्टता: 0.90x+ गति भारी शब्द साफ़ रखती है"
      : "Deep voice clarity: 0.90x+ tempo keeps low words crisp";
  } else if (family === "bright" && safePitch > 3) {
    familyNote = currentUiLang === "hi"
      ? "ऊँची पिच सुरक्षा: तीखापन रोकने हेतु सॉफ्ट-एयर संतुलन सक्रिय"
      : "Bright voice guard: gentle treble silk smoothing active";
  }

  const effTempo = (tempo !== null && tempo !== undefined) ? clampTempo(tempo) : recTempo;
  const tempoMatched = effTempo >= (sweetLo - 1e-6) && effTempo <= (sweetHi + 1e-6);

  return {
    zone_id: zone.zone_id,
    min_hz: zone.min_hz,
    max_hz: zone.max_hz,
    pitch_hz: safePitch,
    style_label: zone.style_label,
    style_hint: zone.style_hint,
    recommended_tempo: recTempo,
    sweet_spot: [sweetLo, sweetHi],
    tempo: effTempo,
    tempo_matched: tempoMatched,
    voice_family: family,
    voice_family_note: familyNote
  };
}
window.getPitchDeliveryProfile = getPitchDeliveryProfile;

function updatePitchDeliveryUI() {
  const pitchEl = document.getElementById("pitchSlider");
  const speedEl = document.getElementById("speedSlider");
  const pitchVal = clampPitchHz(pitchEl ? pitchEl.value : 0);
  const speedVal = clampTempo(speedEl ? speedEl.value : TEMPO_DEFAULT);
  const prof = getPitchDeliveryProfile(pitchVal, selectedVoiceId, speedVal);

  const labelEl = document.getElementById("pitchStyleLabel");
  if (labelEl) labelEl.textContent = prof.style_label;

  const zoneTagEl = document.getElementById("pitchStyleZoneTag");
  if (zoneTagEl) {
    const lo = prof.min_hz > 0 ? `+${prof.min_hz}` : `${prof.min_hz}`;
    const hi = prof.max_hz > 0 ? `+${prof.max_hz}` : `${prof.max_hz}`;
    zoneTagEl.textContent = `${lo}..${hi} Hz`;
  }

  const hintEl = document.getElementById("pitchStyleHint");
  if (hintEl) hintEl.textContent = prof.style_hint;

  const famEl = document.getElementById("pitchFamilyNote");
  if (famEl) {
    if (prof.voice_family_note) {
      famEl.textContent = prof.voice_family_note;
      famEl.classList.remove("hidden");
    } else {
      famEl.textContent = "";
      famEl.classList.add("hidden");
    }
  }

  const actBtn = document.getElementById("pitchTempoActionBtn");
  if (actBtn) {
    const recStr = prof.recommended_tempo.toFixed(2);
    if (prof.tempo_matched) {
      actBtn.textContent = `Best Tempo: ${recStr}x · Matched ✓`;
      actBtn.classList.add("is-matched");
      actBtn.classList.remove("pitch-tempo-pill--apply");
      actBtn.title = "Tempo is aligned within this Pitch zone's sweet spot";
    } else {
      actBtn.textContent = `Apply ${recStr}x`;
      actBtn.classList.remove("is-matched");
      actBtn.classList.add("pitch-tempo-pill--apply");
      actBtn.title = `Set Tempo to recommended ${recStr}x (${prof.sweet_spot[0].toFixed(2)}–${prof.sweet_spot[1].toFixed(2)}x)`;
    }
  }

  const toggleEl = document.getElementById("autoMatchTempoToggle");
  if (toggleEl) toggleEl.checked = isAutoMatchTempoEnabled;

  const fillEl = document.getElementById("tempoSweetSpotFill");
  if (fillEl) {
    const span = TEMPO_MAX - TEMPO_MIN;
    const leftPct = Math.max(0, Math.min(100, ((prof.sweet_spot[0] - TEMPO_MIN) / span) * 100));
    const widthPct = Math.max(4, Math.min(100 - leftPct, ((prof.sweet_spot[1] - prof.sweet_spot[0]) / span) * 100));
    fillEl.style.left = `${leftPct.toFixed(2)}%`;
    fillEl.style.width = `${widthPct.toFixed(2)}%`;
  }
}

function onPitchSliderInput() {
  const pitchEl = document.getElementById("pitchSlider");
  const speedEl = document.getElementById("speedSlider");
  const pitch = clampPitchHz(pitchEl ? pitchEl.value : 0);
  if (pitchEl) pitchEl.value = String(pitch);
  try { safeStorageSet("mehfil_pitch_hz", String(pitch)); } catch (e) {}

  if (isAutoMatchTempoEnabled && speedEl) {
    const prof = getPitchDeliveryProfile(pitch, selectedVoiceId, null);
    speedEl.value = prof.recommended_tempo.toFixed(2);
    try { safeStorageSet("mehfil_tempo", speedEl.value); } catch (e) {}
  }

  updateSpeedPitchBadges();
  saveRawScriptDraft(document.getElementById("rawInput")?.value ?? "");
  scheduleSaveUserPreferences();
}

function onSpeedSliderInput() {
  const speedEl = document.getElementById("speedSlider");
  const tempo = clampTempo(speedEl ? speedEl.value : TEMPO_DEFAULT);
  if (speedEl) speedEl.value = tempo.toFixed(2);
  try { safeStorageSet("mehfil_tempo", speedEl ? speedEl.value : "0.96"); } catch (e) {}

  isAutoMatchTempoEnabled = false;
  try { safeStorageSet("mehfil_auto_match_tempo", "false"); } catch (e) {}

  updateSpeedPitchBadges();
  saveRawScriptDraft(document.getElementById("rawInput")?.value ?? "");
  scheduleSaveUserPreferences();
}

function applyRecommendedTempo() {
  const pitchEl = document.getElementById("pitchSlider");
  const speedEl = document.getElementById("speedSlider");
  const pitch = clampPitchHz(pitchEl ? pitchEl.value : 0);
  const prof = getPitchDeliveryProfile(pitch, selectedVoiceId, null);
  if (speedEl) speedEl.value = prof.recommended_tempo.toFixed(2);
  isAutoMatchTempoEnabled = true;
  try {
    safeStorageSet("mehfil_tempo", prof.recommended_tempo.toFixed(2));
    safeStorageSet("mehfil_auto_match_tempo", "true");
  } catch (e) {}
  updateSpeedPitchBadges();
  saveRawScriptDraft(document.getElementById("rawInput")?.value ?? "");
  scheduleSaveUserPreferences();
}

function onAutoMatchTempoToggle(checked) {
  isAutoMatchTempoEnabled = Boolean(checked);
  try { safeStorageSet("mehfil_auto_match_tempo", isAutoMatchTempoEnabled ? "true" : "false"); } catch (e) {}
  if (isAutoMatchTempoEnabled) {
    const pitch = clampPitchHz(document.getElementById("pitchSlider")?.value || 0);
    const speedEl = document.getElementById("speedSlider");
    const prof = getPitchDeliveryProfile(pitch, selectedVoiceId, null);
    if (speedEl) {
      speedEl.value = prof.recommended_tempo.toFixed(2);
      try { safeStorageSet("mehfil_tempo", speedEl.value); } catch (e) {}
    }
  }
  updateSpeedPitchBadges();
  saveRawScriptDraft(document.getElementById("rawInput")?.value ?? "");
}

function updateEmotionEngineUI() {
  updatePitchDeliveryUI();
}

// 3-Step Voice Filter State (1: Gender -> 2: Language -> 3: My Picks)
let voiceGenderFilter = "all";   // 'all', 'male', 'female'
let voiceLangFilter = "all";     // 'all', 'hindi', 'urdu', 'hinglish'
let voiceMyPicksOnly = false;    // boolean toggle

// Persistent Favorites & 2-Slot Studio Preset State
let mehfil_fav_voices = [];
let mehfil_fav_bgms = [];
let studioFavorites = [];
let soundscapeFavFilterActive = false;
let favToastTimer = null;

// Web Audio API & Waveform Canvas State
let audioCtx = null;
let analyserNode = null;
let sourceNode = null;
let canvasAnimId = null;

// Soundscape State
let isSoundscapeTesting = false;

// Initialize
const STUDIO_PREFS_STORAGE_KEY = "mehfil_user_preferences_v1";
const STUDIO_FAVORITES_STORAGE_KEY = "mehfil_studio_favorites_v1";
const MAX_STUDIO_FAVORITE_SLOTS = 2;
const DEFAULT_STUDIO_PREFS = Object.freeze({
  voice_id: "hi-IN-SwaraNeural",
  pitch_hz: 0,
  tempo: 0.96,
  soundscape_id: "none",
  soundscape_volume: 45,
  aspect_ratio: "9:16",
});
let _prefsSaveTimer = null;
let _suppressPrefsSave = false;
let _currentAspectRatio = "9:16";
let _favoritesReplacePromptOpen = false;
let _editingFavoriteSlotId = null;

function _resolveFavoriteVoiceLabel(voiceId, fallbackLabel = "") {
  const vid = String(voiceId || "").trim();
  let raw = "";
  if (Array.isArray(allVoices) && allVoices.length > 0) {
    const found = allVoices.find(v => v.id === vid);
    if (found) {
      raw = String(found.short_name || found.name || vid).trim();
    }
  }
  if (!raw) {
    const quickSel = document.getElementById("voiceQuickSelect");
    if (quickSel) {
      const opt = Array.from(quickSel.options || []).find(o => o.value === vid);
      if (opt && opt.textContent) raw = opt.textContent.trim();
    }
  }
  const source = raw || String(fallbackLabel || vid || DEFAULT_STUDIO_PREFS.voice_id).trim();
  return source.split("—")[0].split("(")[0].trim() || vid || DEFAULT_STUDIO_PREFS.voice_id;
}

function _resolveFavoriteBgmLabel(bgmId, fallbackLabel = "") {
  const bid = String(bgmId || "").trim();
  if (typeof SOUNDSCAPES !== "undefined" && Array.isArray(SOUNDSCAPES)) {
    const found = SOUNDSCAPES.find(s => s.id === bid);
    if (found) return String(found.title || bid).trim();
  }
  return String(fallbackLabel || bid || "none").trim();
}

function _normalizeStudioFavorite(item, idx = 0) {
  if (!item || typeof item !== "object") return null;
  const voiceId = String(item.voice_id || DEFAULT_STUDIO_PREFS.voice_id).trim() || DEFAULT_STUDIO_PREFS.voice_id;
  const pitchHz = clampPitchHz(item.pitch_hz ?? 0);
  const tempo = clampTempo(item.tempo ?? TEMPO_DEFAULT);
  const prof = getPitchDeliveryProfile(pitchHz, voiceId, tempo);
  const rawBgm = String(item.soundscape_id || DEFAULT_STUDIO_PREFS.soundscape_id).trim() || DEFAULT_STUDIO_PREFS.soundscape_id;
  const validBgm = (typeof SOUNDSCAPES !== "undefined" && Array.isArray(SOUNDSCAPES) && SOUNDSCAPES.some(s => s.id === rawBgm))
    ? rawBgm
    : DEFAULT_STUDIO_PREFS.soundscape_id;
  const parsedVol = parseInt(item.soundscape_volume ?? DEFAULT_STUDIO_PREFS.soundscape_volume, 10);
  const vol = Number.isNaN(parsedVol) ? DEFAULT_STUDIO_PREFS.soundscape_volume : Math.max(0, Math.min(100, parsedVol));
  const rawRatio = String(item.aspect_ratio || "9:16").trim();
  const ratio = ["9:16", "3:4", "16:9", "1:1"].includes(rawRatio) ? rawRatio : "9:16";
  const voiceLabel = _resolveFavoriteVoiceLabel(voiceId, item.voice_label || "");
  const bgmLabel = _resolveFavoriteBgmLabel(validBgm, item.soundscape_label || "");
  const styleLabel = String(item.style_label || prof.style_label || "").trim();
  const pitchStr = pitchHz >= 0 ? `+${pitchHz} Hz` : `${pitchHz} Hz`;
  const defaultName = `${voiceLabel} · ${pitchStr} · ${tempo.toFixed(2)}x`;
  const cleanName = String(item.name || "").trim().slice(0, 64) || defaultName;
  const cleanId = String(item.id || "").trim().slice(0, 64) || `fav-${idx + 1}-${Date.now()}`;
  return {
    id: cleanId,
    name: cleanName,
    voice_id: voiceId,
    voice_label: voiceLabel,
    pitch_hz: pitchHz,
    style_label: styleLabel,
    tempo,
    soundscape_id: validBgm,
    soundscape_label: bgmLabel,
    soundscape_volume: vol,
    aspect_ratio: ratio,
    updated_at: Number(item.updated_at) || Date.now(),
  };
}

function _clampStudioFavorites(list) {
  if (!Array.isArray(list)) return [];
  const out = [];
  const seenIds = new Set();
  for (let i = 0; i < list.length && out.length < MAX_STUDIO_FAVORITE_SLOTS; i++) {
    const norm = _normalizeStudioFavorite(list[i], i);
    if (!norm) continue;
    let id = norm.id;
    while (seenIds.has(id)) {
      id = `${norm.id}-${out.length + 1}`;
    }
    norm.id = id;
    seenIds.add(id);
    out.push(norm);
  }
  return out;
}

function getPreferredAspectRatio() {
  return ["9:16", "3:4", "16:9", "1:1"].includes(_currentAspectRatio) ? _currentAspectRatio : "9:16";
}

function setPreferredAspectRatio(ratio, { save = true } = {}) {
  const next = ["9:16", "3:4", "16:9", "1:1"].includes(String(ratio || "").trim())
    ? String(ratio).trim()
    : "9:16";
  _currentAspectRatio = next;
  if (save) scheduleSaveUserPreferences();
  try {
    document.dispatchEvent(new CustomEvent("mehfil:ratiochange", { detail: { aspect_ratio: next } }));
  } catch {}
  return next;
}

function getCurrentStudioPreset() {
  const voiceEl = document.getElementById("voiceQuickSelect");
  const voiceId = String(selectedVoiceId || voiceEl?.value || DEFAULT_STUDIO_PREFS.voice_id).trim() || DEFAULT_STUDIO_PREFS.voice_id;
  const voiceLabel = _resolveFavoriteVoiceLabel(voiceId, voiceEl?.selectedOptions?.[0]?.textContent?.trim() || "");
  const pitchHz = clampPitchHz(document.getElementById("pitchSlider")?.value ?? 0);
  const tempo = clampTempo(document.getElementById("speedSlider")?.value ?? TEMPO_DEFAULT);
  const profile = getPitchDeliveryProfile(pitchHz, voiceId, tempo);
  const bgmRaw = String(document.getElementById("soundscapeSelect")?.value || DEFAULT_STUDIO_PREFS.soundscape_id).trim() || DEFAULT_STUDIO_PREFS.soundscape_id;
  const soundscapeId = (typeof SOUNDSCAPES !== "undefined" && Array.isArray(SOUNDSCAPES) && SOUNDSCAPES.some(s => s.id === bgmRaw))
    ? bgmRaw
    : DEFAULT_STUDIO_PREFS.soundscape_id;
  const soundscapeLabel = _resolveFavoriteBgmLabel(soundscapeId);
  const soundscapeVolume = getSelectedSoundscapeVolume();
  const aspectRatio = getPreferredAspectRatio();
  const pitchStr = pitchHz >= 0 ? `+${pitchHz} Hz` : `${pitchHz} Hz`;
  return {
    voice_id: voiceId,
    voice_label: voiceLabel,
    pitch_hz: pitchHz,
    style_label: profile.style_label,
    tempo,
    soundscape_id: soundscapeId,
    soundscape_label: soundscapeLabel,
    soundscape_volume: soundscapeVolume,
    aspect_ratio: aspectRatio,
    name: `${voiceLabel} · ${pitchStr} · ${tempo.toFixed(2)}x`,
  };
}

function applyStudioPreset(preset, opts = {}) {
  if (!preset || typeof preset !== "object") return;
  const { save = true, aspectRatio = true } = opts;
  const voiceId = String(preset.voice_id || DEFAULT_STUDIO_PREFS.voice_id).trim() || DEFAULT_STUDIO_PREFS.voice_id;
  const pitchHz = clampPitchHz(preset.pitch_hz ?? 0);
  const tempo = clampTempo(preset.tempo ?? TEMPO_DEFAULT);
  const rawBgm = String(preset.soundscape_id || DEFAULT_STUDIO_PREFS.soundscape_id).trim() || DEFAULT_STUDIO_PREFS.soundscape_id;
  const soundscapeId = (typeof SOUNDSCAPES !== "undefined" && Array.isArray(SOUNDSCAPES) && SOUNDSCAPES.some(s => s.id === rawBgm))
    ? rawBgm
    : DEFAULT_STUDIO_PREFS.soundscape_id;
  const parsedVol = parseInt(preset.soundscape_volume ?? DEFAULT_STUDIO_PREFS.soundscape_volume, 10);
  const soundscapeVolume = Number.isNaN(parsedVol) ? DEFAULT_STUDIO_PREFS.soundscape_volume : Math.max(0, Math.min(100, parsedVol));

  _suppressPrefsSave = true;
  try {
    // Keep auto-match inactive while writing Voice/Pitch so saved tempo is never clobbered
    isAutoMatchTempoEnabled = false;
    try { safeStorageSet("mehfil_auto_match_tempo", "false"); } catch {}

    selectedVoiceId = voiceId;
    const quickSel = document.getElementById("voiceQuickSelect");
    if (quickSel) {
      if (Array.from(quickSel.options || []).some(o => o.value === voiceId)) {
        quickSel.value = voiceId;
        quickSel.dispatchEvent(new Event("change", { bubbles: true }));
      } else {
        syncQuickVoiceDropdown();
        renderVoiceCards();
      }
    } else {
      renderVoiceCards();
    }

    const pitchEl = document.getElementById("pitchSlider");
    if (pitchEl) {
      pitchEl.value = String(pitchHz);
      pitchEl.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      try { safeStorageSet("mehfil_pitch_hz", String(pitchHz)); } catch {}
    }

    const speedEl = document.getElementById("speedSlider");
    if (speedEl) {
      speedEl.value = tempo.toFixed(2);
      speedEl.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      try { safeStorageSet("mehfil_tempo", tempo.toFixed(2)); } catch {}
    }

    const prof = getPitchDeliveryProfile(pitchHz, selectedVoiceId, tempo);
    const nextAutoMatch = (typeof opts.autoMatch === "boolean")
      ? opts.autoMatch
      : (Math.abs(tempo - prof.recommended_tempo) < 0.005);
    isAutoMatchTempoEnabled = nextAutoMatch;
    try { safeStorageSet("mehfil_auto_match_tempo", nextAutoMatch ? "true" : "false"); } catch {}

    const bgmSel = document.getElementById("soundscapeSelect");
    if (bgmSel) {
      bgmSel.value = soundscapeId;
      bgmSel.dispatchEvent(new Event("change", { bubbles: true }));
    }

    const volEl = document.getElementById("soundscapeVolumeSlider");
    if (volEl) {
      volEl.value = String(soundscapeVolume);
      volEl.dispatchEvent(new Event("input", { bubbles: true }));
    }

    if (aspectRatio && preset.aspect_ratio) {
      setPreferredAspectRatio(preset.aspect_ratio, { save: false });
    }

    updateSpeedPitchBadges();
    updateSoundscapeVolumeBadge();
    renderSoundscapePills();
    document.querySelectorAll('input[type="range"]').forEach((el) => syncSliderVisual(el));
  } finally {
    _suppressPrefsSave = false;
  }

  if (save) {
    scheduleSaveUserPreferences();
  }
  updateFavoritesBadges();
  const dlg = document.getElementById("favoritesDialog");
  if (dlg && dlg.open) renderFavoritesDialog();
}

function _collectStudioPreferences() {
  const cur = getCurrentStudioPreset();
  let poetName = String(poetHandle || "").trim().slice(0, 40);
  let websites = [];
  if (window.MehfilPublishBranding) {
    poetName = String(window.MehfilPublishBranding.getPenName?.() || poetName).trim().slice(0, 40);
    websites = window.MehfilPublishBranding.getWebsites?.() || [];
  } else {
    try {
      const bRaw = safeStorageGet("mehfil_creator_branding_v1");
      if (bRaw) {
        const bObj = JSON.parse(bRaw);
        if (typeof bObj?.poet_name === "string" && !poetName) poetName = bObj.poet_name.slice(0, 40);
        if (Array.isArray(bObj?.websites)) websites = bObj.websites.slice(0, 5);
      }
    } catch {}
  }
  return {
    voice_id: cur.voice_id,
    pitch_hz: cur.pitch_hz,
    tempo: cur.tempo,
    soundscape_id: cur.soundscape_id,
    soundscape_volume: cur.soundscape_volume,
    aspect_ratio: cur.aspect_ratio,
    favorites: _clampStudioFavorites(studioFavorites),
    poet_name: poetName,
    websites,
  };
}

function _applyStudioPreferences(prefs) {
  if (!prefs || typeof prefs !== "object") return;
  if (Array.isArray(prefs.favorites)) {
    const incomingFavs = _clampStudioFavorites(prefs.favorites);
    if (studioFavorites.length === 0 && incomingFavs.length > 0) {
      studioFavorites = incomingFavs;
      saveStudioFavoritesLocal();
    }
  }
  if (typeof prefs.poet_name === "string" && prefs.poet_name.trim()) {
    poetHandle = prefs.poet_name.trim().slice(0, 40);
    try { safeStorageSet("mehfil_poet_handle", poetHandle); } catch {}
    const hInp = document.getElementById("poetHandleInput");
    if (hInp && !hInp.value.trim()) hInp.value = poetHandle;
  }
  if (typeof prefs.poet_name === "string" || Array.isArray(prefs.websites)) {
    try {
      safeStorageSet(
        "mehfil_creator_branding_v1",
        JSON.stringify({
          poet_name: typeof prefs.poet_name === "string" ? prefs.poet_name.slice(0, 40) : poetHandle,
          websites: Array.isArray(prefs.websites) ? prefs.websites.slice(0, 5) : [],
        })
      );
    } catch {}
    window.MehfilPublishBranding?.setFromPreferences?.(prefs);
  }
  applyStudioPreset(prefs, {
    save: false,
    aspectRatio: Boolean(prefs.aspect_ratio),
    autoMatch: undefined,
  });
}

let userPreferencesRemoteSynced = false;

function canSyncUserPreferencesRemote() {
  const auth = window.MehfilAuthState;
  if (auth && (auth.authenticated || auth.isOwner)) return true;
  const host = String(window.location?.hostname || "").toLowerCase();
  return host === "127.0.0.1" || host === "localhost";
}

function scheduleSaveUserPreferences() {
  if (_suppressPrefsSave) return;
  const snap = _collectStudioPreferences();
  try {
    safeStorageSet(STUDIO_PREFS_STORAGE_KEY, JSON.stringify(snap));
  } catch {}
  if (!canSyncUserPreferencesRemote()) return;
  if (_prefsSaveTimer) clearTimeout(_prefsSaveTimer);
  _prefsSaveTimer = setTimeout(async () => {
    if (!canSyncUserPreferencesRemote()) return;
    try {
      await fetch("/api/user/preferences", {
        method: "PUT",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(snap),
      });
    } catch {}
  }, 500);
}

async function loadSavedUserPreferences(opts = {}) {
  let appliedLocal = false;
  if (!opts?.remoteOnly) {
    try {
      const raw = safeStorageGet(STUDIO_PREFS_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") {
          _applyStudioPreferences(parsed);
          appliedLocal = true;
        }
      }
    } catch {}
  }
  if (!canSyncUserPreferencesRemote()) return;
  try {
    const res = await fetch("/api/user/preferences", {
      method: "GET",
      credentials: "same-origin",
    });
    if (res.ok) {
      userPreferencesRemoteSynced = true;
      const data = await res.json().catch(() => ({}));
      if (data && data.success) {
        const remoteFavs = _clampStudioFavorites(
          Array.isArray(data.favorites) ? data.favorites : data.preferences?.favorites
        );
        if (studioFavorites.length === 0 && remoteFavs.length > 0) {
          studioFavorites = remoteFavs;
          saveStudioFavoritesLocal();
          const dlg = document.getElementById("favoritesDialog");
          if (dlg && dlg.open) renderFavoritesDialog();
        } else if (studioFavorites.length > 0 && remoteFavs.length === 0) {
          scheduleSaveUserPreferences();
        }

        if (data.preferences && !appliedLocal) {
          _applyStudioPreferences(data.preferences);
          try {
            safeStorageSet(
              STUDIO_PREFS_STORAGE_KEY,
              JSON.stringify({ ...data.preferences, favorites: _clampStudioFavorites(studioFavorites) })
            );
          } catch {}
        }
      }
    }
  } catch {}
}

function resetStudioDefaults() {
  _favoritesReplacePromptOpen = false;
  _editingFavoriteSlotId = null;
  applyStudioPreset(DEFAULT_STUDIO_PREFS, { save: true, aspectRatio: true, autoMatch: true });
  showFavToast("Studio voice, pitch, tempo & BGM reset to defaults.", true);
}

function setCreatorBrandingPref(branding = {}, opts = {}) {
  if (typeof branding.poet_name === "string") {
    poetHandle = branding.poet_name.trim().slice(0, 40);
    try { safeStorageSet("mehfil_poet_handle", poetHandle); } catch {}
  }
  try {
    const prevRaw = safeStorageGet("mehfil_creator_branding_v1");
    const prev = prevRaw ? JSON.parse(prevRaw) : {};
    const merged = {
      poet_name: typeof branding.poet_name === "string" ? branding.poet_name.trim().slice(0, 40) : (prev?.poet_name || poetHandle || ""),
      websites: Array.isArray(branding.websites) ? branding.websites.slice(0, 5) : (Array.isArray(prev?.websites) ? prev.websites : []),
    };
    safeStorageSet("mehfil_creator_branding_v1", JSON.stringify(merged));
  } catch {}
  if (opts.save !== false) {
    scheduleSaveUserPreferences();
  }
}

document.addEventListener("mehfil:authchange", (evt) => {
  const detail = evt?.detail || window.MehfilAuthState || {};
  if (detail.authenticated || detail.isOwner) {
    if (!userPreferencesRemoteSynced) {
      void loadSavedUserPreferences({ remoteOnly: true });
    }
  } else {
    userPreferencesRemoteSynced = false;
  }
});

window.MehfilPreferences = {
  get: _collectStudioPreferences,
  getCurrentPreset: getCurrentStudioPreset,
  applyPreset: applyStudioPreset,
  apply: _applyStudioPreferences,
  setBranding: setCreatorBrandingPref,
  scheduleSave: scheduleSaveUserPreferences,
  getAspectRatio: getPreferredAspectRatio,
  setAspectRatio: setPreferredAspectRatio,
  resetDefaults: resetStudioDefaults,
};

document.addEventListener("DOMContentLoaded", () => {
  sanitizeLocalStorage();
  initPostCanvasStudio();
  initFavoritesManager();
  initAddVoiceDialog();
  initFavoritesDialog();
  initRecitationModal();

  initHinglishConverter();
  fetchConfig();
  loadVoices(false);
  updateEmotionEngineUI();
  updatePausePresetUI();
  renderSoundscapePills();
  _remapStaleVisualStage();
  window.addEventListener("hashchange", _remapStaleVisualStage);

  const rawInput = document.getElementById("rawInput");
  const introEl = document.getElementById("introStoryText");
  if (introEl) {
    try {
      const savedIntro = safeStorageGet("mehfil_intro_story_text");
      if (savedIntro && savedIntro.trim() && !introEl.value.trim()) {
        introEl.value = savedIntro;
        updateIntroWordMeter();
      }
    } catch {}
    introEl.addEventListener("input", () => {
      try { safeStorageSet("mehfil_intro_story_text", introEl.value); } catch {}
    });
  }

  // Raw Input keystroke listeners (silent localStorage auto-recovery)
  rawInput.addEventListener("input", () => {
    window.MehfilTabSession?.markEdited?.();
    saveRawScriptDraft(rawInput.value);
    onRawScriptChanged(rawInput.value);
  });

  // Global shortcuts + stop active audio cleanly on tab close / hide (Option 1: keep reload signed in)
  window.addEventListener("beforeunload", () => {
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
  });
  window.addEventListener("pagehide", (ev) => {
    if (ev && ev.persisted) return;
    if (window.MehfilTabSession?.isOAuthInProgress?.()) return;
    abortPendingAudioFetches("all");
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
  });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      generateSpeech();
    } else if (e.altKey && (e.key === "f" || e.key === "F")) {
      e.preventDefault();
      openFavoritesDialog();
    } else if (e.key === "Escape") {
      const pubDlg = document.getElementById("publishDialog");
      const step3Panel = document.getElementById("wizardStep3Panel");
      if ((pubDlg && pubDlg.open) || (step3Panel && !step3Panel.hidden)) {
        if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
      }
      const favDlg = document.getElementById("favoritesDialog");
      const addDlg = document.getElementById("addVoiceDialog");
      if ((favDlg && favDlg.open) || (addDlg && addDlg.open)) {
        return; // Native top-layer modal handles Esc natively
      }
      const modal = document.getElementById("recitationModal");
      if (modal && modal.open) {
        return; // Native top-layer <dialog> handles Esc cleanly and fires "close"
      }
      if (modal && !modal.classList.contains("hidden") && typeof modal.showModal !== "function") {
        closeRecitationModal();
      } else {
        hideInlineVoicePlayer();
      }
    }
  });

  // Setup Custom Audio Player Listeners
  setupCustomAudioPlayer();
  setupWaveformCanvas();

  // Sliders, soundscape and saved user defaults
  const speedSlider = document.getElementById("speedSlider");
  const pitchSlider = document.getElementById("pitchSlider");
  const autoMatchToggle = document.getElementById("autoMatchTempoToggle");
  let savedPitch = clampPitchHz(safeStorageGet("mehfil_pitch_hz") ?? "0");
  let savedTempo = clampTempo(safeStorageGet("mehfil_tempo") ?? "0.96");
  if (pitchSlider) pitchSlider.value = String(savedPitch);
  if (speedSlider) speedSlider.value = savedTempo.toFixed(2);
  if (autoMatchToggle) autoMatchToggle.checked = isAutoMatchTempoEnabled;
  updateSpeedPitchBadges();
  updateSoundscapeVolumeBadge();
  loadSavedUserPreferences();
  document.querySelectorAll('input[type="range"]').forEach((el) => syncSliderVisual(el));
  let appliedSamplePreset = false;
  try {
    const urlParams = new URLSearchParams(window.location.search);
    const reqSample = String(urlParams.get("sample") || "").trim().toLowerCase();
    if (reqSample && Object.prototype.hasOwnProperty.call(MEHFIL_SAMPLE_PRESETS, reqSample)) {
      const preset = MEHFIL_SAMPLE_PRESETS[reqSample];
      rawInput.value = preset.text;
      saveRawScriptDraft(preset.text);
      onRawScriptChanged(preset.text);
      if (typeof setContentFormatMode === "function") {
        setContentFormatMode(preset.mode, { persist: true });
      }
      appliedSamplePreset = true;
      if (window.history && typeof window.history.replaceState === "function") {
        window.history.replaceState(null, "", "/studio");
      }
    }
  } catch (e) {}

  if (!appliedSamplePreset) {
    if (window.__mehfilFreshTabStart) {
      window.MehfilTabSession?.clearComposerUi?.();
      onRawScriptChanged("");
    } else {
      let savedRawScript = null;
      try {
        savedRawScript = safeStorageGet("mehfil_raw_script");
      } catch (e) {}
      if (savedRawScript !== null && savedRawScript.trim()) {
        rawInput.value = savedRawScript;
        saveRawScriptDraft(savedRawScript);
        onRawScriptChanged(savedRawScript);
      } else {
        loadSample('dard');
      }
    }
  }
  initUiLanguage();
});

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

// =============================================================================
// Persistent Favorites Manager (localStorage — 1 Favorite Per Category)
// =============================================================================
function saveStudioFavoritesLocal() {
  studioFavorites = _clampStudioFavorites(studioFavorites);
  try {
    safeStorageSet(STUDIO_FAVORITES_STORAGE_KEY, JSON.stringify(studioFavorites));
  } catch (e) {
    console.warn("Could not save studio preset favorites:", e);
  }
  updateFavoritesBadges();
}

function initFavoritesManager() {
  try {
    // 1. Voices (legacy single-select pin for My Picks filter)
    const savedVoices = safeStorageGet("mehfil_fav_voices");
    if (savedVoices) {
      const parsedV = JSON.parse(savedVoices);
      mehfil_fav_voices = Array.isArray(parsedV) ? parsedV.slice(0, 1) : [];
    } else {
      const oldPins = safeStorageGet("mehfil_pinned_voices");
      if (oldPins) {
        const parsedOld = JSON.parse(oldPins);
        mehfil_fav_voices = Array.isArray(parsedOld) ? parsedOld.slice(0, 1) : [];
        safeStorageSet("mehfil_fav_voices", JSON.stringify(mehfil_fav_voices));
      }
    }

    // 2. BGMs (restore previously persisted starred track cleanly)
    const savedBgms = safeStorageGet("mehfil_fav_bgms");
    if (savedBgms) {
      const parsedB = JSON.parse(savedBgms);
      mehfil_fav_bgms = Array.isArray(parsedB) ? parsedB.slice(0, 1) : [];
    }

    // 3. Custom 2-Slot Studio Favorites (Voice + Pitch + Speed + BGM + Volume)
    const rawPresets = safeStorageGet(STUDIO_FAVORITES_STORAGE_KEY);
    if (rawPresets !== null) {
      const parsedPresets = JSON.parse(rawPresets);
      studioFavorites = _clampStudioFavorites(parsedPresets);
    } else if (mehfil_fav_voices.length > 0 || mehfil_fav_bgms.length > 0) {
      // One-time migration if user had legacy ★ Voice or BGM pinned before preset slots existed
      studioFavorites = _clampStudioFavorites([
        {
          id: "fav-migrated-1",
          voice_id: mehfil_fav_voices[0] || DEFAULT_STUDIO_PREFS.voice_id,
          pitch_hz: 0,
          tempo: DEFAULT_STUDIO_PREFS.tempo,
          soundscape_id: mehfil_fav_bgms[0] || DEFAULT_STUDIO_PREFS.soundscape_id,
          soundscape_volume: DEFAULT_STUDIO_PREFS.soundscape_volume,
          aspect_ratio: getPreferredAspectRatio(),
        },
      ]);
      safeStorageSet(STUDIO_FAVORITES_STORAGE_KEY, JSON.stringify(studioFavorites));
    } else {
      studioFavorites = [];
    }

    // Pre-select user's pinned voice/BGM only if saved studio preferences don't already define active controls
    let hasSavedStudioPrefs = false;
    try {
      hasSavedStudioPrefs = Boolean(safeStorageGet(STUDIO_PREFS_STORAGE_KEY));
    } catch {}
    if (!hasSavedStudioPrefs) {
      if (mehfil_fav_voices.length > 0) {
        selectedVoiceId = mehfil_fav_voices[0];
      }
      const bgmSel = document.getElementById("soundscapeSelect");
      if (bgmSel) {
        bgmSel.value = mehfil_fav_bgms.length > 0 ? mehfil_fav_bgms[0] : "none";
      }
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
    safeStorageSet(store.key, JSON.stringify(store.list));
    if (store.mirrorKey) {
      safeStorageSet(store.mirrorKey, JSON.stringify(store.list));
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

function escapeJsArg(val) {
  return escapeHtmlAttr(String(val || "").replace(/\\/g, "\\\\").replace(/'/g, "\\'"));
}

function updateFavoritesBadges() {
  // Step 3 My Picks Label
  const voiceMyPicksLabel = document.getElementById("voiceMyPicksLabel");
  if (voiceMyPicksLabel) {
    voiceMyPicksLabel.innerText = `${tUi("myPicksPrefix")} (${mehfil_fav_voices.length})`;
  }

  // Soundscape Fav Filter Label
  const soundscapeFavLabel = document.getElementById("soundscapeFavFilterLabel");
  if (soundscapeFavLabel) {
    soundscapeFavLabel.innerText = `${tUi("favsPrefix")} (${mehfil_fav_bgms.length})`;
  }

  const totalFavs = studioFavorites.length;

  // Quick Menu Saved Button Label & Count (matching balanced underline tab typography)
  const quickFavBtn = document.getElementById("quickFavMenuBtn");
  if (quickFavBtn) {
    const savedLabel = tUi("navSaved");
    const countBadge = document.getElementById("quickFavCountBadge");
    if (countBadge) {
      countBadge.textContent = totalFavs > 0 ? `(${totalFavs})` : "";
      countBadge.hidden = totalFavs === 0;
    } else {
      quickFavBtn.textContent = totalFavs > 0 ? `${savedLabel} (${totalFavs})` : savedLabel;
    }
    quickFavBtn.title = `${savedLabel} (${totalFavs} / ${MAX_STUDIO_FAVORITE_SLOTS}) — Alt+F`;
  }
}

async function _readResponseJsonSafe(res) {
  if (!res) return {};
  try {
    const raw = await res.text();
    if (!raw || !raw.trim()) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

// Config & API status
async function fetchConfig() {
  try {
    const res = await fetch("/api/config", { credentials: "same-origin" });
    if (res.ok) {
      const cfg = await _readResponseJsonSafe(res);
      const pd = cfg && cfg.pitch_delivery;
      if (pd && Array.isArray(pd.zones) && pd.zones.length >= 5) {
        PITCH_ZONES = pd.zones;
      }
      if (pd && Array.isArray(pd.deep_voice_ids)) {
        DEEP_VOICE_IDS = new Set(pd.deep_voice_ids.map(x => String(x).toLowerCase()));
      }
      if (pd && Array.isArray(pd.bright_voice_ids)) {
        BRIGHT_VOICE_IDS = new Set(pd.bright_voice_ids.map(x => String(x).toLowerCase()));
      }
      updatePitchDeliveryUI();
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
    const res = await fetch(endpoint, { method, credentials: "same-origin" });

    if (!res.ok) throw new Error(`HTTP ${res.status}`);

    const data = await _readResponseJsonSafe(res);
    allVoices = data.voices || [];

    if (badge) {
      badge.innerText = `${tUi("syncedVoicesPrefix")} ${allVoices.length} ${tUi("voicesUnit")}`;
    }

    // Default only when user has no saved studio preferences yet
    let hasSavedStudioVoice = false;
    try {
      const rawPrefs = safeStorageGet(STUDIO_PREFS_STORAGE_KEY);
      if (rawPrefs) {
        const parsedPrefs = JSON.parse(rawPrefs);
        if (parsedPrefs && typeof parsedPrefs.voice_id === "string" && parsedPrefs.voice_id.trim()) {
          hasSavedStudioVoice = true;
        }
      }
    } catch {}
    if (!hasSavedStudioVoice && mehfil_fav_voices.length > 0 && allVoices.some(v => v.id === mehfil_fav_voices[0])) {
      selectedVoiceId = mehfil_fav_voices[0];
    } else if (!allVoices.some(v => v.id === selectedVoiceId)) {
      if (allVoices.some(v => v.id === "hi-IN-MadhurNeural")) {
        selectedVoiceId = "hi-IN-MadhurNeural";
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

    // c. Signature default voices (Jay and Madhur) tie-breaker
    if (a.id === "jay-poetic-ai") return -1;
    if (b.id === "jay-poetic-ai") return 1;
    if (a.id === "hi-IN-MadhurNeural") return -1;
    if (b.id === "hi-IN-MadhurNeural") return 1;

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
  const timbre = voice.timbre_profile || "";
  const isFemale = (getVoiceGender(voice) === "Female");
  if (timbre === "baritone_heavy") return "Baritone";
  if (timbre === "storyteller_warm") return isFemale ? "Warm Mezzo" : "Dastango";
  if (timbre === "romantic_tenor") return "Tenor";
  if (timbre === "classical_orator") return "Orator";
  if (timbre === "lyrical_soprano") return "Lyrical Soprano";
  if (timbre === "expressive_alto") return "Contralto";
  if (timbre === "expressive_soprano") return "Soprano";
  return isFemale ? "Soprano" : "Baritone";
}

// Render Voice Explorer Grid Cards with Group Section Dividers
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

  filtered.forEach(voice => {
    const isSelected = (voice.id === selectedVoiceId);
    const isPinned = mehfil_fav_voices.includes(voice.id);
    const vGender = getVoiceGender(voice);
    const vLang = getVoiceLanguage(voice);
    const displayName = voice.short_name || voice.name || voice.id;
    const archetype = getVoiceArchetypeLabel(voice);
    const semitones = (voice.pitch_semitones !== undefined && voice.pitch_semitones !== null)
      ? (voice.pitch_semitones > 0 ? `+${voice.pitch_semitones}st` : `${voice.pitch_semitones}st`)
      : "";
    const metaTitle = [
      voice.name || displayName,
      `${vGender} • ${vLang}`,
      `${archetype}${semitones ? ` (${semitones})` : ""}`,
      voice.persona || ""
    ].filter(Boolean).join(" — ");

    const isCustomOwnerVoice = Boolean(voice.is_custom_voice || (voice.is_cloned && voice.owner_scoped));
    const badgeHtml = isCustomOwnerVoice
      ? `<span class="voice-clone-badge">My Voice</span><button type="button" onclick="deleteCustomVoice('${escapeJsArg(voice.id)}', event)" title="Delete custom voice" aria-label="Delete ${escapeHtmlAttr(displayName)}" class="voice-del-btn">🗑️</button>`
      : ((voice.group === "My Cloned Voices" || voice.is_cloned)
        ? `<span class="voice-clone-badge">My Clone</span>`
        : "");
    cardsHtml += `
      <div class="voice-grid-card px-2 py-1 rounded-lg transition flex items-center justify-between gap-1 ${
        isSelected ? "is-selected" : ""
      }" title="${escapeHtmlAttr(metaTitle)}">
        <button type="button" onclick="selectVoice('${escapeJsArg(voice.id)}')" aria-pressed="${isSelected}"
          aria-label="${escapeHtmlAttr(metaTitle)}"
          class="flex-1 min-w-0 text-left text-xs truncate cursor-pointer py-0.5 rounded ${isSelected ? "text-[#1F1A17] font-bold" : "text-[#4A3D33] font-medium"}">
          ${escapeHtmlAttr(displayName)}
        </button>
        ${badgeHtml}
        <button type="button" onclick="toggleFavVoice('${escapeJsArg(voice.id)}', event)" aria-pressed="${isPinned}"
          aria-label="${isPinned ? "Remove" : "Set"} ${escapeHtmlAttr(displayName)} as favorite voice"
          title="${isPinned ? "Unpin favorite voice" : "Set as favorite voice (deselects previous)"}"
          class="fav-star-btn text-[11px] leading-none shrink-0 transition cursor-pointer ${isPinned ? "is-fav" : "not-fav"}">
          ${isPinned ? "★" : "☆"}
        </button>
      </div>
    `;
  });

  container.innerHTML = cardsHtml;
  syncQuickVoiceDropdown();
}

function syncQuickVoiceDropdown() {
  const select = document.getElementById("voiceQuickSelect");
  if (!select || !Array.isArray(allVoices) || allVoices.length === 0) return;

  const prev = selectedVoiceId || select.value;
  select.replaceChildren();

  allVoices.forEach(v => {
    const opt = document.createElement("option");
    opt.value = v.id;
    const baseName = v.short_name || v.name || v.id;
    const langTag = getVoiceLanguage(v);
    const cloneTag = (v.group === "My Cloned Voices" || v.is_cloned) ? " [My Clone]" : "";
    opt.textContent = (langTag ? `${baseName} (${langTag})` : baseName) + cloneTag;
    if (v.id === prev) opt.selected = true;
    select.appendChild(opt);
  });

  if (prev && Array.from(select.options).some(o => o.value === prev)) {
    select.value = prev;
  }

  try {
    document.dispatchEvent(new CustomEvent("mehfil:voicechange", { detail: { voiceId: selectedVoiceId } }));
  } catch {}
}

function getSelectedVoiceState() {
  const quickSel = document.getElementById("voiceQuickSelect");
  const vid = selectedVoiceId || (quickSel && quickSel.value) || "hi-IN-MadhurNeural";
  const vObj = Array.isArray(allVoices) ? allVoices.find(v => v.id === vid) : null;
  let label = (vObj && (vObj.short_name || vObj.name)) || "";
  if (!label && quickSel && quickSel.selectedIndex >= 0 && quickSel.options[quickSel.selectedIndex]) {
    label = String(quickSel.options[quickSel.selectedIndex].textContent || "").trim();
  }
  const cleanLabel = (label || vid).split("—")[0].split("(")[0].trim();
  const spdEl = document.getElementById("speedSlider");
  const pitEl = document.getElementById("pitchSlider");
  const curPit = clampPitchHz(pitEl ? pitEl.value : 0);
  const curSpd = clampTempo(spdEl ? spdEl.value : TEMPO_DEFAULT);
  const prof = getPitchDeliveryProfile(curPit, vid, curSpd);
  return {
    id: vid,
    name: cleanLabel || vid,
    emotion: "neutral",
    emotionIntensity: "balanced",
    styleLabel: prof.style_label,
    speed: curSpd,
    pitch: curPit,
  };
}
window.getSelectedVoiceState = getSelectedVoiceState;

window.getMehfilVisualContext = function getMehfilVisualContext() {
  const rawEl = document.getElementById("rawInput");
  const rawVal = String(rawEl?.value || "").trim();
  const convertedPane = document.getElementById("hinglishConvertedPane");
  const splitOpen = Boolean(convertedPane && !convertedPane.classList.contains("hidden"));
  let poemText = rawVal;
  let language = currentUiLang === "en" ? "english" : "hindi";

  if (splitOpen) {
    const hiVal = String(document.getElementById("convertedHindiText")?.value || "").trim();
    const urVal = String(document.getElementById("convertedUrduText")?.value || "").trim();
    const hgVal = String(document.getElementById("convertedHinglishText")?.value || "").trim();
    if (hinglishTargetLang === "urdu" && urVal) {
      poemText = urVal;
      language = "urdu";
    } else if (hinglishTargetLang === "hinglish" && hgVal) {
      poemText = hgVal;
      language = "hinglish";
    } else if (hiVal) {
      poemText = hiVal;
      language = "hindi";
    }
  } else if (/[\u0600-\u06FF]/.test(rawVal)) {
    language = "urdu";
  } else if (/[\u0900-\u097F]/.test(rawVal)) {
    language = "hindi";
  } else if (rawVal) {
    language = "hinglish";
  }

  const mode = typeof getSelectedContentFormatMode === "function" ? getSelectedContentFormatMode() : "poem";
  const engineMode = typeof getEngineMode === "function" ? getEngineMode() : "manual";
  let voiceName = "Mehfil Studio";
  let voiceTone = "Warm Poetic";
  let voiceGender = "neutral";

  if (engineMode === "auto" && Array.isArray(_mehfilStudioCatalog?.voices)) {
    const sId = typeof getSelectedStudioVoiceId === "function" ? getSelectedStudioVoiceId() : "";
    const sVoice = _mehfilStudioCatalog.voices.find((v) => v.id === sId || v.voice_id === sId);
    if (sVoice) {
      voiceName = String(sVoice.label || sVoice.name || sId);
      voiceTone = String(sVoice.tone || sVoice.style || "Studio Poetic");
      voiceGender = String(sVoice.gender || "neutral");
    } else if (sId === "smart_auto_male") {
      voiceGender = "male";
      voiceName = "Smart Auto Male";
    } else if (sId === "smart_auto_female") {
      voiceGender = "female";
      voiceName = "Smart Auto Female";
    }
  } else {
    const st = getSelectedVoiceState();
    voiceName = st.name || voiceName;
    voiceTone = st.styleLabel || voiceTone;
    const vObj = Array.isArray(allVoices) ? allVoices.find((v) => v.id === st.id) : null;
    if (vObj && vObj.gender) voiceGender = String(vObj.gender).toLowerCase();
  }

  const pen = String(document.getElementById("poetHandleInput")?.value || poetHandle || "").trim().slice(0, 40);
  return {
    poemText,
    mode,
    language,
    voiceName,
    voiceTone,
    voiceGender,
    penName: pen,
  };
};

function onQuickVoiceDropdownChange(voiceId) {
  if (!voiceId) return;
  selectVoice(voiceId);
}

function selectVoice(voiceId) {
  selectedVoiceId = voiceId;
  abortPendingAudioFetches("sample");
  abortPendingAudioFetches("main");
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
  if (isAutoMatchTempoEnabled) {
    const pitch = clampPitchHz(document.getElementById("pitchSlider")?.value || 0);
    const prof = getPitchDeliveryProfile(pitch, selectedVoiceId, null);
    const speedEl = document.getElementById("speedSlider");
    if (speedEl) {
      speedEl.value = prof.recommended_tempo.toFixed(2);
      try { safeStorageSet("mehfil_tempo", speedEl.value); } catch (e) {}
    }
  }
  updateSpeedPitchBadges();
  renderVoiceCards();
  syncQuickVoiceDropdown();
  scheduleSaveUserPreferences();
  try {
    document.dispatchEvent(new CustomEvent("mehfil:voicechange", { detail: { voiceId: selectedVoiceId } }));
  } catch {}
}

function toggleFavVoice(voiceId, e) {
  toggleSingleFavorite("voices", voiceId, e);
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
    myPicksLabel.innerText = `${tUi("myPicksPrefix")} (${mehfil_fav_voices.length})`;
  }
  if (myPicksBtn) {
    if (voiceMyPicksOnly) {
      myPicksBtn.classList.add("is-active");
    } else {
      myPicksBtn.classList.remove("is-active");
    }
  }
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
  const numMin = parseFloat(minVal);
  const numMax = parseFloat(maxVal);
  const numVal = parseFloat(slider.value);
  const ratio = (!Number.isNaN(numMin) && !Number.isNaN(numMax) && !Number.isNaN(numVal) && numMax > numMin)
    ? Math.max(0, Math.min(1, (numVal - numMin) / (numMax - numMin)))
    : 0.5;
  slider.style.setProperty("--attr-min", minVal);
  slider.style.setProperty("--attr-max", maxVal);
  slider.style.setProperty("--control-value", slider.value);
  slider.style.setProperty("--slider-progress", `calc(var(--slider-thumb-size) / 2 + (100% - var(--slider-thumb-size)) * ${ratio.toFixed(4)})`);
  if (valueText) slider.setAttribute("aria-valuetext", valueText);
}

// Unified Global Audio Coordinator (prevents overlapping playback across players)
window.MehfilAudioBus = window.MehfilAudioBus || {
  stopAll(exceptKey = "") {
    if (exceptKey !== "main") {
      const mainEl = document.getElementById("audioPlayer");
      if (mainEl && !mainEl.paused) {
        try { mainEl.pause(); } catch {}
      }
    }
    if (exceptKey !== "sample") {
      const sampleEl = document.getElementById("mainVerseAudioPlayer");
      if (sampleEl && !sampleEl.paused) {
        try { sampleEl.pause(); } catch {}
      }
    }
    if (exceptKey !== "bgm") {
      if (soundscapePreviewTimer) {
        clearTimeout(soundscapePreviewTimer);
        soundscapePreviewTimer = null;
      }
      const bgmEl = document.getElementById("soundscapePreviewPlayer");
      if (bgmEl && !bgmEl.paused) {
        try { bgmEl.pause(); } catch {}
      }
      isSoundscapeTesting = false;
      const icon = document.getElementById("bgmTestIcon");
      const btn = document.getElementById("testBgmBtn");
      if (icon) icon.innerText = "▶";
      if (btn) btn.classList.remove("border-[#9A3412]");
    }
    if (exceptKey !== "audition" && window.MehfilPronunciationEngine && typeof window.MehfilPronunciationEngine.cancelActiveAudition === "function") {
      try { window.MehfilPronunciationEngine.cancelActiveAudition(); } catch {}
    }
    if (exceptKey !== "clone-ab") {
      const cloneAb = document.getElementById("cloneAbPreviewAudio");
      if (cloneAb && !cloneAb.paused) {
        try { cloneAb.pause(); } catch {}
      }
    }
    if (exceptKey !== "owner-cartesia") {
      const ownerCart = document.getElementById("ownerCartesiaAudio");
      if (ownerCart && !ownerCart.paused) {
        try { ownerCart.pause(); } catch {}
      }
    }
    if (exceptKey !== "owner-live") {
      const ownerLive = document.getElementById("ownerLiveTestAudio");
      if (ownerLive && !ownerLive.paused) {
        try { ownerLive.pause(); } catch {}
      }
    }
    if (exceptKey !== "stage-video") {
      const pubVid = document.getElementById("pubReelVideo");
      if (pubVid && !pubVid.paused) {
        try { pubVid.pause(); } catch {}
      }
    }
    if (!exceptKey && window.MehfilPWA && typeof window.MehfilPWA.updateMediaSession === "function") {
      window.MehfilPWA.updateMediaSession({ playbackState: "none" });
    }
  }
};

function _syncPwaMediaSessionForAudio(audioEl, playbackState) {
  if (!window.MehfilPWA || typeof window.MehfilPWA.updateMediaSession !== "function") return;
  const rawFirstLine = String(document.getElementById("rawInput")?.value || "")
    .trim()
    .split(/\r?\n/)[0]
    ?.trim()
    .slice(0, 64) || "Mehfil Recitation";
  const voiceInfo = _resolveDisplayedVoiceName({
    data: window.__mehfilActiveAudio?.data || {},
    meta: window.__mehfilActiveAudio?.meta || {},
    fallbackVoiceId: window.__mehfilActiveAudio?.voice || selectedVoiceId || "",
  });
  const artist = voiceInfo ? `Mehfil Voice Studio · ${voiceInfo}` : "Mehfil Voice Studio";
  const dur = Number(audioEl?.duration);
  const pos = Number(audioEl?.currentTime || 0);
  window.MehfilPWA.updateMediaSession({
    title: rawFirstLine,
    artist,
    album: "Voice to Verse (V2V)",
    playbackState,
    duration: Number.isFinite(dur) && dur > 0 ? dur : (currentAudioExpectedDuration || 0),
    position: Number.isFinite(pos) && pos >= 0 ? pos : 0,
    onPlay: audioEl ? () => {
      const key = audioEl.id === "mainVerseAudioPlayer" ? "sample" : "main";
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll(key);
      audioEl.play().catch(() => {});
    } : null,
    onPause: audioEl ? () => { try { audioEl.pause(); } catch {} } : null,
    onStop: () => {
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
    },
  });
}

function updateSpeedPitchBadges() {
  const speedSlider = document.getElementById("speedSlider");
  const pitchSlider = document.getElementById("pitchSlider");
  if (!speedSlider || !pitchSlider) return;

  const speed = clampTempo(speedSlider.value);
  const pitch = clampPitchHz(pitchSlider.value);

  const speedText = `${speed.toFixed(2)}x`;
  const speedBadge = document.getElementById("speedBadge");
  if (speedBadge) speedBadge.innerText = speedText;
  syncSliderVisual(speedSlider, speedText);

  const pitchSign = pitch >= 0 ? `+${pitch}` : `${pitch}`;
  const pitchText = `${pitchSign}Hz`;
  const pitchBadge = document.getElementById("pitchBadge");
  if (pitchBadge) pitchBadge.innerText = pitchText;
  syncSliderVisual(pitchSlider, pitchText);

  updatePitchDeliveryUI();

  try {
    document.dispatchEvent(new CustomEvent("mehfil:tempochange", { detail: { speed, pitch } }));
  } catch {}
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

  const currentSelected = document.getElementById("soundscapeSelect") ? document.getElementById("soundscapeSelect").value : "none";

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
        <button type="button" onclick="toggleSoundscapeFavFilter()" class="mt-1 text-[#9A3412] underline text-[10px]">Show all tracks</button>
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
          class="flex-1 min-w-0 flex items-center gap-1.5 text-left truncate cursor-pointer py-0.5 rounded ${isSelected ? 'font-semibold' : ''}">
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
  const select = document.getElementById("soundscapeSelect");
  if (select) {
    select.value = id;
  }
  renderSoundscapePills();
  onSoundscapeChange();
  scheduleSaveUserPreferences();
}

function onSoundscapeChange() {
  const select = document.getElementById("soundscapeSelect");
  const volumeContainer = document.getElementById("soundscapeVolumeContainer");
  if (!select) return;

  renderSoundscapePills();

  if (select.value === "none") {
    if (volumeContainer) volumeContainer.classList.add("opacity-40", "pointer-events-none");
  } else {
    if (volumeContainer) volumeContainer.classList.remove("opacity-40", "pointer-events-none");
  }
}

function getSelectedSoundscapeVolume() {
  const slider = document.getElementById("soundscapeVolumeSlider");
  if (!slider || slider.value === "") return 45;
  const parsed = parseInt(slider.value, 10);
  return Number.isNaN(parsed) ? 45 : Math.max(0, Math.min(100, parsed));
}

function updateSoundscapeVolumeBadge() {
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
    previewPlayer.volume = Math.max(0.0, Math.min(0.85, volPct / 100.0) * 0.65);
  }
  if (typeof scheduleSaveUserPreferences === "function") scheduleSaveUserPreferences();
}

let soundscapePreviewTimer = null;

function previewSoundscape() {
  const select = document.getElementById("soundscapeSelect");
  const player = document.getElementById("soundscapePreviewPlayer");
  const icon = document.getElementById("bgmTestIcon");
  const btn = document.getElementById("testBgmBtn");
  if (!select || !player) return;

  const soundscapeId = select.value;
  if (soundscapeId === "none") {
    showErrorToast("Soundscape is set to None. Select an ambient theme first.");
    return;
  }

  // Set audition player volume matching calibrated BGM mix level (capped <= 0.85 * 0.65)
  const volumePct = getSelectedSoundscapeVolume();
  player.volume = Math.max(0.0, Math.min(0.85, volumePct / 100.0) * 0.65);

  if (soundscapePreviewTimer) {
    clearTimeout(soundscapePreviewTimer);
    soundscapePreviewTimer = null;
  }

  if (!isSoundscapeTesting) {
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("bgm");
    player.src = `/api/soundscapes/preview?soundscape_id=${encodeURIComponent(soundscapeId)}&t=${Date.now()}`;
    player.load();
    player.play().then(() => {
      isSoundscapeTesting = true;
      if (icon) icon.innerText = "⏹";
      if (btn) btn.classList.add("border-[#9A3412]");
      soundscapePreviewTimer = setTimeout(() => {
        soundscapePreviewTimer = null;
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
    if (soundscapePreviewTimer) {
      clearTimeout(soundscapePreviewTimer);
      soundscapePreviewTimer = null;
    }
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
let lastTransliteratedSource = "";
let transliterateDebounceTimer = null;
let transliterateReqSeq = 0;
let transliterateAbortController = null;
let splitEditorSyncBound = false;
let isSyncingSplitScroll = false;

function detectScriptOfText(text) {
  const s = String(text || "");
  const lat = (s.match(/[A-Za-z]/g) || []).length;
  const dev = (s.match(/[\u0900-\u097F]/g) || []).length;
  const ur = (s.match(/[\u0600-\u06FF]/g) || []).length;
  if (lat >= 2 && lat >= dev && lat >= ur) return "hinglish";
  if (ur > 0 && ur >= dev) return "urdu";
  if (dev > 0) return "hindi";
  return lat > 0 ? "hinglish" : "hindi";
}

function isHinglishInputText(text) {
  const s = (text || "").trim();
  if (!s) return false;
  return detectScriptOfText(s) === "hinglish";
}

function detectActiveReciteScript() {
  const rawText = (document.getElementById("rawInput")?.value || "").trim();
  if (!rawText) return "all";
  const convertedPane = document.getElementById("hinglishConvertedPane");
  const isSplitOpen = Boolean(convertedPane && !convertedPane.classList.contains("hidden"));
  if (isSplitOpen || isHinglishInputText(rawText)) {
    return (hinglishTargetLang === "urdu" || hinglishTargetLang === "hinglish") ? hinglishTargetLang : "hindi";
  }
  return detectScriptOfText(rawText);
}

function ensureSelectedVoiceMatchesLanguage(targetLang) {
  if (!Array.isArray(allVoices) || allVoices.length === 0) return;
  if (!targetLang || targetLang === "all") return;

  const targetLower = targetLang.toLowerCase();
  const currentVoice = allVoices.find(v => v.id === selectedVoiceId);
  if (currentVoice && voiceMatchesLanguage(currentVoice, targetLower)) {
    return;
  }

  const matchingLang = allVoices.filter(v => voiceMatchesLanguage(v, targetLower));
  if (matchingLang.length === 0) return;

  // 1. Prefer pinned Favorite if it belongs to this script's language
  if (mehfil_fav_voices.length > 0) {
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
    hindi: ["hi-IN-MadhurNeural", "jay-poetic-ai", "dhruv-indian-narrator", "hi-IN-SwaraNeural", "meera-classical"],
    urdu: ["kabir-dramatic-narrator", "ur-IN-SalmanNeural", "ur-IN-GulNeural", "ur-PK-UzmaNeural"],
    hinglish: ["en-IN-AaravNeural", "en-IN-PrabhatNeural", "en-IN-AnanyaNeural", "en-IN-NeerjaNeural"]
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
  const prevVoiceId = selectedVoiceId;
  const activeScript = detectActiveReciteScript();
  voiceLangFilter = activeScript;

  if (activeScript !== "all") {
    ensureSelectedVoiceMatchesLanguage(activeScript);
  }
  if (render) {
    renderVoiceCards();
  } else {
    updateVoiceFilterButtonsUI();
    if (selectedVoiceId !== prevVoiceId) {
      syncQuickVoiceDropdown();
    }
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
        : (hinglishTargetLang === "hinglish" ? hgBox : hiBox);
      if (activeConverted && !activeConverted.classList.contains("hidden")) {
        syncScrollBetween(rawEl, activeConverted);
      }
    });
  }
  if (hiBox) hiBox.addEventListener("scroll", () => syncScrollBetween(hiBox, rawEl));
  if (urBox) urBox.addEventListener("scroll", () => syncScrollBetween(urBox, rawEl));
  if (hgBox) hgBox.addEventListener("scroll", () => syncScrollBetween(hgBox, rawEl));

  window.addEventListener("resize", () => syncSplitEditorTypography());
}

function initHinglishConverter() {
  try {
    const saved = safeStorageGet("mehfil_hinglish_target");
    if (saved === "hindi" || saved === "urdu" || saved === "hinglish") {
      hinglishTargetLang = saved;
    }
  } catch (e) {}
  bindSplitEditorControls();
  updateHinglishTargetUI();
}

function setSplitColumnsVisible(isSplit) {
  const grid = document.getElementById("shayariColumnsGrid");
  const convertedPane = document.getElementById("hinglishConvertedPane");
  const sourceHeader = document.getElementById("hinglishSourceHeader");

  if (grid) grid.classList.toggle("is-split", isSplit);
  if (convertedPane) convertedPane.classList.toggle("hidden", !isSplit);
  if (sourceHeader) sourceHeader.classList.toggle("hidden", !isSplit);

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
    : (hinglishTargetLang === "hinglish"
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
      grid.style.setProperty("--editor-font-size", "14.5px");
      grid.style.setProperty("--editor-hindi-font-size", "16.25px");
      grid.style.setProperty("--editor-urdu-font-size", "16px");
      grid.style.setProperty("--editor-line-height", "26px");
      grid.style.setProperty("--editor-hindi-line-height", "1.78");
      grid.style.setProperty("--editor-pad-y", "9px");
      grid.dataset.editorFontPx = "14.5";
      grid.dataset.editorLinePx = "26";
    } else {
      grid.style.removeProperty("--editor-font-size");
      grid.style.removeProperty("--editor-hindi-font-size");
      grid.style.removeProperty("--editor-urdu-font-size");
      grid.style.removeProperty("--editor-line-height");
      grid.style.removeProperty("--editor-hindi-line-height");
      grid.style.removeProperty("--editor-pad-y");
      grid.dataset.editorFontPx = "auto";
      grid.dataset.editorLinePx = "30";
    }
    return;
  }

  let fontPx = 14;
  let urduPx = 15.5;
  let linePx = 24;

  if (longestLine <= 30 && totalLines <= 6) {
    fontPx = 15;
    urduPx = 16.5;
    linePx = 26;
  } else if (longestLine <= 42 && totalLines <= 10) {
    fontPx = 14;
    urduPx = 15.5;
    linePx = 24;
  } else if (longestLine <= 56 && totalLines <= 14) {
    fontPx = 13;
    urduPx = 14.5;
    linePx = 22;
  } else {
    fontPx = 12.25;
    urduPx = 13.75;
    linePx = 21;
  }

  const gridWidth = grid.clientWidth || 0;
  if (gridWidth > 0) {
    const colWidth = gridWidth >= 640 ? (gridWidth - 10) / 2 : gridWidth;
    if (colWidth < 390) {
      fontPx = Math.max(12, fontPx - 0.75);
      urduPx = Math.max(13, urduPx - 0.75);
      linePx = Math.max(20, linePx - 1);
    }
  }

  const hindiPx = fontPx + 1.75;
  grid.style.setProperty("--editor-font-size", `${fontPx}px`);
  grid.style.setProperty("--editor-hindi-font-size", `${hindiPx}px`);
  grid.style.setProperty("--editor-urdu-font-size", `${urduPx}px`);
  grid.style.setProperty("--editor-line-height", `${linePx}px`);
  grid.style.setProperty("--editor-hindi-line-height", "1.78");
  grid.style.setProperty("--editor-pad-y", "8px");
  grid.dataset.editorFontPx = String(fontPx);
  grid.dataset.editorHindiFontPx = String(hindiPx);
  grid.dataset.editorUrduFontPx = String(urduPx);
  grid.dataset.editorLinePx = String(linePx);
}

function updateHinglishTargetUI() {
  const target = (hinglishTargetLang === "urdu" || hinglishTargetLang === "hinglish") ? hinglishTargetLang : "hindi";

  // Sync single unified script-mode switcher buttons (aria-pressed)
  const btnHi = document.getElementById("scriptModeBtnHindi");
  const btnUr = document.getElementById("scriptModeBtnUrdu");
  const btnHg = document.getElementById("scriptModeBtnHinglish");
  if (btnHi) btnHi.setAttribute("aria-pressed", target === "hindi" ? "true" : "false");
  if (btnUr) btnUr.setAttribute("aria-pressed", target === "urdu" ? "true" : "false");
  if (btnHg) btnHg.setAttribute("aria-pressed", target === "hinglish" ? "true" : "false");

  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  const hgBox = document.getElementById("convertedHinglishText");
  if (hiBox) hiBox.classList.toggle("hidden", target !== "hindi");
  if (urBox) urBox.classList.toggle("hidden", target !== "urdu");
  if (hgBox) hgBox.classList.toggle("hidden", target !== "hinglish");

  const paneLabel = document.getElementById("convertedPaneLabel");
  if (paneLabel) {
    paneLabel.textContent = target === "urdu"
      ? "اردو (Urdu Nastaliq)"
      : (target === "hinglish" ? "Hinglish (Roman)" : "हिंदी (Devanagari)");
  }

  // Keep rawInput direction aligned when user writes directly in Urdu
  const rawEl = document.getElementById("rawInput");
  if (rawEl && !isHinglishInputText(rawEl.value || "")) {
    rawEl.dir = target === "urdu" ? "rtl" : "auto";
    rawEl.classList.toggle("poetry-editor-urdu", target === "urdu");
  }

  syncSplitEditorTypography();
  if (typeof populateStudioVoiceSelect === "function") {
    populateStudioVoiceSelect();
  }
  if (window.MehfilCrossSync && typeof window.MehfilCrossSync.onScriptModeChanged === "function") {
    window.MehfilCrossSync.onScriptModeChanged(target);
  }
}

function syncSourcePaneHeaderLabel(rawScript) {
  const labelEl = document.querySelector('#hinglishSourceHeader span[data-i18n="hinglishInputTitle"]');
  if (!labelEl) return;
  if (rawScript === "hindi") {
    labelEl.textContent = "हिंदी (Source)";
  } else if (rawScript === "urdu") {
    labelEl.textContent = "اردو (Source)";
  } else {
    labelEl.textContent = tUi("hinglishInputTitle");
  }
}

function setHinglishReciteTarget(lang) {
  if (lang !== "hindi" && lang !== "urdu" && lang !== "hinglish") return;
  hinglishTargetLang = lang;
  try {
    safeStorageSet("mehfil_hinglish_target", lang);
  } catch (e) {}
  updateHinglishTargetUI();
  syncVoiceEngineToActiveScript({ render: true });
}

function onConvertedScriptEdit(lang) {
  if (lang !== "hindi" && lang !== "urdu" && lang !== "hinglish") return;
  const originId = lang === "urdu"
    ? "convertedUrduText"
    : (lang === "hinglish" ? "convertedHinglishText" : "convertedHindiText");
  const originEl = document.getElementById(originId);
  const text = originEl ? originEl.value : "";

  if (hinglishTargetLang !== lang) {
    hinglishTargetLang = lang;
    updateHinglishTargetUI();
  }

  clearTimeout(transliterateDebounceTimer);
  transliterateDebounceTimer = setTimeout(() => {
    syncScriptsFromSource(text, lang, originId);
  }, 220);
}

function onRawScriptChanged(text) {
  const rawStr = String(text || "");
  if (!rawStr.trim()) {
    setSplitColumnsVisible(false);
    lastTransliteratedSource = "";
    clearTimeout(transliterateDebounceTimer);
    ["convertedHindiText", "convertedUrduText", "convertedHinglishText"].forEach((id) => {
      const box = document.getElementById(id);
      if (box) box.value = "";
    });
    syncVoiceEngineToActiveScript({ render: true });
    return;
  }

  const rawScript = detectScriptOfText(rawStr);
  syncSourcePaneHeaderLabel(rawScript);

  // If user starts typing Hinglish while target was hinglish, auto-open live Hindi split
  const convertedPane = document.getElementById("hinglishConvertedPane");
  const wasSplitOpen = Boolean(convertedPane && !convertedPane.classList.contains("hidden"));
  if (rawScript === "hinglish" && !wasSplitOpen && hinglishTargetLang === "hinglish") {
    hinglishTargetLang = "hindi";
    updateHinglishTargetUI();
  }

  // Show split whenever target script differs from rawInput's script
  const shouldSplit = (hinglishTargetLang !== rawScript);
  setSplitColumnsVisible(shouldSplit);

  syncVoiceEngineToActiveScript({ render: true });

  clearTimeout(transliterateDebounceTimer);
  if (shouldSplit) {
    transliterateDebounceTimer = setTimeout(() => {
      syncScriptsFromSource(rawStr, rawScript, "rawInput");
    }, 180);
  }
}

function sanitizeTextForHinglishBox(text) {
  const s = String(text || "");
  if (!/[\u0900-\u097F\u0600-\u06FF]/.test(s)) return s;
  if (!window.MehfilCrossSync || typeof window.MehfilCrossSync.ensureStrictScript !== "function") {
    return s.replace(/[\u0900-\u097F\u0600-\u06FF]+/g, "");
  }
  return s.replace(/[\u0900-\u097F\u0600-\u06FF]+/g, (tok) => window.MehfilCrossSync.ensureStrictScript(tok, "hinglish") || "");
}

async function syncScriptsFromSource(sourceText, sourceLang, originBoxId = "rawInput") {
  const text = String(sourceText ?? "");
  const srcLang = (sourceLang === "hindi" || sourceLang === "urdu" || sourceLang === "hinglish")
    ? sourceLang
    : detectScriptOfText(text);

  const rawEl = document.getElementById("rawInput");
  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  const hgBox = document.getElementById("convertedHinglishText");

  if (!text.trim()) {
    if (originBoxId !== "rawInput" && rawEl) rawEl.value = "";
    if (originBoxId !== "convertedHindiText" && hiBox) hiBox.value = "";
    if (originBoxId !== "convertedUrduText" && urBox) urBox.value = "";
    if (originBoxId !== "convertedHinglishText" && hgBox) hgBox.value = "";
    lastTransliteratedSource = "";
    return null;
  }

  const seq = ++transliterateReqSeq;
  if (transliterateAbortController) {
    try { transliterateAbortController.abort(); } catch (e) {}
  }
  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  transliterateAbortController = controller;
  try {
    const res = await fetch("/api/transliterate", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ script: text, source_script: srcLang }),
      signal: controller ? controller.signal : undefined,
    });
    if (!res.ok) return null;
    const data = await _readResponseJsonSafe(res);
    if (seq !== transliterateReqSeq) return null;

    let hiOut = typeof data.hindi === "string" ? data.hindi : "";
    let urOut = typeof data.urdu === "string" ? data.urdu : "";
    let hgOut = typeof data.hinglish === "string" ? data.hinglish : "";

    // Apply only verified single-word learned spellings to converted outputs (NEVER mutate originBoxId!)
    if (window.MehfilCrossSync && typeof window.MehfilCrossSync.applyLearnedToText === "function") {
      if (srcLang === "hinglish") {
        hiOut = window.MehfilCrossSync.applyLearnedToText(text, hiOut, "hindi");
        urOut = window.MehfilCrossSync.applyLearnedToText(text, urOut, "urdu");
      } else if (srcLang === "hindi") {
        hgOut = window.MehfilCrossSync.applyLearnedToText(text, hgOut, "hinglish");
        urOut = window.MehfilCrossSync.applyLearnedToText(text, urOut, "urdu");
      }
    }

    // Update ONLY the sibling panes — never touch originBoxId so user's cursor & spaces are 100% preserved!
    if (hiBox && originBoxId !== "convertedHindiText") hiBox.value = hiOut;
    if (urBox && originBoxId !== "convertedUrduText") urBox.value = urOut;
    if (hgBox && originBoxId !== "convertedHinglishText") hgBox.value = sanitizeTextForHinglishBox(hgOut);

    if (rawEl && originBoxId !== "rawInput") {
      const rawExpected = detectScriptOfText(rawEl.value || "");
      const nextRaw = rawExpected === "hinglish"
        ? sanitizeTextForHinglishBox(hgOut)
        : (rawExpected === "urdu" ? urOut : hiOut);
      if (typeof nextRaw === "string" && rawEl.value !== nextRaw) {
        rawEl.value = nextRaw;
        saveRawScriptDraft(nextRaw);
      }
    }

    lastTransliteratedSource = rawEl ? rawEl.value : text;
    syncSourcePaneHeaderLabel(detectScriptOfText(rawEl ? rawEl.value : text));
    syncSplitEditorTypography();
    return data;
  } catch (e) {
    if (e && e.name === "AbortError") return null;
    console.warn("Bidirectional script sync failed:", e);
    return null;
  } finally {
    if (transliterateAbortController === controller) {
      transliterateAbortController = null;
    }
  }
}

function triggerBidirectionalScriptSync(originEl) {
  if (!originEl) return;
  const id = originEl.id;
  if (id === "convertedHindiText") {
    clearTimeout(transliterateDebounceTimer);
    syncScriptsFromSource(originEl.value, "hindi", id);
  } else if (id === "convertedUrduText") {
    clearTimeout(transliterateDebounceTimer);
    syncScriptsFromSource(originEl.value, "urdu", id);
  } else if (id === "convertedHinglishText") {
    clearTimeout(transliterateDebounceTimer);
    syncScriptsFromSource(originEl.value, "hinglish", id);
  } else if (id === "rawInput") {
    const convertedPane = document.getElementById("hinglishConvertedPane");
    const isSplitOpen = Boolean(convertedPane && !convertedPane.classList.contains("hidden"));
    if (isSplitOpen) {
      clearTimeout(transliterateDebounceTimer);
      syncScriptsFromSource(originEl.value, detectScriptOfText(originEl.value), "rawInput");
    }
  }
}

window.detectScriptOfText = detectScriptOfText;
window.syncScriptsFromSource = syncScriptsFromSource;
window.triggerBidirectionalScriptSync = triggerBidirectionalScriptSync;
window.setSplitColumnsVisible = setSplitColumnsVisible;
window.syncSourcePaneHeaderLabel = syncSourcePaneHeaderLabel;

async function resolveScriptForRecitation() {
  const rawText = document.getElementById("rawInput")?.value?.trim() || "";
  if (!rawText) return { script: "", sourceScript: null, scriptMode: null };

  const rawScript = detectScriptOfText(rawText);
  const convertedPane = document.getElementById("hinglishConvertedPane");
  const isSplitOpen = Boolean(convertedPane && !convertedPane.classList.contains("hidden"));

  if (!isSplitOpen && rawScript !== "hinglish") {
    return { script: rawText, sourceScript: null, scriptMode: rawScript };
  }

  // Ensure latest split conversion has settled before reciting
  clearTimeout(transliterateDebounceTimer);
  const fullRaw = document.getElementById("rawInput")?.value || "";
  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  const hgBox = document.getElementById("convertedHinglishText");
  const activeTarget = (hinglishTargetLang === "urdu" || hinglishTargetLang === "hindi" || hinglishTargetLang === "hinglish")
    ? hinglishTargetLang
    : "hindi";
  hinglishTargetLang = activeTarget;

  if (activeTarget === rawScript) {
    return { script: rawText, sourceScript: rawText, scriptMode: activeTarget };
  }

  const targetBox = activeTarget === "urdu" ? urBox : (activeTarget === "hinglish" ? hgBox : hiBox);
  if (lastTransliteratedSource !== fullRaw || !targetBox?.value.trim()) {
    await syncScriptsFromSource(fullRaw, rawScript, "rawInput");
  }

  let chosen = rawText;
  if (activeTarget === "urdu") {
    chosen = urBox?.value?.trim() || rawText;
  } else if (activeTarget === "hinglish") {
    chosen = hgBox?.value?.trim() || rawText;
  } else {
    chosen = hiBox?.value?.trim() || rawText;
  }

  return {
    script: chosen,
    sourceScript: rawText,
    scriptMode: activeTarget
  };
}

function _formatCompactDuration(sec) {
  const num = Number(sec);
  if (!Number.isFinite(num) || num <= 0) return "";
  const totalSec = Math.round(num);
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

function saveRawScriptDraft(text) {
  try {
    const value = String(text ?? "");
    safeStorageSet("mehfil_raw_script", value);
    if (value.trim()) {
      const drafts = JSON.parse(safeStorageGet("mehfil_recent_drafts") || "[]");
      const title = value.trim().split(/\r?\n/)[0].slice(0, 42) || "Untitled draft";
      const existingIdx = drafts.findIndex((draft) => draft.id === "current");
      const prev = existingIdx >= 0 ? drafts[existingIdx] : null;
      const sameText = prev && String(prev.text || "").trim() === value.trim();
      const curPitch = clampPitchHz(document.getElementById("pitchSlider")?.value ?? "0");
      const curTempo = clampTempo(document.getElementById("speedSlider")?.value ?? "0.96");
      const current = { id: "current", title, text: value, updatedAt: Date.now(), pitch_hz: curPitch, tempo: curTempo };
      if (sameText && Number.isFinite(Number(prev.durationSec)) && Number(prev.durationSec) > 0) {
        current.durationSec = Number(prev.durationSec);
        if (prev.audioUrl) current.audioUrl = prev.audioUrl;
      }
      if (existingIdx >= 0) drafts.splice(existingIdx, 1);
      drafts.unshift(current);
      safeStorageSet("mehfil_recent_drafts", JSON.stringify(drafts.slice(0, 8)));
      renderRecentDrafts();
    }
  } catch (e) {}
}

function _recordDraftAudioMetadata(sourceText, durationSec, audioUrl) {
  const dur = Number(durationSec);
  const cleanSrc = String(sourceText || "").trim();
  if (!cleanSrc || !Number.isFinite(dur) || dur <= 0) return;
  try {
    const drafts = JSON.parse(safeStorageGet("mehfil_recent_drafts") || "[]");
    if (!Array.isArray(drafts)) return;
    let updated = false;
    drafts.forEach((d) => {
      if (d && String(d.text || "").trim() === cleanSrc) {
        d.durationSec = Math.round(dur * 10) / 10;
        if (audioUrl && !String(audioUrl).startsWith("data:")) {
          d.audioUrl = String(audioUrl);
        }
        updated = true;
      }
    });
    if (updated) {
      safeStorageSet("mehfil_recent_drafts", JSON.stringify(drafts.slice(0, 8)));
      renderRecentDrafts();
    }
  } catch (e) {}
}

function _formatHindiRelativeTime(updatedAt) {
  const diffMins = Math.max(0, Math.round((Date.now() - Number(updatedAt || Date.now())) / 60000));
  if (currentUiLang === "en") {
    if (diffMins < 1) return "Just now";
    if (diffMins < 60) return `${diffMins} min ago`;
    const hrs = Math.round(diffMins / 60);
    if (hrs < 24) return `${hrs} hr ago`;
    return new Date(updatedAt).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
  }
  if (diffMins < 1) return "अभी-अभी";
  if (diffMins < 60) return `${diffMins} मिनट पहले`;
  const hrs = Math.round(diffMins / 60);
  if (hrs < 24) return `${hrs} घंटा पहले`;
  return new Date(updatedAt).toLocaleDateString("hi-IN", { day: "numeric", month: "short" });
}

function _getEffectiveRecentDrafts() {
  let drafts = [];
  try { drafts = JSON.parse(safeStorageGet("mehfil_recent_drafts") || "[]"); } catch (e) {}
  if (!Array.isArray(drafts) || drafts.length < 2) {
    const now = Date.now();
    const existingTexts = new Set((drafts || []).map(d => (d.text || "").trim()));
    const merged = [...(drafts || [])];
    SEEDED_MEHFIL_DRAFTS.forEach(s => {
      if (!existingTexts.has(s.text.trim())) {
        merged.push({ id: s.id, title: s.title, text: s.text, updatedAt: now - s.minsAgo * 60000 });
      }
    });
    return merged.slice(0, 8);
  }
  return drafts;
}

function renderRecentDrafts() {}

function _syncHeaderNavActiveTab(activeTab = "studio") {
  const studioBtn = document.getElementById("navTabStudio");
  const favBtn = document.getElementById("quickFavMenuBtn");
  const isSaved = activeTab === "saved";
  if (studioBtn) {
    studioBtn.classList.toggle("is-active", !isSaved);
    if (isSaved) studioBtn.removeAttribute("aria-current");
    else studioBtn.setAttribute("aria-current", "page");
  }
  if (favBtn) {
    favBtn.classList.toggle("is-active", isSaved);
    if (isSaved) favBtn.setAttribute("aria-current", "page");
    else favBtn.removeAttribute("aria-current");
  }
}

const _STALE_STAGE_KEYS = new Set([
  "visual", "visual-post", "visualpost", "cover", "cover-studio", "coverstudio",
  "reel", "reel-studio", "reelstudio", "publish", "publish-studio", "publishstudio",
]);

function _remapStaleVisualStage() {
  let targetTab = null;
  let focusCover = false;
  let shouldOpenPublish = false;
  ["mehfil_active_stage", "mehfil_studio_stage", "mehfil_nav_view"].forEach((k) => {
    try {
      const val = String(safeStorageGet(k) || "").trim().toLowerCase().replace(/^#/, "");
      if (_STALE_STAGE_KEYS.has(val)) {
        shouldOpenPublish = true;
        if (val.includes("cover")) focusCover = true;
        if (val.includes("reel")) targetTab = "reel";
        safeStorageRemove(k);
      }
    } catch {}
  });
  const rawHash = String(window.location.hash || "").trim().toLowerCase().replace(/^#\/?/, "");
  if (_STALE_STAGE_KEYS.has(rawHash)) {
    shouldOpenPublish = true;
    if (rawHash.includes("cover")) focusCover = true;
    if (rawHash.includes("reel")) targetTab = "reel";
    try {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    } catch {}
  }
  setStudioNavView();
  if (shouldOpenPublish) {
    setTimeout(() => {
      window.MehfilPublishUI?.openPublishDialog?.({ focusCover, previewTab: targetTab || "post" });
    }, 0);
  }
}

let activeWizardStep = 1;
let visualOnlySkipped = false;

function isWizardAudioReady() {
  const mainAudio = document.getElementById("audioPlayer");
  const mainSrc = mainAudio ? String(mainAudio.getAttribute("src") || mainAudio.currentSrc || "").trim() : "";
  const hasRealAudioEl = Boolean(mainSrc && mainSrc !== _SILENT_WAV_DATA_URI);
  return Boolean(
    currentAudioUrl
    || window.__mehfilActiveAudio?.url
    || hasRealAudioEl
  );
}

function isStep2Unlocked() {
  const attachedCount = Number(window.MehfilInstaCard?.getAttachedPostSlides?.()?.readyCount || 0);
  return Boolean(isWizardAudioReady() || visualOnlySkipped || attachedCount > 0);
}

function syncWizardStep2Preview() {
  const slidesInfo = window.MehfilInstaCard?.getAttachedPostSlides?.() || {};
  const slides = Array.isArray(slidesInfo.slides) ? slidesInfo.slides : [];
  const coverIdx = Math.max(0, Math.min(slides.length - 1, Number(slidesInfo.coverSlideIndex || 0)));
  const activeSlide = slides[coverIdx] || slides[0] || null;
  const imgEl = document.getElementById("wizardStep2PreviewImg");
  const emptyEl = document.getElementById("wizardStep2PreviewPlaceholder");
  const modePill = document.getElementById("wizardStep2ModePill");
  const assetBadge = document.getElementById("wizardStep2AssetBadge");
  const slideBadge = document.getElementById("wizardStep2SlideCountBadge");
  const clearBtn = document.getElementById("wizardStep2ClearVisualBtn");

  if (modePill) {
    modePill.textContent = isWizardAudioReady() ? "Audio + Visual Post" : "Visual-Only Post";
  }

  const readyCount = Number(slidesInfo.readyCount || 0);
  const srcUrl = activeSlide?.attachedPost?.objectUrl || "";
  if (imgEl && emptyEl) {
    if (readyCount > 0 && srcUrl) {
      if (imgEl.getAttribute("src") !== srcUrl) imgEl.setAttribute("src", srcUrl);
      imgEl.hidden = false;
      imgEl.classList.remove("hidden");
      emptyEl.hidden = true;
      emptyEl.classList.add("hidden");
    } else {
      imgEl.removeAttribute("src");
      imgEl.hidden = true;
      imgEl.classList.add("hidden");
      emptyEl.hidden = false;
      emptyEl.classList.remove("hidden");
    }
  }
  if (assetBadge) {
    assetBadge.textContent = readyCount > 0
      ? `${activeSlide?.attachedPost?.sourceLabel || "Visual"} · ${activeSlide?.attachedPost?.ratio || slidesInfo.aspectRatio || "1:1"}`
      : "No visual attached yet";
  }
  if (slideBadge) {
    slideBadge.textContent = readyCount > 0
      ? `${readyCount} slide${readyCount > 1 ? "s" : ""} ready`
      : "0 slides ready";
  }
  if (clearBtn) {
    clearBtn.hidden = readyCount <= 0;
    clearBtn.classList.toggle("hidden", readyCount <= 0);
  }
}

function syncStudioWizardUi() {
  const root = document.getElementById("studioViewRoot");
  const step1UnlockedNext = isStep2Unlocked();
  const audioReady = isWizardAudioReady();

  if (root) {
    root.dataset.wizardStep = String(activeWizardStep);
  }

  [1, 2, 3].forEach((n) => {
    const panel = document.getElementById(`wizardStep${n}Panel`);
    const active = activeWizardStep === n;
    if (panel) {
      panel.hidden = !active;
      panel.classList.toggle("hidden", !active);
    }
    const tab = document.getElementById(`wizardTabStep${n}`);
    if (tab) {
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-current", active ? "step" : "false");
      if (n === 2) {
        tab.classList.toggle("is-locked", !step1UnlockedNext);
        tab.setAttribute("aria-disabled", step1UnlockedNext ? "false" : "true");
      } else {
        tab.classList.remove("is-locked");
        tab.setAttribute("aria-disabled", "false");
      }
    }
  });

  const next1Btn = document.getElementById("wizardNextStep1Btn");
  if (next1Btn) {
    next1Btn.disabled = !step1UnlockedNext;
    next1Btn.setAttribute("aria-disabled", step1UnlockedNext ? "false" : "true");
  }
  const skipBtn = document.getElementById("wizardSkipAudioBtn");
  if (skipBtn) {
    skipBtn.classList.toggle("opacity-75", audioReady);
  }
  const hintEl = document.getElementById("wizardStep1StatusHint");
  if (hintEl) {
    if (audioReady) {
      hintEl.textContent = "✓ Master audio ready — continue to Step 2 (Visuals) or Publish Studio.";
    } else if (visualOnlySkipped) {
      hintEl.textContent = "✓ Visual-Only mode enabled — click Next → to craft your visual.";
    } else {
      hintEl.textContent = "Recite audio above to unlock Next → (or pick Skip Audio for a visual post).";
    }
  }
  if (activeWizardStep === 2) {
    syncWizardStep2Preview();
  }
}

function setStudioWizardStep(step, opts = {}) {
  const num = Math.max(1, Math.min(3, Number(step) || 1));
  if (num === 2 && !isStep2Unlocked() && !opts.allowDirect) {
    if (typeof showFavToast === "function") {
      showFavToast("Recite audio first or click 'Skip Audio · Visual Only'.", false);
    }
    return false;
  }
  const root = document.getElementById("studioViewRoot");
  if (root) root.dataset.navView = "studio";
  _syncHeaderNavActiveTab("studio");

  if (activeWizardStep === 3 && num !== 3) {
    const pubVid = document.getElementById("pubReelVideo");
    if (pubVid && !pubVid.paused) {
      try { pubVid.pause(); } catch {}
    }
  }

  activeWizardStep = num;
  syncStudioWizardUi();

  if (num === 3 && !opts.skipPublishSync) {
    window.MehfilPublishUI?.openPublishDialog?.({ scrollToStep: Boolean(opts.scrollToStep) });
  } else if (num === 2) {
    syncWizardStep2Preview();
  }
  return true;
}

function skipAudioForVisualOnly() {
  visualOnlySkipped = true;
  syncStudioWizardUi();
  setStudioWizardStep(2, { allowDirect: true });
}

function setStudioNavView() {
  const root = document.getElementById("studioViewRoot");
  if (root) root.dataset.navView = "studio";
  _syncHeaderNavActiveTab("studio");
  syncStudioWizardUi();
}
window.setStudioNavView = setStudioNavView;
window.setStudioWizardStep = setStudioWizardStep;
window.skipAudioForVisualOnly = skipAudioForVisualOnly;
window.syncStudioWizardUi = syncStudioWizardUi;

function clearInput(opts = {}) {
  const rawEl = document.getElementById("rawInput");
  const introEl = document.getElementById("introStoryText");
  const hasContent = Boolean((rawEl && rawEl.value.trim()) || (introEl && introEl.value.trim()));
  if (hasContent && !opts?.force) {
    const ok = window.confirm("Clear your current poem and intro story from the editor?");
    if (!ok) return;
  }
  if (rawEl) rawEl.value = "";
  if (introEl) {
    introEl.value = "";
    try { safeStorageRemove("mehfil_intro_story_text"); } catch {}
    if (typeof updateIntroWordMeter === "function") updateIntroWordMeter();
  }
  saveRawScriptDraft("");
  const hiBox = document.getElementById("convertedHindiText");
  const urBox = document.getElementById("convertedUrduText");
  const hgBox = document.getElementById("convertedHinglishText");
  if (hiBox) hiBox.value = "";
  if (urBox) urBox.value = "";
  if (hgBox) hgBox.value = "";
  lastTransliteratedSource = "";
  clearTimeout(transliterateDebounceTimer);
  setSplitColumnsVisible(false);
  syncVoiceEngineToActiveScript({ render: true });
  currentAudioUrl = "";
  currentAudioR2Url = "";
  currentAudioExpectedDuration = 0;
  visualOnlySkipped = false;
  const mainAudio = document.getElementById("audioPlayer");
  if (mainAudio) {
    try { mainAudio.pause(); } catch {}
    mainAudio.removeAttribute("src");
  }
  hideInlineVoicePlayer();
  window.__mehfilPoemOverrides = {};
  window.__mehfilPoemOverrideMeta = {};
  window.__mehfilActiveAudio = null;
  if (typeof renderPoemOverridesStatus === "function") renderPoemOverridesStatus();
  const mpBadge = document.getElementById("mainPlayerEngineBadge");
  if (mpBadge) mpBadge.classList.add("hidden");
  const insp = document.getElementById("ownerSpokenInspector");
  if (insp) {
    insp.classList.add("hidden");
    insp.removeAttribute("open");
  }
}

// Toast Notification
let errorToastTimer = null;

function showErrorToast(msg) {
  const toast = document.getElementById("errorToast");
  const msgEl = document.getElementById("errorToastMessage");
  if (toast && msgEl) {
    msgEl.innerText = msg;
    toast.classList.remove("hidden");
    if (errorToastTimer) clearTimeout(errorToastTimer);
    errorToastTimer = setTimeout(() => hideErrorToast(), 7000);
  }
}

function hideErrorToast() {
  if (errorToastTimer) {
    clearTimeout(errorToastTimer);
    errorToastTimer = null;
  }
  const toast = document.getElementById("errorToast");
  if (toast) toast.classList.add("hidden");
}

// Real-Time Canvas Waveform Visualizer (runs rAF ONLY during active playback)
function setupWaveformCanvas() {
  const canvas = document.getElementById("waveformCanvas");
  const audio = document.getElementById("audioPlayer");
  if (!canvas || !audio) return;

  const ctx = canvas.getContext("2d");

  function drawIdleFrame() {
    const width = canvas.width;
    const height = canvas.height;
    ctx.clearRect(0, 0, width, height);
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

  function stopWaveformLoop() {
    if (canvasAnimId) {
      cancelAnimationFrame(canvasAnimId);
      canvasAnimId = null;
    }
    drawIdleFrame();
  }

  function draw() {
    if (audio.paused || audio.ended) {
      stopWaveformLoop();
      return;
    }

    canvasAnimId = requestAnimationFrame(draw);
    const width = canvas.width;
    const height = canvas.height;
    ctx.clearRect(0, 0, width, height);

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
  }

  drawIdleFrame();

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
    if (!canvasAnimId) {
      canvasAnimId = requestAnimationFrame(draw);
    }
  });

  audio.addEventListener("pause", stopWaveformLoop);
  audio.addEventListener("ended", stopWaveformLoop);
}

function _formatCompactMinSec(sec) {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

let _inlineVoicePlayerDismissed = false;

function hideInlineVoicePlayer() {
  _inlineVoicePlayerDismissed = true;
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
  const sampleAudio = document.getElementById("mainVerseAudioPlayer");
  if (sampleAudio) {
    try { sampleAudio.pause(); } catch {}
    try { sampleAudio.currentTime = 0; } catch {}
  }
  const mainAudio = document.getElementById("audioPlayer");
  if (mainAudio) {
    try { mainAudio.pause(); } catch {}
    try { mainAudio.currentTime = 0; } catch {}
  }
  const autoPrompt = document.getElementById("mainPlayerAutoplayPrompt");
  if (autoPrompt) autoPrompt.classList.add("hidden");
  ["quickSampleBar", "composerMiniPlayer"].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.hidden = true;
    el.classList.add("hidden");
    el.style.display = "none";
  });
  const playIcon = document.getElementById("quickSampleIcon");
  if (playIcon) playIcon.innerText = "▶";
  const miniIcon = document.getElementById("composerMiniPlayIcon");
  if (miniIcon) miniIcon.textContent = "▶";
  const sampleSeek = document.getElementById("quickSampleSeek");
  if (sampleSeek) { sampleSeek.value = "0"; syncSliderVisual(sampleSeek, "0%"); }
  const miniSeek = document.getElementById("composerMiniSeek");
  if (miniSeek) { miniSeek.value = "0"; syncSliderVisual(miniSeek, "0%"); }
}
window.hideInlineVoicePlayer = hideInlineVoicePlayer;

function showInlineVoicePlayer(mode = "sample") {
  _inlineVoicePlayerDismissed = false;
  const sampleBar = document.getElementById("quickSampleBar");
  const miniStrip = document.getElementById("composerMiniPlayer");
  if (mode === "sample") {
    if (sampleBar) {
      sampleBar.hidden = false;
      sampleBar.classList.remove("hidden");
      sampleBar.style.display = "";
    }
    if (miniStrip) {
      miniStrip.hidden = true;
      miniStrip.classList.add("hidden");
      miniStrip.style.display = "none";
    }
  } else {
    if (sampleBar) {
      sampleBar.hidden = true;
      sampleBar.classList.add("hidden");
      sampleBar.style.display = "none";
    }
    if (miniStrip) {
      miniStrip.hidden = false;
      miniStrip.classList.remove("hidden");
      miniStrip.style.display = "";
    }
  }
}
window.showInlineVoicePlayer = showInlineVoicePlayer;

function _syncComposerMiniPlayer() {
  const audio = document.getElementById("audioPlayer");
  const container = document.getElementById("composerMiniPlayer");
  const playBtn = document.getElementById("composerMiniPlayBtn");
  const playIcon = document.getElementById("composerMiniPlayIcon");
  const timeEl = document.getElementById("composerMiniTime");
  const seekEl = document.getElementById("composerMiniSeek");
  const statusEl = document.getElementById("composerMiniStateLabel");
  if (!container) return;

  const sampleBar = document.getElementById("quickSampleBar");
  const isSampleVisible = Boolean(sampleBar && !sampleBar.hidden && !sampleBar.classList.contains("hidden"));
  const hasAudio = Boolean(audio && (audio.currentSrc || audio.getAttribute("src")) && currentAudioUrl);
  const rawMetaDur = (audio && Number.isFinite(audio.duration) && audio.duration > 0) ? audio.duration : 0;
  const dur = rawMetaDur > 0 ? rawMetaDur : (hasAudio && currentAudioExpectedDuration > 0 ? currentAudioExpectedDuration : 0);
  const cur = (audio && Number.isFinite(audio.currentTime) && audio.currentTime >= 0) ? audio.currentTime : 0;

  const showMini = Boolean(hasAudio && !isSampleVisible && !_inlineVoicePlayerDismissed);
  container.hidden = !showMini;
  container.classList.toggle("hidden", !showMini);
  container.style.display = showMini ? "" : "none";
  container.classList.toggle("is-empty", !hasAudio);
  if (playBtn) playBtn.setAttribute("aria-disabled", hasAudio ? "false" : "true");
  if (seekEl) {
    seekEl.disabled = !(hasAudio && rawMetaDur > 0);
    if (hasAudio && dur > 0) {
      const pct = Math.min(100, Math.max(0, (cur / dur) * 100));
      seekEl.value = pct;
      syncSliderVisual(seekEl, `${Math.round(pct)}%`);
    } else {
      seekEl.value = "0";
      syncSliderVisual(seekEl, "0%");
    }
  }
  if (playIcon) {
    playIcon.textContent = (hasAudio && audio && !audio.paused && !audio.ended) ? "⏸" : "▶";
  }
  if (typeof syncStudioWizardUi === "function") syncStudioWizardUi();
  if (timeEl) {
    if (!hasAudio) {
      timeEl.textContent = "00:00 / 00:00";
    } else if (dur > 0) {
      timeEl.textContent = `${formatSeconds(cur)} / ${formatSeconds(dur)}`;
    } else {
      timeEl.textContent = `${formatSeconds(cur)} / 00:00`;
    }
  }
  if (statusEl) {
    if (!hasAudio) {
      statusEl.textContent = typeof tUi === "function" ? tUi("readyToRecite") : "Ready to recite";
    } else {
      statusEl.textContent = (audio && !audio.paused) ? "Playing" : "Master ready";
    }
  }
}

// Custom Player Controls & Mehfil Stage Sync
function setupCustomAudioPlayer() {
  const audio = document.getElementById("audioPlayer");
  const seekBar = document.getElementById("audioSeekBar");
  const timecode = document.getElementById("audioTimecode");
  const icon = document.getElementById("playPauseIcon");

  if (!audio) return;
  syncSliderVisual(seekBar, "0%");
  _syncComposerMiniPlayer();

  const updateProgressDisplays = () => {
    _syncComposerMiniPlayer();
    if (audio.duration && !isNaN(audio.duration)) {
      const pct = (audio.currentTime / audio.duration) * 100;
      const pctText = `${Math.round(pct)}%`;
      if (seekBar) {
        seekBar.value = pct;
        syncSliderVisual(seekBar, pctText);
      }
      const formatted = `${formatSeconds(audio.currentTime)} / ${formatSeconds(audio.duration)}`;
      if (timecode) timecode.innerText = formatted;
    }
  };

  audio.addEventListener("loadedmetadata", () => {
    updateProgressDisplays();
    if (audio.duration && Number.isFinite(audio.duration) && audio.duration > 0) {
      const activeRaw = (document.getElementById("rawInput")?.value || "").trim();
      if (activeRaw) _recordDraftAudioMetadata(activeRaw, audio.duration, currentAudioR2Url || currentAudioUrl);
    }
  });
  audio.addEventListener("durationchange", updateProgressDisplays);
  audio.addEventListener("timeupdate", updateProgressDisplays);

  audio.addEventListener("play", () => {
    if (icon) icon.innerText = "⏸";
    _syncComposerMiniPlayer();
    _syncPwaMediaSessionForAudio(audio, "playing");
  });

  audio.addEventListener("pause", () => {
    if (icon) icon.innerText = "▶";
    _syncComposerMiniPlayer();
    _syncPwaMediaSessionForAudio(audio, "paused");
  });

  audio.addEventListener("ended", () => {
    if (icon) icon.innerText = "▶";
    _syncComposerMiniPlayer();
    _syncPwaMediaSessionForAudio(audio, "none");
  });

  const downloadBtn = document.getElementById("downloadBtn");
  if (downloadBtn && !downloadBtn.dataset.pwaShareBound) {
    downloadBtn.dataset.pwaShareBound = "1";
    downloadBtn.addEventListener("click", async (ev) => {
      const href = downloadBtn.getAttribute("href") || "";
      if (!href || href === "#") return;
      if (window.MehfilPWA && typeof window.MehfilPWA.shareOrDownloadFile === "function") {
        ev.preventDefault();
        const blobOrUrl = window.__mehfilActiveAudio?.blobUrl || href;
        await window.MehfilPWA.shareOrDownloadFile(
          blobOrUrl,
          downloadBtn.getAttribute("download") || "shayari_voiceover.mp3",
          "audio/mpeg",
          "Mehfil Voice Studio Recitation"
        );
      }
    });
  }
}

function onComposerMiniPlayClick() {
  const audio = document.getElementById("audioPlayer");
  if (!audio || !(audio.currentSrc || audio.getAttribute("src")) || !currentAudioUrl) return;
  togglePlayPause();
}

function onSeekComposerMiniAudio() {
  const audio = document.getElementById("audioPlayer");
  const seekEl = document.getElementById("composerMiniSeek");
  if (!audio || !seekEl) return;
  syncSliderVisual(seekEl, `${Math.round(parseFloat(seekEl.value || "0"))}%`);
  if (!isNaN(audio.duration) && audio.duration > 0) {
    audio.currentTime = (parseFloat(seekEl.value || "0") / 100) * audio.duration;
  }
}

function togglePlayPause() {
  const audio = document.getElementById("audioPlayer");
  if (!audio || !(audio.currentSrc || audio.getAttribute("src"))) return;
  if (audio.paused) {
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("main");
    audio.play().catch(e => console.log("Play failed:", e));
  } else {
    audio.pause();
  }
}

function restartMainAudio() {
  const audio = document.getElementById("audioPlayer");
  if (!audio || !(audio.currentSrc || audio.getAttribute("src"))) return;
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("main");
  try { audio.currentTime = 0; } catch {}
  const seekBar = document.getElementById("audioSeekBar");
  if (seekBar) {
    seekBar.value = "0";
    syncSliderVisual(seekBar, "0%");
  }
  const timecode = document.getElementById("audioTimecode");
  const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : (currentAudioExpectedDuration || 0);
  if (timecode) timecode.innerText = `00:00 / ${formatSeconds(dur)}`;
  if (typeof _syncComposerMiniPlayer === "function") _syncComposerMiniPlayer();
  audio.play().catch((e) => console.log("Restart failed:", e));
}

function onSeekAudio() {
  const audio = document.getElementById("audioPlayer");
  const seekBar = document.getElementById("audioSeekBar");
  if (!audio || !seekBar) return;
  syncSliderVisual(seekBar, `${Math.round(parseFloat(seekBar.value || "0"))}%`);
  if (!isNaN(audio.duration)) audio.currentTime = (seekBar.value / 100) * audio.duration;
}

function formatSeconds(sec) {
  if (isNaN(sec)) return "00:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m < 10 ? '0' : ''}${m}:${s < 10 ? '0' : ''}${s}`;
}

// Native Stage Dialog Management
let _recitationModalPrevFocus = null;
let _recitationModalInited = false;

function _cleanupRecitationStageOnClose() {
  const modal = document.getElementById("recitationModal");
  if (modal) {
    modal.classList.add("hidden");
  }
  const pubVid = document.getElementById("pubReelVideo");
  if (pubVid && !pubVid.paused) {
    try { pubVid.pause(); } catch {}
  }
  if (typeof _syncComposerMiniPlayer === "function") _syncComposerMiniPlayer();
  const prev = _recitationModalPrevFocus;
  _recitationModalPrevFocus = null;
  if (prev && typeof prev.focus === "function" && document.contains(prev)) {
    try { prev.focus({ preventScroll: true }); } catch {}
  }
}

function initRecitationModal() {
  const modal = document.getElementById("recitationModal");
  if (!modal || _recitationModalInited) return;
  _recitationModalInited = true;
  attachDialogBehavior(modal);
  modal.addEventListener("close", _cleanupRecitationStageOnClose);
}

function openRecitationModal() {
  initRecitationModal();
  const modal = document.getElementById("recitationModal");
  if (modal) {
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("recite_master_handoff");
    const activeEl = document.activeElement;
    if (activeEl && !modal.contains(activeEl)) {
      _recitationModalPrevFocus = activeEl;
    }
    modal.classList.remove("hidden");
    if (typeof modal.showModal === "function") {
      if (!modal.open) modal.showModal();
    } else {
      modal.setAttribute("open", "");
    }
    renderStagePostThumbnail();
  }
}

function closeRecitationModal() {
  const modal = document.getElementById("recitationModal");
  if (!modal) {
    _cleanupRecitationStageOnClose();
    return;
  }
  if (typeof modal.close === "function" && modal.open) {
    modal.close();
    return;
  }
  modal.removeAttribute("open");
  _cleanupRecitationStageOnClose();
}

let introStoryEnabled = false;
let introStoryAngle = "scene";
let activeSynthesizeTimeline = null;

function setIntroStoryEnabled(enabled) {
  introStoryEnabled = Boolean(enabled);
  const offBtn = document.getElementById("introStoryOffBtn");
  const onBtn = document.getElementById("introStoryOnBtn");
  const body = document.getElementById("introStoryBody");
  if (offBtn) {
    offBtn.setAttribute("aria-pressed", !introStoryEnabled ? "true" : "false");
    offBtn.className = !introStoryEnabled ? "intro-toggle-btn is-active" : "intro-toggle-btn";
  }
  if (onBtn) {
    onBtn.setAttribute("aria-pressed", introStoryEnabled ? "true" : "false");
    onBtn.className = introStoryEnabled ? "intro-toggle-btn is-active" : "intro-toggle-btn";
  }
  if (body) body.classList.toggle("hidden", !introStoryEnabled);

  const vLabel = document.getElementById("voiceLabelEl");
  if (vLabel) {
    vLabel.textContent = "Voice";
  }
  activeSynthesizeTimeline = null;
  cachedReelExport = { key: "", data: null };
  if (typeof renderStagePostThumbnail === "function") renderStagePostThumbnail();
  window.MehfilCoverStudio?.renderCoverAndGridPreviews?.();
}
window.setIntroStoryEnabled = setIntroStoryEnabled;

function setIntroStoryAngle(angle) {
  introStoryAngle = ["scene", "meaning", "question"].includes(angle) ? angle : "scene";
  document.querySelectorAll("[data-intro-angle]").forEach((btn) => {
    const active = btn.getAttribute("data-intro-angle") === introStoryAngle;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
}
window.setIntroStoryAngle = setIntroStoryAngle;

let _introThumbDebounce = null;
function updateIntroWordMeter() {
  const txt = (document.getElementById("introStoryText")?.value || "").trim();
  const words = txt ? txt.split(/\s+/).filter(Boolean).length : 0;
  const estSec = words ? ((words / 2.45) + 2.2).toFixed(1) : "0.0";
  const meter = document.getElementById("introWordMeter");
  if (meter) {
    meter.textContent = `${words} words · ~${estSec}s (58–72w target)`;
    meter.className = `text-[10px] font-mono ${(words >= 55 && words <= 82) ? "text-emerald-800 font-semibold" : "text-[#785D46]"}`;
  }
  cachedReelExport = { key: "", data: null };
  clearTimeout(_introThumbDebounce);
  _introThumbDebounce = setTimeout(() => {
    if (typeof renderStagePostThumbnail === "function") renderStagePostThumbnail();
    window.MehfilCoverStudio?.renderCoverAndGridPreviews?.();
  }, 180);
}
window.updateIntroWordMeter = updateIntroWordMeter;

async function autoWriteIntroStory(opts = {}) {
  const raw = (document.getElementById("rawInput")?.value || "").trim();
  if (raw.length < 6) {
    if (!opts?.skipErrorToast) {
      showErrorToast("Please write or paste your shayari first so the 30s Intro Story anchors to your poem.");
    }
    return false;
  }
  const btn = document.getElementById("autoWriteIntroStoryBtn");
  const orig = btn ? btn.textContent : "";
  if (introStoryAbortController) {
    try { introStoryAbortController.abort(); } catch {}
  }
  const seq = ++introStoryReqSeq;
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  introStoryAbortController = controller;
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Crafting 30s Story...";
  }
  try {
    const scriptMode = (typeof detectActiveReciteScript === "function" ? detectActiveReciteScript() : "hindi") || "hindi";
    const res = await fetch("/api/content/generate-intro-story", {
      method: "POST",
      credentials: "same-origin",
      signal: controller ? controller.signal : undefined,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        poem_text: raw,
        script_mode: scriptMode,
        mood: currentEmotion || "neutral",
        angle: introStoryAngle || "scene"
      })
    });
    if (seq !== introStoryReqSeq) return false;
    const data = await _readResponseJsonSafe(res);
    if (seq !== introStoryReqSeq) return false;
    if (!res.ok || !data.success) {
      if (res.status === 401 || res.status === 403) {
        throw new Error(data.detail || "Please sign in with your Creator account to generate an Intro Story.");
      }
      throw new Error(data.detail || `Intro story generation failed (HTTP ${res.status})`);
    }
    const ta = document.getElementById("introStoryText");
    if (ta) {
      ta.value = data.intro_story || "";
      updateIntroWordMeter();
    }
    const motifBadge = document.getElementById("introMotifsBadge");
    if (motifBadge && Array.isArray(data.grounded_motifs) && data.grounded_motifs.length) {
      motifBadge.textContent = `Anchored to: ${data.grounded_motifs.join(" · ")}`;
      motifBadge.classList.remove("hidden");
    }
    if (data.cover_headline && window.MehfilCoverStudio?.setAutoHeadlineFromStory) {
      window.MehfilCoverStudio.setAutoHeadlineFromStory(data.cover_headline);
    }
    setIntroStoryEnabled(true);
    if (!opts?.silent) {
      showFavToast(`30s Story ready (${data.body_word_count || data.word_count || 0} words · ~${data.estimated_seconds || 30}s)`, true);
    }
    return true;
  } catch (err) {
    if (err && err.name === "AbortError") {
      return false;
    }
    if (!opts?.skipErrorToast) {
      showErrorToast(err.message || "Could not generate intro story.");
    }
    return false;
  } finally {
    if (!controller || introStoryAbortController === controller) {
      introStoryAbortController = null;
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  }
}
window.autoWriteIntroStory = autoWriteIntroStory;

function getIntroStoryState() {
  const text = (document.getElementById("introStoryText")?.value || "").trim();
  const voiceId = (typeof getSelectedVoiceState === "function" ? getSelectedVoiceState().id : null)
    || selectedVoiceId
    || document.getElementById("voiceQuickSelect")?.value
    || "hi-IN-MadhurNeural";
  return {
    enabled: Boolean(introStoryEnabled && text.length > 0),
    text,
    voice_id: voiceId,
    handover_pause_ms: 1200
  };
}
window.getIntroStoryState = getIntroStoryState;
window.getActiveSynthesizeTimeline = () => activeSynthesizeTimeline;

async function ensureIntroStoryReadyBeforeRecite(rawPoemText) {
  if (!introStoryEnabled) {
    return getIntroStoryState();
  }
  const existing = (document.getElementById("introStoryText")?.value || "").trim();
  if (!existing && String(rawPoemText || "").trim().length >= 6) {
    await autoWriteIntroStory({ silent: true, skipErrorToast: true });
  }
  return getIntroStoryState();
}
window.ensureIntroStoryReadyBeforeRecite = ensureIntroStoryReadyBeforeRecite;

window.setContentMode = () => {};

const _mehfilBlobUrlSlots = Object.create(null);

function _resolvePlayableAudioSrc(data, slot = "main") {
  if (!data || typeof data !== "object") return "";
  if (_mehfilBlobUrlSlots[slot]) {
    try { URL.revokeObjectURL(_mehfilBlobUrlSlots[slot]); } catch {}
    delete _mehfilBlobUrlSlots[slot];
  }
  const dataUrl = String(data.audio_data_url || "").trim();
  if (dataUrl.startsWith("data:audio/")) {
    const commaIdx = dataUrl.indexOf(",");
    if (commaIdx > 0) {
      try {
        const mimeMatch = dataUrl.slice(5, commaIdx).split(";")[0] || "audio/mpeg";
        const bin = atob(dataUrl.slice(commaIdx + 1));
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
        const blobUrl = URL.createObjectURL(new Blob([bytes], { type: mimeMatch }));
        _mehfilBlobUrlSlots[slot] = blobUrl;
        return blobUrl;
      } catch {
        return dataUrl;
      }
    }
    return dataUrl;
  }
  return String(data.sample_url || data.audio_url || data.r2_audio_url || "").trim();
}

function _setAudioSrcSafe(audioEl, rawUrl) {
  if (!audioEl || !rawUrl) return;
  const s = String(rawUrl).trim();
  if (s.startsWith("blob:") || s.startsWith("data:")) {
    audioEl.src = s;
  } else {
    const joiner = s.includes("?") ? "&" : "?";
    audioEl.src = `${s}${joiner}t=${Date.now()}`;
  }
  if (typeof audioEl.load === "function") audioEl.load();
}

async function _playAudioWithFallback(audioEl, fallbackUrl) {
  if (!audioEl) return;
  try {
    await audioEl.play();
  } catch (err) {
    const fb = String(fallbackUrl || "").trim();
    if (fb && audioEl.src !== fb && !String(audioEl.src || "").startsWith(fb)) {
      _setAudioSrcSafe(audioEl, fb);
      await audioEl.play();
      return;
    }
    throw err;
  }
}

function _resolveDisplayedVoiceName({ data = null, meta = null, fallbackVoiceId = "" } = {}) {
  const engMode = String(data?.engine_mode_used || getEngineMode() || "manual").trim().toLowerCase();
  const studioId = String(
    data?.studio_voice_selected
    || data?.azure_voice
    || data?.chirp_voice
    || meta?.studio_voice_selected
    || meta?.azure_voice
    || meta?.chirp_voice
    || meta?.cloud_voice_id
    || (engMode === "auto" ? getSelectedStudioVoiceId() : "")
    || ""
  ).trim();
  if (engMode === "auto" && studioId) {
    const stList = Array.isArray(_mehfilStudioCatalog?.voices) ? _mehfilStudioCatalog.voices : [];
    const stEntry = stList.find((v) => v && v.id === studioId);
    if (stEntry && stEntry.label) {
      return String(stEntry.label).trim();
    }
    const rendered = String(meta?.voice_rendered || "").trim();
    if (rendered && !/madhur/i.test(rendered) && rendered !== fallbackVoiceId) {
      return rendered.split("—")[0].trim();
    }
    return studioId;
  }
  const vid = String(fallbackVoiceId || selectedVoiceId || "").trim();
  const edgeEntry = Array.isArray(allVoices) ? allVoices.find((v) => v.id === vid) : null;
  const rawName = String(edgeEntry?.name || meta?.voice_rendered || vid).trim();
  return rawName.split("—")[0].trim() || vid;
}

function applyRecitationResultToOutputs({
  data,
  scriptToRecite,
  resolved,
  voice,
  emotion: _emotion,
  emotionIntensity: _emotionIntensity,
  speed,
  pitch,
  soundscape,
  introState,
  isSample = false,
  preResolvedSrc = "",
  activeFingerprint = ""
}) {
  const resultUrl = data.audio_url || data.sample_url || data.r2_audio_url || "";
  const playableSrc = preResolvedSrc || _resolvePlayableAudioSrc(data, "main") || resultUrl;
  currentAudioUrl = resultUrl;
  currentAudioR2Url = data.r2_audio_url || "";
  currentRecitedText = scriptToRecite;
  currentRecitedScriptMode = resolved?.scriptMode || detectActiveReciteScript() || "hindi";
  activeSynthesizeTimeline = data.timeline || data.playback_meta?.timeline || null;
  cachedReelExport = { key: "", data: null };

  const reelStatus = document.getElementById("reelExportStatus");
  if (reelStatus) {
    reelStatus.textContent = "";
    reelStatus.classList.add("hidden");
  }
  window.MehfilCoverStudio?.setRenderedReelPreview?.("", "");
  if (typeof syncStudioWizardUi === "function") syncStudioWizardUi();
  document.dispatchEvent(new CustomEvent("mehfil:audio-ready"));

  const audioPlayer = document.getElementById("audioPlayer");
  _inlineVoicePlayerDismissed = isSample ? _inlineVoicePlayerDismissed : false;
  if (audioPlayer && playableSrc) {
    _setAudioSrcSafe(audioPlayer, playableSrc);
  }
  _syncComposerMiniPlayer();

  const outputCard = document.getElementById("outputCard");
  const outputDuration = document.getElementById("outputDuration");
  const metaVoice = document.getElementById("metaVoiceRendered");
  const metaSpeed = document.getElementById("metaSpeed");
  const metaPitch = document.getElementById("metaPitch");
  const metaStyle = document.getElementById("metaStyle");
  const metaSoundscape = document.getElementById("metaSoundscape");
  const metaRouting = document.getElementById("metaScriptRouting");
  const downloadBtn = document.getElementById("downloadBtn");
  const modalLyricsBox = document.getElementById("modalLyricsBox");

  const meta = data.metadata || data.playback_meta || {};
  const isStoryPoem = Boolean(activeSynthesizeTimeline?.dual_voice || meta.dual_voice || (introState?.enabled && introState?.text));
  const durVal = data.duration_sec ?? meta.duration_sec ?? 0;
  currentAudioExpectedDuration = Number(durVal) > 0 ? Number(durVal) : 0;
  if (Number(durVal) > 0) {
    _recordDraftAudioMetadata(resolved?.sourceScript || document.getElementById("rawInput")?.value || scriptToRecite, Number(durVal), currentAudioR2Url || resultUrl);
  }
  _syncComposerMiniPlayer();
  const sizeKb = data.file_size_bytes ? (data.file_size_bytes / 1024).toFixed(1) : (meta.file_size_kb || 0);
  if (outputDuration) outputDuration.innerText = `${Number(durVal).toFixed(1)}s • ${sizeKb} KB`;
  const displayedMetaVoice = _resolveDisplayedVoiceName({ data, meta, fallbackVoiceId: voice });
  if (metaVoice) {
    metaVoice.innerText = isStoryPoem
      ? `Voice: ${displayedMetaVoice} (Intro Story + Poem)`
      : `Voice: ${displayedMetaVoice}`;
  }
  if (metaSpeed) metaSpeed.innerText = `⏱️ Tempo: ${Number(meta.tempo ?? meta.speed ?? speed).toFixed(2)}x`;
  const actualPitch = Number(meta.pitch_hz ?? meta.pitch ?? pitch);
  const pSign = actualPitch >= 0 ? `+${actualPitch}` : `${actualPitch}`;
  if (metaPitch) metaPitch.innerText = `🎵 Pitch: ${pSign}Hz`;
  const deliveryMeta = data.delivery_meta || meta.delivery_meta || getPitchDeliveryProfile(actualPitch, voice, Number(meta.tempo ?? meta.speed ?? speed));
  if (metaStyle) metaStyle.innerText = `🎭 ${deliveryMeta.style_label || "Natural Intimate Shayari"}`;
  const bgmLabel = meta.bgm_mixing?.soundscape_name || SOUNDSCAPES.find(s => s.id === (meta.soundscape_id || soundscape))?.title || soundscape;
  if (metaSoundscape) metaSoundscape.innerText = `🎼 BGM: ${bgmLabel}`;
  if (metaRouting) {
    metaRouting.innerText = isStoryPoem
      ? `Intro Story + Poem • ${meta.script_routing || meta.script_type || "Devanagari Script"}`
      : (meta.script_routing || meta.script_type || "Devanagari Script");
  }

  const dlTarget = data.download_url || resultUrl;
  if (downloadBtn && dlTarget) downloadBtn.href = dlTarget;
  if (data.lexicon_hash) {
    _setGlobalLexiconHash(data.lexicon_hash);
  }
  const activeEng = data.engine_used || data.tts_engine || meta.tts_engine || "edge-tts";
  if (activeFingerprint) {
    const poemOvListNow = window.getMehfilPoemOverridesList();
    window.__mehfilActiveAudio = {
      url: resultUrl,
      playableSrc,
      blobUrl: playableSrc.startsWith("blob:") ? playableSrc : "",
      r2Url: currentAudioR2Url,
      fallbackUrl: data.r2_audio_url || resultUrl,
      downloadUrl: dlTarget,
      fingerprint: activeFingerprint,
      engineUsed: activeEng,
      text: scriptToRecite,
      voice,
      lexiconHash: String(window.__mehfilLexiconHash || ""),
      poemOverridesHash: JSON.stringify(poemOvListNow),
      pacingPresetId: String(data.pacing_preset_id || getSelectedPacingPresetId() || "default"),
      resolved,
      introState,
      speed,
      pitch,
      soundscape,
      meta,
      data,
    };
  }
  if (typeof updateOwnerEngineBadge === "function") {
    updateOwnerEngineBadge(activeEng, Boolean(data.cache_hit));
  }
  if (typeof renderOwnerSpokenInspector === "function") {
    renderOwnerSpokenInspector(data, Boolean(window.MehfilAuthState?.isOwner));
  }
  if (typeof renderExtractedPacingCard === "function") {
    renderExtractedPacingCard(data.extracted_pacing_preset || meta.extracted_pacing_preset || null);
  }
  if (
    window.MehfilAuthState?.isOwner
    && String(data.engine_mode_used || "").toLowerCase() === "auto"
    && (data.extracted_pacing_preset || Number(data.skill_bank_stats?.learned_pacing_count || 0) > 0)
    && typeof refreshPacingPresets === "function"
  ) {
    refreshPacingPresets();
  }
  if (data.studio_quota_exhausted && window.MehfilAuthState?.isOwner) {
    showFavToast("Studio AI free tier quota reached — rendered cleanly on $0 Edge-TTS", false);
  }

  if (modalLyricsBox) {
    modalLyricsBox.replaceChildren();
    if (isStoryPoem && introState?.text) {
      const storyHeading = document.createElement("div");
      storyHeading.className = "text-[10px] font-mono font-bold text-[#8C3515] uppercase tracking-wider not-italic mb-1";
      storyHeading.textContent = "📖 Story (Intro)";
      const storyBody = document.createElement("div");
      storyBody.className = "mb-2.5 pb-2 border-b border-[#C9A370]/50";
      storyBody.textContent = introState.text;
      const poemHeading = document.createElement("div");
      poemHeading.className = "text-[10px] font-mono font-bold text-[#6D260C] uppercase tracking-wider not-italic mb-1";
      poemHeading.textContent = "✍️ Poem (Shayari)";
      const poemBody = document.createElement("div");
      poemBody.dir = currentRecitedScriptMode === "urdu" ? "rtl" : "ltr";
      poemBody.textContent = scriptToRecite;
      modalLyricsBox.dir = "ltr";
      modalLyricsBox.append(storyHeading, storyBody, poemHeading, poemBody);
    } else {
      modalLyricsBox.dir = currentRecitedScriptMode === "urdu" ? "rtl" : "ltr";
      modalLyricsBox.innerText = scriptToRecite;
    }
  }

  const flowSummary = data.flow_plan_summary || meta.flow_plan_summary;
  if (flowSummary) {
    console.debug("Auto Emotional Flow:", flowSummary);
  }

  if (outputCard) outputCard.classList.remove("hidden");
  renderStagePostThumbnail();
  window.MehfilCoverStudio?.renderCoverAndGridPreviews?.();
}

// Global workflow state for cross-container consistency, per-poem overrides & active audio handoff
try {
  const _persistedLex = safeStorageGet("mehfil_lexicon_hash") || "";
  if (_persistedLex && !window.__mehfilLexiconHash) {
    window.__mehfilLexiconHash = _persistedLex;
  }
} catch {}
window.__mehfilLexiconHash = window.__mehfilLexiconHash || "";
window.__mehfilPoemOverrides = window.__mehfilPoemOverrides || {};
window.__mehfilPoemOverrideMeta = window.__mehfilPoemOverrideMeta || {};
window.__mehfilActiveAudio = window.__mehfilActiveAudio || null;

function _setGlobalLexiconHash(hashVal) {
  const clean = String(hashVal || "").trim();
  if (!clean) return;
  window.__mehfilLexiconHash = clean;
  try { safeStorageSet("mehfil_lexicon_hash", clean); } catch {}
}
window.setMehfilLexiconHash = _setGlobalLexiconHash;

window.getMehfilPoemOverridesList = function getMehfilPoemOverridesList() {
  const mp = window.__mehfilPoemOverrides;
  const metaMap = window.__mehfilPoemOverrideMeta || {};
  if (!mp || typeof mp !== "object") return [];
  return Object.entries(mp).map(([k, v]) => {
    const m = (metaMap[k] && typeof metaMap[k] === "object") ? metaMap[k] : {};
    if (typeof v === "string") {
      return {
        word: k,
        spoken: v,
        spoken_hi: m.spoken_hi || "",
        spoken_ur: m.spoken_ur || "",
        spoken_en: m.spoken_en || "",
        ipa: m.ipa || "",
        lock_exact: Boolean(m.lock_exact),
      };
    }
    if (v && typeof v === "object") return v;
    return null;
  }).filter(Boolean);
};

window.invalidateMehfilAudioPreviewCache = function invalidateMehfilAudioPreviewCache() {
  window.__mehfilActiveAudio = null;
  currentAudioUrl = "";
  currentAudioR2Url = "";
  reelExportReqSeq += 1;
  cachedReelExport = { key: "", data: null };
  Object.keys(_mehfilBlobUrlSlots).forEach((slotKey) => {
    const slotUrl = _mehfilBlobUrlSlots[slotKey];
    if (slotUrl && typeof slotUrl === "string" && slotUrl.startsWith("blob:")) {
      try { URL.revokeObjectURL(slotUrl); } catch {}
    }
    delete _mehfilBlobUrlSlots[slotKey];
  });
  ["audioPlayer", "mainVerseAudioPlayer"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      try { el.pause(); } catch {}
      el.removeAttribute("src");
      try { el.load(); } catch {}
    }
  });
  if (typeof window.MehfilCoverStudio?.setRenderedReelPreview === "function") {
    window.MehfilCoverStudio.setRenderedReelPreview("", "");
  }
  const autoPrompt = document.getElementById("mainPlayerAutoplayPrompt");
  if (autoPrompt) autoPrompt.classList.add("hidden");
  if (typeof closeQuickSample === "function") closeQuickSample();
};

const _SILENT_WAV_DATA_URI = "data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA";
let _sharedUnlockAudioCtx = null;
function _getMainVerseAudioEl() {
  let el = document.getElementById("mainVerseAudioPlayer");
  if (!el) {
    el = new Audio();
    el.id = "mainVerseAudioPlayer";
    el.className = "hidden";
    el.playsInline = true;
    el.setAttribute("playsinline", "");
    document.body.appendChild(el);
  }
  if (!el.dataset.pwaMediaBound) {
    el.dataset.pwaMediaBound = "1";
    el.addEventListener("play", () => _syncPwaMediaSessionForAudio(el, "playing"));
    el.addEventListener("pause", () => _syncPwaMediaSessionForAudio(el, "paused"));
    el.addEventListener("ended", () => _syncPwaMediaSessionForAudio(el, "none"));
  }
  return el;
}

function _primeAudioElementSync(audioEl) {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (Ctx) {
      if (!_sharedUnlockAudioCtx) _sharedUnlockAudioCtx = new Ctx();
      if (_sharedUnlockAudioCtx.state === "suspended" && typeof _sharedUnlockAudioCtx.resume === "function") {
        _sharedUnlockAudioCtx.resume().catch(() => {});
      }
    }
  } catch {}
  if (!audioEl) return;
  try {
    audioEl.playsInline = true;
    audioEl.setAttribute("playsinline", "");
    if (!audioEl.currentSrc && !audioEl.getAttribute("src")) {
      audioEl.src = _SILENT_WAV_DATA_URI;
      const p = audioEl.play();
      if (p && typeof p.then === "function") {
        p.then(() => { try { audioEl.pause(); audioEl.currentTime = 0; } catch {} }).catch(() => {});
      }
    }
  } catch {}
}

function _computeActiveAudioFingerprint({
  text,
  voice,
  speed,
  pitch,
  pauseScale,
  soundscape,
  soundscapeVolume,
  autoDuck,
  introState,
  lexiconHash,
  poemOverrides,
  pacingPresetId,
  contentMode = "",
  engineMode = "",
  studioVoiceId = "",
  studioPaceBias = "",
}) {
  const ovNorm = Array.isArray(poemOverrides)
    ? poemOverrides.map((o) => ({
        word: String(o?.word || "").trim(),
        spoken_hi: String(o?.spoken_hi || "").trim(),
        spoken_ur: String(o?.spoken_ur || "").trim(),
        spoken_en: String(o?.spoken_en || "").trim(),
        ipa: String(o?.ipa || "").trim(),
        lock_exact: Boolean(o?.lock_exact),
      })).sort((a, b) => a.word.localeCompare(b.word))
    : [];
  return JSON.stringify({
    text: String(text || "").trim(),
    voice: String(voice || "").trim(),
    speed: Number(speed || 0.96).toFixed(2),
    pitch: Number(pitch || 0),
    pauseScale: Number(pauseScale || 1.0).toFixed(2),
    soundscape: String(soundscape || "none").trim(),
    soundscapeVolume: Number(soundscapeVolume ?? 45).toFixed(1),
    autoDuck: Boolean(autoDuck),
    introEnabled: Boolean(introState?.enabled),
    introText: introState?.enabled ? String(introState?.text || "").trim() : "",
    introVoice: introState?.enabled ? String(introState?.voice_id || "").trim() : "",
    lexiconHash: String(lexiconHash || window.__mehfilLexiconHash || "").trim(),
    poemOverrides: ovNorm,
    pacingPresetId: String(pacingPresetId || "auto").trim(),
    contentMode: String(contentMode || "").trim(),
    engineMode: String(engineMode || "").trim(),
    studioVoiceId: String(studioVoiceId || "").trim(),
    studioPaceBias: String(studioPaceBias || "").trim(),
  });
}

function openReciteMasterHandoff() {
  const active = window.__mehfilActiveAudio;
  if (!active || !active.data || !active.url) {
    generateSpeech();
    return;
  }
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("recite_master_handoff");
  const mainEl = _getMainVerseAudioEl();
  if (mainEl && !mainEl.paused) {
    try { mainEl.pause(); } catch {}
  }
  currentAudioUrl = active.url;
  currentAudioR2Url = active.r2Url || "";
  currentRecitedText = active.text || currentRecitedText;
  currentRecitedScriptMode = active.resolved?.scriptMode || currentRecitedScriptMode;
  activeSynthesizeTimeline = active.data.timeline || active.meta?.timeline || activeSynthesizeTimeline;
  const audioPlayer = document.getElementById("audioPlayer");
  const targetStageSrc = _resolvePlayableAudioSrc(active.data, "main") || active.playableSrc || active.url;
  if (audioPlayer && targetStageSrc) {
    const curS = String(audioPlayer.getAttribute("src") || audioPlayer.currentSrc || "");
    if (curS !== targetStageSrc && !curS.startsWith(targetStageSrc)) {
      _setAudioSrcSafe(audioPlayer, targetStageSrc);
    }
  }
  const downloadBtn = document.getElementById("downloadBtn");
  if (downloadBtn && (active.downloadUrl || active.url)) {
    downloadBtn.href = active.downloadUrl || active.url;
  }
  const srcBadge = document.getElementById("stageAudioSourceBadge");
  if (srcBadge) {
    srcBadge.textContent = "Reused Active Audio • 0 Re-synth";
    srcBadge.classList.remove("hidden");
  }
  openRecitationModal();
}
window.openReciteMasterHandoff = openReciteMasterHandoff;

let _pacingPresetUserExplicit = false;

function getSelectedPacingPresetId() {
  const sel = document.getElementById("pacingPresetSelect");
  return (sel && sel.value) ? String(sel.value).trim() : "auto";
}

function onPacingPresetChange(evt = null) {
  const sel = document.getElementById("pacingPresetSelect");
  const hint = document.getElementById("pacingPresetHint");
  if (!sel) return;
  if (evt && evt.isTrusted) {
    const val = String(sel.value || "auto").trim();
    _pacingPresetUserExplicit = Boolean(val && val !== "auto" && val !== "default");
  }
  if (!hint) return;
  const opt = sel.options[sel.selectedIndex];
  const metaText = opt?.getAttribute("data-hint") || "";
  const fmt = typeof getSelectedContentFormatMode === "function" ? getSelectedContentFormatMode() : "poem";
  hint.textContent = metaText || (fmt === "story" ? "Storytelling cadence active" : "Poetry cadence active");
}

function _syncPacingPresetToContentFormat(formatMode) {
  const sel = document.getElementById("pacingPresetSelect");
  if (!sel || _pacingPresetUserExplicit) return;
  const fmt = String(formatMode || "").trim().toLowerCase() === "story" ? "story" : "poem";
  const curVal = String(sel.value || "auto").trim();
  if (curVal !== "auto" && curVal !== "default" && curVal !== "mehfil_default" && curVal !== "story_warm") {
    return;
  }
  const desired = fmt === "story" ? "story_warm" : "mehfil_default";
  if ([...sel.options].some((o) => o.value === desired)) {
    sel.value = desired;
  }
  onPacingPresetChange();
}

async function refreshPacingPresets(selectId = "") {
  const sel = document.getElementById("pacingPresetSelect");
  if (!sel) return;
  try {
    const res = await fetch("/api/pacing-presets", { credentials: "same-origin", cache: "no-store" });
    if (!res.ok) return;
    const data = await res.json().catch(() => ({}));
    const list = Array.isArray(data.presets) ? data.presets : [];
    const targetVal = selectId || sel.value || "auto";
    if (selectId) _pacingPresetUserExplicit = true;
    sel.replaceChildren();

    const autoOpt = document.createElement("option");
    autoOpt.value = "auto";
    autoOpt.textContent = "Auto Cadence (Recommended)";
    autoOpt.setAttribute("data-hint", "Adapts to selected Poem or Story format");
    sel.appendChild(autoOpt);

    const poemList = list.filter((p) => String(p.format || "poem") === "poem");
    const storyList = list.filter((p) => String(p.format || "") === "story");
    const learnedList = list.filter((p) => {
      const f = String(p.format || "");
      return f === "learned" || (!p.is_builtin && f !== "story" && f !== "poem");
    });
    const appendGroup = (label, items) => {
      if (!items.length) return;
      const grp = document.createElement("optgroup");
      grp.label = label;
      items.forEach((p) => {
        const opt = document.createElement("option");
        opt.value = String(p.id || "mehfil_default");
        opt.textContent = String(p.name || p.id || "Preset");
        opt.setAttribute("data-hint", String(p.description || "Natural Edge-TTS cadence"));
        grp.appendChild(opt);
      });
      sel.appendChild(grp);
    };
    appendGroup("Poetry Cadence", poemList);
    appendGroup("Storytelling Cadence", storyList);
    appendGroup("Learned from Studio", learnedList);

    if ([...sel.options].some((o) => o.value === targetVal)) {
      sel.value = targetVal;
    } else {
      sel.value = "auto";
    }
    if (!selectId && !_pacingPresetUserExplicit) {
      _syncPacingPresetToContentFormat(getSelectedContentFormatMode());
    } else {
      onPacingPresetChange();
    }
  } catch {}
}

let _lastExtractedPacing = null;
function renderExtractedPacingCard(extracted) {
  _lastExtractedPacing = extracted && typeof extracted === "object" ? extracted : null;
  const card = document.getElementById("extractedPacingCard");
  const sum = document.getElementById("extractedPacingSummary");
  const nameInp = document.getElementById("pacingPresetNameInput");
  if (!card) return;
  const isOwner = Boolean(window.MehfilAuthState?.isOwner);
  const show = Boolean(isOwner && _lastExtractedPacing);
  card.classList.toggle("hidden", !show);
  if (!show) return;
  if (sum) {
    sum.textContent = `intra ${_lastExtractedPacing.intra_sher_ms}ms · inter ${_lastExtractedPacing.inter_sher_ms}ms · rate ${_lastExtractedPacing.rate}`;
  }
  if (nameInp && !nameInp.value.trim()) {
    nameInp.value = "Chirp 3 Cadence";
  }
}

async function saveExtractedPacingPreset() {
  if (!window.MehfilAuthState?.isOwner || !_lastExtractedPacing) {
    showErrorToast("Render with Chirp 3: HD as Owner first to save an extracted cadence preset.");
    return;
  }
  const btn = document.getElementById("savePacingPresetBtn");
  const nameInp = document.getElementById("pacingPresetNameInput");
  const name = String(nameInp?.value || "").trim() || "Chirp 3 Cadence";
  if (btn) btn.disabled = true;
  try {
    const res = await fetch("/api/pacing-presets", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name,
        intra_sher_ms: _lastExtractedPacing.intra_sher_ms,
        inter_sher_ms: _lastExtractedPacing.inter_sher_ms,
        rate: _lastExtractedPacing.rate,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) throw new Error(data.detail || "Could not save pacing preset.");
    await refreshPacingPresets(data.preset?.id || "");
    showFavToast(`Saved Edge-TTS Pacing Preset "${data.preset?.name || name}"`, true);
  } catch (err) {
    showErrorToast(err?.message || "Failed saving pacing preset.");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function polishWithChirp3Hd() {
  if (!window.MehfilAuthState?.isOwner) {
    showErrorToast("Owner authentication required for Studio AI Polish.");
    return;
  }
  const polishBtn = document.getElementById("polishChirpBtn");
  const polishTxt = document.getElementById("polishChirpBtnText");
  if (polishBtn) polishBtn.disabled = true;
  if (polishTxt) polishTxt.textContent = "Polishing with Studio AI…";
  try {
    await generateSpeech(false, { engineOverride: "chirp3_hd" });
  } finally {
    if (polishBtn) polishBtn.disabled = false;
    if (polishTxt) polishTxt.textContent = "Polish with Studio AI (Chirp 3: HD)";
  }
}

// Main Speech Synthesis Action (Defaults to $0 Edge-TTS + R2 Cache Reuse)
async function generateSpeech(bypassCache = false, opts = {}) {
  const rawText = document.getElementById("rawInput").value.trim();

  if (!rawText) {
    showErrorToast("Please enter poetry or shayari text to generate speech.");
    return;
  }

  const voice = selectedVoiceId;
  const emotion = "neutral";
  const emotionIntensity = "balanced";
  const speed = clampTempo(document.getElementById("speedSlider")?.value ?? "0.96");
  const pitch = clampPitchHz(document.getElementById("pitchSlider")?.value ?? "0");
  const soundscape = document.getElementById("soundscapeSelect")?.value || "none";
  const soundscapeVolume = getSelectedSoundscapeVolume();
  const autoDuck = document.getElementById("autoDuckToggle")?.checked ?? true;

  // UI loading states
  const generateBtn = document.getElementById("generateBtn");
  const spinner = document.getElementById("generateSpinner");
  const btnText = document.getElementById("generateBtnText");
  const statusMsg = document.getElementById("statusMessage");

  abortPendingAudioFetches("main");
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  _mainSynthesisAbort = controller;
  const audioPlayerEl = document.getElementById("audioPlayer");
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("main");
  _primeAudioElementSync(audioPlayerEl);

  generateBtn.disabled = true;
  spinner.classList.remove("hidden");
  btnText.innerText = tUi("generatingMasterBtn");
  setSynthesisStopBtnVisible("main", true);
  statusMsg.classList.remove("hidden");
  statusMsg.innerText = "⏳ Synthesizing voice with neural vocoder & mastering soundscape...";

  try {
    const resolved = await resolveScriptForRecitation();
    if (controller && _mainSynthesisAbort !== controller) return;
    const scriptToRecite = resolved.script || rawText;
    const introState = await ensureIntroStoryReadyBeforeRecite(rawText);
    if (controller && _mainSynthesisAbort !== controller) return;

    const engineOverride = (opts && typeof opts === "object" && opts.engineOverride) ? String(opts.engineOverride).trim() : "";
    const poemOvList = window.getMehfilPoemOverridesList();
    const pacingPresetId = getSelectedPacingPresetId();
    const contentModeSel = getSelectedContentFormatMode();
    const engineModeSel = engineOverride ? "auto" : getEngineMode();
    const studioVoiceSel = engineModeSel === "auto" ? getSelectedStudioVoiceId() : "";
    const studioPaceBiasSel = engineModeSel === "auto" ? getSelectedStudioPaceBias() : "";
    const fp = _computeActiveAudioFingerprint({
      text: scriptToRecite,
      voice,
      speed,
      pitch,
      pauseScale: getSelectedPauseScale(),
      soundscape,
      soundscapeVolume,
      autoDuck,
      introState,
      lexiconHash: window.__mehfilLexiconHash || "",
      poemOverrides: poemOvList,
      pacingPresetId,
      contentMode: contentModeSel,
      engineMode: engineModeSel,
      studioVoiceId: engineOverride ? "" : studioVoiceSel,
      studioPaceBias: studioPaceBiasSel,
    });

    // Zero-re-synthesis reuse if exact valid active audio already matches (unless forcing bypass or Studio polish)
    const active = window.__mehfilActiveAudio;
    if (
      active
      && active.fingerprint === fp
      && active.playableSrc
      && !bypassCache
      && (!engineOverride || String(active.engineUsed || "").toLowerCase().includes("chirp") || String(active.engineUsed || "").toLowerCase().includes("azure"))
    ) {
      _inlineVoicePlayerDismissed = false;
      const audioPlayerElReuse = document.getElementById("audioPlayer");
      if (audioPlayerElReuse && active.playableSrc) {
        const curSrc = String(audioPlayerElReuse.getAttribute("src") || audioPlayerElReuse.currentSrc || "");
        if (curSrc !== active.playableSrc && !curSrc.startsWith(active.playableSrc)) {
          _setAudioSrcSafe(audioPlayerElReuse, active.playableSrc);
        }
      }
      _syncComposerMiniPlayer();
      if (typeof syncStudioWizardUi === "function") syncStudioWizardUi();
      statusMsg.innerText = "✨ Active recitation ready on Step 1 — press Next → when ready.";
      if (audioPlayerElReuse) {
        if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("main");
        _playAudioWithFallback(audioPlayerElReuse, active.url || active.r2Url || "").catch(() => {});
      }
      return;
    }

    const payload = {
      script: scriptToRecite,
      voice: voice,
      engine_mode: engineModeSel,
      studio_voice_id: engineModeSel === "auto" ? (studioVoiceSel || "smart_auto") : undefined,
      studio_pace_bias: engineModeSel === "auto" ? (studioPaceBiasSel || "poetic") : undefined,
      engine_override: engineOverride || undefined,
      emotion: "neutral",
      emotion_intensity: "balanced",
      speed: speed,
      tempo: speed,
      pitch: pitch,
      pitch_hz: pitch,
      pause_scale: getSelectedPauseScale(),
      soundscape_id: soundscape,
      soundscape_volume: soundscapeVolume,
      auto_duck: autoDuck,
      bypass_cache: Boolean(bypassCache),
      source_script: resolved.sourceScript,
      script_mode: resolved.scriptMode,
      content_mode: contentModeSel,
      voice_role: "voice2_poet",
      auto_emotional_flow: false,
      intro_story: introState.enabled ? introState : undefined,
      expected_lexicon_hash: window.__mehfilLexiconHash || undefined,
      pacing_preset_id: pacingPresetId,
      poem_overrides: poemOvList.length ? poemOvList : undefined,
      pronunciation_lexicon: (window.MehfilPronunciationEngine && typeof window.MehfilPronunciationEngine.getActivePronunciationLexicon === "function")
        ? window.MehfilPronunciationEngine.getActivePronunciationLexicon()
        : []
    };

    const res = await fetch("/api/recite", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      signal: controller ? controller.signal : undefined,
      body: JSON.stringify(payload)
    });
    if (controller && _mainSynthesisAbort !== controller) return;

    const data = await _readResponseJsonSafe(res);
    if (!res.ok) {
      if (res.status === 401 || res.status === 403) {
        throw new Error(data.detail || "Please sign in with your Creator account before synthesizing.");
      }
      throw new Error(data.detail || `Generation failed (HTTP ${res.status})`);
    }
    if (controller && _mainSynthesisAbort !== controller) return;
    applyRecitationResultToOutputs({
      data,
      scriptToRecite,
      resolved,
      voice,
      emotion,
      emotionIntensity,
      speed,
      pitch,
      soundscape,
      introState,
      isSample: false,
      activeFingerprint: fp
    });

    if (typeof syncStudioWizardUi === "function") syncStudioWizardUi();
    statusMsg.innerText = introState.enabled
      ? "✨ Intro Story + Poem mastered — listen below or click Next → for Visuals."
      : "✨ Master audio ready on Step 1 — listen below or click Next → for Visuals.";

    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("main");
    const audioPlayer = document.getElementById("audioPlayer");
    if (audioPlayer) {
      _playAudioWithFallback(audioPlayer, data.r2_audio_url || data.audio_url || "").catch(e => console.log("Auto-play prevented by browser policy:", e));
    }

  } catch (err) {
    if (err && err.name === "AbortError") {
      if (statusMsg) {
        statusMsg.classList.remove("hidden");
        statusMsg.innerText = "⏹ Synthesis cancelled — ready when you are.";
      }
      return;
    }
    const rawMsg = String(err && err.message ? err.message : "");
    const friendly = /failed to fetch|networkerror|load failed/i.test(rawMsg)
      ? "Network timeout or connection reset while generating audio — please try again."
      : (rawMsg || "Generation failed.");
    showErrorToast(friendly);
    statusMsg.innerText = "❌ Synthesis failed. Check the error message above.";
  } finally {
    if (!controller || _mainSynthesisAbort === controller || !_mainSynthesisAbort) {
      if (controller && _mainSynthesisAbort === controller) _mainSynthesisAbort = null;
      setSynthesisStopBtnVisible("main", false);
      generateBtn.disabled = false;
      spinner.classList.add("hidden");
      btnText.innerText = tUi("reciteMasterBtn");
    }
  }
}

// =====================================================================
// Quick Sample Recitation (Opening Couplet directly from Paste Shayari)
// =====================================================================

async function sampleRecitation() {
  const rawText = document.getElementById("rawInput")?.value?.trim() || "";
  if (!rawText) {
    showErrorToast("Please paste your shayari first to preview a sample.");
    return;
  }

  // Synchronously stop competing players & prime #mainVerseAudioPlayer BEFORE any await
  abortPendingAudioFetches("sample");
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  _sampleSynthesisAbort = controller;
  const audio = _getMainVerseAudioEl();
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("sample");
  _primeAudioElementSync(audio);
  const autoPrompt = document.getElementById("mainPlayerAutoplayPrompt");
  if (autoPrompt) autoPrompt.classList.add("hidden");

  const voice = selectedVoiceId;
  const emotion = "neutral";
  const emotionIntensity = "balanced";
  const speed = clampTempo(document.getElementById("speedSlider")?.value ?? "0.96");
  const pitch = clampPitchHz(document.getElementById("pitchSlider")?.value ?? "0");
  const soundscape = document.getElementById("soundscapeSelect")?.value || "none";
  const soundscapeVolume = getSelectedSoundscapeVolume();
  const autoDuck = document.getElementById("autoDuckToggle")?.checked ?? true;

  const sampleBtn = document.getElementById("sampleBtn");
  const sampleSpinner = document.getElementById("sampleSpinner");
  const sampleIcon = document.getElementById("sampleBtnIcon");
  const sampleText = document.getElementById("sampleBtnText");

  if (sampleBtn) sampleBtn.disabled = true;
  if (sampleSpinner) sampleSpinner.classList.remove("hidden");
  if (sampleIcon) sampleIcon.classList.add("hidden");
  if (sampleText) sampleText.innerText = tUi("samplingBtn");
  setSynthesisStopBtnVisible("sample", true);

  const _bindAndPlayMainVerseBar = async ({ data, samplePlayableSrc, sampleFallbackUrl, resolved, introState, scriptToRecite, fp, reusedChirp }) => {
    const label = document.getElementById("quickSampleLabel");
    const timeEl = document.getElementById("quickSampleTime");
    const playIcon = document.getElementById("quickSampleIcon");
    const sampleSeek = document.getElementById("quickSampleSeek");

    const cleanVoiceName = _resolveDisplayedVoiceName({
      data,
      meta: data?.metadata || data?.playback_meta || null,
      fallbackVoiceId: voice,
    });
    const isDualSample = Boolean(data.timeline?.dual_voice || introState.enabled);
    if (label) {
      const bgmSummary = soundscape === "none" ? "no bgm" : `${soundscape.replace('_', ' ')} ${soundscapeVolume}%`;
      const scriptTag = resolved.scriptMode === "urdu"
        ? "🌙 Urdu • "
        : (resolved.scriptMode === "hinglish" ? "🔤 Hinglish • " : (resolved.scriptMode === "hindi" ? "🇮🇳 Hindi • " : ""));
      const storyTag = isDualSample ? "📖 Story + Poem • " : "";
      const engTag = reusedChirp ? "✨ Studio Master • " : "";
      label.innerText = `🎧 ${engTag}${storyTag}${scriptTag}${cleanVoiceName} • ${bgmSummary}`;
    }

    showInlineVoicePlayer("sample");
    _setAudioSrcSafe(audio, samplePlayableSrc);
    if (sampleSeek) {
      sampleSeek.value = "0";
      syncSliderVisual(sampleSeek, "0%");
    }
    audio.ontimeupdate = () => {
      const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : (Number(data.duration_sec) || 0);
      if (timeEl) {
        timeEl.innerText = `${formatSeconds(audio.currentTime)} / ${formatSeconds(dur)}`;
      }
      if (sampleSeek && dur > 0) {
        const pct = Math.min(100, Math.max(0, (audio.currentTime / dur) * 100));
        sampleSeek.value = pct.toFixed(1);
        syncSliderVisual(sampleSeek, `${Math.round(pct)}%`);
      }
    };
    audio.onended = () => {
      stopQuickSample();
    };
    audio.onpause = () => {
      if (playIcon) playIcon.innerText = "▶";
    };
    audio.onplay = () => {
      if (playIcon) playIcon.innerText = "⏸";
      const pEl = document.getElementById("mainPlayerAutoplayPrompt");
      if (pEl) pEl.classList.add("hidden");
    };

    try {
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("sample");
      await _playAudioWithFallback(audio, sampleFallbackUrl);
      if (playIcon) playIcon.innerText = "⏸";
      if (autoPrompt) autoPrompt.classList.add("hidden");
      const engKey = String(data?.engine_used || data?.tts_engine || "").toLowerCase();
      const studioMsg = engKey.includes("azure")
        ? `Playing Azure F0 voice (${cleanVoiceName})`
        : (engKey.includes("chirp") || reusedChirp
          ? `Playing Chirp 3: HD voice (${cleanVoiceName})`
          : (isDualSample
            ? `Reciting combined Story + Poem with ${cleanVoiceName}!`
            : `Reciting full poem with ${cleanVoiceName}!`));
      showFavToast(studioMsg, true);
    } catch (playErr) {
      if (playIcon) playIcon.innerText = "▶";
      const errName = String(playErr?.name || "");
      const errMsg = String(playErr?.message || "");
      if (errName === "NotAllowedError" || /notallowed|gesture|autoplay/i.test(errMsg)) {
        if (autoPrompt) autoPrompt.classList.remove("hidden");
        return;
      }
      if (autoPrompt) autoPrompt.classList.remove("hidden");
      console.warn("Main verse playback paused:", playErr);
    }
    void scriptToRecite;
    void fp;
  };

  try {
    const resolved = await resolveScriptForRecitation();
    if (controller && _sampleSynthesisAbort !== controller) return;
    const scriptToRecite = resolved.script || rawText;
    const introState = await ensureIntroStoryReadyBeforeRecite(rawText);
    if (controller && _sampleSynthesisAbort !== controller) return;

    const poemOvList = window.getMehfilPoemOverridesList();
    const pacingPresetId = getSelectedPacingPresetId();
    const contentModeSel = getSelectedContentFormatMode();
    const engineModeSel = getEngineMode();
    const studioVoiceSel = engineModeSel === "auto" ? getSelectedStudioVoiceId() : "";
    const studioPaceBiasSel = engineModeSel === "auto" ? getSelectedStudioPaceBias() : "";
    const fp = _computeActiveAudioFingerprint({
      text: scriptToRecite,
      voice,
      speed,
      pitch,
      pauseScale: getSelectedPauseScale(),
      soundscape,
      soundscapeVolume,
      autoDuck,
      introState,
      lexiconHash: window.__mehfilLexiconHash || "",
      poemOverrides: poemOvList,
      pacingPresetId,
      contentMode: contentModeSel,
      engineMode: engineModeSel,
      studioVoiceId: studioVoiceSel,
      studioPaceBias: studioPaceBiasSel,
    });

    // Smart Polished-Voice Reuse: play matching Studio AI audio ONLY in Auto mode (never hijack Manual Edge-TTS!)
    const active = window.__mehfilActiveAudio;
    if (
      engineModeSel === "auto"
      && active
      && active.fingerprint === fp
      && active.playableSrc
      && (String(active.engineUsed || "").toLowerCase().includes("chirp") || String(active.engineUsed || "").toLowerCase().includes("azure"))
    ) {
      if (typeof renderOwnerSpokenInspector === "function") {
        renderOwnerSpokenInspector(active.data, Boolean(window.MehfilAuthState?.isOwner));
      }
      await _bindAndPlayMainVerseBar({
        data: active.data,
        samplePlayableSrc: active.playableSrc,
        sampleFallbackUrl: active.fallbackUrl || active.url,
        resolved: active.resolved || resolved,
        introState: active.introState || introState,
        scriptToRecite,
        fp,
        reusedChirp: true,
      });
      return;
    }

    const payload = {
      script: scriptToRecite,
      voice: voice,
      engine_mode: engineModeSel,
      studio_voice_id: engineModeSel === "auto" ? (studioVoiceSel || "smart_auto") : undefined,
      studio_pace_bias: engineModeSel === "auto" ? (studioPaceBiasSel || "poetic") : undefined,
      emotion: "neutral",
      emotion_intensity: "balanced",
      speed: speed,
      tempo: speed,
      pitch: pitch,
      pitch_hz: pitch,
      pause_scale: getSelectedPauseScale(),
      soundscape_id: soundscape,
      soundscape_volume: soundscapeVolume,
      auto_duck: autoDuck,
      bypass_cache: false,
      source_script: resolved.sourceScript,
      script_mode: resolved.scriptMode,
      content_mode: contentModeSel,
      voice_role: "voice2_poet",
      auto_emotional_flow: false,
      intro_story: introState.enabled ? introState : undefined,
      expected_lexicon_hash: window.__mehfilLexiconHash || undefined,
      pacing_preset_id: pacingPresetId,
      poem_overrides: poemOvList.length ? poemOvList : undefined,
      pronunciation_lexicon: (window.MehfilPronunciationEngine && typeof window.MehfilPronunciationEngine.getActivePronunciationLexicon === "function")
        ? window.MehfilPronunciationEngine.getActivePronunciationLexicon()
        : []
    };

    const res = await fetch("/api/sample", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      signal: controller ? controller.signal : undefined,
      body: JSON.stringify(payload)
    });
    if (controller && _sampleSynthesisAbort !== controller) return;

    const data = await _readResponseJsonSafe(res);
    if (!res.ok) {
      if (res.status === 401 || res.status === 403) {
        throw new Error(data.detail || "Please sign in with your Creator account to play a sample.");
      }
      throw new Error(data.detail || `Sample recitation failed (HTTP ${res.status})`);
    }
    if (controller && _sampleSynthesisAbort !== controller) return;
    const samplePlayableSrc = _resolvePlayableAudioSrc(data, "sample") || data.sample_url || data.audio_url || data.r2_audio_url || "";
    const sampleFallbackUrl = data.r2_audio_url || data.sample_url || data.audio_url || "";

    applyRecitationResultToOutputs({
      data,
      scriptToRecite,
      resolved,
      voice,
      emotion,
      emotionIntensity,
      speed,
      pitch,
      soundscape,
      introState,
      isSample: true,
      preResolvedSrc: samplePlayableSrc,
      activeFingerprint: fp
    });

    await _bindAndPlayMainVerseBar({
      data,
      samplePlayableSrc,
      sampleFallbackUrl,
      resolved,
      introState,
      scriptToRecite,
      fp,
      reusedChirp: false,
    });

  } catch (err) {
    if (err && err.name === "AbortError") {
      return;
    }
    const rawMsg = String(err && err.message ? err.message : "");
    const friendly = /failed to fetch|networkerror|load failed/i.test(rawMsg)
      ? "Network timeout or connection reset while reciting — please try again."
      : (rawMsg || "Failed to generate sample.");
    showErrorToast(friendly);
  } finally {
    if (!controller || _sampleSynthesisAbort === controller || !_sampleSynthesisAbort) {
      if (controller && _sampleSynthesisAbort === controller) _sampleSynthesisAbort = null;
      setSynthesisStopBtnVisible("sample", false);
      if (sampleBtn) sampleBtn.disabled = false;
      if (sampleSpinner) sampleSpinner.classList.add("hidden");
      if (sampleIcon) sampleIcon.classList.remove("hidden");
      if (sampleText) sampleText.innerText = typeof tUi === "function" ? tUi("sampleBtn") : "Give Voice to Verse";
    }
  }
}

function seekMainAudioBy(deltaSec) {
  const audio = document.getElementById("audioPlayer");
  if (!audio || !(audio.currentSrc || audio.getAttribute("src"))) return;
  const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : (currentAudioExpectedDuration || 0);
  const next = Math.max(0, Math.min(dur || 99999, (audio.currentTime || 0) + Number(deltaSec || 0)));
  try { audio.currentTime = next; } catch {}
  if (typeof _syncComposerMiniPlayer === "function") _syncComposerMiniPlayer();
}

function stopMainAudio() {
  const audio = document.getElementById("audioPlayer");
  if (audio) {
    try { audio.pause(); } catch {}
    try { audio.currentTime = 0; } catch {}
  }
  const playIcon = document.getElementById("playPauseIcon");
  if (playIcon) playIcon.innerText = "▶";
  const seekBar = document.getElementById("audioSeekBar");
  if (seekBar) {
    seekBar.value = "0";
    syncSliderVisual(seekBar, "0%");
  }
  if (typeof _syncComposerMiniPlayer === "function") _syncComposerMiniPlayer();
}

function seekQuickSampleBy(deltaSec) {
  const audio = document.getElementById("mainVerseAudioPlayer");
  if (!audio || !(audio.currentSrc || audio.getAttribute("src"))) return;
  const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : (currentAudioExpectedDuration || 0);
  const next = Math.max(0, Math.min(dur || 99999, (audio.currentTime || 0) + Number(deltaSec || 0)));
  try { audio.currentTime = next; } catch {}
}

function onSeekQuickSample() {
  const audio = document.getElementById("mainVerseAudioPlayer");
  const sampleSeek = document.getElementById("quickSampleSeek");
  if (!audio || !sampleSeek) return;
  const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : (currentAudioExpectedDuration || 0);
  if (dur > 0) {
    const pct = parseFloat(sampleSeek.value) || 0;
    try { audio.currentTime = (pct / 100) * dur; } catch {}
    syncSliderVisual(sampleSeek, `${Math.round(pct)}%`);
  }
}

function stopQuickSample() {
  const audio = document.getElementById("mainVerseAudioPlayer");
  if (audio) {
    try { audio.pause(); } catch {}
    try { audio.currentTime = 0; } catch {}
  }
  const playIcon = document.getElementById("quickSampleIcon");
  if (playIcon) playIcon.innerText = "▶";
  const sampleSeek = document.getElementById("quickSampleSeek");
  if (sampleSeek) {
    sampleSeek.value = "0";
    syncSliderVisual(sampleSeek, "0%");
  }
  const timeEl = document.getElementById("quickSampleTime");
  const dur = Number.isFinite(audio?.duration) && audio.duration > 0 ? audio.duration : 0;
  if (timeEl) timeEl.innerText = `00:00 / ${formatSeconds(dur)}`;
}

function restartQuickSample() {
  const audio = document.getElementById("mainVerseAudioPlayer");
  const playIcon = document.getElementById("quickSampleIcon");
  const autoPrompt = document.getElementById("mainPlayerAutoplayPrompt");
  if (!audio || !(audio.currentSrc || audio.getAttribute("src"))) return;
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("sample");
  if (autoPrompt) autoPrompt.classList.add("hidden");
  try { audio.currentTime = 0; } catch {}
  const sampleSeek = document.getElementById("quickSampleSeek");
  if (sampleSeek) {
    sampleSeek.value = "0";
    syncSliderVisual(sampleSeek, "0%");
  }
  const timeEl = document.getElementById("quickSampleTime");
  const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : (currentAudioExpectedDuration || 0);
  if (timeEl) timeEl.innerText = `00:00 / ${formatSeconds(dur)}`;
  audio.play().catch(() => {});
  if (playIcon) playIcon.innerText = "⏸";
}

function toggleQuickSample() {
  const audio = document.getElementById("mainVerseAudioPlayer");
  const playIcon = document.getElementById("quickSampleIcon");
  const autoPrompt = document.getElementById("mainPlayerAutoplayPrompt");
  if (!audio || !(audio.currentSrc || audio.getAttribute("src"))) return;

  if (audio.paused) {
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("sample");
    if (autoPrompt) autoPrompt.classList.add("hidden");
    audio.play().catch(() => {});
    if (playIcon) playIcon.innerText = "⏸";
  } else {
    audio.pause();
    if (playIcon) playIcon.innerText = "▶";
  }
}

function closeQuickSample() {
  hideInlineVoicePlayer();
  window.__mehfilPoemOverrides = {};
  window.__mehfilPoemOverrideMeta = {};
  window.__mehfilActiveAudio = null;
  if (typeof renderPoemOverridesStatus === "function") renderPoemOverridesStatus();
  const mpBadge = document.getElementById("mainPlayerEngineBadge");
  if (mpBadge) mpBadge.classList.add("hidden");
  const insp = document.getElementById("ownerSpokenInspector");
  if (insp) {
    insp.classList.add("hidden");
    insp.removeAttribute("open");
  }
}

// =========================================================================
// + Add Custom Reference Voice Dialog (Native Top-Layer Modal & Upload)
// =========================================================================
function openAddVoiceDialog() {
  if (window.MehfilVoiceCloneStudio && typeof window.MehfilVoiceCloneStudio.openDialog === "function") {
    window.MehfilVoiceCloneStudio.openDialog();
    return;
  }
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
  if (window.MehfilVoiceCloneStudio && typeof window.MehfilVoiceCloneStudio.closeDialog === "function") {
    window.MehfilVoiceCloneStudio.closeDialog();
    return;
  }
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
  const dlg = document.getElementById("favoritesDialog");
  attachDialogBehavior(dlg);
  if (dlg) {
    dlg.addEventListener("close", () => {
      _syncHeaderNavActiveTab("studio");
    });
  }
}

function openFavoritesDialog() {
  const dlg = document.getElementById("favoritesDialog");
  _favoritesReplacePromptOpen = false;
  _editingFavoriteSlotId = null;
  renderFavoritesDialog();
  _syncHeaderNavActiveTab("saved");
  if (dlg && typeof dlg.showModal === "function" && !dlg.open) {
    dlg.showModal();
  }
}

function closeFavoritesDialog() {
  _favoritesReplacePromptOpen = false;
  _editingFavoriteSlotId = null;
  const dlg = document.getElementById("favoritesDialog");
  if (dlg && dlg.open) {
    dlg.close();
  }
}

function dismissFavoritesReplacePrompt() {
  _favoritesReplacePromptOpen = false;
  const bar = document.getElementById("favoritesReplaceBar");
  if (bar) bar.classList.add("hidden");
}

function openSaveCurrentFavoriteFlow() {
  studioFavorites = _clampStudioFavorites(studioFavorites);
  if (studioFavorites.length < MAX_STUDIO_FAVORITE_SLOTS) {
    saveCurrentAsFavorite(null);
    return;
  }
  _favoritesReplacePromptOpen = !_favoritesReplacePromptOpen;
  renderFavoritesDialog();
  if (_favoritesReplacePromptOpen) {
    document.getElementById("favoritesReplaceSlot0Btn")?.focus();
  }
}

function saveCurrentAsFavorite(replaceIndex = null, customName = null) {
  studioFavorites = _clampStudioFavorites(studioFavorites);
  const snap = getCurrentStudioPreset();
  const hasExplicitIndex = typeof replaceIndex === "number" && replaceIndex >= 0 && replaceIndex < MAX_STUDIO_FAVORITE_SLOTS;

  if (!hasExplicitIndex && studioFavorites.length >= MAX_STUDIO_FAVORITE_SLOTS) {
    _favoritesReplacePromptOpen = true;
    renderFavoritesDialog();
    showFavToast("Both slots (2 / 2) filled — pick Slot 1 or Slot 2 to replace.", false);
    return null;
  }

  const targetIdx = hasExplicitIndex ? Math.min(replaceIndex, studioFavorites.length) : studioFavorites.length;
  const existing = studioFavorites[targetIdx] || null;
  const entry = _normalizeStudioFavorite({
    id: existing?.id || `fav-${targetIdx + 1}-${Date.now()}`,
    name: customName || snap.name,
    voice_id: snap.voice_id,
    voice_label: snap.voice_label,
    pitch_hz: snap.pitch_hz,
    style_label: snap.style_label,
    tempo: snap.tempo,
    soundscape_id: snap.soundscape_id,
    soundscape_label: snap.soundscape_label,
    soundscape_volume: snap.soundscape_volume,
    aspect_ratio: snap.aspect_ratio,
    updated_at: Date.now(),
  }, targetIdx);

  if (!entry) return null;
  if (targetIdx < studioFavorites.length) {
    studioFavorites[targetIdx] = entry;
  } else {
    studioFavorites.push(entry);
  }

  _favoritesReplacePromptOpen = false;
  _editingFavoriteSlotId = null;
  saveStudioFavoritesLocal();
  scheduleSaveUserPreferences();
  renderFavoritesDialog();
  showFavToast(`★ Saved Slot ${targetIdx + 1}: ${entry.name} (${studioFavorites.length} / ${MAX_STUDIO_FAVORITE_SLOTS})`, true);
  return entry;
}

function updateFavoriteSlot(slotId) {
  const idx = studioFavorites.findIndex(f => f.id === slotId);
  if (idx === -1) return;
  saveCurrentAsFavorite(idx);
}

function startRenameFavoriteSlot(slotId) {
  _editingFavoriteSlotId = slotId;
  renderFavoritesDialog();
  const inp = document.getElementById(`favNameInput-${slotId}`);
  if (inp) {
    inp.focus();
    inp.select();
  }
}

function cancelRenameFavoriteSlot() {
  _editingFavoriteSlotId = null;
  renderFavoritesDialog();
}

function commitRenameFavoriteSlot(slotId, rawValue) {
  const idx = studioFavorites.findIndex(f => f.id === slotId);
  _editingFavoriteSlotId = null;
  if (idx === -1) {
    renderFavoritesDialog();
    return;
  }
  const clean = String(rawValue || "").trim().slice(0, 64);
  if (clean) {
    studioFavorites[idx] = { ...studioFavorites[idx], name: clean, updated_at: Date.now() };
    saveStudioFavoritesLocal();
    scheduleSaveUserPreferences();
    showFavToast(`Renamed Slot ${idx + 1} to "${clean}".`, true);
  }
  renderFavoritesDialog();
}

function applyFavoriteSlot(slotId) {
  const slot = studioFavorites.find(f => f.id === slotId);
  if (!slot) return;
  _favoritesReplacePromptOpen = false;
  _editingFavoriteSlotId = null;
  applyStudioPreset(slot, { save: true, aspectRatio: true });
  showFavToast(`★ Applied "${slot.name}" (no recitation started).`, true);
}

function removeFavoriteSlot(slotId) {
  const target = studioFavorites.find(f => f.id === slotId);
  studioFavorites = _clampStudioFavorites(studioFavorites.filter(f => f.id !== slotId));
  if (_editingFavoriteSlotId === slotId) _editingFavoriteSlotId = null;
  if (studioFavorites.length < MAX_STUDIO_FAVORITE_SLOTS) {
    _favoritesReplacePromptOpen = false;
  }
  saveStudioFavoritesLocal();
  scheduleSaveUserPreferences();
  renderFavoritesDialog();
  showFavToast(target ? `Removed "${target.name}".` : "Removed favorite slot.", false);
}

function resetControlsFromFavorites() {
  resetStudioDefaults();
  renderFavoritesDialog();
}

function _isFavoriteSlotActive(slot) {
  if (!slot) return false;
  const cur = getCurrentStudioPreset();
  const volMatch = cur.soundscape_id === "none"
    ? true
    : Math.abs(Number(slot.soundscape_volume ?? 45) - Number(cur.soundscape_volume ?? 45)) <= 1;
  return (
    slot.voice_id === cur.voice_id &&
    Number(slot.pitch_hz ?? 0) === Number(cur.pitch_hz ?? 0) &&
    Math.abs(Number(slot.tempo ?? TEMPO_DEFAULT) - Number(cur.tempo ?? TEMPO_DEFAULT)) < 0.005 &&
    slot.soundscape_id === cur.soundscape_id &&
    volMatch
  );
}

function renderFavoritesDialog() {
  const dlg = document.getElementById("favoritesDialog");
  const body = document.getElementById("favoritesDialogBody");
  const badge = document.getElementById("favoritesDialogCountBadge");
  const saveBtn = document.getElementById("favoritesSaveCurrentBtn");
  const clearBtn = document.getElementById("favoritesClearAllBtn");
  const replaceBar = document.getElementById("favoritesReplaceBar");
  const repSlot0Btn = document.getElementById("favoritesReplaceSlot0Btn");
  const repSlot1Btn = document.getElementById("favoritesReplaceSlot1Btn");
  if (!body) return;

  studioFavorites = _clampStudioFavorites(studioFavorites);
  const total = studioFavorites.length;
  const hasAny = total > 0 || mehfil_fav_voices.length > 0 || mehfil_fav_bgms.length > 0;
  if (badge) badge.textContent = `${total} / ${MAX_STUDIO_FAVORITE_SLOTS} Saved`;

  if (saveBtn) {
    saveBtn.disabled = false;
    saveBtn.textContent = total >= MAX_STUDIO_FAVORITE_SLOTS ? "↻ Replace Slot" : tUi("saveCurrentFavBtn");
    saveBtn.setAttribute("aria-expanded", _favoritesReplacePromptOpen ? "true" : "false");
  }

  if (replaceBar) {
    const showReplace = _favoritesReplacePromptOpen && total >= MAX_STUDIO_FAVORITE_SLOTS;
    replaceBar.classList.toggle("hidden", !showReplace);
    if (showReplace) {
      if (repSlot0Btn && studioFavorites[0]) {
        repSlot0Btn.textContent = `Replace Slot 1 (${studioFavorites[0].voice_label})`;
      }
      if (repSlot1Btn && studioFavorites[1]) {
        repSlot1Btn.textContent = `Replace Slot 2 (${studioFavorites[1].voice_label})`;
      }
    }
  }

  if (clearBtn) {
    clearBtn.disabled = !hasAny;
    clearBtn.classList.toggle("opacity-40", !hasAny);
    clearBtn.classList.toggle("cursor-not-allowed", !hasAny);
  }

  const live = getCurrentStudioPreset();
  const livePitchStr = live.pitch_hz >= 0 ? `+${live.pitch_hz} Hz` : `${live.pitch_hz} Hz`;
  const liveBgmText = live.soundscape_id === "none" ? "No BGM" : `${live.soundscape_label} (${live.soundscape_volume}%)`;
  const liveBannerHtml = `
    <div class="fav-slot-chip rounded-xl px-3 py-2 text-[11px] font-mono flex items-center justify-between gap-2 flex-wrap">
      <span class="font-semibold">Current Studio:</span>
      <span class="truncate">${escapeHtmlAttr(live.voice_label)} · ${livePitchStr} · ${live.tempo.toFixed(2)}x · ${escapeHtmlAttr(liveBgmText)}</span>
    </div>
  `;

  if (total === 0) {
    body.innerHTML = `
      ${liveBannerHtml}
      <div class="fav-empty-state text-center py-6 px-4 rounded-xl space-y-2">
        <p class="text-sm font-semibold fav-star-accent">☆ No Studio Favorites Saved Yet</p>
        <p class="text-[11px] fav-dialog-desc font-mono">
          Click <strong>+ Save Current</strong> above to save your active Voice, Pitch, Speed &amp; BGM into Slot 1 or Slot 2.
        </p>
      </div>
    `;
    return;
  }

  const cardsHtml = studioFavorites.map((slot, idx) => {
    const isActive = _isFavoriteSlotActive(slot);
    const isEditing = (_editingFavoriteSlotId === slot.id);
    const pitchStr = slot.pitch_hz >= 0 ? `+${slot.pitch_hz} Hz` : `${slot.pitch_hz} Hz`;
    const bgmChip = slot.soundscape_id === "none"
      ? "🔇 No BGM"
      : `🎵 ${escapeHtmlAttr(slot.soundscape_label)} (${slot.soundscape_volume}%)`;

    const titleHtml = isEditing
      ? `
        <input id="favNameInput-${escapeHtmlAttr(slot.id)}" type="text" maxlength="64"
          value="${escapeHtmlAttr(slot.name)}"
          onclick="event.stopPropagation()"
          onkeydown="if (event.key === 'Enter') { event.preventDefault(); commitRenameFavoriteSlot('${escapeJsArg(slot.id)}', this.value); } else if (event.key === 'Escape') { event.preventDefault(); cancelRenameFavoriteSlot(); }"
          class="fav-label-input px-2 py-0.5 rounded text-xs font-mono w-44 max-w-full" />
        <button type="button" onclick="event.stopPropagation(); commitRenameFavoriteSlot('${escapeJsArg(slot.id)}', document.getElementById('favNameInput-${escapeJsArg(slot.id)}')?.value || '')"
          class="fav-action-btn fav-action-btn--primary px-2 py-0.5 rounded text-[10px] font-mono cursor-pointer">Save</button>
        <button type="button" onclick="event.stopPropagation(); cancelRenameFavoriteSlot()"
          class="fav-action-btn px-2 py-0.5 rounded text-[10px] font-mono cursor-pointer">Cancel</button>
      `
      : `
        <strong class="text-xs font-semibold truncate">${escapeHtmlAttr(slot.name)}</strong>
        <button type="button" onclick="event.stopPropagation(); startRenameFavoriteSlot('${escapeJsArg(slot.id)}')"
          aria-label="Rename slot ${idx + 1}" title="Rename preset label"
          class="fav-action-btn px-1.5 py-0 rounded text-[10px] font-mono cursor-pointer">✎</button>
      `;

    return `
      <div class="fav-slot-card ${isActive ? "is-active" : ""} p-3 rounded-xl space-y-2 cursor-pointer"
        onclick="if (event.target.closest('button,input')) return; applyFavoriteSlot('${escapeJsArg(slot.id)}')"
        title="Click to apply ${escapeHtmlAttr(slot.name)}">
        <div class="fav-slot-card-row flex items-start justify-between gap-2.5">
          <div class="min-w-0 flex-1 space-y-1">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="text-[10px] font-mono font-bold fav-dialog-desc uppercase">Slot ${idx + 1}</span>
              ${titleHtml}
              ${isActive ? `<span class="fav-slot-active-badge text-[9px] px-1.5 py-0.5 rounded font-mono font-bold">Active</span>` : ""}
            </div>
            <div class="flex items-center gap-1.5 flex-wrap text-[10px] font-mono">
              <span class="fav-slot-chip px-1.5 py-0.5 rounded">🎙️ ${escapeHtmlAttr(slot.voice_label)}</span>
              <span class="fav-slot-chip px-1.5 py-0.5 rounded">🎚️ ${pitchStr}</span>
              <span class="fav-slot-chip px-1.5 py-0.5 rounded">⏱ ${slot.tempo.toFixed(2)}x</span>
              <span class="fav-slot-chip px-1.5 py-0.5 rounded">${bgmChip}</span>
            </div>
          </div>
          <div class="fav-slot-actions flex items-center gap-1 shrink-0">
            <button type="button" onclick="event.stopPropagation(); applyFavoriteSlot('${escapeJsArg(slot.id)}')"
              class="fav-action-btn fav-action-btn--primary px-2.5 py-1 rounded-lg text-[10px] font-mono font-bold cursor-pointer">
              Apply
            </button>
            <button type="button" onclick="event.stopPropagation(); updateFavoriteSlot('${escapeJsArg(slot.id)}')"
              title="Overwrite Slot ${idx + 1} with current Studio controls"
              class="fav-action-btn px-2 py-1 rounded-lg text-[10px] font-mono font-semibold cursor-pointer">
              Update
            </button>
            <button type="button" onclick="event.stopPropagation(); removeFavoriteSlot('${escapeJsArg(slot.id)}')"
              aria-label="Remove favorite slot ${idx + 1}: ${escapeHtmlAttr(slot.name)}" title="Remove saved slot"
              class="fav-action-btn fav-action-btn--danger px-2 py-1 rounded-lg text-xs font-mono font-bold cursor-pointer">
              ×
            </button>
          </div>
        </div>
      </div>
    `;
  }).join("");

  body.innerHTML = `${liveBannerHtml}<div class="space-y-2">${cardsHtml}</div>`;

  if (dlg && dlg.open && !dlg.contains(document.activeElement)) {
    document.getElementById("favoritesDialogCloseBtn")?.focus();
  }
}

function clearAllFavorites() {
  studioFavorites = [];
  _favoritesReplacePromptOpen = false;
  _editingFavoriteSlotId = null;
  ["voices", "bgms"].forEach(category => {
    const store = _getFavoriteStore(category);
    if (store) {
      store.list.splice(0, store.list.length);
      saveFavorites(category);
      store.render();
    }
  });
  saveStudioFavoritesLocal();
  scheduleSaveUserPreferences();
  renderFavoritesDialog();
  showFavToast("Cleared all saved Favorites.", false);
}

async function deleteCustomVoice(voiceId, ev) {
  if (ev) ev.stopPropagation();
  const v = allVoices.find(x => x.id === voiceId);
  const label = v?.short_name || v?.name || voiceId;
  if (!window.confirm(`Delete custom voice "${label}" permanently?`)) return;
  try {
    const res = await fetch(`/api/voices/custom/${encodeURIComponent(voiceId)}`, {
      method: "DELETE",
      credentials: "same-origin",
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Delete failed (HTTP ${res.status})`);
    if (Array.isArray(data.voices)) {
      allVoices = data.voices;
    } else {
      allVoices = allVoices.filter(x => x.id !== voiceId);
    }
    if (selectedVoiceId === voiceId) {
      selectedVoiceId = allVoices.some(x => x.id === "hi-IN-SwaraNeural")
        ? "hi-IN-SwaraNeural"
        : (allVoices[0]?.id || "hi-IN-MadhurNeural");
    }
    renderVoiceCards();
    syncQuickVoiceDropdown();
    showFavToast(`Deleted "${label}"`, false);
  } catch (err) {
    showErrorToast(err?.message || "Failed to delete custom voice.");
  }
}
window.deleteCustomVoice = deleteCustomVoice;

function onCustomVoiceCloned(data) {
  if (Array.isArray(data?.voices)) {
    allVoices = data.voices;
  }
  if (data?.voice_id) {
    selectedVoiceId = data.voice_id;
  }
  const badge = document.getElementById("voiceCountBadge");
  if (badge && allVoices.length) {
    badge.innerText = `${tUi("syncedVoicesPrefix")} ${allVoices.length} ${tUi("voicesUnit")}`;
  }
  renderVoiceCards();
  syncQuickVoiceDropdown();
}
window.onCustomVoiceCloned = onCustomVoiceCloned;

function initAddVoiceDialog() {
  if (window.MehfilVoiceCloneStudio && typeof window.MehfilVoiceCloneStudio.init === "function") {
    window.MehfilVoiceCloneStudio.init();
    return;
  }
  const dlg = document.getElementById("addVoiceDialog");
  if (dlg) attachDialogBehavior(dlg);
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
  midnight: {
    bgTop: "#161922",
    bgBottom: "#0D0F14",
    ink: "#F5EFE6",
    muted: "#94A3B8",
    accent: "#93C5FD",
    frameOuter: "rgba(147, 197, 253, 0.35)",
    frameInner: "rgba(148, 163, 184, 0.22)",
    dark: true,
  },
  mehfil: {
    bgTop: "#24150E",
    bgBottom: "#120A07",
    ink: "#FBF3E4",
    muted: "#D6B89C",
    accent: "#F59E0B",
    frameOuter: "rgba(217, 119, 6, 0.52)",
    frameInner: "rgba(245, 158, 11, 0.26)",
    dark: true,
  },
};

function initPostCanvasStudio() {
  try {
    const savedTheme = safeStorageGet("mehfil_post_theme");
    if (savedTheme && ["parchment", "midnight", "mehfil", "custom"].includes(savedTheme)) {
      postTheme = savedTheme;
    }
    const savedOverlay = safeStorageGet("mehfil_custom_overlay");
    if (savedOverlay === "dark" || savedOverlay === "parchment") {
      postCustomOverlay = savedOverlay;
    }
    const savedHandle = safeStorageGet("mehfil_poet_handle");
    if (typeof savedHandle === "string") {
      poetHandle = savedHandle;
    }
    const savedBg = safeStorageGet("mehfil_custom_bg_dataurl") || "";
    if (savedBg && savedBg.startsWith("data:image/")) {
      postCustomBgDataUrl = savedBg;
      _loadCustomBgImage(savedBg);
    } else if (postTheme === "custom") {
      postTheme = "parchment";
    }
  } catch (e) {
    if (postTheme === "custom" && !postCustomBgDataUrl) postTheme = "parchment";
  }

  const handleInput = document.getElementById("poetHandleInput");
  if (handleInput) handleInput.value = poetHandle;

  window.setPostBackgroundTheme = setPostBackgroundTheme;
  window.getActiveUploadedBgDataUrl = () => (postTheme === "custom" && postCustomBgDataUrl ? postCustomBgDataUrl : "");
  window.setSharedUploadedBgDataUrl = (dataUrl) => {
    const clean = String(dataUrl || "").trim();
    if (!clean) {
      clearCustomPostBg();
      return;
    }
    postCustomBgDataUrl = clean;
    postTheme = "custom";
    cachedReelExport = { key: "", data: null };
    try {
      safeStorageSet("mehfil_custom_bg_dataurl", clean);
      safeStorageSet("mehfil_post_theme", "custom");
    } catch {}
    _loadCustomBgImage(clean);
    updatePostCanvasThemeUI();
  };
  updatePostCanvasThemeUI();
}

function _loadCustomBgImage(dataUrl) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      postCustomBgImage = img;
      renderStagePostThumbnail();
      window.MehfilCoverStudio?.renderCoverAndGridPreviews?.();
      resolve(img);
    };
    img.onerror = () => {
      postCustomBgImage = null;
      resolve(null);
    };
    img.src = dataUrl;
  });
}

function setPostBackgroundTheme(themeKey) {
  if (themeKey === "custom" && !postCustomBgDataUrl) {
    document.getElementById("pubCardBgInput")?.click();
    return;
  }
  postTheme = ["parchment", "midnight", "mehfil", "custom"].includes(themeKey) ? themeKey : "parchment";
  cachedReelExport = { key: "", data: null };
  try {
    safeStorageSet("mehfil_post_theme", postTheme);
  } catch (e) {}
  updatePostCanvasThemeUI();
  window.MehfilCoverStudio?.renderCoverAndGridPreviews?.();
}

function clearCustomPostBg() {
  postCustomBgDataUrl = "";
  postCustomBgImage = null;
  const fileInput = document.getElementById("pubCardBgInput");
  if (fileInput) fileInput.value = "";
  try {
    safeStorageRemove("mehfil_custom_bg_dataurl");
  } catch (e) {}
  setPostBackgroundTheme("parchment");
}

function onPoetHandleChanged(val) {
  poetHandle = String(val || "").slice(0, 40);
  cachedReelExport = { key: "", data: null };
  try {
    safeStorageSet("mehfil_poet_handle", poetHandle);
  } catch (e) {}
  setCreatorBrandingPref({ poet_name: poetHandle }, { save: true });
  renderStagePostThumbnail();
  if (window.MehfilCoverStudio?.renderCoverAndGridPreviews) {
    window.MehfilCoverStudio.renderCoverAndGridPreviews();
  }
}

try {
  Object.defineProperty(window, "postTheme", { get: () => postTheme, configurable: true });
  Object.defineProperty(window, "postCustomBgDataUrl", { get: () => postCustomBgDataUrl, configurable: true });
} catch (_) {}

function updatePostCanvasThemeUI() {
  ["parchment", "midnight", "mehfil", "custom"].forEach((key) => {
    const el = document.getElementById(`bgPreset-${key}`);
    if (!el) return;
    const isAct = (key === postTheme);
    el.classList.toggle("is-active", isAct);
    if (el.tagName === "BUTTON") {
      el.setAttribute("aria-pressed", isAct ? "true" : "false");
    }
  });

  renderStagePostThumbnail();
  if (window.MehfilCoverStudio?.renderCoverAndGridPreviews) {
    window.MehfilCoverStudio.renderCoverAndGridPreviews();
  }
}

try {
  Object.defineProperty(window, "postTheme", { get: () => postTheme, configurable: true });
  Object.defineProperty(window, "postCustomBgDataUrl", { get: () => postCustomBgDataUrl, configurable: true });
} catch (_) {}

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
  const modalBox = document.getElementById("modalLyricsBox");
  const fromStage = (currentRecitedText || modalBox?.innerText || "").trim();
  if (fromStage) return fromStage;

  const raw = document.getElementById("rawInput")?.value?.trim() || "";
  if (typeof isHinglishInputText === "function" && isHinglishInputText(raw)) {
    const target = document.querySelector('input[name="hinglishReciteTarget"]:checked')?.value || hinglishTargetLang;
    if (target === "urdu") return document.getElementById("convertedUrduText")?.value?.trim() || raw;
    if (target === "hinglish") return document.getElementById("convertedHinglishText")?.value?.trim() || raw;
    return document.getElementById("convertedHindiText")?.value?.trim() || raw;
  }
  return raw || SAMPLES.dard;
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

async function renderSocialCardCanvas(canvas, W = 1080, H = 1350, mode = "post", opts = {}) {
  const stampSignature = opts?.stampSignature !== false;
  if (!canvas) return canvas;
  canvas.width = W;
  canvas.height = H;
  if (document.fonts && document.fonts.ready) {
    try { await document.fonts.ready; } catch (e) {}
  }

  const ctx = canvas.getContext("2d");
  const isReel = (mode === "reel");
  const textToDraw = getExportShayariText();
  const isUrdu = /[\u0600-\u06FF]/.test(textToDraw);

  const useSyncedReelVisualBg = isReel && (document.getElementById("pubAlsoUseReelBgToggle")?.checked ?? true);
  const syncedReelBmp = useSyncedReelVisualBg && window.MehfilCoverSync?.getSyncState?.()?.coverSyncMode !== "unlinked"
    ? window.MehfilCoverStudio?.getSyncedBgBitmap?.()
    : null;
  const rawPal = getActivePostPalette();
  const pal = (syncedReelBmp && !(postTheme === "custom" && postCustomOverlay === "parchment"))
    ? {
      ink: "#FFF9EE",
      muted: "#E8DAC4",
      accent: "#F0D39A",
      frameOuter: "rgba(240, 211, 154, 0.50)",
      frameInner: "rgba(255, 249, 238, 0.25)",
      dark: true,
    }
    : rawPal;

  // 1. Background Fill / Procedural Texture / Custom Image
  if ((postTheme === "custom" && postCustomBgImage) || syncedReelBmp) {
    const img = (postTheme === "custom" && postCustomBgImage) ? postCustomBgImage : syncedReelBmp;
    const iw = img.naturalWidth || img.width;
    const ih = img.naturalHeight || img.height;
    const scale = Math.max(W / iw, H / ih);
    const dw = iw * scale;
    const dh = ih * scale;
    ctx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);

    if (postTheme === "custom" && postCustomOverlay === "parchment") {
      const grad = ctx.createRadialGradient(W / 2, H * 0.45, W * 0.12, W / 2, H * 0.5, Math.max(W, H) * 0.72);
      grad.addColorStop(0, "rgba(250, 246, 238, 0.78)");
      grad.addColorStop(1, "rgba(235, 223, 206, 0.90)");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);
    } else {
      const grad = ctx.createRadialGradient(W / 2, H * 0.44, W * 0.10, W / 2, H * 0.5, Math.max(W, H) * 0.74);
      grad.addColorStop(0, "rgba(12, 9, 8, 0.56)");
      grad.addColorStop(1, "rgba(8, 6, 5, 0.80)");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);
    }
  } else {
    const bgGrad = ctx.createLinearGradient(0, 0, W * 0.3, H);
    bgGrad.addColorStop(0, pal.bgTop);
    bgGrad.addColorStop(1, pal.bgBottom);
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, W, H);

    if (postTheme === "parchment") {
      // Subtle paper edge vignette & deterministic aged grain specks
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
    } else if (postTheme === "midnight") {
      const mist = ctx.createRadialGradient(W * 0.25, H * 0.22, 40, W * 0.35, H * 0.35, H * 0.65);
      mist.addColorStop(0, "rgba(56, 189, 248, 0.10)");
      mist.addColorStop(1, "rgba(13, 15, 20, 0)");
      ctx.fillStyle = mist;
      ctx.fillRect(0, 0, W, H);

      ctx.save();
      ctx.strokeStyle = "rgba(147, 197, 253, 0.06)";
      ctx.lineWidth = 1.5;
      let seed = 2026;
      for (let i = 0; i < 65; i++) {
        seed = (seed * 48271) % 2147483647;
        const rx = seed % W;
        seed = (seed * 48271) % 2147483647;
        const ry = seed % H;
        ctx.beginPath();
        ctx.moveTo(rx, ry);
        ctx.lineTo(rx - 14, ry + 48);
        ctx.stroke();
      }
      ctx.restore();
    } else if (postTheme === "mehfil") {
      const candle = ctx.createRadialGradient(W / 2, H * 0.28, 30, W / 2, H * 0.38, H * 0.60);
      candle.addColorStop(0, "rgba(217, 119, 6, 0.22)");
      candle.addColorStop(0.55, "rgba(180, 83, 9, 0.07)");
      candle.addColorStop(1, "rgba(18, 10, 7, 0)");
      ctx.fillStyle = candle;
      ctx.fillRect(0, 0, W, H);
    }
  }

  // 2. Decorative Editorial Frame & Safe-Zone Bounding (Responsive across 9:16, 3:4, 16:9, 1:1)
  const isLandscape = W > H;
  const isSquare = W === H;
  const isPortrait34 = !isLandscape && !isSquare && H <= 1500;
  const frameX = isLandscape ? 110 : 68;
  const frameW = W - frameX * 2;
  const frameY = isReel
    ? (isLandscape ? 72 : (isSquare ? 88 : (isPortrait34 ? 120 : 220)))
    : 68;
  const frameH = isReel
    ? (isLandscape ? (H - 220) : (isSquare ? 770 : (isPortrait34 ? 980 : 1190)))
    : (H - 136);

  ctx.save();
  ctx.strokeStyle = pal.frameOuter;
  ctx.lineWidth = 2.5;
  ctx.strokeRect(frameX, frameY, frameW, frameH);
  ctx.strokeStyle = pal.frameInner;
  ctx.lineWidth = 1.25;
  ctx.strokeRect(frameX + 14, frameY + 14, frameW - 28, frameH - 28);
  ctx.restore();
  _drawCornerOrnaments(ctx, frameX, frameY, frameW, frameH, pal.accent, 28);

  // 3. Top Title Flourish ("महफ़िल • MEHFIL")
  const titleY = isReel ? (frameY + (isLandscape ? 54 : 76)) : 152;
  ctx.save();
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = pal.accent;
  ctx.font = '600 26px "Tiro Devanagari Hindi", "Playfair Display", Georgia, serif';
  ctx.fillText("महफ़िल  •  MEHFIL", W / 2, titleY);

  ctx.strokeStyle = pal.frameOuter;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(W / 2 - 140, titleY + 26);
  ctx.lineTo(W / 2 + 140, titleY + 26);
  ctx.stroke();
  ctx.restore();

  // 4. Auto-Scaled Shayari Typography (34px to 54px)
  const textAreaTop = isReel ? (titleY + 52) : 215;
  const handleReserve = poetHandle.trim() ? 96 : 48;
  const textAreaBottom = (frameY + frameH) - handleReserve;
  const maxTextW = frameW - 110;
  const maxTextH = Math.max(240, textAreaBottom - textAreaTop);

  const fontFamily = isUrdu
    ? '"Noto Nastaliq Urdu", "Noto Naskh Arabic", "Tiro Devanagari Hindi", Georgia, serif'
    : '"Tiro Devanagari Hindi", "Noto Serif Devanagari", Georgia, serif';

  let chosenSize = 34;
  let chosenLineH = 54;
  let wrappedLines = [];

  for (let fontSize = 54; fontSize >= 34; fontSize -= 2) {
    ctx.font = `400 ${fontSize}px ${fontFamily}`;
    const lines = _wrapCanvasLines(ctx, textToDraw, maxTextW);
    const lineMult = isUrdu ? 1.80 : (lines.length > 10 ? 1.46 : 1.62);
    const lh = Math.round(fontSize * lineMult);
    const totalH = lines.reduce((acc, item) => acc + (item.blank ? Math.round(lh * 0.48) : lh), 0);
    chosenSize = fontSize;
    chosenLineH = lh;
    wrappedLines = lines;
    if (totalH <= maxTextH) break;
  }

  // Second safety compact pass if still overflowing beyond 12+ lines
  const finalTotalH = wrappedLines.reduce((acc, item) => acc + (item.blank ? Math.round(chosenLineH * 0.48) : chosenLineH), 0);
  if (finalTotalH > maxTextH && wrappedLines.length > 0) {
    const shrink = maxTextH / finalTotalH;
    chosenLineH = Math.max(38, Math.floor(chosenLineH * shrink));
  }

  const blockHeight = wrappedLines.reduce((acc, item) => acc + (item.blank ? Math.round(chosenLineH * 0.48) : chosenLineH), 0);
  let cursorY = textAreaTop + Math.max(0, (maxTextH - blockHeight) / 2) + chosenLineH * 0.5;

  ctx.save();
  ctx.font = `400 ${chosenSize}px ${fontFamily}`;
  ctx.fillStyle = pal.ink;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.direction = isUrdu ? "rtl" : "ltr";
  if (pal.dark || postTheme === "custom") {
    ctx.shadowColor = pal.dark ? "rgba(0, 0, 0, 0.55)" : "rgba(255, 255, 255, 0.45)";
    ctx.shadowBlur = 8;
    ctx.shadowOffsetY = 2;
  }

  for (const item of wrappedLines) {
    if (item.blank) {
      cursorY += Math.round(chosenLineH * 0.48);
      continue;
    }
    if (cursorY <= textAreaBottom) {
      ctx.fillText(item.text, W / 2, cursorY);
    }
    cursorY += chosenLineH;
  }
  ctx.restore();

  // 5. Pen Name / Channel Signature (Zero-Tofu Vector Dash; skipped during legacy Reel export so backend stamps safe zones once)
  const sigText = poetHandle.trim();
  const sigY = isReel && H >= 1600 ? (H - 510) : ((frameY + frameH) - 48);
  if (stampSignature) {
    ctx.save();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    if (sigText) {
      ctx.strokeStyle = pal.frameInner;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(W / 2 - 90, sigY - 26);
      ctx.lineTo(W / 2 + 90, sigY - 26);
      ctx.stroke();

      if (window.MehfilInstaCard && typeof window.MehfilInstaCard.drawZeroTofuSignOff === "function") {
        window.MehfilInstaCard.drawZeroTofuSignOff(ctx, sigText, W / 2, sigY, {
          isDark: Boolean(pal.dark),
          dashColor: pal.dark ? "#F0D39A" : "#8A5E2B",
          textColor: pal.accent,
          fontSize: 24,
          fontStr: '600 24px "Charm", "Inter", sans-serif',
          dashWidth: 18,
          gap: 10,
        });
      } else {
        const cleanSig = sigText.replace(/[\u2600-\u27BF]|\uFE0F/g, "").replace(/^[\s—–\-\u2010-\u2015]+/, "").trim();
        if (cleanSig) {
          ctx.font = '600 24px "Charm", "Inter", sans-serif';
          const tw = ctx.measureText(cleanSig).width;
          const dw = 18;
          const gap = 10;
          const sx = Math.round(W / 2 - (dw + gap + tw) / 2);
          ctx.strokeStyle = pal.dark ? "#F0D39A" : "#8A5E2B";
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.moveTo(sx, Math.round(sigY));
          ctx.lineTo(sx + dw, Math.round(sigY));
          ctx.stroke();
          ctx.textAlign = "left";
          ctx.fillStyle = pal.accent;
          ctx.fillText(cleanSig, sx + dw + gap, sigY);
        }
      }
    } else if (!isReel) {
      ctx.fillStyle = pal.muted;
      ctx.font = '500 18px "JetBrains Mono", "Inter", sans-serif';
      ctx.fillText("VOICE TO VERSE (V2V)  •  MEHFIL STUDIO", W / 2, sigY);
    }
    ctx.restore();
  }

  if (isReel) {
    const waveLineY = Math.min(H - 120, frameY + frameH + 25);
    ctx.save();
    ctx.strokeStyle = pal.frameInner;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(W / 2 - Math.min(380, Math.round(frameW * 0.4)), waveLineY);
    ctx.lineTo(W / 2 + Math.min(380, Math.round(frameW * 0.4)), waveLineY);
    ctx.stroke();
    ctx.restore();
  }

  return canvas;
}

async function renderStagePostThumbnail() {
  window.MehfilCoverStudio?.renderCoverAndGridPreviews?.();
  window.MehfilPublishUI?.refreshPreview?.();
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

const REEL_RATIO_DIMENSIONS = {
  "9:16": [1080, 1920],
  "3:4": [1080, 1440],
  "16:9": [1920, 1080],
  "1:1": [1080, 1080],
};

async function renderIntroStoryCard1080x1920({ quality = 0.86, aspectRatio = null } = {}) {
  const activeRatio = REEL_RATIO_DIMENSIONS[aspectRatio] ? aspectRatio : getPreferredAspectRatio();
  const [W, H] = REEL_RATIO_DIMENSIONS[activeRatio] || [1080, 1920];
  const isLandscape = W > H;
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  if (document.fonts && document.fonts.ready) {
    try { await document.fonts.ready; } catch (e) {}
  }

  const ctx = canvas.getContext("2d");
  const pal = getActivePostPalette();
  const introText = (document.getElementById("introStoryText")?.value || "").trim();
  const sharedBgUrl = window.getActiveUploadedBgDataUrl?.() || (postTheme === "custom" ? postCustomBgDataUrl : "");

  if (sharedBgUrl || (postTheme === "custom" && postCustomBgImage)) {
    let img = postCustomBgImage;
    if (sharedBgUrl && (!img || img.src !== sharedBgUrl)) {
      img = new Image();
      img.src = sharedBgUrl;
      try { await img.decode(); } catch {}
    }
    if (img && (img.naturalWidth || img.width)) {
      const iw = img.naturalWidth || img.width;
      const ih = img.naturalHeight || img.height;
      const sc = Math.max(W / iw, H / ih);
      ctx.drawImage(img, (W - iw * sc) / 2, (H - ih * sc) / 2, iw * sc, ih * sc);
      ctx.fillStyle = postCustomOverlay === "parchment" ? "rgba(250, 246, 238, 0.84)" : "rgba(12, 9, 8, 0.62)";
      ctx.fillRect(0, 0, W, H);
    }
  } else {
    const bgGrad = ctx.createLinearGradient(0, 0, W * 0.3, H);
    bgGrad.addColorStop(0, pal.bgTop);
    bgGrad.addColorStop(1, pal.bgBottom);
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, W, H);
  }

  const safeLeft = isLandscape ? 110 : 65;
  const safeRight = isLandscape ? (W - 110) : (W - 120);
  const frameTop = isLandscape ? 72 : Math.round(H * 0.115);
  const frameBot = isLandscape ? (H - 135) : Math.round(H * 0.745);
  const centerX = Math.round((safeLeft + safeRight) / 2);
  const maxSafeW = safeRight - safeLeft - 80;

  ctx.save();
  ctx.strokeStyle = pal.frameOuter;
  ctx.lineWidth = 2.5;
  ctx.strokeRect(safeLeft, frameTop, safeRight - safeLeft, frameBot - frameTop);

  const pillW = 360;
  const pillH = 54;
  const pillY = frameTop + (isLandscape ? 36 : 75);
  ctx.fillStyle = pal.dark ? "rgba(250, 241, 223, 0.14)" : "rgba(140, 53, 21, 0.11)";
  ctx.strokeStyle = pal.accent;
  ctx.lineWidth = 2;
  ctx.beginPath();
  if (typeof ctx.roundRect === "function") ctx.roundRect(centerX - pillW / 2, pillY, pillW, pillH, 27);
  else ctx.rect(centerX - pillW / 2, pillY, pillW, pillH);
  ctx.fill();
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = pal.accent;
  ctx.font = '700 24px "JetBrains Mono", Georgia, serif';
  ctx.fillText("कहानी  •  INTRO STORY", centerX, pillY + pillH / 2);

  const wc = introText.split(/\s+/).filter(Boolean).length;
  const isUrduStory = /[\u0600-\u06FF]/.test(introText);
  ctx.direction = isUrduStory ? "rtl" : "ltr";
  const fontSize = isLandscape ? (wc > 45 ? 32 : 38) : (wc > 52 ? 34 : (wc > 34 ? 39 : 46));
  const lh = Math.round(fontSize * 1.48);
  ctx.font = `500 ${fontSize}px "Tiro Devanagari Hindi", "Noto Serif Devanagari", "Noto Nastaliq Urdu", Georgia, serif`;
  const lines = _wrapCanvasLines(ctx, introText, maxSafeW);
  const totalH = lines.length * lh;
  const bodyTop = pillY + pillH + 36;
  const bodyBot = frameBot - 36;
  let yCur = Math.max(bodyTop + lh / 2, (bodyTop + bodyBot) / 2 - totalH / 2 + lh / 2);
  ctx.fillStyle = pal.ink;
  for (const item of lines) {
    if (!item.blank && yCur <= bodyBot) {
      ctx.fillText(item.text, centerX, yCur, maxSafeW);
    }
    yCur += lh;
  }
  ctx.restore();

  return canvas.toDataURL("image/jpeg", quality);
}
window.renderIntroStoryCard1080x1920 = renderIntroStoryCard1080x1920;

window.invalidateReelExportCache = function invalidateReelExportCache() {
  reelExportReqSeq += 1;
  cachedReelExport = { key: "", data: null };
};

async function _ensureReelExported(ratioOverride = null) {
  const effectiveAudioUrl = currentAudioUrl || window.__mehfilActiveAudio?.url || window.__mehfilActiveAudio?.fallbackUrl || "";
  if (!effectiveAudioUrl) {
    throw new Error("Please recite your shayari first to export a Reel MP4.");
  }
  const activeRatio = REEL_RATIO_DIMENSIONS[ratioOverride] ? ratioOverride : getPreferredAspectRatio();
  const [W, H] = REEL_RATIO_DIMENSIONS[activeRatio] || [1080, 1920];
  const includeWaveform = document.getElementById("reelWaveformToggle")?.checked ?? true;
  const accentColor = getActiveAccentHex();
  const introState = getIntroStoryState();
  const tlKey = activeSynthesizeTimeline ? `${activeSynthesizeTimeline.intro_end_sec}|${activeSynthesizeTimeline.poem_start_sec}` : "";
  const coverHead = (document.getElementById("pubCoverHeadline")?.value || "").trim();
  const coverSub = (document.getElementById("pubCoverSubtitle")?.value || "").trim();
  const wmChecked = document.getElementById("pubCoverWatermarkToggle")?.checked ?? true;
  const activeUploadedBg = window.getActiveUploadedBgDataUrl?.() || postCustomBgDataUrl || "";
  const useVisualReelBg = document.getElementById("pubAlsoUseReelBgToggle")?.checked ?? true;
  const coverRev = window.__mehfilCoverRevision || 0;
  const syncState = window.MehfilCoverSync?.getSyncState?.();
  const syncedPayload = window.MehfilInstaCard?.getCoverSyncPayload?.();
  const readyList = Array.isArray(syncedPayload?.readySlides) && syncedPayload.readySlides.length
    ? syncedPayload.readySlides
    : [];
  const slideSig = readyList.map((s) => `${s.slideIndex}:${s.sourceType}:${s.overlayMode}:${s.poemText}:${s.textZone}:${s.blobSize || 0}:${s.updatedAt || 0}`).join(";");
  const cacheKey = `${activeRatio}|${effectiveAudioUrl}|${getExportShayariText()}|${postTheme}|${postCustomOverlay}|${poetHandle}|${wmChecked ? 1 : 0}|${includeWaveform}|${introState.enabled}|${introState.text}|${coverHead}|${coverSub}|${tlKey}|${coverRev}|${syncState?.coverSyncMode || "visualCard"}|${slideSig}|${useVisualReelBg ? 1 : 0}|${activeUploadedBg.slice(0, 48)}`;
  if (cachedReelExport.key === cacheKey && cachedReelExport.data) {
    return cachedReelExport.data;
  }
  const reqSeq = ++reelExportReqSeq;

  const useUnifiedVisualSlides = Boolean(
    !(introState.enabled && introState.text) &&
    syncState?.coverSyncMode !== "unlinked" &&
    (syncState?.hasSyncedPayload || syncState?.coverSyncMode === "bgArt")
  );

  let frameDataUrl = "";
  let coverImageB64 = "";
  let slideExports = [];
  let resolvedAccent = accentColor;
  const activePenName = wmChecked ? poetHandle.trim() : "";

  if (useUnifiedVisualSlides && window.MehfilCoverSync && typeof window.MehfilCoverSync.ensureFrameZeroReady === "function") {
    const f0Res = await window.MehfilCoverSync.ensureFrameZeroReady(null, {
      ratio: activeRatio,
      stampSignature: true,
      holdFrames: false,
    });
    coverImageB64 = f0Res?.dataUrl || "";
    slideExports = window.MehfilCoverSync.getSlideEntriesForExport?.(0.90) || [];
    const approxBytes = slideExports.reduce((acc, s) => acc + (s.image_b64?.length || 0), 0);
    if (approxBytes > 3_100_000) {
      slideExports = window.MehfilCoverSync.getSlideEntriesForExport?.(0.84) || slideExports;
    }
    frameDataUrl = slideExports[0]?.image_b64 || coverImageB64;
    if (slideExports[0]) {
      resolvedAccent = slideExports[0].is_dark_scene ? "#F0D39A" : "#8A5E2B";
    }
  } else {
    const offscreen = document.createElement("canvas");
    await renderSocialCardCanvas(offscreen, W, H, "reel", { stampSignature: false });
    frameDataUrl = offscreen.toDataURL("image/jpeg", 0.88);
    coverImageB64 = frameDataUrl;
    if (window.MehfilCoverSync && typeof window.MehfilCoverSync.ensureFrameZeroReady === "function") {
      const f0Res = await window.MehfilCoverSync.ensureFrameZeroReady(null, {
        ratio: activeRatio,
        stampSignature: false,
        holdFrames: false,
      });
      coverImageB64 = f0Res?.dataUrl || frameDataUrl;
    } else if (window.MehfilCoverStudio?.renderCoverCard1080x1920) {
      coverImageB64 = await window.MehfilCoverStudio.renderCoverCard1080x1920(activeRatio, { stampSignature: false });
    }
  }

  const introCardB64 = introState.enabled ? await renderIntroStoryCard1080x1920({ quality: 0.86, aspectRatio: activeRatio }) : "";

  const res = await fetch("/api/export/reel", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      frame_data_url: frameDataUrl,
      cover_image_b64: (useUnifiedVisualSlides && coverImageB64 === frameDataUrl) ? undefined : coverImageB64,
      intro_card_b64: introCardB64 || undefined,
      timeline: activeSynthesizeTimeline || undefined,
      audio_url: effectiveAudioUrl,
      audio_fallback_url: currentAudioR2Url || undefined,
      accent_color: resolvedAccent,
      include_waveform: includeWaveform,
      aspect_ratio: activeRatio,
      poet_name: useUnifiedVisualSlides ? undefined : (activePenName || undefined),
      slides: slideExports.length ? slideExports : undefined,
      pre_stamped: useUnifiedVisualSlides,
    }),
  });
  const data = await _readResponseJsonSafe(res);
  if (!res.ok || !data.success) {
    if (res.status === 401 || res.status === 403) {
      throw new Error(data.detail || "Please sign in with your Creator account before exporting a Reel.");
    }
    throw new Error(data.detail || `Reel export failed (HTTP ${res.status})`);
  }
  if (typeof data === "object" && data) {
    data._slide_count = slideExports.length || 1;
  }
  if (reqSeq !== reelExportReqSeq) {
    return data;
  }
  cachedReelExport = { key: cacheKey, data };
  if (Array.isArray(data.platform_compat?.warnings) && data.platform_compat.warnings.length && typeof window.showFavToast === "function") {
    window.showFavToast(data.platform_compat.warnings[0], true);
  }

  // Bind bright Zero-Black <video> Preview directly inside Publish Studio
  const posterSrc = data.cover_url || data.local_cover_url || coverImageB64;
  const videoSrc = data.r2_url || data.reel_url || "";
  window.MehfilCoverStudio?.setRenderedReelPreview?.(videoSrc, posterSrc, activeRatio);

  return data;
}

async function exportAndDownloadReel(opts = {}) {
  const shouldDownload = opts?.download !== false;
  const reelBtn = document.getElementById("pubRenderReelBtn");
  const statusEl = document.getElementById("reelExportStatus");
  const origLabel = reelBtn ? reelBtn.textContent : "🎬 Render / Update Reel (.MP4)";

  if (reelBtn) {
    reelBtn.disabled = true;
    reelBtn.textContent = "⏳ Rendering 1080p Reel...";
  }
  if (statusEl) {
    statusEl.textContent = "⏳ Rendering 1080×1920 Reel (.MP4)...";
    statusEl.classList.remove("hidden");
  }

  try {
    const data = await _ensureReelExported();
    const dlUrl = data.download_url || data.reel_url;
    const fname = data.filename || "mehfil_reel.mp4";
    if (shouldDownload && dlUrl) {
      if (window.MehfilPWA && typeof window.MehfilPWA.shareOrDownloadFile === "function") {
        await window.MehfilPWA.shareOrDownloadFile(dlUrl, fname, "video/mp4", "Mehfil Shayari Reel");
      } else {
        _triggerBrowserDownload(dlUrl, fname);
      }
    }
    const kbLabel = Number.isFinite(data.file_size_bytes) ? `${(data.file_size_bytes / 1024).toFixed(0)} KB` : "";
    const timeLabel = data.render_time_sec ? ` in ${data.render_time_sec}s` : "";
    const slideCountLabel = data._slide_count > 1 ? `${data._slide_count} slides synced · ` : "";
    if (statusEl) {
      statusEl.textContent = shouldDownload
        ? `✅ ${slideCountLabel}Reel downloaded (${kbLabel}${timeLabel})`
        : `✅ ${slideCountLabel}Zero-Black Frame 0 ready (${kbLabel}${timeLabel}) — click Render again to download .MP4`;
    }
    showFavToast(shouldDownload ? "🎬 1080×1920 Reel (.MP4) downloaded!" : `🎬 ${slideCountLabel}Reel preview ready inside Publish Studio!`, true);
    return data;
  } catch (err) {
    showErrorToast(err.message || "Reel export failed.");
    if (statusEl) statusEl.classList.add("hidden");
    return null;
  } finally {
    if (reelBtn) {
      reelBtn.disabled = false;
      reelBtn.textContent = origLabel;
    }
  }
}
window.exportAndDownloadReel = exportAndDownloadReel;

// =========================================================================
// Owner-Only Live Engine Status Badge, Quota Popover & Side-by-Side A/B Word Fixer
// =========================================================================
function _formatCloudEngineLabel(rawEngine, cacheHit = false) {
  const key = String(rawEngine || "").trim().toLowerCase();
  let label = "Edge-TTS";
  if (key.includes("google") || key.includes("chirp")) label = "Chirp 3: HD";
  else if (key.includes("azure")) label = "Azure F0";
  else if (key.includes("edge") || !key) label = "Edge-TTS";
  else label = key;
  return cacheHit ? `Engine: R2 Cache (${label})` : `Engine: ${label}`;
}

function updateOwnerEngineBadge(rawEngine, cacheHit = false) {
  const key = String(rawEngine || "").trim().toLowerCase();
  const isChirp = key.includes("google") || key.includes("chirp");
  const lbl = document.getElementById("ownerEngineStatusLabel");
  if (lbl) lbl.textContent = _formatCloudEngineLabel(rawEngine, cacheHit);
  const stageBadge = document.getElementById("stageEngineBadge");
  const mainBadge = document.getElementById("mainPlayerEngineBadge");
  const applyEngBadge = (el) => {
    if (!el) return;
    if (isChirp) {
      el.textContent = cacheHit ? "Chirp 3: HD • R2 Cached" : "Chirp 3: HD";
      el.classList.add("is-chirp");
    } else if (key.includes("azure")) {
      el.textContent = cacheHit ? "Azure F0 • R2 Cached" : "Azure F0";
      el.classList.remove("is-chirp");
    } else {
      el.textContent = "Edge-TTS • Free";
      el.classList.remove("is-chirp");
    }
  };
  applyEngBadge(stageBadge);
  if (mainBadge) {
    mainBadge.classList.remove("hidden");
    applyEngBadge(mainBadge);
  }
  const srcBadge = document.getElementById("stageAudioSourceBadge");
  if (srcBadge) srcBadge.classList.add("hidden");
}

const _MEHFIL_CONTENT_MODE_STORAGE_KEY = "mehfil_content_mode";

function _normalizeContentFormatMode(rawMode) {
  return String(rawMode || "").trim().toLowerCase() === "story" ? "story" : "poem";
}

function _loadPersistedContentFormatMode() {
  try {
    const raw = safeStorageGet(_MEHFIL_CONTENT_MODE_STORAGE_KEY);
    const trimmed = String(raw || "").trim().toLowerCase();
    if (trimmed === "auto") {
      safeStorageSet(_MEHFIL_CONTENT_MODE_STORAGE_KEY, "poem");
      return "poem";
    }
    return trimmed === "story" ? "story" : "poem";
  } catch {
    return "poem";
  }
}

window.mehfilContentFormatMode = _loadPersistedContentFormatMode();

function getSelectedContentFormatMode() {
  return _normalizeContentFormatMode(window.mehfilContentFormatMode);
}

function setContentFormatMode(mode, { persist = true } = {}) {
  const prev = getSelectedContentFormatMode();
  const next = _normalizeContentFormatMode(mode);
  window.mehfilContentFormatMode = next;
  if (persist) {
    try {
      safeStorageSet(_MEHFIL_CONTENT_MODE_STORAGE_KEY, next);
    } catch {}
  }
  const wrap = document.getElementById("contentModeToggle");
  if (wrap) {
    wrap.querySelectorAll('[role="radio"]').forEach((btn) => {
      const btnMode = btn.getAttribute("data-mode") || btn.getAttribute("data-content-mode") || "poem";
      const active = btnMode === next;
      btn.setAttribute("aria-checked", active ? "true" : "false");
      btn.tabIndex = active ? 0 : -1;
      btn.classList.toggle("is-active", active);
    });
  }
  if (typeof updateStudioAutoTuneBadge === "function") {
    updateStudioAutoTuneBadge();
  }
  if (typeof _syncPacingPresetToContentFormat === "function") {
    _syncPacingPresetToContentFormat(next);
  }
  if (prev !== next) {
    cachedReelExport = { key: "", data: null };
    if (window.__mehfilActiveAudio && typeof window.__mehfilActiveAudio === "object") {
      window.__mehfilActiveAudio = {
        ...window.__mehfilActiveAudio,
        staleForFormat: next,
      };
    }
  }
}
window.setContentFormatMode = setContentFormatMode;

let _mehfilEngineMode = "manual";
let _studioCatalogFetchSeq = 0;
let _mehfilStudioCatalog = {
  voices: [],
  favorite_voices: [],
  chirp_available: false,
  azure_available: false,
  can_use_auto_mode: false,
  key_source: "none",
  auto_ready: false,
  is_owner: false,
  authenticated: false,
  loaded: false,
};
let _mehfilStudioVoiceId = (() => {
  try {
    return String(safeStorageGet("mehfil_studio_voice_id") || "smart_auto").trim() || "smart_auto";
  } catch {
    return "smart_auto";
  }
})();
let _mehfilStudioGenderFilter = (() => {
  try {
    const f = String(safeStorageGet("mehfil_studio_gender_filter") || "all").trim().toLowerCase();
    return ["all", "male", "female", "favorites"].includes(f) ? f : "all";
  } catch {
    return "all";
  }
})();
let _mehfilStudioFavorites = (() => {
  try {
    const raw = JSON.parse(safeStorageGet("mehfil_studio_fav_voices") || "[]");
    return Array.isArray(raw) ? raw.map((x) => String(x || "").trim()).filter(Boolean) : [];
  } catch {
    return [];
  }
})();
let _mehfilStudioPaceBias = (() => {
  try {
    const b = String(safeStorageGet("mehfil_studio_pace_bias") || "poetic").trim().toLowerCase();
    return ["slow_ghazal", "poetic", "brisk"].includes(b) ? b : "poetic";
  } catch {
    return "poetic";
  }
})();
let _studioFavToggleInFlight = false;

function getSelectedStudioPaceBias() {
  return ["slow_ghazal", "poetic", "brisk"].includes(_mehfilStudioPaceBias) ? _mehfilStudioPaceBias : "poetic";
}
window.getSelectedStudioPaceBias = getSelectedStudioPaceBias;

function renderStudioPaceBiasButtons() {
  const wrap = document.getElementById("studioPaceBiasToggle");
  if (!wrap) return;
  const activeBias = getSelectedStudioPaceBias();
  wrap.querySelectorAll('[role="radio"]').forEach((btn) => {
    const b = String(btn.getAttribute("data-pace") || "poetic");
    const isAct = b === activeBias;
    btn.setAttribute("aria-checked", isAct ? "true" : "false");
    btn.tabIndex = isAct ? 0 : -1;
    btn.classList.toggle("is-active", isAct);
  });
}

function setStudioPaceBias(bias) {
  const next = ["slow_ghazal", "poetic", "brisk"].includes(String(bias || "").trim().toLowerCase())
    ? String(bias).trim().toLowerCase()
    : "poetic";
  const changed = _mehfilStudioPaceBias !== next;
  _mehfilStudioPaceBias = next;
  try { safeStorageSet("mehfil_studio_pace_bias", next); } catch {}
  renderStudioPaceBiasButtons();
  updateStudioAutoTuneBadge();
  if (changed && typeof window.invalidateMehfilAudioPreviewCache === "function") {
    window.invalidateMehfilAudioPreviewCache();
  }
}
window.setStudioPaceBias = setStudioPaceBias;

function getEngineMode() {
  const isOwner = Boolean(window.MehfilAuthState?.isOwner);
  const canAuto = isOwner && (!_mehfilStudioCatalog.loaded || Boolean(_mehfilStudioCatalog.can_use_auto_mode));
  return (canAuto && _mehfilEngineMode === "auto") ? "auto" : "manual";
}
window.getEngineMode = getEngineMode;

function getSelectedStudioVoiceId() {
  if (getEngineMode() !== "auto") return "";
  const sel = document.getElementById("studioVoiceSelect");
  return String(_mehfilStudioVoiceId || (sel && sel.value) || "smart_auto").trim() || "smart_auto";
}
window.getSelectedStudioVoiceId = getSelectedStudioVoiceId;

function _detectActiveStudioLanguage() {
  const scr = (typeof detectActiveReciteScript === "function" ? detectActiveReciteScript() : "") || "";
  const sLow = String(scr).toLowerCase();
  if (sLow === "urdu") return "ur";
  if (sLow === "hinglish" || sLow === "english") return "en";
  if (sLow === "hindi") return "hi";
  const vSel = String(selectedVoiceId || document.getElementById("voiceQuickSelect")?.value || "").toLowerCase();
  if (vSel.startsWith("ur-") || vSel.includes("kabir")) return "ur";
  if (vSel.startsWith("en-")) return "en";
  return "hi";
}

function renderStudioGenderFilterCounts() {
  const wrap = document.getElementById("studioGenderFilter");
  if (!wrap) return;
  const favBtn = document.getElementById("studioGenderFavBtn");
  if (favBtn) {
    const favCnt = Array.isArray(_mehfilStudioFavorites) ? _mehfilStudioFavorites.length : 0;
    favBtn.textContent = favCnt > 0 ? `★ Saved (${favCnt})` : "★ Saved";
  }
  wrap.querySelectorAll('[role="radio"]').forEach((btn) => {
    const g = String(btn.getAttribute("data-gender") || "all");
    const active = g === _mehfilStudioGenderFilter;
    btn.setAttribute("aria-checked", active ? "true" : "false");
    btn.tabIndex = active ? 0 : -1;
    btn.classList.toggle("is-active", active);
  });
}

function canCallerUseStudioAuto() {
  if (_mehfilStudioCatalog.loaded) {
    return Boolean(_mehfilStudioCatalog.can_use_auto_mode);
  }
  const st = window.MehfilAuthState;
  if (!st || !st.authenticated) return false;
  return Boolean(st.byok_configured || st.isOwner);
}

function syncStudioFavoriteButtonState() {
  const btn = document.getElementById("studioVoiceFavBtn");
  if (!btn) return;
  const canFav = canCallerUseStudioAuto();
  const vid = String(_mehfilStudioVoiceId || document.getElementById("studioVoiceSelect")?.value || "").trim();
  const isConcrete = Boolean(vid) && !vid.toLowerCase().startsWith("smart_auto") && vid.toLowerCase() !== "auto";
  if (!canFav || !isConcrete) {
    btn.disabled = true;
    btn.setAttribute("aria-pressed", "false");
    btn.classList.remove("is-favorited");
    btn.textContent = "☆";
    btn.title = "Pick a specific voice to save as favorite";
    return;
  }
  const isFav = Array.isArray(_mehfilStudioFavorites) && _mehfilStudioFavorites.includes(vid);
  btn.disabled = _studioFavToggleInFlight;
  btn.setAttribute("aria-pressed", isFav ? "true" : "false");
  btn.classList.toggle("is-favorited", isFav);
  btn.textContent = isFav ? "★" : "☆";
  btn.title = isFav ? "Remove from Saved Favorites" : "Add to Saved Favorites";
}

function updateStudioAutoTuneBadge() {
  const engEl = document.getElementById("studioAutoTuneEngine");
  const sumEl = document.getElementById("studioAutoTuneSummary");
  const pillEl = document.getElementById("studioVoiceFormatPill");
  const fmtSel = getSelectedContentFormatMode();
  const fmtKey = fmtSel === "story" ? "story" : "poem";
  const fmtTitle = fmtKey === "story" ? "Story" : "Poem";
  const bias = getSelectedStudioPaceBias();
  const paceLabels = { slow_ghazal: "Slow Ghazal", poetic: "Poetic", brisk: "Brisk" };
  const paceLabel = paceLabels[bias] || "Poetic";
  if (pillEl) pillEl.textContent = `${fmtTitle} Auto-Tune`;
  const voiceId = getSelectedStudioVoiceId() || "smart_auto";
  const list = Array.isArray(_mehfilStudioCatalog.voices) ? _mehfilStudioCatalog.voices : [];
  const chosen = list.find((v) => v && v.id === voiceId);
  if (!engEl || !sumEl) return;

  const langNow = _detectActiveStudioLanguage();
  const adjustChirpRate = (baseVal) => {
    const delta = bias === "slow_ghazal" ? -0.05 : (bias === "brisk" ? 0.06 : 0.0);
    const lo = fmtKey === "story" ? 0.88 : 0.75;
    const hi = fmtKey === "story" ? 1.04 : 0.94;
    return Math.max(lo, Math.min(hi, Number(baseVal) + delta)).toFixed(2);
  };
  const adjustAzRate = (baseStr) => {
    const m = String(baseStr || "0%").match(/([+-]?\d+)/);
    const baseNum = m ? Number(m[1]) : 0;
    const delta = bias === "slow_ghazal" ? -3 : (bias === "brisk" ? 4 : 0);
    const val = Math.max(-20, Math.min(15, baseNum + delta));
    return val >= 0 ? `+${val}%` : `${val}%`;
  };

  if (voiceId === "smart_auto_male" || voiceId === "smart_auto_female" || !chosen || voiceId === "smart_auto") {
    const gLabel = voiceId === "smart_auto_female" ? "Female" : (voiceId === "smart_auto_male" ? "Male" : "");
    const smartTitle = gLabel ? `Smart Auto (${gLabel})` : "Smart Auto";
    const readyEngines = [];
    if (_mehfilStudioCatalog.chirp_available) readyEngines.push("Chirp 3: HD");
    if (_mehfilStudioCatalog.azure_available) readyEngines.push("Azure F0");
    engEl.textContent = readyEngines.length
      ? `${smartTitle} · ${readyEngines.join(" → ")}`
      : `${smartTitle} · Ready (Edge Fallback)`;
    const defChirpRate = adjustChirpRate(
      fmtKey === "story" ? (langNow === "en" ? 0.97 : 0.95) : (langNow === "en" ? 0.87 : 0.82)
    );
    sumEl.textContent = _mehfilStudioCatalog.chirp_available
      ? `Auto · Chirp 3: HD · ${fmtTitle} · ${defChirpRate}x (${paceLabel}) · Clean SSML`
      : `${fmtTitle} Auto-Tune (${paceLabel}): calibrated speed, pitch & pauses · Auto-building R2 skills.`;
    return;
  }
  const gTag = String(chosen.gender || "male").toLowerCase() === "female" ? "Female" : "Male";
  const tune = chosen[fmtKey] || chosen.poem || {};
  if (chosen.engine === "google-chirp3-hd") {
    engEl.textContent = `Google Chirp 3: HD · ${gTag} · ${chosen.role_tag || "Studio"}`;
    const rTxt = adjustChirpRate(tune.rate !== undefined ? Number(tune.rate) : (fmtKey === "story" ? 0.95 : 0.82));
    sumEl.textContent = `Auto · Chirp 3: HD · ${fmtTitle} · ${rTxt}x (${paceLabel}) · Clean SSML`;
  } else {
    engEl.textContent = `Azure Speech F0 · ${gTag} · ${chosen.role_tag || "Studio"}`;
    const empNote = chosen.supports_empathetic ? " · empathetic" : "";
    const azRate = adjustAzRate(tune.ssml_rate || "-4%");
    sumEl.textContent = `${fmtTitle} Auto-Tune: rate ${azRate} (${paceLabel}) · pitch ${tune.ssml_pitch || "-1%"}${empNote} · Clean SSML`;
  }
}

function _formatStudioVoiceOptionText(v, { favorite = false } = {}) {
  const gTag = String(v?.gender || "male").toLowerCase() === "female" ? "Female" : "Male";
  const rawLabel = String(v?.label || v?.id || "Studio Voice");
  const shortName = rawLabel.split("—")[0].trim() || rawLabel;
  if (favorite) {
    const engTag = v?.engine === "google-chirp3-hd" ? "Chirp 3 HD" : "Azure F0";
    return `★ ${shortName} (${gTag} · ${engTag})`;
  }
  const roleTag = String(v?.role_tag || (rawLabel.split("—")[1] || "")).trim();
  return `${shortName} (${gTag}${roleTag ? ` · ${roleTag}` : ""})`;
}

function populateStudioVoiceSelect() {
  const sel = document.getElementById("studioVoiceSelect");
  if (!sel) return;
  const lang = _detectActiveStudioLanguage();
  const langLabels = { hi: "Hindi", ur: "Urdu", en: "Hinglish / English" };
  const langLabel = langLabels[lang] || "Hindi";
  const filterMode = _mehfilStudioGenderFilter || "all";
  const favSet = new Set(Array.isArray(_mehfilStudioFavorites) ? _mehfilStudioFavorites : []);
  const prev = _mehfilStudioVoiceId || sel.value || "smart_auto";
  const allList = Array.isArray(_mehfilStudioCatalog.voices) ? _mehfilStudioCatalog.voices : [];
  const isByokScoped = Boolean(
    _mehfilStudioCatalog.loaded
    && _mehfilStudioCatalog.key_source === "user_byok"
    && !window.MehfilAuthState?.isOwner
  );
  const providerAllowed = (v) => {
    if (!isByokScoped) return true;
    return v?.engine === "google-chirp3-hd"
      ? Boolean(_mehfilStudioCatalog.chirp_available)
      : Boolean(_mehfilStudioCatalog.azure_available);
  };
  const langList = allList.filter((v) => String(v?.lang || "hi") === lang && providerAllowed(v));
  const matchesFilter = (v) => {
    const g = String(v?.gender || "male").toLowerCase();
    if (filterMode === "male") return g === "male";
    if (filterMode === "female") return g === "female";
    if (filterMode === "favorites") return favSet.has(String(v?.id || ""));
    return true;
  };
  const filtered = langList.filter(matchesFilter);
  const favMatching = [];
  if (Array.isArray(_mehfilStudioFavorites)) {
    const langMap = new Map(langList.map((v) => [String(v.id), v]));
    _mehfilStudioFavorites.forEach((fid) => {
      const vObj = langMap.get(String(fid));
      if (vObj && (filterMode === "all" || filterMode === "favorites" || String(vObj.gender || "").toLowerCase() === filterMode)) {
        favMatching.push(vObj);
      }
    });
  }

  sel.replaceChildren();
  const appendGroup = (groupTitle, items, { favorite = false } = {}) => {
    if (!items.length) return;
    const grp = document.createElement("optgroup");
    grp.label = groupTitle;
    items.forEach((v) => {
      const opt = document.createElement("option");
      opt.value = String(v.id || "");
      opt.textContent = _formatStudioVoiceOptionText(v, { favorite });
      grp.appendChild(opt);
    });
    sel.appendChild(grp);
  };

  // 1. Top Group: ★ Saved Favorites
  if (favMatching.length) {
    appendGroup(`★ Saved Favorites (${langLabel})`, favMatching, { favorite: true });
  }

  if (filterMode === "favorites") {
    if (!favMatching.length) {
      const emptyOpt = document.createElement("option");
      emptyOpt.value = "";
      emptyOpt.disabled = true;
      emptyOpt.textContent = "No saved favorites yet — pick a voice and tap ☆";
      sel.appendChild(emptyOpt);
    }
  } else {
    // 2. Smart Auto Group
    const smartGrp = document.createElement("optgroup");
    smartGrp.label = `Smart Auto (${langLabel})`;
    const smartChoices = filterMode === "male"
      ? [["smart_auto_male", "Smart Auto · Best Male"]]
      : (filterMode === "female"
        ? [["smart_auto_female", "Smart Auto · Best Female"]]
        : [
            ["smart_auto", `Smart Auto (Best Voice · ${langLabel})`],
            ["smart_auto_male", "Smart Auto · Best Male"],
            ["smart_auto_female", "Smart Auto · Best Female"],
          ]);
    smartChoices.forEach(([val, lbl]) => {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = lbl;
      smartGrp.appendChild(opt);
    });
    sel.appendChild(smartGrp);

    // 3. Google Chirp 3: HD Group
    if (!isByokScoped || _mehfilStudioCatalog.chirp_available) {
      appendGroup(`Google Chirp 3: HD · ${langLabel}`, filtered.filter((v) => v.engine === "google-chirp3-hd"));
    }
    // 4. Microsoft Azure Neural (F0) Group
    if (!isByokScoped || _mehfilStudioCatalog.azure_available) {
      appendGroup(`Microsoft Azure Neural (F0) · ${langLabel}`, filtered.filter((v) => v.engine === "azure-f0"));
    }
  }

  const selectableOpts = [...sel.options].filter((o) => !o.disabled && o.value);
  const validValues = new Set(selectableOpts.map((o) => o.value));
  if (validValues.has(prev)) {
    _mehfilStudioVoiceId = prev;
  } else if (filterMode === "male") {
    _mehfilStudioVoiceId = favMatching[0]?.id || "smart_auto_male";
  } else if (filterMode === "female") {
    _mehfilStudioVoiceId = favMatching[0]?.id || "smart_auto_female";
  } else if (filterMode === "favorites") {
    _mehfilStudioVoiceId = favMatching[0]?.id || "";
  } else {
    _mehfilStudioVoiceId = "smart_auto";
  }

  if (_mehfilStudioVoiceId && validValues.has(_mehfilStudioVoiceId)) {
    sel.value = _mehfilStudioVoiceId;
  } else if (sel.options.length) {
    sel.selectedIndex = 0;
  }
  try {
    if (_mehfilStudioVoiceId) {
      safeStorageSet("mehfil_studio_voice_id", _mehfilStudioVoiceId);
    }
  } catch {}
  renderStudioGenderFilterCounts();
  updateStudioAutoTuneBadge();
  syncStudioFavoriteButtonState();
}

function setStudioGenderFilter(filter) {
  const next = ["all", "male", "female", "favorites"].includes(String(filter || "").toLowerCase())
    ? String(filter).toLowerCase()
    : "all";
  const prevVoice = _mehfilStudioVoiceId;
  _mehfilStudioGenderFilter = next;
  try { safeStorageSet("mehfil_studio_gender_filter", next); } catch {}

  // Ensure selected voice matches newly picked gender/favorites filter
  const lang = _detectActiveStudioLanguage();
  const list = Array.isArray(_mehfilStudioCatalog.voices) ? _mehfilStudioCatalog.voices : [];
  const chosen = list.find((v) => v && v.id === prevVoice && String(v.lang) === lang);
  const favSet = new Set(Array.isArray(_mehfilStudioFavorites) ? _mehfilStudioFavorites : []);
  if (next === "male" && prevVoice !== "smart_auto_male" && (!chosen || chosen.gender !== "male")) {
    const maleFav = _mehfilStudioFavorites.find((fid) => {
      const m = list.find((v) => v && v.id === fid && String(v.lang) === lang && v.gender === "male");
      return Boolean(m);
    });
    _mehfilStudioVoiceId = maleFav || "smart_auto_male";
  } else if (next === "female" && prevVoice !== "smart_auto_female" && (!chosen || chosen.gender !== "female")) {
    const femFav = _mehfilStudioFavorites.find((fid) => {
      const m = list.find((v) => v && v.id === fid && String(v.lang) === lang && v.gender === "female");
      return Boolean(m);
    });
    _mehfilStudioVoiceId = femFav || "smart_auto_female";
  } else if (next === "favorites" && (!chosen || !favSet.has(chosen.id))) {
    const firstFav = _mehfilStudioFavorites.find((fid) => list.some((v) => v && v.id === fid && String(v.lang) === lang));
    _mehfilStudioVoiceId = firstFav || "";
  }

  populateStudioVoiceSelect();
  if (_mehfilStudioVoiceId && prevVoice !== _mehfilStudioVoiceId && typeof window.invalidateMehfilAudioPreviewCache === "function") {
    window.invalidateMehfilAudioPreviewCache();
  }
}
window.setStudioGenderFilter = setStudioGenderFilter;

async function toggleStudioFavoriteVoice() {
  if (_studioFavToggleInFlight || !canCallerUseStudioAuto()) return;
  const sel = document.getElementById("studioVoiceSelect");
  const vid = String(_mehfilStudioVoiceId || sel?.value || "").trim();
  if (!vid || vid.toLowerCase().startsWith("smart_auto") || vid.toLowerCase() === "auto") {
    showErrorToast("Pick a specific Studio AI voice first to save it as a favorite.");
    return;
  }
  const btn = document.getElementById("studioVoiceFavBtn");
  _studioFavToggleInFlight = true;
  if (btn) btn.disabled = true;
  try {
    const res = await fetch("/api/studio/favorites/toggle", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-Requested-With": "XMLHttpRequest",
      },
      body: JSON.stringify({ voice_id: vid }),
    });
    const data = await _readResponseJsonSafe(res);
    if (!res.ok) {
      throw new Error(data.detail || `Could not update Saved Favorites (HTTP ${res.status})`);
    }
    _mehfilStudioFavorites = Array.isArray(data.favorite_voices) ? data.favorite_voices : [];
    _mehfilStudioCatalog.favorite_voices = [..._mehfilStudioFavorites];
    try { safeStorageSet("mehfil_studio_fav_voices", JSON.stringify(_mehfilStudioFavorites)); } catch {}
    populateStudioVoiceSelect();
    showFavToast(data.is_favorite ? "Added to Saved Favorites" : "Removed from Saved Favorites", true);
  } catch (err) {
    showErrorToast(err?.message || "Failed saving favorite voice.");
  } finally {
    _studioFavToggleInFlight = false;
    syncStudioFavoriteButtonState();
  }
}
window.toggleStudioFavoriteVoice = toggleStudioFavoriteVoice;

function onStudioVoiceChange() {
  const sel = document.getElementById("studioVoiceSelect");
  _mehfilStudioVoiceId = String(sel?.value || "smart_auto").trim() || "smart_auto";
  try { safeStorageSet("mehfil_studio_voice_id", _mehfilStudioVoiceId); } catch {}
  updateStudioAutoTuneBadge();
  syncStudioFavoriteButtonState();
  if (typeof window.invalidateMehfilAudioPreviewCache === "function") {
    window.invalidateMehfilAudioPreviewCache();
  }
}
window.onStudioVoiceChange = onStudioVoiceChange;

function _enforceAutoModeIsolationCleanup() {
  const dlg = document.getElementById("ownerPronTrainerDialog");
  if (dlg && dlg.open) {
    closeOwnerPronTrainer();
  } else if (typeof _cleanupOwnerTrainerAsync === "function") {
    _cleanupOwnerTrainerAsync();
  }
  if (window.MehfilPronunciationEngine?.cancelActiveAudition) {
    window.MehfilPronunciationEngine.cancelActiveAudition();
  }
  const rewriteBar = document.getElementById("rewriteSuggestionBar");
  if (rewriteBar) rewriteBar.classList.add("hidden");
}

function syncEngineModeUI() {
  const canAuto = canCallerUseStudioAuto();
  if (!canAuto && _mehfilEngineMode === "auto") {
    _mehfilEngineMode = "manual";
  }
  const effMode = canAuto && _mehfilEngineMode === "auto" ? "auto" : "manual";
  if (document.body) {
    document.body.setAttribute("data-engine-mode", effMode);
  }
  const rootEl = document.getElementById("studioViewRoot");
  if (rootEl) {
    rootEl.setAttribute("data-engine-mode", effMode);
  }
  const autoBtn = document.getElementById("engineModeAutoBtn");
  const manualBtn = document.getElementById("engineModeManualBtn");
  const ownerHint = document.getElementById("engineModeOwnerHint");
  const studioSec = document.getElementById("studioVoiceSection");
  const manualWrap = document.getElementById("manualEdgeControlsWrap");
  const unlockBanner = document.getElementById("autoModeUnlockBanner");
  const unlockText = document.getElementById("autoModeUnlockText");
  const unlockSignInBtn = document.getElementById("autoUnlockSignInBtn");
  const unlockByokBtn = document.getElementById("autoUnlockByokBtn");

  if (autoBtn) {
    const isA = effMode === "auto";
    autoBtn.setAttribute("aria-checked", isA ? "true" : "false");
    autoBtn.tabIndex = isA ? 0 : -1;
    autoBtn.classList.toggle("is-active", isA);
    autoBtn.disabled = !canAuto;
    autoBtn.classList.toggle("is-locked", !canAuto);
    autoBtn.title = canAuto
      ? "Auto · Studio AI (Google Chirp 3: HD + Microsoft Azure F0 with optimal tuning)"
      : "Owner / BYOK required for Studio AI Auto Mode";
  }
  if (manualBtn) {
    const isM = effMode === "manual";
    manualBtn.setAttribute("aria-checked", isM ? "true" : "false");
    manualBtn.tabIndex = isM ? 0 : -1;
    manualBtn.classList.toggle("is-active", isM);
  }
  const _setUnlockVisible = (el, visible) => {
    if (!el) return;
    el.hidden = !visible;
    el.classList.toggle("hidden", !visible);
  };
  const authResolved = Boolean(window.MehfilAuthState || _mehfilStudioCatalog.loaded);
  const isAuthenticated = Boolean(window.MehfilAuthState?.authenticated || _mehfilStudioCatalog.authenticated);
  const isOwner = Boolean(window.MehfilAuthState?.isOwner || _mehfilStudioCatalog.is_owner);
  const googleOn = Boolean(window.MehfilAuthState?.google_signin_enabled);

  if (ownerHint) {
    ownerHint.textContent = isOwner
      ? "Owner"
      : (_mehfilStudioCatalog.key_source === "user_byok" ? "BYOK" : "Owner / BYOK");
    ownerHint.classList.toggle("hidden", canAuto);
  }
  if (unlockBanner) {
    if (canAuto || !authResolved) {
      // State 1 (unlocked) or pre-auth boot: keep unlock banner completely hidden
      _setUnlockVisible(unlockBanner, false);
      _setUnlockVisible(unlockSignInBtn, false);
      _setUnlockVisible(unlockByokBtn, false);
    } else if (isOwner) {
      // State 2: Signed-in Owner with zero cloud keys configured yet
      _setUnlockVisible(unlockBanner, true);
      if (unlockText) {
        unlockText.textContent = "Owner signed in — add GOOGLE_TTS_API_KEY or AZURE_SPEECH_KEY in Vercel env (or Owner Settings) to enable Studio AI Auto.";
      }
      _setUnlockVisible(unlockSignInBtn, false);
      _setUnlockVisible(unlockByokBtn, false);
    } else if (isAuthenticated) {
      // State 3: Regular signed-in user without BYOK keys
      _setUnlockVisible(unlockBanner, true);
      if (unlockText) {
        unlockText.textContent = "Signed in — add your free Google Chirp 3: HD or Azure F0 key to unlock Studio AI Auto.";
      }
      _setUnlockVisible(unlockSignInBtn, false);
      _setUnlockVisible(unlockByokBtn, true);
    } else {
      // State 4: Anonymous visitor
      _setUnlockVisible(unlockBanner, true);
      if (unlockText) {
        unlockText.textContent = "Free Edge-TTS active. Sign In & add your own Chirp 3: HD / Azure key to unlock Studio AI Auto.";
      }
      _setUnlockVisible(unlockSignInBtn, googleOn);
      _setUnlockVisible(unlockByokBtn, false);
    }
  }
  if (studioSec) studioSec.classList.toggle("hidden", effMode !== "auto");
  if (manualWrap) manualWrap.classList.toggle("hidden", effMode !== "manual");
  if (effMode === "auto") {
    _enforceAutoModeIsolationCleanup();
  }
  updateStudioAutoTuneBadge();
}

function setEngineMode(mode, { persist = true, silent = false } = {}) {
  const next = String(mode || "").trim().toLowerCase() === "auto" ? "auto" : "manual";
  const canAuto = canCallerUseStudioAuto();
  if (next === "auto" && !canAuto) {
    _mehfilEngineMode = "manual";
    syncEngineModeUI();
    if (!silent) {
      showFavToast("Studio AI Auto Mode requires Owner access or your own saved BYOK Studio key — staying on $0 Edge-TTS", false);
    }
    return;
  }
  const changed = _mehfilEngineMode !== next;
  _mehfilEngineMode = next;
  if (persist) {
    try { safeStorageSet("mehfil_engine_mode", next); } catch {}
  }
  syncEngineModeUI();
  if (changed && typeof window.invalidateMehfilAudioPreviewCache === "function") {
    window.invalidateMehfilAudioPreviewCache();
  }
}
window.setEngineMode = setEngineMode;

async function loadStudioVoicesCatalog({ preserveChoice = true } = {}) {
  const reqSeq = ++_studioCatalogFetchSeq;
  try {
    if (window.__mehfilPendingLogoutPromise) {
      try { await window.__mehfilPendingLogoutPromise; } catch {}
    }
    const res = await fetch("/api/studio/voices", { credentials: "same-origin", cache: "no-store" });
    if (reqSeq !== _studioCatalogFetchSeq) return;
    if (!res.ok) {
      _mehfilStudioCatalog = { ..._mehfilStudioCatalog, can_use_auto_mode: false, key_source: "none", loaded: true };
      _mehfilEngineMode = "manual";
      syncEngineModeUI();
      return;
    }
    const data = await res.json().catch(() => ({}));
    if (reqSeq !== _studioCatalogFetchSeq) return;
    if (!data || !Array.isArray(data.voices)) {
      _mehfilStudioCatalog = { ..._mehfilStudioCatalog, can_use_auto_mode: false, key_source: "none", loaded: true };
      _mehfilEngineMode = "manual";
      syncEngineModeUI();
      return;
    }
    _mehfilStudioCatalog = {
      voices: data.voices,
      chirp_available: Boolean(data.chirp_available),
      azure_available: Boolean(data.azure_available),
      can_use_auto_mode: Boolean(data.can_use_auto_mode),
      key_source: String(data.key_source || "none"),
      auto_ready: Boolean(data.auto_ready),
      is_owner: Boolean(data.is_owner),
      authenticated: Boolean(data.authenticated),
      loaded: true,
    };
    const canAutoNow = Boolean(data.can_use_auto_mode);
    const serverFavs = Array.isArray(data.favorite_voices) ? data.favorite_voices.map((x) => String(x || "").trim()).filter(Boolean) : [];
    _mehfilStudioFavorites = canAutoNow ? serverFavs : [];
    _mehfilStudioCatalog.favorite_voices = [..._mehfilStudioFavorites];
    try {
      if (canAutoNow) safeStorageSet("mehfil_studio_fav_voices", JSON.stringify(_mehfilStudioFavorites));
      else safeStorageRemove("mehfil_studio_fav_voices");
    } catch {}
    let targetMode = "manual";
    if (canAutoNow) {
      let saved = "";
      try { saved = String(safeStorageGet("mehfil_engine_mode") || "").trim().toLowerCase(); } catch {}
      if (preserveChoice && (saved === "auto" || saved === "manual")) {
        targetMode = saved;
      } else {
        targetMode = _mehfilStudioCatalog.auto_ready ? "auto" : "manual";
      }
    }
    _mehfilEngineMode = targetMode;
    populateStudioVoiceSelect();
    syncEngineModeUI();
  } catch {
    if (reqSeq === _studioCatalogFetchSeq) {
      _mehfilStudioCatalog = { ..._mehfilStudioCatalog, can_use_auto_mode: false, key_source: "none", loaded: true };
      _mehfilEngineMode = "manual";
      syncEngineModeUI();
    }
  }
}
window.loadStudioVoicesCatalog = loadStudioVoicesCatalog;

function renderOwnerSpokenInspector(data, isOwner) {
  const insp = document.getElementById("ownerSpokenInspector");
  if (!insp) return;
  if (!isOwner || !data || typeof data !== "object") {
    insp.classList.add("hidden");
    insp.removeAttribute("open");
    return;
  }
  const meta = data.metadata || data.playback_meta || {};
  const rawEng = String(data.engine_used || data.tts_engine || meta.tts_engine || "edge-tts").toLowerCase();
  const isChirp = rawEng.includes("google") || rawEng.includes("chirp");
  const engLabel = isChirp
    ? "Chirp 3: HD • Polished"
    : (rawEng.includes("azure") ? "Azure F0" : "Edge-TTS • Free");
  const lexShort = String(data.lexicon_hash || "").slice(0, 8) || "—";
  const ovList = Array.isArray(data.overrides_applied)
    ? data.overrides_applied
    : (Array.isArray(meta.overrides_applied) ? meta.overrides_applied : []);
  const spokenSent = String(
    data.spoken_text_sent ?? meta.spoken_text_sent ?? ""
  ).trim();
  const vaultCount = Number(data.owner_overlay_count ?? 0);
  const vaultPreview = Array.isArray(data.owner_overlay_preview) ? data.owner_overlay_preview : [];
  const r2Status = String(data.r2_status || "unconfigured");
  const r2Error = data.r2_error ? String(data.r2_error) : "";
  const activeField = String(data.active_locale_field || "spoken_hi");

  insp.classList.remove("hidden");
  const friendlyVoice = _resolveDisplayedVoiceName({ data, meta });
  const metaLine = document.getElementById("inspectorMetaLine");
  if (metaLine) {
    const cacheTag = data.cache_hit ? "Reused cache" : "Fresh audio";
    metaLine.textContent = `${engLabel}${friendlyVoice ? ` (${friendlyVoice})` : ""} · ${cacheTag} · ${ovList.length} tweak${ovList.length === 1 ? "" : "s"}`;
  }
  const engBadge = document.getElementById("inspectorEngineBadge");
  if (engBadge) engBadge.textContent = `Engine: ${engLabel}`;
  const engModeUsed = String(data.engine_mode_used || (isChirp || rawEng.includes("azure") ? "auto" : "manual")).toLowerCase();
  const modeBadge = document.getElementById("inspectorEngineModeBadge");
  if (modeBadge) {
    modeBadge.textContent = engModeUsed === "auto" ? "Mode: Auto (Studio AI)" : "Mode: Manual ($0 Edge-TTS)";
  }
  const cacheBadge = document.getElementById("inspectorCacheBadge");
  if (cacheBadge) cacheBadge.textContent = data.cache_hit ? "Audio: Reused R2 Cache" : "Audio: Fresh Render";
  const lexBadge = document.getElementById("inspectorLexHashBadge");
  if (lexBadge) lexBadge.textContent = `Sync ID: ${lexShort}`;
  const locBadge = document.getElementById("inspectorLocaleFieldBadge");
  if (locBadge) locBadge.textContent = `Field: ${activeField}`;
  const r2Badge = document.getElementById("inspectorR2Badge");
  if (r2Badge) {
    r2Badge.classList.remove("is-ok", "is-error");
    if (r2Status === "connected") {
      r2Badge.classList.add("is-ok");
      r2Badge.textContent = "Cloud Sync: Connected";
    } else if (r2Status === "error") {
      r2Badge.classList.add("is-error");
      r2Badge.textContent = r2Error ? `Cloud Sync: Error (${r2Error})` : "Cloud Sync: Error";
    } else {
      r2Badge.textContent = "Cloud Sync: Local";
    }
  }

  const packCount = Number(data.mehfil_pack_count ?? 0);
  const detectedFmt = String(data.detected_format || meta.detected_format || "poem").toLowerCase();
  const fmtBadge = document.getElementById("inspectorFormatBadge");
  if (fmtBadge) fmtBadge.textContent = `Format: ${detectedFmt === "story" ? "Story" : "Poem"}`;
  const packBadge = document.getElementById("inspectorPackBadge");
  if (packBadge) packBadge.textContent = `Dictionary: ${packCount} rules`;
  const isStudioEng = isChirp || rawEng.includes("azure");
  const dspMode = String(data.dsp_mode || meta.dsp_mode || (isStudioEng ? "clean_hd_normalize_only" : "edge_dsp"));
  const dspBadge = document.getElementById("inspectorDspModeBadge");
  if (dspBadge) dspBadge.textContent = `Mastering: ${dspMode}`;
  const studioVoice = String(
    data.studio_voice_selected || data.chirp_voice || data.azure_voice || meta.chirp_voice || meta.azure_voice || meta.cloud_voice_id || ""
  ).trim();
  const chirpVoiceBadge = document.getElementById("inspectorChirpVoiceBadge");
  if (chirpVoiceBadge) {
    chirpVoiceBadge.textContent = isStudioEng && friendlyVoice ? `Voice: ${friendlyVoice}` : (studioVoice ? `Voice: ${studioVoice}` : "Voice: —");
    chirpVoiceBadge.classList.toggle("hidden", !isStudioEng || !studioVoice);
  }
  const spRateRaw = data.speaking_rate ?? meta.speaking_rate;
  const spRateBadge = document.getElementById("inspectorSpeakingRateBadge");
  if (spRateBadge) {
    const showRate = isStudioEng && spRateRaw !== undefined && spRateRaw !== null;
    spRateBadge.textContent = showRate ? `Speed: ${Number(spRateRaw).toFixed(2)}x` : "Speed: —";
    spRateBadge.classList.toggle("hidden", !showRate);
  }
  const chunkRaw = data.chunk_count ?? meta.chunk_count;
  const chunkBadge = document.getElementById("inspectorChunkCountBadge");
  if (chunkBadge) {
    const showChunk = isStudioEng && chunkRaw !== undefined && chunkRaw !== null;
    chunkBadge.textContent = showChunk ? `Chunks: ${Number(chunkRaw)}` : "Chunks: 1";
    chunkBadge.classList.toggle("hidden", !showChunk);
  }
  const inModeRaw = String(data.chirp_input_mode || meta.chirp_input_mode || "").trim().toLowerCase();
  const inModeBadge = document.getElementById("inspectorChirpInputModeBadge");
  if (inModeBadge) {
    const inMap = { ssml: "SSML", markup: "Markup", text: "Text" };
    inModeBadge.textContent = isChirp && inModeRaw ? `Input: ${inMap[inModeRaw] || inModeRaw}` : "Input: SSML";
    inModeBadge.classList.toggle("hidden", !isChirp || !inModeRaw);
  }
  const paceRaw = String(data.studio_pace_bias || meta.studio_pace_bias || "").trim().toLowerCase();
  const paceBadge = document.getElementById("inspectorPaceBiasBadge");
  if (paceBadge) {
    const pMap = { slow_ghazal: "Slow Ghazal", poetic: "Poetic", brisk: "Brisk" };
    paceBadge.textContent = isStudioEng && paceRaw ? `Pace: ${pMap[paceRaw] || paceRaw}` : "Pace: Poetic";
    paceBadge.classList.toggle("hidden", !isStudioEng || !paceRaw);
  }
  const tuningSummary = String(data.tuning_summary || meta.tuning_summary || "").trim();
  const tuningBadge = document.getElementById("inspectorTuningSummaryBadge");
  if (tuningBadge) {
    tuningBadge.textContent = tuningSummary || "";
    tuningBadge.classList.toggle("hidden", !tuningSummary);
  }
  const r2SkillsSummary = String(data.r2_skills_summary || "").trim();
  const r2SkillsBadge = document.getElementById("inspectorR2SkillsBadge");
  if (r2SkillsBadge) {
    const showR2Skills = engModeUsed === "manual" && Boolean(r2SkillsSummary);
    r2SkillsBadge.textContent = showR2Skills ? `Skills: ${r2SkillsSummary}` : "";
    r2SkillsBadge.classList.toggle("hidden", !showR2Skills);
  }
  const sbWrap = document.getElementById("inspectorSkillBankWrap");
  const sbSum = document.getElementById("inspectorSkillBankSummary");
  const nlWrap = document.getElementById("inspectorNewlyLearnedWrap");
  if (sbWrap && sbSum) {
    const sb = data.skill_bank_stats;
    if (sb && typeof sb === "object") {
      const baseCnt = Number(sb.base_pack_count || 0);
      const autoCnt = Number(sb.auto_learned_count || 0);
      const vaultCnt = Number(sb.owner_vault_count || 0);
      const totalCnt = Number(sb.total_verified_words || (baseCnt + autoCnt + vaultCnt));
      const capCnt = Number(sb.target_cap || 2000);
      const pacingCnt = Number(sb.learned_pacing_count || 0);
      const r2AudioTag = sb.r2_audio_cached ? " · Audio saved to cloud" : "";
      sbSum.textContent = `${baseCnt} built-in · +${autoCnt} auto-learned · ${vaultCnt} saved (${totalCnt}/${capCnt}) · ${pacingCnt} pacing presets${r2AudioTag}`;
      sbWrap.classList.remove("hidden");
      if (nlWrap) {
        nlWrap.replaceChildren();
        const learnedArr = Array.isArray(sb.newly_learned_words) ? sb.newly_learned_words : [];
        if (Number(sb.newly_learned_this_run || 0) > 0 && learnedArr.length) {
          const preSpan = document.createElement("span");
          preSpan.className = "text-[10px] text-[var(--studio-muted)]";
          preSpan.textContent = `+${learnedArr.length} learned:`;
          nlWrap.appendChild(preSpan);
          learnedArr.forEach((w) => {
            const chip = document.createElement("span");
            chip.className = "inspector-learned-chip";
            chip.textContent = String(w || "");
            nlWrap.appendChild(chip);
          });
          nlWrap.classList.remove("hidden");
        } else {
          nlWrap.classList.add("hidden");
        }
      }
    } else {
      sbWrap.classList.add("hidden");
      if (nlWrap) nlWrap.classList.add("hidden");
    }
  }

  const quotaWrap = document.getElementById("inspectorQuotaWrap");
  const quotaGrid = document.getElementById("inspectorQuotaMeter");
  if (quotaWrap && quotaGrid) {
    const qs = data.quota_snapshot;
    if (qs && typeof qs === "object") {
      quotaGrid.replaceChildren();
      const qRows = [
        ["Chirp 3: HD", Number(qs.chirp_used || 0), Number(qs.chirp_cap || 950000)],
        ["Azure F0", Number(qs.azure_used || 0), Number(qs.azure_cap || 475000)],
        ["Cartesia", Number(qs.cartesia_used || 0), Number(qs.cartesia_cap || 18500)],
      ];
      qRows.forEach(([lbl, used, cap]) => {
        const card = document.createElement("div");
        card.className = "inspector-quota-card";
        const top = document.createElement("div");
        top.className = "flex items-center justify-between gap-1";
        const nSpan = document.createElement("span");
        nSpan.className = "font-bold";
        nSpan.textContent = lbl;
        const cSpan = document.createElement("span");
        cSpan.textContent = `${used.toLocaleString()} / ${cap.toLocaleString()}`;
        top.append(nSpan, cSpan);
        const bar = document.createElement("div");
        bar.className = "inspector-quota-bar";
        const fill = document.createElement("div");
        fill.className = "inspector-quota-fill";
        const pct = cap > 0 ? Math.min(100, Math.max(0, Math.round((used / cap) * 100))) : 0;
        fill.style.width = `${pct}%`;
        bar.appendChild(fill);
        card.append(top, bar);
        quotaGrid.appendChild(card);
      });
      quotaWrap.classList.remove("hidden");
    } else {
      quotaWrap.classList.add("hidden");
    }
  }

  const ovEl = document.getElementById("inspectorOverridesList");
  if (ovEl) {
    ovEl.replaceChildren();
    if (!ovList.length) {
      const noneChip = document.createElement("span");
      noneChip.className = "owner-set-chip";
      if (r2Status === "error") {
        noneChip.textContent = `None — R2 error: ${r2Error || "check R2 config"}`;
      } else {
        noneChip.textContent = `None — 0 words matched (${vaultCount} owner · ${packCount} pack for ${activeField})`;
      }
      ovEl.appendChild(noneChip);
    } else {
      ovList.forEach((ov) => {
        if (!ov || typeof ov !== "object") return;
        const fromW = String(ov.from || ov.word || "").trim();
        const toW = String(ov.to || ov.spoken || "").trim();
        const src = String(ov.source || "").trim();
        const chip = document.createElement("span");
        let srcLabel = "Built-in";
        let srcClass = "";
        if (src === "owner") {
          srcLabel = "Your Save";
          srcClass = "is-src-owner";
        } else if (src === "poem") {
          srcLabel = "This Piece";
          srcClass = "is-src-poem";
        } else if (src === "auto_learned") {
          srcLabel = "Auto-Learned";
          srcClass = "is-src-auto-learned";
        } else if (src === "mehfil_pack") {
          srcLabel = "Dictionary";
          srcClass = "is-src-pack";
        }
        chip.className = `owner-set-chip ${srcClass}`.trim();
        chip.textContent = `${fromW} → ${toW} [${srcLabel}]`;
        ovEl.appendChild(chip);
      });
    }
  }

  const unseenWrap = document.getElementById("inspectorUnseenWrap");
  const unseenList = document.getElementById("inspectorUnseenList");
  const unseenArr = Array.isArray(data.unseen_words) ? data.unseen_words : [];
  if (unseenWrap && unseenList) {
    unseenList.replaceChildren();
    if (unseenArr.length) {
      unseenArr.slice(0, 5).forEach((item) => {
        const w = String((typeof item === "object" && item) ? (item.word || "") : (item || "")).trim();
        const rsn = String((typeof item === "object" && item) ? (item.reason || "") : "").trim();
        if (!w) return;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "inspector-unseen-chip";
        const wSpan = document.createElement("span");
        wSpan.className = "font-semibold";
        wSpan.textContent = w;
        btn.appendChild(wSpan);
        if (rsn) {
          const rSpan = document.createElement("span");
          rSpan.className = "text-[10px] text-[var(--studio-muted)]";
          rSpan.textContent = rsn;
          btn.appendChild(rSpan);
        }
        btn.addEventListener("click", () => {
          if (typeof closeOwnerSettingsModal === "function") closeOwnerSettingsModal();
          if (typeof openOwnerPronTrainer === "function") openOwnerPronTrainer(w);
        });
        unseenList.appendChild(btn);
      });
      unseenWrap.classList.toggle("hidden", unseenList.children.length === 0);
    } else {
      unseenWrap.classList.add("hidden");
    }
  }

  const vaultCountEl = document.getElementById("inspectorVaultCount");
  if (vaultCountEl) vaultCountEl.textContent = String(vaultCount);
  const vaultListEl = document.getElementById("inspectorVaultPreviewList");
  if (vaultListEl) {
    vaultListEl.replaceChildren();
    if (!vaultPreview.length) {
      const emptyEl = document.createElement("span");
      emptyEl.className = "owner-set-chip";
      emptyEl.textContent = "No entries loaded";
      vaultListEl.appendChild(emptyEl);
    } else {
      vaultPreview.slice(0, 15).forEach((item) => {
        const chip = document.createElement("span");
        chip.className = "owner-set-chip";
        chip.textContent = String(item || "");
        vaultListEl.appendChild(chip);
      });
    }
  }

  const pre = document.getElementById("inspectorSpokenTextPre");
  if (pre) {
    pre.textContent = spokenSent || "(unavailable)";
  }
  renderPoemOverridesStatus();
}

function clearMehfilPoemOverrides() {
  window.__mehfilPoemOverrides = {};
  window.__mehfilPoemOverrideMeta = {};
  if (typeof window.invalidateMehfilAudioPreviewCache === "function") {
    window.invalidateMehfilAudioPreviewCache();
  }
  window.MehfilPronunciationEngine?.invalidateListenAudioCache?.();
  renderPoemOverridesStatus();
  showFavToast("Cleared this poem's temporary overrides", true);
}
window.clearMehfilPoemOverrides = clearMehfilPoemOverrides;

function refreshOwnerInspectorAfterSave(data, { word = "", respelling = "" } = {}) {
  const insp = document.getElementById("ownerSpokenInspector");
  if (!insp || !window.MehfilAuthState?.isOwner) return;
  const ovCount = Number(data?.owner_overlay_count ?? data?.total_in_locale ?? 0);
  const hash8 = String(data?.lexicon_hash || window.__mehfilLexiconHash || "").slice(0, 8) || "—";
  const r2Ok = Boolean(data?.r2_persisted);
  const lexBadge = document.getElementById("inspectorLexHashBadge");
  if (lexBadge) lexBadge.textContent = `Sync ID: ${hash8}`;
  const vaultCountEl = document.getElementById("inspectorVaultCount");
  if (vaultCountEl && Number.isFinite(ovCount) && ovCount > 0) vaultCountEl.textContent = String(ovCount);
  const r2Badge = document.getElementById("inspectorR2Badge");
  if (r2Badge && r2Ok) {
    r2Badge.className = "owner-set-chip owner-r2-badge is-ok";
    r2Badge.textContent = "Cloud Sync: Connected";
  }
  const previewList = document.getElementById("inspectorVaultPreviewList");
  if (previewList && word && respelling) {
    const newItem = `${word} → ${respelling}`;
    const existing = Array.from(previewList.children)
      .map((el) => String(el.textContent || "").trim())
      .filter((t) => t && t !== "No entries loaded" && !t.startsWith(`${word} →`));
    const merged = [newItem, ...existing].slice(0, 15);
    previewList.replaceChildren();
    merged.forEach((txt) => {
      const chip = document.createElement("span");
      chip.className = "owner-set-chip";
      chip.textContent = txt;
      previewList.appendChild(chip);
    });
  }
  const metaLine = document.getElementById("inspectorMetaLine");
  if (metaLine) {
    const r2Tag = r2Ok ? "Cloud synced" : String(data?.r2_status || "saved");
    metaLine.textContent = `Saved: ${ovCount} word${ovCount === 1 ? "" : "s"} (${r2Tag}) · Re-run to hear change`;
  }
}

function renderPoemOverridesStatus() {
  const entries = (typeof window.getMehfilPoemOverridesList === "function")
    ? window.getMehfilPoemOverridesList()
    : [];
  const count = entries.length;
  const badge = document.getElementById("inspectorPoemOverridesBadge");
  if (badge) {
    badge.textContent = `This Piece: ${count}`;
    badge.classList.toggle("hidden", count === 0);
  }
  const strip = document.getElementById("mainPoemOverridesStrip");
  if (strip) {
    strip.replaceChildren();
    if (count === 0) {
      strip.classList.add("hidden");
    } else {
      const msgSpan = document.createElement("span");
      const previewPairs = entries.slice(0, 3).map((e) => {
        const w = String(e.word || "").trim();
        const sp = String(e.spoken_hi || e.spoken_ur || e.spoken_en || e.spoken || "").trim();
        return sp ? `${w} → ${sp}` : w;
      }).filter(Boolean);
      const extra = count > 3 ? ` (+${count - 3} more)` : "";
      msgSpan.textContent = `📝 ${count} poem-only override${count === 1 ? "" : "s"} active: ${previewPairs.join(" · ")}${extra}`;
      const clrBtn = document.createElement("button");
      clrBtn.type = "button";
      clrBtn.className = "main-poem-overrides-clear-btn";
      clrBtn.textContent = "Clear";
      clrBtn.addEventListener("click", clearMehfilPoemOverrides);
      strip.appendChild(msgSpan);
      strip.appendChild(clrBtn);
      strip.classList.remove("hidden");
    }
  }
  const isOwner = Boolean(window.MehfilAuthState?.isOwner);
  const insp = document.getElementById("ownerSpokenInspector");
  const metaLine = document.getElementById("inspectorMetaLine");
  if (isOwner && insp && count > 0 && !insp.classList.contains("hidden")) {
    if (metaLine && !metaLine.textContent.trim()) {
      metaLine.textContent = `${count} piece-only override${count === 1 ? "" : "s"} active`;
    }
  }
}

function syncOwnerControlsVisibility(authDetail = null) {
  const st = authDetail || window.MehfilAuthState || { isOwner: false };
  const isOwner = Boolean(st && st.isOwner);
  const wrap = document.getElementById("ownerHeaderControls");
  if (wrap) wrap.classList.toggle("hidden", !isOwner);
  const polishStrip = document.getElementById("ownerPolishStrip");
  if (polishStrip) polishStrip.classList.toggle("hidden", !isOwner);
  const cartAbBtn = document.getElementById("rewriteOpenCartesiaAbBtn");
  if (cartAbBtn && !isOwner) cartAbBtn.classList.add("hidden");
  const insp = document.getElementById("ownerSpokenInspector");
  if (insp && !isOwner) {
    insp.classList.add("hidden");
    insp.removeAttribute("open");
  }
  if (!isOwner) {
    const byokUnlocked = Boolean(
      st?.byok_configured
      || (_mehfilStudioCatalog.loaded && _mehfilStudioCatalog.can_use_auto_mode)
    );
    if (!byokUnlocked) {
      _mehfilEngineMode = "manual";
      _mehfilStudioCatalog = {
        ..._mehfilStudioCatalog,
        can_use_auto_mode: false,
        key_source: "none",
      };
      _mehfilStudioFavorites = [];
    }
    const pop = document.getElementById("ownerQuotaPopover");
    if (pop) pop.classList.add("hidden");
    const pacingCard = document.getElementById("extractedPacingCard");
    if (pacingCard) pacingCard.classList.add("hidden");
    const dlg = document.getElementById("ownerPronTrainerDialog");
    if (dlg && dlg.open && typeof dlg.close === "function") dlg.close();
    const sDlg = document.getElementById("ownerSettingsDialog");
    if (sDlg && sDlg.open && typeof sDlg.close === "function") sDlg.close();
  }
  syncEngineModeUI();
}

async function refreshOwnerQuotaStatus() {
  const listEl = document.getElementById("ownerQuotaList");
  const monthEl = document.getElementById("ownerQuotaMonthTag");
  if (!listEl) return;
  listEl.textContent = "Refreshing quota…";
  try {
    const res = await fetch("/api/tts/quota-status", { credentials: "same-origin", cache: "no-store" });
    if (!res.ok) {
      listEl.textContent = "Owner authorization required.";
      return;
    }
    const data = await _readResponseJsonSafe(res);
    if (monthEl) monthEl.textContent = data.month || "—";
    const provs = data.providers || {};
    const rows = [
      ["Google Chirp 3", provs.google],
      ["Azure Speech F0", provs.azure],
      ["Cartesia Trainer", provs.cartesia],
    ];
    listEl.replaceChildren();
    rows.forEach(([title, info]) => {
      const p = info || { configured: false, used: 0, cap: 0, remaining: 0 };
      const row = document.createElement("div");
      row.className = "owner-quota-row";
      const left = document.createElement("span");
      left.textContent = `${title}${p.configured ? "" : " (unset)"}`;
      const right = document.createElement("span");
      right.textContent = `${Number(p.remaining || 0).toLocaleString()} left / ${Number(p.cap || 0).toLocaleString()}`;
      row.appendChild(left);
      row.appendChild(right);
      listEl.appendChild(row);
    });
  } catch {
    listEl.textContent = "Quota fetch failed.";
  }
}

function toggleOwnerQuotaPopover() {
  const pop = document.getElementById("ownerQuotaPopover");
  const btn = document.getElementById("ownerEngineStatusBtn");
  if (!pop || !btn) return;
  const opening = pop.classList.contains("hidden");
  pop.classList.toggle("hidden", !opening);
  btn.setAttribute("aria-expanded", opening ? "true" : "false");
  if (opening) refreshOwnerQuotaStatus();
}

let _prefillSeq = 0;
let _trainerRespellingDirty = false;
let _ownerTrainerCloseTimer = null;
let _ownerTrainerSaveInFlight = false;
let _tweakFetchController = null;
let _tweakDebounceTimer = null;
let _auditionSeqId = 0;
let _auditionAbortController = null;
let _cartesiaAbortController = null;
let _ownerTrainerCartesiaMeta = { configured: true, remaining: 0, cap: 0 };

function _cleanupOwnerTrainerAsync() {
  _auditionSeqId += 1;
  if (_tweakDebounceTimer) {
    clearTimeout(_tweakDebounceTimer);
    _tweakDebounceTimer = null;
  }
  if (_tweakFetchController) {
    try { _tweakFetchController.abort(); } catch {}
    _tweakFetchController = null;
  }
  if (_auditionAbortController) {
    try { _auditionAbortController.abort(); } catch {}
    _auditionAbortController = null;
  }
  if (_cartesiaAbortController) {
    try { _cartesiaAbortController.abort(); } catch {}
    _cartesiaAbortController = null;
  }
  const cartEl = document.getElementById("ownerCartesiaAudio");
  const liveEl = document.getElementById("ownerLiveTestAudio");
  if (cartEl && !cartEl.paused) try { cartEl.pause(); } catch {}
  if (liveEl && !liveEl.paused) try { liveEl.pause(); } catch {}
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("audition");
}

function _setOwnerTrainerStatus(msg, variant = "info") {
  const el = document.getElementById("ownerTrainerStatus");
  if (!el) return;
  el.classList.remove("is-error", "is-success");
  el.style.color = "";
  if (!msg) {
    el.textContent = "";
    el.classList.add("hidden");
    return;
  }
  el.textContent = msg;
  if (variant === true || variant === "error") {
    el.classList.add("is-error");
  } else if (variant === "success") {
    el.classList.add("is-success");
  }
  el.classList.remove("hidden");
}

function _localeSpokenField(locale) {
  const loc = String(locale || "hi-IN");
  if (loc.startsWith("ur")) return "spoken_ur";
  if (loc.startsWith("en")) return "spoken_en";
  return "spoken_hi";
}

function _syncOwnerTrainerLocaleLabels() {
  const loc = String(document.getElementById("ownerTrainerLocaleSelect")?.value || "hi-IN");
  const field = _localeSpokenField(loc);
  const lbl = document.getElementById("ownerTrainerRespellingLabel");
  if (lbl) lbl.textContent = `Phonetic Respelling (${field})`;
}

function _syncCartesiaReferenceButtonState() {
  const inp = document.getElementById("ownerTrainerWordInput");
  const btn = document.getElementById("ownerCartesiaBtn");
  const tag = document.getElementById("ownerCartesiaQuotaTag");
  const len = String(inp?.value || "").trim().length;
  if (tag) {
    if (!_ownerTrainerCartesiaMeta.configured) {
      tag.textContent = "Key unset";
    } else if (_ownerTrainerCartesiaMeta.cap > 0) {
      tag.textContent = `${Number(_ownerTrainerCartesiaMeta.remaining || 0).toLocaleString()} left`;
    }
  }
  if (!btn) return;
  if (!_ownerTrainerCartesiaMeta.configured) {
    btn.disabled = true;
    btn.title = "Cartesia API key is unset — configure it in Owner API Keys to unlock Reference Ear Check";
  } else if (len > 60) {
    btn.disabled = true;
    btn.title = "Cartesia Reference supports at most 60 characters";
  } else {
    btn.disabled = false;
    btn.title = "Play high-fidelity Cartesia Sonic 3.6 reference pronunciation";
  }
}

async function _refreshOwnerTrainerCartesiaState() {
  const tag = document.getElementById("ownerCartesiaQuotaTag");
  try {
    const res = await fetch("/api/tts/quota-status", { credentials: "same-origin", cache: "no-store" });
    if (!res.ok) return;
    const data = await res.json().catch(() => ({}));
    const car = data?.providers?.cartesia || {};
    _ownerTrainerCartesiaMeta = {
      configured: Boolean(car.configured),
      remaining: Number(car.remaining || 0),
      cap: Number(car.cap || 0),
    };
  } catch {
    if (tag) tag.textContent = "Quota n/a";
  }
  _syncCartesiaReferenceButtonState();
}

function _smartGhazalSuggestion(word, locale) {
  const w = String(word || "").trim();
  if (!w) return "";
  if (locale === "hi-IN") {
    const quick = {
      "महफिल": "मेहफ़िल",
      "महफ़िल": "मेहफ़िल",
      "दर्द-ए-दिल": "दर्दे दिल",
      "जख्म": "ज़ख़्म",
      "खामोशी": "ख़ामोशी",
      "वक्त": "वक़्त",
      "इश्क": "इश्क़",
    };
    return quick[w] || w;
  }
  return w;
}

async function _prefillOwnerTrainerFields() {
  const mySeq = ++_prefillSeq;
  const word = String(document.getElementById("ownerTrainerWordInput")?.value || "").trim();
  const locale = String(document.getElementById("ownerTrainerLocaleSelect")?.value || "hi-IN");
  const respInp = document.getElementById("ownerTrainerRespellingInput");
  const ipaInp = document.getElementById("ownerTrainerIpaInput");
  const sentEl = document.getElementById("ownerLiveSpokenSent");
  if (sentEl) sentEl.classList.add("hidden");
  _syncOwnerTrainerLocaleLabels();
  if (!word || !respInp) {
    if (respInp && !_trainerRespellingDirty) respInp.value = "";
    return;
  }

  const field = _localeSpokenField(locale);
  const poemMeta = (window.__mehfilPoemOverrideMeta || {})[word];
  const poemOvRaw = (window.__mehfilPoemOverrides || {})[word];
  const poemVal = (typeof poemOvRaw === "string") ? poemOvRaw : (poemOvRaw && poemOvRaw[field] ? String(poemOvRaw[field]) : "");
  const lockInp = document.getElementById("ownerTrainerLockExact");
  if (poemVal) {
    if (!_trainerRespellingDirty) respInp.value = poemVal;
    if (ipaInp && poemMeta?.ipa) ipaInp.value = String(poemMeta.ipa);
    if (lockInp) lockInp.checked = Boolean(poemMeta?.lock_exact);
    return;
  }

  if (!_trainerRespellingDirty) {
    respInp.value = _smartGhazalSuggestion(word, locale);
  }
  if (ipaInp) ipaInp.value = "";
  if (lockInp) lockInp.checked = false;
  try {
    const sc = locale.startsWith("ur") ? "ur" : (locale.startsWith("en") ? "en" : "hi");
    const res = await fetch(`/api/dictionary/lookup?word=${encodeURIComponent(word)}&script=${encodeURIComponent(sc)}`, {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (mySeq !== _prefillSeq || !res.ok) return;
    const dlg = document.getElementById("ownerPronTrainerDialog");
    if (dlg && !dlg.open) return;
    const data = await res.json().catch(() => ({}));
    if (mySeq !== _prefillSeq || _trainerRespellingDirty) return;
    const savedVal = String(data[field] || data.spoken_used || "").trim();
    if (savedVal) respInp.value = savedVal;
    if (ipaInp && data.ipa) ipaInp.value = String(data.ipa).trim();
    if (lockInp && typeof data.lock_exact === "boolean") lockInp.checked = data.lock_exact;
  } catch {}
}

function renderSpellingTweakChips(tweaks) {
  const wrap = document.getElementById("pronTweakSuggestionsWrap");
  const container = document.getElementById("pronTweakSuggestions");
  if (!wrap || !container) return;
  container.replaceChildren();
  const list = Array.isArray(tweaks) ? tweaks : [];
  if (!list.length) {
    wrap.classList.add("hidden");
    return;
  }
  list.slice(0, 5).forEach((tw) => {
    const spoken = String(tw?.spoken || "").trim();
    const label = String(tw?.label || "").trim();
    if (!spoken) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pron-tweak-chip";
    btn.dataset.spoken = spoken;
    const spSpan = document.createElement("span");
    spSpan.className = "pron-tweak-word poetry-font";
    spSpan.textContent = spoken;
    btn.appendChild(spSpan);
    if (label) {
      const lbSpan = document.createElement("span");
      lbSpan.className = "pron-tweak-label";
      lbSpan.textContent = label;
      btn.appendChild(lbSpan);
    }
    btn.addEventListener("click", () => onTweakChipClick(btn, spoken));
    container.appendChild(btn);
  });
  wrap.classList.toggle("hidden", container.children.length === 0);
}

async function fetchSpellingTweaks({ word = "", locale = "" } = {}) {
  const cleanWord = String(word ?? document.getElementById("ownerTrainerWordInput")?.value ?? "").normalize("NFC").trim();
  const activeLoc = String(locale || document.getElementById("ownerTrainerLocaleSelect")?.value || "hi-IN").trim();
  if (_tweakFetchController) {
    try { _tweakFetchController.abort(); } catch {}
    _tweakFetchController = null;
  }
  if (!cleanWord || !window.MehfilAuthState?.isOwner) {
    renderSpellingTweakChips([]);
    return;
  }
  const ctrl = (typeof AbortController === "function") ? new AbortController() : null;
  _tweakFetchController = ctrl;
  try {
    const res = await fetch("/api/dictionary/suggest-tweaks", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      signal: ctrl ? ctrl.signal : undefined,
      body: JSON.stringify({ word: cleanWord.slice(0, 80), locale: activeLoc }),
    });
    if (_tweakFetchController !== ctrl) return;
    if (!res.ok) {
      renderSpellingTweakChips([]);
      return;
    }
    const data = await res.json().catch(() => ({}));
    if (_tweakFetchController !== ctrl) return;
    const dlg = document.getElementById("ownerPronTrainerDialog");
    if (dlg && !dlg.open) return;
    renderSpellingTweakChips(Array.isArray(data?.tweaks) ? data.tweaks : []);
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (_tweakFetchController === ctrl) renderSpellingTweakChips([]);
  } finally {
    if (_tweakFetchController === ctrl) _tweakFetchController = null;
  }
}

function scheduleSpellingTweaksFetch(delayMs = 250) {
  if (_tweakDebounceTimer) {
    clearTimeout(_tweakDebounceTimer);
    _tweakDebounceTimer = null;
  }
  if (delayMs <= 0) {
    fetchSpellingTweaks();
    return;
  }
  _tweakDebounceTimer = setTimeout(() => {
    _tweakDebounceTimer = null;
    fetchSpellingTweaks();
  }, delayMs);
}

function onTweakChipClick(chipBtn, spoken) {
  _trainerRespellingDirty = true;
  const container = document.getElementById("pronTweakSuggestions");
  if (container) {
    Array.from(container.querySelectorAll(".pron-tweak-chip")).forEach((el) => {
      el.classList.toggle("is-active", el === chipBtn);
    });
  }
  const respInp = document.getElementById("ownerTrainerRespellingInput");
  if (respInp) respInp.value = String(spoken || "").normalize("NFC").trim();
  const provSel = document.getElementById("ownerTrainerLiveProviderSelect");
  if (provSel) provSel.value = "edge-tts";
  _setOwnerTrainerStatus("");
  playOwnerLiveTestAudio({ forceEdge: true });
}

function openOwnerPronTrainer(prefillOverride = "") {
  if (!window.MehfilAuthState?.isOwner) {
    showErrorToast("Owner Instagram sign-in required.");
    return;
  }
  if (_ownerTrainerCloseTimer) {
    clearTimeout(_ownerTrainerCloseTimer);
    _ownerTrainerCloseTimer = null;
  }
  _trainerRespellingDirty = false;
  const dlg = document.getElementById("ownerPronTrainerDialog");
  if (!dlg) return;
  const wordInp = document.getElementById("ownerTrainerWordInput");
  const locSel = document.getElementById("ownerTrainerLocaleSelect");
  const lockInp = document.getElementById("ownerTrainerLockExact");
  const rawEd = document.getElementById("rawInput");
  let prefill = String(prefillOverride || "").trim();
  if (!prefill && rawEd && typeof rawEd.selectionStart === "number" && typeof rawEd.selectionEnd === "number" && rawEd.selectionEnd > rawEd.selectionStart) {
    prefill = rawEd.value.slice(rawEd.selectionStart, rawEd.selectionEnd).trim();
  }
  if (!prefill && window.MehfilCrossSync?.getActiveWordContext) {
    const ctx = window.MehfilCrossSync.getActiveWordContext();
    if (ctx && ctx.word) prefill = String(ctx.word).trim();
  }
  if (wordInp && prefill) {
    wordInp.value = prefill.slice(0, 60);
  }
  if (locSel) locSel.value = _inferOwnerTrainerLocale();
  if (lockInp) lockInp.checked = false;
  const advDet = document.getElementById("ownerTrainerAdvancedDetails");
  if (advDet) advDet.removeAttribute("open");
  const cartCachePill = document.getElementById("ownerCartesiaCacheBadge");
  if (cartCachePill) cartCachePill.classList.add("hidden");
  renderSpellingTweakChips([]);
  onOwnerTrainerInputChange({ skipTweakFetch: true });
  _setOwnerTrainerStatus("");
  _refreshOwnerTrainerCartesiaState();
  _prefillOwnerTrainerFields();
  if (typeof dlg.showModal === "function") dlg.showModal();
  else dlg.setAttribute("open", "true");
  fetchSpellingTweaks({ word: wordInp?.value || "", locale: locSel?.value || "hi-IN" });
}

function closeOwnerPronTrainer() {
  if (_ownerTrainerCloseTimer) {
    clearTimeout(_ownerTrainerCloseTimer);
    _ownerTrainerCloseTimer = null;
  }
  _cleanupOwnerTrainerAsync();
  const dlg = document.getElementById("ownerPronTrainerDialog");
  if (dlg && dlg.open && typeof dlg.close === "function") dlg.close();
}

async function playOwnerCartesiaReference() {
  const txt = String(document.getElementById("ownerTrainerWordInput")?.value || "").trim();
  const locale = String(document.getElementById("ownerTrainerLocaleSelect")?.value || "hi-IN");
  const btn = document.getElementById("ownerCartesiaBtn");
  const audioEl = document.getElementById("ownerCartesiaAudio");
  if (!txt) {
    _setOwnerTrainerStatus("Enter a word or short phrase (1-60 chars) first.", "error");
    return;
  }
  if (txt.length > 60) {
    _setOwnerTrainerStatus("Cartesia reference strictly accepts <= 60 characters.", "error");
    return;
  }
  const seq = ++_auditionSeqId;
  if (_auditionAbortController) {
    try { _auditionAbortController.abort(); } catch {}
    _auditionAbortController = null;
  }
  if (_cartesiaAbortController) {
    try { _cartesiaAbortController.abort(); } catch {}
    _cartesiaAbortController = null;
  }
  const ctrl = (typeof AbortController === "function") ? new AbortController() : null;
  _cartesiaAbortController = ctrl;
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("audition");
  fetchSpellingTweaks({ word: txt, locale });

  const cartCachePill = document.getElementById("ownerCartesiaCacheBadge");
  if (cartCachePill) cartCachePill.classList.add("hidden");
  if (btn) btn.disabled = true;
  _setOwnerTrainerStatus("Fetching Cartesia Sonic 3.6 reference…");
  try {
    const res = await fetch("/api/trainer/cartesia-word", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      signal: ctrl ? ctrl.signal : undefined,
      body: JSON.stringify({ text: txt, locale }),
    });
    if (seq !== _auditionSeqId) return;
    const data = await res.json().catch(() => ({}));
    if (seq !== _auditionSeqId) return;
    const dlg = document.getElementById("ownerPronTrainerDialog");
    if (dlg && !dlg.open) return;
    if (!res.ok || !data.audio_data_url) throw new Error(data.detail || "Cartesia reference failed.");
    if (audioEl) {
      audioEl.playsInline = true;
      audioEl.setAttribute("playsinline", "");
      audioEl.src = data.audio_data_url;
      audioEl.classList.remove("hidden");
      await audioEl.play().catch(() => {});
    }
    if (cartCachePill) cartCachePill.classList.toggle("hidden", !data.cache_hit);
    _refreshOwnerTrainerCartesiaState();
    _setOwnerTrainerStatus(
      data.cache_hit
        ? `Cartesia reference played from R2 cache (0 credits · monthly used: ${data.monthly_used}).`
        : `Cartesia reference ready (${data.chars_charged} credits · monthly used: ${data.monthly_used}).`
    );
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (seq === _auditionSeqId) {
      _setOwnerTrainerStatus(err?.message || "Cartesia reference failed.", "error");
    }
  } finally {
    if (_cartesiaAbortController === ctrl) _cartesiaAbortController = null;
    if (seq === _auditionSeqId) _syncCartesiaReferenceButtonState();
  }
}

async function playOwnerLiveTestAudio(opts = {}) {
  const word = String(document.getElementById("ownerTrainerWordInput")?.value || "").trim();
  const respelling = String(document.getElementById("ownerTrainerRespellingInput")?.value || "").trim();
  const ipa = String(document.getElementById("ownerTrainerIpaInput")?.value || "").trim();
  const locale = String(document.getElementById("ownerTrainerLocaleSelect")?.value || "hi-IN");
  const provider = opts?.forceEdge
    ? "edge-tts"
    : String(document.getElementById("ownerTrainerLiveProviderSelect")?.value || "edge-tts");
  const btn = document.getElementById("ownerTestLiveBtn");
  const audioEl = document.getElementById("ownerLiveTestAudio");
  const sentEl = document.getElementById("ownerLiveSpokenSent");
  if (!word || word.length > 60) {
    _setOwnerTrainerStatus("Word or phrase must be 1-60 characters.", "error");
    return;
  }
  const draftToPlay = respelling || word;
  const seq = ++_auditionSeqId;
  if (_auditionAbortController) {
    try { _auditionAbortController.abort(); } catch {}
    _auditionAbortController = null;
  }
  if (_cartesiaAbortController) {
    try { _cartesiaAbortController.abort(); } catch {}
    _cartesiaAbortController = null;
  }
  const ctrl = (typeof AbortController === "function") ? new AbortController() : null;
  _auditionAbortController = ctrl;
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("audition");
  const cartEl = document.getElementById("ownerCartesiaAudio");
  if (cartEl && !cartEl.paused) try { cartEl.pause(); } catch {}
  if (audioEl && !audioEl.paused) try { audioEl.pause(); } catch {}

  if (btn) btn.disabled = true;
  _setOwnerTrainerStatus(`Synthesizing live draft via ${provider}…`);
  try {
    let res;
    let data;
    if (provider === "edge-tts") {
      const scParam = locale.startsWith("ur") ? "ur" : (locale.startsWith("en") ? "en" : "hi");
      res = await fetch("/api/dictionary/listen", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        signal: ctrl ? ctrl.signal : undefined,
        body: JSON.stringify({
          word,
          script: scParam,
          voice_id: selectedVoiceId || "hi-IN-MadhurNeural",
          draft_spoken: draftToPlay,
          bypass_cache: true,
          expected_lexicon_hash: window.__mehfilLexiconHash || undefined,
          poem_overrides: window.getMehfilPoemOverridesList(),
        }),
      });
      if (seq !== _auditionSeqId) return;
      data = await res.json().catch(() => ({}));
    } else {
      res = await fetch("/api/trainer/test-live", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        signal: ctrl ? ctrl.signal : undefined,
        body: JSON.stringify({
          word,
          respelling: draftToPlay,
          ipa,
          voice_id: selectedVoiceId || "hi-IN-MadhurNeural",
          locale,
          provider,
        }),
      });
      if (seq !== _auditionSeqId) return;
      data = await res.json().catch(() => ({}));
    }
    if (seq !== _auditionSeqId) return;
    const dlg = document.getElementById("ownerPronTrainerDialog");
    if (dlg && !dlg.open) return;
    if (!res.ok || !data.audio_data_url) throw new Error(data.detail || `Live test failed on ${provider}.`);
    const spokenSent = String(data.spoken_text_sent || data.tts_spoken || data.spoken_text || draftToPlay);
    if (sentEl) {
      sentEl.textContent = `spoken_text_sent: ${spokenSent}`;
      sentEl.classList.remove("hidden");
    }
    if (audioEl) {
      audioEl.playsInline = true;
      audioEl.setAttribute("playsinline", "");
      audioEl.src = data.audio_data_url;
      audioEl.classList.remove("hidden");
      await audioEl.play().catch(() => {});
    }
    if (seq === _auditionSeqId) {
      _setOwnerTrainerStatus(`Live ${provider} played (${data.voice_used || "edge-tts"}).`);
    }
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (seq === _auditionSeqId) {
      _setOwnerTrainerStatus(err?.message || "Live test failed.", "error");
    }
  } finally {
    if (_auditionAbortController === ctrl) _auditionAbortController = null;
    if (btn && seq === _auditionSeqId) btn.disabled = false;
  }
}

function onOwnerTrainerLocaleChange() {
  _trainerRespellingDirty = false;
  _prefillOwnerTrainerFields();
  scheduleSpellingTweaksFetch(0);
}

function onOwnerTrainerRespellingInput() {
  _trainerRespellingDirty = true;
  const respVal = String(document.getElementById("ownerTrainerRespellingInput")?.value || "").normalize("NFC").trim();
  const container = document.getElementById("pronTweakSuggestions");
  if (container) {
    Array.from(container.querySelectorAll(".pron-tweak-chip")).forEach((el) => {
      el.classList.toggle("is-active", Boolean(respVal && el.dataset.spoken === respVal));
    });
  }
  const stEl = document.getElementById("ownerTrainerStatus");
  if (stEl && stEl.classList.contains("is-error")) {
    _setOwnerTrainerStatus("");
  }
}

function onOwnerTrainerInputChange(opts = {}) {
  const inp = document.getElementById("ownerTrainerWordInput");
  const cnt = document.getElementById("ownerTrainerCharCount");
  if (inp && cnt) {
    const len = String(inp.value || "").length;
    cnt.textContent = `${len} / 60`;
    cnt.style.color = len > 60 ? "var(--danger-accent)" : "var(--studio-muted)";
  }
  _syncCartesiaReferenceButtonState();
  if (!opts?.skipTweakFetch) {
    _trainerRespellingDirty = false;
    scheduleSpellingTweaksFetch(250);
  }
}

function _inferOwnerTrainerLocale() {
  const vid = String(selectedVoiceId || "").toLowerCase();
  if (vid.startsWith("ur-") || vid.includes("kabir") || vid.includes("salman") || vid.includes("gul") || vid.includes("uzma")) {
    return "ur-IN";
  }
  if (vid.startsWith("en-in") || vid.includes("prabhat") || vid.includes("aarav") || vid.includes("neerja") || vid.includes("ananya")) {
    return "en-IN";
  }
  return "hi-IN";
}

async function saveOwnerDictionaryFix(scopeArg = "global") {
  if (_ownerTrainerSaveInFlight) return;
  const scope = (scopeArg === "poem") ? "poem" : "global";
  const wordInp = document.getElementById("ownerTrainerWordInput");
  const respInp = document.getElementById("ownerTrainerRespellingInput");
  const ipaInp = document.getElementById("ownerTrainerIpaInput");
  const lockInp = document.getElementById("ownerTrainerLockExact");
  const locSel = document.getElementById("ownerTrainerLocaleSelect");
  const gBtn = document.getElementById("ownerScopeGlobalBtn");
  const pBtn = document.getElementById("ownerScopePoemBtn");
  const word = String(wordInp?.value || "").normalize("NFC").trim();
  const respelling = String(respInp?.value || "").normalize("NFC").trim();
  const ipa = String(ipaInp?.value || "").trim();
  const lockExact = Boolean(lockInp?.checked);
  const locale = String(locSel?.value || _inferOwnerTrainerLocale() || "hi-IN");
  const field = _localeSpokenField(locale);

  if (!word) {
    const msg = `Enter a word and Edge-TTS phonetic spelling (${field}) first.`;
    _setOwnerTrainerStatus(msg, "error");
    showErrorToast(msg);
    if (wordInp && typeof wordInp.focus === "function") wordInp.focus();
    return;
  }
  if (word.length > 60) {
    const msg = "Word or phrase must be 60 characters or fewer.";
    _setOwnerTrainerStatus(msg, "error");
    showErrorToast(msg);
    if (wordInp && typeof wordInp.focus === "function") wordInp.focus();
    return;
  }
  if (!respelling) {
    const msg = `Enter a word and Edge-TTS phonetic spelling (${field}) first.`;
    _setOwnerTrainerStatus(msg, "error");
    showErrorToast(msg);
    if (respInp && typeof respInp.focus === "function") respInp.focus();
    return;
  }
  if (word.toLowerCase() === respelling.toLowerCase() && !lockExact) {
    const noopMsg = "Spelling is identical to the original word. Click a tweak chip above or edit the spelling so Edge-TTS changes pronunciation.";
    _setOwnerTrainerStatus(noopMsg, "error");
    showErrorToast(noopMsg);
    if (respInp && typeof respInp.focus === "function") respInp.focus();
    return;
  }
  if (scope === "global" && !window.MehfilAuthState?.isOwner) {
    const msg = "Owner Instagram sign-in required for global dictionary saves.";
    _setOwnerTrainerStatus(msg, "error");
    showErrorToast(msg);
    return;
  }

  const invalidateClientCaches = () => {
    window.MehfilPronunciationEngine?.invalidateListenAudioCache?.(word);
    if (typeof window.invalidateMehfilAudioPreviewCache === "function") {
      window.invalidateMehfilAudioPreviewCache();
    } else {
      window.__mehfilActiveAudio = null;
      currentAudioUrl = "";
      currentAudioR2Url = "";
      cachedReelExport = { key: "", data: null };
      if (typeof closeQuickSample === "function") closeQuickSample();
    }
  };

  if (scope === "poem") {
    window.__mehfilPoemOverrides = window.__mehfilPoemOverrides || {};
    window.__mehfilPoemOverrideMeta = window.__mehfilPoemOverrideMeta || {};
    const prevMeta = (window.__mehfilPoemOverrideMeta[word] && typeof window.__mehfilPoemOverrideMeta[word] === "object")
      ? window.__mehfilPoemOverrideMeta[word]
      : {};
    window.__mehfilPoemOverrides[word] = respelling;
    window.__mehfilPoemOverrideMeta[word] = {
      ...prevMeta,
      word,
      [field]: respelling,
      ipa: locale === "ur-IN" ? "" : (ipa || prevMeta.ipa || ""),
      lock_exact: lockExact,
    };
    invalidateClientCaches();
    renderPoemOverridesStatus();
    try {
      document.dispatchEvent(new CustomEvent("mehfil:dictionary-updated", { detail: { word, locale, respelling, scope: "poem" } }));
    } catch {}
    const okPoemMsg = "Applied for this poem only — click Give Voice to Verse to hear it";
    _setOwnerTrainerStatus(`${okPoemMsg} ("${word}" → "${respelling}").`, "success");
    showFavToast(okPoemMsg, true);
    return;
  }

  const origGlobalText = gBtn ? gBtn.textContent : "🌐 Save Globally (All Poems)";
  _ownerTrainerSaveInFlight = true;
  if (gBtn) {
    gBtn.disabled = true;
    gBtn.textContent = "Saving...";
  }
  if (pBtn) pBtn.disabled = true;
  _setOwnerTrainerStatus("Saving globally to R2 dictionary & invalidating audio caches…", "info");
  try {
    const payload = {
      word,
      display_word: word,
      locale,
      respelling,
      [field]: respelling,
      ipa,
      lock_exact: lockExact,
    };
    const res = await fetch("/api/dictionary/save", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      const detail = data?.detail || data?.message || `Save failed (HTTP ${res.status}).`;
      throw new Error(detail);
    }
    if (data.lexicon_hash) {
      _setGlobalLexiconHash(data.lexicon_hash);
    }
    if (window.MehfilPronunciationEngine?.mergeSyncedEntries) {
      window.MehfilPronunciationEngine.mergeSyncedEntries([{
        word,
        display_word: word,
        spoken_hi: locale === "hi-IN" ? respelling : "",
        spoken_ur: locale === "ur-IN" ? respelling : "",
        spoken_en: locale === "en-IN" ? respelling : "",
        ipa,
        lock_exact: lockExact,
      }]);
    }
    invalidateClientCaches();
    renderPoemOverridesStatus();
    refreshOwnerInspectorAfterSave(data, { word, respelling, locale });
    try {
      document.dispatchEvent(new CustomEvent("mehfil:dictionary-updated", { detail: { word, locale, respelling, lexicon_hash: window.__mehfilLexiconHash, scope: "global" } }));
    } catch {}
    const ovCount = Number(data.owner_overlay_count ?? data.total_in_locale ?? 0);
    const savedLabel = data.r2_persisted
      ? `Saved globally to R2 (${ovCount} words)`
      : `Saved globally (${ovCount} words)`;
    _setOwnerTrainerStatus(`${savedLabel} — "${word}" → "${respelling}" (Hash: ${String(data.lexicon_hash || "").slice(0, 8)}).`, "success");
    showFavToast(savedLabel, true);
    _ownerTrainerCloseTimer = setTimeout(() => {
      _ownerTrainerCloseTimer = null;
      const dlg = document.getElementById("ownerPronTrainerDialog");
      if (dlg && dlg.open) closeOwnerPronTrainer();
    }, 700);
  } catch (err) {
    const errMsg = err?.message || "Save failed.";
    _setOwnerTrainerStatus(errMsg, "error");
    showErrorToast(errMsg);
  } finally {
    _ownerTrainerSaveInFlight = false;
    if (gBtn) {
      gBtn.disabled = false;
      gBtn.textContent = origGlobalText;
    }
    if (pBtn) pBtn.disabled = false;
  }
}

window.openOwnerPronTrainer = openOwnerPronTrainer;
window.closeOwnerPronTrainer = closeOwnerPronTrainer;
window.onOwnerTrainerInputChange = onOwnerTrainerInputChange;
window.onOwnerTrainerRespellingInput = onOwnerTrainerRespellingInput;
window.onOwnerTrainerLocaleChange = onOwnerTrainerLocaleChange;
window.playOwnerCartesiaReference = playOwnerCartesiaReference;
window.playOwnerLiveTestAudio = playOwnerLiveTestAudio;
window.saveOwnerDictionaryFix = saveOwnerDictionaryFix;

// =========================================================================
// Owner-Only Encrypted API Keys & Monthly Quotas Settings Modal
// =========================================================================
const _ownerVaultPendingClears = { google: false, azure: false, cartesia: false };
let _ownerVaultLastSecrets = { google: null, azure: null, cartesia: null };

function _setOwnerSettingsStatus(msg, isError = false, isSuccess = false) {
  const el = document.getElementById("ownerSetFormStatus");
  if (!el) return;
  if (!msg) {
    el.textContent = "";
    el.classList.add("hidden");
    return;
  }
  el.textContent = msg;
  el.style.color = isError ? "var(--danger-accent)" : (isSuccess ? "var(--accent-tint-text)" : "var(--studio-text)");
  el.classList.remove("hidden");
}

function _renderOwnerSecretRow(prov, info) {
  const capProv = prov.charAt(0).toUpperCase() + prov.slice(1);
  const chip = document.getElementById(`ownerSet${capProv}Chip`);
  const clearBtn = document.getElementById(`ownerSet${capProv}ClearBtn`);
  const resEl = document.getElementById(`ownerSet${capProv}TestRes`);
  const sec = info || { configured: false, source: "none", masked: "" };
  const pendingClear = Boolean(_ownerVaultPendingClears[prov]);

  if (chip) {
    chip.classList.remove("is-vault", "is-env");
    if (pendingClear) {
      chip.textContent = "Will clear vaulted key on Save";
    } else if (sec.source === "vault") {
      chip.textContent = `Vault · ${sec.masked || "••••"}`;
      chip.classList.add("is-vault");
    } else if (sec.source === "env") {
      chip.textContent = `Vercel Env · ${sec.masked || "••••"}`;
      chip.classList.add("is-env");
    } else {
      chip.textContent = "Not Set";
    }
  }
  if (clearBtn) {
    const showClear = sec.source === "vault";
    clearBtn.classList.toggle("hidden", !showClear);
    clearBtn.classList.toggle("is-armed", pendingClear);
    clearBtn.textContent = pendingClear ? "Undo Clear" : "Clear";
  }
  if (resEl && !resEl.textContent) {
    resEl.classList.add("hidden");
  }
}

function _renderOwnerQuotaRow(prov, info) {
  const capProv = prov.charAt(0).toUpperCase() + prov.slice(1);
  const usageEl = document.getElementById(`ownerSet${capProv}UsageText`);
  const barEl = document.getElementById(`ownerSet${capProv}Bar`);
  const capInp = document.getElementById(`ownerSet${capProv}CapInput`);
  const q = info || { used: 0, cap: 0 };
  const used = Number(q.used || 0);
  const cap = Number(q.cap || 0);
  const pct = cap > 0 ? Math.min(100, Math.round((used / cap) * 100)) : 0;
  if (usageEl) usageEl.textContent = `${used.toLocaleString()} / ${cap.toLocaleString()}`;
  if (barEl) {
    barEl.style.width = `${pct}%`;
    barEl.classList.toggle("is-high", pct >= 90);
  }
  if (capInp) capInp.value = String(cap);
}

function _applyOwnerSettingsView(data) {
  const warn = document.getElementById("ownerSettingsEncWarn");
  const encReady = Boolean(data?.encryption_ready);
  if (warn) warn.classList.toggle("hidden", encReady);

  const secrets = data?.secrets || {};
  _ownerVaultLastSecrets = {
    google: secrets.google || null,
    azure: secrets.azure || null,
    cartesia: secrets.cartesia || null,
  };
  _renderOwnerSecretRow("google", secrets.google);
  _renderOwnerSecretRow("azure", secrets.azure);
  _renderOwnerSecretRow("cartesia", secrets.cartesia);

  const cfg = data?.config || {};
  const regInp = document.getElementById("ownerSetAzureRegionInput");
  const cvInp = document.getElementById("ownerSetCartesiaVoiceInput");
  if (regInp) regInp.value = cfg.azure_speech_region || "centralindia";
  if (cvInp) cvInp.value = cfg.cartesia_default_voice_id || "";

  const quotas = data?.quotas || {};
  const monthEl = document.getElementById("ownerSetQuotaMonth");
  if (monthEl) monthEl.textContent = quotas.month || "—";
  _renderOwnerQuotaRow("google", quotas.google);
  _renderOwnerQuotaRow("azure", quotas.azure);
  _renderOwnerQuotaRow("cartesia", quotas.cartesia);

  const auditEl = document.getElementById("ownerSetAuditMeta");
  if (auditEl) {
    const upd = data?.updated_at ? new Date(data.updated_at).toLocaleString() : "Env fallback";
    const by = data?.updated_by_ig ? ` (@${String(data.updated_by_ig).replace(/^@/, "")})` : "";
    const backend = data?.storage_backend || "env-only";
    auditEl.textContent = `Last updated: ${upd}${by} · Storage: ${backend}`;
  }
}

async function openOwnerRecitationReport() {
  await openOwnerSettingsModal();
  const insp = document.getElementById("ownerSpokenInspector");
  if (!insp) return;
  const activeData = window.__mehfilActiveAudio?.data || null;
  if (activeData) {
    renderOwnerSpokenInspector(activeData, Boolean(window.MehfilAuthState?.isOwner));
  } else {
    insp.classList.remove("hidden");
    const metaLine = document.getElementById("inspectorMetaLine");
    if (metaLine && (!metaLine.textContent.trim() || metaLine.textContent.trim() === "No recitation yet")) {
      metaLine.textContent = "Run Give Voice to Verse first to see details";
    }
    const ovEl = document.getElementById("inspectorOverridesList");
    if (ovEl && !ovEl.children.length) {
      const chip = document.createElement("span");
      chip.className = "owner-set-chip";
      chip.textContent = "No recitation run in this session yet.";
      ovEl.appendChild(chip);
    }
  }
  insp.setAttribute("open", "");
  try {
    insp.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch {}
}
window.openOwnerRecitationReport = openOwnerRecitationReport;

async function openOwnerSettingsModal() {
  if (!window.MehfilAuthState?.isOwner) {
    showErrorToast("Owner Instagram sign-in required.");
    return;
  }
  const pop = document.getElementById("ownerQuotaPopover");
  const popBtn = document.getElementById("ownerEngineStatusBtn");
  if (pop) pop.classList.add("hidden");
  if (popBtn) popBtn.setAttribute("aria-expanded", "false");

  const dlg = document.getElementById("ownerSettingsDialog");
  if (!dlg) return;

  ["google", "azure", "cartesia"].forEach((p) => {
    _ownerVaultPendingClears[p] = false;
    const capP = p.charAt(0).toUpperCase() + p.slice(1);
    const inp = document.getElementById(`ownerSet${capP}KeyInput`);
    const resEl = document.getElementById(`ownerSet${capP}TestRes`);
    if (inp) inp.value = "";
    if (resEl) {
      resEl.textContent = "";
      resEl.classList.add("hidden");
    }
  });
  _setOwnerSettingsStatus("Loading encrypted vault status…");
  if (typeof dlg.showModal === "function") dlg.showModal();
  else dlg.setAttribute("open", "true");

  try {
    const [res] = await Promise.all([
      fetch("/api/owner/settings", { credentials: "same-origin", cache: "no-store" }),
      refreshOwnerDictStatus(),
    ]);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Unable to load owner settings.");
    _applyOwnerSettingsView(data);
    _setOwnerSettingsStatus("");
  } catch (err) {
    _setOwnerSettingsStatus(err?.message || "Failed loading settings.", true);
  }
}

async function refreshOwnerDictStatus() {
  const sumEl = document.getElementById("ownerDictStatusSummary");
  if (!sumEl || !window.MehfilAuthState?.isOwner) return;
  sumEl.textContent = "Checking R2 dictionary…";
  try {
    const res = await fetch("/api/owner/dictionary/status", { credentials: "same-origin", cache: "no-store" });
    if (!res.ok) {
      sumEl.textContent = "R2 Dictionary unavailable";
      return;
    }
    const d = await res.json().catch(() => ({}));
    const c = d.manifest?.counts || {};
    const customCnt = Number(d.custom_entries_count || 0);
    if (d.r2_dict_ready) {
      sumEl.textContent = `Ready · HI ${Number(c.hi || 0).toLocaleString()} · UR ${Number(c.ur || 0).toLocaleString()} · EN ${Number(c.en || 0).toLocaleString()} · Hinglish ${Number(c.hinglish || 0).toLocaleString()} · Custom ${customCnt}`;
    } else {
      sumEl.textContent = `R2 Dictionary not uploaded yet · Custom Overlay: ${customCnt}`;
    }
  } catch {
    sumEl.textContent = "R2 status unavailable";
  }
}

function downloadOwnerDictTemplate(fmt) {
  let content = "";
  let filename = "mehfil_custom_dictionary_template.csv";
  let mime = "text/csv;charset=utf-8";
  if (fmt === "json") {
    filename = "mehfil_custom_dictionary_template.json";
    mime = "application/json;charset=utf-8";
    content = JSON.stringify(
      [
        {
          word: "जमाना",
          lang: "hi",
          display_word: "ज़माना",
          ipa: "zə.mɑː.nɑː",
          spoken_hi: "ज़-माना",
          spoken_ur: "زَمَانَہ",
          spoken_en: "za-maanaa",
          meaning: "era, age, or worldly times",
        },
        {
          word: "खामोशी",
          lang: "hi",
          display_word: "ख़ामोशी",
          ipa: "xɑː.moː.ʃiː",
          spoken_hi: "ख़ा-मोशी",
          spoken_ur: "خَاموشِی",
          spoken_en: "khaamo-shee",
          meaning: "eloquent silence or stillness",
        },
      ],
      null,
      2
    );
  } else {
    const header = "word,lang,display_word,ipa,spoken_hi,spoken_ur,spoken_en,meaning";
    const row1 = '"जमाना","hi","ज़माना","zə.mɑː.nɑː","ज़-माना","زَمَانَہ","za-maanaa","era, age, or worldly times"';
    const row2 = '"खामोशी","hi","ख़ामोशी","xɑː.moː.ʃiː","ख़ा-मोशी","خَاموشِی","khaamo-shee","eloquent silence or stillness"';
    content = "\uFEFF" + [header, row1, row2].join("\n");
  }
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

async function uploadOwnerCustomDictionaryFile(inputEl) {
  const file = inputEl?.files?.[0];
  const stEl = document.getElementById("ownerDictUploadStatus");
  const _setUploadMsg = (msg, isErr = false) => {
    if (!stEl) return;
    stEl.textContent = msg;
    stEl.style.color = isErr ? "var(--danger-accent)" : "var(--accent-tint-text)";
    stEl.classList.remove("hidden");
  };
  if (!file) return;
  if (file.size > 2 * 1024 * 1024) {
    _setUploadMsg("File exceeds 2 MB upload limit.", true);
    inputEl.value = "";
    return;
  }
  _setUploadMsg(`Uploading ${file.name}…`);
  try {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("promote_global", "true");
    const res = await fetch("/api/owner/dictionary/upload", {
      method: "POST",
      credentials: "same-origin",
      body: fd,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      throw new Error(data.detail || `Upload failed (HTTP ${res.status})`);
    }
    const errSuffix = Array.isArray(data.errors_preview) && data.errors_preview.length
      ? ` (${data.errors_preview[0]})`
      : "";
    _setUploadMsg(
      `Done: Added ${data.added || 0} / Updated ${data.updated || 0} / Skipped ${data.skipped || 0} · Total Custom: ${data.total_custom_entries || 0}${errSuffix}`
    );
    if (window.MehfilCrossSync?.invalidateRewriteCache) {
      window.MehfilCrossSync.invalidateRewriteCache();
    }
    if (window.MehfilPronunciationEngine?.invalidateListenAudioCache) {
      window.MehfilPronunciationEngine.invalidateListenAudioCache();
    }
    await refreshOwnerDictStatus();
    if (typeof showFavToast === "function") {
      showFavToast(`Dictionary updated (+${data.added || 0} / ~${data.updated || 0})`, true);
    }
  } catch (err) {
    _setUploadMsg(err?.message || "Dictionary upload failed.", true);
  } finally {
    inputEl.value = "";
  }
}

function closeOwnerSettingsModal() {
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("owner-settings");
  const dlg = document.getElementById("ownerSettingsDialog");
  if (dlg && dlg.open && typeof dlg.close === "function") dlg.close();
}

function markOwnerVaultKeyClear(prov) {
  if (!Object.prototype.hasOwnProperty.call(_ownerVaultPendingClears, prov)) return;
  _ownerVaultPendingClears[prov] = !_ownerVaultPendingClears[prov];
  const capP = prov.charAt(0).toUpperCase() + prov.slice(1);
  const inp = document.getElementById(`ownerSet${capP}KeyInput`);
  if (_ownerVaultPendingClears[prov] && inp) inp.value = "";
  _renderOwnerSecretRow(prov, _ownerVaultLastSecrets[prov] || { source: "vault", masked: "••••" });
}

async function testOwnerSettingsProvider(prov) {
  const capP = prov.charAt(0).toUpperCase() + prov.slice(1);
  const btn = document.getElementById(`ownerSet${capP}TestBtn`);
  const resEl = document.getElementById(`ownerSet${capP}TestRes`);
  const inpEl = document.getElementById(`ownerSet${capP}KeyInput`);
  const typedKey = String(inpEl?.value || "").trim();
  const payload = { provider: prov };
  if (typedKey && !_ownerVaultPendingClears[prov]) {
    if (typedKey.includes("•") || /\s/.test(typedKey)) {
      if (resEl) {
        resEl.textContent = "❌ Remove spaces/bullets or leave blank to test saved key.";
        resEl.style.color = "var(--danger-accent)";
        resEl.classList.remove("hidden");
      }
      return;
    }
    payload.candidate_key = typedKey;
  }
  if (prov === "azure") {
    const regVal = String(document.getElementById("ownerSetAzureRegionInput")?.value || "").trim();
    if (regVal) payload.azure_speech_region = regVal;
  } else if (prov === "cartesia") {
    const voiceVal = String(document.getElementById("ownerSetCartesiaVoiceInput")?.value || "").trim();
    if (voiceVal) payload.cartesia_default_voice_id = voiceVal;
  }
  if (btn) btn.disabled = true;
  if (resEl) {
    resEl.textContent = "Testing live endpoint (0 quota charged)…";
    resEl.style.color = "var(--studio-muted)";
    resEl.classList.remove("hidden");
  }
  try {
    const res = await fetch("/api/owner/settings/test-provider", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (resEl) {
      if (res.ok && data.ok) {
        resEl.textContent = `✅ ${data.detail || "Connected"}`;
        resEl.style.color = "var(--accent-tint-text)";
      } else {
        resEl.textContent = `❌ ${data.detail || `HTTP ${data.status_code || res.status}`}`;
        resEl.style.color = "var(--danger-accent)";
      }
      resEl.classList.remove("hidden");
    }
  } catch (err) {
    if (resEl) {
      resEl.textContent = `❌ ${err?.message || "Test request failed."}`;
      resEl.style.color = "var(--danger-accent)";
      resEl.classList.remove("hidden");
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function saveOwnerSettings() {
  const saveBtn = document.getElementById("ownerSetSaveBtn");
  const gInp = document.getElementById("ownerSetGoogleKeyInput");
  const azInp = document.getElementById("ownerSetAzureKeyInput");
  const carInp = document.getElementById("ownerSetCartesiaKeyInput");

  const gRaw = String(gInp?.value || "").trim();
  const azRaw = String(azInp?.value || "").trim();
  const carRaw = String(carInp?.value || "").trim();

  for (const [label, val] of [["Google Key", gRaw], ["Azure Key", azRaw], ["Cartesia Key", carRaw]]) {
    if (val && (val.includes("•") || /\s/.test(val))) {
      _setOwnerSettingsStatus(`${label}: remove spaces/bullets or leave blank to keep existing.`, true);
      return;
    }
  }

  const gCap = Number(document.getElementById("ownerSetGoogleCapInput")?.value || 900000);
  const azCap = Number(document.getElementById("ownerSetAzureCapInput")?.value || 450000);
  const carCap = Number(document.getElementById("ownerSetCartesiaCapInput")?.value || 15000);
  if (
    !Number.isInteger(gCap) || gCap < 0 || gCap > 50000000 ||
    !Number.isInteger(azCap) || azCap < 0 || azCap > 50000000 ||
    !Number.isInteger(carCap) || carCap < 0 || carCap > 50000000
  ) {
    _setOwnerSettingsStatus("Quota caps must be integers between 0 and 50,000,000.", true);
    return;
  }

  const payload = {
    azure_speech_region: String(document.getElementById("ownerSetAzureRegionInput")?.value || "").trim(),
    cartesia_default_voice_id: String(document.getElementById("ownerSetCartesiaVoiceInput")?.value || "").trim(),
    google_monthly_char_cap: gCap,
    azure_monthly_char_cap: azCap,
    cartesia_monthly_char_cap: carCap,
    clear_google_key: Boolean(_ownerVaultPendingClears.google),
    clear_azure_key: Boolean(_ownerVaultPendingClears.azure),
    clear_cartesia_key: Boolean(_ownerVaultPendingClears.cartesia),
  };
  if (gRaw) payload.google_api_key = gRaw;
  if (azRaw) payload.azure_speech_key = azRaw;
  if (carRaw) payload.cartesia_api_key = carRaw;

  if (saveBtn) saveBtn.disabled = true;
  _setOwnerSettingsStatus("Encrypting and saving to cloud vault…");
  try {
    const res = await fetch("/api/owner/settings", {
      method: "PUT",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Save failed.");

    if (gInp) gInp.value = "";
    if (azInp) azInp.value = "";
    if (carInp) carInp.value = "";
    _ownerVaultPendingClears.google = false;
    _ownerVaultPendingClears.azure = false;
    _ownerVaultPendingClears.cartesia = false;

    _applyOwnerSettingsView(data);
    refreshOwnerQuotaStatus();
    _setOwnerSettingsStatus("Saved & activated immediately (no redeploy needed)", false, true);
    showFavToast("Saved & activated immediately (no redeploy needed)", true);
  } catch (err) {
    _setOwnerSettingsStatus(err?.message || "Failed saving owner settings.", true);
  } finally {
    if (saveBtn) saveBtn.disabled = false;
  }
}

document.addEventListener("mehfil:authchange", (e) => {
  syncOwnerControlsVisibility(e?.detail || null);
  loadStudioVoicesCatalog({ preserveChoice: true });
});

document.addEventListener("mehfil:voicechange", () => {
  if (_mehfilStudioCatalog.loaded && typeof populateStudioVoiceSelect === "function") {
    populateStudioVoiceSelect();
  }
});

document.addEventListener("DOMContentLoaded", () => {
  setContentFormatMode(_loadPersistedContentFormatMode(), { persist: true });
  onSoundscapeChange();
  syncOwnerControlsVisibility(window.MehfilAuthState || null);
  syncEngineModeUI();
  loadStudioVoicesCatalog({ preserveChoice: true });
  refreshPacingPresets();
  renderStudioPaceBiasButtons();
  renderPoemOverridesStatus();
  const paceToggleWrap = document.getElementById("studioPaceBiasToggle");
  if (paceToggleWrap) {
    paceToggleWrap.addEventListener("keydown", (evt) => {
      const radios = [...paceToggleWrap.querySelectorAll('[role="radio"]')];
      const idx = radios.indexOf(evt.target);
      if (idx === -1) return;
      let nextIdx = -1;
      if (evt.key === "ArrowRight" || evt.key === "ArrowDown") nextIdx = (idx + 1) % radios.length;
      else if (evt.key === "ArrowLeft" || evt.key === "ArrowUp") nextIdx = (idx - 1 + radios.length) % radios.length;
      else if (evt.key === "Home") nextIdx = 0;
      else if (evt.key === "End") nextIdx = radios.length - 1;
      if (nextIdx >= 0) {
        evt.preventDefault();
        const nextBtn = radios[nextIdx];
        setStudioPaceBias(nextBtn.getAttribute("data-pace") || "poetic");
        nextBtn.focus();
      }
    });
  }
  const engineToggleWrap = document.getElementById("engineModeToggle");
  if (engineToggleWrap) {
    engineToggleWrap.addEventListener("keydown", (evt) => {
      const radios = [...engineToggleWrap.querySelectorAll('[role="radio"]')];
      const idx = radios.indexOf(evt.target);
      if (idx === -1) return;
      let nextIdx = -1;
      if (evt.key === "ArrowRight" || evt.key === "ArrowDown") nextIdx = (idx + 1) % radios.length;
      else if (evt.key === "ArrowLeft" || evt.key === "ArrowUp") nextIdx = (idx - 1 + radios.length) % radios.length;
      else if (evt.key === "Home") nextIdx = 0;
      else if (evt.key === "End") nextIdx = radios.length - 1;
      if (nextIdx >= 0) {
        evt.preventDefault();
        const nextBtn = radios[nextIdx];
        if (!nextBtn.disabled) {
          setEngineMode(nextBtn.getAttribute("data-engine-mode") || "manual");
          nextBtn.focus();
        }
      }
    });
  }
  const modeWrap = document.getElementById("contentModeToggle");
  if (modeWrap) {
    modeWrap.addEventListener("keydown", (evt) => {
      const radios = [...modeWrap.querySelectorAll('[role="radio"]')];
      const idx = radios.indexOf(evt.target);
      if (idx === -1) return;
      let nextIdx = -1;
      if (evt.key === "ArrowRight" || evt.key === "ArrowDown") nextIdx = (idx + 1) % radios.length;
      else if (evt.key === "ArrowLeft" || evt.key === "ArrowUp") nextIdx = (idx - 1 + radios.length) % radios.length;
      else if (evt.key === "Home") nextIdx = 0;
      else if (evt.key === "End") nextIdx = radios.length - 1;
      if (nextIdx >= 0) {
        evt.preventDefault();
        const nextBtn = radios[nextIdx];
        setContentFormatMode(nextBtn.getAttribute("data-mode") || nextBtn.getAttribute("data-content-mode") || "poem");
        nextBtn.focus();
      }
    });
  }
  const genderWrap = document.getElementById("studioGenderFilter");
  if (genderWrap) {
    genderWrap.addEventListener("keydown", (evt) => {
      const radios = [...genderWrap.querySelectorAll('[role="radio"]')];
      const idx = radios.indexOf(evt.target);
      if (idx === -1) return;
      let nextIdx = -1;
      if (evt.key === "ArrowRight" || evt.key === "ArrowDown") nextIdx = (idx + 1) % radios.length;
      else if (evt.key === "ArrowLeft" || evt.key === "ArrowUp") nextIdx = (idx - 1 + radios.length) % radios.length;
      else if (evt.key === "Home") nextIdx = 0;
      else if (evt.key === "End") nextIdx = radios.length - 1;
      if (nextIdx >= 0) {
        evt.preventDefault();
        const nextBtn = radios[nextIdx];
        setStudioGenderFilter(nextBtn.getAttribute("data-gender") || "all");
        nextBtn.focus();
      }
    });
  }
  const gSaveBtn = document.getElementById("ownerScopeGlobalBtn");
  const pSaveBtn = document.getElementById("ownerScopePoemBtn");
  if (!gSaveBtn || !pSaveBtn) {
    console.warn("Word Fixer save buttons missing from DOM");
  } else {
    if (!gSaveBtn.getAttribute("onclick")) gSaveBtn.addEventListener("click", () => saveOwnerDictionaryFix("global"));
    if (!pSaveBtn.getAttribute("onclick")) pSaveBtn.addEventListener("click", () => saveOwnerDictionaryFix("poem"));
  }
  const dlg = document.getElementById("ownerPronTrainerDialog");
  if (dlg) {
    dlg.addEventListener("close", () => {
      if (_ownerTrainerCloseTimer) {
        clearTimeout(_ownerTrainerCloseTimer);
        _ownerTrainerCloseTimer = null;
      }
      _cleanupOwnerTrainerAsync();
    });
  }
  const sDlg = document.getElementById("ownerSettingsDialog");
  if (sDlg) {
    sDlg.addEventListener("close", () => {
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("owner-settings");
    });
  }
  const cartEl = document.getElementById("ownerCartesiaAudio");
  const liveEl = document.getElementById("ownerLiveTestAudio");
  if (cartEl) {
    cartEl.addEventListener("play", () => {
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("owner-cartesia");
    });
  }
  if (liveEl) {
    liveEl.addEventListener("play", () => {
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("owner-live");
    });
  }
  document.addEventListener("click", (evt) => {
    const pop = document.getElementById("ownerQuotaPopover");
    const btn = document.getElementById("ownerEngineStatusBtn");
    if (pop && !pop.classList.contains("hidden") && btn && !pop.contains(evt.target) && !btn.contains(evt.target)) {
      pop.classList.add("hidden");
      btn.setAttribute("aria-expanded", "false");
    }
  });
  window.addEventListener("mehfil:post-asset-updated", () => {
    syncWizardStep2Preview();
    syncStudioWizardUi();
  });
  document.addEventListener("mehfil:audio-ready", () => {
    syncStudioWizardUi();
  });
  syncStudioWizardUi();
});

// Explicit window exports for HTML inline attributes and template handlers
Object.assign(window, {
  setPauseScale,
  onPitchSliderInput,
  onSpeedSliderInput,
  applyRecommendedTempo,
  onAutoMatchTempoToggle,
  hideFavToast,
  refreshVoiceRegistry,
  onQuickVoiceDropdownChange,
  toggleFavVoice,
  setVoiceGenderFilter,
  setVoiceLangFilter,
  toggleVoiceMyPicksFilter,
  resetVoiceFilters,
  onVoiceSearch,
  toggleFavBgm,
  toggleSoundscapeFavFilter,
  selectSoundscape,
  previewSoundscape,
  setHinglishReciteTarget,
  onConvertedScriptEdit,
  clearInput,
  onComposerMiniPlayClick,
  onSeekComposerMiniAudio,
  onSeekAudio,
  saveExtractedPacingPreset,
  polishWithChirp3Hd,
  sampleRecitation,
  cancelActiveSynthesis,
  seekMainAudioBy,
  stopMainAudio,
  restartMainAudio,
  seekQuickSampleBy,
  onSeekQuickSample,
  toggleQuickSample,
  restartQuickSample,
  setStudioWizardStep,
  skipAudioForVisualOnly,
  syncStudioWizardUi,
  openAddVoiceDialog,
  closeAddVoiceDialog,
  closeFavoritesDialog,
  dismissFavoritesReplacePrompt,
  openSaveCurrentFavoriteFlow,
  updateFavoriteSlot,
  startRenameFavoriteSlot,
  cancelRenameFavoriteSlot,
  commitRenameFavoriteSlot,
  applyFavoriteSlot,
  removeFavoriteSlot,
  resetControlsFromFavorites,
  clearAllFavorites,
  onPoetHandleChanged,
  toggleOwnerQuotaPopover,
  downloadOwnerDictTemplate,
  uploadOwnerCustomDictionaryFile,
  markOwnerVaultKeyClear,
  testOwnerSettingsProvider,
  saveOwnerSettings,
  openRecitationModal,
  closeRecitationModal,
});
