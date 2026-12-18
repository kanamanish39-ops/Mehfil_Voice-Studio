"""
Mehfil Voice Studio - Crikk-Style Expressive Indian Voice Personas
==================================================================
Curates popular Hindi/Urdu/Hinglish expressive storytelling personas
with 2-tier keyless resolution:
- Priority 1: Local reference clone override (backend/voices/<slug>.*)
- Priority 2: Distinct native Indian neural mapping (Edge-TTS) with signature prosody
"""

import re
from pathlib import Path
from typing import Dict, Any, List, Optional
from backend.config import BASE_DIR

VOICES_DIR = BASE_DIR / "backend" / "voices"
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac"}

# Curated Expressive Indian Personas Lineup (Distinct Actors, Timbres & Lehjas)
CRIKK_INDIAN_PERSONAS: List[Dict[str, Any]] = [
    # 1. Dhruv - Original Intimate Poetic Narrator (Edge-TTS hi-IN-MadhurNeural — zero XTTS clone!)
    {
        "slug": "dhruv",
        "id": "dhruv-indian-narrator",
        "aliases": ["dhruv", "dhruv-narrator"],
        "name": "Dhruv (ध्रुव)",
        "short_name": "Dhruv",
        "display_name": "Dhruv (ध्रुव) — Intimate Poetic Narrator",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi",
        "languages": ["hindi", "urdu"],
        "group": "Native Poetic Voices",
        "persona": "Original intimate close-mic poetic narrator on native Edge-TTS (hi-IN-MadhurNeural, -4% rate, +2Hz, 560/1300ms waqfa)",
        "timbre": "Intimate Poetic Narrator • 12 Emotions",
        "timbre_profile": "poetic_tenor",
        "rate_offset": -4,
        "pitch_offset": 2,
        "base_rate": -4,
        "base_pitch": 2,
        "preferred_neural_voices": ["hi-IN-MadhurNeural"],
        "fallback_neural_voice": "hi-IN-MadhurNeural",
        "fallback_voice_id": "hi-IN-MadhurNeural",
        "compiler": "hi_in_sahityik",
        "is_poetic_pick": True,
        "poetic_score": 99,
        "tags": ["dhruv", "male", "crikk", "storyteller", "hindi", "urdu", "poetic_pick"]
    },
    # 2. Kabir - Deep Classical Ghazal & Mushaira Narrator (ur-PK-AsadNeural + Perso-Arabic Urdu Script Compiler)
    {
        "slug": "kabir",
        "id": "kabir-dramatic-narrator",
        "aliases": ["kabir", "kabir-dramatic", "ur-PK-AsadNeural"],
        "name": "Kabir (कबीर)",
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
        "rate_offset": -2,
        "pitch_offset": -1,
        "base_rate": -2,
        "base_pitch": -1,
        "preferred_neural_voices": ["ur-PK-AsadNeural", "ur-IN-SalmanNeural"],
        "fallback_neural_voice": "ur-PK-AsadNeural",
        "fallback_voice_id": "ur-PK-AsadNeural",
        "compiler": "ur_script",
        "is_poetic_pick": True,
        "poetic_score": 98,
        "tags": ["kabir", "male", "mushaira", "ghazal", "urdu", "hindi", "poetic_pick"]
    }
]

def find_local_clone_reference(slug: str) -> Optional[Path]:
    """
    Priority 1 Resolution for user-added custom clones (e.g. backend/voices/arjun.mp3).
    Excludes Dhruv so Dhruv always uses its clean original Edge-TTS neural voice.
    """
    s = slug.lower().replace(" ", "_")
    if re.search(r"d\s*h?\s*r\s*u\s*v", s):
        return None

    for ext in AUDIO_EXTS:
        cand = VOICES_DIR / f"{s}{ext}"
        if cand.exists() and cand.stat().st_size > 1000:
            return cand

    subfolder = VOICES_DIR / s
    if subfolder.is_dir():
        for cand in subfolder.glob("*"):
            if cand.suffix.lower() in AUDIO_EXTS and cand.stat().st_size > 1000:
                return cand

    return None

def resolve_crikk_personas(available_edge_names: Optional[set] = None) -> List[Dict[str, Any]]:
    """
    Resolves Crikk-style personas cleanly using native Indian Edge-TTS neural actors:
    - Dhruv: Original hi-IN-MadhurNeural intimate poetic voice (-4% rate, +2Hz, 560/1300ms waqfa)
    - Kabir: ur-PK-AsadNeural paired with Perso-Arabic Urdu script
    """
    resolved: List[Dict[str, Any]] = []
    edge_names = available_edge_names or set()

    for item in CRIKK_INDIAN_PERSONAS:
        entry = item.copy()
        slug = entry.get("slug", "")

        clone_clip = find_local_clone_reference(slug)
        if clone_clip:
            entry["engine"] = "cloned"
            entry["is_cloned"] = True
            entry["source_clip"] = str(clone_clip)
            entry["badge"] = "CLONED • 12 EMOTIONS"
            entry["synthesis_voice_id"] = entry.get("fallback_neural_voice", "hi-IN-MadhurNeural")
        else:
            entry["engine"] = "edge_tts"
            entry["is_cloned"] = False
            preferred_list = entry.get("preferred_neural_voices") or [entry.get("fallback_neural_voice", "hi-IN-MadhurNeural")]
            chosen = None
            for cand in preferred_list:
                if not edge_names or cand in edge_names:
                    chosen = cand
                    break
            if not chosen:
                chosen = entry.get("fallback_neural_voice") or ("hi-IN-MadhurNeural" if entry.get("gender") == "male" else "hi-IN-SwaraNeural")
            entry["synthesis_voice_id"] = chosen
            entry["badge"] = "EXPRESSIVE • 12 EMOTIONS"

        resolved.append(entry)

    return resolved
