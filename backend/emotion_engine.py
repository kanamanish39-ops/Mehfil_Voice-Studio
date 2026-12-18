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
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
from pydub import AudioSegment
try:
    from scipy import signal as _scipy_signal
except Exception:  # pragma: no cover - safe fallback if scipy unavailable
    _scipy_signal = None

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
        "method_hint": "दर्द • Slow Cadence (-14% / -5Hz) • Human Sighs • Tail Fade & Intimate Reverb",
        "readout_badge": "दर्द • Slow Cadence • Human Sighs • Soft Tail Fade & Reverb",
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
        "method_hint": "इश्क़ • Velvet Flow (-10% / -2Hz) • Soft Breaths • Mid Bloom & Warm Sheen",
        "readout_badge": "इश्क़ • Velvet Flow • Soft Breaths • Tender Bloom & Warmth",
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
        "method_hint": "जुनून • Urgent Cadence (+8% / +4Hz) • Catch-Breaths • Punchy Chest Drive",
        "readout_badge": "जुनून • Urgent Cadence • Catch-Breaths • Punchy Chest Drive",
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
        "method_hint": "तन्हाई • Midnight Slow (-16% / -3Hz) • Breathy Whisper & Sighs • Close-Mic Warmth",
        "readout_badge": "तन्हाई • Midnight Whisper • Breathy Sighs & Trailing Decay",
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
        "method_hint": "रूहानी • Sufi Meditative (-12% / -4Hz) • Deep Breaths • Resonant Hall Echo",
        "readout_badge": "रूहानी • Meditative Cadence • Deep Breaths • Resonant Hall Echo",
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
        "acoustic": "mushaira_resonant",
        "sample_line": "दास्तान-ए-इश्क़ की शुरुआत कुछ इस तरह हुई थी...",
    },
    "fearful": {
        "id": "fearful",
        "name": "Fearful (ख़ौफ़)",
        "hindi_name": "ख़ौफ़",
        "display_name": "😨 ख़ौफ़ • Apprehensive",
        "emoji": "😨",
        "method_hint": "ख़ौफ़ • Hushed Tension (+3% / +2Hz) • Caught Breaths • Organic Vocal Quaver",
        "readout_badge": "ख़ौफ़ • Hushed Tension • Caught Breaths • Vocal Quaver",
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

# Restored Signature Studio phase-linear EQ & sibilant de-essing chains for Kavya:
# +2 dB warm low-mid around 220 Hz + smooth high-shelf/de-esser above 7.5 kHz softening स/श/ज़ sibilants,
# zero harsh dynamic compression, paired with intimate studio room reverb (studio_kavya).
# Lyric Soprano EQ chains for Kavya (Signature Studio):
#   - High-pass below 100 Hz (air & mud removal)
#   - Presence/clarity bell (+1.5 to +2.0 dB around 3.2-4.0 kHz)
#   - Sibilance control (de-esser + -2.8 to -3.2 dB attenuation around 6.8-7.2 kHz)
#   - Airy Soprano sheen (+0.8 to +1.2 dB high-shelf around 10 kHz)
KAVYA_SIGNATURE_EQ_FILTERS: Dict[str, str] = {
    "studio_warm": "highpass=f=100,equalizer=f=3600:t=q:w=1.2:g=1.8,deesser=i=0.22:m=0.45:f=0.58,equalizer=f=7000:t=q:w=1.6:g=-3.0,highshelf=f=10000:g=1.0",
    "close_whisper": "highpass=f=100,equalizer=f=3400:t=q:w=1.3:g=1.5,deesser=i=0.20:m=0.42:f=0.58,equalizer=f=6800:t=q:w=1.5:g=-3.2,highshelf=f=10000:g=0.9",
    "warm_dark": "highpass=f=100,equalizer=f=3300:t=q:w=1.3:g=1.5,deesser=i=0.22:m=0.45:f=0.58,equalizer=f=6900:t=q:w=1.5:g=-3.2,highshelf=f=10000:g=0.8",
    "velvet_warm": "highpass=f=100,equalizer=f=3500:t=q:w=1.2:g=1.7,deesser=i=0.22:m=0.45:f=0.58,equalizer=f=7000:t=q:w=1.6:g=-3.0,highshelf=f=10000:g=1.0",
    "assertive_bite": "highpass=f=100,equalizer=f=3800:t=q:w=1.2:g=2.0,deesser=i=0.24:m=0.45:f=0.60,equalizer=f=7200:t=q:w=1.6:g=-2.8,highshelf=f=10000:g=1.0",
    "bright_lift": "highpass=f=100,equalizer=f=3700:t=q:w=1.2:g=1.9,deesser=i=0.22:m=0.44:f=0.58,equalizer=f=7100:t=q:w=1.6:g=-2.9,highshelf=f=10000:g=1.2",
    "deep_chest": "highpass=f=100,equalizer=f=3300:t=q:w=1.2:g=1.6,deesser=i=0.22:m=0.45:f=0.58,equalizer=f=6800:t=q:w=1.6:g=-3.1,highshelf=f=10000:g=0.8",
    "tense_thin": "highpass=f=100,equalizer=f=3600:t=q:w=1.2:g=1.7,deesser=i=0.23:m=0.44:f=0.58,equalizer=f=7000:t=q:w=1.6:g=-3.0,highshelf=f=10000:g=1.0",
    "open_clear": "highpass=f=100,equalizer=f=3600:t=q:w=1.2:g=1.8,deesser=i=0.22:m=0.45:f=0.58,equalizer=f=7000:t=q:w=1.6:g=-3.0,highshelf=f=10000:g=1.1",
    "none": "",
}

# Transparent micro-matched & de-nasalized EQ for Local Veena (`veena-kavya`) over her 2-line dry-vocal Golden Anchor:
# Removes Veena's +3.9 dB 900-1300Hz & +3.2 dB 1300-1800Hz nasal honk without muffling open-throat presence.
KAVYA_VEENA_DRY_VOCAL_EQ_FILTERS: Dict[str, str] = {
    "studio_warm": "highpass=f=110,equalizer=f=220:t=q:w=1.2:g=1.5,equalizer=f=1120:t=q:w=1.4:g=-3.8,equalizer=f=1600:t=q:w=1.4:g=-2.6,equalizer=f=5600:t=q:w=1.2:g=-2.5,highshelf=f=9500:g=0.8",
    "close_whisper": "highpass=f=105,equalizer=f=215:t=q:w=1.2:g=2.0,equalizer=f=1120:t=q:w=1.4:g=-4.0,equalizer=f=1600:t=q:w=1.4:g=-2.8,equalizer=f=5600:t=q:w=1.2:g=-2.8,highshelf=f=9500:g=0.5",
    "warm_dark": "highpass=f=105,equalizer=f=210:t=q:w=1.2:g=2.2,equalizer=f=1120:t=q:w=1.4:g=-4.0,equalizer=f=1600:t=q:w=1.4:g=-2.8,equalizer=f=5600:t=q:w=1.2:g=-3.0,highshelf=f=9000:g=0.2",
    "velvet_warm": "highpass=f=110,equalizer=f=220:t=q:w=1.2:g=1.8,equalizer=f=1120:t=q:w=1.4:g=-3.8,equalizer=f=1600:t=q:w=1.4:g=-2.6,equalizer=f=5600:t=q:w=1.2:g=-2.6,highshelf=f=9500:g=0.6",
    "assertive_bite": "highpass=f=110,equalizer=f=220:t=q:w=1.2:g=1.2,equalizer=f=1120:t=q:w=1.4:g=-3.5,equalizer=f=1600:t=q:w=1.4:g=-2.2,equalizer=f=3400:t=q:w=1.3:g=0.8,equalizer=f=5600:t=q:w=1.2:g=-2.0,highshelf=f=9500:g=1.0",
    "bright_lift": "highpass=f=110,equalizer=f=220:t=q:w=1.2:g=1.3,equalizer=f=1120:t=q:w=1.4:g=-3.6,equalizer=f=1600:t=q:w=1.4:g=-2.4,equalizer=f=5600:t=q:w=1.2:g=-2.2,highshelf=f=9500:g=1.2",
    "deep_chest": "highpass=f=100,equalizer=f=205:t=q:w=1.2:g=2.2,equalizer=f=1120:t=q:w=1.4:g=-4.0,equalizer=f=1600:t=q:w=1.4:g=-2.7,equalizer=f=5600:t=q:w=1.2:g=-2.8,highshelf=f=9000:g=0.3",
    "tense_thin": "highpass=f=115,equalizer=f=220:t=q:w=1.2:g=1.2,equalizer=f=1120:t=q:w=1.4:g=-3.5,equalizer=f=1600:t=q:w=1.4:g=-2.3,equalizer=f=5600:t=q:w=1.2:g=-2.2,highshelf=f=9500:g=0.8",
    "open_clear": "highpass=f=110,equalizer=f=220:t=q:w=1.2:g=1.5,equalizer=f=1120:t=q:w=1.4:g=-3.8,equalizer=f=1600:t=q:w=1.4:g=-2.5,equalizer=f=5600:t=q:w=1.2:g=-2.4,highshelf=f=9500:g=1.0",
    "none": "",
}

# Measured Dry-Vocal & De-Nasalized EQ for Vercel Cloud Edge-TTS (`hi-IN-SwaraNeural`):
# Raw Swara carries a +11.4 dB nasal honk at 900-1300 Hz and +7.7 dB pinched formant at 1800-2600 Hz.
# Measured vocal-tract formant + pitch lock + 14-band zero-phase FIR spectral match for Vercel Edge-TTS
# (`hi-IN-SwaraNeural` at -10Hz -> ~218.7Hz median F0, ~1390Hz centroid, ~1.06-1.36 dB LTAS MAE vs original Kavya .wav/.mp3).
_KAVYA_EDGE_FORMANT_SHIFT = "asetrate=44100*0.8600,aresample=44100,atempo=1.1628"
_KAVYA_EDGE_FIR_BASE = (
    f"{_KAVYA_EDGE_FORMANT_SHIFT},highpass=f=90,"
    "firequalizer=gain_entry='entry(80,-1.0)+entry(134,0.8)+entry(216,2.6)+entry(314,1.2)+entry(457,3.8)+entry(654,2.8)+entry(904,-0.5)+entry(1212,-1.8)+entry(1630,1.4)+entry(2179,0.8)+entry(2872,0.4)+entry(3810,-0.4)+entry(5051,-2.2)+entry(6639,-3.8)+entry(8717,-2.6)+entry(12000,-2.8)':fixed=on:zero_phase=on,"
    "deesser=i=0.18:m=0.42:f=0.58"
)
# Parametric fallback if any exotic FFmpeg binary lacks firequalizer
KAVYA_EDGE_DRY_VOCAL_FALLBACK_EQ = (
    f"{_KAVYA_EDGE_FORMANT_SHIFT},highpass=f=95,"
    "equalizer=f=205:t=q:w=1.1:g=+2.2,equalizer=f=520:t=q:w=1.0:g=+3.2,"
    "equalizer=f=1150:t=q:w=1.2:g=-1.6,equalizer=f=2000:t=q:w=1.1:g=+0.9,"
    "equalizer=f=4300:t=q:w=1.0:g=-1.2,highshelf=f=5600:g=-3.4,deesser=i=0.18:m=0.42:f=0.58"
)
KAVYA_EDGE_DRY_VOCAL_EQ_FILTERS: Dict[str, str] = {
    "studio_warm": _KAVYA_EDGE_FIR_BASE,
    "close_whisper": f"{_KAVYA_EDGE_FIR_BASE},equalizer=f=215:t=q:w=1.2:g=0.9,highshelf=f=5400:g=-0.8",
    "warm_dark": f"{_KAVYA_EDGE_FIR_BASE},equalizer=f=210:t=q:w=1.2:g=1.2,highshelf=f=5200:g=-1.2",
    "velvet_warm": f"{_KAVYA_EDGE_FIR_BASE},equalizer=f=220:t=q:w=1.2:g=0.6",
    "assertive_bite": f"{_KAVYA_EDGE_FIR_BASE},equalizer=f=3200:t=q:w=1.3:g=1.0",
    "bright_lift": f"{_KAVYA_EDGE_FIR_BASE},equalizer=f=3400:t=q:w=1.3:g=0.8,highshelf=f=6800:g=0.8",
    "deep_chest": f"{_KAVYA_EDGE_FIR_BASE},equalizer=f=205:t=q:w=1.2:g=1.3,highshelf=f=5200:g=-0.9",
    "tense_thin": f"{_KAVYA_EDGE_FIR_BASE},equalizer=f=3100:t=q:w=1.3:g=0.5",
    "open_clear": f"{_KAVYA_EDGE_FIR_BASE},equalizer=f=3300:t=q:w=1.3:g=0.6",
    "none": "",
}

# Edge-TTS Swara -> Dry Vocal calibration offsets (applied only on Edge-TTS cloud fallback):
# -14Hz keeps Swara around ~218Hz without triggering Edge-TTS's -16Hz nasal PSOLA formant pinch.
KAVYA_EDGE_DRY_VOCAL_RATE_OFFSET = 12
KAVYA_EDGE_DRY_VOCAL_PITCH_OFFSET = -14


def calibrate_kavya_edge_tts_prosody(rate_str: str, pitch_str: str) -> Tuple[str, str]:
    """
    Translates Kavya's nominal Taht-ul-Lafz prosody (`-9%`, `+4Hz`) to `hi-IN-SwaraNeural`'s
    measured dry-vocal calibration point (`+0%`, `-16Hz`) while preserving all relative emotion,
    Ula/Sani landing deceleration, and user slider adjustments cleanly with zero extra latency.
    """
    r_m = re.search(r"([+-]?\d+)", str(rate_str or "0"))
    p_m = re.search(r"([+-]?\d+(?:\.\d+)?)", str(pitch_str or "0"))
    r_val = int(r_m.group(1)) if r_m else 0
    p_val = int(round(float(p_m.group(1)))) if p_m else 0
    cal_rate = max(-30, min(18, r_val + KAVYA_EDGE_DRY_VOCAL_RATE_OFFSET))
    cal_pitch = max(-22, min(6, p_val + KAVYA_EDGE_DRY_VOCAL_PITCH_OFFSET))
    return f"{cal_rate:+d}%", f"{cal_pitch:+d}Hz"

KAVYA_SIGNATURE_EMOTION_PROFILES: Dict[str, Dict[str, Any]] = {
    "neutral": {
        "rate": 0, "l1_rate": 0, "l2_rate": 0,
        "pitch": 0, "l1_pitch": 0, "l2_pitch": 0,
        "vol": 0, "l1_vol": 0, "l2_vol": 0,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": 0.0, "eq": "studio_warm", "acoustic": "studio_kavya",
    },
    "dard": {
        "rate": -4, "l1_rate": 0, "l2_rate": -2,
        "pitch": -1, "l1_pitch": 0, "l2_pitch": -1,
        "vol": -6, "l1_vol": 0, "l2_vol": -2,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": -1.0, "eq": "warm_dark", "acoustic": "studio_kavya_melancholy",
    },
    "ishq": {
        "rate": -2, "l1_rate": 0, "l2_rate": -2,
        "pitch": 0, "l1_pitch": 1, "l2_pitch": 0,
        "vol": -4, "l1_vol": 0, "l2_vol": -2,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": -0.6, "eq": "velvet_warm", "acoustic": "studio_kavya",
    },
    "junoon": {
        "rate": 0, "l1_rate": 0, "l2_rate": -1,
        "pitch": 1, "l1_pitch": 1, "l2_pitch": 0,
        "vol": 8, "l1_vol": 0, "l2_vol": 2,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": 1.0, "eq": "assertive_bite", "acoustic": "studio_kavya",
    },
    "tanhai": {
        "rate": -3, "l1_rate": 0, "l2_rate": -2,
        "pitch": -1, "l1_pitch": 0, "l2_pitch": -1,
        "vol": -10, "l1_vol": 0, "l2_vol": -2,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": -2.4, "eq": "close_whisper", "acoustic": "studio_kavya_intimate",
    },
    "ruhani": {
        "rate": -2, "l1_rate": 0, "l2_rate": -2,
        "pitch": 0, "l1_pitch": 1, "l2_pitch": -1,
        "vol": -4, "l1_vol": 0, "l2_vol": 0,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": -0.5, "eq": "open_clear", "acoustic": "studio_kavya",
    },
    "happy": {
        "rate": 2, "l1_rate": 0, "l2_rate": -1,
        "pitch": 1, "l1_pitch": 1, "l2_pitch": 0,
        "vol": 4, "l1_vol": 0, "l2_vol": 0,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": 0.5, "eq": "bright_lift", "acoustic": "studio_kavya",
    },
    "narration": {
        "rate": 1, "l1_rate": 0, "l2_rate": -1,
        "pitch": 0, "l1_pitch": 0, "l2_pitch": -1,
        "vol": 3, "l1_vol": 0, "l2_vol": 0,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": 0.4, "eq": "velvet_warm", "acoustic": "studio_kavya",
    },
    "serious": {
        "rate": -2, "l1_rate": 0, "l2_rate": -1,
        "pitch": -1, "l1_pitch": 0, "l2_pitch": -1,
        "vol": 0, "l1_vol": 0, "l2_vol": 0,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": 0.0, "eq": "deep_chest", "acoustic": "studio_kavya",
    },
    "fearful": {
        "rate": 0, "l1_rate": 0, "l2_rate": -1,
        "pitch": 1, "l1_pitch": 1, "l2_pitch": 0,
        "vol": -4, "l1_vol": 0, "l2_vol": 0,
        "caesura_pause_ms": 350, "misra_pause_ms": 600, "sher_pause_ms": 2400,
        "pause_mult": 1.00, "post_gain": -0.6, "eq": "tense_thin", "acoustic": "studio_kavya_melancholy",
    },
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
    *,
    stanza_progress: Optional[float] = None,
    affect: Optional[Dict[str, Any]] = None,
) -> Tuple[int, int, int]:
    """
    Returns calibrated `(caesura_ms, misra_ms, sher_ms)` dynamic pause durations (Layer 2).
    At `balanced` (1.0), exact emotion preset timings apply directly; at `subtle`/`expressive`,
    interpolates smoothly relative to `neutral` baseline `(300, 750, 1400)`.
    Optional human `stanza_progress` / `affect` gently elongates sorrowful contemplation or tightens
    fiery momentum across a multi-couplet poem while keeping exact defaults untouched when omitted.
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

    if stanza_progress is not None or affect:
        prog = max(0.0, min(1.0, float(stanza_progress or 0.0)))
        aff = affect or {}
        pause_bias = float(aff.get("pause_scale", 1.0) or 1.0)
        if key in ("dard", "tanhai", "ruhani"):
            pause_bias *= 1.0 + (0.10 * prog * scale)
        elif key == "junoon":
            pause_bias *= 1.0 - (0.08 * prog * scale)
        caesura = max(140, min(700, int(round(caesura * pause_bias))))
        misra = max(320, min(1800, int(round(misra * pause_bias))))
        sher = max(700, min(2900, int(round(sher * pause_bias))))

    return caesura, misra, sher


# Semantic poetic affect cues (Devanagari, Urdu Nastaliq & Hinglish) for human phrase contour
_PAIN_CUES_RE = re.compile(
    r"(?<![\w\u0900-\u097F\u0600-\u06FF])(?:"
    r"दर्द|ज़ख़्म|जख्म|आँसू|आंसू|अश्क़|ग़म|गम|तड़प|टूटा|टूटे|टूटी|रोता|रोते|रोती|रोना|बिछड़|महरूम|बेबस|फ़रियाद|फरियाद|आह|हाय|उफ़|क़हर|"
    r"درد|زخم|آنسو|اشک|غم|تڑپ|ٹوٹا|ٹوٹے|روتا|روتے|بچھڑ|محروم|بے بس|فریاد|آہ|ہائے|اف"
    r")(?![\w\u0900-\u097F\u0600-\u06FF])",
    re.IGNORECASE,
)
_TENDERNESS_CUES_RE = re.compile(
    r"(?<![\w\u0900-\u097F\u0600-\u06FF])(?:"
    r"दिल|जान|रूह|इश्क़|इश्क|मोहब्बत|ख़्वाब|ख्वाब|साँस|सांस|धड़कन|पलक|होंठ|आँखें|आंखें|आँखों|आंखों|तेरी|तेरा|तेरे|याद|क़रीब|करीब|वफ़ा|"
    r"دل|جان|روح|عشق|محبت|خواب|سانس|دھڑکن|پلک|ہونٹ|آنکھیں|آنکھوں|تیری|تیرا|تیرے|یاد|قریب|وفا"
    r")(?![\w\u0900-\u097F\u0600-\u06FF])",
    re.IGNORECASE,
)
_SOLITUDE_CUES_RE = re.compile(
    r"(?<![\w\u0900-\u097F\u0600-\u06FF])(?:"
    r"तन्हाई|तन्हा|ख़ामोशी|खामोशी|ख़ामोश|खामोश|सन्नाटा|सन्नाटे|रात|अँधेरा|अंधेरा|साया|सूना|अकेले|अकेला|वीरान|"
    r"تنہائی|تنہا|خاموشی|خاموش|سناٹا|سناٹے|رات|اندھیرا|سایا|اکیلے|اکیلا|ویران"
    r")(?![\w\u0900-\u097F\u0600-\u06FF])",
    re.IGNORECASE,
)
_FIRE_CUES_RE = re.compile(
    r"(?<![\w\u0900-\u097F\u0600-\u06FF])(?:"
    r"जुनून|आग|तूफ़ान|तूफान|बग़ावत|इंक़लाब|ललकार|जंजीर|ज़ंजीर|क़यामत|कयामत|सरफ़रोशी|सहरा|उठो|लड़ो|आज़ाद|सहेंगे|जल|"
    r"جنون|آگ|طوفان|بغاوت|انقلاب|لولکار|زنجیر|قیامت|سرفروشی|اٹھو|آزاد|سہیں"
    r")(?![\w\u0900-\u097F\u0600-\u06FF])",
    re.IGNORECASE,
)
_SUFI_CUES_RE = re.compile(
    r"(?<![\w\u0900-\u097F\u0600-\u06FF])(?:"
    r"ख़ुदा|खुदा|मौला|रब|रूहानी|दुआ|सजदा|सफ़र|सफर|फ़लक|फलक|क़ायनात|सुकून|इबादत|"
    r"خدا|مولا|رب|روحانی|دعا|سجدہ|سفر|فلک|کائنات|سکون|عبادت"
    r")(?![\w\u0900-\u097F\u0600-\u06FF])",
    re.IGNORECASE,
)
_PIVOT_CUES_RE = re.compile(
    r"(?<![\w\u0900-\u097F\u0600-\u06FF])(?:"
    r"मगर|लेकिन|पर|वरना|शायद|काश|फिर\s+भी|अफ़सोस|अफसोस|बावजूद|हालांकि|हालाँकि|"
    r"مگر|لیکن|پر|ورنہ|شاید|کاش|پھر\s+بھی|افسوس|باوجود|"
    r"magar|lekin|varana|warna|shaayad|shayad|kaash|kash|afsos"
    r")(?![\w\u0900-\u097F\u0600-\u06FF])",
    re.IGNORECASE,
)
_QUESTION_CUE_RE = re.compile(
    r"(?:\?|؟|(?<![\w\u0900-\u097F\u0600-\u06FF])(?:क्यों|क्यूँ|कहाँ|कहां|कैसे|कब|किधर|किसका|किसकी|किसके|किसने|क्या|कौन|کیوں|کہاں|کیسے|کب|کدھر|کس|کیا|کون)(?![\w\u0900-\u097F\u0600-\u06FF]))",
    re.IGNORECASE,
)


def analyze_phrase_human_affect(
    text: str,
    emotion_key: Optional[str],
    *,
    is_misra_e_sani: bool = False,
    clause_index: int = 0,
    clause_count: int = 1,
    stanza_index: int = 0,
    total_stanzas: int = 1,
    intensity_key: str = "balanced",
) -> Dict[str, Any]:
    """
    Analyzes poetic semantics, rhetorical questions, contrast pivots, and couplet/stanza position
    so non-neutral voices shape intra-couplet human intention instead of reciting flatly.
    """
    emo = resolve_emotion_key(emotion_key)
    if emo == "neutral" or not (text or "").strip():
        return {
            "emotion": "neutral",
            "rate_nudge": 0,
            "pitch_nudge": 0,
            "vol_nudge": 0,
            "tail_decay_db": 0.0,
            "onset_fade_ms": 0,
            "onset_punch": False,
            "mid_swell_db": 0.0,
            "breathiness": 0.0,
            "tremor": 0.0,
            "pause_scale": 1.0,
            "breath_style": "none",
            "detected_cues": [],
            "stanza_progress": 0.0,
        }

    s = (text or "").strip()
    scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").strip().lower(), 1.0)
    stanza_prog = (float(stanza_index) / float(max(1, total_stanzas - 1))) if total_stanzas > 1 else 0.0
    is_first_clause = (clause_index == 0)
    is_final_clause = (clause_index >= max(0, clause_count - 1))

    cues: List[str] = []
    if _PAIN_CUES_RE.search(s):
        cues.append("pain")
    if _TENDERNESS_CUES_RE.search(s):
        cues.append("tenderness")
    if _SOLITUDE_CUES_RE.search(s):
        cues.append("solitude")
    if _FIRE_CUES_RE.search(s):
        cues.append("fire")
    if _SUFI_CUES_RE.search(s):
        cues.append("sufi")
    if _PIVOT_CUES_RE.search(s):
        cues.append("pivot")
    is_question = bool(_QUESTION_CUE_RE.search(s))
    if is_question:
        cues.append("question")
    has_exclamation = "!" in s
    if has_exclamation:
        cues.append("exclamation")
    word_count = len(re.findall(r"[\w\u0900-\u097F\u0600-\u06FF]+", s))

    rate_nudge = 0
    pitch_nudge = 0
    vol_nudge = 0
    tail_decay_db = 0.0
    onset_fade_ms = 18
    onset_punch = False
    mid_swell_db = 0.0
    breathiness = 0.0
    tremor = 0.0
    pause_scale = 1.0
    breath_style = "warm_inhale"

    if emo == "dard":
        onset_fade_ms = 42
        tail_decay_db = -2.4 if (is_misra_e_sani or is_final_clause) else -1.2
        breathiness = 0.020
        breath_style = "heavy_sigh"
        if "pain" in cues or "solitude" in cues:
            rate_nudge -= 2
            pitch_nudge -= 1
            tail_decay_db -= 0.8
            breathiness += 0.005
            pause_scale *= 1.08
        if "pivot" in cues:
            vol_nudge -= 2
            rate_nudge -= 1
        if is_question:
            pitch_nudge += 2
            tail_decay_db = -0.8
        if clause_count > 1 and is_first_clause and not is_misra_e_sani:
            pitch_nudge += 1  # Subtle emotional lift before breaking on comma
        if total_stanzas > 1 and stanza_prog >= 0.5:
            rate_nudge -= 1
            vol_nudge -= 1
    elif emo == "tanhai":
        onset_fade_ms = 48
        tail_decay_db = -3.0 if (is_misra_e_sani or is_final_clause) else -1.6
        breathiness = 0.028
        breath_style = "midnight_sigh"
        if "solitude" in cues or "pain" in cues:
            rate_nudge -= 2
            vol_nudge -= 2
            breathiness += 0.006
            pause_scale *= 1.10
        if "pivot" in cues:
            vol_nudge -= 2
        if is_question:
            pitch_nudge += 1
            tail_decay_db = -1.2
        if total_stanzas > 1 and stanza_prog >= 0.5:
            vol_nudge -= 1
            rate_nudge -= 1
    elif emo == "ishq":
        onset_fade_ms = 32
        mid_swell_db = 0.8
        tail_decay_db = -1.6 if is_misra_e_sani else -0.7
        breathiness = 0.016
        breath_style = "warm_inhale"
        if "tenderness" in cues:
            pitch_nudge -= 1 if is_misra_e_sani else 0
            breathiness += 0.004
            mid_swell_db = 1.0
        if is_question:
            pitch_nudge += 2
            tail_decay_db = -0.4
        elif clause_count > 1 and is_first_clause:
            pitch_nudge += 1
    elif emo == "junoon":
        onset_fade_ms = 8
        onset_punch = True
        mid_swell_db = 1.1
        tail_decay_db = 0.0
        breath_style = "catch_breath"
        if "fire" in cues or has_exclamation:
            rate_nudge += 2
            pitch_nudge += 2
            vol_nudge += 2
            pause_scale *= 0.92
        if "pivot" in cues and is_misra_e_sani:
            vol_nudge += 2
            pitch_nudge += 1
        if is_question:
            pitch_nudge += 2  # Defiant challenge lift
        if total_stanzas > 1:
            if stanza_index == 0 and total_stanzas >= 3:
                vol_nudge -= 1  # Build arc room
            elif stanza_prog >= 0.65:
                rate_nudge += 2
                pitch_nudge += 1
                vol_nudge += 2
    elif emo == "ruhani":
        onset_fade_ms = 38
        mid_swell_db = 0.5
        tail_decay_db = -2.0 if is_misra_e_sani else -1.0
        breathiness = 0.012
        breath_style = "sufi_exhale"
        if "sufi" in cues:
            rate_nudge -= 2
            pitch_nudge -= 1
            pause_scale *= 1.08
        if is_question:
            pitch_nudge += 2
    elif emo == "happy":
        onset_fade_ms = 12
        onset_punch = True
        mid_swell_db = 0.7
        tail_decay_db = 0.0
        breath_style = "bright_inhale"
        if "tenderness" in cues or has_exclamation:
            pitch_nudge += 1
            vol_nudge += 1
        if is_question:
            pitch_nudge += 2
    elif emo == "serious":
        onset_fade_ms = 18
        tail_decay_db = -0.7 if is_misra_e_sani else 0.0
        breath_style = "measured_inhale"
        if word_count >= 6:
            rate_nudge -= 1
        if is_question:
            pitch_nudge += 1
    elif emo == "narration":
        onset_fade_ms = 16
        mid_swell_db = 0.6
        tail_decay_db = -1.0 if is_misra_e_sani else 0.0
        breath_style = "measured_inhale"
        if "pivot" in cues:
            pitch_nudge += 1
        if is_question:
            pitch_nudge += 2
        if total_stanzas > 1 and stanza_prog >= 0.7:
            vol_nudge += 1
    elif emo == "fearful":
        onset_fade_ms = 14
        tail_decay_db = -2.0
        breathiness = 0.022
        tremor = 0.062
        breath_style = "anxious_gasp"
        if "solitude" in cues or "pain" in cues or is_question:
            pitch_nudge += 1
            tremor += 0.015
            rate_nudge += 1 if not is_misra_e_sani else -2
    else:
        breath_style = "warm_inhale"

    # Expressive intensity gently unlocks fragile tail flutter on heartbreaking dard lines
    if emo == "dard" and is_misra_e_sani and scale >= 1.1 and ("pain" in cues or "solitude" in cues):
        tremor = max(tremor, 0.036)

    return {
        "emotion": emo,
        "rate_nudge": int(round(rate_nudge * min(1.25, max(0.5, scale)))),
        "pitch_nudge": int(round(pitch_nudge * min(1.25, max(0.5, scale)))),
        "vol_nudge": int(round(vol_nudge * min(1.25, max(0.5, scale)))),
        "tail_decay_db": round(tail_decay_db * min(1.25, scale), 2),
        "onset_fade_ms": onset_fade_ms,
        "onset_punch": onset_punch,
        "mid_swell_db": round(mid_swell_db * min(1.25, scale), 2),
        "breathiness": round(min(0.042, breathiness * min(1.25, scale)), 4),
        "tremor": round(min(0.085, tremor * min(1.25, scale)), 4),
        "pause_scale": round(pause_scale, 3),
        "breath_style": breath_style,
        "detected_cues": cues,
        "stanza_progress": round(stanza_prog, 3),
    }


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
        affect: Optional[Dict[str, Any]] = None,
        breath_style: str = "none",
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
        instance.affect = dict(affect or {})
        instance.breath_style = breath_style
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
            r"^(आह|हाय|उफ़|काश|मगर|लेकिन|ऐ\s+दिल|सुनो|या\s+ख़ुदा|آہ|ہائے|اف|کاش|مگر|لیکن|اے\s+دل|سنو|magar|maggarr|lekin|kaash|aah)(?:,|،)\s+",
            rf"\1{pause_sep}",
            s,
            flags=re.IGNORECASE,
        )
        # In unpunctuated longer lines (>=6 words), add subtle breath hinge ONLY before strong contrastive pivots
        if not re.search(r"[,،…—–]", s) and len(re.findall(r"[\w\u0900-\u097F\u0600-\u06FF]+", s)) >= 6:
            s = re.sub(
                r"^((?:[\w\u0900-\u097F\u0600-\u06FF']+\s+){2,})(मगर|लेकिन|परन्तु|مگر|لیکن)(\s+(?:[\w\u0900-\u097F\u0600-\u06FF']+))",
                rf"\1{pause_sep.strip()} \2\3",
                s,
                count=1,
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
        if emo == "junoon" and intensity_low in ("balanced", "expressive"):
            if not re.search(r"[,،…—–]", core) and len(re.findall(r"[\w\u0900-\u097F\u0600-\u06FF]+", core)) >= 6:
                core = re.sub(
                    r"^((?:[\w\u0900-\u097F\u0600-\u06FF']+\s+){2,})(मगर|लेकिन|वरना|مگر|لیکن|ورنہ)(\s+)",
                    r"\1, \2\3",
                    core,
                    count=1,
                )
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
    text_hint: Optional[str] = None,
    clause_index: int = 0,
    clause_count: int = 1,
    stanza_index: int = 0,
    total_stanzas: int = 1,
) -> EmotionProsodyResult:
    """
    Layer 1 Relative Prosody Composition:
    Combines `persona.base_prosody + manual_slider_offset + emotion.delta` (plus optional
    poetic phrase affect contour when `text_hint` is supplied) and clamps strictly within
    Edge-TTS safe neural bounds:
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

    affect: Dict[str, Any] = {}
    if emo != "neutral" and (text_hint is not None or clause_count > 1 or total_stanzas > 1):
        affect = analyze_phrase_human_affect(
            text_hint or "",
            emo,
            is_misra_e_sani=is_misra_e_sani,
            clause_index=clause_index,
            clause_count=clause_count,
            stanza_index=stanza_index,
            total_stanzas=total_stanzas,
            intensity_key=intensity_key,
        )

    if emo == "neutral":
        e_rate, e_pitch, e_vol = 0, 0, 0
    else:
        e_rate = int(round((prof.get("rate", 0) + line_rate_delta) * intensity_scale)) + int(affect.get("rate_nudge", 0))
        e_pitch = int(round((prof.get("pitch", 0) + line_pitch_delta) * intensity_scale)) + int(affect.get("pitch_nudge", 0))
        e_vol = int(round((prof.get("vol", 0) + line_vol_delta) * intensity_scale)) + int(affect.get("vol_nudge", 0))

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

    stanza_prog = affect.get("stanza_progress") if affect else None
    caesura_ms, misra_ms, sher_ms = get_emotion_pause_timings(
        emo,
        intensity_key,
        stanza_progress=stanza_prog,
        affect=affect or None,
    )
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
        affect=affect,
        breath_style=str(affect.get("breath_style") or ("none" if emo == "neutral" else "warm_inhale")),
    )


def _bandpass_vocal_tract(arr: np.ndarray, low_hz: float, high_hz: float, sr: int = 44100) -> np.ndarray:
    """Stable zero-NaN 2nd-order SOS bandpass filter modeling human vocal tract formants."""
    if len(arr) < 24:
        return arr
    nyq = 0.5 * sr
    lo = max(25.0, float(low_hz)) / nyq
    hi = min(nyq * 0.94, float(high_hz)) / nyq
    if lo >= hi:
        return arr
    if _scipy_signal is not None:
        sos = _scipy_signal.butter(2, [lo, hi], btype="band", output="sos")
        return _scipy_signal.sosfilt(sos, arr)
    # Minimal moving-average fallback if scipy absent
    k = max(3, int(sr / max(200.0, high_hz)))
    return np.convolve(arr, np.ones(k) / k, mode="same")


def synthesize_human_breath(
    breath_style: str = "warm_inhale",
    duration_ms: int = 220,
    intensity_key: str = "balanced",
    seed_text: str = "",
    sample_rate: int = 44100,
) -> AudioSegment:
    """
    Synthesizes an organic, warm close-mic human breath / poetic sigh (`heavy_sigh`,
    `midnight_sigh`, `catch_breath`, `anxious_gasp`, `sufi_exhale`, `warm_inhale`, etc.)
    shaped by pharyngeal/oral vocal-tract formants (never raw harsh white noise).
    Kept at authentic soft studio breath levels (~-38dBFS RMS) so pauses read naturally
    while rhythmic VAD still treats inter-line gaps accurately as waqfa pauses.
    """
    dur = max(0, int(duration_ms))
    if not breath_style or breath_style == "none" or dur < 75:
        return AudioSegment.silent(duration=dur, frame_rate=sample_rate).set_channels(1)

    n = int(round(sample_rate * (dur / 1000.0)))
    if n < 32:
        return AudioSegment.silent(duration=dur, frame_rate=sample_rate).set_channels(1)

    scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").strip().lower(), 1.0)
    seed = zlib.crc32(f"{breath_style}|{dur}|{seed_text}".encode("utf-8")) & 0xFFFFFFFF
    rng = np.random.default_rng(seed)
    raw = rng.standard_normal(n).astype(np.float64)

    chest = _bandpass_vocal_tract(raw, 165.0, 470.0, sample_rate)
    throat = _bandpass_vocal_tract(raw, 650.0, 1700.0, sample_rate)
    air = _bandpass_vocal_tract(raw, 1900.0, 3200.0, sample_rate)

    u = np.linspace(0.0, 1.0, n, endpoint=False)
    style = breath_style.strip().lower()

    if style == "heavy_sigh":
        shaped = 0.62 * chest + 0.32 * throat + 0.07 * air
        env = np.sin(np.pi * (u ** 0.55)) * np.exp(-1.75 * u)
        target_rms = 0.0058 * min(1.25, max(0.65, scale))
    elif style == "midnight_sigh":
        shaped = 0.58 * chest + 0.34 * throat + 0.11 * air
        env = np.sin(np.pi * (u ** 0.62)) * np.exp(-1.45 * u)
        target_rms = 0.0054 * min(1.25, max(0.65, scale))
    elif style == "sufi_exhale":
        shaped = 0.66 * chest + 0.28 * throat + 0.06 * air
        env = np.sin(np.pi * u) ** 1.35
        target_rms = 0.0052 * min(1.25, max(0.65, scale))
    elif style == "catch_breath":
        shaped = 0.36 * chest + 0.48 * throat + 0.16 * air
        env = (u ** 1.25) * (np.sin(np.pi * u) ** 0.70)
        target_rms = 0.0068 * min(1.25, max(0.65, scale))
    elif style == "anxious_gasp":
        shaped = 0.32 * chest + 0.50 * throat + 0.18 * air
        t_sec = u * (dur / 1000.0)
        flutter = 1.0 + 0.24 * np.sin(2.0 * np.pi * 11.2 * t_sec)
        env = (np.sin(np.pi * (u ** 0.75)) ** 0.90) * flutter
        target_rms = 0.0062 * min(1.25, max(0.65, scale))
    else:  # warm_inhale, bright_inhale, measured_inhale
        shaped = 0.48 * chest + 0.40 * throat + 0.12 * air
        env = (np.sin(np.pi * u) ** 1.25) * (0.65 + 0.35 * u)
        target_rms = 0.0045 * min(1.25, max(0.65, scale))

    # Enforce smooth 18ms edge taper so insertion into silent gaps never clicks
    edge_n = min(n // 4, int(sample_rate * 0.018))
    if edge_n > 2:
        taper = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, edge_n)))
        env[:edge_n] *= taper
        env[-edge_n:] *= taper[::-1]

    sig = shaped * env
    cur_rms = float(np.sqrt(np.mean(sig * sig))) if n > 0 else 0.0
    if cur_rms > 1e-9:
        sig = sig * (target_rms / cur_rms)

    pcm = np.clip(sig * 32767.0, -32767.0, 32767.0).astype(np.int16)
    return AudioSegment(pcm.tobytes(), frame_rate=sample_rate, sample_width=2, channels=1)


def create_emotional_pause_segment(
    duration_ms: int,
    emotion_key: Optional[str],
    intensity_key: str = "balanced",
    pause_type: str = "misra",
    phrase_hint: str = "",
) -> AudioSegment:
    """
    Creates an exact `duration_ms` mono 44.1kHz pause segment containing organic,
    emotion-matched human breath/sigh placement (`sher` sighs, pre-line `misra` intakes),
    while keeping `neutral` and brief mid-line comma pauses (`caesura`) cleanly silent.
    """
    dur = max(0, int(duration_ms))
    emo = resolve_emotion_key(emotion_key)
    base_silence = AudioSegment.silent(duration=dur, frame_rate=44100).set_channels(1)
    if emo == "neutral" or dur < 400 or pause_type == "caesura":
        return base_silence

    style_map = {
        "dard": "heavy_sigh",
        "tanhai": "midnight_sigh",
        "ishq": "warm_inhale",
        "junoon": "catch_breath",
        "ruhani": "sufi_exhale",
        "fearful": "anxious_gasp",
        "happy": "bright_inhale",
        "serious": "measured_inhale",
        "narration": "measured_inhale",
    }
    b_style = style_map.get(emo, "none")
    if b_style == "none":
        return base_silence

    out = base_silence
    if pause_type == "sher" and dur >= 850:
        # Poetic couplet resolution sigh ~110ms after finished line
        if emo in ("dard", "tanhai", "ruhani"):
            sigh_dur = min(330, max(190, dur // 4))
            sigh_seg = synthesize_human_breath(
                b_style, duration_ms=sigh_dur, intensity_key=intensity_key, seed_text=f"sher:{phrase_hint}"
            )
            out = out.overlay(sigh_seg, position=min(115, max(20, dur - sigh_dur - 40)))
            # Soft intake right before starting the next couplet on deep pauses
            if dur >= 1450:
                intake = synthesize_human_breath(
                    "warm_inhale", duration_ms=175, intensity_key=intensity_key, seed_text=f"in:{phrase_hint}"
                ) - 3.0
                out = out.overlay(intake, position=max(0, dur - 210))
        else:
            intake_dur = min(210, max(130, dur // 5))
            intake = synthesize_human_breath(
                b_style, duration_ms=intake_dur, intensity_key=intensity_key, seed_text=f"sher_in:{phrase_hint}"
            )
            out = out.overlay(intake, position=max(0, dur - intake_dur - 30))
    elif pause_type == "misra" and dur >= 420:
        intake_dur = min(200, max(125, int(dur * 0.24)))
        intake_style = "warm_inhale" if b_style in ("heavy_sigh", "midnight_sigh", "sufi_exhale") else b_style
        intake = synthesize_human_breath(
            intake_style, duration_ms=intake_dur, intensity_key=intensity_key, seed_text=f"misra:{phrase_hint}"
        ) - 2.5
        out = out.overlay(intake, position=max(0, dur - intake_dur - 28))

    # Guarantee exact duration to the millisecond
    if len(out) > dur:
        out = out[:dur]
    elif len(out) < dur:
        out = out + AudioSegment.silent(duration=dur - len(out), frame_rate=44100).set_channels(1)
    return out


def apply_human_phrase_expression(
    segment: AudioSegment,
    emotion_key: Optional[str],
    intensity_key: str = "balanced",
    is_misra_e_sani: bool = False,
    affect: Optional[Dict[str, Any]] = None,
    seed_text: str = "",
) -> AudioSegment:
    """
    Time-domain human vocal micro-expression layer applied per phrase (bypassed strictly on `neutral`):
    1. Emotional onset character (cushioned human grief/intimacy start vs chest drive on `junoon`).
    2. Phrase-body expressive bloom and dying-breath tail decay (*lehja*) without hurting closing consonants.
    3. Voiced-gated glottal aspiration texture (`tanhai`/`dard`/`ishq`/`fearful`) locked to vocal energy
       (zero noise in silent gaps).
    4. Subtle organic amplitude tremor on tense `fearful` & heartbroken `expressive` `dard` endings.
    """
    emo = resolve_emotion_key(emotion_key)
    if emo == "neutral" or len(segment) < 180:
        return segment

    seg = segment.set_frame_rate(44100).set_channels(1)
    sr = 44100
    raw_i16 = np.array(seg.get_array_of_samples(), dtype=np.float64)
    n = len(raw_i16)
    if n < int(0.18 * sr):
        return segment

    x = raw_i16 / 32768.0
    # 25ms RMS speech activity envelope
    win = max(64, int(0.025 * sr))
    env = np.sqrt(np.maximum(0.0, np.convolve(x * x, np.ones(win) / win, mode="same")))
    peak_env = float(np.max(env))
    if peak_env < 1e-4:
        return segment

    active_mask = env > (0.08 * peak_env)
    active_idx = np.flatnonzero(active_mask)
    if len(active_idx) < int(0.14 * sr):
        return segment
    idx0, idx1 = int(active_idx[0]), int(active_idx[-1]) + 1
    active_len = idx1 - idx0

    aff = dict(affect or {})
    if not aff:
        aff = analyze_phrase_human_affect(
            seed_text or "",
            emo,
            is_misra_e_sani=is_misra_e_sani,
            intensity_key=intensity_key,
        )

    gain = np.ones(n, dtype=np.float64)

    # 1. Onset articulation (cushioned grief/velvet start OR assertive chest attack)
    onset_fade_ms = int(aff.get("onset_fade_ms", 0) or 0)
    if onset_fade_ms >= 22:
        fade_n = min(active_len // 3, int(sr * (onset_fade_ms / 1000.0)))
        if fade_n > 16:
            curve = 0.56 + 0.44 * (0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, fade_n))))
            gain[idx0:idx0 + fade_n] *= curve
    elif aff.get("onset_punch"):
        punch_n = min(active_len // 2, int(sr * 0.24))
        if punch_n > 32:
            pu = np.linspace(0.0, 1.0, punch_n)
            gain[idx0:idx0 + punch_n] *= (1.0 + 0.095 * np.sin(np.pi * pu))

    # 2. Mid-phrase expressive vocal swell
    mid_swell_db = float(aff.get("mid_swell_db", 0.0) or 0.0)
    if mid_swell_db > 0.05 and active_len > int(0.45 * sr):
        s_a = idx0 + int(active_len * 0.18)
        s_b = idx0 + int(active_len * 0.72)
        if s_b - s_a > 32:
            swell_lin = (10.0 ** (min(1.6, mid_swell_db) / 20.0)) - 1.0
            su = np.linspace(0.0, 1.0, s_b - s_a)
            gain[s_a:s_b] *= (1.0 + swell_lin * np.sin(np.pi * su))

    # 3. Expressive dying-breath tail decay (*lehja* resolution fade; min floor preserves final consonant)
    tail_decay_db = float(aff.get("tail_decay_db", 0.0) or 0.0)
    if tail_decay_db < -0.25 and active_len > int(0.50 * sr):
        tail_n = int(active_len * 0.30)
        t_start = max(idx0, idx1 - tail_n)
        span = idx1 - t_start
        if span > 32:
            end_lin = max(0.64, 10.0 ** (max(-3.9, tail_decay_db) / 20.0))
            tu = np.linspace(0.0, 1.0, span)
            fade_curve = 1.0 - (1.0 - end_lin) * (0.5 * (1.0 - np.cos(np.pi * tu)))
            gain[t_start:idx1] *= fade_curve
            if idx1 < n:
                gain[idx1:] *= end_lin

    # 4. Organic voiced micro-tremor (nervous apprehension or subtle emotional catch on endings)
    tremor = float(aff.get("tremor", 0.0) or 0.0)
    if tremor > 0.005:
        voiced_gate = np.clip((env / peak_env - 0.16) / 0.32, 0.0, 1.0)
        t_sec = np.arange(n, dtype=np.float64) / sr
        irr_lfo = 0.55 * np.sin(2.0 * np.pi * 5.15 * t_sec) + 0.45 * np.sin(2.0 * np.pi * 8.35 * t_sec + 0.7)
        if emo == "dard":
            # Only near the heartbreaking closing 45% of the phrase
            tail_window = np.zeros(n, dtype=np.float64)
            t_on = idx0 + int(active_len * 0.52)
            if idx1 > t_on:
                tail_window[t_on:idx1] = np.linspace(0.0, 1.0, idx1 - t_on)
            gain *= (1.0 - tremor * 0.5 * (1.0 - irr_lfo) * voiced_gate * tail_window)
        else:
            gain *= (1.0 - tremor * 0.5 * (1.0 - irr_lfo) * voiced_gate)

    y = x * gain

    # 5. Voiced-gated aspiration breathiness (*sargoshi* closeness — strictly silent during pauses)
    breathiness = float(aff.get("breathiness", 0.0) or 0.0)
    if breathiness > 0.002:
        seed = zlib.crc32(f"asp:{emo}:{seed_text}:{n}".encode("utf-8")) & 0xFFFFFFFF
        rng = np.random.default_rng(seed)
        raw_air = rng.standard_normal(n).astype(np.float64)
        vocal_air = _bandpass_vocal_tract(raw_air, 720.0, 2450.0, sr)
        air_rms = float(np.sqrt(np.mean(vocal_air * vocal_air)))
        if air_rms > 1e-9:
            vocal_air /= air_rms
            v_gate = np.clip((env / peak_env - 0.12) / 0.30, 0.0, 1.0)
            y = y + (vocal_air * env * v_gate * (breathiness * 1.45))

    max_abs = float(np.max(np.abs(y)))
    if max_abs > 0.96:
        y = y * (0.96 / max_abs)

    pcm_out = np.clip(y * 32767.0, -32767.0, 32767.0).astype(np.int16)
    return AudioSegment(pcm_out.tobytes(), frame_rate=sr, sample_width=2, channels=seg.channels)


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


def get_kavya_signature_profile(emotion_key: Optional[str]) -> Dict[str, Any]:
    """Returns Kavya's restored pre-refactor (feae52a / v4.0) Signature Studio emotion curve."""
    key = resolve_emotion_key(emotion_key)
    return dict(KAVYA_SIGNATURE_EMOTION_PROFILES.get(key, KAVYA_SIGNATURE_EMOTION_PROFILES["neutral"]))


def get_kavya_signature_pause_timings(
    emotion_key: Optional[str],
    intensity_key: str = "balanced",
    *,
    style_key: Optional[str] = None,
) -> Tuple[int, int, int]:
    """Returns classic Taht-ul-Lafz / Signature Studio (caesura, misra, sher) pauses for Kavya."""
    if style_key:
        from backend.kavya_director_prompt import get_kavya_recitation_style_preset
        sp = get_kavya_recitation_style_preset(style_key)
        return (
            int(sp.get("caesura_pause_ms", 350)),
            int(sp.get("misra_pause_ms", 600)),
            int(sp.get("sher_pause_ms", 2400)),
        )
    prof = get_kavya_signature_profile(emotion_key)
    return (
        int(prof.get("caesura_pause_ms", 350)),
        int(prof.get("misra_pause_ms", 600)),
        int(prof.get("sher_pause_ms", 2400)),
    )


KAVYA_SOPRANO_BASE_SPEED = 0.91
KAVYA_SOPRANO_BASE_RATE = -9
KAVYA_SOPRANO_BASE_PITCH = 4


def compute_kavya_signature_prosody(
    emotion_key: Optional[str],
    intensity_key: str = "balanced",
    *,
    is_misra_e_sani: bool = False,
    base_rate: int = KAVYA_SOPRANO_BASE_RATE,
    base_pitch: int = KAVYA_SOPRANO_BASE_PITCH,
    manual_speed: Optional[float] = None,
    manual_pitch: Optional[int] = None,
    base_vol: int = 0,
    slider_centered_on_soprano: bool = False,
) -> EmotionProsodyResult:
    """
    Computes Kavya's Lyric Soprano prosody curve (0.91x / -9% rate, +4Hz base pitch,
    adjustable across +2Hz to +6Hz via Emotion presets without dragging down to -5Hz).
    Preserves pure l1/l2 couplet contour and 350ms / 550ms / 2400ms poetic pauses across
    all emotions including `neutral`.
    """
    resolved = resolve_emotion_key(emotion_key)
    prof = get_kavya_signature_profile(resolved)
    scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").strip().lower(), 1.0)

    e_rate = int(round((prof["rate"] + (prof["l2_rate"] if is_misra_e_sani else prof["l1_rate"])) * scale))
    e_pitch_raw = int(round((prof["pitch"] + (prof["l2_pitch"] if is_misra_e_sani else prof["l1_pitch"])) * scale))
    e_pitch = max(-2, min(2, e_pitch_raw))
    e_vol = int(round((prof["vol"] + (prof["l2_vol"] if is_misra_e_sani else prof["l1_vol"])) * scale))

    if slider_centered_on_soprano:
        req_speed = float(manual_speed) if manual_speed is not None else KAVYA_SOPRANO_BASE_SPEED
        slider_rate_pct = int(round((req_speed - KAVYA_SOPRANO_BASE_SPEED) * 100))
        slider_pitch_hz = (int(manual_pitch) - KAVYA_SOPRANO_BASE_PITCH) if manual_pitch is not None else 0
    else:
        req_speed = float(manual_speed) if manual_speed is not None else 1.0
        slider_rate_pct = int(round((req_speed - 1.00) * 100))
        slider_pitch_hz = int(manual_pitch) if manual_pitch is not None else 0

    eff_base_pitch = int(base_pitch)
    final_rate = max(-35, min(20, int(base_rate) + slider_rate_pct + e_rate))
    unclamped_pitch = eff_base_pitch + slider_pitch_hz + e_pitch
    if slider_pitch_hz == 0:
        # Keep Emotion presets strictly within [+2Hz, +6Hz] Lyric Soprano band by default
        final_pitch = max(2, min(6, unclamped_pitch))
    else:
        final_pitch = max(-6, min(10, unclamped_pitch))
    final_vol = max(-15, min(15, int(base_vol) + e_vol))

    caesura_ms, misra_ms, sher_ms = get_kavya_signature_pause_timings(resolved, intensity_key)
    eq_key = str(prof.get("eq", "studio_warm"))
    acoustic = str(prof.get("acoustic", "studio_kavya"))
    eq_str = KAVYA_SIGNATURE_EQ_FILTERS.get(eq_key, "")
    post_gain = 0.0 if resolved == "neutral" else round(float(prof.get("post_gain", 0.0)) * scale, 2)
    pause_mult = round(1.0 + (float(prof.get("pause_mult", 1.0)) - 1.0) * scale, 3)

    xtts_base = req_speed if slider_centered_on_soprano else max(0.80, min(1.25, KAVYA_SOPRANO_BASE_SPEED * req_speed))
    return EmotionProsodyResult(
        final_rate=final_rate,
        final_pitch=final_pitch,
        rate_str=f"{final_rate:+d}%",
        pitch_str=f"{final_pitch:+d}Hz",
        pause_mult=pause_mult,
        gain_db=post_gain,
        vol_str=f"{final_vol:+d}%",
        vol_pct=final_vol,
        post_gain=post_gain,
        eq_profile=eq_key,
        acoustic_profile=acoustic,
        xtts_speed=round(max(0.80, min(1.25, xtts_base * (1.0 + e_rate / 100.0))), 3),
        xtts_temp=0.36,
        ffmpeg_profile=f"{acoustic}+{eq_key}" if eq_str else "bypass(neutral)",
        caesura_pause_ms=caesura_ms,
        misra_pause_ms=misra_ms,
        sher_pause_ms=sher_ms,
        affect={},
        breath_style="none",
    )


def _run_ffmpeg_wav_filter(segment: AudioSegment, filter_chain: str, context_label: str = "FFmpeg") -> Optional[AudioSegment]:
    """Pipes 44.1kHz mono WAV PCM through an FFmpeg `-af` filter graph cleanly."""
    if not filter_chain or len(segment) < 120:
        return segment
    from backend.config import FFMPEG_PATH

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        in_buf = io.BytesIO()
        segment.export(in_buf, format="wav")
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
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out_bytes, err = proc.communicate(input=in_buf.getvalue())
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[TTS-ERROR] {context_label} failed (rc={proc.returncode}): {err.decode('utf-8', errors='ignore')[:200]}")
    except Exception as exc:
        print(f"[TTS-ERROR] {context_label} error: {exc}")
    return None


def apply_kavya_signature_mastering(
    segment: AudioSegment,
    emotion_key: Optional[str],
    intensity_key: str = "balanced",
    pitch_hz: int = KAVYA_SOPRANO_BASE_PITCH,
    apply_loudnorm: bool = True,
    reciter_style: Optional[str] = None,
    engine_backend: str = "local_veena",
) -> AudioSegment:
    """
    Applies Kavya's 3-stage mastering chain:
      1. Luminous studio room acoustics (12-16% wet, ~1.0s airy decay; warmer intimate reverb in Shab-e-Mehfil)
      2. EBU R128 loudness normalization to -16.0 LUFS (-1.5dBTP) FIRST
      3. Backend-calibrated EQ + `alimiter=0.92`:
         - `local_veena`: Soprano clarity/de-ess/air EQ over Veena's dry-vocal Golden Anchor timbre.
         - `edge_tts`: Measured 6-band dry-vocal spectral compensation EQ for `hi-IN-SwaraNeural` (~1.0 dB MAE).
    """
    resolved = resolve_emotion_key(emotion_key)
    if len(segment) < 120:
        return segment

    from backend.audio_mixer import apply_warm_mehfil_acoustics
    from backend.kavya_director_prompt import get_kavya_recitation_style_preset, resolve_kavya_recitation_style

    prof = get_kavya_signature_profile(resolved)
    style_id = resolve_kavya_recitation_style(reciter_style)
    style_preset = get_kavya_recitation_style_preset(style_id)
    acoustic = str(prof.get("acoustic", "studio_kavya"))
    if style_id == "shab_e_mehfil" and acoustic == "studio_kavya":
        acoustic = str(style_preset.get("acoustic_profile") or "studio_kavya_melancholy")
    eq_name = str(prof.get("eq", "studio_warm"))
    backend_norm = str(engine_backend or "").strip().lower()
    use_edge_dry_eq = backend_norm == "edge_tts"
    if backend_norm == "local_rvc":
        # Trained Kavya RVC v2 already matches target vocal timbre (~0.68 dB spectral MAE):
        # keep mastering transparent (gentle sub-rumble highpass + loudnorm + limiter only).
        eq_filter = "highpass=f=75"
    else:
        if use_edge_dry_eq:
            eq_table = KAVYA_EDGE_DRY_VOCAL_EQ_FILTERS
        elif backend_norm == "local_veena":
            eq_table = KAVYA_VEENA_DRY_VOCAL_EQ_FILTERS
        else:
            eq_table = KAVYA_SIGNATURE_EQ_FILTERS
        eq_filter = eq_table.get(eq_name, eq_table["studio_warm"])
    scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").strip().lower(), 1.0)
    base_gain = 0.0 if resolved == "neutral" else float(prof.get("post_gain", 0.0)) * scale
    style_gain = float(style_preset.get("post_gain_offset_db", 0.0) or 0.0) if reciter_style else 0.0
    post_gain = round(base_gain + style_gain, 2)

    staged = segment
    # Preserve crystal-clear close-mic dry-vocal timbre in neutral mode across Veena, RVC, and calibrated Edge-TTS
    if acoustic != "close_mic_intimate" and not (
        backend_norm in ("local_veena", "local_rvc", "edge_tts") and resolved == "neutral"
    ):
        staged = apply_warm_mehfil_acoustics(staged, acoustic_profile=acoustic, pitch_hz=pitch_hz)

    if apply_loudnorm and len(staged) >= 150:
        norm_out = _run_ffmpeg_wav_filter(staged, "loudnorm=I=-16.0:TP=-1.5:LRA=11", "Kavya pre-EQ loudnorm")
        if norm_out is not None:
            staged = norm_out

    filters: List[str] = []
    if eq_filter:
        filters.append(eq_filter)
    if abs(post_gain) > 0.05:
        filters.append(f"volume={post_gain:+.2f}dB")
    filters.append("alimiter=limit=0.92:attack=5:release=50:asc=1")

    eq_out = _run_ffmpeg_wav_filter(staged, ",".join(filters), "Kavya Signature EQ")
    if eq_out is None and use_edge_dry_eq and "firequalizer" in eq_filter:
        fb_filters = [KAVYA_EDGE_DRY_VOCAL_FALLBACK_EQ]
        if abs(post_gain) > 0.05:
            fb_filters.append(f"volume={post_gain:+.2f}dB")
        fb_filters.append("alimiter=limit=0.92:attack=5:release=50:asc=1")
        eq_out = _run_ffmpeg_wav_filter(staged, ",".join(fb_filters), "Kavya Signature EQ Fallback")
    if eq_out is not None:
        return eq_out
    if abs(post_gain) > 0.05:
        return staged + post_gain
    return staged
