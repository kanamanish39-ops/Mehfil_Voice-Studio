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

from backend.config import BASE_DIR, DATA_DIR, setup_ffmpeg
from backend.processor import devanagari_to_urdu_script, devanagari_to_roman_hinglish
from backend.poetic_prosody import clamp_neural_safe_zone
from backend.crikk_voices import resolve_crikk_personas
from backend.emotion_engine import get_emotion_sample_line, compute_emotion_prosody, find_emotion_clone_clip

# Ensure ffmpeg
setup_ffmpeg()

# Storage Paths
PREVIEWS_DIR = DATA_DIR / "previews"
CACHE_FILE = DATA_DIR / "voices_cache.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)

# Signature line used for instant voice previews
SIGNATURE_PREVIEW_LINE_HINDI = "मेरी मुस्कान के पीछे भी, एक राज़ है..."

# Strict Indian Locales Allowed (Purging all foreign/US models; hi-IN, ur-IN, ur-PK, en-IN)
INDIAN_ALLOWED_LOCALES = {"hi-IN", "ur-IN", "ur-PK", "en-IN"}

_VOICE_CATALOG_SCHEMA_VERSION = 2

def _build_male_curated_personas() -> Dict[str, Dict[str, Any]]:
    from backend.poetry_voice_trainer import get_male_personas
    from backend.voice_cloner import get_dhruv_clone_worker_status

    clone_stat = get_dhruv_clone_worker_status()
    out: Dict[str, Dict[str, Any]] = {}
    for p in get_male_personas():
        item = dict(p)
        if item.get("id") == "dhruv_cloned":
            item["worker_status"] = clone_stat["status"]
            item["worker_online"] = clone_stat["online"]
            item["worker_backend"] = clone_stat["backend"]
            item["worker_message"] = clone_stat["message"]
            item["badge"] = "CLONE WORKER • ONLINE" if clone_stat["online"] else "CLONE WORKER • OFFLINE"
        out[item["id"]] = item
    return out


# Curated Native Poetic Voice Roster (5 Distinct Male Personas + Curated Female & Local Models)
CURATED_POETIC_METADATA: Dict[str, Dict[str, Any]] = {
    **_build_male_curated_personas(),
}

# Legacy direct entries (resolvable explicitly via resolve_voice_info without creating duplicate cards)
_LEGACY_DIRECT_METADATA: Dict[str, Dict[str, Any]] = {
    "jay-poetic-ai": {
        "id": "jay-poetic-ai",
        "name": "Jay (जय) — Dilli-Awadhi Shayar",
        "short_name": "Jay",
        "display_name": "Jay (जय) — Dilli-Awadhi Shayar",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi"],
        "group": "Legacy Poetic Voices",
        "persona": "Dilli-Awadhi Hindustani Shayar with warm 160Hz chest resonance (-7%, -4Hz) & spoken schwa deletion",
        "engine": "Jay Self-Learning",
        "timbre": "Dilli-Awadhi Chest Resonance",
        "timbre_profile": "poetic_tenor",
        "rate_offset": -7,
        "pitch_offset": -4,
        "base_rate": -7,
        "base_pitch": -4,
        "pitch_semitones": -2.0,
        "waqfa_scale": 1.00,
        "compiler": "hi_in_jay",
        "poetic_score": 96,
        "is_poetic_pick": False,
        "preferred_actors": ["hi-IN-ArjunNeural", "hi-IN-KunalNeural"],
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "fallback_voice_id": None,
        "badge": "DILLI-AWADHI • LEGACY",
        "tags": ["jay", "dilli", "awadhi", "hindi", "male"]
    },
}

# Add Female & Local GPU Poetic Voices into CURATED_POETIC_METADATA cleanly
CURATED_POETIC_METADATA.update({
    # 6. Swara - Pure Sahityik Hindi Kavita (Zero DSP)
    "hi-IN-SwaraNeural": {
        "name": "Swara (स्वरा) — Pure Sahityik Hindi Kavita",
        "short_name": "Swara",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi"],
        "group": "Native Poetic Voices",
        "persona": "Crystal-clear pure Sahityik Hindi Kavita soprano (0% rate, 0Hz, zero DSP coloration)",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "expressive_soprano",
        "waqfa_scale": 1.00,
        "compiler": "hi_in_sahityik",
        "poetic_score": 98,
        "is_poetic_pick": True,
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "tags": ["hindi", "kavita", "expressive", "female", "free", "poetic_pick"]
    },
    # 7. Meera - Soft Soulful Late-Night Poetess (190Hz velvet chest warmth)
    "meera-classical": {
        "name": "Meera (मीरा) — Soulful Late-Night Poetess",
        "short_name": "Meera",
        "display_name": "Meera (मीरा) — Soulful Late-Night Poetess",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi"],
        "group": "Native Poetic Voices",
        "persona": "Soft, soulful late-night poetess with velvet 190Hz warmth (-6% rate, -3Hz) & contemplative pauses",
        "rate_offset": -6,
        "pitch_offset": -3,
        "base_rate": -6,
        "base_pitch": -3,
        "pitch_semitones": -1.5,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 1.12,
        "compiler": "hi_in_sahityik",
        "poetic_score": 97,
        "is_poetic_pick": True,
        "preferred_actors": ["hi-IN-KavyaNeural", "hi-IN-AartiNeural", "hi-IN-SwaraNeural"],
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "tags": ["meera", "hindi", "soulful", "late_night", "female", "poetic_pick"]
    },
    # 8. Gul - Classical Fasih Urdu Ghazal (Lucknow Adaa)
    "ur-IN-GulNeural": {
        "name": "Gul (गुल) — Classical Fasih Urdu",
        "short_name": "Gul",
        "gender": "female",
        "locale": "ur-IN",
        "language": "Urdu",
        "language_label": "Urdu",
        "languages": ["urdu"],
        "group": "Native Poetic Voices",
        "persona": "Classical Fasih Urdu ghazal voice routed through Perso-Arabic script bridge (0% rate, +1Hz)",
        "rate_offset": 0,
        "pitch_offset": 1,
        "base_rate": 0,
        "base_pitch": 1,
        "pitch_semitones": 0.5,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 1.02,
        "compiler": "ur_script",
        "poetic_score": 97,
        "is_poetic_pick": True,
        "synthesis_voice_id": "ur-IN-GulNeural",
        "fallback_voice_id": "ur-IN-GulNeural",
        "tags": ["urdu", "graceful", "nazm", "female", "free", "poetic_pick"]
    },
    # 9. Uzma - Contemplative Midnight Urdu Ghazal
    "ur-PK-UzmaNeural": {
        "name": "Uzma (उज़मा) — Midnight Contralto Urdu",
        "short_name": "Uzma",
        "gender": "female",
        "locale": "ur-PK",
        "language": "Urdu",
        "language_label": "Urdu",
        "languages": ["urdu"],
        "group": "Native Poetic Voices",
        "persona": "Soulful midnight Urdu ghazal contralto routed through Perso-Arabic script bridge (-4% rate, -2Hz)",
        "rate_offset": -4,
        "pitch_offset": -2,
        "base_rate": -4,
        "base_pitch": -2,
        "pitch_semitones": -1.0,
        "timbre_profile": "expressive_alto",
        "waqfa_scale": 1.10,
        "compiler": "ur_script",
        "poetic_score": 96,
        "is_poetic_pick": True,
        "synthesis_voice_id": "ur-PK-UzmaNeural",
        "fallback_voice_id": "ur-PK-UzmaNeural",
        "tags": ["urdu", "midnight", "soulful", "female", "free", "poetic_pick"]
    },
    # 10. Ananya - Expressive Modern Hinglish Female (backed by live en-IN-NeerjaExpressiveNeural)
    "en-IN-AnanyaNeural": {
        "name": "Ananya (अनन्या) — Expressive Urban Hinglish",
        "short_name": "Ananya",
        "display_name": "Ananya (अनन्या) — Expressive Urban Hinglish",
        "gender": "female",
        "locale": "en-IN",
        "language": "Hinglish",
        "language_label": "Hinglish",
        "languages": ["hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Bright modern Hinglish narrator (+2% rate, +2Hz) on Expressive neural actor + Indian Romanizer",
        "rate_offset": 2,
        "pitch_offset": 2,
        "base_rate": 2,
        "base_pitch": 2,
        "pitch_semitones": 1.0,
        "timbre_profile": "lyrical_soprano",
        "waqfa_scale": 0.96,
        "compiler": "en_in_roman",
        "poetic_score": 95,
        "is_poetic_pick": False,
        "preferred_actors": ["en-IN-AnanyaNeural", "en-IN-NeerjaExpressiveNeural"],
        "synthesis_voice_id": "en-IN-NeerjaExpressiveNeural",
        "fallback_voice_id": "en-IN-NeerjaExpressiveNeural",
        "tags": ["ananya", "hinglish", "expressive", "female", "free"]
    },
    # 11. Neerja - Warm Reflective Indian English / Hinglish Narrator
    "en-IN-NeerjaNeural": {
        "name": "Neerja (नीरजा) — Warm Hinglish Narrator",
        "short_name": "Neerja",
        "gender": "female",
        "locale": "en-IN",
        "language": "Hinglish",
        "language_label": "Hinglish",
        "languages": ["hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Soft, empathetic storytelling female Hinglish narrator (-2% rate, -1Hz) + Indian Romanizer",
        "rate_offset": -2,
        "pitch_offset": -1,
        "base_rate": -2,
        "base_pitch": -1,
        "pitch_semitones": -0.5,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 1.04,
        "compiler": "en_in_roman",
        "poetic_score": 94,
        "is_poetic_pick": False,
        "synthesis_voice_id": "en-IN-NeerjaNeural",
        "fallback_voice_id": "en-IN-NeerjaNeural",
        "tags": ["hinglish", "soft", "warm", "female", "free"]
    },

    # --- LOCAL MULTILINGUAL INDIAN GPU VOICES (VEENA 24kHz & SVARA RASA) ---
    "veena-agastya": {
        "name": "Agastya (अगस्त्य) — Veena Urdu/Hindi",
        "short_name": "Agastya",
        "display_name": "Agastya (अगस्त्य) — Veena Urdu/Hindi",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Urdu / Hindi / Hinglish",
        "languages": ["hindi", "urdu", "hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Fluent conversational Urdu & Hindi voiceover narrator — authentic Nuqta sounds, izafat cadence & bilingual flow",
        "engine": "local_veena",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 1.00,
        "compiler": "indic_veena",
        "poetic_score": 99,
        "is_poetic_pick": True,
        "synthesis_voice_id": "agastya",
        "fallback_voice_id": "ur-IN-SalmanNeural",
        "badge": "LOCAL GPU • VEENA 24K",
        "tags": ["veena", "agastya", "hindi", "urdu", "hinglish", "multilingual", "local", "male", "poetic_pick"]
    },
    "veena-kavya": {
        "name": "Kavya (काव्या) — Urdu/Hindi Poetic (24K)",
        "short_name": "Kavya",
        "display_name": "Kavya (काव्या) — Urdu/Hindi Poetic (24K)",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Urdu / Hindi / Hinglish",
        "languages": ["hindi", "urdu", "hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Fluent conversational Urdu & Hindi poetess — gentle L1 timbre lock, crisp Nuqta sounds & soulful shayari cadence",
        "engine": "local_veena",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.5,
        "timbre_profile": "expressive_soprano",
        "waqfa_scale": 1.00,
        "compiler": "indic_veena",
        "poetic_score": 98,
        "is_poetic_pick": True,
        "synthesis_voice_id": "kavya",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "badge": "LOCAL GPU • 24K NEURAL",
        "tags": ["veena", "kavya", "hindi", "urdu", "hinglish", "multilingual", "local", "female", "poetic_pick"]
    },
    "veena-maitri": {
        "name": "Maitri (मैत्री) — Veena Soft Poetic",
        "short_name": "Maitri",
        "display_name": "Maitri (मैत्री) — Veena Soft Poetic",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi / Hinglish",
        "languages": ["hindi", "hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Local GPU Veena 24kHz gentle Indian female voice — delicate, intimate late-night Hinglish & Hindi",
        "engine": "local_veena",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.5,
        "timbre_profile": "lyrical_soprano",
        "waqfa_scale": 1.04,
        "compiler": "indic_veena",
        "poetic_score": 96,
        "is_poetic_pick": True,
        "synthesis_voice_id": "maitri",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "badge": "LOCAL GPU • VEENA 24K",
        "tags": ["veena", "maitri", "hindi", "hinglish", "multilingual", "local", "female", "poetic_pick"]
    },
    "veena-vinaya": {
        "name": "Vinaya (विनया) — Veena Warm Mature",
        "short_name": "Vinaya",
        "display_name": "Vinaya (विनया) — Veena Warm Mature",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi / Hinglish",
        "languages": ["hindi", "hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Local GPU Veena 24kHz grounded contralto narrator — reflective depth for literary Hindi & Hinglish",
        "engine": "local_veena",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": -0.5,
        "timbre_profile": "expressive_alto",
        "waqfa_scale": 1.06,
        "compiler": "indic_veena",
        "poetic_score": 95,
        "is_poetic_pick": True,
        "synthesis_voice_id": "vinaya",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "badge": "LOCAL GPU • VEENA 24K",
        "tags": ["veena", "vinaya", "hindi", "hinglish", "multilingual", "local", "female", "poetic_pick"]
    },
    "svara-hi-male": {
        "name": "Svara Hindi (Male) — RASA Expressive",
        "short_name": "Svara Hindi M",
        "display_name": "Svara Hindi (Male) — RASA Expressive",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi / Hinglish",
        "languages": ["hindi", "hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Local GPU Svara-TTS v1 Hindi Male with native RASA <sad>/<whispering>/<happy>/<anger> expression",
        "engine": "local_svara",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": -0.5,
        "timbre_profile": "baritone_heavy",
        "waqfa_scale": 1.02,
        "compiler": "indic_svara",
        "poetic_score": 98,
        "is_poetic_pick": True,
        "synthesis_voice_id": "Hindi (Male)",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "badge": "LOCAL GPU • SVARA RASA",
        "tags": ["svara", "hindi", "rasa", "emotion", "multilingual", "local", "male", "poetic_pick"]
    },
    "svara-hi-female": {
        "name": "Svara Hindi (Female) — RASA Expressive",
        "short_name": "Svara Hindi F",
        "display_name": "Svara Hindi (Female) — RASA Expressive",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi / Hinglish",
        "languages": ["hindi", "hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Local GPU Svara-TTS v1 Hindi Female with native RASA poetic emotion tags",
        "engine": "local_svara",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "expressive_soprano",
        "waqfa_scale": 1.00,
        "compiler": "indic_svara",
        "poetic_score": 97,
        "is_poetic_pick": True,
        "synthesis_voice_id": "Hindi (Female)",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "badge": "LOCAL GPU • SVARA RASA",
        "tags": ["svara", "hindi", "rasa", "emotion", "multilingual", "local", "female", "poetic_pick"]
    },
    "svara-en-in-male": {
        "name": "Svara Hinglish (Male) — Indian Bilingual",
        "short_name": "Svara Hinglish M",
        "display_name": "Svara Hinglish (Male) — Indian Bilingual",
        "gender": "male",
        "locale": "en-IN",
        "language": "Hinglish",
        "language_label": "Hinglish / Hindi",
        "languages": ["hinglish", "hindi"],
        "group": "Native Poetic Voices",
        "persona": "Local GPU Svara-TTS v1 Indian-English/Hindi bilingual male narrator with SPICOR + RASA prosody",
        "engine": "local_svara",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "classical_orator",
        "waqfa_scale": 0.98,
        "compiler": "indic_svara",
        "poetic_score": 96,
        "is_poetic_pick": True,
        "synthesis_voice_id": "English (Indian) (Male)",
        "fallback_voice_id": "en-IN-PrabhatNeural",
        "badge": "LOCAL GPU • SVARA RASA",
        "tags": ["svara", "hinglish", "indian english", "multilingual", "local", "male", "poetic_pick"]
    },
    "svara-en-in-female": {
        "name": "Svara Hinglish (Female) — Indian Bilingual",
        "short_name": "Svara Hinglish F",
        "display_name": "Svara Hinglish (Female) — Indian Bilingual",
        "gender": "female",
        "locale": "en-IN",
        "language": "Hinglish",
        "language_label": "Hinglish / Hindi",
        "languages": ["hinglish", "hindi"],
        "group": "Native Poetic Voices",
        "persona": "Local GPU Svara-TTS v1 Indian-English/Hindi bilingual female narrator with SPICOR + RASA prosody",
        "engine": "local_svara",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 0.98,
        "compiler": "indic_svara",
        "poetic_score": 95,
        "is_poetic_pick": True,
        "synthesis_voice_id": "English (Indian) (Female)",
        "fallback_voice_id": "en-IN-NeerjaExpressiveNeural",
        "badge": "LOCAL GPU • SVARA RASA",
        "tags": ["svara", "hinglish", "indian english", "multilingual", "local", "female", "poetic_pick"]
    }
})

_LOCAL_INDIC_CLOUD_FALLBACKS: Dict[str, Dict[str, str]] = {
    "veena-agastya": {
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "locale": "ur-IN",
        "language": "Urdu",
        "compiler": "ur_script",
        "badge": "CLOUD NEURAL • AGASTYA URDU/HINDI",
    },
    "veena-kavya": {
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "locale": "hi-IN",
        "language": "Hindi",
        "compiler": "hi_in_sahityik",
        "badge": "CLOUD NEURAL • KAVYA STYLE",
    },
    "veena-maitri": {
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "locale": "hi-IN",
        "language": "Hindi",
        "compiler": "hi_in_sahityik",
        "badge": "CLOUD NEURAL • MAITRI STYLE",
    },
    "veena-vinaya": {
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "locale": "hi-IN",
        "language": "Hindi",
        "compiler": "hi_in_sahityik",
        "badge": "CLOUD NEURAL • VINAYA STYLE",
    },
    "svara-hi-male": {
        "synthesis_voice_id": "ur-PK-AsadNeural",
        "locale": "ur-PK",
        "language": "Urdu",
        "compiler": "ur_script",
        "badge": "CLOUD NEURAL • SVARA BARITONE",
    },
    "svara-hi-female": {
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "locale": "hi-IN",
        "language": "Hindi",
        "compiler": "hi_in_sahityik",
        "badge": "CLOUD NEURAL • SVARA HI F",
    },
    "svara-en-in-male": {
        "synthesis_voice_id": "en-IN-PrabhatNeural",
        "locale": "en-IN",
        "language": "Hinglish",
        "compiler": "en_in_roman",
        "badge": "CLOUD NEURAL • SVARA EN-IN M",
    },
    "svara-en-in-female": {
        "synthesis_voice_id": "en-IN-NeerjaExpressiveNeural",
        "locale": "en-IN",
        "language": "Hinglish",
        "compiler": "en_in_roman",
        "badge": "CLOUD NEURAL • SVARA EN-IN F",
    },
}


def resolve_local_indic_cloud_fallback(voice_info: Dict[str, Any], script_text: str = "") -> Dict[str, Any]:
    """
    Maps a Local GPU Veena/Svara persona to a script-matched live Cloud Edge-TTS voice
    when GPU runtime is absent, logging the exact routing reason rather than collapsing
    all male actors silently into Madhur.
    """
    vid = str(voice_info.get("id") or "").strip()
    mapped = _LOCAL_INDIC_CLOUD_FALLBACKS.get(vid)
    if not mapped:
        gender = str(voice_info.get("gender") or "female").lower()
        locale = str(voice_info.get("locale") or "hi-IN")
        has_urdu = bool(re.search(r"[\u0600-\u06FF]", script_text or ""))
        if locale == "en-IN":
            actor = "en-IN-PrabhatNeural" if gender == "male" else "en-IN-NeerjaExpressiveNeural"
            mapped = {"synthesis_voice_id": actor, "locale": "en-IN", "language": "Hinglish", "compiler": "en_in_roman", "badge": "CLOUD NEURAL"}
        elif gender == "male" and (locale.startswith("ur") or has_urdu):
            mapped = {"synthesis_voice_id": "ur-IN-SalmanNeural", "locale": "ur-IN", "language": "Urdu", "compiler": "ur_script", "badge": "CLOUD NEURAL"}
        elif gender == "male":
            mapped = {"synthesis_voice_id": "ur-PK-AsadNeural", "locale": "ur-PK", "language": "Urdu", "compiler": "ur_script", "badge": "CLOUD NEURAL"}
        else:
            mapped = {"synthesis_voice_id": "hi-IN-SwaraNeural", "locale": "hi-IN", "language": "Hindi", "compiler": "hi_in_sahityik", "badge": "CLOUD NEURAL"}

    logger.warning(
        "[TTS-CLOUD-FALLBACK] Local Indic GPU runtime absent for '%s' -> script-matched live actor '%s' (%s)",
        vid or voice_info.get("synthesis_voice_id"),
        mapped["synthesis_voice_id"],
        mapped["locale"],
    )
    fallback = dict(voice_info)
    fallback["engine"] = "edge_tts"
    fallback["use_xtts"] = False
    fallback["synthesis_voice_id"] = mapped["synthesis_voice_id"]
    fallback["fallback_voice_id"] = mapped["synthesis_voice_id"]
    fallback["locale"] = mapped["locale"]
    fallback["language"] = mapped["language"]
    fallback["compiler"] = mapped["compiler"]
    fallback["badge"] = mapped["badge"]
    fallback["is_cloud_fallback"] = True
    return fallback


# Raw/redundant male & regional IDs hidden from duplicate card rendering while staying resolvable via LEGACY_VOICE_ALIASES
REMOVED_TWIN_IDS = {
    "hi-IN-MadhurNeural",
    "ur-IN-SalmanNeural",
    "ur-PK-AsadNeural",
    "en-IN-PrabhatNeural",
    "en-IN-AaravNeural",
    "dhruv",
    "dhruv-indian-narrator",
    "dhruv-narrator",
    "kabir-dramatic",
    "kabir-dramatic-narrator",
    "jay-poetic-ai",
    "en-IN-NeerjaExpressiveNeural",
    "mr-IN-ManoharNeural",
    "mr-IN-AarohiNeural",
}

# Legacy & Persona Short-Key Alias Mapping
LEGACY_VOICE_ALIASES: Dict[str, str] = {
    "hi-IN-MadhurNeural": "pandit_madhur",
    "madhur": "pandit_madhur",
    "pandit_madhur": "pandit_madhur",
    "ur-IN-SalmanNeural": "ustad_salman",
    "salman": "ustad_salman",
    "ustad_salman": "ustad_salman",
    "ur-PK-AsadNeural": "mirza_asad",
    "asad": "mirza_asad",
    "mirza_asad": "mirza_asad",
    "kabir-dramatic-narrator": "mirza_asad",
    "kabir-dramatic": "mirza_asad",
    "en-IN-PrabhatNeural": "kabir_mehfil",
    "kabir": "kabir_mehfil",
    "kabir_mehfil": "kabir_mehfil",
    "rohan": "kabir_mehfil",
    "prabhat": "kabir_mehfil",
    "aarav": "kabir_mehfil",
    "en-IN-AaravNeural": "kabir_mehfil",
    "hi-IN-AaravNeural": "kabir_mehfil",
    "dhruv": "dhruv_cloned",
    "dhruv-narrator": "dhruv_cloned",
    "dhruv-indian-narrator": "dhruv_cloned",
    "dhruv_cloned": "dhruv_cloned",
    "meera": "meera-classical",
    "kavya": "meera-classical",
    "hi-IN-KavyaNeural": "meera-classical",
    "hi-IN-AartiNeural": "meera-classical",
    "ananya": "en-IN-AnanyaNeural",
    "hi-IN-AnanyaNeural": "en-IN-AnanyaNeural",
    "en-IN-NeerjaExpressiveNeural": "en-IN-AnanyaNeural",
    "swara": "hi-IN-SwaraNeural",
    "gul": "ur-IN-GulNeural",
    "uzma": "ur-PK-UzmaNeural",
    "neerja": "en-IN-NeerjaNeural",
    "arjun": "arjun-clipchamp",
    "hi-IN-ArjunNeural": "arjun-clipchamp",
    "en-IN-ArjunNeural": "arjun-clipchamp",
    "vikram": "mirza_asad",
    "rehaan": "mirza_asad",
    "kunal": "jay-poetic-ai",
    "agastya": "veena-agastya",
    "maitri": "veena-maitri",
    "vinaya": "veena-vinaya",
}

def _azure_arjun_metadata() -> Dict[str, Any]:
    return {
        "id": "arjun-clipchamp",
        "voice_id": "arjun-clipchamp",
        "slug": "arjun",
        "name": "Arjun (अर्जुन) — Clipchamp Neural",
        "short_name": "Arjun",
        "display_name": "Arjun (अर्जुन) — Clipchamp Azure Neural",
        "gender": "Male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Microsoft Clipchamp / Azure AI Speech Arjun (hi-IN-ArjunNeural) — warm, conversational, measured Indian male narrator",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "storyteller_warm",
        "waqfa_scale": 1.0,
        "compiler": "hi_in_sahityik",
        "poetic_score": 99,
        "is_poetic_pick": True,
        "engine": "azure_speech",
        "synthesis_voice_id": "hi-IN-ArjunNeural",
        "fallback_voice_id": "hi-IN-ArjunNeural",
        "badge": "CLIPCHAMP • AZURE NEURAL",
        "tags": ["arjun", "clipchamp", "azure", "hindi", "hinglish", "male", "poetic_pick"],
    }


def _is_azure_configured() -> bool:
    key = (os.environ.get("AZURE_SPEECH_KEY") or os.environ.get("SPEECH_KEY") or "").strip()
    region = (os.environ.get("AZURE_SPEECH_REGION") or os.environ.get("SPEECH_REGION") or "").strip()
    return bool(key and region)


def normalize_voice_metadata(v: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalizes voice metadata for strict, standardized grouping:
    - gender: Strictly "Male" or "Female"
    - language: Primary bucket ("Hindi", "Urdu", or "Hinglish") while preserving multi-language tags
    """
    raw_gender = str(v.get("gender", "male")).strip().lower()
    gender = "Female" if raw_gender in ["female", "f", "woman"] else "Male"
    v["gender"] = gender

    v_id = str(v.get("id", "")).strip()
    locale = str(v.get("locale", "")).strip().lower()
    raw_lang = str(v.get("language", "")).strip()
    lang_label = str(v.get("language_label", "")).lower()
    v.pop("signature_accent", None)
    v.pop("accent_tag", None)

    if v_id == "jay-poetic-ai":
        v["gender"] = "Male"
        v["language"] = "Hindi"
        v["language_label"] = "Hindi"
        v["languages"] = ["hindi"]
        v["engine"] = "Jay Self-Learning"
        return v

    if raw_lang in ("Hindi", "Urdu", "Hinglish"):
        language = raw_lang
    elif locale.startswith("ur-") or "urdu" in lang_label:
        language = "Urdu"
    elif locale.startswith("en-") or "hinglish" in lang_label or v_id.startswith("en-IN-"):
        language = "Hinglish"
    else:
        language = "Hindi"

    v["language"] = language
    if not v.get("language_label"):
        v["language_label"] = language

    existing_langs = [
        str(x).strip().lower()
        for x in (v.get("languages") or [])
        if str(x).strip().lower() in {"hindi", "urdu", "hinglish"}
    ]
    v["languages"] = list(dict.fromkeys(existing_langs)) if existing_langs else [language.lower()]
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
        curated["badge"] = "FREE • EDGE-TTS"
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
        "rate_offset": -2 if gender == "male" else 0,
        "pitch_offset": -1 if gender == "male" else 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "baritone_heavy" if gender == "male" else "expressive_soprano",
        "waqfa_scale": 1.08 if gender == "male" else 1.00,
        "poetic_score": 85,
        "is_poetic_pick": False,
        "tags": [locale.split("-")[0], gender, "free", "discovered", "indian"]
    }

async def fetch_and_merge_voices() -> Dict[str, Any]:
    """
    Discovers all live Edge-TTS voices for target Indian locales (hi-IN, ur-IN, ur-PK, en-IN),
    strictly filtering out foreign/US voices, merges with Crikk-style Indian storytelling personas,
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

    live_indian_names = sorted(
        k for k in live_edge_dict.keys()
        if any(str(live_edge_dict[k].get("Locale", "")).startswith(loc) for loc in INDIAN_ALLOWED_LOCALES)
    )
    if live_indian_names:
        print(f"🎙️ [LIVE EDGE-TTS ACTORS] {live_indian_names}")

    processed_ids = set()

    # 1. Add Cloned Reference Voices (backend/voices/) including *dhruv* / *druv* -> dhruv-indian-narrator
    try:
        from backend.voice_cloner import scan_and_condition_voices
        cloned_voices = scan_and_condition_voices(force_refresh=True)
        for cv_id, cv_meta in cloned_voices.items():
            if cv_id not in processed_ids:
                catalog.append(cv_meta.copy())
                processed_ids.add(cv_id)
    except Exception as e:
        print(f"⚠️ [VOICE REGISTRY] Cloned voices scan notice: {e}")

    try:
        from backend.local_indic_tts import is_local_indic_tts_available
        local_indic_ready = is_local_indic_tts_available()
    except Exception:
        local_indic_ready = False

    # 2. Add Curated Poetic Voices Lineup (5 Distinct Male Personas + Female & Local GPU Voices)
    for v_id, meta in CURATED_POETIC_METADATA.items():
        entry = meta.copy()
        entry["id"] = v_id
        entry["group"] = meta.get("group", "Native Poetic Voices")

        preferred = [a for a in (meta.get("preferred_actors") or []) if a in live_edge_dict]
        eng_declared = str(meta.get("engine") or "edge_tts")
        if eng_declared in ("local_veena", "local_svara"):
            entry["engine"] = eng_declared
            entry["is_live_edge"] = not local_indic_ready
            entry["local_runtime_available"] = local_indic_ready
            entry["synthesis_voice_id"] = meta["synthesis_voice_id"]
            if local_indic_ready:
                entry["badge"] = meta.get("badge", "LOCAL GPU")
            else:
                entry["badge"] = _LOCAL_INDIC_CLOUD_FALLBACKS.get(v_id, {}).get("badge", "CLOUD NEURAL • FALLBACK")
        elif eng_declared == "XTTS-v2-Clone" or meta.get("is_cloned"):
            from backend.voice_cloner import get_dhruv_clone_worker_status
            dw_stat = get_dhruv_clone_worker_status()
            entry["engine"] = "XTTS-v2-Clone"
            entry["use_xtts"] = True
            entry["is_cloned"] = True
            entry["is_live_edge"] = False
            entry["synthesis_voice_id"] = "XTTS-v2-Clone"
            entry["fallback_voice_id"] = None
            entry["worker_status"] = dw_stat["status"]
            entry["worker_online"] = dw_stat["online"]
            entry["worker_backend"] = dw_stat["backend"]
            entry["worker_message"] = dw_stat["message"]
            entry["badge"] = "CLONE WORKER • ONLINE" if dw_stat["online"] else "CLONE WORKER • OFFLINE"
        elif preferred:
            chosen_actor = preferred[0]
            entry["engine"] = "edge_tts"
            entry["is_live_edge"] = True
            entry["synthesis_voice_id"] = chosen_actor
            entry["badge"] = meta.get("badge") or "NEURAL • 12 EMOTIONS"
        else:
            synth_actor = str(meta.get("synthesis_voice_id") or meta.get("engine_voice") or v_id)
            if meta.get("preferred_actors"):
                logger.warning(
                    "[VOICE-REGISTRY-WARN] Preferred actors %s absent upstream for '%s'; keeping explicit '%s' (not silently colliding to Madhur)",
                    meta.get("preferred_actors"),
                    v_id,
                    synth_actor,
                )
            entry["engine"] = "edge_tts"
            entry["is_live_edge"] = (synth_actor in live_edge_dict) or not live_edge_dict
            entry["synthesis_voice_id"] = synth_actor
            entry["badge"] = meta.get("badge") or "FREE • 12 EMOTIONS"

        if v_id in processed_ids:
            for existing in catalog:
                if existing.get("id") == v_id:
                    existing.update(entry)
                    break
        else:
            catalog.append(entry)
            processed_ids.add(v_id)

    # 3. Append any newly released Edge-TTS Indian voices (skipping Marathi & consolidated actor duplicates)
    for v in all_edge_voices:
        v_short = v.get("ShortName", "")
        if v_short not in processed_ids and v_short not in REMOVED_TWIN_IDS:
            tagged = auto_tag_edge_voice(v)
            if tagged:
                tagged["is_live_edge"] = True
                tagged["synthesis_voice_id"] = v_short
                catalog.append(tagged)
                processed_ids.add(v_short)

    # 4. Sync Clone Worker & Crikk Persona Status (Dhruv XTTS / Mirza Asad)
    crikk_roster = resolve_crikk_personas(available_edge_names=set(live_edge_dict.keys()))
    for cp in crikk_roster:
        cp_id = cp.get("id")
        if cp_id in REMOVED_TWIN_IDS:
            continue
        if cp_id not in processed_ids:
            catalog.append(cp.copy())
            processed_ids.add(cp_id)
        else:
            for existing in catalog:
                if existing.get("id") == cp_id:
                    for k in [
                        "name", "short_name", "display_name", "persona", "timbre",
                        "timbre_label", "native_script_label", "target_script",
                        "timbre_profile", "rate_offset", "pitch_offset", "base_rate", "base_pitch",
                        "locale", "language", "language_label", "languages",
                        "engine", "use_xtts", "is_cloned", "synthesis_voice_id", "fallback_voice_id",
                        "latent_path", "worker_status", "worker_online", "worker_backend", "worker_message",
                        "is_poetic_pick", "poetic_score", "badge"
                    ]:
                        if k in cp:
                            existing[k] = cp[k]
                    break

    # 5. Optional Clipchamp Azure Arjun (only when local Arjun clone is absent and AZURE_SPEECH_KEY is set)
    if "arjun-clipchamp" not in processed_ids and _is_azure_configured():
        arjun_entry = _azure_arjun_metadata()
        catalog.append(arjun_entry)
        processed_ids.add("arjun-clipchamp")

    # 6. Deduplicate strictly by voice id then sort: Poetic picks at top, then highest poetic score
    deduped_catalog: List[Dict[str, Any]] = []
    seen_ids = set()
    for item in catalog:
        cid = str(item.get("id") or "").strip()
        if cid and cid not in seen_ids:
            seen_ids.add(cid)
            deduped_catalog.append(item)
    catalog = deduped_catalog

    catalog.sort(key=lambda x: (
        not x.get("is_poetic_pick", False),
        -x.get("poetic_score", 0),
    ))

    # Ensure display_name and normalized gender & language
    catalog = [normalize_voice_metadata(item) for item in catalog]
    for item in catalog:
        item["display_name"] = item.get("display_name") or item.get("name", item["id"])

    # 7. Build indexed dictionary (including legacy IDs for backward compatibility)
    voices_dict = {v["id"]: v for v in catalog}
    for alias, full_id in LEGACY_VOICE_ALIASES.items():
        if full_id in voices_dict:
            voices_dict[alias] = voices_dict[full_id]
    for leg_id, leg_meta in _LEGACY_DIRECT_METADATA.items():
        voices_dict.setdefault(leg_id, normalize_voice_metadata(leg_meta.copy()))

    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "schema_version": _VOICE_CATALOG_SCHEMA_VERSION,
        "last_updated": now_iso,
        "total_count": len(catalog),
        "voices": catalog,
        "voices_dict": voices_dict
    }

def load_voices_from_cache() -> Optional[Dict[str, Any]]:
    """Loads voices from data/voices_cache.json, purging old schemas and foreign/US models."""
    if not CACHE_FILE.exists():
        return None
    try:
        from backend.local_indic_tts import is_local_indic_tts_available
        local_indic_ready = is_local_indic_tts_available()
    except Exception:
        local_indic_ready = False
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if int(data.get("schema_version") or 1) < _VOICE_CATALOG_SCHEMA_VERSION:
                return None
            if "voices" in data:
                valid_voices = []
                for v in data["voices"]:
                    loc = v.get("locale", "")
                    eng = v.get("engine", "")
                    v_id = v.get("id", "")
                    if v_id in REMOVED_TWIN_IDS:
                        continue
                    if eng == "azure_speech" and not _is_azure_configured():
                        continue
                    if eng in ("cloned", "XTTS-v2-Clone", "azure_speech", "local_veena", "local_svara") or any(loc.startswith(al) for al in INDIAN_ALLOWED_LOCALES):
                        if v_id in CURATED_POETIC_METADATA:
                            cur = CURATED_POETIC_METADATA[v_id]
                            for field in [
                                "pitch_semitones", "timbre_profile", "waqfa_scale",
                                "timbre_label", "native_script_label", "target_script",
                                "caesura_pause_ms", "misra_pause_ms", "sher_pause_ms",
                                "eq_filter", "rate", "pitch",
                                "pitch_offset", "rate_offset", "base_rate", "base_pitch",
                                "persona", "name", "short_name", "display_name", "badge",
                                "engine", "use_xtts", "is_cloned", "language", "language_label", "languages",
                                "compiler", "synthesis_voice_id", "fallback_voice_id"
                            ]:
                                if field in cur:
                                    v[field] = cur[field]

                        if eng in ("local_veena", "local_svara"):
                            v["is_live_edge"] = not local_indic_ready
                            v["local_runtime_available"] = local_indic_ready
                            if not local_indic_ready:
                                v["badge"] = _LOCAL_INDIC_CLOUD_FALLBACKS.get(v_id, {}).get("badge", "CLOUD NEURAL • FALLBACK")
                        v["display_name"] = v.get("display_name") or v.get("name", v.get("id"))
                        valid_voices.append(normalize_voice_metadata(v))

                # Ensure 5 flagship male personas & live clone status stay present cleanly
                from backend.voice_cloner import get_dhruv_clone_worker_status
                dw_stat = get_dhruv_clone_worker_status()
                for p_id in ("ustad_salman", "mirza_asad", "pandit_madhur", "kabir_mehfil", "dhruv_cloned"):
                    existing_p = next((item for item in valid_voices if item.get("id") == p_id), None)
                    base_p = CURATED_POETIC_METADATA[p_id].copy()
                    if p_id == "dhruv_cloned":
                        base_p["worker_status"] = dw_stat["status"]
                        base_p["worker_online"] = dw_stat["online"]
                        base_p["worker_backend"] = dw_stat["backend"]
                        base_p["worker_message"] = dw_stat["message"]
                        base_p["badge"] = "CLONE WORKER • ONLINE" if dw_stat["online"] else "CLONE WORKER • OFFLINE"
                    if existing_p is not None:
                        existing_p.update(base_p)
                        normalize_voice_metadata(existing_p)
                    else:
                        valid_voices.append(normalize_voice_metadata(base_p))

                data["voices"] = valid_voices
                data["total_count"] = len(valid_voices)

            v_dict = {v["id"]: v for v in data.get("voices", [])}
            for alias, full_id in LEGACY_VOICE_ALIASES.items():
                if full_id in v_dict:
                    v_dict[alias] = v_dict[full_id]
            for leg_id, leg_meta in _LEGACY_DIRECT_METADATA.items():
                v_dict.setdefault(leg_id, normalize_voice_metadata(leg_meta.copy()))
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
            "schema_version": _VOICE_CATALOG_SCHEMA_VERSION,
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
    Always keeps clone worker health status fresh on dhruv_cloned.
    """
    global _VOICE_REGISTRY_STATE

    if not force_refresh and _VOICE_REGISTRY_STATE and not is_cache_stale(_VOICE_REGISTRY_STATE):
        try:
            from backend.voice_cloner import get_dhruv_clone_worker_status
            dw_stat = get_dhruv_clone_worker_status()
            for v in _VOICE_REGISTRY_STATE.get("voices", []):
                if v.get("id") == "dhruv_cloned":
                    v["worker_status"] = dw_stat["status"]
                    v["worker_online"] = dw_stat["online"]
                    v["worker_backend"] = dw_stat["backend"]
                    v["worker_message"] = dw_stat["message"]
                    v["badge"] = "CLONE WORKER • ONLINE" if dw_stat["online"] else "CLONE WORKER • OFFLINE"
        except Exception:
            pass
        return _VOICE_REGISTRY_STATE

    cached = load_voices_from_cache()
    if not force_refresh and cached and not is_cache_stale(cached) and len(cached.get("voices", [])) > 5:
        voices_list = [v for v in cached.get("voices", []) if v.get("id") not in REMOVED_TWIN_IDS]

        # Merge Cloned Reference Voices (backend/voices/)
        try:
            from backend.voice_cloner import scan_and_condition_voices
            cloned_voices = scan_and_condition_voices(force_refresh=False)
            for cv_id, cv_meta in cloned_voices.items():
                if cv_id in REMOVED_TWIN_IDS:
                    continue
                found_cv = False
                for idx, v in enumerate(voices_list):
                    if v.get("id") == cv_id:
                        voices_list[idx] = cv_meta.copy()
                        found_cv = True
                        break
                if not found_cv:
                    voices_list.insert(0, cv_meta.copy())
                if "voices_dict" in cached:
                    cached["voices_dict"][cv_id] = cv_meta.copy()
        except Exception:
            pass

        # Merge Crikk/Dhruv Personas Status
        try:
            from backend.crikk_voices import resolve_crikk_personas
            for cp in resolve_crikk_personas():
                cp_id = cp.get("id")
                if cp_id in REMOVED_TWIN_IDS:
                    continue
                found_cp = False
                for idx, v in enumerate(voices_list):
                    if v.get("id") == cp_id:
                        for k in [
                            "name", "short_name", "display_name", "persona", "timbre",
                            "timbre_label", "native_script_label", "target_script",
                            "timbre_profile", "rate_offset", "pitch_offset", "base_rate", "base_pitch",
                            "locale", "language", "language_label", "languages",
                            "engine", "use_xtts", "is_cloned", "synthesis_voice_id", "fallback_voice_id",
                            "latent_path", "worker_status", "worker_online", "worker_backend", "worker_message",
                            "is_poetic_pick", "poetic_score", "badge"
                        ]:
                            if k in cp:
                                v[k] = cp[k]
                        normalize_voice_metadata(v)
                        found_cp = True
                        break
                if not found_cp:
                    voices_list.append(normalize_voice_metadata(cp.copy()))
                if "voices_dict" in cached:
                    cached["voices_dict"][cp_id] = cp.copy()
        except Exception:
            pass

        # Include Azure Arjun if credentials exist and local Arjun clone wasn't already merged
        if _is_azure_configured() and not any(v.get("id") == "arjun-clipchamp" for v in voices_list):
            az_arjun = normalize_voice_metadata(_azure_arjun_metadata())
            voices_list.insert(0, az_arjun)
            if "voices_dict" in cached:
                cached["voices_dict"]["arjun-clipchamp"] = az_arjun

        # Deduplicate strictly by id before returning cached catalog
        deduped_cached: List[Dict[str, Any]] = []
        seen_cached = set()
        for v in voices_list:
            vid = str(v.get("id") or "").strip()
            if vid and vid not in seen_cached:
                seen_cached.add(vid)
                deduped_cached.append(v)
        voices_list = deduped_cached

        cached["voices"] = voices_list
        if "voices_dict" in cached:
            for leg_id, leg_meta in _LEGACY_DIRECT_METADATA.items():
                cached["voices_dict"].setdefault(leg_id, normalize_voice_metadata(leg_meta.copy()))
        cached["total_count"] = len(voices_list)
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
    Defaults to pandit_madhur ONLY when voice_id is empty; raises ValueError on unknown explicit IDs.
    """
    if not voice_id or not str(voice_id).strip():
        return normalize_voice_metadata(CURATED_POETIC_METADATA["pandit_madhur"].copy())

    if voice_id in _LEGACY_DIRECT_METADATA:
        return normalize_voice_metadata(_LEGACY_DIRECT_METADATA[voice_id].copy())

    actual_id = LEGACY_VOICE_ALIASES.get(voice_id, LEGACY_VOICE_ALIASES.get(str(voice_id).strip().lower(), voice_id))
    if actual_id in _LEGACY_DIRECT_METADATA:
        return normalize_voice_metadata(_LEGACY_DIRECT_METADATA[actual_id].copy())

    if voices_dict and actual_id in voices_dict:
        out = dict(voices_dict[actual_id])
        if actual_id == "dhruv_cloned":
            from backend.voice_cloner import get_dhruv_clone_worker_status
            dw = get_dhruv_clone_worker_status()
            out.update({"worker_status": dw["status"], "worker_online": dw["online"], "worker_backend": dw["backend"], "worker_message": dw["message"]})
        return out
    if _VOICE_REGISTRY_STATE and "voices_dict" in _VOICE_REGISTRY_STATE and actual_id in _VOICE_REGISTRY_STATE["voices_dict"]:
        out = dict(_VOICE_REGISTRY_STATE["voices_dict"][actual_id])
        if actual_id == "dhruv_cloned":
            from backend.voice_cloner import get_dhruv_clone_worker_status
            dw = get_dhruv_clone_worker_status()
            out.update({"worker_status": dw["status"], "worker_online": dw["online"], "worker_backend": dw["backend"], "worker_message": dw["message"]})
        return out

    if actual_id in CURATED_POETIC_METADATA:
        c = CURATED_POETIC_METADATA[actual_id].copy()
        c["id"] = actual_id
        c["engine"] = c.get("engine", "edge_tts")
        c["synthesis_voice_id"] = c.get("synthesis_voice_id", c.get("engine_voice", actual_id))
        c["badge"] = c.get("badge", "FREE • EDGE-TTS")
        if actual_id == "dhruv_cloned":
            from backend.voice_cloner import get_dhruv_clone_worker_status
            dw = get_dhruv_clone_worker_status()
            c.update({
                "worker_status": dw["status"],
                "worker_online": dw["online"],
                "worker_backend": dw["backend"],
                "worker_message": dw["message"],
                "badge": "CLONE WORKER • ONLINE" if dw["online"] else "CLONE WORKER • OFFLINE",
            })
        return normalize_voice_metadata(c)

    # Check Crikk Personas
    from backend.crikk_voices import resolve_crikk_personas
    for cp in resolve_crikk_personas():
        if cp["id"] == actual_id:
            return normalize_voice_metadata(cp.copy())

    # Check Cloned Reference Voices (backend/voices/)
    try:
        from backend.voice_cloner import load_manifest
        cloned_m = load_manifest()
        if actual_id in cloned_m:
            return normalize_voice_metadata(cloned_m[actual_id].copy())
    except Exception as exc:
        print(f"[TTS-ERROR] Failed reading voice_cloner manifest during lookup for '{voice_id}': {exc}")

    if actual_id in ("arjun-clipchamp", "arjun", "hi-IN-ArjunNeural", "en-IN-ArjunNeural"):
        if _is_azure_configured():
            entry = _azure_arjun_metadata()
            if str(voice_id).startswith("en-IN"):
                entry["synthesis_voice_id"] = "en-IN-ArjunNeural"
                entry["locale"] = "en-IN"
                entry["language"] = "Hinglish"
                entry["compiler"] = "en_in_roman"
            return normalize_voice_metadata(entry)
        raise ValueError(
            "Clipchamp Arjun requires either a local reference clip ('arjun.mp3' uploaded via + Add Your Voice "
            "or placed in backend/voices/) for XTTS-v2 cloning, or AZURE_SPEECH_KEY + AZURE_SPEECH_REGION."
        )

    print(f"[TTS-ERROR] Unknown voice_id requested: '{voice_id}' (resolved='{actual_id}')")
    raise ValueError(f"Unknown voice_id '{voice_id}' — refusing silent fallback to Madhur.")

async def generate_voice_preview(
    voice_id: str,
    emotion: str = "neutral",
    emotion_intensity: str = "balanced",
    **kwargs
) -> Path:
    """
    Generates and caches an expressive audition sample for any Indian voice,
    applying the selected emotion's signature line and prosody within neural safe limits.
    """
    safe_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', voice_id)
    safe_emotion = re.sub(r'[^a-zA-Z0-9_\-]', '_', (emotion or "neutral").lower())
    safe_intensity = re.sub(r'[^a-zA-Z0-9_\-]', '_', (emotion_intensity or "balanced").lower())
    use_canonical_sher = bool(kwargs.get("sample_sher"))
    custom_text_override = str(kwargs.get("custom_text") or "").strip()

    if use_canonical_sher:
        preview_file = PREVIEWS_DIR / f"sample_sher_{safe_name}_dry.mp3"
    else:
        preview_file = PREVIEWS_DIR / f"{safe_name}_{safe_emotion}_{safe_intensity}.mp3"

    # Fast path: already generated (unless caller forced regeneration)
    if not kwargs.get("force_refresh") and not custom_text_override and preview_file.exists() and preview_file.stat().st_size > 1000:
        return preview_file

    # Check for legacy neutral preview if requesting neutral balanced (skip when comparing canonical sher!)
    if not use_canonical_sher and not custom_text_override and safe_emotion == "neutral" and safe_intensity == "balanced":
        legacy_preview = PREVIEWS_DIR / f"{safe_name}.mp3"
        if legacy_preview.exists() and legacy_preview.stat().st_size > 1000:
            return legacy_preview

    # 0. Check Cloned Reference Voices (skip when testing canonical side-by-side sher)
    if not use_canonical_sher and not custom_text_override:
        try:
            from backend.emotion_engine import find_emotion_clone_clip
            from backend.voice_cloner import get_voice_preview_path, load_manifest
            cloned_m = load_manifest()

            if safe_emotion != "neutral":
                emo_clip = find_emotion_clone_clip(voice_id, safe_emotion)
                if emo_clip and emo_clip.exists():
                    return emo_clip

            if voice_id in cloned_m or get_voice_preview_path(voice_id):
                p = get_voice_preview_path(voice_id)
                if p and p.exists():
                    return p
        except Exception as e:
            logger.debug(f"Clone preview lookup: {e}")

    voice_meta = resolve_voice_info(voice_id)
    engine = voice_meta.get("engine", "edge_tts")
    locale = voice_meta.get("locale", "hi-IN")
    actual_voice = str(voice_meta.get("synthesis_voice_id") or voice_meta.get("id") or "").strip()
    if not actual_voice:
        raise ValueError(f"Voice '{voice_id}' has no valid synthesis_voice_id — refusing silent Madhur fallback.")

    from backend.poetry_voice_trainer import (
        VoiceWorkerOfflineError,
        get_canonical_sample_sher,
        parse_poetic_meter_units,
        prepare_text_for_voice,
    )
    from backend.voice_cloner import (
        _prepare_xtts_terminal_text,
        get_conditioned_voice_path,
        get_dhruv_clone_worker_status,
        is_coqui_xtts_available,
        resolve_dhruv_cloud_fallback_profile,
        synthesize_via_remote_clone_worker,
        synthesize_with_xtts_clone,
    )
    from backend.voice_profiles import apply_voice_profile_acoustic_signature, get_voice_acoustic_profile

    vp_sig = get_voice_acoustic_profile(voice_meta.get("id") or actual_voice)
    rate_offset = int(vp_sig.get("rate_offset", voice_meta.get("rate_offset", voice_meta.get("base_rate", 0))) or 0)
    pitch_offset = int(vp_sig.get("pitch_offset", voice_meta.get("pitch_offset", voice_meta.get("base_pitch", 0))) or 0)

    sample_text = custom_text_override or (get_canonical_sample_sher() if use_canonical_sher else get_emotion_sample_line(safe_emotion))
    prosody = compute_emotion_prosody(
        emotion_key=safe_emotion,
        intensity_key=safe_intensity,
        is_misra_e_sani=False,
        base_rate=rate_offset,
        base_pitch=pitch_offset
    )
    final_pitch = prosody.final_pitch
    rate_str = prosody.rate_str
    pitch_str = prosody.pitch_str
    vol_str = getattr(prosody, "vol_str", "+0%")

    is_cloned_voice = bool(voice_meta.get("is_cloned")) or voice_meta.get("engine") in ("cloned", "XTTS-v2-Clone")
    using_xtts = False
    raw_seg = None

    prepare_meta = dict(voice_meta)
    if is_cloned_voice:
        clone_stat = get_dhruv_clone_worker_status()
        if not clone_stat["online"]:
            logger.warning(
                "[TTS-CLOUD-FALLBACK] Dhruv clone worker Offline (%s) — routing cleanly via non-Madhur Close-Mic Cloud Neural mode.",
                clone_stat["message"],
            )
            prepare_meta = resolve_dhruv_cloud_fallback_profile(prepare_meta)
            engine = "edge_tts"
            actual_voice = str(prepare_meta["synthesis_voice_id"])
            is_cloned_voice = False
            prosody = compute_emotion_prosody(
                emotion_key=safe_emotion,
                intensity_key=safe_intensity,
                is_misra_e_sani=False,
                base_rate=int(prepare_meta.get("rate_offset", -5)),
                base_pitch=int(prepare_meta.get("pitch_offset", 2)),
            )
            final_pitch = prosody.final_pitch
            rate_str = prosody.rate_str
            pitch_str = prosody.pitch_str
            vol_str = getattr(prosody, "vol_str", "+0%")
        else:
            text_to_speak, _ = prepare_text_for_voice(sample_text, prepare_meta, apply_memory=True, increment_memory_usage=False)
            if clone_stat["backend"] == "remote_worker":
                raw_seg = await asyncio.to_thread(
                    synthesize_via_remote_clone_worker,
                    text=text_to_speak,
                    slug=str(prepare_meta.get("slug") or "dhruv"),
                    speed=prosody.xtts_speed,
                    pitch=final_pitch,
                    language="hi",
                )
            else:
                if not is_coqui_xtts_available():
                    raise VoiceWorkerOfflineError("XTTS-v2 worker offline in active environment")
                using_xtts = True
                prepare_meta["use_xtts"] = True
                text_to_speak = _prepare_xtts_terminal_text(text_to_speak)
                slug = prepare_meta.get("slug", "dhruv")
                raw_seg = synthesize_with_xtts_clone(
                    text=text_to_speak,
                    latent_slug=slug,
                    wav_path=get_conditioned_voice_path(prepare_meta.get("id", slug)),
                    temperature=prosody.xtts_temp,
                    speed=prosody.xtts_speed,
                    language="hi",
                )
    elif engine in ("local_veena", "local_svara"):
        from backend.local_indic_tts import is_local_indic_tts_available, synthesize_with_local_indic_llm

        if not is_local_indic_tts_available():
            cloud_meta = resolve_local_indic_cloud_fallback(prepare_meta, script_text=sample_text)
            prepare_meta = cloud_meta
            engine = "edge_tts"
            actual_voice = str(cloud_meta["synthesis_voice_id"])
            logger.info("Local Indic GGUF unavailable for preview '%s'; using Cloud Neural '%s'", voice_id, actual_voice)
        else:
            family = "veena" if engine == "local_veena" else "svara"
            text_to_speak, _ = prepare_text_for_voice(sample_text, prepare_meta, apply_memory=True, increment_memory_usage=False)
            raw_seg = await asyncio.to_thread(
                synthesize_with_local_indic_llm,
                family=family,
                speaker=actual_voice,
                text=text_to_speak,
                emotion_key=safe_emotion,
            )
    elif engine == "azure_speech":
        from backend.tts_engine import synthesize_phrase_azure_tts
        text_to_speak, _ = prepare_text_for_voice(sample_text, prepare_meta, apply_memory=True, increment_memory_usage=False)
        raw_seg = synthesize_phrase_azure_tts(
            text=text_to_speak,
            voice=actual_voice,
            rate_str=rate_str,
            pitch_str=pitch_str,
            volume_str=vol_str,
        )

    if raw_seg is None:
        if prepare_meta.get("id") == "jay-poetic-ai" and actual_voice == "jay-poetic-ai":
            actual_voice = "hi-IN-MadhurNeural"
            prepare_meta["synthesis_voice_id"] = actual_voice

        async def _synth_edge_dry(phrase_text: str, is_sani: bool = False) -> AudioSegment:
            spoken_line, _ = prepare_text_for_voice(
                phrase_text,
                prepare_meta,
                apply_memory=True,
                increment_memory_usage=False,
                is_misra_e_sani=is_sani,
            )
            audio_bytes = bytearray()
            last_err = None
            for attempt in range(4):
                for mode in ("full", "rate_pitch", "rate_only", "bare"):
                    if mode in ("rate_only", "bare") and attempt < 1:
                        continue
                    kwargs_comm = {"text": spoken_line, "voice": actual_voice}
                    if mode == "full":
                        kwargs_comm.update({"rate": rate_str, "pitch": pitch_str, "volume": vol_str})
                    elif mode == "rate_pitch":
                        kwargs_comm.update({"rate": rate_str, "pitch": pitch_str})
                    elif mode == "rate_only":
                        kwargs_comm.update({"rate": rate_str})
                    try:
                        comm = edge_tts.Communicate(**kwargs_comm)
                        tmp_buf = bytearray()
                        async for chunk in comm.stream():
                            if chunk["type"] == "audio":
                                tmp_buf.extend(chunk["data"])
                        if tmp_buf:
                            audio_bytes = tmp_buf
                            break
                    except Exception as e:
                        last_err = e
                        print(f"[TTS-ERROR] Preview Communicate ({mode} attempt={attempt+1}) failed for {actual_voice} ({rate_str}/{pitch_str}): {e}")
                if audio_bytes:
                    break
                await asyncio.sleep(0.45 * (attempt + 1))

            if not audio_bytes:
                raise RuntimeError(f"Edge-TTS preview returned empty audio for {actual_voice} (no silent Madhur fallback): {last_err}")
            return AudioSegment.from_file(io.BytesIO(audio_bytes), format="mp3")

        if "\n" in sample_text or "।" in sample_text or "," in sample_text:
            units = parse_poetic_meter_units(sample_text, prepare_meta)
            stitched = AudioSegment.silent(duration=150, frame_rate=44100).set_channels(1)
            for u in units:
                if u.get("type") == "phrase" and u.get("text"):
                    seg = await _synth_edge_dry(u["text"], is_sani=bool(u.get("is_misra_e_sani")))
                    stitched += seg.set_frame_rate(44100).set_channels(1)
                elif u.get("type") == "pause":
                    stitched += AudioSegment.silent(duration=int(u.get("duration_ms") or 300), frame_rate=44100).set_channels(1)
            stitched += AudioSegment.silent(duration=150, frame_rate=44100).set_channels(1)
            raw_seg = stitched
        else:
            raw_seg = await _synth_edge_dry(sample_text, is_sani=False)

    from backend.emotion_engine import apply_emotion_dsp
    processed = raw_seg.set_frame_rate(44100).set_channels(1)
    processed = apply_voice_profile_acoustic_signature(processed, prepare_meta, using_xtts=using_xtts)
    mastered = apply_emotion_dsp(
        segment=processed,
        emotion_key=safe_emotion,
        intensity_key=safe_intensity,
        is_cloned=is_cloned_voice,
        pitch_delta_hz=final_pitch
    )
    mastered = mastered.fade_in(50).fade_out(150)

    mastered.export(str(preview_file), format="mp3", bitrate="192k")

    # If neutral balanced (standard mode), also save base name for fallback compatibility
    if not use_canonical_sher and not custom_text_override and safe_emotion == "neutral" and safe_intensity == "balanced":
        try:
            base_p = PREVIEWS_DIR / f"{safe_name}.mp3"
            shutil.copyfile(str(preview_file), str(base_p))
        except Exception:
            pass

    return preview_file


async def generate_canonical_sher_audition(voice_id: str, force_refresh: bool = False) -> Path:
    """Generates a dry-vocal canonical sher sample audition for side-by-side voice comparison."""
    return await generate_voice_preview(
        voice_id=voice_id,
        emotion="neutral",
        emotion_intensity="balanced",
        sample_sher=True,
        force_refresh=force_refresh,
    )

