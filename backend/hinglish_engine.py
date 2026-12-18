"""
Mehfil Voice Studio - 4-Tier Context-Aware Hinglish -> Hindi / Urdu Engine
==========================================================================
Tier 1: Clause-level Hinglish vs. true English classifier (resolves English homographs
        such as main, to, hum, he, me, par, the, man, din, pal, is, in, us, do, so).
Tier 2: 2,500+ entry poetic & conversational Hinglish -> nuqta-exact Devanagari / Urdu
        lexicon built from curated core stems + systematic verb/noun inflection builder.
Tier 3: Zero-leak longest-match syllabic transliterator + contextual retroflexion for any
        unseen Hindi/Urdu Roman token (guarantees zero unintended Roman leaks).
Tier 4: Persistent disk (`data/hinglish_cache.json`) + RAM LRU line cache (`< 1ms` warm).
"""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.config import BASE_DIR, DATA_DIR
from backend.hinglish_master_vocab import HINGLISH_COMPOUNDS, MASTER_HINGLISH_VOCAB
from backend.processor import (
    D2R_WORD_DICT,
    devanagari_to_roman_hinglish,
    devanagari_to_urdu_script,
    normalize_nuqtas,
)

HINGLISH_CACHE_FILE = DATA_DIR / "hinglish_cache.json"
JAY_MEMORY_FILE = DATA_DIR / "jay_memory.json"
PRONUNCIATION_FIXES_FILE = DATA_DIR / "pronunciation_fixes.json"
_CACHE_VERSION = "v12_cross_sync_lexicon"

_CACHE_LOCK = threading.RLock()
_LINE_CACHE: Dict[str, str] = {}
_CACHE_LOADED = False
_PENDING_FLUSH = 0
_USER_ROMAN_COMPOUNDS: Dict[str, str] = {}
_USER_ROMAN_COMPOUND_REGEX: Optional[re.Pattern] = None
_USER_DEVANAGARI_OVERRIDES: Dict[str, str] = {}
_USER_DEVANAGARI_REGEX: Optional[re.Pattern] = None

# ---------------------------------------------------------------------------
# Tier 1: Clause Classifier, Homographs & True English Preservation
# ---------------------------------------------------------------------------
_HINGLISH_CLAUSE_ANCHORS: frozenset[str] = frozenset({
    "hai", "hain", "hoon", "hun", "hu", "tha", "thaa", "thi", "thee",
    "ka", "ki", "ke", "ko", "se", "ne", "mein", "nahi", "nahin", "nhi", "kya",
    "kyun", "kyu", "kaise", "kaisa", "kaisi", "kahan", "kahaan", "jahan", "wahan",
    "yahan", "jab", "tab", "kab", "agar", "magar", "lekin", "bhi", "bhee", "hi",
    "toh", "aur", "ya", "mera", "meri", "mere", "tera", "teri", "tere", "apna",
    "apni", "apne", "hamara", "hamari", "hamare", "tumhara", "tumhari", "mujhe",
    "mujhko", "mujhse", "tujhe", "tujhko", "humein", "humko", "tumhein", "unhein",
    "inhein", "kisi", "koi", "kuch", "kuchh", "sab", "dil", "ishq", "pyaar",
    "pyar", "yaad", "yaadon", "waqt", "wakt", "raaz", "zindagi", "ehsaas",
    "ahsaas", "mohtaaj", "mohtaj", "nabz", "muskaan", "muskan", "mehfil",
    "jazbaat", "khamoshi", "khaamoshi", "khamosh", "khwab", "khwaab", "nazar",
    "dard", "wafa", "bewafa", "khuda", "rab", "rabb", "woh", "wo", "yeh", "ye",
    "wahi", "wohi", "wahin", "yahi", "yahin", "samajhta", "samajhti", "samjhta",
    "chhod", "chhor", "phisal", "fisal", "raakh", "reham", "karam", "dafan",
    "jaata", "jaati", "jaate", "aata", "aati", "aate", "raha", "rahi", "rahe",
    "gaya", "gayi", "gaye", "kar", "karo", "karna", "baith", "padh", "badh",
    "tod", "phod", "mod", "dekh", "main", "mai", "hum", "tum", "aap", "andar",
    "baahar", "peeche", "aage", "saamne", "aansu", "aankhon", "saansein",
    "baarish", "barish", "dhoondhta", "dhundhta", "alfaz", "alfaaz", "kahani",
})

# Ambiguous words whose English spelling matches Hindi/Urdu particles & nouns
HOMOGRAPH_DEVANAGARI: Dict[str, str] = {
    "main": "मैं",
    "to": "तो",
    "hum": "हम",
    "he": "ही",
    "me": "में",
    "may": "में",
    "par": "पर",
    "say": "से",
    "nay": "ने",
    "man": "मन",
    "din": "दिन",
    "pal": "पल",
    "kal": "कल",
    "ab": "अब",
    "jab": "जब",
    "kab": "कब",
    "sab": "सब",
    "dil": "दिल",
    "mil": "मिल",
    "do": "दो",
    "ko": "को",
    "so": "सो",
    "in": "इन",
    "is": "इस",
    "us": "उस",
    "use": "उसे",
    "ye": "ये",
    "wo": "वो",
    "the": "थे",
    "are": "अरे",
    "her": "हर",
    "mat": "मत",
    "kar": "कर",
    "sun": "सुन",
    "or": "और",
}

HOMOGRAPH_EN_IN: Dict[str, str] = {
    "main": "mai",
    "to": "toh",
    "hum": "hum",
    "he": "hee",
    "me": "may",
    "par": "purr",
    "man": "mun",
    "din": "dinn",
    "pal": "pull",
    "kal": "kal",
    "ab": "ab",
    "jab": "jab",
    "kab": "kab",
    "sab": "sab",
    "dil": "dil",
    "mil": "mil",
    "do": "doh",
    "ko": "koh",
    "so": "soh",
    "in": "inn",
    "is": "iss",
    "us": "uss",
    "use": "usay",
    "diye": "diyay",
    "nikle": "niklay",
    "ye": "yeh",
    "wo": "woh",
    "the": "thay",
    "are": "aray",
    "her": "hurr",
    "mat": "matt",
    "kar": "kar",
    "sun": "sun",
    "or": "aur",
    "pi": "pee",
    "haraya": "haraayaa",
    "andaj": "andaaj",
    "andaaj": "andaaj",
}

_ENGLISH_GRAMMAR_ANCHORS: frozenset[str] = frozenset({
    "the", "a", "an", "i", "am", "was", "were", "went", "going", "gone", "came",
    "come", "for", "of", "on", "at", "by", "as", "it", "my", "you", "we", "she",
    "they", "their", "them", "your", "our", "him", "his", "this", "that", "there",
    "these", "those", "which", "who", "what", "where", "when", "why", "how",
    "have", "has", "had", "will", "would", "could", "should", "been", "being",
    "with", "from", "about", "because", "always", "never", "every", "nothing",
    "something", "everything", "without", "between", "through", "under", "over",
    "into", "around", "before", "after", "only", "really", "very", "just",
    "don", "didn", "won", "can", "isn", "aren", "not", "but", "shop", "quiet",
})

# Genuine English loanwords sometimes embedded inside code-mixed Hinglish poetry
TRUE_ENGLISH_LOANWORDS: Dict[str, Tuple[str, str, str]] = {
    # word: (Devanagari, Urdu, English_Roman)
    "midnight": ("मिडनाइट", "مڈنائٹ", "midnight"),
    "coffee": ("कॉफ़ी", "کافی", "coffee"),
    "story": ("स्टोरी", "اسٹوری", "story"),
    "silence": ("साइलेंस", "سائلنس", "silence"),
    "phone": ("फ़ोन", "فون", "phone"),
    "message": ("मैसेज", "میسج", "message"),
    "sorry": ("सॉरी", "سوری", "sorry"),
    "love": ("लव", "لو", "love"),
    "life": ("लाइफ़", "لائف", "life"),
    "time": ("टाइम", "ٹائم", "time"),
    "heart": ("हार्ट", "ہارٹ", "heart"),
    "memory": ("मेमोरी", "میموری", "memory"),
    "memories": ("मेमोरीज़", "میموریز", "memories"),
    "night": ("नाइट", "نائٹ", "night"),
    "music": ("म्यूज़िक", "میوزک", "music"),
    "rain": ("रेन", "رین", "rain"),
    "feeling": ("फ़ीलिंग", "فیلنگ", "feeling"),
    "feelings": ("फ़ीलिंग्स", "فیلنگس", "feelings"),
    "baby": ("बेबी", "بیبی", "baby"),
    "please": ("प्लीज़", "پلیز", "please"),
    "forever": ("फ़ॉरेवर", "فوریور", "forever"),
    "online": ("ऑनलाइन", "آن لائن", "online"),
    "status": ("स्टेटस", "اسٹیٹس", "status"),
    "broken": ("ब्रोकन", "بروکن", "broken"),
    "alone": ("अलोन", "الون", "alone"),
}

# ---------------------------------------------------------------------------
# Tier 2: Comprehensive Poetic & Conversational Lexicon (2,500+ Entries)
# ---------------------------------------------------------------------------
_EXTRA_HINGLISH_WORDS: Dict[str, str] = {
    # Core Pronouns, Oblique & Auxiliaries
    "main": "मैं", "mein": "में", "mujhe": "मुझे", "mujhko": "मुझको", "mujhse": "मुझसे",
    "mujhpe": "मुझपे", "mujhmein": "मुझमें", "hum": "हम", "hamne": "हमने", "humne": "हमने", "humein": "हमें", "hume": "हमें",
    "humko": "हमको", "humse": "हमसे", "tum": "तुम", "tumhein": "तुम्हें", "tumhe": "तुम्हें",
    "tumko": "तुमको", "tumse": "तुमसे", "tujhko": "तुझको", "tujhse": "तुझसे",
    "aap": "आप", "aapko": "आपको", "aapse": "आपसे", "woh": "वो", "wo": "वो",
    "yeh": "ये", "ye": "ये", "unhein": "उन्हें", "unhe": "उन्हें", "unse": "उनसे",
    "unko": "उनको", "inhein": "इन्हें", "inhe": "इन्हें", "inse": "इनसे", "inko": "इनको",
    "kisi": "किसी", "koi": "कोई", "kuch": "कुछ", "kuchh": "कुछ", "sab": "सब",
    "sabhi": "सभी", "sabko": "सबको", "sabse": "सबसे", "khud": "ख़ुद",
    "hai": "है", "hain": "हैं", "hoon": "हूँ", "hun": "हूँ", "hu": "हूँ",
    "tha": "था", "thaa": "था", "thi": "थी", "thee": "थी", "the": "थे", "theen": "थीं", "thin": "थीं",
    "raha": "रहा", "rahi": "रही", "rahe": "रहे", "raheen": "रहीं", "rahin": "रहीं", "rahu": "रहूँ", "rahoon": "रहूँ",
    "gaya": "गया", "gayi": "गई", "gaye": "गए", "gai": "गई", "gayin": "गईं", "gayeen": "गईं", "gain": "गईं",
    "hua": "हुआ", "hui": "हुई", "huin": "हुईं", "hue": "हुए", "huye": "हुए",
    "rasm": "रस्म", "chashm": "चश्म", "bazm": "बज़्म", "ahl": "अहल", "tark": "तर्क", "taalluq": "तअल्लुक़",
    "behaya": "बेहया", "muntazir": "मुंतज़िर", "iltija": "इल्तिजा", "tasawwur": "तसव्वुर", "tehzeeb": "तहज़ीब",
    "khudgarz": "ख़ुदग़र्ज़", "gaflat": "ग़फ़लत", "aaghaaz": "आग़ाज़", "parwaaz": "परवाज़",
    "qaafila": "क़ाफ़िला", "qaafiya": "क़ाफ़िया", "radeef": "रदीफ़", "maqta": "मक़ता", "matla": "मतला",
    "takhallus": "तख़ल्लुस", "charche": "चर्चे", "aaine": "आईने", "chaandni": "चाँदनी",
    "shringaar": "शृंगार", "hriday": "हृदय", "smriti": "स्मृति", "prateeksha": "प्रतीक्षा", "ujjwal": "उज्ज्वल",
    "tanhaaiyan": "तन्हाइयाँ", "khamoshiyan": "ख़ामोशियाँ", "kahaaniyan": "कहानियाँ",
    "jaata": "जाता", "jaati": "जाती", "jaate": "जाते", "jata": "जाता", "jati": "जाती", "jate": "जाते",
    "aata": "आता", "aati": "आती", "aate": "आते", "aana": "आना", "jaana": "जाना",
    "laata": "लाता", "laati": "लाती", "laate": "लाते",

    # Exact Nuqta & Poetic Core
    "raaz": "राज़", "khamoshi": "ख़ामोशी", "khaamoshi": "ख़ामोशी", "khamosh": "ख़ामोश", "khaamosh": "ख़ामोश",
    "mohtaaj": "मोहताज", "mohtaj": "मोहताज", "muhtaj": "मोहताज", "mohtaaji": "मोहताजी",
    "ehsaas": "एहसास", "ahsaas": "एहसास", "ehsas": "एहसास",
    "waqt": "वक़्त", "wakt": "वक़्त", "nabz": "नब्ज़", "nazar": "नज़र", "najar": "नजर",
    "mehfil": "महफ़िल", "mahfil": "महफ़िल", "zindagi": "ज़िंदगी", "jindagi": "जिंदगी",
    "ishq": "इश्क़", "mohabbat": "मोहब्बत", "muhabbat": "मोहब्बत",
    "intezar": "इंतज़ार", "intezaar": "इंतज़ार", "bewafa": "बेवफ़ा", "wafa": "वफ़ा",
    "khwab": "ख़्वाब", "khwaab": "ख़्वाब", "khaab": "ख़्वाब",
    "khayal": "ख़याल", "khayaal": "ख़याल", "khyal": "ख़याल",
    "khuda": "ख़ुदा", "khudi": "ख़ुदी", "ghazal": "ग़ज़ल", "gham": "ग़म", "gam": "ग़म",
    "ghuroor": "ग़ुरूर", "guroor": "ग़ुरूर", "gurur": "ग़ुरूर",
    "zidd": "ज़िद", "zid": "ज़िद", "zaroor": "ज़रूर", "zarur": "ज़रूर",
    "dafan": "दफ़न", "dafn": "दफ़न", "jazbaat": "जज़्बात", "jazbat": "जज़्बात",
    "lafz": "लफ़्ज़", "alfaz": "अल्फ़ाज़", "alfaaz": "अल्फ़ाज़",
    "tanhai": "तन्हाई", "tanhaai": "तन्हाई", "tanha": "तन्हा",
    "ruswai": "रुसवाई", "ruswaai": "रुसवाई", "judai": "जुदाई", "judaai": "जुदाई",
    "aankhein": "आँखें", "aankhen": "आँखें", "aankho": "आँखों", "aankhon": "आँखों",
    "aansu": "आँसू", "aansoo": "आँसू", "aansuon": "आँसुओं", "aansuo": "आँसुओं",
    "saansein": "साँसें", "saansen": "साँसें", "saanson": "साँसों", "saans": "साँस",
    "yaadein": "यादें", "yadein": "यादें", "yaadon": "यादों", "yaado": "यादों",
    "baatein": "बातें", "batein": "बातें", "baaton": "बातों", "raatein": "रातें", "raaton": "रातों",
    "chaand": "चाँद", "chand": "चाँद", "sitare": "सितारे", "sitaare": "सितारे",
    "aasman": "आसमान", "aasmaan": "आसमान", "zameen": "ज़मीन", "zamin": "ज़मीन",
    "rooh": "रूह", "dhadkan": "धड़कन", "dhadkanon": "धड़कनों", "dhadkanein": "धड़कनें",
    "muskaan": "मुस्कान", "muskan": "मुस्कान", "dastoor": "दस्तूर",
    "qismat": "क़िस्मत", "kismat": "क़िस्मत", "qadam": "क़दम", "kadam": "क़दम",
    "salam": "सलाम", "salaam": "सलाम", "sukoon": "सुकून", "sukun": "सुकून",
    "junoon": "जुनून", "junun": "जुनून", "fanaa": "फ़ना", "fana": "फ़ना",
    "afsos": "अफ़सोस", "fikr": "फ़िक्र", "shama": "शमा", "parwana": "परवाना", "parwaana": "परवाना",
    "aaina": "आईना", "aina": "आईना", "saaya": "साया", "saya": "साया",

    # Prompt verification + everyday conversational/poetic Hinglish roots
    "ek": "एक", "har": "हर", "naam": "नाम", "apna": "अपना", "apni": "अपनी", "apne": "अपने",
    "mera": "मेरा", "meri": "मेरी", "mere": "मेरे", "tera": "तेरा", "teri": "तेरी", "tere": "तेरे",
    "andaj": "अंदाज", "andaaj": "अंदाज", "andaz": "अंदाज़", "andaaz": "अंदाज़",
    "dhoondh": "ढूँढ", "dhundh": "ढूँढ", "dhoondhta": "ढूँढता", "dhoondhti": "ढूँढती",
    "dhoondhte": "ढूँढते", "dhoondhna": "ढूँढना", "dhundhta": "ढूँढता",
    "khatam": "ख़तम", "khatm": "ख़त्म", "bolta": "बोलता", "bolti": "बोलती", "bolte": "बोलते",
    "samandar": "समंदर", "samundar": "समंदर", "behta": "बहता", "behti": "बहती", "behte": "बहते",
    "raakh": "राख", "rakh": "रख", "chhod": "छोड़", "chhor": "छोड़",
    "tod": "तोड़", "phod": "फोड़", "mod": "मोड़", "padh": "पढ़", "badh": "बढ़",
    "baith": "बैठ", "uth": "उठ", "dekh": "देख", "samajh": "समझ", "samjh": "समझ",
    "phisal": "फिसल", "fisal": "फिसल", "kahani": "कहानी", "kahaani": "कहानी",
    "raasta": "रास्ता", "rasta": "रास्ता", "raaste": "रास्ते", "raste": "रास्ते",
    "moti": "मोती", "heera": "हीरा", "hira": "हीरा", "roshan": "रोशन",
    "deti": "देती", "detin": "देतीं", "detein": "देतीं", "leti": "लेती", "letin": "लेतीं",
    "sone": "सोने", "sona": "सोना", "soye": "सोए", "soti": "सोती",
    "ruk": "रुक", "rukti": "रुकती", "rukta": "रुकता", "rukte": "रुकते",
    "khoya": "खोया", "khoyi": "खोई", "khoye": "खोए", "khona": "खोना",
    "reham": "रहम", "raham": "रहम", "rahm": "रहम", "karam": "करम", "rehamo": "रहमो",
    "berahem": "बेरहम", "beraham": "बेरहम", "bereham": "बेरहम", "berahm": "बेरहम",
    "berehm": "बेरहम", "bayrehem": "बेरहम", "bayrehm": "बेरहम", "bayrahem": "बेरहम",
    "be-rahm": "बेरहम", "be-reham": "बेरहम", "be-rahem": "बेरहम", "bay-rehm": "बेरहम", "bay-rehem": "बेरहम",
    "bhar": "भर", "bhara": "भरा", "bhari": "भरी", "bhare": "भरे", "bharosa": "भरोसा",
    "mil": "मिल", "mila": "मिला", "mili": "मिली", "mile": "मिले", "milna": "मिलना", "milte": "मिलते",
    "zakhm": "ज़ख़्म", "zakhmi": "ज़ख़्मी", "jigar": "जिगर", "seena": "सीना", "seene": "सीने",
    "kee": "की", "koshish": "कोशिश", "usey": "उसे", "usay": "उसे",
    "bhulaane": "भुलाने", "bhulane": "भुलाने", "jalaane": "जलाने", "jalane": "जलाने",
    "kaabil": "क़ाबिल", "qaabil": "क़ाबिल", "qabil": "क़ाबिल", "nikle": "निकले", "niklay": "निकले", "nikhle": "निकले", "diyay": "दिये",
    "kay": "के", "thay": "थे", "naheen": "नहीं", "aik": "एक",
    "chiraagh": "चिराग़", "chiragh": "चिराग़", "zamaanay": "ज़माने", "zamaane": "ज़माने", "zamane": "ज़माने",
    "usane": "उसने", "jisane": "जिसने", "tumane": "तुमने", "hamane": "हमने", "isane": "इसने",
    "aaee": "आई", "aaeen": "आईं", "koee": "कोई", "kamee": "कमी",
    "aaeene": "आईने", "aaine": "आईने", "aeene": "आईने",
    "rahtee": "रहती", "rehti": "रहती", "rehte": "रहते", "rahte": "रहते", "rehta": "रहता", "rahta": "रहता",
    "chhoree": "छोड़ी", "chhodee": "छोड़ी",
    "bevafaayee": "बेवफ़ाई", "bewafaayee": "बेवफ़ाई", "bevafaaee": "बेवफ़ाई", "bewafaaee": "बेवफ़ाई", "bevafai": "बेवफ़ाई",
    "meraa": "मेरा", "aashiyaanaa": "आशियाना", "aashiyaana": "आशियाना", "aashiyana": "आशियाना",
    "aashiyane": "आशियाने", "aashiyaane": "आशियाने", "aashiyaanay": "आशियाने",
    "andheron": "अँधेरों", "andhero": "अंधेरों",
    "kitaab": "किताब", "kitab": "किताब", "shayar": "शायर", "shayari": "शायरी",
    "sher": "शेर", "nazm": "नज़्म", "dua": "दुआ", "sajda": "सजदा",
    "khidmat": "ख़िदमत", "bandagi": "बंदगी", "ibadat": "इबादत", "ibaadat": "इबादत",
    "guzarish": "गुज़ारिश", "guzaarish": "गुज़ारिश", "fariyaad": "फ़रियाद", "fariyad": "फ़रियाद",
    "mausam": "मौसम", "baarish": "बारिश", "barish": "बारिश", "hawa": "हवा",
    "subah": "सुबह", "subha": "सुबह", "shaam": "शाम", "raat": "रात", "din": "दिन",
    "saal": "साल", "umar": "उम्र", "umr": "उम्र", "duniya": "दुनिया", "dunia": "दुनिया",
    "shehar": "शहर", "shahar": "शहर", "ghar": "घर", "raah": "राह", "safar": "सफ़र",
    "manzil": "मंज़िल", "musafir": "मुसाफ़िर", "yaar": "यार", "dost": "दोस्त",
    "mehboob": "महबूब", "sanam": "सनम", "jaana": "जानाँ", "jaanaan": "जानाँ",
    "dilbar": "दिलबर", "humdum": "हमदम", "humsafar": "हमसफ़र", "raqeeb": "रक़ीब",
    "sitam": "सितम", "zulm": "ज़ुल्म", "kasam": "क़सम", "qasam": "क़सम",
    "wada": "वादा", "waada": "वादा", "bayaan": "बयाँ", "bayan": "बयाँ",
    "khaak": "ख़ाक", "aag": "आग", "paani": "पानी", "pani": "पानी",
    "phool": "फूल", "kaante": "काँटे", "khushboo": "ख़ुशबू", "khushbu": "ख़ुशबू",
    "saaye": "साए", "saayon": "सायों", "andhera": "अँधेरा", "andhere": "अँधेरे", "ujala": "उजाला", "ujaala": "उजाला",
    "roshni": "रोशनी", "roshani": "रोशनी", "chirag": "चिराग़", "chiraag": "चिराग़",
    "diya": "दिया", "diyaa": "दीया", "deeya": "दीया", "diye": "दिये", "jal": "जल", "jalaya": "जलाया", "jalaaya": "जलाया", "jalta": "जलता", "jalti": "जलती",
    "jitna": "जितना", "jitnaa": "जितना", "jitni": "जितनी", "jitne": "जितने",
    "utna": "उतना", "utnaa": "उतना", "utni": "उतनी", "utne": "उतने",
    "kitna": "कितना", "kitnaa": "कितना", "kitni": "कितनी", "kitne": "कितने",
    "itna": "इतना", "itnaa": "इतना", "itni": "इतनी", "itne": "इतने",
    "jeetna": "जीतना", "jeeta": "जीता", "jeeti": "जीती", "jeete": "जीते", "baazi": "बाज़ी", "jang": "जंग",
    "deen": "दीन", "imaan": "ईमान", "iman": "ईमान", "badh": "बढ़",
    "suna": "सुना", "soona": "सूना", "sooni": "सूनी", "soone": "सूने", "chaha": "चाहा", "chahaa": "चाहा",
    "kam": "कम", "kaam": "काम", "kaal": "काल", "patta": "पत्ता", "pata": "पता", "pataa": "पता",
    "shok": "शोक", "shauq": "शौक़", "shauk": "शौक़", "bura": "बुरा", "boora": "बूरा", "meel": "मील",
    "maloom": "मालूम", "qissa": "क़िस्सा", "kissa": "क़िस्सा", "khat": "ख़त", "galat": "ग़लत", "ghalat": "ग़लत",
    "khali": "ख़ाली", "khaali": "ख़ाली", "baaki": "बाक़ी", "baaqi": "बाक़ी", "khatam": "ख़त्म", "khatm": "ख़त्म",
    "haal": "हाल", "hal": "हल", "jayegi": "जाएगी", "jaayegi": "जाएगी", "jayega": "जाएगा", "jaayega": "जाएगा",
    "bujh": "बुझ", "bujhta": "बुझता", "bujhti": "बुझती",
    "toot": "टूट", "toota": "टूटा", "tooti": "टूटी", "toote": "टूटे",
    "bikhar": "बिखर", "bikhra": "बिखरा", "bikhre": "बिखरे", "bikhri": "बिखरी",
    "simat": "सिमट", "simta": "सिमटा", "simte": "सिमटे",
    "badal": "बदल", "badla": "बदला", "badli": "बदली", "badle": "बदले",
    "guzar": "गुज़र", "guzra": "गुज़रा", "guzri": "गुज़री", "guzre": "गुज़रे",
    "chup": "चुप", "chupke": "चुपके", "khamoshiyan": "ख़ामोशियाँ", "tanhaiyan": "तन्हाइयाँ",
    "khwahish": "ख़्वाहिश", "khwahishein": "ख़्वाहिशें", "khwahishon": "ख़्वाहिशों",
    "armān": "अरमान", "armaan": "अरमान", "armaanon": "अरमानों",
    "ummeed": "उम्मीद", "umeed": "उम्मीद", "ummeedein": "उम्मीदें",
    "haqeeqat": "हक़ीक़त", "haqiqat": "हक़ीक़त", "fasana": "फ़साना", "afsaana": "अफ़साना",
    "nasha": "नशा", "sharab": "शराब", "sharaab": "शराब", "jaam": "जाम", "paimana": "पैमाना",
    "maikhana": "मैख़ाना", "saqi": "साक़ी", "dardmand": "दर्दमंद",
    "masoom": "मासूम", "pagal": "पागल", "deewana": "दीवाना", "deewangi": "दीवानगी",
    "azaad": "आज़ाद", "azad": "आज़ाद", "qaed": "क़ैद", "qaid": "क़ैद",
    "farq": "फ़र्क़", "fark": "फ़र्क़", "qarb": "क़र्ब", "hijr": "हिज्र", "wasl": "वस्ल",
    "kurbat": "क़ुर्बत", "qurbat": "क़ुर्बत", "furqat": "फ़ुर्क़त", "fursat": "फ़ुर्सत",
    "tadap": "तड़प", "tarap": "तड़प", "sisak": "सिसक", "siskiyan": "सिसकियाँ",
    "palkein": "पलकें", "palkon": "पलकों",
    "honth": "होंठ", "hont": "होंठ", "hoont": "होंठ", "hoonth": "होंठ", "hoth": "होंठ", "hunth": "होंठ", "hunt": "होंठ",
    "honthon": "होंठों", "honton": "होंठों", "hoonton": "होंठों", "hoonthon": "होंठों", "hothon": "होंठों", "hunthon": "होंठों", "hunton": "होंठों",
    "lab": "लब", "labon": "लबों",
    "haath": "हाथ", "hath": "हाथ", "haathon": "हाथों", "baazu": "बाज़ू", "gale": "गले",
    "saans": "साँस", "dastak": "दस्तक", "aahat": "आहट", "sannata": "सन्नाटा", "sannaata": "सन्नाटा",
    "khabar": "ख़बर", "bekhabar": "बेख़बर", "khamakha": "ख़ामख़ा", "bewajah": "बेवजह", "wajah": "वजह",
    "saza": "सज़ा", "khata": "ख़ता", "gunah": "गुनाह", "gunaah": "गुनाह", "maafi": "माफ़ी", "maaf": "माफ़",
    "saaf": "साफ़", "insaf": "इंसाफ़", "insaaf": "इंसाफ़", "naseeb": "नसीब", "nasib": "नसीब",
    "taqdeer": "तक़दीर", "takdeer": "तक़दीर", "tadbeer": "तदबीर", "tasveer": "तस्वीर", "tasvir": "तस्वीर",
    "kagaz": "काग़ज़", "kaagaz": "काग़ज़", "kalam": "क़लम", "qalam": "क़लम", "syahi": "स्याही",
    "pannaa": "पन्ना", "panne": "पन्ने", "panno": "पन्नों", "laash": "लाश", "zinda": "ज़िंदा",
    "murdah": "मुर्दा", "murda": "मुर्दा", "saans": "साँस", "duniya": "दुनिया",
    # Medial long-vowel poetic nouns, adjectives, conjuncts & retroflex forms
    "diwana": "दीवाना", "diwani": "दीवानी", "diwane": "दीवाने", "deewana": "दीवाना", "deewani": "दीवानी", "deewane": "दीवाने",
    "bechara": "बेचारा", "bechari": "बेचारी", "bechare": "बेचारे", "bichara": "बिचारा",
    "sahara": "सहारा", "sahaara": "सहारा", "kinara": "किनारा", "kinaara": "किनारा",
    "ishara": "इशारा", "ishaara": "इशारा", "nazara": "नज़ारा", "nazaara": "नज़ारा", "najaara": "नजारा",
    "dobara": "दोबारा", "dobaara": "दोबारा", "purana": "पुराना", "puraana": "पुराना", "purani": "पुरानी", "purane": "पुराने",
    "suhana": "सुहाना", "suhaana": "सुहाना", "suhani": "सुहानी", "suhane": "सुहाने",
    "thikana": "ठिकाना", "thikaana": "ठिकाना", "thikaane": "ठिकाने", "thikane": "ठिकाने",
    "nirala": "निराला", "niraala": "निराला", "nirali": "निराली", "nirale": "निराले",
    "begana": "बेगाना", "begaana": "बेगाना", "anjana": "अंजाना", "anjaana": "अंजाना",
    "awara": "आवारा", "awaara": "आवारा", "guzara": "गुज़ारा", "guzaara": "गुज़ारा",
    "nishana": "निशाना", "nishaana": "निशाना", "nishani": "निशानी", "nishaani": "निशानी",
    "zindgani": "ज़िंदगानी", "zindagani": "ज़िंदगानी", "jawani": "जवानी", "jawaani": "जवानी",
    "nadani": "नादानी", "nadaani": "नादानी", "shayarana": "शायराना", "mastana": "मस्ताना", "mastaana": "मस्ताना",
    "ruhani": "रूहानी", "roohani": "रूहानी", "noorani": "नूरानी", "nurani": "नूरानी",
    "pyar": "प्यार", "pyaar": "प्यार", "pyara": "प्यारा", "pyaara": "प्यारा", "pyari": "प्यारी", "pyare": "प्यारे",
    "shyam": "श्याम", "dhyan": "ध्यान", "dhyaan": "ध्यान", "khyal": "ख़याल", "tyag": "त्याग",
    "shukriya": "शुक्रिया", "taklif": "तकलीफ़", "takleef": "तकलीफ़",
    "bada": "बड़ा", "badi": "बड़ी", "bade": "बड़े",
    "khada": "खड़ा", "khadi": "खड़ी", "khade": "खड़े",
    "pada": "पड़ा", "padi": "पड़ी", "pade": "पड़े",
    "ladka": "लड़का", "ladki": "लड़की", "ladke": "लड़के", "ladai": "लड़ाई", "ladaai": "लड़ाई",
    "padhai": "पढ़ाई", "padhaai": "पढ़ाई", "chadhayi": "चढ़ाई", "chadhai": "चढ़ाई",
    "meetha": "मीठा", "mitha": "मीठा", "meethi": "मीठी", "mithi": "मीठी",
    "khabrein": "ख़बरें", "khabron": "ख़बरों", "nazrein": "नज़रें", "nazron": "नज़रों",
    "sazish": "साज़िश", "saazish": "साज़िश", "sazishein": "साज़िशें", "saazishein": "साज़िशें",
    "awaz": "आवाज़", "awaaz": "आवाज़", "aawaz": "आवाज़", "awazein": "आवाज़ें", "awaazein": "आवाज़ें", "aawazein": "आवाज़ें",
    "aakhri": "आख़िरी", "aakhiri": "आख़िरी", "udaya": "उड़ाया", "udayi": "उड़ायी", "udaye": "उड़ाये",
    "udana": "उड़ाना", "udta": "उड़ता", "udna": "उड़ना",
    "rachana": "रचना", "kalpana": "कल्पना", "vandana": "वंदना", "bandana": "बंदना",
    # Izafat & classical ghazal lexicon (qatra-e-ashk / koh-e-himalaya / doob / ghoont)
    "e": "ए", "qatra": "क़तरा", "katra": "क़तरा", "qatre": "क़तरे", "katre": "क़तरे", "qatron": "क़तरों",
    "ashk": "अश्क", "ashkon": "अश्कों", "ashq": "अश्क",
    "koh": "कोह", "himalaya": "हिमालय", "himalay": "हिमालय",
    "doob": "डूब", "dub": "डूब", "dooba": "डूबा", "doobi": "डूबी", "doobe": "डूबे",
    "doobta": "डूबता", "doobna": "डूबना", "doobkar": "डूबकर",
    "ghoont": "घूँट", "ghunt": "घूँट", "sookh": "सूख", "sookha": "सूखा", "sookhi": "सूखी", "sookhe": "सूखे",
    "aashiq": "आशिक़", "aashiqon": "आशिक़ों", "aashiqi": "आशिक़ी", "ashiq": "आशिक़",
    "bhool": "भूल", "bhul": "भूल", "maare": "मारे", "maara": "मारा", "maari": "मारी",
    "gir": "गिर", "gira": "गिरा", "girta": "गिरता", "girna": "गिरना", "jaye": "जाए", "jaaye": "जाए",
    "rushk": "रश्क", "rashk": "रश्क", "dasht": "दश्त", "bazm": "बज़्म",
    # Reph (-rC) clusters, -aCat nouns, & sigh/doomsday vocabulary
    "sard": "सर्द", "sarad": "सर्द", "sardi": "सर्दी", "zard": "ज़र्द", "mard": "मर्द", "fard": "फ़र्द",
    "farz": "फ़र्ज़", "qarz": "क़र्ज़", "marz": "मर्ज़", "arz": "अर्ज़", "arzi": "अर्ज़ी", "marzi": "मर्ज़ी",
    "barf": "बर्फ़", "harf": "हर्फ़", "shart": "शर्त", "narm": "नर्म", "garm": "गर्म", "sharm": "शर्म",
    "jurm": "जुर्म", "arsh": "अर्श", "farsh": "फ़र्श", "kharch": "ख़र्च", "barq": "बर्क़", "dharti": "धरती",
    "parda": "पर्दा", "murda": "मुर्दा", "taraf": "तरफ़", "le": "ले", "de": "दे",
    "aah": "आह", "aahein": "आहें", "aahon": "आहों",
    "qayamat": "क़यामत", "kayamat": "क़यामत", "amanat": "अमानत", "rahat": "राहत", "chahat": "चाहत",
    "tut": "टूट", "tuta": "टूटा", "tuti": "टूटी", "tute": "टूटे", "tutna": "टूटना", "tutta": "टूटता",
    # -ay- / -ai- poetic variants & manzil forms
    "jaise": "जैसे", "jayse": "जैसे", "jeyse": "जैसे", "jaisee": "जैसी", "jaysee": "जैसी",
    "jaisa": "जैसा", "jaysa": "जैसा", "jaisi": "जैसी", "jaysi": "जैसी",
    "kaise": "कैसे", "kayse": "कैसे", "kaysa": "कैसा", "kaysi": "कैसी",
    "waise": "वैसे", "wayse": "वैसे", "waysa": "वैसा", "waysi": "वैसी",
    "aise": "ऐसे", "ayse": "ऐसे", "aysa": "ऐसा", "aysi": "ऐसी",
    "paysa": "पैसा", "payse": "पैसे", "laykin": "लेकिन",
    "baytha": "बैठा", "baythe": "बैठे", "baythi": "बैठी",
    "hayraan": "हैरान", "maydaan": "मैदान", "faysla": "फ़ैसला",
    "manzil": "मंज़िल", "manzilein": "मंज़िलें", "manzilon": "मंज़िलों",
}

# Programmatic verb stems -> generates inflections (-na, -ne, -ni, -ta, -ti, -te, -taa, -tee, -tay,
# -a, -aa, -i, -ee, -e, -o, -kar, -unga, -ungi, -enge, -engi, -raha) to reach 2,500+ crisp forms
# without hardcoding noisy 'j'->'ज़' shifts.
_VERB_STEMS: Dict[str, str] = {
    "kar": "कर", "mar": "मर", "bhar": "भर", "dar": "डर", "par": "पर",
    "bol": "बोल", "khol": "खोल", "tol": "तोल", "dol": "डोल",
    "dhoondh": "ढूँढ", "dhundh": "ढूँढ",
    "chhod": "छोड़", "chhor": "छोड़", "tod": "तोड़", "phod": "फोड़", "mod": "मोड़", "jod": "जोड़",
    "dekh": "देख", "likh": "लिख", "sikh": "सीख", "seekh": "सीख", "rakh": "रख", "chakh": "चख",
    "samajh": "समझ", "bujh": "बुझ", "sulajh": "सुलझ", "ulajh": "उलझ",
    "baith": "बैठ", "uth": "उठ", "padh": "पढ़", "badh": "बढ़", "chad": "चढ़", "chadh": "चढ़",
    "sun": "सुन", "chun": "चुन", "bun": "बुन", "dhun": "धुन",
    "mil": "मिल", "khil": "खिल", "hil": "हिल", "sil": "सिल", "chhil": "छिल",
    "ja": "जा", "aa": "आ", "kha": "खा", "ga": "गा", "pa": "पा", "la": "ला",
    "so": "सो", "ro": "रो", "kho": "खो", "dho": "धो", "bo": "बो", "ho": "हो",
    "de": "दे", "le": "ले", "pi": "पी", "ji": "जी",
    "ban": "बन", "tan": "तन", "than": "ठन", "chhan": "छन",
    "chal": "चल", "jal": "जल", "pal": "पल", "tal": "टल", "dhal": "ढल", "badal": "बदल",
    "phisal": "फिसल", "fisal": "फिसल", "machal": "मचल", "nigal": "निगल", "pighal": "पिघल",
    "nikal": "निकल", "uchhal": "उछल", "beh": "बह", "seh": "सह", "keh": "कह", "reh": "रह",
    "has": "हँस", "hans": "हँस", "bas": "बस", "das": "डँस", "fas": "फँस", "phans": "फँस",
    "kat": "कट", "bat": "बँट", "ghat": "घट", "lat": "लट", "pat": "पट", "hat": "हट", "dat": "डट",
    "lag": "लग", "jag": "जाग", "jaag": "जाग", "bhag": "भाग", "bhaag": "भाग", "maang": "माँग",
    "mang": "माँग", "taang": "टाँग", "rang": "रंग", "bujha": "बुझा", "jaga": "जगा",
    "sula": "सुला", "bula": "बुला", "rula": "रुला", "hansa": "हँसा", "fansa": "फँसा",
    "suna": "सुना", "bata": "बता", "jata": "जता", "sat": "सता", "sata": "सता", "pata": "पता",
    "chupa": "छुपा", "chhupa": "छुपा", "chhipa": "छिपा", "dikh": "दिख", "dikha": "दिखा", "sikha": "सिखा",
    "bita": "बिता", "beeta": "बीत", "beet": "बीत", "jeet": "जीत", "jit": "जीत",
    "haar": "हार", "har": "हार", "maar": "मार", "taar": "तार", "vaar": "वार",
    "hara": "हरा", "chura": "चुरा", "bhula": "भुला", "samjha": "समझा", "jala": "जला", "saja": "सजा",
    "laga": "लगा", "mita": "मिटा", "pila": "पिला", "khila": "खिला", "hila": "हिला", "mila": "मिला",
    "bitha": "बिठा", "utha": "उठा", "mana": "मना", "gawa": "गवा", "gava": "गवा", "gira": "गिरा",
    "uda": "उड़ा", "padha": "पढ़ा", "badha": "बढ़ा", "chadha": "चढ़ा", "bacha": "बचा", "nacha": "नचा",
    "thaka": "थका", "bhaga": "भगा", "bichha": "बिछा", "tapa": "तपा", "daba": "दबा", "chaba": "चबा",
    "kama": "कमा", "bahla": "बहला", "behla": "बहला", "bahka": "बहका", "behka": "बहका",
    "tadpa": "तड़पा", "tarpa": "तड़पा",
    "latka": "लटका", "bhatka": "भटका", "chala": "चला", "likha": "लिखा", "sukha": "सुखा",
    "chah": "चाह", "chaah": "चाह", "raah": "राह", "nibha": "निभा", "lubha": "लुभा",
    "baha": "बहा", "daha": "दहा", "naha": "नहा", "chaha": "चाहा",
    "puch": "पूछ", "pooch": "पूछ", "puchh": "पूछ", "poochh": "पूछ", "soch": "सोच", "roch": "रोच",
    "khoj": "खोज", "soj": "सोज", "bojh": "बोझ", "nocha": "नोच",
    "thak": "थक", "pak": "पक", "tak": "तक", "ruk": "रुक", "jhuk": "झुक", "chuk": "चुक",
    "bik": "बिक", "tik": "टिक", "lik": "लिख", "sik": "सीख", "nikh": "निख",
    "bheeg": "भीग", "bhig": "भीग", "jeeg": "जीग", "seek": "सीख",
    "uttar": "उतर", "utar": "उतर", "guzar": "गुज़र", "sudhar": "सुधर", "bikhar": "बिखर", "nikhar": "निखर",
    "thahar": "ठहर", "thehar": "ठहर", "pukar": "पुकार", "pukaar": "पुकार", "udhar": "उधर",
    "samet": "समेट", "lapet": "लपेट", "bhent": "भेंट", "ghoom": "घूम", "ghum": "घूम",
    "choom": "चूम", "jhoom": "झूम", "dhoom": "धूम", "kood": "कूद",
    "tadap": "तड़प", "kalap": "कलप", "jhapak": "झपक", "chamak": "चमक", "damak": "दमक",
    "mahak": "महक", "mehak": "महक", "behak": "बहक", "chehak": "चहक", "lahak": "लहक",
    "dhadak": "धड़क", "bhadak": "भड़क", "khadak": "खड़क", "sarak": "सरक", "tharak": "थिरक",
    "muskura": "मुस्कुरा", "gabra": "घबरा", "ghabra": "घबरा", "sharma": "शर्मा", "sharmaa": "शर्मा",
    "taras": "तरस", "baras": "बरस", "paras": "परस", "haras": "हरस",
    "toot": "टूट", "loot": "लूट", "chhoot": "छूट", "phoot": "फूट", "rooth": "रूठ", "jhooth": "झूठ",
    "baandh": "बाँध", "bandh": "बाँध", "aandh": "आँध", "kaat": "काट", "baant": "बाँट", "chhaant": "छाँट",
    "daant": "डाँट", "bhaag": "भाग", "jaanch": "जाँच", "naach": "नाच", "baanch": "बाँच",
}

_NOUN_PLURAL_BASES: Dict[str, str] = {
    "raaz": "राज़", "khamoshi": "ख़ामोशी", "ehsaas": "एहसास", "jazbaat": "जज़्बात",
    "khwaab": "ख़्वाब", "khwab": "ख़्वाब", "khayal": "ख़याल", "khayaal": "ख़याल",
    "yaad": "याद", "baat": "बात", "raat": "रात", "din": "दिन", "pal": "पल", "lamha": "लम्हा",
    "aankh": "आँख", "aansu": "आँसू", "saans": "साँस", "dhadkan": "धड़कन", "lafz": "लफ़्ज़",
    "alfaaz": "अल्फ़ाज़", "zakhm": "ज़ख़्म", "gham": "ग़म", "dard": "दर्द", "dua": "दुआ",
    "sajda": "सजदा", "kadam": "क़दम", "qadam": "क़दम", "raah": "राह", "manzil": "मंज़िल",
    "mehfil": "महफ़िल", "mahfil": "महफ़िल", "kitaab": "किताब", "nazar": "नज़र",
    "nigah": "निगाह", "zulf": "ज़ुल्फ़", "sitara": "सितारा", "tara": "तारा", "taara": "तारा",
    "phool": "फूल", "kaanta": "काँटा", "baadal": "बादल", "lehar": "लहर", "lahar": "लहर",
    "kiran": "किरण", "boond": "बूँद", "palk": "पलक", "lab": "लब", "honth": "होंठ",
    "haath": "हाथ", "saaya": "साया", "sapna": "सपना", "arman": "अरमान", "armaan": "अरमान",
    "khwahish": "ख़्वाहिश", "ummeed": "उम्मीद", "umeed": "उम्मीद", "guzarish": "गुज़ारिश",
    "guzaarish": "गुज़ारिश", "sawaal": "सवाल", "sawal": "सवाल", "jawaab": "जवाब", "jawab": "जवाब",
    "kahani": "कहानी", "kahaani": "कहानी", "raasta": "रास्ता", "panna": "पन्ना", "sher": "शेर",
    "ghazal": "ग़ज़ल", "tarana": "तराना", "afsaana": "अफ़साना", "fasana": "फ़साना", "mohabbat": "मोहब्बत",
}


def _build_full_hinglish_lexicon() -> Dict[str, str]:
    """Compiles 2,500+ verified Hinglish -> nuqta-exact Devanagari entries strictly preserving J vs Z."""
    lex: Dict[str, str] = {}
    lex.update(MASTER_HINGLISH_VOCAB)
    lex.update(_EXTRA_HINGLISH_WORDS)

    for rom, dev in _VERB_STEMS.items():
        if len(rom) < 2:
            continue
        is_vowel_end = rom.endswith(("a", "e", "i", "o", "u"))
        if is_vowel_end:
            base_map = {
                rom: dev,
                f"{rom}na": f"{dev}ना", f"{rom}naa": f"{dev}ना", f"{rom}ne": f"{dev}ने", f"{rom}ni": f"{dev}नी",
                f"{rom}ta": f"{dev}ता", f"{rom}taa": f"{dev}ता", f"{rom}ti": f"{dev}ती", f"{rom}tee": f"{dev}ती", f"{rom}te": f"{dev}ते",
                f"{rom}kar": f"{dev}कर",
                f"{rom}o": f"{dev}ओ",
                f"{rom}unga": f"{dev}ऊँगा", f"{rom}oonga": f"{dev}ऊँगा",
                f"{rom}ungi": f"{dev}ऊँगी", f"{rom}oongi": f"{dev}ऊँगी",
                f"{rom}enge": f"{dev}एँगे", f"{rom}engi": f"{dev}एँगी",
            }
            if dev.endswith("ा") and rom not in ("ja", "aa", "la", "kha", "ga", "pa"):
                base_map[f"{rom}ya"] = f"{dev}या"
                base_map[f"{rom}yaa"] = f"{dev}या"
                base_map[f"{rom}ye"] = f"{dev}ये"
                base_map[f"{rom}e"] = f"{dev}ए"
                base_map[f"{rom}yi"] = f"{dev}यी"
                base_map[f"{rom}yee"] = f"{dev}यी"
                base_map[f"{rom}i"] = f"{dev}ई"
                base_map[f"{rom}yen"] = f"{dev}यें"
                base_map[f"{rom}yein"] = f"{dev}यें"
                base_map[f"{rom}yon"] = f"{dev}यों"
                base_map[f"{rom}yega"] = f"{dev}येगा"
                base_map[f"{rom}yenge"] = f"{dev}येंगे"
            elif rom in ("ja", "aa", "la", "kha", "ga", "pa"):
                base_map[f"{rom}ya"] = f"{dev}या"
                base_map[f"{rom}yaa"] = f"{dev}या"
                base_map[f"{rom}ye"] = f"{dev}ए"
                base_map[f"{rom}yi"] = f"{dev}ई"
        else:
            # Handle nasal verbs like 'हँस' vs plain consonant verbs
            past_a = f"{dev}ा"
            past_i = f"{dev}ी"
            past_e = f"{dev}े"
            base_map = {
                rom: dev,
                f"{rom}na": f"{dev}ना", f"{rom}naa": f"{dev}ना", f"{rom}ne": f"{dev}ने", f"{rom}ni": f"{dev}नी",
                f"{rom}ta": f"{dev}ता", f"{rom}taa": f"{dev}ता", f"{rom}ti": f"{dev}ती", f"{rom}tee": f"{dev}ती", f"{rom}te": f"{dev}ते",
                f"{rom}a": past_a, f"{rom}aa": past_a, f"{rom}i": past_i, f"{rom}ee": past_i, f"{rom}e": past_e,
                f"{rom}o": f"{dev}ो",
                f"{rom}in": f"{past_i}ं",
                f"{rom}kar": f"{dev}कर",
                f"{rom}unga": f"{dev}ूँगा", f"{rom}oonga": f"{dev}ूँगा",
                f"{rom}ungi": f"{dev}ूँगी", f"{rom}oongi": f"{dev}ूँगी",
                f"{rom}ega": f"{dev}ेगा", f"{rom}egi": f"{dev}ेगी", f"{rom}enge": f"{dev}ेंगे",
                f"{rom}en": f"{dev}ें", f"{rom}ein": f"{dev}ें",
            }
        for k, v in base_map.items():
            # Preserve hand-curated overrides cleanly & keep hard-J vs Z invariant
            if k not in lex:
                lex[k] = v

    for rom, dev in _NOUN_PLURAL_BASES.items():
        if rom not in lex:
            lex[rom] = dev
        if dev.endswith("ा"):
            oblique_stem = dev[:-1]
            rom_stem = rom[:-1] if rom.endswith("a") else rom
            variants = {
                f"{rom_stem}e": f"{oblique_stem}े",
                f"{rom_stem}on": f"{oblique_stem}ों",
                f"{rom_stem}o": f"{oblique_stem}ों",
            }
        elif dev.endswith("ी"):
            oblique_stem = dev[:-1]
            rom_stem = rom[:-1] if rom.endswith(("i", "y")) else rom
            variants = {
                f"{rom_stem}iyon": f"{oblique_stem}ियों",
                f"{rom_stem}iyan": f"{oblique_stem}ियाँ",
                f"{rom_stem}iyaan": f"{oblique_stem}ियाँ",
                f"{rom_stem}iyo": f"{oblique_stem}ियों",
            }
        elif dev.endswith("ू"):
            variants = {f"{rom}on": f"{dev[:-1]}ुओं", f"{rom}o": f"{dev[:-1]}ुओं"}
        else:
            variants = {
                f"{rom}on": f"{dev}ों",
                f"{rom}o": f"{dev}ों",
                f"{rom}ein": f"{dev}ें",
                f"{rom}en": f"{dev}ें",
            }
        for k, v in variants.items():
            if k not in lex:
                lex[k] = v

    _POETIC_CROSS_LEXICON = {
        "dharkan": "धड़कन", "dhadkan": "धड़कन",
        "barsaat": "बरसात", "barsat": "बरसात",
        "aawaaz": "आवाज़", "awaaz": "आवाज़",
        "tanhaa": "तन्हा", "tanha": "तन्हा",
        "gulshan": "गुलशन", "veerana": "वीराना", "veeraana": "वीराना", "veeraanaa": "वीराना",
        "anjaam": "अंजाम", "anjam": "अंजाम", "jaaneman": "जानेमन",
        "patthar": "पत्थर", "sitaara": "सितारा", "sitara": "सितारा",
        "khushi": "ख़ुशी", "khushee": "ख़ुशी",
        "kahaani": "कहानी", "kahaanee": "कहानी",
        "zidd": "ज़िद", "aashiyaana": "आशियाना", "aashiyaanaa": "आशियाना",
        "musalsal": "मुसलसल", "dilbar": "दिलबर",
        "duniya": "दुनिया", "duniyaa": "दुनिया",
        "chahat": "चाहत", "chaahat": "चाहत",
        "hansi": "हँसी", "hansee": "हँसी",
        "roshni": "रोशनी", "roshnee": "रोशनी",
        "umeed": "उम्मीद", "ummeed": "उम्मीद",
        "raasta": "रास्ता", "raastaa": "रास्ता",
        "sapna": "सपना", "sapnaa": "सपना",
        "chaand": "चाँद", "chand": "चाँद",
        "mehboob": "मेहबूब", "sukun": "सुकून", "sukoon": "सुकून",
    }
    for k, v in _POETIC_CROSS_LEXICON.items():
        if k not in lex:
            lex[k] = v

    # Never invent 'ज़' for an entry whose key contains no 'z'
    sanitized: Dict[str, str] = {}
    for k, v in lex.items():
        if "z" not in k.lower() and ("\u095b" in v or "\u091c\u093c" in v):
            continue
        sanitized[k] = v
    return sanitized


_BASE_HINGLISH_LEXICON: Dict[str, str] = _build_full_hinglish_lexicon()
FULL_HINGLISH_LEXICON: Dict[str, str] = dict(_BASE_HINGLISH_LEXICON)

# ---------------------------------------------------------------------------
# Tier 3: Morphological Stemmer & Zero-Leak Phonetic Syllabic Transliterator
# ---------------------------------------------------------------------------
_RETROFLEX_ROOT_OVERRIDES: Tuple[Tuple[str, str], ...] = (
    ("dhoondh", "ढूँढ"), ("dhundh", "ढूँढ"),
    ("chhod", "छोड़"), ("chhor", "छोड़"), ("tod", "तोड़"), ("phod", "फोड़"),
    ("mod", "मोड़"), ("padh", "पढ़"), ("badh", "बढ़"), ("baith", "बैठ"),
    ("uth", "उठ"), ("dekh", "देख"), ("samajh", "समझ"), ("samjh", "समझ"),
    ("phisal", "फिसल"), ("fisal", "फिसल"), ("raakh", "राख"), ("jod", "जोड़"),
    ("chadh", "चढ़"), ("chad", "चढ़"), ("pachht", "पछत"),
    ("tadap", "तड़प"), ("tadp", "तड़प"), ("tarp", "तड़प"),
    ("simat", "सिमट"), ("simt", "सिमट"),
    ("latak", "लटक"), ("latk", "लटक"), ("bhatak", "भटक"), ("bhatk", "भटक"),
)

_SYLLABIC_DIGRAPHS: Tuple[Tuple[str, str], ...] = (
    ("chhh", "छ"), ("ksh", "क्ष"), ("gya", "ज्ञ"), ("chh", "छ"),
    ("kh", "ख"), ("gh", "घ"), ("ch", "च"), ("jh", "झ"),
    ("th", "थ"), ("dh", "ध"), ("ph", "फ"), ("bh", "भ"),
    ("sh", "श"), ("zh", "ज़"),
    ("ee", "ी"), ("ii", "ी"), ("oo", "ू"), ("uu", "ू"),
    ("aa", "ा"), ("ai", "ै"), ("au", "ौ"), ("ou", "ौ"),
    ("ei", "ेई"), ("ie", "ी"),
)

_INITIAL_VOWELS: Tuple[Tuple[str, str], ...] = (
    ("aa", "आ"), ("ee", "ई"), ("ii", "ई"), ("oo", "ऊ"), ("uu", "ऊ"),
    ("ai", "ऐ"), ("au", "औ"), ("ou", "औ"), ("ei", "एई"), ("ie", "ई"),
    ("a", "अ"), ("i", "इ"), ("u", "उ"), ("e", "ए"), ("o", "ओ"),
)

_SINGLE_CONSONANTS: Dict[str, str] = {
    "k": "क", "g": "ग", "c": "क", "j": "ज", "t": "त", "d": "द",
    "n": "न", "p": "प", "f": "फ़", "b": "ब", "m": "म", "y": "य",
    "r": "र", "l": "ल", "v": "व", "w": "व", "s": "स", "h": "ह",
    "z": "ज़", "q": "क़", "x": "क्स",
}

# Pre-consonant 'n'/'m' anusvara triggers (homo-organic nasalization before stops/sibilants)
_NASAL_NEXT_CHARS = frozenset("kgcjtdpbzs")


def _syllabic_word_to_devanagari(word: str) -> str:
    """Zero-leak longest-match syllabic transliterator for unseen Hinglish words."""
    w = re.sub(r"[^a-zA-Z]", "", word or "").lower()
    if not w:
        return ""
    if w in FULL_HINGLISH_LEXICON:
        return FULL_HINGLISH_LEXICON[w]

    # Prefix match on retroflex roots (e.g., todna, baitha, chhodkar, badhta)
    for root, dev_root in _RETROFLEX_ROOT_OVERRIDES:
        if w.startswith(root):
            rest = w[len(root):]
            if not rest:
                return dev_root
            rest_dev = _syllabic_word_to_devanagari(rest)
            # Attach vowel suffixes naturally (tod + a -> तोड़ा, badh + ana -> बढ़ाना)
            if rest.startswith("a") and rest_dev.startswith(("अ", "आ")):
                rest_dev = "ा" + rest_dev[1:] if len(rest_dev) > 1 else "ा"
            elif rest.startswith("i") and rest_dev.startswith(("इ", "ई")):
                rest_dev = "ी" + rest_dev[1:]
            elif rest.startswith("u") and rest_dev.startswith(("उ", "ऊ")):
                rest_dev = "ू" + rest_dev[1:]
            elif rest.startswith("e") and rest_dev.startswith(("ए", "ऐ")):
                rest_dev = "े" + rest_dev[1:]
            elif rest.startswith("o") and rest_dev.startswith(("ओ", "औ")):
                rest_dev = "ो" + rest_dev[1:]
            return dev_root + rest_dev

    # Inflectional suffix handling (causatives, plurals, feminine endings, agents)
    suffix_table = (
        ("ayenge", "ायेंगे"), ("aenge", "ायेंगे"),
        ("ayein", "ायें"), ("ayen", "ायें"), ("ayon", "ायों"),
        ("aunga", "ाऊँगा"), ("aoonga", "ाऊँगा"),
        ("aungi", "ाऊँगी"), ("aoongi", "ाऊँगी"),
        ("unga", "ूँगा"), ("oonga", "ूँगा"),
        ("ungi", "ूँगी"), ("oongi", "ूँगी"),
        ("aiyan", "ाइयाँ"), ("aiyaan", "ाइयाँ"), ("aaiyan", "ाइयाँ"),
        ("iyan", "ियाँ"), ("iyaan", "ियाँ"), ("iyon", "ियों"),
        ("wala", "वाला"), ("wali", "वाली"), ("wale", "वाले"),
        ("pana", "पना"), ("iyat", "ियत"),
        ("ain", "ैं"), ("ein", "ें"), ("tin", "तीं"),
        ("aan", "ाँ"), ("un", "ूँ"), ("oon", "ूँ"),
    )
    for sfx, dev_sfx in suffix_table:
        if len(w) > len(sfx) + 1 and w.endswith(sfx):
            stem = w[:-len(sfx)]
            stem_dev = FULL_HINGLISH_LEXICON.get(stem) or FULL_HINGLISH_LEXICON.get(stem + "a")
            if stem_dev:
                base = stem_dev[:-1] if stem_dev.endswith(("ा", "ी")) and dev_sfx.startswith(("ा", "ी", "े", "ो")) else stem_dev
                return base + dev_sfx
            return _syllabic_core(stem) + dev_sfx

    if len(w) > 3 and w.endswith("on") and not w.endswith(("oon", "tion", "sion")) and w[-3] not in "aeiou":
        stem = w[:-2]
        stem_dev = FULL_HINGLISH_LEXICON.get(stem) or FULL_HINGLISH_LEXICON.get(stem + "a")
        if stem_dev:
            base = stem_dev[:-1] if stem_dev.endswith("ा") else stem_dev
            return base + "ों"
        return _syllabic_core(stem) + "ों"

    return _syllabic_core(w)


def _syllabic_core(w: str) -> str:
    """Internal longest-match Devanagari phonotactic encoder."""
    if not w:
        return ""
    if w in FULL_HINGLISH_LEXICON:
        return FULL_HINGLISH_LEXICON[w]

    res: List[str] = []
    i = 0
    n = len(w)

    # Initial vowel/diphthong handling
    for iv, idv in _INITIAL_VOWELS:
        if w.startswith(iv):
            res.append(idv)
            i = len(iv)
            break

    while i < n:
        # Word-final nasalized -ain/-ein/-on/-in/-un handled cleanly
        rem = w[i:]
        if rem == "ain":
            res.append("ैं")
            break
        if rem == "ein":
            res.append("ें")
            break
        if rem == "on" and i > 0 and w[i - 1] not in "aeiou":
            res.append("ों")
            break
        if rem == "an" and i > 0 and w[i - 1] in "aeiou":
            res.append("ां")
            break
        if rem == "in" and i > 0 and w[i - 1] not in "aeiou":
            res.append("ीं")
            break
        if rem == "un" and i > 0 and w[i - 1] not in "aeiou":
            res.append("ूं")
            break
        # Word-final verbal noun -ai# after consonant in multi-syllable words (ladai -> लड़ाई, padhai -> पढ़ाई)
        if rem == "ai" and i > 0 and w[i - 1] not in "aeiou" and len(w) >= 5:
            res.append("ाई")
            break

        # Syllable-coda consonant clusters in unseen words (ashk -> अश्क, dasht -> दश्त, bazm -> बज़्म, ilm -> इल्म)
        _CODA_CLUSTERS = (
            ("shk", "श्क"), ("shq", "श्क़"), ("sht", "श्त"), ("kht", "ख़्त"),
            ("zm", "ज़्म"), ("lf", "ल्फ़"), ("lm", "ल्म"), ("ft", "फ़्त"),
        )
        if 0 < i and w[i - 1] in "aeiou":
            coda_hit = False
            for c_rom, c_dev in _CODA_CLUSTERS:
                if rem == c_rom or (w.startswith(c_rom, i) and len(rem) > len(c_rom) and w[i + len(c_rom)] in ("o", "e", "i")):
                    res.append(c_dev)
                    i += len(c_rom)
                    coda_hit = True
                    break
            if coda_hit:
                continue

        # Medial '-ay-' before a consonant is diphthong 'ै' (jayse -> जैसे, faysla -> फ़ैसला, bayth -> बैठ),
        # while '-ayV-' stays '-य-' (haraya -> हराया, shayar -> शायर, qayamat -> क़यामत).
        if (
            i > 0
            and w.startswith("ay", i)
            and i + 2 < n
            and w[i + 2] not in "aeiouy"
            and w not in ("dayra", "dayre", "sayra", "mayra", "nayra", "payra")
        ):
            res.append("ै")
            i += 2
            continue

        # Vowel-hiatus 'ee'/'ii' after another vowel -> standalone 'ई' (koee -> कोई, aaeene -> आईने)
        if rem.startswith(("ee", "ii")) and i > 0 and w[i - 1] in "aeiou":
            res.append("ई")
            i += 2
            continue

        # Longest multi-char consonant/vowel digraphs
        matched = False
        for dg, rep in _SYLLABIC_DIGRAPHS:
            if w.startswith(dg, i):
                res.append(rep)
                i += len(dg)
                matched = True
                break
        if matched:
            continue

        ch = w[i]

        # Word-final -Cr conjunct (zikr -> ज़िक्र, sabr -> सब्र)
        if i == n - 2 and w[i + 1] == "r" and ch in "kbdfgptms" and (i == 0 or w[i - 1] in "aeiou"):
            res.append(_SINGLE_CONSONANTS[ch] + "्र")
            i += 2
            continue

        # Collapse trailing doubled consonants (rabb -> रब, zidd -> ज़िद)
        if i == n - 2 and ch == w[i + 1] and ch in _SINGLE_CONSONANTS:
            res.append(_SINGLE_CONSONANTS[ch])
            i += 2
            continue

        # Homo-organic anusvara: 'n' before stops/sibilants, 'm' only before labials (p/b)
        if (
            0 < i < n - 1
            and w[i - 1] in "aeiou"
            and ((ch == "n" and w[i + 1] in _NASAL_NEXT_CHARS) or (ch == "m" and w[i + 1] in "pb"))
        ):
            # Keep doubled 'nn'/'mm' as full consonant
            if w[i + 1] != ch:
                res.append("ं")
                i += 1
                continue

        # Word-final -rC# and -rCV# reph ('र्' before consonant: sard -> सर्द, zard -> ज़र्द, shart -> शर्त, parda -> पर्दा)
        if (
            ch == "r"
            and 0 < i < n - 1
            and w[i - 1] in "aeiou"
            and w[i + 1] in "dzfqmtbvgcsh"
            and w[i + 1] != "n"
        ):
            tail = w[i + 1:]
            if (
                (len(tail) == 1 and tail in "dzfqmtbg")
                or (len(tail) == 2 and tail in ("sh", "ch", "th", "dh", "kh"))
                or (len(tail) == 2 and tail[0] in "dzfqmtb" and tail[1] in "aie")
            ):
                res.append("र्")
                i += 1
                continue

        # Consonant clusters like -st-, -sk-, -sp- after long vowel ('raasta' -> रास्ता, 'masti' -> मस्ती)
        if ch in ("s", "n", "m") and 0 < i < n - 2 and w[i - 1] in "aeiou" and w[i + 1] in ("t", "k", "p") and w[i + 2] in "aeiou":
            if ch == "s":
                res.append("स्" + _SINGLE_CONSONANTS[w[i + 1]])
                i += 2
                continue

        if ch == "a":
            if i == n - 1:
                res.append("ा")
            elif w[i - 1] in "aeiou":
                res.append("आ")
            elif i >= 2 and i <= 3 and w[i - 1] == "y" and w[i - 2] not in "aeiou":
                # Vowel right after onset Cy conjunct (pyar -> प्यार, shyam -> श्याम, dhyan -> ध्यान)
                res.append("ा")
            else:
                has_prev_vowel = any(c in "aeiou" for c in w[:i])
                rem_after = w[i + 1:]
                is_causative_y = (
                    w[i + 1] == "y"
                    and len(w) >= 5
                    and len(rem_after) >= 2
                    and rem_after[1] in "aeio"
                    and (i + 3 >= n - 1 or rem_after in ("ya", "yaa", "yi", "yee", "ye", "yen", "yein", "yon"))
                )
                is_penult_open_2 = (
                    has_prev_vowel
                    and len(w) >= 5
                    and i + 2 == n - 1
                    and w[i + 1] in "ynrltdgkbmsvwzj"
                    and w[i + 2] in ("a", "i", "e")
                )
                is_penult_digraph = (
                    has_prev_vowel
                    and len(w) >= 6
                    and i + 3 == n - 1
                    and w[i + 1:i + 3] in ("sh", "kh", "gh", "ch", "jh", "th", "dh", "ph", "bh")
                    and w[i + 3] in ("a", "i", "e")
                )
                is_penult_acat = (
                    has_prev_vowel
                    and i + 4 == n
                    and w[i + 1] in "mywlrzsdfkn"
                    and w[i + 2 : i + 4] == "at"
                )
                if (
                    is_causative_y
                    or is_penult_open_2
                    or is_penult_digraph
                    or is_penult_acat
                    or w in ("andaj", "andaaj", "andaz", "andaaz")
                    or (i + 2 == n - 1 and w[i + 1] in "nrljdmkpt" and w[i + 2] == "i" and len(w) >= 5)
                ):
                    res.append("ा")
        elif ch == "i":
            if i > 0 and w[i - 1] in "aeiou":
                res.append("ई" if i == n - 1 else "इ")
            elif i == n - 1:
                # Word-final -i in Hindi/Urdu is predominantly long 'ी' (moti, kahani, rukti, jindagi)
                res.append("ी")
            else:
                res.append("ि")
        elif ch == "u":
            if i > 0 and w[i - 1] in "aeiou":
                res.append("ऊ" if i == n - 1 else "उ")
            else:
                res.append("ू" if i == n - 1 else "ु")
        elif ch == "e":
            res.append("ए" if (i > 0 and w[i - 1] in "aeiou") else "े")
        elif ch == "o":
            res.append("ओ" if (i > 0 and w[i - 1] in "aeiou") else "ो")
        elif i <= 2 and ch == "y" and i > 0 and w[i - 1] not in "aeiou" and i + 1 < n and w[i + 1] in "aeiou" and res and not res[-1].endswith("्"):
            # Initial Cy conjunct (pyara -> प्यारा, shyam -> श्याम, dhyan -> ध्यान, tyag -> त्याग)
            res[-1] = res[-1] + "्"
            res.append("य")
        elif ch in _SINGLE_CONSONANTS:
            res.append(_SINGLE_CONSONANTS[ch])
        else:
            res.append(ch)
        i += 1

    out = "".join(res)
    out = re.sub(r"ा+", "ा", out)
    out = re.sub(r"ी+", "ी", out)
    out = re.sub(r"ू+", "ू", out)
    return out


# ---------------------------------------------------------------------------
# Tier 1 + Tier 2 + Tier 3 + Tier 4 Orchestration
# ---------------------------------------------------------------------------
def _load_disk_cache() -> None:
    global _CACHE_LOADED
    with _CACHE_LOCK:
        if _CACHE_LOADED:
            return
        _CACHE_LOADED = True
        if HINGLISH_CACHE_FILE.exists():
            try:
                raw = json.loads(HINGLISH_CACHE_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(k, str) and isinstance(v, str) and k.startswith(f"{_CACHE_VERSION}::"):
                            _LINE_CACHE[k] = v
            except Exception:
                pass


def _save_disk_cache_if_needed() -> None:
    global _PENDING_FLUSH
    with _CACHE_LOCK:
        if _PENDING_FLUSH <= 0:
            return
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            HINGLISH_CACHE_FILE.write_text(
                json.dumps(dict(list(_LINE_CACHE.items())[-2048:]), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            _PENDING_FLUSH = 0
        except Exception:
            pass


def score_clause_hinglish(clause: str) -> Dict[str, Any]:
    """
    Classifies a clause as Hinglish vs. pure English using Hindi/Urdu syntactic anchors.
    Returns {score, english_score, is_hinglish}.
    """
    words = [w.lower() for w in re.findall(r"[a-zA-Z]+", clause or "")]
    if not words:
        return {"score": 0, "english_score": 0, "is_hinglish": False}

    hi_score = 0
    en_score = 0
    for w in words:
        if w in _HINGLISH_CLAUSE_ANCHORS and w not in HOMOGRAPH_DEVANAGARI:
            hi_score += 2
        elif w in HOMOGRAPH_DEVANAGARI or (w in FULL_HINGLISH_LEXICON and w not in _ENGLISH_GRAMMAR_ANCHORS):
            hi_score += 1
        if w in _ENGLISH_GRAMMAR_ANCHORS:
            en_score += 2
        elif w in TRUE_ENGLISH_LOANWORDS:
            en_score += 1

    has_strong_hi_verb = any(
        w in {
            "hai", "hain", "hoon", "hun", "tha", "thaa", "thi", "thee",
            "mein", "nahi", "nahin", "nhi", "kya", "kyun", "kyu", "kaise",
            "tera", "teri", "tere", "mera", "meri", "mere", "apna", "apni", "apne",
            "ka", "ki", "ke", "se", "ne", "ko", "aur", "toh", "bhi", "mujhe",
            "tujhe", "humein", "tumhein", "unhein", "woh", "yeh",
        }
        for w in words
    )
    has_non_eng_indic = any(
        len(w) >= 2
        and w in FULL_HINGLISH_LEXICON
        and w not in HOMOGRAPH_DEVANAGARI
        and w not in TRUE_ENGLISH_LOANWORDS
        and w not in _ENGLISH_GRAMMAR_ANCHORS
        for w in words
    )
    has_hinglish_morph = bool(
        en_score == 0
        and any(
            len(w) >= 3
            and w not in _ENGLISH_GRAMMAR_ANCHORS
            and w not in TRUE_ENGLISH_LOANWORDS
            and re.search(r"(?:aa|ii|uu|bh|dh|gh|kh|ph|chh|zh|aan$|ein$|oon$|iyaa$)", w)
            for w in words
        )
    )
    if has_hinglish_morph:
        hi_score = max(hi_score, 1)
        has_non_eng_indic = True

    is_hinglish = (
        hi_score >= 1
        and (
            has_strong_hi_verb
            or (has_non_eng_indic and en_score <= hi_score + 1)
            or en_score < hi_score
        )
    )
    return {"score": hi_score, "english_score": en_score, "is_hinglish": is_hinglish}


def _clause_to_devanagari(clause: str, force_hinglish: Optional[bool] = None) -> str:
    """Translates one clause from Hinglish/code-mixed script cleanly to Devanagari."""
    if not clause or not re.search(r"[a-zA-Z]", clause):
        return clause

    cls_info = score_clause_hinglish(clause)
    use_hinglish = cls_info["is_hinglish"] if force_hinglish is None else bool(force_hinglish)
    if not use_hinglish:
        return clause

    # Apply multi-word Hinglish poetic compounds & user-trained compounds first
    out = re.sub(r"\breham-?o-?karam\b|\braham-?o-?karam\b", "रहम-ओ-करम", clause, flags=re.IGNORECASE)
    if _USER_ROMAN_COMPOUND_REGEX is not None:
        out = _USER_ROMAN_COMPOUND_REGEX.sub(
            lambda m: _USER_ROMAN_COMPOUNDS.get(m.group(0).lower(), m.group(0)),
            out,
        )
    for pat, repl in HINGLISH_COMPOUNDS:
        out = re.sub(pat, repl, out, flags=re.IGNORECASE)

    def _tok_repl(m: re.Match) -> str:
        tok = m.group(0)
        low = tok.lower()
        # Note: treat true English loanwords thoughtfully inside Indic clauses (natural phonetic Indic spelling)
        if low in TRUE_ENGLISH_LOANWORDS:
            return TRUE_ENGLISH_LOANWORDS[low][0]
        if low in HOMOGRAPH_DEVANAGARI:
            return HOMOGRAPH_DEVANAGARI[low]
        if low in FULL_HINGLISH_LEXICON:
            return FULL_HINGLISH_LEXICON[low]
        return _syllabic_word_to_devanagari(low)

    converted = re.sub(r"\b[a-zA-Z]+\b", _tok_repl, out)
    if _USER_DEVANAGARI_REGEX is not None:
        converted = _USER_DEVANAGARI_REGEX.sub(
            lambda m: _USER_DEVANAGARI_OVERRIDES.get(unicodedata.normalize("NFC", m.group(0)), m.group(0)),
            unicodedata.normalize("NFC", converted),
        )
    return converted


def _clause_to_en_in(clause: str, dev_fallback: Optional[str] = None) -> str:
    """Produces Indian-phonetic Roman respelling for en-IN-* voices with zero raw Devanagari."""
    clean = unicodedata.normalize("NFC", clause or "")
    if not clean.strip():
        return clean

    cls_info = score_clause_hinglish(clean)
    has_dev = bool(re.search(r"[\u0900-\u097F]", clean))
    if not has_dev and not cls_info["is_hinglish"]:
        return clean

    # Map every Devanagari word first, or bridge cleanly via clause words
    def _en_tok(m: re.Match) -> str:
        tok = m.group(0)
        low = tok.lower()
        if low in HOMOGRAPH_EN_IN:
            return HOMOGRAPH_EN_IN[low]
        if low in TRUE_ENGLISH_LOANWORDS:
            return TRUE_ENGLISH_LOANWORDS[low][2]
        dev_word = FULL_HINGLISH_LEXICON.get(low)
        if dev_word and dev_word in D2R_WORD_DICT:
            return D2R_WORD_DICT[dev_word]
        # Lengthen final Hinglish -i -> -ee for clear Indian vowel cadence without touching English loanwords
        if (dev_word or (cls_info["is_hinglish"] and low not in _ENGLISH_GRAMMAR_ANCHORS)) and len(low) >= 4 and low.endswith("i") and not low.endswith(("ei", "ai", "oi", "ui", "yi")):
            return tok[:-1] + "ee"
        return tok

    work = clean
    if has_dev:
        from backend.reader_accent import canonicalize_poetic_devanagari
        work = devanagari_to_roman_hinglish(canonicalize_poetic_devanagari(normalize_nuqtas(work)))
    work = re.sub(r"\b(?:be|bay)[-\s]?(?:rahm|rahem|rehm|raham|reham)\b", "bayrehem", work, flags=re.IGNORECASE)
    work = re.sub(r"\b(?:berahm|beraham|berahem|bereham|berehm|bayrahem|bayrehm)\b", "bayrehem", work, flags=re.IGNORECASE)
    work = re.sub(r"\b[a-zA-Z]+\b", _en_tok, work)
    work = re.sub(r"([a-zA-Z])-e-([a-zA-Z])", r"\1 ay \2", work, flags=re.IGNORECASE)
    return work


_CTX_GUARD = threading.local()


def transliterate_hinglish_line(
    line: str,
    target_script: str = "hindi",
    *,
    use_cache: bool = True,
    poetic_pauses: bool = True,
    force_hinglish: Optional[bool] = None,
    use_contextual: bool = True,
) -> str:
    """
    4-tier context-aware Hinglish transliterator (< 1ms cached).
    `target_script`:
      - 'hindi' / 'hi_neural': Nuqta-exact Devanagari
      - 'xtts': Halant-free smooth NFC Devanagari
      - 'urdu' / 'ur': Perso-Arabic Urdu Nastaliq
      - 'hinglish' / 'en_in': Calibrated Indian-phonetic Roman (zero raw Devanagari)
    When `poetic_pauses=True`, applies mushaira breath pauses on Hinglish/Indic poetic lines
    while preserving genuine English lines untouched.
    Never mutates caller state; intended for silent spoken buffers and API preview.
    """
    global _PENDING_FLUSH
    raw = unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", line or "")).strip()
    if not raw:
        return raw

    tgt = (target_script or "hindi").strip().lower()
    if tgt in ("hindi", "hi", "hi_neural", "hi_in_sahityik", "hi_in_jay"):
        tgt_norm = "hindi"
    elif tgt in ("urdu", "ur", "ur_script", "ur_in", "ur_pk"):
        tgt_norm = "urdu"
    elif tgt in ("hinglish", "en_in", "en_in_roman", "roman"):
        tgt_norm = "hinglish"
    elif tgt in ("xtts", "xtts_v2"):
        tgt_norm = "xtts"
    else:
        tgt_norm = "hindi"

    _load_disk_cache()
    cache_key = f"{_CACHE_VERSION}::{int(bool(poetic_pauses))}::{int(force_hinglish is True)}::{int(bool(use_contextual))}::{tgt_norm}::{raw}"
    if use_cache:
        with _CACHE_LOCK:
            cached = _LINE_CACHE.get(cache_key)
            if cached is not None:
                return cached

    if use_contextual and not getattr(_CTX_GUARD, "active", False) and re.search(r"[a-zA-Z]", raw) and tgt_norm in ("hindi", "urdu", "xtts"):
        _CTX_GUARD.active = True
        try:
            from backend.contextual_transliterator import transliterate_couplet_contextual
            ctx_res = transliterate_couplet_contextual(
                raw,
                poetic_pauses=poetic_pauses,
                force_hinglish=force_hinglish,
            )
            if tgt_norm == "urdu":
                result = ctx_res["urdu"]
            elif tgt_norm == "xtts":
                result = re.sub(r"\u094d(?=[\s।,!?\.—\-…]|$)", "", ctx_res["hindi"])
            else:
                result = ctx_res["hindi"]
            result = re.sub(r"[ \t]+", " ", result).strip()
            if use_cache:
                with _CACHE_LOCK:
                    _LINE_CACHE[cache_key] = result
                    _PENDING_FLUSH += 1
                    if _PENDING_FLUSH >= 16:
                        _save_disk_cache_if_needed()
            return result
        finally:
            _CTX_GUARD.active = False

    # Determine overall line Hinglish context so short trailing clauses like 'nahi hoon main' stay grounded
    line_is_hinglish = True if force_hinglish is True else (False if force_hinglish is False else score_clause_hinglish(raw)["is_hinglish"])

    from backend.reader_accent import apply_poetic_pauses, canonicalize_poetic_devanagari

    # Split at major punctuation while keeping delimiters cleanly
    parts = re.split(r"([,;।\.\?!…،؛؟]+)", raw)
    if tgt_norm == "hinglish":
        out_parts = [
            p if re.fullmatch(r"[,;।\.\?!…،؛؟]+", p) else _clause_to_en_in(p)
            for p in parts if p
        ]
        result = "".join(out_parts).replace("।", ".").replace("،", ",").replace("…", "...")
        has_dev_src = bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", raw))
        if poetic_pauses and (line_is_hinglish or has_dev_src):
            result = apply_poetic_pauses(result, script_type="hinglish", insert_pauses=True)
    else:
        dev_parts = [
            p if re.fullmatch(r"[,;।\.\?!…،؛؟]+", p) else _clause_to_devanagari(p, force_hinglish=True if line_is_hinglish else None)
            for p in parts if p
        ]
        dev_line = canonicalize_poetic_devanagari(normalize_nuqtas("".join(dev_parts)))
        if _USER_DEVANAGARI_REGEX is not None:
            dev_line = _USER_DEVANAGARI_REGEX.sub(
                lambda m: _USER_DEVANAGARI_OVERRIDES.get(unicodedata.normalize("NFC", m.group(0)), m.group(0)),
                unicodedata.normalize("NFC", dev_line),
            )
            dev_line = canonicalize_poetic_devanagari(dev_line)
        has_indic_chars = bool(re.search(r"[\u0900-\u097F]", dev_line))
        if poetic_pauses and (line_is_hinglish or has_indic_chars):
            dev_line = apply_poetic_pauses(dev_line, script_type="hindi", insert_pauses=True)

        if tgt_norm == "urdu":
            if not line_is_hinglish and not has_indic_chars:
                result = dev_line
            else:
                # Replace true English Devanagari loanwords directly with Urdu spellings before char fallback
                work = dev_line
                for _, (dev_w, ur_w, _) in TRUE_ENGLISH_LOANWORDS.items():
                    if dev_w in work:
                        work = work.replace(dev_w, ur_w)
                # Preserve poetic pauses with Urdu Nastaliq comma ('،') & clean ellipsis ('…')
                result = devanagari_to_urdu_script(work)
                result = result.replace(",", "،")
                if poetic_pauses:
                    result = apply_poetic_pauses(result, script_type="urdu", insert_pauses=True)
        elif tgt_norm == "xtts":
            result = re.sub(r"\u094d(?=[\s।,!?\.—\-…]|$)", "", dev_line)
        else:
            result = dev_line

    result = re.sub(r"[ \t]+", " ", result).strip()
    if use_cache:
        with _CACHE_LOCK:
            _LINE_CACHE[cache_key] = result
            _PENDING_FLUSH += 1
            if _PENDING_FLUSH >= 16:
                _save_disk_cache_if_needed()
    return result


def sync_trained_phonetic_rules(
    rules: Optional[Dict[str, str]] = None,
    *,
    flush_disk: bool = True,
) -> int:
    """
    Synchronizes user-taught & canonical voice phonetics (`data/pronunciation_fixes.json` +
    `data/jay_memory.json`) into the Hinglish-to-Hindi/Urdu Translator while enforcing
    hard-J vs explicit-Z preservation and clearing stale line caches immediately.
    """
    global _USER_ROMAN_COMPOUND_REGEX, _USER_DEVANAGARI_REGEX, _PENDING_FLUSH

    merged: Dict[str, str] = {}
    if rules is None:
        if JAY_MEMORY_FILE.exists():
            try:
                raw_jm = json.loads(JAY_MEMORY_FILE.read_text(encoding="utf-8"))
                td = raw_jm.get("talaffuz_dictionary", {})
                if isinstance(td, dict):
                    for k, v in td.items():
                        merged[unicodedata.normalize("NFC", str(k).strip())] = unicodedata.normalize("NFC", str(v).strip())
            except Exception:
                pass
        if PRONUNCIATION_FIXES_FILE.exists():
            try:
                raw_pf = json.loads(PRONUNCIATION_FIXES_FILE.read_text(encoding="utf-8"))
                if isinstance(raw_pf, dict):
                    for k, v in raw_pf.items():
                        merged[unicodedata.normalize("NFC", str(k).strip())] = unicodedata.normalize("NFC", str(v).strip())
            except Exception:
                pass
    else:
        for k, v in rules.items():
            merged[unicodedata.normalize("NFC", str(k).strip())] = unicodedata.normalize("NFC", str(v).strip())

    with _CACHE_LOCK:
        FULL_HINGLISH_LEXICON.clear()
        FULL_HINGLISH_LEXICON.update(_BASE_HINGLISH_LEXICON)
        _USER_ROMAN_COMPOUNDS.clear()
        _USER_DEVANAGARI_OVERRIDES.clear()

        for k_raw, v_raw in merged.items():
            if not k_raw or not v_raw:
                continue
            k_nfc = unicodedata.normalize("NFC", k_raw)
            v_nfc = unicodedata.normalize("NFC", v_raw)
            has_hi_z = ("\u095b" in v_nfc or "\u091c\u093c" in v_nfc)
            is_latin_only = bool(re.search(r"[a-zA-Z]", k_nfc)) and not bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", k_nfc))
            is_dev_only = bool(re.search(r"[\u0900-\u097F]", k_nfc)) and not bool(re.search(r"[a-zA-Z\u0600-\u06FF]", k_nfc))

            # Enforce hard-J vs explicit-Z rule consistently across translation agent
            if is_latin_only and "z" not in k_nfc.lower() and (has_hi_z or "z" in v_nfc.lower()):
                continue
            if is_dev_only and ("\u095b" not in k_nfc and "\u091c\u093c" not in k_nfc) and (has_hi_z or "z" in v_nfc.lower()):
                continue

            if re.fullmatch(r"[a-zA-Z]+", k_nfc):
                if re.search(r"[\u0900-\u097F]", v_nfc):
                    FULL_HINGLISH_LEXICON[k_nfc.lower()] = v_nfc
            elif is_latin_only:
                _USER_ROMAN_COMPOUNDS[k_nfc.lower()] = v_nfc
            elif is_dev_only and re.search(r"[\u0900-\u097F]", v_nfc):
                _USER_DEVANAGARI_OVERRIDES[k_nfc] = v_nfc

        if _USER_ROMAN_COMPOUNDS:
            pats = [re.escape(k) for k in sorted(_USER_ROMAN_COMPOUNDS.keys(), key=len, reverse=True)]
            _USER_ROMAN_COMPOUND_REGEX = re.compile(r"\b(?:" + "|".join(pats) + r")\b", re.IGNORECASE)
        else:
            _USER_ROMAN_COMPOUND_REGEX = None

        if _USER_DEVANAGARI_OVERRIDES:
            pats = [re.escape(k) for k in sorted(_USER_DEVANAGARI_OVERRIDES.keys(), key=len, reverse=True)]
            _USER_DEVANAGARI_REGEX = re.compile(
                r"(?<![\u0900-\u097F\u0600-\u06FF\w])(?:" + "|".join(pats) + r")(?![\u0900-\u097F\u0600-\u06FF\w])"
            )
        else:
            _USER_DEVANAGARI_REGEX = None

        _LINE_CACHE.clear()
        _PENDING_FLUSH = 0
        if flush_disk and HINGLISH_CACHE_FILE.exists():
            try:
                HINGLISH_CACHE_FILE.write_text("{}", encoding="utf-8")
            except Exception:
                pass

    return len(_USER_ROMAN_COMPOUNDS) + len(_USER_DEVANAGARI_OVERRIDES) + len(FULL_HINGLISH_LEXICON)


def init_hinglish_engine_cache() -> int:
    """Syncs trained voice phonetics into translator & preloads disk cache at FastAPI startup."""
    sync_trained_phonetic_rules(flush_disk=False)
    _load_disk_cache()
    return len(_LINE_CACHE)


def flush_hinglish_engine_cache() -> None:
    """Flushes dirty line entries cleanly to disk."""
    _save_disk_cache_if_needed()
