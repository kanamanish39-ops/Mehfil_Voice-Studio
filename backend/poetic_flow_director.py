"""
Mehfil Voice Studio - Context-Aware Poetic Flow Director & Spelling Healer
========================================================================
Analyzes the full poem holistically before TTS synthesis and delivers:

Stage A (`heal_poetic_spelling` / `healPoeticSpelling`):
  Detects and heals 4 error classes before speaking while protecting intentional
  folk/classical poetic license, takhallus pen names, user rejections, and saved
  `pronunciation_memory.json` rules (User Memory ALWAYS wins):
    1. Typos, dropped matras & gemination (`मोहबत`->`मोहब्बत`, `खमोशी`->`ख़ामोशी`,
       `दिल की भात`->`दिल की बात`, `अधूरी कहनी`->`अधूरी कहानी`)
    2. Contextual homophone & script disambiguation (`शेर` poetry vs lion -> `शे'र` /
       Urdu `شعر` vs `شیر`, `وکت`->`وقت`, `گزل`->`غزل`, `اشک` vs `عشق`, `कि/की`, `में/मैं`, `है/हैं`)
    3. Broken word splits & accidental word joins (`ख़ा मोशी`->`ख़ामोशी`, `दिलकीबात`->`दिल की बात`)
    4. Poetic License & Takhallus Whitelist preservation (`नैन`, `हियरा`, `मोहे`, `सैयाँ`, etc.)

Stage B (`plan_poetic_flow` / `planPoeticFlow`):
  Generates a holistic Line-by-Line Recitation Performance Plan detecting:
    - `poem_structure`: ghazal | nazm | muktak | free_verse
    - Enjambment vs complete thought (`pause_after_ms` ~180ms vs 650-800ms setup vs 1300-1600ms sher punchline)
    - Long-line (>7 words) syntactic `waqfa_chunks` (180-260ms breath pause, never splitting case markers)
    - Punchline deceleration (`-4%` to `-6%`), emotional anchor `emphasis_words`, and `120ms` micro-anticipation
      breath markers (respecting Kavya's locked neutral baseline).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import backend.config  # noqa: F401 - initialize config cleanly before emotion_engine/phonetic_memory
from backend.phonetic_memory import list_memory_rules
from backend.talaffuz_cleaner import DEFAULT_CLEANER

_HAS_DEV_RE = re.compile(r"[\u0900-\u097F]")
_HAS_UR_RE = re.compile(r"[\u0600-\u06FF]")
_HAS_LAT_RE = re.compile(r"[A-Za-z]")
_WORD_CHAR_CLASS = r"[\w'\u2019\u02BC\u0900-\u097F\u0600-\u06FF]"
_WORD_TOKEN_RE = re.compile(r"[\w'\u2019\u02BC\u0900-\u097F\u0600-\u06FF]+")

# Forward-binding tokens (never split immediately AFTER these, e.g., never "के, पीछे" or "हर, लम्हा")
_WAQFA_NO_PAUSE_AFTER: Set[str] = {
    "और", "के", "की", "का", "एक", "हर", "कुछ", "कोई", "सब", "बहुत", "न", "ना",
    "ये", "यह", "वो", "वह", "इस", "उस", "मेरे", "मेरी", "मेरा", "तेरे", "तेरी", "तेरा",
    "अपने", "अपनी", "अपना", "किसी", "बिना", "बग़ैर",
    "اور", "کے", "کی", "کا", "ایک", "ہر", "کچھ", "کوئی", "سب", "بہت", "نہ",
    "یہ", "وہ", "اس", "میرے", "تیرے", "اپنے", "کسی", "بغیر",
}
_WAQFA_NO_PAUSE_BEFORE: Set[str] = {
    "के", "की", "का", "में", "से", "को", "पर", "ने", "तक", "सी", "सा", "भी", "ही",
    "है", "हैं", "हूँ", "हो", "नहीं", "न", "मत", "था", "थी", "थे", "गया", "गई", "गए",
    "रहा", "रही", "रहे", "कर", "जाए", "पाए",
    "کے", "کی", "کا", "میں", "سے", "کو", "پر", "نے", "تک", "سی", "سا", "بھی", "ہی",
    "ہے", "ہیں", "ہوں", "ہو", "نہیں", "نہ", "مت", "تھا", "تھی", "تھے", "گیا", "گئی", "گئے",
    "رہا", "رہی", "کر",
}
_WAQFA_PREFERRED_BREAK_AFTER: Set[str] = {
    "में", "से", "को", "पर", "तक", "लिए", "बाद", "पहले", "तरह", "साथ", "बिना", "बग़ैर",
    "भी", "ही", "तो", "लेकिन", "मगर", "फिर", "है", "हैं", "था", "थी", "थे",
    "میں", "سے", "کو", "پر", "تک", "لیے", "بعد", "پہلے", "طرح", "ساتھ", "بغیر",
    "بھی", "ہی", "تو", "لیکن", "مگر", "پھر",
}

# Preserve intentional classical/folk poetic diction & regional Braj/Awadhi/Punjabi forms
POETIC_LICENSE_WHITELIST: Set[str] = {
    "नैन", "नैनन", "नैना", "नयना", "हियरा", "हिये", "हिय", "मोहे", "तोहे", "तौ", "तोर",
    "मोरा", "मोरी", "तोरी", "सैयाँ", "सैयां", "पिया", "पिय", "पीतम", "प्रीतम", "बलमा",
    "बालम", "साजन", "सजन", "अँखियाँ", "अखियाँ", "अँखिया", "निगोड़ी", "बैरन", "पनघट",
    "साँवरिया", "जिया", "बिरहा", "विरहा", "जोगन", "जोगी", "पीर", "बावरी", "बावरा",
    "मीत", "सजनी", "बिछोह", "काहे", "भई", "भये", "भयो", "आवत", "जावत", "देखत", "सुनत",
    "जानत", "रहत", "लागत", "कहत", "सुध", "बुध", "बिसराई", "बिसराए", "रैन", "रैना",
    "मोर", "चकोर", "अंगना", "बदरा", "कारी", "साँझ", "भोर", "चुनरी", "घूँघट", "अंचरा",
    "نین", "نینا", "پیا", "سجن", "ساجن", "جیا", "برہا", "جوگن", "جوگی", "میت", "سجنی",
    "موہے", "تورے", "رہت", "دیکھت",
}

KNOWN_TAKHALUS: Set[str] = {
    "ग़ालिब", "मीर", "फ़ैज़", "फ़राज़", "जौन", "साहिर", "गुलज़ार", "कबीर", "रहीम", "तुलसी",
    "सूर", "मीरा", "ज़फ़र", "दाग़", "इक़बाल", "मोमिन", "दर्द", "क़तील", "निदा", "वसीम",
    "राहत", "बशीर", "अदम", "मजरूह", "कैफ़ी", "शहरयार", "परवीन", "अमृता", "दुष्यंत",
    "غالب", "میر", "فیض", "فراز", "جون", "ساحر", "گلزار", "ظفر", "داغ", "اقبال", "مومن",
    "درد", "قتیل", "ندا", "وسیم", "راحت", "مجروح", "کیفی", "پروین",
}

# Class 1: Devanagari typos, dropped matras, gemination & nuqta healing
_DEV_TYPO_MAP: Dict[str, Tuple[str, str, str]] = {
    # (corrected, reason, confidence)
    "मोहबत": ("मोहब्बत", "Missing gemination ('ब्ब') — healed for natural pronunciation", "high"),
    "मुहबत": ("मोहब्बत", "Missing gemination & vowel normalization — healed for recitation", "high"),
    "महोब्बत": ("मोहब्बत", "Vowel transposition in 'मोहब्बत' — healed", "high"),
    "खमोशी": ("ख़ामोशी", "Missing matra & nuqta — healed for accurate recitation", "high"),
    "ख़मोशी": ("ख़ामोशी", "Missing 'आ' matra in 'ख़ामोशी' — healed", "high"),
    "खामोशी": ("ख़ामोशी", "Missing Urdu nuqta (ख़) in 'ख़ामोशी'", "high"),
    "खामोषी": ("ख़ामोशी", "Spelling slip in 'ख़ामोशी' — healed", "high"),
    "खमोश": ("ख़ामोश", "Missing matra & nuqta in 'ख़ामोश' — healed", "high"),
    "ख़मोश": ("ख़ामोश", "Missing 'आ' matra in 'ख़ामोश' — healed", "high"),
    "खामोश": ("ख़ामोश", "Missing Urdu nuqta (ख़) in 'ख़ामोश'", "high"),
    "इंतजार": ("इंतज़ार", "Missing Urdu nuqta (ज़) in 'इंतज़ार'", "high"),
    "इन्तेजार": ("इंतज़ार", "Orthographic spelling & nuqta healed to 'इंतज़ार'", "high"),
    "इन्तजार": ("इंतज़ार", "Orthographic spelling & nuqta healed to 'इंतज़ार'", "high"),
    "इंतेज़ार": ("इंतज़ार", "Vowel spelling healed to 'इंतज़ार'", "high"),
    "जिन्दगी": ("ज़िंदगी", "Nuqta & anusvara normalized to 'ज़िंदगी'", "high"),
    "जिंदगी": ("ज़िंदगी", "Missing Urdu nuqta (ज़) in 'ज़िंदगी'", "high"),
    "ज़िन्दगी": ("ज़िंदगी", "Normalized conjunct to crisp spoken 'ज़िंदगी'", "medium"),
    "महफिल": ("महफ़िल", "Missing Urdu nuqta (फ़) in 'महफ़िल'", "high"),
    "मेहफिल": ("महफ़िल", "Typo 'मेहफिल' healed to 'महफ़िल'", "high"),
    "मेहफ़िल": ("महफ़िल", "Typo 'मेहफ़िल' healed to 'महफ़िल'", "high"),
    "महेफिल": ("महफ़िल", "Extra matra typo healed to 'महफ़िल'", "high"),
    "गजल": ("ग़ज़ल", "Missing Urdu nuqtas (ग़ / ज़) in 'ग़ज़ल'", "high"),
    "गज़ल": ("ग़ज़ल", "Missing uvular nuqta (ग़) in 'ग़ज़ल'", "high"),
    "ग़जल": ("ग़ज़ल", "Missing alveolar nuqta (ज़) in 'ग़ज़ल'", "high"),
    "हकीकत": ("हक़ीक़त", "Missing Urdu nuqtas (क़) in 'हक़ीक़त'", "high"),
    "हक़िकत": ("हक़ीक़त", "Shortened vowel matra healed to 'हक़ीक़त'", "high"),
    "हकीक़त": ("हक़ीक़त", "Missing Urdu nuqta (क़) in 'हक़ीक़त'", "high"),
    "तनहाई": ("तन्हाई", "Normalized conjunct spelling to 'तन्हाई'", "high"),
    "तनहाइ": ("तन्हाई", "Dropped final long vowel healed to 'तन्हाई'", "high"),
    "तन्हाइ": ("तन्हाई", "Dropped final long vowel healed to 'तन्हाई'", "high"),
    "तन्हाय": ("तन्हाई", "Ending typo healed to 'तन्हाई'", "high"),
    "बेवफा": ("बेवफ़ा", "Missing nuqta (फ़) in 'बेवफ़ा'", "high"),
    "बेवफाई": ("बेवफ़ाई", "Missing nuqta (फ़) in 'बेवफ़ाई'", "high"),
    "खूबसूरत": ("ख़ूबसूरत", "Missing uvular nuqta (ख़) in 'ख़ूबसूरत'", "high"),
    "खुबसूरत": ("ख़ूबसूरत", "Shortened vowel & nuqta healed to 'ख़ूबसूरत'", "high"),
    "ख़ुबसूरत": ("ख़ूबसूरत", "Shortened vowel matra healed to 'ख़ूबसूरत'", "high"),
    "ख्वाहिश": ("ख़्वाहिश", "Missing uvular nuqta (ख़) in 'ख़्वाहिश'", "high"),
    "ख्वाइश": ("ख़्वाहिश", "Missing 'ह' & nuqta healed to 'ख़्वाहिश'", "high"),
    "ख़्वाइश": ("ख़्वाहिश", "Missing 'ह' healed to 'ख़्वाहिश'", "high"),
    "खवाहिश": ("ख़्वाहिश", "Broken half-ख्व healed to 'ख़्वाहिश'", "high"),
    "जज्बात": ("जज़्बात", "Missing nuqta (ज़) in 'जज़्बात'", "high"),
    "ज़ज़्बात": ("जज़्बात", "Over-dotted initial 'ज' corrected to 'जज़्बात'", "high"),
    "जज़बात": ("जज़्बात", "Missing virama in 'जज़्बात' — healed", "high"),
    "कयामत": ("क़यामत", "Missing uvular nuqta (क़) in 'क़यामत'", "high"),
    "कियामत": ("क़यामत", "Misspelled vowel/nuqta healed to 'क़यामत'", "high"),
    "फरियाद": ("फ़रियाद", "Missing nuqta (फ़) in 'फ़रियाद'", "high"),
    "फर्याद": ("फ़रियाद", "Misspelled 'फ़रियाद' — healed", "high"),
    "वक्त": ("वक़्त", "Missing uvular nuqta (क़) in 'वक़्त'", "high"),
    "वकत": ("वक़्त", "Missing virama & nuqta healed to 'वक़्त'", "high"),
    "जख्म": ("ज़ख़्म", "Missing nuqtas (ज़ / ख़) in 'ज़ख़्म'", "high"),
    "ज़ख्म": ("ज़ख़्म", "Missing uvular nuqta (ख़) in 'ज़ख़्म'", "high"),
    "सिर्फ": ("सिर्फ़", "Missing nuqta (फ़) in 'सिर्फ़'", "high"),
    "अफसाना": ("अफ़साना", "Missing nuqta (फ़) in 'अफ़साना'", "high"),
    "मुकद्दर": ("मुक़द्दर", "Missing uvular nuqta (क़) in 'मुक़द्दर'", "high"),
    "मुकदर": ("मुक़द्दर", "Missing gemination & nuqta healed to 'मुक़द्दर'", "high"),
    "तसवुर": ("तसव्वुर", "Missing gemination ('व्व') healed to 'तसव्वुर'", "high"),
    "तसव्वूर": ("तसव्वुर", "Vowel length typo healed to 'तसव्वुर'", "high"),
    "तबसुम": ("तबस्सुम", "Missing gemination ('स्स') healed to 'तबस्सुम'", "high"),
    "मुसकान": ("मुस्कान", "Missing virama conjunct healed to 'मुस्कान'", "high"),
    "आंसु": ("आँसू", "Dropped final long vowel & chandrabindu healed to 'आँसू'", "high"),
    "आंसू": ("आँसू", "Normalized chandrabindu for natural nasalization", "high"),
    "खुदा": ("ख़ुदा", "Missing uvular nuqta (ख़) in 'ख़ुदा'", "high"),
    "खुद": ("ख़ुद", "Missing uvular nuqta (ख़) in 'ख़ुद'", "high"),
    "ख़ुसि": ("ख़ुशी", "Final vowel/sibilant typo healed to 'ख़ुशी'", "high"),
    "खुशि": ("ख़ुशी", "Vowel/nuqta typo healed to 'ख़ुशी'", "high"),
    "नजर": ("नज़र", "Missing nuqta (ज़) in 'नज़र'", "high"),
    "आवाज": ("आवाज़", "Missing nuqta (ज़) in 'आवाज़'", "high"),
    "अंदाज": ("अंदाज़", "Missing nuqta (ज़) in 'अंदाज़'", "high"),
    "गुजारिश": ("गुज़ारिश", "Missing nuqta (ज़) in 'गुज़ारिश'", "high"),
    "ख्वाब": ("ख़्वाब", "Missing uvular nuqta (ख़) in 'ख़्वाब'", "high"),
    "खियाल": ("ख़याल", "Typo & nuqta healed to 'ख़याल'", "high"),
    "खयाल": ("ख़याल", "Missing uvular nuqta (ख़) in 'ख़याल'", "high"),
    "मुसल्सल": ("मुसलसल", "Vowel cadence normalized to 'मुसलसल'", "medium"),
    "अलफ़ाज़": ("अल्फ़ाज़", "Conjunct healed to 'अल्फ़ाज़'", "high"),
    "अल्फाज़": ("अल्फ़ाज़", "Missing nuqta (फ़) in 'अल्फ़ाज़'", "high"),
    "अल्फाज": ("अल्फ़ाज़", "Missing nuqtas (फ़ / ज़) in 'अल्फ़ाज़'", "high"),
    "लफ्ज": ("लफ़्ज़", "Missing nuqtas (फ़ / ज़) in 'लफ़्ज़'", "high"),
    "लफ्ज़": ("लफ़्ज़", "Missing nuqta (फ़) in 'लफ़्ज़'", "high"),
    "लफ़्ज": ("लफ़्ज़", "Missing nuqta (ज़) in 'लफ़्ज़'", "high"),
    "फर्क": ("फ़र्क़", "Missing nuqtas (फ़ / क़) in 'फ़र्क़'", "high"),
    "फ़र्क": ("फ़र्क़", "Missing final uvular nuqta (क़) in 'फ़र्क़'", "high"),
    "दस्तुर": ("दस्तूर", "Shortened vowel matra healed to 'दस्तूर'", "high"),
    "गुरुर": ("ग़ुरूर", "Shortened vowel & missing nuqta healed to 'ग़ुरूर'", "high"),
    "गुरूर": ("ग़ुरूर", "Missing uvular nuqta (ग़) in 'ग़ुरूर'", "high"),
    "काबिल": ("क़ाबिल", "Missing uvular nuqta (क़) in 'क़ाबिल'", "high"),
    "नज्म": ("नज़्म", "Missing nuqta (ज़) in 'नज़्म'", "high"),
    "शायरि": ("शायरी", "Dropped final long vowel healed to 'शायरी'", "high"),
    "शाइरी": ("शायरी", "Normalized spelling to 'शायरी'", "high"),
    "मे": ("में", "Dropped anusvara in Hindi postposition 'में'", "high"),
}

# Urdu Nastaliq typo dictionary
_URDU_TYPO_MAP: Dict[str, Tuple[str, str, str]] = {
    "وکت": ("وقت", "Urdu spelling slip ('وکت' -> 'وقت') healed", "high"),
    "گزل": ("غزل", "Urdu spelling slip ('گزل' -> 'غزل') healed", "high"),
    "جخم": ("زخم", "Urdu spelling slip ('جخم' -> 'زخم') healed", "high"),
    "مکدر": ("مقدر", "Urdu spelling slip ('مکدر' -> 'مقدر') healed", "high"),
    "کسمت": ("قسمت", "Urdu spelling slip ('کسمت' -> 'قسمت') healed", "high"),
    "کیامت": ("قیامت", "Urdu spelling slip ('کیامت' -> 'قیامت') healed", "high"),
    "انتزار": ("انتظار", "Urdu spelling slip ('انتزار' -> 'انتظار') healed", "high"),
    "انتضار": ("انتظار", "Urdu spelling slip ('انتضار' -> 'انتظار') healed", "high"),
    "لفز": ("لفظ", "Urdu spelling slip ('لفز' -> 'لفظ') healed", "high"),
    "الفاز": ("الفاظ", "Urdu spelling slip ('الفاز' -> 'الفاظ') healed", "high"),
    "حکیکت": ("حقیقت", "Urdu spelling slip ('حکیکت' -> 'حقیقت') healed", "high"),
    "مہبت": ("محبت", "Urdu spelling slip ('مہبت' -> 'محبت') healed", "high"),
    "کھواب": ("خواب", "Urdu spelling slip ('کھواب' -> 'خواب') healed", "high"),
    "خاموشي": ("خاموشی", "Arabic Yeh normalized to Urdu 'خاموشی'", "high"),
    "زندگي": ("زندگی", "Arabic Yeh normalized to Urdu 'زندگی'", "high"),
    "فریاض": ("فریاد", "Urdu spelling slip ('فریاض' -> 'فریاد') healed", "medium"),
}

# Class 3: Broken word splits (space inserted inside word) & accidental multi-word joins
_BROKEN_SPLIT_PATTERNS: List[Tuple[re.Pattern, str, str]] = [
    (re.compile(r"(?<![\w\u0900-\u097F])(?:ख़ा|ख|खा)\s+मोशी(?![\w\u0900-\u097F])"), "ख़ामोशी", "Re-joined broken word split ('ख़ा मोशी' -> 'ख़ामोशी')"),
    (re.compile(r"(?<![\w\u0900-\u097F])मो\s+हब्बत(?![\w\u0900-\u097F])"), "मोहब्बत", "Re-joined broken word split ('मो हब्बत' -> 'मोहब्बत')"),
    (re.compile(r"(?<![\w\u0900-\u097F])(?:इं|इंत)\s*(?:तज़ार|ज़ार|तजार|जार)(?![\w\u0900-\u097F])"), "इंतज़ार", "Re-joined broken word split to 'इंतज़ार'"),
    (re.compile(r"(?<![\w\u0900-\u097F])(?:त|तन)\s+न्हाई(?![\w\u0900-\u097F])"), "तन्हाई", "Re-joined broken word split ('त न्हाई' -> 'तन्हाई')"),
    (re.compile(r"(?<![\w\u0900-\u097F])ज़िं\s+दगी(?![\w\u0900-\u097F])"), "ज़िंदगी", "Re-joined broken word split ('ज़िं दगी' -> 'ज़िंदगी')"),
    (re.compile(r"(?<![\w\u0900-\u097F])फ़रि\s+याद(?![\w\u0900-\u097F])"), "फ़रियाद", "Re-joined broken word split ('फ़रि याद' -> 'फ़रियाद')"),
    (re.compile(r"(?<![\w\u0900-\u097F])क़\s+यामत(?![\w\u0900-\u097F])"), "क़यामत", "Re-joined broken word split ('क़ यामत' -> 'क़यामत')"),
    (re.compile(r"(?<![\w\u0900-\u097F])मु\s+सलसल(?![\w\u0900-\u097F])"), "मुसलसल", "Re-joined broken word split ('मु सलसल' -> 'मुसलसल')"),
    (re.compile(r"(?<![\w\u0600-\u06FF])خا\s+موشی(?![\w\u0600-\u06FF])"), "خاموشی", "Re-joined broken Urdu split ('خا موشی' -> 'خاموشی')"),
    (re.compile(r"(?<![\w\u0600-\u06FF])مح\s+بت(?![\w\u0600-\u06FF])"), "محبت", "Re-joined broken Urdu split ('مح بت' -> 'محبت')"),
    (re.compile(r"(?<![\w\u0600-\u06FF])ان\s+تظار(?![\w\u0600-\u06FF])"), "انتظار", "Re-joined broken Urdu split ('ان تظار' -> 'انتظار')"),
]

_ACCIDENTAL_JOIN_MAP: Dict[str, Tuple[str, str]] = {
    "दिलकीबात": ("दिल की बात", "Separated accidentally joined words ('दिलकीबात' -> 'दिल की बात')"),
    "दिलकीभात": ("दिल की बात", "Separated joined words & healed context typo ('दिलकीभात' -> 'दिल की बात')"),
    "तेरेबिना": ("तेरे बिना", "Separated accidentally joined words ('तेरेबिना' -> 'तेरे बिना')"),
    "मेरेबिना": ("मेरे बिना", "Separated accidentally joined words ('मेरेबिना' -> 'मेरे बिना')"),
    "तेरेलिए": ("तेरे लिए", "Separated accidentally joined words ('तेरेलिए' -> 'तेरे लिए')"),
    "मेरेलिए": ("मेरे लिए", "Separated accidentally joined words ('मेरेलिए' -> 'मेरे लिए')"),
    "मेरेदिल": ("मेरे दिल", "Separated accidentally joined words ('मेरेदिल' -> 'मेरे दिल')"),
    "तेरेदिल": ("तेरे दिल", "Separated accidentally joined words ('तेरेदिल' -> 'तेरे दिल')"),
    "आँखोंमें": ("आँखों में", "Separated accidentally joined postposition ('आँखोंमें' -> 'आँखों में')"),
    "आंखोंमें": ("आँखों में", "Separated accidentally joined postposition ('आंखोंमें' -> 'आँखों में')"),
    "खामोशीमें": ("ख़ामोशी में", "Separated joined words & restored nuqta ('खामोशीमें' -> 'ख़ामोशी में')"),
    "ख़ामोशीमें": ("ख़ामोशी में", "Separated accidentally joined words ('ख़ामोशीमें' -> 'ख़ामोशी में')"),
    "ज़िंदगीमें": ("ज़िंदगी में", "Separated accidentally joined words ('ज़िंदगीमें' -> 'ज़िंदगी में')"),
    "दिलमें": ("दिल में", "Separated accidentally joined words ('दिलमें' -> 'दिल में')"),
    "वक़्तके": ("वक़्त के", "Separated accidentally joined words ('वक़्तके' -> 'वक़्त के')"),
    "वक्तके": ("वक़्त के", "Separated accidentally joined words ('वक्तके' -> 'वक़्त के')"),
    "دلکیبات": ("دل کی بات", "Separated accidentally joined Urdu words ('دلکیبات' -> 'دل کی بات')"),
    "تیرےبنا": ("تیرے بنا", "Separated accidentally joined Urdu words ('تیرےبنا' -> 'تیرے بنا')"),
}

# Context cues for poetic homophones and contextual disambiguation
_POETRY_SHER_CONTEXT_RE = re.compile(
    r"(?:सुनाता|सुनाऊँ|सुनाऊं|सुनाओ|सुना|अर्ज़|पढ़ा|लिखा|लिखता|ग़ज़ल|गजल|नज़्म|नज्म|शायरी|महफ़िल|महफिल|मुशायरा|बेहर|क़ाफ़िया|काफिया|रदीफ़|दाद|वाह|दिल\s+को\s+छू|मिसरा|"
    r"سنا|سناتا|سناؤں|سناؤ|عرض|پڑھا|لکھا|غزل|نظم|شاعری|محفل|مشاعرہ|بحر|ردیف|داد|واہ|مصرع)",
    re.IGNORECASE,
)
_LION_SHER_CONTEXT_RE = re.compile(
    r"(?:जंगल|दहाड़|दहाड़ा|दहाड़े|शिकार|पिंजरा|पिंजरे|बब्बर|चीता|बाघ|हिरण|वन|शेरनी|جنگل|دھاڑ|شکار|پنجرہ|چیتا|شیرنی)",
    re.IGNORECASE,
)
_BHAAT_AS_BAAT_TRIGGER_RE = re.compile(
    r"(दिल\s+की|मन\s+की|सच्ची|अधूरी|अनकही|आख़िरी|आखिरी|पुरानी|कोई|मेरी|तेरी|अपनी|ये|यह|वो|उसकी)\s+(भात)(?![\w\u0900-\u097F])"
)
_KAHANI_AS_KAHNI_TRIGGER_RE = re.compile(
    r"(अधूरी|अनकही|पुरानी|नई|नयी|मेरी|तेरी|उसकी|हमारी|अपनी|एक|ये|यह|वो)\s+(कहनी)(?![\w\u0900-\u097F])"
)
_TEARS_CONTEXT_UR_RE = re.compile(r"(?:آنکھ|آنکھوں|بہے|بہتے|پونچھے|رونا|رویا|روئی|پلکوں|قطرہ|قطرے|آنسو)", re.IGNORECASE)
_LOVE_CONTEXT_UR_RE = re.compile(r"(?:محبت|عبادت|دیوانہ|جنون|وفا|چاہت|صنم|راہِ|بے پناہ)", re.IGNORECASE)

_COMMON_I_VERBS_AFTER = {"हूँ", "हूं", "अकेला", "अकेली", "रोता", "रोती", "जाता", "जाती", "सोचता", "सोचती", "चाहता", "चाहती", "लिखता", "लिखती", "थक", "ख़ुद"}
_POSTPOSITION_BEFORE_MEN = {"दिल", "रात", "सफ़र", "सफर", "ज़िंदगी", "जिंदगी", "ख़ामोशी", "खामोशी", "तन्हाई", "आँखों", "आंखों", "ज़माने", "जमाने", "महफ़िल", "महफिल", "बातों", "ख़्वाबों", "ख्वाबों", "यादों", "अँधेरे", "अंधेरे", "साए", "वक़्त", "वक्त", "इश्क़", "इश्क", "ग़म", "गम", "दरिया", "जंगल"}
_POSSESSIVE_BEFORE_KI = {"दिल", "ख़ामोशी", "खामोशी", "वक़्त", "वक्त", "मोहब्बत", "मुहब्बत", "इश्क़", "इश्क", "रात", "तन्हाई", "चाँदनी", "चांदनी", "आँखों", "आंखों", "ज़िंदगी", "जिंदगी", "जाने", "आने", "जीने", "मरने", "उनकी", "उसकी", "मन", "सपनों", "यादों"}
_COMPLEMENTIZER_BEFORE_KI = {"कहा", "बोला", "बोली", "लिखा", "सुना", "लगा", "लगता", "समझा", "समझो", "जानता", "जानती", "कहते", "है", "हैं", "था", "थी"}
_PLURAL_HINDI_TOKENS = {"हम", "आँसू", "आंसू", "आँखें", "आंखें", "अल्फ़ाज़", "अल्फाज़", "ख़्वाब", "ख्वाब", "यादें", "बातें", "तारे", "लोग", "ज़ख़्म", "रास्ते", "फ़ासले", "फासले", "लम्हे"}

# Poetic anchor keywords scored higher for emphasis_words
_EMPHASIS_PRIORITY_WORDS: Set[str] = {
    "ख़ामोशी", "ग़ज़ल", "इश्क़", "मोहब्बत", "दर्द", "ज़ख़्म", "आँसू", "वक़्त", "क़यामत",
    "फ़रियाद", "तन्हाई", "ज़िंदगी", "बग़ावत", "इंक़लाब", "आज़ादी", "ख़्वाब", "अधूरी",
    "दिल", "रूह", "महफ़िल", "इंतज़ार", "मुसलसल", "गुज़ारिश", "राज़", "आवाज़", "अल्फ़ाज़",
    "ख़ुदा", "आशियाना", "सन्नाटा", "चाँद", "शाम", "रात", "सफ़र", "क़दम", "बेवफ़ा",
    "क़ाबिल", "नब्ज़", "ज़ंजीरें", "बात", "कहानी",
    "خاموشی", "غزل", "عشق", "محبت", "درد", "زخم", "آنسو", "وقت", "قیامت",
    "فریاد", "تنہائی", "زندگی", "بغاوت", "انقلاب", "خواب", "دل", "روح", "محفل",
    "انتظار", "مسلسل", "گزارش", "راز", "آواز", "الفاظ", "خدا", "سناٹا", "نبض",
}

_FUNCTION_STOPWORDS: Set[str] = {
    "में", "मैं", "मे", "से", "को", "का", "की", "के", "पर", "ने", "तक", "है", "हैं", "हूँ", "हो",
    "था", "थी", "थे", "थीं", "भी", "ही", "तो", "और", "या", "मगर", "लेकिन", "परन्तु", "कि", "जो",
    "ये", "यह", "वो", "वह", "इस", "उस", "एक", "कोई", "कुछ", "सब", "अब", "तब", "जब", "कब",
    "नहीं", "न", "ना", "हम", "तुम", "मैं", "आप", "मेरा", "मेरी", "मेरे", "तेरा", "तेरी", "तेरे",
    "कर", "गया", "गई", "गए", "रहा", "रही", "रहे", "हुआ", "हुई", "हुए", "दिए", "किए", "लिए",
    "میں", "سے", "کو", "کا", "کی", "کے", "پر", "نے", "تک", "ہے", "ہیں", "ہوں", "ہو",
    "تھا", "تھی", "تھے", "بھی", "ہی", "تو", "اور", "یا", "مگر", "لیکن", "کہ", "جو",
    "یہ", "وہ", "اس", "ایک", "کوئی", "کچھ", "سب", "اب", "نہیں", "نہ", "ہم", "تم", "میں",
    "کر", "گیا", "گئی", "گئے", "رہا", "رہی", "ہوا", "ہوئی", "ہوئے",
}

_ENJAMB_TRAILING_WORDS: Set[str] = {
    "का", "के", "की", "में", "पर", "से", "को", "तक", "ने", "लिए", "साथ", "बिना", "बग़ैर",
    "तरह", "जैसा", "जैसी", "जैसे", "और", "या", "कि", "जब", "अगर", "गर", "मगर", "लेकिन",
    "वरना", "क्योंकि", "ताकि", "जो", "जिस", "जिसे", "जिसकी", "जिसका", "जिसके", "जिन",
    "वह", "वो", "ये", "यह", "इस", "उस", "किसी", "अपने", "अपनी", "मेरे", "मेरी", "तेरे", "तेरी",
    "उनके", "उनकी", "उसकी", "उसका", "हमारे", "हमारी",
    "होकर", "करके", "हुए", "हुई", "कर", "देख", "सुन", "कह", "बन", "ले", "दे", "आ", "जा",
    "वाला", "वाले", "वाली",
    "کا", "کے", "کی", "میں", "پر", "سے", "کو", "تک", "نے", "لیے", "ساتھ", "بغیر",
    "طرح", "جیسا", "جیسی", "جیسے", "اور", "یا", "کہ", "جب", "اگر", "مگر", "لیکن", "جو", "جس",
    "وہ", "یہ", "اس", "ہوکر", "کرکے", "ہوئے", "کر",
}

_ENJAMB_NEXT_LEADING_WORDS: Set[str] = {
    "है", "हैं", "हूँ", "था", "थी", "थे", "था,", "गया", "गई", "गए", "रहा", "रही", "रहे",
    "से", "में", "को", "पर", "के", "की", "का", "तक", "लिए", "मगर", "लेकिन", "और", "तो",
    "कि", "भी", "नहीं", "चुपचाप", "आहिस्ता", "टूट", "बिखर", "बदल", "निकल",
    "ہے", "ہیں", "ہوں", "تھا", "تھی", "تھے", "گیا", "گئی", "گئے", "رہا", "رہی",
    "سے", "میں", "کو", "پر", "کے", "کی", "کا", "اور", "مگر", "لیکن",
}


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or ""))


def _load_protected_memory_tokens() -> Set[str]:
    protected: Set[str] = set()
    try:
        rules = list_memory_rules()
    except Exception:
        rules = []
    for rec in rules:
        for k in ("original", "original_word", "phonetic_tts", "paired_devanagari", "paired_urdu"):
            val = _nfc(str(rec.get(k) or "")).strip()
            if val:
                protected.add(val)
                protected.add(val.lower())
    return protected


def _collect_poem_takhallus(lines: List[str]) -> Set[str]:
    """Detects poet pen-names (*takhallus*) in the closing couplet so they are never healed."""
    found: Set[str] = set()
    if not lines:
        return found
    tail_text = "\n".join(lines[-2:])
    for w in _WORD_TOKEN_RE.findall(tail_text):
        wn = _nfc(w)
        if wn in KNOWN_TAKHALUS:
            found.add(wn)
    # Quoted or explicit pen-name signatures (e.g. 'ज़िया', 'अरमान', "... कहे ...")
    for m in re.finditer(r"['\"‘“]([\u0900-\u097F\u0600-\u06FF]+)['\"’”]", tail_text):
        found.add(_nfc(m.group(1)))
    return found


def heal_poetic_spelling(
    text: str,
    *,
    rejected_words: Optional[Iterable[str]] = None,
    accepted_fixes: Optional[Dict[str, str]] = None,
    apply_medium_ids: Optional[Iterable[str]] = None,
    honor_memory: bool = True,
) -> Dict[str, Any]:
    """
    Stage A — Context-Aware Poetic Spelling & Word Healer.
    Inspects full poem holistically before TTS, detects typos/dropped matras,
    contextual homophones (`शेर`/`शे'र`, `وکت`/`وقت`, `گزل`/`غزل`, `اشک`/`عشق`,
    `कि/की`, `में/मैं`), broken word splits & accidental joins, while protecting
    user Pronunciation Memory rules, poetic license words, and takhallus names.
    """
    raw_cleaned = _nfc(DEFAULT_CLEANER.clean(text or ""))
    if not raw_cleaned.strip():
        return {
            "healed_script": raw_cleaned,
            "raw_script": raw_cleaned,
            "corrections": [],
            "suggestions": [],
            "stats": {"high_count": 0, "medium_count": 0, "skipped_by_memory": 0, "skipped_by_user": 0},
        }

    protected_mem = _load_protected_memory_tokens() if honor_memory else set()
    rejected_set: Set[str] = {_nfc(str(w or "")).strip() for w in (rejected_words or []) if str(w or "").strip()}
    rejected_lower: Set[str] = {w.lower() for w in rejected_set}
    accepted_map: Dict[str, str] = {
        _nfc(str(k or "")).strip(): _nfc(str(v or "")).strip()
        for k, v in (accepted_fixes or {}).items()
        if str(k or "").strip() and str(v or "").strip()
    }
    med_opt_in: Set[str] = {str(x) for x in (apply_medium_ids or [])}

    raw_lines = raw_cleaned.splitlines()
    takhallus_set = _collect_poem_takhallus(raw_lines)
    poem_has_poetry_sher = bool(_POETRY_SHER_CONTEXT_RE.search(raw_cleaned))
    poem_has_lion_sher = bool(_LION_SHER_CONTEXT_RE.search(raw_cleaned))

    corrections: List[Dict[str, Any]] = []
    suggestions: List[Dict[str, Any]] = []
    healed_lines: List[str] = []
    stats = {"high_count": 0, "medium_count": 0, "skipped_by_memory": 0, "skipped_by_user": 0}
    seen_entry_keys: Set[Tuple[int, str, str]] = set()

    def _is_protected(tok: str) -> str:
        t = _nfc(tok).strip()
        if t in protected_mem or t.lower() in protected_mem:
            return "memory"
        if t in rejected_set or t.lower() in rejected_lower:
            return "user"
        if t in POETIC_LICENSE_WHITELIST or t in takhallus_set:
            return "license"
        return ""

    def _record_fix(
        line_idx: int,
        orig: str,
        corr: str,
        reason: str,
        confidence: str,
        category: str,
    ) -> Tuple[bool, Dict[str, Any]]:
        fix_id = f"heal_{line_idx}_{len(suggestions)}"
        should_apply = (confidence == "high") or (fix_id in med_opt_in) or (orig in accepted_map)
        final_corr = accepted_map.get(orig, corr)
        rec = {
            "id": fix_id,
            "line_index": line_idx,
            "original": orig,
            "corrected": final_corr,
            "reason": reason,
            "confidence": confidence,
            "category": category,
            "applied_to_tts": bool(should_apply),
        }
        key = (line_idx, orig, final_corr)
        if key not in seen_entry_keys:
            seen_entry_keys.add(key)
            suggestions.append(rec)
            if should_apply:
                corrections.append(rec)
                stats["high_count" if confidence == "high" else "medium_count"] += 1
            else:
                stats["medium_count"] += 1
        return should_apply, rec

    for l_idx, raw_line in enumerate(raw_lines):
        if not raw_line.strip():
            healed_lines.append(raw_line)
            continue

        work = raw_line

        # 1. Broken Word Splits (re-join syllable fractures first)
        for pat, repl, reason in _BROKEN_SPLIT_PATTERNS:
            def _sub_split(m: re.Match, _repl: str = repl, _reason: str = reason) -> str:
                orig = m.group(0)
                why = _is_protected(orig) or _is_protected(_repl)
                if why == "memory":
                    stats["skipped_by_memory"] += 1
                    return orig
                if why in ("user", "license"):
                    stats["skipped_by_user"] += 1
                    return orig
                ok, rec = _record_fix(l_idx, orig, _repl, _reason, "high", "broken_split")
                return rec["corrected"] if ok else orig
            work = pat.sub(_sub_split, work)

        # 2. Contextual multi-word phrase typos ('दिल की भात' -> 'दिल की बात', 'अधूरी कहनी' -> 'अधूरी कहानी')
        def _sub_bhaat(m: re.Match) -> str:
            prefix, bad = m.group(1), m.group(2)
            if _is_protected(bad):
                stats["skipped_by_user"] += 1
                return m.group(0)
            ok, rec = _record_fix(
                l_idx,
                bad,
                "बात",
                "Contextual phrase typo ('भात' -> 'बात') healed for meaning & diction",
                "high",
                "context_phrase",
            )
            return f"{prefix} {rec['corrected']}" if ok else m.group(0)
        work = _BHAAT_AS_BAAT_TRIGGER_RE.sub(_sub_bhaat, work)

        def _sub_kahni(m: re.Match) -> str:
            prefix, bad = m.group(1), m.group(2)
            if _is_protected(bad):
                stats["skipped_by_user"] += 1
                return m.group(0)
            ok, rec = _record_fix(
                l_idx,
                bad,
                "कहानी",
                "Dropped vowel matra in narrative phrase ('कहनी' -> 'कहानी')",
                "high",
                "typo_matra",
            )
            return f"{prefix} {rec['corrected']}" if ok else m.group(0)
        work = _KAHANI_AS_KAHNI_TRIGGER_RE.sub(_sub_kahni, work)

        # 3. Single-token typo healing, accidental joins, homophones & grammar cadence
        matches = list(_WORD_TOKEN_RE.finditer(work))
        tokens = [_nfc(m.group(0)) for m in matches]
        rebuilt: List[str] = []
        cursor = 0

        line_has_poetry_sher = bool(_POETRY_SHER_CONTEXT_RE.search(work))
        line_has_lion_sher = bool(_LION_SHER_CONTEXT_RE.search(work))
        line_has_tears_ur = bool(_TEARS_CONTEXT_UR_RE.search(work))
        line_has_love_ur = bool(_LOVE_CONTEXT_UR_RE.search(work))

        for t_idx, m in enumerate(matches):
            rebuilt.append(work[cursor:m.start()])
            tok = tokens[t_idx]
            prev_tok = tokens[t_idx - 1] if t_idx > 0 else ""
            next_tok = tokens[t_idx + 1] if (t_idx + 1) < len(tokens) else ""
            cursor = m.end()

            why_prot = _is_protected(tok)
            if why_prot == "memory":
                stats["skipped_by_memory"] += 1
                rebuilt.append(tok)
                continue
            if why_prot in ("user", "license"):
                stats["skipped_by_user"] += 1
                rebuilt.append(tok)
                continue

            replacement = tok

            # 3a. User explicit accepted override
            if tok in accepted_map:
                replacement = accepted_map[tok]
                _record_fix(l_idx, tok, replacement, "User accepted spelling correction", "high", "accepted")
            # 3b. Accidental word joins
            elif tok in _ACCIDENTAL_JOIN_MAP:
                corr, reason = _ACCIDENTAL_JOIN_MAP[tok]
                ok, rec = _record_fix(l_idx, tok, corr, reason, "high", "accidental_join")
                if ok:
                    replacement = rec["corrected"]
            # 3c. Devanagari typo & matra dictionary
            elif tok in _DEV_TYPO_MAP:
                corr, reason, conf = _DEV_TYPO_MAP[tok]
                ok, rec = _record_fix(l_idx, tok, corr, reason, conf, "typo_matra")
                if ok:
                    replacement = rec["corrected"]
            # 3d. Urdu typo dictionary
            elif tok in _URDU_TYPO_MAP:
                corr, reason, conf = _URDU_TYPO_MAP[tok]
                ok, rec = _record_fix(l_idx, tok, corr, reason, conf, "urdu_typo")
                if ok:
                    replacement = rec["corrected"]
            # 3e. Contextual Homophone: शेर / شیر (couplet vs lion)
            elif tok in ("शेर", "शेरों"):
                is_lion_ctx = line_has_lion_sher or (poem_has_lion_sher and not line_has_poetry_sher)
                is_poetry_ctx = (line_has_poetry_sher or (poem_has_poetry_sher and not is_lion_ctx))
                if is_poetry_ctx and not is_lion_ctx:
                    corr = "शे'रों" if tok == "शेरों" else "शे'र"
                    ok, rec = _record_fix(
                        l_idx,
                        tok,
                        corr,
                        "Contextual poetry homophone ('शेर' couplet vs lion) — clarifies Hindi/Urdu pronunciation",
                        "high",
                        "homophone",
                    )
                    if ok:
                        replacement = rec["corrected"]
            elif tok in ("شیر", "شیروں"):
                is_lion_ctx = line_has_lion_sher or (poem_has_lion_sher and not line_has_poetry_sher)
                is_poetry_ctx = line_has_poetry_sher or (poem_has_poetry_sher and not is_lion_ctx)
                if is_poetry_ctx and not is_lion_ctx:
                    corr = "شعروں" if tok == "شیروں" else "شعر"
                    ok, rec = _record_fix(
                        l_idx,
                        tok,
                        corr,
                        "Contextual Urdu homograph ('شیر' lion -> 'شعر' couplet)",
                        "high",
                        "homophone",
                    )
                    if ok:
                        replacement = rec["corrected"]
            # 3f. Contextual Urdu swap: اشک (tears) vs عشق (love)
            elif tok == "عشق" and line_has_tears_ur and not line_has_love_ur:
                ok, rec = _record_fix(
                    l_idx,
                    tok,
                    "اشک",
                    "Tears/eye imagery suggests 'اشک' (tears) instead of 'عشق' (love)",
                    "medium",
                    "homophone",
                )
                if ok:
                    replacement = rec["corrected"]
            elif tok == "اشک" and line_has_love_ur and not line_has_tears_ur:
                ok, rec = _record_fix(
                    l_idx,
                    tok,
                    "عشق",
                    "Romantic/devotional imagery suggests 'عشق' (love) instead of 'اشک' (tears)",
                    "medium",
                    "homophone",
                )
                if ok:
                    replacement = rec["corrected"]
            # 3g. Grammatical cadence homophones: में vs मैं
            elif tok == "में" and (t_idx == 0 and next_tok in _COMMON_I_VERBS_AFTER):
                ok, rec = _record_fix(
                    l_idx,
                    tok,
                    "मैं",
                    "1st-person pronoun context ('में' -> 'मैं')",
                    "high",
                    "grammar_cadence",
                )
                if ok:
                    replacement = rec["corrected"]
            elif tok == "मैं" and prev_tok in _POSTPOSITION_BEFORE_MEN:
                ok, rec = _record_fix(
                    l_idx,
                    tok,
                    "में",
                    "Locative postposition context after noun ('मैं' -> 'में')",
                    "high",
                    "grammar_cadence",
                )
                if ok:
                    replacement = rec["corrected"]
            # 3h. Grammatical cadence homophones: कि vs की
            elif tok == "कि" and prev_tok in _POSSESSIVE_BEFORE_KI:
                ok, rec = _record_fix(
                    l_idx,
                    tok,
                    "की",
                    "Possessive genitive context ('कि' -> 'की')",
                    "high",
                    "grammar_cadence",
                )
                if ok:
                    replacement = rec["corrected"]
            elif tok == "की" and prev_tok in _COMPLEMENTIZER_BEFORE_KI and next_tok:
                ok, rec = _record_fix(
                    l_idx,
                    tok,
                    "कि",
                    "Clause complementizer after verb ('की' -> 'कि')",
                    "high",
                    "grammar_cadence",
                )
                if ok:
                    replacement = rec["corrected"]
            # 3i. Grammatical cadence: है vs हैं
            elif tok == "है" and t_idx == len(matches) - 1 and tokens and (tokens[0] == "हम" or prev_tok in _PLURAL_HINDI_TOKENS):
                ok, rec = _record_fix(
                    l_idx,
                    tok,
                    "हैं",
                    "Plural/honorific subject agreement ('है' -> 'हैं')",
                    "medium",
                    "grammar_cadence",
                )
                if ok:
                    replacement = rec["corrected"]
            # 3j. Urdu کہ vs کے vs کی
            elif tok == "کہ" and prev_tok in {"دل", "وقت", "خاموشی", "محبت", "عشق", "رات", "تنہائی", "آنکھوں", "زندگی"}:
                ok, rec = _record_fix(
                    l_idx,
                    tok,
                    "کی",
                    "Urdu possessive context ('کہ' -> 'کی')",
                    "high",
                    "grammar_cadence",
                )
                if ok:
                    replacement = rec["corrected"]
            elif tok in ("کے", "کی") and prev_tok in {"کہا", "بولا", "لکھا", "سنا", "لگتا", "سمجھو"}:
                ok, rec = _record_fix(
                    l_idx,
                    tok,
                    "کہ",
                    "Urdu clause complementizer ('کہ') after verb",
                    "medium",
                    "grammar_cadence",
                )
                if ok:
                    replacement = rec["corrected"]

            rebuilt.append(replacement)

        rebuilt.append(work[cursor:])
        healed_lines.append(_nfc("".join(rebuilt)))

    return {
        "healed_script": _nfc("\n".join(healed_lines)),
        "raw_script": raw_cleaned,
        "corrections": corrections,
        "suggestions": suggestions,
        "stats": stats,
    }


def _strip_end_punct_for_analysis(line: str) -> str:
    return re.sub(r"[\s।۔.,!?;:'\"…—–-]+$", "", (line or "").strip()).strip()


def _detect_enjambment(cur_line: str, next_line: Optional[str]) -> bool:
    """
    Detects whether `cur_line` grammatically flows straight into `next_line`
    within the same stanza (requiring a quick 150-220ms enjambment bridge rather
    than a full misra breath pause).
    """
    if not next_line:
        return False
    s = (cur_line or "").strip()
    if not s:
        return False
    # Explicit terminal boundary punctuation stops enjambment
    if re.search(r"[।۔.?!؟;]\s*$", s):
        return False

    body = _strip_end_punct_for_analysis(s)
    cur_words = [_nfc(w) for w in _WORD_TOKEN_RE.findall(body)]
    nxt_words = [_nfc(w) for w in _WORD_TOKEN_RE.findall(next_line)]
    if not cur_words or not nxt_words:
        return False

    last_w = cur_words[-1]
    first_nxt = nxt_words[0]

    if last_w in _ENJAMB_TRAILING_WORDS or last_w.lower() in _ENJAMB_TRAILING_WORDS:
        return True
    # Relative clause bridge ("... जो दीवार पर / चुपचाप टंगी ...") when next line begins directly with predicate
    if first_nxt in _ENJAMB_NEXT_LEADING_WORDS:
        # Avoid treating standalone finite-ending setup couplets ("... छुपी है," / "और ...") as enjambed unless truly dependent
        has_finite_closure = last_w in {"है", "हैं", "हूँ", "था", "थी", "थे", "गया", "गई", "गए", "ہے", "ہیں", "ہوں", "تھا", "تھی", "تھے"}
        if not has_finite_closure:
            return True
    return False


def _split_waqfa_chunks(line: str) -> List[str]:
    """
    Splits long lines (> 7 words) at natural syntactic *waqfa* breath boundaries
    (or explicit commas/em-dashes when both halves hold meaningful content) without
    ever breaking postpositions or izafat phrases apart.
    """
    s = (line or "").strip()
    if not s:
        return []

    # Priority 1: Explicit caesura punctuation (comma / Urdu comma / em-dash)
    parts = re.split(r"\s*([—–]|,|،)\s*", s)
    if len(parts) >= 3:
        chunks: List[str] = []
        cur = parts[0].strip()
        idx = 1
        while idx < len(parts):
            sep = parts[idx]
            nxt = parts[idx + 1].strip() if idx + 1 < len(parts) else ""
            idx += 2
            if not nxt:
                cur = f"{cur}{sep}".strip()
                continue
            cw = len(_WORD_TOKEN_RE.findall(cur))
            nw = len(_WORD_TOKEN_RE.findall(nxt))
            last_cw = _WORD_TOKEN_RE.findall(cur)[-1] if cw else ""
            first_nw = _WORD_TOKEN_RE.findall(nxt)[0] if nw else ""
            valid_sep = (
                ((sep in ("—", "–") and cw >= 1 and nw >= 1) or (cw >= 3 and nw >= 2))
                and last_cw not in _WAQFA_NO_PAUSE_AFTER
                and first_nw not in _WAQFA_NO_PAUSE_BEFORE
            )
            if valid_sep:
                chunks.append(cur)
                cur = nxt
            else:
                joiner = " — " if sep in ("—", "–") else f"{sep} "
                cur = f"{cur}{joiner}{nxt}".strip()
        if cur:
            chunks.append(cur)
        if len(chunks) > 1:
            return [c for c in chunks if c.strip()]

    # Priority 2: Syntactic midpoint breath split ONLY on long lines (> 7 words)
    word_matches = list(_WORD_TOKEN_RE.finditer(s))
    n_words = len(word_matches)
    if n_words <= 7:
        return [s]

    target_mid = n_words / 2.0
    best_split_idx: Optional[int] = None
    best_score = 999.0

    for idx in range(2, n_words - 2):
        w_left = _nfc(word_matches[idx].group(0))
        w_right = _nfc(word_matches[idx + 1].group(0))
        if w_left in _WAQFA_NO_PAUSE_AFTER or w_right in _WAQFA_NO_PAUSE_BEFORE:
            continue
        dist = abs((idx + 1) - target_mid)
        bonus = -2.2 if w_left in _WAQFA_PREFERRED_BREAK_AFTER else 0.0
        score = dist + bonus
        if score < best_score:
            best_score = score
            best_split_idx = idx

    if best_split_idx is None:
        return [s]

    split_pos = word_matches[best_split_idx].end()
    left = s[:split_pos].strip()
    right = s[split_pos:].strip()
    if left and right:
        return [left, right]
    return [s]


def _extract_emphasis_words(line: str, limit: int = 2) -> List[str]:
    """Selects up to `limit` primary emotional anchor words (*zor*) from a poetic line."""
    tokens = [_nfc(m.group(0)) for m in _WORD_TOKEN_RE.finditer(line or "")]
    if not tokens:
        return []

    scored: List[Tuple[float, int, str]] = []
    n = len(tokens)
    for idx, tok in enumerate(tokens):
        low = tok.lower()
        if tok in _FUNCTION_STOPWORDS or low in _FUNCTION_STOPWORDS:
            continue
        if len(tok) <= 1:
            continue
        score = float(len(tok)) * 0.45
        if tok in _EMPHASIS_PRIORITY_WORDS:
            score += 6.0
        # Late-line focus (qafia / emotional predicate position carries higher poetic weight)
        if idx >= max(1, n - 4):
            score += 1.6
        scored.append((score, idx, tok))

    if not scored:
        return []
    scored.sort(key=lambda x: (-x[0], x[1]))
    chosen: List[str] = []
    seen: Set[str] = set()
    for _, _, tok in scored:
        if tok not in seen:
            seen.add(tok)
            chosen.append(tok)
        if len(chosen) >= limit:
            break
    return chosen


def _detect_poem_structure(stanzas: List[List[str]], enjamb_count: int) -> str:
    total_lines = sum(len(s) for s in stanzas)
    if not stanzas:
        return "ghazal"
    if enjamb_count > 0:
        avg_lens = [len(s) for s in stanzas]
        if max(avg_lens) >= 3:
            return "nazm"
        return "free_verse"
    if len(stanzas) == 1 and total_lines == 4:
        return "muktak"
    if all(len(s) in (2, 4) for s in stanzas) and total_lines >= 2:
        return "ghazal"
    if total_lines >= 5 and len(stanzas) == 1:
        return "nazm"
    return "ghazal"


def _split_story_sentences(paragraph: str) -> List[str]:
    """
    Splits a Hindi/Urdu storytelling paragraph into natural spoken sentences at
    purna viram (`।`), Urdu full stop (`۔`), `?`, `!`, or line breaks while keeping
    quoted dialogue blocks and ellipses (`...`) intact.
    """
    cleaned = re.sub(r"[ \t]+", " ", (paragraph or "").strip())
    if not cleaned:
        return []
    out: List[str] = []
    for raw_ln in cleaned.splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        # Protect ellipses so `...` does not splinter a sentence prematurely
        protected = ln.replace("...", "<<<ELLIPSIS>>>").replace("…", "<<<UELLIPSIS>>>")
        # Split after sentence-ending punctuation followed by whitespace (not inside closing quote)
        parts = re.split(r'(?<=[।۔?!])(?=["”»’\']?\s+)', protected)
        buf = ""
        for part in parts:
            seg = part.replace("<<<ELLIPSIS>>>", "...").replace("<<<UELLIPSIS>>>", "…").strip()
            if not seg:
                continue
            # If a closing quote got detached at start of next fragment, attach to previous
            if seg and seg[0] in ('"', "”", "»", "’", "'") and out and len(seg) <= 3:
                out[-1] = f"{out[-1]}{seg}"
                continue
            if buf:
                candidate = f"{buf} {seg}".strip()
                buf = ""
                out.append(candidate)
            elif len(_WORD_TOKEN_RE.findall(seg)) <= 2 and not re.search(r"[?!]$", seg):
                buf = seg
            else:
                out.append(seg)
        if buf:
            if out:
                out[-1] = f"{out[-1]} {buf}".strip()
            else:
                out.append(buf)
    return [s for s in out if s.strip()]


def _plan_storytelling_flow(
    normalized: str,
    *,
    genre_info: Dict[str, Any],
    emotion_key: str,
    emotion_intensity: str,
    is_kavya: bool,
    agent_style_profile: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Builds a dramatic Hindi/Urdu Dastangoi & Kahani Storytelling Performance Plan:
    scene opening, conversational dialogue lift, suspense deceleration, paragraph
    scene-change breathing, and resonant story closing (*ikhtitaam*).
    """
    from backend.agent_style_learner import _QUOTE_RE, _STORY_DIALOGUE_CUES, _STORY_SUSPENSE_CUES

    params = dict((agent_style_profile or {}).get("params") or {})
    rate_bias = int(round(float(params.get("rate_bias_pct", 2.0))))
    pitch_bias = int(round(float(params.get("pitch_bias_hz", 0.0))))
    waqfa_scale = max(0.82, min(1.20, float(params.get("waqfa_scale", 1.0))))
    dlg_lift_hz = int(round(float(params.get("dialogue_lift_hz", 2.0))))
    dlg_rate_delta = int(round(float(params.get("dialogue_rate_delta", 2.5))))
    susp_slow_pct = int(round(float(params.get("suspense_slow_pct", -5.5))))
    base_sent_ms = int(round(float(params.get("sentence_pause_ms", 420.0)) * waqfa_scale))
    base_para_ms = int(round(float(params.get("paragraph_pause_ms", 940.0)) * waqfa_scale))

    paragraphs = [b.strip() for b in re.split(r"\n\s*\n+", normalized) if b.strip()]
    para_sentences: List[List[str]] = []
    for para in paragraphs:
        sents = _split_story_sentences(para)
        if sents:
            para_sentences.append(sents)

    flat: List[Tuple[int, int, int, str]] = []
    for p_idx, sents in enumerate(para_sentences):
        for s_in_p, s_txt in enumerate(sents):
            flat.append((len(flat), p_idx, s_in_p, s_txt))

    total_sents = len(flat)
    total_paras = len(para_sentences)
    planned_lines: List[Dict[str, Any]] = []

    for idx, p_idx, s_in_p, s_txt in flat:
        is_first = idx == 0
        is_last = idx == total_sents - 1
        is_para_end = s_in_p == len(para_sentences[p_idx]) - 1
        low = s_txt.lower()

        is_dialogue = bool(_QUOTE_RE.search(s_txt)) or any(c in s_txt or c in low for c in _STORY_DIALOGUE_CUES)
        is_suspense = any(c in s_txt or c in low for c in _STORY_SUSPENSE_CUES) or ("..." in s_txt or "…" in s_txt)
        is_question = s_txt.rstrip().endswith(("?", "؟"))

        if is_last and total_sents >= 2:
            role = "story_closing"
            rate_off = max(-8, min(4, rate_bias - 5))
            pitch_off = max(-3, min(2, pitch_bias - 2))
            pause_ms = max(850, min(1300, base_para_ms + 120))
            pause_type = "stanza"
            badge = "✦ ending"
        elif is_dialogue:
            role = "story_dialogue"
            rate_off = max(-4, min(8, rate_bias + dlg_rate_delta))
            pitch_off = max(-2, min(4, pitch_bias + dlg_lift_hz))
            pause_ms = base_para_ms if is_para_end else max(280, int(round(base_sent_ms * 0.85)))
            pause_type = "stanza" if is_para_end else "misra"
            badge = "💬 dialogue"
        elif is_first:
            role = "story_opening"
            rate_off = max(-6, min(4, rate_bias - 2))
            pitch_off = max(-2, min(3, pitch_bias + 1))
            pause_ms = base_para_ms if is_para_end else max(420, int(round(base_sent_ms * 1.2)))
            pause_type = "stanza" if is_para_end else "misra"
            badge = "📖 opening"
        elif is_suspense:
            role = "story_suspense"
            rate_off = max(-10, min(2, rate_bias + susp_slow_pct))
            pitch_off = max(-3, min(2, pitch_bias - 1))
            pause_ms = max(500, int(round(base_sent_ms * 1.35))) if not is_para_end else max(950, base_para_ms + 80)
            pause_type = "stanza" if is_para_end else "misra"
            badge = "🌙 suspense"
        else:
            role = "story_narration"
            rate_off = max(-6, min(7, rate_bias))
            pitch_off = max(-2, min(3, pitch_bias + (1 if is_question else 0)))
            pause_ms = base_para_ms if is_para_end else base_sent_ms
            pause_type = "stanza" if is_para_end else "misra"
            badge = "¶ scene" if is_para_end else "• story"

        chunks = _split_waqfa_chunks(s_txt)
        emphasis_words = _extract_emphasis_words(s_txt, limit=2)
        planned_lines.append({
            "line_index": idx,
            "stanza_index": p_idx,
            "total_stanzas": total_paras,
            "role": role,
            "is_misra_e_sani": role in ("story_closing", "story_suspense"),
            "text": s_txt,
            "waqfa_chunks": chunks,
            "waqfa_pause_ms": 200 if len(chunks) > 1 else 0,
            "emphasis_words": emphasis_words,
            "micro_breaths_before": [emphasis_words[0]] if (role == "story_suspense" and emphasis_words) else [],
            "rate_offset_pct": rate_off,
            "pitch_offset_hz": pitch_off,
            "pause_after_ms": pause_ms,
            "pause_type": pause_type,
            "enjambment_to_next": False,
            "badge": badge,
        })

    return {
        "poem_structure": genre_info.get("genre", "dastangoi_story"),
        "performance_mode": "storytelling",
        "genre_info": genre_info,
        "line_count": len(planned_lines),
        "stanza_count": total_paras,
        "lines": planned_lines,
    }


def plan_poetic_flow(
    script_text: str,
    *,
    emotion_key: str = "neutral",
    emotion_intensity: str = "balanced",
    is_kavya: bool = False,
    performance_mode: str = "auto",
    agent_style_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Stage B — Holistic Poetic & Storytelling Flow Director.
    Detects Poetry (`ghazal`, `nazm`, `muktak`, `free_verse`) vs Storytelling
    (`dastangoi_story`, `hindi_kahani`), builds a complete dramatic arc, and applies
    the voice agent's self-learned craft parameters safely.
    """
    from backend.agent_style_learner import detect_performance_genre
    from backend.emotion_engine import get_emotion_pause_timings, resolve_emotion_key

    normalized = _nfc(re.sub(r"[\u200b\ufeff\u200e\u200f]", "", (script_text or "").replace("\r\n", "\n"))).strip()
    if not normalized:
        return {"poem_structure": "ghazal", "performance_mode": "poetry", "lines": []}

    genre_info = detect_performance_genre(normalized, requested_mode=performance_mode)
    if genre_info["mode"] == "storytelling":
        return _plan_storytelling_flow(
            normalized,
            genre_info=genre_info,
            emotion_key=emotion_key,
            emotion_intensity=emotion_intensity,
            is_kavya=is_kavya,
            agent_style_profile=agent_style_profile,
        )

    emo = resolve_emotion_key(emotion_key)
    emo_c, emo_m, emo_s = get_emotion_pause_timings(emo, emotion_intensity)

    # Pull bounded self-learned poetry biases for this agent (bypassed on locked Kavya neutral baseline)
    learned_params = dict((agent_style_profile or {}).get("params") or {})
    apply_learned = bool(agent_style_profile) and not (is_kavya and emo == "neutral")
    learned_rate_bias = int(round(float(learned_params.get("rate_bias_pct", 0.0)))) if apply_learned else 0
    learned_pitch_bias = int(round(float(learned_params.get("pitch_bias_hz", 0.0)))) if apply_learned else 0
    learned_waqfa_scale = (
        max(0.85, min(1.22, float(learned_params.get("waqfa_scale", 1.0))))
        if apply_learned
        else 1.0
    )

    stanza_blocks = [b.strip() for b in re.split(r"\n\s*\n+", normalized) if b.strip()]
    stanzas: List[List[str]] = []
    for blk in stanza_blocks:
        ln_list = [l.strip() for l in blk.splitlines() if l.strip()]
        if ln_list:
            stanzas.append(ln_list)

    flat_lines: List[Tuple[int, int, int, str]] = []
    for s_idx, s_lines in enumerate(stanzas):
        for l_in_stanza, l_text in enumerate(s_lines):
            flat_lines.append((len(flat_lines), s_idx, l_in_stanza, l_text))

    total_lines = len(flat_lines)
    total_stanzas = len(stanzas)

    # First pass: enjambment detection between adjacent lines in same stanza
    enjamb_flags: List[bool] = [False] * total_lines
    for idx, s_idx, l_in_stanza, l_text in flat_lines:
        nxt_in_stanza: Optional[str] = None
        if l_in_stanza + 1 < len(stanzas[s_idx]):
            nxt_in_stanza = stanzas[s_idx][l_in_stanza + 1]
        enjamb_flags[idx] = _detect_enjambment(l_text, nxt_in_stanza)

    poem_structure = _detect_poem_structure(stanzas, sum(1 for f in enjamb_flags if f))

    planned_lines: List[Dict[str, Any]] = []
    for idx, s_idx, l_in_stanza, l_text in flat_lines:
        stanza_len = len(stanzas[s_idx])
        is_last_line_overall = (idx == total_lines - 1)
        is_last_in_stanza = (l_in_stanza == stanza_len - 1)
        prev_was_enjambed = (idx > 0 and flat_lines[idx - 1][1] == s_idx and enjamb_flags[idx - 1])
        enjamb_next = enjamb_flags[idx]

        # Determine dramatic role in the performance arc
        if is_last_line_overall:
            role = "climax" if (emo == "junoon" or "!" in l_text) else "closing_line"
        elif enjamb_next:
            role = "enjambed_continuation" if prev_was_enjambed else "misra_e_ula"
        elif prev_was_enjambed:
            role = "enjambed_continuation" if not is_last_in_stanza else "misra_e_sani"
        elif l_in_stanza % 2 == 1 or (is_last_in_stanza and stanza_len >= 2):
            role = "climax" if (emo == "junoon" and s_idx == total_stanzas - 1) else "misra_e_sani"
        else:
            role = "misra_e_ula"

        is_misra_e_sani = role in ("misra_e_sani", "climax", "closing_line")
        line_ends_sher = bool(re.search(r"[।۔!]\s*$", l_text))

        # Calibrate pause_after_ms per Flow Direction rules + learned waqfa scale
        if enjamb_next:
            pause_after_ms = 165 if emo == "junoon" else (195 if emo in ("dard", "tanhai") else 180)
            pause_type = "enjambment"
        elif is_last_in_stanza or is_misra_e_sani or line_ends_sher:
            if emo == "neutral":
                base_p = 1400
            else:
                base_p = max(1300, min(1600, emo_s if is_last_in_stanza else int(round((emo_m + emo_s) * 0.5))))
            pause_after_ms = max(950, min(2200, int(round(base_p * learned_waqfa_scale))))
            pause_type = "sher"
        else:
            if emo == "neutral":
                base_p = 750
            else:
                base_p = max(650, min(800, emo_m))
            pause_after_ms = max(480, min(1150, int(round(base_p * learned_waqfa_scale))))
            pause_type = "misra"

        chunks = _split_waqfa_chunks(l_text)
        waqfa_pause_ms = max(180, min(260, emo_c if emo != "neutral" else 210)) if len(chunks) > 1 else 0
        emphasis_words = _extract_emphasis_words(l_text, limit=2)

        # Prosodic offsets (Kavya at neutral stays 0/0 untouched)
        if is_kavya and emo == "neutral":
            rate_off = 0
            pitch_off = 0
        elif role in ("climax", "closing_line"):
            rate_off = (-5 if emo != "junoon" else -2) + learned_rate_bias
            pitch_off = (-1 if emo != "junoon" else 1) + learned_pitch_bias
        elif role == "misra_e_sani":
            rate_off = -4 + learned_rate_bias
            pitch_off = -1 + learned_pitch_bias
        elif role == "enjambed_continuation":
            rate_off = -1 + learned_rate_bias
            pitch_off = 0 + learned_pitch_bias
        else:
            rate_off = -2 + learned_rate_bias
            pitch_off = (0 if not is_last_in_stanza else -1) + learned_pitch_bias
        if not (is_kavya and emo == "neutral"):
            rate_off = max(-10, min(6, rate_off))
            pitch_off = max(-3, min(3, pitch_off))

        micro_breaths = (
            [emphasis_words[0]]
            if (is_misra_e_sani and emphasis_words and not (is_kavya and emo == "neutral"))
            else []
        )

        if enjamb_next:
            badge = "↳ flow"
        elif is_misra_e_sani:
            badge = "✦ punchline"
        elif len(chunks) > 1:
            badge = "• breath"
        else:
            badge = "• setup"

        planned_lines.append({
            "line_index": idx,
            "stanza_index": s_idx,
            "total_stanzas": total_stanzas,
            "role": role,
            "is_misra_e_sani": is_misra_e_sani,
            "text": l_text,
            "waqfa_chunks": chunks,
            "waqfa_pause_ms": waqfa_pause_ms,
            "emphasis_words": emphasis_words,
            "micro_breaths_before": micro_breaths,
            "rate_offset_pct": rate_off,
            "pitch_offset_hz": pitch_off,
            "pause_after_ms": pause_after_ms,
            "pause_type": pause_type,
            "enjambment_to_next": enjamb_next,
            "badge": badge,
        })

    return {
        "poem_structure": poem_structure,
        "performance_mode": "poetry",
        "genre_info": genre_info,
        "line_count": len(planned_lines),
        "stanza_count": total_stanzas,
        "lines": planned_lines,
    }


def build_flow_recitation_units(flow_plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Translates a `plan_poetic_flow` dictionary into synthesis-ready phrase + pause units
    preserving exact enjambment, mid-line waqfa, punchline rate/pitch offsets, and emphasis tags.
    """
    units: List[Dict[str, Any]] = []
    lines = list(flow_plan.get("lines") or [])
    n_lines = len(lines)

    for idx, line_meta in enumerate(lines):
        full_line = (line_meta.get("text") or "").strip()
        if not full_line:
            continue
        is_sani = bool(line_meta.get("is_misra_e_sani"))

        # Synthesize each poetic misra as ONE unified neural phrase so the reciter's
        # pitch arc and breath stay naturally continuous without artificial mid-line pauses.
        units.append({
            "type": "phrase",
            "text": full_line,
            "misra_num": idx + 1,
            "line_index": line_meta.get("line_index", idx),
            "clause_index": 0,
            "clause_count": 1,
            "stanza_index": line_meta.get("stanza_index", 0),
            "total_stanzas": line_meta.get("total_stanzas", 1),
            "is_odd_misra": not is_sani,
            "is_misra_e_sani": is_sani,
            "is_caesura_fragment": False,
            "flow_role": line_meta.get("role", "misra_e_ula"),
            "flow_rate_offset_pct": int(line_meta.get("rate_offset_pct", 0) or 0),
            "flow_pitch_offset_hz": int(line_meta.get("pitch_offset_hz", 0) or 0),
            "emphasis_words": list(line_meta.get("emphasis_words") or []),
            "micro_breaths_before": list(line_meta.get("micro_breaths_before") or []),
            "enjambment_to_next": bool(line_meta.get("enjambment_to_next")),
        })

        if idx < n_lines - 1:
            p_ms = int(line_meta.get("pause_after_ms") or 750)
            p_type = str(line_meta.get("pause_type") or "misra")
            units.append({
                "type": "pause",
                "pause_type": p_type,
                "duration_ms": p_ms,
                "preserve_flow_duration": True,
                "phrase_hint": line_meta.get("text") or "",
                "description": (
                    f"↳ Enjambment Flow ({p_ms}ms)" if p_type == "enjambment" else f"Flow Pause ({p_ms}ms)"
                ),
            })

    return units


# CamelCase aliases matching architectural spec cleanly
healPoeticSpelling = heal_poetic_spelling
planPoeticFlow = plan_poetic_flow
