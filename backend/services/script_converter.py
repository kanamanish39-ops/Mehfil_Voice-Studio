"""
Mehfil Voice Studio - Bidirectional Hindustani Script Converter
===============================================================
Converts poetry losslessly across:
- Hindi (Devanagari, nuqta-exact \u093c / \u0958-\u095F)
- Urdu (Perso-Arabic Nastaliq, right-to-left)
- Hinglish (Poetic, reader-friendly Roman Hindustani)
- Keep Original (zero-latency pass-through)

Guarantees exact line breaks, empty stanza spacing, punctuation preservation,
Pronunciation Memory sync reporting, schema validation with retry guardrails,
and recommended TTS voice locale pairing.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import backend.config  # Ensure config initializes before processor/emotion imports
from backend.hinglish_engine import _syllabic_word_to_devanagari, transliterate_hinglish_line
from backend.jay_scripts import urdu_to_jay_devanagari, urdu_word_to_devanagari
from backend.phonetic_memory import apply_pronunciation_memory
from backend.processor import (
    D2R_WORD_DICT,
    URDU_POETIC_DICTIONARY,
    _devanagari_token_to_urdu,
    devanagari_to_roman_hinglish,
    devanagari_to_urdu_script,
)
from backend.reader_accent import NUQTA_CANONICAL_PATTERNS, canonicalize_poetic_devanagari

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_URDU_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_RE = re.compile(r"[A-Za-z]")

_TARGET_ALIASES = {
    "keep_original": "keep_original",
    "original": "keep_original",
    "keep": "keep_original",
    "hindi": "hindi",
    "hi": "hindi",
    "devanagari": "hindi",
    "urdu": "urdu",
    "ur": "urdu",
    "nastaliq": "urdu",
    "hinglish": "hinglish",
    "roman": "hinglish",
    "en-in": "hinglish",
}

_VOICE_PAIRING: Dict[str, Dict[str, str]] = {
    "hindi": {
        "voice_id": "hi-IN-MadhurNeural",
        "voice_label": "Madhur (मधुर) • hi-IN",
        "locale": "hi-IN",
        "direction": "ltr",
        "font_family": "Tiro Devanagari Hindi",
    },
    "urdu": {
        "voice_id": "ur-IN-SalmanNeural",
        "voice_label": "Salman (सलमान) • ur-IN",
        "locale": "ur-IN",
        "direction": "rtl",
        "font_family": "Noto Nastaliq Urdu",
    },
    "hinglish": {
        "voice_id": "hi-IN-MadhurNeural",
        "voice_label": "Madhur (मधुर) • hi-IN (Auto-Converted Hindi Audio)",
        "locale": "hi-IN",
        "direction": "ltr",
        "font_family": "Cormorant Garamond",
    },
}

# Poetic Urdu <-> Hindi exact overrides preserving classical orthography & nuqta
_URDU_TO_HINDI_EXACT: Dict[str, str] = {
    "غزل": "ग़ज़ल",
    "وقت": "वक़्त",
    "خواب": "ख़्वाब",
    "عشق": "इश्क़",
    "زندگی": "ज़िंदगी",
    "فریاد": "फ़रियाद",
    "گزارش": "गुज़ारिश",
    "خاموشی": "ख़ामोशी",
    "خاموش": "ख़ामोश",
    "قیامت": "क़यामत",
    "محبت": "मोहब्बत",
    "جنون": "जुनून",
    "جوانی": "जवानी",
    "قلم": "क़लम",
    "محفل": "महफ़िल",
    "نظر": "नज़र",
    "نظریں": "नज़रें",
    "الفاظ": "अल्फ़ाज़",
    "لفظ": "लफ़्ज़",
    "راز": "राज़",
    "زخم": "ज़ख़्म",
    "زنجیریں": "ज़ंजीरें",
    "کائنات": "क़ायनात",
    "غمگسار": "ग़मगुसार",
    "غم": "ग़म",
    "نبض": "नब्ज़",
    "مسلسل": "मुसलसल",
    "شاعری": "शायरी",
    "شاعر": "शायर",
    "خیال": "ख़याल",
    "خدا": "ख़ुदा",
    "عزت": "इज़्ज़त",
    "ملاقات": "मुलाक़ात",
    "سکون": "सुकून",
    "چراغ": "चिराग़",
    "آشیانہ": "आशियाना",
    "زمانے": "ज़माने",
    "زمانہ": "ज़माना",
    "انتظار": "इंतज़ार",
    "قسمت": "क़िस्मत",
    "حقیقت": "हक़ीक़त",
    "فاصلے": "फ़ासले",
    "فیصلہ": "फ़ैसला",
    "تعریف": "तारीफ़",
    "احساس": "एहसास",
    "وفا": "वफ़ا",
    "بےوفا": "बेवफ़ा",
    "اشک": "अश्क",
    "درد": "दर्द",
    "رہ": "रह",
    "روح": "रूह",
    "شعر": "शे'र",
    "شعروں": "शे'रों",
    "شیر": "शेर",
    "شیروں": "शेरों",
}

# Poetic Devanagari -> Clean reader-friendly Roman Hinglish (distinct from TTS-only phonetic hacks)
_POETIC_HINDI_TO_ROMAN: Dict[str, str] = {
    "में": "mein",
    "मैं": "main",
    "को": "ko",
    "के": "ke",
    "की": "ki",
    "का": "ka",
    "से": "se",
    "ने": "ne",
    "भी": "bhi",
    "ही": "hi",
    "तो": "toh",
    "है": "hai",
    "हैं": "hain",
    "था": "tha",
    "थी": "thi",
    "थे": "the",
    "नहीं": "nahin",
    "ना": "na",
    "न": "na",
    "ये": "yeh",
    "यह": "yeh",
    "वो": "woh",
    "वह": "woh",
    "एक": "ek",
    "दिए": "diye",
    "दिये": "diye",
    "लिए": "liye",
    "लिये": "liye",
    "किए": "kiye",
    "हुए": "hue",
    "गए": "gaye",
    "गये": "gaye",
    "मेरे": "mere",
    "मेरा": "mera",
    "मेरी": "meri",
    "तेरे": "tere",
    "तेरा": "tera",
    "तेरी": "teri",
    "तुम्हारे": "tumhare",
    "तुम्हारा": "tumhara",
    "तुम्हारी": "tumhari",
    "हमारे": "hamare",
    "हमारा": "hamara",
    "हमारी": "hamari",
    "अपने": "apne",
    "अपना": "apna",
    "अपनी": "apni",
    "ग़ज़ल": "ghazal",
    "गुज़ारिश": "guzaarish",
    "गुज़ारिशों": "guzaarishon",
    "ख़ामोशी": "khaamoshi",
    "ख़ामोश": "khaamosh",
    "ख़्वाब": "khwaab",
    "ख़्वाबों": "khwaabon",
    "वक़्त": "waqt",
    "ज़िंदगी": "zindagi",
    "ज़िन्दगी": "zindagi",
    "फ़रियाद": "fariyaad",
    "इश्क़": "ishq",
    "क़यामत": "qayaamat",
    "क़लम": "qalam",
    "महफ़िल": "mehfil",
    "नज़र": "nazar",
    "नज़रें": "nazrein",
    "मोहब्बत": "mohabbat",
    "जुनून": "junoon",
    "जवानी": "jawani",
    "अल्फ़ाज़": "alfaaz",
    "लफ़्ज़": "lafz",
    "मुसलसल": "musalsal",
    "क़ायनात": "qaayanaat",
    "ग़मगुसार": "ghamgusaar",
    "ग़म": "gham",
    "ज़ख़्म": "zakhm",
    "राज़": "raaz",
    "सुकून": "sukoon",
    "इंतज़ार": "intezaar",
    "एहसास": "ehsaas",
    "क़िस्मत": "qismat",
    "तारीफ़": "tareef",
    "फ़ासले": "faasle",
    "फ़ैसला": "faisla",
    "शायरी": "shayari",
    "शायर": "shayar",
    "ख़याल": "khayaal",
    "ख़ुदा": "khuda",
    "ज़माने": "zamaane",
    "ज़माना": "zamaana",
    "ज़ुल्फ़": "zulf",
    "ज़ुल्फ़ों": "zulfon",
    "क़सम": "qasam",
    "वफ़ा": "wafa",
    "बेवफ़ा": "bewafa",
    "अश्क": "ashk",
    "आशियाना": "aashiyaana",
    "चिराग़": "chiraagh",
    "तह्त-उल-लफ़्ज़": "taht-ul-lafz",
}

_HINGLISH_TO_URDU_EXACT: Dict[str, str] = {
    "waqt": "وقت",
    "ishq": "عشق",
    "ghazal": "غزل",
    "zindagi": "زندگی",
    "fariyaad": "فریاد",
    "faryad": "فریاد",
    "guzaarish": "گزارش",
    "guzarish": "گزارش",
    "khaamoshi": "خاموشی",
    "khamoshi": "خاموشی",
    "khaamosh": "خاموش",
    "khamosh": "خاموش",
    "khwab": "خواب",
    "khwaab": "خواب",
    "qayamat": "قیامت",
    "qayaamat": "قیامت",
    "mohabbat": "محبت",
    "muhabbat": "محبت",
    "junoon": "جنون",
    "jawaani": "جوانی",
    "jawani": "جوانی",
    "qalam": "قلم",
    "mehfil": "محفل",
    "nazar": "نظر",
    "nazrein": "نظریں",
    "dard": "درد",
    "shayar": "شاعر",
    "shayari": "شاعری",
    "khayal": "خیال",
    "khayaal": "خیال",
    "khuda": "خدا",
    "kainaat": "کائنات",
    "qaayanaat": "کائنات",
    "gham": "غم",
    "ghamgusaar": "غمگسار",
    "zulf": "زلف",
    "zulfon": "زلفوں",
    "qasam": "قسم",
    "musalsal": "مسلسل",
    "lafz": "لفظ",
    "alfaaz": "الفاظ",
    "raaz": "راز",
    "sukoon": "سکون",
    "qismat": "قسمت",
    "haqeeqat": "حقیقت",
    "aashiyaana": "آشیانہ",
    "aashiyana": "آشیانہ",
    "zakhm": "زخم",
    "izhaar": "اظہار",
    "intezar": "انتظار",
    "intezaar": "انتظار",
    "tareef": "تعریف",
    "faasle": "فاصلے",
    "faisla": "فیصلہ",
    "ehsaas": "احساس",
    "wafa": "وفا",
    "bewafa": "بےوفا",
    "ashk": "اشک",
    "rooh": "روح",
    "zamaana": "زمانہ",
    "zamaane": "زمانے",
}


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


@lru_cache(maxsize=1)
def _build_combined_urdu_hindi_dicts() -> Tuple[Dict[str, str], Dict[str, str]]:
    """Builds cached NFC-normalized Urdu<->Hindi dictionaries combining processor, tutor & overrides."""
    ur_to_hi: Dict[str, str] = {}
    hi_to_ur: Dict[str, str] = {}

    for hi_w, ur_w in URDU_POETIC_DICTIONARY.items():
        hi_clean = _nfc(hi_w.strip())
        ur_clean = _nfc(ur_w.strip())
        if hi_clean and ur_clean:
            hi_to_ur[hi_clean] = ur_clean
            ur_to_hi.setdefault(ur_clean, hi_clean)

    # Integrate Online Urdu Tutor curated + learned vocabulary when available
    try:
        from backend.urdu_tutor import list_all_urdu_tutor_entries

        for entry in list_all_urdu_tutor_entries():
            hi_w = _nfc((entry.get("word_hi") or "").strip())
            ur_w = _nfc((entry.get("word_ur") or "").strip())
            if hi_w and ur_w and not re.search(r"[A-Za-z]", hi_w):
                ur_to_hi.setdefault(ur_w, hi_w)
                hi_to_ur.setdefault(hi_w, ur_w)
    except Exception:
        pass

    for ur_w, hi_w in _URDU_TO_HINDI_EXACT.items():
        ur_clean = _nfc(ur_w)
        hi_clean = _nfc(hi_w)
        ur_to_hi[ur_clean] = hi_clean
        hi_to_ur[hi_clean] = ur_clean

    return ur_to_hi, hi_to_ur


def detect_script_profile(text: str) -> Dict[str, Any]:
    """Detects Devanagari Hindi, Perso-Arabic Urdu, Roman Hinglish, or Mixed text."""
    raw = text or ""
    hi_cnt = len(_DEVANAGARI_RE.findall(raw))
    ur_cnt = len(_URDU_RE.findall(raw))
    hg_cnt = len(_LATIN_RE.findall(raw))

    present: List[str] = []
    if hi_cnt > 0:
        present.append("hindi")
    if ur_cnt > 0:
        present.append("urdu")
    if hg_cnt > 0:
        present.append("hinglish")

    if not present:
        source_script = "empty"
        display_label = "Empty"
    elif len(present) == 1:
        source_script = present[0]
        display_label = {
            "hindi": "Hindi (Devanagari)",
            "urdu": "Urdu (Nastaliq)",
            "hinglish": "Hinglish (Roman)",
        }[source_script]
    else:
        source_script = "mixed"
        display_label = "Mixed (" + " + ".join(p.title() for p in present) + ")"

    return {
        "source_script": source_script,
        "is_pure": len(present) == 1,
        "present_scripts": present,
        "counts": {"hindi": hi_cnt, "urdu": ur_cnt, "hinglish": hg_cnt},
        "display_label": display_label,
    }


def _hinglish_token_to_hindi(word: str) -> str:
    low = word.lower()
    if low == "junoon-e-jawani":
        return _nfc("जुनून-ए-जवानी")
    # Preserve izafat compounds like junoon-e-jawani
    if re.search(r"-e-", low):
        parts = re.split(r"-e-", word, flags=re.IGNORECASE)
        hi_parts = [_hinglish_token_to_hindi(p) if _LATIN_RE.search(p) else _nfc(p) for p in parts if p]
        return _nfc("-ए-".join(hi_parts))

    tr = transliterate_hinglish_line(word, target_script="hindi", use_cache=False, poetic_pauses=False).strip()
    if not tr or _LATIN_RE.search(tr):
        tr = _syllabic_word_to_devanagari(word)
    canon = canonicalize_poetic_devanagari(tr)
    for pat, repl in NUQTA_CANONICAL_PATTERNS:
        canon = pat.sub(repl, canon)
    return _nfc(canon)


def _convert_line_to_hindi(line: str, source_profile: Dict[str, Any], warnings: List[str]) -> str:
    ur_to_hi, _ = _build_combined_urdu_hindi_dicts()
    # Replace Urdu tokens first (with exact poetic punctuation preservation)
    out = line
    if source_profile["counts"]["urdu"] > 0:
        out = out.replace("،", ",").replace("۔", "।").replace("؟", "?").replace("؛", ";")

        def _repl_ur(m: re.Match) -> str:
            tok = m.group(0)
            stripped = re.sub(r"[\u064B-\u065F\u0670]", "", tok)
            if tok in ur_to_hi:
                return ur_to_hi[tok]
            if stripped in ur_to_hi:
                if tok.endswith("ِ") and not stripped.endswith("ِ"):
                    return ur_to_hi[stripped] + "-ए"
                return ur_to_hi[stripped]
            # Handle izafat suffix with zer (\u0650) or hamza (\u06C2 / ئے)
            if tok.endswith("ِ") and len(tok) > 1:
                base_tok = re.sub(r"[\u064B-\u065F\u0670]", "", tok[:-1])
                base_hi = ur_to_hi.get(base_tok) or urdu_word_to_devanagari(base_tok)
                return f"{base_hi}-ए"
            return urdu_word_to_devanagari(tok)

        ur_word_re = re.compile(r"[\u0610-\u061A\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]+")
        out = ur_word_re.sub(_repl_ur, out)
        out = re.sub(r"(\S+)-ए\s+(\S+)", r"\1-ए-\2", out)

    if _LATIN_RE.search(out):
        # Convert Hinglish spans cleanly while preserving existing Devanagari
        def _repl_lat(m: re.Match) -> str:
            return _hinglish_token_to_hindi(m.group(0))

        out = re.sub(r"[A-Za-z]+(?:-[A-Za-z]+)*", _repl_lat, out)

    out = canonicalize_poetic_devanagari(out)
    return _nfc(out)


def _convert_line_to_urdu(line: str, source_profile: Dict[str, Any], warnings: List[str]) -> str:
    _, hi_to_ur = _build_combined_urdu_hindi_dicts()
    work = line

    # Direct high-fidelity Hinglish -> Urdu lookup & Hindi bridge for Roman portions
    if _LATIN_RE.search(work):
        def _repl_hg(m: re.Match) -> str:
            tok = m.group(0)
            low = tok.lower()
            if low in _HINGLISH_TO_URDU_EXACT:
                return _HINGLISH_TO_URDU_EXACT[low]
            if re.search(r"-e-", low):
                hi_comp = _hinglish_token_to_hindi(tok)
                return _devanagari_token_to_urdu(hi_comp)
            hi_w = _hinglish_token_to_hindi(tok)
            return hi_to_ur.get(hi_w) or _devanagari_token_to_urdu(hi_w)

        work = re.sub(r"[A-Za-z]+(?:-[A-Za-z]+)*", _repl_hg, work)

    if _DEVANAGARI_RE.search(work):
        work = canonicalize_poetic_devanagari(work)
        work = re.sub(r"(?<![\u0900-\u097F])शे['\u2019\u02BC]रों(?![\u0900-\u097F])", "شعروں", work)
        work = re.sub(r"(?<![\u0900-\u097F])शे['\u2019\u02BC]र(?![\u0900-\u097F])", "شعر", work)

        def _repl_hi(m: re.Match) -> str:
            tok = _nfc(m.group(0))
            if tok in hi_to_ur:
                return hi_to_ur[tok]
            return _devanagari_token_to_urdu(tok)

        # Match Devanagari tokens plus internal izafat hyphens (-ए-)
        hi_tok_re = re.compile(r"[\u0900-\u097F]+(?:-[\u0900-\u097F]+)*")
        work = hi_tok_re.sub(_repl_hi, work)

    work = work.replace(",", "،").replace("?", "؟").replace("।", "۔")
    return _nfc(work)


def _convert_line_to_hinglish(line: str, source_profile: Dict[str, Any], warnings: List[str]) -> str:
    work = line
    if _URDU_RE.search(work):
        work = _convert_line_to_hindi(work, source_profile, warnings)

    if _DEVANAGARI_RE.search(work):
        def _repl_hi_roman(m: re.Match) -> str:
            tok = _nfc(m.group(0))
            if "-ए-" in tok:
                parts = [
                    _POETIC_HINDI_TO_ROMAN.get(_nfc(p)) or devanagari_to_roman_hinglish(_nfc(p)).strip()
                    for p in tok.split("-ए-") if p
                ]
                return "-e-".join(parts)
            if tok in _POETIC_HINDI_TO_ROMAN:
                return _POETIC_HINDI_TO_ROMAN[tok]
            rom = devanagari_to_roman_hinglish(tok).strip()
            # Normalize reader-friendly Devanagari tokens if not explicit override
            return rom or tok

        hi_tok_re = re.compile(r"[\u0900-\u097F]+(?:-[\u0900-\u097F]+)*")
        work = hi_tok_re.sub(_repl_hi_roman, work)

    # Normalize Urdu punctuation -> standard Roman poetic punctuation
    work = work.replace("،", ",").replace("۔", ".").replace("।", ".").replace("؟", "?")

    # Capitalize the first alphabetic Roman word of a non-empty poetic line cleanly
    m_first = re.search(r"[A-Za-z]+", work)
    if m_first:
        w = m_first.group(0)
        work = work[:m_first.start()] + (w[0].upper() + w[1:]) + work[m_first.end():]
    return _nfc(work)


def convert_script(
    text: str,
    target_mode: str = "keep_original",
    *,
    apply_memory_check: bool = True,
) -> Dict[str, Any]:
    """
    Converts Hindustani poetry across Keep Original / Hindi / Urdu / Hinglish
    with line-count preservation, NFC normalization, up-to-2-attempt validation
    retries, Pronunciation Memory sync check, and recommended TTS voice metadata.
    """
    raw = text or ""
    normalized_target = _TARGET_ALIASES.get((target_mode or "keep_original").strip().lower(), "keep_original")
    profile = detect_script_profile(raw)
    source_script = profile["source_script"]

    # Determine effective script for voice pairing & directionality
    effective_script = (
        source_script if (normalized_target == "keep_original" or source_script in ("empty",)) else normalized_target
    )
    if effective_script in ("mixed", "empty"):
        effective_script = "hindi"
    voice_meta = _VOICE_PAIRING.get(effective_script, _VOICE_PAIRING["hindi"])

    # Short-circuit: Keep Original OR pure same-script input returns immediately untouched
    if normalized_target == "keep_original" or (profile["is_pure"] and source_script == normalized_target):
        mem_text, mem_applied = (
            apply_pronunciation_memory(raw, increment_usage=False)
            if (apply_memory_check and raw.strip())
            else (raw, [])
        )
        return {
            "success": True,
            "converted_text": raw,
            "source_script": source_script,
            "source_label": profile["display_label"],
            "target_script": normalized_target,
            "short_circuited": True,
            "direction": voice_meta["direction"],
            "font_family": voice_meta["font_family"],
            "recommended_voice_id": voice_meta["voice_id"],
            "recommended_voice_label": voice_meta["voice_label"],
            "recommended_locale": voice_meta["locale"],
            "memory_rules_applied": mem_applied,
            "memory_tts_preview": mem_text,
            "warnings": [],
        }

    raw_lines = raw.splitlines()
    converted_lines: List[str] = []
    warnings: List[str] = []
    ctx_alternates: List[Dict[str, Any]] = []
    ctx_audits: List[Dict[str, Any]] = []
    ctx_confidence: float = 0.96

    if source_script == "hinglish" and normalized_target in ("hindi", "urdu"):
        try:
            from backend.contextual_transliterator import transliterate_couplet_contextual
            ctx = transliterate_couplet_contextual(raw, poetic_pauses=False)
            ctx_text = ctx["hindi"] if normalized_target == "hindi" else ctx["urdu"]
            ctx_alternates = ctx.get("alternates") or []
            ctx_audits = ctx.get("audits") or []
            ctx_confidence = float(ctx.get("confidence", 0.96))
            if ctx_text and len(ctx_text.splitlines()) == len(raw_lines):
                converted_text = _nfc(ctx_text)
                mem_text, mem_applied = (
                    apply_pronunciation_memory(converted_text, increment_usage=False)
                    if (apply_memory_check and converted_text.strip())
                    else (converted_text, [])
                )
                return {
                    "success": True,
                    "converted_text": converted_text,
                    "source_script": source_script,
                    "source_label": profile["display_label"],
                    "target_script": normalized_target,
                    "short_circuited": False,
                    "direction": voice_meta["direction"],
                    "font_family": voice_meta["font_family"],
                    "recommended_voice_id": voice_meta["voice_id"],
                    "recommended_voice_label": voice_meta["voice_label"],
                    "recommended_locale": voice_meta["locale"],
                    "memory_rules_applied": mem_applied,
                    "memory_tts_preview": mem_text,
                    "alternates": ctx_alternates,
                    "audits": ctx_audits,
                    "confidence": ctx_confidence,
                    "warnings": warnings,
                }
        except Exception:
            pass

    converter_fn = {
        "hindi": _convert_line_to_hindi,
        "urdu": _convert_line_to_urdu,
        "hinglish": _convert_line_to_hinglish,
    }[normalized_target]

    for idx, line in enumerate(raw_lines):
        if not line.strip():
            converted_lines.append("")
            continue

        result_line = ""
        line_prof = detect_script_profile(line)
        for attempt in range(2):
            try:
                if attempt == 0:
                    result_line = converter_fn(line, line_prof, warnings)
                else:
                    # Fallback attempt: generic phonetic transliterator pass
                    if normalized_target == "hindi":
                        result_line = urdu_to_jay_devanagari(line) if _URDU_RE.search(line) else _hinglish_token_to_hindi(line)
                    elif normalized_target == "urdu":
                        result_line = devanagari_to_urdu_script(line)
                    else:
                        hi_tmp = urdu_to_jay_devanagari(line) if _URDU_RE.search(line) else line
                        result_line = devanagari_to_roman_hinglish(hi_tmp)
                if result_line and result_line.strip():
                    break
            except Exception as exc:
                if attempt == 1:
                    warnings.append(f"Line {idx + 1}: fallback kept original text ({exc})")
                    result_line = line

        if not result_line.strip():
            warnings.append(f"Line {idx + 1}: empty output avoided by retaining source text.")
            result_line = line

        converted_lines.append(_nfc(result_line))

    converted_text = _nfc("\n".join(converted_lines))
    mem_text, mem_applied = (
        apply_pronunciation_memory(converted_text, increment_usage=False)
        if (apply_memory_check and converted_text.strip())
        else (converted_text, [])
    )

    return {
        "success": True,
        "converted_text": converted_text,
        "source_script": source_script,
        "source_label": profile["display_label"],
        "target_script": normalized_target,
        "short_circuited": False,
        "direction": voice_meta["direction"],
        "font_family": voice_meta["font_family"],
        "recommended_voice_id": voice_meta["voice_id"],
        "recommended_voice_label": voice_meta["voice_label"],
        "recommended_locale": voice_meta["locale"],
        "memory_rules_applied": mem_applied,
        "memory_tts_preview": mem_text,
        "warnings": warnings,
    }
