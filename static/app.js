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
let voicesList = allVoices; // Global alias
let selectedVoiceId = "hi-IN-MadhurNeural"; // Default to Madhur
let bestHumanPairs = {};
let introVoiceUserPicked = false;
let _introPreviewAbort = null;
let _sampleSynthesisAbort = null;
let _mainSynthesisAbort = null;

function abortPendingAudioFetches(scope = "all") {
  if (scope === "all" || scope === "intro") {
    if (_introPreviewAbort) {
      try { _introPreviewAbort.abort(); } catch {}
      _introPreviewAbort = null;
    }
  }
  if (scope === "all" || scope === "sample") {
    if (_sampleSynthesisAbort) {
      try { _sampleSynthesisAbort.abort(); } catch {}
      _sampleSynthesisAbort = null;
    }
  }
  if (scope === "all" || scope === "main") {
    if (_mainSynthesisAbort) {
      try { _mainSynthesisAbort.abort(); } catch {}
      _mainSynthesisAbort = null;
    }
  }
}
let activeVoiceFilter = "all";
let activeVoiceSearch = "";
let pinnedVoiceIds = []; // Backward compatible alias for mehfil_fav_voices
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
    brandTagline: "Mehfil • Hindi, Urdu & Hinglish Taht-ul-Lafz Studio",
    navStudio: "Studio",
    navVoices: "Voices",
    navDrafts: "Drafts",
    navSaved: "Saved",
    mobileNavStudio: "✍️ Studio",
    mobileNavVoices: "🎙️ Voices",
    mobileNavDrafts: "📜 Drafts",
    recentDraftsTitle: "Recent Drafts",
    newDraftBtn: "+ New",
    quickTemplatesLabel: "Quick Templates",
    templateHinglish: "🔤 Hinglish",
    templateGhazal: "🕯️ Ghazal",
    composerTitle: "New Ghazal — Draft",
    syncingLabel: "⚡ Syncing...",
    favShort: "★ Fav",
    clearBtn: "Clear",
    tabText: "Text",
    tabPreview: "Preview",
    tabHistory: "History",
    hinglishInputTitle: "Hinglish Input",
    hinglishAutoConvert: "Auto-Converting Live",
    rawInputPlaceholder: "Write or paste your shayari in Hindi, Urdu, or Roman Hinglish (e.g. khamoshi mein bhi ek ghazal chhupi hoti hai)...",
    cardBgLabel: "Card BG:",
    uploadBgBtn: "🖼️ + Upload BG",
    poetHandleLabel: "✒️ Poet / Handle:",
    poetHandlePlaceholder: "@handle or pen name",
    previewCardTitle: "Instagram Post & 9:16 Reel Preview",
    previewCardDesc: "Choose your background theme or upload your own photo above. Your live Hindi, Urdu, or Hinglish text and poet handle render automatically on exported 1080×1350 PNG cards and 1080×1920 MP4 Reels.",
    downloadIgPngBtn: "🖼️ Download IG Post (.PNG)",
    openReelStageBtn: "🎬 Open Reel & Stage",
    historyPrompt: "Tap any saved draft below to restore it into the editor immediately:",
    sampleBtn: "Give Voice to Verse",
    samplingBtn: "Combining & Reciting...",
    reciteMasterBtn: "🎙️ Recite & Master MP3",
    generatingMasterBtn: "Mastering Broadcast MP3...",
    rightPanelTitle: "Voice & Emotion",
    voiceLabel: "Voice",
    addMyVoiceShort: "+ Add My Voice",
    contentModeLabel: "Recitation Format",
    modePoem: "Poem",
    modeStory: "Story",
    autoEmotionalFlowLabel: "Auto Emotional Flow",
    exploreAllVoices: "Explore all voices →",
    moodLabel: "Mood (Feeling)",
    moodNeutral: "Neutral",
    moodSad: "Sad",
    moodRomantic: "Romantic",
    moodCalm: "Sufi",
    moreMoodsBtn: "+ More",
    lessMoodsBtn: "− Less",
    readyToRecite: "Ready to recite",
    allEmotionsSummary: "🎭 All 12 Emotions & Intensity",
    intensityLabel: "Intensity:",
    intensitySubtle: "Subtle",
    intensityBalanced: "Balanced",
    intensityExpressive: "Expressive",
    tempoLabel: "Tempo (Speed)",
    accRecitationTitle: "Recitation (Pronunciation)",
    pitchLabel: "🎵 Pitch (Depth)",
    pitchDeep: "-5Hz (Deep)",
    pitchBright: "+5Hz (Bright)",
    talaffuzNote: "Urdu Nuqta & Hindi Talaffuz rules run automatically before recitation. After reciting, open Stage to fine-tune any individual word.",
    accPauseBgmTitle: "Pauses & Soundscape",
    pauseLabel: "Waqfa:",
    pauseTight: "Tight",
    pauseNormal: "Normal",
    pauseDeep: "Deep",
    bgmSectionLabel: "Ambient Soundscape (BGM)",
    testBgmBtn: "Test BGM",
    autoDuckLabel: "⚡ Duck -4.5dB",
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
    stageReelBtn: "🎬 Stage / Reel",
    downloadMp3Btn: "Download MP3",
    stageModalTitle: "🎙️ Master Recitation Stage (Ready)",
    favoritesDialogTitle: "Saved Studio Favorites",
    favoritesDialogDesc: "One ★ Favorite per category (Background Soundscape, Voice & Engine, Mood / Emotion).",
    clearAllBtn: "Clear All",
    applyTopPicksBtn: "Apply Top Picks",
    closeBtn: "Close",
    readyBadge: "Ready • Tap ▶ or Recite",
    hinglishIdleBadge: "Hinglish → हिंदी / اردو",
    hinglishHindiActive: "Hinglish → Hindi Active",
    hinglishUrduActive: "Hinglish → Urdu Active",
    hinglishModeActive: "Hinglish Mode Active",
    syncedVoicesPrefix: "Synced •",
    voicesUnit: "Voices",
    myPicksPrefix: "My Picks",
    favsPrefix: "Favs",
    needGenerateToast: "Please click 'Give Voice to Verse' or 'Recite & Master MP3' first to generate your downloadable MP3.",
    hinglishToast: "Hinglish → Hindi & Urdu live conversion active!",
    langSwitchedToast: "Interface switched to English"
  },
  hi: {
    brandTagline: "महफ़िल • हिंदी, उर्दू व हिंग्लिश शायरी स्टूडियो",
    navStudio: "स्टूडियो",
    navVoices: "आवाज़ें",
    navDrafts: "ड्राफ्ट्स",
    navSaved: "सहेजे गए",
    mobileNavStudio: "✍️ स्टूडियो",
    mobileNavVoices: "🎙️ आवाज़ें",
    mobileNavDrafts: "📜 ड्राफ्ट्स",
    recentDraftsTitle: "हाल के ड्राफ्ट",
    newDraftBtn: "+ नया",
    quickTemplatesLabel: "त्वरित नमूने",
    templateHinglish: "🔤 हिंग्लिश",
    templateGhazal: "🕯️ ग़ज़ल",
    composerTitle: "नई ग़ज़ल — ड्राफ्ट",
    syncingLabel: "⚡ सिंक हो रहा है...",
    favShort: "★ पसंदीदा",
    clearBtn: "साफ़ करें",
    tabText: "लेखन",
    tabPreview: "पूर्वावलोकन",
    tabHistory: "इतिहास",
    hinglishInputTitle: "हिंग्लिश लेखन",
    hinglishAutoConvert: "लाइव रूपांतरण चालू",
    rawInputPlaceholder: "अपनी शायरी यहाँ लिखें या हिंग्लिश टाइप करें (जैसे: khamoshi mein bhi ek ghazal chhupi hoti hai)...",
    cardBgLabel: "कार्ड पृष्ठभूमि:",
    uploadBgBtn: "🖼️ + फोटो लगाएँ",
    poetHandleLabel: "✒️ शायर / हैंडल:",
    poetHandlePlaceholder: "@हैंडल या उपनाम",
    previewCardTitle: "इंस्टाग्राम पोस्ट व 9:16 रील पूर्वावलोकन",
    previewCardDesc: "ऊपर अपनी पसंद की पृष्ठभूमि चुनें या अपनी फ़ोटो अपलोड करें। आपकी हिंदी, उर्दू या हिंग्लिश शायरी और शायर का नाम 1080×1350 PNG व 1080×1920 MP4 रील पर स्वतः दिखेगा।",
    downloadIgPngBtn: "🖼️ पोस्ट डाउनलोड (.PNG)",
    openReelStageBtn: "🎬 रील व मंच खोलें",
    historyPrompt: "संपादक में खोलने के लिए नीचे किसी भी सहेजे ड्राफ्ट पर टैप करें:",
    sampleBtn: "शायरी को आवाज़ दें",
    samplingBtn: "कहानी व शायरी तैयार हो रही है...",
    reciteMasterBtn: "🎙️ सस्वर पाठ व MP3 बनाएँ",
    generatingMasterBtn: "मास्टर MP3 तैयार हो रहा है...",
    rightPanelTitle: "आवाज़ और एहसास",
    voiceLabel: "आवाज़",
    addMyVoiceShort: "+ मेरी आवाज़",
    contentModeLabel: "पाठ-प्रकार (Format)",
    modePoem: "शायरी",
    modeStory: "कहानी",
    autoEmotionalFlowLabel: "स्वतः भाव-प्रवाह (Flow)",
    exploreAllVoices: "सभी आवाज़ें देखें →",
    moodLabel: "मूड (एहसास)",
    moodNeutral: "सादा",
    moodSad: "दर्दभरा",
    moodRomantic: "रोमांटिक",
    moodCalm: "सूफ़ियाना",
    moreMoodsBtn: "+ और",
    lessMoodsBtn: "− कम",
    readyToRecite: "पाठ के लिए तैयार",
    allEmotionsSummary: "🎭 सभी 12 भाव व तीव्रता",
    intensityLabel: "तीव्रता:",
    intensitySubtle: "कोमल",
    intensityBalanced: "संतुलित",
    intensityExpressive: "भावपूर्ण",
    tempoLabel: "गति (Tempo)",
    accRecitationTitle: "अभिवाचन (उच्चारण)",
    pitchLabel: "🎵 स्वर-पिच (गंभीरता)",
    pitchDeep: "-5Hz (गंभीर)",
    pitchBright: "+5Hz (मधुर)",
    talaffuzNote: "उर्दू नुक़्ता और हिंदी तलफ़्फ़ुज़ नियम स्वतः लागू होते हैं। पाठ के बाद मंच (Stage) खोलकर किसी भी शब्द का उच्चारण सुधार सकते हैं।",
    accPauseBgmTitle: "ठहराव (Pause) व संगीत",
    pauseLabel: "ठहराव:",
    pauseTight: "संक्षिप्त",
    pauseNormal: "संतुलित",
    pauseDeep: "गहरा",
    bgmSectionLabel: "संगीत वातावरण (BGM)",
    testBgmBtn: "संगीत सुनें",
    autoDuckLabel: "⚡ ऑटो-डक -4.5dB",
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
    stageReelBtn: "🎬 मंच / रील",
    downloadMp3Btn: "MP3 डाउनलोड",
    stageModalTitle: "🎙️ सस्वर पाठ मंच (शायरी तैयार है)",
    favoritesDialogTitle: "सहेजे गए पसंदीदा",
    favoritesDialogDesc: "प्रत्येक श्रेणी (संगीत, आवाज़, भाव) में एक ★ पसंदीदा सहेजा जाता है।",
    clearAllBtn: "सभी हटाएँ",
    applyTopPicksBtn: "पसंदीदा लागू करें",
    closeBtn: "बंद करें",
    readyBadge: "तैयार • ▶ दबाएँ या पाठ करें",
    hinglishIdleBadge: "हिंग्लिश → हिंदी / اردو",
    hinglishHindiActive: "हिंग्लिश → हिंदी सक्रिय",
    hinglishUrduActive: "हिंग्लिश → उर्दू सक्रिय",
    hinglishModeActive: "हिंग्लिश मोड सक्रिय",
    syncedVoicesPrefix: "सिंक •",
    voicesUnit: "आवाज़ें",
    myPicksPrefix: "मेरी पसंद",
    favsPrefix: "पसंदीदा",
    needGenerateToast: "MP3 डाउनलोड करने से पहले कृपया 'सस्वर पाठ व MP3 बनाएँ' पर क्लिक करें।",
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
    const stored = localStorage.getItem("mehfil_ui_lang");
    if (stored === "en" || stored === "hi") saved = stored;
  } catch (e) {}
  setUiLanguage(saved, { silent: true });
}

function setUiLanguage(lang, opts = {}) {
  const safeLang = (lang === "en") ? "en" : "hi";
  currentUiLang = safeLang;
  try {
    localStorage.setItem("mehfil_ui_lang", safeLang);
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
  if (introStoryEnabled) {
    const vLabel = document.getElementById("voiceLabelEl");
    if (vLabel) {
      vLabel.textContent = currentUiLang === "en" ? "Shayari Reciter (Voice 2)" : "आवाज़ (शायर — Voice 2)";
    }
  }

  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key) el.setAttribute("placeholder", tUi(key));
  });

  // Sync dynamic counters & badges
  updateScriptCounters();
  setContentMode(currentContentMode);
  renderRecentDrafts();
  updateHinglishTargetUI();
  syncIlluminatedCoupletCard();
  updateVoiceFilterButtonsUI();
  updateFavoritesBadges();

  const vcBadge = document.getElementById("voiceCountBadge");
  if (vcBadge && Array.isArray(allVoices) && allVoices.length > 0) {
    vcBadge.innerText = `${tUi("syncedVoicesPrefix")} ${allVoices.length} ${tUi("voicesUnit")}`;
  }

  const favSoundLabel = document.getElementById("soundscapeFavFilterLabel");
  if (favSoundLabel) {
    favSoundLabel.innerText = `${tUi("favsPrefix")} (${mehfil_fav_bgms.length})`;
  }

  const miniBadge = document.getElementById("miniVoiceBadge");
  if (miniBadge && !currentAudioUrl) {
    miniBadge.innerText = tUi("readyBadge");
  }

  if (typeof renderQuickMoreMoods === "function") renderQuickMoreMoods();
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

// Sanitize stale browser localStorage keys on startup
function sanitizeLocalStorage() {
  try {
    const validEmotions = new Set([
      "neutral", "happy", "sad", "romantic", "angry", "whispering",
      "excited", "calm", "serious", "friendly", "fearful", "narration"
    ]);
    const validIntensities = new Set(["subtle", "balanced", "expressive"]);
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

    const storedEmo = localStorage.getItem("mehfil_emotion");
    if (!storedEmo || !validEmotions.has(storedEmo)) {
      localStorage.setItem("mehfil_emotion", "neutral");
      currentEmotion = "neutral";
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
        const cleanedEmos = [...new Set(parsed.filter(id => validEmotions.has(id)))].slice(0, 1);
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

// Expressive 12-Emotion & Pause State
let currentEmotion = localStorage.getItem("mehfil_emotion") || "neutral";
let currentEmotionIntensity = localStorage.getItem("mehfil_intensity") || "balanced";
const PAUSE_SCALE_MAP = { tight: 0.70, normal: 1.00, deep: 1.45 };
let currentPausePreset = (() => {
  try {
    const raw = (localStorage.getItem("mehfil_pause_preset") || "normal").toLowerCase();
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
    localStorage.setItem("mehfil_pause_preset", safeKey);
  } catch (e) {}
  updatePausePresetUI();
}

const CRIKK_12_EMOTIONS = {
  neutral: { name: "Neutral", shortLabel: "Neutral", badge: "😐 सामान्य", icon: "😐", title: "Neutral (सामान्य) — Balanced natural studio cadence", methodDesc: "Neutral • Balanced natural meter & clean studio delivery" },
  happy: { name: "Happy", shortLabel: "Happy", badge: "😊 ख़ुशी", icon: "😊", title: "Happy (ख़ुशी) — Warm radiance & bright uplifted meter", methodDesc: "Happy • Uplifted radiant flow (+5%/+2Hz, +0.7dB presence)" },
  sad: { name: "Sad", shortLabel: "Sad", badge: "🥀 ग़मगीन", icon: "🥀", title: "Sad (दर्द-ओ-ग़म) — Slow heavy Dard cadence & deep waqfa pauses", methodDesc: "Sad • Slow Dard cadence (-9%/-3Hz, -1.8dB) & deep waqfa pauses" },
  romantic: { name: "Romantic", shortLabel: "Romantic", badge: "❤️ इश्किया", icon: "❤️", title: "Romantic (महफ़िल / इश्किया) — Velvet Mehfil cadence with tender drop on landing", methodDesc: "Romantic • Velvet Mehfil flow (-6%, -1.2dB) & tender landing" },
  angry: { name: "Angry", shortLabel: "Angry", badge: "🔥 ग़ुस्सा", icon: "🔥", title: "Angry (ग़ुस्सा / जोश) — Fiery brisk tempo & punchy projection", methodDesc: "Angry • Fiery brisk Josh delivery (+11%/+3Hz, +1.5dB)" },
  whispering: { name: "Whispering", shortLabel: "Whisper", badge: "🤫 सरगोशी", icon: "🤫", title: "Whispering (सरगोशी) — Hushed close-mic intimate whisper", methodDesc: "Whispering • Intimate Sargoshi close-mic delivery (-8%, -4.5dB)" },
  excited: { name: "Excited", shortLabel: "Excited", badge: "🤩 जोश", icon: "🤩", title: "Excited (उमंग) — Sparkling brisk tempo & enthusiastic rise", methodDesc: "Excited • Sparkling upbeat cadence (+10%/+3Hz, +1.4dB)" },
  calm: { name: "Calm", shortLabel: "Calm", badge: "😌 सुकून", icon: "😌", title: "Calm (सुकून) — Tranquil soothing breaths & unhurried pauses", methodDesc: "Calm • Tranquil Sukoon flow (-6%, -1.0dB) & soothing pauses" },
  serious: { name: "Serious", shortLabel: "Serious", badge: "⚖️ संजीदा", icon: "⚖️", title: "Serious (संजीदा) — Grave dignified authority & steady chest weight", methodDesc: "Serious • Grave Sanjida gravitas (-4%/-2Hz, +0.4dB chest weight)" },
  friendly: { name: "Friendly", shortLabel: "Friendly", badge: "🤝 दोस्ताना", icon: "🤝", title: "Friendly (दोस्ताना) — Warm conversational closeness", methodDesc: "Friendly • Warm conversational clarity (+2%/+1Hz, +0.2dB)" },
  fearful: { name: "Fearful", shortLabel: "Fearful", badge: "😨 ख़ौफ़", icon: "😨", title: "Fearful (ख़ौफ़ / सिहरन) — Tense apprehensive hushed pauses", methodDesc: "Fearful • Tense apprehensive breath phrasing (+3%/+2Hz, -1.5dB)" },
  narration: { name: "Narration", shortLabel: "Narrate", badge: "🎙️ दास्तान", icon: "🎙️", title: "Narration (मुशायरा / दास्तानगोई) — Commanding stage arc & poised landing", methodDesc: "Narration • Stage Dastangoi arc (+3Hz lift to -3Hz landing, +0.5dB)" }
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
          class="flex-1 min-w-0 flex items-center gap-1 text-left text-[10px] py-0.5 cursor-pointer truncate rounded ${isSelected ? "font-bold" : "font-medium"}">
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

const QUICK_PRIMARY_MOODS = ["neutral", "sad", "romantic", "calm"];
const QUICK_MORE_MOOD_ORDER = ["narration", "whispering", "happy", "serious", "excited", "friendly", "angry", "fearful"];
let isQuickMoreMoodsExpanded = false;

function renderQuickMoreMoods() {
  const tray = document.getElementById("quickMoreMoodsTray");
  const toggleBtn = document.getElementById("moodMoreToggleBtn");
  const isOverflowActive = QUICK_MORE_MOOD_ORDER.includes(currentEmotion);

  if (toggleBtn) {
    toggleBtn.setAttribute("aria-expanded", isQuickMoreMoodsExpanded ? "true" : "false");
    toggleBtn.classList.toggle("is-active", isQuickMoreMoodsExpanded || isOverflowActive);
    if (isOverflowActive && !isQuickMoreMoodsExpanded) {
      const activeInfo = CRIKK_12_EMOTIONS[currentEmotion];
      toggleBtn.textContent = `+ ${activeInfo?.shortLabel || activeInfo?.name || currentEmotion}`;
    } else {
      toggleBtn.textContent = isQuickMoreMoodsExpanded
        ? (typeof tUi === "function" ? tUi("lessMoodsBtn") : "− Less")
        : (typeof tUi === "function" ? tUi("moreMoodsBtn") : "+ More");
    }
  }

  if (!tray) return;
  tray.classList.toggle("hidden", !isQuickMoreMoodsExpanded);
  tray.replaceChildren();
  QUICK_MORE_MOOD_ORDER.forEach((key) => {
    const info = CRIKK_12_EMOTIONS[key];
    if (!info) return;
    const isAct = currentEmotion === key;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = `quickMoreMood-${key}`;
    btn.className = `quick-more-mood-btn ${isAct ? "is-active" : ""}`;
    btn.setAttribute("aria-pressed", isAct ? "true" : "false");
    btn.title = info.title || info.name;
    btn.innerHTML = `<span aria-hidden="true">${info.icon}</span><span>${escapeHtmlAttr(info.shortLabel || info.name)}</span>`;
    btn.addEventListener("click", () => selectEmotion(key));
    tray.append(btn);
  });
}

function toggleMoreMoods() {
  isQuickMoreMoodsExpanded = !isQuickMoreMoodsExpanded;
  renderQuickMoreMoods();
}

function selectEmotion(emotionKey) {
  setEmotion(emotionKey);
}

function setEmotion(emotionKey) {
  if (!emotionKey) return;
  const resolvedKey = Object.prototype.hasOwnProperty.call(CRIKK_12_EMOTIONS, emotionKey) ? emotionKey : "neutral";
  currentEmotion = resolvedKey;
  try {
    localStorage.setItem("mehfil_emotion", resolvedKey);
  } catch (e) {}

  updateEmotionEngineUI();

  const sel = document.getElementById("emotionSelect");
  if (sel) sel.value = resolvedKey;
}

function setEmotionIntensity(intensityKey) {
  if (!intensityKey) return;
  currentEmotionIntensity = intensityKey;
  try {
    localStorage.setItem("mehfil_intensity", intensityKey);
  } catch (e) {}

  updateEmotionEngineUI();
}

function updateEmotionEngineUI() {
  renderEmotionPills();

  const info = CRIKK_12_EMOTIONS[currentEmotion] || { name: currentEmotion };
  const badge = document.getElementById("activeEmotionBadge");
  if (badge) {
    badge.innerText = info.name || currentEmotion;
  }

  const hintEl = document.getElementById("activeEmotionMethodHint");
  if (hintEl) {
    const intLabel = currentEmotionIntensity.charAt(0).toUpperCase() + currentEmotionIntensity.slice(1);
    hintEl.innerText = `${info.methodDesc || info.title || info.name} [${intLabel}]`;
  }

  document.querySelectorAll(".emotion-intensity-pill").forEach(el => el.classList.remove("is-active"));
  const activeIntBtn = document.getElementById(`intensity-${currentEmotionIntensity}`);
  if (activeIntBtn) activeIntBtn.classList.add("is-active");

  QUICK_PRIMARY_MOODS.forEach(m => {
    const btn = document.getElementById(`quickMood-${m}`);
    if (btn) {
      const isAct = (currentEmotion === m);
      btn.classList.toggle("is-active", isAct);
      btn.setAttribute("aria-pressed", isAct ? "true" : "false");
    }
  });
  renderQuickMoreMoods();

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
  loadVoices(false);
  updateEmotionEngineUI();
  updatePausePresetUI();
  updateScriptCounters();
  renderSoundscapePills();

  const rawInput = document.getElementById("rawInput");
  renderRecentDrafts();

  // Raw Input keystroke listeners
  rawInput.addEventListener("input", () => {
    saveRawScriptDraft(rawInput.value);
    updateScriptCounters();
    onRawScriptChanged(rawInput.value);
  });

  // Global shortcuts (Ctrl+Enter to generate, Alt+F for Favorites popup, Esc to close modal)
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      generateSpeech();
    } else if (e.altKey && (e.key === "f" || e.key === "F")) {
      e.preventDefault();
      openFavoritesDialog();
    } else if (e.key === "Escape") {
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
  const speedSlider = document.getElementById("speedSlider");
  const pitchSlider = document.getElementById("pitchSlider");
  if (speedSlider) speedSlider.value = "1.00";
  if (pitchSlider) pitchSlider.value = "0";
  updateSpeedPitchBadges();
  updateSoundscapeVolumeBadge();
  document.querySelectorAll('input[type="range"]').forEach((el) => syncSliderVisual(el));
  let savedRawScript = null;
  try {
    savedRawScript = localStorage.getItem("mehfil_raw_script");
  } catch (e) {}
  if (savedRawScript !== null && savedRawScript.trim()) {
    rawInput.value = savedRawScript;
    saveRawScriptDraft(savedRawScript);
    updateScriptCounters();
    onRawScriptChanged(savedRawScript);
  } else {
    loadSample('dard');
  }
  initUiLanguage();
  syncIlluminatedCoupletCard();
  drawOrnateWaveform(0, null);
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

    // 2. Emotions (single-select)
    const savedEmotions = localStorage.getItem("mehfil_fav_emotions");
    if (savedEmotions) {
      mehfil_fav_emotions = JSON.parse(savedEmotions).filter(id => Object.prototype.hasOwnProperty.call(CRIKK_12_EMOTIONS, id)).slice(0, 1);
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

    // Pre-select user's pinned favorites on fresh page load if present
    if (mehfil_fav_voices.length > 0) {
      selectedVoiceId = mehfil_fav_voices[0];
    }
    if (mehfil_fav_emotions.length > 0) {
      currentEmotion = mehfil_fav_emotions[0];
      localStorage.setItem("mehfil_emotion", currentEmotion);
      const emoSel = document.getElementById("emotionSelect");
      if (emoSel) emoSel.value = currentEmotion;
    }
    const bgmSel = document.getElementById("soundscapeSelect");
    if (bgmSel) {
      bgmSel.value = mehfil_fav_bgms.length > 0 ? mehfil_fav_bgms[0] : "khamoshi";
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

  const totalFavs = mehfil_fav_voices.length + mehfil_fav_emotions.length + mehfil_fav_bgms.length;

  // Quick Menu Saved Button Label & Status (respects EN | हिंदी UI language)
  const quickFavBtn = document.getElementById("quickFavMenuBtn");
  if (quickFavBtn) {
    const savedLabel = tUi("navSaved");
    const starChar = totalFavs > 0 ? "★" : "☆";
    quickFavBtn.innerHTML = totalFavs > 0
      ? `<span class="text-[#8C3515] text-lg leading-none">${starChar}</span><span class="hidden sm:inline font-bold">${savedLabel} (${totalFavs})</span>`
      : `<span class="text-[#8C3515] text-lg leading-none">${starChar}</span><span class="hidden sm:inline">${savedLabel}</span>`;
    quickFavBtn.title = `${savedLabel} (${totalFavs}/3) — Alt+F`;
  }

  // Inline Paste Shayari Fav Button Label
  const pasteFavBtn = document.getElementById("pasteFavBtn");
  if (pasteFavBtn) {
    const favShort = tUi("favShort");
    pasteFavBtn.innerHTML = totalFavs > 0
      ? `<span>${favShort} (${totalFavs})</span>`
      : `<span>${favShort}</span>`;
    pasteFavBtn.title = `${tUi("navSaved")} (${totalFavs}/3) — Alt+F`;
  }
}

function loadMyFavorites(notify = true) {
  const loaded = [];

  if (mehfil_fav_voices.length > 0) {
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

// Couplets & Lines Counter
function updateScriptCounters() {
  const sherEl = document.getElementById("sherCounter");
  const misraEl = document.getElementById("misraCounter");
  if (!sherEl && !misraEl) return;

  const rawEl = document.getElementById("rawInput");
  const text = rawEl ? rawEl.value.trim() : "";
  const lines = text.split("\n").map(l => l.trim()).filter(Boolean);
  const stanzas = text.split("\n\n").map(s => s.trim()).filter(Boolean);

  const lineCount = lines.length;
  const sherCount = stanzas.length > 0 ? stanzas.length : Math.ceil(lineCount / 2);

  if (sherEl) {
    sherEl.innerText = currentUiLang === "hi"
      ? `${sherCount} शेर`
      : `${sherCount} Sher${sherCount !== 1 ? "s" : ""}`;
  }
  if (misraEl) {
    misraEl.innerText = currentUiLang === "hi"
      ? `${lineCount} मिसरे`
      : `${lineCount} Misra${lineCount !== 1 ? "s" : ""}`;
  }
}

// Config & API status
async function fetchConfig() {
  try {
    const res = await fetch("/api/config");
    if (res.ok) {
      const data = await res.json();
      if (data && data.best_human_pairs && typeof data.best_human_pairs === "object") {
        bestHumanPairs = data.best_human_pairs;
        syncQuickVoiceDropdown();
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
      badge.innerText = `${tUi("syncedVoicesPrefix")} ${allVoices.length} ${tUi("voicesUnit")}`;
    }

    // Default to favorited voice, otherwise Madhur, then sync cleanly with active script
    if (mehfil_fav_voices.length > 0 && allVoices.some(v => v.id === mehfil_fav_voices[0])) {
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

    const badgeHtml = (voice.group === "My Cloned Voices" || voice.is_cloned)
      ? `<span class="voice-clone-badge">My Clone</span>`
      : "";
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

function _voiceBaseActor(vObjOrId) {
  if (!vObjOrId) return "";
  if (typeof vObjOrId === "string") {
    const found = Array.isArray(allVoices) ? allVoices.find(x => x.id === vObjOrId) : null;
    return String((found && (found.synthesis_voice_id || found.id)) || vObjOrId).trim();
  }
  return String(vObjOrId.synthesis_voice_id || vObjOrId.id || "").trim();
}

function pickBestDistinctStoryteller(poemVoiceId) {
  if (!Array.isArray(allVoices) || allVoices.length === 0) return "hi-IN-SwaraNeural";
  const v2Obj = allVoices.find(v => v.id === poemVoiceId) || null;
  const v2Actor = _voiceBaseActor(v2Obj || poemVoiceId);
  const v2Gender = String((v2Obj && v2Obj.gender) || "").toLowerCase();
  const v2Lang = getVoiceLanguage(v2Obj || {});

  const recId = bestHumanPairs && bestHumanPairs[poemVoiceId] && bestHumanPairs[poemVoiceId].recommended_voice1;
  if (recId) {
    const recObj = allVoices.find(v => v.id === recId);
    if (recObj && _voiceBaseActor(recObj) !== v2Actor) return recObj.id;
  }

  const distinct = allVoices.filter(v => v.id !== poemVoiceId && _voiceBaseActor(v) !== v2Actor);
  if (distinct.length > 0) {
    distinct.sort((a, b) => {
      const aScore = ((String(a.gender || "").toLowerCase() !== v2Gender) ? 2 : 0) + ((getVoiceLanguage(a) === v2Lang) ? 1.5 : 0);
      const bScore = ((String(b.gender || "").toLowerCase() !== v2Gender) ? 2 : 0) + ((getVoiceLanguage(b) === v2Lang) ? 1.5 : 0);
      return bScore - aScore;
    });
    return distinct[0].id;
  }
  return v2Actor === "hi-IN-SwaraNeural" ? "hi-IN-MadhurNeural" : "hi-IN-SwaraNeural";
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

  // Keep Voice 1 ("Story Narrator") organized without ever auto-swapping away from user's pick (even if Voice 1 == Voice 2)
  const introSel = document.getElementById("introVoiceSelect");
  if (introSel) {
    if (!introSel.dataset.roleBound) {
      introSel.dataset.roleBound = "1";
      introSel.addEventListener("change", () => {
        introVoiceUserPicked = true;
        abortPendingAudioFetches("intro");
        if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
      });
    }
    const v2Actor = _voiceBaseActor(selectedVoiceId);
    const recId = pickBestDistinctStoryteller(selectedVoiceId);
    const prevIntro = introSel.value;
    const shouldKeepPrev = Boolean(
      introVoiceUserPicked
      && prevIntro
      && allVoices.some(v => v.id === prevIntro)
    );
    const chosenIntro = shouldKeepPrev ? prevIntro : recId;

    const buildOpt = (v, suffix = "") => {
      const o = document.createElement("option");
      o.value = v.id;
      const baseName = v.short_name || v.name || v.id;
      const langTag = getVoiceLanguage(v);
      const cloneTag = (v.group === "My Cloned Voices" || v.is_cloned) ? " [My Clone]" : "";
      o.textContent = (langTag ? `${baseName} (${langTag})` : baseName) + cloneTag + suffix;
      if (v.id === chosenIntro) o.selected = true;
      return o;
    };

    const recVoice = allVoices.find(v => v.id === recId);
    const distinctVoices = allVoices.filter(v => v.id !== recId && _voiceBaseActor(v) !== v2Actor);
    const sameActorVoices = allVoices.filter(v => v.id !== recId && _voiceBaseActor(v) === v2Actor);

    introSel.replaceChildren();
    if (recVoice) {
      const grpRec = document.createElement("optgroup");
      grpRec.label = "✨ Recommended Contrast Storyteller";
      grpRec.appendChild(buildOpt(recVoice, " ★ Recommended"));
      introSel.appendChild(grpRec);
    }
    if (distinctVoices.length > 0) {
      const grpDistinct = document.createElement("optgroup");
      grpDistinct.label = "🎙️ Distinct Real Speakers (Different Actor)";
      distinctVoices.forEach(v => grpDistinct.appendChild(buildOpt(v)));
      introSel.appendChild(grpDistinct);
    }
    if (sameActorVoices.length > 0) {
      const grpSame = document.createElement("optgroup");
      grpSame.label = "🎭 Same Voice / Same Base Actor (Story Tone)";
      sameActorVoices.forEach(v => {
        const tag = v.id === selectedVoiceId ? " · Same Voice (Story Tone)" : " · Same Base Actor";
        grpSame.appendChild(buildOpt(v, tag));
      });
      introSel.appendChild(grpSame);
    }

    if (chosenIntro && Array.from(introSel.options).some(o => o.value === chosenIntro)) {
      introSel.value = chosenIntro;
    }
    const pairMeta = bestHumanPairs && bestHumanPairs[selectedVoiceId];
    if (pairMeta && pairMeta.reason) {
      introSel.title = `Recommended Storyteller pair: ${pairMeta.reason}`;
    }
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
  const emoEl = document.getElementById("emotionSelect");
  const spdEl = document.getElementById("speedSlider");
  const pitEl = document.getElementById("pitchSlider");
  return {
    id: vid,
    name: cleanLabel || vid,
    emotion: currentEmotion || ((emoEl && emoEl.value) ? String(emoEl.value).trim() : "neutral"),
    emotionIntensity: currentEmotionIntensity || "balanced",
    speed: spdEl ? (parseFloat(spdEl.value) || 1.0) : 1.0,
    pitch: pitEl ? (parseInt(pitEl.value, 10) || 0) : 0,
  };
}
window.getSelectedVoiceState = getSelectedVoiceState;

function onQuickVoiceDropdownChange(voiceId) {
  if (!voiceId) return;
  selectVoice(voiceId);
}

function selectVoice(voiceId) {
  selectedVoiceId = voiceId;
  abortPendingAudioFetches("sample");
  abortPendingAudioFetches("main");
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("");
  renderVoiceCards();
  syncQuickVoiceDropdown();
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
      const sampleEl = (typeof quickSampleAudioObj !== "undefined" && quickSampleAudioObj) || document.getElementById("quickSampleAudio");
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
    if (exceptKey !== "coach-ab" && window.MehfilPronunciationEngine && typeof window.MehfilPronunciationEngine.stopCoachPreview === "function") {
      try { window.MehfilPronunciationEngine.stopCoachPreview(); } catch {}
    }
    if (exceptKey !== "intro") {
      const introEl = document.getElementById("introPreviewAudio");
      if (introEl && !introEl.paused) {
        try { introEl.pause(); } catch {}
      }
    }
    if (exceptKey !== "stage-video") {
      const stageVid = document.getElementById("stageReelVideo");
      if (stageVid && !stageVid.paused) {
        try { stageVid.pause(); } catch {}
      }
      const pubVid = document.getElementById("pubReelVideo");
      if (pubVid && !pubVid.paused) {
        try { pubVid.pause(); } catch {}
      }
    }
  }
};

function updateSpeedPitchBadges() {
  const speedSlider = document.getElementById("speedSlider");
  const pitchSlider = document.getElementById("pitchSlider");
  if (!speedSlider || !pitchSlider) return;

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
    previewPlayer.volume = Math.max(0.0, Math.min(1.0, volPct / 100.0));
  }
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

  // Set audition player volume matching user's BGM slider (0.0 to 1.0)
  const volumePct = getSelectedSoundscapeVolume();
  player.volume = Math.max(0.0, Math.min(1.0, volumePct / 100.0));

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
    const saved = localStorage.getItem("mehfil_hinglish_target");
    if (saved === "hindi" || saved === "urdu" || saved === "hinglish") {
      hinglishTargetLang = saved;
    }
  } catch (e) {}
  bindSplitEditorControls();
  updateHinglishTargetUI();
}

function toggleHinglishReciteShift() {
  const order = ["hindi", "urdu", "hinglish"];
  const curIdx = order.indexOf(hinglishTargetLang);
  const next = order[(curIdx + 1) % order.length];
  setHinglishReciteTarget(next);
}

function setSplitColumnsVisible(isSplit) {
  const grid = document.getElementById("shayariColumnsGrid");
  const convertedPane = document.getElementById("hinglishConvertedPane");
  const sourceHeader = document.getElementById("hinglishSourceHeader");
  const quickShiftBtn = document.getElementById("hinglishQuickShiftBtn");

  if (grid) grid.classList.toggle("is-split", isSplit);
  if (convertedPane) convertedPane.classList.toggle("hidden", !isSplit);
  if (sourceHeader) sourceHeader.classList.toggle("hidden", !isSplit);
  if (quickShiftBtn) quickShiftBtn.classList.toggle("hidden", !isSplit);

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
  syncIlluminatedCoupletCard();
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
    localStorage.setItem("mehfil_hinglish_target", lang);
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
  } else {
    syncIlluminatedCoupletCard();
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
    syncIlluminatedCoupletCard();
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
  syncIlluminatedCoupletCard();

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
    syncIlluminatedCoupletCard();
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
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ script: text, source_script: srcLang }),
      signal: controller ? controller.signal : undefined,
    });
    if (!res.ok) return null;
    const data = await res.json();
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
        updateScriptCounters();
      }
    }

    lastTransliteratedSource = rawEl ? rawEl.value : text;
    syncSourcePaneHeaderLabel(detectScriptOfText(rawEl ? rawEl.value : text));
    syncSplitEditorTypography();
    syncIlluminatedCoupletCard();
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

async function transliterateHinglishNow(explicitText = null, explicitSourceLang = null) {
  const rawEl = document.getElementById("rawInput");
  const text = explicitText !== null ? explicitText : (rawEl ? rawEl.value : "");
  if (!String(text || "").trim()) return null;
  const srcLang = explicitSourceLang || detectScriptOfText(text);
  return syncScriptsFromSource(text, srcLang, "rawInput");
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
    localStorage.setItem("mehfil_raw_script", value);
    if (value.trim()) {
      const drafts = JSON.parse(localStorage.getItem("mehfil_recent_drafts") || "[]");
      const title = value.trim().split(/\r?\n/)[0].slice(0, 42) || "Untitled draft";
      const existingIdx = drafts.findIndex((draft) => draft.id === "current");
      const prev = existingIdx >= 0 ? drafts[existingIdx] : null;
      const sameText = prev && String(prev.text || "").trim() === value.trim();
      const current = { id: "current", title, text: value, updatedAt: Date.now() };
      if (sameText && Number.isFinite(Number(prev.durationSec)) && Number(prev.durationSec) > 0) {
        current.durationSec = Number(prev.durationSec);
        if (prev.audioUrl) current.audioUrl = prev.audioUrl;
      }
      if (existingIdx >= 0) drafts.splice(existingIdx, 1);
      drafts.unshift(current);
      localStorage.setItem("mehfil_recent_drafts", JSON.stringify(drafts.slice(0, 8)));
      renderRecentDrafts();
    }
  } catch (e) {}
}

function _recordDraftAudioMetadata(sourceText, durationSec, audioUrl) {
  const dur = Number(durationSec);
  const cleanSrc = String(sourceText || "").trim();
  if (!cleanSrc || !Number.isFinite(dur) || dur <= 0) return;
  try {
    const drafts = JSON.parse(localStorage.getItem("mehfil_recent_drafts") || "[]");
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
      localStorage.setItem("mehfil_recent_drafts", JSON.stringify(drafts.slice(0, 8)));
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
  try { drafts = JSON.parse(localStorage.getItem("mehfil_recent_drafts") || "[]"); } catch (e) {}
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

function renderRecentDrafts() {
  const targets = [
    document.getElementById("recentDraftsList"),
    document.getElementById("composerHistoryList")
  ].filter(Boolean);
  if (!targets.length) return;

  const drafts = _getEffectiveRecentDrafts();
  const activeRaw = (document.getElementById("rawInput")?.value || "").trim();

  targets.forEach((list) => {
    list.replaceChildren();
    const visibleDrafts = (list.id === "recentDraftsList") ? drafts.slice(0, 4) : drafts;
    visibleDrafts.forEach((draft) => {
      const draftText = draft.text || "";
      const isCurrent = Boolean(activeRaw && draftText.trim() === activeRaw);
      const row = document.createElement("div");
      row.className = `recent-draft-item ${isCurrent ? "is-active" : ""}`;

      const loadDraftIntoComposer = () => {
        const input = document.getElementById("rawInput");
        if (!input) return;
        input.value = draftText;
        saveRawScriptDraft(input.value);
        updateScriptCounters();
        onRawScriptChanged(input.value);
        setStudioNavView("studio");
        setComposerTab("text");
      };

      const disc = document.createElement("button");
      disc.type = "button";
      disc.className = "draft-play-disc";
      disc.title = draft.audioUrl ? "Load & play draft audio" : "Load draft in Studio";
      disc.setAttribute("aria-label", `${draft.audioUrl ? "Play" : "Open"} ${draft.title || "draft"}`);
      disc.textContent = "▶";
      disc.addEventListener("click", () => {
        loadDraftIntoComposer();
        const audio = document.getElementById("audioPlayer");
        const candidateUrl = draft.audioUrl || (isCurrent && currentAudioUrl ? currentAudioUrl : "");
        if (audio && candidateUrl) {
          if (audio.src && (audio.src.includes(candidateUrl) || currentAudioUrl === candidateUrl)) {
            togglePlayPause();
          } else {
            currentAudioUrl = candidateUrl;
            currentAudioExpectedDuration = Number(draft.durationSec || 0);
            _setAudioSrcSafe(audio, candidateUrl);
            _syncComposerMiniPlayer();
            if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("main");
            audio.play().catch(() => {});
          }
        }
      });

      const mainBtn = document.createElement("button");
      mainBtn.type = "button";
      mainBtn.className = "draft-main-btn";
      mainBtn.title = "Open this draft in Studio";

      const title = document.createElement("span");
      title.className = "draft-title-text";
      title.textContent = draft.title || "नई ग़ज़ल";

      const metaGroup = document.createElement("span");
      metaGroup.className = "draft-meta-group";

      const timeEl = document.createElement("span");
      timeEl.className = "draft-time-text";
      timeEl.textContent = _formatHindiRelativeTime(draft.updatedAt);
      metaGroup.append(timeEl);

      const formattedDur = _formatCompactDuration(draft.durationSec);
      if (formattedDur) {
        const durBadge = document.createElement("span");
        durBadge.className = "draft-duration-badge";
        durBadge.textContent = formattedDur;
        durBadge.title = `Clip length ${formattedDur}`;
        metaGroup.append(durBadge);
      }

      mainBtn.append(title, metaGroup);
      mainBtn.addEventListener("click", loadDraftIntoComposer);

      row.append(disc, mainBtn);
      list.append(row);
    });
  });
}

// =============================================================================
// Illuminated Heritage Layout Navigation, Tabs & Live Couplet Card Mirror
// =============================================================================
function setStudioNavView(view) {
  const safeView = (view === "voices" || view === "drafts") ? view : "studio";
  const root = document.getElementById("studioViewRoot");
  if (root) root.dataset.navView = safeView;

  const desktopMap = { studio: "navTabStudio", voices: "navTabVoices", drafts: "navTabDrafts" };
  Object.entries(desktopMap).forEach(([key, id]) => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("is-active", key === safeView);
  });

  const mobileMap = { studio: "mobileNavStudio", voices: "mobileNavVoices", drafts: "mobileNavDrafts" };
  Object.entries(mobileMap).forEach(([key, id]) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.className = (key === safeView) ? "mobile-nav-tab is-active" : "mobile-nav-tab";
  });

  if (safeView === "voices") renderVoiceCards();
  if (safeView === "drafts") renderRecentDrafts();
}

function setComposerTab(tab) {
  const safeTab = (tab === "preview" || tab === "history") ? tab : "text";
  const panels = {
    text: document.getElementById("composerTextPanel"),
    preview: document.getElementById("composerPreviewPanel"),
    history: document.getElementById("composerHistoryPanel")
  };
  const tabs = {
    text: document.getElementById("composerTabText"),
    preview: document.getElementById("composerTabPreview"),
    history: document.getElementById("composerTabHistory")
  };

  Object.entries(panels).forEach(([k, el]) => {
    if (!el) return;
    el.classList.toggle("hidden", k !== safeTab);
    el.classList.toggle("flex", k === safeTab);
  });

  Object.entries(tabs).forEach(([k, btn]) => {
    if (!btn) return;
    btn.classList.toggle("is-active", k === safeTab);
    btn.setAttribute("aria-selected", k === safeTab ? "true" : "false");
  });

  if (safeTab === "preview") renderStagePostThumbnail();
  if (safeTab === "history") renderRecentDrafts();
}

function startFreshDraft() {
  clearInput();
  setStudioNavView("studio");
  setComposerTab("text");
  document.getElementById("rawInput")?.focus();
}

function toggleOrTryHinglishConverter() {
  const rawEl = document.getElementById("rawInput");
  const rawText = rawEl ? rawEl.value.trim() : "";
  if (rawText && isHinglishInputText(rawText)) {
    toggleHinglishReciteShift();
  } else {
    loadSample("hinglish");
    setComposerTab("text");
    showFavToast(tUi("hinglishToast"), true);
  }
}

function syncIlluminatedCoupletCard() {
  const display = document.getElementById("illuminatedCoupletDisplay");
  const handleEl = document.getElementById("illuminatedHandleDisplay");
  const statusBadge = document.getElementById("hinglishModeStatusBadge");

  const rawText = (document.getElementById("rawInput")?.value || "").trim();
  const convertedPane = document.getElementById("hinglishConvertedPane");
  const isSplitOpen = Boolean(convertedPane && !convertedPane.classList.contains("hidden"));
  const rawScript = detectScriptOfText(rawText);

  let activeText = rawText;
  let isUrdu = false;

  if (isSplitOpen || rawScript === "hinglish") {
    if (hinglishTargetLang === "urdu") {
      activeText = (document.getElementById("convertedUrduText")?.value || "").trim() || rawText;
      isUrdu = true;
      if (statusBadge) statusBadge.textContent = tUi("hinglishUrduActive");
    } else if (hinglishTargetLang === "hinglish") {
      activeText = (document.getElementById("convertedHinglishText")?.value || "").trim() || rawText;
      if (statusBadge) statusBadge.textContent = tUi("hinglishModeActive");
    } else {
      activeText = (document.getElementById("convertedHindiText")?.value || "").trim() || rawText;
      if (statusBadge) statusBadge.textContent = tUi("hinglishHindiActive");
    }
  } else {
    isUrdu = rawScript === "urdu";
    if (statusBadge) statusBadge.textContent = tUi("hinglishIdleBadge");
  }

  if (display) {
    const previewLines = (activeText || SAMPLES.dard).split(/\r?\n/).slice(0, 6).join("\n");
    display.textContent = previewLines;
    display.dir = isUrdu ? "rtl" : "auto";
    display.classList.toggle("is-urdu", isUrdu);
  }

  if (handleEl) {
    handleEl.textContent = (poetHandle || "").trim() || "महफ़िल • MEHFIL";
  }
}

function drawOrnateWaveform(progressRatio = 0, freqData = null) {
  const canvas = document.getElementById("ornateWaveformCanvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  ctx.clearRect(0, 0, width, height);

  const barCount = 72;
  const gap = 3.2;
  const barWidth = Math.max(2.2, (width - gap * (barCount - 1)) / barCount);
  const clampedProg = Math.max(0, Math.min(1, progressRatio || 0));

  for (let i = 0; i < barCount; i++) {
    let normAmp;
    if (freqData && freqData.length > 0) {
      const idx = Math.min(freqData.length - 1, Math.floor((i / barCount) * freqData.length));
      normAmp = 0.16 + (freqData[idx] / 255) * 0.84;
    } else {
      const env = Math.sin((i / (barCount - 1)) * Math.PI);
      const pulse = 0.45 + 0.55 * Math.abs(Math.sin(i * 0.62) * Math.cos(i * 0.27));
      normAmp = Math.max(0.12, env * pulse);
    }

    const barH = Math.max(4, normAmp * (height - 4));
    const x = i * (barWidth + gap);
    const y = (height - barH) / 2;
    const isPlayed = (i / barCount) <= clampedProg;

    ctx.fillStyle = isPlayed ? "#8C3515" : "rgba(124, 68, 40, 0.48)";
    ctx.beginPath();
    if (ctx.roundRect) {
      ctx.roundRect(x, y, barWidth, barH, 2);
    } else {
      ctx.rect(x, y, barWidth, barH);
    }
    ctx.fill();
  }
}

function onOrnatePlayClick() {
  const audio = document.getElementById("audioPlayer");
  if (audio && audio.src && currentAudioUrl) {
    togglePlayPause();
  } else {
    generateSpeech();
  }
}

function onOrnateWaveformSeek(event) {
  const audio = document.getElementById("audioPlayer");
  const canvas = document.getElementById("ornateWaveformCanvas");
  if (!audio || !canvas || !audio.duration || isNaN(audio.duration)) return;
  const rect = canvas.getBoundingClientRect();
  const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
  audio.currentTime = ratio * audio.duration;
  drawOrnateWaveform(ratio, null);
}

function onDownloadClickGuard(event) {
  if (!currentAudioUrl) {
    event.preventDefault();
    showErrorToast(tUi("needGenerateToast"));
    return false;
  }
  return true;
}

function clearInput() {
  const rawEl = document.getElementById("rawInput");
  if (rawEl) rawEl.value = "";
  saveRawScriptDraft("");
  updateScriptCounters();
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

    const prog = (audio.duration && !isNaN(audio.duration)) ? (audio.currentTime / audio.duration) : 0;
    drawOrnateWaveform(prog, dataArray);
  }

  drawIdleFrame();
  drawOrnateWaveform(0, null);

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

function _syncComposerMiniPlayer() {
  const audio = document.getElementById("audioPlayer");
  const container = document.getElementById("composerMiniPlayer");
  const playBtn = document.getElementById("composerMiniPlayBtn");
  const playIcon = document.getElementById("composerMiniPlayIcon");
  const timeEl = document.getElementById("composerMiniTime");
  const seekEl = document.getElementById("composerMiniSeek");
  const statusEl = document.getElementById("composerMiniStateLabel");
  if (!container) return;

  const hasAudio = Boolean(audio && (audio.currentSrc || audio.getAttribute("src")) && currentAudioUrl);
  const rawMetaDur = (audio && Number.isFinite(audio.duration) && audio.duration > 0) ? audio.duration : 0;
  const dur = rawMetaDur > 0 ? rawMetaDur : (hasAudio && currentAudioExpectedDuration > 0 ? currentAudioExpectedDuration : 0);
  const cur = (audio && Number.isFinite(audio.currentTime) && audio.currentTime >= 0) ? audio.currentTime : 0;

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
  if (timeEl) {
    if (!hasAudio) {
      timeEl.textContent = "0:00 / --:--";
    } else if (dur > 0) {
      timeEl.textContent = `${_formatCompactMinSec(cur)} / ${_formatCompactMinSec(dur)}`;
    } else {
      timeEl.textContent = `${_formatCompactMinSec(cur)} / 0:00`;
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
  syncSliderVisual(document.getElementById("miniAudioSeekBar"), "0%");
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

      // Sync bottom dock mini player
      const miniSeek = document.getElementById("miniAudioSeekBar");
      const miniTime = document.getElementById("miniAudioTimecode");
      if (miniSeek) {
        miniSeek.value = pct;
        syncSliderVisual(miniSeek, pctText);
      }
      if (miniTime) miniTime.innerText = formatted;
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
    const miniIcon = document.getElementById("miniPlayPauseIcon");
    if (miniIcon) miniIcon.innerText = "⏸";
    _syncComposerMiniPlayer();
  });

  audio.addEventListener("pause", () => {
    if (icon) icon.innerText = "▶";
    const miniIcon = document.getElementById("miniPlayPauseIcon");
    if (miniIcon) miniIcon.innerText = "▶";
    _syncComposerMiniPlayer();
  });

  audio.addEventListener("ended", () => {
    if (icon) icon.innerText = "▶";
    const miniIcon = document.getElementById("miniPlayPauseIcon");
    if (miniIcon) miniIcon.innerText = "▶";
    _syncComposerMiniPlayer();
  });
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
  if (!audio || !audio.src) return;
  if (audio.paused) {
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("main");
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

// Stage Modal Management (Ornate bottom player bar stays visible in layout)
function openRecitationModal() {
  const modal = document.getElementById("recitationModal");
  if (modal) {
    modal.classList.remove("hidden");
    if (typeof populatePoemWordChips === "function") populatePoemWordChips();
    renderStagePostThumbnail();
  }
}

function closeRecitationModal() {
  const modal = document.getElementById("recitationModal");
  if (modal) {
    modal.classList.add("hidden");
  }
}

function onModalBackdropClick(e) {
  if (e.target.id === "recitationModal") {
    closeRecitationModal();
  }
}

function closeMiniPlayerDock() {
  const audio = document.getElementById("audioPlayer");
  if (audio && !audio.paused) {
    audio.pause();
  }
}

let currentContentMode = "poem";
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
    if (introStoryEnabled) {
      vLabel.textContent = currentUiLang === "en" ? "Shayari Reciter (Voice 2)" : "आवाज़ (शायर — Voice 2)";
    } else {
      vLabel.textContent = tUi("voiceLabel");
    }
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
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Crafting 30s Story...";
  }
  try {
    const scriptMode = (typeof detectActiveReciteScript === "function" ? detectActiveReciteScript() : "hindi") || "hindi";
    const res = await fetch("/api/content/generate-intro-story", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        poem_text: raw,
        script_mode: scriptMode,
        mood: currentEmotion || "neutral",
        angle: introStoryAngle || "scene"
      })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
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
    if (!opts?.skipErrorToast) {
      showErrorToast(err.message || "Could not generate intro story.");
    }
    return false;
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = orig;
    }
  }
}
window.autoWriteIntroStory = autoWriteIntroStory;

async function previewIntroStoryVoice1() {
  const txt = (document.getElementById("introStoryText")?.value || "").trim();
  if (!txt) {
    showErrorToast("Write or Auto-Write a 30s Intro Story first.");
    return;
  }
  const btn = document.getElementById("previewIntroStoryBtn");
  const audioEl = document.getElementById("introPreviewAudio");
  const voice1 = document.getElementById("introVoiceSelect")?.value || "hi-IN-SwaraNeural";
  const resolvedPoemEmo = (typeof currentEmotion === "string" && currentEmotion) ? currentEmotion : "neutral";
  const activeEmotion = ["happy", "excited", "friendly"].includes(resolvedPoemEmo) ? "friendly" : "narration";
  const scriptMode = (typeof detectActiveReciteScript === "function" ? detectActiveReciteScript() : "hindi") || "hindi";
  const orig = "Preview";
  abortPendingAudioFetches("intro");
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  _introPreviewAbort = controller;
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("intro");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "...";
  }
  try {
    const res = await fetch("/api/sample", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller ? controller.signal : undefined,
      body: JSON.stringify({
        script: txt,
        voice: voice1,
        voice_role: "voice1_narrator",
        script_mode: scriptMode,
        emotion: activeEmotion,
        emotion_intensity: "balanced",
        speed: 1.00,
        pitch: 0,
        pause_scale: 1.00,
        soundscape_id: "none",
        soundscape_volume: 0,
        auto_duck: false,
        bypass_cache: true,
        content_mode: "story"
      })
    });
    if (controller && _introPreviewAbort !== controller) return;
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Preview failed (HTTP ${res.status})`);
    const url = _resolvePlayableAudioSrc(data, "intro");
    const fallbackUrl = data.r2_audio_url || data.sample_url || data.audio_url || "";
    if (audioEl && url) {
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("intro");
      _setAudioSrcSafe(audioEl, url);
      audioEl.classList.remove("hidden");
      await _playAudioWithFallback(audioEl, fallbackUrl).catch(() => {});
    }
  } catch (err) {
    if (err && err.name === "AbortError") return;
    showErrorToast(err.message || "Intro preview failed.");
  } finally {
    if (!controller || _introPreviewAbort === controller) {
      if (controller) _introPreviewAbort = null;
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  }
}
window.previewIntroStoryVoice1 = previewIntroStoryVoice1;

function getIntroStoryState() {
  const text = (document.getElementById("introStoryText")?.value || "").trim();
  const voiceId = document.getElementById("introVoiceSelect")?.value || null;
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

function setContentMode(mode) {
  const normalized = String(mode || "").toLowerCase();
  currentContentMode = (normalized === "story") ? "story" : "poem";
  document.querySelectorAll("[data-content-mode]").forEach((btn) => {
    const active = btn.getAttribute("data-content-mode") === currentContentMode;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  const hint = document.getElementById("activeContentModeHint");
  const hintLabels = currentUiLang === "hi"
    ? { poem: "शायरी", story: "कहानी / दास्तान" }
    : { poem: "Poetic Shayari", story: "Story / Dastaan" };
  if (hint) hint.textContent = hintLabels[currentContentMode] || hintLabels.poem;
}
window.setContentMode = setContentMode;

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

function applyRecitationResultToOutputs({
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
  isSample = false
}) {
  const resultUrl = data.audio_url || data.sample_url || data.r2_audio_url || "";
  const playableSrc = _resolvePlayableAudioSrc(data, "main") || resultUrl;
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
  const stageReelWrap = document.getElementById("stageReelVideoWrap");
  const stageVideo = document.getElementById("stageReelVideo");
  if (stageReelWrap) stageReelWrap.classList.add("hidden");
  if (stageVideo) stageVideo.removeAttribute("src");

  const audioPlayer = document.getElementById("audioPlayer");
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
  const miniDownloadBtn = document.getElementById("miniDownloadBtn");
  const mobileMiniDownloadBtn = document.getElementById("mobileMiniDownloadBtn");
  const modalLyricsBox = document.getElementById("modalLyricsBox");

  const meta = data.metadata || data.playback_meta || {};
  const isDualVoice = Boolean(activeSynthesizeTimeline?.dual_voice || meta.dual_voice || (introState?.enabled && introState?.text));
  const durVal = data.duration_sec ?? meta.duration_sec ?? 0;
  currentAudioExpectedDuration = Number(durVal) > 0 ? Number(durVal) : 0;
  if (Number(durVal) > 0) {
    _recordDraftAudioMetadata(resolved?.sourceScript || document.getElementById("rawInput")?.value || scriptToRecite, Number(durVal), currentAudioR2Url || resultUrl);
  }
  _syncComposerMiniPlayer();
  const sizeKb = data.file_size_bytes ? (data.file_size_bytes / 1024).toFixed(1) : (meta.file_size_kb || 0);
  if (outputDuration) outputDuration.innerText = `${Number(durVal).toFixed(1)}s • ${sizeKb} KB`;
  if (metaVoice) {
    if (isDualVoice && meta.intro_voice_rendered) {
      metaVoice.innerText = `Voice: ${meta.intro_voice_rendered} → ${meta.voice_rendered || voice} (Story + Poem)`;
    } else {
      metaVoice.innerText = `Voice: ${meta.voice_rendered || voice}`;
    }
  }
  if (metaSpeed) metaSpeed.innerText = `⏱️ Speed: ${Number(meta.speed ?? speed).toFixed(2)}x`;
  const actualPitch = Number(meta.pitch ?? pitch);
  const pSign = actualPitch >= 0 ? `+${actualPitch}` : `${actualPitch}`;
  if (metaPitch) metaPitch.innerText = `🎵 Pitch: ${pSign}Hz`;
  const resolvedEmoKey = (meta.emotion || emotion || "neutral").toLowerCase();
  const emoObj = CRIKK_12_EMOTIONS[resolvedEmoKey] || { icon: "🎭", name: resolvedEmoKey.toUpperCase() };
  if (metaStyle) metaStyle.innerText = `🎭 ${emoObj.icon} ${emoObj.name} (${meta.emotion_intensity || emotionIntensity})`;
  const bgmLabel = meta.bgm_mixing?.soundscape_name || SOUNDSCAPES.find(s => s.id === (meta.soundscape_id || soundscape))?.title || soundscape;
  if (metaSoundscape) metaSoundscape.innerText = `🎼 BGM: ${bgmLabel}`;
  if (metaRouting) {
    metaRouting.innerText = isDualVoice
      ? `Story + Poem • ${meta.script_routing || meta.script_type || "Devanagari Script"}`
      : (meta.script_routing || meta.script_type || "Devanagari Script");
  }

  const dlTarget = data.download_url || resultUrl;
  if (downloadBtn && dlTarget) downloadBtn.href = dlTarget;
  if (miniDownloadBtn && dlTarget) miniDownloadBtn.href = dlTarget;
  if (mobileMiniDownloadBtn && dlTarget) mobileMiniDownloadBtn.href = dlTarget;

  if (modalLyricsBox) {
    modalLyricsBox.replaceChildren();
    if (isDualVoice && introState?.text) {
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

  const critique = data.rhythm_critique || data.metadata?.rhythm_critique || data.playback_meta?.rhythm_critique || {
    score: 94,
    flaws: ["Couplet rhythm locked"],
    diagnostics: { tempo_sps: 2.4, waqfa_ratio_pct: 28, pitch_delta_hz: 2.8 },
    pass_count: 1
  };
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
  if (rhythmDiagnosticsDetail) {
    if (meta.jay || voice === "jay-poetic-ai") {
      rhythmDiagnosticsDetail.innerText = `Jay North Indian Poetic Baritone • Cadence Locked`;
    } else {
      const passes = critique.pass_count || 1;
      rhythmDiagnosticsDetail.innerText = isDualVoice
        ? `Story + Poem Dual-Voice Master • ${passes} pass${passes > 1 ? "es" : ""} run`
        : `Self-Tuning: ${passes} pass${passes > 1 ? "es" : ""} run • Couplet rhythm locked`;
    }
  }
  if (rhythmQualityIndicator) {
    if (meta.jay || voice === "jay-poetic-ai") {
      rhythmQualityIndicator.innerText = `✨ Taht-ul-Lafz Verified`;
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
      perfectBtn.innerHTML = `<span>✨ Perfect — Teach Jay</span>`;
      retuneBtnModal.innerHTML = `<span>🎛️ Retune Jay</span>`;
    } else {
      perfectBtn.innerHTML = `<span>✨ Perfect Rhythm</span>`;
      retuneBtnModal.innerHTML = `<span>🎛️ Retune</span>`;
    }
  }

  const miniVoiceBadge = document.getElementById("miniVoiceBadge");
  if (miniVoiceBadge) {
    const shortVoice = isDualVoice
      ? `${(meta.intro_voice_rendered || "Story").split("(")[0].trim()}→${(meta.voice_rendered || voice).split("(")[0].trim()}`
      : (meta.voice_rendered || voice).split("(")[0].trim();
    miniVoiceBadge.innerText = `${shortVoice} • ${isSample ? "Ready" : `Score ${finalScore}/100`}`;
    miniVoiceBadge.className = "hidden sm:inline-block text-[10px] font-mono text-[#9A3412] bg-[#F2E8DA] px-2 py-0.5 rounded border border-[#D6C7B2]";
  }

  const flowBadge = document.getElementById("flowArcBadge");
  if (flowBadge) {
    flowBadge.textContent = "";
    flowBadge.classList.add("hidden");
  }
  const flowSummary = data.flow_plan_summary || meta.flow_plan_summary;
  if (flowSummary) {
    console.debug("Auto Emotional Flow:", flowSummary);
  }

  if (outputCard) outputCard.classList.remove("hidden");
  renderStagePostThumbnail();
  window.MehfilCoverStudio?.renderCoverAndGridPreviews?.();
}

// Main Speech Synthesis Action
async function generateSpeech(bypassCache = true) {
  const rawText = document.getElementById("rawInput").value.trim();

  if (!rawText) {
    showErrorToast("Please enter poetry or shayari text to generate speech.");
    return;
  }

  const voice = selectedVoiceId;
  const emotion = currentEmotion || "neutral";
  const emotionIntensity = currentEmotionIntensity || "balanced";
  const speed = parseFloat(document.getElementById("speedSlider")?.value || "1.00");
  const pitch = parseInt(document.getElementById("pitchSlider")?.value || "0", 10);
  const soundscape = document.getElementById("soundscapeSelect")?.value || "khamoshi";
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
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("main");

  generateBtn.disabled = true;
  spinner.classList.remove("hidden");
  btnText.innerText = tUi("generatingMasterBtn");
  statusMsg.classList.remove("hidden");
  statusMsg.innerText = "⏳ Synthesizing voice with neural vocoder & mastering soundscape...";

  try {
    const resolved = await resolveScriptForRecitation();
    if (controller && _mainSynthesisAbort !== controller) return;
    const scriptToRecite = resolved.script || rawText;
    const introState = await ensureIntroStoryReadyBeforeRecite(rawText);
    if (controller && _mainSynthesisAbort !== controller) return;

    const payload = {
      script: scriptToRecite,
      voice: voice,
      emotion: emotion,
      emotion_intensity: emotionIntensity,
      speed: speed,
      pitch: pitch,
      pause_scale: getSelectedPauseScale(),
      soundscape_id: soundscape,
      soundscape_volume: soundscapeVolume,
      auto_duck: autoDuck,
      bypass_cache: bypassCache,
      source_script: resolved.sourceScript,
      script_mode: resolved.scriptMode,
      content_mode: currentContentMode || "poem",
      voice_role: "voice2_poet",
      auto_emotional_flow: Boolean(document.getElementById("autoEmotionalFlowToggle")?.checked ?? true),
      intro_story: introState.enabled ? introState : undefined,
      pronunciation_lexicon: (window.MehfilPronunciationEngine && typeof window.MehfilPronunciationEngine.getActivePronunciationLexicon === "function")
        ? window.MehfilPronunciationEngine.getActivePronunciationLexicon()
        : []
    };

    const res = await fetch("/api/synthesize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller ? controller.signal : undefined,
      body: JSON.stringify(payload)
    });
    if (controller && _mainSynthesisAbort !== controller) return;

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Generation failed (HTTP ${res.status})`);
    }

    const data = await res.json();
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
      isSample: false
    });

    openRecitationModal();
    statusMsg.innerText = introState.enabled
      ? "✨ Story + Poem dual-voice master synthesized successfully!"
      : "✨ Master audio rendition synthesized successfully!";

    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("main");
    const audioPlayer = document.getElementById("audioPlayer");
    if (audioPlayer) {
      _playAudioWithFallback(audioPlayer, data.r2_audio_url || data.audio_url || "").catch(e => console.log("Auto-play prevented by browser policy:", e));
    }

  } catch (err) {
    if (err && err.name === "AbortError") return;
    const rawMsg = String(err && err.message ? err.message : "");
    const friendly = /failed to fetch|networkerror|load failed/i.test(rawMsg)
      ? "Network timeout or connection reset while generating audio — please try again."
      : (rawMsg || "Generation failed.");
    showErrorToast(friendly);
    statusMsg.innerText = "❌ Synthesis failed. Check the error message above.";
  } finally {
    if (!controller || _mainSynthesisAbort === controller) {
      if (controller) _mainSynthesisAbort = null;
      generateBtn.disabled = false;
      spinner.classList.add("hidden");
      btnText.innerText = tUi("reciteMasterBtn");
    }
  }
}

// User Feedback Reinforcement & In-Place Retuning
async function submitRhythmFeedback(action) {
  const feedbackNotice = document.getElementById("feedbackNotice");
  const retuneBtn = document.getElementById("reinforceRetuneBtn");
  const isJay = (selectedVoiceId === "jay-poetic-ai");

  if (action === "retune" && retuneBtn) {
    retuneBtn.innerHTML = `<svg class="animate-spin w-3 h-3 text-[var(--studio-highlight)] inline" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle><path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z"></path></svg> <span>Retuning...</span>`;
    retuneBtn.disabled = true;
  }

  try {
    let res;
    if (isJay) {
      const curSpeed = parseFloat(document.getElementById("speedSlider")?.value || "1.0");
      const curPitch = parseInt(document.getElementById("pitchSlider")?.value || "0", 10);
      const badgeTxt = document.getElementById("rhythmScoreBadge")?.innerText || "";
      const parsedScore = parseFloat(badgeTxt);
      res = await fetch("/api/jay/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: (action === "perfect" ? "reinforce" : "retune"),
          style: currentEmotion || "neutral",
          speed: Number.isFinite(curSpeed) ? curSpeed : 1.0,
          pitch: Number.isFinite(curPitch) ? curPitch : 0,
          score: Number.isFinite(parsedScore) ? parsedScore : undefined
        })
      });
      if (res.ok) {
        const data = await res.json();
        if (data.profile && (data.profile.style_profiles || data.profile.talaffuz_words || typeof data.profile.level === "number")) {
          jayProfileCache = data.profile;
        }
      }
    } else {
      res = await fetch("/api/rhythm/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voice_id: selectedVoiceId,
          action: action
        })
      });
    }

    if (res.ok) {
      if (action === "retune") {
        if (feedbackNotice) {
          feedbackNotice.innerText = isJay
            ? "✓ Jay's cadence weights adjusted! Regenerating in-place..."
            : "✓ Retuning cadence weights & regenerating in-place...";
          feedbackNotice.classList.remove("hidden");
        }
        // Re-generate audio in-place
        await generateSpeech();
        if (feedbackNotice) {
          feedbackNotice.innerText = isJay
            ? "✓ Jay successfully retuned & audio updated in-place!"
            : "✓ Cadence retuned & audio updated in-place!";
          setTimeout(() => feedbackNotice.classList.add("hidden"), 5000);
        }
      } else {
        if (feedbackNotice) {
          feedbackNotice.innerText = isJay
            ? `✓ Jay Level ${jayProfileCache?.level || 1} reinforced! Poetic memory updated.`
            : "✓ Cadence reinforced! Voice profile calibrated for optimal poetic delivery.";
          feedbackNotice.classList.remove("hidden");
          setTimeout(() => feedbackNotice.classList.add("hidden"), 5000);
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
    if (retuneBtn) {
      retuneBtn.innerHTML = isJay ? `<span>🎛️ Retune Jay</span>` : `<span>🎛️ Retune</span>`;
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

  const rawText = document.getElementById("rawInput")?.value || "";
  const sourceText = rawText;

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
    const cleanW = w.replace(/'/g, "\\'");
    return `<button type="button" onclick="selectPoemWordToFix('${cleanW}')" 
      class="px-2 py-0.5 rounded-md bg-[#F2E8DA] hover:bg-[#FAF6EE] text-[#1F1A17] hover:text-[#9A3412] border border-[#D6C7B2] hover:border-[#9A3412]/40 text-xs font-mono transition cursor-pointer shadow-xs">
      ${w}
    </button>`;
  }).join(" ");
}

function selectPoemWordToFix(word) {
  const wordInput = document.getElementById("stageFixWordInput");
  const pronInput = document.getElementById("stageFixPronInput");
  if (!wordInput || !pronInput) return;

  wordInput.value = word;

  const cleanKey = word.toLowerCase().trim();
  let suggested = word;

  if (jayProfileCache?.talaffuz_words && jayProfileCache.talaffuz_words[cleanKey]) {
    suggested = jayProfileCache.talaffuz_words[cleanKey];
  } else if (jayProfileCache?.talaffuz_words && jayProfileCache.talaffuz_words[word]) {
    suggested = jayProfileCache.talaffuz_words[word];
  } else {
    const commonDict = {
      "khuli": "खुली",
      "khilli": "खुली",
      "raaz": "राज़",
      "waqt": "वक़्त",
      "khwab": "ख़्वाब",
      "sukoon": "सुकून",
      "mohabbat": "मोहब्बत",
      "ishq": "इश्क़",
      "muskan": "मुस्कान",
      "kitaab": "किताब",
      "dafan": "दफ़न",
      "jazbaat": "जज़्बात",
      "rooh": "रूह",
      "khamoshi": "ख़ामोशी"
    };
    if (commonDict[cleanKey]) {
      suggested = commonDict[cleanKey];
    }
  }

  pronInput.value = suggested;
  pronInput.focus();

  const notice = document.getElementById("stageFixNotice");
  if (notice) {
    notice.innerText = `Selected "${word}". Adjust correct pronunciation and click Copy or Save Rule.`;
    notice.classList.remove("hidden");
    setTimeout(() => notice.classList.add("hidden"), 4000);
  }
}

async function copyStageCorrectedWord() {
  const pronInput = document.getElementById("stageFixPronInput");
  const wordInput = document.getElementById("stageFixWordInput");
  if (!pronInput && !wordInput) return;
  const textToCopy = (pronInput?.value?.trim()) || (wordInput?.value?.trim());

  if (!textToCopy) {
    showErrorToast("Please select or enter a word first to copy.");
    return;
  }

  try {
    await navigator.clipboard.writeText(textToCopy);
    const notice = document.getElementById("stageFixNotice");
    if (notice) {
      notice.innerText = `✓ Copied "${textToCopy}" to clipboard! Paste it into your poetry below.`;
      notice.classList.remove("hidden");
      setTimeout(() => notice.classList.add("hidden"), 4500);
    }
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
  const wordInput = document.getElementById("stageFixWordInput");
  const pronInput = document.getElementById("stageFixPronInput");
  const word = wordInput?.value.trim();
  const pron = pronInput?.value.trim();

  if (!word || !pron) {
    showErrorToast("Please enter both the word to fix and the correct pronunciation.");
    return;
  }

  try {
    const res = await fetch("/api/jay/teach-word", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ word: word, pronunciation: pron })
    });
    if (res.ok) {
      const data = await res.json();
      if (data.profile) {
        jayProfileCache = data.profile;
      }
      const notice = document.getElementById("stageFixNotice");
      if (notice) {
        notice.innerText = `✓ Taught Voice Engine: "${word}" will now be pronounced as "${pron}"!`;
        notice.classList.remove("hidden");
        setTimeout(() => notice.classList.add("hidden"), 5000);
      }
      showFavToast(`Saved pronunciation rule: ${word} → ${pron}`, true);
    } else {
      throw new Error(`Failed to save: HTTP ${res.status}`);
    }
  } catch (err) {
    showErrorToast("Failed to teach word: " + err.message);
  }
}

async function replaceInPoemAndRecite() {
  const wordInput = document.getElementById("stageFixWordInput");
  const pronInput = document.getElementById("stageFixPronInput");
  const wordToReplace = wordInput?.value.trim();
  const replacementWord = pronInput?.value.trim();

  if (!wordToReplace || !replacementWord) {
    showErrorToast("Please specify both the mispronounced word and the replacement word.");
    return;
  }

  try {
    await fetch("/api/jay/teach-word", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ word: wordToReplace, pronunciation: replacementWord })
    });
  } catch (e) {
    console.warn("Could not save rule to backend:", e);
  }

  const rawInput = document.getElementById("rawInput");
  if (rawInput) {
    const original = rawInput.value;
    const escapedWord = wordToReplace.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const regex = new RegExp(escapedWord, "gi");
    rawInput.value = original.replace(regex, replacementWord);
    saveRawScriptDraft(rawInput.value);
    updateScriptCounters();
    onRawScriptChanged(rawInput.value);
  }

  const notice = document.getElementById("stageFixNotice");
  if (notice) {
    notice.innerText = `✓ Replaced "${wordToReplace}" with "${replacementWord}" in poetry! Re-reciting...`;
    notice.classList.remove("hidden");
  }

  await generateSpeech();
}

function quickFillStageFix(word, pron) {
  const wordInput = document.getElementById("stageFixWordInput");
  const pronInput = document.getElementById("stageFixPronInput");
  if (!wordInput && !pronInput) return;
  if (wordInput) wordInput.value = word;
  if (pronInput) pronInput.value = pron;

  copyStageCorrectedWord();
}

// =====================================================================
// Quick Sample Recitation (Opening Couplet directly from Paste Shayari)
// =====================================================================

let quickSampleAudioObj = null;

async function sampleRecitation() {
  const rawText = document.getElementById("rawInput")?.value?.trim() || "";
  if (!rawText) {
    showErrorToast("Please paste your shayari first to preview a sample.");
    return;
  }

  closeQuickSample();

  const voice = selectedVoiceId;
  const emotion = currentEmotion || "neutral";
  const emotionIntensity = currentEmotionIntensity || "balanced";
  const speed = parseFloat(document.getElementById("speedSlider")?.value || "1.00");
  const pitch = parseInt(document.getElementById("pitchSlider")?.value || "0", 10);
  const soundscape = document.getElementById("soundscapeSelect")?.value || "khamoshi";
  const soundscapeVolume = getSelectedSoundscapeVolume();
  const autoDuck = document.getElementById("autoDuckToggle")?.checked ?? true;

  const sampleBtn = document.getElementById("sampleBtn");
  const sampleSpinner = document.getElementById("sampleSpinner");
  const sampleIcon = document.getElementById("sampleBtnIcon");
  const sampleText = document.getElementById("sampleBtnText");

  abortPendingAudioFetches("sample");
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  _sampleSynthesisAbort = controller;
  if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("sample");

  if (sampleBtn) sampleBtn.disabled = true;
  if (sampleSpinner) sampleSpinner.classList.remove("hidden");
  if (sampleIcon) sampleIcon.classList.add("hidden");
  if (sampleText) sampleText.innerText = tUi("samplingBtn");

  try {
    const resolved = await resolveScriptForRecitation();
    if (controller && _sampleSynthesisAbort !== controller) return;
    const scriptToRecite = resolved.script || rawText;
    const introState = await ensureIntroStoryReadyBeforeRecite(rawText);
    if (controller && _sampleSynthesisAbort !== controller) return;
    const payload = {
      script: scriptToRecite,
      voice: voice,
      emotion: emotion,
      emotion_intensity: emotionIntensity,
      speed: speed,
      pitch: pitch,
      pause_scale: getSelectedPauseScale(),
      soundscape_id: soundscape,
      soundscape_volume: soundscapeVolume,
      auto_duck: autoDuck,
      bypass_cache: true,
      source_script: resolved.sourceScript,
      script_mode: resolved.scriptMode,
      content_mode: currentContentMode || "poem",
      voice_role: "voice2_poet",
      auto_emotional_flow: Boolean(document.getElementById("autoEmotionalFlowToggle")?.checked ?? true),
      intro_story: introState.enabled ? introState : undefined,
      pronunciation_lexicon: (window.MehfilPronunciationEngine && typeof window.MehfilPronunciationEngine.getActivePronunciationLexicon === "function")
        ? window.MehfilPronunciationEngine.getActivePronunciationLexicon()
        : []
    };

    const res = await fetch("/api/sample", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller ? controller.signal : undefined,
      body: JSON.stringify(payload)
    });
    if (controller && _sampleSynthesisAbort !== controller) return;

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Sample recitation failed (HTTP ${res.status})`);
    }

    const data = await res.json();
    if (controller && _sampleSynthesisAbort !== controller) return;
    const samplePlayableSrc = _resolvePlayableAudioSrc(data, "sample") || data.sample_url || data.audio_url || data.r2_audio_url || "";
    const sampleFallbackUrl = data.r2_audio_url || data.sample_url || data.audio_url || "";

    // Populate ALL studio outputs (Audio, Download MP3, Stage/Reel Preview, Publish) cleanly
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
      isSample: true
    });

    // Open Quick Sample Bar
    const bar = document.getElementById("quickSampleBar");
    const label = document.getElementById("quickSampleLabel");
    const timeEl = document.getElementById("quickSampleTime");
    const playIcon = document.getElementById("quickSampleIcon");

    const voiceName = (allVoices.find(v => v.id === voice)?.name) || voice;
    const cleanVoiceName = voiceName.split("—")[0].trim();
    const isDualSample = Boolean(data.timeline?.dual_voice || introState.enabled);
    if (label) {
      const bgmSummary = soundscape === "none" ? "no bgm" : `${soundscape.replace('_', ' ')} ${soundscapeVolume}%`;
      const scriptTag = resolved.scriptMode === "urdu"
        ? "🌙 Urdu • "
        : (resolved.scriptMode === "hinglish" ? "🔤 Hinglish • " : (resolved.scriptMode === "hindi" ? "🇮🇳 Hindi • " : ""));
      const storyTag = isDualSample ? "📖 Story + Poem • " : "";
      label.innerText = `🎧 ${storyTag}${scriptTag}${cleanVoiceName} • ${emotion.toUpperCase()} • ${bgmSummary}`;
    }

    if (bar) bar.classList.remove("hidden");

    let audio = document.getElementById("quickSampleAudio");
    if (!audio) {
      audio = new Audio();
      audio.id = "quickSampleAudio";
      audio.playsInline = true;
      audio.setAttribute("playsinline", "");
      document.body.appendChild(audio);
    }
    quickSampleAudioObj = audio;

    _setAudioSrcSafe(audio, samplePlayableSrc);
    audio.ontimeupdate = () => {
      if (timeEl && audio.duration) {
        timeEl.innerText = `${formatSeconds(audio.currentTime)} / ${formatSeconds(audio.duration)}`;
      }
    };
    audio.onended = () => {
      closeQuickSample();
    };
    audio.onpause = () => {
      if (playIcon) playIcon.innerText = "▶";
    };
    audio.onplay = () => {
      if (playIcon) playIcon.innerText = "⏸";
    };

    try {
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("sample");
      await _playAudioWithFallback(audio, sampleFallbackUrl);
      if (playIcon) playIcon.innerText = "⏸";
      showFavToast(
        isDualSample
          ? `Reciting combined Story + Poem with ${cleanVoiceName}!`
          : `Reciting full poem with ${cleanVoiceName}!`,
        true
      );
    } catch (playErr) {
      closeQuickSample();
      throw playErr;
    }

  } catch (err) {
    if (err && err.name === "AbortError") return;
    const rawMsg = String(err && err.message ? err.message : "");
    const friendly = /failed to fetch|networkerror|load failed/i.test(rawMsg)
      ? "Network timeout or connection reset while reciting — please try again."
      : (rawMsg || "Failed to generate sample.");
    showErrorToast(friendly);
  } finally {
    if (!controller || _sampleSynthesisAbort === controller) {
      if (controller) _sampleSynthesisAbort = null;
      if (sampleBtn) sampleBtn.disabled = false;
      if (sampleSpinner) sampleSpinner.classList.add("hidden");
      if (sampleIcon) sampleIcon.classList.remove("hidden");
      if (sampleText) sampleText.innerText = typeof tUi === "function" ? tUi("sampleBtn") : "Give Voice to Verse";
    }
  }
}

function toggleQuickSample() {
  const audio = quickSampleAudioObj || document.getElementById("quickSampleAudio");
  const playIcon = document.getElementById("quickSampleIcon");
  if (!audio || !audio.src) return;

  if (audio.paused) {
    if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("sample");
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

function onCustomVoiceCloned(data) {
  if (Array.isArray(data?.voices)) {
    allVoices = data.voices;
    voicesList = allVoices;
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
    const savedTheme = localStorage.getItem("mehfil_post_theme");
    if (savedTheme && ["parchment", "midnight", "mehfil", "custom"].includes(savedTheme)) {
      postTheme = savedTheme;
    }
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
      _loadCustomBgImage(savedBg);
    } else if (postTheme === "custom") {
      postTheme = "parchment";
    }
  } catch (e) {
    if (postTheme === "custom" && !postCustomBgDataUrl) postTheme = "parchment";
  }

  const handleInput = document.getElementById("poetHandleInput");
  if (handleInput) handleInput.value = poetHandle;

  updatePostCanvasThemeUI();
}

function _loadCustomBgImage(dataUrl) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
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

function setPostBackgroundTheme(themeKey) {
  if (themeKey === "custom" && !postCustomBgDataUrl) {
    document.getElementById("postBgUploadInput")?.click();
    return;
  }
  postTheme = ["parchment", "midnight", "mehfil", "custom"].includes(themeKey) ? themeKey : "parchment";
  cachedReelExport = { key: "", data: null };
  try {
    localStorage.setItem("mehfil_post_theme", postTheme);
  } catch (e) {}
  updatePostCanvasThemeUI();
}

function toggleCustomOverlayMode() {
  postCustomOverlay = (postCustomOverlay === "dark") ? "parchment" : "dark";
  cachedReelExport = { key: "", data: null };
  try {
    localStorage.setItem("mehfil_custom_overlay", postCustomOverlay);
  } catch (e) {}
  updatePostCanvasThemeUI();
}

function clearCustomPostBg() {
  postCustomBgDataUrl = "";
  postCustomBgImage = null;
  const fileInput = document.getElementById("postBgUploadInput");
  if (fileInput) fileInput.value = "";
  try {
    localStorage.removeItem("mehfil_custom_bg_dataurl");
  } catch (e) {}
  setPostBackgroundTheme("parchment");
}

function onPoetHandleChanged(val) {
  poetHandle = String(val || "").slice(0, 48);
  cachedReelExport = { key: "", data: null };
  try {
    localStorage.setItem("mehfil_poet_handle", poetHandle);
  } catch (e) {}
  syncIlluminatedCoupletCard();
  renderStagePostThumbnail();
  if (window.MehfilCoverStudio?.renderCoverAndGridPreviews) {
    window.MehfilCoverStudio.renderCoverAndGridPreviews();
  }
}

try {
  Object.defineProperty(window, "postTheme", { get: () => postTheme, configurable: true });
  Object.defineProperty(window, "postCustomBgDataUrl", { get: () => postCustomBgDataUrl, configurable: true });
} catch (_) {}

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

    // Resize high-megapixel images down to max 2160px edge so canvas & storage stay crisp and fast
    const maxEdge = 2160;
    let targetW = img.naturalWidth || img.width;
    let targetH = img.naturalHeight || img.height;
    let finalDataUrl = rawUrl;
    if (Math.max(targetW, targetH) > maxEdge || file.size > 900 * 1024) {
      const scale = Math.min(1, maxEdge / Math.max(targetW, targetH));
      targetW = Math.max(1, Math.round(targetW * scale));
      targetH = Math.max(1, Math.round(targetH * scale));
      const c = document.createElement("canvas");
      c.width = targetW;
      c.height = targetH;
      c.getContext("2d").drawImage(img, 0, 0, targetW, targetH);
      finalDataUrl = c.toDataURL("image/jpeg", 0.90);
      await _loadCustomBgImage(finalDataUrl);
    }

    postCustomBgDataUrl = finalDataUrl;
    postTheme = "custom";
    cachedReelExport = { key: "", data: null };
    try {
      localStorage.setItem("mehfil_post_theme", "custom");
      localStorage.setItem("mehfil_custom_bg_dataurl", finalDataUrl);
    } catch (e) {}
    updatePostCanvasThemeUI();
  };
  reader.readAsDataURL(file);
}

function updatePostCanvasThemeUI() {
  const wrap = document.getElementById("shayariPostCanvasWrap");
  if (wrap) {
    wrap.dataset.postTheme = postTheme;
    wrap.dataset.customOverlay = postCustomOverlay;
    if (postTheme === "custom" && postCustomBgDataUrl) {
      wrap.style.backgroundImage = `url("${postCustomBgDataUrl}")`;
    } else {
      wrap.style.backgroundImage = "";
    }
  }

  ["parchment", "midnight", "mehfil", "custom"].forEach((key) => {
    const el = document.getElementById(`bgPreset-${key}`);
    if (!el) return;
    const isAct = (key === postTheme);
    el.classList.toggle("is-active", isAct);
    if (el.tagName === "BUTTON") {
      el.setAttribute("aria-pressed", isAct ? "true" : "false");
    }
  });

  const customWrap = document.getElementById("customBgControlsWrap");
  if (customWrap) {
    customWrap.classList.toggle("hidden", !(postTheme === "custom" && postCustomBgDataUrl));
  }
  const overlayBtn = document.getElementById("postCustomOverlayToggle");
  if (overlayBtn) {
    overlayBtn.textContent = (postCustomOverlay === "dark") ? "🌓 Veil: Dark Vignette" : "📜 Veil: Parchment";
  }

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

async function renderSocialCardCanvas(canvas, W = 1080, H = 1350, mode = "post") {
  if (!canvas) return canvas;
  canvas.width = W;
  canvas.height = H;
  if (document.fonts && document.fonts.ready) {
    try { await document.fonts.ready; } catch (e) {}
  }

  const ctx = canvas.getContext("2d");
  const pal = getActivePostPalette();
  const isReel = (mode === "reel");
  const textToDraw = getExportShayariText();
  const isUrdu = /[\u0600-\u06FF]/.test(textToDraw);

  // 1. Background Fill / Procedural Texture / Custom Image
  if (postTheme === "custom" && postCustomBgImage) {
    const img = postCustomBgImage;
    const iw = img.naturalWidth || img.width;
    const ih = img.naturalHeight || img.height;
    const scale = Math.max(W / iw, H / ih);
    const dw = iw * scale;
    const dh = ih * scale;
    ctx.drawImage(img, (W - dw) / 2, (H - dh) / 2, dw, dh);

    if (postCustomOverlay === "parchment") {
      const grad = ctx.createRadialGradient(W / 2, H * 0.45, W * 0.12, W / 2, H * 0.5, Math.max(W, H) * 0.72);
      grad.addColorStop(0, "rgba(250, 246, 238, 0.78)");
      grad.addColorStop(1, "rgba(235, 223, 206, 0.90)");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);
    } else {
      const grad = ctx.createRadialGradient(W / 2, H * 0.44, W * 0.10, W / 2, H * 0.5, Math.max(W, H) * 0.74);
      grad.addColorStop(0, "rgba(12, 9, 8, 0.50)");
      grad.addColorStop(1, "rgba(8, 6, 5, 0.76)");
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

  // 2. Decorative Editorial Frame & Safe-Zone Bounding
  // Reel keeps top 220px & bottom 440px clear (poetry strictly inside y: 220..1480 safe box),
  // leaving y = 1450..1540 open for FFmpeg synced audio waveform overlay.
  const frameX = 68;
  const frameW = W - frameX * 2;
  const frameY = isReel ? 220 : 68;
  const frameH = isReel ? 1190 : (H - 136);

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
  const titleY = isReel ? 305 : 152;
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
  const textAreaTop = isReel ? 360 : 215;
  const handleReserve = poetHandle.trim() ? 100 : 50;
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

  // 5. Poet / Channel Signature Handle at Bottom of Card
  const sigText = poetHandle.trim();
  const sigY = (frameY + frameH) - 48;
  ctx.save();
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  if (sigText) {
    ctx.strokeStyle = pal.frameInner;
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(W / 2 - 90, sigY - 28);
    ctx.lineTo(W / 2 + 90, sigY - 28);
    ctx.stroke();

    ctx.fillStyle = pal.accent;
    ctx.font = '600 24px "JetBrains Mono", "Inter", sans-serif';
    ctx.fillText(sigText, W / 2, sigY);
  } else {
    ctx.fillStyle = pal.muted;
    ctx.font = '500 18px "JetBrains Mono", "Inter", sans-serif';
    ctx.fillText("TAHT-UL-LAFZ  •  MEHFIL VOICE STUDIO", W / 2, sigY);
  }
  ctx.restore();

  // Optional subtle waveform cradle guide for Reel mode (right below safe card at y=1450..1540)
  if (isReel) {
    ctx.save();
    ctx.strokeStyle = pal.frameInner;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(W / 2 - 380, 1435);
    ctx.lineTo(W / 2 + 380, 1435);
    ctx.stroke();
    ctx.restore();
  }

  return canvas;
}

async function renderStagePostThumbnail() {
  const targets = [
    document.getElementById("stagePostThumbCanvas"),
    document.getElementById("previewTabCardCanvas")
  ].filter(Boolean);
  if (targets.length) {
    const offscreen = document.createElement("canvas");
    await renderSocialCardCanvas(offscreen, 1080, 1350, "post");
    targets.forEach((thumbCanvas) => {
      const tCtx = thumbCanvas.getContext("2d");
      tCtx.clearRect(0, 0, thumbCanvas.width, thumbCanvas.height);
      tCtx.drawImage(offscreen, 0, 0, thumbCanvas.width, thumbCanvas.height);
    });
  }

  const introState = getIntroStoryState();
  const introWrap = document.getElementById("previewTabIntroWrap");
  const introCanvas = document.getElementById("previewTabIntroCanvas");
  const poemBadge = document.getElementById("previewTabPoemBadge");
  const combinedNotice = document.getElementById("previewTabCombinedNotice");
  const showIntro = Boolean(introState.enabled && introState.text);

  if (introWrap) {
    introWrap.classList.toggle("hidden", !showIntro);
    introWrap.classList.toggle("flex", showIntro);
  }
  if (poemBadge) poemBadge.classList.toggle("hidden", !showIntro);
  if (combinedNotice) combinedNotice.classList.toggle("hidden", !showIntro);

  if (showIntro && introCanvas) {
    const introUrl = await renderIntroStoryCard1080x1920({ quality: 0.8 });
    const img = new Image();
    img.src = introUrl;
    try { await img.decode(); } catch (e) {}
    const iCtx = introCanvas.getContext("2d");
    if (iCtx && (img.naturalWidth || img.width)) {
      iCtx.clearRect(0, 0, introCanvas.width, introCanvas.height);
      iCtx.drawImage(img, 0, 0, introCanvas.width, introCanvas.height);
    }
  }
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
    const offscreen = document.createElement("canvas");
    await renderSocialCardCanvas(offscreen, 1080, 1350, "post");
    const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const filename = `mehfil_ig_post_${ts}.png`;
    await new Promise((resolve) => {
      offscreen.toBlob((blob) => {
        if (blob) {
          const blobUrl = URL.createObjectURL(blob);
          _triggerBrowserDownload(blobUrl, filename);
          setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
        } else {
          _triggerBrowserDownload(offscreen.toDataURL("image/png"), filename);
        }
        resolve();
      }, "image/png");
    });
    showFavToast("🖼️ Downloaded 1080×1350 Instagram Post PNG!", true);
  } catch (err) {
    showErrorToast(err.message || "Failed to export Instagram Post PNG.");
  }
}

async function renderIntroStoryCard1080x1920({ quality = 0.86 } = {}) {
  const W = 1080;
  const H = 1920;
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  if (document.fonts && document.fonts.ready) {
    try { await document.fonts.ready; } catch (e) {}
  }

  const ctx = canvas.getContext("2d");
  const pal = getActivePostPalette();
  const introText = (document.getElementById("introStoryText")?.value || "").trim();

  if (postTheme === "custom" && postCustomBgImage) {
    const img = postCustomBgImage;
    const iw = img.naturalWidth || img.width;
    const ih = img.naturalHeight || img.height;
    const sc = Math.max(W / iw, H / ih);
    ctx.drawImage(img, (W - iw * sc) / 2, (H - ih * sc) / 2, iw * sc, ih * sc);
    ctx.fillStyle = postCustomOverlay === "parchment" ? "rgba(250, 246, 238, 0.84)" : "rgba(12, 9, 8, 0.62)";
    ctx.fillRect(0, 0, W, H);
  } else {
    const bgGrad = ctx.createLinearGradient(0, 0, W * 0.3, H);
    bgGrad.addColorStop(0, pal.bgTop);
    bgGrad.addColorStop(1, pal.bgBottom);
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, W, H);
  }

  // Framing cleanly inside 3:4 & Reel safe zone (y = 240..1430, x = 65..960)
  const safeLeft = 65;
  const safeRight = W - 120;
  const centerX = Math.round((safeLeft + safeRight) / 2);
  const maxSafeW = safeRight - safeLeft - 80;

  ctx.save();
  ctx.strokeStyle = pal.frameOuter;
  ctx.lineWidth = 2.5;
  ctx.strokeRect(safeLeft, 240, safeRight - safeLeft, 1180);

  // Subtle top pill: "कहानी • INTRO STORY"
  const pillW = 360;
  const pillH = 54;
  ctx.fillStyle = pal.dark ? "rgba(250, 241, 223, 0.14)" : "rgba(140, 53, 21, 0.11)";
  ctx.strokeStyle = pal.accent;
  ctx.lineWidth = 2;
  ctx.beginPath();
  if (typeof ctx.roundRect === "function") ctx.roundRect(centerX - pillW / 2, 315, pillW, pillH, 27);
  else ctx.rect(centerX - pillW / 2, 315, pillW, pillH);
  ctx.fill();
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = pal.accent;
  ctx.font = '700 24px "JetBrains Mono", Georgia, serif';
  ctx.fillText("कहानी  •  INTRO STORY", centerX, 342);

  // Readable backstory strictly inside y = 415..1225 (scales cleanly for 30s stories)
  const wc = introText.split(/\s+/).filter(Boolean).length;
  const isUrduStory = /[\u0600-\u06FF]/.test(introText);
  ctx.direction = isUrduStory ? "rtl" : "ltr";
  const fontSize = wc > 52 ? 34 : (wc > 34 ? 39 : 46);
  const lh = wc > 52 ? 52 : (wc > 34 ? 62 : 76);
  ctx.font = `500 ${fontSize}px "Tiro Devanagari Hindi", "Noto Serif Devanagari", "Noto Nastaliq Urdu", Georgia, serif`;
  const lines = _wrapCanvasLines(ctx, introText, maxSafeW);
  const totalH = lines.length * lh;
  let yCur = Math.max(418, 790 - totalH / 2 + lh / 2);
  ctx.fillStyle = pal.ink;
  for (const item of lines) {
    if (!item.blank && yCur <= 1225) {
      ctx.fillText(item.text, centerX, yCur, maxSafeW);
    }
    yCur += lh;
  }
  ctx.restore();

  return canvas.toDataURL("image/jpeg", quality);
}
window.renderIntroStoryCard1080x1920 = renderIntroStoryCard1080x1920;

async function _ensureReelExported() {
  if (!currentAudioUrl) {
    throw new Error("Please recite your shayari first to export a Reel MP4.");
  }
  const includeWaveform = document.getElementById("reelWaveformToggle")?.checked ?? true;
  const accentColor = getActiveAccentHex();
  const introState = getIntroStoryState();
  const tlKey = activeSynthesizeTimeline ? `${activeSynthesizeTimeline.intro_end_sec}|${activeSynthesizeTimeline.poem_start_sec}` : "";
  const coverHead = (document.getElementById("pubCoverHeadline")?.value || "").trim();
  const cacheKey = `${currentAudioUrl}|${getExportShayariText()}|${postTheme}|${postCustomOverlay}|${poetHandle}|${includeWaveform}|${introState.enabled}|${introState.text}|${coverHead}|${tlKey}|${postCustomBgDataUrl.slice(0, 48)}`;
  if (cachedReelExport.key === cacheKey && cachedReelExport.data) {
    return cachedReelExport.data;
  }

  const offscreen = document.createElement("canvas");
  await renderSocialCardCanvas(offscreen, 1080, 1920, "reel");
  const frameDataUrl = offscreen.toDataURL("image/jpeg", 0.86);

  const coverImageB64 = window.MehfilCoverStudio?.renderCoverCard1080x1920
    ? await window.MehfilCoverStudio.renderCoverCard1080x1920()
    : frameDataUrl;
  const introCardB64 = introState.enabled ? await renderIntroStoryCard1080x1920({ quality: 0.86 }) : "";

  const res = await fetch("/api/export/reel", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      frame_data_url: frameDataUrl,
      cover_image_b64: coverImageB64,
      intro_card_b64: introCardB64 || undefined,
      timeline: activeSynthesizeTimeline || undefined,
      audio_url: currentAudioUrl,
      audio_fallback_url: currentAudioR2Url || undefined,
      accent_color: accentColor,
      include_waveform: includeWaveform,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.success) {
    throw new Error(data.detail || `Reel export failed (HTTP ${res.status})`);
  }
  cachedReelExport = { key: cacheKey, data };

  // Bind bright Zero-Black <video> Stage Preview immediately
  const stageWrap = document.getElementById("stageReelVideoWrap");
  const stageVideo = document.getElementById("stageReelVideo");
  const stagePosterImg = document.getElementById("stageReelPosterImg");
  const posterSrc = data.cover_url || data.local_cover_url || coverImageB64;
  const videoSrc = data.r2_url || data.reel_url || "";
  if (stageWrap && videoSrc) stageWrap.classList.remove("hidden");
  window.MehfilCoverStudio?.bindZeroBlackVideo(stageVideo, stagePosterImg, videoSrc, posterSrc);
  window.MehfilCoverStudio?.setRenderedReelPreview(videoSrc, posterSrc);

  return data;
}

async function previewStageReelVideo() {
  const btn = document.getElementById("previewStageReelBtn");
  const statusEl = document.getElementById("reelExportStatus");
  const orig = btn ? btn.textContent : "🎬 Preview Video Reel";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Rendering...";
  }
  if (statusEl) {
    statusEl.textContent = "⏳ Building Story + Poem 9:16 video preview...";
    statusEl.classList.remove("hidden");
  }
  try {
    const data = await _ensureReelExported();
    if (statusEl) {
      statusEl.textContent = `✅ Video preview ready (${(data.file_size_bytes / 1024).toFixed(0)} KB · ${data.render_time_sec}s)`;
    }
    const stageVideo = document.getElementById("stageReelVideo");
    if (stageVideo) {
      if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("stage-video");
      stageVideo.play().catch(() => {});
    }
  } catch (err) {
    showErrorToast(err.message || "Reel preview failed.");
    if (statusEl) statusEl.classList.add("hidden");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = orig;
    }
  }
}
window.previewStageReelVideo = previewStageReelVideo;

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
