"""
Mehfil Voice Studio — Pitch-Driven Delivery & Poetic Tempo Engine
==================================================================
Maps safe poetic pitch adjustments (-6 to +6 Hz) into human recitation styles,
recommended natural tempos (0.80x to 1.20x), voice-family safety guardrails,
and non-destructive single-pass pitch-adaptive DSP trims.

Pure Python stdlib only — zero heavy ML/audio imports (0 ms Vercel cold start).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

PITCH_MIN_HZ: int = -6
PITCH_MAX_HZ: int = 6
PITCH_DEFAULT_HZ: int = 0

TEMPO_MIN: float = 0.80
TEMPO_MAX: float = 1.20
TEMPO_DEFAULT: float = 0.96

# Pitch zone catalog ordered strictly from deepest (-6 Hz) to brightest (+6 Hz).
PITCH_ZONES: Tuple[Dict[str, Any], ...] = (
    {
        "zone_id": "deep_mushaira",
        "min_hz": -6,
        "max_hz": -4,
        "style_label": "Deep Mushaira · Serious Ghazal",
        "style_hint": "Heavy gravity & baritone poise",
        "recommended_tempo": 0.88,
        "sweet_spot": [0.86, 0.90],
        "dsp_trim": {
            "mud_cut_db": -0.8,
            "presence_boost_db": 0.6,
            "warmth_db": 0.0,
            "treble_trim_db": 0.0,
        },
    },
    {
        "zone_id": "soulful_mehfil",
        "min_hz": -3,
        "max_hz": -2,
        "style_label": "Soulful Mehfil · Dard & Sufi",
        "style_hint": "Tender, intimate late-night ache",
        "recommended_tempo": 0.92,
        "sweet_spot": [0.90, 0.94],
        "dsp_trim": {
            "mud_cut_db": -0.4,
            "presence_boost_db": 0.3,
            "warmth_db": 0.0,
            "treble_trim_db": 0.0,
        },
    },
    {
        "zone_id": "natural_shayari",
        "min_hz": -1,
        "max_hz": 1,
        "style_label": "Natural Intimate Shayari",
        "style_hint": "Balanced, human & crystal-clear",
        "recommended_tempo": 0.96,
        "sweet_spot": [0.94, 0.98],
        "dsp_trim": {
            "mud_cut_db": 0.0,
            "presence_boost_db": 0.0,
            "warmth_db": 0.0,
            "treble_trim_db": 0.0,
        },
    },
    {
        "zone_id": "warm_romantic",
        "min_hz": 2,
        "max_hz": 3,
        "style_label": "Warm Romantic · Expressive Nazm",
        "style_hint": "Soft emotional lift & flowing grace",
        "recommended_tempo": 1.00,
        "sweet_spot": [0.98, 1.02],
        "dsp_trim": {
            "mud_cut_db": 0.0,
            "presence_boost_db": 0.0,
            "warmth_db": 0.4,
            "treble_trim_db": -0.3,
        },
    },
    {
        "zone_id": "bright_story",
        "min_hz": 4,
        "max_hz": 6,
        "style_label": "Bright Youthful · Crisp Story",
        "style_hint": "Lively light lift, airy & vivid",
        "recommended_tempo": 1.04,
        "sweet_spot": [1.02, 1.08],
        "dsp_trim": {
            "mud_cut_db": 0.0,
            "presence_boost_db": 0.2,
            "warmth_db": 0.8,
            "treble_trim_db": -0.8,
        },
    },
)

# Deep / resonant voices whose low syllables get sluggish below 0.90x at deep pitch
DEEP_VOICE_IDS = frozenset({
    "jay-poetic-ai",
    "kabir-dramatic-narrator",
    "kabir",
    "kabir-dramatic",
    "ur-pk-asadneural",
    "veena-agastya",
    "meera-classical",
    "ur-pk-uzmaneural",
    "en-in-neerjaneural",
})

# Bright / soprano voices needing mild treble silk smoothing above +3 Hz
BRIGHT_VOICE_IDS = frozenset({
    "hi-in-swaraneural",
    "veena-kavya",
    "veena-kavya-fast",
    "svara-hi-female",
    "svara-en-in-female",
    "en-in-ananyaneural",
    "en-in-aaravneural",
    "ur-in-gulneural",
    "ur-in-salmanneural",
    "dhruv-indian-narrator",
})


# Warm / balanced voices (middle register — exposed via `balanced` in classify_voice_pitch_family and `warm` guardrail)
BALANCED_VOICE_IDS = frozenset({
    "hi-in-madhurneural",
    "svara-hi-male",
    "veena-maitri",
    "veena-vinaya",
    "en-in-prabhatneural",
    "svara-en-in-male",
    "arjun-clipchamp",
})

# Explicit pitch-family guardrail for all 21 studio voices ('deep' | 'warm' | 'bright')
VOICE_PITCH_GUARDRAILS: Dict[str, str] = {
    **{vid: "deep" for vid in ("jay-poetic-ai", "kabir-dramatic-narrator", "veena-agastya", "meera-classical", "ur-pk-uzmaneural", "en-in-neerjaneural")},
    **{vid: "warm" for vid in ("hi-in-madhurneural", "svara-hi-male", "veena-maitri", "veena-vinaya", "en-in-prabhatneural", "svara-en-in-male")},
    **{vid: "bright" for vid in ("hi-in-swaraneural", "veena-kavya", "svara-hi-female", "svara-en-in-female", "en-in-ananyaneural", "en-in-aaravneural", "ur-in-gulneural", "ur-in-salmanneural", "dhruv-indian-narrator")},
}


def clamp_pitch_hz(pitch_hz: Any, default: int = PITCH_DEFAULT_HZ) -> int:
    """Clamp pitch shift strictly into [-6, +6] Hz integer range."""
    try:
        val = int(round(float(pitch_hz)))
    except (TypeError, ValueError):
        val = int(default)
    return max(PITCH_MIN_HZ, min(PITCH_MAX_HZ, val))


def clamp_tempo(tempo: Any, default: float = TEMPO_DEFAULT) -> float:
    """Clamp speaking tempo strictly into [0.80, 1.20] range (2 decimal places)."""
    try:
        val = float(tempo)
    except (TypeError, ValueError):
        val = float(default)
    return round(max(TEMPO_MIN, min(TEMPO_MAX, val)), 2)


def classify_voice_pitch_family(
    voice_id: Optional[str] = None,
    voice_meta: Optional[Dict[str, Any]] = None,
) -> str:
    """Classify a voice into 'deep', 'bright', or 'balanced' without touching locked profiles."""
    vid = str(voice_id or (voice_meta or {}).get("id") or "").strip().lower()
    if vid in DEEP_VOICE_IDS:
        return "deep"
    if vid in BRIGHT_VOICE_IDS:
        return "bright"
    if vid in BALANCED_VOICE_IDS:
        return "balanced"

    if isinstance(voice_meta, dict):
        explicit_g = str(voice_meta.get("pitch_guardrail") or "").strip().lower()
        if explicit_g == "deep":
            return "deep"
        if explicit_g == "bright":
            return "bright"
        if explicit_g in ("warm", "balanced"):
            return "balanced"
        base_pitch = int(voice_meta.get("pitch_offset", voice_meta.get("base_pitch", 0)) or 0)
        if base_pitch <= -2:
            return "deep"
        if base_pitch >= 2:
            return "bright"
        tone_hint = " ".join(
            str(voice_meta.get(k) or "") for k in ("tone_family", "vocal_family", "gender", "persona")
        ).lower()
        if any(tok in tone_hint for tok in ("baritone", "deep", "bass", "heavy")):
            return "deep"
        if any(tok in tone_hint for tok in ("soprano", "bright", "youthful")):
            return "bright"
    return "balanced"


def resolve_voice_pitch_guardrail(
    voice_id: Optional[str] = None,
    voice_meta: Optional[Dict[str, Any]] = None,
) -> str:
    """Return explicit poetic pitch guardrail ('deep' | 'warm' | 'bright') for any studio voice."""
    vid = str(voice_id or (voice_meta or {}).get("id") or "").strip().lower()
    if vid in VOICE_PITCH_GUARDRAILS:
        return VOICE_PITCH_GUARDRAILS[vid]
    fam = classify_voice_pitch_family(voice_id=voice_id, voice_meta=voice_meta)
    return "warm" if fam == "balanced" else fam


def _resolve_pitch_zone(pitch_hz: int) -> Dict[str, Any]:
    for zone in PITCH_ZONES:
        if zone["min_hz"] <= pitch_hz <= zone["max_hz"]:
            return zone
    if pitch_hz < PITCH_MIN_HZ:
        return PITCH_ZONES[0]
    return PITCH_ZONES[-1]


def get_pitch_delivery_profile(
    pitch_hz: Any = PITCH_DEFAULT_HZ,
    voice_id: Optional[str] = None,
    tempo: Any = None,
    voice_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Compute complete pitch-driven style readout, voice-safe recommended tempo,
    sweet-spot match status, and pitch-adaptive DSP trims.
    """
    safe_pitch = clamp_pitch_hz(pitch_hz)
    zone = _resolve_pitch_zone(safe_pitch)
    voice_family = classify_voice_pitch_family(voice_id=voice_id, voice_meta=voice_meta)
    pitch_guardrail = resolve_voice_pitch_guardrail(voice_id=voice_id, voice_meta=voice_meta)

    rec_tempo = float(zone["recommended_tempo"])
    sweet_lo, sweet_hi = float(zone["sweet_spot"][0]), float(zone["sweet_spot"][1])
    dsp_trim = dict(zone["dsp_trim"])
    voice_family_note = ""

    if voice_family == "deep" and safe_pitch < -3:
        rec_tempo = clamp_tempo(max(0.88, round(rec_tempo + 0.02, 2)))
        sweet_lo = clamp_tempo(round(sweet_lo + 0.02, 2))
        sweet_hi = clamp_tempo(round(sweet_hi + 0.02, 2))
        voice_family_note = "Deep voice clarity: 0.90x+ tempo keeps low words crisp"
    elif voice_family == "bright" and safe_pitch > 3:
        dsp_trim["treble_trim_db"] = round(float(dsp_trim["treble_trim_db"]) - 0.5, 2)
        dsp_trim["warmth_db"] = round(float(dsp_trim["warmth_db"]) + 0.2, 2)
        voice_family_note = "Bright voice guard: gentle treble silk smoothing applied"

    effective_tempo = clamp_tempo(tempo, default=rec_tempo) if tempo is not None else rec_tempo
    tempo_matched = (sweet_lo - 1e-6) <= effective_tempo <= (sweet_hi + 1e-6)

    return {
        "zone_id": str(zone["zone_id"]),
        "pitch_hz": safe_pitch,
        "style_label": str(zone["style_label"]),
        "style_hint": str(zone["style_hint"]),
        "recommended_tempo": round(rec_tempo, 2),
        "sweet_spot": [round(sweet_lo, 2), round(sweet_hi, 2)],
        "tempo": round(effective_tempo, 2),
        "tempo_matched": bool(tempo_matched),
        "voice_family": voice_family,
        "pitch_guardrail": pitch_guardrail,
        "voice_family_note": voice_family_note,
        "dsp_trim": dsp_trim,
    }


def get_pitch_zones_catalog() -> Dict[str, Any]:
    """Return frontend-safe pitch-delivery bounds, zones, and voice family lists."""
    return {
        "pitch_min_hz": PITCH_MIN_HZ,
        "pitch_max_hz": PITCH_MAX_HZ,
        "pitch_default_hz": PITCH_DEFAULT_HZ,
        "tempo_min": TEMPO_MIN,
        "tempo_max": TEMPO_MAX,
        "tempo_default": TEMPO_DEFAULT,
        "zones": [
            {
                "zone_id": z["zone_id"],
                "min_hz": z["min_hz"],
                "max_hz": z["max_hz"],
                "style_label": z["style_label"],
                "style_hint": z["style_hint"],
                "recommended_tempo": z["recommended_tempo"],
                "sweet_spot": list(z["sweet_spot"]),
                "dsp_trim": dict(z["dsp_trim"]),
            }
            for z in PITCH_ZONES
        ],
        "deep_voice_ids": sorted(DEEP_VOICE_IDS),
        "bright_voice_ids": sorted(BRIGHT_VOICE_IDS),
        "balanced_voice_ids": sorted(BALANCED_VOICE_IDS),
        "voice_pitch_guardrails": dict(VOICE_PITCH_GUARDRAILS),
    }
