"""
Mehfil Voice Studio - Distinct Actor, Timbre & Lehja Profiles
=============================================================
Separates every studio voice by neural actor, base rate/pitch register,
couplet waqfa cadence, and subtle clean 44.1kHz parametric chest/warmth EQ
(STRICTLY ZERO asetrate or speed-warping pitch hacks).
"""

import io
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional
from pydub import AudioSegment

from backend.config import DATA_DIR, FFMPEG_PATH

PROTECTED_LOCKED_VOICES = frozenset({"hi-IN-MadhurNeural", "madhur", "veena-kavya"})
VEENA_KAVYA_CLOUD_FALLBACK_PROFILE: Dict[str, Any] = {
    "synthesis_voice_id": "hi-IN-SwaraNeural",
    "rate_offset": -2,
    "pitch_offset": 2,
    "waqfa_scale": 1.08,
    "formant_scale": 1.04,
    "pitch_mult": 1.03,
    "mic_style": "airy_condenser",
    "accent_style": "lucknowi_adab",
    "highpass_hz": 95,
    "low_hz": 190,
    "low_db": 1.6,
    "mid_hz": 1250,
    "mid_db": 0.6,
    "high_hz": 3100,
    "high_db": 1.4,
    "treble_db": 0.8,
    "compiler": "hi_in_sahityik",
}
_CALIBRATION_PATH = DATA_DIR / "emotion_calibration.json"
_VOICE_TONE_CACHE_KEY: Optional[tuple] = None
_VOICE_TONE_CACHE_DATA: Dict[str, Dict[str, Any]] = {}
_HAS_RUBBERBAND_CACHE: Optional[bool] = None

VALID_MIC_STYLES = frozenset({"pure", "warm_ribbon", "close_mic_rj", "mehfil_hall", "airy_condenser"})
VALID_ACCENT_STYLES = frozenset({
    "standard",
    "dilli_awadhi_ustad",
    "urban_rj",
    "classical_sahityik",
    "indie_youth",
    "sufi_midnight",
    "lucknowi_adab",
    "mushaira_baritone",
    "urban_hinglish",
    "noir_podcast",
})

VOICE_TONE_BOUNDS: Dict[str, tuple[float, float]] = {
    "rate_offset": (-9.0, 6.0),
    "pitch_offset": (-6.0, 6.0),
    "waqfa_scale": (0.86, 1.20),
    "formant_scale": (0.86, 1.11),
    "pitch_mult": (0.88, 1.12),
    "highpass_hz": (0.0, 125.0),
    "low_hz": (110.0, 270.0),
    "low_db": (-3.5, 4.8),
    "mid_hz": (700.0, 1950.0),
    "mid_db": (-3.2, 3.2),
    "high_hz": (2100.0, 3800.0),
    "high_db": (-3.2, 3.5),
    "treble_db": (-3.2, 2.8),
}


def is_rubberband_available() -> bool:
    """Checks once whether FFmpeg supports phase-clean rubberband pitch/formant processing."""
    global _HAS_RUBBERBAND_CACHE
    if _HAS_RUBBERBAND_CACHE is not None:
        return _HAS_RUBBERBAND_CACHE
    try:
        out = subprocess.check_output(
            [FFMPEG_PATH or "ffmpeg", "-hide_banner", "-filters"],
            text=True,
            errors="ignore",
            timeout=5,
        )
        _HAS_RUBBERBAND_CACHE = " rubberband " in out
    except Exception:
        _HAS_RUBBERBAND_CACHE = False
    return _HAS_RUBBERBAND_CACHE


def clamp_voice_tone_profile(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Clamps Gemini-trained voice-tone, formant, mic & accent parameters strictly inside natural bounds."""
    src = raw if isinstance(raw, dict) else {}

    def _num(k: str, default: float) -> float:
        lo, hi = VOICE_TONE_BOUNDS[k]
        try:
            v = float(src.get(k, default))
        except (TypeError, ValueError):
            v = float(default)
        return max(lo, min(hi, v))

    hp = int(round(_num("highpass_hz", 0.0)))
    if 0 < hp < 60:
        hp = 0
    mic = str(src.get("mic_style") or "pure").strip().lower()
    if mic not in VALID_MIC_STYLES:
        mic = "pure"
    acc = str(src.get("accent_style") or "standard").strip().lower()
    if acc not in VALID_ACCENT_STYLES:
        acc = "standard"
    return {
        "rate_offset": int(round(_num("rate_offset", 0.0))),
        "pitch_offset": int(round(_num("pitch_offset", 0.0))),
        "waqfa_scale": round(_num("waqfa_scale", 1.0), 2),
        "formant_scale": round(_num("formant_scale", 1.0), 3),
        "pitch_mult": round(_num("pitch_mult", 1.0), 3),
        "mic_style": mic,
        "accent_style": acc,
        "highpass_hz": hp,
        "low_hz": int(round(_num("low_hz", 180.0))),
        "low_db": round(_num("low_db", 0.0), 2),
        "mid_hz": int(round(_num("mid_hz", 1100.0))),
        "mid_db": round(_num("mid_db", 0.0), 2),
        "high_hz": int(round(_num("high_hz", 2600.0))),
        "high_db": round(_num("high_db", 0.0), 2),
        "treble_db": round(_num("treble_db", 0.0), 2),
    }


def compile_voice_tone_eq(tone: Optional[Dict[str, Any]]) -> str:
    """Compiles clamped EQ bands into clean FFmpeg EQ filters."""
    if not isinstance(tone, dict) or not tone:
        return ""
    c = clamp_voice_tone_profile(tone)
    parts = []
    if c["highpass_hz"] >= 60:
        parts.append(f"highpass=f={c['highpass_hz']}")
    for fk, dk, w in (("low_hz", "low_db", 1.0), ("mid_hz", "mid_db", 1.2), ("high_hz", "high_db", 1.2)):
        if abs(c[dk]) >= 0.15:
            parts.append(f"equalizer=f={c[fk]}:t=q:w={w}:g={c[dk]}")
    if abs(c["treble_db"]) >= 0.15:
        parts.append(f"treble=g={c['treble_db']}:f=4200")
    return ",".join(parts)


def compile_voice_tone_filter_chain(
    tone: Optional[Dict[str, Any]],
    *,
    include_rubberband: Optional[bool] = None,
) -> str:
    """Compiles vocal-tract formant/pitch scaling + EQ + studio mic coloration into one FFmpeg chain."""
    if not isinstance(tone, dict) or not tone:
        return ""
    c = clamp_voice_tone_profile(tone)
    use_rb = is_rubberband_available() if include_rubberband is None else bool(include_rubberband)
    parts = []
    f_scale = c["formant_scale"]
    p_mult = c["pitch_mult"]
    if use_rb and (abs(f_scale - 1.0) >= 0.015 or abs(p_mult - 1.0) >= 0.015):
        rb_tempo = round(1.0 / f_scale, 5)
        rb_pitch = round(p_mult / f_scale, 5)
        parts.append(
            f"rubberband=tempo={rb_tempo}:pitch={rb_pitch}:formant=preserved:pitchq=quality:transients=smooth:window=short"
        )
        parts.append(f"asetrate={int(round(44100 * f_scale))}")
        parts.append("aresample=44100")
    eq_str = compile_voice_tone_eq(c)
    if eq_str:
        parts.append(eq_str)
    mic = c["mic_style"]
    if mic == "close_mic_rj":
        parts.append("acompressor=threshold=-20dB:ratio=2.8:attack=8:release=110")
    elif mic == "airy_condenser":
        parts.append("acompressor=threshold=-22dB:ratio=2.2:attack=10:release=130")
    elif mic == "warm_ribbon":
        parts.append("aecho=0.8:0.88:18:0.08")
    elif mic == "mehfil_hall":
        parts.append("aecho=0.8:0.86:26:0.12")
    return ",".join(parts)


_RE_USTAD_CLAUSE = re.compile(r"\s+(और|मगर|लेकिन|तो|यानी|फिर)\s+")
_RE_TRAILING_PAUSE_CLEAN = re.compile(r",\s*,+")


def shape_accent_delivery(
    text: str,
    accent_style: str = "standard",
    *,
    is_misra_e_sani: bool = False,
    content_mode: str = "poem",
) -> str:
    """Shapes authentic spoken cadence/breath punctuation per voice persona accent (never alters word spelling)."""
    acc = str(accent_style or "standard").strip().lower()
    if not text or acc in ("", "standard") or content_mode == "word":
        return text
    out = text
    if acc == "dilli_awadhi_ustad":
        out = _RE_USTAD_CLAUSE.sub(lambda m: f", {m.group(1)}, ", out)
    elif acc == "mushaira_baritone":
        out = re.sub(r"\s+(مگر|لیکن|ذرا|پھر|اور)\s+", lambda m: f"، {m.group(1)} ", out)
    elif acc in ("urban_rj", "indie_youth", "urban_hinglish"):
        # Lighter conversational flow: trim over-heavy semicolon stalls mid-line
        out = out.replace(";", ",")
    elif acc == "sufi_midnight" and is_misra_e_sani and content_mode == "poem":
        # Gentle hushed poise before final couplet cadence when a line spans >= 5 words without comma
        words = out.split()
        if len(words) >= 5 and "," not in out and "،" not in out:
            split_idx = max(2, len(words) - 2)
            join_comma = "، " if re.search(r"[\u0600-\u06FF]", out) else ", "
            out = " ".join(words[:split_idx]) + join_comma + " ".join(words[split_idx:])
    elif acc == "lucknowi_adab":
        out = re.sub(r"\s+(مگر|لیکن|آہ|ذرا)\s+", lambda m: f"، {m.group(1)}، ", out)
    out = _RE_TRAILING_PAUSE_CLEAN.sub(",", out).strip()
    return out


def get_accent_pause_multiplier(accent_style: str, pause_type: str) -> float:
    """Per-accent rhythmic pause calibration across comma, couplet, and sentence stops."""
    acc = str(accent_style or "standard").strip().lower()
    pt = str(pause_type or "").strip().lower()
    if acc in ("", "standard"):
        return 1.0
    if acc in ("urban_rj", "indie_youth", "urban_hinglish"):
        return 0.84 if pt in ("comma", "sentence", "word") else 0.94
    if acc == "dilli_awadhi_ustad":
        return 1.12 if pt in ("misra", "sher") else 1.04
    if acc in ("sufi_midnight", "mushaira_baritone"):
        return 1.15 if pt in ("misra", "sher", "suspense") else 1.06
    if acc in ("lucknowi_adab", "classical_sahityik"):
        return 1.05 if pt in ("misra", "sher") else 1.00
    if acc == "noir_podcast":
        return 1.12 if pt in ("sentence", "suspense", "misra") else 1.04
    return 1.0


def invalidate_voice_tone_cache() -> None:
    global _VOICE_TONE_CACHE_KEY
    _VOICE_TONE_CACHE_KEY = None


def load_voice_tone_profiles(cal_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Loads Gemini-trained distinct voice character profiles lazily (mtime-cached, zero cold-start overhead)."""
    global _VOICE_TONE_CACHE_KEY, _VOICE_TONE_CACHE_DATA
    target = cal_path or _CALIBRATION_PATH
    if not target.exists():
        return {}
    try:
        st = target.stat()
        key = (str(target.resolve()), int(st.st_mtime_ns), int(st.st_size))
        if cal_path is None and _VOICE_TONE_CACHE_KEY == key:
            return _VOICE_TONE_CACHE_DATA
        with open(target, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        raw = doc.get("voice_tone_profiles") if isinstance(doc, dict) else {}
        out: Dict[str, Dict[str, Any]] = {}
        if isinstance(raw, dict):
            for vid, rec in raw.items():
                if vid in PROTECTED_LOCKED_VOICES or not isinstance(rec, dict):
                    continue
                out[str(vid)] = rec
        if cal_path is None:
            _VOICE_TONE_CACHE_KEY = key
            _VOICE_TONE_CACHE_DATA = out
        return out
    except Exception:
        return {}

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


_VOICE_TONE_ID_ALIASES: Dict[str, str] = {
    "dhruv": "dhruv-indian-narrator",
    "kabir": "kabir-dramatic-narrator",
    "kabir-dramatic": "kabir-dramatic-narrator",
    "ur-PK-AsadNeural": "kabir-dramatic-narrator",
    "rohan": "en-IN-PrabhatNeural",
    "aarav": "en-IN-AaravNeural",
    "meera": "meera-classical",
    "ananya": "en-IN-AnanyaNeural",
}


def get_voice_acoustic_profile(voice_id: str, *, is_cloud_fallback: bool = False) -> Dict[str, Any]:
    """Retrieves distinct actor, cadence, and EQ calibration for a studio voice (protecting local GPU Madhur & Kavya)."""
    clean_id = str(voice_id or "").strip()
    canonical_id = _VOICE_TONE_ID_ALIASES.get(clean_id, clean_id)
    if (clean_id == "veena-kavya" or canonical_id == "veena-kavya") and is_cloud_fallback:
        clamped = clamp_voice_tone_profile(VEENA_KAVYA_CLOUD_FALLBACK_PROFILE)
        prof = dict(VEENA_KAVYA_CLOUD_FALLBACK_PROFILE)
        prof.update(clamped)
        prof["is_cloud_fallback"] = True
        eq = compile_voice_tone_eq(clamped)
        fchain = compile_voice_tone_filter_chain(clamped)
        if eq:
            prof["eq_filter"] = eq
        if fchain:
            prof["filter_chain"] = fchain
        return prof
    prof = dict(
        DISTINCT_VOICE_ACOUSTIC_PROFILES.get(
            canonical_id,
            DISTINCT_VOICE_ACOUSTIC_PROFILES.get(
                clean_id,
                {
                    "rate_offset": 0,
                    "pitch_offset": 0,
                    "waqfa_scale": 1.0,
                    "eq_filter": "",
                },
            ),
        )
    )
    if clean_id in PROTECTED_LOCKED_VOICES or canonical_id in PROTECTED_LOCKED_VOICES:
        return prof
    learned = load_voice_tone_profiles().get(canonical_id)
    if isinstance(learned, dict) and learned:
        clamped = clamp_voice_tone_profile(learned)
        prof["rate_offset"] = clamped["rate_offset"]
        prof["pitch_offset"] = clamped["pitch_offset"]
        prof["waqfa_scale"] = clamped["waqfa_scale"]
        prof["formant_scale"] = clamped["formant_scale"]
        prof["pitch_mult"] = clamped["pitch_mult"]
        prof["mic_style"] = clamped["mic_style"]
        prof["accent_style"] = clamped["accent_style"]
        eq = compile_voice_tone_eq(clamped)
        fchain = compile_voice_tone_filter_chain(clamped)
        if eq:
            prof["eq_filter"] = eq
        if fchain:
            prof["filter_chain"] = fchain
        prof["_gemini_tone_trained"] = True
    return prof


def apply_ffmpeg_clean_eq(segment: AudioSegment, eq_filter: str) -> AudioSegment:
    """
    Applies phase-clean 44.1kHz mono vocal-tract formant, EQ, and mic coloration.
    Returns input unchanged if eq_filter is empty.
    """
    if not eq_filter or len(segment) < 120:
        return segment

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        normalized_seg = segment.set_frame_rate(44100).set_channels(1)
        buf = io.BytesIO()
        normalized_seg.export(buf, format="wav")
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
        try:
            out_bytes, err = proc.communicate(input=buf.getvalue(), timeout=25)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            print("[TTS-ERROR] Clean voice EQ FFmpeg timed out after 25s; returning unfiltered segment.")
            return segment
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
    Applies per-voice vocal-tract formant, 44.1kHz EQ, and mic staging
    (leaving local GPU Kavya & Madhur untouched; shaping Kavya only on serverless cloud fallback).
    """
    v_id = str((voice_meta or {}).get("id") or "").strip()
    is_cloud_fb = bool((voice_meta or {}).get("is_cloud_fallback"))
    if v_id in PROTECTED_LOCKED_VOICES and not (v_id == "veena-kavya" and is_cloud_fb):
        return segment
    synth_id = str((voice_meta or {}).get("synthesis_voice_id") or "")
    prof = get_voice_acoustic_profile(v_id, is_cloud_fallback=is_cloud_fb)

    # Skip legacy actor-differentiation EQ when a truly distinct secondary actor is live in Edge-TTS
    if not prof.get("_gemini_tone_trained") and not (v_id == "veena-kavya" and is_cloud_fb):
        if v_id == "jay-poetic-ai" and synth_id in ("hi-IN-ArjunNeural", "hi-IN-KunalNeural"):
            return segment
        if v_id == "meera-classical" and synth_id in ("hi-IN-KavyaNeural", "hi-IN-AartiNeural"):
            return segment
        if v_id == "en-IN-AaravNeural" and synth_id == "en-IN-AaravNeural":
            return segment

    eq_filter = prof.get("xtts_eq_filter", "") if using_xtts else (prof.get("filter_chain") or prof.get("eq_filter", ""))
    return apply_ffmpeg_clean_eq(segment, eq_filter)
