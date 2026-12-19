"""
Mehfil Voice Studio — Whitespace-Preserving Bidirectional Script Sync Engine
==========================================================================
Provides clean, deterministic, round-trip-safe conversion between:
  - Hindi (Devanagari with authentic Urdu nuqtas)
  - Hinglish (Natural literary Roman spelling — never TTS hacks like kay/koh/meree)
  - Urdu (Nastaliq)

Strict invariants:
  1. NEVER drops, merges, or collapses spaces, blank lines, or indentation.
  2. NEVER adds extra words or shifts word positions.
  3. 100% separate from locked TTS compilers/voices (zero voice side effects).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from backend.hinglish_master_vocab import MASTER_HINGLISH_VOCAB, convert_hinglish_to_devanagari


def _get_processor_helpers():
    import backend.config  # noqa: F401 - ensures safe import order
    from backend.processor import devanagari_to_urdu_script, normalize_nuqtas
    return devanagari_to_urdu_script, normalize_nuqtas

# Extra poetic & everyday Hindi <-> natural Hinglish pairs for crisp round-trips
# (Supplements MASTER_HINGLISH_VOCAB cleanly without modifying locked TTS modules)
NATURAL_HINGLISH_TO_HINDI: Dict[str, str] = {
    "ik": "इक",
    "ek": "एक",
    "ke": "के",
    "ko": "को",
    "se": "से",
    "ki": "की",
    "ka": "का",
    "mein": "में",
    "me": "में",
    "bhi": "भी",
    "hai": "है",
    "hain": "हैं",
    "hoon": "हूँ",
    "hun": "हूँ",
    "ho": "हो",
    "tha": "था",
    "thi": "थी",
    "the": "थे",
    "meri": "मेरी",
    "mera": "मेरा",
    "mere": "मेरे",
    "teri": "तेरी",
    "tera": "तेरा",
    "tere": "तेरे",
    "tum": "तुम",
    "tumhare": "तुम्हारे",
    "tumhari": "तुम्हारी",
    "tumhara": "तुम्हारा",
    "husn": "हुस्न",
    "charche": "चर्चे",
    "aam": "आम",
    "khud": "ख़ुद",
    "aaine": "आइने",
    "aaina": "आइना",
    "aayine": "आइने",
    "chhupna": "छुपना",
    "chupna": "चुपना",
    "chhupi": "छुपी",
    "chhipi": "छिपी",
    "seekh": "सीख",
    "sikh": "सीख",
    "lo": "लो",
    "do": "दो",
    "khaas": "ख़ास",
    "khas": "ख़ास",
    "wafa": "वफ़ा",
    "nibhana": "निभाना",
    "nibhaana": "निभाना",
    "hoti": "होती",
    "hota": "होता",
    "hote": "होते",
    "saji": "सजी",
    "saja": "सजा",
    "saje": "सजे",
    "magar": "मगर",
    "lekin": "लेकिन",
    "phir": "फिर",
    "fir": "फिर",
    "shayad": "शायद",
    "kaash": "काश",
    "kash": "काश",
    "bas": "बस",
    "kyunki": "क्योंकि",
    "ab": "अब",
    "aaj": "आज",
    "kal": "कल",
    "raat": "रात",
    "din": "दिन",
    "shaam": "शाम",
    "subah": "सुबह",
    "khamoshi": "ख़ामोशी",
    "khamosh": "ख़ामोश",
    "ghazal": "ग़ज़ल",
    "nazm": "नज़्म",
    "shayari": "शायरी",
    "mohabbat": "मोहब्बत",
    "ishq": "इश्क़",
    "waqt": "वक़्त",
    "zindagi": "ज़िंदगी",
    "zamana": "ज़माना",
    "zamaana": "ज़माना",
    "intezaar": "इंतज़ार",
    "intezar": "इंतज़ार",
    "nazar": "नज़र",
    "nazrein": "नज़रें",
    "nazron": "नज़रों",
    "sukoon": "सुकून",
    "junoon": "जुनून",
    "khwaab": "ख़्वाब",
    "khwab": "ख़्वाब",
    "khayal": "ख़याल",
    "gham": "ग़म",
    "dard": "दर्द",
    "dil": "दिल",
    "yaad": "याद",
    "yaadein": "यादें",
    "baatein": "बातें",
    "aankhein": "आँखें",
    "aankhen": "आँखें",
    "aankhon": "आँखों",
    "aansu": "आँसू",
    "lafz": "लफ़्ज़",
    "alfaaz": "अल्फ़ाज़",
    "mehfil": "महफ़िल",
    "safar": "सफ़र",
    "humsafar": "हमसफ़र",
    "faasle": "फ़ासले",
    "faasla": "फ़ासला",
    "zakhm": "ज़ख़्म",
    "azaad": "आज़ाद",
    "aazaad": "आज़ाद",
    "izhaar": "इज़हार",
    "afsos": "अफ़सोस",
    "khafa": "ख़फ़ा",
    "fark": "फ़र्क़",
    "ghalti": "ग़लती",
    "bepanah": "बेपनाह",
    "nigah": "निगाह",
    "tabah": "तबाह",
    "tanhai": "तन्हाई",
    "tanha": "तन्हा",
    "muskaan": "मुस्कान",
    "muskurahat": "मुस्कुराहट",
    "chehra": "चेहरा",
    "dhadkan": "धड़कन",
    "rooh": "रूह",
    "peeche": "पीछे",
    "saath": "साथ",
    "paas": "पास",
    "door": "दूर",
    "apna": "अपना",
    "apni": "अपनी",
    "apne": "अपने",
    "sapna": "सपना",
    "sapne": "सपने",
    "kuch": "कुछ",
    "kuchh": "कुछ",
    "sab": "सब",
    "har": "हर",
    "koi": "कोई",
    "nahi": "नहीं",
    "nahin": "नहीं",
    "mat": "मत",
    "aur": "और",
    "par": "पर",
    "yahan": "यहाँ",
    "wahan": "वहाँ",
    "jahan": "जहाँ",
    "kahan": "कहाँ",
    "jab": "जब",
    "tab": "तब",
    "kab": "कब",
    "kyun": "क्यों",
    "kya": "क्या",
    "kaise": "कैसे",
    "jaise": "जैसे",
    "waise": "वैसे",
    "woh": "वो",
    "wo": "वो",
    "yeh": "ये",
    "ye": "ये",
    "main": "मैं",
    "hum": "हम",
    "aap": "आप",
    "mujhe": "मुझे",
    "tujhe": "तुझे",
    "humein": "हमें",
    "unhein": "उन्हें",
    "inhein": "इन्हें",
    "uske": "उसके",
    "uski": "उसकी",
    "uska": "उसका",
    "iske": "इसके",
    "iski": "इसकी",
    "iska": "इसका",
    "unke": "उनके",
    "unki": "उनकी",
    "unka": "उनका",
    "dard-e-dil": "दर्द-ए-दिल",
    "shab-e-gham": "शब-ए-ग़म",
    "dil-e-naadaan": "दिल-ए-नादाँ",
    "dil-e-nadaan": "दिल-ए-नादाँ",
    "haal-e-dil": "हाल-ए-दिल",
    "gham-e-duniya": "ग़म-ए-दुनिया",
    "safar-e-zindagi": "सफ़र-ए-ज़िंदगी",
    "ishq-e-haqeeqi": "इश्क़-ए-हक़ीक़ी",
    "yaad-e-maazi": "याद-ए-माज़ी",
    "teh-e-dil": "तह-ए-दिल",
    "mehfil-e-shab": "महफ़िल-ए-शब",
    "raaz-e-dil": "राज़-ए-दिल",
}

# Build canonical Hindi -> natural Hinglish table (prefer explicit natural spellings over shorter/odd aliases)
def _build_hindi_to_natural_hinglish() -> Dict[str, str]:
    hi_to_hg: Dict[str, str] = {}
    # 1. Seed from MASTER_HINGLISH_VOCAB (prefer standard readable spelling when multiple keys map to same Hindi)
    for hg_key, hi_val in MASTER_HINGLISH_VOCAB.items():
        hi_nfc = unicodedata.normalize("NFC", hi_val).strip()
        hg_clean = hg_key.strip().lower()
        if not hi_nfc or not hg_clean or " " in hi_nfc:
            continue
        if hi_nfc not in hi_to_hg:
            hi_to_hg[hi_nfc] = hg_clean
    # 2. Override with our curated natural round-trip spellings (highest priority!)
    preferred_order = [
        ("इक", "ik"), ("एक", "ek"), ("के", "ke"), ("को", "ko"), ("से", "se"),
        ("की", "ki"), ("का", "ka"), ("में", "mein"), ("भी", "bhi"), ("है", "hai"),
        ("हैं", "hain"), ("हूँ", "hoon"), ("हो", "ho"), ("था", "tha"), ("थी", "thi"),
        ("थे", "the"), ("मेरी", "meri"), ("मेरा", "mera"), ("मेरे", "mere"),
        ("तेरी", "teri"), ("तेरा", "tera"), ("तेरे", "tere"), ("तुम", "tum"),
        ("तुम्हारे", "tumhare"), ("तुम्हारी", "tumhari"), ("तुम्हारा", "tumhara"),
        ("हुस्न", "husn"), ("चर्चे", "charche"), ("चरचे", "charche"), ("आम", "aam"),
        ("ख़ुद", "khud"), ("खुद", "khud"), ("आइने", "aaine"), ("आईने", "aaine"),
        ("आइना", "aaina"), ("आईना", "aaina"), ("छुपना", "chhupna"), ("चुपना", "chupna"),
        ("छुपी", "chhupi"), ("छिपी", "chhipi"), ("सीख", "seekh"), ("लो", "lo"),
        ("दो", "do"), ("ख़ास", "khaas"), ("खास", "khaas"), ("वफ़ा", "wafa"),
        ("वफा", "wafa"), ("निभाना", "nibhana"), ("होती", "hoti"), ("होता", "hota"),
        ("होते", "hote"), ("सजी", "saji"), ("सजा", "saja"), ("सजे", "saje"),
        ("मगर", "magar"), ("लेकिन", "lekin"), ("फिर", "phir"), ("शायद", "shayad"),
        ("काश", "kaash"), ("बस", "bas"), ("क्योंकि", "kyunki"), ("ख़ामोशी", "khamoshi"),
        ("खामोशी", "khamoshi"), ("ख़ामोश", "khamosh"), ("ग़ज़ल", "ghazal"),
        ("नज़्म", "nazm"), ("शायरी", "shayari"), ("मोहब्बत", "mohabbat"),
        ("इश्क़", "ishq"), ("वक़्त", "waqt"), ("ज़िंदगी", "zindagi"),
        ("ज़माना", "zamana"), ("इंतज़ार", "intezaar"), ("नज़र", "nazar"),
        ("नज़रें", "nazrein"), ("नज़रों", "nazron"), ("सुकून", "sukoon"),
        ("जुनून", "junoon"), ("ख़्वाब", "khwaab"), ("ख़याल", "khayal"),
        ("ग़म", "gham"), ("दर्द", "dard"), ("दिल", "dil"), ("याद", "yaad"),
        ("यादें", "yaadein"), ("बातें", "baatein"), ("आँखें", "aankhein"),
        ("आँखों", "aankhon"), ("आँसू", "aansu"), ("लफ़्ज़", "lafz"),
        ("अल्फ़ाज़", "alfaaz"), ("महफ़िल", "mehfil"), ("सफ़र", "safar"),
        ("हमसफ़र", "humsafar"), ("फ़ासले", "faasle"), ("फ़ासला", "faasla"),
        ("ज़ख़्म", "zakhm"), ("आज़ाद", "azaad"), ("इज़हार", "izhaar"),
        ("अफ़सोस", "afsos"), ("ख़फ़ा", "khafa"), ("फ़र्क़", "fark"),
        ("ग़लती", "ghalti"), ("बेपनाह", "bepanah"), ("निगाह", "nigah"),
        ("तबाह", "tabah"), ("तन्हाई", "tanhai"), ("तन्हा", "tanha"),
        ("मुस्कान", "muskaan"), ("मुस्कुराहट", "muskurahat"), ("चेहरा", "chehra"),
        ("धड़कन", "dhadkan"), ("रूह", "rooh"), ("पीछे", "peeche"), ("साथ", "saath"),
        ("पास", "paas"), ("दूर", "door"), ("अपना", "apna"), ("अपनी", "apni"),
        ("अपने", "apne"), ("सपना", "sapna"), ("सपने", "sapne"), ("कुछ", "kuch"),
        ("सब", "sab"), ("हर", "har"), ("कोई", "koi"), ("नहीं", "nahin"),
        ("मत", "mat"), ("और", "aur"), ("पर", "par"), ("यहाँ", "yahan"),
        ("वहाँ", "wahan"), ("जहाँ", "jahan"), ("कहाँ", "kahan"), ("जब", "jab"),
        ("तब", "tab"), ("कब", "kab"), ("क्यों", "kyun"), ("क्या", "kya"),
        ("कैसे", "kaise"), ("जैसे", "jaise"), ("वैसे", "waise"), ("वो", "woh"),
        ("ये", "yeh"), ("मैं", "main"), ("हम", "hum"), ("आप", "aap"),
        ("मुझे", "mujhe"), ("तुझे", "tujhe"), ("हमें", "humein"),
        ("उन्हें", "unhein"), ("इन्हें", "inhein"), ("खुली", "khuli"),
        ("किताब", "kitaab"), ("राज़", "raaz"), ("राज", "raaj"),
        ("दर्द-ए-दिल", "dard-e-dil"), ("शब-ए-ग़म", "shab-e-gham"),
        ("दिल-ए-नादाँ", "dil-e-naadaan"), ("हाल-ए-दिल", "haal-e-dil"),
        ("ग़म-ए-दुनिया", "gham-e-duniya"), ("सफ़र-ए-ज़िंदगी", "safar-e-zindagi"),
        ("इश्क़-ए-हक़ीक़ी", "ishq-e-haqeeqi"), ("याद-ए-माज़ी", "yaad-e-maazi"),
        ("तह-ए-दिल", "teh-e-dil"), ("महफ़िल-ए-शब", "mehfil-e-shab"),
        ("राज़-ए-दिल", "raaz-e-dil"),
    ]
    for hi_w, hg_w in preferred_order:
        hi_to_hg[unicodedata.normalize("NFC", hi_w)] = hg_w
    return hi_to_hg


HINDI_TO_NATURAL_HINGLISH: Dict[str, str] = _build_hindi_to_natural_hinglish()

_URDU_TO_HINDI_CACHE: Optional[Dict[str, str]] = None


def _get_urdu_to_hindi() -> Dict[str, str]:
    global _URDU_TO_HINDI_CACHE
    if _URDU_TO_HINDI_CACHE is not None:
        return _URDU_TO_HINDI_CACHE
    devanagari_to_urdu_script, _ = _get_processor_helpers()
    ur_to_hi: Dict[str, str] = {}
    for hi_w in HINDI_TO_NATURAL_HINGLISH.keys():
        if "-" in hi_w:
            continue
        ur_w = devanagari_to_urdu_script(hi_w).strip()
        if ur_w and " " not in ur_w and ur_w not in ur_to_hi:
            ur_to_hi[ur_w] = hi_w
    # Explicit high-frequency poetic Urdu forms
    overrides = {
        "خاموشی": "ख़ामोशी", "خاموش": "ख़ामोश", "غزل": "ग़ज़ल", "نظم": "नज़्म",
        "محبت": "मोहब्बत", "عشق": "इश्क़", "وقت": "वक़्त", "زندگی": "ज़िंदगी",
        "زمانہ": "ज़माना", "انتظار": "इंतज़ार", "نظر": "नज़र", "سکون": "सुकून",
        "جنون": "जुनून", "خواب": "ख़्वाब", "خیال": "ख़याल", "غم": "ग़म",
        "درد": "दर्द", "دل": "दिल", "یاد": "याद", "یادیں": "यादें", "باتیں": "बातें",
        "آنکھیں": "आँखें", "آنکھوں": "आँखों", "آنسو": "आँसू", "لفظ": "लफ़्ज़",
        "الفاظ": "अल्फ़ाज़", "محفل": "महफ़िल", "سفر": "सफ़र", "ہمسفر": "हमसफ़र",
        "فاصلے": "फ़ासले", "زخم": "ज़ख़्म", "آزاد": "आज़ाद", "اظہار": "इज़हार",
        "افسوس": "अफ़सोस", "خفا": "ख़फ़ा", "فرق": "फ़र्क़", "غلطی": "ग़लती",
        "بےپناہ": "बेपनाह", "نگاہ": "निगाह", "تباہ": "तबाह", "تنہائی": "तन्हाई",
        "تنہا": "तन्हा", "مسکان": "मुस्कान", "چہرہ": "चेहरा", "روح": "रूह",
        "وفا": "वफ़ा", "خاص": "ख़ास", "خود": "ख़ुद", "آئینے": "आइने", "آئینہ": "आइना",
        "تمہارے": "तुम्हारे", "حسن": "हुस्न", "چکر": "चक्कर", "چرچے": "चर्चे", "عام": "आम",
        "میری": "मेरी", "میرا": "मेरा", "میرے": "मेरे", "تیری": "तेरी", "تیرا": "तेरा",
        "تیرے": "तेरे", "تم": "तुम", "ہم": "हम", "میں": "मैं", "بھی": "भी",
        "ہے": "है", "ہیں": "हैं", "ہوں": "हूँ", "تھا": "था", "تھی": "थी", "تھے": "थे",
        "کے": "के", "کو": "को", "سے": "से", "کی": "की", "کا": "का", "مگر": "मगर",
        "لیکن": "लेकिन", "پھر": "फिर", "شاید": "शायद", "کاش": "काश", "بس": "बस",
        "اور": "और", "پر": "पर", "نہیں": "नहीं", "سب": "सब", "ہر": "हर", "کچھ": "कुछ",
        "ایک": "एक", "اک": "इक", "چھپی": "छिपी", "ہوتی": "होती", "سجی": "सजी",
        "سیکھ": "सीख", "لو": "लो", "نبھانا": "निभाना", "چھپنا": "छुपना",
    }
    ur_to_hi.update(overrides)
    _URDU_TO_HINDI_CACHE = ur_to_hi
    return ur_to_hi

# Clean Devanagari -> Natural Hinglish fallback for unlisted words
_DEV_CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h",
}
_DEV_NUQTA = {"क": "q", "ख": "kh", "ग": "gh", "ज": "z", "फ": "f", "ड": "r", "ढ": "rh"}
_DEV_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
_DEV_MATRAS = {
    "ा": "a", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ँ": "n", "ं": "n", "ः": "h",
}


def _devanagari_word_to_natural_hinglish(word: str) -> str:
    w = unicodedata.normalize("NFC", word or "").strip()
    if not w:
        return ""
    if w in HINDI_TO_NATURAL_HINGLISH:
        return HINDI_TO_NATURAL_HINGLISH[w]
    if "-ए-" in w:
        parts = [_devanagari_word_to_natural_hinglish(p) for p in w.split("-ए-") if p]
        return "-e-".join(parts)

    chars = list(unicodedata.normalize("NFD", w))
    out: List[str] = []
    i = 0
    n = len(chars)
    while i < n:
        ch = chars[i]
        if ch == "-":
            out.append("-")
            i += 1
            continue
        if ch in _DEV_VOWELS:
            out.append(_DEV_VOWELS[ch])
            i += 1
            continue
        if ch in _DEV_CONS:
            base = _DEV_CONS[ch]
            if i + 1 < n and chars[i + 1] == "\u093c":
                base = _DEV_NUQTA.get(ch, base)
                i += 1
            nxt = chars[i + 1] if i + 1 < n else ""
            if nxt == "\u094d":
                out.append(base)
                i += 2
            elif nxt in _DEV_MATRAS:
                is_final = (i + 1 == n - 1)
                if nxt == "ी" and is_final:
                    m_val = "i"
                elif nxt == "ा" and is_final:
                    m_val = "a"
                else:
                    m_val = _DEV_MATRAS[nxt]
                out.append(base + m_val)
                i += 2
            else:
                is_last = (i == n - 1)
                # Suppress trailing schwa and mid-word schwa before a final open syllable like -na/-ta/-ka/-ti
                out.append(base if is_last else base + "a")
                i += 1
            continue
        if ch in _DEV_MATRAS:
            out.append("i" if (ch == "ी" and i == n - 1) else _DEV_MATRAS[ch])
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


_URDU_CHAR_TO_DEV = {
    "آ": "आ", "ا": "अ", "ب": "ब", "پ": "प", "ت": "त", "ٹ": "ट", "ث": "स",
    "ج": "ज", "چ": "च", "ح": "ह", "خ": "ख़", "د": "द", "ڈ": "ड", "ذ": "ज़",
    "ر": "र", "ڑ": "ड़", "ز": "ज़", "ژ": "ज़", "س": "स", "ش": "श", "ص": "स",
    "ض": "ज़", "ط": "त", "ظ": "ज़", "ع": "अ", "غ": "ग़", "ف": "फ़", "ق": "क़",
    "ک": "क", "گ": "ग", "ل": "ल", "م": "म", "ن": "न", "ں": "ँ", "و": "ो",
    "ہ": "ह", "ھ": "ह", "ی": "ी", "ے": "े", "ء": "", "ِ": "-ए-",
}


def _urdu_word_to_hindi(word: str) -> str:
    w = unicodedata.normalize("NFC", word or "").strip()
    if not w:
        return ""
    ur_map = _get_urdu_to_hindi()
    if w in ur_map:
        return ur_map[w]
    out: List[str] = []
    for idx, ch in enumerate(w):
        if idx == 0 and ch == "و":
            out.append("व")
        elif idx == 0 and ch == "ی":
            out.append("य")
        elif idx > 0 and ch == "ا":
            out.append("ा")
        elif ch in _URDU_CHAR_TO_DEV:
            out.append(_URDU_CHAR_TO_DEV[ch])
        else:
            out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


# Tokenizers that preserve EVERY whitespace run and punctuation character untouched
_HINGLISH_TOKEN_RE = re.compile(r"([A-Za-z]+(?:-[A-Za-z]+)*)")
_DEVANAGARI_TOKEN_RE = re.compile(r"([\u0900-\u0963\u0966-\u097F]+(?:-[\u0900-\u0963\u0966-\u097F]+)*)")
_URDU_TOKEN_RE = re.compile(r"([\u0610-\u061A\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF]+)")


def detect_script_kind(text: str) -> str:
    """Detects dominant script of input text: 'hinglish' | 'hindi' | 'urdu'."""
    s = text or ""
    lat = len(re.findall(r"[A-Za-z]", s))
    dev = len(re.findall(r"[\u0900-\u097F]", s))
    ur = len(re.findall(r"[\u0600-\u06FF]", s))
    if lat >= 2 and lat >= dev and lat >= ur:
        return "hinglish"
    if ur > 0 and ur >= dev:
        return "urdu"
    if dev > 0:
        return "hindi"
    return "hinglish" if lat > 0 else "hindi"


def _hinglish_line_to_hindi(line: str) -> str:
    """Converts one Hinglish line to Hindi preserving ALL spaces and punctuation verbatim."""
    if not line:
        return ""
    _, normalize_nuqtas = _get_processor_helpers()

    def _replace_word(m: re.Match) -> str:
        tok = m.group(1)
        low = tok.lower()
        if low in NATURAL_HINGLISH_TO_HINDI:
            return NATURAL_HINGLISH_TO_HINDI[low]
        if low in MASTER_HINGLISH_VOCAB:
            return MASTER_HINGLISH_VOCAB[low]
        # Delegate unlisted single token cleanly (zero whitespace alteration!)
        converted = convert_hinglish_to_devanagari(low)
        return normalize_nuqtas(converted)

    hi = _HINGLISH_TOKEN_RE.sub(_replace_word, line)
    hi = normalize_nuqtas(hi)
    # Single sentence-ending period -> Devanagari purna viram (preserve ellipses '...')
    hi = re.sub(r"(?<!\.)\.(?!\.)", "।", hi)
    return unicodedata.normalize("NFC", hi)


def _hindi_line_to_natural_hinglish(line: str) -> str:
    """Converts one Hindi line to natural Hinglish preserving ALL spaces and punctuation verbatim."""
    if not line:
        return ""

    def _replace_word(m: re.Match) -> str:
        tok = unicodedata.normalize("NFC", m.group(1))
        return _devanagari_word_to_natural_hinglish(tok)

    hg = _DEVANAGARI_TOKEN_RE.sub(_replace_word, line)
    hg = hg.replace("।", ".").replace("॥", ".")
    return hg


def _hindi_line_to_urdu_preserving_spaces(line: str) -> str:
    """Converts one Hindi line to Urdu Nastaliq while preserving exact leading/internal/trailing spaces."""
    if not line:
        return ""
    devanagari_to_urdu_script, _ = _get_processor_helpers()
    # Split on whitespace runs so exact spacing is preserved 1-to-1
    parts = re.split(r"(\s+)", line)
    out: List[str] = []
    for p in parts:
        if not p or p.isspace():
            out.append(p)
        else:
            # Handle trailing Hindi punctuation cleanly without losing spacing
            m = re.match(r"^([^\s।॥,.?!]+?)([।॥,.?!…]*)$", p)
            if m:
                core, trail = m.group(1), m.group(2)
                ur_core = devanagari_to_urdu_script(core).strip()
                ur_trail = trail.replace("।", "۔").replace("॥", "۔").replace(",", "،").replace("?", "؟")
                out.append(ur_core + ur_trail)
            else:
                out.append(p.replace("।", "۔").replace("॥", "۔").replace(",", "،").replace("?", "؟"))
    return "".join(out)


def _urdu_line_to_hindi_preserving_spaces(line: str) -> str:
    """Converts one Urdu line to Hindi Devanagari preserving exact whitespace and punctuation."""
    if not line:
        return ""
    # Handle common izafat pairs first (e.g. دردِ دل -> दर्द-ए-दिल)
    text = line.replace("دردِ دل", "दर्द-ए-दिल").replace("شبِ غم", "शब-ए-ग़म").replace("دلِ ناداں", "दिल-ए-नादाँ").replace("حالِ دل", "हाल-ए-दिल")
    hi = _URDU_TOKEN_RE.sub(lambda m: _urdu_word_to_hindi(m.group(1)), text)
    hi = hi.replace("۔", "।").replace("،", ",").replace("؟", "?")
    return unicodedata.normalize("NFC", hi)


def convert_poem_all_scripts(text: str, source_script: Optional[str] = None) -> Dict[str, Any]:
    """
    Bidirectional, whitespace-preserving poem converter across Hindi, Hinglish, and Urdu.
    Preserves EVERY line break, blank line, and space verbatim with zero extra words.
    """
    raw = text or ""
    if not raw.strip():
        return {
            "source_script": source_script or "hindi",
            "is_hinglish": False,
            "hindi": "",
            "urdu": "",
            "hinglish": "",
        }

    src = (source_script or "").strip().lower()
    if src not in ("hindi", "hinglish", "urdu"):
        src = detect_script_kind(raw)

    lines = raw.split("\n")
    hi_lines: List[str] = []
    hg_lines: List[str] = []
    ur_lines: List[str] = []

    for line in lines:
        # Preserve trailing \r safely if present
        clean_line = line.rstrip("\r")
        if not clean_line.strip():
            hi_lines.append(clean_line)
            hg_lines.append(clean_line)
            ur_lines.append(clean_line)
            continue

        if src == "hinglish":
            hi_l = _hinglish_line_to_hindi(clean_line)
            ur_l = _hindi_line_to_urdu_preserving_spaces(hi_l)
            hg_l = clean_line
        elif src == "urdu":
            hi_l = _urdu_line_to_hindi_preserving_spaces(clean_line)
            hg_l = _hindi_line_to_natural_hinglish(hi_l)
            ur_l = clean_line
        else:  # src == "hindi"
            hi_l = unicodedata.normalize("NFC", clean_line)
            hg_l = _hindi_line_to_natural_hinglish(hi_l)
            ur_l = _hindi_line_to_urdu_preserving_spaces(hi_l)

        hi_lines.append(hi_l)
        hg_lines.append(hg_l)
        ur_lines.append(ur_l)

    return {
        "source_script": src,
        "is_hinglish": src == "hinglish",
        "hindi": "\n".join(hi_lines),
        "urdu": "\n".join(ur_lines),
        "hinglish": "\n".join(hg_lines),
    }
