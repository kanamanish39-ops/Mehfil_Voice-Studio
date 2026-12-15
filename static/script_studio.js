// ============================================================================
// Mehfil Voice Studio - Bidirectional Script & Transliteration Studio UI
// Supports Keep Original / Hindi (Devanagari) / Urdu (Nastaliq) / Hinglish
// with Replace vs Side-by-Side modes, Undo/Restore Original, Auto-RTL/LTR,
// Font Switching, Pronunciation Memory Check, and TTS Voice Pairing.
// ============================================================================
(function () {
  "use strict";

  let activeTargetMode = "keep_original"; // keep_original | hindi | urdu | hinglish
  let scriptWorkflowMode = "replace";     // replace | side_by_side
  let originalRawBackup = "";
  let isReplacingRaw = false;

  let stageTargetMode = "keep_original";
  let stageDualVisible = false;
  let stageOriginalBackup = "";
  let stageLastConvertedScript = "";
  let mainConvertSeq = 0;
  let stageConvertSeq = 0;

  function detectClientScript(text) {
    const raw = String(text || "");
    const hiCnt = (raw.match(/[\u0900-\u097F]/g) || []).length;
    const urCnt = (raw.match(/[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]/g) || []).length;
    const hgCnt = (raw.match(/[A-Za-z]/g) || []).length;

    const present = [];
    if (hiCnt > 0) present.push("hindi");
    if (urCnt > 0) present.push("urdu");
    if (hgCnt > 0) present.push("hinglish");

    if (!present.length) return { script: "empty", label: "Detected: Empty" };
    if (present.length > 1) return { script: "mixed", label: `Detected: Mixed (${present.map(p => p[0].toUpperCase() + p.slice(1)).join("+")})` };
    const s = present[0];
    const map = {
      hindi: "Detected: Hindi",
      urdu: "Detected: Urdu",
      hinglish: "Detected: Hinglish",
    };
    return { script: s, label: map[s] || "Detected: Hindi" };
  }

  function applyElementDirectionAndFont(el, scriptKey) {
    if (!el) return;
    if (scriptKey === "urdu") {
      el.setAttribute("dir", "rtl");
      el.setAttribute("lang", "ur");
      el.classList.add("poetry-editor-urdu");
      el.style.textAlign = "right";
      el.style.fontFamily = '"Noto Nastaliq Urdu", "Noto Naskh Arabic", "Tiro Devanagari Hindi", Georgia, serif';
      el.style.lineHeight = "2.45";
    } else if (scriptKey === "hinglish") {
      el.setAttribute("dir", "ltr");
      el.setAttribute("lang", "en-IN");
      el.classList.remove("poetry-editor-urdu");
      el.style.textAlign = "left";
      el.style.fontFamily = '"Cormorant Garamond", "Playfair Display", Georgia, serif';
      el.style.lineHeight = "";
    } else {
      el.setAttribute("dir", "ltr");
      el.setAttribute("lang", "hi");
      el.classList.remove("poetry-editor-urdu");
      el.style.textAlign = "left";
      el.style.fontFamily = '"Tiro Devanagari Hindi", "Noto Serif Devanagari", Georgia, serif';
      el.style.lineHeight = "";
    }
  }

  function _pairVoiceToScript(targetScript, preferredVoiceId) {
    if (!targetScript || targetScript === "keep_original" || targetScript === "empty" || targetScript === "mixed") {
      return;
    }
    const voiceTarget = (targetScript === "urdu") ? "urdu" : "hindi";
    const voicePairEl = document.getElementById("scriptVoicePairChip");
    if (voicePairEl) {
      const labelMap = {
        hindi: "🎙️ Hindi Voice (Dotted Devanagari)",
        urdu: "🎙️ Urdu Voice (Nastaliq)",
        hinglish: "🔤 Display Hinglish • 🎙️ Audio: हिंदी (Dotted Devanagari)",
      };
      voicePairEl.textContent = labelMap[targetScript] || labelMap[voiceTarget] || "";
      voicePairEl.classList.toggle("hidden", !voicePairEl.textContent);
    }

    if (typeof allVoices === "undefined" || !Array.isArray(allVoices) || !allVoices.length) return;
    const currentObj = allVoices.find(v => v.id === selectedVoiceId);
    if (currentObj && typeof voiceMatchesLanguage === "function" && voiceMatchesLanguage(currentObj, voiceTarget)) {
      return; // Keep manual/existing voice if it already matches this script locale
    }
    const canonPref = typeof resolveCanonicalVoiceId === "function" ? resolveCanonicalVoiceId(preferredVoiceId) : preferredVoiceId;
    if (canonPref && allVoices.some(v => v.id === canonPref && typeof voiceMatchesLanguage === "function" && voiceMatchesLanguage(v, voiceTarget))) {
      if (typeof selectVoice === "function") {
        selectVoice(canonPref, { keepFilter: true });
        return;
      }
    }
    if (typeof ensureSelectedVoiceMatchesLanguage === "function") {
      ensureSelectedVoiceMatchesLanguage(voiceTarget);
      if (typeof renderVoiceCards === "function") renderVoiceCards();
    }
  }

  function updateMainScriptToolbarUI() {
    const rawEl = document.getElementById("rawInput");
    const rawText = rawEl?.value || "";
    const det = detectClientScript(rawText);

    const badge = document.getElementById("detectedScriptBadge");
    if (badge) badge.textContent = det.label;

    ["keep_original", "hindi", "urdu", "hinglish"].forEach(mode => {
      const btn = document.getElementById(`scriptModeBtn-${mode}`);
      if (!btn) return;
      const active = activeTargetMode === mode;
      btn.setAttribute("aria-pressed", active ? "true" : "false");
      btn.classList.toggle("bg-[#9A3412]", active);
      btn.classList.toggle("text-[#FAF6EE]", active);
      btn.classList.toggle("border-[#9A3412]", active);
      btn.classList.toggle("bg-[#FAF6EE]", !active);
      btn.classList.toggle("text-[#4A3D33]", !active);
    });

    const wfBtn = document.getElementById("scriptWorkflowToggleBtn");
    if (wfBtn) {
      wfBtn.textContent = scriptWorkflowMode === "side_by_side" ? "◫ Mode: Side-by-Side" : "⇄ Mode: Replace";
      wfBtn.setAttribute("aria-pressed", scriptWorkflowMode === "side_by_side" ? "true" : "false");
    }

    const restoreBtn = document.getElementById("restoreOriginalScriptBtn");
    if (restoreBtn) {
      const canRestore = Boolean(originalRawBackup && rawEl && rawEl.value !== originalRawBackup);
      restoreBtn.classList.toggle("hidden", !canRestore);
    }

    // Apply RTL/LTR typography on rawInput dynamically based on its current script
    applyElementDirectionAndFont(rawEl, det.script === "urdu" ? "urdu" : (det.script === "hinglish" ? "hinglish" : "hindi"));

    if (typeof window.syncHinglishAutoConvertPills === "function") {
      window.syncHinglishAutoConvertPills(rawText);
    }
  }

  async function callConvertApi(text, targetMode) {
    const res = await fetch("/api/script/convert", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: String(text || ""),
        target_mode: targetMode,
        apply_memory_check: true,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      throw new Error(data.detail || `Script conversion failed (HTTP ${res.status})`);
    }
    return data;
  }

  async function selectScriptTargetMode(mode) {
    if (!["keep_original", "hindi", "urdu", "hinglish"].includes(mode)) return;
    activeTargetMode = mode;

    const rawEl = document.getElementById("rawInput");
    const rawText = rawEl?.value || "";
    updateMainScriptToolbarUI();

    if (!rawText.trim()) return;

    if (mode === "keep_original") {
      if (originalRawBackup && rawEl && rawEl.value !== originalRawBackup && scriptWorkflowMode === "replace") {
        restoreOriginalEditorScript();
      } else if (typeof setSplitColumnsVisible === "function" && typeof isHinglishInputText === "function" && !isHinglishInputText(rawText) && typeof isHindiDevanagariText === "function" && !isHindiDevanagariText(rawText)) {
        setSplitColumnsVisible(false);
      }
      const det = detectClientScript(rawEl?.value || "");
      _pairVoiceToScript(det.script);
      updateMainScriptToolbarUI();
      return;
    }

    const seq = ++mainConvertSeq;
    const spinner = document.getElementById("scriptConvertSpinner");
    if (spinner) spinner.classList.remove("hidden");

    try {
      const sourceText = (scriptWorkflowMode === "replace" && originalRawBackup) ? originalRawBackup : rawText;
      const data = await callConvertApi(sourceText, mode);
      if (seq !== mainConvertSeq) return;

      const converted = data.converted_text || sourceText;
      if (scriptWorkflowMode === "replace") {
        if (!originalRawBackup) originalRawBackup = rawText;
        isReplacingRaw = true;
        try {
          if (rawEl) {
            rawEl.value = converted;
            if (typeof saveRawScriptDraft === "function") saveRawScriptDraft(converted);
            if (typeof updateScriptCounters === "function") updateScriptCounters();
            applyElementDirectionAndFont(rawEl, mode);
          }
          if (mode === "urdu") {
            if (typeof sourceMirrorMode !== "undefined") sourceMirrorMode = "none";
            if (typeof setSplitColumnsVisible === "function") setSplitColumnsVisible(false);
          }
        } finally {
          isReplacingRaw = false;
        }
        if ((mode === "hindi" || mode === "hinglish") && typeof onRawScriptChanged === "function") {
          onRawScriptChanged(converted);
        }
      } else {
        // Side-by-Side mode keeps original untouched on left & renders target script on right
        if (typeof setSplitColumnsVisible === "function") setSplitColumnsVisible(true);
        const hiBox = document.getElementById("convertedHindiText");
        const urBox = document.getElementById("convertedUrduText");
        const hgBox = document.getElementById("convertedHinglishText");
        if (mode === "hindi" && hiBox) {
          hiBox.value = converted;
          applyElementDirectionAndFont(hiBox, "hindi");
          if (typeof window.syncCrossLearnSnapshots === "function") {
            window.syncCrossLearnSnapshots(converted, rawText, "hinglish");
          }
          if (typeof showVisualHinglishMirror === "function") {
            showVisualHinglishMirror(false);
          }
          if (typeof setHinglishReciteTarget === "function") {
            setHinglishReciteTarget("hindi");
          }
          if (typeof window.setMobileEditorTab === "function") {
            window.setMobileEditorTab("audio");
          }
        }
        if (mode === "urdu" && urBox) {
          urBox.value = converted;
          applyElementDirectionAndFont(urBox, "urdu");
          if (typeof showVisualHinglishMirror === "function") {
            showVisualHinglishMirror(false);
          }
          if (typeof setHinglishReciteTarget === "function") {
            setHinglishReciteTarget("urdu");
          }
          if (typeof window.setMobileEditorTab === "function") {
            window.setMobileEditorTab("audio");
          }
        }
        if (mode === "hinglish" && hgBox) {
          // Hinglish is visual card/display only — audio remains strictly Hindi
          hgBox.value = converted;
          applyElementDirectionAndFont(hgBox, "hinglish");
          if (typeof window.syncCrossLearnSnapshots === "function") {
            window.syncCrossLearnSnapshots(rawText, converted, "hindi");
          }
          if (typeof showVisualHinglishMirror === "function") {
            showVisualHinglishMirror(true);
          } else if (typeof setHinglishReciteTarget === "function") {
            setHinglishReciteTarget("hindi");
          }
          if (typeof window.setMobileEditorTab === "function") {
            window.setMobileEditorTab("audio");
          }
        }
      }

      _pairVoiceToScript(mode === "hinglish" ? "hindi" : mode, data.recommended_voice_id);
      updateMainScriptToolbarUI();
      if (typeof renderPoetryLineScopeChips === "function") renderPoetryLineScopeChips();
      if (window.HindustaniKeyboardIME) {
        window.HindustaniKeyboardIME.clearManualOverride("main");
        window.HindustaniKeyboardIME.refreshActiveDock({ reopen: mode !== "hinglish" });
      }
    } catch (err) {
      if (typeof showErrorToast === "function") showErrorToast(err.message || "Script conversion failed.");
    } finally {
      if (spinner) spinner.classList.add("hidden");
    }
  }

  function toggleScriptWorkflowMode() {
    scriptWorkflowMode = scriptWorkflowMode === "replace" ? "side_by_side" : "replace";
    updateMainScriptToolbarUI();
    if (activeTargetMode !== "keep_original") {
      selectScriptTargetMode(activeTargetMode);
    }
  }

  function restoreOriginalEditorScript() {
    const rawEl = document.getElementById("rawInput");
    if (!rawEl || !originalRawBackup) return;
    const restored = originalRawBackup;
    originalRawBackup = "";
    activeTargetMode = "keep_original";
    isReplacingRaw = true;
    try {
      rawEl.value = restored;
      if (typeof saveRawScriptDraft === "function") saveRawScriptDraft(restored);
      if (typeof updateScriptCounters === "function") updateScriptCounters();
      if (typeof onRawScriptChanged === "function") onRawScriptChanged(restored);
    } finally {
      isReplacingRaw = false;
    }
    updateMainScriptToolbarUI();
    if (typeof showFavToast === "function") showFavToast("↺ Restored original pasted shayari!", true);
  }

  function onScriptStudioRawInput(text) {
    if (!isReplacingRaw) {
      // User manually edited or pasted new source text; reset stale conversion backup
      originalRawBackup = "";
      activeTargetMode = "keep_original";
    }
    updateMainScriptToolbarUI();
    const det = detectClientScript(text);
    if (det.script === "urdu") {
      _pairVoiceToScript("urdu");
    }
  }

  // --------------------------------------------------------------------------
  // Master Recitation Stage Script Toolbar (Modal Sync + RTL + Dual Preview)
  // --------------------------------------------------------------------------
  function syncStageScriptToolbarOnOpen(seedText) {
    stageOriginalBackup = String(seedText || "").trim();
    stageLastConvertedScript = stageOriginalBackup;
    stageTargetMode = "keep_original";
    const modalBox = document.getElementById("modalLyricsBox");
    const det = detectClientScript(seedText || modalBox?.value || "");
    applyElementDirectionAndFont(modalBox, det.script === "urdu" ? "urdu" : (det.script === "hinglish" ? "hinglish" : "hindi"));
    updateStageScriptToolbarUI();
  }

  function updateStageScriptToolbarUI() {
    const modalBox = document.getElementById("modalLyricsBox");
    const txt = modalBox?.value || "";
    const det = detectClientScript(txt);

    const badge = document.getElementById("stageDetectedScriptBadge");
    if (badge) badge.textContent = det.label;

    ["keep_original", "hindi", "urdu"].forEach(mode => {
      const btn = document.getElementById(`stageScriptBtn-${mode}`);
      if (!btn) return;
      const active = stageTargetMode === mode;
      btn.setAttribute("aria-pressed", active ? "true" : "false");
      btn.classList.toggle("bg-[#9A3412]", active);
      btn.classList.toggle("text-[#FAF6EE]", active);
      btn.classList.toggle("bg-[#FAF6EE]", !active);
      btn.classList.toggle("text-[#4A3D33]", !active);
    });

    const restoreBtn = document.getElementById("stageRestoreOriginalBtn");
    if (restoreBtn) {
      const canRestore = Boolean(stageOriginalBackup && txt.trim() !== stageOriginalBackup.trim());
      restoreBtn.classList.toggle("hidden", !canRestore);
    }

    const dualWrap = document.getElementById("stageDualOriginalWrap");
    const dualBox = document.getElementById("stageDualOriginalText");
    const dualBtn = document.getElementById("stageDualToggleBtn");
    if (dualWrap) dualWrap.classList.toggle("hidden", !stageDualVisible);
    if (dualBtn) {
      dualBtn.classList.toggle("bg-[#9A3412]", stageDualVisible);
      dualBtn.classList.toggle("text-[#FAF6EE]", stageDualVisible);
    }
    if (dualBox && stageDualVisible) {
      dualBox.value = stageOriginalBackup || txt;
      const origDet = detectClientScript(dualBox.value);
      applyElementDirectionAndFont(dualBox, origDet.script === "urdu" ? "urdu" : (origDet.script === "hinglish" ? "hinglish" : "hindi"));
    }

    applyElementDirectionAndFont(modalBox, det.script === "urdu" ? "urdu" : (det.script === "hinglish" ? "hinglish" : "hindi"));
    if (typeof window.syncHinglishAutoConvertPills === "function") {
      window.syncHinglishAutoConvertPills(document.getElementById("rawInput")?.value || txt);
    }
  }

  async function selectStageScriptMode(mode) {
    if (!["keep_original", "hindi", "urdu"].includes(mode)) {
      mode = "hindi";
    }
    stageTargetMode = mode;

    const modalBox = document.getElementById("modalLyricsBox");
    if (!modalBox) return;
    if (!stageOriginalBackup) stageOriginalBackup = modalBox.value.trim();

    if (mode === "keep_original") {
      restoreStageOriginalScript();
      return;
    }

    const seq = ++stageConvertSeq;
    const spinner = document.getElementById("stageScriptConvertSpinner");
    if (spinner) spinner.classList.remove("hidden");

    try {
      const sourceText = stageOriginalBackup || modalBox.value;
      const data = await callConvertApi(sourceText, mode);
      if (seq !== stageConvertSeq) return;

      modalBox.value = data.converted_text || sourceText;
      stageLastConvertedScript = modalBox.value;
      applyElementDirectionAndFont(modalBox, mode);
      _pairVoiceToScript(mode, data.recommended_voice_id);

      if (typeof onStageLyricsEdited === "function") {
        onStageLyricsEdited(modalBox.value);
      }
      if (typeof renderStagePostThumbnail === "function") {
        renderStagePostThumbnail();
      }
      if (typeof generateContentStudioCaption === "function") {
        const pubDrawer = document.getElementById("igPublishDrawer");
        if (pubDrawer && !pubDrawer.classList.contains("hidden")) {
          generateContentStudioCaption({ silent: true });
        }
      }
      updateStageScriptToolbarUI();
      if (window.HindustaniKeyboardIME) {
        window.HindustaniKeyboardIME.clearManualOverride("stage");
        window.HindustaniKeyboardIME.refreshActiveDock();
      }
    } catch (err) {
      if (typeof showErrorToast === "function") showErrorToast(err.message || "Stage script conversion failed.");
    } finally {
      if (spinner) spinner.classList.add("hidden");
    }
  }

  function toggleStageDualScript() {
    stageDualVisible = !stageDualVisible;
    updateStageScriptToolbarUI();
  }

  function restoreStageOriginalScript() {
    const modalBox = document.getElementById("modalLyricsBox");
    if (!modalBox || !stageOriginalBackup) return;
    modalBox.value = stageOriginalBackup;
    stageTargetMode = "keep_original";
    if (typeof onStageLyricsEdited === "function") {
      onStageLyricsEdited(modalBox.value);
    }
    if (typeof renderStagePostThumbnail === "function") {
      renderStagePostThumbnail();
    }
    updateStageScriptToolbarUI();
  }

  document.addEventListener("DOMContentLoaded", () => {
    const rawEl = document.getElementById("rawInput");
    if (rawEl) {
      rawEl.addEventListener("input", () => onScriptStudioRawInput(rawEl.value));
      updateMainScriptToolbarUI();
    }
    const modalBox = document.getElementById("modalLyricsBox");
    if (modalBox) {
      modalBox.addEventListener("input", () => {
        if (stageTargetMode !== "keep_original" && modalBox.value.trim() !== stageLastConvertedScript.trim()) {
          stageTargetMode = "keep_original";
        }
        updateStageScriptToolbarUI();
        if (window.HindustaniKeyboardIME) {
          window.HindustaniKeyboardIME.refreshActiveDock();
        }
      });
    }
  });

  window.detectClientScript = detectClientScript;
  window.selectScriptTargetMode = selectScriptTargetMode;
  window.toggleScriptWorkflowMode = toggleScriptWorkflowMode;
  window.restoreOriginalEditorScript = restoreOriginalEditorScript;
  window.onScriptStudioRawInput = onScriptStudioRawInput;
  window.syncStageScriptToolbarOnOpen = syncStageScriptToolbarOnOpen;
  window.selectStageScriptMode = selectStageScriptMode;
  window.toggleStageDualScript = toggleStageDualScript;
  window.restoreStageOriginalScript = restoreStageOriginalScript;
  window.updateStageScriptToolbarUI = updateStageScriptToolbarUI;
})();
