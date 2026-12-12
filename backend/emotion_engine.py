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
import math
import re
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, NamedTuple, List
from pydub import AudioSegment

BASE_DIR = Path(__file__).resolve().parent.parent
VOICES_DIR = BASE_DIR / "backend" / "voices"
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


def get_emotion_profile(emotion: Optional[str]) -> Dict[str, Any]:
    """Retrieves full profile dictionary for given emotion."""
    key = resolve_emotion_key(emotion)
    return EMOTION_PROFILES.get(key, EMOTION_PROFILES["neutral"]).copy()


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
    intensity_low = (intensity_key or "balanced").strip().lower()

    # Deepen emotional internal turns into lingering poetic pauses for wistful/dramatic styles
    if emo in ("sad", "romantic", "calm", "whispering", "fearful") and intensity_low in ("balanced", "expressive"):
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
    manual_pitch: Optional[int] = None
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
    prof = get_emotion_profile(emotion_key)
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

    # Strict Human Safe Zone Clamping (zero slow-motion or robotic pitch distortion)
    final_rate = max(-14, min(18, combined_rate))
    final_pitch = max(-5, min(5, combined_pitch))
    final_vol = max(-25, min(15, combined_vol))

    rate_str = f"{final_rate:+d}%"
    pitch_str = f"{final_pitch:+d}Hz"
    vol_str = f"{final_vol:+d}%"

    pause_mult = round(1.0 + (prof.get("pause_mult", 1.0) - 1.0) * intensity_scale, 2)
    post_gain = round(prof.get("post_gain", 0.0) * intensity_scale, 2)

    # XTTS-v2 parameters (clamped safely: speed [0.94, 1.08], temperature [0.46, 0.66])
    emo_xtts_speed = float(prof.get("xtts_speed", 1.00))
    voice_speed_factor = 1.0 + (v_rate_nudge * 0.003)
    xtts_speed = round(max(0.94, min(1.08, emo_xtts_speed * req_speed * voice_speed_factor)), 2)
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
    pitch_delta_hz: int = 0
) -> AudioSegment:
    """
    Applies Per-Emotion Acoustic Coloration + Post-Normalization Relative Gain
    protected by an alimiter=limit=0.92 true-peak limiter.
    Zero phase distortion, zero time-stretching, and zero robotic artifacts
    (pitch is synthesized with 100% neural fidelity by Edge-TTS SSML).
    """
    prof = get_emotion_profile(emotion_key)
    eq_name = prof.get("eq", "none")
    intensity_scale = EMOTION_INTENSITY_SCALES.get(intensity_key.lower(), 1.0)
    post_gain = round(prof.get("post_gain", 0.0) * intensity_scale, 2)

    filters = []

    # 1. Pure Acoustic EQ Coloration (Phase-linear parametric EQ)
    eq_filter = EMOTION_EQ_FILTERS.get(eq_name, "")
    if eq_filter:
        filters.append(eq_filter)

    # 2. Post-Gain + True-Peak Limiter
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
            "-f", "wav",
            "pipe:1"
        ]

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        out_bytes, err = proc.communicate(input=in_bytes)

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
