import os
import re
import json
import shutil
import logging
import asyncio
import importlib.util
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime, timezone, timedelta
import edge_tts

logger = logging.getLogger(__name__)

from backend.config import DATA_DIR, PREVIEWS_DIR
from backend.crikk_voices import resolve_crikk_personas
from backend.emotion_engine import get_emotion_sample_line, compute_emotion_prosody, find_emotion_clone_clip

# Storage Paths
CACHE_FILE = DATA_DIR / "voices_cache.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)

_LOCAL_INDIC_CLOUD_FALLBACKS: Dict[str, Dict[str, str]] = {
    "veena-kavya": {"synthesis_voice_id": "hi-IN-SwaraNeural", "locale": "hi-IN", "language": "Hindi", "compiler": "hi_in_sahityik"},
    "veena-maitri": {"synthesis_voice_id": "hi-IN-SwaraNeural", "locale": "hi-IN", "language": "Hindi", "compiler": "hi_in_sahityik"},
    "veena-vinaya": {"synthesis_voice_id": "hi-IN-SwaraNeural", "locale": "hi-IN", "language": "Hindi", "compiler": "hi_in_sahityik"},
    "veena-agastya": {"synthesis_voice_id": "hi-IN-MadhurNeural", "locale": "hi-IN", "language": "Hindi", "compiler": "hi_in_sahityik"},
    "svara-hi-male": {"synthesis_voice_id": "hi-IN-MadhurNeural", "locale": "hi-IN", "language": "Hindi", "compiler": "hi_in_sahityik"},
    "svara-hi-female": {"synthesis_voice_id": "hi-IN-SwaraNeural", "locale": "hi-IN", "language": "Hindi", "compiler": "hi_in_sahityik"},
    "svara-en-in-male": {"synthesis_voice_id": "en-IN-PrabhatNeural", "locale": "en-IN", "language": "Hinglish", "compiler": "en_in_roman"},
    "svara-en-in-female": {"synthesis_voice_id": "en-IN-NeerjaNeural", "locale": "en-IN", "language": "Hinglish", "compiler": "en_in_roman"},
    "svara-en-male": {"synthesis_voice_id": "en-IN-PrabhatNeural", "locale": "en-IN", "language": "Hinglish", "compiler": "en_in_roman"},
    "svara-en-female": {"synthesis_voice_id": "en-IN-NeerjaNeural", "locale": "en-IN", "language": "Hinglish", "compiler": "en_in_roman"},
}


CLOUD_VOICE_MAP: Dict[str, Dict[str, str]] = {
    # Hindi Male (warm, expressive narrator speakers — Charon / Orus / Enceladus)
    "jay-poetic-ai": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Charon", "azure_voice_name": "hi-IN-ArjunNeural", "edge_voice_name": "hi-IN-MadhurNeural"},
    "dhruv-indian-narrator": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Enceladus", "azure_voice_name": "hi-IN-RehaanNeural", "edge_voice_name": "hi-IN-MadhurNeural"},
    "veena-agastya": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Orus", "azure_voice_name": "hi-IN-MadhurNeural", "edge_voice_name": "hi-IN-MadhurNeural"},
    "svara-hi-male": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Charon", "azure_voice_name": "hi-IN-AaravNeural", "edge_voice_name": "hi-IN-MadhurNeural"},
    "hi-IN-MadhurNeural": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Orus", "azure_voice_name": "hi-IN-MadhurNeural", "edge_voice_name": "hi-IN-MadhurNeural"},
    "arjun-clipchamp": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Enceladus", "azure_voice_name": "hi-IN-ArjunNeural", "edge_voice_name": "hi-IN-MadhurNeural"},
    # Hindi Female (warm, lyrical narrator speakers — Aoede / Kore / Sulafat / Leda)
    "veena-kavya": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Aoede", "azure_voice_name": "hi-IN-KavyaNeural", "edge_voice_name": "hi-IN-SwaraNeural"},
    "hi-IN-SwaraNeural": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Kore", "azure_voice_name": "hi-IN-SwaraNeural", "edge_voice_name": "hi-IN-SwaraNeural"},
    "meera-classical": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Leda", "azure_voice_name": "hi-IN-AnanyaNeural", "edge_voice_name": "hi-IN-SwaraNeural"},
    "veena-maitri": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Sulafat", "azure_voice_name": "hi-IN-AnanyaNeural", "edge_voice_name": "hi-IN-SwaraNeural"},
    "veena-vinaya": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Leda", "azure_voice_name": "hi-IN-SwaraNeural", "edge_voice_name": "hi-IN-SwaraNeural"},
    "svara-hi-female": {"locale": "hi-IN", "google_language_code": "hi-IN", "google_voice_name": "hi-IN-Chirp3-HD-Aoede", "azure_voice_name": "hi-IN-SwaraNeural", "edge_voice_name": "hi-IN-SwaraNeural"},
    # Urdu Male (mapped cleanly to Google supported ur-IN-Chirp3-HD-* narrators)
    "kabir-dramatic-narrator": {"locale": "ur-PK", "google_language_code": "ur-IN", "google_voice_name": "ur-IN-Chirp3-HD-Orus", "azure_voice_name": "ur-PK-AsadNeural", "edge_voice_name": "ur-PK-AsadNeural"},
    "ur-IN-SalmanNeural": {"locale": "ur-IN", "google_language_code": "ur-IN", "google_voice_name": "ur-IN-Chirp3-HD-Enceladus", "azure_voice_name": "ur-IN-SalmanNeural", "edge_voice_name": "ur-IN-SalmanNeural"},
    "ur-PK-AsadNeural": {"locale": "ur-PK", "google_language_code": "ur-IN", "google_voice_name": "ur-IN-Chirp3-HD-Charon", "azure_voice_name": "ur-PK-AsadNeural", "edge_voice_name": "ur-PK-AsadNeural"},
    # Urdu Female
    "ur-IN-GulNeural": {"locale": "ur-IN", "google_language_code": "ur-IN", "google_voice_name": "ur-IN-Chirp3-HD-Aoede", "azure_voice_name": "ur-IN-GulNeural", "edge_voice_name": "ur-IN-GulNeural"},
    "ur-PK-UzmaNeural": {"locale": "ur-PK", "google_language_code": "ur-IN", "google_voice_name": "ur-IN-Chirp3-HD-Sulafat", "azure_voice_name": "ur-PK-UzmaNeural", "edge_voice_name": "ur-PK-UzmaNeural"},
    # Hinglish / Indian English Male & Female
    "en-IN-PrabhatNeural": {"locale": "en-IN", "google_language_code": "en-IN", "google_voice_name": "en-IN-Chirp3-HD-Charon", "azure_voice_name": "en-IN-PrabhatNeural", "edge_voice_name": "en-IN-PrabhatNeural"},
    "en-IN-AaravNeural": {"locale": "en-IN", "google_language_code": "en-IN", "google_voice_name": "en-IN-Chirp3-HD-Enceladus", "azure_voice_name": "en-IN-AaravNeural", "edge_voice_name": "en-IN-PrabhatNeural"},
    "svara-en-in-male": {"locale": "en-IN", "google_language_code": "en-IN", "google_voice_name": "en-IN-Chirp3-HD-Charon", "azure_voice_name": "en-IN-PrabhatNeural", "edge_voice_name": "en-IN-PrabhatNeural"},
    "en-IN-NeerjaNeural": {"locale": "en-IN", "google_language_code": "en-IN", "google_voice_name": "en-IN-Chirp3-HD-Kore", "azure_voice_name": "en-IN-NeerjaNeural", "edge_voice_name": "en-IN-NeerjaNeural"},
    "en-IN-AnanyaNeural": {"locale": "en-IN", "google_language_code": "en-IN", "google_voice_name": "en-IN-Chirp3-HD-Aoede", "azure_voice_name": "en-IN-AnanyaNeural", "edge_voice_name": "en-IN-NeerjaExpressiveNeural"},
    "svara-en-in-female": {"locale": "en-IN", "google_language_code": "en-IN", "google_voice_name": "en-IN-Chirp3-HD-Aoede", "azure_voice_name": "en-IN-NeerjaNeural", "edge_voice_name": "en-IN-NeerjaNeural"},
}

# Verified Curated Studio Voice Catalog (Auto Mode: Google Chirp 3: HD + Microsoft Azure Speech F0)
# Every Chirp 3: HD entry leaves pitch=None (native neural prosody); every Azure entry stores SSML rate/pitch.
STUDIO_VOICE_CATALOG: List[Dict[str, Any]] = [
    # --- Google Chirp 3: HD — Hindi (hi-IN) ---
    {"id": "hi-IN-Chirp3-HD-Charon", "engine": "google-chirp3-hd", "lang": "hi", "locale": "hi-IN", "gender": "male", "label": "Charon — Deep Poetic Baritone", "role_tag": "Deep Ghazal", "supports_empathetic": False, "poem": {"rate": 0.81}, "story": {"rate": 0.94}},
    {"id": "hi-IN-Chirp3-HD-Orus", "engine": "google-chirp3-hd", "lang": "hi", "locale": "hi-IN", "gender": "male", "label": "Orus — Classic Ghazal", "role_tag": "Classic Ghazal", "supports_empathetic": False, "poem": {"rate": 0.82}, "story": {"rate": 0.95}},
    {"id": "hi-IN-Chirp3-HD-Enceladus", "engine": "google-chirp3-hd", "lang": "hi", "locale": "hi-IN", "gender": "male", "label": "Enceladus — Warm Kahani Narrator", "role_tag": "Warm Narrator", "supports_empathetic": False, "poem": {"rate": 0.83}, "story": {"rate": 0.96}},
    {"id": "hi-IN-Chirp3-HD-Algenib", "engine": "google-chirp3-hd", "lang": "hi", "locale": "hi-IN", "gender": "male", "label": "Algenib — Dramatic Dastaan", "role_tag": "Classic Dastaan", "supports_empathetic": False, "poem": {"rate": 0.80}, "story": {"rate": 0.93}},
    {"id": "hi-IN-Chirp3-HD-Aoede", "engine": "google-chirp3-hd", "lang": "hi", "locale": "hi-IN", "gender": "female", "label": "Aoede — Lyrical Shayari", "role_tag": "Lyrical Shayari", "supports_empathetic": False, "poem": {"rate": 0.82}, "story": {"rate": 0.95}},
    {"id": "hi-IN-Chirp3-HD-Kore", "engine": "google-chirp3-hd", "lang": "hi", "locale": "hi-IN", "gender": "female", "label": "Kore — Clear Expressive", "role_tag": "Clear Expressive", "supports_empathetic": False, "poem": {"rate": 0.84}, "story": {"rate": 0.96}},
    {"id": "hi-IN-Chirp3-HD-Leda", "engine": "google-chirp3-hd", "lang": "hi", "locale": "hi-IN", "gender": "female", "label": "Leda — Soft Romantic", "role_tag": "Soft Romantic", "supports_empathetic": False, "poem": {"rate": 0.81}, "story": {"rate": 0.94}},
    {"id": "hi-IN-Chirp3-HD-Sulafat", "engine": "google-chirp3-hd", "lang": "hi", "locale": "hi-IN", "gender": "female", "label": "Sulafat — Warm Intimate", "role_tag": "Warm Intimate", "supports_empathetic": False, "poem": {"rate": 0.82}, "story": {"rate": 0.95}},
    # --- Google Chirp 3: HD — Urdu (ur-IN) ---
    {"id": "ur-IN-Chirp3-HD-Orus", "engine": "google-chirp3-hd", "lang": "ur", "locale": "ur-IN", "gender": "male", "label": "Orus — Urdu Ghazal", "role_tag": "Deep Ghazal", "supports_empathetic": False, "poem": {"rate": 0.82}, "story": {"rate": 0.95}},
    {"id": "ur-IN-Chirp3-HD-Charon", "engine": "google-chirp3-hd", "lang": "ur", "locale": "ur-IN", "gender": "male", "label": "Charon — Deep Urdu Dastaan", "role_tag": "Classic Dastaan", "supports_empathetic": False, "poem": {"rate": 0.81}, "story": {"rate": 0.94}},
    {"id": "ur-IN-Chirp3-HD-Enceladus", "engine": "google-chirp3-hd", "lang": "ur", "locale": "ur-IN", "gender": "male", "label": "Enceladus — Warm Afsana", "role_tag": "Warm Narrator", "supports_empathetic": False, "poem": {"rate": 0.83}, "story": {"rate": 0.96}},
    {"id": "ur-IN-Chirp3-HD-Aoede", "engine": "google-chirp3-hd", "lang": "ur", "locale": "ur-IN", "gender": "female", "label": "Aoede — Urdu Shayari", "role_tag": "Lyrical Shayari", "supports_empathetic": False, "poem": {"rate": 0.82}, "story": {"rate": 0.95}},
    {"id": "ur-IN-Chirp3-HD-Leda", "engine": "google-chirp3-hd", "lang": "ur", "locale": "ur-IN", "gender": "female", "label": "Leda — Soft Urdu", "role_tag": "Soft Romantic", "supports_empathetic": False, "poem": {"rate": 0.81}, "story": {"rate": 0.94}},
    # --- Google Chirp 3: HD — English / Hinglish (en-IN) ---
    {"id": "en-IN-Chirp3-HD-Charon", "engine": "google-chirp3-hd", "lang": "en", "locale": "en-IN", "gender": "male", "label": "Charon — Deep Literary", "role_tag": "Deep Literary", "supports_empathetic": False, "poem": {"rate": 0.86}, "story": {"rate": 0.96}},
    {"id": "en-IN-Chirp3-HD-Enceladus", "engine": "google-chirp3-hd", "lang": "en", "locale": "en-IN", "gender": "male", "label": "Enceladus — Audiobook Narrator", "role_tag": "Warm Narrator", "supports_empathetic": False, "poem": {"rate": 0.88}, "story": {"rate": 0.98}},
    {"id": "en-IN-Chirp3-HD-Aoede", "engine": "google-chirp3-hd", "lang": "en", "locale": "en-IN", "gender": "female", "label": "Aoede — Poetic Verse", "role_tag": "Poetic Verse", "supports_empathetic": False, "poem": {"rate": 0.86}, "story": {"rate": 0.96}},
    {"id": "en-IN-Chirp3-HD-Kore", "engine": "google-chirp3-hd", "lang": "en", "locale": "en-IN", "gender": "female", "label": "Kore — Crisp Storyteller", "role_tag": "Crisp Storyteller", "supports_empathetic": False, "poem": {"rate": 0.88}, "story": {"rate": 0.98}},
    # --- Microsoft Azure AI Speech F0 — Hindi (hi-IN) ---
    {"id": "hi-IN-ArjunNeural", "engine": "azure-f0", "lang": "hi", "locale": "hi-IN", "gender": "male", "label": "Arjun — Grounded Ghazal", "role_tag": "Deep Ghazal", "supports_empathetic": False, "poem": {"ssml_rate": "-8%", "ssml_pitch": "-2%"}, "story": {"ssml_rate": "-4%", "ssml_pitch": "-1%"}},
    {"id": "hi-IN-MadhurNeural", "engine": "azure-f0", "lang": "hi", "locale": "hi-IN", "gender": "male", "label": "Madhur — Classic Studio", "role_tag": "Classic Studio", "supports_empathetic": False, "poem": {"ssml_rate": "-9%", "ssml_pitch": "-2%"}, "story": {"ssml_rate": "-4%", "ssml_pitch": "-1%"}},
    {"id": "hi-IN-AaravNeural", "engine": "azure-f0", "lang": "hi", "locale": "hi-IN", "gender": "male", "label": "Aarav — Modern Narrator", "role_tag": "Modern Narrator", "supports_empathetic": False, "poem": {"ssml_rate": "-7%", "ssml_pitch": "-1%"}, "story": {"ssml_rate": "-2%", "ssml_pitch": "0%"}},
    {"id": "hi-IN-RehaanNeural", "engine": "azure-f0", "lang": "hi", "locale": "hi-IN", "gender": "male", "label": "Rehaan — Deep Focused", "role_tag": "Deep Focused", "supports_empathetic": False, "poem": {"ssml_rate": "-8%", "ssml_pitch": "-2%"}, "story": {"ssml_rate": "-3%", "ssml_pitch": "-1%"}},
    {"id": "hi-IN-AnanyaNeural", "engine": "azure-f0", "lang": "hi", "locale": "hi-IN", "gender": "female", "label": "Ananya — Warm Shayari", "role_tag": "Warm Shayari", "supports_empathetic": False, "poem": {"ssml_rate": "-7%", "ssml_pitch": "-1%"}, "story": {"ssml_rate": "-3%", "ssml_pitch": "0%"}},
    {"id": "hi-IN-SwaraNeural", "engine": "azure-f0", "lang": "hi", "locale": "hi-IN", "gender": "female", "label": "Swara — Empathetic Poetic", "role_tag": "Empathetic Poetic", "supports_empathetic": True, "poem": {"ssml_rate": "-8%", "ssml_pitch": "-1%"}, "story": {"ssml_rate": "-3%", "ssml_pitch": "0%"}},
    {"id": "hi-IN-KavyaNeural", "engine": "azure-f0", "lang": "hi", "locale": "hi-IN", "gender": "female", "label": "Kavya — Composed Narrator", "role_tag": "Composed Narrator", "supports_empathetic": False, "poem": {"ssml_rate": "-7%", "ssml_pitch": "0%"}, "story": {"ssml_rate": "-2%", "ssml_pitch": "0%"}},
    # --- Microsoft Azure AI Speech F0 — Urdu (ur-IN & ur-PK) ---
    {"id": "ur-IN-SalmanNeural", "engine": "azure-f0", "lang": "ur", "locale": "ur-IN", "gender": "male", "label": "Salman — Urdu India Ghazal", "role_tag": "Deep Ghazal", "supports_empathetic": False, "poem": {"ssml_rate": "-8%", "ssml_pitch": "-2%"}, "story": {"ssml_rate": "-4%", "ssml_pitch": "-1%"}},
    {"id": "ur-IN-GulNeural", "engine": "azure-f0", "lang": "ur", "locale": "ur-IN", "gender": "female", "label": "Gul — Urdu India Shayari", "role_tag": "Lyrical Shayari", "supports_empathetic": False, "poem": {"ssml_rate": "-7%", "ssml_pitch": "-1%"}, "story": {"ssml_rate": "-3%", "ssml_pitch": "0%"}},
    {"id": "ur-PK-AsadNeural", "engine": "azure-f0", "lang": "ur", "locale": "ur-PK", "gender": "male", "label": "Asad — Classic Urdu Dastaan", "role_tag": "Classic Dastaan", "supports_empathetic": False, "poem": {"ssml_rate": "-8%", "ssml_pitch": "-2%"}, "story": {"ssml_rate": "-4%", "ssml_pitch": "-1%"}},
    {"id": "ur-PK-UzmaNeural", "engine": "azure-f0", "lang": "ur", "locale": "ur-PK", "gender": "female", "label": "Uzma — Classic Urdu Verse", "role_tag": "Soft Romantic", "supports_empathetic": False, "poem": {"ssml_rate": "-7%", "ssml_pitch": "-1%"}, "story": {"ssml_rate": "-3%", "ssml_pitch": "0%"}},
    # --- Microsoft Azure AI Speech F0 — English / Hinglish (en-IN) ---
    {"id": "en-IN-AaravNeural", "engine": "azure-f0", "lang": "en", "locale": "en-IN", "gender": "male", "label": "Aarav — Indian-English Story", "role_tag": "Warm Narrator", "supports_empathetic": False, "poem": {"ssml_rate": "-5%", "ssml_pitch": "-1%"}, "story": {"ssml_rate": "-1%", "ssml_pitch": "0%"}},
    {"id": "en-IN-PrabhatNeural", "engine": "azure-f0", "lang": "en", "locale": "en-IN", "gender": "male", "label": "Prabhat — Deep Literary", "role_tag": "Deep Literary", "supports_empathetic": False, "poem": {"ssml_rate": "-6%", "ssml_pitch": "-2%"}, "story": {"ssml_rate": "-2%", "ssml_pitch": "-1%"}},
    {"id": "en-IN-NeerjaExpressiveNeural", "engine": "azure-f0", "lang": "en", "locale": "en-IN", "gender": "female", "label": "Neerja Expressive — Verse", "role_tag": "Poetic Verse", "supports_empathetic": False, "poem": {"ssml_rate": "-5%", "ssml_pitch": "0%"}, "story": {"ssml_rate": "-1%", "ssml_pitch": "0%"}},
    {"id": "en-IN-NeerjaNeural", "engine": "azure-f0", "lang": "en", "locale": "en-IN", "gender": "female", "label": "Neerja — Empathetic Narrator", "role_tag": "Empathetic Narrator", "supports_empathetic": True, "poem": {"ssml_rate": "-6%", "ssml_pitch": "-1%"}, "story": {"ssml_rate": "-2%", "ssml_pitch": "0%"}},
    {"id": "en-IN-AnanyaNeural", "engine": "azure-f0", "lang": "en", "locale": "en-IN", "gender": "female", "label": "Ananya — Warm Conversational", "role_tag": "Warm Conversational", "supports_empathetic": False, "poem": {"ssml_rate": "-5%", "ssml_pitch": "0%"}, "story": {"ssml_rate": "0%", "ssml_pitch": "0%"}},
]

_STUDIO_VOICE_INDEX: Dict[str, Dict[str, Any]] = {
    v["id"]: {**v, "gender": ("female" if str(v.get("gender") or "").strip().lower() == "female" else "male")}
    for v in STUDIO_VOICE_CATALOG
}
_EMPATHETIC_ALLOWED_MOODS = {"poetic", "dard", "sad", "romantic", "warm", "melancholic", "shayari", "nostalgic", "intimate", "neutral", ""}


def is_valid_concrete_studio_voice_id(voice_id: Optional[str]) -> bool:
    """Returns True only for verified concrete Google Chirp 3: HD or Azure F0 catalog IDs."""
    clean = str(voice_id or "").strip()
    if not clean or clean.lower().startswith("smart_auto") or clean.lower() == "auto":
        return False
    return clean in _STUDIO_VOICE_INDEX


def _norm_studio_lang(language: Optional[str]) -> str:
    low = str(language or "").strip().lower()
    if low.startswith("ur") or "urdu" in low:
        return "ur"
    if low.startswith("en") or "hinglish" in low or "english" in low:
        return "en"
    return "hi"


STUDIO_PACE_BIASES: Tuple[str, ...] = ("slow_ghazal", "poetic", "brisk")


def normalize_studio_pace_bias(pace_bias: Any) -> str:
    low = str(pace_bias or "poetic").strip().lower()
    if low in STUDIO_PACE_BIASES:
        return low
    if low in ("slow", "ghazal", "slow-ghazal"):
        return "slow_ghazal"
    if low in ("fast", "quick", "upbeat"):
        return "brisk"
    return "poetic"


def _pace_bias_label(pace_bias: str) -> str:
    if pace_bias == "slow_ghazal":
        return "Slow Ghazal"
    if pace_bias == "brisk":
        return "Brisk"
    return "Poetic"


def _shift_ssml_pct(base_pct: str, delta_pct: int) -> str:
    m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)\s*%?\s*$", str(base_pct or "0%"))
    base_val = int(round(float(m.group(1)))) if m else 0
    shifted = max(-20, min(15, base_val + int(delta_pct)))
    return f"{shifted:+d}%"


def _ssml_pct_to_rate(pct_str: str) -> float:
    m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)\s*%?\s*$", str(pct_str or "0%"))
    if not m:
        return 1.0
    try:
        return round(max(0.75, min(1.25, 1.0 + float(m.group(1)) / 100.0)), 3)
    except Exception:
        return 1.0


def _pick_studio_partner(engine: str, lang: str, gender: str, fmt: str = "poem") -> Optional[Dict[str, Any]]:
    pref_ids = {
        ("google-chirp3-hd", "hi", "male"): ("hi-IN-Chirp3-HD-Charon", "hi-IN-Chirp3-HD-Orus"),
        ("google-chirp3-hd", "hi", "female"): ("hi-IN-Chirp3-HD-Aoede", "hi-IN-Chirp3-HD-Leda"),
        ("google-chirp3-hd", "ur", "male"): ("ur-IN-Chirp3-HD-Orus", "ur-IN-Chirp3-HD-Charon"),
        ("google-chirp3-hd", "ur", "female"): ("ur-IN-Chirp3-HD-Aoede", "ur-IN-Chirp3-HD-Leda"),
        ("google-chirp3-hd", "en", "male"): ("en-IN-Chirp3-HD-Enceladus", "en-IN-Chirp3-HD-Charon") if fmt == "story" else ("en-IN-Chirp3-HD-Charon", "en-IN-Chirp3-HD-Enceladus"),
        ("google-chirp3-hd", "en", "female"): ("en-IN-Chirp3-HD-Aoede", "en-IN-Chirp3-HD-Kore"),
        ("azure-f0", "hi", "male"): ("hi-IN-ArjunNeural", "hi-IN-MadhurNeural"),
        ("azure-f0", "hi", "female"): ("hi-IN-SwaraNeural", "hi-IN-AnanyaNeural"),
        ("azure-f0", "ur", "male"): ("ur-PK-AsadNeural", "ur-IN-SalmanNeural"),
        ("azure-f0", "ur", "female"): ("ur-PK-UzmaNeural", "ur-IN-GulNeural"),
        ("azure-f0", "en", "male"): ("en-IN-PrabhatNeural", "en-IN-AaravNeural"),
        ("azure-f0", "en", "female"): ("en-IN-NeerjaNeural", "en-IN-AnanyaNeural"),
    }
    for cand_id in pref_ids.get((engine, lang, gender), ()):
        if cand_id in _STUDIO_VOICE_INDEX:
            return _STUDIO_VOICE_INDEX[cand_id]
    for v in STUDIO_VOICE_CATALOG:
        if v["engine"] == engine and v["lang"] == lang and v["gender"] == gender:
            return v
    return None


def list_studio_voices_catalog() -> List[Dict[str, Any]]:
    """Returns curated Chirp 3: HD & Azure F0 voice definitions for `/api/studio/voices`."""
    return [
        {**v, "gender": ("female" if str(v.get("gender") or "").strip().lower() == "female" else "male")}
        for v in STUDIO_VOICE_CATALOG
    ]


def resolve_studio_voice_profile(
    studio_voice_id: Optional[str],
    language: str = "hi",
    content_format: str = "poem",
    mood: str = "neutral",
    has_chirp_key: bool = True,
    has_azure_key: bool = True,
    gender_hint: str = "",
    pace_bias: str = "poetic",
) -> Dict[str, Any]:
    """
    Resolves & validates a Studio AI voice (`smart_auto`, `smart_auto_male`, `smart_auto_female`,
    or explicit catalog ID) + format-specific (`poem` vs `story`) speed/pitch/style profile.
    Raises `ValueError` if an explicit unknown `studio_voice_id` is passed.
    """
    fmt = "story" if str(content_format or "").strip().lower() == "story" else "poem"
    lang = _norm_studio_lang(language)
    gender = "female" if str(gender_hint or "").strip().lower().startswith("f") else "male"
    mood_low = str(mood or "neutral").strip().lower()
    bias = normalize_studio_pace_bias(pace_bias)
    pace_lbl = _pace_bias_label(bias)
    raw_sid = str(studio_voice_id or "").strip()
    raw_low = raw_sid.lower()

    entry: Optional[Dict[str, Any]] = None
    if raw_low in ("", "smart_auto", "auto", "smart_auto_male", "smart_auto_female"):
        if raw_low == "smart_auto_male":
            gender = "male"
        elif raw_low == "smart_auto_female":
            gender = "female"
        if has_chirp_key:
            entry = _pick_studio_partner("google-chirp3-hd", lang, gender, fmt)
        if entry is None and has_azure_key:
            entry = _pick_studio_partner("azure-f0", lang, gender, fmt)
    else:
        entry = _STUDIO_VOICE_INDEX.get(raw_sid)
        if entry is None:
            raise ValueError(
                f"Unknown studio_voice_id '{raw_sid}'. Pick a verified Studio voice, 'smart_auto', 'smart_auto_male', or 'smart_auto_female'."
            )
        gender = "female" if entry["gender"] == "female" else "male"

    if entry is None:
        edge_map = {
            ("hi", "male"): ("hi-IN-MadhurNeural", "hi-IN", "Madhur — Edge-TTS Hindi"),
            ("hi", "female"): ("hi-IN-SwaraNeural", "hi-IN", "Swara — Edge-TTS Hindi"),
            ("ur", "male"): ("ur-PK-AsadNeural", "ur-PK", "Asad — Edge-TTS Urdu"),
            ("ur", "female"): ("ur-PK-UzmaNeural", "ur-PK", "Uzma — Edge-TTS Urdu"),
            ("en", "male"): ("en-IN-PrabhatNeural", "en-IN", "Prabhat — Edge-TTS Hinglish"),
            ("en", "female"): ("en-IN-NeerjaNeural", "en-IN", "Neerja — Edge-TTS Hinglish"),
        }
        ev, eloc, elbl = edge_map.get((lang, gender), ("hi-IN-MadhurNeural", "hi-IN", "Madhur — Edge-TTS Hindi"))
        return {
            "engine": "edge-tts",
            "voice_id": ev,
            "label": elbl,
            "role_tag": "R2 Skills",
            "lang": lang,
            "language_code": eloc,
            "gender": gender,
            "speaking_rate": 0.96 if fmt == "poem" else 0.98,
            "pitch": None,
            "ssml_rate": "-4%" if fmt == "poem" else "-2%",
            "ssml_pitch": "0%",
            "ssml_style": None,
            "dsp_mode": "edge_dsp",
            "content_format": fmt,
            "tuning_summary": f"{'Story' if fmt == 'story' else 'Poem'} Fallback · $0 Edge-TTS + R2 Skills",
            "fallback_engine": "edge-tts",
            "fallback_voice_id": ev,
        }

    eng = entry["engine"]
    tune = entry[fmt]
    fmt_label = "Story Auto-Tune" if fmt == "story" else "Poem Auto-Tune"
    alt_eng = "azure-f0" if eng == "google-chirp3-hd" else "google-chirp3-hd"
    alt_available = has_azure_key if alt_eng == "azure-f0" else has_chirp_key
    partner = _pick_studio_partner(alt_eng, entry["lang"], entry["gender"], fmt) if alt_available else None

    if eng == "google-chirp3-hd":
        chirp_delta = -0.05 if bias == "slow_ghazal" else (0.06 if bias == "brisk" else 0.0)
        lo_r, hi_r = (0.88, 1.04) if fmt == "story" else (0.75, 0.94)
        rate_f = round(max(lo_r, min(hi_r, float(tune["rate"]) + chirp_delta)), 3)
        pct = int(round((rate_f - 1.0) * 100))
        return {
            "engine": "google-chirp3-hd",
            "voice_id": entry["id"],
            "label": entry["label"],
            "role_tag": entry["role_tag"],
            "lang": entry["lang"],
            "language_code": entry["locale"],
            "gender": entry["gender"],
            "speaking_rate": rate_f,
            "pitch": None,
            "ssml_rate": f"{pct:+d}%",
            "ssml_pitch": None,
            "ssml_style": None,
            "dsp_mode": "clean_hd_normalize_only",
            "content_format": fmt,
            "pace_bias": bias,
            "tuning_summary": f"{fmt_label}: rate {rate_f:.2f} ({pace_lbl}) · native prosody · Clean SSML",
            "fallback_engine": "azure-f0" if partner else "edge-tts",
            "fallback_voice_id": partner["id"] if partner else ("ur-PK-AsadNeural" if entry["lang"] == "ur" else ("en-IN-PrabhatNeural" if entry["lang"] == "en" else "hi-IN-MadhurNeural")),
        }

    # azure-f0
    az_delta = -3 if bias == "slow_ghazal" else (4 if bias == "brisk" else 0)
    s_rate = _shift_ssml_pct(str(tune["ssml_rate"]), az_delta)
    s_pitch = str(tune["ssml_pitch"])
    use_emp = bool(entry.get("supports_empathetic") and (mood_low in _EMPATHETIC_ALLOWED_MOODS or fmt == "poem"))
    s_style = "empathetic" if use_emp else None
    style_note = " · empathetic" if s_style else ""
    return {
        "engine": "azure-f0",
        "voice_id": entry["id"],
        "label": entry["label"],
        "role_tag": entry["role_tag"],
        "lang": entry["lang"],
        "language_code": entry["locale"],
        "gender": entry["gender"],
        "speaking_rate": _ssml_pct_to_rate(s_rate),
        "pitch": s_pitch,
        "ssml_rate": s_rate,
        "ssml_pitch": s_pitch,
        "ssml_style": s_style,
        "dsp_mode": "clean_hd_normalize_only",
        "content_format": fmt,
        "pace_bias": bias,
        "tuning_summary": f"{fmt_label}: rate {s_rate} ({pace_lbl}) · pitch {s_pitch}{style_note} · clean HD",
        "fallback_engine": "google-chirp3-hd" if partner else "edge-tts",
        "fallback_voice_id": partner["id"] if partner else entry["id"],
    }


def resolve_cloud_voice_mapping(voice_id: str, voice_meta: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """
    Returns verified `{locale, google_language_code, google_voice_name, azure_voice_name, edge_voice_name}`
    for every studio voice ID or generic custom voice by locale & gender.
    """
    raw_id = str(voice_id or "").strip()
    canonical = LEGACY_VOICE_ALIASES.get(raw_id, raw_id) if "LEGACY_VOICE_ALIASES" in globals() else raw_id
    studio_entry = _STUDIO_VOICE_INDEX.get(raw_id) or _STUDIO_VOICE_INDEX.get(canonical)
    if studio_entry:
        s_eng = studio_entry["engine"]
        s_lang = studio_entry["lang"]
        s_gen = studio_entry["gender"]
        s_loc = studio_entry["locale"]
        edge_fb = (
            ("ur-PK-UzmaNeural" if s_gen == "female" else "ur-PK-AsadNeural")
            if s_lang == "ur"
            else (("en-IN-NeerjaNeural" if s_gen == "female" else "en-IN-PrabhatNeural")
                  if s_lang == "en"
                  else ("hi-IN-SwaraNeural" if s_gen == "female" else "hi-IN-MadhurNeural"))
        )
        g_partner = studio_entry if s_eng == "google-chirp3-hd" else _pick_studio_partner("google-chirp3-hd", s_lang, s_gen)
        az_partner = studio_entry if s_eng == "azure-f0" else _pick_studio_partner("azure-f0", s_lang, s_gen)
        return {
            "locale": s_loc,
            "google_language_code": g_partner["locale"] if g_partner else ("ur-IN" if s_lang == "ur" else s_loc),
            "google_voice_name": g_partner["id"] if g_partner else f"{s_loc}-Chirp3-HD-Charon",
            "azure_voice_name": az_partner["id"] if az_partner else edge_fb,
            "edge_voice_name": edge_fb,
        }
    mapped = CLOUD_VOICE_MAP.get(canonical) or CLOUD_VOICE_MAP.get(raw_id)
    if mapped:
        return dict(mapped)

    meta = voice_meta if isinstance(voice_meta, dict) else {}
    gender = str(meta.get("gender") or "").strip().lower()
    is_female = gender.startswith("f") or any(
        tok in canonical.lower() for tok in ("female", "woman", "kavya", "swara", "meera", "gul", "uzma", "ananya", "neerja", "maitri", "vinaya")
    )
    loc_raw = str(meta.get("locale") or "").strip()
    loc_low = loc_raw.lower()
    if loc_low.startswith("ur-") or any(tok in canonical.lower() for tok in ("ur-", "urdu", "kabir", "salman", "asad", "gul", "uzma")):
        az_m = "ur-PK-AsadNeural" if ("ur-pk" in loc_low or "asad" in canonical.lower()) else "ur-IN-SalmanNeural"
        az_f = "ur-PK-UzmaNeural" if ("ur-pk" in loc_low or "uzma" in canonical.lower()) else "ur-IN-GulNeural"
        edge_fb = str(meta.get("fallback_voice_id") or "").strip()
        if not edge_fb.startswith("ur-"):
            edge_fb = az_f if is_female else az_m
        return {
            "locale": loc_raw or ("ur-PK" if is_female and az_f == "ur-PK-UzmaNeural" else "ur-IN"),
            "google_language_code": "ur-IN",
            "google_voice_name": "ur-IN-Chirp3-HD-Aoede" if is_female else "ur-IN-Chirp3-HD-Orus",
            "azure_voice_name": az_f if is_female else az_m,
            "edge_voice_name": edge_fb,
        }
    if loc_low.startswith("en-") or any(tok in canonical.lower() for tok in ("en-in", "prabhat", "aarav", "neerja", "ananya")):
        edge_fb = str(meta.get("fallback_voice_id") or "").strip()
        if not edge_fb.startswith("en-IN"):
            edge_fb = "en-IN-NeerjaNeural" if is_female else "en-IN-PrabhatNeural"
        return {
            "locale": "en-IN",
            "google_language_code": "en-IN",
            "google_voice_name": "en-IN-Chirp3-HD-Aoede" if is_female else "en-IN-Chirp3-HD-Charon",
            "azure_voice_name": "en-IN-NeerjaNeural" if is_female else "en-IN-PrabhatNeural",
            "edge_voice_name": edge_fb,
        }
    edge_fb = str(meta.get("fallback_voice_id") or "").strip()
    if not edge_fb.startswith("hi-IN"):
        edge_fb = "hi-IN-SwaraNeural" if is_female else "hi-IN-MadhurNeural"
    return {
        "locale": "hi-IN",
        "google_language_code": "hi-IN",
        "google_voice_name": "hi-IN-Chirp3-HD-Aoede" if is_female else "hi-IN-Chirp3-HD-Charon",
        "azure_voice_name": "hi-IN-SwaraNeural" if is_female else "hi-IN-MadhurNeural",
        "edge_voice_name": edge_fb,
    }


def is_cloud_only_mode() -> bool:
    """100% cloud TTS execution by default; prevents local GPU GGUF/XTTS loading on Vercel or CPU."""
    return (os.environ.get("ENABLE_LOCAL_GPU_TTS") or "").strip() != "1"


def _has_local_indic_runtime() -> bool:
    """Always False in 100% cloud mode; zero-import check when local GPU override is explicitly set."""
    if is_cloud_only_mode():
        return False
    return all(
        importlib.util.find_spec(mod) is not None
        for mod in ("torch", "llama_cpp", "snac", "soundfile", "transformers", "huggingface_hub")
    )


def resolve_local_indic_cloud_fallback(voice_info: Dict[str, Any]) -> Dict[str, Any]:
    """Maps local GPU Veena/Svara voices cleanly to native Indian Edge-TTS actors when running on serverless CPU (Vercel)."""
    vid = str(voice_info.get("id") or voice_info.get("voice_id") or "").strip().lower()
    gender = str(voice_info.get("gender") or "").strip().lower()
    fb = _LOCAL_INDIC_CLOUD_FALLBACKS.get(vid)
    if not fb:
        if gender == "female" or any(k in vid for k in ("kavya", "maitri", "vinaya", "female")):
            fb = {"synthesis_voice_id": "hi-IN-SwaraNeural", "locale": "hi-IN", "language": "Hindi", "compiler": "hi_in_sahityik"}
        else:
            fb = {"synthesis_voice_id": "hi-IN-MadhurNeural", "locale": "hi-IN", "language": "Hindi", "compiler": "hi_in_sahityik"}
    out = dict(voice_info)
    out.update({
        "use_xtts": False,
        "engine": "edge_tts",
        "is_cloud_fallback": True,
        "synthesis_voice_id": fb["synthesis_voice_id"],
        "locale": fb["locale"],
        "language": fb["language"],
        "compiler": fb["compiler"],
    })
    return out


# Signature line used for instant voice previews
SIGNATURE_PREVIEW_LINE_HINDI = "मेरी मुस्कान के पीछे भी, एक राज़ है..."

# Strict Indian Locales Allowed (Purging all foreign/US models; hi-IN, ur-IN, ur-PK, en-IN)
INDIAN_ALLOWED_LOCALES = {"hi-IN", "ur-IN", "ur-PK", "en-IN"}

# Curated Native Poetic Voice Roster (Distinct Live Indian Hindi, Urdu, and Hinglish Actors & Timbres)
CURATED_POETIC_METADATA: Dict[str, Dict[str, Any]] = {
    # --- MALE VOICE ROSTER ---
    # 1. Madhur - Pure uncolored Akashvani Sahityik Hindi Reader (Zero DSP Filters)
    "hi-IN-MadhurNeural": {
        "name": "Madhur (मधुर) — Sahityik Hindi Reader",
        "short_name": "Madhur",
        "display_name": "Madhur (मधुर) — Sahityik Hindi Reader",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi"],
        "group": "Native Poetic Voices",
        "persona": "Pure uncolored Akashvani Sahityik Hindi reader — crisp classical Devanagari diction, balanced broadcast pace, zero DSP",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "baritone_heavy",
        "waqfa_scale": 1.00,
        "compiler": "hi_in_sahityik",
        "poetic_score": 100,
        "is_poetic_pick": True,
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "tags": ["hindi", "sahityik", "akashvani", "male", "free", "poetic_pick", "default"]
    },
    # 2. Jay - Dilli-Awadhi Hindustani Shayar (160Hz Chest EQ + Schwa/Izafat Lehja + 650/1500ms Waqfa)
    "jay-poetic-ai": {
        "name": "Jay (जय) — Dilli-Awadhi Shayar",
        "short_name": "Jay",
        "display_name": "Jay (जय) — Dilli-Awadhi Shayar",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi"],
        "group": "Native Poetic Voices",
        "persona": "Dilli-Awadhi Hindustani Shayar with warm 160Hz chest resonance (-7%, -4Hz), spoken schwa deletion & lingering 650/1500ms waqfa",
        "engine": "Jay Self-Learning",
        "timbre": "Dilli-Awadhi Chest Resonance • 12 Emotions",
        "timbre_profile": "poetic_tenor",
        "rate_offset": -7,
        "pitch_offset": -4,
        "base_rate": -7,
        "base_pitch": -4,
        "pitch_semitones": -2.0,
        "waqfa_scale": 1.00,
        "compiler": "hi_in_jay",
        "poetic_score": 100,
        "is_poetic_pick": True,
        "preferred_actors": ["hi-IN-ArjunNeural", "hi-IN-KunalNeural", "hi-IN-MadhurNeural"],
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "badge": "DILLI-AWADHI • 12 EMOTIONS",
        "tags": ["jay", "dilli", "awadhi", "hindustani", "hindi", "male", "poetic_pick", "signature"]
    },
    # 3. Salman - Lucknowi Urdu Adab Voice (Lighter & brisker than Kabir)
    "ur-IN-SalmanNeural": {
        "name": "Salman (सलमान) — Lucknowi Urdu Adab",
        "short_name": "Salman",
        "gender": "male",
        "locale": "ur-IN",
        "language": "Urdu",
        "language_label": "Urdu",
        "languages": ["urdu"],
        "group": "Native Poetic Voices",
        "persona": "Authentic Lucknowi Urdu Adab narrator via Perso-Arabic script bridge (-1% rate, +1Hz, crisp classical talaffuz)",
        "rate_offset": -1,
        "pitch_offset": 1,
        "base_rate": -1,
        "base_pitch": 1,
        "pitch_semitones": 0.5,
        "timbre_profile": "classical_orator",
        "waqfa_scale": 0.96,
        "compiler": "ur_script",
        "poetic_score": 97,
        "is_poetic_pick": True,
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "fallback_voice_id": "ur-IN-SalmanNeural",
        "tags": ["urdu", "lucknow", "talaffuz", "male", "free", "poetic_pick"]
    },
    # 4. Aarav - Bright Youthful Contemporary Hinglish Male
    "en-IN-AaravNeural": {
        "name": "Aarav (आरव) — Bright Urban Hinglish",
        "short_name": "Aarav",
        "display_name": "Aarav (आरव) — Bright Urban Hinglish",
        "gender": "male",
        "locale": "en-IN",
        "language": "Hinglish",
        "language_label": "Hinglish",
        "languages": ["hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Contemporary youthful Hinglish narrator (+2% rate, +1Hz, crisp presence) with Syllable-Weighted Indian Romanizer",
        "rate_offset": 2,
        "pitch_offset": 1,
        "base_rate": 2,
        "base_pitch": 1,
        "pitch_semitones": 0.5,
        "timbre_profile": "romantic_tenor",
        "waqfa_scale": 0.95,
        "compiler": "en_in_roman",
        "poetic_score": 94,
        "is_poetic_pick": False,
        "preferred_actors": ["en-IN-AaravNeural", "en-IN-PrabhatNeural"],
        "synthesis_voice_id": "en-IN-PrabhatNeural",
        "fallback_voice_id": "en-IN-PrabhatNeural",
        "tags": ["aarav", "hinglish", "urban", "youthful", "male", "free"]
    },
    # 5. Rohan - Clean Natural Modern Hinglish Storyteller (en-IN-PrabhatNeural)
    "en-IN-PrabhatNeural": {
        "name": "Rohan (रोहन) — Natural Hinglish Storyteller",
        "short_name": "Rohan",
        "display_name": "Rohan (रोहन) — Natural Hinglish Storyteller",
        "gender": "male",
        "locale": "en-IN",
        "language": "Hinglish",
        "language_label": "Hinglish",
        "languages": ["hinglish"],
        "group": "Native Poetic Voices",
        "persona": "Clean, crisp modern Indian Hinglish storyteller (0% rate, 0Hz, zero EQ distortion) with Indian-phonetic Roman diction",
        "rate_offset": 0,
        "pitch_offset": 0,
        "base_rate": 0,
        "base_pitch": 0,
        "pitch_semitones": 0.0,
        "timbre_profile": "classical_orator",
        "waqfa_scale": 1.00,
        "compiler": "en_in_roman",
        "poetic_score": 95,
        "is_poetic_pick": False,
        "synthesis_voice_id": "en-IN-PrabhatNeural",
        "fallback_voice_id": "en-IN-PrabhatNeural",
        "tags": ["rohan", "hinglish", "modern", "storyteller", "male", "free"]
    },

    # --- FEMALE VOICE ROSTER ---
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
        "fallback_voice_id": "agastya",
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
        "fallback_voice_id": "kavya",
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
        "fallback_voice_id": "maitri",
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
        "fallback_voice_id": "vinaya",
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
        "fallback_voice_id": "Hindi (Male)",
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
        "fallback_voice_id": "Hindi (Female)",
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
        "fallback_voice_id": "English (Indian) (Male)",
        "badge": "LOCAL GPU • SVARA RASA",
        "tags": ["svara", "hinglish", "indian english", "multilingual", "local", "male", "poetic_pick"]
    },
    "dhruv-indian-narrator": {
        "name": "Dhruv (ध्रुव) — Intimate Poetic Narrator",
        "short_name": "Dhruv",
        "display_name": "Dhruv (ध्रुव) — Intimate Poetic Narrator",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi • Urdu",
        "languages": ["hindi", "urdu"],
        "group": "Native Poetic Voices",
        "persona": "Original intimate close-mic poetic narrator on native Edge-TTS (hi-IN-MadhurNeural, -4% rate, +2Hz, 560/1300ms waqfa)",
        "timbre": "Intimate Poetic Narrator • 12 Emotions",
        "timbre_profile": "poetic_tenor",
        "pitch_guardrail": "bright",
        "engine": "edge_tts",
        "rate_offset": -4,
        "pitch_offset": 2,
        "base_rate": -4,
        "base_pitch": 2,
        "pitch_semitones": 0.0,
        "waqfa_scale": 1.04,
        "compiler": "hi_in_sahityik",
        "poetic_score": 99,
        "is_poetic_pick": True,
        "preferred_actors": ["hi-IN-MadhurNeural"],
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "badge": "NEURAL • 12 EMOTIONS",
        "tags": ["dhruv", "male", "crikk", "storyteller", "hindi", "urdu", "poetic_pick"],
    },
    "kabir-dramatic-narrator": {
        "name": "Kabir (कबीर) — Deep Mushaira & Ghazal Narrator",
        "short_name": "Kabir",
        "display_name": "Kabir (कबीर) — Deep Mushaira & Ghazal Narrator",
        "gender": "male",
        "locale": "ur-PK",
        "language": "Urdu",
        "language_label": "Urdu • Hindi",
        "languages": ["urdu", "hindi"],
        "group": "Native Poetic Voices",
        "persona": "Seasoned Mushaira Host using ur-PK-AsadNeural + calibrated Perso-Arabic Urdu script (-2% rate, -1Hz, crisp broadcast presence)",
        "timbre": "Deep Classical Ghazal & Mushaira Narrator • 12 Emotions",
        "timbre_profile": "dramatic_baritone",
        "pitch_guardrail": "deep",
        "engine": "edge_tts",
        "rate_offset": -2,
        "pitch_offset": -1,
        "base_rate": -2,
        "base_pitch": -1,
        "pitch_semitones": -0.5,
        "waqfa_scale": 1.08,
        "compiler": "ur_script",
        "poetic_score": 98,
        "is_poetic_pick": True,
        "preferred_actors": ["ur-PK-AsadNeural", "ur-IN-SalmanNeural"],
        "synthesis_voice_id": "ur-PK-AsadNeural",
        "fallback_voice_id": "ur-PK-AsadNeural",
        "badge": "NEURAL • 12 EMOTIONS",
        "tags": ["kabir", "male", "mushaira", "ghazal", "urdu", "hindi", "poetic_pick"],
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
        "fallback_voice_id": "English (Indian) (Female)",
        "badge": "LOCAL GPU • SVARA RASA",
        "tags": ["svara", "hinglish", "indian english", "multilingual", "local", "female", "poetic_pick"]
    },
}

# Raw/redundant IDs hidden from duplicate card rendering while staying resolvable via LEGACY_VOICE_ALIASES
REMOVED_TWIN_IDS = {
    "dhruv",
    "kabir-dramatic",
    "ur-PK-AsadNeural",
    "en-IN-NeerjaExpressiveNeural",
    "mr-IN-ManoharNeural",
    "mr-IN-AarohiNeural",
}

# Legacy & Persona Short-Key Alias Mapping
LEGACY_VOICE_ALIASES: Dict[str, str] = {
    "dhruv": "dhruv-indian-narrator",
    "dhruv-narrator": "dhruv-indian-narrator",
    "kabir": "kabir-dramatic-narrator",
    "kabir-dramatic": "kabir-dramatic-narrator",
    "asad": "kabir-dramatic-narrator",
    "ur-PK-AsadNeural": "kabir-dramatic-narrator",
    "rohan": "en-IN-PrabhatNeural",
    "prabhat": "en-IN-PrabhatNeural",
    "aarav": "en-IN-AaravNeural",
    "hi-IN-AaravNeural": "en-IN-AaravNeural",
    "meera": "meera-classical",
    "kavya": "meera-classical",
    "hi-IN-KavyaNeural": "meera-classical",
    "hi-IN-AartiNeural": "meera-classical",
    "ananya": "en-IN-AnanyaNeural",
    "hi-IN-AnanyaNeural": "en-IN-AnanyaNeural",
    "en-IN-NeerjaExpressiveNeural": "en-IN-AnanyaNeural",
    "madhur": "hi-IN-MadhurNeural",
    "salman": "ur-IN-SalmanNeural",
    "swara": "hi-IN-SwaraNeural",
    "gul": "ur-IN-GulNeural",
    "uzma": "ur-PK-UzmaNeural",
    "neerja": "en-IN-NeerjaNeural",
    "arjun": "arjun-clipchamp",
    "hi-IN-ArjunNeural": "arjun-clipchamp",
    "en-IN-ArjunNeural": "arjun-clipchamp",
    "vikram": "kabir-dramatic-narrator",
    "rehaan": "kabir-dramatic-narrator",
    "kunal": "jay-poetic-ai",
    "andrew": "hi-IN-MadhurNeural",
    "brian": "ur-IN-SalmanNeural",
    "ava": "hi-IN-SwaraNeural",
    "emma": "en-IN-NeerjaNeural",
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
    try:
        from backend.services.owner_settings_vault import get_runtime_tts_config

        cfg = get_runtime_tts_config()
        return bool(str(cfg.get("azure_speech_key") or "").strip() and str(cfg.get("azure_speech_region") or "").strip())
    except Exception:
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
        cloud_map = resolve_cloud_voice_mapping(v_id, v)
        v["google_language_code"] = cloud_map["google_language_code"]
        v["google_voice_name"] = cloud_map["google_voice_name"]
        v["azure_voice_name"] = cloud_map["azure_voice_name"]
        v["edge_fallback_voice_id"] = cloud_map["edge_voice_name"]
        from backend.pitch_delivery import resolve_voice_pitch_guardrail
        v["pitch_guardrail"] = resolve_voice_pitch_guardrail(v_id, v)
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
    cloud_map = resolve_cloud_voice_mapping(v_id, v)
    v["google_language_code"] = cloud_map["google_language_code"]
    v["google_voice_name"] = cloud_map["google_voice_name"]
    v["azure_voice_name"] = cloud_map["azure_voice_name"]
    v["edge_fallback_voice_id"] = cloud_map["edge_voice_name"]
    from backend.pitch_delivery import resolve_voice_pitch_guardrail
    v["pitch_guardrail"] = resolve_voice_pitch_guardrail(v_id, v)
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

    # 2. Add Native Poetic Voices Lineup (auto-prefer distinct live Edge-TTS actors when exposed upstream)
    local_indic_ok = _has_local_indic_runtime()
    for v_id, meta in CURATED_POETIC_METADATA.items():
        entry = meta.copy()
        entry["id"] = v_id
        entry["group"] = meta.get("group", "Native Poetic Voices")

        preferred = [a for a in (meta.get("preferred_actors") or []) if a in live_edge_dict]
        if meta.get("engine") in ("local_veena", "local_svara"):
            entry["engine"] = meta["engine"]
            entry["is_live_edge"] = not local_indic_ok
            entry["synthesis_voice_id"] = meta["synthesis_voice_id"]
            if local_indic_ok:
                entry["badge"] = meta.get("badge", "LOCAL GPU")
            else:
                entry["badge"] = "CLOUD NEURAL • 12 EMOTIONS"
                raw_persona = str(entry.get("persona") or "")
                entry["persona"] = re.sub(
                    r"^Local GPU (?:Veena 24kHz|Svara-TTS v1)\s+",
                    "Cloud Neural ",
                    raw_persona,
                )
                entry["tags"] = [t for t in (entry.get("tags") or []) if t != "local"]
        elif preferred:
            chosen_actor = preferred[0]
            entry["engine"] = "Jay Self-Learning" if v_id == "jay-poetic-ai" else "edge_tts"
            entry["is_live_edge"] = True
            entry["synthesis_voice_id"] = chosen_actor
            entry["badge"] = meta.get("badge") or f"NEURAL • 12 EMOTIONS"
        elif v_id == "jay-poetic-ai":
            entry["engine"] = "Jay Self-Learning"
            entry["is_live_edge"] = True
            entry["synthesis_voice_id"] = "hi-IN-MadhurNeural"
            entry["badge"] = meta.get("badge") or "DILLI-AWADHI • 12 EMOTIONS"
        elif v_id in live_edge_dict:
            entry["engine"] = "edge_tts"
            entry["is_live_edge"] = True
            entry["synthesis_voice_id"] = v_id
            entry["badge"] = "FREE • 12 EMOTIONS"
        else:
            entry["engine"] = "edge_tts"
            entry["is_live_edge"] = False
            entry["synthesis_voice_id"] = meta.get("synthesis_voice_id", meta.get("fallback_voice_id", "ur-PK-AsadNeural"))
            entry["badge"] = "NEURAL • 12 EMOTIONS"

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

    # 4. Crikk-Style Expressive Indian Personas (Dhruv clone + Kabir ur-PK-AsadNeural)
    crikk_roster = resolve_crikk_personas(available_edge_names=set(live_edge_dict.keys()))
    for cp in crikk_roster:
        cp_id = cp.get("id")
        if cp_id not in processed_ids:
            catalog.append(cp.copy())
            processed_ids.add(cp_id)
        else:
            for existing in catalog:
                if existing.get("id") == cp_id:
                    for k in [
                        "name", "short_name", "display_name", "persona", "timbre",
                        "timbre_profile", "rate_offset", "pitch_offset", "base_rate", "base_pitch",
                        "locale", "language", "language_label", "languages",
                        "engine", "synthesis_voice_id", "fallback_voice_id", "latent_path",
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

    # 6. Sort: Poetic picks at top, then highest poetic score
    catalog.sort(key=lambda x: (
        not x.get("is_poetic_pick", False),
        -x.get("poetic_score", 0),
    ))

    # Ensure display_name and normalized gender & language
    catalog = [normalize_voice_metadata(item) for item in catalog]
    for item in catalog:
        item["display_name"] = item.get("display_name") or item.get("name", item["id"])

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
                                "pitch_offset", "rate_offset", "base_rate", "base_pitch",
                                "persona", "name", "short_name", "display_name", "badge",
                                "engine", "language", "language_label", "languages",
                                "compiler", "synthesis_voice_id", "fallback_voice_id"
                            ]:
                                if field in cur:
                                    v[field] = cur[field]

                        v["display_name"] = v.get("display_name") or v.get("name", v.get("id"))
                        valid_voices.append(normalize_voice_metadata(v))

                # Ensure Crikk personas are present cleanly
                try:
                    from backend.crikk_voices import resolve_crikk_personas
                    for cp in resolve_crikk_personas():
                        if not any(item.get("id") == cp.get("id") for item in valid_voices):
                            valid_voices.append(normalize_voice_metadata(cp.copy()))
                except Exception:
                    pass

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
    """Persists Indian voice catalog to data/voices_cache.json atomically only if content changed."""
    import sys

    repo_cache_file = (DATA_DIR / "voices_cache.json").resolve()
    try:
        target_resolved = CACHE_FILE.resolve()
    except Exception:
        target_resolved = CACHE_FILE
    # Never mutate the tracked repo data/voices_cache.json from test harnesses
    if target_resolved == repo_cache_file and (
        "unittest" in sys.modules
        or bool(os.environ.get("PYTEST_CURRENT_TEST"))
        or os.environ.get("MEHFIL_TESTING") == "1"
    ):
        return

    serializable = {
        "last_updated": data["last_updated"],
        "total_count": data["total_count"],
        "voices": data["voices"],
    }
    if CACHE_FILE.is_file():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                existing = json.load(f)
            if (
                isinstance(existing, dict)
                and existing.get("total_count") == serializable["total_count"]
                and existing.get("voices") == serializable["voices"]
            ):
                return
        except Exception:
            pass
    tmp_file = CACHE_FILE.with_name(f".{CACHE_FILE.name}.{os.getpid()}.tmp")
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(serializable, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, CACHE_FILE)
    except Exception as e:
        print(f"⚠️ Error writing voice cache: {e}")
        try:
            tmp_file.unlink(missing_ok=True)
        except Exception:
            pass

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
        voices_list = [v for v in cached.get("voices", []) if v.get("id") not in REMOVED_TWIN_IDS]
        cached_jay = next((v for v in voices_list if v.get("id") == "jay-poetic-ai"), None)
        jay_entry = CURATED_POETIC_METADATA["jay-poetic-ai"].copy()
        jay_entry["id"] = "jay-poetic-ai"
        cached_synth = str((cached_jay or {}).get("synthesis_voice_id") or "").strip()
        if cached_synth and cached_synth != "jay-poetic-ai":
            jay_entry["synthesis_voice_id"] = cached_synth
        else:
            jay_entry["synthesis_voice_id"] = CURATED_POETIC_METADATA["jay-poetic-ai"]["synthesis_voice_id"]
        normalize_voice_metadata(jay_entry)

        found = False
        for idx, v in enumerate(voices_list):
            if v.get("id") == "jay-poetic-ai":
                voices_list[idx] = jay_entry
                found = True
                break
        if not found:
            voices_list.insert(0, jay_entry)

        # Merge Cloned Reference Voices (backend/voices/)
        try:
            from backend.voice_cloner import scan_and_condition_voices
            cloned_voices = scan_and_condition_voices(force_refresh=False)
            for cv_id, cv_meta in cloned_voices.items():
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

        # Merge Crikk-Style Expressive Personas
        try:
            from backend.crikk_voices import resolve_crikk_personas
            for cp in resolve_crikk_personas():
                found_cp = False
                for idx, v in enumerate(voices_list):
                    if v.get("id") == cp.get("id"):
                        for k in [
                            "name", "short_name", "display_name", "persona", "timbre",
                            "timbre_profile", "rate_offset", "pitch_offset", "base_rate", "base_pitch",
                            "locale", "language", "language_label", "languages",
                            "engine", "synthesis_voice_id", "fallback_voice_id", "latent_path",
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
                    cached["voices_dict"][cp.get("id")] = cp.copy()
        except Exception:
            pass

        # Include Azure Arjun if credentials exist and local Arjun clone wasn't already merged
        if _is_azure_configured() and not any(v.get("id") == "arjun-clipchamp" for v in voices_list):
            az_arjun = normalize_voice_metadata(_azure_arjun_metadata())
            voices_list.insert(0, az_arjun)
            if "voices_dict" in cached:
                cached["voices_dict"]["arjun-clipchamp"] = az_arjun

        cached["voices"] = voices_list
        if "voices_dict" in cached:
            cached["voices_dict"]["jay-poetic-ai"] = jay_entry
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

def resolve_voice_info(
    voice_id: str,
    voices_dict: Optional[Dict[str, Any]] = None,
    extra_voices: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Resolves any voice ID or legacy alias into its full Indian voice metadata object.
    Defaults to Madhur ONLY when voice_id is empty; raises ValueError on unknown explicit IDs.
    """
    if not voice_id or not str(voice_id).strip():
        return normalize_voice_metadata(CURATED_POETIC_METADATA["hi-IN-MadhurNeural"].copy())

    actual_id = LEGACY_VOICE_ALIASES.get(voice_id, voice_id)

    if extra_voices:
        for ev in extra_voices:
            if isinstance(ev, dict) and str(ev.get("id") or "").strip() in (voice_id, actual_id):
                return normalize_voice_metadata(ev.copy())

    if voices_dict and actual_id in voices_dict:
        return voices_dict[actual_id]
    if _VOICE_REGISTRY_STATE and "voices_dict" in _VOICE_REGISTRY_STATE and actual_id in _VOICE_REGISTRY_STATE["voices_dict"]:
        return _VOICE_REGISTRY_STATE["voices_dict"][actual_id]

    if actual_id in CURATED_POETIC_METADATA:
        c = CURATED_POETIC_METADATA[actual_id].copy()
        c["id"] = actual_id
        c["engine"] = c.get("engine", "edge_tts")
        c["synthesis_voice_id"] = c.get("synthesis_voice_id", c.get("fallback_voice_id", actual_id))
        c["badge"] = c.get("badge", "FREE • EDGE-TTS")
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
        entry = _azure_arjun_metadata()
        if str(voice_id).startswith("en-IN"):
            entry["synthesis_voice_id"] = "en-IN-ArjunNeural"
            entry["locale"] = "en-IN"
            entry["language"] = "Hinglish"
            entry["compiler"] = "en_in_roman"
        return normalize_voice_metadata(entry)

    print(f"[TTS-ERROR] Unknown voice_id requested: '{voice_id}' (resolved='{actual_id}')")
    raise ValueError(f"Unknown voice_id '{voice_id}' — refusing silent fallback to Madhur.")

async def generate_voice_preview(
    voice_id: str,
    emotion: str = "neutral",
    emotion_intensity: str = "balanced",
    pitch_hz: int = 0,
    tempo: Optional[float] = None,
    extra_voices: Optional[List[Dict[str, Any]]] = None,
    allow_paid_fallback: bool = False,
    google_api_key: Optional[str] = None,
    azure_api_key: Optional[str] = None,
    azure_region: Optional[str] = None,
    allow_quota_debit: bool = True,
    **kwargs
) -> Path:
    """
    Generates and caches a crisp audition sample for any Indian voice,
    applying optional pitch (-6..+6 Hz) and tempo (0.80..1.20x) within neural safe limits.
    """
    from backend.pitch_delivery import clamp_pitch_hz, clamp_tempo

    safe_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', voice_id)
    safe_emotion = re.sub(r'[^a-zA-Z0-9_\-]', '_', (emotion or "neutral").lower())
    safe_intensity = re.sub(r'[^a-zA-Z0-9_\-]', '_', (emotion_intensity or "balanced").lower())
    safe_pitch_hz = clamp_pitch_hz(pitch_hz)
    safe_tempo = clamp_tempo(tempo) if tempo is not None else None
    pt_suffix = ""
    if safe_pitch_hz != 0 or safe_tempo is not None:
        t_lbl = f"{int(round((safe_tempo or 0.96) * 100))}"
        pt_suffix = f"_p{safe_pitch_hz}_t{t_lbl}"

    preview_file = PREVIEWS_DIR / f"{safe_name}_{safe_emotion}_{safe_intensity}{pt_suffix}.mp3"

    # Fast path: already generated
    if preview_file.exists() and preview_file.stat().st_size > 1000:
        return preview_file

    # Check for legacy neutral preview if requesting default neutral balanced without pitch/tempo override
    if not pt_suffix and safe_emotion == "neutral" and safe_intensity == "balanced":
        legacy_preview = PREVIEWS_DIR / f"{safe_name}.mp3"
        if legacy_preview.exists() and legacy_preview.stat().st_size > 1000:
            return legacy_preview

    # 0. Check Cloned Reference Voices (backend/voices/)
    # If emotion-specific clip exists (e.g., backend/voices/dhruv_sad.mp3), use it!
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

    voice_meta = resolve_voice_info(voice_id, extra_voices=extra_voices)
    engine = voice_meta.get("engine", "edge_tts")
    if engine in ("local_veena", "local_svara") and not _has_local_indic_runtime():
        voice_meta = resolve_local_indic_cloud_fallback(voice_meta)
        engine = "edge_tts"
    actual_voice = voice_meta.get("synthesis_voice_id", voice_meta.get("id", "hi-IN-MadhurNeural"))

    from backend.voice_profiles import apply_voice_profile_acoustic_signature, get_voice_acoustic_profile, shape_accent_delivery

    vp_sig = get_voice_acoustic_profile(
        voice_meta.get("id") or actual_voice,
        is_cloud_fallback=bool(voice_meta.get("is_cloud_fallback")),
    )
    accent_style = str(vp_sig.get("accent_style") or "standard").strip().lower()
    rate_offset = int(vp_sig.get("rate_offset", voice_meta.get("rate_offset", voice_meta.get("base_rate", 0))) or 0)
    pitch_offset = int(vp_sig.get("pitch_offset", voice_meta.get("pitch_offset", voice_meta.get("base_pitch", 0))) or 0)

    # Incorporate active self-learning deltas from rhythmic_learner / jay_learner when tuned
    manual_speed_adj = 1.00
    manual_pitch_adj = 0
    if (voice_meta.get("id") == "jay-poetic-ai") or (actual_voice == "jay-poetic-ai"):
        try:
            from backend.jay_learner import DEFAULT_STYLE_PROFILES, jay_instance

            _j_rate, _j_pitch, _, _, _, _ = jay_instance.get_style_prosody(safe_emotion, is_misra_e_sani=False, intensity_key=safe_intensity)
            _d_prof = DEFAULT_STYLE_PROFILES.get(safe_emotion, DEFAULT_STYLE_PROFILES["neutral"])
            rate_offset += (_j_rate - int(_d_prof.get("line1_rate", -1)))
            pitch_offset += (_j_pitch - int(_d_prof.get("line1_pitch", 1)))
        except Exception:
            pass
    else:
        try:
            from backend.rhythmic_learner import DEFAULT_VOICE_PROFILE, get_voice_learned_profile

            r_prof = get_voice_learned_profile(voice_id)
            if int(r_prof.get("sample_count", 0) or 0) > 0:
                sp_bias = max(-0.08, min(0.08, float(r_prof.get("speed_bias", 0.0) or 0.0)))
                manual_speed_adj = max(0.85, min(1.15, 1.00 + sp_bias))
                m1_delta = round(float(r_prof.get("m1_pitch_bias", DEFAULT_VOICE_PROFILE["m1_pitch_bias"])) - DEFAULT_VOICE_PROFILE["m1_pitch_bias"])
                manual_pitch_adj = max(-2, min(2, int(m1_delta)))
        except Exception:
            pass

    sample_text = get_emotion_sample_line(safe_emotion)
    from backend.pronunciation_engine import apply_pronunciation_rules

    pron_vid = str(voice_meta.get("synthesis_voice_id") or voice_id) if voice_meta.get("is_cloud_fallback") else voice_id
    pron_prev = apply_pronunciation_rules(
        display_text=sample_text,
        voice_id=pron_vid,
        lexicon_entries=None,
        provider="plain",
        include_curated_defaults=True,
        voice_meta=voice_meta,
    )
    sample_spoken_in = pron_prev["plain_text"] or sample_text
    if voice_meta.get("id") == "jay-poetic-ai":
        try:
            from backend.jay_learner import jay_instance
            sample_spoken_in = jay_instance.apply_talaffuz(sample_spoken_in)
        except Exception:
            pass
    protected_prev = [
        r["spoken"] for r in (pron_prev.get("applied_rules") or [])
        if r.get("spoken")
        and (
            r.get("source") in ("per_voice_override", "learned_global", "user_per_voice", "user_global", "explicit_test")
            or str(r.get("source") or "").startswith("user_engine_")
            or r.get("mode") in ("syllable_break", "soft_breath", "ipa")
        )
    ]

    prosody = compute_emotion_prosody(
        emotion_key=safe_emotion,
        intensity_key=safe_intensity,
        is_misra_e_sani=False,
        base_rate=rate_offset,
        base_pitch=pitch_offset,
        manual_speed=safe_tempo if safe_tempo is not None else manual_speed_adj,
        manual_pitch=max(-10, min(10, manual_pitch_adj + safe_pitch_hz)),
    )
    final_pitch = prosody.final_pitch
    rate_str = prosody.rate_str
    pitch_str = prosody.pitch_str
    vol_str = getattr(prosody, "vol_str", "+0%")

    from backend.reader_accent import prepare_professional_reading

    is_cloned_voice = bool(voice_meta.get("is_cloned")) or voice_meta.get("engine") in (
        "cloned", "XTTS-v2-Clone", "local_indicf5", "local_chatterbox", "cloud_clone", "elevenlabs", "cartesia", "remote_gpu"
    )
    using_xtts = False
    raw_seg = None

    prepare_meta = dict(voice_meta)
    if is_cloned_voice:
        # 100% Cloud-only preview: route cloned/custom voices to calibrated Edge-TTS fallback (no local GPU/XTTS, $0 preview quota)
        cloud_map = resolve_cloud_voice_mapping(voice_id, prepare_meta)
        fb_id = str(prepare_meta.get("fallback_voice_id") or "").strip()
        if not fb_id or fb_id == voice_id or not ("-" in fb_id and fb_id.endswith("Neural")):
            fb_id = cloud_map["edge_voice_name"]
        prepare_meta["is_cloud_fallback"] = True
        prepare_meta["engine"] = "edge_tts"
        prepare_meta["synthesis_voice_id"] = fb_id
        actual_voice = fb_id
    elif engine in ("local_veena", "local_svara"):
        cloud_meta = resolve_local_indic_cloud_fallback(prepare_meta)
        prepare_meta = cloud_meta
        engine = "edge_tts"
        actual_voice = str(cloud_meta["synthesis_voice_id"])
    elif engine == "azure_speech":
        cloud_map = resolve_cloud_voice_mapping(voice_id, prepare_meta)
        engine = "edge_tts"
        actual_voice = cloud_map["edge_voice_name"]
        prepare_meta["engine"] = "edge_tts"
        prepare_meta["synthesis_voice_id"] = actual_voice

    preview_engine = "edge-tts"
    if raw_seg is None:
        if prepare_meta.get("id") == "jay-poetic-ai" and actual_voice == "jay-poetic-ai":
            actual_voice = "hi-IN-MadhurNeural"
            prepare_meta["synthesis_voice_id"] = actual_voice
        if str(prepare_meta.get("engine") or engine or "edge_tts") in ("edge_tts", "edge-tts", ""):
            from backend.edge_tts_diction import prepare_edge_tts_spoken_text
            text_to_speak, _ = prepare_edge_tts_spoken_text(
                sample_spoken_in,
                voice=actual_voice,
                voice_meta=prepare_meta,
                protected_terms=protected_prev,
                content_mode="poem",
            )
        else:
            text_to_speak, _ = prepare_professional_reading(sample_spoken_in, prepare_meta, protected_terms=protected_prev)
            if accent_style != "standard":
                text_to_speak = shape_accent_delivery(text_to_speak, accent_style, content_mode="poem")

        from backend.tts_engine import synthesize_short_preview_with_fallback

        raw_seg, preview_engine, _ = await synthesize_short_preview_with_fallback(
            text=text_to_speak,
            voice_id=str(prepare_meta.get("id") or voice_id),
            edge_voice=actual_voice,
            voice_meta=prepare_meta,
            rate_str=rate_str,
            pitch_str=pitch_str,
            volume_str=vol_str,
            source_text=sample_spoken_in,
            speaking_rate=getattr(prosody, "final_speed", None),
            allow_paid_fallback=bool(allow_paid_fallback),
            google_api_key=google_api_key,
            azure_api_key=azure_api_key,
            azure_region=azure_region,
            allow_quota_debit=allow_quota_debit,
        )

    from backend.emotion_engine import apply_emotion_dsp
    from backend.tts_engine import apply_universal_crisp_warmth_dsp, loudnorm_speech_to_lufs
    base_sr = 48000 if preview_engine in ("azure-f0", "google-chirp3-hd", "edge-tts") else 44100
    processed = raw_seg.set_frame_rate(base_sr).set_channels(1)
    processed = apply_voice_profile_acoustic_signature(processed, prepare_meta, using_xtts=using_xtts)
    if base_sr == 48000 and int(getattr(processed, "frame_rate", 44100) or 44100) != 48000:
        processed = processed.set_frame_rate(48000).set_channels(1)
    processed, _, _ = apply_universal_crisp_warmth_dsp(
        processed,
        voice_meta=prepare_meta,
        is_voice1=False,
        pitch_hz=safe_pitch_hz,
        tts_engine=preview_engine,
        sample_rate=base_sr,
    )
    processed = loudnorm_speech_to_lufs(processed, target_lufs=-16.0, target_sample_rate=base_sr)
    mastered = apply_emotion_dsp(
        segment=processed,
        emotion_key=safe_emotion,
        intensity_key=safe_intensity,
        is_cloned=is_cloned_voice,
        pitch_delta_hz=final_pitch
    )
    mastered = mastered.fade_in(50).fade_out(150)

    mastered.export(str(preview_file), format="mp3", bitrate="192k")

    # If neutral balanced, also save base name for fallback compatibility
    if safe_emotion == "neutral" and safe_intensity == "balanced":
        try:
            base_p = PREVIEWS_DIR / f"{safe_name}.mp3"
            await asyncio.to_thread(shutil.copyfile, str(preview_file), str(base_p))
        except Exception:
            pass

    return preview_file

