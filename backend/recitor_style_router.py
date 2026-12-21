"""
Master Poet & Recitor Coaching Style Router
==========================================
Selects the best-fit literary/performance coaching rubric from
`data/recitor_coaching_profiles.json` using fast deterministic linguistics
heuristics (or explicit manual/optional Gemini classification) without ever
claiming to clone living artists or altering Voice 2 baselines.
"""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.config import BASE_DIR
from backend.services.security_logger import redact_sensitive_text

RECITOR_PROFILES_FILE = BASE_DIR / "data" / "recitor_coaching_profiles.json"

VALID_RECITOR_PROFILE_IDS = (
    "classical_ghazal_mehfil",
    "modern_intimate_nazm",
    "sufi_spiritual_kalam",
    "shuddh_hindi_kavita",
    "dastangoi_storyteller",
    "hinglish_modern_reel",
)

_CACHE_KEY: Optional[Tuple[str, int, int]] = None
_CACHE_PROFILES: Dict[str, Dict[str, Any]] = {}
_OWNER_OVERRIDE_STYLE: str = "auto"

_URDU_SCRIPT_RE = re.compile(r"[\u0600-\u06FF]")
_DEV_SCRIPT_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_WORD_RE = re.compile(r"\b[A-Za-z]{2,}\b")

_SUFI_TERMS = {
    "रूह", "सूफ़ी", "सूफी", "ख़ुदा", "खुदा", "इबादत", "दरवेश", "मौला", "अल्लाह",
    "सजदा", "बंदगी", "फ़क़ीर", "फकीर", "मंज़िल", "तसव्वुफ़", "नूर", "दुआ", "अता",
    "روح", "صوفی", "خدا", "عبادت", "درویش", "مولا", "اللہ", "سجدہ", "بندگی", "فقیر", "نور", "دعا",
    "rooh", "sufi", "khuda", "ibaadat", "maula", "sajda", "noor", "faqeer", "bandagi",
}

_GHAZAL_URDU_TERMS = {
    "हुस्न", "इश्क़", "इश्क", "वफ़ा", "बेवफ़ा", "महफ़िल", "ग़ज़ल", "ज़माना", "जमाना",
    "ख़ामोशी", "राज़", "आईना", "आइना", "मोहब्बत", "लफ़्ज़", "शब", "ग़म", "नज़र", "फ़ासले",
    "क़िस्मत", "अफ़साना", "तन्हाई", "जुदाई", "मुलाक़ात", "इंतज़ार", "सुकून", "दस्तूर",
    "حسن", "عشق", "وفا", "بےوفا", "محفل", "غزل", "زمانہ", "خاموشی", "راز", "آئینہ",
    "محبت", "لفظ", "شب", "غم", "نظر", "فاصلے", "قسمت", "تنہائی", "جدائی", "انتظار", "سکون",
    "husn", "ishq", "wafa", "bewafa", "mehfil", "ghazal", "zamana", "khamoshi", "raaz",
    "mohabbat", "lafz", "shab", "gham", "nazar", "faasle", "qismat", "tanhai", "intezaar", "sukoon",
}

_SHUDDH_HINDI_TERMS = {
    "प्रार्थना", "श्रद्धा", "संवेदना", "अभिव्यक्ति", "आकांक्षा", "कृतज्ञता", "प्रतीक्षा",
    "मृगतृष्णा", "कल्पना", "संकल्प", "विश्वास", "स्मृति", "स्वप्न", "हृदय", "नयन",
    "धरा", "गगन", "जीवन", "जगत", "स्नेह", "प्रेम", "विरह", "मिलन", "मन", "प्रकृति",
    "धड़कन", "संध्या", "चाँदनी", "सरिता", "पुष्प", "अंतरमन",
}

_NAZM_MODERN_TERMS = {
    "शहर", "कमरा", "खिड़की", "बारिश", "चाय", "डायरी", "ख़त", "सड़क", "भीड़", "अधूरा",
    "चुपचाप", "देर", "आज", "हम", "तुम", "फ़ोन", "तस्वीर", "कॉफ़ी", "किताब", "अकेलेपन",
}


def get_owner_recitor_style_override() -> str:
    return _OWNER_OVERRIDE_STYLE


def set_owner_recitor_style_override(style_id: Optional[str] = "auto") -> str:
    global _OWNER_OVERRIDE_STYLE
    val = str(style_id or "auto").strip().lower()
    _OWNER_OVERRIDE_STYLE = val if val in VALID_RECITOR_PROFILE_IDS else "auto"
    return _OWNER_OVERRIDE_STYLE


def load_recitor_coaching_profiles(path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Loads the 6 structured Master-Recitor coaching rubrics lazily with mtime cache."""
    global _CACHE_KEY, _CACHE_PROFILES
    target = path or RECITOR_PROFILES_FILE
    if not target.exists():
        return {}
    try:
        st = target.stat()
        key = (str(target.resolve()), int(st.st_mtime_ns), int(st.st_size))
        if path is None and _CACHE_KEY == key and _CACHE_PROFILES:
            return _CACHE_PROFILES
        import json

        with open(target, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        out: Dict[str, Dict[str, Any]] = {}
        for item in doc.get("profiles", []) if isinstance(doc, dict) else []:
            if isinstance(item, dict) and item.get("profile_id"):
                pid = str(item["profile_id"]).strip()
                out[pid] = dict(item)
        if path is None:
            _CACHE_KEY = key
            _CACHE_PROFILES = out
        return out
    except Exception:
        return {}


def list_recitor_coaching_profiles() -> List[Dict[str, Any]]:
    profs = load_recitor_coaching_profiles()
    return [profs[pid] for pid in VALID_RECITOR_PROFILE_IDS if pid in profs]


def _classify_gemini_recitor_style(
    *,
    text: str,
    content_mode: str,
    mood: str,
    profiles: Dict[str, Dict[str, Any]],
) -> Optional[Tuple[str, str]]:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key or len((text or "").strip()) < 16:
        return None
    from backend.gemini_voice_coach import call_gemini_generate_json

    opts = "\n".join(f"- {pid}: {profiles[pid].get('tradition', pid)}" for pid in VALID_RECITOR_PROFILE_IDS if pid in profiles)
    prompt = (
        "Classify this Hindi/Urdu/Hinglish text into ONE best Master-Recitor coaching rubric.\n"
        f"Content mode: {content_mode}. Mood: {mood}.\nOptions:\n{opts}\n\n"
        'Return ONLY strict JSON: {"profile_id":"<exact_id>","reason":"<8-16 word explanation>"}\n\n'
        f"TEXT:\n{text[:900]}\n"
    )
    try:
        parsed, _ = call_gemini_generate_json(
            parts=[{"text": prompt}],
            temperature=0.1,
            max_output_tokens=140,
            timeout_sec=2.2,
            max_retries_per_model=1,
            max_models=1,
            max_total_sec=2.5,
            prefer_fast_models=True,
        )
        if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
            parsed = parsed[0]
        if isinstance(parsed, dict):
            pid = str(parsed.get("profile_id") or "").strip()
            reason = str(parsed.get("reason") or "").strip()
            if pid in profiles:
                return pid, reason or "Gemini literary register classification"
    except Exception as exc:
        _ = redact_sensitive_text(str(exc))
    return None


def select_recitor_coach_profile(
    *,
    text: str = "",
    script_mode: Optional[str] = None,
    content_mode: str = "poem",
    mood: str = "neutral",
    voice_role: Optional[str] = None,
    engine_group: Optional[str] = None,
    override_profile: Optional[str] = None,
    use_gemini: bool = False,
) -> Dict[str, Any]:
    """
    Auto-selects (or applies manual override for) the best Master-Recitor coaching
    rubric tailored to script, literary register, meter, content format, and role.
    """
    profiles = load_recitor_coaching_profiles()
    clean_ov = str(override_profile or "").strip().lower()
    if not clean_ov or clean_ov == "auto":
        active_global = get_owner_recitor_style_override()
        clean_ov = active_global if active_global != "auto" else "auto"

    def _pack(pid: str, reason: str, mode_lbl: str) -> Dict[str, Any]:
        p = dict(profiles.get(pid) or {})
        if not p:
            p = {
                "profile_id": pid,
                "display_name": pid.replace("_", " ").title(),
                "lehja_targets": [],
                "talaffuz_focus": [],
                "waqfa_guidance": "Balanced natural poetic breathing",
                "avoid_mistakes": [],
                "rate_bias": 0,
            }
        return {
            "profile_id": pid,
            "display_name": str(p.get("display_name") or pid),
            "tradition": str(p.get("tradition") or ""),
            "reason": reason,
            "lehja_targets": list(p.get("lehja_targets") or []),
            "talaffuz_focus": list(p.get("talaffuz_focus") or []),
            "waqfa_guidance": str(p.get("waqfa_guidance") or ""),
            "avoid_mistakes": list(p.get("avoid_mistakes") or []),
            "rate_bias": int(p.get("rate_bias", 0) or 0),
            "selection_mode": mode_lbl,
        }

    if clean_ov in VALID_RECITOR_PROFILE_IDS and clean_ov in profiles:
        return _pack(clean_ov, "Selected manually by owner in Coach UI / request.", "manual")

    raw = unicodedata.normalize("NFC", str(text or "").strip())
    c_mode = str(content_mode or "poem").strip().lower()
    s_mode = str(script_mode or "").strip().lower()
    eg = str(engine_group or "").strip()
    role = str(voice_role or "").strip()

    if role == "voice1_narrator" or c_mode == "story":
        return _pack(
            "dastangoi_storyteller",
            "Storyteller / Dastangoi format detected (crisp narrative hook, scene pacing, and conversational turns).",
            "auto",
        )

    ur_cnt = len(_URDU_SCRIPT_RE.findall(raw))
    dev_cnt = len(_DEV_SCRIPT_RE.findall(raw))
    lat_words = _LATIN_WORD_RE.findall(raw)
    if s_mode == "hinglish" or eg == "en-IN" or (len(lat_words) >= 3 and ur_cnt == 0 and dev_cnt == 0):
        return _pack(
            "hinglish_modern_reel",
            "Romanized Hinglish script/voice detected; coaching smooth vowel glide and urban code-switched cadence.",
            "auto",
        )

    tokens = [t.strip("।.,!?\"'“”‘’؛،۔:-—") for t in raw.split() if t.strip()]
    tok_low = {t.lower() for t in tokens}
    tok_set = set(tokens) | tok_low

    sufi_hits = len(tok_set & _SUFI_TERMS)
    ghazal_hits = len(tok_set & _GHAZAL_URDU_TERMS)
    hindi_hits = len(tok_set & _SHUDDH_HINDI_TERMS)
    nazm_hits = len(tok_set & _NAZM_MODERN_TERMS)
    tatsam_clusters = len(re.findall(r"(?:क्ष|त्र|ज्ञ|श्र|ृ)", raw))

    nfd = unicodedata.normalize("NFD", raw)
    # Count Persian/Arabic-borrowed nuqtas (क़, ख़, ग़, ज़, फ़); exclude native Hindi flaps ड़/ढ़
    nuqta_cnt = len(re.findall(r"[कखगजफ]\u093c", nfd)) + len(re.findall(r"[خغزذضظفق]", raw))
    izafat_cnt = len(re.findall(r"-[एइ]-|\b[\u0620-\u06FF]+\u0650\b", raw))
    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    has_dialogue = ('"' in raw or "“" in raw or "कहा" in raw or "کہا" in raw)
    sentence_dots = raw.count("।") + raw.count("۔") + raw.count(".")
    if sentence_dots >= 3 and has_dialogue and len(lines) <= 4:
        return _pack(
            "dastangoi_storyteller",
            "Prose storytelling & quoted dialogue cues detected; routing to Dastangoi Storyteller rubric.",
            "auto",
        )

    if sufi_hits >= 2 or (sufi_hits >= 1 and str(mood).lower() == "calm" and ghazal_hits <= 1):
        return _pack(
            "sufi_spiritual_kalam",
            f"Spiritual/mystical imagery detected ({sufi_hits} Sufi marker(s)); routing to resonant meditative waqfa rubric.",
            "auto",
        )

    if ur_cnt >= 8 or s_mode == "urdu" or eg == "ur-PK" or (nuqta_cnt >= 2 and (ghazal_hits >= 1 or izafat_cnt >= 1 or len(lines) >= 2)) or ghazal_hits >= 2:
        if nazm_hits >= 3 and ghazal_hits == 0 and len(lines) >= 4:
            return _pack(
                "modern_intimate_nazm",
                "Reflective modern imagery with mixed conversational lines; routing to Modern Intimate Nazm rubric.",
                "auto",
            )
        return _pack(
            "classical_ghazal_mehfil",
            f"Persian-Urdu ghazal diction detected (nuqtas={nuqta_cnt}, ghazal motifs={ghazal_hits}, lines={len(lines)}).",
            "auto",
        )

    if hindi_hits >= 1 or (dev_cnt >= 8 and nuqta_cnt == 0 and tatsam_clusters >= 1 and nazm_hits <= 1):
        return _pack(
            "shuddh_hindi_kavita",
            f"Literary Hindi tatsam/conjunct register detected (tatsam={hindi_hits}, conjuncts={tatsam_clusters}).",
            "auto",
        )

    if use_gemini:
        gem_pick = _classify_gemini_recitor_style(
            text=raw,
            content_mode=c_mode,
            mood=mood,
            profiles=profiles,
        )
        if gem_pick:
            return _pack(gem_pick[0], gem_pick[1], "gemini")

    return _pack(
        "modern_intimate_nazm",
        "Contemporary conversational poetry/reflection detected; routing to intimate modern nazm rubric.",
        "auto",
    )
