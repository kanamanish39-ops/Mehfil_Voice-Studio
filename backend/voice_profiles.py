"""
Mehfil Voice Studio - Distinct Actor, Timbre & Lehja Profiles
=============================================================
Separates every studio voice by neural actor, base rate/pitch register,
couplet waqfa cadence, and subtle clean 44.1kHz parametric chest/warmth EQ
(STRICTLY ZERO asetrate or speed-warping pitch hacks).
"""

import io
import subprocess
from typing import Any, Dict, Optional
from pydub import AudioSegment

from backend.config import FFMPEG_PATH

# Distinct calibration per voice (never assign identical settings across two cards)
DISTINCT_VOICE_ACOUSTIC_PROFILES: Dict[str, Dict[str, Any]] = {
    # --- MALE VOICE ROSTER ---
    # 1. Madhur: Pure uncolored Akashvani Sahityik Hindi reader (zero DSP filters)
    "hi-IN-MadhurNeural": {
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "rate_offset": 0,
        "pitch_offset": 0,
        "waqfa_scale": 1.00,
        "eq_filter": "",
        "compiler": "hi_in_sahityik",
    },
    # 2. Jay: Dilli-Awadhi Hindustani Shayar (chest warmth + lingering couplet cadence 650/1500ms)
    "jay-poetic-ai": {
        "preferred_actors": ["hi-IN-ArjunNeural", "hi-IN-KunalNeural", "hi-IN-MadhurNeural"],
        "rate_offset": -7,
        "pitch_offset": -4,
        "waqfa_scale": 1.00,
        "misra_pause_override": 650,
        "sher_pause_override": 1500,
        "eq_filter": "equalizer=f=160:t=q:w=1.0:g=4.0,treble=g=-2.5:f=4200",
        "compiler": "hi_in_jay",
    },
    # 3. Dhruv: Original Intimate Close-Mic Poetic Narrator (Edge-TTS hi-IN-MadhurNeural — brighter intimate tenor lift)
    "dhruv-indian-narrator": {
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "rate_offset": -4,
        "pitch_offset": 2,
        "waqfa_scale": 1.04,
        "misra_pause_override": 560,
        "sher_pause_override": 1300,
        "eq_filter": "highpass=f=90,equalizer=f=2200:t=q:w=1.2:g=1.6",
        "compiler": "hi_in_sahityik",
    },
    # 4. Kabir: Classical Ghazal & Mushaira Narrator (ur-PK-AsadNeural + crisp open clarity, zero bass mud)
    "kabir-dramatic-narrator": {
        "preferred_actors": ["ur-PK-AsadNeural", "hi-IN-RehaanNeural"],
        "synthesis_voice_id": "ur-PK-AsadNeural",
        "rate_offset": -2,
        "pitch_offset": -1,
        "waqfa_scale": 1.00,
        "misra_pause_override": 580,
        "sher_pause_override": 1320,
        "eq_filter": "highpass=f=85,equalizer=f=2400:t=q:w=1.2:g=1.6",
        "compiler": "ur_script",
    },
    # 5. Salman: Lucknowi Urdu Adab (lighter & brisker than Kabir)
    "ur-IN-SalmanNeural": {
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "rate_offset": -1,
        "pitch_offset": 1,
        "waqfa_scale": 0.96,
        "eq_filter": "",
        "compiler": "ur_script",
    },
    # 6. Aarav: Contemporary Urban Hinglish (bright youthful shimmer)
    "en-IN-AaravNeural": {
        "preferred_actors": ["en-IN-AaravNeural", "en-IN-PrabhatNeural"],
        "rate_offset": 2,
        "pitch_offset": 1,
        "waqfa_scale": 0.95,
        "eq_filter": "equalizer=f=2800:t=q:w=1.2:g=2.4,equalizer=f=170:t=q:w=1.0:g=-1.2",
        "compiler": "en_in_roman",
    },
    # 7. Rohan: Clean Natural Modern Hinglish Storyteller (zero bass mud or pitch drag)
    "en-IN-PrabhatNeural": {
        "synthesis_voice_id": "en-IN-PrabhatNeural",
        "rate_offset": 0,
        "pitch_offset": 0,
        "waqfa_scale": 1.00,
        "eq_filter": "",
        "compiler": "en_in_roman",
    },

    # --- FEMALE VOICE ROSTER ---
    # 8. Swara: Pure Sahityik Hindi Kavita (zero DSP distortion)
    "hi-IN-SwaraNeural": {
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "rate_offset": 0,
        "pitch_offset": 0,
        "waqfa_scale": 1.00,
        "eq_filter": "",
        "compiler": "hi_in_sahityik",
    },
    # 9. Meera: Soft soulful late-night poetess (velvet 190Hz warmth when using Swara)
    "meera-classical": {
        "preferred_actors": ["hi-IN-KavyaNeural", "hi-IN-AartiNeural", "hi-IN-SwaraNeural"],
        "rate_offset": -6,
        "pitch_offset": -3,
        "waqfa_scale": 1.12,
        "misra_pause_override": 640,
        "sher_pause_override": 1480,
        "eq_filter": "equalizer=f=190:t=q:w=1.1:g=3.0,treble=g=-1.8:f=4200",
        "compiler": "hi_in_sahityik",
    },
    # 10. Gul: Classical Fasih Urdu ghazal voice
    "ur-IN-GulNeural": {
        "synthesis_voice_id": "ur-IN-GulNeural",
        "rate_offset": 0,
        "pitch_offset": 1,
        "waqfa_scale": 1.02,
        "eq_filter": "",
        "compiler": "ur_script",
    },
    # 11. Uzma: Deep contemplative midnight Urdu ghazal voice
    "ur-PK-UzmaNeural": {
        "synthesis_voice_id": "ur-PK-UzmaNeural",
        "rate_offset": -4,
        "pitch_offset": -2,
        "waqfa_scale": 1.10,
        "eq_filter": "",
        "compiler": "ur_script",
    },
    # 12. Ananya: Expressive Modern Hinglish Female (backed by live en-IN-NeerjaExpressiveNeural)
    "en-IN-AnanyaNeural": {
        "preferred_actors": ["en-IN-AnanyaNeural", "en-IN-NeerjaExpressiveNeural"],
        "rate_offset": 2,
        "pitch_offset": 2,
        "waqfa_scale": 0.96,
        "eq_filter": "equalizer=f=2900:t=q:w=1.3:g=1.8",
        "compiler": "en_in_roman",
    },
    # 13. Neerja: Warm Reflective Hinglish Narrator
    "en-IN-NeerjaNeural": {
        "synthesis_voice_id": "en-IN-NeerjaNeural",
        "rate_offset": -2,
        "pitch_offset": -1,
        "waqfa_scale": 1.04,
        "eq_filter": "",
        "compiler": "en_in_roman",
    },
}

# Canonical ID Aliases
DISTINCT_VOICE_ACOUSTIC_PROFILES["dhruv"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["dhruv-indian-narrator"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["arjun-clipchamp"] = {
    "synthesis_voice_id": "hi-IN-ArjunNeural",
    "rate_offset": 0,
    "pitch_offset": 0,
    "waqfa_scale": 1.00,
    "eq_filter": "",
    "xtts_eq_filter": "",
    "compiler": "xtts_v2",
}
DISTINCT_VOICE_ACOUSTIC_PROFILES["arjun"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["arjun-clipchamp"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir-dramatic-narrator"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir-dramatic"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir-dramatic-narrator"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["rohan"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["en-IN-PrabhatNeural"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["aarav"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["en-IN-AaravNeural"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["meera"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["meera-classical"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["ananya"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["en-IN-AnanyaNeural"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["ur-PK-AsadNeural"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir-dramatic-narrator"])

# Local GPU Multilingual Indian Models (Veena & Svara-TTS v1 — clean 24kHz SNAC, zero artificial EQ)
for _local_vid, _w_scale in (
    ("veena-agastya", 1.00),
    ("veena-kavya", 1.00),
    ("veena-maitri", 1.04),
    ("veena-vinaya", 1.06),
    ("svara-hi-male", 1.02),
    ("svara-hi-female", 1.00),
    ("svara-en-in-male", 0.98),
    ("svara-en-in-female", 0.98),
):
    DISTINCT_VOICE_ACOUSTIC_PROFILES[_local_vid] = {
        "rate_offset": 0,
        "pitch_offset": 0,
        "waqfa_scale": _w_scale,
        "eq_filter": "",
    }


def get_voice_acoustic_profile(voice_id: str) -> Dict[str, Any]:
    """Retrieves distinct actor, cadence, and EQ calibration for a studio voice."""
    clean_id = str(voice_id or "").strip()
    return dict(
        DISTINCT_VOICE_ACOUSTIC_PROFILES.get(
            clean_id,
            {
                "rate_offset": 0,
                "pitch_offset": 0,
                "waqfa_scale": 1.0,
                "eq_filter": "",
            },
        )
    )


def apply_ffmpeg_clean_eq(segment: AudioSegment, eq_filter: str) -> AudioSegment:
    """
    Applies phase-clean 44.1kHz mono parametric EQ coloration (ZERO asetrate speed-warping).
    Returns input unchanged if eq_filter is empty.
    """
    if not eq_filter or len(segment) < 120:
        return segment

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        buf = io.BytesIO()
        segment.export(buf, format="wav")
        cmd = [
            ffmpeg_bin,
            "-y",
            "-f", "wav",
            "-i", "pipe:0",
            "-af", eq_filter,
            "-ar", "44100",
            "-ac", "1",
            "-c:a", "pcm_s16le",
            "-f", "wav",
            "pipe:1",
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out_bytes, err = proc.communicate(input=buf.getvalue())
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[TTS-ERROR] Clean voice EQ FFmpeg returned rc={proc.returncode}: {err.decode('utf-8', errors='ignore')[:200]}")
    except Exception as exc:
        print(f"[TTS-ERROR] Clean voice EQ FFmpeg failed: {exc}")
    return segment


def apply_voice_profile_acoustic_signature(
    segment: AudioSegment,
    voice_meta: Dict[str, Any],
    using_xtts: bool = False,
    **kwargs
) -> AudioSegment:
    """
    Applies the per-voice clean 44.1kHz vocal warmth EQ (e.g., Jay's 165Hz chest EQ,
    Meera's 190Hz velvet EQ, Kabir's deep 110Hz hall warmth, Dhruv's close-mic intimacy),
    leaving pure uncolored actors (Madhur, Swara, Salman, Gul, Uzma, Neerja) untouched.
    If a distinct live Edge-TTS actor (e.g. hi-IN-ArjunNeural) is actively rendering Jay/Meera,
    the actor-separation EQ is skipped automatically.
    """
    v_id = str((voice_meta or {}).get("id") or "")
    synth_id = str((voice_meta or {}).get("synthesis_voice_id") or "")
    prof = get_voice_acoustic_profile(v_id)

    # Skip actor-differentiation EQ when a truly distinct secondary actor is live in Edge-TTS
    if v_id == "jay-poetic-ai" and synth_id in ("hi-IN-ArjunNeural", "hi-IN-KunalNeural"):
        return segment
    if v_id == "meera-classical" and synth_id in ("hi-IN-KavyaNeural", "hi-IN-AartiNeural"):
        return segment
    if v_id == "en-IN-AaravNeural" and synth_id == "en-IN-AaravNeural":
        return segment

    eq_filter = prof.get("xtts_eq_filter", "") if using_xtts else prof.get("eq_filter", "")
    return apply_ffmpeg_clean_eq(segment, eq_filter)
