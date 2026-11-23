import os
import io
import re
import json
import base64
import shutil
import logging
import asyncio
from pathlib import Path
from typing import Dict, List, Any, Optional
from datetime import datetime, timezone, timedelta
import requests
import edge_tts
from pydub import AudioSegment

logger = logging.getLogger(__name__)

from backend.config import (
    BASE_DIR,
    setup_ffmpeg,
    SARVAM_API_URL,
    SARVAM_DEFAULT_MODEL
)
from backend.processor import devanagari_to_urdu_script, devanagari_to_roman_hinglish
from backend.poetic_prosody import clamp_neural_safe_zone, apply_dsp_pitch_and_time

# Ensure ffmpeg
setup_ffmpeg()

# Storage Paths
DATA_DIR = BASE_DIR / "data"
PREVIEWS_DIR = DATA_DIR / "previews"
CACHE_FILE = DATA_DIR / "voices_cache.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)

# Signature line used for instant voice previews
SIGNATURE_PREVIEW_LINE_HINDI = "मेरी मुस्कान के पीछे भी, एक राज़ है..."

# Strict Indian Locales Allowed (Purging all foreign/US models)
INDIAN_ALLOWED_LOCALES = {"hi-IN", "ur-IN", "ur-PK", "en-IN"}

# Curated Native Poetic Voice Roster (Strictly Indian Hindi, Urdu, and Hinglish trained voices)
CURATED_POETIC_METADATA: Dict[str, Dict[str, Any]] = {
    # 1. Madhur - Darbari Baritone Male (Default Mehfil Voice)
    "hi-IN-MadhurNeural": {
        "name": "Madhur (मधुर) — Darbari Baritone Male",
        "short_name": "Madhur",
        "gender": "male",
        "locale": "hi-IN",
        "language_label": "Hindi",
        "group": "Native Poetic Voices",
        "persona": "Regal, deep Indian baritone with majestic chest resonance for classic mehfil, nazms & ghazals",
        "rate_offset": -14,
        "pitch_offset": -8,
        "pitch_semitones": -4.0,
        "timbre_profile": "baritone_heavy",
        "waqfa_scale": 1.15,
        "poetic_score": 100,
        "is_poetic_pick": True,
        "is_clipchamp": True,
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "tags": ["hindi", "mehfil", "deep", "baritone", "male", "free", "poetic_pick", "signature", "default"]
    },
    # 2. Salman - Authentic Indian Urdu Male (Lucknow Tehzeeb)
    "ur-IN-SalmanNeural": {
        "name": "Salman (सलमान) — Lucknow Tehzeeb Urdu Male",
        "short_name": "Salman",
        "gender": "male",
        "locale": "ur-IN",
        "language_label": "Indian Urdu",
        "group": "Native Poetic Voices",
        "persona": "Authentic Lucknow/Delhi Urdu voice with crisp talaffuz and authentic nuqta pronunciation (ख़, ग़, ज़, क़, फ़)",
        "rate_offset": -10,
        "pitch_offset": -2,
        "pitch_semitones": -1.0,
        "timbre_profile": "classical_orator",
        "waqfa_scale": 1.00,
        "poetic_score": 99,
        "is_poetic_pick": True,
        "is_clipchamp": True,
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "fallback_voice_id": "ur-IN-SalmanNeural",
        "tags": ["urdu", "lucknow", "talaffuz", "male", "free", "poetic_pick", "signature"]
    },
    # 3. Asad - Classic Mushaira Baritone Male
    "ur-PK-AsadNeural": {
        "name": "Asad (असद) — Classic Mushaira Baritone Male",
        "short_name": "Asad",
        "gender": "male",
        "locale": "ur-PK",
        "language_label": "Classic Urdu",
        "group": "Native Poetic Voices",
        "persona": "Deep, resonant classic ghazal & mushaira cadence with lingering dramatic gravity",
        "rate_offset": -12,
        "pitch_offset": -6,
        "pitch_semitones": -3.0,
        "timbre_profile": "baritone_heavy",
        "waqfa_scale": 1.12,
        "poetic_score": 98,
        "is_poetic_pick": True,
        "is_clipchamp": True,
        "synthesis_voice_id": "ur-PK-AsadNeural",
        "fallback_voice_id": "ur-PK-AsadNeural",
        "tags": ["urdu", "classical", "mushaira", "baritone", "male", "free", "poetic_pick"]
    },
    # 4. Swara - Classic Expressive Hindi Female
    "hi-IN-SwaraNeural": {
        "name": "Swara (स्वरा) — Classic Expressive Hindi Female",
        "short_name": "Swara",
        "gender": "female",
        "locale": "hi-IN",
        "language_label": "Hindi",
        "group": "Native Poetic Voices",
        "persona": "Crystal-clear, emotionally expressive Hindi soprano for classical poetry, geet & literary nazms",
        "rate_offset": -8,
        "pitch_offset": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "expressive_soprano",
        "waqfa_scale": 1.00,
        "poetic_score": 98,
        "is_poetic_pick": True,
        "is_clipchamp": True,
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "tags": ["hindi", "expressive", "female", "free", "poetic_pick"]
    },
    # 5. Gul - Graceful Indian Urdu Female
    "ur-IN-GulNeural": {
        "name": "Gul (गुल) — Lucknow Adaa Mezzo Female",
        "short_name": "Gul",
        "gender": "female",
        "locale": "ur-IN",
        "language_label": "Indian Urdu",
        "group": "Native Poetic Voices",
        "persona": "Graceful Indian Urdu poetic mezzo voice for delicate ghazals and soulful romantic nazms",
        "rate_offset": -10,
        "pitch_offset": -3,
        "pitch_semitones": -1.5,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 0.95,
        "poetic_score": 97,
        "is_poetic_pick": True,
        "is_clipchamp": True,
        "synthesis_voice_id": "ur-IN-GulNeural",
        "fallback_voice_id": "ur-IN-GulNeural",
        "tags": ["urdu", "graceful", "nazm", "female", "free", "poetic_pick"]
    },
    # 6. Uzma - Soulful Midnight Urdu Female
    "ur-PK-UzmaNeural": {
        "name": "Uzma (उज़मा) — Midnight Contralto Urdu Female",
        "short_name": "Uzma",
        "gender": "female",
        "locale": "ur-PK",
        "language_label": "Classic Urdu",
        "group": "Native Poetic Voices",
        "persona": "Soulful midnight Urdu ghazal voice with smoky chest resonance and deep emotional heartache",
        "rate_offset": -12,
        "pitch_offset": -7,
        "pitch_semitones": -3.5,
        "timbre_profile": "expressive_alto",
        "waqfa_scale": 1.10,
        "poetic_score": 96,
        "is_poetic_pick": True,
        "is_clipchamp": True,
        "synthesis_voice_id": "ur-PK-UzmaNeural",
        "fallback_voice_id": "ur-PK-UzmaNeural",
        "tags": ["urdu", "midnight", "soulful", "female", "free", "poetic_pick"]
    },
    # 7. Prabhat - Modern Expressive Indian Male
    "en-IN-PrabhatNeural": {
        "name": "Prabhat (प्रभात) — Contemporary Orator Male",
        "short_name": "Prabhat",
        "gender": "male",
        "locale": "en-IN",
        "language_label": "Indian Hinglish",
        "group": "Native Poetic Voices",
        "persona": "Clear, dignified modern Indian male voice with confident poetic projection and nuanced diction",
        "rate_offset": -8,
        "pitch_offset": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "classical_orator",
        "waqfa_scale": 0.95,
        "poetic_score": 95,
        "is_poetic_pick": False,
        "is_clipchamp": True,
        "synthesis_voice_id": "en-IN-PrabhatNeural",
        "fallback_voice_id": "en-IN-PrabhatNeural",
        "tags": ["hinglish", "modern", "expressive", "male", "free"]
    },
    # 8. Neerja - Soft Warm Indian Narrative Female
    "en-IN-NeerjaNeural": {
        "name": "Neerja (नीरजा) — Warm Narrative Storyteller Female",
        "short_name": "Neerja",
        "gender": "female",
        "locale": "en-IN",
        "language_label": "Indian Hinglish",
        "group": "Native Poetic Voices",
        "persona": "Soft, empathetic storytelling female voice with warm intimate presence for reflective verse",
        "rate_offset": -10,
        "pitch_offset": -3,
        "pitch_semitones": -1.5,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 1.00,
        "poetic_score": 95,
        "is_poetic_pick": False,
        "is_clipchamp": True,
        "synthesis_voice_id": "en-IN-NeerjaNeural",
        "fallback_voice_id": "en-IN-NeerjaNeural",
        "tags": ["hinglish", "soft", "warm", "female", "free"]
    },
    # 9. Neerja Expressive - Emotionally Nuanced Indian Female
    "en-IN-NeerjaExpressiveNeural": {
        "name": "Neerja Exp (नीरजा) — Dramatic Alto Female",
        "short_name": "Neerja Exp",
        "gender": "female",
        "locale": "en-IN",
        "language_label": "Indian Hinglish",
        "group": "Native Poetic Voices",
        "persona": "Deeply moving Indian female recitation with dramatic breath inflections and sorrowful cadence",
        "rate_offset": -12,
        "pitch_offset": -5,
        "pitch_semitones": -2.5,
        "timbre_profile": "expressive_alto",
        "waqfa_scale": 1.08,
        "poetic_score": 94,
        "is_poetic_pick": False,
        "is_clipchamp": True,
        "synthesis_voice_id": "en-IN-NeerjaExpressiveNeural",
        "fallback_voice_id": "en-IN-NeerjaNeural",
        "tags": ["hinglish", "expressive", "dramatic", "female", "free"]
    },
    # 10. Aarav - Modern Expressive Tenor Male
    "hi-IN-AaravNeural": {
        "name": "Aarav (आरव) — Modern Tenor Male",
        "short_name": "Aarav",
        "gender": "male",
        "locale": "en-IN",
        "language_label": "Indian Hinglish",
        "group": "Native Poetic Voices",
        "persona": "Warm, modern Indian tenor male voice with natural emotional inflection and buoyant rhythm",
        "rate_offset": -6,
        "pitch_offset": 4,
        "pitch_semitones": 2.2,
        "timbre_profile": "romantic_tenor",
        "waqfa_scale": 0.90,
        "poetic_score": 95,
        "is_poetic_pick": False,
        "is_clipchamp": True,
        "synthesis_voice_id": "en-IN-PrabhatNeural",
        "fallback_voice_id": "en-IN-PrabhatNeural",
        "tags": ["hinglish", "modern", "expressive", "male", "free"]
    },
    # 11. Ananya - Soft Warm Emotional Female
    "hi-IN-AnanyaNeural": {
        "name": "Ananya (अनन्या) — Deep Emotional Contralto Female",
        "short_name": "Ananya",
        "gender": "female",
        "locale": "en-IN",
        "language_label": "Indian Hinglish",
        "group": "Native Poetic Voices",
        "persona": "Velvety, dark, emotionally wounded feminine voice with deep chest resonance for dard-e-judai",
        "rate_offset": -12,
        "pitch_offset": -8,
        "pitch_semitones": -4.0,
        "timbre_profile": "expressive_alto",
        "waqfa_scale": 1.12,
        "poetic_score": 95,
        "is_poetic_pick": False,
        "is_clipchamp": True,
        "synthesis_voice_id": "en-IN-NeerjaNeural",
        "fallback_voice_id": "en-IN-NeerjaNeural",
        "tags": ["hinglish", "soft", "warm", "female", "free"]
    },
    # 12. Rehaan - Smooth Youthful Romantic Male
    "hi-IN-RehaanNeural": {
        "name": "Rehaan (रेहान) — Youthful Romantic Tenor Male",
        "short_name": "Rehaan",
        "gender": "male",
        "locale": "en-IN",
        "language_label": "Indian Hinglish",
        "group": "Native Poetic Voices",
        "persona": "Smooth, passionate romantic shayari tenor with bright acoustic sheen and melodious flow",
        "rate_offset": -4,
        "pitch_offset": 8,
        "pitch_semitones": 3.8,
        "timbre_profile": "romantic_tenor",
        "waqfa_scale": 0.85,
        "poetic_score": 94,
        "is_poetic_pick": False,
        "is_clipchamp": True,
        "synthesis_voice_id": "en-IN-PrabhatNeural",
        "fallback_voice_id": "en-IN-PrabhatNeural",
        "tags": ["hinglish", "romantic", "smooth", "male", "free"]
    },
    # 13. Kunal - Calm Late-Night Mehfil Baritone
    "hi-IN-KunalNeural": {
        "name": "Kunal (कुणाल) — Late-Night Dastango Baritone Male",
        "short_name": "Kunal",
        "gender": "male",
        "locale": "hi-IN",
        "language_label": "Hindi",
        "group": "Native Poetic Voices",
        "persona": "Intimate close-mic late-night storytelling baritone with gravelly proximity warmth and meditative pacing",
        "rate_offset": -14,
        "pitch_offset": -6,
        "pitch_semitones": -2.8,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 1.10,
        "poetic_score": 94,
        "is_poetic_pick": False,
        "is_clipchamp": True,
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "tags": ["hindi", "storytelling", "intimate", "male", "free"]
    },
    # 14. Kavya - Gentle Lyrical Melodic Female
    "hi-IN-KavyaNeural": {
        "name": "Kavya (काव्या) — Airy Lyrical Soprano Female",
        "short_name": "Kavya",
        "gender": "female",
        "locale": "en-IN",
        "language_label": "Indian Hinglish",
        "group": "Native Poetic Voices",
        "persona": "Delicate, sweet, airy soprano recitation voice with silky breath air for romantic nazms",
        "rate_offset": -4,
        "pitch_offset": 8,
        "pitch_semitones": 4.2,
        "timbre_profile": "lyrical_soprano",
        "waqfa_scale": 0.85,
        "poetic_score": 94,
        "is_poetic_pick": False,
        "is_clipchamp": True,
        "synthesis_voice_id": "en-IN-NeerjaNeural",
        "fallback_voice_id": "en-IN-NeerjaNeural",
        "tags": ["hinglish", "lyrical", "nazm", "female", "free"]
    }
}

# Complete Sarvam AI Bulbul Speaker Catalog (Native Indian Models)
SARVAM_SPEAKERS: List[Dict[str, Any]] = [
    {
        "id": "sarvam_abhilash",
        "speaker": "abhilash",
        "name": "Abhilash (अभिलाष) — Darbari Baritone Male",
        "short_name": "Abhilash",
        "engine": "sarvam",
        "gender": "male",
        "locale": "hi-IN",
        "language_label": "Hindi / Urdu",
        "badge": "SARVAM AI • BULBUL V2",
        "persona": "Hyper-realistic deep Indian AI baritone with majestic chest resonance and authoritative gravity",
        "rate_offset": -12,
        "pitch_offset": -8,
        "pitch_semitones": -4.0,
        "timbre_profile": "baritone_heavy",
        "waqfa_scale": 1.15,
        "poetic_score": 95,
        "is_poetic_pick": True,
        "tags": ["sarvam", "mehfil", "deep", "male", "ai", "poetic_pick"]
    },
    {
        "id": "sarvam_karun",
        "speaker": "karun",
        "name": "Karun (करुण) — Warm Storyteller Male",
        "short_name": "Karun",
        "engine": "sarvam",
        "gender": "male",
        "locale": "hi-IN",
        "language_label": "Hindi / Urdu",
        "badge": "SARVAM AI • BULBUL V2",
        "persona": "Soulful, intimate late-night conversational Indian male voice with natural emotional cadence",
        "rate_offset": -10,
        "pitch_offset": -5,
        "pitch_semitones": -2.5,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 1.05,
        "poetic_score": 94,
        "is_poetic_pick": True,
        "tags": ["sarvam", "warm", "storytelling", "male", "ai", "poetic_pick"]
    },
    {
        "id": "sarvam_hitesh",
        "speaker": "hitesh",
        "name": "Hitesh (हितेश) — Resonant Baritone Male",
        "short_name": "Hitesh",
        "engine": "sarvam",
        "gender": "male",
        "locale": "hi-IN",
        "language_label": "Hindi / Urdu",
        "badge": "SARVAM AI • BULBUL V2",
        "persona": "Authoritative, booming baritone projection with dramatic pause command for powerful shers",
        "rate_offset": -12,
        "pitch_offset": -9,
        "pitch_semitones": -4.5,
        "timbre_profile": "baritone_heavy",
        "waqfa_scale": 1.15,
        "poetic_score": 93,
        "is_poetic_pick": True,
        "tags": ["sarvam", "baritone", "dramatic", "male", "ai", "poetic_pick"]
    },
    {
        "id": "sarvam_arvind",
        "speaker": "arvind",
        "name": "Arvind (अरविंद) — Classical Reciter Male",
        "short_name": "Arvind",
        "engine": "sarvam",
        "gender": "male",
        "locale": "hi-IN",
        "language_label": "Hindi / Urdu",
        "badge": "SARVAM AI • BULBUL V2",
        "persona": "Dignified classical orator voice suited for reflective, philosophical, and sufiana poetry",
        "rate_offset": -8,
        "pitch_offset": -2,
        "pitch_semitones": -1.0,
        "timbre_profile": "classical_orator",
        "waqfa_scale": 1.00,
        "poetic_score": 91,
        "is_poetic_pick": False,
        "tags": ["sarvam", "classical", "reflective", "male", "ai"]
    },
    {
        "id": "sarvam_anushka",
        "speaker": "anushka",
        "name": "Anushka (अनुष्का) — Soft Poetic Soprano Female",
        "short_name": "Anushka",
        "engine": "sarvam",
        "gender": "female",
        "locale": "hi-IN",
        "language_label": "Hindi / Urdu",
        "badge": "SARVAM AI • BULBUL V2",
        "persona": "Soft, delicate, expressive feminine model for airy poetry, sweet ghazals and romantic nazms",
        "rate_offset": -4,
        "pitch_offset": 7,
        "pitch_semitones": 3.5,
        "timbre_profile": "lyrical_soprano",
        "waqfa_scale": 0.88,
        "poetic_score": 94,
        "is_poetic_pick": True,
        "tags": ["sarvam", "delicate", "romantic", "female", "ai", "poetic_pick"]
    },
    {
        "id": "sarvam_manisha",
        "speaker": "manisha",
        "name": "Manisha (मनीषा) — Emotional Contralto Shayara",
        "short_name": "Manisha",
        "engine": "sarvam",
        "gender": "female",
        "locale": "hi-IN",
        "language_label": "Hindi / Urdu",
        "badge": "SARVAM AI • BULBUL V2",
        "persona": "Heartfelt, evocative feminine voice with heavy chest resonance that brings pain and longing to life",
        "rate_offset": -12,
        "pitch_offset": -8,
        "pitch_semitones": -4.0,
        "timbre_profile": "expressive_alto",
        "waqfa_scale": 1.12,
        "poetic_score": 93,
        "is_poetic_pick": True,
        "tags": ["sarvam", "emotional", "ghazal", "female", "ai", "poetic_pick"]
    },
    {
        "id": "sarvam_vidya",
        "speaker": "vidya",
        "name": "Vidya (विद्या) — Gentle Melodic Soprano Female",
        "short_name": "Vidya",
        "engine": "sarvam",
        "gender": "female",
        "locale": "hi-IN",
        "language_label": "Hindi / Urdu",
        "badge": "SARVAM AI • BULBUL V2",
        "persona": "Sweet, melodic voice with gentle lilt and delicate cadence for soothing romantic verses",
        "rate_offset": -4,
        "pitch_offset": 9,
        "pitch_semitones": 4.5,
        "timbre_profile": "lyrical_soprano",
        "waqfa_scale": 0.85,
        "poetic_score": 92,
        "is_poetic_pick": True,
        "tags": ["sarvam", "melodic", "soothing", "female", "ai", "poetic_pick"]
    },
    {
        "id": "sarvam_arya",
        "speaker": "arya",
        "name": "Arya (आर्या) — Lyrical Nazm Mezzo Female",
        "short_name": "Arya",
        "engine": "sarvam",
        "gender": "female",
        "locale": "hi-IN",
        "language_label": "Hindi / Urdu",
        "badge": "SARVAM AI • BULBUL V2",
        "persona": "Clear, youthful feminine voice for contemporary nazms, free verse, and conversational poetry",
        "rate_offset": -8,
        "pitch_offset": -2,
        "pitch_semitones": -1.0,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 0.95,
        "poetic_score": 92,
        "is_poetic_pick": True,
        "tags": ["sarvam", "youthful", "contemporary", "female", "ai", "poetic_pick"]
    }
]

# Legacy short-key alias mapping (Mapped strictly to Indian voices)
LEGACY_VOICE_ALIASES: Dict[str, str] = {
    "madhur": "hi-IN-MadhurNeural",
    "aarav": "en-IN-PrabhatNeural",
    "kunal": "hi-IN-MadhurNeural",
    "rehaan": "en-IN-PrabhatNeural",
    "salman": "ur-IN-SalmanNeural",
    "asad": "ur-PK-AsadNeural",
    "swara": "hi-IN-SwaraNeural",
    "ananya": "en-IN-NeerjaNeural",
    "kavya": "en-IN-NeerjaNeural",
    "gul": "ur-IN-GulNeural",
    "uzma": "ur-PK-UzmaNeural",
    "prabhat": "en-IN-PrabhatNeural",
    "neerja": "en-IN-NeerjaNeural",
    "andrew": "hi-IN-MadhurNeural",   # Safe fallback for legacy callers
    "brian": "ur-IN-SalmanNeural",
    "ava": "hi-IN-SwaraNeural",
    "emma": "en-IN-NeerjaNeural",
}

def normalize_voice_metadata(v: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalizes voice metadata for strict, standardized grouping:
    - gender: Strictly "Male" or "Female"
    - language: Strictly "Hindi", "Urdu", or "Hinglish"
    """
    # 1. Normalize Gender: Strictly "Male" or "Female"
    raw_gender = str(v.get("gender", "male")).strip().lower()
    gender = "Female" if raw_gender in ["female", "f", "woman"] else "Male"
    v["gender"] = gender

    # 2. Normalize Language: Strictly "Hindi", "Urdu", or "Hinglish"
    v_id = v.get("id", "")
    locale = v.get("locale", "")
    engine = v.get("engine", "")
    lang_label = str(v.get("language_label", "")).lower()

    if engine == "sarvam" or v_id.startswith("sarvam_"):
        language = "Hindi"
    elif locale.startswith("ur-") or "urdu" in lang_label:
        language = "Urdu"
    elif locale.startswith("en-") or "hinglish" in lang_label or v_id.startswith("en-IN-"):
        language = "Hinglish"
    elif v_id in ["hi-IN-AaravNeural", "hi-IN-AnanyaNeural", "hi-IN-RehaanNeural", "hi-IN-KavyaNeural"]:
        language = "Hinglish"
    elif locale.startswith("hi-") or "hindi" in lang_label or v_id.startswith("hi-IN-"):
        language = "Hindi"
    else:
        language = "Hindi"

    v["language"] = language
    v["language_label"] = language
    v["accent_tag"] = language
    return v

def get_language_label(locale: str) -> str:
    if locale == "ur-IN" or locale == "ur-PK":
        return "Urdu"
    if locale == "hi-IN":
        return "Hindi"
    if locale == "en-IN":
        return "Hinglish"
    return locale

def auto_tag_edge_voice(raw_voice: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Assigns poetic metadata and smart defaults to newly discovered Edge-TTS Indian voices.
    Returns None if voice is outside INDIAN_ALLOWED_LOCALES.
    """
    short_name = raw_voice.get("ShortName", "")
    gender = raw_voice.get("Gender", "Male").lower()
    locale = raw_voice.get("Locale", "")

    # Strict Indian filter
    if not any(locale.startswith(loc) for loc in INDIAN_ALLOWED_LOCALES):
        return None

    # Check curated metadata first
    if short_name in CURATED_POETIC_METADATA:
        curated = CURATED_POETIC_METADATA[short_name].copy()
        curated["id"] = short_name
        curated["synthesis_voice_id"] = short_name
        curated["engine"] = "edge_tts"
        curated["badge"] = "CLIPCHAMP • FREE"
        curated["is_clipchamp"] = True
        return curated

    display_title = short_name.split("-")[-1].replace("Neural", "")
    lang_label = get_language_label(locale)

    return {
        "id": short_name,
        "synthesis_voice_id": short_name,
        "name": f"{display_title} ({lang_label} {gender.capitalize()})",
        "short_name": display_title,
        "engine": "edge_tts",
        "gender": gender,
        "locale": locale,
        "language_label": lang_label,
        "group": "Discovered Indian Voices",
        "badge": "FREE • EDGE-TTS",
        "persona": f"Native neural {gender} voice for {lang_label} poetry recitations",
        "rate_offset": -14 if gender == "male" else -10,
        "pitch_offset": -6 if gender == "male" else 0,
        "pitch_semitones": -3.0 if gender == "male" else 0.0,
        "timbre_profile": "baritone_heavy" if gender == "male" else "expressive_soprano",
        "waqfa_scale": 1.10 if gender == "male" else 1.00,
        "poetic_score": 85,
        "is_poetic_pick": False,
        "is_clipchamp": False,
        "tags": [locale.split("-")[0], gender, "free", "discovered", "indian"]
    }

async def fetch_and_merge_voices() -> Dict[str, Any]:
    """
    Discovers all live Edge-TTS voices for target Indian locales (hi-IN, ur-IN, ur-PK, en-IN),
    strictly filtering out foreign/US voices, merges with Sarvam AI Bulbul catalog,
    and returns a clean, fully-indexed Indian-only poetic voice catalog.
    """
    catalog: List[Dict[str, Any]] = []

    # 1. Edge-TTS Discovery & Live Check with Retry
    all_edge_voices = []
    live_edge_dict = {}
    for attempt in range(3):
        try:
            all_edge_voices = await edge_tts.list_voices()
            if all_edge_voices:
                live_edge_dict = {v.get("ShortName"): v for v in all_edge_voices}
                break
        except Exception as e:
            if attempt < 2:
                await asyncio.sleep(0.4)
            else:
                print(f"⚠️ [VOICE REGISTRY]: Edge-TTS discovery notice: {e}. Using offline verified Indian registry.")

    processed_ids = set()

    # 2. Add Native Poetic Voices Lineup
    for v_id, meta in CURATED_POETIC_METADATA.items():
        entry = meta.copy()
        entry["id"] = v_id
        entry["engine"] = "edge_tts"
        entry["is_clipchamp"] = meta.get("is_clipchamp", True)
        entry["group"] = meta.get("group", "Native Poetic Voices")

        # Availability check
        if v_id in live_edge_dict:
            entry["is_live_edge"] = True
            entry["synthesis_voice_id"] = v_id
            entry["badge"] = "CLIPCHAMP • FREE"
        else:
            entry["is_live_edge"] = False
            entry["synthesis_voice_id"] = meta.get("synthesis_voice_id", meta.get("fallback_voice_id", "hi-IN-MadhurNeural"))
            entry["badge"] = "CLIPCHAMP • NEURAL"

        catalog.append(entry)
        processed_ids.add(v_id)

    # 3. Append any newly released Edge-TTS Indian voices
    for v in all_edge_voices:
        v_short = v.get("ShortName", "")
        if v_short not in processed_ids:
            tagged = auto_tag_edge_voice(v)
            if tagged:
                tagged["is_live_edge"] = True
                tagged["synthesis_voice_id"] = v_short
                catalog.append(tagged)
                processed_ids.add(v_short)

    # 4. Sarvam AI Catalog (Native Indian Models)
    for s in SARVAM_SPEAKERS:
        catalog.append(s.copy())

    # 5. Sort: Poetic picks at top, then highest poetic score
    catalog.sort(key=lambda x: (
        not x.get("is_poetic_pick", False),
        -x.get("poetic_score", 0),
        not x.get("is_clipchamp", False)
    ))

    # Ensure display_name, accent_tag, and normalized gender & language
    catalog = [normalize_voice_metadata(item) for item in catalog]
    for item in catalog:
        item["display_name"] = item.get("display_name") or item.get("name", item["id"])
        item["accent_tag"] = item.get("accent_tag") or item.get("language_label", item.get("locale", ""))

    # 6. Build indexed dictionary
    voices_dict = {v["id"]: v for v in catalog}
    for alias, full_id in LEGACY_VOICE_ALIASES.items():
        if full_id in voices_dict:
            voices_dict[alias] = voices_dict[full_id]

    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "last_updated": now_iso,
        "total_count": len(catalog),
        "voices": catalog,
        "voices_dict": voices_dict
    }

def load_voices_from_cache() -> Optional[Dict[str, Any]]:
    """Loads voices from data/voices_cache.json, purging any foreign/US models."""
    if not CACHE_FILE.exists():
        return None
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if "voices" in data:
                # Strictly purge non-Indian voices
                valid_voices = []
                for v in data["voices"]:
                    loc = v.get("locale", "")
                    eng = v.get("engine", "")
                    if eng == "sarvam" or any(loc.startswith(al) for al in INDIAN_ALLOWED_LOCALES):
                        v_id = v.get("id")
                        if v_id in CURATED_POETIC_METADATA:
                            cur = CURATED_POETIC_METADATA[v_id]
                            for field in ["pitch_semitones", "timbre_profile", "waqfa_scale", "pitch_offset", "rate_offset", "persona", "name"]:
                                if field in cur:
                                    v[field] = cur[field]
                        else:
                            for s in SARVAM_SPEAKERS:
                                if s.get("id") == v_id or s.get("speaker") == v_id:
                                    for field in ["pitch_semitones", "timbre_profile", "waqfa_scale", "pitch_offset", "rate_offset", "persona", "name"]:
                                        if field in s:
                                            v[field] = s[field]
                                    break

                        v["display_name"] = v.get("display_name") or v.get("name", v.get("id"))
                        v["accent_tag"] = v.get("accent_tag") or v.get("language_label", v.get("locale", ""))
                        valid_voices.append(normalize_voice_metadata(v))
                        
                data["voices"] = valid_voices
                data["total_count"] = len(valid_voices)

            v_dict = {v["id"]: v for v in data.get("voices", [])}
            for alias, full_id in LEGACY_VOICE_ALIASES.items():
                if full_id in v_dict:
                    v_dict[alias] = v_dict[full_id]
            data["voices_dict"] = v_dict
            return data
    except Exception as e:
        print(f"⚠️ Error reading voice cache: {e}")
        return None

def is_cache_stale(cache_data: Dict[str, Any], max_age_hours: int = 24) -> bool:
    """Checks whether the cache is older than max_age_hours."""
    if not cache_data or "last_updated" not in cache_data:
        return True
    try:
        last_dt = datetime.fromisoformat(cache_data["last_updated"])
        now_dt = datetime.now(timezone.utc)
        return (now_dt - last_dt) > timedelta(hours=max_age_hours)
    except Exception:
        return True

def save_voices_to_cache(data: Dict[str, Any]):
    """Persists Indian voice catalog to data/voices_cache.json."""
    try:
        serializable = {
            "last_updated": data["last_updated"],
            "total_count": data["total_count"],
            "voices": data["voices"]
        }
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(serializable, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"⚠️ Error writing voice cache: {e}")

# Global memory cache
_VOICE_REGISTRY_STATE: Optional[Dict[str, Any]] = None

async def get_all_voices(force_refresh: bool = False) -> Dict[str, Any]:
    """
    Main entry point: returns cached or freshly discovered Indian voice catalog.
    Refreshes automatically if older than 24 hours.
    """
    global _VOICE_REGISTRY_STATE

    if not force_refresh and _VOICE_REGISTRY_STATE and not is_cache_stale(_VOICE_REGISTRY_STATE):
        return _VOICE_REGISTRY_STATE

    cached = load_voices_from_cache()
    if not force_refresh and cached and not is_cache_stale(cached) and len(cached.get("voices", [])) > 5:
        _VOICE_REGISTRY_STATE = cached
        return cached

    # Need refresh
    refreshed = await fetch_and_merge_voices()
    save_voices_to_cache(refreshed)
    _VOICE_REGISTRY_STATE = refreshed
    return refreshed

async def refresh_voices_cache() -> Dict[str, Any]:
    """Forces an immediate background Indian voice discovery and cache update."""
    return await get_all_voices(force_refresh=True)

def resolve_voice_info(voice_id: str, voices_dict: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Resolves any voice ID or legacy alias into its full Indian voice metadata object.
    Defaults to Madhur (hi-IN-MadhurNeural).
    """
    actual_id = LEGACY_VOICE_ALIASES.get(voice_id, voice_id)

    if voices_dict and actual_id in voices_dict:
        return voices_dict[actual_id]
    if _VOICE_REGISTRY_STATE and "voices_dict" in _VOICE_REGISTRY_STATE and actual_id in _VOICE_REGISTRY_STATE["voices_dict"]:
        return _VOICE_REGISTRY_STATE["voices_dict"][actual_id]

    if actual_id in CURATED_POETIC_METADATA:
        c = CURATED_POETIC_METADATA[actual_id].copy()
        c["id"] = actual_id
        c["engine"] = "edge_tts"
        c["synthesis_voice_id"] = c.get("synthesis_voice_id", c.get("fallback_voice_id", actual_id))
        c["badge"] = "CLIPCHAMP • FREE" if c.get("is_clipchamp") else "FREE • EDGE-TTS"
        return normalize_voice_metadata(c)

    for s in SARVAM_SPEAKERS:
        if s["id"] == actual_id or s.get("speaker") == actual_id:
            return normalize_voice_metadata(s.copy())

    # Default fallback strictly to Madhur (Deep Hindi Mehfil Baritone)
    return normalize_voice_metadata(CURATED_POETIC_METADATA["hi-IN-MadhurNeural"].copy())

async def generate_voice_preview(
    voice_id: str,
    sarvam_api_key: Optional[str] = None
) -> Path:
    """
    Generates and caches a 3-second signature shayari line audition sample:
    "मेरी मुस्कान के पीछे भी, एक राज़ है..."
    at Clipchamp's Low pitch (-4Hz, 0.85x speed).
    """
    safe_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', voice_id)
    preview_file = PREVIEWS_DIR / f"{safe_name}.mp3"
    hyphen_variant = PREVIEWS_DIR / f"{safe_name.replace('_', '-')}.mp3"
    underscore_variant = PREVIEWS_DIR / f"{safe_name.replace('-', '_')}.mp3"

    for cand in [preview_file, hyphen_variant, underscore_variant]:
        if cand.exists() and cand.stat().st_size > 1000:
            return cand

    voice_meta = resolve_voice_info(voice_id)
    engine = voice_meta.get("engine", "edge_tts")
    locale = voice_meta.get("locale", "hi-IN")
    actual_voice = voice_meta.get("synthesis_voice_id", voice_meta.get("id", "hi-IN-MadhurNeural"))

    pitch_semitones = float(voice_meta.get("pitch_semitones", 0.0))
    pitch_offset = voice_meta.get("pitch_offset", 0)
    rate_offset = voice_meta.get("rate_offset", -10)
    timbre_profile = voice_meta.get("timbre_profile", "default")

    target_speed = max(0.65, min(1.25, 1.0 + (rate_offset / 100.0)))
    safe_rate_pct, safe_pitch_hz, dsp_stretch, dsp_pitch = clamp_neural_safe_zone(target_speed, pitch_semitones)

    if engine == "sarvam":
        effective_key = sarvam_api_key or os.environ.get("SARVAM_API_KEY", "")
        sarvam_success = False
        raw_seg = None

        if effective_key.strip():
            try:
                speaker = voice_meta.get("speaker", "abhilash")
                sarvam_p = max(-0.5, min(0.5, round(pitch_semitones / 12.0, 2)))
                payload = {
                    "inputs": [SIGNATURE_PREVIEW_LINE_HINDI],
                    "target_language_code": "hi-IN",
                    "speaker": speaker,
                    "pitch": sarvam_p,
                    "pace": round(target_speed, 2),
                    "loudness": 1.0,
                    "speech_sample_rate": 22050,
                    "enable_preprocessing": True,
                    "model": SARVAM_DEFAULT_MODEL
                }
                headers = {
                    "api-subscription-key": effective_key.strip(),
                    "Content-Type": "application/json"
                }
                res = requests.post(SARVAM_API_URL, json=payload, headers=headers, timeout=15)
                if res.status_code == 200:
                    data = res.json()
                    b64_audio = data.get("audios", [None])[0] or data.get("audio_content")
                    if b64_audio:
                        raw_seg = AudioSegment.from_file(io.BytesIO(base64.b64decode(b64_audio)))
                        sarvam_success = True
                else:
                    logger.warning(f"Sarvam preview API status {res.status_code}: {res.text}")
            except Exception as e:
                logger.warning(f"Sarvam preview API call failed: {e}")

        # If Sarvam key missing or API call failed, synthesize demo audition with matching Indian voice + distinct DSP timbre & semitones
        if not sarvam_success or raw_seg is None:
            gender = voice_meta.get("gender", "male")
            if gender == "female":
                fallback_voice = "hi-IN-SwaraNeural" if timbre_profile in ["lyrical_soprano", "expressive_soprano"] else "en-IN-NeerjaNeural"
            else:
                fallback_voice = "hi-IN-MadhurNeural" if timbre_profile == "baritone_heavy" else "en-IN-PrabhatNeural"

            text_to_speak = SIGNATURE_PREVIEW_LINE_HINDI if fallback_voice.startswith("hi-") else devanagari_to_roman_hinglish(SIGNATURE_PREVIEW_LINE_HINDI)
            rate_str = f"{safe_rate_pct:+d}%"
            pitch_str = f"{safe_pitch_hz:+d}Hz"
            audio_bytes = bytearray()
            try:
                comm = edge_tts.Communicate(text=text_to_speak, voice=fallback_voice, rate=rate_str, pitch=pitch_str)
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        audio_bytes.extend(chunk["data"])
            except Exception:
                pass

            if not audio_bytes:
                comm = edge_tts.Communicate(text=text_to_speak, voice=fallback_voice)
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        audio_bytes.extend(chunk["data"])

            raw_seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format="mp3")
            # Apply distinct physical timbre formant and semitone shift to differentiate from base
            raw_seg = apply_dsp_pitch_and_time(
                raw_seg,
                stretch_ratio=dsp_stretch,
                pitch_scale=dsp_pitch,
                timbre_profile=timbre_profile
            )
    else:
        # Edge-TTS
        if locale.startswith("ur-") or actual_voice.startswith("ur-"):
            text_to_speak = devanagari_to_urdu_script(SIGNATURE_PREVIEW_LINE_HINDI)
        elif locale.startswith("en-IN") or actual_voice.startswith("en-IN"):
            text_to_speak = devanagari_to_roman_hinglish(SIGNATURE_PREVIEW_LINE_HINDI)
        else:
            text_to_speak = SIGNATURE_PREVIEW_LINE_HINDI

        rate_str = f"{safe_rate_pct:+d}%"
        pitch_str = f"{safe_pitch_hz:+d}Hz"

        audio_bytes = bytearray()
        try:
            comm = edge_tts.Communicate(
                text=text_to_speak,
                voice=actual_voice,
                rate=rate_str,
                pitch=pitch_str
            )
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    audio_bytes.extend(chunk["data"])
        except Exception:
            pass

        if not audio_bytes:
            comm = edge_tts.Communicate(text=text_to_speak, voice=actual_voice)
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    audio_bytes.extend(chunk["data"])

        if not audio_bytes:
            raise RuntimeError(f"Edge-TTS preview returned empty audio for {actual_voice}")

        raw_seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format="mp3")
        # Apply distinct musical semitones, rate stretch, and physical vocal tract formant EQ
        raw_seg = apply_dsp_pitch_and_time(
            raw_seg,
            stretch_ratio=dsp_stretch,
            pitch_scale=dsp_pitch,
            timbre_profile=timbre_profile
        )

    processed = raw_seg.set_frame_rate(44100)
    mastered = processed.fade_in(50).fade_out(150)

    mastered.export(str(preview_file), format="mp3", bitrate="192k")
    try:
        if "_" in safe_name:
            shutil.copyfile(str(preview_file), str(hyphen_variant))
        elif "-" in safe_name:
            shutil.copyfile(str(preview_file), str(underscore_variant))
    except Exception:
        pass

    return preview_file
