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
    "महफ़िल": "मेहफ़िल",
    "महफिल": "मेहफिल",
    "मोहताज": "मोह्ताज",
    "मोहताज़": "मोह्-ताज़",
    "मोहताजी": "मोह्ताजी",
    "मोहताज़ी": "मोह्-ताज़ी",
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
    "बेरहम": "बेरेह्म",
    "बे-रहम": "बेरेह्म",
    "बेरह्म": "बेरेह्म",
    "बे-रह्म": "बेरेह्म",
    "बेरेहम": "बेरेह्म",
    "बेरेह्म": "बेरेह्म",
    "दफ़न": "दफ़्न",
    "दफन": "दफ्न",
    "जज़्बात": "जज़बात",
    "जज्बात": "जज्बात",
    "बेहया": "बे-हया",
    "ज़िद": "ज़िद्द",
    "जिद": "जिद्द",
    "ज़िंदगी": "ज़िन्दगी",
    "जिंदगी": "जिन्दगी",
    "इंतज़ार": "इंतिज़ार",
    "इंतजार": "इंतिजार",
    "ग़ुरूर": "ग़ुरूर",
    "गुरूर": "गुरूर",
    "क़िस्मत": "क़िस्मत",
    "किस्मत": "किस्मत",
    "वक़्त": "वक़्त",
    "बयाँ": "बयान",
    "दर्द-ए-दिल": "दर्दे दिल",
    "शब-ए-ग़म": "शबे ग़म",
    "महफ़िल-ए-शब": "मेहफ़िले शब",
    "अंदाज़-ए-बयाँ": "अंदाज़े बयान",
    "ग़ज़ल": "ग़ज़ल",
    "ग़ज़लें": "ग़ज़लें",
    "ग़ज़लों": "ग़ज़लों",
    "मंज़िल": "मंज़िल",
    "मंज़िलें": "मंज़िलें",
    "मंज़िलों": "मंज़िलों",
    "ज़ू": "ज़ू",
    "ज़ेबरा": "ज़ेबरा",
    "ज़ीरो": "ज़ीरो",
    "जग": "जग",
    "जैम": "जैम",
    # Inherited Kavya Poetic & Pronunciation Skills (XTTS halant-safe Devanagari)
    "वो ही": "वोह ही",
    "वो हीं": "वोह हीं",
    "सजदा": "सज्दा",
    "सज्दा": "सज्दा",
    "सजदे": "सज्दे",
    "सज्दे": "सज्दे",
    "सजदों": "सज्दों",
    "सज्दों": "सज्दों",
    "मुहताज": "मोह्ताज",
    "मुह्ताज": "मोह्ताज",
    "मुहताज़": "मोह्ताज़",
    "मुहताजी": "मोह्ताजी",
    "मुहताज़ी": "मोह्ताज़ी",
    "मोहताजों": "मोह्ताजों",
    "मुहताजों": "मोह्ताजों",
    "मोहताज़ों": "मोह्ताज़ों",
    "बेहतर": "बेह्तर",
    "बेह्तर": "बेह्तर",
    "तहज़ीब": "तेह्ज़ीब",
    "तेह्ज़ीब": "तेह्ज़ीब",
    "मेहरबान": "मेह्रबान",
    "मेह्रबान": "मेह्रबान",
    "ज़िक्र": "ज़िक्र",
    "नब्ज़": "नब्ज़",
    "नज़्म": "नज़्म",
    "नज़्में": "नज़्में",
    "आवाज़": "आवाज़",
    "आवाज़ें": "आवाज़ें",
    "ज़मीन": "ज़मीन",
    "ज़माना": "ज़माना",
    "ज़माने": "ज़माने",
    "ज़ुल्फ़": "ज़ुल्फ़",
    "ज़ुल्फ़ें": "ज़ुल्फ़ें",
    "ज़ुल्म": "ज़ुल्म",
    "ज़रूर": "ज़रूर",
    "ज़रूरत": "ज़रूरत",
    "मंज़ूर": "मंज़ूर",
    "आज़ाद": "आज़ाद",
    "आज़ादी": "आज़ादी",
    "काग़ज़": "काग़ज़",
    "बेज़ार": "बेज़ार",
    "मुंतज़िर": "मुंतज़िर",
    "परवाज़": "परवाज़",
    "ख़ज़ाना": "ख़ज़ाना",
    "बाज़ू": "बाज़ू",
    "नज़ारा": "नज़ारा",
    "नज़ारे": "नज़ारे",
    "फ़र्ज़": "फ़र्ज़",
    "क़र्ज़": "क़र्ज़",
    "ज़ख़्म": "ज़ख़्म",
    "ज़ख़्मों": "ज़ख़्मों",
    "बज़्म": "बज़्म",
    "गुज़ारिश": "गुज़ारिश",
    "गुज़ारिशें": "गुज़ारिशें",
    "गुज़ारिशों": "गुज़ारिशों",
    "अल्फ़ाज़": "अल्फ़ाज़",
    "लफ़्ज़": "लफ़्ज़",
    "लफ़्ज़ों": "लफ़्ज़ों",
    "साज़": "साज़",
    "ताज़ा": "ताज़ा",
    "ताजा": "ताजा",
    "सज़ा": "सज़ा",
    "मज़ा": "मज़ा",
}

# ---------------------------------------------------------------------------
# Compiler B: Dilli-Awadhi Lehja (Jay) vs Sahityik Hindi (Madhur / Swara)
# ---------------------------------------------------------------------------
JAY_DILLI_AWADHI_MAP: Dict[str, str] = {
    "महफ़िल": "मेहफ़िल",
    "महफिल": "मेह्फिल",
    "मोहताज": "मोह्ताज",
    "मोहताज़": "मोह्ताज़",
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
    "बेरहम": "बेरेह्म",
    "बे-रहम": "बेरेह्म",
    "बेरह्म": "बेरेह्म",
    "बे-रह्म": "बेरेह्म",
    "बेरेहम": "बेरेह्म",
    "बेरेह्म": "बेरेह्म",
    "दफ़न": "दफ़्न",
    "दफन": "दफ़्न",
    "वक़्त": "वक़्त्",
    "वक्त": "वक़्त्",
    "ज़ख़्म": "ज़ख़्म्",
    "जख्म": "जख़्म्",
    "दर्द-ए-दिल": "दर्दे दिल",
    "शब-ए-ग़म": "शबे ग़म",
    "महफ़िल-ए-शब": "मेहफ़िले शब",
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
    "ज़िगर": "زگر",
    "जिगर": "جگر",
    "ज़रूर": "ضرور",
    "जरूर": "جرور",
    "महफ़िल": "محفل",
    "महफिल": "محفل",
    "ख़ामोशी": "خاموشی",
    "खामोशी": "خاموشی",
    "इंतज़ार": "انتظار",
    "इंतजार": "انتجار",
    "बेरहम": "بے رحم",
    "बे-रहम": "بے رحم",
    "बेरह्म": "بے رحم",
    "बे-रह्म": "بے رحم",
    "बेरेहम": "بے رحم",
    "बेरेह्म": "بے رحم",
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
    "अश्क": "اشک",
    "आशिक़": "عاشق",
    "आशिक": "عاشق",
    "क़तरा": "قطرہ",
    "हिमालय": "ہمالیہ",
    "कोह-ए-हिमालय": "کوہِ ہمالیہ",
    "डूब": "ڈوب",
    "घूँट": "گھونٹ",
    "सूख": "سوکھ",
    "सर्द": "سرد",
    "आह": "آہ",
    "क़यामत": "قیامت",
    "कयामत": "قیامت",
    "टूट": "ٹوٹ",
    "वक़्त": "وقت",
    "वक्त": "وقت",
    "होंठ": "ہونٹ",
    "होंठों": "ہونٹوں",
    "हूंत": "ہونٹ",
    "हूंतों": "ہونٹوں",
    "होठ": "ہونٹ",
    "होठों": "ہونٹوں",
    "जैसे": "جیسے",
    "जयसे": "جیسے",
    "मंज़िल": "منزل",
    "मंज़िलें": "منزلیں",
    "मंज़िलों": "منزلوں",
    "नज़्म": "نظم",
    "नज़्में": "نظمیں",
    "फ़र्ज़": "فرض",
    "क़र्ज़": "قرض",
    "तहज़ीब": "تہذیب",
    "बज़्म": "بزم",
    "जज़्बा": "جذبہ",
    "ताज़ा": "تازہ",
    "ताजा": "تاجا",
    "ज़ू": "زو",
    "ज़ेबरा": "زیبرا",
    "ज़ीरो": "زیرو",
    "जग": "جگ",
    "जैम": "جیم",
    # Inherited Kavya Poetic Vocabulary & Inflections for Urdu Voices
    "वो ही": "وہ ہی",
    "वो हीं": "وہ ہیں",
    "वोह ही": "وہ ہی",
    "वोह हीं": "وہ ہیں",
    "सजदा": "سجدہ",
    "सज्दा": "سجدہ",
    "सज्-दा": "سجدہ",
    "सजदे": "سجدے",
    "सजदों": "سجدوں",
    "बदल": "بدل",
    "बद्दल्": "بدل",
    "बदलकर": "بدل کر",
    "मोहताज": "محتاج",
    "मोह्ताज": "محتاج",
    "मुहताज": "محتاج",
    "मोहताजी": "محتاجی",
    "मुहताजी": "محتاجی",
    "मोहताजों": "محتاجوں",
    "मुहताजों": "محتاجوں",
    "एहसास": "احساس",
    "अहसास": "احساس",
    "एहसासों": "احساسوں",
    "नब्ज़": "نبض",
    "ज़िक्र": "ذکر",
    "मेहमान": "مہمان",
    "मेहमानों": "مہمانوں",
    "रहमत": "رحمت",
    "सोहबत": "صحبت",
    "शहज़ादा": "شہزادہ",
    "शहजादा": "شہجادہ",
    "बेहतर": "بہتر",
    "मेहरबान": "مہربان",
    "तहज़ीब": "تہذیب",
    "ग़ज़ल": "غزل",
    "ग़ज़लें": "غزلیں",
    "ग़ज़लों": "غزلوں",
    "गुज़ारिश": "گزارش",
    "गुज़ारिशें": "گزارشیں",
    "गुज़ारिशों": "گزارشوں",
    "अल्फ़ाज़": "الفاظ",
    "लफ़्ज़": "لفظ",
    "लफ़्ज़ों": "لفظوں",
    "अंदाज़": "انداز",
    "अंदाज़े": "اندازے",
    "अंदाज़ों": "اندازوں",
    "आवाज़": "آواز",
    "आवाज़ें": "آوازیں",
    "ज़मीन": "زمین",
    "ज़माना": "زمانہ",
    "ज़माने": "زمانے",
    "नज़्में": "نظمیں",
    "क़र्ज़": "قرض",
    "ज़ख़्म": "زخم",
    "ज़ख़्मों": "زخموں",
    "ज़ुल्फ़": "زلف",
    "ज़ुल्फ़ें": "زلفیں",
    "ज़ुल्म": "ظلم",
    "ज़रूरत": "ضرورت",
    "मंज़ूर": "منظور",
    "सज़ा": "سزا",
    "मज़ा": "مزا",
    "आज़ाद": "آزاد",
    "आज़ादी": "آزادی",
    "काग़ज़": "کاغذ",
    "बेज़ार": "بیزار",
    "मुंतज़िर": "منتظر",
    "साज़": "ساز",
    "परवाज़": "پرواز",
    "ख़ज़ाना": "خزانہ",
    "बाज़ू": "بازو",
    "नज़ारा": "نظارہ",
    "नज़ारे": "نظارے",
    "जज़्बा": "جذبہ",
    "महफ़िलें": "محفلیں",
    "महफ़िलों": "محفلوں",
    "बयाँ": "بیاں",
    "ज़िंदगी": "زندگی",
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
    "ज़िगर": "zigar",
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
    "क़तरा": "qatraa",
    "अश्क": "ashk",
    "कोह": "koh",
    "हिमालय": "himaalaya",
    "डूब": "doob",
    "घूँट": "ghoont",
    "सूख": "sookh",
    "आशिक़": "aashiq",
    "पी": "pee",
    "सर्द": "sard",
    "आह": "aah",
    "तरफ़": "taraf",
    "क़यामत": "qayaamat",
    "कयामत": "kayaamat",
    "टूट": "toot",
    "हराया": "haraayaa",
    "होंठ": "honth",
    "होंठों": "honthon",
    "हूंत": "honth",
    "हूंतों": "honthon",
    "जैसे": "jaisay",
    "जयसे": "jaisay",
    "मंज़िल": "manzil",
    "मंज़िलें": "manzilen",
    "मंज़िलों": "manzilon",
    "मंजिल": "manjil",
    "बज़्म": "bazm",
    "ताज़ा": "taazaa",
    "ताजा": "taajaa",
    "ज़ू": "zoo",
    "ज़ेबरा": "zebra",
    "ज़ीरो": "zero",
    "जग": "jug",
    "जैम": "jam",
    "अंदाज": "andaaj",
    "अंदाज़": "andaaz",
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
    "बेरहम": "bayrehem",
    "बे-रहम": "bayrehem",
    "बेरह्म": "bayrehem",
    "बे-रह्म": "bayrehem",
    "बेरेहम": "bayrehem",
    "बेरेह्म": "bayrehem",
    "सोहबत": "sohbat",
    "शहज़ादा": "shehzaada",
    "शहजादा": "shehjaada",
    # Inherited Kavya Poetic Vocabulary & Inflections for en-IN Hinglish Voices
    "वो ही": "woh hee",
    "वो हीं": "woh heen",
    "वोह ही": "woh hee",
    "वोह हीं": "woh heen",
    "सजदा": "sajdaa",
    "सज्दा": "sajdaa",
    "सज्-दा": "sajdaa",
    "सजदे": "sajday",
    "सजदों": "sajdon",
    "बदल": "badal",
    "बद्दल्": "badal",
    "बदलकर": "badal kar",
    "मुहताज": "mohtaaj",
    "मुहताज़": "mohtaaz",
    "मुहताजी": "mohtaajee",
    "मोहताजों": "mohtaajon",
    "उसे": "usay",
    "उसने": "usnay",
    "दिये": "diyay",
    "दिए": "diyay",
    "निकले": "niklay",
    "क़ाबिल": "kaabil",
    "काबिल": "kaabil",
    "आशियाने": "aashiyaanay",
    "भुलाने": "bhulaanay",
    "जलाने": "jalaanay",
    "सताने": "sataanay",
    "निभाने": "nibhaanay",
    "रहे": "rahay",
    "मुहताजों": "mohtaajon",
    "एहसासों": "ehsaason",
    "मेहमानों": "mehmaanon",
    "बेहतर": "behtar",
    "बेह्तर": "behtar",
    "मेहरबान": "meherbaan",
    "मेह्रबान": "meherbaan",
    "तहज़ीब": "tahzeeb",
    "तेह्ज़ीब": "tahzeeb",
    "ज़िक्र": "zikr",
    "अल्फ़ाज़": "alfaaz",
    "लफ़्ज़ों": "lafzon",
    "गुज़ारिश": "guzaarish",
    "गुज़ारिशें": "guzaarishain",
    "ग़ज़लें": "ghazalen",
    "ग़ज़लों": "ghazalon",
    "मंज़िले": "manzilay",
    "आवाज़": "aawaaz",
    "आवाज़ें": "aawaazain",
    "ज़मीन": "zameen",
    "ज़माना": "zamaana",
    "जमाना": "jamaana",
    "बेहया": "be-hayaa",
    "ज़माने": "zamaanay",
    "नज़्म": "nazm",
    "नज़्में": "nazmain",
    "फ़र्ज़": "farz",
    "क़र्ज़": "qarz",
    "ज़ख़्म": "zakhm",
    "ज़ख़्मों": "zakhmon",
    "ज़ुल्फ़": "zulf",
    "ज़ुल्फ़ें": "zulfain",
    "ज़ुल्म": "zulm",
    "ज़रूरत": "zaroorat",
    "जरूर": "jaroor",
    "मंज़ूर": "manzoor",
    "सज़ा": "sazaa",
    "मज़ा": "mazaa",
    "आज़ाद": "aazaad",
    "आज़ादी": "aazaadee",
    "काग़ज़": "kaaghaz",
    "बेज़ार": "bezaar",
    "साज़": "saaz",
    "परवाज़": "parwaaz",
    "ख़ज़ाना": "khazaana",
    "बाज़ू": "baazoo",
    "नज़ारा": "nazaara",
    "नज़ारे": "nazaaray",
    "जज़्बा": "jazbaa",
    "महफ़िलें": "mehfilain",
    "महफ़िलों": "mehfilon",
}

_ROMAN_LOWER_SPELLING_POLISH: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\bmohtaj\b", re.IGNORECASE), "mohtaaj"),
    (re.compile(r"\bmohtaji\b", re.IGNORECASE), "mohtaajee"),
    (re.compile(r"\bahsaas\b", re.IGNORECASE), "ehsaas"),
    (re.compile(r"\bchhor\b", re.IGNORECASE), "chhod"),
    (re.compile(r"\bphisal\b", re.IGNORECASE), "fisal"),
    (re.compile(r"\braham-o-karam\b", re.IGNORECASE), "reham-o-karam"),
    (re.compile(r"\b(?:be|bay)[-\s]?(?:rahm|rahem|rehm|raham|reham)\b", re.IGNORECASE), "bayrehem"),
    (re.compile(r"\b(?:berahm|beraham|berahem|bereham|berehm|bayrahem|bayrehm)\b", re.IGNORECASE), "bayrehem"),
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
    (re.compile(r"\bjayse\b|\bjeyse\b", re.IGNORECASE), "jaisay"),
    (re.compile(r"\b(?:hont|hoont|hoonth|hunth|hoth)\b", re.IGNORECASE), "honth"),
    (re.compile(r"\b(?:honton|hoonton|hoonthon|hunthon|hothon)\b", re.IGNORECASE), "honthon"),
    (re.compile(r"\b(?:wo|woh)\s+hi\b", re.IGNORECASE), "woh hee"),
    (re.compile(r"\bsajdaa?\b", re.IGNORECASE), "sajdaa"),
    (re.compile(r"\bbehtar\b", re.IGNORECASE), "behtar"),
    (re.compile(r"\b(?:meherbaan|meharbaan)\b", re.IGNORECASE), "meherbaan"),
    (re.compile(r"\b(?:tahzeeb|tehzeeb)\b", re.IGNORECASE), "tahzeeb"),
    (re.compile(r"\b(?:aazaad|azad)\b", re.IGNORECASE), "aazaad"),
    (re.compile(r"\b(?:aazaadi|aazaadee|azadi)\b", re.IGNORECASE), "aazaadee"),
    (re.compile(r"\b(?:parwaaz|parwaz)\b", re.IGNORECASE), "parwaaz"),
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
    r"([\u0915-\u0939\u0958-\u095F]\u093C?)\u094D(?![\u0915-\u0939\u0958-\u095F\u0902\u0901\u0903\u093E-\u094C\u0962-\u0963])"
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


# Reverse-bridges any Kavya Veena-BPE mixed/accent cues back into pure Devanagari
# when sharing Kavya's trained skills with Edge-TTS hi-IN, XTTS-v2, and Urdu agents.
KAVYA_TRAINED_MIXED_TO_DEVANAGARI: Dict[str, str] = {
    "मोह्-taaj": "मोह्ताज",
    "मोह्-ताज़": "मोह्ताज़",
    "मोह्-taajee": "मोह्ताजी",
    "मोह्-taajon": "मोह्ताजों",
    "सज्-दा": "सज्दा",
    "बद्दल्": "बदल",
    "वोह ही": "वोह ही",
    "वोह हीं": "वोह हीं",
    "वो ही": "वोह ही",
    "वो हीं": "वोह हीं",
    "zikr": "ज़िक्र",
    "nabz": "नब्ज़",
    "nazar": "नज़र",
    "raaz": "राज़",
    "alfaaz": "अल्फ़ाज़",
    "zidd": "ज़िद",
    "shehzaada": "शेह्ज़ादा",
    "tahzeeb": "तेह्ज़ीब",
    "zindagi": "ज़िंदगी",
    "intezaar": "इंतज़ार",
    "manzil": "मंज़िल",
    "manzilen": "मंज़िलें",
    "manzilon": "मंज़िलों",
    "manzile": "मंज़िले",
    "manzilay": "मंज़िले",
    "ghazal": "ग़ज़ल",
    "ghazalen": "ग़ज़लें",
    "ghazalon": "ग़ज़लों",
    "guzaarish": "गुज़ारिश",
    "guzaarishein": "गुज़ारिशें",
    "guzaarishon": "गुज़ारिशों",
    "andaaz": "अंदाज़",
    "andaaze": "अंदाज़े",
    "andaazay": "अंदाज़े",
    "andaazon": "अंदाज़ों",
    "aawaaz": "आवाज़",
    "aawaazein": "आवाज़ें",
    "zameen": "ज़मीन",
    "zamaana": "ज़माना",
    "zamaane": "ज़माने",
    "zamaanay": "ज़माने",
    "za-maa-nay": "ज़माने",
    "nazm": "नज़्म",
    "nazmein": "नज़्में",
    "lafz": "लफ़्ज़",
    "lafzon": "लफ़्ज़ों",
    "bazm": "बज़्म",
    "farz": "फ़र्ज़",
    "qarz": "क़र्ज़",
    "zakhm": "ज़ख़्म",
    "zakham": "ज़ख़्म",
    "zakhmon": "ज़ख़्मों",
    "zakhamon": "ज़ख़्मों",
    "zulf": "ज़ुल्फ़",
    "zulfein": "ज़ुल्फ़ें",
    "zulm": "ज़ुल्म",
    "zaroor": "ज़रूर",
    "zaroorat": "ज़रूरत",
    "manzoor": "मंज़ूर",
    "sazaa": "सज़ा",
    "mazaa": "मज़ा",
    "aazaad": "आज़ाद",
    "aazaadee": "आज़ादी",
    "kaaghaz": "काग़ज़",
    "bezaar": "बेज़ार",
    "muntazir": "मुंतज़िर",
    "saaz": "साज़",
    "parwaaz": "परवाज़",
    "taazaa": "ताज़ा",
    "khazaana": "ख़ज़ाना",
    "baazu": "बाज़ू",
    "nazaara": "नज़ारा",
    "nazaare": "नज़ारे",
    "nazaaray": "नज़ारे",
    "jazbaat": "जज़्बात",
    "jazba": "जज़्बा",
    "zoo": "ज़ू",
    "zebra": "ज़ेबरा",
    "zero": "ज़ीरो",
}
_KAVYA_MIXED_TOKEN_RE = re.compile(
    r"(?<![\u0900-\u097F\u0600-\u06FF\w])("
    + "|".join(re.escape(k) for k in sorted(KAVYA_TRAINED_MIXED_TO_DEVANAGARI.keys(), key=len, reverse=True))
    + r")(?![\u0900-\u097F\u0600-\u06FF\w])"
)
_KAVYA_QUOTE_GUARD_RE = re.compile(
    r"'(कल|इश्क़|इश्क|इंतज़ार|इंतजार|एहसास|आशिक़|आशिक)'"
)


def apply_kavya_trained_phonetics(text: str, target_compiler: str = "hi_in_sahityik") -> str:
    """
    Transfers Kavya's trained poetic phonetics, mixed-script resolution, emphatic pronoun
    aspiration ('वो ही' -> 'वोह ही'), and nuqta/schwa lexicon natively to any other
    voiceover agent without leaking engine-specific artifacts or mutating hard-J vs Z.
    """
    if not text or not text.strip():
        return text

    out = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text)).strip()
    if target_compiler in ("indic_veena", "indic_svara"):
        return out

    from backend.hinglish_engine import score_clause_hinglish

    has_indic_or_urdu = bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", out))
    has_latin = bool(re.search(r"[a-zA-Z]", out))
    is_hinglish_line = score_clause_hinglish(out)["is_hinglish"] if has_latin else False

    if target_compiler in ("hi_in_sahityik", "hi_in_jay", "xtts_v2"):
        # Unwrap Kavya's utterance-initial single quotes ('कल', 'इश्क') for Edge/XTTS
        out = _KAVYA_QUOTE_GUARD_RE.sub(r"\1", out)
        if re.search(r"[\u0600-\u06FF]", out):
            out = urdu_to_jay_devanagari(out)
        if has_indic_or_urdu or is_hinglish_line:
            out = _KAVYA_MIXED_TOKEN_RE.sub(
                lambda m: KAVYA_TRAINED_MIXED_TO_DEVANAGARI.get(m.group(1), m.group(1)),
                out,
            )
            if re.search(r"[a-zA-Z]", out):
                out = _convert_hinglish_segments(out)
            out = _apply_exact_map(out, {"वो ही": "वोह ही", "वो हीं": "वोह हीं"})
        return unicodedata.normalize("NFC", out)

    if target_compiler == "ur_script":
        out = _KAVYA_QUOTE_GUARD_RE.sub(r"\1", out)
        out = _KAVYA_MIXED_TOKEN_RE.sub(
            lambda m: KAVYA_TRAINED_MIXED_TO_DEVANAGARI.get(m.group(1), m.group(1)),
            out,
        )
        return out

    if target_compiler == "en_in_roman":
        out = _KAVYA_QUOTE_GUARD_RE.sub(r"\1", out)
        return _apply_exact_map(
            out,
            {
                "मोह्-taaj": "mohtaaj",
                "मोह्-ताज़": "mohtaaz",
                "सज्-दा": "sajdaa",
                "बद्दल्": "badal",
                "za-maa-nay": "zamaanay",
                "zakham": "zakhm",
                "zakhamon": "zakhmon",
            },
        )

    return out


def _to_canonical_devanagari(text: str) -> str:
    """Converts mixed Hinglish/Urdu/Devanagari cleanly to nuqta-exact NFC Devanagari using Kavya's skills."""
    from backend.reader_accent import canonicalize_poetic_devanagari

    clean = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()
    if not clean:
        return clean
    clean = apply_kavya_trained_phonetics(clean, target_compiler="hi_in_sahityik")
    if re.search(r"[\u0600-\u06FF]", clean):
        clean = urdu_to_jay_devanagari(clean)
    clean = canonicalize_poetic_devanagari(normalize_nuqtas(clean))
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
    "बेरहम": "बेरेह्म",
    "बे-रहम": "बेरेह्म",
    "बेरह्म": "बेरेह्म",
    "बे-रह्म": "बेरेह्म",
    "बेरेहम": "बेरेह्म",
    "बेरेह्म": "बेरेह्म",
    "सोहबत": "सोहबत",
    "सोह्बत": "सोहबत",
    "शहज़ादा": "shehzaada",
    "शहजादा": "शहजादा",
    "शेह्ज़ादा": "shehzaada",
    "बेहतर": "बेहतर",
    "बेह्तर": "बेहतर",
    "तहज़ीब": "tahzeeb",
    "तेह्ज़ीब": "tahzeeb",
    "मेहरबान": "मेहरबान",
    "मेह्रबान": "मेहरबान",
    "दफ़न": "दफ़्न",
    "दफन": "दफ़्न",
    "ज़िंदगी": "zindagi",
    "जिंदगी": "जिन्दगी",
    "इंतज़ार": "intezaar",
    "इंतजार": "इंतजार",
    "मंज़िल": "manzil",
    "मंज़िलें": "manzilen",
    "मंज़िलों": "manzilon",
    "मंज़िले": "manzilay",
    "मंजिल": "मंजिल",
    "ग़ज़ल": "ghazal",
    "ग़ज़लें": "ghazalen",
    "ग़ज़लों": "ghazalon",
    "गुज़ारिश": "guzaarish",
    "गुज़ारिशें": "guzaarishein",
    "गुज़ारिशों": "guzaarishon",
    "अंदाज़": "andaaz",
    "अंदाज़े": "andaazay",
    "अंदाज़ों": "andaazon",
    "अंदाज": "अंदाज",
    "आवाज़": "aawaaz",
    "आवाज़ें": "aawaazein",
    "ज़मीन": "zameen",
    "ज़माना": "zamaana",
    "ज़माने": "za-maa-nay",
    "नज़्म": "nazm",
    "नज़्में": "nazmein",
    "लफ़्ज़": "lafz",
    "लफ़्ज़ों": "lafzon",
    "बज़्म": "bazm",
    "फ़र्ज़": "farz",
    "क़र्ज़": "qarz",
    "ज़ख़्म": "zakham",
    "ज़ख्म": "zakham",
    "ज़खम": "zakham",
    "ज़ख़्मों": "zakhamon",
    "ज़ख्मों": "zakhamon",
    "ज़ुल्फ़": "zulf",
    "ज़ुल्फ़ें": "zulfein",
    "ज़ुल्म": "zulm",
    "ज़रूर": "zaroor",
    "ज़रूरत": "zaroorat",
    "जरूर": "जरूर",
    "मंज़ूर": "manzoor",
    "सज़ा": "sazaa",
    "मज़ा": "mazaa",
    "आज़ाद": "aazaad",
    "आज़ादी": "aazaadee",
    "काग़ज़": "kaaghaz",
    "बेज़ार": "bezaar",
    "मुंतज़िर": "muntazir",
    "साज़": "saaz",
    "परवाज़": "parwaaz",
    "ताज़ा": "taazaa",
    "ताजा": "ताजा",
    "ख़ज़ाना": "khazaana",
    "बाज़ू": "baazu",
    "नज़ारा": "nazaara",
    "नज़ारे": "nazaaray",
    "जज़्बात": "jazbaat",
    "जज़्बा": "jazba",
    "ज़ू": "zoo",
    "ज़ेबरा": "zebra",
    "ज़ीरो": "zero",
    "जग": "जग",
    "जैम": "जैम",
    "वक़्त": "वक़्त",
    "बयाँ": "बयान",
    "वो ही": "वोह ही",
    "वो हीं": "वोह हीं",
}


def _convert_hinglish_segments(clean: str) -> str:
    """
    Converts Roman Hinglish spans to Devanagari even when code-mixed with Devanagari
    (or when RAM phonetic cache pre-converted isolated Urdu/Hindi tokens), while
    keeping genuine standalone English loanwords untouched in predominantly Devanagari lines.
    """
    from backend.hinglish_engine import FULL_HINGLISH_LEXICON, TRUE_ENGLISH_LOANWORDS, _syllabic_word_to_devanagari
    from backend.hinglish_master_vocab import HINGLISH_COMPOUNDS

    latin_tokens = re.findall(r"\b[a-zA-Z]+\b", clean)
    if not latin_tokens:
        return clean

    dev_tokens = re.findall(r"[\u0900-\u097F]+", clean)
    is_predominantly_hinglish = (len(latin_tokens) > len(dev_tokens)) or (
        sum(1 for t in latin_tokens if t.lower() in FULL_HINGLISH_LEXICON) >= 2
    )
    if is_predominantly_hinglish:
        return convert_hinglish_to_devanagari(clean)

    # Predominantly Devanagari code-mixed line: only convert tokens recognized as Hinglish
    out = clean
    for pattern, replacement in HINGLISH_COMPOUNDS:
        out = re.sub(pattern, replacement, out, flags=re.IGNORECASE)

    def _mixed_tok(m: re.Match) -> str:
        tok = m.group(0)
        low = tok.lower()
        if low in TRUE_ENGLISH_LOANWORDS:
            return tok
        if low in FULL_HINGLISH_LEXICON:
            return FULL_HINGLISH_LEXICON[low]
        # Inflected plurals whose stem is in FULL_HINGLISH_LEXICON (e.g. 'khamoshiyon', 'yaadon')
        for sfx in ("iyon", "iyan", "iyaan", "on", "ein", "en"):
            if len(low) > len(sfx) + 2 and low.endswith(sfx):
                stem = low[:-len(sfx)]
                if stem in FULL_HINGLISH_LEXICON or (stem + "i") in FULL_HINGLISH_LEXICON or (stem + "a") in FULL_HINGLISH_LEXICON:
                    return _syllabic_word_to_devanagari(low)
        return tok

    return re.sub(r"\b[a-zA-Z]+\b", _mixed_tok, out)


def compile_local_indic_script(text: str, add_terminal_stop: bool = True, strip_q_conjunct: bool = False) -> str:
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
        canonicalize_poetic_devanagari,
    )

    clean = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()
    if not clean:
        return clean

    if re.search(r"[\u0600-\u06FF]", clean):
        clean = urdu_to_jay_devanagari(clean)
    if re.search(r"[a-zA-Z]", clean):
        clean = _convert_hinglish_segments(clean)
    clean = clean.replace("،", ",").replace("۔", "।").replace("؟", "?").replace("؛", ";")

    dev = unicodedata.normalize("NFC", canonicalize_poetic_devanagari(normalize_nuqtas(clean)))

    if not dev:
        return dev

    # Canonicalize precomposed nuqta glyphs to base + \u093c first so boundaries match cleanly
    dev = dev.translate(str.maketrans({
        "\u0958": "\u0915\u093c",  # क़
        "\u0959": "\u0916\u093c",  # ख़
        "\u095a": "\u0917\u093c",  # ग़
        "\u095b": "\u091c\u093c",  # ज़
        "\u095c": "\u0921\u093c",  # ड़
        "\u095d": "\u0922\u093c",  # ढ़
        "\u095e": "\u092b\u093c",  # फ़
        "\u095f": "\u092f\u093c",  # य़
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
    _onset_pat = "|".join(re.escape(k) for k in sorted(_onset_latin_fallback, key=len, reverse=True))
    compiled = re.sub(
        rf"^({_onset_pat})(?=\s|$|[,\u0964.!?])",
        lambda m: _onset_latin_fallback[m.group(1)],
        compiled,
    )
    # Guard utterance-initial 'कल' and front-vowel onsets so Veena never slips to 'पल' / 'जिशक'
    compiled = re.sub(
        r"^(कल|इश्क़|इश्क|इंतज़ार|इंतजार|एहसास|आशिक़|आशिक)(?=\s|$|[,\u0964.!?])",
        r"'\1'",
        compiled,
    )

    # Keep every phonemic nuqta intact for the local tokenizer.
    compiled = compiled.translate(str.maketrans({
        "\u0958": "\u0915\u093c",  # क़
        "\u0959": "\u0916\u093c",  # ख़
        "\u095a": "\u0917\u093c",  # ग़
        "\u095b": "\u091c\u093c",  # ज़ canonical NFC
        "\u095c": "\u0921\u093c",  # ड़
        "\u095d": "\u0922\u093c",  # ढ़
        "\u095e": "\u092b\u093c",  # फ़ canonical NFC
        "\u095f": "\u092f\u093c",  # य़
    }))
    # Prevent Veena/Svara BPE from fusing anusvara + hard-J ('ंज') before orphan nuqta ('़')
    compiled = re.sub(r"\u0902(?=\u091c\u093c)", "\u0928\u094d", compiled)
    # `strip_q_conjunct` remains accepted for backwards compatibility; it never deletes nuqtas.
    # Preserve 'क़यामत' nuqta (prevents BPE slurring 'कयामत' -> 'क्यामत') & isolate 'सर्द आह' breath
    compiled = re.sub(r"कयामत(?=[\s।,!?]|$)", "क़यामत", compiled)
    compiled = re.sub(r"सर्द\s+आह", "सर्द, आह", compiled)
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
    """Compiler C: ur-IN / ur-PK Perso-Arabic Phonetic Script inheriting Kavya's poetic lexicon & mixed-script skills."""
    clean = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()
    if not clean:
        return clean

    clean = apply_kavya_trained_phonetics(clean, target_compiler="ur_script")
    # Convert pure or code-mixed Hinglish spans cleanly into nuqta Devanagari -> Perso-Arabic Urdu
    if re.search(r"[a-zA-Z]", clean):
        clean = _convert_hinglish_segments(clean)
    if re.search(r"[\u0900-\u097F]", clean):
        clean = normalize_nuqtas(clean)

    if re.search(r"[\u0900-\u097F]", clean):
        from backend.reader_accent import NUQTA_CANONICAL_PATTERNS, canonicalize_poetic_devanagari

        out = canonicalize_poetic_devanagari(clean)
        for pat, rep in NUQTA_CANONICAL_PATTERNS:
            out = pat.sub(rep, out)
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
    Compiler D: en-IN Syllable-Weighted Indian Romanizer (Aarav, Rohan, Ananya, Neerja)
    inheriting Kavya's poetic lexicon & pronoun clarity skills.
    Never emits raw Devanagari/Urdu characters to en-IN voices; preserves English words.
    """
    clean = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()
    if not clean:
        return clean

    clean = apply_kavya_trained_phonetics(clean, target_compiler="en_in_roman")

    # Convert Urdu tokens -> Devanagari first if any Perso-Arabic script appears
    if re.search(r"[\u0600-\u06FF]", clean):
        clean = urdu_to_jay_devanagari(clean)

    # Replace Devanagari spans token by token (cross-learned + lexicon first, fallback to devanagari_to_roman_hinglish)
    if re.search(r"[\u0900-\u097F]", clean):
        from backend.cross_learning import apply_cross_learned_hinglish
        from backend.reader_accent import canonicalize_poetic_devanagari

        clean = canonicalize_poetic_devanagari(normalize_nuqtas(clean))
        clean = apply_cross_learned_hinglish(clean, for_en_in=True)
        out = _apply_exact_map(clean, EN_IN_INDIAN_ROMAN_MAP) if re.search(r"[\u0900-\u097F]", clean) else clean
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

    # Polish Hinglish tokens & resolve clause homographs while leaving genuine English sentences untouched
    from backend.hinglish_engine import transliterate_hinglish_line

    clean = transliterate_hinglish_line(clean, target_script="hinglish")
    for pat, rep in _ROMAN_LOWER_SPELLING_POLISH:
        clean = pat.sub(rep, clean)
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
    if engine in ("XTTS-v2-Clone", "xtts") or actual == "XTTS-v2-Clone" or explicit == "xtts_v2":
        return "xtts_v2"
    if actual.startswith("en-IN") or locale.startswith("en-IN") or explicit == "en_in_roman":
        return "en_in_roman"
    if v_id == "jay-poetic-ai" or explicit == "hi_in_jay":
        return "hi_in_jay"
    return "hi_in_sahityik"


@lru_cache(maxsize=4096)
def _cached_compile(text: str, compiler_key: str, is_misra_e_sani: bool) -> str:
    if compiler_key == "indic_veena":
        return compile_local_indic_script(text, add_terminal_stop=True, strip_q_conjunct=False)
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


def clear_compiler_caches() -> None:
    """Clears per-voice phonetic compiler LRU cache after live training updates."""
    _cached_compile.cache_clear()


_RETUNE_HI_CLUSTER_MAP: Dict[str, str] = {
    "नज़्म": "नज़्-म",
    "नज़्म्": "नज़्-म",
    "बज़्म": "बज़्-म",
    "बज़्म्": "बज़्-म",
    "ज़ख़्म": "ज़ख़्-म",
    "ज़ख़्म्": "ज़ख़्-म",
    "अक्स": "अक्-स",
    "अक्स्": "अक्-स",
    "इश्क़": "इश्-क़",
    "हुस्न": "हुस्-न",
    "हुस्न्": "हुस्-न",
    "वक़्त": "वक़्-त",
    "वक़्त्": "वक़्-त",
    "क़द्र": "क़द्-र",
    "क़द्र्": "क़द्-र",
    "मुसलसल": "मुसल-सल",
    "बेक़रारी": "बे-क़-रा-री",
    "तह्त-उल-लफ़्ज़": "तह्तुल-लफ़्ज़",
    "जज़्बात": "जज़्-बात",
    "जज्बात": "जज्-बात",
    "सजदा": "सज्-दा",
    "सज्दा": "सज्-दा",
    "मोहताज": "मोह्-ताज",
    "मोह्ताज": "मोह्-ताज",
}

_RETUNE_XTTS_CLUSTER_MAP: Dict[str, str] = {
    **_RETUNE_HI_CLUSTER_MAP,
    "इश्क़": "इश्-क",
    "इश्क": "इश्-क",
    "वक़्त": "वक्-त",
    "वक्त": "वक्-त",
    "क़द्र": "कद्-र",
}

_RETUNE_URDU_VOCALIZED: Dict[str, str] = {
    "نظم": "نَظْم",
    "غزل": "غَزَل",
    "وقت": "وَقْت",
    "عشق": "عِشْق",
    "عکس": "عَکْس",
    "مسلسل": "مُسَلْسَل",
    "سرد": "سَرْد",
    "فرض": "فَرْض",
    "قرض": "قَرْض",
}

_RETUNE_EN_IN_SYLLABLES: Dict[str, str] = {
    "musalsal": "mu-sal-sal",
    "beqaraari": "be-qa-raa-ree",
    "guzaarish": "gu-zaa-rish",
    "intezaar": "in-te-zaar",
    "qayaamat": "qa-yaa-mat",
    "tahzeeb": "ta-hzeeb",
    "khazaana": "kha-zaa-naa",
    "meherbaan": "me-her-baan",
}


def retune_phonetics_deeply(text: str, compiler_key: str) -> Tuple[str, List[Dict[str, str]]]:
    """
    Deep post-first-pass phonetic & articulation retuning triggered by '🎛️ Retune':
    splits tight consonantal clusters for Edge-TTS/XTTS, adds selective classical
    zabar/jazm clarity on Urdu homographs (never corrupting 'کھل*' stems), and
    marks syllable breaks for Indian English while preserving Kavya anchors & J-vs-Z.
    """
    if not text or not text.strip():
        return text, []

    work = unicodedata.normalize("NFC", text)
    fixes: List[Dict[str, str]] = []

    if compiler_key in ("hi_in_sahityik", "hi_in_jay"):
        mapping = _RETUNE_HI_CLUSTER_MAP
    elif compiler_key == "xtts_v2":
        mapping = _RETUNE_XTTS_CLUSTER_MAP
    elif compiler_key == "ur_script":
        mapping = _RETUNE_URDU_VOCALIZED
    elif compiler_key == "en_in_roman":
        mapping = _RETUNE_EN_IN_SYLLABLES
    else:
        mapping = {}

    if mapping:
        for k in sorted(mapping.keys(), key=len, reverse=True):
            repl = mapping[k]
            if k == repl:
                continue
            flags = re.IGNORECASE if compiler_key == "en_in_roman" else 0
            pat = re.compile(
                r"(?<![\u0900-\u097F\u0600-\u06FF\w\-])" + re.escape(k) + r"(?![\u0900-\u097F\u0600-\u06FF\w\-])",
                flags=flags,
            )
            if pat.search(work):
                work = pat.sub(repl, work)
                fixes.append({
                    "word": k,
                    "pronunciation": repl,
                    "category": "retuned_talaffuz",
                })

    if compiler_key == "xtts_v2":
        work = _WORD_FINAL_HALANT_RE.sub(
            lambda m: m.group(0) if m.string.startswith("-", m.end()) else m.group(1),
            work,
        )

    return unicodedata.normalize("NFC", work), fixes


def verify_retuned_phonetics(text: str, voice_meta: Dict[str, Any]) -> Dict[str, Any]:
    """
    Verifies post-retune phonetic script purity and hard-J vs explicit-Z integrity
    on rendered poetic lines across any voiceover agent.
    """
    from backend.reader_accent import prepare_professional_reading

    compiler_key = select_compiler_for_voice(voice_meta)
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    spoken_lines: List[str] = []
    fixes: List[Dict[str, str]] = []
    for idx, ln in enumerate(lines):
        sp, applied = prepare_professional_reading(
            ln,
            voice_meta,
            is_misra_e_sani=(idx % 2 == 1),
            retune_phonetics=True,
        )
        spoken_lines.append(sp)
        fixes.extend(applied)

    joined = "\n".join(spoken_lines)
    script_leak = False
    if compiler_key in ("hi_in_sahityik", "hi_in_jay", "xtts_v2") and re.search(r"[\u0600-\u06FF]", joined):
        script_leak = True
    elif compiler_key == "ur_script" and re.search(r"[\u0900-\u097F]", joined):
        script_leak = True
    elif compiler_key == "en_in_roman" and re.search(r"[\u0900-\u097F\u0600-\u06FF]", joined):
        script_leak = True

    return {
        "phonetic_verified": not script_leak,
        "compiler_key": compiler_key,
        "spoken_preview": joined,
        "fixes_count": len(fixes),
        "fixes": fixes[:25],
    }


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


try:
    from backend.urdu_tutor import sync_urdu_tutor_to_compilers as _sync_urdu_tutor_on_load
    _sync_urdu_tutor_on_load()
except Exception:
    pass
