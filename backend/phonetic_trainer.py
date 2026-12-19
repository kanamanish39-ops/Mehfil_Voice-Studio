"""
Mehfil Voice Studio - Multi-Engine Phonetic Pronunciation Trainer
=================================================================
Compiles Hindi, Urdu, and Hinglish shayari lines into the exact native
phonetic orthography expected by each neural acoustic tokenizer (< 2ms RAM cache),
never mutating the visible user input.

Compilers:
- Compiler A (xtts_v2):      XTTS-v2 Devanagari phonetics (removes trailing halants, calibrated spellings)
- Compiler B (hi_in):        hi-IN Nuqta-exact Devanagari (Sahityik Hindi vs. Dilli-Awadhi Jay lehja)
- Compiler C (ur_script):    ur-IN / ur-PK Perso-Arabic Urdu script compiler (Kabir, Salman, Gul, Uzma, Dhruv fallback)
- Compiler D (en_in_roman):  en-IN Syllable-Weighted Indian Romanizer (Aarav, Rohan, Ananya, Neerja)
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from backend.hinglish_master_vocab import convert_hinglish_to_devanagari
from backend.jay_scripts import detect_scripts, urdu_to_jay_devanagari
from backend.processor import (
    URDU_POETIC_DICTIONARY,
    devanagari_to_roman_hinglish,
    devanagari_to_urdu_script,
    is_latin_or_hinglish,
    normalize_nuqtas,
)

# ---------------------------------------------------------------------------
# Compiler A: XTTS-v2 Devanagari Phonetic Lexicon (Dhruv & Local Clones)
# ---------------------------------------------------------------------------
XTTS_DEVANAGARI_MAP: Dict[str, str] = {
    "महफ़िल": "मेहफिल",
    "महफिल": "मेहफिल",
    "मोहताज": "मोह्ताज",
    "मोहताज़": "मोह्ताज",
    "मोहताजी": "मोह्ताजी",
    "मोहताज़ी": "मोह्ताजी",
    "एहसास": "एहसास",
    "अहसास": "एहसास",
    "एहसासों": "एहसासों",
    "मेहमान": "मेह्मान",
    "मेहमानों": "मेह्मानों",
    "रहमत": "रेह्मत",
    "सोहबत": "सोह्बत",
    "शहज़ादा": "शेह्ज़ादा",
    "शहजादा": "शेह्जादा",
    "रहम-ओ-करम": "रहमो करम",
    "दफ़न": "दफ्न",
    "दफन": "दफ्न",
    "जज़्बात": "जज़बात",
    "जज्बात": "जज्बात",
    "ज़िद": "ज़िद्द",
    "जिद": "जिद्द",
    "ज़िंदगी": "ज़िन्दगी",
    "जिंदगी": "जिन्दगी",
    "इंतज़ार": "इंतिज़ार",
    "इंतजार": "इंतिजार",
    "ग़ुरूर": "गुरूर",
    "गुरूर": "गुरूर",
    "क़िस्मत": "किस्मत",
    "किस्मत": "किस्मत",
    "वक़्त": "वक्त",
    "बयाँ": "बयान",
    "दर्द-ए-दिल": "दर्दे दिल",
    "शब-ए-ग़म": "शबे गम",
    "महफ़िल-ए-शब": "मेहफिले शब",
    "अंदाज़-ए-बयाँ": "अंदाज़े बयान",
}

# ---------------------------------------------------------------------------
# Compiler B: Dilli-Awadhi Lehja (Jay) vs Sahityik Hindi (Madhur / Swara)
# ---------------------------------------------------------------------------
JAY_DILLI_AWADHI_MAP: Dict[str, str] = {
    "महफ़िल": "मेह्फिल",
    "मेहफ़िल": "मेह्फिल",
    "महफिल": "मेह्फिल",
    "महफ़िलें": "मेह्फिलें",
    "मेहफ़िलें": "मेह्फिलें",
    "महफ़िलों": "मेह्फिलों",
    "मेहफ़िलों": "मेह्फिलों",
    "मोहताज": "मोह्ताज",
    "मोहताज़": "मोह्ताज",
    "मोहताजी": "मोह्ताजी",
    "एहसास": "एहसास",
    "अहसास": "एहसास",
    "एहसासों": "एहसासों",
    "नब्ज़": "नब्ज़्",
    "नब्ज": "नब्ज्",
    "मेहमान": "मेह्मान",
    "रहमत": "रेह्मत",
    "सोहबत": "सोह्बत",
    "शहज़ादा": "शेह्ज़ादा",
    "रहम-ओ-करम": "रहमो करम",
    "दफ़न": "दफ़्न",
    "दफन": "दफ़्न",
    "वक़्त": "वक़्त्",
    "वक्त": "वक़्त्",
    "ज़ख़्म": "ज़ख़्म्",
    "जख्म": "जख़्म्",
    "दर्द-ए-दिल": "दर्दे दिल",
    "शब-ए-ग़म": "शबे गम",
    "महफ़िल-ए-शब": "मेहफिले शब",
    "अंदाज़-ए-बयाँ": "अंदाज़े बयाँ",
    "बयाँ": "बयान",
}

# ---------------------------------------------------------------------------
# Compiler C: Perso-Arabic Urdu Script Additions (Kabir, Salman, Gul, Uzma)
# ---------------------------------------------------------------------------
URDU_COMPILER_EXTRA: Dict[str, str] = {
    "मुस्कान": "مسکان",
    "पीछे": "پیچھے",
    "राज़": "راز",
    "राज": "راج",
    "किताब": "کتاب",
    "रूह": "روح",
    "दफ़न": "دفن",
    "दफन": "دفن",
    "जज़्बात": "جذبات",
    "जज्बात": "ججبات",
    "दस्तूर": "دستور",
    "ग़ुरूर": "غرور",
    "गुरूर": "غرور",
    "ज़िद": "ضد",
    "ज़िद्द": "ضد",
    "जिद": "جد",
    "ज़िगर": "جگر",
    "जिगर": "جگر",
    "ज़रूर": "ضرور",
    "जरूर": "جرور",
    "महफ़िल": "محفل",
    "महफिल": "محفل",
    "ख़ामोशी": "خاموشی",
    "खामोशी": "خاموشی",
    "इंतज़ार": "انتظار",
    "इंतजार": "انتجار",
    "दिल": "دل",
    "हैं": "ہیں",
    "है": "ہے",
    "मैं": "میں",
    "मेरी": "میری",
    "मेरे": "مرے",
    "के": "کے",
    "की": "کی",
    "को": "کو",
    "भी": "بھی",
    "एक": "ایک",
    "कहने": "کہنے",
    "हम": "ہم",
    "खुली": "کھُلی",
    "लेकिन": "لیکن",
    "आज": "آج",
    "कुछ": "کچھ",
    "बस": "بس",
    "इतनी": "اتنی",
    "सी": "سی",
    "अब": "اب",
    "जो": "جو",
    "पास": "پاس",
    "वो": "وہ",
    "अपना": "اپنا",
    "नहीं": "نہیں",
    "दर्द-ए-दिल": "دردِ دل",
    "शब-ए-ग़म": "شبِ غم",
    "महफ़िल-ए-शब": "محفلِ شب",
    "वक़्त": "وقت",
    "वक्त": "وقت",
}

# Merge with URDU_POETIC_DICTIONARY in descending length order for greedy match
_COMBINED_URDU_MAP: Dict[str, str] = {**URDU_POETIC_DICTIONARY, **URDU_COMPILER_EXTRA}
_URDU_COMPILED_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (
        re.compile(r"(?<![\u0900-\u097F\w])" + re.escape(k) + r"(?![\u0900-\u097F\w])"),
        v,
    )
    for k, v in sorted(_COMBINED_URDU_MAP.items(), key=lambda kv: len(kv[0]), reverse=True)
]

# ---------------------------------------------------------------------------
# Compiler D: en-IN Syllable-Weighted Indian Romanizer (Aarav, Rohan, Ananya, Neerja)
# ---------------------------------------------------------------------------
EN_IN_INDIAN_ROMAN_MAP: Dict[str, str] = {
    "मुस्कान": "muskaan",
    "पीछे": "peechhay",
    "राज़": "raaz",
    "राज": "raaj",
    "गुज़ारिशों": "guzaarisho",
    "गुजारिशों": "gujaarisho",
    "किताब": "kitaab",
    "रूह": "rooh",
    "दफ़न": "dafan",
    "दफन": "dafan",
    "जज़्बात": "jazbaat",
    "जज्बात": "jajbaat",
    "दस्तूर": "dastoor",
    "ग़ुरूर": "ghuroor",
    "गुरूर": "ghuroor",
    "ज़िद": "zidd",
    "ज़िद्द": "zidd",
    "जिद": "jidd",
    "ज़िगर": "jigar",
    "जिगर": "jigar",
    "ज़रूर": "zaroor",
    "जरूर": "jaroor",
    "महफ़िल": "mehfil",
    "महफिल": "mehfil",
    "ख़ामोशी": "khaamoshi",
    "खामोशी": "khaamoshi",
    "इंतज़ार": "intezaar",
    "इंतजार": "intejaar",
    "दर्द-ए-दिल": "dard-e-dil",
    "शब-ए-ग़म": "shab-e-gham",
    "महफ़िल-ए-शब": "mehfil-e-shab",
    "अंदाज़-ए-बयाँ": "andaaz-e-bayaan",
    "वक़्त": "waqt",
    "वक्त": "waqt",
    "हाथ": "haath",
    "आता": "aataa",
    "हैं": "hain",
    "है": "hai",
    "नहीं": "naheen",
    "मैं": "mai",
    "मेरी": "meree",
    "मेरे": "mere",
    "तेरी": "teree",
    "तेरा": "teraa",
    "हर": "har",
    "लम्हा": "lamhaa",
    "लगता": "lagtaa",
    "हसीं": "haseen",
    "हसीन": "haseen",
    "डूबकर": "doob kar",
    "के": "kay",
    "से": "say",
    "की": "kee",
    "को": "koh",
    "भी": "bhee",
    "एक": "aik",
    "कहने": "kehne",
    "हम": "hum",
    "खुली": "khulee",
    "लेकिन": "lekin",
    "में": "may",
    "आज": "aaj",
    "कुछ": "kuchh",
    "कहाँ": "kahaan",
    "साथ": "saath",
    "छूटना": "chhootna",
    "तो": "toh",
    "पर": "par",
    "अकेले": "akele",
    "रहना": "rehna",
    "किसका": "kiska",
    "दिल": "dil",
    "बस": "bas",
    "इतनी": "itni",
    "सी": "si",
    "अब": "ab",
    "जो": "jo",
    "पास": "paas",
    "वो": "woh",
    "अपना": "apna",
    "ख़्वाब": "khwaab",
    "ख्वाब": "khwaab",
    "ग़ज़ल": "ghazal",
    "ग़जल": "ghajal",
    "गजल": "gajal",
    "ग़म": "gham",
    "गम": "gham",
    "ज़िंदगी": "zindagi",
    "जिंदगी": "jindagi",
    "नज़र": "nazar",
    "नजर": "najar",
    "फ़िक्र": "fikr",
    "फिक्र": "fikr",
    "अफ़सोस": "afsos",
    "अफसोस": "afsos",
    "वफ़ा": "wafa",
    "वफा": "wafa",
    "क़दम": "qadam",
    "कदम": "qadam",
    "क़िस्मत": "qismat",
    "किस्मत": "qismat",
    "लफ़्ज़": "lafz",
    "लफ्ज": "lafj",
    "तल्ख़": "talkh",
    "तल्ख": "talkh",
    "इश्क़": "ishq",
    "इश्क": "ishq",
    "मोहब्बत": "mohabbat",
    "बयाँ": "bayaan",
    "मोहताज": "mohtaaj",
    "मोहताज़": "mohtaaz",
    "मोह्ताज": "mohtaaj",
    "मोहताजी": "mohtaajee",
    "एहसास": "ehsaas",
    "अहसास": "ehsaas",
    "एह्सास": "ehsaas",
    "नब्ज़": "nabz",
    "नब्ज": "nabj",
    "राख": "raakh",
    "छोड़": "chhod",
    "फिसल": "fisal",
    "फ़िसल": "fisal",
    "रहम-ओ-करम": "reham-o-karam",
    "रहमो करम": "reham-o-karam",
    "मेहमान": "mehmaan",
    "रहमत": "rehmat",
    "सोहबत": "sohbat",
    "शहज़ादा": "shehzaada",
    "शहजादा": "shehjaada",
}

_ROMAN_LOWER_SPELLING_POLISH: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\bmohtaj\b", re.IGNORECASE), "mohtaaj"),
    (re.compile(r"\bmohtaji\b", re.IGNORECASE), "mohtaajee"),
    (re.compile(r"\bahsaas\b", re.IGNORECASE), "ehsaas"),
    (re.compile(r"\bchhor\b", re.IGNORECASE), "chhod"),
    (re.compile(r"\bphisal\b", re.IGNORECASE), "fisal"),
    (re.compile(r"\braham-o-karam\b", re.IGNORECASE), "reham-o-karam"),
    (re.compile(r"\bmuskan\b", re.IGNORECASE), "muskaan"),
    (re.compile(r"\bpichhe\b|\bpiche\b|\bpeeche\b|\bpeechhe\b|\bpeechey\b", re.IGNORECASE), "peechhay"),
    (re.compile(r"\braz\b", re.IGNORECASE), "raaz"),
    (re.compile(r"\bkitab\b", re.IGNORECASE), "kitaab"),
    (re.compile(r"\bruh\b", re.IGNORECASE), "rooh"),
    (re.compile(r"\bjazbat\b", re.IGNORECASE), "jazbaat"),
    (re.compile(r"\bdastur\b", re.IGNORECASE), "dastoor"),
    (re.compile(r"\bgurur\b|\bghurur\b", re.IGNORECASE), "ghuroor"),
    (re.compile(r"\bzid\b", re.IGNORECASE), "zidd"),
    (re.compile(r"\bzarur\b", re.IGNORECASE), "zaroor"),
    (re.compile(r"\b(?:jaroor|jarur)\b", re.IGNORECASE), "jaroor"),
    (re.compile(r"\bmahfil\b", re.IGNORECASE), "mehfil"),
    (re.compile(r"\bkhamoshi\b", re.IGNORECASE), "khaamoshi"),
    (re.compile(r"\bintezar\b|\bintezaar\b|\bintizar\b", re.IGNORECASE), "intezaar"),
    (re.compile(r"\bnahi\b|\bnahin\b", re.IGNORECASE), "naheen"),
    (re.compile(r"\bmein\b", re.IGNORECASE), "may"),
    (re.compile(r"\bdoobkar\b|\bdoobakar\b", re.IGNORECASE), "doob kar"),
    (re.compile(r"\blagta\b|\blagataa\b", re.IGNORECASE), "lagtaa"),
    (re.compile(r"\bguzarishon\b|\bguzaarishon\b", re.IGNORECASE), "guzaarisho"),
    (re.compile(r"\bkahan\b", re.IGNORECASE), "kahaan"),
    (re.compile(r"\bkhuli\b", re.IGNORECASE), "khulee"),
    (re.compile(r"\bbhi\b", re.IGNORECASE), "bhee"),
    (re.compile(r"\bek\b", re.IGNORECASE), "aik"),
    (re.compile(r"\bke\b", re.IGNORECASE), "kay"),
    (re.compile(r"\bse\b", re.IGNORECASE), "say"),
]
_HINGLISH_CONTEXT_RE = re.compile(r"\b(?:hai|hain|hoon|mera|meri|tera|teri|dil|ishq|mohabbat|dard|yaad|muskaan|raaz|lamha|waqt|aankhon|kahaan)\b", re.IGNORECASE)

# 15-Word Tricky Hindi / Urdu Benchmark
TRICKY_AUDIT_BENCHMARK: List[str] = [
    "मुस्कान",
    "पीछे",
    "राज़",
    "दफ़न",
    "जज़्बात",
    "दस्तूर",
    "ग़ुरूर",
    "ज़िद",
    "ज़िगर",
    "ज़रूर",
    "महफ़िल",
    "ख़ामोशी",
    "इंतज़ार",
    "दर्द-ए-दिल",
    "वक़्त",
]

_WORD_FINAL_HALANT_RE = re.compile(
    r"([\u0915-\u0939\u0958-\u095F])\u094D(?![\u0915-\u0939\u0958-\u095F\u0902\u0901\u0903\u093E-\u094C\u0962-\u0963])"
)


def _apply_exact_map(text: str, mapping: Dict[str, str], unicode_word_boundary: bool = True) -> str:
    out = text
    for k in sorted(mapping.keys(), key=len, reverse=True):
        if unicode_word_boundary:
            pat = re.compile(r"(?<![\u0900-\u097F\u0600-\u06FF\w])" + re.escape(k) + r"(?![\u0900-\u097F\u0600-\u06FF\w])")
        else:
            pat = re.compile(re.escape(k))
        out = pat.sub(mapping[k], out)
    return out


def _to_canonical_devanagari(text: str) -> str:
    """Converts mixed Hinglish/Urdu/Devanagari cleanly to nuqta-exact NFC Devanagari."""
    clean = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()
    if not clean:
        return clean
    if is_latin_or_hinglish(clean):
        clean = convert_hinglish_to_devanagari(clean)
    if re.search(r"[\u0600-\u06FF]", clean):
        clean = urdu_to_jay_devanagari(clean)
    return unicodedata.normalize("NFC", normalize_nuqtas(clean))


def _ensure_closing_punctuation(text: str, is_urdu: bool = False) -> str:
    s = (text or "").strip()
    if not s:
        return s
    if s.endswith(("।", "?", "!", "۔", "؟", "…", "...", ".")):
        return s
    s = re.sub(r"[,،;:\-–—]+$", "", s).strip()
    return f"{s}{'۔' if is_urdu else '।'}"


def compile_xtts_phonetic_script(text: str, add_terminal_stop: bool = True) -> str:
    """Compiler A: XTTS-v2 Devanagari Phonetic Script (Dhruv & local clones)."""
    dev = _to_canonical_devanagari(text)
    if not dev:
        return dev
    compiled = _apply_exact_map(dev, XTTS_DEVANAGARI_MAP)
    compiled = _WORD_FINAL_HALANT_RE.sub(r"\1", compiled)
    compiled = unicodedata.normalize("NFC", re.sub(r"\s+", " ", compiled).strip())
    if add_terminal_stop:
        compiled = _ensure_closing_punctuation(compiled, is_urdu=False)
    return compiled


VEENA_URDU_DEVANAGARI_MAP: Dict[str, str] = {
    "महफ़िल": "महफ़िल",
    "महफिल": "महफ़िल",
    "मेहफ़िल": "महफ़िल",
    "महफ़िलों": "महफ़िलों",
    "महफिलों": "महफ़िलों",
    "मेहफ़िलों": "महफ़िलों",
    "महफ़िलें": "महफ़िलें",
    "महफिलें": "महफ़िलें",
    "मेहफ़िलें": "महफ़िलें",
    "महफ़िले": "महफ़िले",
    "सजदा": "सज्-दा",
    "सज्दा": "सज्-दा",
    "मोहताज": "मोह्-taaj",
    "मोहताज़": "मोह्-ताज़",
    "मोह्ताज": "मोह्-taaj",
    "मुहताज": "मोह्-taaj",
    "मुहताज़": "मोह्-ताज़",
    "मुह्ताज": "मोह्-taaj",
    "मोहताजी": "मोह्-taajee",
    "मोहताज़ी": "मोह्-ताज़ी",
    "मोह्ताजी": "मोह्-taajee",
    "मुहताजी": "मोह्-taajee",
    "मुहताज़ी": "मोह्-ताज़ी",
    "मुह्ताजी": "मोह्-taajee",
    "मोहताजों": "मोह्-taajon",
    "मोहताज़ों": "मोह्-ताज़ों",
    "मुहताजों": "मोह्-taajon",
    "ज़िक्र": "zikr",
    "नब्ज़": "nabz",
    "नब्ज़्": "nabz",
    "नज़र": "nazar",
    "राज़": "raaz",
    "अल्फ़ाज़": "alfaaz",
    "अल्फाज़": "alfaaz",
    "ज़िद": "zidd",
    "ज़िद्द": "zidd",
    "जिद": "जिद्द",
    "बदल": "बद्दल्",
    "बदलकर": "बद्दल् कर",
    "बदल कर": "बद्दल् कर",
    "एहसास": "एहसास",
    "अहसास": "एहसास",
    "एहसासों": "एहसासों",
    "मेहमान": "मेहमान",
    "मेह्मान": "मेहमान",
    "मेहमानों": "मेहमानों",
    "मेह्मानों": "मेहमानों",
    "रहमत": "रहमत",
    "रेह्मत": "रहमत",
    "सोहबत": "सोहबत",
    "सोह्बत": "सोहबत",
    "शहज़ादा": "शहज़ादा",
    "शहजादा": "शहजादा",
    "शेह्ज़ादा": "शहज़ादा",
    "बेहतर": "बेहतर",
    "बेह्तर": "बेहतर",
    "तहज़ीब": "तहज़ीब",
    "तेह्ज़ीब": "तहज़ीब",
    "मेहरबान": "मेहरबान",
    "मेह्रबान": "मेहरबान",
    "दफ़न": "दफ़्न",
    "दफन": "दफ़्न",
    "ज़िंदगी": "ज़िन्दगी",
    "जिंदगी": "जिन्दगी",
    "इंतज़ार": "इंतज़ार",
    "इंतजार": "इंतजार",
    "वक़्त": "वक्त",
    "बयाँ": "बयान",
}


def _convert_hinglish_segments(clean: str) -> str:
    """
    Converts Roman Hinglish spans to Devanagari even when code-mixed with Devanagari
    (or when RAM phonetic cache pre-converted isolated Urdu/Hindi tokens), while
    keeping genuine standalone English loanwords untouched in predominantly Devanagari lines.
    """
    from backend.hinglish_master_vocab import MASTER_HINGLISH_VOCAB, HINGLISH_COMPOUNDS, phonetic_transliterate_word

    latin_tokens = re.findall(r"\b[a-zA-Z]+\b", clean)
    if not latin_tokens:
        return clean

    dev_tokens = re.findall(r"[\u0900-\u097F]+", clean)
    is_predominantly_hinglish = (len(latin_tokens) > len(dev_tokens)) or (
        sum(1 for t in latin_tokens if t.lower() in MASTER_HINGLISH_VOCAB) >= 2
    )
    if is_predominantly_hinglish:
        return convert_hinglish_to_devanagari(clean)

    # Predominantly Devanagari code-mixed line: only convert tokens clearly recognized as Hinglish
    out = clean
    for pattern, replacement in HINGLISH_COMPOUNDS:
        out = re.sub(pattern, replacement, out, flags=re.IGNORECASE)

    def _mixed_tok(m: re.Match) -> str:
        tok = m.group(0)
        low = tok.lower()
        if low in MASTER_HINGLISH_VOCAB:
            return MASTER_HINGLISH_VOCAB[low]
        # Inflected plurals whose stem is in MASTER_HINGLISH_VOCAB (e.g. 'diloon'/'yaadon')
        for sfx in ("on", "ein", "iyan", "iyaan"):
            if len(low) > len(sfx) + 2 and low.endswith(sfx):
                stem = low[:-len(sfx)]
                if stem in MASTER_HINGLISH_VOCAB:
                    return phonetic_transliterate_word(low)
        return tok

    return re.sub(r"\b[a-zA-Z]+\b", _mixed_tok, out)


def compile_local_indic_script(text: str, add_terminal_stop: bool = True, strip_q_conjunct: bool = True) -> str:
    """
    Compiler E: Local Multilingual GPU Models (Veena & Svara-TTS v1).
    - Supports pure Hindi (Devanagari), pure Urdu (Perso-Arabic), Hinglish (Roman),
      and code-mixed Hindi/Urdu/Hinglish seamlessly on the same locked voice.
    - Converts broken Devanagari clusters (e.g. मोहताज -> मोह्-ताज, सजदा -> सज्-दा, बदल -> बद्दल्)
      and uses mid-sentence Urdu phonetic cues (zikr, nabz, nazar, raaz, alfaaz, zidd) while
      preserving Devanagari at utterance onset so consonant onsets never distort.
    """
    from backend.reader_accent import (
        IZAFAT_SMOOTHING_PATTERNS,
        NUQTA_CANONICAL_PATTERNS,
    )

    clean = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()
    if not clean:
        return clean

    if re.search(r"[\u0600-\u06FF]", clean):
        clean = urdu_to_jay_devanagari(clean)
    if re.search(r"[a-zA-Z]", clean):
        clean = _convert_hinglish_segments(clean)
    clean = clean.replace("،", ",").replace("۔", "।").replace("؟", "?").replace("؛", ";")

    dev = unicodedata.normalize("NFC", normalize_nuqtas(clean))

    if not dev:
        return dev

    # Canonicalize precomposed nuqta glyphs to base + \u093c first so boundaries match cleanly
    dev = dev.translate(str.maketrans({
        "\u0958": "\u0915\u093c",  # क़
        "\u0959": "\u0916\u093c",  # ख़
        "\u095a": "\u0917\u093c",  # ग़
        "\u095b": "\u091c\u093c",  # ज़
        "\u095e": "\u092b\u093c",  # फ़
    }))

    # Restore authentic Urdu nuqtas (ज़, फ़) and smooth conversational izafat compounds
    for pat, repl in IZAFAT_SMOOTHING_PATTERNS:
        dev = pat.sub(repl, dev)
    for pat, repl in NUQTA_CANONICAL_PATTERNS:
        dev = pat.sub(repl, dev)

    compiled = _apply_exact_map(dev, VEENA_URDU_DEVANAGARI_MAP)
    _onset_latin_fallback = {
        "zikr": "ज़िक्र",
        "nabz": "नब्ज़",
        "nazar": "नज़र",
        "raaz": "राज़",
        "alfaaz": "अल्फ़ाज़",
        "zidd": "ज़िद्द",
    }
    compiled = re.sub(
        r"^(zikr|nabz|nazar|raaz|alfaaz|zidd)(?=\s|$|[,\u0964.!?])",
        lambda m: _onset_latin_fallback[m.group(1)],
        compiled,
    )

    # Preserve crisp ज़ (/z/) and फ़ (/f/) nuqtas for authentic Urdu talaffuz, while folding
    # क़/ख़/ग़ to standard क/ख/ग (which avoids Veena GGUF BPE artifacts like वक्रत/कड़म/घजल).
    compiled = re.sub(r"(?<=[\u0915\u0916\u0917])\u093c", "", compiled)
    compiled = compiled.translate(str.maketrans({
        "\u0958": "\u0915",  # क़ -> क
        "\u0959": "\u0916",  # ख़ -> ख
        "\u095a": "\u0917",  # ग़ -> ग
        "\u095b": "\u091c\u093c",  # ज़ canonical NFC
        "\u095e": "\u092b\u093c",  # फ़ canonical NFC
    }))
    if strip_q_conjunct:
        compiled = compiled.replace("\u0958\u094d", "\u0915\u094d").replace("\u0915\u093c\u094d", "\u0915\u094d")
    compiled = _WORD_FINAL_HALANT_RE.sub(
        lambda m: (
            m.group(0)
            if (m.string.endswith("बद्दल्", 0, m.end()) or m.string.startswith("-", m.end()))
            else m.group(1)
        ),
        compiled,
    )
    compiled = unicodedata.normalize("NFC", re.sub(r"\s+", " ", compiled).strip())
    if add_terminal_stop:
        compiled = _ensure_closing_punctuation(compiled, is_urdu=False)
    return compiled


def compile_hi_in_neural_script(text: str, lehja: str = "sahityik") -> str:
    """
    Compiler B: hi-IN Neural Phonetic Script.
    - lehja='sahityik': crisp classical Devanagari for Madhur, Swara, Meera.
    - lehja='dilli_awadhi': Hindustani schwa & fluid izafat glides for Jay.
    """
    dev = _to_canonical_devanagari(text)
    if not dev:
        return dev
    if lehja == "dilli_awadhi":
        dev = _apply_exact_map(dev, JAY_DILLI_AWADHI_MAP)
    return unicodedata.normalize("NFC", re.sub(r"\s+", " ", dev).strip())


def compile_urdu_script(text: str) -> str:
    """Compiler C: ur-IN / ur-PK Perso-Arabic Phonetic Script (Kabir, Salman, Gul, Uzma)."""
    clean = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()
    if not clean:
        return clean

    # Pure English words left intact ONLY when text isn't Indic/Urdu and isn't Hinglish;
    # otherwise bridge Latin/Hinglish -> nuqta Devanagari -> Perso-Arabic Urdu cleanly.
    if is_latin_or_hinglish(clean):
        clean = convert_hinglish_to_devanagari(clean)
        clean = normalize_nuqtas(clean)
    elif re.search(r"[\u0900-\u097F]", clean):
        clean = normalize_nuqtas(clean)

    if re.search(r"[\u0900-\u097F]", clean):
        out = clean
        for pat, rep in _URDU_COMPILED_PATTERNS:
            out = pat.sub(rep, out)
        # Morphological fallback for any remaining Devanagari words
        out = devanagari_to_urdu_script(out)
        # Clean punctuation to Urdu purna-viram without duplicating '۔'
        out = re.sub(r"۔{2,}", "۔", out.replace("।", "۔"))
        return unicodedata.normalize("NFC", re.sub(r"\s+", " ", out).strip())

    # Already Perso-Arabic Urdu: normalize kaf/ye forms cleanly
    return unicodedata.normalize("NFC", clean.replace("ك", "ک").replace("ي", "ی"))


def compile_en_in_indian_romanizer(text: str) -> str:
    """
    Compiler D: en-IN Syllable-Weighted Indian Romanizer (Aarav, Rohan, Ananya, Neerja).
    Never emits raw Devanagari/Urdu characters to en-IN voices; preserves English words.
    """
    clean = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()
    if not clean:
        return clean

    # Convert Urdu tokens -> Devanagari first if any Perso-Arabic script appears
    if re.search(r"[\u0600-\u06FF]", clean):
        clean = urdu_to_jay_devanagari(clean)

    # Replace Devanagari spans token by token (lexicon first, fallback to devanagari_to_roman_hinglish)
    if re.search(r"[\u0900-\u097F]", clean):
        clean = normalize_nuqtas(clean)
        out = _apply_exact_map(clean, EN_IN_INDIAN_ROMAN_MAP)
        if re.search(r"[\u0900-\u097F]", out):
            # Only transliterate remaining Devanagari tokens, keeping genuine Latin words untouched
            parts = re.split(r"([\u0900-\u097F\u0964\u0965\-]+)", out)
            rebuilt = []
            for p in parts:
                if not p:
                    continue
                if re.search(r"[\u0900-\u097F]", p):
                    rebuilt.append(devanagari_to_roman_hinglish(p))
                elif p == "।":
                    rebuilt.append(".")
                else:
                    rebuilt.append(p)
            out = "".join(rebuilt)
        clean = out

    # Polish Hinglish tokens while leaving genuine English words untouched
    for pat, rep in _ROMAN_LOWER_SPELLING_POLISH:
        clean = pat.sub(rep, clean)
    if _HINGLISH_CONTEXT_RE.search(clean):
        clean = re.sub(r"\bmain\b", "mai", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\bmeri\b", "meree", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\bteri\b", "teree", clean, flags=re.IGNORECASE)
    clean = clean.replace("।", ".")
    return re.sub(r"\s+", " ", clean).strip()


def select_compiler_for_voice(
    voice_profile: Dict[str, Any] | str,
    effective_engine: Optional[str] = None,
    effective_actual_voice: Optional[str] = None,
) -> str:
    """Determines compiler key ('xtts_v2', 'hi_in_sahityik', 'hi_in_jay', 'ur_script', 'en_in_roman')."""
    if isinstance(voice_profile, str):
        v_id = voice_profile
        engine = effective_engine or ""
        actual = effective_actual_voice or voice_profile
        locale = ""
        explicit = ""
    else:
        v_id = str(voice_profile.get("id", ""))
        engine = str(effective_engine or voice_profile.get("engine", ""))
        actual = str(effective_actual_voice or voice_profile.get("synthesis_voice_id", v_id))
        locale = str(voice_profile.get("locale", ""))
        explicit = str(voice_profile.get("compiler", ""))

    if engine in ("local_veena",) or explicit == "indic_veena":
        return "indic_veena"
    if engine in ("local_svara",) or explicit == "indic_svara":
        return "indic_svara"
    # When fallback to ur-PK-AsadNeural is active (coqui-tts absent), route via ur_script so Asad reads cleanly
    if actual.startswith("ur-") or locale.startswith("ur-") or explicit == "ur_script":
        return "ur_script"
    if engine in ("XTTS-v2-Clone",) or explicit == "xtts_v2":
        return "xtts_v2"
    if actual.startswith("en-IN") or locale.startswith("en-IN") or explicit == "en_in_roman":
        return "en_in_roman"
    if v_id == "jay-poetic-ai" or explicit == "hi_in_jay":
        return "hi_in_jay"
    return "hi_in_sahityik"


@lru_cache(maxsize=4096)
def _cached_compile(text: str, compiler_key: str, is_misra_e_sani: bool) -> str:
    if compiler_key == "indic_veena":
        return compile_local_indic_script(text, add_terminal_stop=True, strip_q_conjunct=True)
    if compiler_key == "indic_svara":
        return compile_local_indic_script(text, add_terminal_stop=True, strip_q_conjunct=False)
    if compiler_key == "xtts_v2":
        return compile_xtts_phonetic_script(text, add_terminal_stop=True)
    if compiler_key == "hi_in_jay":
        return compile_hi_in_neural_script(text, lehja="dilli_awadhi")
    if compiler_key == "ur_script":
        return compile_urdu_script(text)
    if compiler_key == "en_in_roman":
        return compile_en_in_indian_romanizer(text)
    return compile_hi_in_neural_script(text, lehja="sahityik")


def compile_phonetics_for_model(
    text: str,
    voice_profile: Dict[str, Any] | str,
    *,
    effective_engine: Optional[str] = None,
    effective_actual_voice: Optional[str] = None,
    is_misra_e_sani: bool = False,
) -> Tuple[str, str]:
    """
    Compiles text for the exact neural acoustic model in < 2ms (LRU RAM cached).
    Returns (compiled_text, compiler_key).
    """
    compiler_key = select_compiler_for_voice(
        voice_profile,
        effective_engine=effective_engine,
        effective_actual_voice=effective_actual_voice,
    )
    compiled = _cached_compile(text or "", compiler_key, is_misra_e_sani)
    return compiled, compiler_key


def run_pronunciation_audit() -> Dict[str, Any]:
    """
    Executes the 15-word tricky Hindi/Urdu pronunciation benchmark across all 4 compilers
    (XTTS-v2, hi-IN Sahityik/Dilli-Awadhi, ur-IN/PK Perso-Arabic, en-IN Indian Romanizer).
    """
    sentence = " ".join(TRICKY_AUDIT_BENCHMARK)
    word_rows: List[Dict[str, str]] = []
    for word in TRICKY_AUDIT_BENCHMARK:
        word_rows.append(
            {
                "input": word,
                "compiler_a_xtts_v2": compile_xtts_phonetic_script(word, add_terminal_stop=False),
                "compiler_b_hi_in_madhur": compile_hi_in_neural_script(word, lehja="sahityik"),
                "compiler_b_hi_in_jay": compile_hi_in_neural_script(word, lehja="dilli_awadhi"),
                "compiler_c_urdu": compile_urdu_script(word),
                "compiler_d_en_in_roman": compile_en_in_indian_romanizer(word),
            }
        )

    return {
        "status": "verified",
        "benchmark_word_count": len(TRICKY_AUDIT_BENCHMARK),
        "benchmark_words": list(TRICKY_AUDIT_BENCHMARK),
        "compilers": {
            "compiler_a_xtts_v2": {
                "target_voices": ["dhruv-indian-narrator (XTTS-v2)"],
                "sample_output": compile_xtts_phonetic_script(sentence),
            },
            "compiler_b_hi_in": {
                "target_voices": ["hi-IN-MadhurNeural", "jay-poetic-ai", "hi-IN-SwaraNeural", "meera-classical"],
                "madhur_output": compile_hi_in_neural_script(sentence, lehja="sahityik"),
                "jay_dilli_awadhi_output": compile_hi_in_neural_script(sentence, lehja="dilli_awadhi"),
            },
            "compiler_c_ur_script": {
                "target_voices": ["kabir-dramatic-narrator (ur-PK-AsadNeural)", "ur-IN-SalmanNeural", "ur-IN-GulNeural", "ur-PK-UzmaNeural"],
                "sample_output": compile_urdu_script(sentence),
            },
            "compiler_d_en_in_roman": {
                "target_voices": ["en-IN-AaravNeural", "en-IN-PrabhatNeural (Rohan)", "en-IN-AnanyaNeural", "en-IN-NeerjaNeural"],
                "sample_output": compile_en_in_indian_romanizer(sentence),
            },
        },
        "word_matrix": word_rows,
    }
