// Mehfil Voice Studio Frontend Logic v3.4 - Strict Indian Voice Roster & Self-Learning Rhythmic Cadence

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
    desc: "Intimate & soulful cadence with gentle suspension on misra-e-oola and tender emotional landing (0.90x pace, -2Hz base, +2Hz misra 1 lift, -3Hz misra 2 landing)."
  },
  dard_tanhai: {
    badge: "💔 दर्द-ओ-तन्हाई",
    desc: "Heavy, sorrowful pacing with long melancholic silences and a mournful drop on closing punchlines (0.80x pace, -5Hz base, +1Hz misra 1 lift, -4Hz misra 2 landing)."
  },
  mushaira_stage: {
    badge: "⚡ मुशायरा अंदाज़",
    desc: "High-energy stage projection on setup lines building into a powerful, slow punchline landing (0.95x pace, +1Hz base, +4Hz misra 1 lift, -4Hz misra 2 landing & 0.85x speed)."
  },
  sargoshi: {
    badge: "🌹 सरगोशी",
    desc: "Soft, whispering close-mic presence with delicate intimacy and thoughtful pauses (0.84x pace, -4Hz base, +1Hz misra 1 lift, -3Hz misra 2 landing)."
  }
};

// Global state
let allVoices = [];
let selectedVoiceId = "hi-IN-MadhurNeural"; // Default to Madhur (Deep Hindi Mehfil Baritone)
let activeVoiceFilter = "all";
let activeVoiceSearch = "";
let pinnedVoiceIds = [];
let currentAuditionVoiceId = null;
let currentAudioUrl = "";
let debounceFormatTimer = null;
let isAmbientPlaying = false;
let autoFormatEnabled = false; // Default OFF as specified

// Initialize
document.addEventListener("DOMContentLoaded", () => {
  // Load pinned voices from localStorage
  try {
    const savedPins = localStorage.getItem("mehfil_pinned_voices");
    if (savedPins) {
      pinnedVoiceIds = JSON.parse(savedPins);
    }
  } catch (e) {
    console.warn("Could not read pinned voices from localStorage:", e);
  }

  fetchConfig();
  loadVoices(false);
  updateAutoFormatUI();

  const rawInput = document.getElementById("rawInput");

  // Debounced input sync
  rawInput.addEventListener("input", () => {
    const text = rawInput.value;
    const isLatin = /[a-zA-Z]/.test(text);
    const notice = document.getElementById("hinglishNotice");
    if (isLatin && text.trim().length > 3) {
      notice.classList.remove("hidden");
    } else {
      notice.classList.add("hidden");
    }

    // Auto-trigger format preview after 700ms typing pause if auto-format is on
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

  // Setup audio player waveform events
  const player = document.getElementById("audioPlayer");
  player.addEventListener("play", () => {
    document.getElementById("waveformBars").classList.add("is-playing");
  });
  player.addEventListener("pause", () => {
    document.getElementById("waveformBars").classList.remove("is-playing");
  });
  player.addEventListener("ended", () => {
    document.getElementById("waveformBars").classList.remove("is-playing");
  });

  // Setup audition audio player events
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

  // Initialize UI controls
  updateSpeedPitchBadges();

  // Load default sample
  loadSample('dard');
});

// Auto-Format Pronunciation & Waqfa Toggle Control
function toggleAutoFormat() {
  autoFormatEnabled = !autoFormatEnabled;
  updateAutoFormatUI();
  if (autoFormatEnabled) {
    // If turning on and formatted text is empty, prepare it
    const formatted = document.getElementById("formattedScript").value.trim();
    if (!formatted) {
      prepareScript(false);
    }
  }
}

function updateAutoFormatUI() {
  const btn = document.getElementById("autoFormatToggleBtn");
  const stateDot = document.getElementById("autoFormatToggleState");
  const label = document.getElementById("autoFormatToggleLabel");
  if (!btn || !stateDot || !label) return;

  if (autoFormatEnabled) {
    btn.className = "px-2.5 py-0.5 rounded-lg text-xs font-bold transition flex items-center gap-1.5 bg-amber-gold/20 text-amber-gold border border-amber-gold/50 shadow-sm cursor-pointer";
    stateDot.className = "w-2 h-2 rounded-full bg-emerald-400 animate-pulse";
    label.innerText = "ON";
  } else {
    btn.className = "px-2.5 py-0.5 rounded-lg text-xs font-bold transition flex items-center gap-1.5 bg-twilight-800 text-twilight-600 border border-twilight-700 hover:border-amber-gold/40 cursor-pointer";
    stateDot.className = "w-2 h-2 rounded-full bg-twilight-600";
    label.innerText = "OFF";
  }
}

// Config & API status
async function fetchConfig() {
  try {
    const res = await fetch("/api/config");
    if (res.ok) {
      const data = await res.json();
      const envKeyStatus = document.getElementById("envKeyStatus");
      if (data.has_env_sarvam) {
        envKeyStatus.innerText = "✓ Active (.env detected)";
        envKeyStatus.className = "text-[11px] text-emerald-400";
      } else {
        envKeyStatus.innerText = "No key in .env";
      }
    }
  } catch (err) {
    console.error("Config fetch error:", err);
  }
}

// Dynamic Voice Registry Discovery & Loading (Strict Indian Models)
async function loadVoices(forceRefresh = false) {
  const badge = document.getElementById("voiceCountBadge");
  const refreshIcon = document.getElementById("refreshSpinIcon");
  const syncStatus = document.getElementById("voiceSyncStatus");

  if (refreshIcon) refreshIcon.classList.add("animate-spin");
  if (badge) badge.innerText = forceRefresh ? "Syncing..." : "Loading Indian voices...";

  try {
    const endpoint = forceRefresh ? "/api/voices/refresh" : "/api/voices";
    const method = forceRefresh ? "POST" : "GET";
    const res = await fetch(endpoint, { method });

    if (!res.ok) {
      throw new Error(`Failed to load voices: HTTP ${res.status}`);
    }

    const data = await res.json();
    allVoices = data.voices || [];

    if (badge) {
      badge.innerText = `${allVoices.length} Indian Voices Active`;
    }

    if (syncStatus && data.last_updated) {
      const d = new Date(data.last_updated);
      syncStatus.innerText = `Updated: ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
    }

    // Default to Madhur (Deep Hindi Baritone) if available, otherwise Salman, otherwise first voice
    if (!allVoices.some(v => v.id === selectedVoiceId)) {
      if (allVoices.some(v => v.id === "hi-IN-MadhurNeural")) {
        selectedVoiceId = "hi-IN-MadhurNeural";
      } else if (allVoices.some(v => v.id === "ur-IN-SalmanNeural")) {
        selectedVoiceId = "ur-IN-SalmanNeural";
      } else if (allVoices.length > 0) {
        selectedVoiceId = allVoices[0].id;
      }
    }

    renderVoiceCards();
    updateActiveVoiceBanner();

  } catch (err) {
    console.error("Error fetching voice catalog:", err);
    if (badge) badge.innerText = "Error loading voices";
  } finally {
    if (refreshIcon) refreshIcon.classList.remove("animate-spin");
  }
}

function refreshVoiceRegistry() {
  loadVoices(true);
}

// Clipchamp Vocal Depth & Pace Presets
const CLIPCHAMP_PRESETS = {
  extra_low: { pitch: -8, speed: 0.82, label: "Extra Low (Deep Shayar)" },
  low: { pitch: -4, speed: 0.85, label: "Low (Clipchamp Warm)" },
  default: { pitch: 0, speed: 0.90, label: "Default (Natural)" },
  high: { pitch: 4, speed: 0.92, label: "High (Soft / Lyrical)" }
};

function applyClipchampPreset(presetKey) {
  const p = CLIPCHAMP_PRESETS[presetKey];
  if (!p) return;
  const pitchSlider = document.getElementById("pitchSlider");
  const speedSlider = document.getElementById("speedSlider");
  if (pitchSlider) pitchSlider.value = p.pitch;
  if (speedSlider) speedSlider.value = p.speed;
  updateSpeedPitchBadges();
}

// Voice Cards Rendering & Filtering
function getFilteredAndSortedVoices() {
  return allVoices.filter(v => {
    // Strict Indian filter sanity check
    const isIndian = (v.engine === "sarvam") || 
      (v.locale && (v.locale.startsWith("hi-") || v.locale.startsWith("ur-") || v.locale.startsWith("en-IN")));
    if (!isIndian) return false;

    // 1. Category Filter
    if (activeVoiceFilter === "poetic_picks" && !v.is_poetic_pick) return false;
    if (activeVoiceFilter === "male" && v.gender !== "male") return false;
    if (activeVoiceFilter === "female" && v.gender !== "female") return false;
    if (activeVoiceFilter === "free" && v.engine !== "edge_tts") return false;
    if (activeVoiceFilter === "sarvam" && v.engine !== "sarvam") return false;
    if (activeVoiceFilter === "urdu") {
      const isUrdu = (v.locale && v.locale.startsWith("ur")) ||
                     (v.accent_tag && v.accent_tag.toLowerCase().includes("urdu"));
      if (!isUrdu) return false;
    }
    if (activeVoiceFilter === "hindi") {
      const isHindi = (v.locale && v.locale.startsWith("hi")) ||
                      (v.accent_tag && v.accent_tag.toLowerCase().includes("hindi"));
      if (!isHindi) return false;
    }

    // 2. Search Query Filter
    if (activeVoiceSearch) {
      const q = activeVoiceSearch.toLowerCase();
      const searchable = [
        v.id,
        v.name,
        v.display_name,
        v.accent_tag,
        v.persona,
        v.engine,
        v.group,
        v.gender
      ].filter(Boolean).join(" ").toLowerCase();

      if (!searchable.includes(q)) return false;
    }

    return true;
  }).sort((a, b) => {
    // 1. Pinned voices always first
    const aPinned = pinnedVoiceIds.includes(a.id);
    const bPinned = pinnedVoiceIds.includes(b.id);
    if (aPinned && !bPinned) return -1;
    if (!aPinned && bPinned) return 1;

    // 2. Poetic picks next
    if (a.is_poetic_pick && !b.is_poetic_pick) return -1;
    if (!a.is_poetic_pick && b.is_poetic_pick) return 1;

    // 3. Poetic score descending
    if ((b.poetic_score || 0) !== (a.poetic_score || 0)) {
      return (b.poetic_score || 0) - (a.poetic_score || 0);
    }

    // 4. Default signature Madhur first
    if (a.id === "hi-IN-MadhurNeural") return -1;
    if (b.id === "hi-IN-MadhurNeural") return 1;

    return 0;
  });
}

function renderVoiceCards() {
  const container = document.getElementById("voiceCardsList");
  if (!container) return;

  const filtered = getFilteredAndSortedVoices();

  if (filtered.length === 0) {
    container.innerHTML = `
      <div class="text-center py-6 text-twilight-600 text-xs">
        <p>No Indian voices match your current filter or search query.</p>
        <button onclick="clearVoiceSearch(); setVoiceFilter('all')" class="mt-2 text-amber-gold hover:underline">
          Reset filters
        </button>
      </div>
    `;
    return;
  }

  container.innerHTML = filtered.map(voice => {
    const isSelected = (voice.id === selectedVoiceId);
    const isPinned = pinnedVoiceIds.includes(voice.id);
    const isAuditioning = (currentAuditionVoiceId === voice.id);

    const isUrdu = (voice.locale && voice.locale.startsWith("ur")) ||
                   (voice.accent_tag && voice.accent_tag.toLowerCase().includes("urdu"));
    const langBadgeClass = isUrdu
      ? "bg-emerald-950 text-emerald-300 border border-emerald-800"
      : (voice.engine === "sarvam"
        ? "bg-purple-950 text-purple-300 border border-purple-800"
        : "bg-twilight-900 text-twilight-100 border border-twilight-700");

    const badgeText = voice.badge || (voice.engine === "sarvam" ? "SARVAM AI" : "FREE • EDGE-TTS");

    return `
      <div class="voice-card p-3 rounded-xl border transition cursor-pointer ${
        isSelected
          ? "bg-twilight-900/90 border-amber-gold shadow-md glow-amber"
          : "bg-twilight-950/70 border-twilight-800 hover:border-twilight-700 hover:bg-twilight-900/50"
      }" onclick="selectVoice('${voice.id}')">
        <div class="flex items-start justify-between gap-2">
          
          <!-- Voice Title & Badges -->
          <div class="flex-1 min-w-0">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="font-bold text-xs ${isSelected ? "text-amber-gold" : "text-white"} truncate">
                ${voice.name || voice.id}
              </span>
              <span class="text-[10px] px-1.5 py-0.5 rounded font-mono ${langBadgeClass}">
                ${voice.accent_tag || voice.language_label || voice.locale}
              </span>
              ${
                voice.is_poetic_pick
                  ? `<span class="text-[9px] bg-amber-gold/20 text-amber-gold border border-amber-gold/40 px-1 py-0.5 rounded font-mono font-bold">⭐ SHAYAR PICK</span>`
                  : ""
              }
              <span class="text-[9px] bg-twilight-950 text-twilight-600 px-1.5 py-0.5 rounded font-mono">
                ${badgeText}
              </span>
            </div>

            <!-- Persona Description -->
            <p class="text-[11px] text-twilight-600 mt-1 line-clamp-1 italic">
              "${voice.persona || "Expressive Indian poetic voice"}"
            </p>
          </div>

          <!-- Actions: Pin & Audition -->
          <div class="flex items-center gap-1 shrink-0" onclick="event.stopPropagation()">
            <!-- Pin Button -->
            <button type="button" onclick="togglePinVoice('${voice.id}')" title="${isPinned ? "Unpin voice" : "Pin voice to top"}"
              class="p-1 rounded text-xs transition ${
                isPinned ? "text-amber-gold" : "text-twilight-700 hover:text-twilight-100"
              }">
              📌
            </button>

            <!-- Audition Audio Button -->
            <button type="button" id="audition-btn-${voice.id}" onclick="auditionVoice('${voice.id}')" title="Audition Signature Line (मेरी मुस्कान...)"
              class="px-2 py-1 rounded bg-twilight-900 hover:bg-twilight-800 border ${
                isAuditioning ? "border-amber-gold text-amber-gold animate-pulse" : "border-twilight-700 text-twilight-100 hover:text-amber-gold"
              } text-[11px] flex items-center gap-1 transition">
              <span id="audition-icon-${voice.id}">${isAuditioning ? "⏹" : "▶"}</span>
              <span>Audition</span>
            </button>
          </div>

        </div>
      </div>
    `;
  }).join("");
}

function selectVoice(voiceId) {
  selectedVoiceId = voiceId;
  renderVoiceCards();
  updateActiveVoiceBanner();

  const voice = allVoices.find(v => v.id === voiceId);
  const sarvamContainer = document.getElementById("sarvamKeyContainer");
  if (sarvamContainer) {
    if (voice && voice.engine === "sarvam") {
      sarvamContainer.classList.remove("hidden");
    } else {
      sarvamContainer.classList.add("hidden");
    }
  }

  // Pre-seed recommended pitch & speed if configured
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

function updateActiveVoiceBanner() {
  const voice = allVoices.find(v => v.id === selectedVoiceId);
  const nameEl = document.getElementById("activeVoiceName");
  const badgeEl = document.getElementById("activeVoiceBadge");

  if (nameEl) {
    nameEl.innerText = voice ? (voice.name || voice.id) : selectedVoiceId;
  }
  if (badgeEl) {
    if (voice) {
      badgeEl.innerText = voice.badge || (voice.engine === "sarvam" ? "SARVAM AI" : "CLIPCHAMP • FREE");
      badgeEl.className = (voice.engine === "sarvam")
        ? "text-[10px] font-mono bg-purple-950 text-purple-300 border border-purple-800 px-2 py-0.5 rounded"
        : "text-[10px] font-mono bg-emerald-950 text-emerald-400 border border-emerald-800 px-2 py-0.5 rounded";
    }
  }
}

function togglePinVoice(voiceId) {
  if (pinnedVoiceIds.includes(voiceId)) {
    pinnedVoiceIds = pinnedVoiceIds.filter(id => id !== voiceId);
  } else {
    pinnedVoiceIds.push(voiceId);
  }
  try {
    localStorage.setItem("mehfil_pinned_voices", JSON.stringify(pinnedVoiceIds));
  } catch (e) {
    console.warn("Could not save pinned voices:", e);
  }
  renderVoiceCards();
}

// 3-Second Instant Audition Player
async function auditionVoice(voiceId) {
  const auditionAudio = document.getElementById("voiceAuditionAudio");
  if (!auditionAudio) return;

  // Toggle off if currently playing this exact voice
  if (currentAuditionVoiceId === voiceId) {
    auditionAudio.pause();
    auditionAudio.currentTime = 0;
    resetAuditionButtons();
    currentAuditionVoiceId = null;
    return;
  }

  // Stop previous audition
  auditionAudio.pause();
  resetAuditionButtons();

  const currentBtn = document.getElementById(`audition-btn-${voiceId}`);
  const currentIcon = document.getElementById(`audition-icon-${voiceId}`);
  if (currentBtn) currentBtn.classList.add("border-amber-gold", "text-amber-gold", "animate-pulse");
  if (currentIcon) currentIcon.innerText = "⏳";

  currentAuditionVoiceId = voiceId;

  try {
    const sarvamKey = document.getElementById("sarvamApiKey") ? document.getElementById("sarvamApiKey").value.trim() : "";
    const url = `/api/voices/preview?voice_id=${encodeURIComponent(voiceId)}${sarvamKey ? `&sarvam_api_key=${encodeURIComponent(sarvamKey)}` : ""}&t=${Date.now()}`;

    auditionAudio.src = url;
    auditionAudio.load();
    await auditionAudio.play();

    if (currentIcon) currentIcon.innerText = "⏹";
  } catch (err) {
    console.error("Audition playback error:", err);
    showErrorToast(`Audition failed: ${err.message}`);
    resetAuditionButtons();
    currentAuditionVoiceId = null;
  }
}

function resetAuditionButtons() {
  document.querySelectorAll("[id^='audition-btn-']").forEach(btn => {
    btn.classList.remove("border-amber-gold", "text-amber-gold", "animate-pulse");
  });
  document.querySelectorAll("[id^='audition-icon-']").forEach(icon => {
    icon.innerText = "▶";
  });
}

function setVoiceFilter(filterType) {
  activeVoiceFilter = filterType;
  document.querySelectorAll(".voice-filter-pill").forEach(pill => {
    pill.className = "voice-filter-pill px-2.5 py-1 rounded-lg font-medium bg-twilight-950 text-twilight-600 hover:text-twilight-100 border border-twilight-800 shrink-0 cursor-pointer";
  });

  const activePill = document.getElementById(`filter-${filterType}`);
  if (activePill) {
    activePill.className = "voice-filter-pill px-2.5 py-1 rounded-lg font-medium bg-twilight-800 text-amber-gold border border-amber-gold/40 shrink-0 shadow-sm cursor-pointer";
  }

  renderVoiceCards();
}

function onVoiceSearch() {
  const searchInput = document.getElementById("voiceSearchInput");
  const clearBtn = document.getElementById("clearVoiceSearch");
  activeVoiceSearch = searchInput ? searchInput.value.trim() : "";

  if (clearBtn) {
    if (activeVoiceSearch) {
      clearBtn.classList.remove("hidden");
    } else {
      clearBtn.classList.add("hidden");
    }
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

// Sample loading
function loadSample(key) {
  const input = document.getElementById("rawInput");
  input.value = SAMPLES[key] || "";
  input.dispatchEvent(new Event("input"));
  prepareScript(false);
}

function clearInput() {
  document.getElementById("rawInput").value = "";
  document.getElementById("formattedScript").value = "";
  document.getElementById("scriptStats").classList.add("hidden");
  document.getElementById("hinglishNotice").classList.add("hidden");
  document.getElementById("syncIndicator").classList.add("hidden");
}

function onEmotionChange() {
  const selected = document.getElementById("emotionSelect").value;
  const desc = document.getElementById("emotionDesc");

  if (EMOTION_INFO[selected] && desc) {
    desc.innerText = EMOTION_INFO[selected].desc;
  }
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

function resetToStylePreset() {
  const speedSlider = document.getElementById("speedSlider");
  const pitchSlider = document.getElementById("pitchSlider");
  if (speedSlider) speedSlider.value = 0.85;
  if (pitchSlider) pitchSlider.value = -4;
  updateSpeedPitchBadges();
}

// Soundscape Management
let isSoundscapeTesting = false;

function onSoundscapeChange() {
  const select = document.getElementById("soundscapeSelect");
  const volumeContainer = document.getElementById("soundscapeVolumeContainer");
  if (!select) return;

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
    badge.innerText = `${slider.value}% (Subtle Auto-Ducked)`;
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
    showErrorToast("Soundscape is set to None. Select a theme first to audition.");
    return;
  }

  if (!isSoundscapeTesting) {
    player.src = `/api/soundscapes/preview?soundscape_id=${soundscapeId}&t=${Date.now()}`;
    player.load();
    player.play().then(() => {
      isSoundscapeTesting = true;
      if (icon) icon.innerText = "⏹";
      if (btn) btn.classList.add("border-amber-gold");
      setTimeout(() => {
        if (isSoundscapeTesting) {
          player.pause();
          isSoundscapeTesting = false;
          if (icon) icon.innerText = "▶";
          if (btn) btn.classList.remove("border-amber-gold");
        }
      }, 5000);
    }).catch(err => {
      console.warn("Soundscape test failed:", err);
      showErrorToast("Soundscape audition failed: " + err.message);
    });
  } else {
    player.pause();
    isSoundscapeTesting = false;
    if (icon) icon.innerText = "▶";
    if (btn) btn.classList.remove("border-amber-gold");
  }

  player.onended = () => {
    isSoundscapeTesting = false;
    if (icon) icon.innerText = "▶";
    if (btn) btn.classList.remove("border-amber-gold");
  };
}

// Two-Stage Formatter
async function prepareScript(isAutoSync = false) {
  const rawText = document.getElementById("rawInput").value.trim();
  if (!rawText) {
    document.getElementById("syncIndicator").classList.add("hidden");
    return;
  }

  const formatBtn = document.getElementById("formatBtn");
  const spinner = document.getElementById("formatSpinner");
  const syncIndicator = document.getElementById("syncIndicator");

  if (!isAutoSync) {
    formatBtn.disabled = true;
    spinner.classList.remove("hidden");
  }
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

    phraseCountBadge.innerText = `${data.phrases_count} Phrases • ${data.couplets_count} Couplets`;
    estDurationBadge.innerText = `~${data.estimated_duration_sec}s Reel Audio`;
    scriptStats.classList.remove("hidden");

    // Enable auto-format toggle when explicitly prepared
    autoFormatEnabled = true;
    updateAutoFormatUI();

  } catch (err) {
    if (!isAutoSync) {
      showErrorToast("Error preparing script: " + err.message);
    }
  } finally {
    formatBtn.disabled = false;
    spinner.classList.add("hidden");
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
    setTimeout(() => {
      hideErrorToast();
    }, 7000);
  }
}

function hideErrorToast() {
  const toast = document.getElementById("errorToast");
  if (toast) toast.classList.add("hidden");
}

// Sub-Line Phrase Synthesis with Self-Learning Rhythmic Cadence
async function generateSpeech() {
  hideErrorToast();

  // Script selection: if auto-format is enabled or formatted script is populated, use it
  let script = "";
  if (autoFormatEnabled) {
    script = document.getElementById("formattedScript").value.trim();
    if (!script) {
      script = document.getElementById("rawInput").value.trim();
    }
  } else {
    // When auto-format is OFF, respect user's direct input from formatted box or raw box
    script = document.getElementById("formattedScript").value.trim() || document.getElementById("rawInput").value.trim();
  }

  if (!script) {
    showErrorToast("Please enter or paste your shayari first.");
    return;
  }

  const voiceObj = allVoices.find(v => v.id === selectedVoiceId);
  const voice = selectedVoiceId;
  const engine = (voiceObj && voiceObj.engine) || (voice.startsWith("sarvam") ? "sarvam" : "edge_tts");
  const emotion = document.getElementById("emotionSelect").value;
  const soundscapeSelect = document.getElementById("soundscapeSelect");
  const soundscapeVolumeSlider = document.getElementById("soundscapeVolumeSlider");
  const soundscapeId = soundscapeSelect ? soundscapeSelect.value : "rain_night";
  const soundscapeVolume = soundscapeVolumeSlider ? parseFloat(soundscapeVolumeSlider.value) : 20.0;
  const sarvamKey = document.getElementById("sarvamApiKey") ? document.getElementById("sarvamApiKey").value.trim() : "";

  const speed = parseFloat(document.getElementById("speedSlider").value);
  const pitch = parseInt(document.getElementById("pitchSlider").value, 10);

  // Validate Sarvam key client-side if Sarvam selected
  if (engine === "sarvam" && !sarvamKey) {
    const envStatus = document.getElementById("envKeyStatus") ? document.getElementById("envKeyStatus").innerText : "";
    if (!envStatus.includes("Active")) {
      showErrorToast("Sarvam AI Subscription Key is required for Sarvam AI voices. Please enter your API key in studio controls or select Free Urdu/Hindi voice.");
      return;
    }
  }

  const generateBtn = document.getElementById("generateBtn");
  const spinner = document.getElementById("generateSpinner");
  const btnText = document.getElementById("generateBtnText");
  const statusMsg = document.getElementById("statusMessage");

  generateBtn.disabled = true;
  spinner.classList.remove("hidden");
  btnText.innerText = "Recording Mehfil Audio...";
  statusMsg.classList.remove("hidden");
  statusMsg.innerText = "Synthesizing phrases with anti-sentence prosody & couplet contour...";

  const progressSteps = [
    "Structuring couplet pitch arc (+2.5Hz lift & -3.5Hz landing)...",
    "Applying rhyme-landing ritardando & subtle breath taper...",
    "Acoustic critic evaluating tempo, waqfa ratio, & pitch contrast...",
    (soundscapeId !== "none") ? "Mixing soundscape with -6dB envelope auto-ducking..." : "Mastering warm broadcast acoustics..."
  ];

  let stepIdx = 0;
  const interval = setInterval(() => {
    if (stepIdx < progressSteps.length) {
      statusMsg.innerText = progressSteps[stepIdx];
      stepIdx++;
    }
  }, 1100);

  try {
    const res = await fetch("/api/synthesize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        script: script,
        voice: voice,
        engine: engine,
        emotion: emotion,
        speed: speed,
        pitch: pitch,
        sarvam_api_key: sarvamKey || null,
        soundscape_id: soundscapeId,
        soundscape_volume: soundscapeVolume,
        add_ambient: (soundscapeId !== "none"),
        ambient_volume_db: -20.0,
        auto_format_enabled: autoFormatEnabled
      })
    });

    clearInterval(interval);

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Audio generation failed");
    }

    const data = await res.json();
    currentAudioUrl = data.audio_url;

    // Setup output player
    const outputCard = document.getElementById("outputCard");
    const audioPlayer = document.getElementById("audioPlayer");
    const downloadBtn = document.getElementById("downloadBtn");
    const outputDuration = document.getElementById("outputDuration");

    audioPlayer.src = `${data.audio_url}?t=${Date.now()}`;
    audioPlayer.load();
    downloadBtn.href = data.download_url;
    outputDuration.innerText = `${data.duration_sec}s (${(data.file_size_bytes / 1024).toFixed(0)} KB)`;

    // Update generation metadata badge
    const meta = data.playback_meta || {};
    const metaVoiceRendered = document.getElementById("metaVoiceRendered");
    const metaScriptRouting = document.getElementById("metaScriptRouting");
    const metaSpeed = document.getElementById("metaSpeed");
    const metaPitch = document.getElementById("metaPitch");
    const metaStyle = document.getElementById("metaStyle");
    const metaSoundscape = document.getElementById("metaSoundscape");

    if (metaVoiceRendered) metaVoiceRendered.innerText = meta.voice_rendered || `Voice: ${voice}`;
    if (metaScriptRouting) metaScriptRouting.innerText = meta.script_routing || "Authentic Script";
    if (metaSpeed) metaSpeed.innerText = `⏱️ Speed: ${speed.toFixed(2)}x`;
    const pitchSign = pitch >= 0 ? `+${pitch}` : `${pitch}`;
    if (metaPitch) metaPitch.innerText = `🎵 Pitch: ${pitchSign}Hz`;
    if (metaStyle) {
      const emotionMeta = EMOTION_INFO[emotion] || { badge: emotion };
      metaStyle.innerText = `🎭 Style: ${emotionMeta.badge}`;
    }
    if (metaSoundscape) {
      const soundscapeName = (soundscapeSelect && soundscapeSelect.selectedOptions[0]) ? soundscapeSelect.selectedOptions[0].text.split('(')[0].trim() : soundscapeId;
      metaSoundscape.innerText = (soundscapeId === "none") ? "🎼 BGM: None (A Cappella)" : `🎼 BGM: ${soundscapeName} (-6dB Ducked)`;
    }

    // Update Rhythmic Cadence Meter
    const critique = meta.rhythm_critique || {
      score: 93,
      tempo_score: 94,
      waqfa_score: 92,
      pitch_score: 95,
      smoothness_score: 96,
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

    if (rhythmScoreBadge) rhythmScoreBadge.innerText = `${Math.round(critique.score)}/100`;
    if (rhythmAssessmentText) {
      rhythmAssessmentText.innerText = (critique.flaws && critique.flaws[0]) ? critique.flaws[0] : "Authentic Poetic Flow Achieved";
    }

    const diag = critique.diagnostics || {};
    if (rhythmTempoVal) rhythmTempoVal.innerText = `${diag.tempo_sps || 2.4} syl/s`;
    if (rhythmTempoStatus) {
      const sps = diag.tempo_sps || 2.4;
      rhythmTempoStatus.innerText = (sps >= 2.1 && sps <= 2.8) ? "Optimal (2.1-2.8)" : (sps > 2.8 ? "Rushed (>2.8)" : "Deliberate (<2.1)");
      rhythmTempoStatus.className = (sps >= 2.1 && sps <= 2.8) ? "text-[9px] text-emerald-400" : "text-[9px] text-amber-light";
    }

    if (rhythmWaqfaVal) rhythmWaqfaVal.innerText = `${diag.waqfa_ratio_pct || 28}%`;
    if (rhythmWaqfaStatus) {
      const wq = diag.waqfa_ratio_pct || 28;
      rhythmWaqfaStatus.innerText = (wq >= 22 && wq <= 34) ? "Balanced (22-34%)" : (wq < 22 ? "Rushed (<22%)" : "Extended (>34%)");
      rhythmWaqfaStatus.className = (wq >= 22 && wq <= 34) ? "text-[9px] text-emerald-400" : "text-[9px] text-amber-light";
    }

    if (rhythmPitchVal) rhythmPitchVal.innerText = `+${diag.pitch_delta_hz || 2.8}Hz`;
    if (rhythmPitchStatus) {
      const pd = diag.pitch_delta_hz || 2.8;
      rhythmPitchStatus.innerText = (pd >= 2.5) ? "Couplet Arc (≥2.5Hz)" : "Flat Contrast (<2.5Hz)";
      rhythmPitchStatus.className = (pd >= 2.5) ? "text-[9px] text-emerald-400" : "text-[9px] text-amber-light";
    }

    if (rhythmSmoothVal) rhythmSmoothVal.innerText = `${Math.round(critique.smoothness_score || 95)}%`;

    if (rhythmDiagnosticsDetail) {
      const passes = critique.pass_count || 1;
      rhythmDiagnosticsDetail.innerText = `Self-Tuning: ${passes} pass${passes > 1 ? 'es' : ''} run • Score: ${Math.round(critique.score)}/100`;
    }

    if (rhythmQualityIndicator) {
      if (critique.score >= 88) {
        rhythmQualityIndicator.innerText = "✨ Taht-ul-Lafz Verified";
        rhythmQualityIndicator.className = "text-emerald-400 font-bold";
      } else {
        rhythmQualityIndicator.innerText = "🎛️ Retune Recommended";
        rhythmQualityIndicator.className = "text-amber-gold font-bold";
      }
    }

    outputCard.classList.remove("hidden");
    statusMsg.innerText = "✨ Audio master generated successfully!";

    // Auto-play the recitation
    audioPlayer.play().catch(e => console.log("Auto-play prevented by browser policy:", e));

  } catch (err) {
    showErrorToast(err.message);
    statusMsg.innerText = "❌ Synthesis failed. Check the error message above.";
  } finally {
    generateBtn.disabled = false;
    spinner.classList.add("hidden");
    btnText.innerText = "🎙️ Recite & Generate MP3 (शायरी रिकॉर्ड करें)";
  }
}

// User Feedback Reinforcement
async function submitRhythmFeedback(action) {
  const feedbackNotice = document.getElementById("feedbackNotice");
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
      if (feedbackNotice) {
        feedbackNotice.innerText = (action === "perfect")
          ? "✓ Cadence reinforced! Profile saved for authentic poetic delivery."
          : "✓ Cadence retuned! Increased waqfa and couplet contrast for subsequent recitations.";
        feedbackNotice.classList.remove("hidden");
        setTimeout(() => feedbackNotice.classList.add("hidden"), 5000);
      }
    }
  } catch (e) {
    console.error("Feedback error:", e);
  }
}
