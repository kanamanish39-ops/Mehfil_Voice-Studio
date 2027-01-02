/**
 * Mehfil Voice Studio — HD Voice Cloning Studio & 4-Card Guided Hindi/Urdu Teleprompter
 * Clean accessible native <dialog> UX with MediaRecorder live waveform, RMS/clipping meter,
 * card-by-card or merged WAV encoding, consent gate, and Recording Quality Score display.
 */
(function () {
  "use strict";

  const FALLBACK_TELEPROMPTER = {
    cards: [
      {
        id: "card_1",
        step: 1,
        title: "Core Tone & Vowels",
        titleHi: "मूल स्वर और सहज उच्चारण",
        targetSec: 12,
        language: "Hindi",
        text: "नमस्ते, मेरी आवाज़ आज बिल्कुल शांत, स्वाभाविक और साफ़ है। सुबह की हल्की धूप और ख़ामोशी में, हर शब्द धीरे-धीरे अपनी जगह बना रहा है।"
      },
      {
        id: "card_2",
        step: 2,
        title: "Urdu Nuqta & Consonants",
        titleHi: "नुक़्ता और नाज़ुक व्यंजन",
        targetSec: 14,
        language: "Urdu / Hindustani",
        text: "इस ख़ामोश ज़माने में तेरी नज़र का इंतज़ार ही मेरा सुकून है। हर लफ़्ज़ में वफ़ा का ज़िक्र है, और हर ख़्वाब में बस तेरा ही ख़याल।"
      },
      {
        id: "card_3",
        step: 3,
        title: "Emotional Range & Schwa",
        titleHi: "कथा-वाचन, संवाद और उतार-चढ़ाव",
        targetSec: 14,
        language: "Hindi Storytelling",
        text: '"सुनो, वक़्त कभी रुकता नहीं," उसने धीरे से कहा... और फिर कहानी की धड़कन, उम्मीदें और साँसें सब एक साथ बदल गईं।'
      },
      {
        id: "card_4",
        step: 4,
        title: "Sibilants, Nasals & Long Vowels",
        titleHi: "अनुनासिक, दीर्घ स्वर और ठहराव",
        targetSec: 12,
        language: "Poetic Hindi",
        text: "आँखों के आँसू, चाँदनी रातों की बातें और गुज़रती हवाएँ — कभी कभी एक छोटी सी प्रार्थना भी पूरी ज़िंदगी की तस्वीर बदल देती है।"
      }
    ],
    bonus_strip: "ज़माना, ज़िंदगी, फ़र्क़, वक़्त, ग़ज़ल, ख़्वाब, आँखें, सुकून, धड़कन, इश्क़।"
  };

  const state = {
    sourceTab: "record", // "record" | "upload"
    teleprompter: FALLBACK_TELEPROMPTER,
    teleprompterLoaded: false,
    activeCardIdx: 0,
    cardTakes: {}, // card_id -> { blob, url, durationSec }
    mergedBlob: null,
    mergedUrl: "",
    mergedDurationSec: 0,
    isRecording: false,
    mediaRecorder: null,
    mediaStream: null,
    audioCtx: null,
    analyser: null,
    rafId: 0,
    timerId: 0,
    recStartMs: 0,
    peakSeen: 0,
    lowFrames: 0,
    touched: { name: false, consent: false },
    initialized: false
  };

  function _byId(id) {
    return document.getElementById(id);
  }

  function _setFieldValidity(inputEl, errorEl, message) {
    if (!inputEl) return;
    const hasErr = Boolean(message);
    inputEl.setAttribute("aria-invalid", hasErr ? "true" : "false");
    if (errorEl) {
      errorEl.textContent = message || "";
      errorEl.classList.toggle("hidden", !hasErr);
    }
  }

  async function _loadTeleprompter() {
    if (state.teleprompterLoaded) return;
    try {
      const res = await fetch("/api/voices/teleprompter", { credentials: "same-origin", cache: "no-store" });
      if (res.ok) {
        const data = await res.json().catch(() => ({}));
        if (Array.isArray(data.cards) && data.cards.length) {
          state.teleprompter = data;
          state.teleprompterLoaded = true;
          _renderTeleprompter();
        }
      }
    } catch (_) {}
  }

  function _renderTeleprompter() {
    const cards = state.teleprompter.cards || FALLBACK_TELEPROMPTER.cards;
    const card = cards[state.activeCardIdx] || cards[0];
    const tabsEl = _byId("teleprompterCardTabs");
    if (tabsEl) {
      tabsEl.replaceChildren();
      cards.forEach((c, idx) => {
        const btn = document.createElement("button");
        btn.type = "button";
        const recorded = Boolean(state.cardTakes[c.id]?.blob);
        btn.className = `tele-step-pill ${idx === state.activeCardIdx ? "is-active" : ""} ${recorded ? "is-recorded" : ""}`;
        btn.setAttribute("aria-pressed", idx === state.activeCardIdx ? "true" : "false");
        btn.textContent = recorded ? `✓ ${idx + 1}. ${c.title.split(" ")[0]}` : `${idx + 1}. ${c.title.split(" ")[0]}`;
        btn.addEventListener("click", () => {
          if (state.isRecording) return;
          state.activeCardIdx = idx;
          _renderTeleprompter();
        });
        tabsEl.appendChild(btn);
      });
    }

    const titleEl = _byId("teleprompterCardTitle");
    const targetEl = _byId("teleprompterTargetBadge");
    const textEl = _byId("teleprompterCardText");
    const bonusEl = _byId("teleprompterBonusText");
    const takeStatusEl = _byId("teleprompterTakeStatus");
    const playTakeBtn = _byId("clonePlayTakeBtn");
    const retakeBtn = _byId("cloneRetakeBtn");
    const prevBtn = _byId("telePrevCardBtn");
    const nextBtn = _byId("teleNextCardBtn");

    if (titleEl) titleEl.textContent = `Card ${card.step}/${cards.length}: ${card.title} (${card.language})`;
    if (targetEl) targetEl.textContent = `~${card.targetSec || 12}s`;
    if (textEl) textEl.textContent = card.text;
    if (bonusEl) bonusEl.textContent = state.teleprompter.bonus_strip || FALLBACK_TELEPROMPTER.bonus_strip;

    if (prevBtn) prevBtn.disabled = state.isRecording || state.activeCardIdx === 0;
    if (nextBtn) nextBtn.disabled = state.isRecording || state.activeCardIdx >= cards.length - 1;

    const take = state.cardTakes[card.id];
    const totalTakes = Object.keys(state.cardTakes).filter((k) => state.cardTakes[k]?.blob).length;
    const totalDur = Object.values(state.cardTakes).reduce((sum, t) => sum + (t?.durationSec || 0), 0);

    if (takeStatusEl) {
      if (take?.blob) {
        takeStatusEl.textContent = `Card ${card.step} recorded (${take.durationSec.toFixed(1)}s) • Total: ${totalTakes}/${cards.length} cards (${totalDur.toFixed(1)}s)`;
      } else {
        takeStatusEl.textContent = totalTakes > 0
          ? `${totalTakes}/${cards.length} cards recorded (${totalDur.toFixed(1)}s total) — Press Record for Card ${card.step}`
          : "Tap Record & read clearly in a quiet room (target 20–60s across cards).";
      }
    }
    if (playTakeBtn) playTakeBtn.disabled = state.isRecording || (!take?.url && !state.mergedUrl && totalTakes === 0);
    if (retakeBtn) retakeBtn.disabled = state.isRecording || !take?.blob;

    _syncTranscriptFromTakes();
  }

  function _syncTranscriptFromTakes() {
    const trInput = _byId("cloneRefTranscript");
    if (!trInput || trInput.dataset.userEdited === "true") return;
    const cards = state.teleprompter.cards || FALLBACK_TELEPROMPTER.cards;
    const recordedTexts = cards.filter((c) => state.cardTakes[c.id]?.blob).map((c) => c.text);
    trInput.value = recordedTexts.length ? recordedTexts.join("\n") : cards.map((c) => c.text).join("\n");
  }

  function _drawIdleWaveform() {
    const canvas = _byId("cloneWaveCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#F4E6CC";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.strokeStyle = "#C9A370";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(0, canvas.height / 2);
    ctx.lineTo(canvas.width, canvas.height / 2);
    ctx.stroke();
  }

  function _cleanupStreamOnly() {
    if (state.rafId) {
      cancelAnimationFrame(state.rafId);
      state.rafId = 0;
    }
    if (state.timerId) {
      clearInterval(state.timerId);
      state.timerId = 0;
    }
    if (state.mediaStream) {
      try {
        state.mediaStream.getTracks().forEach((t) => t.stop());
      } catch (_) {}
      state.mediaStream = null;
    }
    if (state.audioCtx && state.audioCtx.state !== "closed") {
      try {
        state.audioCtx.close();
      } catch (_) {}
    }
    state.audioCtx = null;
    state.analyser = null;
  }

  function _stopWaveformLoop() {
    if (state.rafId) {
      cancelAnimationFrame(state.rafId);
      state.rafId = 0;
    }
    if (state.timerId) {
      clearInterval(state.timerId);
      state.timerId = 0;
    }
  }

  function _startWaveformMonitor() {
    const canvas = _byId("cloneWaveCanvas");
    const meterFill = _byId("cloneMicLevelFill");
    const meterHint = _byId("cloneMicLevelHint");
    if (!state.analyser) return;

    const bufLen = state.analyser.fftSize;
    const data = new Float32Array(bufLen);
    state.peakSeen = 0;
    state.lowFrames = 0;

    const draw = () => {
      if (!state.isRecording || !state.analyser) return;
      state.analyser.getFloatTimeDomainData(data);

      let sumSq = 0;
      let peak = 0;
      for (let i = 0; i < data.length; i++) {
        const v = Math.abs(data[i]);
        sumSq += v * v;
        if (v > peak) peak = v;
      }
      const rms = Math.sqrt(sumSq / data.length);
      state.peakSeen = Math.max(state.peakSeen, peak);
      const pct = Math.min(100, Math.round(Math.max(rms * 320, peak * 85)));

      if (meterFill) {
        meterFill.style.width = `${pct}%`;
        meterFill.className = "h-full rounded-full transition-all duration-75 " + (
          peak >= 0.96 ? "bg-red-600" : (rms < 0.012 ? "bg-amber-600" : "bg-emerald-600")
        );
      }

      if (meterHint) {
        const elapsed = (Date.now() - state.recStartMs) / 1000;
        if (peak >= 0.96) {
          meterHint.textContent = "Clipping detected! Step back slightly from mic.";
          meterHint.className = "text-[11px] font-mono font-semibold text-red-700";
        } else if (elapsed > 1.6 && rms < 0.012) {
          state.lowFrames += 1;
          if (state.lowFrames > 25) {
            meterHint.textContent = "Signal is quiet — speak closer to mic.";
            meterHint.className = "text-[11px] font-mono font-semibold text-amber-800";
          }
        } else {
          state.lowFrames = 0;
          meterHint.textContent = "Studio level good • Keep natural tone";
          meterHint.className = "text-[11px] font-mono font-semibold text-emerald-800";
        }
      }

      if (canvas) {
        const ctx = canvas.getContext("2d");
        if (ctx) {
          ctx.fillStyle = "#FFFDF8";
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.lineWidth = 2;
          ctx.strokeStyle = peak >= 0.96 ? "#B91C1C" : "#8C3515";
          ctx.beginPath();
          const sliceW = canvas.width / data.length;
          let x = 0;
          for (let i = 0; i < data.length; i += 2) {
            const y = (0.5 + data[i] * 0.45) * canvas.height;
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
            x += sliceW * 2;
          }
          ctx.stroke();
        }
      }
      state.rafId = requestAnimationFrame(draw);
    };
    state.rafId = requestAnimationFrame(draw);
  }

  function _updateRecordButtonUI(recording) {
    const recBtn = _byId("cloneRecBtn");
    const recIcon = _byId("cloneRecIcon");
    const recText = _byId("cloneRecText");
    const timerEl = _byId("cloneRecTimer");
    if (recBtn) {
      recBtn.setAttribute("aria-pressed", recording ? "true" : "false");
      recBtn.classList.toggle("bg-red-700", recording);
      recBtn.classList.toggle("text-white", recording);
    }
    if (recIcon) recIcon.textContent = recording ? "⏹" : "🎙️";
    if (recText) recText.textContent = recording ? "Stop Recording" : "Record Active Card";
    if (!recording && timerEl) timerEl.textContent = "00:00";
  }

  async function toggleRecording() {
    const srcErr = _byId("addVoiceSourceError");
    if (srcErr) srcErr.classList.add("hidden");

    if (state.isRecording && state.mediaRecorder) {
      try {
        state.mediaRecorder.stop();
      } catch (_) {}
      return;
    }

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
      _setFieldValidity(null, srcErr, "Browser mic recording unavailable here — switch to Upload Audio File or allow mic permissions.");
      if (srcErr) srcErr.classList.remove("hidden");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: false
        }
      });
      state.mediaStream = stream;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) {
        state.audioCtx = new AudioCtx();
        const srcNode = state.audioCtx.createMediaStreamSource(stream);
        const analyser = state.audioCtx.createAnalyser();
        analyser.fftSize = 512;
        srcNode.connect(analyser);
        state.analyser = analyser;
      }

      const preferredTypes = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
      const mimeType = preferredTypes.find((t) => MediaRecorder.isTypeSupported?.(t)) || "";
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      const chunks = [];
      const cards = state.teleprompter.cards || FALLBACK_TELEPROMPTER.cards;
      const targetCard = cards[state.activeCardIdx] || cards[0];

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunks.push(ev.data);
      };

      recorder.onstop = async () => {
        const durSec = Math.max(0.5, (Date.now() - state.recStartMs) / 1000);
        state.isRecording = false;
        _updateRecordButtonUI(false);
        _stopWaveformLoop();
        _cleanupStreamOnly();
        _drawIdleWaveform();

        const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
        if (state.cardTakes[targetCard.id]?.url) {
          URL.revokeObjectURL(state.cardTakes[targetCard.id].url);
        }
        state.cardTakes[targetCard.id] = {
          blob,
          url: URL.createObjectURL(blob),
          durationSec: durSec
        };
        state.mergedBlob = null;
        if (state.mergedUrl) {
          URL.revokeObjectURL(state.mergedUrl);
          state.mergedUrl = "";
        }

        // Auto-advance to next unrecorded card cleanly to guide user through all 4 stages
        const nextUnrecorded = cards.findIndex((c, idx) => idx > state.activeCardIdx && !state.cardTakes[c.id]?.blob);
        if (nextUnrecorded !== -1) {
          state.activeCardIdx = nextUnrecorded;
        }
        _renderTeleprompter();
      };

      state.mediaRecorder = recorder;
      state.recStartMs = Date.now();
      state.isRecording = true;
      recorder.start(200);
      _updateRecordButtonUI(true);
      _renderTeleprompter();
      _startWaveformMonitor();

      state.timerId = setInterval(() => {
        const el = _byId("cloneRecTimer");
        if (!el) return;
        const sec = Math.floor((Date.now() - state.recStartMs) / 1000);
        const mm = String(Math.floor(sec / 60)).padStart(2, "0");
        const ss = String(sec % 60).padStart(2, "0");
        el.textContent = `${mm}:${ss}`;
      }, 250);
    } catch (err) {
      _cleanupStreamOnly();
      const msg = err?.name === "NotAllowedError"
        ? "Microphone access denied. Allow mic permission in browser or use Upload Audio File."
        : `Microphone unavailable: ${err?.message || "check device input"}`;
      if (srcErr) {
        srcErr.textContent = msg;
        srcErr.classList.remove("hidden");
      }
    }
  }

  function _encodeMonoWavBlob(samplesFloat32, sampleRate) {
    const numSamples = samplesFloat32.length;
    const buffer = new ArrayBuffer(44 + numSamples * 2);
    const view = new DataView(buffer);
    const writeStr = (off, s) => {
      for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + numSamples * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true); // PCM chunk size
    view.setUint16(20, 1, true);  // PCM format
    view.setUint16(22, 1, true);  // mono
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, numSamples * 2, true);

    let offset = 44;
    for (let i = 0; i < numSamples; i++) {
      const clamped = Math.max(-1, Math.min(1, samplesFloat32[i]));
      view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7FFF, true);
      offset += 2;
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  async function _buildCombinedRecordingFile() {
    const cards = state.teleprompter.cards || FALLBACK_TELEPROMPTER.cards;
    const orderedTakes = cards.map((c) => state.cardTakes[c.id]).filter((t) => t && t.blob);
    if (!orderedTakes.length) return null;

    if (orderedTakes.length === 1) {
      const single = orderedTakes[0].blob;
      const t = (single.type || "").toLowerCase();
      const ext = t.includes("wav") ? ".wav" : (t.includes("ogg") ? ".ogg" : (t.includes("mp4") ? ".m4a" : ".webm"));
      return { blob: single, filename: `voice_take${ext}` };
    }

    // Merge multiple card takes seamlessly into a canonical mono WAV via Web Audio
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      return { blob: orderedTakes[0].blob, filename: "voice_take.webm" };
    }

    const ctx = new AudioCtx();
    try {
      const decoded = [];
      let sampleRate = 24000;
      for (const take of orderedTakes) {
        const arrBuf = await take.blob.arrayBuffer();
        const audioBuf = await ctx.decodeAudioData(arrBuf.slice(0));
        sampleRate = audioBuf.sampleRate;
        const mono = audioBuf.getChannelData(0);
        decoded.push(mono);
      }
      const gapSamples = Math.round(sampleRate * 0.18);
      const totalLen = decoded.reduce((acc, ch, idx) => acc + ch.length + (idx > 0 ? gapSamples : 0), 0);
      const merged = new Float32Array(totalLen);
      let cursor = 0;
      decoded.forEach((ch, idx) => {
        if (idx > 0) cursor += gapSamples;
        merged.set(ch, cursor);
        cursor += ch.length;
      });
      const wavBlob = _encodeMonoWavBlob(merged, sampleRate);
      return { blob: wavBlob, filename: "voice_clone_merged.wav" };
    } finally {
      try {
        await ctx.close();
      } catch (_) {}
    }
  }

  async function playActiveOrMergedTake() {
    const cards = state.teleprompter.cards || FALLBACK_TELEPROMPTER.cards;
    const activeCard = cards[state.activeCardIdx] || cards[0];
    const audioEl = _byId("cloneTakePreviewAudio");
    if (!audioEl) return;

    const take = state.cardTakes[activeCard.id];
    const totalCount = Object.values(state.cardTakes).filter((t) => t?.blob).length;
    let url = take?.url || "";
    if (!url && totalCount > 0) {
      if (!state.mergedUrl) {
        const built = await _buildCombinedRecordingFile();
        if (built?.blob) {
          state.mergedBlob = built.blob;
          state.mergedUrl = URL.createObjectURL(built.blob);
        }
      }
      url = state.mergedUrl;
    }
    if (!url) return;
    audioEl.src = url;
    audioEl.classList.remove("hidden");
    try {
      await audioEl.play();
    } catch (_) {}
  }

  function retakeCurrentCard() {
    if (state.isRecording) return;
    const cards = state.teleprompter.cards || FALLBACK_TELEPROMPTER.cards;
    const card = cards[state.activeCardIdx] || cards[0];
    const prev = state.cardTakes[card.id];
    if (prev?.url) URL.revokeObjectURL(prev.url);
    delete state.cardTakes[card.id];
    state.mergedBlob = null;
    if (state.mergedUrl) {
      URL.revokeObjectURL(state.mergedUrl);
      state.mergedUrl = "";
    }
    _renderTeleprompter();
  }

  function setSourceTab(tab) {
    if (state.isRecording) return;
    state.sourceTab = tab === "upload" ? "upload" : "record";
    const recTab = _byId("cloneTabRecord");
    const upTab = _byId("cloneTabUpload");
    const recPanel = _byId("cloneSourceRecordPanel");
    const upPanel = _byId("cloneSourceUploadPanel");
    const srcErr = _byId("addVoiceSourceError");
    if (srcErr) srcErr.classList.add("hidden");

    if (recTab) {
      recTab.classList.toggle("is-active", state.sourceTab === "record");
      recTab.setAttribute("aria-selected", state.sourceTab === "record" ? "true" : "false");
    }
    if (upTab) {
      upTab.classList.toggle("is-active", state.sourceTab === "upload");
      upTab.setAttribute("aria-selected", state.sourceTab === "upload" ? "true" : "false");
    }
    if (recPanel) recPanel.classList.toggle("hidden", state.sourceTab !== "record");
    if (upPanel) upPanel.classList.toggle("hidden", state.sourceTab !== "upload");
  }

  function _renderQualityBox(data) {
    const box = _byId("addVoiceQualityBox");
    if (!box) return;
    const qr = data.quality_report || {};
    const score = Number(data.quality_score ?? qr.score ?? 0);
    const grade = qr.grade || (score >= 82 ? "Studio Dry Ready" : "Cleaned Dry");
    const warnings = Array.isArray(qr.warnings) ? qr.warnings : [];
    const denoiser = data.denoiser_used || "afftdn";
    const durSec = Number(data.duration_sec ?? qr.duration_sec ?? 0).toFixed(1);
    const pitchOff = Number(data.estimated_pitch_offset ?? 0);
    const pitchNote = pitchOff >= 0 ? `+${pitchOff} Hz` : `${pitchOff} Hz`;

    box.replaceChildren();
    const header = document.createElement("div");
    header.className = "flex items-center justify-between gap-2 flex-wrap";
    const title = document.createElement("strong");
    title.className = "text-xs font-mono text-[#2B1B11]";
    title.textContent = `🎚️ Dry Studio Score: ${score}/100 • ${grade}`;
    const badge = document.createElement("span");
    badge.className = `px-2 py-0.5 rounded-full text-[10px] font-mono font-bold ${
      score >= 82 ? "bg-emerald-100 text-emerald-900 border border-emerald-400" : "bg-amber-100 text-amber-900 border border-amber-400"
    }`;
    badge.textContent = "24/7 CLOUD READY";
    header.append(title, badge);

    const metrics = document.createElement("p");
    metrics.className = "text-[11px] font-mono text-[#4C3525]";
    metrics.textContent = `Duration: ${durSec}s • Denoiser: ${denoiser} • Auto Pitch: ${pitchNote} • -16 LUFS / 48 kHz`;

    const rtP = document.createElement("p");
    rtP.className = "text-[11px] font-mono text-[#6D260C]";
    rtP.textContent = "Saved privately to your account (works 24/7 even when PC is off).";

    box.append(header, metrics, rtP);
    if (warnings.length) {
      const warnP = document.createElement("p");
      warnP.className = "text-[11px] font-mono text-red-800";
      warnP.textContent = `⚠️ ${warnings.join(" • ")}`;
      box.append(warnP);
    }
    box.classList.remove("hidden");

    const abBox = _byId("addVoiceAbCompareBox");
    const abAudio = _byId("cloneAbPreviewAudio");
    const origBtn = _byId("cloneAbOrigBtn");
    const dryBtn = _byId("cloneAbDryBtn");
    const origUrl = data.original_preview_url || "";
    const dryUrl = data.cleaned_dry_url || data.r2_conditioned_url || "";
    if (abBox && abAudio && (origUrl || dryUrl)) {
      abBox.classList.remove("hidden");
      const setAbMode = (mode, autoPlay = false) => {
        const useOrig = mode === "orig" && Boolean(origUrl);
        if (origBtn) origBtn.classList.toggle("is-active", useOrig);
        if (dryBtn) dryBtn.classList.toggle("is-active", !useOrig);
        const src = useOrig ? origUrl : (dryUrl || origUrl);
        if (src && abAudio.getAttribute("src") !== src) {
          abAudio.pause();
          abAudio.setAttribute("src", src);
          abAudio.currentTime = 0;
        }
        if (autoPlay && src) {
          if (window.MehfilAudioBus) window.MehfilAudioBus.stopAll("clone-ab");
          abAudio.play().catch(() => {});
        }
      };
      if (origBtn) origBtn.onclick = () => setAbMode("orig", true);
      if (dryBtn) dryBtn.onclick = () => setAbMode("dry", true);
      setAbMode("dry", false);
    } else if (abBox) {
      abBox.classList.add("hidden");
    }
  }

  function _validateForm() {
    const nameInput = _byId("addVoiceName");
    const nameErr = _byId("addVoiceNameError");
    const fileInput = _byId("addVoiceFile");
    const srcErr = _byId("addVoiceSourceError");
    const consentInput = _byId("addVoiceConsent");
    const consentErr = _byId("addVoiceConsentError");

    let firstInvalid = null;
    const rawName = (nameInput?.value || "").trim();
    if (rawName.length < 2 || rawName.length > 40) {
      _setFieldValidity(nameInput, nameErr, "Please enter a voice name between 2 and 40 characters.");
      firstInvalid = firstInvalid || nameInput;
    } else {
      _setFieldValidity(nameInput, nameErr, "");
    }

    if (state.sourceTab === "upload") {
      const f = fileInput?.files?.[0];
      if (!f) {
        _setFieldValidity(fileInput, srcErr, "Please choose an audio sample (.wav, .mp3, .m4a, .webm, etc.).");
        firstInvalid = firstInvalid || fileInput;
      } else if (f.size > 3.5 * 1024 * 1024) {
        _setFieldValidity(fileInput, srcErr, "Selected audio exceeds the 3.5 MB upload limit (keep recording ~10–20s).");
        firstInvalid = firstInvalid || fileInput;
      } else {
        _setFieldValidity(fileInput, srcErr, "");
      }
    } else {
      const hasAnyTake = Object.values(state.cardTakes).some((t) => Boolean(t?.blob));
      if (!hasAnyTake) {
        _setFieldValidity(null, srcErr, "Record at least one teleprompter card first (or switch to Upload Audio File).");
        firstInvalid = firstInvalid || _byId("cloneRecBtn");
      } else {
        _setFieldValidity(null, srcErr, "");
      }
    }

    if (!consentInput?.checked) {
      _setFieldValidity(consentInput, consentErr, "Please confirm permission before cloning this voice.");
      firstInvalid = firstInvalid || consentInput;
    } else {
      _setFieldValidity(consentInput, consentErr, "");
    }

    return firstInvalid;
  }

  function resetStudioMedia() {
    if (state.isRecording && state.mediaRecorder) {
      try {
        state.mediaRecorder.stop();
      } catch (_) {}
    }
    state.isRecording = false;
    _cleanupStreamOnly();
    _drawIdleWaveform();
  }

  function openDialog() {
    const dlg = _byId("addVoiceDialog");
    const statusEl = _byId("addVoiceStatus");
    const qBox = _byId("addVoiceQualityBox");
    const abBox = _byId("addVoiceAbCompareBox");
    const abAudio = _byId("cloneAbPreviewAudio");
    if (statusEl) {
      statusEl.classList.add("hidden");
      statusEl.textContent = "";
    }
    if (qBox) qBox.classList.add("hidden");
    if (abBox) abBox.classList.add("hidden");
    if (abAudio) {
      try { abAudio.pause(); } catch {}
      abAudio.removeAttribute("src");
    }
    _loadTeleprompter();
    _renderTeleprompter();
    _drawIdleWaveform();
    if (dlg && typeof dlg.showModal === "function") {
      dlg.showModal();
    }
  }

  function closeDialog() {
    resetStudioMedia();
    const dlg = _byId("addVoiceDialog");
    if (dlg && dlg.open) {
      dlg.close();
    }
  }

  function init() {
    if (state.initialized) return;
    const dlg = _byId("addVoiceDialog");
    const form = _byId("addVoiceForm");
    if (!dlg || !form) return;
    state.initialized = true;

    if (typeof window.attachDialogBehavior === "function") {
      window.attachDialogBehavior(dlg);
    }
    dlg.addEventListener("close", resetStudioMedia);
    window.addEventListener("pagehide", (ev) => {
      if (ev && ev.persisted) return;
      resetStudioMedia();
      Object.values(state.cardTakes).forEach((t) => {
        if (t?.url && String(t.url).startsWith("blob:")) {
          try { URL.revokeObjectURL(t.url); } catch {}
        }
      });
      if (state.mergedUrl && String(state.mergedUrl).startsWith("blob:")) {
        try { URL.revokeObjectURL(state.mergedUrl); } catch {}
        state.mergedUrl = "";
      }
    });

    _byId("cloneTabRecord")?.addEventListener("click", () => setSourceTab("record"));
    _byId("cloneTabUpload")?.addEventListener("click", () => setSourceTab("upload"));
    _byId("cloneRecBtn")?.addEventListener("click", toggleRecording);
    _byId("clonePlayTakeBtn")?.addEventListener("click", playActiveOrMergedTake);
    _byId("cloneRetakeBtn")?.addEventListener("click", retakeCurrentCard);
    _byId("telePrevCardBtn")?.addEventListener("click", () => {
      if (!state.isRecording && state.activeCardIdx > 0) {
        state.activeCardIdx -= 1;
        _renderTeleprompter();
      }
    });
    _byId("teleNextCardBtn")?.addEventListener("click", () => {
      const cards = state.teleprompter.cards || FALLBACK_TELEPROMPTER.cards;
      if (!state.isRecording && state.activeCardIdx < cards.length - 1) {
        state.activeCardIdx += 1;
        _renderTeleprompter();
      }
    });

    const trInput = _byId("cloneRefTranscript");
    trInput?.addEventListener("input", () => {
      trInput.dataset.userEdited = trInput.value.trim() ? "true" : "false";
    });

    const nameInput = _byId("addVoiceName");
    const nameErr = _byId("addVoiceNameError");
    nameInput?.addEventListener("blur", () => {
      state.touched.name = true;
      const v = nameInput.value.trim();
      _setFieldValidity(nameInput, nameErr, (v.length < 2 || v.length > 40) ? "Voice name must be 2-40 characters." : "");
    });
    nameInput?.addEventListener("input", () => {
      if (state.touched.name) {
        const v = nameInput.value.trim();
        _setFieldValidity(nameInput, nameErr, (v.length < 2 || v.length > 40) ? "Voice name must be 2-40 characters." : "");
      }
    });

    const consentInput = _byId("addVoiceConsent");
    const consentErr = _byId("addVoiceConsentError");
    consentInput?.addEventListener("change", () => {
      state.touched.consent = true;
      _setFieldValidity(consentInput, consentErr, consentInput.checked ? "" : "Please confirm permission before cloning this voice.");
    });

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      state.touched.name = true;
      state.touched.consent = true;

      const firstBad = _validateForm();
      if (firstBad) {
        firstBad.focus();
        return;
      }

      const statusEl = _byId("addVoiceStatus");
      const submitBtn = _byId("addVoiceSubmitBtn");
      const voiceName = (_byId("addVoiceName")?.value || "").trim();
      const gender = _byId("addVoiceGender")?.value || "Male";
      const language = _byId("addVoiceLanguage")?.value || "Hindi";
      const transcript = (_byId("cloneRefTranscript")?.value || "").trim();

      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = "Cleaning Dry Vocal...";
      }
      if (statusEl) {
        statusEl.textContent = "Auto-cleaning noise & saving dry studio vocal...";
        statusEl.classList.remove("hidden");
      }

      try {
        const fd = new FormData();
        fd.append("voice_name", voiceName);
        fd.append("gender", gender);
        fd.append("language", language);
        fd.append("confirm_consent", "true");
        if (transcript) fd.append("reference_transcript", transcript);

        if (state.sourceTab === "upload") {
          const file = _byId("addVoiceFile")?.files?.[0];
          if (!file) {
            throw new Error("Please choose a WAV, MP3, or M4A voice sample first.");
          }
          if (file.size > 3_500_000) {
            throw new Error("Voice sample must be 3.5 MB or smaller for fast upload.");
          }
          fd.append("file", file, file.name);
        } else {
          const built = await _buildCombinedRecordingFile();
          if (!built?.blob) {
            throw new Error("No recorded audio found. Please record at least one teleprompter card.");
          }
          if (built.blob.size > 3_500_000) {
            throw new Error("Recorded sample exceeds 3.5 MB limit. Please keep it concise.");
          }
          fd.append("file", built.blob, built.filename);
        }

        const res = await fetch("/api/voices/upload", {
          method: "POST",
          credentials: "same-origin",
          body: fd,
        });
        const rawText = await res.text();
        let data = {};
        try {
          data = rawText ? JSON.parse(rawText) : {};
        } catch {
          data = {};
        }
        if (!res.ok) {
          if (res.status === 401 || res.status === 403) {
            throw new Error(data.detail || "Please sign in to upload a custom voice.");
          }
          throw new Error(data.detail || `Voice upload failed (HTTP ${res.status})`);
        }

        _renderQualityBox(data);
        if (statusEl) {
          statusEl.textContent = data.message || "Voice cloned and selected in Studio!";
          statusEl.classList.remove("hidden");
        }

        if (typeof window.onCustomVoiceCloned === "function") {
          window.onCustomVoiceCloned(data);
        }
        if (typeof window.showFavToast === "function") {
          window.showFavToast(`${data.message || "Voice saved"} (Score: ${data.quality_score || 0}/100)`, true);
        }
      } catch (err) {
        if (statusEl) {
          statusEl.textContent = err.message || "Upload failed.";
          statusEl.classList.remove("hidden");
        }
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = "Clean & Save Voice (24/7)";
        }
      }
    });
  }

  window.MehfilVoiceCloneStudio = {
    init,
    openDialog,
    closeDialog,
    setSourceTab
  };
})();
