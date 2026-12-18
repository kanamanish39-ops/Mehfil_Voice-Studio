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
from backend.kavya_profile import (
    KAVYA_PROFILE,
    _is_forbidden_kavya_actor,
    apply_kavya_mehfil_mastering,
    apply_kavya_talaffuz,
    build_kavya_recitation_plan,
    equalize_kavya_segments_cadence,
    is_kavya_mehfil_voice,
    resolve_kavya_single_actor,
)
from backend.emotion_engine import (
    get_emotion_sample_line,
    compute_emotion_prosody,
    compute_kavya_signature_prosody,
    calibrate_kavya_edge_tts_prosody,
    get_kavya_signature_pause_timings,
    apply_kavya_signature_mastering,
    find_emotion_clone_clip,
    apply_human_phrase_expression,
    create_emotional_pause_segment,
    shape_line_for_recitation_method,
)

# Ensure ffmpeg
setup_ffmpeg()

# Storage Paths
PREVIEWS_DIR = DATA_DIR / "previews"
CACHE_FILE = DATA_DIR / "voices_cache.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)

# Signature line used for instant voice previews
SIGNATURE_PREVIEW_LINE_HINDI = "मेरी मुस्कान के पीछे भी, एक राज़ है..."

# Strict Indian Locales Allowed (Purging all foreign/US and English-accented en-IN models; Hindi & Urdu only)
INDIAN_ALLOWED_LOCALES = {"hi-IN", "ur-IN", "ur-PK"}

_VOICE_CATALOG_SCHEMA_VERSION = 4

def _build_curated_personas() -> Dict[str, Dict[str, Any]]:
    from backend.poetry_voice_trainer import get_all_personas

    out: Dict[str, Dict[str, Any]] = {}
    for p in get_all_personas():
        item = dict(p)
        out[item["id"]] = item
    return out


# Backward-compatible helper name for any external imports
_build_male_curated_personas = _build_curated_personas


# Curated Native Poetic Voice Roster (5 Male Personas + Locked Kavya + Mehfil Poetess Kavya + Distinct Female Personas + Local Models)
CURATED_POETIC_METADATA: Dict[str, Dict[str, Any]] = {
    **_build_curated_personas(),
    "kavya-mehfil-poetess": {
        "id": "kavya-mehfil-poetess",
        "name": "Kavya (काव्या)",
        "short_name": "Kavya (काव्या)",
        "display_name": "Kavya (काव्या) — Clear Indian Soprano",
        "gender": "Female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi / Urdu",
        "languages": ["hindi", "urdu"],
        "group": "Native Poetic Voices",
        "timbre_label": "Clear Indian Soprano",
        "timbre_profile": "clear_soprano",
        "native_script_label": "Dotted Devanagari",
        "target_script": "devanagari",
        "compiler": "hi_in_kavya_mehfil",
        "engine": "edge_tts",
        "preferred_actors": list(KAVYA_PROFILE.actor_priority),
        "synthesis_voice_id": resolve_kavya_single_actor(),
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "persona": (
            "Clear Indian Soprano poetess — single-timbre native Hindi soprano actor "
            "(hi-IN-KavyaNeural -> hi-IN-AartiNeural -> hi-IN-SwaraNeural, excluding en-IN-* and Multilingual), "
            "+3Hz base pitch, -5% rate, +2% volume, +2Hz/-1Hz couplet contour (+5Hz/+2Hz), "
            "pitch-preserving cadence smoothing, 650ms/1400ms waqfa, 95ms room tail, "
            "-16.0 LUFS + silky soprano EQ (3.2kHz/6.2kHz) + +0.2dB."
        ),
        "rate": KAVYA_PROFILE.base_rate_str,
        "pitch": KAVYA_PROFILE.base_pitch_str,
        "volume": KAVYA_PROFILE.base_volume_str,
        "rate_offset": KAVYA_PROFILE.base_rate,
        "pitch_offset": KAVYA_PROFILE.base_pitch,
        "base_rate": KAVYA_PROFILE.base_rate,
        "base_pitch": KAVYA_PROFILE.base_pitch,
        "base_volume": KAVYA_PROFILE.base_volume,
        "misra_ula_pitch_lift": KAVYA_PROFILE.misra_ula_pitch_lift,
        "misra_sani_pitch_drop": KAVYA_PROFILE.misra_sani_pitch_drop,
        "pitch_semitones": 0.25,
        "waqfa_scale": 1.0,
        "caesura_pause_ms": 350,
        "misra_pause_ms": KAVYA_PROFILE.inter_line_pause_ms,
        "sher_pause_ms": KAVYA_PROFILE.inter_couplet_pause_ms,
        "room_tail_preserve_ms": KAVYA_PROFILE.room_tail_preserve_ms,
        "eq_filter": KAVYA_PROFILE.soprano_eq_filter,
        "post_eq_gain_db": KAVYA_PROFILE.post_eq_gain_db,
        "target_lufs": KAVYA_PROFILE.target_lufs,
        "poetic_score": 100,
        "is_poetic_pick": True,
        "owner_only": True,
        "owner_lock_reason": "Owner Instagram Only",
        "badge": "CLEAR SOPRANO • HI-IN",
        "aliases": ["kavya-mehfil-poetess", "kavya-mehfil", "kavya_mehfil_poetess"],
        "tags": ["kavya", "mehfil", "poetess", "hindi", "urdu", "soprano", "female", "poetic_pick"],
    },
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
    # Retired en-IN-AnanyaNeural alias preserved only for legacy resolution -> maps to native Urdu Gul in LEGACY_VOICE_ALIASES
}

# Add Local GPU Poetic Voices into CURATED_POETIC_METADATA cleanly (Kavya stays locked; female Edge personas live in voice_personas.json)
CURATED_POETIC_METADATA.update({
    # --- LOCAL MULTILINGUAL INDIAN GPU VOICES (VEENA 24kHz & SVARA RASA) ---
    "veena-agastya": {
        "name": "Agastya (अगस्त्य) — Veena Urdu/Hindi",
        "short_name": "Agastya",
        "display_name": "Agastya (अगस्त्य) — Veena Urdu/Hindi",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Urdu / Hindi",
        "languages": ["hindi", "urdu"],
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
        "name": "Kavya (काव्या) — Lyric Soprano (hi-IN)",
        "short_name": "Kavya",
        "display_name": "Kavya (काव्या) — Lyric Soprano (hi-IN)",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Urdu / Hindi",
        "languages": ["hindi", "urdu"],
        "group": "Native Poetic Voices",
        "persona": "Lyric Soprano — high, clear, crystalline female timbre for expressive Hindi & Urdu shayari (0.91x, +4Hz)",
        "timbre_label": "Soprano — High & Clear",
        "engine": "local_veena",
        "rate": "-9%",
        "pitch": "+4Hz",
        "rate_offset": -9,
        "pitch_offset": 4,
        "base_rate": -9,
        "base_pitch": 4,
        "pitch_semitones": 0.0,
        "timbre_profile": "lyric_soprano",
        "waqfa_scale": 1.00,
        "compiler": "indic_veena",
        "poetic_score": 98,
        "is_poetic_pick": True,
        "owner_only": True,
        "owner_lock_reason": "Owner Instagram Only",
        "synthesis_voice_id": "kavya",
        "fallback_voice_id": "hi-IN-SwaraNeural",
        "badge": "OWNER STUDIO • SOPRANO",
        "tags": ["veena", "kavya", "soprano", "hindi", "urdu", "hinglish", "multilingual", "local", "female", "poetic_pick"]
    },
    "veena-maitri": {
        "name": "Maitri (मैत्री) — Veena Soft Poetic",
        "short_name": "Maitri",
        "display_name": "Maitri (मैत्री) — Veena Soft Poetic",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi / Urdu",
        "languages": ["hindi"],
        "group": "Native Poetic Voices",
        "persona": "Local GPU Veena 24kHz gentle Indian female voice — delicate, intimate late-night Hindi & Urdu diction",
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
        "fallback_voice_id": "ur-IN-GulNeural",
        "badge": "LOCAL GPU • VEENA 24K",
        "tags": ["veena", "maitri", "hindi", "multilingual", "local", "female", "poetic_pick"]
    },
    "veena-vinaya": {
        "name": "Vinaya (विनया) — Veena Warm Mature",
        "short_name": "Vinaya",
        "display_name": "Vinaya (विनया) — Veena Warm Mature",
        "gender": "female",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi / Urdu",
        "languages": ["hindi"],
        "group": "Native Poetic Voices",
        "persona": "Local GPU Veena 24kHz grounded contralto narrator — reflective depth for literary Hindi & Urdu poetry",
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
        "fallback_voice_id": "ur-PK-UzmaNeural",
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
        "language_label": "Hindi",
        "languages": ["hindi"],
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
        "language_label": "Hindi",
        "languages": ["hindi"],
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
        "fallback_voice_id": "ur-IN-GulNeural",
        "badge": "LOCAL GPU • SVARA RASA",
        "tags": ["svara", "hindi", "rasa", "emotion", "multilingual", "local", "female", "poetic_pick"]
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
        "timbre_label": "Soprano — High & Clear",
        "rate": "-9%",
        "pitch": "+4Hz",
        "rate_offset": -9,
        "pitch_offset": 4,
        "badge": "CLOUD NEURAL • KAVYA SOPRANO",
    },
    "veena-maitri": {
        "synthesis_voice_id": "ur-IN-GulNeural",
        "locale": "ur-IN",
        "language": "Urdu",
        "compiler": "ur_script",
        "badge": "CLOUD NEURAL • MAITRI URDU/HINDI",
    },
    "veena-vinaya": {
        "synthesis_voice_id": "ur-PK-UzmaNeural",
        "locale": "ur-PK",
        "language": "Urdu",
        "compiler": "ur_script",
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
        "synthesis_voice_id": "ur-IN-GulNeural",
        "locale": "ur-IN",
        "language": "Urdu",
        "compiler": "ur_script",
        "badge": "CLOUD NEURAL • SVARA UR F",
    },
    "svara-en-in-male": {
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "locale": "ur-IN",
        "language": "Urdu",
        "compiler": "ur_script",
        "badge": "CLOUD NEURAL • SVARA UR M",
    },
    "svara-en-in-female": {
        "synthesis_voice_id": "ur-IN-GulNeural",
        "locale": "ur-IN",
        "language": "Urdu",
        "compiler": "ur_script",
        "badge": "CLOUD NEURAL • SVARA UR F",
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
            actor = "ur-IN-SalmanNeural" if gender == "male" else "ur-IN-GulNeural"
            mapped = {"synthesis_voice_id": actor, "locale": "ur-IN", "language": "Urdu", "compiler": "ur_script", "badge": "CLOUD NEURAL"}
        elif gender == "male" and (locale.startswith("ur") or has_urdu):
            mapped = {"synthesis_voice_id": "ur-IN-SalmanNeural", "locale": "ur-IN", "language": "Urdu", "compiler": "ur_script", "badge": "CLOUD NEURAL"}
        elif gender == "male":
            mapped = {"synthesis_voice_id": "ur-PK-AsadNeural", "locale": "ur-PK", "language": "Urdu", "compiler": "ur_script", "badge": "CLOUD NEURAL"}
        elif locale.startswith("ur") or has_urdu:
            mapped = {"synthesis_voice_id": "ur-IN-GulNeural", "locale": "ur-IN", "language": "Urdu", "compiler": "ur_script", "badge": "CLOUD NEURAL"}
        else:
            mapped = {"synthesis_voice_id": "ur-PK-UzmaNeural", "locale": "ur-PK", "language": "Urdu", "compiler": "ur_script", "badge": "CLOUD NEURAL"}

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


# Raw/redundant male, female & regional IDs hidden from duplicate card rendering while staying resolvable via LEGACY_VOICE_ALIASES
REMOVED_TWIN_IDS = {
    "hi-IN-MadhurNeural",
    "ur-IN-SalmanNeural",
    "ur-PK-AsadNeural",
    "en-IN-PrabhatNeural",
    "en-IN-AaravNeural",
    "kabir_mehfil",
    "dhruv",
    "dhruv_cloned",
    "dhruv-indian-narrator",
    "dhruv-narrator",
    "kabir-dramatic",
    "kabir-dramatic-narrator",
    "jay-poetic-ai",
    "en-IN-NeerjaExpressiveNeural",
    "hi-IN-SwaraNeural",
    "ur-IN-GulNeural",
    "ur-PK-UzmaNeural",
    "en-IN-NeerjaNeural",
    "en-IN-AnanyaNeural",
    "hi-IN-AnanyaNeural",
    "meera_raat",
    "meera-classical",
    "en-IN-VeenaNeural",
    "hi-IN-KavyaNeural",
    "hi-IN-AartiNeural",
    "svara-en-in-male",
    "svara-en-in-female",
    "mr-IN-ManoharNeural",
    "mr-IN-AarohiNeural",
}

# Legacy & Persona Short-Key Alias Mapping (Retired en-IN actors route cleanly to native Urdu/Hindi voices; Kavya untouched)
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
    "en-IN-PrabhatNeural": "ustad_salman",
    "kabir": "ustad_salman",
    "kabir_mehfil": "ustad_salman",
    "rohan": "ustad_salman",
    "prabhat": "ustad_salman",
    "aarav": "ustad_salman",
    "en-IN-AaravNeural": "ustad_salman",
    "hi-IN-AaravNeural": "ustad_salman",
    "svara-en-in-male": "svara-hi-male",
    "dhruv": "ustad_salman",
    "dhruv-narrator": "ustad_salman",
    "dhruv-indian-narrator": "ustad_salman",
    "dhruv_cloned": "ustad_salman",
    "meera": "begum_gul",
    "meera_raat": "begum_gul",
    "meera-classical": "begum_gul",
    "en-IN-NeerjaNeural": "begum_gul",
    "neerja": "begum_gul",
    "kavya": "veena-kavya",
    "veena-kavya": "veena-kavya",
    "kavya-mehfil-poetess": "kavya-mehfil-poetess",
    "kavya-mehfil": "kavya-mehfil-poetess",
    "kavya_mehfil_poetess": "kavya-mehfil-poetess",
    "en-IN-VeenaNeural": "kavya-mehfil-poetess",
    "hi-IN-KavyaNeural": "veena-kavya",
    "hi-IN-AartiNeural": "begum_gul",
    "ananya": "begum_gul",
    "hi-IN-AnanyaNeural": "begum_gul",
    "en-IN-AnanyaNeural": "begum_gul",
    "en-IN-NeerjaExpressiveNeural": "begum_gul",
    "svara-en-in-female": "svara-hi-female",
    "swara": "devi_swara",
    "hi-IN-SwaraNeural": "devi_swara",
    "devi_swara": "devi_swara",
    "gul": "begum_gul",
    "ur-IN-GulNeural": "begum_gul",
    "begum_gul": "begum_gul",
    "begum-gul": "begum_gul",
    "begum": "begum_gul",
    "uzma": "uzma_dehlavi",
    "ur-PK-UzmaNeural": "uzma_dehlavi",
    "uzma_dehlavi": "uzma_dehlavi",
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

    if raw_lang in ("Hindi", "Urdu"):
        language = raw_lang
    elif locale.startswith("ur-") or "urdu" in lang_label:
        language = "Urdu"
    else:
        language = "Hindi"

    v["language"] = language
    if not v.get("language_label") or "hinglish" in str(v.get("language_label")).lower():
        v["language_label"] = "Hindi / Urdu" if language == "Hindi" else "Urdu"

    existing_langs = [
        str(x).strip().lower()
        for x in (v.get("languages") or [])
        if str(x).strip().lower() in {"hindi", "urdu"}
    ]
    v["languages"] = list(dict.fromkeys(existing_langs)) if existing_langs else [language.lower()]
    from backend.kavya_profile import is_owner_locked_kavya_voice
    if is_owner_locked_kavya_voice(v):
        v["owner_only"] = True
        v["owner_lock_reason"] = "Owner Instagram Only"
    else:
        v.pop("owner_only", None)
        v.pop("owner_lock_reason", None)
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

        preferred = [
            a for a in (meta.get("preferred_actors") or [])
            if a in live_edge_dict and not (v_id == "kavya-mehfil-poetess" and _is_forbidden_kavya_actor(a))
        ]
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
            from backend.voice_cloner import get_clone_worker_status
            dw_stat = get_clone_worker_status(slug=str(meta.get("slug") or v_id))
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
        elif v_id == "kavya-mehfil-poetess":
            chosen_actor = resolve_kavya_single_actor(live_edge_dict.keys() if live_edge_dict else None)
            entry["engine"] = "edge_tts"
            entry["is_live_edge"] = (chosen_actor in live_edge_dict) or not live_edge_dict
            entry["synthesis_voice_id"] = chosen_actor
            entry["fallback_voice_id"] = "hi-IN-SwaraNeural"
            entry["badge"] = meta.get("badge") or "CLEAR SOPRANO • HI-IN"
        elif preferred:
            chosen_actor = preferred[0]
            entry["engine"] = "edge_tts"
            entry["is_live_edge"] = True
            entry["synthesis_voice_id"] = chosen_actor
            entry["badge"] = meta.get("badge") or "NEURAL • 12 EMOTIONS"
        else:
            synth_actor = str(meta.get("synthesis_voice_id") or meta.get("engine_voice") or v_id)
            if v_id == "kavya-mehfil-poetess" or _is_forbidden_kavya_actor(synth_actor):
                synth_actor = resolve_kavya_single_actor(live_edge_dict.keys() if live_edge_dict else None)
            elif meta.get("preferred_actors"):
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
                                "room_tail_preserve_ms", "eq_filter", "post_eq_gain_db",
                                "target_lufs", "preferred_actors", "rate", "pitch", "volume",
                                "pitch_offset", "rate_offset", "base_rate", "base_pitch", "base_volume",
                                "misra_ula_pitch_lift", "misra_sani_pitch_drop",
                                "persona", "name", "short_name", "display_name", "badge",
                                "engine", "use_xtts", "is_cloned", "language", "language_label", "languages",
                                "compiler", "synthesis_voice_id", "fallback_voice_id", "tags"
                            ]:
                                if field in cur:
                                    v[field] = cur[field]
                            if v_id == "kavya-mehfil-poetess":
                                for bgm_k in ("default_soundscape_id", "default_bgm_volume_pct", "bgm_duck_db"):
                                    v.pop(bgm_k, None)
                                if _is_forbidden_kavya_actor(str(v.get("synthesis_voice_id") or "")):
                                    v["synthesis_voice_id"] = resolve_kavya_single_actor()

                        if eng in ("local_veena", "local_svara"):
                            v["is_live_edge"] = not local_indic_ready
                            v["local_runtime_available"] = local_indic_ready
                            if not local_indic_ready:
                                v["badge"] = _LOCAL_INDIC_CLOUD_FALLBACKS.get(v_id, {}).get("badge", "CLOUD NEURAL • FALLBACK")
                        v["display_name"] = v.get("display_name") or v.get("name", v.get("id"))
                        valid_voices.append(normalize_voice_metadata(v))

                # Ensure flagship distinct male & female personas stay present cleanly
                for p_id in (
                    "ustad_salman", "mirza_asad", "pandit_madhur",
                    "veena-kavya", "kavya-mehfil-poetess", "begum_gul", "uzma_dehlavi", "devi_swara",
                ):
                    if p_id in REMOVED_TWIN_IDS or p_id not in CURATED_POETIC_METADATA:
                        continue
                    existing_p = next((item for item in valid_voices if item.get("id") == p_id), None)
                    base_p = CURATED_POETIC_METADATA[p_id].copy()
                    base_p.setdefault("id", p_id)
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

_BACKGROUND_REFRESH_TASK: Optional[asyncio.Task] = None


async def _background_refresh_voices():
    global _VOICE_REGISTRY_STATE, _BACKGROUND_REFRESH_TASK
    try:
        refreshed = await fetch_and_merge_voices()
        save_voices_to_cache(refreshed)
        _VOICE_REGISTRY_STATE = refreshed
    except Exception as exc:
        logger.debug("Background voice refresh skipped: %s", exc)
    finally:
        _BACKGROUND_REFRESH_TASK = None


async def get_all_voices(force_refresh: bool = False, allow_stale: bool = False) -> Dict[str, Any]:
    """
    Main entry point: returns cached or freshly discovered Indian voice catalog.
    """
    global _VOICE_REGISTRY_STATE, _BACKGROUND_REFRESH_TASK

    if not force_refresh and _VOICE_REGISTRY_STATE and (allow_stale or not is_cache_stale(_VOICE_REGISTRY_STATE)):
        return _VOICE_REGISTRY_STATE

    cached = load_voices_from_cache()
    stale_cache = is_cache_stale(cached) if cached else True
    if not force_refresh and cached and (allow_stale or not stale_cache) and len(cached.get("voices", [])) > 5:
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
                deduped_cached.append(normalize_voice_metadata(v))
        voices_list = deduped_cached

        cached["voices"] = voices_list
        if "voices_dict" in cached:
            for leg_id, leg_meta in _LEGACY_DIRECT_METADATA.items():
                cached["voices_dict"].setdefault(leg_id, normalize_voice_metadata(leg_meta.copy()))
        cached["total_count"] = len(voices_list)
        _VOICE_REGISTRY_STATE = cached
        if allow_stale and stale_cache and _BACKGROUND_REFRESH_TASK is None:
            try:
                _BACKGROUND_REFRESH_TASK = asyncio.create_task(_background_refresh_voices())
            except RuntimeError:
                pass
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
        return dict(voices_dict[actual_id])
    if _VOICE_REGISTRY_STATE and "voices_dict" in _VOICE_REGISTRY_STATE and actual_id in _VOICE_REGISTRY_STATE["voices_dict"]:
        return dict(_VOICE_REGISTRY_STATE["voices_dict"][actual_id])

    if actual_id in CURATED_POETIC_METADATA:
        c = CURATED_POETIC_METADATA[actual_id].copy()
        c["id"] = actual_id
        c["engine"] = c.get("engine", "edge_tts")
        c["synthesis_voice_id"] = c.get("synthesis_voice_id", c.get("engine_voice", actual_id))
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

    is_kavya_sig_slug = safe_name.lower() in ("veena-kavya", "kavya", "hi-in-kavyaneural")
    pv_style = str(kwargs.get("reciter_style") or "taht_ul_lafz")
    pv_emphasis = bool(kwargs.get("mehfil_emphasis", False))
    kavya_cache_tag = f"_tahtul_v7_{pv_style}{'_rep' if pv_emphasis else ''}" if is_kavya_sig_slug else ""
    if use_canonical_sher:
        preview_file = PREVIEWS_DIR / f"sample_sher_{safe_name}{kavya_cache_tag}_dry.mp3"
    elif safe_emotion == "neutral" and safe_intensity == "balanced":
        preview_file = PREVIEWS_DIR / f"{safe_name}_{safe_emotion}_{safe_intensity}{kavya_cache_tag}.mp3"
    else:
        preview_file = PREVIEWS_DIR / f"{safe_name}_{safe_emotion}_{safe_intensity}{kavya_cache_tag}_human2.mp3"

    # Fast path: already generated (unless caller forced regeneration)
    if not kwargs.get("force_refresh") and not custom_text_override and preview_file.exists() and preview_file.stat().st_size > 1000:
        return preview_file

    # Check for legacy neutral preview if requesting neutral balanced (skip when comparing canonical sher or Soprano Kavya)
    if not is_kavya_sig_slug and not use_canonical_sher and not custom_text_override and safe_emotion == "neutral" and safe_intensity == "balanced":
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
        is_kavya_persona,
        parse_poetic_meter_units,
        prepare_text_for_voice,
    )
    from backend.voice_cloner import (
        _prepare_xtts_terminal_text,
        get_conditioned_voice_path,
        get_clone_worker_status,
        is_coqui_xtts_available,
        resolve_clone_cloud_fallback_profile,
        synthesize_via_remote_clone_worker,
        synthesize_with_xtts_clone,
    )
    from backend.voice_profiles import apply_voice_profile_acoustic_signature, get_voice_acoustic_profile

    vp_sig = get_voice_acoustic_profile(voice_meta.get("id") or actual_voice)
    rate_offset = int(vp_sig.get("rate_offset", voice_meta.get("rate_offset", voice_meta.get("base_rate", 0))) or 0)
    pitch_offset = int(vp_sig.get("pitch_offset", voice_meta.get("pitch_offset", voice_meta.get("base_pitch", 0))) or 0)

    sample_text = custom_text_override or (get_canonical_sample_sher() if use_canonical_sher else get_emotion_sample_line(safe_emotion))
    is_kavya_preview = bool(is_kavya_persona(voice_meta) or is_kavya_persona(voice_id))
    is_kavya_mehfil_preview = is_kavya_mehfil_voice(voice_meta)
    if is_kavya_mehfil_preview:
        preview_actor = str(voice_meta.get("synthesis_voice_id") or "").strip()
        if not preview_actor or _is_forbidden_kavya_actor(preview_actor):
            actual_voice = resolve_kavya_single_actor(KAVYA_PROFILE.actor_priority)
        else:
            actual_voice = preview_actor
    if is_kavya_preview:
        from backend.kavya_director_prompt import get_kavya_recitation_style_preset, resolve_kavya_recitation_style
        from backend.kavya_recitation_director import plan_kavya_recitation
        pv_style = resolve_kavya_recitation_style(kwargs.get("reciter_style"))
        pv_style_preset = get_kavya_recitation_style_preset(pv_style)
        pv_emphasis = bool(kwargs.get("mehfil_emphasis", False))
        kavya_pv_plan = plan_kavya_recitation(
            sample_text,
            style_key=pv_style,
            emotion_key=safe_emotion,
            emotion_intensity=safe_intensity,
            mehfil_emphasis=pv_emphasis,
            apply_memory=True,
            increment_memory_usage=False,
        )
        prosody = compute_kavya_signature_prosody(
            emotion_key=safe_emotion,
            intensity_key=safe_intensity,
            is_misra_e_sani=False,
            base_rate=int(pv_style_preset.get("base_rate_pct", rate_offset)),
            base_pitch=int(pv_style_preset.get("base_pitch_hz", pitch_offset)),
        )
    elif is_kavya_mehfil_preview:
        prosody = compute_emotion_prosody(
            emotion_key=safe_emotion,
            intensity_key=safe_intensity,
            is_misra_e_sani=False,
            base_rate=KAVYA_PROFILE.base_rate,
            base_pitch=KAVYA_PROFILE.base_pitch + KAVYA_PROFILE.misra_ula_pitch_lift,
            base_vol=KAVYA_PROFILE.base_volume,
        )
    else:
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
    human_expressed_per_phrase = False
    raw_seg = None

    prepare_meta = dict(voice_meta)
    if is_cloned_voice:
        clone_slug = str(prepare_meta.get("slug") or prepare_meta.get("id") or "")
        is_kavya_clone_preview = "kavya" in clone_slug.lower() or "kavya" in str(voice_id or "").lower()
        clone_stat = get_clone_worker_status(slug=clone_slug)
        if is_kavya_clone_preview or not clone_stat["online"]:
            logger.warning(
                "[TTS-CLOUD-FALLBACK] Clone '%s' routing cleanly via calibrated non-Madhur Cloud/Kavya Neural mode (%s).",
                clone_slug,
                clone_stat["message"],
            )
            prepare_meta = resolve_clone_cloud_fallback_profile(prepare_meta)
            engine = "edge_tts"
            actual_voice = str(prepare_meta["synthesis_voice_id"])
            is_cloned_voice = False
            if is_kavya_clone_preview:
                is_kavya_preview = True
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
                    slug=clone_slug,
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
                slug = prepare_meta.get("slug", clone_slug)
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
            from backend.local_indic_tts import apply_clean_atempo
            family = "veena" if engine == "local_veena" else "svara"
            text_to_speak, _ = prepare_text_for_voice(sample_text, prepare_meta, apply_memory=True, increment_memory_usage=False)
            raw_seg = await asyncio.to_thread(
                synthesize_with_local_indic_llm,
                family=family,
                speaker=actual_voice,
                text=text_to_speak,
                emotion_key=safe_emotion,
            )
            if is_kavya_preview:
                # Keep local Veena at native 1.00x tempo in dry audition previews (zero atempo smear)
                pass
    elif engine == "azure_speech":
        from backend.tts_engine import synthesize_phrase_azure_tts
        text_to_speak, _ = prepare_text_for_voice(sample_text, prepare_meta, apply_memory=True, increment_memory_usage=False)
        raw_seg = synthesize_phrase_azure_tts(
            text=text_to_speak,
            voice=actual_voice,
            rate_str=rate_str,
            pitch_str=pitch_str,
            volume_str=vol_str,
            express_style=("empathetic" if (is_kavya_preview and actual_voice == "hi-IN-SwaraNeural") else None),
        )

    if raw_seg is None:
        if prepare_meta.get("id") == "jay-poetic-ai" and actual_voice == "jay-poetic-ai":
            actual_voice = "hi-IN-MadhurNeural"
            prepare_meta["synthesis_voice_id"] = actual_voice

        async def _synth_edge_dry(
            phrase_text: str,
            is_sani: bool = False,
            clause_idx: int = 0,
            clause_cnt: int = 1,
            stanza_idx: int = 0,
            total_stanzas: int = 1,
            unit_meta: Optional[Dict[str, Any]] = None,
        ) -> AudioSegment:
            from backend.talaffuz_tutor import PoetryTalaffuzTutor
            if is_kavya_preview:
                if unit_meta and unit_meta.get("rate_str"):
                    l_rate = str(unit_meta["rate_str"])
                    l_pitch = str(unit_meta.get("pitch_str") or prosody.pitch_str)
                    l_vol = str(unit_meta.get("vol_str") or "+0%")
                    l_affect = None
                    line_prosody = prosody
                else:
                    line_prosody = compute_kavya_signature_prosody(
                        emotion_key=safe_emotion,
                        intensity_key=safe_intensity,
                        is_misra_e_sani=is_sani,
                        base_rate=rate_offset,
                        base_pitch=pitch_offset,
                    )
                    l_rate = line_prosody.rate_str
                    l_pitch = line_prosody.pitch_str
                    l_vol = getattr(line_prosody, "vol_str", "+0%")
                    l_affect = getattr(line_prosody, "affect", None)
                l_rate, l_pitch = calibrate_kavya_edge_tts_prosody(l_rate, l_pitch)
            elif is_kavya_mehfil_preview:
                k_p_num, _ = KAVYA_PROFILE.pitch_for_misra(is_misra_e_sani=is_sani)
                line_prosody = compute_emotion_prosody(
                    emotion_key="neutral",
                    intensity_key="balanced",
                    is_misra_e_sani=is_sani,
                    base_rate=KAVYA_PROFILE.base_rate,
                    base_pitch=k_p_num,
                    base_vol=KAVYA_PROFILE.base_volume,
                )
                l_rate = line_prosody.rate_str
                l_pitch = line_prosody.pitch_str
                l_vol = getattr(line_prosody, "vol_str", "+0%")
                l_affect = getattr(line_prosody, "affect", None)
            else:
                line_prosody = compute_emotion_prosody(
                    emotion_key=safe_emotion,
                    intensity_key=safe_intensity,
                    is_misra_e_sani=is_sani,
                    base_rate=rate_offset,
                    base_pitch=pitch_offset,
                    text_hint=phrase_text,
                    clause_index=clause_idx,
                    clause_count=clause_cnt,
                    stanza_index=stanza_idx,
                    total_stanzas=total_stanzas,
                )
                l_rate = line_prosody.rate_str
                l_pitch = line_prosody.pitch_str
                l_vol = getattr(line_prosody, "vol_str", "+0%")
                l_affect = getattr(line_prosody, "affect", None)
            if is_kavya_mehfil_preview:
                l_rate = KAVYA_PROFILE.base_rate_str
                _, l_pitch = KAVYA_PROFILE.pitch_for_misra(is_misra_e_sani=is_sani)
                l_vol = KAVYA_PROFILE.base_volume_str
                spoken_line = apply_kavya_talaffuz(phrase_text)
            elif is_kavya_preview:
                from backend.kavya_talaffuz import normalize_kavya_talaffuz
                spoken_line = phrase_text if (unit_meta and unit_meta.get("rate_str")) else (normalize_kavya_talaffuz(phrase_text, apply_memory=True, increment_memory_usage=False)["normalized_text"] or phrase_text)
            else:
                tutor_prep = PoetryTalaffuzTutor.prepare(
                    phrase_text,
                    prepare_meta,
                    apply_memory=True,
                    increment_memory_usage=False,
                    is_misra_e_sani=is_sani,
                )
                spoken_line = tutor_prep["wire_tts_text"] or tutor_prep["final_text"] or phrase_text
            if is_kavya_preview and not (unit_meta and unit_meta.get("is_caesura_fragment")):
                from backend.reader_accent import apply_breath_phrasing_and_closure
                spoken_line = apply_breath_phrasing_and_closure(
                    spoken_line,
                    script_type="hindi",
                    is_misra_e_sani=is_sani,
                    insert_breath_comma=True,
                    speech_mode=True,
                )
            elif safe_emotion != "neutral" and not is_kavya_mehfil_preview and not is_kavya_preview:
                spoken_line = shape_line_for_recitation_method(
                    spoken_line,
                    emotion_key=safe_emotion,
                    is_misra_e_sani=is_sani,
                    intensity_key=safe_intensity,
                )
            if actual_voice == "ur-PK-UzmaNeural" and "\u060c" in spoken_line.lower():
                spoken_line = spoken_line.replace("،", ",")
            audio_bytes = bytearray()
            last_err = None
            for attempt in range(4):
                for mode in ("full", "rate_pitch", "rate_only", "bare"):
                    if mode in ("rate_only", "bare") and attempt < 1:
                        continue
                    from backend.talaffuz_tutor import assert_native_recitation_script
                    _pv_target = "urdu" if str(actual_voice or "").startswith("ur-") else "hindi"
                    spoken_line, _ = assert_native_recitation_script(
                        spoken_line,
                        target_script=_pv_target,
                        agent_id=actual_voice,
                    )
                    kwargs_comm = {"text": spoken_line, "voice": actual_voice}
                    if mode == "full":
                        kwargs_comm.update({"rate": l_rate, "pitch": l_pitch, "volume": l_vol})
                    elif mode == "rate_pitch":
                        kwargs_comm.update({"rate": l_rate, "pitch": l_pitch})
                    elif mode == "rate_only":
                        kwargs_comm.update({"rate": l_rate})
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
                        print(f"[TTS-ERROR] Preview Communicate ({mode} attempt={attempt+1}) failed for {actual_voice} ({l_rate}/{l_pitch}): {e}")
                        await asyncio.sleep(0.2)
                if audio_bytes:
                    break
                await asyncio.sleep(0.45 * (attempt + 1))

            if not audio_bytes:
                raise RuntimeError(f"Edge-TTS preview returned empty audio for {actual_voice} (no silent Madhur fallback): {last_err}")
            from backend.tts_engine import strip_dead_air_silence
            seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format="mp3").set_frame_rate(44100).set_channels(1)
            seg = strip_dead_air_silence(
                seg,
                keep_tail_ms=(KAVYA_PROFILE.room_tail_preserve_ms if is_kavya_mehfil_preview else 90),
                silence_thresh=-48,
            )
            if safe_emotion != "neutral" and not is_kavya_preview and not is_kavya_mehfil_preview:
                seg = apply_human_phrase_expression(
                    seg,
                    emotion_key=safe_emotion,
                    intensity_key=safe_intensity,
                    is_misra_e_sani=is_sani,
                    affect=l_affect,
                    seed_text=phrase_text,
                )
            return seg

        if is_kavya_mehfil_preview:
            units = build_kavya_recitation_plan(sample_text)["units"]
            preview_timeline: List[Tuple[str, Any, str]] = []
            for u in units:
                if u.get("type") == "phrase" and (u.get("tts_text") or u.get("text")):
                    tts_line = str(u.get("tts_text") or u.get("text"))
                    seg = await _synth_edge_dry(tts_line, is_sani=bool(u.get("is_misra_e_sani")))
                    seg = seg.set_frame_rate(44100).set_channels(1)
                    preview_timeline.append(("phrase", seg, tts_line))
                elif u.get("type") == "pause":
                    preview_timeline.append(
                        ("pause", int(u.get("duration_ms") or KAVYA_PROFILE.inter_line_pause_ms), "")
                    )
            phrase_pairs = [(p[1], p[2]) for p in preview_timeline if p[0] == "phrase"]
            eq_preview = iter(equalize_kavya_segments_cadence(phrase_pairs, speed_multiplier=1.0))
            stitched = AudioSegment.silent(duration=80, frame_rate=44100).set_channels(1)
            for kind, payload, _ in preview_timeline:
                if kind == "phrase":
                    stitched = stitched + next(eq_preview, payload)
                else:
                    stitched = stitched + AudioSegment.silent(duration=int(payload), frame_rate=44100).set_channels(1)
            stitched += AudioSegment.silent(duration=150, frame_rate=44100).set_channels(1)
            raw_seg = stitched
        elif is_kavya_preview or "\n" in sample_text or "।" in sample_text or "," in sample_text:
            if is_kavya_preview:
                units = list(kavya_pv_plan.get("units") or [])
            else:
                from backend.poetic_flow_director import build_flow_recitation_units, plan_poetic_flow
                units = build_flow_recitation_units(
                    plan_poetic_flow(
                        sample_text,
                        emotion_key=safe_emotion,
                        emotion_intensity=safe_intensity,
                        is_kavya=False,
                    )
                )
            stitched = AudioSegment.silent(duration=200 if is_kavya_preview else 60, frame_rate=44100).set_channels(1)
            has_spoken = False
            last_hint = sample_text
            last_sani = False
            for u in units:
                if u.get("type") == "phrase" and u.get("text"):
                    last_hint = u["text"]
                    last_sani = bool(u.get("is_misra_e_sani"))
                    seg = await _synth_edge_dry(
                        u["text"],
                        is_sani=last_sani,
                        clause_idx=int(u.get("clause_index", 0) or 0),
                        clause_cnt=int(u.get("clause_count", 1) or 1),
                        stanza_idx=int(u.get("stanza_index", 0) or 0),
                        total_stanzas=int(u.get("total_stanzas", 1) or 1),
                        unit_meta=u,
                    )
                    seg = seg.set_frame_rate(44100).set_channels(1)
                    if is_kavya_preview and u.get("is_repeat_misra"):
                        seg = seg.apply_gain(float(u.get("repeat_gain_db", -2.0) or -2.0))
                    stitched = stitched.append(seg, crossfade=15) if (has_spoken and len(stitched) > 80 and len(seg) > 40) else (stitched + seg)
                    has_spoken = True
                elif u.get("type") == "pause":
                    p_type = str(u.get("pause_type") or "misra")
                    p_dur = int(u.get("duration_ms") or 300)
                    if is_kavya_preview:
                        if u.get("duration_ms") is not None and bool(u.get("preserve_flow_duration")):
                            p_dur = int(u["duration_ms"])
                        else:
                            k_c, k_m, k_s = get_kavya_signature_pause_timings(
                                safe_emotion,
                                safe_intensity,
                                style_key=kwargs.get("reciter_style"),
                            )
                            p_dur = k_c if p_type in ("caesura", "enjambment") else (k_s if (p_type == "sher" or last_sani) else k_m)
                        stitched += AudioSegment.silent(duration=p_dur, frame_rate=44100).set_channels(1)
                    else:
                        if p_type in ("caesura", "enjambment"):
                            p_dur = max(90, p_dur - 45)
                        if safe_emotion != "neutral" and p_type not in ("caesura", "enjambment") and p_dur >= 400:
                            stitched += create_emotional_pause_segment(
                                duration_ms=p_dur,
                                emotion_key=safe_emotion,
                                intensity_key=safe_intensity,
                                pause_type=p_type,
                                phrase_hint=str(u.get("phrase_hint") or last_hint or ""),
                            )
                        else:
                            stitched += AudioSegment.silent(duration=p_dur, frame_rate=44100).set_channels(1)
            stitched += AudioSegment.silent(duration=200 if is_kavya_preview else 150, frame_rate=44100).set_channels(1)
            raw_seg = stitched
        else:
            raw_seg = await _synth_edge_dry(sample_text, is_sani=False)
        human_expressed_per_phrase = True

    from backend.emotion_engine import apply_emotion_dsp
    processed = raw_seg.set_frame_rate(44100).set_channels(1)
    if safe_emotion != "neutral" and not human_expressed_per_phrase and not is_kavya_preview:
        processed = apply_human_phrase_expression(
            processed,
            emotion_key=safe_emotion,
            intensity_key=safe_intensity,
            is_misra_e_sani=True,
            seed_text=sample_text,
        )
    processed = apply_voice_profile_acoustic_signature(processed, prepare_meta, using_xtts=using_xtts)
    if is_kavya_preview:
        mastered = apply_kavya_signature_mastering(
            segment=processed,
            emotion_key=safe_emotion,
            intensity_key=safe_intensity,
            pitch_hz=final_pitch,
            apply_loudnorm=True,
            reciter_style=kwargs.get("reciter_style"),
            engine_backend=("edge_tts" if engine == "edge_tts" else "local_veena"),
        )
    elif is_kavya_mehfil_preview:
        mastered = apply_kavya_mehfil_mastering(processed)
    else:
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


async def generate_canonical_sher_audition(
    voice_id: str,
    force_refresh: bool = False,
    *,
    reciter_style: str = "taht_ul_lafz",
    mehfil_emphasis: bool = False,
) -> Path:
    """Generates a dry-vocal canonical sher sample audition for side-by-side voice comparison."""
    return await generate_voice_preview(
        voice_id=voice_id,
        emotion="neutral",
        emotion_intensity="balanced",
        sample_sher=True,
        force_refresh=force_refresh,
        reciter_style=reciter_style,
        mehfil_emphasis=mehfil_emphasis,
    )

