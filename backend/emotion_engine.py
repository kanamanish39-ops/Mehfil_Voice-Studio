"""
Mehfil Voice Studio - 3-Layer Emotional Recitation Engine
=========================================================
Orchestrates distinct, clearly audible emotional poetic delivery across all Indian voices
(without relying on ignored `mstts:express-as` tags on hi-IN / ur-IN / ur-PK Edge-TTS):

Layer 1: Relative Prosody Composition (`persona.base_prosody + emotion.delta`) clamped safely:
  - `final_rate`:   [-35%, +20%]
  - `final_pitch`:  [-14Hz, +10Hz]
  - `final_volume`: [-15%, +15%]

Layer 2: Line-by-Line Dynamic Pause & Couplet (*Misra* / *Sher*) Cadence Sculpting:
  - `dard` / `tanhai`: 400ms mid-line, 1050ms misra, 1850ms sher + -4% punchline slow-down
  - `ishq`:            300ms mid-line, 850ms misra, 1500ms sher
  - `junoon`:          200ms mid-line, 450ms misra, 900ms sher + +4% closing line punch
  - `ruhani`:          350ms mid-line, 950ms misra, 1700ms sher

Layer 3: Emotion-Specific FFmpeg Acoustic Mastering Chain + `loudnorm=I=-16:TP=-1.5:LRA=11`
  - `neutral`: Bypass emotion filter chain (100% preserves Kavya & default persona sound)
  - `dard` / `ishq` / `junoon` / `tanhai` / `ruhani` (+ extra stage styles): distinct EQ/comp/reverb
"""

from __future__ import annotations

import io
import math
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from pydub import AudioSegment

from backend.config import BASE_DIR, VOICES_DIR

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac"}

EMOTION_INTENSITY_SCALES: Dict[str, float] = {
    "subtle": 0.65,
    "balanced": 1.00,
    "expressive": 1.25,
}

# Canonical 6 Signature Shayari Emotions + Auxiliary Stage Styles
EMOTION_PROFILES: Dict[str, Dict[str, Any]] = {
    "neutral": {
        "id": "neutral",
        "name": "Neutral (सामान्य)",
        "hindi_name": "सामान्य",
        "display_name": "😐 सामान्य • Neutral",
        "emoji": "😐",
        "method_hint": "सामान्य • Natural Cadence • Clean Studio Baseline",
        "readout_badge": "सामान्य • Natural Cadence • Clean Studio Baseline",
        "rate": 0,
        "l1_rate": 0,
        "l2_rate": 0,
        "pitch": 0,
        "l1_pitch": 0,
        "l2_pitch": 0,
        "vol": 0,
        "l1_vol": 0,
        "l2_vol": 0,
        "caesura_pause_ms": 300,
        "misra_pause_ms": 750,
        "sher_pause_ms": 1400,
        "pause_mult": 1.00,
        "gain_db": 0.0,
        "post_gain": 0.0,
        "xtts_speed": 1.00,
        "xtts_temp": 0.48,
        "eq": "none",
        "ffmpeg_filter": "",
        "acoustic": "close_mic_intimate",
        "sample_line": "मेरी मुस्कान के पीछे भी, एक राज़ है...",
    },
    "dard": {
        "id": "dard",
        "name": "Dard (दर्द)",
        "hindi_name": "दर्द",
        "display_name": "🥀 दर्द • Melancholy",
        "emoji": "🥀",
        "method_hint": "दर्द • Slow Cadence (-14% / -5Hz) • Deep Pauses • Intimate Reverb",
        "readout_badge": "दर्द • Slow Cadence • Deep Pauses • Intimate Reverb",
        "rate": -14,
        "l1_rate": 0,
        "l2_rate": -4,
        "pitch": -5,
        "l1_pitch": 0,
        "l2_pitch": -2,
        "vol": -6,
        "l1_vol": 0,
        "l2_vol": 0,
        "caesura_pause_ms": 400,
        "misra_pause_ms": 1050,
        "sher_pause_ms": 1850,
        "pause_mult": 1.00,
        "gain_db": -0.6,
        "post_gain": -0.6,
        "xtts_speed": 0.88,
        "xtts_temp": 0.50,
        "eq": "dard_reverb",
        "ffmpeg_filter": "equalizer=f=180:t=q:w=1.2:g=2.5,highshelf=f=5500:g=-3,aecho=0.8:0.88:45:0.18",
        "acoustic": "close_mic_intimate",
        "sample_line": "रूह में दफ़न आज भी कुछ दर्द भरे जज़्बात हैं...",
    },
    "ishq": {
        "id": "ishq",
        "name": "Ishq (इश्क़)",
        "hindi_name": "इश्क़",
        "display_name": "❤️ इश्क़ • Romantic",
        "emoji": "❤️",
        "method_hint": "इश्क़ • Velvet Flow (-10% / -2Hz) • Gentle Pauses • Warm Sheen",
        "readout_badge": "इश्क़ • Velvet Flow • Gentle Pauses • Warm Sheen",
        "rate": -10,
        "l1_rate": 0,
        "l2_rate": -2,
        "pitch": -2,
        "l1_pitch": 0,
        "l2_pitch": -2,
        "vol": -4,
        "l1_vol": 0,
        "l2_vol": 0,
        "caesura_pause_ms": 300,
        "misra_pause_ms": 850,
        "sher_pause_ms": 1500,
        "pause_mult": 1.00,
        "gain_db": -0.3,
        "post_gain": -0.3,
        "xtts_speed": 0.91,
        "xtts_temp": 0.55,
        "eq": "ishq_velvet",
        "ffmpeg_filter": "equalizer=f=220:t=q:w=1.2:g=2,highshelf=f=7000:g=1.5,acompressor=threshold=-20dB:ratio=2.2",
        "acoustic": "close_mic_intimate",
        "sample_line": "तेरी आँखों में डूबकर हर लम्हा हसीं लगता है...",
    },
    "junoon": {
        "id": "junoon",
        "name": "Junoon (जुनून)",
        "hindi_name": "जुनून",
        "display_name": "🔥 जुनून • Intense / Inquilab",
        "emoji": "🔥",
        "method_hint": "जुनून • Urgent Cadence (+8% / +4Hz) • Crisp Pauses • Punchy Stage Presence",
        "readout_badge": "जुनून • Urgent Cadence • Crisp Pauses • Punchy Stage Presence",
        "rate": 8,
        "l1_rate": 0,
        "l2_rate": 2,
        "pitch": 4,
        "l1_pitch": 0,
        "l2_pitch": 2,
        "vol": 8,
        "l1_vol": 0,
        "l2_vol": 4,
        "caesura_pause_ms": 200,
        "misra_pause_ms": 450,
        "sher_pause_ms": 900,
        "pause_mult": 1.00,
        "gain_db": 0.8,
        "post_gain": 0.8,
        "xtts_speed": 1.08,
        "xtts_temp": 0.66,
        "eq": "junoon_stage",
        "ffmpeg_filter": "equalizer=f=2600:t=q:w=1.4:g=3.5,equalizer=f=140:t=q:w=1.2:g=2,acompressor=threshold=-16dB:ratio=3.5:attack=5:release=60",
        "acoustic": "close_mic_intimate",
        "sample_line": "वक़्त की इस बेरुख़ी को अब हम कभी नहीं सहेंगे...",
    },
    "tanhai": {
        "id": "tanhai",
        "name": "Tanhai (तन्हाई)",
        "hindi_name": "तन्हाई",
        "display_name": "🌙 तन्हाई • Midnight Intimate",
        "emoji": "🌙",
        "method_hint": "तन्हाई • Midnight Slow (-16% / -3Hz) • Deep Pauses • Close-Mic Warmth",
        "readout_badge": "तन्हाई • Midnight Slow • Deep Pauses • Close-Mic Warmth",
        "rate": -16,
        "l1_rate": 0,
        "l2_rate": -4,
        "pitch": -3,
        "l1_pitch": 0,
        "l2_pitch": -1,
        "vol": -10,
        "l1_vol": 0,
        "l2_vol": -2,
        "caesura_pause_ms": 400,
        "misra_pause_ms": 1050,
        "sher_pause_ms": 1850,
        "pause_mult": 1.00,
        "gain_db": -1.2,
        "post_gain": -1.2,
        "xtts_speed": 0.88,
        "xtts_temp": 0.49,
        "eq": "tanhai_midnight",
        "ffmpeg_filter": "equalizer=f=150:t=q:w=1.0:g=3.5,highshelf=f=4500:g=-2.5,acompressor=threshold=-22dB:ratio=2.5",
        "acoustic": "close_mic_intimate",
        "sample_line": "ख़ामोशी में भी तेरा नाम धीरे से गुनगुनाते हैं...",
    },
    "ruhani": {
        "id": "ruhani",
        "name": "Ruhani (रूहानी)",
        "hindi_name": "रूहानी",
        "display_name": "🕌 रूहानी • Sufi",
        "emoji": "🕌",
        "method_hint": "रूहानी • Sufi Meditative (-12% / -4Hz) • Spacious Pauses • Resonant Hall Echo",
        "readout_badge": "रूहानी • Meditative Cadence • Spacious Pauses • Resonant Hall Echo",
        "rate": -12,
        "l1_rate": 0,
        "l2_rate": -2,
        "pitch": -4,
        "l1_pitch": 0,
        "l2_pitch": -1,
        "vol": 0,
        "l1_vol": 0,
        "l2_vol": 0,
        "caesura_pause_ms": 350,
        "misra_pause_ms": 950,
        "sher_pause_ms": 1700,
        "pause_mult": 1.00,
        "gain_db": 0.0,
        "post_gain": 0.0,
        "xtts_speed": 0.90,
        "xtts_temp": 0.52,
        "eq": "ruhani_sufi",
        "ffmpeg_filter": "equalizer=f=200:t=q:w=1.2:g=2.5,aecho=0.8:0.85:70|110:0.22|0.14",
        "acoustic": "close_mic_intimate",
        "sample_line": "सुकून भरी रात में रूह की आवाज़ गूँजती है...",
    },
    "happy": {
        "id": "happy",
        "name": "Happy (ख़ुशी)",
        "hindi_name": "ख़ुशी",
        "display_name": "😊 ख़ुशी • Happy",
        "emoji": "😊",
        "method_hint": "ख़ुशी • Uplifted Radiance (+5% / +2Hz) • Light Pauses • Bright Sheen",
        "readout_badge": "ख़ुशी • Uplifted Radiance • Light Pauses • Bright Sheen",
        "rate": 5,
        "l1_rate": 0,
        "l2_rate": 0,
        "pitch": 2,
        "l1_pitch": 1,
        "l2_pitch": 0,
        "vol": 4,
        "l1_vol": 0,
        "l2_vol": 2,
        "caesura_pause_ms": 260,
        "misra_pause_ms": 550,
        "sher_pause_ms": 1100,
        "pause_mult": 1.00,
        "gain_db": 0.4,
        "post_gain": 0.4,
        "xtts_speed": 1.05,
        "xtts_temp": 0.64,
        "eq": "bright_lift",
        "ffmpeg_filter": "equalizer=f=1800:t=q:w=1.0:g=2.2,highshelf=f=3600:g=2.5",
        "acoustic": "close_mic_intimate",
        "sample_line": "तेरी हँसी से आज फिर महफ़िल सजी है...",
    },
    "serious": {
        "id": "serious",
        "name": "Serious (संजीदा)",
        "hindi_name": "संजीदा",
        "display_name": "⚖️ संजीदा • Serious",
        "emoji": "⚖️",
        "method_hint": "संजीदा • Grave Authority (-8% / -4Hz) • Measured Pauses • Deep Chest Weight",
        "readout_badge": "संजीदा • Grave Authority • Measured Pauses • Deep Chest",
        "rate": -8,
        "l1_rate": 0,
        "l2_rate": -2,
        "pitch": -4,
        "l1_pitch": 0,
        "l2_pitch": -1,
        "vol": 4,
        "l1_vol": 0,
        "l2_vol": 0,
        "caesura_pause_ms": 340,
        "misra_pause_ms": 900,
        "sher_pause_ms": 1650,
        "pause_mult": 1.00,
        "gain_db": 0.3,
        "post_gain": 0.3,
        "xtts_speed": 0.93,
        "xtts_temp": 0.54,
        "eq": "deep_chest",
        "ffmpeg_filter": "equalizer=f=145:t=q:w=1.1:g=2.5,highshelf=f=5000:g=-1.5",
        "acoustic": "close_mic_intimate",
        "sample_line": "क़िस्मत के फ़ैसले वक़्त की तह में दफ़न रहते हैं...",
    },
    "narration": {
        "id": "narration",
        "name": "Dastangoi (दास्तान)",
        "hindi_name": "दास्तान",
        "display_name": "🎙️ दास्तान • Narration",
        "emoji": "🎙️",
        "method_hint": "दास्तान • Mushaira Arc (+2Hz→-3Hz) • Dramatic Pauses • Stage Presence",
        "readout_badge": "दास्तान • Mushaira Arc • Dramatic Pauses • Stage Resonance",
        "rate": -6,
        "l1_rate": 1,
        "l2_rate": -3,
        "pitch": 0,
        "l1_pitch": 2,
        "l2_pitch": -3,
        "vol": 5,
        "l1_vol": 0,
        "l2_vol": 2,
        "caesura_pause_ms": 320,
        "misra_pause_ms": 880,
        "sher_pause_ms": 1600,
        "pause_mult": 1.00,
        "gain_db": 0.4,
        "post_gain": 0.4,
        "xtts_speed": 0.95,
        "xtts_temp": 0.56,
        "eq": "narration_stage",
        "ffmpeg_filter": "equalizer=f=160:t=q:w=1.1:g=2.0,equalizer=f=2400:t=q:w=1.3:g=2.0,acompressor=threshold=-18dB:ratio=2.4",
        "acoustic": "close_mic_intimate",
        "sample_line": "दास्तान-ए-इश्क़ की शुरुआत कुछ इस तरह हुई थी...",
    },
    "fearful": {
        "id": "fearful",
        "name": "Fearful (ख़ौफ़)",
        "hindi_name": "ख़ौफ़",
        "display_name": "😨 ख़ौफ़ • Apprehensive",
        "emoji": "😨",
        "method_hint": "ख़ौफ़ • Hushed Tension (+3% / +2Hz) • Tight Pauses • Close Shadow EQ",
        "readout_badge": "ख़ौफ़ • Hushed Tension • Tight Pauses • Shadow Close-Mic",
        "rate": 3,
        "l1_rate": 1,
        "l2_rate": -2,
        "pitch": 2,
        "l1_pitch": 1,
        "l2_pitch": -1,
        "vol": -8,
        "l1_vol": 0,
        "l2_vol": -2,
        "caesura_pause_ms": 280,
        "misra_pause_ms": 720,
        "sher_pause_ms": 1480,
        "pause_mult": 1.00,
        "gain_db": -0.8,
        "post_gain": -0.8,
        "xtts_speed": 1.02,
        "xtts_temp": 0.64,
        "eq": "tense_thin",
        "ffmpeg_filter": "highpass=f=160,equalizer=f=3000:t=q:w=1.2:g=2.5,acompressor=threshold=-20dB:ratio=2.6",
        "acoustic": "close_mic_intimate",
        "sample_line": "अँधेरे सन्नाटे में हर साया अजनबी लगता है...",
    },
}

# Canonical + Legacy Compatibility Aliases
EMOTION_LEGACY_ALIASES: Dict[str, str] = {
    "sad": "dard",
    "melancholic": "dard",
    "melancholy": "dard",
    "deep_dard": "dard",
    "dard_tanhai": "dard",
    "gamgeen": "dard",
    "romantic": "ishq",
    "late_night_mehfil": "ishq",
    "taranum": "ishq",
    "tender": "ishq",
    "ishqiya": "ishq",
    "angry": "junoon",
    "intense": "junoon",
    "inquilab": "junoon",
    "angry_josh": "junoon",
    "anger": "junoon",
    "excited": "junoon",
    "josh": "junoon",
    "whispering": "tanhai",
    "whisper": "tanhai",
    "sargoshi": "tanhai",
    "midnight": "tanhai",
    "midnight_intimate": "tanhai",
    "mysterious": "tanhai",
    "calm": "ruhani",
    "sukoon": "ruhani",
    "sufi": "ruhani",
    "roohani": "ruhani",
    "spiritual": "ruhani",
    "friendly": "happy",
    "khushnuma": "happy",
    "joy": "happy",
    "mushaira_stage": "narration",
    "dramatic": "narration",
    "dastangoi": "narration",
    "fear": "fearful",
    "khauf": "fearful",
    "natural": "neutral",
    "samanya": "neutral",
}

# Emotion-Specific FFmpeg Mastering Chains (Layer 3)
EMOTION_EQ_FILTERS: Dict[str, str] = {
    "neutral": "",
    "none": "",
    "dard": "equalizer=f=180:t=q:w=1.2:g=2.5,highshelf=f=5500:g=-3,aecho=0.8:0.88:45:0.18",
    "dard_reverb": "equalizer=f=180:t=q:w=1.2:g=2.5,highshelf=f=5500:g=-3,aecho=0.8:0.88:45:0.18",
    "ishq": "equalizer=f=220:t=q:w=1.2:g=2,highshelf=f=7000:g=1.5,acompressor=threshold=-20dB:ratio=2.2",
    "ishq_velvet": "equalizer=f=220:t=q:w=1.2:g=2,highshelf=f=7000:g=1.5,acompressor=threshold=-20dB:ratio=2.2",
    "junoon": "equalizer=f=2600:t=q:w=1.4:g=3.5,equalizer=f=140:t=q:w=1.2:g=2,acompressor=threshold=-16dB:ratio=3.5:attack=5:release=60",
    "junoon_stage": "equalizer=f=2600:t=q:w=1.4:g=3.5,equalizer=f=140:t=q:w=1.2:g=2,acompressor=threshold=-16dB:ratio=3.5:attack=5:release=60",
    "tanhai": "equalizer=f=150:t=q:w=1.0:g=3.5,highshelf=f=4500:g=-2.5,acompressor=threshold=-22dB:ratio=2.5",
    "tanhai_midnight": "equalizer=f=150:t=q:w=1.0:g=3.5,highshelf=f=4500:g=-2.5,acompressor=threshold=-22dB:ratio=2.5",
    "ruhani": "equalizer=f=200:t=q:w=1.2:g=2.5,aecho=0.8:0.85:70|110:0.22|0.14",
    "ruhani_sufi": "equalizer=f=200:t=q:w=1.2:g=2.5,aecho=0.8:0.85:70|110:0.22|0.14",
    "bright_lift": "equalizer=f=1800:t=q:w=1.0:g=2.2,highshelf=f=3600:g=2.5",
    "deep_chest": "equalizer=f=145:t=q:w=1.1:g=2.5,highshelf=f=5000:g=-1.5",
    "narration_stage": "equalizer=f=160:t=q:w=1.1:g=2.0,equalizer=f=2400:t=q:w=1.3:g=2.0,acompressor=threshold=-18dB:ratio=2.4",
    "tense_thin": "highpass=f=160,equalizer=f=3000:t=q:w=1.2:g=2.5,acompressor=threshold=-20dB:ratio=2.6",
    # Compatibility keys
    "warm_dark": "equalizer=f=180:t=q:w=1.2:g=2.5,highshelf=f=5500:g=-3,aecho=0.8:0.88:45:0.18",
    "velvet_warm": "equalizer=f=220:t=q:w=1.2:g=2,highshelf=f=7000:g=1.5,acompressor=threshold=-20dB:ratio=2.2",
    "assertive_bite": "equalizer=f=2600:t=q:w=1.4:g=3.5,equalizer=f=140:t=q:w=1.2:g=2,acompressor=threshold=-16dB:ratio=3.5:attack=5:release=60",
    "close_whisper": "equalizer=f=150:t=q:w=1.0:g=3.5,highshelf=f=4500:g=-2.5,acompressor=threshold=-22dB:ratio=2.5",
    "open_clear": "equalizer=f=200:t=q:w=1.2:g=2.5,aecho=0.8:0.85:70|110:0.22|0.14",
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


def get_emotion_profile(emotion: Optional[str]) -> Dict[str, Any]:
    """Retrieves full profile dictionary for the resolved emotion."""
    key = resolve_emotion_key(emotion)
    return EMOTION_PROFILES.get(key, EMOTION_PROFILES["neutral"]).copy()


def get_emotion_ffmpeg_profile(emotion_key: Optional[str]) -> str:
    """Returns exact FFmpeg filter chain string for the emotion (empty string on neutral)."""
    key = resolve_emotion_key(emotion_key)
    if key == "neutral":
        return ""
    prof = get_emotion_profile(key)
    return str(prof.get("ffmpeg_filter") or EMOTION_EQ_FILTERS.get(key) or "").strip()


def get_emotion_pause_timings(
    emotion_key: Optional[str],
    intensity_key: str = "balanced",
) -> Tuple[int, int, int]:
    """
    Returns calibrated `(caesura_ms, misra_ms, sher_ms)` dynamic pause durations (Layer 2).
    At `balanced` (1.0), exact emotion preset timings apply directly; at `subtle`/`expressive`,
    interpolates smoothly relative to `neutral` baseline `(300, 750, 1400)`.
    """
    key = resolve_emotion_key(emotion_key)
    prof = get_emotion_profile(key)
    base_c, base_m, base_s = 300, 750, 1400
    if key == "neutral":
        return base_c, base_m, base_s

    scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").strip().lower(), 1.0)
    tgt_c = int(prof.get("caesura_pause_ms", base_c))
    tgt_m = int(prof.get("misra_pause_ms", base_m))
    tgt_s = int(prof.get("sher_pause_ms", base_s))

    caesura = max(140, min(650, int(round(base_c + (tgt_c - base_c) * scale))))
    misra = max(320, min(1600, int(round(base_m + (tgt_m - base_m) * scale))))
    sher = max(700, min(2600, int(round(base_s + (tgt_s - base_s) * scale))))
    return caesura, misra, sher


def get_emotion_sample_line(emotion: Optional[str]) -> str:
    """Returns an evocative Hindi poetry line tailored for live auditioning of that emotion."""
    prof = get_emotion_profile(emotion)
    return prof.get("sample_line", "मेरी मुस्कान के पीछे भी, एक राज़ है...")


class EmotionProsodyResult(tuple):
    """
    Tuple subclass returning `(final_rate, final_pitch, rate_str, pitch_str, pause_mult, gain_db)`
    for backward compatibility, plus Layer 1/2/3 properties (`vol_str`, `ffmpeg_profile`, etc.).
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
        xtts_temp: float = 0.65,
        ffmpeg_profile: str = "",
        caesura_pause_ms: int = 300,
        misra_pause_ms: int = 750,
        sher_pause_ms: int = 1400,
    ):
        instance = super().__new__(
            cls,
            (final_rate, final_pitch, rate_str, pitch_str, pause_mult, gain_db),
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
        instance.ffmpeg_profile = ffmpeg_profile
        instance.caesura_pause_ms = caesura_pause_ms
        instance.misra_pause_ms = misra_pause_ms
        instance.sher_pause_ms = sher_pause_ms
        return instance


def get_emotion_acoustic_profile(emotion_key: Optional[str]) -> str:
    """Returns the room acoustic staging profile bound to this reciting emotion."""
    prof = get_emotion_profile(emotion_key)
    return str(prof.get("acoustic", "close_mic_intimate"))


def shape_line_for_recitation_method(
    text: str,
    emotion_key: Optional[str],
    is_misra_e_sani: bool = False,
    intensity_key: str = "balanced",
) -> str:
    """
    Shapes trailing and breath punctuation ONLY (leaving words untouched) so neural
    voices adapt phrasing and contour cleanly to the chosen reciting emotion.
    """
    s = (text or "").strip()
    if not s:
        return s

    emo = resolve_emotion_key(emotion_key)
    if emo == "neutral":
        return s

    is_urdu_script = bool(re.search(r"[\u0600-\u06FF]", s))
    has_question = ("?" in s or "؟" in s)
    intensity_low = (intensity_key or "balanced").strip().lower()

    if emo in ("dard", "tanhai", "ishq", "ruhani", "fearful") and intensity_low in ("balanced", "expressive"):
        is_latin_only_line = bool(re.search(r"[a-zA-Z]", s)) and not bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", s))
        pause_sep = "... " if is_latin_only_line else "… "
        s = re.sub(
            r"(?:,|،)\s+(?=(?:मगर|लेकिन|पर|वरना|शायद|काश|फिर\s+भी|مگر|لیکن|پر|ورنہ|شاید|کاش|پھر\s+بھی|magar|maggarr|lekin|par|purr|kaash|kash)\b)",
            pause_sep,
            s,
            flags=re.IGNORECASE,
        )
        s = re.sub(
            r"^(आह|हाय|उफ़|काश|मगर|लेकिन|آہ|ہائے|اف|کاش|مگر|لیکن|magar|maggarr|lekin|kaash|aah)(?:,|،)\s+",
            rf"\1{pause_sep}",
            s,
            flags=re.IGNORECASE,
        )

    if emo in ("dard", "tanhai", "ishq", "ruhani"):
        if not is_misra_e_sani and not has_question:
            core = re.sub(r"[.,،\u0964\u06D4!…]+$", "", s).strip()
            return f"{core}..." if core else s
        if emo in ("dard", "tanhai") and not has_question and is_misra_e_sani:
            core = re.sub(r"[.,،\u0964\u06D4!…]+$", "", s).strip()
            return f"{core}..." if core else s
        return s

    if emo in ("junoon", "happy"):
        core = re.sub(r"(?:\.{2,}|…+)$", "", s).strip()
        if emo == "junoon" and not has_question and (intensity_low in ("balanced", "expressive")) and is_misra_e_sani and not core.endswith(("!", "।", "۔")):
            return f"{core}!"
        if not has_question and not core.endswith(("!", "।", "۔", ".")):
            return f"{core}{'۔' if is_urdu_script else '।'}"
        return core or s

    if emo == "fearful":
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
    base_vol: int = 0,
) -> EmotionProsodyResult:
    """
    Layer 1 Relative Prosody Composition:
    Combines `persona.base_prosody + manual_slider_offset + emotion.delta`
    and clamps strictly within Edge-TTS safe neural bounds:
      - `final_rate`:   [-35%, +20%]
      - `final_pitch`:  [-14Hz, +10Hz]
      - `final_volume`: [-15%, +15%]
    """
    emo = resolve_emotion_key(emotion_key)
    prof = get_emotion_profile(emo)
    intensity_scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").strip().lower(), 1.0)

    # Layer 1 + Layer 2 couplet line contour (e.g. -4% deceleration on dard/tanhai ending, +4% volume on junoon landing)
    line_rate_delta = prof.get("l2_rate", 0) if is_misra_e_sani else prof.get("l1_rate", 0)
    line_pitch_delta = prof.get("l2_pitch", 0) if is_misra_e_sani else prof.get("l1_pitch", 0)
    line_vol_delta = prof.get("l2_vol", 0) if is_misra_e_sani else prof.get("l1_vol", 0)

    if emo == "neutral":
        e_rate, e_pitch, e_vol = 0, 0, 0
    else:
        e_rate = int(round((prof.get("rate", 0) + line_rate_delta) * intensity_scale))
        e_pitch = int(round((prof.get("pitch", 0) + line_pitch_delta) * intensity_scale))
        e_vol = int(round((prof.get("vol", 0) + line_vol_delta) * intensity_scale))

    # User slider offset relative to 1.00x / 0Hz
    req_speed = float(manual_speed) if manual_speed is not None else 1.00
    slider_rate_pct = int(round((req_speed - 1.00) * 100))
    slider_pitch_hz = int(manual_pitch) if manual_pitch is not None else 0

    # Persona base register offsets (e.g., Salman -14/-4, Asad -18/-7, Madhur -10/-1, Kavya 0/0)
    v_rate = int(round(base_rate))
    v_pitch = int(round(base_pitch))
    v_vol = int(round(base_vol))

    combined_rate = v_rate + slider_rate_pct + e_rate
    combined_pitch = v_pitch + slider_pitch_hz + e_pitch
    combined_vol = v_vol + e_vol

    # Strict Safe Clamping Bounds per Layer 1 specification
    final_rate = max(-35, min(20, combined_rate))
    final_pitch = max(-14, min(10, combined_pitch))
    final_vol = max(-15, min(15, combined_vol))

    rate_str = f"{final_rate:+d}%"
    pitch_str = f"{final_pitch:+d}Hz"
    vol_str = f"{final_vol:+d}%"

    caesura_ms, misra_ms, sher_ms = get_emotion_pause_timings(emo, intensity_key)
    pause_mult = round(misra_ms / 750.0, 2) if emo != "neutral" else 1.00
    post_gain = 0.0 if emo == "neutral" else round(float(prof.get("post_gain", 0.0)) * intensity_scale, 2)

    emo_xtts_speed = float(prof.get("xtts_speed", 1.00))
    voice_speed_factor = 1.0 + (v_rate * 0.002)
    xtts_speed = round(max(0.84, min(1.16, emo_xtts_speed * req_speed * voice_speed_factor)), 2)
    xtts_temp = round(max(0.46, min(0.72, float(prof.get("xtts_temp", 0.54)))), 2)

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
        eq_profile=str(prof.get("eq", "none")),
        acoustic_profile=str(prof.get("acoustic", "close_mic_intimate")),
        xtts_speed=xtts_speed,
        xtts_temp=xtts_temp,
        ffmpeg_profile=get_emotion_ffmpeg_profile(emo),
        caesura_pause_ms=caesura_ms,
        misra_pause_ms=misra_ms,
        sher_pause_ms=sher_ms,
    )


def find_emotion_clone_clip(slug: str, emotion: str) -> Optional[Path]:
    """Locates an emotion-specific reference audio clip in backend/voices/."""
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

    for ext in AUDIO_EXTS:
        main_clip = VOICES_DIR / f"{safe_slug}{ext}"
        if main_clip.exists() and main_clip.stat().st_size > 1000:
            return main_clip

    return None


def apply_emotion_dsp(
    segment: AudioSegment,
    emotion_key: str,
    intensity_key: str = "balanced",
    is_cloned: bool = False,
    pitch_delta_hz: int = 0,
    apply_loudnorm: bool = True,
) -> AudioSegment:
    """
    Layer 3 Emotion-Specific FFmpeg Acoustic Mastering Chain:
    - `neutral`: Bypasses the emotion filter chain completely (preserves Kavya & persona default sound 100%).
    - Non-neutral emotions: Runs the emotion's dedicated FFmpeg equalizer / highshelf / compressor / aecho chain
      followed by EBU R128 loudness normalization (`loudnorm=I=-16:TP=-1.5:LRA=11`) and peak limiting.
    """
    resolved = resolve_emotion_key(emotion_key)
    if resolved == "neutral":
        # Strictly bypass emotion DSP for neutral (keeps Kavya & all persona defaults untouched)
        return segment

    prof = get_emotion_profile(resolved)
    eq_filter = get_emotion_ffmpeg_profile(resolved)
    intensity_scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").strip().lower(), 1.0)
    post_gain = round(float(prof.get("post_gain", 0.0)) * intensity_scale, 2)

    filters: List[str] = []
    if eq_filter:
        filters.append(eq_filter)

    if apply_loudnorm and len(segment) >= 150:
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")

    if abs(post_gain) > 0.05:
        filters.append(f"volume={post_gain:+.2f}dB")

    filters.append("alimiter=limit=0.92:attack=5:release=50:asc=1")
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
            "-ac", "1",
            "-c:a", "pcm_s16le",
            "-f", "wav",
            "pipe:1",
        ]

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out_bytes, err = proc.communicate(input=in_bytes)

        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[TTS-ERROR] Emotion DSP FFmpeg failed (rc={proc.returncode}): {err.decode('utf-8', errors='ignore')[:200]}")
        if abs(post_gain) > 0.05:
            return segment + post_gain
        return segment
    except Exception as e:
        print(f"[TTS-ERROR] Emotion DSP pipeline error: {e}")
        if abs(post_gain) > 0.05:
            return segment + post_gain
        return segment
