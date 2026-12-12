"""
Mehfil Voice Studio - Online Urdu Talaffuz Tutor & Autonomous Self-Learning Engine
==================================================================================
Provides an Ustad-grade Urdu diction knowledge base, live batch Wiktionary
Urdu/Hindustani/Hindi API lookup (`fetch_online_urdu_batch`), and an autonomous
self-learning feedback loop that continuously teaches ALL 21 voice agents
(Kavya/Agastya/Veena, Svara, Edge Hindi, Edge Urdu, Edge en-IN, XTTS-v2)
plus the Hinglish <-> Hindi/Urdu translation engines.

Safety Invariants:
1. Section-scoped Wiktionary parsing ONLY (==Urdu==, ==Hindustani==, ==Hindi==):
   never scrapes unrelated languages or corrupts scripts.
2. Strict Hard-J vs Explicit-Z separation: never invents 'ज़'/'z'/Urdu Z for 'j'-only
   Latin words or non-nuqta 'ज' words during automatic learning or lexicon syncing.
3. Non-blocking hot path: recitation synthesis & transliteration use an O(1) RAM
   dictionary and schedule online tutoring asynchronously without delaying audio.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import requests

from backend.config import BASE_DIR

logger = logging.getLogger("mehfil.urdu_tutor")

DATA_DIR = BASE_DIR / "data"
URDU_TUTOR_MEMORY_FILE = DATA_DIR / "urdu_tutor_memory.json"
DATA_DIR.mkdir(parents=True, exist_ok=True)

WIKTIONARY_API_URL = "https://en.wiktionary.org/w/api.php"
WIKTIONARY_USER_AGENT = "MehfilVoiceStudio/2.0 (UrduTalaffuzTutor; https://localhost)"

_TUTOR_LOCK = threading.RLock()
_MEMORY_LOADED = False
_AUTO_LEARNED_CACHE: Dict[str, Dict[str, Any]] = {}
_CURATED_LOOKUP_INDEX: Dict[str, Dict[str, Any]] = {}
_PENDING_ASYNC_WORDS: Set[str] = set()
_OFFLINE_BACKOFF_UNTIL = 0.0

_DEV_NUQTA_Z = ("\u095b", "\u091c\u093c")
_URDU_Z_CHARS = ("ز", "ذ", "ض", "ظ")
_URDU_AERAAB_RE = re.compile(r"[\u064B-\u065F\u0670]")

_STOPWORDS_ALL = {
    "hai", "hain", "tha", "thi", "the", "thay", "ko", "se", "say", "ka", "ki", "kee",
    "ke", "kay", "mein", "may", "par", "pe", "ne", "nay", "ye", "yeh", "wo", "woh",
    "jo", "so", "bhi", "bhee", "to", "toh", "aur", "ya", "ek", "aik", "do", "kya",
    "kyun", "kaha", "kahan", "yahan", "wahan", "ab", "kab", "jab", "tab", "hum",
    "ham", "tum", "aap", "mera", "meri", "mere", "tera", "teri", "tere", "apna",
    "apni", "apne", "kuch", "sab", "koi", "nahi", "nahin", "naheen", "mat", "kar",
    "raha", "rahi", "rahe", "hua", "hui", "hue", "gaya", "gayi", "gaye",
    "है", "हैं", "था", "थी", "थे", "को", "से", "का", "की", "के", "में", "पर", "ने",
    "ये", "यह", "वो", "वह", "जो", "भी", "तो", "और", "या", "एक", "दो", "क्या",
    "क्यों", "कहा", "कहाँ", "यहाँ", "वहाँ", "अब", "कब", "जब", "तब", "हम", "तुम",
    "आप", "मेरा", "मेरी", "मेरे", "तेरा", "तेरी", "तेरे", "अपना", "अपनी", "अपने",
    "कुछ", "सब", "कोई", "नहीं", "मत", "कर", "रहा", "रही", "रहे", "हुआ", "हुई", "हुए",
    "ہے", "ہیں", "تھا", "تھی", "تھے", "کو", "سے", "کا", "کی", "کے", "میں", "پر", "نے",
    "یہ", "وہ", "جو", "بھی", "تو", "اور", "یا", "ایک", "دو", "کیا", "کیوں", "کہا",
    "کہاں", "یہاں", "وہاں", "اب", "کب", "جب", "تب", "ہم", "تم", "آپ", "میرا", "میری",
    "میرے", "تیرا", "تیری", "تیرے", "اپنا", "اپنی", "اپنے", "کچھ", "سب", "کوئی", "نہیں",
}


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", str(s or "").strip())


def _has_hi_z(s: str) -> bool:
    norm = _nfc(s)
    return any(ch in norm for ch in _DEV_NUQTA_Z)


def _norm_key(word: str) -> str:
    w = _nfc(word)
    if not w:
        return ""
    if re.search(r"[A-Za-z]", w) and not re.search(r"[\u0900-\u097F\u0600-\u06FF]", w):
        return w.lower()
    if re.search(r"[\u0600-\u06FF]", w):
        w = _URDU_AERAAB_RE.sub("", w)
        w = w.replace("ك", "ک").replace("ي", "ی")
    return w


def is_safe_hard_j_respecting_pair(source_word: str, target_text: str) -> bool:
    """Enforces Hard-J vs Explicit-Z separation before learning or syncing any word mapping."""
    ks = _nfc(source_word)
    vs = _nfc(target_text)
    if not ks or not vs:
        return False
    k_is_latin = bool(re.search(r"[a-zA-Z]", ks)) and not bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", ks))
    k_is_dev = bool(re.search(r"[\u0900-\u097F]", ks)) and not k_is_latin
    if k_is_latin and "z" not in ks.lower():
        if "z" in vs.lower() or _has_hi_z(vs) or any(c in vs for c in _URDU_Z_CHARS):
            return False
    elif k_is_dev and not _has_hi_z(ks):
        if _has_hi_z(vs) or "z" in vs.lower() or any(c in vs for c in _URDU_Z_CHARS):
            return False
    return True


def _strip_urdu_diacritics(text: str) -> str:
    s = _URDU_AERAAB_RE.sub("", _nfc(text))
    return s.replace("ك", "ک").replace("ي", "ی").replace("\u200c", " ").strip()


def _detect_script_family(word: str) -> str:
    w = _nfc(word)
    if re.search(r"[\u0600-\u06FF]", w):
        return "urdu"
    if re.search(r"[\u0900-\u097F]", w):
        return "devanagari"
    return "latin"


def _derive_tutor_note(hi: str, ur: str, roman: str, ur_vocalized: str = "") -> str:
    notes: List[str] = []
    if "\u0958" in hi or "क़" in hi or "ق" in ur:
        notes.append("क़ (ق /q/): Deep uvular stop from back of throat")
    if "\u0959" in hi or "ख़" in hi or "خ" in ur:
        notes.append("ख़ (خ /x/): Soft velar scrape, unlike aspirated ख")
    if "\u095a" in hi or "ग़" in hi or "غ" in ur:
        notes.append("ग़ (غ /ɣ/): Gargled voiced uvular fricative")
    if _has_hi_z(hi) or any(ch in ur for ch in _URDU_Z_CHARS):
        notes.append("ज़ (/z/): Smooth alveolar buzz as in 'zoo', never hard 'ज'")
    if "\u095e" in hi or "फ़" in hi or "ف" in ur:
        notes.append("फ़ (ف /f/): Upper-teeth-to-lip labiodental fricative")
    if "ख़्वा" in hi or "خوا" in ur:
        notes.append("Silent Waav (خو): Softened labial glide without hard 'wa'")
    if "ع" in ur:
        notes.append("Ain (ع): Open throat vowel resonance")
    if "\u0651" in ur_vocalized:
        notes.append("Tashdeed (ّ): Hold geminated double consonant cleanly")
    if not notes:
        return "Authentic Hindustani Mushaira Diction"
    return " • ".join(notes[:2])


# =====================================================================
# Classical & Modern Urdu Poetic Tutor Corpus (Multi-Agent Mastery)
# Each tuple:
#   (hi, ur, ur_vocalized, ipa, roman_en_in, veena_cue, aliases_lat, aliases_dev_no_z, rule_tip)
# Note: Only put Latin tokens WITHOUT 'z' in `aliases_lat` if hi/ur contain NO /z/ sound,
# or pass only dotted Devanagari aliases to preserve strict J vs Z isolation.
# =====================================================================
_RAW_CURATED_URDU_ENTRIES: Tuple[Tuple[str, str, str, str, str, Optional[str], Tuple[str, ...], Tuple[str, ...], str], ...] = (
    # --- Uvular Qaf (क़ / ق) & Pharyngeal/Velar Gutturals ---
    ("तग़ाफ़ुल", "تغافل", "تَغافُل", "/t̪əɣaːfʊl/", "taghaaful", None, ("taghaaful", "taghaful"), ("तगाफुल", "तग़ाफुल", "तगाफ़ुल"), "ग़ + फ़ (/ɣ/ + /f/): Uvular Gh + labiodental F"),
    ("क़फ़स", "قفس", "قَفَس", "/qəfəs/", "qafas", None, ("qafas", "kafas"), ("कफ़स", "क़फस", "कफस"), "क़ + फ़ (/q/ + /f/): Deep Qaf stop + crisp F"),
    ("तिश्नगी", "تشنگی", "تِشْنَگِی", "/t̪ɪʃnəɡiː/", "tishnagee", "तिशनगी", ("tishnagi", "tishnagee"), ("तिशनगी",), "Short 'ti' + soft medial schwa drop in 'tish-nagi'"),
    ("क़ायनात", "کائنات", "کائِنات", "/qaːjnaːt̪/", "qaaynaat", None, ("qaaynaat", "kaynaat", "kainaat"), ("कायनात",), "क़ (/q/): Open diphthong 'qaa-y-naat'"),
    ("फ़िराक़", "فراق", "فِراق", "/fɪraːq/", "firaaq", None, ("firaaq", "firaq"), ("फिराक़", "फ़िराक", "फिराक"), "फ़ + क़ (/f/ + /q/): Crisp labiodental F + deep final Qaf"),
    ("रक़ीब", "رقیب", "رَقِیب", "/rəqiːb/", "raqeeb", None, ("raqeeb", "raqib"), ("रकीब",), "क़ (/q/): Long stressed '-qeeb' ending"),
    ("शफ़क़", "شفق", "شَفَق", "/ʃəfəq/", "shafaq", None, ("shafaq", "shafak"), ("शफक़", "शफ़क", "शफक"), "फ़ + क़ (/f/ + /q/):Crisp dusk glow consonance"),
    ("फ़लक", "فلک", "فَلَک", "/fələk/", "falak", None, ("falak",), ("फलक",), "फ़ (/f/): Light short vowels throughout 'fa-lak'"),
    ("फ़रेब", "فریب", "فَرِیب", "/fəreːb/", "fareb", None, ("fareb", "faraib"), ("फरेब",), "फ़ (/f/): Smooth long 'eh' in '-reb'"),
    ("फ़ितरत", "فطرت", "فِطْرَت", "/fɪt̪rət̪/", "fitrat", None, ("fitrat",), ("फितरत",), "फ़ (/f/): Crisp cluster 'fit-rat' without vowel insertion"),
    ("क़ातिल", "قاتل", "قاتِل", "/qaːt̪ɪl/", "qaatil", None, ("qaatil", "qatil", "katil"), ("कातिल",), "क़ (/q/): Deep throaty Qaf opening"),
    ("क़त्ल", "قتل", "قَتْل", "/qət̪l/", "qatl", None, ("qatl", "qatal", "katal"), ("कत्ल", "क़तल"), "क़ (/q/): Clean 'qatl' cluster without heavy trailing 'a'"),
    ("अक़्ल", "عقل", "عَقْل", "/əql/", "aql", None, ("aql", "aqal"), ("अक्ल", "अक़ल"), "ع + ق: Deep Ain + Qaf cluster"),
    ("नक़्श", "نقش", "نَقْش", "/nəqʃ/", "naqsh", None, ("naqsh", "naksh"), ("नक्श", "नक़्श"), "क़ (/q/): Short sharp 'naq-sh'"),
    ("इक़रार", "اقرار", "اِقْرار", "/ɪqraːr/", "iqraar", None, ("iqraar", "iqrar", "ikrar"), ("इकरार",), "क़ (/q/): Light short 'iq-' before sustained '-raar'"),
    ("इत्तिफ़ाक़", "اتفاق", "اِتِّفاق", "/ɪt̪ːɪfaːq/", "ittifaaq", None, ("ittifaaq", "ittifaq"), ("इत्तिफाक़", "इत्तिफ़ाक"), "Tashdeed 'tt' + फ़ + क़"),
    ("तअल्लुक़", "تعلق", "تَعَلُّق", "/t̪əəllʊq/", "taalluq", None, ("taalluq", "talluq"), ("तल्लुक", "तअल्लुक"), "Ain + Tashdeed 'll' + final Qaf"),
    ("माशूक़", "معشوق", "مَعْشُوق", "/məʃuːq/", "maashooq", None, ("maashooq", "mashooq", "mashuk"), ("माशूक",), "ع + ق: Deep long '-shooq' closure"),
    ("साक़ी", "ساقی", "ساقِی", "/saːqiː/", "saaqee", None, ("saaqee", "saaqi", "saqi", "saki"), ("साकी",), "क़ (/q/): Classical deep Qaf + long '-ee'"),
    ("क़द्र", "قدر", "قَدْر", "/qəd̪r/", "qadr", None, ("qadr", "qadar", "kadar"), ("कद्र",), "क़ (/q/): Crisp closing '-dr' cluster"),
    ("क़बूल", "قبول", "قَبُول", "/qəbuːl/", "qubool", None, ("qubool", "qabool", "kubool"), ("कबूल",), "क़ (/q/): Deep Qaf + long '-bool'"),
    ("मुक़द्दर", "مقدر", "مُقَدَّر", "/mʊqəd̪ːər/", "muqaddar", None, ("muqaddar", "mukaddar"), ("मुकद्दर",), "क़ + Tashdeed 'dd': Geminated 'd-d' weight"),
    ("मुक़ाम", "مقام", "مَقام", "/mʊqaːm/", "muqaam", None, ("muqaam", "muqam", "mukaam"), ("मुकाम",), "क़ (/q/): Smooth '-qaam' cadence"),
    ("मुक़ाबिल", "مقابل", "مُقابِل", "/mʊqaːbɪl/", "muqaabil", None, ("muqaabil", "mukabil"), ("मुकाबिल",), "क़ (/q/): Steady long vowel '-qaa-'"),
    ("तख़्लीक़", "تخلیق", "تَخْلِیق", "/t̪əxliːq/", "takhleeq", None, ("takhleeq", "takhliq"), ("तखलीक़", "तख़्लीक"), "ख़ + क़ (/x/ + /q/): Velar Khay + deep Qaf"),
    ("क़िस्सा", "قصہ", "قِصَّہ", "/qɪsːaː/", "qissaa", None, ("qissa", "qissaa", "kissa"), ("किस्सा",), "क़ + Tashdeed 'ss': Heavy doubled S"),
    ("काफ़िला", "قافلہ", "قافِلہ", "/qaːfɪlaː/", "qaafilaa", None, ("qaafila", "kafila"), ("काफिला", "क़ाफ़िला"), "क़ + फ़ (/q/ + /f/)"),
    ("सदक़ा", "صدقہ", "صَدْقَہ", "/səd̪qaː/", "sadqaa", None, ("sadqa", "sadqaa"), ("सदका",), "Emphatic S + deep Qaf"),
    ("रुक़्क़ा", "رقعہ", "رُقْعَہ", "/rʊqːaː/", "ruqqaa", None, ("ruqqa",), ("रुक्का",), "Deep geminated Qaf"),
    ("वाक़िफ़", "واقف", "واقِف", "/ʋaːqɪf/", "waaqif", None, ("waaqif", "waqif", "wakif"), ("वाकिफ", "वाक़िफ"), "क़ + फ़ (/q/ + /f/)"),
    ("मशरिक़", "مشرق", "مَشْرِق", "/məʃrɪq/", "mashriq", None, ("mashriq", "mashrik"), ("मशरिक",), "Final deep uvular Qaf"),
    ("मग़रिब", "مغرب", "مَغْرِب", "/məɣrɪb/", "maghrib", None, ("maghrib",), ("मगरिब",), "ग़ (/ɣ/): Gargled Gh before short '-rib'"),
    ("ख़ल्वत", "خلوت", "خَلْوَت", "/xəlʋət̪/", "khalwat", "खल-वत", ("khalwat", "khilwat"), ("खल्वत",), "ख़ (/x/): Crisp two-syllable 'khal-wat'"),
    ("रुख़सत", "رخصت", "رُخْصَت", "/rʊxsət̪/", "rukhsat", None, ("rukhsat",), ("रुखसत",), "ख़ (/x/): Light breathy scrape before 'sat'"),
    ("सुख़न", "سخن", "سُخَن", "/sʊxən/", "sukhan", None, ("sukhan",), ("सुखन",), "ख़ (/x/): Classical poetic speech 'su-khan'"),
    ("शख़्स", "شخص", "شَخْص", "/ʃəxs/", "shakhs", None, ("shakhs",), ("शख्स",), "ख़ (/x/): Clean final cluster 'shakh-s'"),
    ("सख़्त", "سخت", "سَخْت", "/səxt̪/", "sakht", None, ("sakht",), ("सख्त",), "ख़ (/x/): Firm 'kh-t' coda without vowel tail"),
    ("बख़्त", "بخت", "بَخْت", "/bəxt̪/", "bakht", None, ("bakht",), ("बख्त",), "ख़ (/x/): Crisp 'kh-t' ending"),
    ("तख़्त", "تخت", "تَخْت", "/t̪əxt̪/", "takht", None, ("takht",), ("तख्त",), "ख़ (/x/): Crisp 'kh-t' ending"),
    ("बदबख़्त", "بدبخت", "بَدْبَخْت", "/bəd̪bəxt̪/", "badbakht", None, ("badbakht",), ("बदबख्त",), "ख़ (/x/): Paired stress 'bad-bakht'"),
    ("कमबख़्त", "کمبخت", "کَمْبَخْت", "/kəmbəxt̪/", "kambakht", None, ("kambakht",), ("कमबख्त",), "ख़ (/x/): Nasal 'kam-bakht'"),
    ("ख़ंजर", "خنجر", "خَنْجَر", "/xəndʒər/", "khanjar", None, ("khanjar",), ("खंजर",), "ख़ (/x/) + hard ج (j as in jug)"),
    ("ख़फ़ा", "خفا", "خَفا", "/xəfaː/", "khafaa", None, ("khafa", "khafaa"), ("खफा", "ख़फा"), "ख़ + फ़ (/x/ + /f/)"),
    ("ख़ौफ़", "خوف", "خَوْف", "/xɔːf/", "khauf", None, ("khauf",), ("खौफ", "ख़ौफ"), "ख़ + फ़ (/x/ + /f/)"),
    ("ख़राबा", "خرابہ", "خَرابَہ", "/xəraːbaː/", "kharaabaa", None, ("kharaaba",), ("खराबा",), "ख़ (/x/): Deep velar onset"),
    ("ख़ुदी", "خودی", "خُودِی", "/xʊd̪iː/", "khudee", None, ("khudi", "khudee"), ("खुदी",), "ख़ (/x/): Short 'u' despite written Waav (خودی -> ख़ुदी)"),
    ("ख़्वाहिश", "خواہش", "خْواہِش", "/xaːɦɪʃ/", "khaahish", None, ("khwahish", "khwaahish", "khaahish"), ("ख्वाहिश",), "Silent Waav (خْوا -> ख़ा-हिश): Softened labial glide"),
    ("दरख़्वास्त", "درخواست", "دَرْخْواسْت", "/d̪ərxaːst̪/", "darkhaast", None, ("darkhwast", "darkhwaast", "darkhaast"), ("दरख्वास्त",), "Silent Waav (خْوا -> ख़ा): 'dar-khaast'"),
    ("मैख़ाना", "میخانہ", "مَیْخانَہ", "/mɛːxaːnaː/", "maikhaanaa", None, ("maikhana", "maikhaana"), ("मैखाना",), "ख़ (/x/): Open diphthong 'mai-khaanaa'"),
    ("तख़य्युल", "تخیل", "تَخَیُّل", "/t̪əxəjːʊl/", "takhayyul", None, ("takhayyul",), ("तखय्युल",), "ख़ + Tashdeed 'yy': Geminated Y glide"),
    ("मुख़्तसर", "مختصر", "مُخْتَصَر", "/mʊxt̪əsər/", "mukhtasar", None, ("mukhtasar",), ("मुख्तसर",), "ख़ (/x/): Balanced 3-beat 'mukh-ta-sar'"),
    # --- Guttural Ghain (ग़ / غ) ---
    ("ग़फ़लत", "غفلت", "غَفْلَت", "/ɣəflət̪/", "ghaflat", None, ("ghaflat",), ("गफलत", "ग़फलत", "गफ़लत"), "ग़ + फ़ (/ɣ/ + /f/): Gargled Gh + labiodental F"),
    ("मग़रूर", "مغرور", "مَغْرُور", "/məɣruːr/", "maghroor", None, ("maghroor", "magroor"), ("मगरूर",), "ग़ (/ɣ/): Deep throat Gh before sustained '-roor'"),
    ("अग़्यार", "اغیار", "اَغْیار", "/əɣjaːr/", "aghyaar", None, ("aghyaar", "agyaar"), ("अगयार",), "ग़ (/ɣ/): Gargled 'agh-yaar'"),
    ("नग़मा", "نغمہ", "نَغْمَہ", "/nəɣmaː/", "naghmaa", None, ("naghma", "nagma"), ("नगमा", "नग़मा"), "ग़ (/ɣ/): Musical guttural 'nagh-maa'"),
    ("रग़बत", "رغبت", "رَغْبَت", "/rəɣbət̪/", "raghbat", None, ("raghbat",), ("रगबत",), "ग़ (/ɣ/): Deep throat Gh before 'bat'"),
    ("ग़ुबार", "غبار", "غُبار", "/ɣʊbaːr/", "ghubaar", None, ("ghubaar", "gubaar"), ("गुबार",), "ग़ (/ɣ/): Guttural 'ghu-baar'"),
    ("ग़नीमत", "غنیمت", "غَنِیمَت", "/ɣəniːmət̪/", "ghaneemat", None, ("ghaneemat", "ganimat"), ("गनीमत",), "ग़ (/ɣ/): Smooth '-nee-' stretch"),
    ("मशग़ूल", "مشغول", "مَشْغُول", "/məʃɣuːl/", "mashghool", None, ("mashghool", "mashgul"), ("मशगूल",), "ग़ (/ɣ/): Sustained '-ghool'"),
    ("पैग़ाम", "پیغام", "پَیْغام", "/pɛːɣaːm/", "paighaam", None, ("paighaam", "paigam"), ("पैगाम",), "ग़ (/ɣ/): Open 'pai-ghaam'"),
    ("ग़मगुसार", "غمگسار", "غَمْگُسار", "/ɣəmɡʊsaːr/", "ghamgusaar", None, ("ghamgusaar", "ghamgusar"), ("गमगुसार",), "ग़ (/ɣ/) onset + plain گ (g) in '-gusaar'"),
    ("ग़ैरत", "غیرت", "غَیْرَت", "/ɣɛːrət̪/", "ghairat", None, ("ghairat",), ("गैरत",), "ग़ (/ɣ/): Crisp 'ghai-rat'"),
    # --- Pure Smooth Z (ज़ / ز ذ ض ظ) across all engines (Kavya uses smooth 'z' cue!) ---
    ("ज़िंदान", "زندان", "زِنْدان", "/zɪnd̪aːn/", "zindaan", "zindaan", ("zindaan", "zindan"), (), "ज़ (/z/): Smooth alveolar Z buzz like 'zoo'"),
    ("ज़ीस्त", "زیست", "زِیسْت", "/ziːst̪/", "zeest", "zeest", ("zeest", "zist"), (), "ज़ (/z/): Clean buzz + tight '-st' poetic coda"),
    ("इज़्ज़त", "عزت", "عِزَّت", "/ɪzːət̪/", "izzat", "izzat", ("izzat",), (), "Ain + Tashdeed 'ज़्ज़': Held alveolar Z buzz"),
    ("इज़हार", "اظہار", "اِظْہار", "/ɪzɦaːr/", "izhaar", "izhaar", ("izhaar", "izhar"), (), "ज़ (/z/): Smooth 'iz-haar' without swallowing 'h'"),
    ("अज़ीज़", "عزیز", "عَزِیز", "/əziːz/", "azeez", "azeez", ("azeez", "aziz"), (), "Ain + double ज़ (/z/) resonance"),
    ("एतराज़", "اعتراض", "اِعْتِراض", "/eːt̪əraːz/", "aitraaz", "aitraaz", ("aitraaz", "aitraz"), (), "Ain + final ज़ (/z/): Clear '-raaz' buzz"),
    ("तर्ज़", "طرز", "طَرْز", "/t̪ərz/", "tarz", "tarz", ("tarz",), (), "ज़ (/z/): Crisp poetic '-rz' buzz"),
    ("मर्ज़", "مرض", "مَرْض", "/mərz/", "marz", "marz", ("marz",), (), "ज़ (/z/): Smooth '-rz' ending"),
    ("अर्ज़", "عرض", "عَرْض", "/ərz/", "arz", "arz", ("arz",), (), "Ain + ज़ (/z/): Smooth 'ar-z' buzz"),
    ("ज़र्फ़", "ظرف", "ظَرْف", "/zərf/", "zarf", "zarf", ("zarf",), (), "ज़ + फ़ (/z/ + /f/): Buzzing Z + crisp F"),
    ("नज़ाकत", "نزاکت", "نَزاکَت", "/nəzaːkət̪/", "nazaakat", "nazaakat", ("nazaakat", "nazakat"), (), "ज़ (/z/): Graceful long '-zaa-'"),
    ("दिलनवाज़", "دلنواز", "دِلْنَواز", "/d̪ɪlnəʋaːz/", "dilnawaaz", "dilnawaaz", ("dilnawaaz", "dilnawaz"), (), "ज़ (/z/): Final smooth '-waaz'"),
    ("गुलज़ार", "گلزار", "گُلْزار", "/ɡʊlzaːr/", "gulzaar", "gulzaar", ("gulzaar", "gulzar"), (), "ज़ (/z/): Floral 'gul-zaar' buzz"),
    ("ख़िज़ाँ", "خزاں", "خِزاں", "/xɪzaː̃/", "khizaan", "khizaan", ("khizaan", "khizan"), (), "ख़ + ज़ (/x/ + /z/): Velar Khay + nasalized Z"),
    ("आग़ाज़", "آغاز", "آغاز", "/aːɣaːz/", "aaghaaz", "aaghaaz", ("aaghaaz", "aaghaz"), (), "ग़ + ज़ (/ɣ/ + /z/): Uvular Gh + final Z"),
    ("सोज़", "سوز", "سوز", "/soːz/", "soz", "soz", ("soz",), (), "ज़ (/z/): Sustained long 'o' into clean Z"),
    ("रोज़", "روز", "روز", "/roːz/", "roz", "roz", ("roz",), (), "ज़ (/z/): Clean Z buzz like 'rose'"),
    ("हज़ार", "ہزار", "ہَزار", "/ɦəzaːr/", "hazaar", "hazaar", ("hazaar", "hazar"), (), "ज़ (/z/): Breathy 'h' + smooth 'zaar'"),
    ("तेज़", "تیز", "تیز", "/t̪eːz/", "tez", "tez", ("tez",), (), "ज़ (/z/): Crisp Z closure, never 'tej'"),
    ("नवाज़िश", "نوازش", "نَوازِش", "/nəʋaːzɪʃ/", "nawaazish", "nawaazish", ("nawaazish", "nawazish"), (), "ज़ (/z/): Flowing 'na-waa-zish'"),
    ("ज़र्रा", "ذرہ", "ذَرَّہ", "/zərːaː/", "zarraa", "zarra", ("zarra",), (), "ज़ + Tashdeed 'र्र': Smooth Z into trilled R"),
    ("ज़हर", "زہر", "زَہَر", "/zɛɦər/", "zeher", "zeher", ("zahar", "zeher", "zehar"), (), "ज़ (/z/) + medial-h lowering ('ze-her', not 'za-har')"),
    ("ज़ब्त", "ضبط", "ضَبْط", "/zəbt̪/", "zabt", "zabt", ("zabt",), (), "ज़ (/z/): Tight 'zab-t' cluster"),
    ("ज़बान", "زبان", "زَبان", "/zəbaːn/", "zabaan", "zabaan", ("zabaan", "zaban", "zubaan"), (), "ज़ (/z/): Clear opening 'z' buzz"),
    ("ज़हमत", "زحمت", "زَحْمَت", "/zɛɦmət̪/", "zehmat", "zehmat", ("zehmat", "zahmat"), (), "ज़ (/z/) + pharyngeal ح medial lowering"),
    ("दरवाज़ा", "دروازہ", "دَرْوازَہ", "/d̪ərʋaːzaː/", "darwaazaa", "darwaaza", ("darwaaza", "darwaza"), (), "ज़ (/z/): Clean '-waa-zaa'"),
    ("दरवाज़े", "دروازے", "دَرْوازے", "/d̪ərʋaːzeː/", "darwaazay", "darwaazay", ("darwaazay", "darwaaze", "darwaze"), (), "ज़ (/z/): Inflected '-zay' prevents silent-e cutoff"),
    ("वज़्न", "وزن", "وَزْن", "/ʋəzn/", "wazn", "wazn", ("wazn", "wazan"), (), "ज़ (/z/): Poetic prosody weight 'waz-n'"),
    ("ख़ज़ाना", "خزانہ", "خَزانَہ", "/xəzaːnaː/", "khazaanaa", "khazaana", ("khazaana", "khazana"), (), "ख़ + ज़ (/x/ + /z/)"),
    # --- Labiodental Fa (फ़ / ف), Ain (ع), Tashdeed & Classical Poetic Cadence ---
    ("हर्फ़", "حرف", "حَرْف", "/ɦərf/", "harf", None, ("harf",), ("हर्फ",), "ح + ف: Pharyngeal H + labiodental F"),
    ("नफ़स", "نفس", "نَفَس", "/nəfəs/", "nafas", None, ("nafas",), ("नफस",), "फ़ (/f/): Crisp breath 'na-fas'"),
    ("उल्फ़त", "الفت", "اُلْفَت", "/ʊlfət̪/", "ulfat", None, ("ulfat",), ("उल्फत",), "फ़ (/f/): Soft 'ul-fat'"),
    ("शराफ़त", "شرافت", "شَرافَت", "/ʃəraːfət̪/", "sharaafat", None, ("sharaafat", "sharafat"), ("शराफत",), "फ़ (/f/): Balanced '-raa-fat'"),
    ("ग़म", "غم", "غَم", "/ɣəm/", "gham", None, (), ("गम",), "ग़ (/ɣ/): Classic gargled Gh"),
    ("तहज़ीब", "تہذیب", "تَہْذِیب", "/t̪ɛɦziːb/", "tahzeeb", "tahzeeb", ("tahzeeb", "tehzeeb"), (), "Medial ح/ہ lowering ('teh-') + smooth Z"),
    ("तसव्वुर", "تصور", "تَصَوُّر", "/t̪əsəʋːʊr/", "tasawwur", None, ("tasawwur",), ("तसव्वुर",), "Tashdeed 'ww': Held doubled W resonance"),
    ("गुफ़्तगू", "گفتگو", "گُفْتَگُو", "/ɡʊft̪əɡuː/", "guftagoo", None, ("guftagoo", "guftagu"), ("गुफ्तगू",), "फ़ (/f/): Flowing 'guf-ta-goo'"),
    ("जुस्तजू", "جستجو", "جُسْتَجُو", "/dʒʊst̪ədʒuː/", "justajoo", None, ("justajoo", "justaju"), ("जुस्तजू",), "Hard ج (J as in jug) + sustained '-joo'"),
    ("आरज़ू", "آرزو", "آرْزُو", "/aːrzuː/", "aarzoo", "aarzoo", ("aarzoo", "arzu", "aarzu"), (), "ज़ (/z/): Open long 'aar-' + smooth '-zoo'"),
    ("आवारगी", "آوارگی", "آوارَگِی", "/aːʋaːrəɡiː/", "aawaargee", None, ("aawaargi", "awargi"), ("आवारगी",), "Poetic meter drops weak middle schwa: 'aa-waar-gee'"),
    ("बेख़ुदी", "بےخودی", "بےخُودِی", "/beːxʊd̪iː/", "bekhudee", None, ("bekhudi", "bekhudee"), ("बेखुदी",), "ख़ (/x/): Clear 'be-khudee'"),
    ("इल्तिजा", "التجا", "اِلْتِجا", "/ɪlt̪ɪdʒaː/", "iltijaa", None, ("iltija", "iltijaa"), ("इल्तिजा",), "Hard ج (J as in jug): Supplication 'il-tijaa'"),
    ("इबादत", "عبادت", "عِبادَت", "/ɪbaːd̪ət̪/", "ibaadat", None, ("ibaadat", "ibadat"), ("इबादत",), "Ain (ع): Open throat 'i-baa-dat'"),
    ("मासूम", "معصوم", "مَعْصُوم", "/məʔsuːm/", "maasoom", None, ("maasoom", "masoom"), ("मासूम",), "ع + ص: Soft Ain glide + emphatic S"),
    ("महरूम", "محروم", "مَحْرُوم", "/mɛɦruːm/", "mehroom", "मेह्रूम", ("mehroom", "mahroom"), ("मेह्रूम",), "Pharyngeal ح lowers 'ma-' gently toward 'meh-room'"),
    ("मेहवर", "محور", "مِحْوَر", "/mɛɦʋər/", "mehwar", None, ("mehwar", "mahwar"), ("मेहवर",), "Medial pharyngeal ح breathy 'meh-war'"),
    ("इम्तिहान", "امتحان", "اِمْتِحان", "/ɪmt̪ɪɦaːn/", "imtihaan", None, ("imtihaan", "imtihan"), ("इम्तिहान",), "ح (/ɦ/): Clear final '-haan'"),
    ("तबियत", "طبیعت", "طَبِیعَت", "/t̪əbiːət̪/", "tabiyat", None, ("tabiyat", "tabeeyat"), ("तबीयत",), "ع (Ain): Gentle vowel hiatus '-bee-at'"),
    ("ताबीर", "تعبیر", "تَعْبِیر", "/t̪aːbiːr/", "taabeer", None, ("taabeer", "tabeer"), ("ताबीर",), "ع (Ain): Lengthens opening 'taa-' cleanly"),
    ("हिज्र", "ہجر", "ہِجْر", "/ɦɪdʒr/", "hijr", None, ("hijr",), ("हिज्र",), "Hard ج (J as in jug) + sharp poetic '-jr' cluster"),
    ("विसाल", "وصال", "وِصال", "/ʋɪsaːl/", "wisaal", None, ("wisaal", "visaal"), ("विसाल",), "Emphatic ص: Open pure 'wi-saal'"),
    ("तक़दीर", "تقدیر", "تَقْدِیر", "/t̪əqd̪iːr/", "taqdeer", None, ("taqdeer", "takdeer"), ("तकदीर",), "क़ (/q/): Deep Qaf before dental 'd'"),
    ("तस्वीर", "تصویر", "تَصْوِیر", "/t̪əsʋiːr/", "tasveer", None, ("tasveer", "tasvir"), ("तस्वीर",), "Emphatic ص: Crisp 'tas-veer' cluster"),
    ("मुंसिफ़", "منصف", "مُنْصِف", "/mʊnsɪf/", "munsif", None, ("munsif",), ("मुंसिफ",), "फ़ (/f/): Soft nasalized 'mun-sif'"),
    ("रुसवाई", "رسوائی", "رُسْوائِی", "/rʊsʋaːiː/", "ruswaaee", None, ("ruswaai", "ruswai"), ("रुसवाई",), "Clean medial '-s-waa-' gliding into '-ee'"),
    ("बदनामी", "بدنامی", "بَدْنامِی", "/bəd̪naːmiː/", "badnaamee", None, ("badnaami", "badnami"), ("बदनामी",), "Two balanced halves 'bad-naa-mee'"),
    ("शमशीर", "شمشیر", "شَمْشِیر", "/ʃəmʃiːr/", "shamsheer", None, ("shamsheer", "shamshir"), ("शमशीर",), "Crisp doubled palatal 'sh'"),
    ("मसनद", "مسند", "مَسْنَد", "/məsnəd̪/", "masnad", None, ("masnad",), ("मसनद",), "Crisp 'mas-nad' cluster"),
    ("तक़ल्लुफ़", "تکلف", "تَکَلُّف", "/t̪əkəlːʊf/", "takalluf", None, ("takalluf",), ("तकल्लुफ़", "तकल्लुफ"), "Tashdeed 'll' + फ़ (/f/)"),
    ("ज़ेवर", "زیور", "زِیوَر", "/zeːʋər/", "zewar", "zewar", ("zewar", "zevar"), (), "ज़ (/z/): Smooth buzz + soft '-war'"),
    ("फ़रिश्ता", "فرشتہ", "فِرِشْتَہ", "/fɪrɪʃt̪aː/", "farishtaa", None, ("farishta", "ferishta"), ("फरिश्ता",), "फ़ (/f/): Smooth 'fa-rish-taa'"),
    ("तन्हाई", "تنہائی", "تَنْہائِی", "/t̪ənɦaːiː/", "tanhaaee", None, ("tanhaai", "tanhai", "tanhayi"), ("तन्हाई",), "Breathy 'h' bridging cleanly into '-aa-ee'"),
    ("बहर", "بحر", "بَحْر", "/bɛɦər/", "beher", None, ("beher", "bahr"), ("बहर",), "Poetic meter 'be-her' (medial-h lowering)"),
    ("कहर", "قہر", "قَہَر", "/qɛɦər/", "qeher", None, ("qeher", "qahar", "kahar"), ("कहर",), "क़ + ح lowering -> 'qeh-er'"),
    ("शहर", "شہر", "شَہَر", "/ʃɛɦər/", "sheher", None, ("sheher", "shahar"), ("शहर",), "Medial-h lowering -> 'she-her'"),
    ("मुंतज़िर", "منتظر", "مُنْتَظِر", "/mʊnt̪əzɪr/", "muntazir", "muntazir", ("muntazir",), (), "ज़ (/z/): Clean '-tazir' alveolar buzz"),
    ("ग़ज़ल", "غزل", "غَزَل", "/ɣəzəl/", "ghazal", "ghazal", ("ghazal", "ghazals"), ("गजल", "ग़जल"), "ग़ + ज़ (/ɣ/ + /z/): Uvular Gh + alveolar Z"),
    ("काश", "کاش", "کاش", "/kaːʃ/", "kaash", None, ("kaash", "kash"), (), "Sustained long 'aa' before soft 'sh' sigh"),
    ("मुसलसल", "مسلسل", "مُسَلْسَل", "/mʊsəlsəl/", "musalsal", None, ("musalsal",), (), "Unbroken 3-beat flow 'mu-sal-sal' without swallowing syllables"),
    ("शबनम", "شبنم", "شَبْنَم", "/ʃəbnəm/", "shabnam", None, ("shabnam",), (), "Crisp two-beat 'shab-nam' dew cadence"),
    ("सहरा", "صحرا", "صَحْرا", "/sɛɦraː/", "sehraa", None, ("sahraa", "sehra", "sehraa"), (), "Emphatic ص + ح lowering: 'seh-raa'"),
    ("ख़लिश", "خلش", "خَلِش", "/xəlɪʃ/", "khalish", None, ("khalish",), ("खलिश",), "ख़ (/x/): Velar Khay + crisp '-lish'"),
)

# Scholarly Wiktionary ISO-15919 `ur-IPA` / `tr` mapping pieces
_SCHOLARLY_MULTI_TOKENS: Tuple[Tuple[str, str, str], ...] = (
    # (pattern, devanagari, en_in_roman)
    ("kʰ", "ख", "kh"),
    ("gʰ", "घ", "gh"),
    ("dʒʰ", "झ", "jh"),
    ("tʃʰ", "छ", "chh"),
    ("tʃ", "च", "ch"),
    ("dʒ", "ज", "j"),
    ("ṛh", "ढ़", "rh"),
    ("dʰ", "ध", "dh"),
    ("tʰ", "थ", "th"),
    ("bʰ", "भ", "bh"),
    ("pʰ", "फ", "ph"),
    ("chh", "छ", "chh"),
    ("ch", "च", "ch"),
    ("kh", "ख", "kh"),
    ("gh", "घ", "gh"),
    ("jh", "झ", "jh"),
    ("bh", "भ", "bh"),
    ("ph", "फ", "ph"),
    ("th", "थ", "th"),
    ("dh", "ध", "dh"),
    ("ṭh", "ठ", "th"),
    ("ḍh", "ढ", "dh"),
    ("sh", "श", "sh"),
    ("ś", "श", "sh"),
    ("š", "श", "sh"),
    ("ṣ", "ष", "sh"),
    ("ž", "झ़", "zh"),
    ("xʷ", "ख़्व", "kh"),
    ("ġ", "ग़", "gh"),
    ("ɣ", "ग़", "gh"),
    ("x", "ख़", "kh"),
    ("q", "क़", "q"),
    ("z", "ज़", "z"),
    ("f", "फ़", "f"),
    ("ṛ", "ड़", "r"),
    ("ṭ", "ट", "t"),
    ("ḍ", "ड", "d"),
    ("ṇ", "ण", "n"),
    ("ñ", "ञ", "n"),
    ("ṅ", "ङ", "n"),
    ("ṃ", "ं", "n"),
    ("m̃", "ँ", "n"),
    ("ā", "ा", "aa"),
    ("ī", "ी", "ee"),
    ("ū", "ू", "oo"),
    ("ai", "ै", "ai"),
    ("au", "ौ", "au"),
    ("ē", "े", "ay"),
    ("ō", "ो", "o"),
    ("e", "े", "e"),
    ("o", "ो", "o"),
    ("i", "ि", "i"),
    ("u", "ु", "u"),
    ("a", "", "a"),
)


def _scholarly_ur_roman_to_devanagari(tr: str) -> str:
    """
    Compiles scholarly Wiktionary `ur-IPA` transliteration (e.g. `taġāful`, `guftugū`, `xāmośī`, `tasavvur`)
    into nuqta-exact Devanagari without mutating hard-J sounds.
    """
    raw = _nfc(tr).lower().strip()
    raw = re.sub(r"[ˈˌ/\[\]<>()\"']", "", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw:
        return ""

    vowel_to_matra = {"a": "", "ā": "ा", "i": "ि", "ī": "ी", "u": "ु", "ū": "ू", "e": "े", "ē": "े", "o": "ो", "ō": "ो", "ai": "ै", "au": "ौ"}
    matra_to_indep = {"": "अ", "ा": "आ", "ि": "इ", "ी": "ई", "ु": "उ", "ू": "ऊ", "े": "ए", "ै": "ऐ", "ो": "ओ", "ौ": "औ"}
    cons_map = {
        "q": "क़", "x": "ख़", "xʷ": "ख़्व", "ġ": "ग़", "ɣ": "ग़", "z": "ज़", "f": "फ़", "ž": "झ़",
        "k": "क", "kh": "ख", "g": "ग", "gh": "घ", "c": "च", "ch": "च", "chh": "छ", "tʃ": "च", "tʃʰ": "छ",
        "j": "ज", "dʒ": "ज", "jh": "झ", "ṭ": "ट", "ṭh": "ठ", "ḍ": "ड", "ḍh": "ढ", "ṛ": "ड़", "ṛh": "ढ़",
        "t": "त", "th": "थ", "d": "द", "dh": "ध", "n": "न", "ṇ": "ण", "p": "प", "ph": "फ", "b": "ब", "bh": "भ",
        "m": "म", "y": "य", "r": "र", "l": "ल", "v": "व", "w": "व", "s": "स", "ś": "श", "sh": "श", "h": "ह", "ɦ": "ह",
    }

    words_out: List[str] = []
    for word in raw.split(" "):
        w = word.strip("-,.")
        if not w:
            continue
        i = 0
        out: List[str] = []
        last_was_cons = False
        while i < len(w):
            if w[i] in ("ṃ", "m̃", "̃", "ṅ", "ṁ"):
                out.append("ँ" if w[i] == "m̃" else "ं")
                last_was_cons = False
                i += 1
                continue
            matched_v = None
            for vk in ("ai", "au", "ā", "ī", "ū", "ē", "ō", "a", "i", "u", "e", "o"):
                if w.startswith(vk, i):
                    matched_v = vk
                    break
            if matched_v is not None:
                matra = vowel_to_matra[matched_v]
                if last_was_cons:
                    if matra:
                        out.append(matra)
                else:
                    out.append(matra_to_indep[matra])
                last_was_cons = False
                i += len(matched_v)
                continue

            matched_c = None
            for ck in sorted(cons_map.keys(), key=len, reverse=True):
                if w.startswith(ck, i):
                    matched_c = ck
                    break
            if matched_c is not None:
                if last_was_cons:
                    # Consonant cluster -> insert halant on previous consonant
                    out.append("\u094d")
                out.append(cons_map[matched_c])
                last_was_cons = True
                i += len(matched_c)
                continue

            last_was_cons = False
            i += 1

        word_dev = _nfc("".join(out))
        word_dev = word_dev.rstrip("\u094d")
        if word_dev:
            words_out.append(word_dev)

    return " ".join(words_out)


def _scholarly_ur_roman_to_en_in(tr: str) -> str:
    raw = _nfc(tr).lower().strip()
    raw = re.sub(r"[ˈˌ/\[\]<>()\"']", "", raw)
    if not raw:
        return ""
    repls = (
        ("xʷ", "kh"), ("x", "kh"), ("ġ", "gh"), ("ɣ", "gh"), ("q", "q"),
        ("ś", "sh"), ("š", "sh"), ("ž", "zh"), ("ṛh", "rh"), ("ṛ", "r"),
        ("ṭ", "t"), ("ḍ", "d"), ("ṇ", "n"), ("m̃", "n"), ("ṃ", "n"),
        ("ā", "aa"), ("ī", "ee"), ("ū", "oo"), ("ē", "ay"), ("ō", "o"), ("v", "w"),
    )
    out = raw
    for s, d in repls:
        out = out.replace(s, d)
    out = re.sub(r"c(?!h)", "ch", out)
    out = re.sub(r"e\b", "ay", out)
    return re.sub(r"[^a-z\s-]", "", out).strip()


def _urdu_vocalized_to_devanagari(vocalized_ur: str) -> str:
    """
    Converts vocalized Urdu script with aeraab (e.g. `تَغافُل`, `قَفَس`, `تِشْنَگِی`, `عِزَّت`, `فِراق`)
    into accurate nuqta-preserving Devanagari.
    """
    ur = _nfc(vocalized_ur).strip()
    if not ur:
        return ""
    try:
        from backend.jay_scripts import urdu_to_jay_devanagari
    except Exception:
        urdu_to_jay_devanagari = None

    # Expand Tashdeed (\u0651) regardless of vowel order (\u064E\u0651 or \u0651\u064E)
    expanded = re.sub(
        r"([\u0620-\u064A\u0679-\u06D2])([\u064E\u0650\u064F])?\u0651",
        lambda m: f"{m.group(1)}\u0652{m.group(1)}{m.group(2) or ''}",
        ur,
    )

    # First handle simple clear vowelized CV cues via character walker when aeraab diacritics exist
    has_aeraab = bool(re.search(r"[\u064E\u0650\u064F\u0652]", expanded))
    if not has_aeraab and urdu_to_jay_devanagari:
        return urdu_to_jay_devanagari(_strip_urdu_diacritics(expanded))

    c_map = {
        "ب": "ब", "پ": "प", "ت": "त", "ٹ": "ट", "ث": "स",
        "ج": "ज", "چ": "च", "ح": "ह", "خ": "ख़", "د": "द",
        "ڈ": "ड", "ذ": "ज़", "ر": "र", "ڑ": "ड़", "ز": "ज़",
        "ژ": "झ़", "س": "स", "ش": "श", "ص": "स", "ض": "ज़",
        "ط": "त", "ظ": "ज़", "ع": "", "غ": "ग़", "ف": "फ़",
        "ق": "क़", "ک": "क", "گ": "ग", "ل": "ल", "م": "म",
        "ن": "न", "ں": "ँ", "ہ": "ह", "ھ": "ह", "ء": "",
    }
    words_out: List[str] = []
    for word in expanded.split():
        i = 0
        out: List[str] = []
        n = len(word)
        while i < n:
            ch = word[i]
            nxt = word[i + 1] if i + 1 < n else ""
            nxt2 = word[i + 2] if i + 2 < n else ""
            if ch == "آ":
                out.append("आ" if not out else "ा")
                i += 1
                continue
            if ch == "ا":
                if not out:
                    if nxt == "\u0650":
                        out.append("इ")
                        i += 2
                        continue
                    if nxt == "\u064F":
                        out.append("उ")
                        i += 2
                        continue
                    out.append("अ" if nxt != "ا" else "आ")
                else:
                    out.append("ा")
                i += 1
                continue
            if ch == "ع":
                if nxt == "\u0650":
                    out.append("इ" if not out else "ि")
                    i += 2
                elif nxt == "\u064F":
                    out.append("उ" if not out else "ु")
                    i += 2
                elif nxt == "\u064E":
                    out.append("अ")
                    i += 2
                elif nxt == "ا":
                    out.append("आ" if not out else "ा")
                    i += 2
                else:
                    if not out:
                        out.append("अ")
                    i += 1
                continue
            if ch in ("و", "ؤ"):
                if not out:
                    if nxt == "\u0650":
                        out.append("वि")
                        i += 2
                        continue
                    out.append("व")
                    i += 1
                    continue
                if nxt == "\u0652":
                    out.append("व\u094d")
                    i += 2
                    continue
                if nxt in ("\u064E", "\u0650", "\u064F", "ا"):
                    out.append("व")
                    if nxt == "ا":
                        out.append("ा")
                        i += 2
                    elif nxt == "\u0650":
                        out.append("ि")
                        i += 2
                    elif nxt == "\u064F":
                        out.append("ु")
                        i += 2
                    else:
                        i += 2
                    continue
                out.append("ो" if word[i - 1] == "\u064E" else "ू")
                i += 1
                continue
            if ch in ("ی", "ے", "ئ"):
                if not out:
                    out.append("य")
                    i += 1
                    continue
                if nxt == "\u0652":
                    out.append("य\u094d")
                    i += 2
                    continue
                if ch == "ے":
                    out.append("े")
                    i += 1
                    continue
                if nxt in ("\u064E", "\u064F", "ا"):
                    out.append("य")
                    if nxt == "ا":
                        out.append("ा")
                        i += 2
                    else:
                        if nxt == "\u064F":
                            out.append("ु")
                        i += 2
                    continue
                out.append("ै" if word[i - 1] == "\u064E" else "ी")
                i += 1
                continue

            base = c_map.get(ch)
            if base is None:
                i += 1
                continue

            # Aspirated Do-Chashmi He (ھ)
            asp_map = {"ब": "भ", "प": "फ", "त": "थ", "ट": "ठ", "ज": "झ", "च": "छ", "द": "ध", "ड": "ढ", "ड़": "ढ़", "क": "ख", "ग": "घ"}
            if nxt == "ھ" and base in asp_map:
                base = asp_map[base]
                i += 1
                nxt = word[i + 1] if i + 1 < n else ""
                nxt2 = word[i + 2] if i + 2 < n else ""

            out.append(base)
            if nxt == "\u0652":
                # Keep gentle medial-h (ہْ in پہلی / بہتر) un-halanted so Hindi voice agents don't force awkward 'ह्ल' clusters
                if i + 2 < n and ch != "ہ":
                    out.append("\u094d")
                i += 2
            elif nxt == "\u0650":
                if nxt2 in ("ی", "ے"):
                    out.append("ी" if nxt2 == "ی" else "े")
                    i += 3
                else:
                    out.append("ि")
                    i += 2
            elif nxt == "\u064F":
                if nxt2 == "و":
                    out.append("ू")
                    i += 3
                else:
                    out.append("ु")
                    i += 2
            elif nxt == "\u064E":
                if nxt2 == "ی" and i + 3 < n and word[i + 3] not in ("\u064E", "\u0650", "\u064F", "ا"):
                    out.append("ै")
                    i += 3
                elif nxt2 == "و" and i + 3 < n and word[i + 3] not in ("\u064E", "\u0650", "\u064F", "ا"):
                    out.append("ौ")
                    i += 3
                else:
                    i += 2
            else:
                i += 1

        joined = _nfc("".join(out)).rstrip("\u094d")
        if joined:
            words_out.append(joined)

    res = " ".join(words_out).strip()
    if not res and urdu_to_jay_devanagari:
        return urdu_to_jay_devanagari(_strip_urdu_diacritics(ur))
    return res


def _build_entry_record(
    word_hi: str,
    word_ur: str,
    *,
    ur_vocalized: str = "",
    ipa: str = "",
    roman_en_in: str = "",
    veena_cue: Optional[str] = None,
    xtts: Optional[str] = None,
    aliases_lat: Iterable[str] = (),
    aliases_dev_no_z: Iterable[str] = (),
    tutor_rule: str = "",
    source: str = "curated_urdu_tutor",
    mastery_score: float = 95.0,
) -> Dict[str, Any]:
    hi_nfc = _nfc(word_hi)
    ur_nfc = _strip_urdu_diacritics(word_ur)
    en_clean = (roman_en_in or "").strip().lower()
    if veena_cue:
        veena_val = _nfc(veena_cue)
    elif _has_hi_z(hi_nfc) and en_clean:
        veena_val = en_clean
    else:
        veena_val = hi_nfc
    if xtts:
        xtts_val = _nfc(xtts)
    else:
        xtts_val = re.sub(r"\u094d$", "", hi_nfc)

    return {
        "word_hi": hi_nfc,
        "word_ur": ur_nfc,
        "word_ur_vocalized": _nfc(ur_vocalized) or ur_nfc,
        "ipa": ipa.strip(),
        "en_in": en_clean,
        "veena": veena_val,
        "xtts": xtts_val,
        "aliases_lat": [str(a).strip().lower() for a in aliases_lat if str(a).strip()],
        "aliases_dev_no_z": [_nfc(a) for a in aliases_dev_no_z if _nfc(a)],
        "tutor_rule": tutor_rule or _derive_tutor_note(hi_nfc, ur_nfc, en_clean, ur_vocalized),
        "source": source,
        "mastery_score": float(mastery_score),
        "seen_count": 1,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _init_curated_index() -> None:
    if _CURATED_LOOKUP_INDEX:
        return
    for hi, ur, ur_voc, ipa, en_in, veena, a_lat, a_dev, tip in _RAW_CURATED_URDU_ENTRIES:
        rec = _build_entry_record(
            hi, ur,
            ur_vocalized=ur_voc,
            ipa=ipa,
            roman_en_in=en_in,
            veena_cue=veena,
            aliases_lat=a_lat,
            aliases_dev_no_z=a_dev,
            tutor_rule=tip,
            source="curated_urdu_tutor",
            mastery_score=96.0,
        )
        for key in (rec["word_hi"], rec["word_ur"], rec["en_in"], *rec["aliases_lat"], *rec["aliases_dev_no_z"]):
            nk = _norm_key(key)
            if nk and nk not in _CURATED_LOOKUP_INDEX:
                _CURATED_LOOKUP_INDEX[nk] = rec


_init_curated_index()


def _load_auto_learned_unlocked() -> Dict[str, Dict[str, Any]]:
    global _MEMORY_LOADED, _AUTO_LEARNED_CACHE
    if _MEMORY_LOADED:
        return _AUTO_LEARNED_CACHE
    loaded: Dict[str, Dict[str, Any]] = {}
    if URDU_TUTOR_MEMORY_FILE.exists():
        try:
            raw = json.loads(URDU_TUTOR_MEMORY_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                entries = raw.get("entries", raw)
                if isinstance(entries, dict):
                    for k, rec in entries.items():
                        nk = _norm_key(k)
                        if not nk or not isinstance(rec, dict):
                            continue
                        hi = _nfc(rec.get("word_hi", ""))
                        if hi and not is_safe_hard_j_respecting_pair(k, hi):
                            continue
                        loaded[nk] = dict(rec)
        except Exception as exc:
            logger.warning("Failed to load %s: %s", URDU_TUTOR_MEMORY_FILE.name, exc)
    _AUTO_LEARNED_CACHE = loaded
    _MEMORY_LOADED = True
    return _AUTO_LEARNED_CACHE


def _persist_auto_learned_unlocked() -> None:
    payload = {
        "version": 1,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "count": len(_AUTO_LEARNED_CACHE),
        "entries": _AUTO_LEARNED_CACHE,
    }
    try:
        URDU_TUTOR_MEMORY_FILE.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        logger.warning("Could not write %s: %s", URDU_TUTOR_MEMORY_FILE.name, exc)


# =====================================================================
# Live Online Wiktionary Urdu / Hindustani Tutor Client (Batch Query)
# =====================================================================

def _parse_wiktionary_urdu_hindi_section(title: str, wikitext: str) -> Optional[Dict[str, Any]]:
    """
    Strictly extracts ONLY ==Urdu==, ==Hindustani==, or ==Hindi== sections from Wiktionary wikitext.
    Prevents contamination from English/Persian/Arabic/unrelated language templates.
    """
    if not wikitext or not title:
        return None

    ur_match = re.search(r"==\s*Urdu\s*==\s*(.+?)(?=\n==[^=]|\Z)", wikitext, flags=re.S)
    hnd_match = re.search(r"==\s*Hindustani\s*==\s*(.+?)(?=\n==[^=]|\Z)", wikitext, flags=re.S)
    hi_match = re.search(r"==\s*Hindi\s*==\s*(.+?)(?=\n==[^=]|\Z)", wikitext, flags=re.S)

    sec = None
    sec_lang = ""
    if ur_match:
        sec = ur_match.group(1)
        sec_lang = "Urdu"
    elif hnd_match:
        sec = hnd_match.group(1)
        sec_lang = "Hindustani"
    elif hi_match:
        # Accept ==Hindi== only when it carries Urdu parallel `|ur=` or classic Urdu nuqta (क़/ख़/ग़/ज़/फ़)
        cand_sec = hi_match.group(1)
        if re.search(r"\|ur=|[\u0958-\u095F]|\u093c", cand_sec) or re.search(r"[\u0958-\u095F]|\u093c", title):
            sec = cand_sec
            sec_lang = "Hindi"

    if not sec:
        return None

    word_ur = _strip_urdu_diacritics(title) if re.search(r"[\u0600-\u06FF]", title) else ""
    ur_voc = _nfc(title) if (word_ur and _URDU_AERAAB_RE.search(title)) else ""
    word_hi = _nfc(title) if re.search(r"[\u0900-\u097F]", title) else ""
    roman_tr = ""
    ipa_str = ""

    # 1. Extract headword templates: {{ur-noun|head=تَصَوُّر|tr=tasavvur|hi=...}} or {{hi-noun|ur=قَفَس}}
    for head_m in re.finditer(r"\{\{(?:ur|hi|inc-hnd)-(?:noun|adj|adv|verb|proper noun|pron|part|head)([^}]*)\}\}", sec):
        body = head_m.group(1)
        hm = re.search(r"\|head=([^\|\}\n]+)", body)
        if hm and re.search(r"[\u0600-\u06FF]", hm.group(1)):
            cand_voc = _nfc(re.split(r"[,،/]", hm.group(1))[0].strip())
            if cand_voc and (not ur_voc or _URDU_AERAAB_RE.search(cand_voc)):
                ur_voc = cand_voc
            if cand_voc and not word_ur:
                word_ur = _strip_urdu_diacritics(cand_voc)
        um = re.search(r"\|ur=([^\|\}\n]+)", body)
        if um and re.search(r"[\u0600-\u06FF]", um.group(1)):
            cand_ur = _nfc(re.split(r"[,،/]", um.group(1))[0].strip())
            if cand_ur and (not ur_voc or _URDU_AERAAB_RE.search(cand_ur)):
                ur_voc = cand_ur
            if cand_ur and not word_ur:
                word_ur = _strip_urdu_diacritics(cand_ur)
        him = re.search(r"\|hi=([^\|\}\n]+)", body)
        if him and re.search(r"[\u0900-\u097F]", him.group(1)) and not word_hi:
            cand_hi = _nfc(re.split(r"[,،/]", him.group(1))[0].strip())
            if cand_hi:
                word_hi = cand_hi
        trm = re.search(r"\|tr=([^\|\}\n]+)", body)
        if trm and re.search(r"[a-zA-Z]", trm.group(1)) and not roman_tr:
            cand_tr = re.split(r"[,/]", trm.group(1))[0].strip()
            if not any(bad in cand_tr for bad in ("=", "{", "<", "http")):
                roman_tr = cand_tr

    # 2. Extract {{ur-IPA|...}} & {{IPA|ur|/.../}} / {{IPA|hi|/.../}}
    for ur_ipa_m in re.finditer(r"\{\{ur-IPA\|([^}]+)\}\}", sec):
        parts = [p.strip() for p in ur_ipa_m.group(1).split("|") if p.strip() and "=" not in p]
        for raw_part in parts:
            part = re.split(r"[,،/]", raw_part)[0].strip()
            if not part:
                continue
            if re.search(r"[\u0600-\u06FF]", part):
                if _URDU_AERAAB_RE.search(part):
                    ur_voc = _nfc(part)
                if not word_ur:
                    word_ur = _strip_urdu_diacritics(part)
            elif re.search(r"[\u0900-\u097F]", part) and not word_hi:
                word_hi = _nfc(part)
            elif re.search(r"[a-zA-Z]", part) and not roman_tr:
                roman_tr = part

    for raw_ipa_m in re.finditer(r"\{\{IPA\|(?:ur|hi|hnd)\|([^}]+)\}\}", sec):
        parts = [p.strip() for p in raw_ipa_m.group(1).split("|") if p.strip() and "=" not in p]
        for part in parts:
            if re.search(r"[/\[\]]", part):
                cand = re.sub(r"[/\[\]{}]", "", part).strip()
                if cand and 2 <= len(cand) <= 32 and not re.search(r"http|www", cand, re.I):
                    ipa_str = f"/{cand}/"
                    break
        if ipa_str:
            break

    # Cross-compile missing representations cleanly from authoritative parsed parts
    if not word_hi:
        if ur_voc and _URDU_AERAAB_RE.search(ur_voc):
            word_hi = _urdu_vocalized_to_devanagari(ur_voc)
        elif roman_tr:
            word_hi = _scholarly_ur_roman_to_devanagari(roman_tr)
        elif word_ur:
            try:
                from backend.jay_scripts import urdu_to_jay_devanagari
                word_hi = urdu_to_jay_devanagari(word_ur)
            except Exception:
                pass

    # When parsing a ==Hindi== section, require an explicit Wiktionary `|ur=` Urdu spelling
    # (never fabricate bogus Perso-Arabic spellings like गजल -> غجل from Devanagari typos)
    if sec_lang == "Hindi" and not word_ur:
        return None

    if not word_ur and word_hi:
        try:
            from backend.phonetic_trainer import compile_urdu_script
            cand_u = compile_urdu_script(word_hi).rstrip("۔.")
            if re.search(r"[\u0600-\u06FF]", cand_u):
                word_ur = _strip_urdu_diacritics(cand_u)
        except Exception:
            pass

    if not word_hi or not re.search(r"[\u0900-\u097F]", word_hi):
        return None
    if not word_ur:
        return None

    en_in = _scholarly_ur_roman_to_en_in(roman_tr) if roman_tr else ""
    if not en_in:
        try:
            from backend.phonetic_trainer import compile_en_in_indian_romanizer
            en_in = compile_en_in_indian_romanizer(word_hi).rstrip(".").lower()
        except Exception:
            en_in = ""

    if not ipa_str and en_in:
        try:
            from backend.phonetic_lookup import offline_rule_phoneticizer
            ipa_str, _ = offline_rule_phoneticizer(word_hi)
        except Exception:
            ipa_str = ""

    return _build_entry_record(
        word_hi=word_hi,
        word_ur=word_ur,
        ur_vocalized=ur_voc or word_ur,
        ipa=ipa_str,
        roman_en_in=en_in,
        tutor_rule=f"Online Urdu Tutor ({sec_lang}): " + _derive_tutor_note(word_hi, word_ur, roman_tr or en_in, ur_voc),
        source="wiktionary_online_tutor",
        mastery_score=91.0,
    )


def _candidate_titles_for_word(word: str) -> List[str]:
    """Generates clean Wiktionary lookup candidate titles across scripts for a word."""
    w = _nfc(word).strip(".,!?।۔،…'\"‘’“”- ")
    if not w or len(w) < 2:
        return []
    titles: List[str] = []
    seen: Set[str] = set()

    def _push(cand: str) -> None:
        c = _strip_urdu_diacritics(cand) if re.search(r"[\u0600-\u06FF]", cand) else _nfc(cand)
        if c and len(c) >= 2 and c not in seen:
            seen.add(c)
            titles.append(c)

    fam = _detect_script_family(w)
    if fam == "urdu":
        _push(w)
        try:
            from backend.jay_scripts import urdu_to_jay_devanagari
            _push(urdu_to_jay_devanagari(_strip_urdu_diacritics(w)))
        except Exception:
            pass
    elif fam == "devanagari":
        _push(w)
        try:
            from backend.processor import devanagari_to_urdu_script
            ur_guess = devanagari_to_urdu_script(w)
            _push(ur_guess)
            # Common Perso-Arabic vs Devanagari bridge tries (स->ص, ज->ز/ض, क->ق) for Urdu lookups
            if "त" in w and "क" in w:
                _push(ur_guess.replace("ک", "ق"))
        except Exception:
            pass
    else:
        try:
            from backend.hinglish_engine import transliterate_hinglish_line
            hi_tr = transliterate_hinglish_line(w, "hindi", use_cache=False, poetic_pauses=False).rstrip("।.")
            ur_tr = transliterate_hinglish_line(w, "urdu", use_cache=False, poetic_pauses=False).rstrip("۔.")
            _push(ur_tr)
            _push(hi_tr)
        except Exception:
            pass
    return titles[:4]


def fetch_online_urdu_batch(words: Iterable[str], timeout_sec: float = 5.0) -> Dict[str, Dict[str, Any]]:
    """
    Queries en.wiktionary.org in batched Wikimedia API calls (up to 30 titles/call)
    and parses strictly scoped Urdu / Hindustani / Hindi pronunciation entries.
    Returns mapping `{original_word: entry_dict}`.
    """
    global _OFFLINE_BACKOFF_UNTIL
    now = time.time()
    if now < _OFFLINE_BACKOFF_UNTIL:
        return {}

    title_to_sources: Dict[str, List[str]] = {}
    ordered_titles: List[str] = []
    for w in words:
        w_clean = _nfc(w).strip(".,!?।۔،…'\"‘’“”- ")
        if not w_clean or len(w_clean) < 2:
            continue
        cands = _candidate_titles_for_word(w_clean)
        for cand in cands:
            if cand not in title_to_sources:
                title_to_sources[cand] = []
                ordered_titles.append(cand)
            if w_clean not in title_to_sources[cand]:
                title_to_sources[cand].append(w_clean)

    if not ordered_titles:
        return {}

    learned_by_source: Dict[str, Dict[str, Any]] = {}
    headers = {"User-Agent": WIKTIONARY_USER_AGENT}

    for start in range(0, len(ordered_titles), 30):
        chunk = ordered_titles[start : start + 30]
        try:
            resp = requests.get(
                WIKTIONARY_API_URL,
                params={
                    "action": "query",
                    "titles": "|".join(chunk),
                    "prop": "revisions",
                    "rvprop": "content",
                    "rvslots": "main",
                    "redirects": 1,
                    "format": "json",
                },
                headers=headers,
                timeout=timeout_sec,
            )
            if resp.status_code != 200 or "json" not in resp.headers.get("Content-Type", "").lower():
                if resp.status_code in (429, 503):
                    _OFFLINE_BACKOFF_UNTIL = time.time() + 30.0
                continue
            data = resp.json()
        except Exception:
            _OFFLINE_BACKOFF_UNTIL = time.time() + 45.0
            break

        query_obj = data.get("query", {})
        redirect_map: Dict[str, str] = {}
        for item in query_obj.get("redirects", []) or []:
            redirect_map[item.get("to", "")] = item.get("from", "")
        for item in query_obj.get("normalized", []) or []:
            redirect_map[item.get("to", "")] = item.get("from", "")

        pages = query_obj.get("pages", {}) or {}
        for pid_str, page in pages.items():
            try:
                if int(pid_str) < 0:
                    continue
            except Exception:
                continue
            page_title = page.get("title", "")
            revs = page.get("revisions") or []
            wikitext = revs[0].get("slots", {}).get("main", {}).get("*", "") if revs else ""
            parsed = _parse_wiktionary_urdu_hindi_section(page_title, wikitext)
            if not parsed:
                continue

            matched_titles = [page_title]
            if page_title in redirect_map:
                matched_titles.append(redirect_map[page_title])

            for mt in matched_titles:
                for src_w in title_to_sources.get(mt, []):
                    cand_rec = dict(parsed)
                    if _detect_script_family(src_w) == "devanagari":
                        def _bare_hi(val: str) -> str:
                            b = _nfc(val).translate(str.maketrans({
                                "\u0958": "क", "\u0959": "ख", "\u095a": "ग",
                                "\u095b": "ज", "\u095c": "ड", "\u095d": "ढ",
                                "\u095e": "फ", "\u095f": "य",
                            }))
                            return re.sub(r"[\u093c\u094d]", "", b)

                        # Preserve clean Devanagari words if Wiktionary didn't upgrade an Urdu nuqta (never force ह् on पहली -> पह्ली)
                        if _bare_hi(cand_rec["word_hi"]) == _bare_hi(src_w):
                            has_new_nuqta = (
                                len(re.findall(r"[\u093c\u0958-\u095f]", cand_rec["word_hi"]))
                                > len(re.findall(r"[\u093c\u0958-\u095f]", src_w))
                            )
                            if not has_new_nuqta:
                                cand_rec["word_hi"] = _nfc(src_w)
                                cand_rec["xtts"] = re.sub(r"\u094d$", "", _nfc(src_w))
                                if cand_rec.get("veena") and re.search(r"[\u0900-\u097F]", cand_rec["veena"]):
                                    cand_rec["veena"] = _nfc(src_w)
                    if not is_safe_hard_j_respecting_pair(src_w, cand_rec["word_hi"]):
                        continue
                    if src_w not in learned_by_source:
                        learned_by_source[src_w] = cand_rec

    return learned_by_source


# =====================================================================
# Self-Learning Orchestrator & Cross-Agent Synchronization
# =====================================================================

def get_tutor_entry(word: str) -> Optional[Dict[str, Any]]:
    """Fast O(1) lookup in user auto-learned store + curated Classical Urdu dictionary."""
    nk = _norm_key(word)
    if not nk:
        return None
    with _TUTOR_LOCK:
        mem = _load_auto_learned_unlocked()
        if nk in mem:
            return mem[nk]
    return _CURATED_LOOKUP_INDEX.get(nk)


def extract_urdu_learning_candidates(text: str) -> List[str]:
    """Extracts candidate poetic tokens across Hindi, Urdu, and Hinglish not yet mastered."""
    clean = _nfc(text)
    if not clean:
        return []
    tokens = re.findall(r"[\u0900-\u097F\u093c\u094d\u0901-\u0903]{3,}|[\u0600-\u06FF]{3,}|[A-Za-z]{4,}", clean)
    try:
        from backend.hinglish_engine import TRUE_ENGLISH_LOANWORDS
    except Exception:
        TRUE_ENGLISH_LOANWORDS = set()

    mem = _load_auto_learned_unlocked()
    seen: Set[str] = set()
    candidates: List[str] = []
    for tok in tokens:
        nk = _norm_key(tok)
        low = tok.lower()
        if not nk or nk in seen or low in _STOPWORDS_ALL or tok in _STOPWORDS_ALL:
            continue
        if re.fullmatch(r"[A-Za-z]+", tok) and low in TRUE_ENGLISH_LOANWORDS:
            continue
        seen.add(nk)
        if nk in _CURATED_LOOKUP_INDEX or nk in mem:
            continue
        candidates.append(tok)
    return candidates


def _merge_entry_into_store_unlocked(key_word: str, entry: Dict[str, Any], force_increment: bool = False) -> Tuple[str, Dict[str, Any]]:
    """Inserts or updates `key_word` and derived script aliases into `_AUTO_LEARNED_CACHE` safely."""
    nk = _norm_key(key_word)
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    if nk in _AUTO_LEARNED_CACHE:
        cur = dict(_AUTO_LEARNED_CACHE[nk])
        cur["seen_count"] = int(cur.get("seen_count", 1)) + (1 if force_increment else 0)
        cur["mastery_score"] = round(min(99.0, float(cur.get("mastery_score", 90.0)) + 1.0), 1)
        cur["updated_at"] = now_iso
        _AUTO_LEARNED_CACHE[nk] = cur
        return "upgraded", cur

    rec = dict(entry)
    rec["updated_at"] = now_iso
    rec.setdefault("seen_count", 1)
    _AUTO_LEARNED_CACHE[nk] = rec
    for extra_k in (rec.get("word_hi", ""), rec.get("word_ur", "")):
        ek = _norm_key(extra_k)
        if ek and ek not in _CURATED_LOOKUP_INDEX and ek not in _AUTO_LEARNED_CACHE:
            if is_safe_hard_j_respecting_pair(extra_k, rec["word_hi"]):
                _AUTO_LEARNED_CACHE[ek] = rec
    return "newly_learned", rec


def sync_urdu_tutor_to_compilers() -> Dict[str, int]:
    """
    Propagates all curated & auto-learned Urdu tutor knowledge safely across:
    - Hinglish translator (`MASTER_HINGLISH_VOCAB`, `FULL_HINGLISH_LEXICON`)
    - Urdu script dictionary (`URDU_POETIC_DICTIONARY`, `URDU_COMPILER_EXTRA`)
    - Local Veena/Kavya & Svara (`VEENA_URDU_DEVANAGARI_MAP`)
    - Edge `en-IN` (`EN_IN_INDIAN_ROMAN_MAP`)
    - Edge `XTTS` (`XTTS_DEVANAGARI_MAP`)
    Respects ALL locked keys (never overwrites existing entries) and J-vs-Z safety.
    """
    all_records: List[Dict[str, Any]] = []
    seen_hi: Set[str] = set()
    with _TUTOR_LOCK:
        mem = _load_auto_learned_unlocked()
        for rec in list(_CURATED_LOOKUP_INDEX.values()) + list(mem.values()):
            hi = _nfc(rec.get("word_hi", ""))
            if not hi or hi in seen_hi:
                continue
            seen_hi.add(hi)
            all_records.append(rec)

    added_urdu = 0
    added_veena = 0
    added_en = 0
    added_hinglish = 0

    try:
        from backend.processor import URDU_POETIC_DICTIONARY
    except Exception:
        URDU_POETIC_DICTIONARY = None

    try:
        import backend.phonetic_trainer as pt
    except Exception:
        pt = None

    try:
        from backend.hinglish_master_vocab import MASTER_HINGLISH_VOCAB
        from backend.hinglish_engine import FULL_HINGLISH_LEXICON
    except Exception:
        MASTER_HINGLISH_VOCAB = None
        FULL_HINGLISH_LEXICON = None

    for rec in all_records:
        hi = _nfc(rec.get("word_hi", ""))
        ur = _strip_urdu_diacritics(rec.get("word_ur", ""))
        en_in = str(rec.get("en_in", "")).strip().lower()
        veena = _nfc(rec.get("veena", ""))
        xtts = _nfc(rec.get("xtts", hi))
        if not hi:
            continue

        # 1. Perso-Arabic Urdu script alignment
        if ur and is_safe_hard_j_respecting_pair(hi, ur):
            if URDU_POETIC_DICTIONARY is not None and hi not in URDU_POETIC_DICTIONARY:
                URDU_POETIC_DICTIONARY[hi] = ur
                added_urdu += 1
            if pt is not None and hi not in pt.URDU_COMPILER_EXTRA:
                pt.URDU_COMPILER_EXTRA[hi] = ur

        # 2. Local Veena/Kavya & Svara acoustic cues (avoid ending bare silent '-e')
        if pt is not None and veena and veena != hi:
            is_bare_e = bool(re.fullmatch(r"[a-z-]+e", veena)) and not veena.endswith("ee")
            if not is_bare_e and hi not in pt.VEENA_URDU_DEVANAGARI_MAP and is_safe_hard_j_respecting_pair(hi, veena):
                pt.VEENA_URDU_DEVANAGARI_MAP[hi] = veena
                added_veena += 1

        # 3. XTTS smooth halant-safe Devanagari
        if pt is not None and xtts and hi not in pt.XTTS_DEVANAGARI_MAP and is_safe_hard_j_respecting_pair(hi, xtts):
            pt.XTTS_DEVANAGARI_MAP[hi] = xtts

        # 4. Edge en-IN syllabic Roman
        if pt is not None and en_in and hi not in pt.EN_IN_INDIAN_ROMAN_MAP and is_safe_hard_j_respecting_pair(hi, en_in):
            pt.EN_IN_INDIAN_ROMAN_MAP[hi] = en_in
            added_en += 1

        # 5. Hinglish Translator (dotted Devanagari + Latin aliases that obey Hard-J separation)
        for lat_tok in [en_in, *(rec.get("aliases_lat") or [])]:
            lk = (lat_tok or "").strip().lower()
            if not lk or not re.fullmatch(r"[a-z]{3,}", lk):
                continue
            if not is_safe_hard_j_respecting_pair(lk, hi):
                continue
            if MASTER_HINGLISH_VOCAB is not None and lk not in MASTER_HINGLISH_VOCAB:
                MASTER_HINGLISH_VOCAB[lk] = hi
                added_hinglish += 1
            if FULL_HINGLISH_LEXICON is not None and lk not in FULL_HINGLISH_LEXICON:
                FULL_HINGLISH_LEXICON[lk] = hi

        # 6. Devanagari nuqta-less variants (ONLY non-J nuqtas like क़/ख़/ग़/फ़, never ज़ on ज)
        if pt is not None:
            for dev_alias in (rec.get("aliases_dev_no_z") or []):
                da = _nfc(dev_alias)
                if not da or not is_safe_hard_j_respecting_pair(da, hi):
                    continue
                if da not in pt.KAVYA_TRAINED_MIXED_TO_DEVANAGARI and da != hi:
                    pt.KAVYA_TRAINED_MIXED_TO_DEVANAGARI[da] = hi

    # Rebuild URDU_COMPILER_EXTRA & KAVYA mixed compiled patterns cleanly
    if pt is not None:
        try:
            merged_ur = {**(URDU_POETIC_DICTIONARY or {}), **pt.URDU_COMPILER_EXTRA}
            pt._URDU_COMPILED_PATTERNS = [
                (
                    re.compile(r"(?<![\u0900-\u097F\w])" + re.escape(k) + r"(?![\u0900-\u097F\w])"),
                    v,
                )
                for k, v in sorted(merged_ur.items(), key=lambda kv: len(kv[0]), reverse=True)
            ]
            if getattr(pt, "KAVYA_TRAINED_MIXED_TO_DEVANAGARI", None):
                pt._KAVYA_MIXED_TOKEN_RE = re.compile(
                    r"(?<![\u0900-\u097F\u0600-\u06FF\w])("
                    + "|".join(re.escape(k) for k in sorted(pt.KAVYA_TRAINED_MIXED_TO_DEVANAGARI.keys(), key=len, reverse=True))
                    + r")(?![\u0900-\u097F\u0600-\u06FF\w])"
                )
            pt.clear_compiler_caches()
        except Exception:
            pass

    return {
        "total_curated": len({r["word_hi"] for r in _CURATED_LOOKUP_INDEX.values()}),
        "total_auto_learned": len(_AUTO_LEARNED_CACHE),
        "added_urdu": added_urdu,
        "added_veena": added_veena,
        "added_en_in": added_en,
        "added_hinglish": added_hinglish,
    }


def compile_tutor_voice_showcase(entry: Dict[str, Any]) -> Dict[str, str]:
    """Shows exact compiled text across all active voice families for transparency in API/UI."""
    hi = entry.get("word_hi", "")
    try:
        from backend.reader_accent import prepare_professional_reading
        return {
            "hi_in_edge": prepare_professional_reading(hi, {"id": "hi-IN-MadhurNeural", "engine": "edge_tts", "language": "Hindi"})[0],
            "veena_kavya": prepare_professional_reading(hi, {"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya", "language": "Hindi"})[0],
            "ur_in_edge": prepare_professional_reading(hi, {"id": "ur-IN-SalmanNeural", "engine": "edge_tts", "language": "Urdu"})[0],
            "en_in_edge": prepare_professional_reading(hi, {"id": "en-IN-AaravNeural", "engine": "edge_tts", "language": "Hinglish"})[0],
            "xtts_v2": prepare_professional_reading(hi, {"id": "XTTS-v2-Clone", "engine": "xtts", "use_xtts": True, "language": "Hindi"})[0],
        }
    except Exception:
        return {
            "hi_in_edge": hi,
            "veena_kavya": entry.get("veena", hi),
            "ur_in_edge": entry.get("word_ur", hi),
            "en_in_edge": entry.get("en_in", hi),
            "xtts_v2": entry.get("xtts", hi),
        }


def lookup_urdu_tutor_word(
    word: str,
    *,
    fetch_online: bool = True,
    auto_learn: bool = True,
) -> Dict[str, Any]:
    """
    Looks up a single Urdu/Hindi/Hinglish word via Local Classical Urdu Lexicon
    and (if needed & enabled) Live Online Wiktionary Urdu Tutor, persisting new
    discoveries and syncing all 21 voices automatically.
    """
    w = _nfc(word).strip(".,!?।۔،…'\"‘’“”- ")
    if not w:
        return {"success": False, "word": "", "found": False, "error": "Word is empty."}

    existing = get_tutor_entry(w)
    if existing:
        return {
            "success": True,
            "word": w,
            "found": True,
            "newly_learned": False,
            "entry": existing,
            "voice_outputs": compile_tutor_voice_showcase(existing),
        }

    online_hits = fetch_online_urdu_batch([w], timeout_sec=5.0) if fetch_online else {}
    hit = online_hits.get(w)
    if not hit:
        return {
            "success": True,
            "word": w,
            "found": False,
            "newly_learned": False,
            "entry": None,
            "voice_outputs": {},
        }

    status = "online_preview"
    if auto_learn and is_safe_hard_j_respecting_pair(w, hit["word_hi"]):
        with _TUTOR_LOCK:
            _load_auto_learned_unlocked()
            status, hit = _merge_entry_into_store_unlocked(w, hit, force_increment=False)
            _persist_auto_learned_unlocked()
        _refresh_downstream_caches()

    return {
        "success": True,
        "word": w,
        "found": True,
        "newly_learned": status == "newly_learned",
        "entry": hit,
        "voice_outputs": compile_tutor_voice_showcase(hit),
    }


def _refresh_downstream_caches() -> None:
    """Syncs newly learned Urdu vocabulary across RAM cache, compilers, and Hinglish engine."""
    sync_stats = sync_urdu_tutor_to_compilers()
    try:
        from backend.phonetic_background import init_phonetic_ram_cache
        init_phonetic_ram_cache()
    except Exception:
        pass
    try:
        from backend.hinglish_engine import flush_hinglish_engine_cache
        flush_hinglish_engine_cache()
    except Exception:
        pass
    logger.debug("Synced Urdu Tutor across all voice compilers: %s", sync_stats)


def self_learn_from_text(
    text: str,
    *,
    fetch_online: bool = True,
    auto_save: bool = True,
    source: str = "poem_scan",
) -> Dict[str, Any]:
    """
    Autonomous Self-Learning Cycle:
    1. Scans Hindi/Urdu/Hinglish poetry lines for unfamiliar Urdu words.
    2. Matches against curated Classical Urdu Tutor + auto-learned memory.
    3. Queries Live Online Urdu Tutor (Wiktionary batch API) for unseen words.
    4. Persists validated entries into `data/urdu_tutor_memory.json` and teaches
       all 21 voice agents + Hinglish translator immediately.
    """
    clean_text = _nfc(text)
    if not clean_text:
        return {
            "success": True,
            "source": source,
            "scanned_words": 0,
            "already_mastered": [],
            "newly_learned": [],
            "upgraded": [],
            "unmatched": [],
            "tutor_status": get_urdu_tutor_status(),
        }

    tokens = re.findall(r"[\u0900-\u097F\u093c\u094d\u0901-\u0903]{3,}|[\u0600-\u06FF]{3,}|[A-Za-z]{4,}", clean_text)
    already_mastered: List[Dict[str, str]] = []
    seen_keys: Set[str] = set()
    to_query: List[str] = []

    with _TUTOR_LOCK:
        mem = _load_auto_learned_unlocked()

    for tok in tokens:
        nk = _norm_key(tok)
        low = tok.lower()
        if not nk or nk in seen_keys or low in _STOPWORDS_ALL or tok in _STOPWORDS_ALL:
            continue
        seen_keys.add(nk)
        existing = _CURATED_LOOKUP_INDEX.get(nk) or mem.get(nk)
        if existing:
            already_mastered.append({
                "token": tok,
                "word_hi": existing.get("word_hi", tok),
                "word_ur": existing.get("word_ur", ""),
                "ipa": existing.get("ipa", ""),
                "tutor_rule": existing.get("tutor_rule", ""),
            })
        else:
            to_query.append(tok)

    online_hits = fetch_online_urdu_batch(to_query, timeout_sec=5.5) if (fetch_online and to_query) else {}
    newly_learned: List[Dict[str, Any]] = []
    upgraded: List[Dict[str, Any]] = []
    unmatched: List[str] = []

    changed = False
    if online_hits:
        with _TUTOR_LOCK:
            _load_auto_learned_unlocked()
            for tok in to_query:
                hit = online_hits.get(tok)
                if not hit or not is_safe_hard_j_respecting_pair(tok, hit["word_hi"]):
                    unmatched.append(tok)
                    continue
                if auto_save:
                    kind, rec = _merge_entry_into_store_unlocked(tok, hit, force_increment=False)
                    changed = True
                    summary_item = {
                        "token": tok,
                        "word_hi": rec.get("word_hi", ""),
                        "word_ur": rec.get("word_ur", ""),
                        "word_ur_vocalized": rec.get("word_ur_vocalized", ""),
                        "ipa": rec.get("ipa", ""),
                        "en_in": rec.get("en_in", ""),
                        "veena": rec.get("veena", ""),
                        "tutor_rule": rec.get("tutor_rule", ""),
                        "voice_outputs": compile_tutor_voice_showcase(rec),
                    }
                    if kind == "upgraded":
                        upgraded.append(summary_item)
                    else:
                        newly_learned.append(summary_item)
                else:
                    newly_learned.append({"token": tok, **hit})
            if changed:
                _persist_auto_learned_unlocked()
    else:
        unmatched = list(to_query)

    if changed:
        _refresh_downstream_caches()

    return {
        "success": True,
        "source": source,
        "scanned_words": len(seen_keys),
        "already_mastered": already_mastered,
        "newly_learned": newly_learned,
        "upgraded": upgraded,
        "unmatched": unmatched,
        "all_voices_synced": True,
        "tutor_status": get_urdu_tutor_status(),
    }


async def _async_self_learn_worker(text: str, candidates: List[str], source: str) -> None:
    try:
        await asyncio.to_thread(
            self_learn_from_text,
            text,
            fetch_online=True,
            auto_save=True,
            source=source,
        )
    except Exception as exc:
        logger.debug("Background Urdu self-learning skipped (%s): %s", source, exc)
    finally:
        for tok in candidates:
            _PENDING_ASYNC_WORDS.discard(_norm_key(tok))


def schedule_async_urdu_self_learning(text: str, source: str = "auto_recite") -> int:
    """
    Non-blocking self-learning trigger for live synthesis & transliteration.
    Schedules Online Urdu Tutor enrichment only for newly seen candidate tokens
    and returns immediately with 0ms impact on synthesis latency.
    """
    candidates = [
        tok for tok in extract_urdu_learning_candidates(text)
        if _norm_key(tok) not in _PENDING_ASYNC_WORDS
    ]
    if not candidates:
        return 0
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return 0

    for tok in candidates:
        _PENDING_ASYNC_WORDS.add(_norm_key(tok))
    loop.create_task(_async_self_learn_worker(" ".join(candidates), candidates, source))
    return len(candidates)


def delete_tutor_learned_word(word: str) -> Dict[str, Any]:
    """Removes an auto-learned word from `data/urdu_tutor_memory.json` and refreshes caches."""
    nk = _norm_key(word)
    if not nk:
        return {"success": False, "deleted": False, "word": word}
    removed = False
    with _TUTOR_LOCK:
        mem = _load_auto_learned_unlocked()
        if nk in mem:
            del mem[nk]
            _persist_auto_learned_unlocked()
            removed = True
    if removed:
        _refresh_downstream_caches()
    return {"success": True, "deleted": removed, "word": word, "tutor_status": get_urdu_tutor_status()}


def get_urdu_tutor_status() -> Dict[str, Any]:
    """Returns summary counts and recent auto-learned Urdu vocabulary across all 21 voices."""
    with _TUTOR_LOCK:
        mem = _load_auto_learned_unlocked()
        curated_unique = {rec["word_hi"]: rec for rec in _CURATED_LOOKUP_INDEX.values()}
        auto_unique: Dict[str, Dict[str, Any]] = {}
        for k, rec in mem.items():
            hi = rec.get("word_hi") or k
            if hi not in auto_unique:
                auto_unique[hi] = rec

    recent_auto = sorted(
        auto_unique.values(),
        key=lambda r: str(r.get("updated_at", "")),
        reverse=True,
    )[:20]

    return {
        "success": True,
        "online_tutor_provider": "Wiktionary Urdu/Hindustani Linguist + Classical Urdu Diction Engine",
        "curated_urdu_words": len(curated_unique),
        "auto_learned_words": len(auto_unique),
        "total_mastered_words": len(curated_unique) + len(auto_unique),
        "voices_covered": 21,
        "compilers_synced": [
            "hi_in_sahityik (Madhur, Swara, Dhruv, Meera)",
            "hi_in_jay (Jay Poetic AI)",
            "indic_veena (Kavya, Agastya, Maitri, Vinaya)",
            "indic_svara (Svara Hindi & Hinglish)",
            "ur_script (Salman, Gul, Uzma, Kabir)",
            "en_in_roman (Aarav, Ananya, Prabhat, Neerja)",
            "xtts_v2 (XTTS-v2 Cloned Runtimes)",
            "hinglish_translator (Hindi <-> Urdu <-> Hinglish)",
        ],
        "recent_auto_learned": [
            {
                "word_hi": r.get("word_hi", ""),
                "word_ur": r.get("word_ur", ""),
                "word_ur_vocalized": r.get("word_ur_vocalized", ""),
                "ipa": r.get("ipa", ""),
                "en_in": r.get("en_in", ""),
                "veena": r.get("veena", ""),
                "tutor_rule": r.get("tutor_rule", ""),
                "source": r.get("source", "wiktionary_online_tutor"),
                "updated_at": r.get("updated_at", ""),
            }
            for r in recent_auto
        ],
    }


def list_all_urdu_tutor_entries() -> List[Dict[str, Any]]:
    """Returns deduplicated curated + auto-learned Urdu tutor records for RAM/compiler sync."""
    seen_hi: Set[str] = set()
    out: List[Dict[str, Any]] = []
    with _TUTOR_LOCK:
        mem = _load_auto_learned_unlocked()
        for rec in list(_CURATED_LOOKUP_INDEX.values()) + list(mem.values()):
            hi = _nfc(rec.get("word_hi", ""))
            if not hi or hi in seen_hi:
                continue
            seen_hi.add(hi)
            out.append(rec)
    return out


# Automatically train all voice compilers on module import
sync_urdu_tutor_to_compilers()
