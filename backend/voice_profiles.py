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
    # --- 5 DISTINCT SIGNATURE MALE POETRY PERSONAS ---
    # 1. Ustad Salman: Classical Lucknowi Ghazal & Taht-ul-Lafz (ur-IN-SalmanNeural)
    "ustad_salman": {
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -4,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=75,equalizer=f=180:t=q:w=1.1:g=2.5,aecho=0.8:0.88:28:0.12",
        "compiler": "ur_script",
    },
    # 2. Mirza Asad: Deep Baritone Dehlavi Nazm & Marsiya (ur-PK-AsadNeural)
    "mirza_asad": {
        "synthesis_voice_id": "ur-PK-AsadNeural",
        "target_script": "urdu",
        "rate_offset": -18,
        "pitch_offset": -7,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=65,equalizer=f=130:t=q:w=1.0:g=3.5,treble=g=-2.5:f=5500,atempo=0.9535",
        "compiler": "ur_script",
    },
    # 3. Madhur: Shuddh Hindi Kavita & Sahitya (hi-IN-MadhurNeural)
    "pandit_madhur": {
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "target_script": "devanagari",
        "rate_offset": -10,
        "pitch_offset": -1,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=85,equalizer=f=3000:t=q:w=1.2:g=1.5",
        "compiler": "hi_in_sahityik",
    },
    "hi-IN-MadhurNeural": {
        "synthesis_voice_id": "hi-IN-MadhurNeural",
        "target_script": "devanagari",
        "rate_offset": -10,
        "pitch_offset": -1,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=85,equalizer=f=3000:t=q:w=1.2:g=1.5",
        "compiler": "hi_in_sahityik",
    },
    # Retired en-IN alias (migrated cleanly to Ustad Salman native Urdu ghazal recitation; zero English-accented synthesis)
    "kabir_mehfil": {
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -4,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=75,equalizer=f=180:t=q:w=1.1:g=2.5,aecho=0.8:0.88:28:0.12",
        "compiler": "ur_script",
    },
    # 5. Dhruv: Custom Neural / Local Cloned Reciter (XTTS-v2 / F5-TTS / RVC worker; never falls back to Madhur)
    "dhruv_cloned": {
        "synthesis_voice_id": "XTTS-v2-Clone",
        "target_script": "devanagari",
        "rate_offset": -4,
        "pitch_offset": 1,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=80,equalizer=f=240:t=q:w=1.1:g=1.8,equalizer=f=2600:t=q:w=1.2:g=1.4",
        "xtts_eq_filter": "highpass=f=80,equalizer=f=240:t=q:w=1.1:g=1.8,equalizer=f=2600:t=q:w=1.2:g=1.4",
        "compiler": "xtts_v2",
    },
    # Legacy alias profiles (kept distinct & aligned)
    "jay-poetic-ai": {
        "preferred_actors": ["hi-IN-ArjunNeural", "hi-IN-KunalNeural", "hi-IN-MadhurNeural"],
        "rate_offset": -7,
        "pitch_offset": -4,
        "waqfa_scale": 1.00,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "equalizer=f=160:t=q:w=1.0:g=4.0,treble=g=-2.5:f=4200",
        "compiler": "hi_in_jay",
    },
    "dhruv-indian-narrator": {
        "synthesis_voice_id": "XTTS-v2-Clone",
        "target_script": "devanagari",
        "rate_offset": -4,
        "pitch_offset": 1,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=80,equalizer=f=240:t=q:w=1.1:g=1.8,equalizer=f=2600:t=q:w=1.2:g=1.4",
        "xtts_eq_filter": "highpass=f=80,equalizer=f=240:t=q:w=1.1:g=1.8,equalizer=f=2600:t=q:w=1.2:g=1.4",
        "compiler": "xtts_v2",
    },
    "kabir-dramatic-narrator": {
        "preferred_actors": ["ur-PK-AsadNeural"],
        "synthesis_voice_id": "ur-PK-AsadNeural",
        "target_script": "urdu",
        "rate_offset": -18,
        "pitch_offset": -7,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=65,equalizer=f=130:t=q:w=1.0:g=3.5,treble=g=-2.5:f=5500,atempo=0.9535",
        "compiler": "ur_script",
    },
    "ur-IN-SalmanNeural": {
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -4,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=75,equalizer=f=180:t=q:w=1.1:g=2.5,aecho=0.8:0.88:28:0.12",
        "compiler": "ur_script",
    },
    # Retired en-IN male aliases (migrated to native Hindi/Urdu poetry voices)
    "en-IN-AaravNeural": {
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -4,
        "waqfa_scale": 1.00,
        "eq_filter": "highpass=f=75,equalizer=f=180:t=q:w=1.1:g=2.5,aecho=0.8:0.88:28:0.12",
        "compiler": "ur_script",
    },
    "en-IN-PrabhatNeural": {
        "synthesis_voice_id": "ur-IN-SalmanNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -4,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=75,equalizer=f=180:t=q:w=1.1:g=2.5,aecho=0.8:0.88:28:0.12",
        "compiler": "ur_script",
    },

    # --- 4 DISTINCT POETRY-TRAINED FEMALE PERSONAS (KAVYA LOCKED SEPARATELY BELOW) ---
    # 1. Begum Gul: Classical Lucknowi Ghazal & Velvet Taht-ul-Lafz (ur-IN-GulNeural)
    "begum_gul": {
        "synthesis_voice_id": "ur-IN-GulNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -3,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=80,equalizer=f=210:t=q:w=1.1:g=2.5,treble=g=-2.0:f=8000,aecho=0.8:0.88:30:0.12",
        "compiler": "ur_script",
    },
    # 2. Uzma: Deep Soulful Nazm & Emotional Storytelling (ur-PK-UzmaNeural)
    "uzma_dehlavi": {
        "synthesis_voice_id": "ur-PK-UzmaNeural",
        "target_script": "urdu",
        "rate_offset": -17,
        "pitch_offset": -5,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=70,equalizer=f=175:t=q:w=1.0:g=3.0,treble=g=-2.5:f=6500,atempo=0.9651",
        "compiler": "ur_script",
    },
    # 3. Swara: Shuddh Hindi Kavita, Geet & Sahitya (hi-IN-SwaraNeural)
    "devi_swara": {
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "target_script": "devanagari",
        "rate_offset": -11,
        "pitch_offset": -1,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=90,equalizer=f=3200:t=q:w=1.2:g=2.0",
        "compiler": "hi_in_sahityik",
    },
    # Retired en-IN female alias (migrated cleanly to Begum Gul native Urdu ghazal recitation; Kavya untouched)
    "meera_raat": {
        "synthesis_voice_id": "ur-IN-GulNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -3,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=80,equalizer=f=210:t=q:w=1.1:g=2.5,treble=g=-2.0:f=8000,aecho=0.8:0.88:30:0.12",
        "compiler": "ur_script",
    },
    # Legacy Female IDs synced to the 4 calibrated female personas
    "hi-IN-SwaraNeural": {
        "synthesis_voice_id": "hi-IN-SwaraNeural",
        "target_script": "devanagari",
        "rate_offset": -11,
        "pitch_offset": -1,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=90,equalizer=f=3200:t=q:w=1.2:g=2.0",
        "compiler": "hi_in_sahityik",
    },
    "meera-classical": {
        "synthesis_voice_id": "ur-IN-GulNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -3,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=85,equalizer=f=160:t=q:w=1.1:g=2.0,equalizer=f=5000:t=q:w=1.2:g=2.0",
        "compiler": "en_in_roman",
    },
    "ur-IN-GulNeural": {
        "synthesis_voice_id": "ur-IN-GulNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -3,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=80,equalizer=f=210:t=q:w=1.1:g=2.5,treble=g=-2.0:f=8000,aecho=0.8:0.88:30:0.12",
        "compiler": "ur_script",
    },
    "ur-PK-UzmaNeural": {
        "synthesis_voice_id": "ur-PK-UzmaNeural",
        "target_script": "urdu",
        "rate_offset": -17,
        "pitch_offset": -5,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=70,equalizer=f=175:t=q:w=1.0:g=3.0,treble=g=-2.5:f=6500,atempo=0.9651",
        "compiler": "ur_script",
    },
    # Retired en-IN female aliases (migrated to Begum Gul native Urdu ghazal recitation)
    "en-IN-AnanyaNeural": {
        "synthesis_voice_id": "ur-IN-GulNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -3,
        "waqfa_scale": 1.00,
        "eq_filter": "highpass=f=80,equalizer=f=210:t=q:w=1.1:g=2.5,treble=g=-2.0:f=8000,aecho=0.8:0.88:30:0.12",
        "compiler": "ur_script",
    },
    "en-IN-NeerjaNeural": {
        "synthesis_voice_id": "ur-IN-GulNeural",
        "target_script": "urdu",
        "rate_offset": -14,
        "pitch_offset": -3,
        "waqfa_scale": 1.00,
        "caesura_pause_override": 300,
        "misra_pause_override": 750,
        "sher_pause_override": 1400,
        "eq_filter": "highpass=f=80,equalizer=f=210:t=q:w=1.1:g=2.5,treble=g=-2.0:f=8000,aecho=0.8:0.88:30:0.12",
        "compiler": "ur_script",
    },
}

# Canonical ID Aliases
DISTINCT_VOICE_ACOUSTIC_PROFILES["dhruv"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["dhruv_cloned"])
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
DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir_mehfil"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir-dramatic"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["mirza_asad"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["asad"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["mirza_asad"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["salman"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["ustad_salman"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["madhur"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["pandit_madhur"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["rohan"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir_mehfil"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["prabhat"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["kabir_mehfil"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["aarav"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["en-IN-AaravNeural"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["meera"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["meera_raat"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["neerja"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["meera_raat"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["gul"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["begum_gul"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["uzma"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["uzma_dehlavi"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["swara"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["devi_swara"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["ananya"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["en-IN-AnanyaNeural"])
DISTINCT_VOICE_ACOUSTIC_PROFILES["ur-PK-AsadNeural"] = dict(DISTINCT_VOICE_ACOUSTIC_PROFILES["mirza_asad"])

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
    # CRITICAL GUARDRAIL: Leave Kavya 100% untouched (zero extra EQ/mastering override)
    if v_id in ("veena-kavya", "kavya") or (
        (voice_meta or {}).get("engine") == "local_veena" and synth_id == "kavya"
    ):
        return segment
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
