"""
Mehfil Voice Studio - Professional Hindi, Urdu & Hinglish Reader Engine
======================================================================
Unified, engine-aware script-to-phoneme & broadcast cadence engine
(`prepare_professional_reading`) that runs silently on the internal spoken buffer
(< 2ms via pre-compiled patterns & RAM phonetic cache, never mutating visible text).

Replaces artificial formant-warping / EQ accent fakery with authentic:
1. Exact Native Script-to-Engine Routing:
   - Hindi Neural (hi-IN-*, mr-IN-*, Jay, Edge-backed Dhruv) -> NFC nuqta-exact Devanagari
   - Urdu Neural (ur-IN-*, ur-PK-*) -> Perso-Arabic Nastaliq with fluent izafat glides
   - Hinglish (en-IN-*) -> Calibrated Indian-phonetic Roman spellings
   - XTTS-v2 (Local Clones) -> Halant-free smooth Devanagari + calibrated decode params
2. Broadcast Talaffuz (Nuqtas, North Indian schwa deletion, crisp nasalization, izafat flow)
3. Poetic Breath Phrasing & Clean Misra Closure
"""

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from backend.hinglish_master_vocab import convert_hinglish_to_devanagari
from backend.processor import (
    devanagari_to_roman_hinglish,
    devanagari_to_urdu_script,
    is_latin_or_hinglish,
    normalize_nuqtas,
    transliterate_to_devanagari,
)

# Decoding profile tuned for crystal articulation on local XTTS-v2 runtimes
XTTS_DECODE_CONFIG: Dict[str, Any] = {
    "language": "hi",
    "temperature": 0.55,
    "top_k": 40,
    "top_p": 0.80,
    "repetition_penalty": 5.0,
    "enable_text_splitting": False,
}

# Arabic-to-Urdu web glyph normalization map
_ARABIC_TO_URDU_GLYPHS: Tuple[Tuple[str, str], ...] = (
    ("ك", "ک"),
    ("ي", "ی"),
    ("ى", "ی"),
    ("ه", "ہ"),
    ("ة", "ہ"),
    ("أ", "ا"),
    ("إ", "ا"),
    ("آٰ", "آ"),
    ("\u0640", ""),  # Arabic tatweel
)

# Authentic Urdu/Hindi loanwords requiring exact Devanagari nuqtas (ज़, ख़, ग़, क़, फ़)
# All patterns use Unicode-aware Indic boundaries (never \b) and match partial-nuqta inputs.
_DEVANAGARI_BOUNDARY_PREFIX = r"(?<![\u0900-\u097F\u0600-\u06FF\w])"
_DEVANAGARI_BOUNDARY_SUFFIX = r"(?![\u0900-\u097F\u0600-\u06FF\w])"


def _d_word(pat: str, repl: str) -> Tuple[re.Pattern, str]:
    return (
        re.compile(f"{_DEVANAGARI_BOUNDARY_PREFIX}(?:{pat}){_DEVANAGARI_BOUNDARY_SUFFIX}"),
        repl,
    )


NUQTA_CANONICAL_PATTERNS: List[Tuple[re.Pattern, str]] = [
    _d_word("खामोशी", "ख़ामोशी"),
    _d_word("खामोश", "ख़ामोश"),
    _d_word("ख्वाब", "ख़्वाब"),
    _d_word("ख्वाबों", "ख़्वाबों"),
    _d_word("ख्वाहिश|ख़्वाहिश|ख्वाहिश", "ख़्वाहिश"),
    _d_word("ख्वाहिशें|ख़्वाहिशें", "ख़्वाहिशें"),
    _d_word("ख्याल|खयाल", "ख़याल"),
    _d_word("ख्यालों|खयालों", "ख़यालों"),
    _d_word("खुद", "ख़ुद"),
    _d_word("खुदी", "ख़ुदी"),
    _d_word("खुदा", "ख़ुदा"),
    _d_word("खुशी", "ख़ुशी"),
    _d_word("खूबसूरत", "ख़ूबसूरत"),
    _d_word("खूब", "ख़ूब"),
    _d_word("खबर", "ख़बर"),
    _d_word("खास", "ख़ास"),
    _d_word("खत", "ख़त"),
    _d_word("खता", "ख़ता"),
    _d_word("खाक", "ख़ाक"),
    _d_word("तल्ख", "तल्ख़"),
    _d_word("रुख", "रुख़"),
    _d_word("ग़ज़ल|गज़ल", "ग़ज़ल"),
    _d_word("ग़जल|गजल", "ग़जल"),
    _d_word("ग़ज़लें|गज़लें", "ग़ज़लें"),
    _d_word("ग़जलें|गजलें", "ग़जलें"),
    _d_word("गम", "ग़म"),
    _d_word("गमों", "ग़मों"),
    _d_word("गलत", "ग़लत"),
    _d_word("गुरूर", "ग़ुरूर"),
    _d_word("गैर", "ग़ैर"),
    _d_word("गरीब", "ग़रीब"),
    _d_word("गालिब", "ग़ालिब"),
    _d_word("ज़िन्दगी", "ज़िंदगी"),
    _d_word("दफन", "दफ़न"),
    _d_word("वक्त", "वक़्त"),
    _d_word("महफिल|महफ़िल", "महफ़िल"),
    _d_word("महफिलों|महफ़िलों", "महफ़िलों"),
    _d_word("अहसास|अह्सास", "एहसास"),
    _d_word("मुहताज|मोहताज", "मोहताज"),
    _d_word("जज़बात", "जज़्बात"),
    _d_word("जज़बा", "जज़्बा"),
    _d_word("लफ़्ज़|लफ\u093c्ज़|लफ्ज़", "लफ़्ज़"),
    _d_word("लफ्ज", "लफ़्ज"),
    _d_word("लफ्जों", "लफ़्जों"),
    _d_word("लफ्ज़ों|लफ़्ज़ों", "लफ़्ज़ों"),
    _d_word("अल्फाज़", "अल्फ़ाज़"),
    _d_word("अल्फाज", "अल्फ़ाज"),
    _d_word("ज़ुल्फ|ज़ुल्फ़", "ज़ुल्फ़"),
    _d_word("जुल्फ", "जुल्फ़"),
    _d_word("ज़ुल्फें|ज़ुल्फ़ें", "ज़ुल्फ़ें"),
    _d_word("जुल्फें", "जुल्फ़ें"),
    _d_word("ज़ख्म|ज़ख़्म", "ज़ख़्म"),
    _d_word("जख्म", "जख़्म"),
    _d_word("फुरसत", "फ़ुर्सत"),
    _d_word("फना", "फ़ना"),
    _d_word("फासले", "फ़ासले"),
    _d_word("फासला", "फ़ासला"),
    _d_word("फरेब", "फ़रेब"),
    _d_word("फलक", "फ़लक"),
    _d_word("फैसला", "फ़ैसला"),
    _d_word("बेवफा", "बेवफ़ा"),
    _d_word("बेवफाई", "बेवफ़ाई"),
    _d_word("वफा", "वफ़ा"),
    _d_word("फिक्र|फ़िक्र", "फ़िक्र"),
    _d_word("फर्ज़|फ़र्ज़", "फ़र्ज़"),
    _d_word("फर्ज", "फ़र्ज"),
    _d_word("क़र्ज़|कर्ज़", "क़र्ज़"),
    _d_word("कर्ज", "क़र्ज"),
    _d_word("हकीकत|हक़ीकत|हकीक़त", "हक़ीक़त"),
    _d_word("फज़ल|फज़्ल|फ़ज़्ल", "फ़ज़्ल"),
    _d_word("फजल|फज्ल", "फ़ज्ल"),
    _d_word("अफसोस", "अफ़सोस"),
    _d_word("काफिर", "काफ़िर"),
    _d_word("मुसाफिर", "मुसाफ़िर"),
    _d_word("सफर", "सफ़र"),
    _d_word("आफत", "आफ़त"),
    _d_word("तारीफ", "तारीफ़"),
    _d_word("तरफ", "तरफ़"),
    _d_word("साफ", "साफ़"),
    _d_word("माफ", "माफ़"),
    _d_word("शफक|शफ़क|शफक़", "शफ़क़"),
    _d_word("मुन्तज़िर", "मुंतज़िर"),
    _d_word("तकदीर", "तक़दीर"),
    _d_word("किस्मत", "क़िस्मत"),
    _d_word("करीब", "क़रीब"),
    _d_word("कदम", "क़दम"),
    _d_word("कसम", "क़सम"),
    _d_word("कयामत", "क़यामत"),
    _d_word("हक", "हक़"),
    _d_word("मौका", "मौक़ा"),
    _d_word("शौक", "शौक़"),
    _d_word("इश्क", "इश्क़"),
    _d_word("आशिक", "आशिक़"),
    _d_word("सिर्फ", "सिर्फ़"),
    _d_word("ज़ख्मों|ज़ख़्मों", "ज़ख़्मों"),
    _d_word("जख्मों", "जख़्मों"),
    _d_word("महफिलें|महफ़िलें", "महफ़िलें"),
    _d_word("काफी|काफ़ी", "काफ़ी"),
    _d_word("हिफाज़त", "हिफ़ाज़त"),
    _d_word("हिफाजत", "हिफ़ाजत"),
    _d_word("खौफ|ख़ौफ|खौफ़", "ख़ौफ़"),
    _d_word("खफा|ख़फा|खफ़ा", "ख़फ़ा"),
    _d_word("अफसाना|अफ़साना", "अफ़साना"),
    _d_word("कदर", "क़द्र"),
    _d_word("ज़ौक", "ज़ौक़"),
    _d_word("जौक", "जौक़"),
]

# Crisp Hindi/Urdu Nasalization Reinforcement
NASALIZATION_CANONICAL_PATTERNS: List[Tuple[re.Pattern, str]] = [
    _d_word("आंखे|आंखें|आँखे", "आँखें"),
    _d_word("आंखो|आंखों|आँखो", "आँखों"),
    _d_word("आंख|आँख", "आँख"),
    _d_word("सांसे|सांसें|साँसे", "साँसें"),
    _d_word("चांद", "चाँद"),
    _d_word("यादे", "यादें"),
    _d_word("बाते", "बातें"),
    _d_word("राते", "रातें"),
    _d_word("कहाँ|कहां|कहाॅ", "कहाँ"),
    _d_word("यहाँ|यहां", "यहाँ"),
    _d_word("वहाँ|वहां", "वहाँ"),
    _d_word("जहाँ|जहां", "जहाँ"),
    _d_word("क्यों|क्यो", "क्यों"),
    _d_word("नही", "नहीं"),
    _d_word("हूँ|हुँ", "हूँ"),
]

# Fluid Izafat Smoothing: eliminates robotic hyphen stops in Hindi poetic compounds
IZAFAT_SMOOTHING_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"दर्द[-–—]ए[-–—]दिल"), "दर्दे दिल"),
    (re.compile(r"शब[-–—]ए[-–—]ग़म"), "शबे ग़म"),
    (re.compile(r"महफ़िल[-–—]ए[-–—]शब"), "मेहफ़िले शब"),
    (re.compile(r"अंदाज़[-–—]ए[-–—]बयाँ"), "अंदाज़े बयाँ"),
    (re.compile(r"अंदाज़[-–—]ए[-–—]बयान"), "अंदाज़े बयान"),
    (re.compile(r"हुस्न[-–—]ए[-–—]जानाँ"), "हुस्ने जानाँ"),
    (re.compile(r"हुस्न[-–—]ए[-–—]बयाँ"), "हुस्ने बयाँ"),
    (re.compile(r"दीद[-–—]ए[-–—]यार"), "दीदे यार"),
    (re.compile(r"राज़[-–—]ए[-–—]दिल"), "राज़े दिल"),
    (re.compile(r"हाल[-–—]ए[-–—]दिल"), "हाले दिल"),
    (re.compile(r"ग़म[-–—]ए[-–—]हयात"), "ग़मे हयात"),
    (re.compile(r"दर्द[-–—]ए[-–—]जिगर"), "दर्दे जिगर"),
    (re.compile(r"दिल[-–—]ए[-–—]नादाँ"), "दिले नादाँ"),
    (re.compile(r"सू[-–—]ए[-–—]हरम"), "सूए हरम"),
    (re.compile(r"दौर[-–—]ए[-–—]ज़माँ"), "दौरे ज़माँ"),
    (re.compile(r"शाम[-–—]ए[-–—]ग़म"), "शामे ग़म"),
    (re.compile(r"याद[-–—]ए[-–—]माज़ी"), "यादे माज़ी"),
    (re.compile(r"रू[-–—]ए[-–—]यार"), "रूए यार"),
    (re.compile(r"रहम[-–—]ओ[-–—]करम|रह्मो[-–—]ओ[-–—]करम"), "रहमो करम"),
    (re.compile(r"दिल[-–—]ओ[-–—]जाँ"), "दिलो जाँ"),
    (re.compile(r"शाम[-–—]ओ[-–—]सहर"), "शामो सहर"),
    (re.compile(r"([\u0915-\u0939])ू\u0901[-–—]ए[-–—](\S+)"), r"\1ूने \2"),
    (re.compile(r"([\u0915-\u0939\u0958-\u095F\u093c])[-–—]ए[-–—](\S+)"), r"\1े \2"),
    (re.compile(r"([ािीुूेैोौ])[-–—]ए[-–—](\S+)"), r"\1-ए \2"),
]

# Edge-TTS Hindi Neural Natural Schwa-Deletion & Medial-ह Forms
# Suppresses unwanted 'अ' schwa retention in medial-ह clusters (e.g. मोह्ताज, एह्सास, मेह्मान)
# and final consonants (वक़्त्, नब्ज़्) while strictly preserving hard ज (/dʒ/) vs ज़ (/z/).
EDGE_HINDI_SCHWA_RULES: List[Tuple[re.Pattern, str]] = [
    _d_word("महफ़िल|मेहफ़िल", "मेहफ़िल"),
    _d_word("महफ़िलों|मेहफ़िलों", "मेहफ़िलों"),
    _d_word("महफ़िले|मेहफ़िले", "मेहफ़िले"),
    _d_word("मोहताज|मोह्ताज", "मोह्ताज"),
    _d_word("मोहताजी|मोह्ताजी", "मोह्ताजी"),
    _d_word("एहसास|अहसास|एह्सास", "एहसास"),
    _d_word("एहसासों|अहसासों|एह्सासों", "एहसासों"),
    _d_word("मेहमान|महमान|मेह्मान", "मेह्मान"),
    _d_word("मेहमानों|मेह्मानों", "मेह्मानों"),
    _d_word("रहमत|रेह्मत", "रेह्मत"),
    _d_word("सोहबत|सोह्बत", "सोह्बत"),
    _d_word("शहज़ादा|शेह्ज़ादा", "शेह्ज़ादा"),
    _d_word("शहजादा", "शेह्जादा"),
    _d_word("बेहतर|बेह्तर", "बेह्तर"),
    _d_word("तहज़ीब|तेह्ज़ीब", "तेह्ज़ीब"),
    _d_word("मेहरबान|मेह्रबान", "मेह्रबान"),
    _d_word("वक़्त|वक्त|वक़्त्", "वक़्त्"),
    _d_word("नब्ज़|नब्ज़्", "नब्ज़्"),
    _d_word("नब्ज", "नब्ज्"),
    _d_word("नज़र", "नज़र"),
    _d_word("दफ़न", "दफ़्न"),
    _d_word("अक्सर", "अक्सर्"),
    _d_word("हुस्न", "हुस्न्"),
    _d_word("अम्न", "अम्न्"),
    _d_word("क़द्र", "क़द्र्"),
]

# Generalized safe medial-ह coda schwa suppression for unseen Perso-Arabic loanwords
# ending in long vowel / consonant after a vowel+ह+consonant stem (strictly excluding native words).
_NATIVE_MEDIAL_H_KEEP = {
    "रोहन", "सोहन", "मोहन", "मोहना", "बहाना", "बहाने", "सुहाना", "सुहाने",
    "नहाना", "महान", "कहानी", "निहार", "सहार", "बहार", "जहाँ", "कहाँ", "यहाँ", "वहाँ",
}
_MEDIAL_H_SCHWA_RE = re.compile(
    r"(?<![\u0900-\u097F])([\u0915-\u0939\u093c][\u0947\u094b]ह)([\u0915-\u0939])([ािीुूेैोौ])([\u0915-\u0939\u093c]*)(?![\u0900-\u097F])"
)

# XTTS-v2 Smooth Spoken Hindi Spellings (no word-final halants, crisp medial-ह, gentle nuqtas)
XTTS_SPOKEN_RULES: List[Tuple[re.Pattern, str]] = [
    _d_word("महफ़िल", "मेहफिल"),
    _d_word("महफ़िले|मेहफ़िले", "मेहफिले"),
    _d_word("मोहताज|मोह्ताज", "मोह्ताज"),
    _d_word("मोहताजी|मोह्ताजी", "मोह्ताजी"),
    _d_word("एहसास|अहसास|एह्सास", "एहसास"),
    _d_word("एहसासों|एह्सासों", "एहसासों"),
    _d_word("मेहमान", "मेह्मान"),
    _d_word("रहमत", "रेह्मत"),
    _d_word("सोहबत", "सोह्बत"),
    _d_word("शहज़ादा", "शेह्ज़ादा"),
    _d_word("शहजादा", "शेह्जादा"),
    _d_word("नब्ज़", "नब्ज़"),
    _d_word("नब्ज", "नब्ज"),
    _d_word("नज़र", "नज़र"),
    _d_word("दफ़न|दफ़्न", "दफ्न"),
    _d_word("ज़िद", "ज़िद्द"),
    _d_word("ज़िंदगी", "ज़िन्दगी"),
    _d_word("इंतज़ार", "इंतिज़ार"),
    _d_word("वक़्त", "वक्त"),
    _d_word("बयाँ", "बयान"),
    _d_word("ख़्वाब", "ख्वाब"),
    _d_word("ख़ामोशी", "खामोशी"),
    _d_word("इश्क़", "इश्क"),
    _d_word("ग़ुरूर", "गुरूर"),
    _d_word("ग़ज़ल", "गज़ल"),
]

# Calibrated Indian-Phonetic Roman Spelling Map for Hinglish (en-IN-*) voices.
# Eliminates Westernized G2P pronunciation (par->purr, the->thay, ek->aik, zidd, raaz, khaamoshi).
HINGLISH_INDIAN_PHONETIC_MAP: Tuple[Tuple[str, str], ...] = (
    # English homographs & short Indian vowel traps
    ("par", "purr"),
    ("the", "thay"),
    ("to", "toh"),
    ("do", "doh"),
    ("is", "iss"),
    ("in", "inn"),
    ("us", "uss"),
    ("so", "soh"),
    ("go", "goh"),
    ("no", "noh"),
    ("me", "may"),
    ("he", "hee"),
    ("we", "vee"),
    ("se", "say"),
    ("ke", "kay"),
    ("pe", "pay"),
    ("ne", "nay"),
    ("ki", "kee"),
    ("ko", "koh"),
    ("ka", "kaa"),
    ("hi", "hee"),
    ("bhi", "bhee"),
    ("bhee", "bhee"),
    ("tha", "thaa"),
    ("thi", "thee"),
    ("thee", "thee"),
    ("ek", "aik"),
    ("ab", "ubb"),
    ("jab", "jubb"),
    ("kab", "kubb"),
    ("tab", "tubb"),
    ("sab", "subb"),
    ("lab", "lubb"),
    ("shab", "shubb"),
    ("rab", "rubb"),
    ("pal", "pahl"),
    ("kal", "kull"),
    ("dil", "dill"),
    ("bas", "buss"),
    ("har", "hurr"),
    ("kar", "kurr"),
    ("mar", "murr"),
    ("dar", "durr"),
    ("ghar", "ghurr"),
    ("magar", "maggarr"),
    ("jigar", "jigarr"),
    ("zigar", "zigarr"),
    ("nazar", "nazarr"),
    ("nazrein", "nazrain"),
    ("safar", "safarr"),
    ("asar", "asarr"),
    ("khabar", "khabarr"),
    ("log", "lohg"),
    ("roz", "roze"),
    ("khud", "khudd"),
    ("khuda", "khudaa"),
    ("zid", "zidd"),
    ("zidd", "zidd"),
    ("kitab", "kitaab"),
    ("kitaab", "kitaab"),
    ("khuli", "khulee"),
    ("khula", "khulaa"),
    ("khule", "khulay"),
    ("muskan", "muskaan"),
    ("muskaan", "muskaan"),
    ("peeche", "peechhay"),
    ("peechey", "peechhay"),
    ("piche", "peechhay"),
    ("raaz", "raaz"),
    ("baat", "baat"),
    ("raat", "raat"),
    ("saath", "saath"),
    ("haath", "haath"),
    ("paas", "paas"),
    ("khaas", "khaas"),
    ("mohtaj", "mohtaaj"),
    ("mohtaaj", "mohtaaj"),
    ("mohtaji", "mohtaajee"),
    ("mohtaaji", "mohtaajee"),
    ("ahsaas", "ehsaas"),
    ("ehsaas", "ehsaas"),
    ("ehsaason", "ehsaason"),
    ("nabz", "nabz"),
    ("raakh", "raakh"),
    ("chhor", "chhod"),
    ("chhod", "chhod"),
    ("phisal", "fisal"),
    ("fisal", "fisal"),
    ("mehman", "mehmaan"),
    ("mehmaan", "mehmaan"),
    ("rehmat", "rehmat"),
    ("sohbat", "sohbat"),
    ("shahzada", "shehzaada"),
    ("shehzada", "shehzaada"),
    ("jazbaat", "jazbaat"),
    ("dafan", "dafan"),
    ("rooh", "rooh"),
    ("mehfil", "mehfil"),
    ("khamoshi", "khaamoshi"),
    ("khaamoshi", "khaamoshi"),
    ("khamosh", "khaamosh"),
    ("khwab", "khwaab"),
    ("khwaab", "khwaab"),
    ("khayal", "khayaal"),
    ("zindagi", "zindagi"),
    ("intezaar", "intezaar"),
    ("intezar", "intezaar"),
    ("waqt", "waqt"),
    ("lafz", "lafz"),
    ("talkh", "talkh"),
    ("muntazir", "muntazir"),
    ("shafaq", "shafaq"),
    ("guroor", "guroor"),
    ("ghuroor", "ghuroor"),
    ("zaroor", "zaroor"),
    ("dastoor", "dastoor"),
    ("sukoon", "sukoon"),
    ("sukun", "sukoon"),
    ("dard", "dard"),
    ("gham", "gham"),
    ("ghazal", "ghazal"),
    ("wafa", "wafaa"),
    ("bewafa", "bewafaa"),
    ("afsos", "afsoss"),
    ("fikr", "fikr"),
    ("qadam", "qadam"),
    ("qismat", "qismat"),
    ("ishq", "ishq"),
    ("mohabbat", "mohabbat"),
    ("pyaar", "pyaar"),
    ("yaad", "yaad"),
    ("yaadein", "yaadain"),
    ("aankhein", "aankhain"),
    ("aansoo", "aansoo"),
    ("chaand", "chaand"),
    ("hain", "hain"),
    ("hai", "hai"),
    ("nahin", "naheen"),
    ("nahi", "naheen"),
    ("kuch", "kuchh"),
    ("kuchh", "kuchh"),
    ("kehne", "kehnay"),
    ("akele", "akelay"),
    ("rehna", "rehnaa"),
    ("rehta", "rehtaa"),
    ("apna", "apnaa"),
    ("apni", "apnee"),
    ("apne", "apnay"),
    ("mera", "meraa"),
    ("meri", "meree"),
    ("mere", "meray"),
    ("tera", "teraa"),
    ("teri", "teree"),
    ("tere", "teray"),
    ("kiska", "kiskaa"),
    ("kiski", "kiskee"),
    ("kiske", "kiskay"),
    ("itni", "itnee"),
    ("itna", "itnaa"),
    ("itne", "itnay"),
    ("si", "see"),
    ("sa", "saa"),
    ("aaj", "aaj"),
    ("yaar", "yaar"),
    ("lekin", "lekin"),
    ("hum", "hum"),
    ("tum", "tum"),
    ("woh", "woh"),
    ("wo", "woh"),
    ("jo", "joh"),
    ("yeh", "yeh"),
    ("ye", "yeh"),
    ("koi", "koee"),
    ("jaise", "jaisay"),
    ("kaise", "kaisay"),
    ("waise", "waisay"),
    ("yahan", "yahaan"),
    ("wahan", "wahaan"),
    ("kahan", "kahaan"),
    ("jahan", "jahaan"),
)

_HINGLISH_EN_IN_DICT: Dict[str, str] = dict(HINGLISH_INDIAN_PHONETIC_MAP)
_HINGLISH_EN_IN_REGEX = re.compile(
    r"(?<![a-zA-Z0-9_\u0900-\u097F\u0600-\u06FF])("
    + "|".join(sorted(_HINGLISH_EN_IN_DICT.keys(), key=len, reverse=True))
    + r")(?![a-zA-Z0-9_\u0900-\u097F\u0600-\u06FF])",
    re.IGNORECASE,
)

# Linguistic clause-pivot words for gentle internal breath commas on >= 7-word unbroken lines
_PIVOT_AFTER = {
    # Hindi
    "भी", "पर", "लेकिन", "मगर", "जब", "तो", "और", "है", "हैं",
    # Urdu
    "بھی", "پر", "لیکن", "مگر", "جب", "تو", "اور", "ہے", "ہیں",
    # Hinglish
    "bhi", "bhee", "par", "purr", "lekin", "magar", "jab", "jubb", "to", "toh", "aur", "hai", "hain",
}
# Case markers & pre-modifiers we must never place a pause immediately AFTER (e.g., never 'के, पीछे' or 'हर, लम्हा')
_BOUND_AFTER = {
    "के", "की", "का", "में", "से", "को", "पर", "ने", "तक", "बस", "एक", "इतनी", "इतना", "इतने", "हर", "कुछ", "कोई", "सब", "बहुत", "न", "ना",
    "کے", "کی", "کا", "میں", "سے", "کو", "پر", "نے", "تک", "بس", "ایک", "اتنی", "اتنا", "اتنے", "ہر", "کچھ", "کوئی", "سب", "بہت", "نہ",
    "ke", "kay", "ki", "kee", "ka", "kaa", "mein", "se", "say", "ko", "koh", "ne", "nay", "tak", "buss", "ek", "aik", "itni", "itnee", "itna", "itnaa", "itne", "itnay", "har", "hurr", "kuch", "kuchh"
}
# Enclitics, postpositions & auxiliaries we must never place a pause immediately BEFORE (e.g., never 'इतनी, सी')
_BOUND_BEFORE = {
    "के", "की", "का", "में", "से", "को", "पर", "ने", "तक", "सी", "सा", "से", "भी", "ही", "है", "हैं", "हूँ", "हो", "नहीं", "नही", "न", "मत", "था", "थी", "थे",
    "کے", "کی", "کا", "میں", "سے", "کو", "پر", "نے", "تک", "سی", "سا", "سے", "بھی", "ہی", "ہے", "ہیں", "ہوں", "ہو", "نہیں", "نہ", "مت", "تھا", "تھی", "تھے",
    "ke", "kay", "ki", "kee", "ka", "kaa", "mein", "se", "say", "ko", "koh", "ne", "nay", "tak", "si", "see", "sa", "saa", "bhi", "bhee", "hi", "hee", "hai", "hain", "hoon", "hun", "hu", "ho", "nahi", "nahin", "naheen", "na", "naa", "mat", "tha", "thaa", "thi", "thee", "the", "thay",
}


def apply_hindi_broadcast_talaffuz(text: str, for_xtts: bool = False) -> str:
    """Applies Devanagari nuqta precision, fluid izafats, nasalization, and engine-tuned schwa handling."""
    if not text:
        return text

    norm = normalize_nuqtas(text)

    for pat, repl in IZAFAT_SMOOTHING_PATTERNS:
        norm = pat.sub(repl, norm)

    for pat, repl in NUQTA_CANONICAL_PATTERNS:
        norm = pat.sub(repl, norm)

    for pat, repl in NASALIZATION_CANONICAL_PATTERNS:
        norm = pat.sub(repl, norm)

    rules = XTTS_SPOKEN_RULES if for_xtts else EDGE_HINDI_SCHWA_RULES
    for pat, repl in rules:
        norm = pat.sub(repl, norm)

    if not for_xtts:
        def _suppress_medial_h(m: re.Match) -> str:
            whole = m.group(0)
            if whole in _NATIVE_MEDIAL_H_KEEP:
                return whole
            return f"{m.group(1)}\u094d{m.group(2)}{m.group(3)}{m.group(4)}"
        norm = _MEDIAL_H_SCHWA_RE.sub(_suppress_medial_h, norm)

    if for_xtts:
        norm = re.sub(r"्(?=[\s।,!?।\.\-]|$)", "", norm)
        norm = re.sub(r"्$", "", norm)

    return unicodedata.normalize("NFC", norm)


def normalize_urdu_for_neural(text: str) -> str:
    """
    Normalizes pasted Arabic glyphs to native Urdu, smooths izafat zer into natural 'ے',
    and strips unstable short vowel diacritics so Azure/Edge Urdu voices glide cleanly.
    """
    if not text:
        return text

    norm = unicodedata.normalize("NFC", text)
    for src_ch, dst_ch in _ARABIC_TO_URDU_GLYPHS:
        norm = norm.replace(src_ch, dst_ch)

    urdu_chars = len(re.findall(r"[\u0600-\u06FF]", norm))
    other_chars = len(re.findall(r"[\u0900-\u097FA-Za-z0-9]", norm))
    if urdu_chars > 0 and other_chars == 0:
        urdu_text = norm
    else:
        if is_latin_or_hinglish(norm):
            norm = transliterate_to_devanagari(norm)
        urdu_text = devanagari_to_urdu_script(norm)

    urdu_text = re.sub(r"([اویہ])\u0650(?=\s+[\u0600-\u06FF])", r"\1 ئے", urdu_text)
    urdu_text = re.sub(r"([\u0620-\u064A\u0679-\u06D2])\u0650(?=\s+[\u0600-\u06FF])", r"\1ے", urdu_text)
    return re.sub(r"[\u064b-\u064d\u064f-\u065f]", "", urdu_text)


def calibrate_hinglish_for_indian_english(text: str) -> str:
    """
    Bridges Devanagari/Urdu -> Latin Hinglish if needed and calibrates ambiguous tokens
    with Indian-phonetic vowel anchors so en-IN voices never adopt a stiff Western accent.
    """
    if not text:
        return text

    if re.search(r"[\u0600-\u06FF]", text):
        from backend.jay_scripts import urdu_to_jay_devanagari
        text = urdu_to_jay_devanagari(text)

    if re.search(r"[\u0900-\u097F]", text):
        text = devanagari_to_roman_hinglish(text)

    expanded = re.sub(r"([a-zA-Z])-e-([a-zA-Z])", r"\1 ay \2", text, flags=re.IGNORECASE)
    return _HINGLISH_EN_IN_REGEX.sub(
        lambda m: _HINGLISH_EN_IN_DICT.get(m.group(1).lower(), m.group(1)),
        expanded,
    )


def apply_breath_phrasing_and_closure(
    line: str,
    script_type: str = "hindi",
    is_misra_e_sani: bool = False,
    insert_breath_comma: bool = True,
) -> str:
    """
    On long unbroken lines (>= 9 words, no internal comma/pause mark), inserts a single
    breath comma at a safe clause pivot without breaking postpositions (e.g., 'के पीछे'),
    and guarantees a clean terminal cadence mark (। / ۔ / . / ?) so ending consonants never clip.
    """
    s = re.sub(r"\s+", " ", (line or "").strip())
    if not s:
        return s

    has_internal_pause = bool(re.search(r"[,;—–…،:]|\.{2,}", s))
    words = s.split(" ")
    if insert_breath_comma and not has_internal_pause and len(words) >= 9:
        mid_lo = 2
        mid_hi = len(words) - 1
        split_idx = None

        # Prefer natural clause-pivot particle away from bound postpositional phrases
        for idx in range(mid_lo, mid_hi):
            w_clean = words[idx].strip("।.,!?؟،…").lower()
            next_clean = words[idx + 1].strip("।.,!?؟،…").lower()
            if w_clean in _PIVOT_AFTER and next_clean not in _BOUND_BEFORE:
                split_idx = idx
                break

        # Fallback: only insert an unpivoted midpoint pause on extra-long unbroken lines (>= 12 words)
        if split_idx is None and len(words) >= 12:
            cand = len(words) // 2
            for shift in (0, -1, 1, -2, 2, -3, 3):
                pos = cand + shift
                if mid_lo <= pos < mid_hi:
                    cur_clean = words[pos].strip("।.,!?؟،…").lower()
                    nxt_clean = words[pos + 1].strip("।.,!?؟،…").lower()
                    if cur_clean not in _BOUND_AFTER and nxt_clean not in _BOUND_BEFORE:
                        split_idx = pos
                        break

        if split_idx is not None and not re.search(r"[,،]$", words[split_idx]):
            comma = "،" if script_type == "urdu" else ","
            words[split_idx] = words[split_idx] + comma
            s = " ".join(words)

    # Ensure terminal cadence closure (including Urdu '۔') so closing consonants never clip or double
    if not re.search(r"[।\u06D4\.\?!؟…]$", s):
        s = re.sub(r"[,،;:\-–—]+$", "", s).strip()
        if script_type == "urdu":
            s = f"{s}۔"
        elif script_type == "hinglish":
            s = f"{s}."
        else:
            s = f"{s}।"

    return s


def prepare_professional_reading(
    text: str,
    voice_meta: Dict[str, Any],
    is_misra_e_sani: bool = False,
    protected_terms: Optional[List[str]] = None,
) -> Tuple[str, List[Dict[str, str]]]:
    """
    Master Professional Hindi/Urdu/Hinglish Reader Engine (< 2ms RAM latency).
    Routes each voice agent through its dedicated Phonetic Compiler in
    backend.phonetic_trainer (A: XTTS-v2, B: hi-IN, C: ur-IN/PK, D: en-IN),
    applies broadcast talaffuz, lehja rules, and breath phrasing without
    mutating the visible UI text.
    """
    if not text or not text.strip():
        return text, []

    from backend.phonetic_background import apply_zero_latency_phonetics
    from backend.phonetic_trainer import compile_phonetics_for_model, select_compiler_for_voice
    from backend.universal_phonetics import apply_universal_word_fixes

    compiler_key = select_compiler_for_voice(voice_meta)
    allow_dev_shields = compiler_key not in ("en_in_roman", "ur_script")

    def _term_compatible_for_compiler(term_val: str) -> bool:
        if compiler_key == "ur_script":
            return bool(re.search(r"[\u0600-\u06FF]", term_val))
        if compiler_key == "en_in_roman":
            return bool(re.search(r"[A-Za-z]", term_val)) and not re.search(r"[\u0900-\u097F\u0600-\u06FF]", term_val)
        return bool(re.search(r"[\u0900-\u097F]", term_val))

    # Shield explicit user-taught / syllable-break terms BEFORE RAM/compiler rewrites (respecting voice script)
    shields: List[Tuple[str, str]] = []
    work_text = unicodedata.normalize("NFC", text)
    if protected_terms:
        uniq_terms = sorted(
            {unicodedata.normalize("NFC", str(t).strip()) for t in protected_terms if str(t or "").strip()},
            key=len,
            reverse=True,
        )
        for term in uniq_terms:
            if not _term_compatible_for_compiler(term):
                continue
            token_re = re.compile(
                r"(?<![\u0900-\u097F\u0600-\u06FF\w])" + re.escape(term) + r"(?![\u0900-\u097F\u0600-\u06FF\w])"
            )
            if token_re.search(work_text):
                placeholder = f"\uE0FF{chr(0xE100 + len(shields))}\uE0FE"
                shields.append((placeholder, term))
                work_text = token_re.sub(lambda _m, ph=placeholder: ph, work_text)

    ram_line, ram_phonetics, _ = apply_zero_latency_phonetics(work_text, voice_meta)
    fixed_line, user_phonetics = apply_universal_word_fixes(ram_line)
    applied_phonetics = list(ram_phonetics) + list(user_phonetics)

    # Also shield any newly injected user_phonetics Devanagari forms from compiler overwrites
    if allow_dev_shields and user_phonetics:
        for uf in user_phonetics:
            u_pron = unicodedata.normalize("NFC", str(uf.get("pronunciation") or "").strip())
            if u_pron and re.search(r"[\u0900-\u097F]", u_pron):
                token_re = re.compile(r"(?<![\u0900-\u097F\w])" + re.escape(u_pron) + r"(?![\u0900-\u097F\w])")
                if token_re.search(fixed_line):
                    placeholder = f"\uE0FF{chr(0xE100 + len(shields))}\uE0FE"
                    shields.append((placeholder, u_pron))
                    fixed_line = token_re.sub(lambda _m, ph=placeholder: ph, fixed_line)

    if compiler_key == "en_in_roman":
        script_type = "hinglish"
        spoken, _ = compile_phonetics_for_model(fixed_line, voice_meta, is_misra_e_sani=is_misra_e_sani)
        spoken = re.sub(r"([a-zA-Z])-e-([a-zA-Z])", r"\1 ay \2", spoken, flags=re.IGNORECASE)
    elif compiler_key == "ur_script":
        script_type = "urdu"
        spoken, _ = compile_phonetics_for_model(fixed_line, voice_meta, is_misra_e_sani=is_misra_e_sani)
        spoken = normalize_urdu_for_neural(spoken)
    elif compiler_key in ("indic_veena", "indic_svara"):
        script_type = "hindi"
        spoken, _ = compile_phonetics_for_model(fixed_line, voice_meta, is_misra_e_sani=is_misra_e_sani)
        if compiler_key == "indic_veena":
            spoken = spoken.replace("\u0958\u094d", "\u0915\u094d").replace("\u0915\u093c\u094d", "\u0915\u094d")
    elif compiler_key == "xtts_v2":
        script_type = "hindi"
        hindi_buf, _ = compile_phonetics_for_model(fixed_line, voice_meta, effective_engine="XTTS-v2-Clone", is_misra_e_sani=is_misra_e_sani)
        spoken = apply_hindi_broadcast_talaffuz(hindi_buf, for_xtts=True)
    elif compiler_key == "hi_in_jay":
        script_type = "hindi"
        hindi_buf, _ = compile_phonetics_for_model(fixed_line, {"id": "hi-IN-MadhurNeural"}, is_misra_e_sani=is_misra_e_sani)
        hindi_buf = apply_hindi_broadcast_talaffuz(hindi_buf, for_xtts=False)
        spoken, _ = compile_phonetics_for_model(hindi_buf, voice_meta, is_misra_e_sani=is_misra_e_sani)
    else:
        script_type = "hindi"
        hindi_buf, _ = compile_phonetics_for_model(fixed_line, voice_meta, is_misra_e_sani=is_misra_e_sani)
        spoken = apply_hindi_broadcast_talaffuz(hindi_buf, for_xtts=False)

    # Restore shielded taught pronunciations / syllable-break tokens verbatim
    for placeholder, orig_term in shields:
        spoken = spoken.replace(placeholder, orig_term)

    spoken = apply_breath_phrasing_and_closure(
        spoken,
        script_type=script_type,
        is_misra_e_sani=is_misra_e_sani,
        insert_breath_comma=(compiler_key not in ("xtts_v2", "indic_veena", "indic_svara")),
    )
    return unicodedata.normalize("NFC", spoken), applied_phonetics
