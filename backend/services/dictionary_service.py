"""
Mehfil Voice Studio - 2-Tier Poetic Dictionary & Tri-Engine Pronunciation Sync (T2)
===================================================================================
Cleanly separates **display spelling** (`display_word`) from **engine-specific TTS
spoken phonetics** (`spoken_hi`, `spoken_ur`, `spoken_en`) so Listen and all 21 voices
produce authentic Mushaira recitation without ever leaking IPA or raw misreadings:
  - Tier 1 (< 50 ms): Curated poetic phonetic dictionary + seed/izafat/fixes.
  - Tier 2 (Gemini + Cache): On unseen/weak words, calls Gemini via `get_gemini_model_chain()`
    using HTTP header `x-goog-api-key` (NEVER `?key=`), validates against IPA/no-ops with
    re-prompt retry, and caches JSON in Cloudflare R2 + `DATA_DIR/dictionary_cache.json`.
  - Tri-Engine Cross-Voice Sync: Strictly script-isolated user overrides:
      * `hi-IN`: Edge-TTS Devanagari phonetic spelling (`<= 1` hyphen, zero IPA)
      * `ur-PK`: Urdu Nastaliq with aerab/diacritics (zero Devanagari/Latin bleed)
      * `en-IN`: Pronounceable phonetic Latin syllables (zero IPA/Devanagari/Urdu bleed)
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import unicodedata
from typing import Any, Dict, List, Optional

import requests

from backend.config import DATA_DIR
from backend.gemini_voice_coach import get_gemini_model_chain
from backend.poetic_pronunciation_seed import find_seed_entry
from backend.pronunciation_engine import CURATED_IZAFAT_RULES
from backend.services.phonetic_guard import is_cross_homograph_pair, is_protected_plain_homograph
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.dictionary_service")

_DICT_CACHE_FILE = DATA_DIR / "dictionary_cache.json"
_DICT_CACHE_SCHEMA = "dict_v2"
_DICT_R2_CACHE_SCHEMA = "dict_v3"
_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

# IPA delimiters/symbols and raw SSML tags are strictly forbidden in free TTS phonetic fields
_IPA_ARTIFACT_RE = re.compile(
    r"(<[^>]+>|/[^\s/]{2,}/|\[[^\]]{2,}\]|[əɑːʃʒʔʕɡŋʈɖɾɲɪʊɛɔæˈˌʰʲ])"
)


def _nfc(text: Any) -> str:
    return unicodedata.normalize("NFC", str(text or "")).strip()


def _detect_script(word: str) -> str:
    w = _nfc(word)
    if re.search(r"[\u0600-\u06FF]", w):
        return "urdu"
    if re.search(r"[\u0900-\u097F]", w):
        return "hindi"
    return "hinglish"


def _strip_excess_hyphens(text: str, max_hyphens: int = 1) -> str:
    s = _nfc(text)
    if not s or s.count("-") <= max_hyphens:
        return s
    parts = [p for p in s.split("-") if p]
    if len(parts) <= 1:
        return s.replace("-", "")
    if max_hyphens <= 0:
        return "".join(parts)
    return f"{parts[0]}-{''.join(parts[1:])}"


def _has_ipa_or_xml(text: str) -> bool:
    return bool(_IPA_ARTIFACT_RE.search(_nfc(text)))


def _phoneticize_devanagari_fallback(word: str) -> str:
    """
    Applies clean deterministic Hindi schwa-deletion or syllable anchoring for unknown
    Devanagari compounds when offline so TTS avoids flat mechanical syllable-by-syllable reading.
    """
    w = _nfc(word)
    if not w or not re.search(r"[\u0900-\u097F]", w):
        return w
    # Medial schwa drop before -ना / -नी / -ने / -ता / -ती (e.g. रचना -> रच्ना, धड़कन handles below)
    w_schwa = re.sub(
        r"([\u0915-\u0939]\u093C?)([\u0915-\u0939]\u093C?)(?=[\u0915-\u0939][\u093E-\u094C\u0962\u0963])",
        lambda m: f"{m.group(1)}{m.group(2)}\u094D" if len(w) >= 3 and w.endswith(("ना", "नी", "ने", "ता", "ती")) else m.group(0),
        w,
        count=1,
    )
    if w_schwa != w:
        return w_schwa
    return w


# High-frequency curated Mushaira / Hindi-Urdu poetic dictionary separating exact written
# display_word from distinct TTS-speakable forms (spoken_hi, spoken_ur, spoken_en).
_CURATED_POETIC_PHONETIC_BANK: List[Dict[str, Any]] = [
    {
        "display_word": "ज़माना",
        "meaning_cue": "era, age, or worldly times",
        "spoken_hi": "ज़-माना",
        "spoken_ur": "زَمَانَہ",
        "spoken_en": "za-maanaa",
        "category": "z_nuqta",
        "aliases": ["zamana", "zamaana", "zamaanaa", "زمانہ", "زَمَانَہ", "ज़-माना"],
    },
    {
        "display_word": "ख़ामोशी",
        "meaning_cue": "eloquent silence or stillness",
        "spoken_hi": "ख़ा-मोशी",
        "spoken_ur": "خَاموشِی",
        "spoken_en": "khaamo-shee",
        "category": "guttural_nuqta",
        "aliases": ["खामोशी", "khamoshi", "khaamoshi", "خاموشی", "خَاموشِی", "ख़ा-मोशी"],
    },
    {
        "display_word": "इश्क़",
        "meaning_cue": "passionate love or devotion",
        "spoken_hi": "इश्क़्",
        "spoken_ur": "عِشق",
        "spoken_en": "ishk",
        "category": "uvular_nuqta",
        "aliases": ["इश्क", "ishq", "ishk", "عشق", "عِشق", "इश्क़्"],
    },
    {
        "display_word": "रचना",
        "meaning_cue": "poetic creation or composition",
        "spoken_hi": "रच्ना",
        "spoken_ur": "رَچنَا",
        "spoken_en": "rach-naa",
        "category": "schwa_drop",
        "aliases": ["rachna", "rachnaa", "रच्ना", "رچنا", "رَچنَا"],
    },
    {
        "display_word": "दर्द-ए-दिल",
        "meaning_cue": "heartache or lover's pain",
        "spoken_hi": "दर्दे दिल",
        "spoken_ur": "دَردِ دِل",
        "spoken_en": "darde dil",
        "category": "izafat",
        "aliases": ["दर्दे दिल", "dard-e-dil", "darde dil", "دردِ دل", "دَردِ دِل", "दर्दे-दिल"],
    },
    {
        "display_word": "धड़कन",
        "meaning_cue": "heartbeat or pulse",
        "spoken_hi": "धड़्कन",
        "spoken_ur": "دھَڑکَن",
        "spoken_en": "dhad-kan",
        "category": "schwa_drop",
        "aliases": ["धड़्कन", "dhadkan", "دھڑکن", "دھَڑکَن"],
    },
    {
        "display_word": "अक्सर",
        "meaning_cue": "often or frequently",
        "spoken_hi": "अक्सर्",
        "spoken_ur": "اَکثَر",
        "spoken_en": "ak-sar",
        "category": "schwa_drop",
        "aliases": ["अक्सर्", "aksar", "اکثر", "اَکثَر"],
    },
    {
        "display_word": "महफ़िल",
        "meaning_cue": "intimate poetry gathering",
        "spoken_hi": "मह्फ़िल",
        "spoken_ur": "مَحفِل",
        "spoken_en": "meh-fil",
        "category": "schwa_drop",
        "aliases": ["मेहफिल", "महफिल", "mehfil", "mahfil", "محفل", "مَحفِل", "मह्फ़िल"],
    },
    {
        "display_word": "वक़्त",
        "meaning_cue": "time or fleeting moment",
        "spoken_hi": "वक़्त्",
        "spoken_ur": "وَقت",
        "spoken_en": "waqt",
        "category": "uvular_nuqta",
        "aliases": ["वक्त", "waqt", "wakt", "وقت", "وَقت", "वक़्त्"],
    },
    {
        "display_word": "ज़िंदगी",
        "meaning_cue": "life and living journey",
        "spoken_hi": "ज़िं-दगी",
        "spoken_ur": "زِندَگی",
        "spoken_en": "zinda-gee",
        "category": "z_nuqta",
        "aliases": ["जिंदगी", "ज़िन्दगी", "जिन्दगी", "zindagi", "زندگی", "زِندَگی", "ज़िं-दगी"],
    },
    {
        "display_word": "मोहब्बत",
        "meaning_cue": "deep affection and love",
        "spoken_hi": "मु-हब्बत",
        "spoken_ur": "مُحَبَّت",
        "spoken_en": "muhab-bat",
        "category": "syllable_break",
        "aliases": ["मुहब्बत", "mohabbat", "muhabbat", "محبت", "مُحَبَّت", "मु-हब्बत"],
    },
    {
        "display_word": "इंतज़ार",
        "meaning_cue": "longing wait or anticipation",
        "spoken_hi": "इंति-ज़ार",
        "spoken_ur": "اِنتِظَار",
        "spoken_en": "inte-zaar",
        "category": "z_nuqta",
        "aliases": ["इंतजार", "इंतिज़ार", "intezaar", "intezar", "انتظار", "اِنتِظَار", "इंति-ज़ार"],
    },
    {
        "display_word": "तसव्वुर",
        "meaning_cue": "vivid imagination or daydream",
        "spoken_hi": "त-सव्वुर",
        "spoken_ur": "تَصَوُّر",
        "spoken_en": "ta-savvur",
        "category": "syllable_break",
        "aliases": ["tasavvur", "tasawwur", "تصور", "تَصَوُّر", "त-सव्वुर"],
    },
    {
        "display_word": "फ़रियाद",
        "meaning_cue": "plaintive plea or cry",
        "spoken_hi": "फ़-रियाद",
        "spoken_ur": "فَریَاد",
        "spoken_en": "fa-riyaad",
        "category": "f_nuqta",
        "aliases": ["फरियाद", "fariyaad", "fariyad", "فریاد", "فَریَاد", "फ़-रियाद"],
    },
    {
        "display_word": "मुंतज़िर",
        "meaning_cue": "expectantly waiting lover",
        "spoken_hi": "मुं-तज़िर",
        "spoken_ur": "مُنتَظِر",
        "spoken_en": "mun-tazir",
        "category": "z_nuqta",
        "aliases": ["मुंतजिर", "muntazir", "منتظر", "مُنتَظِر", "मुं-तज़िर"],
    },
    {
        "display_word": "शब-ए-ग़म",
        "meaning_cue": "night of sorrow",
        "spoken_hi": "शबे ग़म",
        "spoken_ur": "شَبِ غَم",
        "spoken_en": "shabe gham",
        "category": "izafat",
        "aliases": ["शब-ए-गम", "शबे ग़म", "shab-e-gham", "شبِ غم", "شَبِ غَم"],
    },
    {
        "display_word": "दिल-ए-नादाँ",
        "meaning_cue": "innocent or naive heart",
        "spoken_hi": "दिले नादाँ",
        "spoken_ur": "دِلِ نَاداں",
        "spoken_en": "dile naadaan",
        "category": "izafat",
        "aliases": ["दिल-ए-नादान", "दिले नादाँ", "dil-e-naadaan", "دلِ ناداں", "دِلِ نَاداں"],
    },
    {
        "display_word": "ख़्वाब",
        "meaning_cue": "dream or nocturnal vision",
        "spoken_hi": "ख़्वाब्",
        "spoken_ur": "خوَاب",
        "spoken_en": "khwaab",
        "category": "guttural_nuqta",
        "aliases": ["ख्वाब", "khwaab", "khwab", "خواب", "خوَاب", "ख़्वाब्"],
    },
    {
        "display_word": "गुज़ारिश",
        "meaning_cue": "humble request or appeal",
        "spoken_hi": "गु-ज़ारिश",
        "spoken_ur": "گُزَارِش",
        "spoken_en": "gu-zaarish",
        "category": "z_nuqta",
        "aliases": ["गुजारिश", "guzaarish", "guzarish", "گزارش", "گُزَارِش", "गु-ज़ारिश"],
    },
    {
        "display_word": "ग़ज़ल",
        "meaning_cue": "classical rhyming love poem",
        "spoken_hi": "ग़-ज़ल",
        "spoken_ur": "غَزَل",
        "spoken_en": "gha-zal",
        "category": "guttural_nuqta",
        "aliases": ["गजल", "ग़जल", "ghazal", "gazal", "غزل", "غَزَل", "ग़-ज़ल"],
    },
    {
        "display_word": "नज़्म",
        "meaning_cue": "structured thematic Urdu poem",
        "spoken_hi": "नज़्म्",
        "spoken_ur": "نَظم",
        "spoken_en": "nazm",
        "category": "z_nuqta",
        "aliases": ["नज्म", "nazm", "نظم", "نَظم", "नज़्म्"],
    },
    {
        "display_word": "लफ़्ज़",
        "meaning_cue": "word or spoken syllable",
        "spoken_hi": "लफ़्ज़्",
        "spoken_ur": "لَفظ",
        "spoken_en": "lafz",
        "category": "nuqta",
        "aliases": ["लफ्ज", "lafz", "لفظ", "لَفظ", "लफ़्ज़्"],
    },
    {
        "display_word": "क़रीब",
        "meaning_cue": "near or intimately close",
        "spoken_hi": "क़-रीब",
        "spoken_ur": "قَرِیب",
        "spoken_en": "qa-reeb",
        "category": "uvular_nuqta",
        "aliases": ["करीब", "qareeb", "kareeb", "قریب", "قَرِیب", "क़-रीब"],
    },
    {
        "display_word": "ग़ुरूर",
        "meaning_cue": "pride or dignified vanity",
        "spoken_hi": "ग़ु-रूर",
        "spoken_ur": "غُرُور",
        "spoken_en": "ghu-roor",
        "category": "guttural_nuqta",
        "aliases": ["गुरूर", "ghuroor", "gurur", "غرور", "غُرُور", "ग़ु-रूर"],
    },
    {
        "display_word": "आइना",
        "meaning_cue": "mirror reflecting inner truth",
        "spoken_hi": "आ-इना",
        "spoken_ur": "آئِینَہ",
        "spoken_en": "aa-eenaa",
        "category": "vowel_flow",
        "aliases": ["आईना", "aaina", "aayina", "آئینہ", "آئِینَہ", "आ-इना"],
    },
]

from backend.services.phonetic_guard import (
    is_cross_homograph_pair,
    is_protected_plain_homograph,
    normalize_devanagari_for_tts,
    strip_devanagari_nuqta,
)

_CURATED_INDEX: Dict[str, Dict[str, Any]] = {}
for _item in _CURATED_POETIC_PHONETIC_BANK:
    _d = normalize_devanagari_for_tts(_item["display_word"]).strip()
    _CURATED_INDEX[_d] = _item
    for _al in _item.get("aliases") or []:
        _a = normalize_devanagari_for_tts(_al).strip()
        if not _a or is_protected_plain_homograph(_a) or is_cross_homograph_pair(_a, _d):
            continue
        _CURATED_INDEX[_a] = _item
        _CURATED_INDEX[_a.lower()] = _item
    _stripped_d = strip_devanagari_nuqta(_d)
    if _stripped_d and not is_protected_plain_homograph(_stripped_d) and not is_cross_homograph_pair(_stripped_d, _d):
        _CURATED_INDEX.setdefault(_stripped_d, _item)


def _sanitize_tri_forms(
    *,
    word: str,
    hi_form: str = "",
    ur_form: str = "",
    en_form: str = "",
) -> Dict[str, str]:
    """
    Produces strictly script-isolated forms across `hi-IN`, `ur-PK`, and `en-IN`
    with zero XML/IPA tags, <= 1 hyphen, and zero cross-script leakage.
    """
    src = _nfc(word)
    clean_hi = re.sub(r"<[^>]+>", "", _nfc(hi_form))
    clean_ur = re.sub(r"<[^>]+>", "", _nfc(ur_form))
    clean_en = re.sub(r"<[^>]+>", "", _nfc(en_form))

    if _has_ipa_or_xml(clean_hi):
        clean_hi = ""
    if _has_ipa_or_xml(clean_ur):
        clean_ur = ""
    if _has_ipa_or_xml(clean_en):
        clean_en = ""

    if clean_hi and not re.search(r"[\u0900-\u097F]", clean_hi):
        clean_hi = ""
    if clean_ur and not re.search(r"[\u0600-\u06FF]", clean_ur):
        clean_ur = ""
    if clean_en:
        clean_en = re.sub(r"[\u0900-\u097F\u0600-\u06FF]", "", clean_en).strip()

    from backend.phonetic_trainer import compile_en_in_indian_romanizer
    from backend.script_sync import convert_poem_all_scripts

    if not clean_hi or not clean_ur:
        try:
            conv_src = clean_hi or src
            conv_src_script = "hindi" if clean_hi else None
            converted = convert_poem_all_scripts(conv_src, source_script=conv_src_script)
        except Exception:
            converted = {}
    else:
        converted = {}

    if not clean_hi:
        candidate = _nfc((converted or {}).get("hindi") or (src if _detect_script(src) == "hindi" else ""))
        if re.search(r"[\u0900-\u097F]", candidate):
            clean_hi = _phoneticize_devanagari_fallback(candidate)

    if not clean_ur:
        candidate = _nfc((converted or {}).get("urdu") or (src if _detect_script(src) == "urdu" else ""))
        if re.search(r"[\u0600-\u06FF]", candidate):
            clean_ur = candidate

    if not clean_en:
        try:
            roman = _nfc(compile_en_in_indian_romanizer(clean_hi or src))
            clean_en = re.sub(r"[\u0900-\u097F\u0600-\u06FF]", "", roman).strip()
        except Exception:
            clean_en = ""
        if not clean_en and _detect_script(src) == "hinglish":
            clean_en = src.lower()

    clean_hi = _strip_excess_hyphens(clean_hi, max_hyphens=1)
    clean_ur = _strip_excess_hyphens(clean_ur, max_hyphens=1)
    clean_en = _strip_excess_hyphens(clean_en, max_hyphens=1)

    return {
        "hi-IN": clean_hi,
        "ur-PK": clean_ur,
        "en-IN": clean_en,
    }


def _read_local_dict_cache() -> Dict[str, Any]:
    if _DICT_CACHE_FILE.is_file():
        try:
            data = json.loads(_DICT_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _write_local_dict_cache(cache_key: str, entry: Dict[str, Any]) -> None:
    try:
        from backend.universal_phonetics import _atomic_write_json, get_path_lock
        with get_path_lock(_DICT_CACHE_FILE):
            doc = _read_local_dict_cache()
            doc[cache_key] = entry
            if len(doc) > 600:
                oldest = sorted(doc.keys())[:-500]
                for k in oldest:
                    doc.pop(k, None)
            _atomic_write_json(_DICT_CACHE_FILE, doc)
    except Exception:
        pass


def _lookup_tier1_local(clean_word: str) -> Optional[Dict[str, Any]]:
    # 0. High-precision Mushaira phonetic bank (guarantees distinct spoken_hi/spoken_ur/spoken_en)
    curated = _CURATED_INDEX.get(clean_word) or _CURATED_INDEX.get(clean_word.lower())
    if curated:
        disp = _nfc(curated["display_word"])
        sp_hi = _nfc(curated["spoken_hi"])
        sp_ur = _nfc(curated["spoken_ur"])
        sp_en = _nfc(curated["spoken_en"])
        forms = {"hi-IN": sp_hi, "ur-PK": sp_ur, "en-IN": sp_en}
        return {
            "word": clean_word,
            "tier": "tier1_local",
            "found": True,
            "strong_phonetic": True,
            "display_word": disp,
            "meaning_cue": str(curated["meaning_cue"]).strip(),
            "spoken_hi": sp_hi,
            "spoken_ur": sp_ur,
            "spoken_en": sp_en,
            "hindi": disp,
            "spokenHindi": sp_hi,
            "urdu": sp_ur,
            "hinglish": sp_en,
            "meaning": str(curated["meaning_cue"]).strip(),
            "category": str(curated.get("category") or "poetic"),
            "engine_forms": forms,
        }

    low = clean_word.lower()
    for iz in CURATED_IZAFAT_RULES:
        m = _nfc(iz.get("match") or "")
        sp = _nfc(iz.get("spokenHindi") or "")
        if m == clean_word or m.lower() == low or sp == clean_word:
            disp = m or clean_word
            forms = _sanitize_tri_forms(word=disp, hi_form=sp)
            return {
                "word": clean_word,
                "tier": "tier1_local",
                "found": True,
                "strong_phonetic": bool(sp and sp != disp),
                "display_word": disp,
                "meaning_cue": "poetic izafat compound linking",
                "spoken_hi": forms["hi-IN"] or sp,
                "spoken_ur": forms["ur-PK"],
                "spoken_en": forms["en-IN"],
                "hindi": disp,
                "spokenHindi": forms["hi-IN"] or sp,
                "urdu": forms["ur-PK"],
                "hinglish": forms["en-IN"],
                "meaning": "Poetic izafat compound (smooth ezafe linking)",
                "category": "izafat",
                "engine_forms": forms,
            }

    seed = find_seed_entry(clean_word)
    if seed:
        hi = _nfc(seed.get("displayHindi") or seed.get("hindi") or clean_word)
        spoken_hi = _nfc(seed.get("spokenHindi") or "")
        ur = _nfc(seed.get("urdu") or "")
        en = _nfc(seed.get("hinglish") or "")
        # Only treat as strong offline pronunciation fix when spoken_hi isn't an empty no-op
        # AND both Urdu & Roman cues are present; otherwise allow Gemini enrichment!
        is_strong = bool(spoken_hi and spoken_hi != hi and ur and en)
        eff_hi = spoken_hi or _phoneticize_devanagari_fallback(hi)
        forms = _sanitize_tri_forms(word=hi, hi_form=eff_hi, ur_form=ur, en_form=en)
        return {
            "word": clean_word,
            "tier": "tier1_local",
            "found": True,
            "strong_phonetic": is_strong,
            "display_word": hi,
            "meaning_cue": str(seed.get("meaning") or seed.get("note") or "poetic Hindustani word").strip(),
            "spoken_hi": forms["hi-IN"] or eff_hi,
            "spoken_ur": forms["ur-PK"] or ur,
            "spoken_en": forms["en-IN"] or en,
            "hindi": hi,
            "spokenHindi": forms["hi-IN"] or eff_hi,
            "urdu": forms["ur-PK"] or ur,
            "hinglish": forms["en-IN"] or en,
            "meaning": str(seed.get("meaning") or seed.get("note") or "Poetic / literary Hindustani form").strip(),
            "category": str(seed.get("category") or "poetic"),
            "engine_forms": forms,
        }

    from backend.universal_phonetics import load_all_pronunciation_fixes
    global_fixes = load_all_pronunciation_fixes()
    if clean_word in global_fixes:
        sp = _nfc(global_fixes[clean_word])
        src_script = _detect_script(clean_word)
        forms = _sanitize_tri_forms(
            word=clean_word,
            hi_form=sp if _detect_script(sp) == "hindi" else "",
            ur_form=sp if _detect_script(sp) == "urdu" else "",
            en_form=sp if _detect_script(sp) == "hinglish" else "",
        )
        disp = clean_word if src_script == "hindi" else (forms["hi-IN"] or clean_word)
        is_strong = bool(sp and sp != clean_word)
        return {
            "word": clean_word,
            "tier": "tier1_local",
            "found": True,
            "strong_phonetic": is_strong,
            "display_word": disp,
            "meaning_cue": "verified studio talaffuz entry",
            "spoken_hi": forms["hi-IN"],
            "spoken_ur": forms["ur-PK"],
            "spoken_en": forms["en-IN"],
            "hindi": disp,
            "spokenHindi": forms["hi-IN"],
            "urdu": forms["ur-PK"],
            "hinglish": forms["en-IN"],
            "meaning": "Verified studio talaffuz entry",
            "category": "talaffuz",
            "engine_forms": forms,
        }
    return None


def _is_valid_gemini_phonetic_payload(parsed: Dict[str, Any], clean_word: str) -> bool:
    """Rejects Gemini outputs containing IPA symbols, XML tags, or missing phonetic forms."""
    if not isinstance(parsed, dict):
        return False
    req_vals = [
        str(parsed.get("display_word") or parsed.get("hindi") or "").strip(),
        str(parsed.get("spoken_hi") or parsed.get("spokenHindi") or "").strip(),
        str(parsed.get("spoken_ur") or parsed.get("urdu") or "").strip(),
        str(parsed.get("spoken_en") or parsed.get("hinglish") or "").strip(),
    ]
    if any(not v or _has_ipa_or_xml(v) for v in req_vals):
        return False
    if not re.search(r"[\u0900-\u097F]", req_vals[1]):
        return False
    if not re.search(r"[\u0600-\u06FF]", req_vals[2]):
        return False
    if re.search(r"[\u0900-\u097F\u0600-\u06FF]", req_vals[3]):
        return False
    if req_vals[1].count("-") > 1 or req_vals[3].count("-") > 1:
        return False
    # For plain Hinglish/ASCII input matching exact raw Latin with zero syllable/phonetic hint
    if _detect_script(clean_word) == "hinglish" and req_vals[3].lower() == clean_word.lower() and len(clean_word) >= 5 and "-" not in req_vals[3]:
        return False
    # Never let Gemini flip protected plain Hindi words (e.g. सजा -> सज़ा, राज -> राज़)
    if is_cross_homograph_pair(clean_word, req_vals[1]) or is_cross_homograph_pair(clean_word, req_vals[0]):
        return False
    return True


def _lookup_tier2_gemini(clean_word: str, *, context_line: str = "") -> Optional[Dict[str, Any]]:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return None

    base_prompt = (
        f"You are an authoritative Hindi/Urdu literary lexicographer & Edge-TTS speech coach.\n"
        f"For `{clean_word}`"
        + (f" (poetic context: `{_nfc(context_line)[:120]}`)" if context_line else "")
        + ", separate the WRITTEN DISPLAY SPELLING from ENGINE-SPECIFIC TTS SPOKEN PHONETICS.\n"
        "STRICT RULES:\n"
        "- NEVER output IPA characters (/.../, ə, ɑ, ː, ʃ, ŋ) or XML/SSML tags.\n"
        "- spoken_hi: Edge-TTS Devanagari with explicit halant schwa-drops (e.g. रच्ना), nuqtas (क़/ख़/ग़/ज़/फ़), clear vowel length or max 1 hyphen.\n"
        "- spoken_ur: Urdu Nastaliq WITH aerab diacritics (zabar/zer/pesh/tashdeed) only, ZERO Devanagari.\n"
        "- spoken_en: Clear phonetic Indian-English syllables for en-IN TTS (max 1 hyphen), ZERO IPA/Devanagari.\n"
        'Return strictly JSON: {"display_word": "...", "meaning_cue": "2-5 word cue", '
        '"spoken_hi": "...", "spoken_ur": "...", "spoken_en": "..."}'
    )

    for model_name in get_gemini_model_chain():
        url = f"{_GEMINI_API_BASE}/{model_name}:generateContent"
        prompt_text = base_prompt
        for attempt in range(2):
            payload = {
                "contents": [{"role": "user", "parts": [{"text": prompt_text}]}],
                "generationConfig": {
                    "temperature": 0.12 if attempt == 0 else 0.05,
                    "maxOutputTokens": 280,
                    "responseMimeType": "application/json",
                },
            }
            try:
                resp = requests.post(
                    url,
                    headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                    json=payload,
                    timeout=8.5,
                )
                if resp.status_code != 200:
                    break
                body = resp.json()
                cands = body.get("candidates") or []
                if not cands:
                    break
                parts = ((cands[0].get("content") or {}).get("parts") or [])
                raw_txt = "".join(str(p.get("text") or "") for p in parts).strip()
                if not raw_txt:
                    continue
                parsed = json.loads(raw_txt)
                if not _is_valid_gemini_phonetic_payload(parsed, clean_word):
                    prompt_text = (
                        base_prompt
                        + "\nREJECTED PRIOR ANSWER: Your previous JSON contained IPA symbols or raw unmodified spellings. "
                        "Use ONLY speakable Devanagari (spoken_hi), aerab Urdu (spoken_ur), and phonetic Roman syllables (spoken_en)."
                    )
                    continue

                disp = _nfc(parsed.get("display_word") or parsed.get("hindi") or clean_word)
                forms = _sanitize_tri_forms(
                    word=disp,
                    hi_form=str(parsed.get("spoken_hi") or parsed.get("spokenHindi") or ""),
                    ur_form=str(parsed.get("spoken_ur") or parsed.get("urdu") or ""),
                    en_form=str(parsed.get("spoken_en") or parsed.get("hinglish") or ""),
                )
                cue = str(parsed.get("meaning_cue") or parsed.get("meaning") or "Gemini-verified poetic term").strip()[:120]
                return {
                    "word": clean_word,
                    "tier": "tier2_gemini",
                    "found": True,
                    "strong_phonetic": True,
                    "display_word": disp,
                    "meaning_cue": cue,
                    "spoken_hi": forms["hi-IN"] or disp,
                    "spoken_ur": forms["ur-PK"],
                    "spoken_en": forms["en-IN"],
                    "hindi": disp,
                    "spokenHindi": forms["hi-IN"] or disp,
                    "urdu": forms["ur-PK"],
                    "hinglish": forms["en-IN"],
                    "meaning": cue,
                    "category": "gemini_lexicon",
                    "engine_forms": forms,
                    "model": model_name,
                }
            except Exception as exc:
                _log.debug("Tier-2 dictionary lookup skipped (%s): %s", model_name, redact_sensitive_text(str(exc)))
                break
    return None


def _finalize_lookup_payload(res: Dict[str, Any], requested_script: str = "auto") -> Dict[str, Any]:
    ef = dict(res.get("engine_forms") or {})
    disp_hi = _nfc(res.get("display_word") or res.get("hindi") or res.get("word") or "")
    spoken_hi = _nfc(res.get("spoken_hi") or ef.get("hi-IN") or res.get("spokenHindi") or disp_hi)
    spoken_ur = _nfc(res.get("spoken_ur") or ef.get("ur-PK") or res.get("urdu") or "")
    spoken_en = _nfc(res.get("spoken_en") or ef.get("en-IN") or res.get("hinglish") or "")

    # Guarantee non-empty, script-isolated phonetic map
    ef = {
        "hi-IN": spoken_hi,
        "ur-PK": spoken_ur,
        "en-IN": spoken_en,
    }
    meaning_cue = str(res.get("meaning_cue") or res.get("meaning") or "poetic Hindustani term").strip()

    sc_low = str(requested_script or "auto").strip().lower()
    if "urdu" in sc_low or sc_low.startswith("ur"):
        script_code = "ur-PK"
        canonical = disp_hi if _detect_script(disp_hi) == "urdu" else (re.sub(r"[\u064B-\u065F\u0670]", "", spoken_ur) or spoken_ur)
        spoken_active = spoken_ur or canonical
    elif "hinglish" in sc_low or "english" in sc_low or sc_low.startswith("en"):
        script_code = "en-IN"
        canonical = spoken_en or disp_hi
        spoken_active = spoken_en or canonical
    elif "hindi" in sc_low or sc_low.startswith("hi"):
        script_code = "hi-IN"
        canonical = disp_hi or spoken_hi
        spoken_active = spoken_hi or canonical
    else:
        det = _detect_script(res.get("word") or "")
        if det == "urdu":
            script_code = "ur-PK"
            canonical = re.sub(r"[\u064B-\u065F\u0670]", "", spoken_ur) or spoken_ur or disp_hi
            spoken_active = spoken_ur or canonical
        elif det == "hinglish":
            script_code = "en-IN"
            canonical = spoken_en or disp_hi
            spoken_active = spoken_en or canonical
        else:
            script_code = "hi-IN"
            canonical = disp_hi or spoken_hi
            spoken_active = spoken_hi or canonical

    suggestions: List[Dict[str, Any]] = [
        {
            "display_word": disp_hi,
            "meaning_cue": meaning_cue,
            "spoken_hi": spoken_hi,
            "spoken_ur": spoken_ur,
            "spoken_en": spoken_en,
            "spoken_override": spoken_active,
            "tag": "✓ Dict" if res.get("tier") == "tier1_local" else "✦ Dict",
        }
    ]

    variants: List[str] = []
    for cand in (disp_hi, spoken_hi, spoken_ur, spoken_en):
        c = _nfc(cand)
        if c and c not in variants:
            variants.append(c)

    out = dict(res)
    out.update({
        "success": True,
        "script": script_code,
        "display_word": disp_hi,
        "meaning_cue": meaning_cue,
        "spoken_hi": spoken_hi,
        "spoken_ur": spoken_ur,
        "spoken_en": spoken_en,
        "spoken_override": spoken_active,
        "canonical": canonical,
        "hindi": disp_hi,
        "spokenHindi": spoken_hi,
        "urdu": spoken_ur,
        "hinglish": spoken_en,
        "meaning": meaning_cue,
        "engine_forms": ef,
        "overrides": ef,
        "suggestions": suggestions,
        "variants": variants,
    })
    return out


def lookup_dictionary_word(
    word: str,
    *,
    script: str = "auto",
    context_line: str = "",
    allow_gemini: bool = True,
) -> Dict[str, Any]:
    """
    2-Tier fast dictionary lookup:
      - Tier 1: Curated poetic phonetic dictionary (< 50 ms) — skips weak identity entries if Gemini can enrich.
      - Tier 2: R2/JSON-cached Gemini lookup for unseen or under-specified terms (IPA & no-op validated).
    """
    clean_word = _nfc(word).strip("।॥,.?!;:—–\"'()،؛۔؟ ")
    if not clean_word:
        raise ValueError("Word is required for dictionary lookup.")

    t1 = _lookup_tier1_local(clean_word)
    if t1 and t1.get("strong_phonetic"):
        return _finalize_lookup_payload(t1, script)

    cache_key = hashlib.sha256(f"{_DICT_CACHE_SCHEMA}:{clean_word.lower()}".encode("utf-8")).hexdigest()[:24]
    local_cache = _read_local_dict_cache()
    if cache_key in local_cache and isinstance(local_cache[cache_key], dict):
        cached_entry = dict(local_cache[cache_key])
        cached_sp_hi = str(cached_entry.get("spoken_hi") or cached_entry.get("spokenHindi") or "")
        if not is_cross_homograph_pair(clean_word, cached_sp_hi) and not is_cross_homograph_pair(clean_word, str(cached_entry.get("display_word") or "")):
            cached_entry["tier"] = "tier2_cached"
            return _finalize_lookup_payload(cached_entry, script)

    r2_key = f"cache/shared/dictionary/{_DICT_R2_CACHE_SCHEMA}_{cache_key}.json"
    try:
        from backend.services.r2_audio_cache import r2_cache_get_json, r2_cache_put_json
        from backend.services.r2_storage import is_r2_configured
        if is_r2_configured():
            r2_hit = r2_cache_get_json(r2_key)
            if isinstance(r2_hit, dict) and r2_hit.get("display_word"):
                r2_sp_hi = str(r2_hit.get("spoken_hi") or r2_hit.get("spokenHindi") or "")
                if not is_cross_homograph_pair(clean_word, r2_sp_hi) and not is_cross_homograph_pair(clean_word, str(r2_hit.get("display_word") or "")):
                    r2_hit["tier"] = "tier2_r2_cached"
                    _write_local_dict_cache(cache_key, r2_hit)
                    return _finalize_lookup_payload(r2_hit, script)
    except Exception:
        r2_hit = None

    if allow_gemini:
        t2 = _lookup_tier2_gemini(clean_word, context_line=context_line)
        if t2:
            # Preserve verified local display/meaning if weak Tier-1 matched
            if t1 and t1.get("display_word"):
                t2["display_word"] = t1["display_word"]
            _write_local_dict_cache(cache_key, t2)
            try:
                from backend.services.r2_audio_cache import r2_cache_put_json
                from backend.services.r2_storage import is_r2_configured
                if is_r2_configured():
                    r2_cache_put_json(r2_key, t2)
            except Exception:
                pass
            return _finalize_lookup_payload(t2, script)

    if t1:
        return _finalize_lookup_payload(t1, script)

    # Deterministic fallback across all 3 scripts
    forms = _sanitize_tri_forms(word=clean_word)
    det_disp = clean_word if _detect_script(clean_word) == "hindi" else (forms["hi-IN"] or clean_word)
    return _finalize_lookup_payload(
        {
            "word": clean_word,
            "tier": "deterministic_fallback",
            "found": False,
            "display_word": det_disp,
            "meaning_cue": "transliterated phonetic form",
            "spoken_hi": forms["hi-IN"] or det_disp,
            "spoken_ur": forms["ur-PK"],
            "spoken_en": forms["en-IN"],
            "hindi": det_disp,
            "spokenHindi": forms["hi-IN"] or det_disp,
            "urdu": forms["ur-PK"],
            "hinglish": forms["en-IN"],
            "meaning": "Cross-script transliterated pronunciation",
            "category": "custom",
            "engine_forms": forms,
        },
        script,
    )


def build_tri_engine_sync_entry(
    *,
    word: str,
    display_word: Optional[str] = None,
    chosen_word: Optional[str] = None,
    canonical: Optional[str] = None,
    script: str = "auto",
    spoken_hi: Optional[str] = None,
    spoken_ur: Optional[str] = None,
    spoken_en: Optional[str] = None,
    overrides: Optional[Dict[str, str]] = None,
    hi_form: str = "",
    ur_form: str = "",
    en_form: str = "",
    meaning: str = "",
) -> Dict[str, Any]:
    """
    Constructs a strictly script-isolated user-scoped override record storing
    clean `display_word` + separate TTS forms (`spoken_hi`, `spoken_ur`, `spoken_en`)
    covering all 3 engine groups (`hi-IN`, `ur-PK`, `en-IN`) without touching locked globals.
    """
    ov_map = overrides if isinstance(overrides, dict) else {}
    raw_src = _nfc(word).strip("।॥,.?!;:—–\"'()،؛۔؟ ")
    chosen_eff = display_word or canonical or chosen_word or raw_src
    disp = _nfc(chosen_eff).strip("।॥,.?!;:—–\"'()،؛۔؟ ")
    if not disp:
        raise ValueError("Word cannot be empty.")

    # Seed from Tier-1 curated phonetic table when available
    seed_hi, seed_ur, seed_en, seed_meaning, seed_disp = "", "", "", "", ""
    t1 = _lookup_tier1_local(disp) or (_lookup_tier1_local(raw_src) if raw_src and raw_src != disp else None)
    if t1:
        ef = t1.get("engine_forms") or {}
        seed_disp = _nfc(t1.get("display_word") or "")
        seed_hi = t1.get("spoken_hi") or ef.get("hi-IN") or t1.get("spokenHindi") or ""
        seed_ur = t1.get("spoken_ur") or ef.get("ur-PK") or t1.get("urdu") or ""
        seed_en = t1.get("spoken_en") or ef.get("en-IN") or t1.get("hinglish") or ""
        seed_meaning = t1.get("meaning_cue") or t1.get("meaning") or ""

    req_hi = _nfc(spoken_hi or hi_form or ov_map.get("hi-IN") or "")
    req_ur = _nfc(spoken_ur or ur_form or ov_map.get("ur-PK") or "")
    req_en = _nfc(spoken_en or en_form or ov_map.get("en-IN") or "")

    # Prefer verified seed forms if incoming matches raw unmodified display spelling
    if seed_hi and (not req_hi or (req_hi == disp and seed_hi != disp)):
        req_hi = seed_hi
    if seed_ur and not req_ur:
        req_ur = seed_ur
    if seed_en and not req_en:
        req_en = seed_en

    forms = _sanitize_tri_forms(
        word=disp,
        hi_form=req_hi or (_phoneticize_devanagari_fallback(disp) if _detect_script(disp) == "hindi" else seed_hi),
        ur_form=req_ur or (disp if _detect_script(disp) == "urdu" else seed_ur),
        en_form=req_en or (disp if _detect_script(disp) == "hinglish" else seed_en),
    )

    clean_disp = seed_disp or disp
    aliases: List[str] = []
    for a in (
        raw_src,
        disp,
        clean_disp,
        seed_disp,
        re.sub(r"[\u064B-\u065F\u0670]", "", forms["ur-PK"]),
        forms["ur-PK"],
        forms["en-IN"],
        unicodedata.normalize("NFD", clean_disp).replace("\u093C", ""),
    ):
        ac = _nfc(a)
        if not ac or ac == clean_disp or ac in aliases:
            continue
        if is_cross_homograph_pair(ac, clean_disp) or is_protected_plain_homograph(ac):
            continue
        aliases.append(ac)

    eff_hi = forms["hi-IN"] or clean_disp
    eff_ur = forms["ur-PK"]
    eff_en = forms["en-IN"]
    cue = (meaning or seed_meaning or "").strip()[:120]

    return {
        "word": clean_disp,
        "display_word": clean_disp,
        "hindi": clean_disp,
        "spoken": eff_hi,
        "spokenHindi": eff_hi,
        "spoken_hi": eff_hi,
        "spoken_ur": eff_ur,
        "spoken_en": eff_en,
        "urdu": eff_ur,
        "hinglish": eff_en,
        "aliases": aliases,
        "meaning": cue,
        "meaning_cue": cue,
        "engine_forms": forms,
        "perEngineOverrides": {
            "hi-IN": eff_hi,
            "ur-PK": eff_ur,
            "en-IN": eff_en,
        },
        "updated_at": int(time.time()),
    }
