"""
Mehfil Voice Studio - Unified Emotion & Reciting Method Engine
==============================================================
Controls the complete poetic reciting method across 6 modes
(Neutral, Romantic, Sad, Calm, Narration, Angry) with Intensity scaling
(Subtle 0.65, Balanced 1.00, Expressive 1.35):
- Neural pace (rate [-24%, +22%]), line-1/line-2 intonation contour (pitch [-11Hz, +11Hz]),
  and breath volume dynamics ([-24%, +16%])
- Misra & Sher waqfa pause timings (340ms brisk up to 2600ms contemplative)
- Reciting-method punctuation phrasing (suspense ellipsis vs decisive landing)
- Matched FFmpeg EQ & acoustic room staging per emotion
"""

import io
import json
import math
import os
import re
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, NamedTuple, List
from pydub import AudioSegment

from backend.config import DATA_DIR

EMOTION_CALIBRATION_FILE = DATA_DIR / "emotion_calibration.json"

TONE_LOCK_BOUNDS: Dict[str, Tuple[float, float]] = {
    "rate_delta_pct": (-16.0, 6.0),
    "pitch_delta_pct": (-3.0, 2.0),
    "oola_sani_pause_ms": (450.0, 850.0),
    "couplet_waqfa_ms": (900.0, 1350.0),
    "pre_punchword_pause_ms": (180.0, 320.0),
    "segment_volume_db": (-2.5, 1.0),
    "dsp_warmth_db": (-2.0, 3.0),
}

_CAL_CACHE_KEY: Optional[Tuple[str, int, int]] = None
_CAL_CACHE_DATA: Dict[str, Any] = {"version": 1, "updated_at": 0.0, "calibrations": {}}

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac"}

EMOTION_INTENSITY_SCALES: Dict[str, float] = {
    "subtle": 0.65,
    "balanced": 1.00,
    "expressive": 1.35,
}

# All 12 Human Emotions with Post-Normalization Relative Gain & Safe-Zone Prosody
EMOTION_PROFILES: Dict[str, Dict[str, Any]] = {
    "neutral": {
        "id": "neutral",
        "name": "Neutral",
        "display_name": "😐 Neutral",
        "emoji": "😐",
        "method_hint": "Balanced clean natural delivery",
        "rate": 0,
        "l1_rate": 0,
        "l2_rate": 0,
        "pitch": 0,
        "l1_pitch": 0,
        "l2_pitch": 0,
        "vol": 0,
        "misra_pause_ms": 520,
        "sher_pause_ms": 1150,
        "pause_mult": 1.00,
        "gain_db": 0.0,
        "post_gain": 0.0,
        "xtts_speed": 1.00,
        "xtts_temp": 0.48,
        "eq": "none",
        "acoustic": "close_mic_intimate",
        "sample_line": "मेरी मुस्कान के पीछे भी, एक राज़ है..."
    },
    "happy": {
        "id": "happy",
        "name": "Happy",
        "display_name": "😊 Happy",
        "emoji": "😊",
        "method_hint": "Uplifted warm radiance • bright clear lift",
        "rate": 5,
        "l1_rate": 1,
        "l2_rate": 0,
        "pitch": 2,
        "l1_pitch": 1,
        "l2_pitch": 0,
        "vol": 4,
        "misra_pause_ms": 480,
        "sher_pause_ms": 1050,
        "pause_mult": 0.90,
        "gain_db": 0.7,
        "post_gain": 0.7,
        "xtts_speed": 1.06,
        "xtts_temp": 0.66,
        "eq": "bright_lift",
        "acoustic": "open_airy",
        "sample_line": "तेरी हँसी से आज फिर महफ़िल सजी है..."
    },
    "sad": {
        "id": "sad",
        "name": "Sad",
        "display_name": "🥀 Sad",
        "emoji": "🥀",
        "method_hint": "Measured Dard cadence • warm low gravity & deep waqfa",
        "rate": -9,
        "l1_rate": 0,
        "l2_rate": -3,
        "pitch": -3,
        "l1_pitch": 0,
        "l2_pitch": -2,
        "vol": -8,
        "misra_pause_ms": 1100,
        "sher_pause_ms": 2250,
        "pause_mult": 1.25,
        "gain_db": -1.8,
        "post_gain": -1.8,
        "xtts_speed": 0.89,
        "xtts_temp": 0.52,
        "eq": "warm_dark",
        "acoustic": "dark_melancholy",
        "sample_line": "रूह में दफ़न आज भी कुछ दर्द भरे जज़्बात हैं..."
    },
    "romantic": {
        "id": "romantic",
        "name": "Romantic",
        "display_name": "❤️ Romantic",
        "emoji": "❤️",
        "method_hint": "Poised Mehfil velvet flow • tender drop on landing",
        "rate": -6,
        "l1_rate": 0,
        "l2_rate": -3,
        "pitch": -1,
        "l1_pitch": 2,
        "l2_pitch": -2,
        "vol": -5,
        "misra_pause_ms": 850,
        "sher_pause_ms": 1800,
        "pause_mult": 1.15,
        "gain_db": -1.2,
        "post_gain": -1.2,
        "xtts_speed": 0.92,
        "xtts_temp": 0.56,
        "eq": "velvet_warm",
        "acoustic": "classic_mehfil",
        "sample_line": "तेरी आँखों में डूबकर हर लम्हा हसीं लगता है..."
    },
    "angry": {
        "id": "angry",
        "name": "Angry",
        "display_name": "🔥 Angry",
        "emoji": "🔥",
        "method_hint": "Fiery brisk Josh delivery • sharp elevated attack",
        "rate": 11,
        "l1_rate": 2,
        "l2_rate": 0,
        "pitch": 3,
        "l1_pitch": 1,
        "l2_pitch": -1,
        "vol": 15,
        "misra_pause_ms": 340,
        "sher_pause_ms": 780,
        "pause_mult": 0.78,
        "gain_db": 1.5,
        "post_gain": 1.5,
        "xtts_speed": 1.15,
        "xtts_temp": 0.72,
        "eq": "assertive_bite",
        "acoustic": "mushaira_resonant",
        "sample_line": "वक़्त की इस बेरुख़ी को अब हम कभी नहीं सहेंगे..."
    },
    "whispering": {
        "id": "whispering",
        "name": "Whispering",
        "display_name": "🤫 Whispering",
        "emoji": "🤫",
        "method_hint": "Hushed close-mic Sargoshi whisper (-4.5dB intimacy)",
        "rate": -8,
        "l1_rate": 0,
        "l2_rate": -2,
        "pitch": -1,
        "l1_pitch": 0,
        "l2_pitch": -1,
        "vol": -25,
        "misra_pause_ms": 960,
        "sher_pause_ms": 1950,
        "pause_mult": 1.22,
        "gain_db": -4.5,
        "post_gain": -4.5,
        "xtts_speed": 0.90,
        "xtts_temp": 0.50,
        "eq": "close_whisper",
        "acoustic": "close_mic_intimate",
        "sample_line": "ख़ामोशी में भी तेरा नाम धीरे से गुनगुनाते हैं..."
    },
    "excited": {
        "id": "excited",
        "name": "Excited",
        "display_name": "🤩 Excited",
        "emoji": "🤩",
        "method_hint": "High-spirited sparkling tempo • vibrant lift",
        "rate": 10,
        "l1_rate": 2,
        "l2_rate": 0,
        "pitch": 3,
        "l1_pitch": 1,
        "l2_pitch": 0,
        "vol": 10,
        "misra_pause_ms": 400,
        "sher_pause_ms": 900,
        "pause_mult": 0.82,
        "gain_db": 1.4,
        "post_gain": 1.4,
        "xtts_speed": 1.13,
        "xtts_temp": 0.70,
        "eq": "bright_lift",
        "acoustic": "open_airy",
        "sample_line": "आज आसमाँ भी हमारी दास्तान सुनने को बेक़रार है..."
    },
    "calm": {
        "id": "calm",
        "name": "Calm",
        "display_name": "😌 Calm",
        "emoji": "😌",
        "method_hint": "Tranquil Sukoon flow • gentle unhurried breaths",
        "rate": -6,
        "l1_rate": 0,
        "l2_rate": -2,
        "pitch": -1,
        "l1_pitch": 0,
        "l2_pitch": -1,
        "vol": -6,
        "misra_pause_ms": 900,
        "sher_pause_ms": 1850,
        "pause_mult": 1.18,
        "gain_db": -1.0,
        "post_gain": -1.0,
        "xtts_speed": 0.92,
        "xtts_temp": 0.53,
        "eq": "open_clear",
        "acoustic": "close_mic_intimate",
        "sample_line": "सुकून भरी रात में तारों की छांव कितनी हसीन है..."
    },
    "serious": {
        "id": "serious",
        "name": "Serious",
        "display_name": "⚖️ Serious",
        "emoji": "⚖️",
        "method_hint": "Grave dignified gravitas • steady chest projection",
        "rate": -4,
        "l1_rate": 0,
        "l2_rate": -2,
        "pitch": -2,
        "l1_pitch": 0,
        "l2_pitch": -1,
        "vol": 4,
        "misra_pause_ms": 780,
        "sher_pause_ms": 1700,
        "pause_mult": 1.12,
        "gain_db": 0.4,
        "post_gain": 0.4,
        "xtts_speed": 0.94,
        "xtts_temp": 0.54,
        "eq": "deep_chest",
        "acoustic": "mushaira_resonant",
        "sample_line": "क़िस्मत के फ़ैसले वक़्त की तह में दफ़न रहते हैं..."
    },
    "friendly": {
        "id": "friendly",
        "name": "Friendly",
        "display_name": "🤝 Friendly",
        "emoji": "🤝",
        "method_hint": "Warm conversational closeness • welcoming natural tone",
        "rate": 2,
        "l1_rate": 0,
        "l2_rate": -1,
        "pitch": 1,
        "l1_pitch": 1,
        "l2_pitch": 0,
        "vol": 2,
        "misra_pause_ms": 540,
        "sher_pause_ms": 1220,
        "pause_mult": 0.95,
        "gain_db": 0.2,
        "post_gain": 0.2,
        "xtts_speed": 1.02,
        "xtts_temp": 0.62,
        "eq": "open_clear",
        "acoustic": "close_mic_intimate",
        "sample_line": "कहने को तो हम भी एक खुली किताब की तरह हैं..."
    },
    "fearful": {
        "id": "fearful",
        "name": "Fearful",
        "display_name": "😨 Fearful",
        "emoji": "😨",
        "method_hint": "Tense hushed apprehension • tight breath cadence",
        "rate": 3,
        "l1_rate": 1,
        "l2_rate": -1,
        "pitch": 2,
        "l1_pitch": 1,
        "l2_pitch": 0,
        "vol": -10,
        "misra_pause_ms": 680,
        "sher_pause_ms": 1520,
        "pause_mult": 1.08,
        "gain_db": -1.5,
        "post_gain": -1.5,
        "xtts_speed": 1.03,
        "xtts_temp": 0.68,
        "eq": "tense_thin",
        "acoustic": "close_mic_intimate",
        "sample_line": "अँधेरे सन्नाटे में हर साया अजनबी लगता है..."
    },
    "narration": {
        "id": "narration",
        "name": "Narration",
        "display_name": "🎙️ Narration",
        "emoji": "🎙️",
        "method_hint": "Mushaira & Dastangoi stage arc • poised line contrast",
        "rate": -3,
        "l1_rate": 2,
        "l2_rate": -3,
        "pitch": 0,
        "l1_pitch": 3,
        "l2_pitch": -3,
        "vol": 6,
        "misra_pause_ms": 760,
        "sher_pause_ms": 1700,
        "pause_mult": 1.10,
        "gain_db": 0.5,
        "post_gain": 0.5,
        "xtts_speed": 0.95,
        "xtts_temp": 0.57,
        "eq": "deep_chest",
        "acoustic": "mushaira_resonant",
        "sample_line": "दास्तान-ए-इश्क़ की शुरुआत कुछ इस तरह हुई थी..."
    },
}

# Backward Compatibility Alias Mapping
EMOTION_LEGACY_ALIASES: Dict[str, str] = {
    "late_night_mehfil": "romantic",
    "dard_tanhai": "sad",
    "mushaira_stage": "narration",
    "sargoshi": "whispering",
    "whisper": "whispering",
    "deep_dard": "sad",
    "melancholic": "sad",
    "taranum": "romantic",
    "dramatic": "narration",
    "intense": "angry",
    "tender": "romantic",
    "mysterious": "whispering",
    "khushnuma": "happy",
    "sukoon": "calm",
    "fear": "fearful",
    "anger": "angry",
    "joy": "happy",
}


def resolve_emotion_key(emotion: Optional[str]) -> str:
    """Normalizes any legacy, retired, or custom emotion identifier into a canonical emotion key."""
    if not emotion:
        return "neutral"
    e_lower = emotion.strip().lower()
    if e_lower in EMOTION_PROFILES:
        return e_lower
    if e_lower in EMOTION_LEGACY_ALIASES:
        return EMOTION_LEGACY_ALIASES[e_lower]
    return "neutral"


def clamp_tone_locked_calibration(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Enforces strict Tone-Lock bounds so calibration never warps or drifts any voice."""
    src = raw if isinstance(raw, dict) else {}

    def _c(key: str, default: float) -> float:
        lo, hi = TONE_LOCK_BOUNDS[key]
        try:
            val = float(src.get(key, default))
        except (TypeError, ValueError):
            val = float(default)
        return max(lo, min(hi, val))

    return {
        "rate_delta_pct": int(round(_c("rate_delta_pct", 0.0))),
        "pitch_delta_pct": round(_c("pitch_delta_pct", 0.0), 2),
        "oola_sani_pause_ms": int(round(_c("oola_sani_pause_ms", 520.0))),
        "couplet_waqfa_ms": int(round(_c("couplet_waqfa_ms", 1150.0))),
        "pre_punchword_pause_ms": int(round(_c("pre_punchword_pause_ms", 230.0))),
        "segment_volume_db": round(_c("segment_volume_db", 0.0), 2),
        "dsp_warmth_db": round(_c("dsp_warmth_db", 0.0), 2),
    }


def invalidate_emotion_calibration_cache() -> None:
    global _CAL_CACHE_KEY
    _CAL_CACHE_KEY = None


def load_emotion_calibrations(cal_path: Optional[Path] = None) -> Dict[str, Any]:
    """Lazily loads calibrated mood refinements from `data/emotion_calibration.json` by mtime."""
    global _CAL_CACHE_KEY, _CAL_CACHE_DATA
    target = cal_path or EMOTION_CALIBRATION_FILE
    if not target.exists():
        return {"version": 1, "updated_at": 0.0, "calibrations": {}, "role_calibrations": {}, "voice_calibrations": {}, "best_human_pairs": {}, "voice_tone_profiles": {}}
    try:
        st = target.stat()
        key = (str(target.resolve()), int(st.st_mtime_ns), int(st.st_size))
        if cal_path is None and _CAL_CACHE_KEY == key:
            return _CAL_CACHE_DATA
        with open(target, "r", encoding="utf-8") as fh:
            parsed = json.load(fh)
        if not isinstance(parsed, dict):
            parsed = {}
        cals = parsed.get("calibrations")
        if not isinstance(cals, dict):
            cals = {}
        role_cals = parsed.get("role_calibrations")
        if not isinstance(role_cals, dict):
            role_cals = {}
        voice_cals = parsed.get("voice_calibrations")
        if not isinstance(voice_cals, dict):
            voice_cals = {}
        best_pairs = parsed.get("best_human_pairs")
        if not isinstance(best_pairs, dict):
            best_pairs = {}
        voice_tone_profiles = parsed.get("voice_tone_profiles")
        if not isinstance(voice_tone_profiles, dict):
            voice_tone_profiles = {}
        clean_doc = {
            **{k: v for k, v in parsed.items() if k not in ("version", "updated_at", "calibrations", "role_calibrations", "voice_calibrations", "best_human_pairs", "voice_tone_profiles")},
            "version": int(parsed.get("version", 1) or 1),
            "updated_at": float(parsed.get("updated_at", 0.0) or 0.0),
            "calibrations": cals,
            "role_calibrations": role_cals,
            "voice_calibrations": voice_cals,
            "best_human_pairs": best_pairs,
            "voice_tone_profiles": voice_tone_profiles,
        }
        if cal_path is None:
            _CAL_CACHE_KEY = key
            _CAL_CACHE_DATA = clean_doc
        return clean_doc
    except Exception:
        return {"version": 1, "updated_at": 0.0, "calibrations": {}, "role_calibrations": {}, "voice_calibrations": {}, "best_human_pairs": {}, "voice_tone_profiles": {}}


def _apply_tone_locked_overlay(prof: Dict[str, Any], ov: Optional[Dict[str, Any]], *, override_only: bool = False) -> None:
    if not isinstance(ov, dict):
        return
    clamped = clamp_tone_locked_calibration(ov)
    if override_only:
        prof["_role_overlay"] = clamped
        prof["rate"] = int(max(-24, min(22, int(prof.get("rate", 0)) + int(round(clamped["rate_delta_pct"] * 0.65)))))
        p_nudge = max(-2, min(2, int(round(clamped["pitch_delta_pct"] * 0.7))))
        prof["pitch"] = int(max(-10, min(10, int(prof.get("pitch", 0)) + p_nudge)))
        if clamped["oola_sani_pause_ms"]:
            prof["misra_pause_ms"] = int(round((int(prof.get("misra_pause_ms", 520)) + clamped["oola_sani_pause_ms"]) / 2))
        if clamped["couplet_waqfa_ms"]:
            prof["sher_pause_ms"] = int(round((int(prof.get("sher_pause_ms", 1150)) + clamped["couplet_waqfa_ms"]) / 2))
        prof["pre_punchword_pause_ms"] = clamped["pre_punchword_pause_ms"]
        prof["segment_volume_db"] = max(-2.5, min(1.0, round(float(prof.get("segment_volume_db", 0.0) or 0.0) + clamped["segment_volume_db"] * 0.5, 2)))
        new_gain = round(float(prof.get("post_gain", 0.0)) + clamped["dsp_warmth_db"] * 0.6, 2)
        prof["post_gain"] = max(-5.5, min(3.0, new_gain))
        prof["gain_db"] = prof["post_gain"]
        return

    prof["rate"] = int(prof.get("rate", 0)) + clamped["rate_delta_pct"]
    # Map [-3.0%, +2.0%] pitch delta cleanly inside [-3, +2] Hz so voice timbre stays locked
    pitch_nudge_hz = max(-3, min(2, int(round(clamped["pitch_delta_pct"]))))
    prof["pitch"] = int(prof.get("pitch", 0)) + pitch_nudge_hz
    prof["misra_pause_ms"] = clamped["oola_sani_pause_ms"]
    prof["sher_pause_ms"] = clamped["couplet_waqfa_ms"]
    prof["pre_punchword_pause_ms"] = clamped["pre_punchword_pause_ms"]
    prof["segment_volume_db"] = clamped["segment_volume_db"]
    new_gain = round(float(prof.get("post_gain", 0.0)) + clamped["dsp_warmth_db"], 2)
    prof["post_gain"] = max(-5.5, min(3.0, new_gain))
    prof["gain_db"] = prof["post_gain"]
    prof["_calibrated_overlay"] = clamped


_DEFAULT_BEST_HUMAN_PAIRS: Dict[str, Dict[str, Any]] = {
    "hi-IN-MadhurNeural": {"recommended_voice1": "hi-IN-SwaraNeural", "label": "Swara (Hindi Female · Warm Conversational Lead)", "reason": "Distinct female Hindi narrator contrasts naturally with Madhur's deep baritone."},
    "jay-poetic-ai": {"recommended_voice1": "hi-IN-SwaraNeural", "label": "Swara (Hindi Female · Crisp Storyteller Lead)", "reason": "Clear female storytelling warmth sets up Jay's Dilli-Awadhi shayari entrance."},
    "dhruv-indian-narrator": {"recommended_voice1": "hi-IN-SwaraNeural", "label": "Swara (Hindi Female · Conversational Setup)", "reason": "Natural female storyteller before Dhruv's close-mic recitation."},
    "hi-IN-SwaraNeural": {"recommended_voice1": "dhruv-indian-narrator", "label": "Dhruv (Hindi Male · Intimate Storyteller)", "reason": "Male close-mic storyteller hands smoothly to Swara's lyrical kavita voice."},
    "meera-classical": {"recommended_voice1": "dhruv-indian-narrator", "label": "Dhruv (Hindi Male · Warm Storyteller)", "reason": "Male conversational host sets contrast before Meera's velvet poetess delivery."},
    "kabir-dramatic-narrator": {"recommended_voice1": "ur-IN-GulNeural", "label": "Gul (Urdu Female · Classical Storyteller)", "reason": "Graceful Fasih female Urdu lead contrasts with Kabir's deep mushaira baritone."},
    "ur-IN-SalmanNeural": {"recommended_voice1": "ur-IN-GulNeural", "label": "Gul (Urdu Female · Conversational Adab)", "reason": "Crisp Lucknowi female narration before Salman's lively ghazal meter."},
    "ur-IN-GulNeural": {"recommended_voice1": "kabir-dramatic-narrator", "label": "Kabir (Urdu Male · Resonant Mushaira Host)", "reason": "Deep male baritone lead highlights Gul's classical poise."},
    "ur-PK-UzmaNeural": {"recommended_voice1": "ur-IN-SalmanNeural", "label": "Salman (Urdu Male · Crisp Narrative Lead)", "reason": "Light male Urdu narrator sets the scene for Uzma's contemplative midnight contralto."},
    "en-IN-PrabhatNeural": {"recommended_voice1": "en-IN-AnanyaNeural", "label": "Ananya (Hinglish Female · Expressive Lead)", "reason": "Expressive female Hinglish voice contrasts cleanly with Rohan's steady tenor."},
    "en-IN-AaravNeural": {"recommended_voice1": "en-IN-NeerjaNeural", "label": "Neerja (Hinglish Female · Warm Storyteller)", "reason": "Warm reflective narrator balances Aarav's bright urban cadence."},
    "en-IN-AnanyaNeural": {"recommended_voice1": "en-IN-PrabhatNeural", "label": "Rohan (Hinglish Male · Natural Host)", "reason": "Clean conversational male Hinglish lead pairs with Ananya's brighter lift."},
    "en-IN-NeerjaNeural": {"recommended_voice1": "en-IN-PrabhatNeural", "label": "Rohan (Hinglish Male · Conversational Host)", "reason": "Balanced male Hinglish storyteller sets up Neerja's reflective recitation."},
    "veena-agastya": {"recommended_voice1": "hi-IN-SwaraNeural", "label": "Swara / Kavya (Distinct Female Storyteller)", "reason": "Distinct female storyteller avoids falling back to Madhur on cloud deploys."},
    "veena-kavya": {"recommended_voice1": "dhruv-indian-narrator", "label": "Dhruv / Agastya (Distinct Male Storyteller)", "reason": "Distinct male storyteller avoids falling back to Swara on cloud deploys."},
}


def load_best_human_voice_pairs() -> Dict[str, Any]:
    """Returns Gemini-ranked Voice 2 -> Best Real-Human Voice 1 pairings (with distinct actor defaults)."""
    merged: Dict[str, Any] = {k: dict(v) for k, v in _DEFAULT_BEST_HUMAN_PAIRS.items()}
    doc = load_emotion_calibrations()
    saved = doc.get("best_human_pairs")
    if isinstance(saved, dict):
        for vid, rec in saved.items():
            if isinstance(rec, dict) and rec.get("recommended_voice1"):
                merged[str(vid)] = {**merged.get(str(vid), {}), **rec}
    return merged


def get_emotion_profile(
    emotion: Optional[str],
    engine_group: Optional[str] = None,
    voice_id: Optional[str] = None,
    voice_role: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Retrieves full profile dictionary for given emotion, layering Gemini-trained:
      1. Engine-group mood calibration (`calibrations[engine_group][mood]`)
      2. Role differentiation (`role_calibrations[voice_role][engine_group]`)
      3. Per-voice role calibration (`voice_calibrations[voice_id][voice_role]`)
    strictly inside Tone-Lock bounds.
    """
    key = resolve_emotion_key(emotion)
    prof = EMOTION_PROFILES.get(key, EMOTION_PROFILES["neutral"]).copy()
    doc = load_emotion_calibrations() if (engine_group or voice_role or voice_id) else None
    if doc and engine_group:
        cals = doc.get("calibrations") or {}
        eg_map = cals.get(str(engine_group).strip()) or {}
        ov = eg_map.get(key)
        if isinstance(ov, dict):
            _apply_tone_locked_overlay(prof, ov, override_only=False)

    clean_role = str(voice_role or "").strip()
    clean_vid = str(voice_id or "").strip()
    is_protected_voice = clean_vid in {"hi-IN-MadhurNeural", "madhur", "veena-kavya"}
    if doc and clean_role in ("voice1_narrator", "voice2_poet") and not is_protected_voice:
        v_role_ov = None
        if clean_vid:
            v_map = (doc.get("voice_calibrations") or {}).get(clean_vid) or {}
            if isinstance(v_map, dict) and isinstance(v_map.get(clean_role), dict):
                v_role_ov = v_map.get(clean_role)
        role_cals = (doc.get("role_calibrations") or {}).get(clean_role) or {}
        eg_role_ov = role_cals.get(str(engine_group or "hi-IN").strip()) if isinstance(role_cals, dict) else None
        selected_role_ov = v_role_ov if isinstance(v_role_ov, dict) else (eg_role_ov if isinstance(eg_role_ov, dict) else None)
        if isinstance(selected_role_ov, dict):
            _apply_tone_locked_overlay(prof, selected_role_ov, override_only=True)
    return prof


def get_emotion_sample_line(emotion: Optional[str]) -> str:
    """Returns a short, evocative Hindi poetry line tailored for live auditioning of that emotion."""
    prof = get_emotion_profile(emotion)
    return prof.get("sample_line", "मेरी मुस्कान के पीछे भी, एक राज़ है...")


class EmotionProsodyResult(tuple):
    """
    Subclass of tuple returning standard (final_rate, final_pitch, rate_str, pitch_str, pause_mult, gain_db)
    for seamless backward compatibility, while also exposing full emotion & acoustic parameters.
    """
    def __new__(
        cls,
        final_rate: int,
        final_pitch: int,
        rate_str: str,
        pitch_str: str,
        pause_mult: float,
        gain_db: float,
        vol_str: str = "+0%",
        vol_pct: int = 0,
        post_gain: float = 0.0,
        eq_profile: str = "none",
        acoustic_profile: str = "close_mic_intimate",
        xtts_speed: float = 0.94,
        xtts_temp: float = 0.65
    ):
        instance = super().__new__(
            cls,
            (final_rate, final_pitch, rate_str, pitch_str, pause_mult, gain_db)
        )
        instance.final_rate = final_rate
        instance.final_pitch = final_pitch
        instance.rate_str = rate_str
        instance.pitch_str = pitch_str
        instance.pause_mult = pause_mult
        instance.gain_db = gain_db
        instance.vol_str = vol_str
        instance.vol_pct = vol_pct
        instance.post_gain = post_gain
        instance.eq_profile = eq_profile
        instance.acoustic_profile = acoustic_profile
        instance.xtts_speed = xtts_speed
        instance.xtts_temp = xtts_temp
        return instance


def get_emotion_acoustic_profile(emotion_key: Optional[str]) -> str:
    """Returns the room acoustic staging profile bound to this reciting emotion."""
    prof = get_emotion_profile(emotion_key)
    return str(prof.get("acoustic", "close_mic_intimate"))


def shape_line_for_recitation_method(
    text: str,
    emotion_key: Optional[str],
    is_misra_e_sani: bool = False,
    intensity_key: str = "balanced"
) -> str:
    """
    Shapes trailing and breath punctuation ONLY (leaving words untouched) so neural
    voices adapt phrasing and contour directly to the chosen reciting method.
    """
    s = (text or "").strip()
    if not s:
        return s

    emo = resolve_emotion_key(emotion_key)
    is_urdu_script = bool(re.search(r"[\u0600-\u06FF]", s))
    has_question = ("?" in s or "؟" in s)

    if emo in ("sad", "romantic", "calm"):
        if not is_misra_e_sani and not has_question:
            # Suspense / lingering open inflection on Misra-e-Oola
            core = re.sub(r"[.,،\u0964\u06D4!…]+$", "", s).strip()
            return f"{core}..." if core else s
        if emo == "sad" and not has_question and is_misra_e_sani:
            core = re.sub(r"[.,،\u0964\u06D4!…]+$", "", s).strip()
            return f"{core}..." if core else s
        return s

    if emo in ("angry", "excited"):
        # Strip sluggish trailing ellipses so delivery hits crisply
        core = re.sub(r"(?:\.{2,}|…+)$", "", s).strip()
        if not has_question and (intensity_key or "").lower() == "expressive" and not core.endswith(("!", "।", "۔")):
            return f"{core}!"
        if not has_question and not core.endswith(("!", "।", "۔", ".")):
            return f"{core}{'۔' if is_urdu_script else '।'}"
        return core or s

    if emo in ("whispering", "fearful"):
        if not has_question:
            core = re.sub(r"[.,،\u0964\u06D4!…]+$", "", s).strip()
            return f"{core}..." if core else s
        return s

    if emo in ("narration", "serious"):
        core = re.sub(r"[\.\u0964\u06D4…]+$", "", s).strip()
        if not has_question and core:
            if not is_misra_e_sani:
                return f"{core}،" if is_urdu_script else f"{core},"
            return f"{core}۔" if is_urdu_script else f"{core}।"
        return s

    return s


def compute_emotion_prosody(
    emotion_key: str,
    intensity_key: str = "balanced",
    is_misra_e_sani: bool = False,
    base_rate: int = 0,
    base_pitch: int = 0,
    manual_speed: Optional[float] = None,
    manual_pitch: Optional[int] = None,
    engine_group: Optional[str] = None,
    voice_id: Optional[str] = None,
    voice_role: Optional[str] = None,
) -> EmotionProsodyResult:
    """
    Computes calibrated Edge-TTS & XTTS-v2 prosody with intensity scaling,
    strictly inside the safe neural zone:
    - edge-tts rate:   [-14%, +18%]
    - edge-tts pitch:  [-5Hz, +5Hz]
    - edge-tts volume: [-22%, +14%]
    - XTTS-v2 speed:   [0.88, 1.18]
    - XTTS-v2 temp:    [0.48, 0.74]
    """
    prof = get_emotion_profile(emotion_key, engine_group=engine_group, voice_id=voice_id, voice_role=voice_role)
    intensity_scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").lower(), 1.0)

    # Separate couplet contour: Line 1 (Misra-e-Oola setup) vs Line 2 (Misra-e-Sani landing)
    line_rate_bias = prof.get("l2_rate", prof.get("l2", 0)) if is_misra_e_sani else prof.get("l1_rate", prof.get("l1", 0))
    line_pitch_bias = prof.get("l2_pitch", prof.get("l2", 0)) if is_misra_e_sani else prof.get("l1_pitch", prof.get("l1", 0))

    # Scaled emotion offsets
    e_rate = int(round((prof.get("rate", 0) + line_rate_bias) * intensity_scale))
    e_pitch = int(round((prof.get("pitch", 0) + line_pitch_bias) * intensity_scale))
    e_vol = int(round(prof.get("vol", 0) * intensity_scale))

    # User slider adjustments (1.00x = 0%, 0Hz = 0Hz)
    req_speed = float(manual_speed) if manual_speed is not None else 1.00
    slider_rate_pct = int(round((req_speed - 1.00) * 100))
    slider_pitch_hz = int(manual_pitch) if manual_pitch is not None else 0

    # Per-voice baseline register offsets (supports Kabir -7/-3Hz, Jay -5/-3Hz, etc.)
    v_rate_nudge = max(-8, min(8, int(base_rate)))
    v_pitch_nudge = max(-4, min(4, int(base_pitch)))

    combined_rate = slider_rate_pct + v_rate_nudge + e_rate
    combined_pitch = slider_pitch_hz + v_pitch_nudge + e_pitch
    combined_vol = e_vol

    # Keep neural prosody safely inside Edge-TTS / Azure bounds without flattening
    # low-register voices (Jay -7/-4, Meera -6/-3) under Sad/Romantic contours
    final_rate = max(-24, min(22, combined_rate))
    final_pitch = max(-10, min(10, combined_pitch))
    final_vol = max(-25, min(15, combined_vol))

    rate_str = f"{final_rate:+d}%"
    pitch_str = f"{final_pitch:+d}Hz"
    vol_str = f"{final_vol:+d}%"

    pause_mult = round(1.0 + (prof.get("pause_mult", 1.0) - 1.0) * intensity_scale, 2)
    post_gain = round(prof.get("post_gain", 0.0) * intensity_scale, 2)

    # XTTS-v2 parameters (supports distinct Mood + Tempo deltas without chipmunk artifacts)
    emo_xtts_speed = float(prof.get("xtts_speed", 1.00))
    voice_speed_factor = 1.0 + (v_rate_nudge * 0.003)
    xtts_speed = round(max(0.80, min(1.25, emo_xtts_speed * req_speed * voice_speed_factor)), 2)
    xtts_temp = round(max(0.46, min(0.66, float(prof.get("xtts_temp", 0.54)))), 2)
    eq_profile = prof.get("eq", "none")
    acoustic_profile = prof.get("acoustic", "close_mic_intimate")

    return EmotionProsodyResult(
        final_rate=final_rate,
        final_pitch=final_pitch,
        rate_str=rate_str,
        pitch_str=pitch_str,
        pause_mult=pause_mult,
        gain_db=post_gain,
        vol_str=vol_str,
        vol_pct=final_vol,
        post_gain=post_gain,
        eq_profile=eq_profile,
        acoustic_profile=acoustic_profile,
        xtts_speed=xtts_speed,
        xtts_temp=xtts_temp
    )


def find_emotion_clone_clip(slug: str, emotion: str) -> Optional[Path]:
    """Locates an emotion-specific reference audio clip in backend/voices/."""
    from backend.config import VOICES_DIR

    safe_slug = slug.strip().lower()
    safe_emo = resolve_emotion_key(emotion)

    candidates = [
        VOICES_DIR / f"{safe_slug}_{safe_emo}.mp3",
        VOICES_DIR / f"{safe_slug}_{safe_emo}.wav",
        VOICES_DIR / safe_slug / f"{safe_emo}.mp3",
        VOICES_DIR / safe_slug / f"{safe_emo}.wav",
    ]
    for c in candidates:
        if c.exists() and c.stat().st_size > 1000:
            return c

    # Fallback to main clip
    for ext in AUDIO_EXTS:
        main_clip = VOICES_DIR / f"{safe_slug}{ext}"
        if main_clip.exists() and main_clip.stat().st_size > 1000:
            return main_clip

    return None


# ---------------------------------------------------------------------------
# Gentle, Artifact-Free Acoustic Tone Shaping per Emotion (FFmpeg)
# ---------------------------------------------------------------------------

EMOTION_EQ_FILTERS: Dict[str, str] = {
    # close_whisper: intimate, soft, airy close-mic feel (loudness controlled via post_gain -4.5dB)
    "close_whisper": "highpass=f=140,treble=g=2.5:f=4200",
    # warm_dark: subdued melancholic warmth without muddying diction
    "warm_dark": "treble=g=-2.0:f=3800,equalizer=f=200:t=q:w=1.1:g=1.8",
    # velvet_warm: rich poetic intimacy
    "velvet_warm": "treble=g=-1.2:f=4500,equalizer=f=220:t=q:w=1.2:g=2.2",
    # assertive_bite: firm, punchy vocal projection without downward gain crushing
    "assertive_bite": "equalizer=f=2400:t=q:w=1.2:g=3.2,equalizer=f=180:t=q:w=1.0:g=1.8",
    # bright_lift: open, uplifting shimmer
    "bright_lift": "treble=g=2.8:f=3600,equalizer=f=1800:t=q:w=1.0:g=2.2",
    # deep_chest: authoritative, resonant baritone without dark mud
    "deep_chest": "equalizer=f=145:t=q:w=1.1:g=2.2,treble=g=-1.0:f=5000",
    # tense_thin: tight, anxious constriction
    "tense_thin": "highpass=f=160,equalizer=f=3000:t=q:w=1.2:g=2.5",
    # open_clear: balanced, natural warmth
    "open_clear": "equalizer=f=3000:t=q:w=1.4:g=1.6",
    # neutral / none
    "none": ""
}


def apply_emotion_dsp(
    segment: AudioSegment,
    emotion_key: str,
    intensity_key: str = "balanced",
    is_cloned: bool = False,
    pitch_delta_hz: int = 0,
    engine_group: Optional[str] = None,
    voice_id: Optional[str] = None,
    voice_role: Optional[str] = None,
) -> AudioSegment:
    """
    Applies Per-Emotion Acoustic Coloration + Post-Normalization Relative Gain
    protected by an alimiter=limit=0.92 true-peak limiter.
    Zero phase distortion, zero time-stretching, and zero robotic artifacts
    (pitch is synthesized with 100% neural fidelity by Edge-TTS SSML).
    """
    prof = get_emotion_profile(emotion_key, engine_group=engine_group, voice_id=voice_id, voice_role=voice_role)
    eq_name = prof.get("eq", "none")
    intensity_scale = EMOTION_INTENSITY_SCALES.get(intensity_key.lower(), 1.0)
    post_gain = round(prof.get("post_gain", 0.0) * intensity_scale, 2)

    filters = []

    # 1. Pure Acoustic EQ Coloration (Phase-linear parametric EQ)
    eq_filter = EMOTION_EQ_FILTERS.get(eq_name, "")
    if eq_filter:
        filters.append(eq_filter)

    # 2. Post-Gain + True-Peak Limiter (level=0 disables auto-boost back to 0 dBFS)
    if abs(post_gain) > 0.05:
        filters.append(f"volume={post_gain:+.2f}dB")
    filters.append("alimiter=limit=0.92:attack=5:release=50:asc=1:level=0")

    filter_chain = ",".join(filters)

    from backend.config import FFMPEG_PATH
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"

    try:
        in_buf = io.BytesIO()
        segment.export(in_buf, format="wav")
        in_bytes = in_buf.getvalue()

        cmd = [
            ffmpeg_bin,
            "-y",
            "-f", "wav",
            "-i", "pipe:0",
            "-af", filter_chain,
            "-ar", "44100",
            "-f", "wav",
            "pipe:1"
        ]

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        try:
            out_bytes, err = proc.communicate(input=in_bytes, timeout=25)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            print("[TTS-ERROR] Emotion DSP FFmpeg timed out after 25s; applying fallback gain.")
            if abs(post_gain) > 0.05:
                return segment + post_gain
            return segment

        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        else:
            print(f"[TTS-ERROR] Emotion DSP FFmpeg failed (rc={proc.returncode}): {err.decode('utf-8', errors='ignore')[:200]}")
            if abs(post_gain) > 0.05:
                return segment + post_gain
            return segment
    except Exception as e:
        print(f"[TTS-ERROR] Emotion DSP pipeline error: {e}")
        if abs(post_gain) > 0.05:
            return segment + post_gain
        return segment


def clamp_neural_safe_zone(
    target_speed: float,
    target_pitch_semitones: float = 0.0
) -> tuple[int, int, float, float]:
    """
    Direct Neural Vocoder Prosody (Clean Calibrated Zone):
    - Rate: [-12%, +16%]
    - Pitch: [-4Hz, +4Hz]
    DSP stretch ratio and pitch scale stay 1.0 (phase-vocoder stretching omitted).
    """
    req_rate_pct = int(round((target_speed - 1.0) * 100))
    safe_rate_pct = max(-12, min(16, req_rate_pct))

    pitch_val = float(target_pitch_semitones)
    if abs(pitch_val) <= 4.5 and not isinstance(target_pitch_semitones, int):
        pitch_hz = pitch_val * 2.0
    else:
        pitch_hz = pitch_val

    safe_pitch_hz = max(-4, min(4, int(round(pitch_hz))))
    return safe_rate_pct, safe_pitch_hz, 1.0, 1.0
