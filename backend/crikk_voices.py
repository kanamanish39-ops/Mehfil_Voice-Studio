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
from backend.config import BASE_DIR, VOICES_DIR

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac"}

# Curated Expressive Indian Personas Lineup (Distinct Actors, Timbres & Lehjas)
CRIKK_INDIAN_PERSONAS: List[Dict[str, Any]] = [
    # 1. Dhruv - Custom Neural / Local Cloned Reciter (XTTS / F5-TTS / RVC worker; NEVER falls back to Madhur!)
    {
        "slug": "dhruv",
        "id": "dhruv_cloned",
        "aliases": ["dhruv", "dhruv-narrator", "dhruv-indian-narrator"],
        "name": "Dhruv (ध्रुव) — Custom Neural Cloned Reciter",
        "short_name": "Dhruv",
        "display_name": "Dhruv (ध्रुव) — Custom Neural Cloned Reciter",
        "gender": "male",
        "locale": "hi-IN",
        "language": "Hindi",
        "language_label": "Hindi / Urdu",
        "languages": ["hindi", "urdu"],
        "group": "Signature Male Personas",
        "persona": "Custom Neural / Local Cloned Reciter wired directly to XTTS-v2 / F5-TTS / RVC worker (dhruv.mp3 reference) — zero silent Madhur fallback",
        "timbre": "Custom Clone • XTTS / RVC Worker",
        "timbre_label": "Custom Clone",
        "timbre_profile": "baritone_poetic",
        "native_script_label": "XTTS / RVC Worker",
        "target_script": "devanagari",
        "rate_offset": -4,
        "pitch_offset": 1,
        "base_rate": -4,
        "base_pitch": 1,
        "engine": "XTTS-v2-Clone",
        "use_xtts": True,
        "is_cloned": True,
        "preferred_neural_voices": [],
        "fallback_neural_voice": None,
        "fallback_voice_id": None,
        "compiler": "xtts_v2",
        "is_poetic_pick": True,
        "poetic_score": 99,
        "tags": ["dhruv", "male", "cloned", "xtts", "rvc", "hindi", "urdu", "poetic_pick"]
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
    Priority 1 Resolution for user-added custom clones (e.g. backend/voices/dhruv.mp3 or arjun.mp3).
    """
    s = slug.lower().replace(" ", "_")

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
    Resolves Crikk-style personas cleanly without silent fallback to hi-IN-MadhurNeural:
    - dhruv_cloned: Wired directly to local/remote clone worker (Online vs Offline health badge)
    - kabir-dramatic-narrator / mirza_asad: ur-PK-AsadNeural paired with Urdu Nastaliq script
    """
    from backend.voice_cloner import get_dhruv_clone_worker_status

    resolved: List[Dict[str, Any]] = []
    edge_names = available_edge_names or set()
    clone_status = get_dhruv_clone_worker_status()

    for item in CRIKK_INDIAN_PERSONAS:
        entry = item.copy()
        slug = entry.get("slug", "")

        if slug == "dhruv" or entry.get("engine") == "XTTS-v2-Clone":
            clone_clip = find_local_clone_reference("dhruv")
            entry["engine"] = "XTTS-v2-Clone"
            entry["is_cloned"] = True
            entry["use_xtts"] = True
            entry["synthesis_voice_id"] = "XTTS-v2-Clone"
            entry["fallback_voice_id"] = None
            entry["fallback_neural_voice"] = None
            if clone_clip:
                entry["source_clip"] = str(clone_clip)
            entry["worker_status"] = clone_status["status"]
            entry["worker_online"] = clone_status["online"]
            entry["worker_backend"] = clone_status["backend"]
            entry["worker_message"] = clone_status["message"]
            entry["badge"] = (
                "CLONE WORKER • ONLINE" if clone_status["online"] else "CLONE WORKER • OFFLINE"
            )
        else:
            clone_clip = find_local_clone_reference(slug)
            if clone_clip:
                entry["engine"] = "cloned"
                entry["is_cloned"] = True
                entry["source_clip"] = str(clone_clip)
                entry["badge"] = "CLONED • 12 EMOTIONS"
                entry["synthesis_voice_id"] = entry.get("fallback_neural_voice")
            else:
                entry["engine"] = "edge_tts"
                entry["is_cloned"] = False
                preferred_list = [
                    c for c in (entry.get("preferred_neural_voices") or []) if c
                ]
                chosen = None
                for cand in preferred_list:
                    if not edge_names or cand in edge_names:
                        chosen = cand
                        break
                if not chosen:
                    chosen = entry.get("fallback_neural_voice")
                    if not chosen:
                        print(f"[VOICE-REGISTRY-WARN] No live preferred neural voice for '{entry.get('id')}' and refusing silent Madhur fallback.")
                entry["synthesis_voice_id"] = chosen
                entry["badge"] = "EXPRESSIVE • 12 EMOTIONS"

        resolved.append(entry)

    return resolved
