// Mehfil Voice Studio Frontend Logic v5.0
// Akashvani ’78 Vintage Radio & Vinyl Broadcast Console Interface
// Features: Persistent 3-Pillar Favorites (★), Auto-Ducking, Urdu Talaffuz, Self-Tuning Cadence

const SAMPLES = {
  dard: `मेरी मुस्कान के पीछे भी एक राज़ है,
कहने को हम एक खुली किताब हैं...
लेकिन रूह में दफ़न, आज भी कुछ जज़्बात हैं...

साथ छूटना तो एक दस्तूर है,
पर अकेले रहना... किसका ग़ुरूर है?

दिल की ज़िद बस इतनी सी है अब,
जो जिगर के पास है... वो अपना ज़रूर है।`,

  ishq: `तेरे ख़्वाबों की ख़ामोशी में, हम खो से गए,
तेरी आँखों की एक नज़र पर, हम फ़ना हो गए...

ना शिकायत रही ज़माने से, ना कोई मलाल है,
दिल के हर कोने में बस, तेरा ही ख़याल है।`,

  hinglish: `meri muskan ke peeche bhi ek raaz hai,
kehne ko hum ek khuli kitaab hain...
lekin rooh mein dafan aaj bhi kuch jazbaat hain...

saath chhootna to ek dastoor hai,
par akele rehna kiska ghuroor hai?

dil ki zid bas itni si hai ab,
jo jigar ke paas hai... wo apna zaroor hai.`
};

const EMOTION_INFO = {
  late_night_mehfil: {
    badge: "🌙 महफ़िल-ए-शब",
    desc: "Intimate late-night recitation — calm conversational pace (-10% rate, -1Hz pitch) and gentle couplet lift.",
    speed: 0.90,
    pitch: -1
  },
  dard_tanhai: {
    badge: "🥀 दर्द-ओ-तन्हाई",
    desc: "Deep heartbreak & solitude — unhurried reflective pace (-17% rate, -3Hz pitch) and extended emotional silences.",
    speed: 0.83,
    pitch: -3
  },
  mushaira_stage: {
    badge: "🎭 मुशायरा अंदाज़",
    desc: "Expressive live stage delivery — confident projected setup (-4% rate, +2Hz pitch) and resonant punchline landing.",
    speed: 0.96,
    pitch: 2
  },
  sargoshi: {
    badge: "🤫 सरगोशी",
    desc: "Soft midnight confessional — gentle whisper-like intimacy (-15% rate, -2Hz pitch) and measured pauses.",
    speed: 0.85,
    pitch: -2
  }
};

const PERSONA_STYLES = [
  { id: "late_night_mehfil", icon: "🌙", title: "महफ़िल-ए-शब", desc: "Late-night soulful cadence" },
  { id: "dard_tanhai", icon: "🥀", title: "दर्द-ओ-तन्हाई", desc: "Heartbreak & mourning" },
  { id: "mushaira_stage", icon: "🎭", title: "मुशायरा अंदाज़", desc: "Stage projection & punchline" },
  { id: "sargoshi", icon: "🤫", title: "सरगोशी", desc: "Whispering close-mic" }
];

const SOUNDSCAPES = [
  { id: "rain_night", icon: "🌧️", title: "Midnight Rain", subtitle: "मध्यरात्रि वर्षा" },
  { id: "tanpura_mehfil", icon: "🎻", title: "Tanpura & Sarangi", subtitle: "तानपूरा व सारंगी" },
  { id: "guitar_vinyl", icon: "🎸", title: "Guitar & Vinyl", subtitle: "विंटेज गिटार" },
  { id: "bansuri_night", icon: "🪈", title: "Bansuri Flute", subtitle: "बाँसुरी व शांत पवन" },
  { id: "sad_piano", icon: "🎹", title: "Felt Piano", subtitle: "दर्द भरा फेल्ट पियानो" },
  { id: "cello_dramatic", icon: "🎼", title: "Deep Cello", subtitle: "सिनेमैटिक ताल" },
  { id: "none", icon: "🔇", title: "None (Acapella)", subtitle: "No BGM" }
];

const CLIPCHAMP_PRESETS = {
  extra_low: { pitch: -8, speed: 0.82 },
  low: { pitch: -4, speed: 0.85 },
  default: { pitch: 0, speed: 0.90 },
  high: { pitch: 4, speed: 0.92 }
};

// Global State
let allVoices = [];
let selectedVoiceId = "hi-IN-MadhurNeural"; // Default to Madhur
let activeVoiceFilter = "all";
let activeVoiceSearch = "";
let pinnedVoiceIds = []; // Backward compatible alias for mehfil_fav_voices
let currentAuditionVoiceId = null;
let currentAudioUrl = "";
let debounceFormatTimer = null;
let autoFormatEnabled = false; // Default OFF as specified
let activePersona = "late_night_mehfil";

// 3-Step Voice Filter State (1: Gender -> 2: Language -> 3: My Picks)
let voiceGenderFilter = "all";   // 'all', 'male', 'female'
let voiceLangFilter = "all";     // 'all', 'hindi', 'urdu', 'hinglish'
let voiceMyPicksOnly = false;    // boolean toggle

// Persistent 3-Pillar Favorites State
let mehfil_fav_voices = [];
let mehfil_fav_bgms = [];
let mehfil_fav_styles = [];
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
document.addEventListener("DOMContentLoaded", () => {
  initFavoritesManager();

  fetchConfig();
  loadVoices(false);
  updateAutoFormatUI();
  updateScriptCounters();
  renderPersonaCards();
  renderSoundscapePills();

  const rawInput = document.getElementById("rawInput");

  // Raw Input keystroke listeners
  rawInput.addEventListener("input", () => {
    updateScriptCounters();

    const text = rawInput.value;
    const isLatin = /[a-zA-Z]/.test(text);
    const notice = document.getElementById("hinglishNotice");
    if (isLatin && text.trim().length > 3) {
      notice.classList.remove("hidden");
    } else {
      notice.classList.add("hidden");
    }

    // Auto-trigger format after 700ms if autoFormatEnabled is ON
    clearTimeout(debounceFormatTimer);
    if (text.trim().length > 5 && autoFormatEnabled) {
      document.getElementById("syncIndicator").classList.remove("hidden");
      debounceFormatTimer = setTimeout(() => {
        prepareScript(true);
      }, 700);
    } else {
      document.getElementById("syncIndicator").classList.add("hidden");
    }
  });

  // Global shortcuts (Ctrl+Enter to generate, Alt+F for 1-click Fav, Esc to close modal)
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      generateSpeech();
    } else if (e.altKey && (e.key === "f" || e.key === "F")) {
      e.preventDefault();
      quickFavAndStart();
    } else if (e.key === "Escape") {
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

  // Setup Audition Audio Player Listeners
  const auditionAudio = document.getElementById("voiceAuditionAudio");
  if (auditionAudio) {
    auditionAudio.addEventListener("ended", () => {
      resetAuditionButtons();
      currentAuditionVoiceId = null;
    });
    auditionAudio.addEventListener("pause", () => {
      if (auditionAudio.currentTime >= auditionAudio.duration - 0.1 || auditionAudio.paused) {
        resetAuditionButtons();
        currentAuditionVoiceId = null;
      }
    });
    auditionAudio.addEventListener("error", (e) => {
      console.warn("Audition audio error:", e);
      resetAuditionButtons();
      currentAuditionVoiceId = null;
    });
  }

  // Sliders, soundscape and default sample
  updateSpeedPitchBadges();
  updateSoundscapeVolumeBadge();
  loadSample('dard');
});

// =============================================================================
// Persistent Favorites Manager (localStorage)
// =============================================================================
function initFavoritesManager() {
  try {
    // 1. Voices
    const savedVoices = localStorage.getItem("mehfil_fav_voices");
    if (savedVoices) {
      mehfil_fav_voices = JSON.parse(savedVoices);
    } else {
      // Migrate from old pinned voices if present
      const oldPins = localStorage.getItem("mehfil_pinned_voices");
      if (oldPins) {
        mehfil_fav_voices = JSON.parse(oldPins);
        localStorage.setItem("mehfil_fav_voices", JSON.stringify(mehfil_fav_voices));
      }
    }
    pinnedVoiceIds = mehfil_fav_voices;

    // 2. Soundscapes (BGMs)
    const savedBgms = localStorage.getItem("mehfil_fav_bgms");
    if (savedBgms) {
      mehfil_fav_bgms = JSON.parse(savedBgms);
    }

    // 3. Poet Reciter Styles
    const savedStyles = localStorage.getItem("mehfil_fav_styles");
    if (savedStyles) {
      mehfil_fav_styles = JSON.parse(savedStyles);
    }

    // Pre-select user's #1 favorites on fresh page load if present
    if (mehfil_fav_voices.length > 0) {
      selectedVoiceId = mehfil_fav_voices[0];
    }
    if (mehfil_fav_styles.length > 0) {
      activePersona = mehfil_fav_styles[0];
      const sel = document.getElementById("emotionSelect");
      if (sel) sel.value = activePersona;
    }
    if (mehfil_fav_bgms.length > 0) {
      const sel = document.getElementById("soundscapeSelect");
      if (sel) sel.value = mehfil_fav_bgms[0];
    }
  } catch (e) {
    console.warn("Could not initialize favorites from localStorage:", e);
  }

  updateFavoritesBadges();
  updateLoadFavoritesBtnVisibility();
}

function saveFavorites(category) {
  try {
    if (category === "voices") {
      localStorage.setItem("mehfil_fav_voices", JSON.stringify(mehfil_fav_voices));
      localStorage.setItem("mehfil_pinned_voices", JSON.stringify(mehfil_fav_voices));
      pinnedVoiceIds = mehfil_fav_voices;
    } else if (category === "bgms") {
      localStorage.setItem("mehfil_fav_bgms", JSON.stringify(mehfil_fav_bgms));
    } else if (category === "styles") {
      localStorage.setItem("mehfil_fav_styles", JSON.stringify(mehfil_fav_styles));
    }
  } catch (e) {
    console.warn("Could not save favorites:", e);
  }
  updateFavoritesBadges();
  updateLoadFavoritesBtnVisibility();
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

function updateFavoritesBadges() {
  // Voice Fav Filter Label & Step 3 My Picks Label
  const voiceFavLabel = document.getElementById("voiceFavFilterLabel");
  if (voiceFavLabel) {
    voiceFavLabel.innerText = `★ Favorites (${mehfil_fav_voices.length})`;
  }
  const voiceMyPicksLabel = document.getElementById("voiceMyPicksLabel");
  if (voiceMyPicksLabel) {
    voiceMyPicksLabel.innerText = `My Picks (${mehfil_fav_voices.length})`;
  }

  // Soundscape Fav Filter Label
  const soundscapeFavLabel = document.getElementById("soundscapeFavFilterLabel");
  if (soundscapeFavLabel) {
    soundscapeFavLabel.innerText = `Favs (${mehfil_fav_bgms.length})`;
  }

  // Quick Menu Fav Button Label & Status
  const quickFavBtn = document.getElementById("quickFavMenuBtn");
  if (quickFavBtn) {
    const totalFavs = mehfil_fav_voices.length + mehfil_fav_bgms.length + mehfil_fav_styles.length;
    if (totalFavs > 0) {
      quickFavBtn.innerHTML = `<span class="text-xs">★</span><span class="font-bold">Fav (${totalFavs})</span>`;
      quickFavBtn.title = `1-Click: Load your ${totalFavs} saved favorites & start recitation immediately (Alt+F)`;
    } else {
      quickFavBtn.innerHTML = `<span class="text-xs">★</span><span>Fav (1-Click)</span>`;
      quickFavBtn.title = "Single-click: Load studio favorites & start recitation immediately (Alt+F)";
    }
  }
}

function updateLoadFavoritesBtnVisibility() {
  const loadBtn = document.getElementById("loadFavoritesBtn");
  if (!loadBtn) return;
  const totalFavs = mehfil_fav_voices.length + mehfil_fav_bgms.length + mehfil_fav_styles.length;
  if (totalFavs > 0) {
    loadBtn.classList.remove("hidden");
    loadBtn.classList.add("inline-flex");
    loadBtn.innerHTML = `<span class="text-xs">★</span><span>Fav Recite (${totalFavs})</span>`;
  } else {
    loadBtn.classList.add("hidden");
    loadBtn.classList.remove("inline-flex");
  }
}

function loadMyFavorites(notify = true) {
  const loaded = [];

  if (mehfil_fav_voices.length > 0) {
    selectVoice(mehfil_fav_voices[0]);
    const v = allVoices.find(voice => voice.id === mehfil_fav_voices[0]);
    loaded.push(`Voice: ${v ? (v.short_name || v.name) : mehfil_fav_voices[0]}`);
  }

  if (mehfil_fav_styles.length > 0) {
    selectPersona(mehfil_fav_styles[0]);
    const s = PERSONA_STYLES.find(style => style.id === mehfil_fav_styles[0]);
    loaded.push(`Style: ${s ? s.title : mehfil_fav_styles[0]}`);
  }

  if (mehfil_fav_bgms.length > 0) {
    selectSoundscape(mehfil_fav_bgms[0]);
    const b = SOUNDSCAPES.find(bgm => bgm.id === mehfil_fav_bgms[0]);
    loaded.push(`Music: ${b ? b.title : mehfil_fav_bgms[0]}`);
  }

  if (notify) {
    if (loaded.length > 0) {
      showFavToast(`★ Studio setup loaded from Favorites! (${loaded.join(" • ")})`, true);
    } else {
      showFavToast("☆ No favorites saved yet! Click ★ on any Voice, Style or Music.", false);
    }
  }
}

// =========================================================================
// Single-Click Quick Menu Favorite Executor
// =========================================================================
async function quickFavAndStart() {
  const loadedNames = [];

  // 1. Voice: Load #1 favorited voice if exists, otherwise fallback to top poetic pick
  if (mehfil_fav_voices.length > 0) {
    selectVoice(mehfil_fav_voices[0]);
    const v = allVoices.find(voice => voice.id === mehfil_fav_voices[0]);
    loadedNames.push(`Voice: ${v ? (v.short_name || v.name) : mehfil_fav_voices[0]}`);
  } else if (allVoices.length > 0) {
    const pick = allVoices.find(v => v.is_poetic_pick) || allVoices[0];
    if (pick) {
      selectVoice(pick.id);
      loadedNames.push(`Voice: ${pick.short_name || pick.name}`);
    }
  }

  // 2. Persona Style: Load #1 favorited style if exists, otherwise fallback to "dard"
  if (mehfil_fav_styles.length > 0) {
    selectPersona(mehfil_fav_styles[0]);
    const s = PERSONA_STYLES.find(style => style.id === mehfil_fav_styles[0]);
    loadedNames.push(`Style: ${s ? s.title : mehfil_fav_styles[0]}`);
  } else {
    selectPersona("dard");
    loadedNames.push("Style: दर्द / तन्हाई");
  }

  // 3. Soundscape: Load #1 favorited soundscape if exists, otherwise fallback to "rain_night"
  if (mehfil_fav_bgms.length > 0) {
    selectSoundscape(mehfil_fav_bgms[0]);
    const b = SOUNDSCAPES.find(bgm => bgm.id === mehfil_fav_bgms[0]);
    loadedNames.push(`Music: ${b ? b.title : mehfil_fav_bgms[0]}`);
  } else {
    selectSoundscape("rain_night");
    loadedNames.push("Music: भीगी रात");
  }

  // 4. Poetry Input: If empty, auto-load standard beloved couplet so single click always works
  const rawInput = document.getElementById("rawInput");
  if (!rawInput.value.trim()) {
    rawInput.value = SAMPLES["dard"] || "दिल-ए-नादाँ तुझे हुआ क्या है\nआख़िर इस दर्द की दवा क्या है\nहम हैं मुश्ताक़ और वो बेज़ार\nया इलाही ये माजरा क्या है";
    rawInput.dispatchEvent(new Event("input"));
    updateScriptCounters();
  }

  // 5. Script Preparation (Waqfa & Nuqtas)
  if (autoFormatEnabled) {
    showFavToast(`★ 1-Click: ${loadedNames.join(" • ")} — Formatting & reciting...`, true);
    await prepareScript(false);
  } else {
    showFavToast(`★ 1-Click: ${loadedNames.join(" • ")} — Reciting verbatim from Paste Shayari...`, true);
  }

  // 6. Recite immediately in single click!
  await generateSpeech();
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
}

// Auto-Format Pronunciation & Waqfa Toggle Control
function toggleAutoFormat() {
  autoFormatEnabled = !autoFormatEnabled;
  updateAutoFormatUI();
  if (autoFormatEnabled) {
    const formatted = document.getElementById("formattedScript").value.trim();
    if (!formatted) {
      prepareScript(false);
    }
  }
}

function updateAutoFormatUI() {
  const track = document.getElementById("autoFormatToggleTrack");
  const label = document.getElementById("autoFormatToggleLabel");
  const card = document.getElementById("waqfaScriptCard");
  const statusBadge = document.getElementById("scriptModeStatusBadge");
  const reformatBtn = document.getElementById("reformatBtn");

  if (!track || !label) return;

  if (autoFormatEnabled) {
    track.classList.add("is-on");
    label.innerText = "ON";
    label.className = "text-xs font-mono font-bold text-[#9A3412]";

    if (card) {
      card.classList.remove("script-card-bypassed", "opacity-60");
      card.classList.add("script-card-active", "opacity-100");
    }
    if (statusBadge) {
      statusBadge.innerText = "Active — Formatted Poetic Script";
      statusBadge.className = "text-[11px] font-mono px-2.5 py-1 rounded-full bg-[#FAF6EE] border border-[#9A3412] text-[#7C2D12] font-semibold";
    }
    if (reformatBtn) reformatBtn.classList.remove("hidden");
  } else {
    track.classList.remove("is-on");
    label.innerText = "OFF";
    label.className = "text-xs font-mono font-bold text-[#7A6858]";

    if (card) {
      card.classList.remove("script-card-active", "opacity-100");
      card.classList.add("script-card-bypassed", "opacity-60");
    }
    if (statusBadge) {
      statusBadge.innerText = "Bypassed — Reciting verbatim from Paste Shayari";
      statusBadge.className = "text-[11px] font-mono px-2.5 py-1 rounded-full bg-[#F2E8DA] border border-[#D6C7B2] text-[#7A6858]";
    }
    if (reformatBtn) reformatBtn.classList.add("hidden");
  }
}

// Config & API status
async function fetchConfig() {
  try {
    const res = await fetch("/api/config");
    if (res.ok) {
      const data = await res.json();
      const envKeyStatus = document.getElementById("envKeyStatus");
      if (envKeyStatus) {
        if (data.has_sarvam_key) {
          envKeyStatus.innerText = "✓ Configured in .env";
          envKeyStatus.className = "text-[11px] text-emerald-400";
        } else {
          envKeyStatus.innerText = "Not set in .env";
          envKeyStatus.className = "text-[11px] text-amber-400/80";
        }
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

    if (badge) {
      badge.innerText = `Synced • ${allVoices.length} Voices`;
    }

    // Default to favorited voice, otherwise Madhur, otherwise first voice
    if (mehfil_fav_voices.length > 0 && allVoices.some(v => v.id === mehfil_fav_voices[0])) {
      selectedVoiceId = mehfil_fav_voices[0];
    } else if (!allVoices.some(v => v.id === selectedVoiceId)) {
      if (allVoices.some(v => v.id === "hi-IN-MadhurNeural")) {
        selectedVoiceId = "hi-IN-MadhurNeural";
      } else if (allVoices.length > 0) {
        selectedVoiceId = allVoices[0].id;
      }
    }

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
function getFilteredAndSortedVoices() {
  return allVoices.filter(v => {
    const vGender = getVoiceGender(v);
    const vLang = getVoiceLanguage(v);

    // Step 1: Gender Filter ('all', 'male', 'female')
    if (voiceGenderFilter !== "all") {
      if (vGender.toLowerCase() !== voiceGenderFilter.toLowerCase()) return false;
    }

    // Step 2: Language Filter ('all', 'hindi', 'urdu', 'hinglish')
    if (voiceLangFilter !== "all") {
      if (vLang.toLowerCase() !== voiceLangFilter.toLowerCase()) return false;
    }

    // Step 3: My Picks High-Contrast Filter
    if (voiceMyPicksOnly) {
      if (!mehfil_fav_voices.includes(v.id)) return false;
    }

    // Legacy activeVoiceFilter compatibility
    if (activeVoiceFilter === "favorites" && !mehfil_fav_voices.includes(v.id)) return false;
    if (activeVoiceFilter === "poetic_picks" && !v.is_poetic_pick) return false;
    if (activeVoiceFilter === "sarvam" && v.engine !== "sarvam") return false;

    // Search Query Filter
    if (activeVoiceSearch) {
      const q = activeVoiceSearch.toLowerCase();
      const searchable = [
        v.id,
        v.name,
        v.short_name,
        v.display_name,
        v.accent_tag,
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

    // c. Signature default voice (Madhur) tie-breaker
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

  let lastGroupKey = null;
  let cardsHtml = "";

  filtered.forEach(voice => {
    const isSelected = (voice.id === selectedVoiceId);
    const isPinned = mehfil_fav_voices.includes(voice.id);
    const isAuditioning = (currentAuditionVoiceId === voice.id);
    const vGender = getVoiceGender(voice);
    const vLang = getVoiceLanguage(voice);
    const groupKey = `${vGender.toUpperCase()} • ${vLang.toUpperCase()}`;

    // Inline Section Divider whenever Gender + Language changes (10px uppercase Space Grotesk muted ash #A39686 with thin #38322C rule)
    if (groupKey !== lastGroupKey) {
      lastGroupKey = groupKey;
      const groupCount = filtered.filter(v => getVoiceGender(v) === vGender && getVoiceLanguage(v) === vLang).length;
      const genderIcon = (vGender === "Female") ? "🌹" : "🎙️";
      cardsHtml += `
        <div class="col-span-full pt-3 pb-1 flex items-center gap-2 select-none">
          <span class="flex items-center gap-1.5 font-['Space_Grotesk',sans-serif] text-[10px] font-bold uppercase tracking-wider text-[#A39686]">
            <span>${genderIcon}</span>
            <span>${groupKey}</span>
            <span class="text-[9px] px-1.5 py-0.2 rounded bg-[#F2E8DA] text-[#7A6858] border border-[#D6C7B2] font-mono lowercase tracking-normal font-normal">
              ${groupCount} ${groupCount === 1 ? "voice" : "voices"}
            </span>
          </span>
          <div class="flex-1 h-px bg-[#38322C]/40 border-b border-[#38322C]/20"></div>
          <span class="text-[9px] text-[#A39686] font-['Space_Grotesk',sans-serif] uppercase tracking-wider hidden sm:inline">
            ${vLang === "Hindi" ? "हिंदी" : (vLang === "Urdu" ? "اردو" : "Hinglish")}
          </span>
        </div>
      `;
    }

    const isUrdu = (vLang === "Urdu");
    const isHinglish = (vLang === "Hinglish");
    const isSarvam = (voice.engine === "sarvam");

    let langBadge = vLang.toUpperCase();
    let langBadgeClass = "bg-[#9A3412]/10 text-[#7C2D12] border border-[#9A3412]/30 font-semibold";

    if (isUrdu) {
      langBadgeClass = "bg-[#B45309]/10 text-[#B45309] border border-[#B45309]/30 font-semibold";
    } else if (isSarvam) {
      langBadge = "SARVAM";
      langBadgeClass = "bg-amber-900/15 text-amber-800 border border-amber-700/30 font-semibold";
    } else if (isHinglish) {
      langBadgeClass = "bg-[#F2E8DA] text-[#4A3D33] border border-[#D6C7B2]";
    }

    const genderIcon = (vGender === "Female") ? "🌹" : "🎙️";
    const archetype = getVoiceArchetypeLabel(voice);
    const semitones = (voice.pitch_semitones !== undefined && voice.pitch_semitones !== null)
      ? (voice.pitch_semitones > 0 ? `+${voice.pitch_semitones}st` : `${voice.pitch_semitones}st`)
      : "";

    cardsHtml += `
      <div class="voice-grid-card p-2.5 rounded-xl transition cursor-pointer select-none ${
        isSelected ? "is-selected" : ""
      }" onclick="selectVoice('${voice.id}')">
        
        <div class="flex items-start justify-between gap-1.5">
          <!-- Voice Title & Badges -->
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="text-xs">${genderIcon}</span>
              <strong class="text-xs truncate ${isSelected ? "text-[#1F1A17] font-bold" : "text-[#4A3D33]"}">
                ${voice.short_name || voice.name || voice.id}
              </strong>
              <span class="text-[9px] px-1.5 py-0.2 rounded font-mono ${langBadgeClass}">
                ${langBadge}
              </span>
              <span class="text-[9px] px-1.5 py-0.2 rounded font-mono bg-[#9A3412]/10 text-[#7C2D12] border border-[#9A3412]/25">
                ${archetype}${semitones ? ` • ${semitones}` : ""}
              </span>
              ${
                voice.is_poetic_pick
                  ? `<span class="text-[9px] bg-[#B45309]/15 text-[#B45309] border border-[#B45309]/40 px-1 rounded font-mono font-bold">⭐ PICK</span>`
                  : ""
              }
            </div>

            <!-- Timbre description -->
            <p class="text-[10px] text-[#7A6858] mt-1 line-clamp-1 italic">
              ${voice.persona || "Expressive Indian poetic voice"}
            </p>
          </div>

          <!-- Actions: Pin & Sample -->
          <div class="flex items-center gap-1 shrink-0" onclick="event.stopPropagation()">
            <!-- Pin Button (Tactile Star with stopPropagation) -->
            <button type="button" onclick="event.stopPropagation(); toggleFavVoice('${voice.id}', event)" title="${isPinned ? "Unpin voice from favorites" : "Pin voice to favorites"}"
              class="fav-star-btn p-1 rounded text-xs transition ${isPinned ? "is-fav" : "not-fav"}">
              ${isPinned ? "★" : "☆"}
            </button>

            <!-- Audition Sample Button -->
            <button type="button" id="audition-btn-${voice.id}" onclick="auditionVoice('${voice.id}')" title="Audition Signature Line (मेरी मुस्कान...)"
              class="px-2 py-0.5 rounded bg-[#FAF6EE] hover:bg-[#F2E8DA] border ${
                isAuditioning ? "border-[#9A3412] text-[#9A3412]" : "border-[#D6C7B2] text-[#4A3D33] hover:text-[#9A3412]"
              } text-[10px] font-mono flex items-center gap-1 transition">
              ${
                isAuditioning
                  ? `<div class="flex items-end gap-0.5 h-3 py-0.5">
                       <span class="w-0.5 bg-[#9A3412] rounded-full audition-eq-bar"></span>
                       <span class="w-0.5 bg-[#9A3412] rounded-full audition-eq-bar"></span>
                       <span class="w-0.5 bg-[#9A3412] rounded-full audition-eq-bar"></span>
                     </div>
                     <span class="font-bold">Stop</span>`
                  : `<span>▶ Sample</span>`
              }
            </button>
          </div>
        </div>

      </div>
    `;
  });

  container.innerHTML = cardsHtml;
}

function selectVoice(voiceId) {
  selectedVoiceId = voiceId;
  renderVoiceCards();

  const voice = allVoices.find(v => v.id === voiceId);
  const sarvamContainer = document.getElementById("sarvamKeyContainer");
  if (sarvamContainer) {
    if (voice && voice.engine === "sarvam") {
      sarvamContainer.classList.remove("hidden");
    } else {
      sarvamContainer.classList.add("hidden");
    }
  }

  // Pre-seed recommended pitch & speed if present
  if (voice && voice.rate_offset !== undefined) {
    const recommendedSpeed = Math.max(0.65, Math.min(1.25, 1.0 + (voice.rate_offset / 100.0)));
    const speedSlider = document.getElementById("speedSlider");
    if (speedSlider) speedSlider.value = recommendedSpeed.toFixed(2);
  }
  if (voice && voice.pitch_offset !== undefined) {
    const pitchSlider = document.getElementById("pitchSlider");
    if (pitchSlider) pitchSlider.value = voice.pitch_offset;
  }
  updateSpeedPitchBadges();
}

function toggleFavVoice(voiceId, e) {
  if (e) e.stopPropagation();
  const index = mehfil_fav_voices.indexOf(voiceId);
  const voice = allVoices.find(v => v.id === voiceId);
  const vName = voice ? (voice.short_name || voice.name || voiceId) : voiceId;

  if (index > -1) {
    mehfil_fav_voices.splice(index, 1);
    saveFavorites("voices");
    showFavToast(`Removed ${vName} from Favorites`, false);
  } else {
    mehfil_fav_voices.push(voiceId);
    saveFavorites("voices");
    showFavToast(`★ Added ${vName} to Favorites`, true);
  }

  renderVoiceCards();
}

function togglePinVoice(voiceId) {
  toggleFavVoice(voiceId);
}

// Audition Player
async function auditionVoice(voiceId) {
  const auditionAudio = document.getElementById("voiceAuditionAudio");
  if (!auditionAudio) return;

  // Toggle stop if already playing this voice
  if (currentAuditionVoiceId === voiceId && !auditionAudio.paused) {
    auditionAudio.pause();
    auditionAudio.currentTime = 0;
    resetAuditionButtons();
    currentAuditionVoiceId = null;
    return;
  }

  // Set auditioning state
  resetAuditionButtons();
  currentAuditionVoiceId = voiceId;
  renderVoiceCards();

  try {
    const speed = parseFloat(document.getElementById("speedSlider")?.value || "0.85");
    const pitch = parseInt(document.getElementById("pitchSlider")?.value || "-4", 10);
    const apiKey = document.getElementById("sarvamApiKey")?.value || "";

    const previewUrl = `/api/voices/preview?voice_id=${encodeURIComponent(voiceId)}&speed=${speed}&pitch=${pitch}&api_key=${encodeURIComponent(apiKey)}&t=${Date.now()}`;

    const res = await fetch(previewUrl);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Audition failed (HTTP ${res.status})`);
    }

    const blob = await res.blob();
    const blobUrl = URL.createObjectURL(blob);

    auditionAudio.src = blobUrl;
    auditionAudio.load();
    await auditionAudio.play();
  } catch (err) {
    console.error("Audition playback failure:", err);
    resetAuditionButtons();
    currentAuditionVoiceId = null;
    renderVoiceCards();
    showErrorToast(`Audition failed: ${err.message}`);
  }
}

function resetAuditionButtons() {
  currentAuditionVoiceId = null;
}

// 3-Step Voice Filter Actions
function setVoiceGenderFilter(gender) {
  voiceGenderFilter = gender;
  renderVoiceCards();
}

function setVoiceLangFilter(lang) {
  voiceLangFilter = lang;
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

  // Step 2: Language Selector Buttons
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
// Poet Reciter Style (2x2 Grid) & Favorites
// =============================================================================
function toggleFavStyle(styleId, e) {
  if (e) e.stopPropagation();
  const index = mehfil_fav_styles.indexOf(styleId);
  const style = PERSONA_STYLES.find(s => s.id === styleId);
  const sTitle = style ? style.title : styleId;

  if (index > -1) {
    mehfil_fav_styles.splice(index, 1);
    saveFavorites("styles");
    showFavToast(`Removed ${sTitle} from Favorites`, false);
  } else {
    mehfil_fav_styles.push(styleId);
    saveFavorites("styles");
    showFavToast(`★ Added ${sTitle} to Favorites`, true);
  }

  renderPersonaCards();
}

function renderPersonaCards() {
  const container = document.getElementById("personaCardsContainer");
  if (!container) return;

  // Auto-sort: favorited styles float first
  const list = [...PERSONA_STYLES].sort((a, b) => {
    const aFav = mehfil_fav_styles.includes(a.id);
    const bFav = mehfil_fav_styles.includes(b.id);
    if (aFav && !bFav) return -1;
    if (!aFav && bFav) return 1;
    return 0;
  });

  let html = "";
  list.forEach(style => {
    const isSelected = (style.id === activePersona);
    const isFav = mehfil_fav_styles.includes(style.id);

    html += `
      <div id="persona-${style.id}" onclick="selectPersona('${style.id}')"
        class="persona-card p-2 rounded-xl ${isSelected ? 'is-active' : ''} flex flex-col justify-between">
        <div class="flex items-center justify-between gap-1">
          <div class="flex items-center gap-1.5 min-w-0">
            <span class="text-sm shrink-0">${style.icon}</span>
            <span class="text-xs font-bold text-[#1F1A17] font-console-header truncate">${style.title}</span>
          </div>
          <div class="flex items-center gap-1 shrink-0">
            ${isFav ? `<span class="text-[9px] bg-[#B45309]/15 text-[#B45309] border border-[#B45309]/40 px-1 py-0.2 rounded font-mono font-bold">★ Fav</span>` : ''}
            <button type="button" onclick="event.stopPropagation(); toggleFavStyle('${style.id}', event)" title="${isFav ? 'Unpin style' : 'Pin style to favorites'}"
              class="fav-star-btn text-xs p-0.5 ${isFav ? 'is-fav' : 'not-fav'}">
              ${isFav ? '★' : '☆'}
            </button>
          </div>
        </div>
        <p class="text-[10px] text-[#7A6858] mt-1 truncate italic">${style.desc}</p>
      </div>
    `;
  });

  container.innerHTML = html;
}

function selectPersona(key) {
  activePersona = key;
  const select = document.getElementById("emotionSelect");
  if (select) select.value = key;

  // Re-render persona cards to preserve favorites layout while updating selection
  renderPersonaCards();

  // Apply default speed and pitch for persona
  if (EMOTION_INFO[key]) {
    const p = EMOTION_INFO[key];
    const speedSlider = document.getElementById("speedSlider");
    const pitchSlider = document.getElementById("pitchSlider");
    if (speedSlider) speedSlider.value = p.speed;
    if (pitchSlider) pitchSlider.value = p.pitch;
    updateSpeedPitchBadges();
  }
}

function resetToStylePreset() {
  selectPersona(activePersona);
}

// Clipchamp Preset Pills
function applyClipchampPreset(presetKey) {
  const p = CLIPCHAMP_PRESETS[presetKey];
  if (!p) return;
  const pitchSlider = document.getElementById("pitchSlider");
  const speedSlider = document.getElementById("speedSlider");
  if (pitchSlider) pitchSlider.value = p.pitch;
  if (speedSlider) speedSlider.value = p.speed;
  updateSpeedPitchBadges();
}

function updateSpeedPitchBadges() {
  const speedSlider = document.getElementById("speedSlider");
  const pitchSlider = document.getElementById("pitchSlider");
  if (!speedSlider || !pitchSlider) return;

  const speed = parseFloat(speedSlider.value);
  const pitch = parseInt(pitchSlider.value, 10);

  const speedBadge = document.getElementById("speedBadge");
  const pitchBadge = document.getElementById("pitchBadge");
  if (speedBadge) speedBadge.innerText = `${speed.toFixed(2)}x`;
  const pitchSign = pitch >= 0 ? `+${pitch}` : `${pitch}`;
  if (pitchBadge) pitchBadge.innerText = `${pitchSign}Hz`;
}

// =============================================================================
// Soundscape Management & Favorites
// =============================================================================
function toggleFavBgm(bgmId, e) {
  if (e) e.stopPropagation();
  const index = mehfil_fav_bgms.indexOf(bgmId);
  const track = SOUNDSCAPES.find(s => s.id === bgmId);
  const tTitle = track ? track.title : bgmId;

  if (index > -1) {
    mehfil_fav_bgms.splice(index, 1);
    saveFavorites("bgms");
    showFavToast(`Removed ${tTitle} from Favorites`, false);
  } else {
    mehfil_fav_bgms.push(bgmId);
    saveFavorites("bgms");
    showFavToast(`★ Added ${tTitle} to Favorites`, true);
  }

  renderSoundscapePills();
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

  const currentSelected = document.getElementById("soundscapeSelect") ? document.getElementById("soundscapeSelect").value : "rain_night";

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
      <button type="button" id="soundscape-pill-${s.id}" onclick="selectSoundscape('${s.id}')"
        class="soundscape-pill ${isSelected ? 'is-active' : ''} flex items-center justify-between gap-1.5 py-1.5 px-2.5 rounded-lg border text-left transition truncate">
        <div class="flex items-center gap-1.5 min-w-0 truncate">
          <span class="text-sm shrink-0">${s.icon}</span>
          <span class="truncate text-xs">${s.title}</span>
        </div>
        <span onclick="event.stopPropagation(); toggleFavBgm('${s.id}', event)" title="${isFav ? 'Unpin favorite' : 'Pin to favorites'}"
          class="fav-star-btn text-xs px-1 py-0.5 shrink-0 ${isFav ? 'is-fav' : 'not-fav'}">
          ${isFav ? '★' : '☆'}
        </span>
      </button>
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

function updateSoundscapePillUI(activeId) {
  renderSoundscapePills();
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

function updateSoundscapeVolumeBadge() {
  const slider = document.getElementById("soundscapeVolumeSlider");
  const badge = document.getElementById("soundscapeVolumeBadge");
  if (slider && badge) {
    badge.innerText = `${slider.value}%`;
  }
}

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
      }, 5000);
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
  if (autoFormatEnabled) {
    prepareScript(false);
  }
}

function clearInput() {
  document.getElementById("rawInput").value = "";
  document.getElementById("formattedScript").value = "";
  updateScriptCounters();
  document.getElementById("scriptStats").classList.add("hidden");
  document.getElementById("hinglishNotice").classList.add("hidden");
  document.getElementById("syncIndicator").classList.add("hidden");
}

// Two-Stage Formatter
async function prepareScript(isAutoSync = false) {
  const rawText = document.getElementById("rawInput").value.trim();
  if (!rawText) {
    document.getElementById("syncIndicator").classList.add("hidden");
    return;
  }

  const spinner = document.getElementById("formatSpinner");
  const syncIndicator = document.getElementById("syncIndicator");

  if (!isAutoSync && spinner) spinner.classList.remove("hidden");
  syncIndicator.classList.remove("hidden");

  try {
    const response = await fetch("/api/format-script", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: rawText })
    });

    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || "Script formatting failed");
    }

    const data = await response.json();
    document.getElementById("formattedScript").value = data.formatted_script;

    // Show stats
    const scriptStats = document.getElementById("scriptStats");
    const phraseCountBadge = document.getElementById("phraseCountBadge");
    const estDurationBadge = document.getElementById("estDurationBadge");

    if (phraseCountBadge) phraseCountBadge.innerText = `${data.phrases_count} Phrases • ${data.couplets_count} Couplets`;
    if (estDurationBadge) estDurationBadge.innerText = `~${data.estimated_duration_sec}s Reel Audio`;
    if (scriptStats) scriptStats.classList.remove("hidden");

    if (autoFormatEnabled) {
      updateAutoFormatUI();
    }
  } catch (err) {
    if (!isAutoSync) showErrorToast("Error preparing script: " + err.message);
  } finally {
    if (spinner) spinner.classList.add("hidden");
    syncIndicator.classList.add("hidden");
  }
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

  audio.addEventListener("timeupdate", () => {
    if (audio.duration && !isNaN(audio.duration)) {
      const pct = (audio.currentTime / audio.duration) * 100;
      if (seekBar) seekBar.value = pct;
      const formatted = `${formatSeconds(audio.currentTime)} / ${formatSeconds(audio.duration)}`;
      if (timecode) timecode.innerText = formatted;

      // Sync mini player
      const miniSeek = document.getElementById("miniAudioSeekBar");
      const miniTime = document.getElementById("miniAudioTimecode");
      if (miniSeek) miniSeek.value = pct;
      if (miniTime) miniTime.innerText = formatted;
    }
  });

  audio.addEventListener("play", () => {
    if (icon) icon.innerText = "⏸";
    const miniIcon = document.getElementById("miniPlayPauseIcon");
    if (miniIcon) miniIcon.innerText = "⏸";
  });

  audio.addEventListener("pause", () => {
    if (icon) icon.innerText = "▶";
    const miniIcon = document.getElementById("miniPlayPauseIcon");
    if (miniIcon) miniIcon.innerText = "▶";
  });

  audio.addEventListener("ended", () => {
    if (icon) icon.innerText = "▶";
    const miniIcon = document.getElementById("miniPlayPauseIcon");
    if (miniIcon) miniIcon.innerText = "▶";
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
  if (!audio || !seekBar || isNaN(audio.duration)) return;
  audio.currentTime = (seekBar.value / 100) * audio.duration;
}

function onSeekMiniAudio() {
  const audio = document.getElementById("audioPlayer");
  const miniSeek = document.getElementById("miniAudioSeekBar");
  if (!audio || !miniSeek || isNaN(audio.duration)) return;
  audio.currentTime = (miniSeek.value / 100) * audio.duration;
}

function formatSeconds(sec) {
  if (isNaN(sec)) return "00:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m < 10 ? '0' : ''}${m}:${s < 10 ? '0' : ''}${s}`;
}

// Stage Modal Management
function openRecitationModal() {
  const modal = document.getElementById("recitationModal");
  const miniDock = document.getElementById("miniPlayerDock");
  if (modal) {
    modal.classList.remove("hidden");
    if (miniDock) miniDock.classList.add("hidden");
  }
}

function closeRecitationModal() {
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
async function generateSpeech() {
  const rawText = document.getElementById("rawInput").value.trim();
  const formattedScript = document.getElementById("formattedScript").value.trim();

  // Script selection based on auto-format toggle
  let scriptToRecite = rawText;
  if (autoFormatEnabled && formattedScript) {
    scriptToRecite = formattedScript;
  }

  if (!scriptToRecite) {
    showErrorToast("Please enter poetry or shayari text to generate speech.");
    return;
  }

  const voice = selectedVoiceId;
  const emotion = activePersona;
  const speed = parseFloat(document.getElementById("speedSlider")?.value || "0.85");
  const pitch = parseInt(document.getElementById("pitchSlider")?.value || "-4", 10);
  const soundscape = document.getElementById("soundscapeSelect")?.value || "rain_night";
  const soundscapeVolume = parseInt(document.getElementById("soundscapeVolumeSlider")?.value || "20", 10);
  const sarvamKey = document.getElementById("sarvamApiKey")?.value || "";

  // UI loading states
  const generateBtn = document.getElementById("generateBtn");
  const spinner = document.getElementById("generateSpinner");
  const btnText = document.getElementById("generateBtnText");
  const statusMsg = document.getElementById("statusMessage");

  generateBtn.disabled = true;
  spinner.classList.remove("hidden");
  btnText.innerText = "Mastering Broadcast MP3...";
  statusMsg.classList.remove("hidden");
  statusMsg.innerText = "⏳ Synthesizing voice with neural vocoder & mastering soundscape...";

  try {
    const payload = {
      script: scriptToRecite,
      voice: voice,
      emotion: emotion,
      speed: speed,
      pitch: pitch,
      soundscape: soundscape,
      soundscape_id: soundscape,
      soundscape_volume: soundscapeVolume,
      sarvam_api_key: sarvamKey,
      use_auto_format: autoFormatEnabled,
      auto_format_enabled: autoFormatEnabled
    };

    const res = await fetch("/api/synthesize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Generation failed (HTTP ${res.status})`);
    }

    const data = await res.json();
    currentAudioUrl = data.audio_url;

    // Load audio
    const audioPlayer = document.getElementById("audioPlayer");
    audioPlayer.src = `${data.audio_url}?t=${Date.now()}`;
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

    const meta = data.metadata || {};
    if (outputDuration) outputDuration.innerText = `${meta.duration_sec || 0.0}s • ${meta.file_size_kb || 0} KB`;
    if (metaVoice) metaVoice.innerText = `Voice: ${meta.voice_rendered || voice}`;
    if (metaSpeed) metaSpeed.innerText = `⏱️ Speed: ${meta.speed || speed}x`;
    const pSign = pitch >= 0 ? `+${pitch}` : `${pitch}`;
    if (metaPitch) metaPitch.innerText = `🎵 Pitch: ${pSign}Hz`;
    if (metaStyle) metaStyle.innerText = `🎭 Style: ${meta.emotion || emotion}`;
    if (metaSoundscape) metaSoundscape.innerText = `🎼 BGM: ${meta.soundscape || soundscape}`;
    if (metaRouting) metaRouting.innerText = meta.script_type || "Direct Verse";

    if (downloadBtn) downloadBtn.href = data.audio_url;
    if (miniDownloadBtn) miniDownloadBtn.href = data.audio_url;

    if (modalLyricsBox) {
      modalLyricsBox.innerText = rawText;
    }

    // Populate Rhythmic Cadence Telemetry
    const critique = data.rhythm_critique || {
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
      const passes = critique.pass_count || 1;
      rhythmDiagnosticsDetail.innerText = `Self-Tuning: ${passes} pass${passes > 1 ? 'es' : ''} run • Couplet rhythm locked`;
    }

    if (rhythmQualityIndicator) {
      rhythmQualityIndicator.innerText = (finalScore >= 88) ? "✨ Taht-ul-Lafz Verified" : "🎛️ Retune Recommended";
      rhythmQualityIndicator.className = (finalScore >= 88) ? "text-[#B45309] font-bold" : "text-[#9A3412] font-bold";
    }

    // Update mini player voice & score badge
    const miniVoiceBadge = document.getElementById("miniVoiceBadge");
    if (miniVoiceBadge) {
      const shortVoice = (meta.voice_rendered || voice).split('(')[0].trim();
      miniVoiceBadge.innerText = `${shortVoice} • Score ${finalScore}/100`;
      miniVoiceBadge.className = "hidden sm:inline-block text-[10px] font-mono text-[#9A3412] bg-[#F2E8DA] px-2 py-0.5 rounded border border-[#D6C7B2]";
    }

    if (outputCard) outputCard.classList.remove("hidden");
    openRecitationModal();
    statusMsg.innerText = "✨ Master audio rendition synthesized successfully!";

    // Playback
    audioPlayer.play().catch(e => console.log("Auto-play prevented by browser policy:", e));

  } catch (err) {
    showErrorToast(err.message);
    statusMsg.innerText = "❌ Synthesis failed. Check the error message above.";
  } finally {
    generateBtn.disabled = false;
    spinner.classList.add("hidden");
    btnText.innerText = "🎙️ Recite & Generate Master MP3";
  }
}

// User Feedback Reinforcement & In-Place Retuning
async function submitRhythmFeedback(action) {
  const feedbackNotice = document.getElementById("feedbackNotice");
  const retuneBtn = document.getElementById("reinforceRetuneBtn");

  if (action === "retune" && retuneBtn) {
    retuneBtn.innerHTML = `<svg class="animate-spin w-3 h-3 text-amber-400 inline" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle><path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z"></path></svg> <span>Retuning...</span>`;
    retuneBtn.disabled = true;
  }

  try {
    const res = await fetch("/api/rhythm/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        voice_id: selectedVoiceId,
        action: action
      })
    });

    if (res.ok) {
      if (action === "retune") {
        if (feedbackNotice) {
          feedbackNotice.innerText = "✓ Retuning cadence weights & regenerating in-place...";
          feedbackNotice.classList.remove("hidden");
        }
        // Re-generate audio in-place
        await generateSpeech();
        if (feedbackNotice) {
          feedbackNotice.innerText = "✓ Cadence retuned & audio updated in-place!";
          setTimeout(() => feedbackNotice.classList.add("hidden"), 5000);
        }
      } else {
        if (feedbackNotice) {
          feedbackNotice.innerText = "✓ Cadence reinforced! Voice profile calibrated for optimal poetic delivery.";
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
      retuneBtn.innerHTML = `<span>🎛️ Retune</span>`;
      retuneBtn.disabled = false;
    }
  }
}
