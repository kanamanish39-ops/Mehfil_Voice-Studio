"""
Context-Aware Hinglish -> Hindi / Urdu Disambiguator & Real-Time Self-Training Engine
===================================================================================
Implements:
1. Poetic Vowel-Elongation Normalizer (`normalize_hinglish_tokens` / `normalizeHinglishTokens`)
   that collapses expressive stretches (`jitnaa` -> `jitna`, `bahuttt` -> `bahut`,
   `pyaaaar` -> `pyaar`) while preserving meaningful double vowels/letters (`jeetna`, `deen`,
   `soona`, `kaam`, `baat`, `raat`, `saath`, `patta`, `mohabbat`).
2. Pass 1: Holistic Couplet & Stanza Contextual Transliterator combining:
   - Priority 1: `pronunciation_memory.json` + User-verified `learned_context_ngrams.json`
   - Priority 2: Promoted daily web-learned contextual n-grams
   - Priority 3: `confusable_pairs.json` (240+ Hindustani pairs) 3-word window & syntactic rules
3. Pass 2: Semantic & Vowel-Length Verification Auditor (`audit_matra_and_context` /
   `auditMatraAndContext`) returning healed Hindi/Urdu outputs, audit diagnostics, and
   clickable alternate suggestion pills (`दीया ↔ दिया`, `कि ↔ की`, etc.).
4. Real-Time Correction Capture (`capture_training_correction`) persisting to
   `data/learned_context_ngrams.json` + Supabase `transliteration_training_memory` (when configured).

Guardrails:
- Strict NFC Unicode normalization (`\u0958`–`\u095F` nuqta preservation).
- Never synthesizes Hinglish audio; outputs strictly Dotted Devanagari and Urdu Nastaliq.
- Never modifies Kavya's locked baseline profile.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.config import DATA_DIR

CONFUSABLE_PAIRS_FILE = DATA_DIR / "confusable_pairs.json"
LEARNED_NGRAMS_FILE = DATA_DIR / "learned_context_ngrams.json"

_LOCK = threading.RLock()
_CONFUSABLE_CACHE: Optional[Dict[str, Any]] = None
_CONFUSABLE_MTIME: float = -1.0
_NGRAM_CACHE: Optional[Dict[str, Any]] = None
_NGRAM_MTIME: float = -1.0
_SUPABASE_MEMORY_SYNCED: bool = False

_LATIN_WORD_RE = re.compile(r"[A-Za-z]+")
_SPLIT_TOKEN_RE = re.compile(r"([A-Za-z]+|[,\s।\.\?!…،؛:—–\-\"'\(\)\[\]]+|[^\sA-Za-z,।\.\?!…،؛:—–\-\"'\(\)\[\]]+)")

# Meaningful double vowels/consonants preserved intact (never collapsed into short vowels)
MEANINGFUL_DOUBLE_WORDS: frozenset[str] = frozenset({
    "baat", "raat", "saat", "saath", "haath", "maath", "chaat", "paat", "naat", "jaat", "kaat", "laat",
    "jeetna", "jeet", "jeeta", "jeeti", "jeete", "deen", "deeni", "soona", "sooni", "soone",
    "kaam", "kaamkaaj", "kaal", "patta", "patte", "patti", "mohabbat", "muhabbat",
    "meel", "boora", "poora", "poori", "poore", "choora", "choor", "noor", "door", "hoor", "soor",
    "jaam", "naam", "daam", "gaam", "raam", "shaam", "raaz", "saaz", "naaz", "taaj", "baaz", "raas",
    "maan", "jaan", "taan", "baan", "kaan", "paan", "saan", "shaan", "imaan", "amaan", "samaan", "daaman",
    "aaj", "aab", "saab", "taab", "raakh", "laakh", "shaakh", "neend", "bheed", "seel", "kheel", "teer", "peer",
    "geer", "cheer", "chheen", "been", "teen", "keen", "dhool", "bhool", "kool", "mool", "tool", "phool",
    "loot", "chhoot", "chhootna", "chhoota", "jhooth", "jhootha", "rooth", "toot", "toota", "tooti", "toote",
    "kooch", "chook", "mook", "dhoon", "boond", "jhook", "rook", "took", "sookh", "dookh", "bhookh",
    "chaak", "chaakh", "shaoor", "daur", "gaur", "kaur", "chaala", "paala", "bhaala", "taala", "maala",
    "khaala", "haala", "baada", "jaada", "saada", "waada", "duaa", "fanaa", "sadaa", "diyaa", "deeya",
    "pyaar", "yaar", "yaara", "intezaar", "guzaarish", "fariyaad", "khwaab", "khayaal", "khaamosh",
    "khaamoshi", "khaak", "khaas", "aankh", "aankhein", "aankhon", "aansu", "aansoo", "aasmaan", "zamaana",
    "zamaane", "aashiyaana", "aashiyaane", "aaina", "aaine", "saaya", "saaye", "awaaz", "aawaz",
    "muskaan", "armaan", "sukoon", "junoon", "qayaamat", "haqeeqat", "shikaayat", "muqaddar", "mukaddar",
    "tasallee", "khulli", "khushboo", "ummeed", "allaah", "zidd", "sannata", "be-qaraaree", "rahat",
    "aakhiri", "rooh", "jhoom", "ghoom", "dhoop", "roop", "chhoop", "maasoom", "masroof",
    # Preserved Hinglish poetic spellings from existing studio corpus
    "meraa", "teraa", "aashiyaanaa", "bhee", "kee", "thaa", "thee", "naa", "koee", "aaee", "aaeen",
    "zamaanay", "zamaanah", "zamaane", "jalaanaa", "bhulaane", "sataane", "nibaahne", "bewafaayee", "bevafaayee",
    "pataa", "chahaa",
})

# Expressive trailing -aa words that should normalize cleanly to single -a unless preserved
_QUANTIFIER_STRETCH_MAP: Dict[str, str] = {
    "jitnaa": "jitna",
    "jitnaaa": "jitna",
    "jitni": "jitni",
    "jitne": "jitne",
    "utnaa": "utna",
    "utnaaa": "utna",
    "kitnaa": "kitna",
    "kitnaaa": "kitna",
    "itnaa": "itna",
    "itnaaa": "itna",
    "chahaa": "chaha",
    "chahaaa": "chaha",
    "kahaa": "kaha",
    "kahaaa": "kaha",
    "sunaa": "suna",
    "sunaaa": "suna",
    "tumharaa": "tumhara",
    "hamaraa": "hamara",
    "hamaaraa": "hamaara",
    "apnaa": "apna",
    "waisaa": "waisa",
    "aisaa": "aisa",
    "kaisaa": "kaisa",
    "soonaa": "soona",
    "jeetnaa": "jeetna",
    "deenaa": "deena",
    "kaamaa": "kaam",
    "bahuttt": "bahut",
}

_MEANINGFUL_DOUBLE_CONSONANTS = frozenset({
    "patta", "patte", "patti", "mohabbat", "muhabbat", "mukaddar", "muqaddar", "tasallee",
    "khulli", "allaah", "zidd", "sannata", "ummeed", "izzat", "shiddat", "muddat", "himmat",
    "jannat", "chhatt", "chhutta", "rassi", "kissa", "qissa", "hissa", "ghussa",
})

_MEANINGFUL_VOWEL_2_STEMS = frozenset({
    w for w in MEANINGFUL_DOUBLE_WORDS if any(vv in w for vv in ("aa", "ee", "oo"))
})

# Syntactic cues for Pass 1 & Pass 2
_CONJ_KI_LEFT_VERBS = frozenset({
    "kaha", "kahaa", "kehta", "kehti", "kehte", "bola", "boli", "bole", "socha", "sochi", "soche",
    "suna", "suni", "sune", "laga", "lagi", "lage", "lagta", "lagti", "poochha", "puchha",
    "likha", "likhi", "likhe", "maana", "jaana", "bataya", "samjha", "dekha", "maloom", "khabar",
    "shukr", "afsos", "ehsaas", "ahsaas", "yaqeen", "yakeen", "matlab", "itna", "itni", "aisa",
    "aisi", "yoon", "yun", "guzaarish", "fariyaad", "shart", "duaa", "dua", "ummeed", "umeed",
    "कहा", "कहता", "कहती", "कहते", "बोला", "बोली", "सोचा", "सोची", "सुना", "लगा", "लगता",
    "पूछा", "लिखा", "माना", "जाना", "बताया", "समझा", "देखा", "मालूम", "ख़बर", "शुक्र", "अफ़सोस",
    "एहसास", "यक़ीन", "मतलब", "इतना", "ऐसा", "यूँ", "गुज़ारिश", "फ़रियाद", "शर्त", "दुआ", "उम्मीद",
})

_CONJ_KI_BRIDGE_AUX = frozenset({"tha", "thi", "the", "hai", "hain", "hoon", "hua", "hui", "था", "थी", "थे", "है", "हूँ", "हुआ"})

_POSS_KI_RIGHT_NOUNS = frozenset({
    "wajah", "khamoshi", "baat", "baatein", "raat", "zindagi", "raah", "aankhon", "aankh", "mohabbat",
    "yaad", "yaadein", "kahani", "duniya", "dhadkan", "saans", "saansein", "awaz", "aawaz", "nazar",
    "nazrein", "tasveer", "taqdeer", "qismat", "kismat", "tamanna", "hasrat", "arzu", "aarzoo", "fitrat",
    "adab", "chahat", "chaahat", "mehak", "khushboo", "roshni", "andheri", "tanhai", "judai", "wafa",
    "bewafai", "gali", "galiyon", "mehfil", "ghazal", "shayari", "nam", "nami", "chubhan", "khalish",
    "वजह", "ख़ामोशी", "बात", "बातें", "रात", "ज़िंदगी", "राह", "आँखों", "मोहब्बत", "याद", "कहानी",
    "दुनिया", "धड़कन", "साँस", "आवाज़", "नज़र", "तस्वीर", "तक़दीर", "क़िस्मत", "तमन्ना", "हसरत",
    "चाहत", "ख़ुशबू", "रोशनी", "तन्हाई", "जुदाई", "वफ़ा", "ग़ज़ल", "शायरी", "नमी",
})

_POSS_KI_LEFT_FEM_PRON = frozenset({
    "uski", "iski", "meri", "teri", "hamari", "tumhari", "apni", "unki", "inki", "kiski", "jiski",
    "उसकी", "इसकी", "मेरी", "तेरी", "हमारी", "तुम्हारी", "अपनी", "उनकी", "इनकी", "किसकी", "जिसकी",
})

_LAMP_DIYA_CUES = frozenset({
    "ek", "jal", "jalaya", "jalaaya", "jalana", "jalate", "jalati", "jale", "roshni", "bujh", "bujha",
    "mitti", "lau", "andhera", "andhere", "andheron", "chiragh", "chiraag", "dehliz", "chaukhat",
    "taaq", "aangan", "shama", "batti", "tel", "jyoti",
    "एक", "जल", "जलाया", "जलाना", "जलाते", "जलाती", "रोशनी", "बुझ", "बुझा", "मिट्टी", "लौ",
    "अँधेरा", "अँधेरे", "चिराग़", "दहलीज़", "चौखट", "ताक़", "आँगन", "शमा", "तेल",
})

_GAVE_DIYA_LEFT_CUES = frozenset({
    "de", "kar", "ne", "maine", "usne", "tumne", "hamne", "humne", "kisne", "jisne", "dil", "sahara", "jawaab", "wada", "waada", "dhokha",
    "दे", "कर", "ने", "मैंने", "उसने", "तुमने", "हमने", "किसने", "जिसने", "दिल", "सहारा", "जवाब", "वादा", "धोखा",
})

_VICTORY_CUES = frozenset({
    "dil", "jang", "baazi", "haar", "maidan", "muqabla", "khel", "jeet", "shatranj",
    "दिल", "जंग", "बाज़ी", "हार", "मैदान", "मुक़ाबला", "खेल", "जीत", "शतरंज",
})

_QUANTITY_CUES = frozenset({
    "utna", "chaha", "chaaha", "kam", "zyada", "zyaada", "jyada", "pyaar", "waqt", "dard", "kisi", "nahi",
    "kabhi", "kitna", "itna", "samay", "gehra", "qareeb", "kareeb", "sukoon", "intezaar",
    "उतना", "चाहा", "कम", "ज़्यादा", "ज्यादा", "प्यार", "वक़्त", "दर्द", "किसी", "नहीं", "कितना", "इतना", "गहरा", "क़रीब",
})

# Exact Hindi -> Urdu overrides for Pass 2 consistency
_HINDI_TO_URDU_EXACT: Dict[str, str] = {
    "जितना": "جتنا",
    "जितनी": "جتنی",
    "जितने": "جتنے",
    "उतना": "اتنا",
    "उतनी": "اتنی",
    "उतने": "اتنے",
    "कितना": "کتنا",
    "इतना": "اتنا",
    "जीतना": "جیتنا",
    "दिन": "دن",
    "दीन": "دین",
    "ईमान": "ایمان",
    "इमान": "ایمان",
    "सुना": "سنا",
    "सूना": "سونا",
    "शहर": "شہر",
    "अँधेरे": "اندھیرے",
    "अंधेरे": "اندھیرے",
    "दीया": "دیا",
    "दिया": "دیا",
    "जलाया": "جلایا",
    "हाथ": "ہاتھ",
    "दे": "دے",
    "कहा": "کہا",
    "कहाँ": "کہاں",
    "कि": "کہ",
    "की": "کی",
    "में": "میں",
    "मैं": "میں",
    "ख़ामोशी": "خاموشی",
    "वजह": "وجہ",
    "क्या": "کیا",
    "है": "ہے",
    "हैं": "ہیں",
    "तुम्हें": "تمہیں",
    "तुम्हारा": "تمہارا",
    "मुझे": "مجھے",
    "चाहा": "چاہا",
    "किसी": "کسی",
    "को": "کو",
    "नहीं": "نہیں",
    "हर": "ہر",
    "मेरा": "میرا",
    "और": "اور",
    "ओर": "اور",
    "बढ़": "بڑھ",
    "रहा": "رہا",
    "मैंने": "میں نے",
    "वो": "وہ",
    "आज": "آج",
    "भी": "بھی",
    "एक": "ایک",
    "उसकी": "اس کی",
    "कम": "کم",
    "काम": "کام",
    "कल": "کل",
    "काल": "کال",
    "पता": "پتہ",
    "पत्ता": "پتا",
    "शोक": "شوک",
    "शौक़": "شوق",
    "बुरा": "برا",
    "बूरा": "بورا",
    "मिलना": "ملنا",
    "मील": "میل",
    "शेर": "شیر",
    "शे'र": "شعر",
    "मन": "من",
    "मान": "مان",
    "राख": "راکھ",
    "रख": "رکھ",
    "राज़": "راز",
    "राज": "راج",
    "दम": "دم",
    "दाम": "دام",
    "हाल": "حال",
    "हल": "حل",
    "साज़": "ساز",
    "अश्क": "اشک",
    "इश्क़": "عشق",
    "बात": "بات",
    "रात": "رات",
    "साथ": "ساتھ",
    "हज़ारों": "ہزاروں",
    "दूर": "دور",
}


def _nfc(text: Any) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def _load_confusable_data() -> Dict[str, Any]:
    global _CONFUSABLE_CACHE, _CONFUSABLE_MTIME
    with _LOCK:
        try:
            mtime = CONFUSABLE_PAIRS_FILE.stat().st_mtime if CONFUSABLE_PAIRS_FILE.exists() else -1.0
        except Exception:
            mtime = -1.0
        if _CONFUSABLE_CACHE is not None and mtime == _CONFUSABLE_MTIME:
            return _CONFUSABLE_CACHE
        data = {"pairs": []}
        if CONFUSABLE_PAIRS_FILE.exists():
            try:
                loaded = json.loads(CONFUSABLE_PAIRS_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                pass

        # Precompute Roman equivalents of Hindi clues so Pass 1 scores Latin windows cleanly
        try:
            from backend.processor import D2R_WORD_DICT, devanagari_to_roman_hinglish
        except Exception:
            D2R_WORD_DICT = {}
            devanagari_to_roman_hinglish = None

        def _clue_variants(clue_hi: str) -> List[str]:
            c = _nfc(clue_hi).strip()
            if not c:
                return []
            out = [c.lower()]
            if c in D2R_WORD_DICT:
                out.append(normalize_hinglish_tokens(D2R_WORD_DICT[c], lowercase=True))
                out.append(D2R_WORD_DICT[c].lower())
            if devanagari_to_roman_hinglish is not None:
                try:
                    rom = devanagari_to_roman_hinglish(c)
                    for part in re.findall(r"[A-Za-z]+", rom):
                        out.append(part.lower())
                        out.append(_normalize_single_hinglish_word(part).lower())
                except Exception:
                    pass
            return [x for x in set(out) if x]

        # Build fast lookup indexes supporting BOTH `triggers` + `options` (v1.0) and legacy formats
        by_form: Dict[str, List[Dict[str, Any]]] = {}
        by_hindi: Dict[str, List[Dict[str, Any]]] = {}
        for pair in data.get("pairs") or []:
            triggers = [str(f).strip().lower() for f in (pair.get("triggers") or []) if str(f).strip()]
            legacy_forms = [str(f).strip().lower() for f in ((pair.get("hinglish_forms") or []) + (pair.get("contrast_forms") or [])) if str(f).strip()]
            options = pair.get("options") or []
            if not options and ("primary" in pair or "alternate" in pair):
                options = [x for x in (pair.get("primary"), pair.get("alternate")) if isinstance(x, dict)]
                for o in options:
                    if "clues" not in o and "context_cues" in o:
                        o["clues"] = o["context_cues"]

            normalized_opts: List[Dict[str, Any]] = []
            for opt in options:
                hi = _nfc(opt.get("hindi") or "").strip()
                ur = _nfc(opt.get("urdu") or "").strip()
                if hi and ur and hi not in _HINDI_TO_URDU_EXACT:
                    _HINDI_TO_URDU_EXACT[hi] = ur
                raw_clues = [_nfc(c).strip() for c in (opt.get("clues") or []) if _nfc(c).strip()]
                expanded_clues: set[str] = set()
                for c in raw_clues:
                    expanded_clues.update(_clue_variants(c))
                # Infer approximate Romanization for option's own Hindi spelling for tie-breaking orthographic fit
                own_rom = _clue_variants(hi)
                opt_copy = {**opt, "hindi": hi, "urdu": ur, "_clues_expanded": expanded_clues, "_own_rom": set(own_rom)}
                normalized_opts.append(opt_copy)
                if hi:
                    by_hindi.setdefault(hi, []).append(pair)

            pair["_normalized_opts"] = normalized_opts
            for trig in set(triggers + legacy_forms):
                by_form.setdefault(trig, []).append(pair)

        data["_by_form"] = by_form
        data["_by_hindi"] = by_hindi
        _CONFUSABLE_CACHE = data
        _CONFUSABLE_MTIME = mtime
        return _CONFUSABLE_CACHE


def _default_ngrams_store() -> Dict[str, Any]:
    return {
        "version": "1.0.0",
        "stats": {
            "user_taught_count": 0,
            "web_ngrams_count": 0,
            "pending_count": 0,
            "last_web_training_at": None,
            "last_web_training_summary": "",
            "last_benchmark_accuracy": 1.0,
        },
        "user_corrections": [],
        "web_ngrams": [],
        "pending_review": [],
        "daily_logs": [],
    }


def load_learned_context_ngrams(force_reload: bool = False) -> Dict[str, Any]:
    """Loads learned_context_ngrams.json with mtime caching, syncing Supabase overrides once if online."""
    global _NGRAM_CACHE, _NGRAM_MTIME, _SUPABASE_MEMORY_SYNCED
    with _LOCK:
        try:
            mtime = LEARNED_NGRAMS_FILE.stat().st_mtime if LEARNED_NGRAMS_FILE.exists() else -1.0
        except Exception:
            mtime = -1.0
        if not force_reload and _NGRAM_CACHE is not None and mtime == _NGRAM_MTIME:
            return _NGRAM_CACHE

        store = _default_ngrams_store()
        if LEARNED_NGRAMS_FILE.exists():
            try:
                loaded = json.loads(LEARNED_NGRAMS_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    store.update(loaded)
            except Exception:
                pass
        store.setdefault("user_corrections", [])
        store.setdefault("web_ngrams", [])
        store.setdefault("pending_review", [])
        store.setdefault("daily_logs", [])
        store.setdefault("stats", {})

        if not _SUPABASE_MEMORY_SYNCED:
            _SUPABASE_MEMORY_SYNCED = True
            _pull_supabase_training_memory_into(store)

        store["stats"]["user_taught_count"] = len(store["user_corrections"])
        store["stats"]["web_ngrams_count"] = len(store["web_ngrams"])
        store["stats"]["pending_count"] = len(store["pending_review"])
        _NGRAM_CACHE = store
        _NGRAM_MTIME = mtime
        return store


def save_learned_context_ngrams(store: Dict[str, Any]) -> None:
    """Persists learned_context_ngrams.json atomically and updates stats & in-memory cache."""
    global _NGRAM_CACHE, _NGRAM_MTIME
    with _LOCK:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        store.setdefault("user_corrections", [])
        store.setdefault("web_ngrams", [])
        store.setdefault("pending_review", [])
        store.setdefault("daily_logs", [])
        stats = store.setdefault("stats", {})
        stats["user_taught_count"] = len(store["user_corrections"])
        stats["web_ngrams_count"] = len(store["web_ngrams"])
        stats["pending_count"] = len(store["pending_review"])

        tmp_path = LEARNED_NGRAMS_FILE.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(LEARNED_NGRAMS_FILE)
        _NGRAM_CACHE = store
        try:
            _NGRAM_MTIME = LEARNED_NGRAMS_FILE.stat().st_mtime
        except Exception:
            _NGRAM_MTIME = -1.0
        clear_contextual_caches()


def clear_contextual_caches() -> None:
    """Clears downstream transliteration line caches so newly learned context wins immediately."""
    try:
        from backend.hinglish_engine import _LINE_CACHE, _CACHE_LOCK
        with _CACHE_LOCK:
            _LINE_CACHE.clear()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 1. Poetic Vowel-Elongation Normalizer (`normalizeHinglishTokens`)
# ---------------------------------------------------------------------------

def _normalize_single_hinglish_word(word: str) -> str:
    """
    Collapses expressive poetic vowel/consonant stretches (`jitnaa` -> `jitna`,
    `bahuttt` -> `bahut`, `pyaaaar` -> `pyaar`) while preserving meaningful
    double letters (`baat`, `raat`, `saath`, `jeetna`, `deen`, `soona`, `kaam`,
    `patta`, `mohabbat`).
    """
    raw = str(word or "").strip()
    if not raw or not raw.isalpha():
        return raw
    low = raw.lower()
    if len(low) <= 2:
        return raw

    if low in _QUANTIFIER_STRETCH_MAP:
        cand = _QUANTIFIER_STRETCH_MAP[low]
        return cand.capitalize() if raw[0].isupper() and raw.islower() is False and raw.istitle() else cand

    if low in MEANINGFUL_DOUBLE_WORDS:
        return raw

    # Collapse 3+ identical consecutive chars carefully
    if re.search(r"([a-z])\1{2,}", low):
        def _collapse_run(m: re.Match) -> str:
            ch = m.group(1)
            run = m.group(0)
            # Test double-char collapse first against meaningful doubles
            two = re.sub(re.escape(run), ch * 2, low, count=1)
            one = re.sub(re.escape(run), ch, low, count=1)
            if ch in "bcdfghjklmnpqrstvwxyz":
                if two in _MEANINGFUL_DOUBLE_CONSONANTS or two in MEANINGFUL_DOUBLE_WORDS:
                    return ch * 2
                return ch
            # Vowel run (e.g., pyaaaar -> pyaar, jitnaaa -> jitna, nahiii -> nahi)
            if two in _MEANINGFUL_VOWEL_2_STEMS or two.rstrip("a") in _MEANINGFUL_VOWEL_2_STEMS:
                return ch * 2
            if one in _QUANTIFIER_STRETCH_MAP or len(one) >= 3:
                return ch
            return ch * 2 if one not in _QUANTIFIER_STRETCH_MAP else ch

        collapsed = re.sub(r"([a-z])\1{2,}", _collapse_run, low)
        # Apply quantifier trim post-collapse (e.g., jitnaaaa -> jitnaa -> jitna)
        if collapsed in _QUANTIFIER_STRETCH_MAP:
            collapsed = _QUANTIFIER_STRETCH_MAP[collapsed]
        elif collapsed.endswith("aa") and collapsed[:-1] in _QUANTIFIER_STRETCH_MAP.values():
            collapsed = collapsed[:-1]
        # Preserve pyaar / yaar even if trailing vowel stripped
        if collapsed not in MEANINGFUL_DOUBLE_WORDS and collapsed.endswith("aa") and collapsed[:-1] in (
            "jitna", "utna", "kitna", "itna", "chaha", "kaha", "suna", "pyaar", "yaar"
        ):
            collapsed = collapsed[:-1]
        return collapsed

    # Gentle trailing stretch trim (e.g. "nahii" -> "nahi", "kabhii" -> "kabhi") when not in meaningful whitelist
    if low.endswith("ii") and low[:-1] in ("nahi", "kabhi", "abhi", "sabhi", "kisi", "mera", "tera"):
        return low[:-1]

    return raw


def normalize_hinglish_tokens(text: str, *, lowercase: bool = False) -> str:
    """
    Normalizes Hinglish poetry lines by collapsing expressive poetic elongations
    while keeping meaningful double letters and punctuation intact.
    """
    raw = _nfc(text)
    if not raw:
        return ""
    parts = _SPLIT_TOKEN_RE.findall(raw)
    out: List[str] = []
    for part in parts:
        if _LATIN_WORD_RE.fullmatch(part):
            norm = _normalize_single_hinglish_word(part)
            out.append(norm.lower() if lowercase else norm)
        else:
            out.append(part)
    return "".join(out)


# Spec camelCase alias
normalizeHinglishTokens = normalize_hinglish_tokens


def _extract_latin_tokens(text: str) -> List[Dict[str, Any]]:
    """Returns ordered list of Latin/Hinglish word tokens with spans and normalized forms."""
    out: List[Dict[str, Any]] = []
    for idx, m in enumerate(re.finditer(r"[A-Za-z']+", text or "")):
        raw = m.group(0)
        clean = raw.strip("'")
        if not clean:
            continue
        norm = _normalize_single_hinglish_word(clean).lower()
        out.append({
            "index": idx,
            "raw": raw,
            "raw_lower": clean.lower(),
            "norm": norm,
            "start": m.start(),
            "end": m.end(),
        })
    return out


# ---------------------------------------------------------------------------
# 2. Contextual Resolution (Pass 1)
# ---------------------------------------------------------------------------

def _match_user_correction(
    tok_norm: str,
    tok_raw_low: str,
    left_norm: List[str],
    right_norm: List[str],
    store: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """
    Matches user-verified overrides (`source == "user_verified"`) with strict
    contextual scoring. User rules ALWAYS take top priority when matching context
    or when an unconditional rule exists.
    """
    corrections = store.get("user_corrections") or []
    if not corrections:
        return None

    left_set = set(w.lower() for w in left_norm)
    right_set = set(w.lower() for w in right_norm)
    best: Optional[Tuple[float, Dict[str, Any]]] = None

    for rule in corrections:
        r_norm = str(rule.get("normalized_hinglish") or _normalize_single_hinglish_word(rule.get("hinglish_source") or "")).lower()
        r_raw = str(rule.get("hinglish_source") or "").lower()
        if tok_norm != r_norm and tok_raw_low != r_raw:
            continue

        r_left = [str(x).strip().lower() for x in (rule.get("left_context") or []) if str(x).strip()]
        r_right = [str(x).strip().lower() for x in (rule.get("right_context") or []) if str(x).strip()]

        score = 0.0
        if not r_left and not r_right:
            score = 35.0
        else:
            l_hits = sum(1 for w in r_left if w in left_set)
            r_hits = sum(1 for w in r_right if w in right_set)
            # Adjacent neighbor bonus
            if r_left and left_norm and r_left[-1] == left_norm[-1]:
                score += 45.0
            if r_right and right_norm and r_right[0] == right_norm[0]:
                score += 45.0
            score += (l_hits * 30.0) + (r_hits * 30.0)
            if r_left and r_right and l_hits == 0 and r_hits == 0:
                continue
            if (r_left and not r_right and l_hits == 0) or (r_right and not r_left and r_hits == 0):
                continue

        freq_bonus = min(15.0, math.log1p(max(0, int(rule.get("frequency") or 1))) * 3.0)
        total = score + freq_bonus
        if best is None or total > best[0]:
            best = (total, rule)

    return best[1] if best else None


def _match_web_ngram(
    tok_norm: str,
    left_norm: List[str],
    right_norm: List[str],
    store: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    ngrams = store.get("web_ngrams") or []
    if not ngrams:
        return None
    left_set = set(left_norm)
    right_set = set(right_norm)
    best: Optional[Tuple[float, Dict[str, Any]]] = None

    for ng in ngrams:
        if str(ng.get("target_hinglish") or "").lower() != tok_norm:
            continue
        req_l = [str(x).lower() for x in (ng.get("left_context") or []) if str(x).strip()]
        req_r = [str(x).lower() for x in (ng.get("right_context") or []) if str(x).strip()]
        # Context bigrams/trigrams match adjacent tokens immediately before/after target
        if req_l and left_norm[-len(req_l):] != req_l:
            continue
        if req_r and right_norm[:len(req_r)] != req_r:
            continue
        cnt = int(ng.get("count") or 0)
        if cnt < 3:
            continue
        score = 25.0 * (len(req_l) + len(req_r)) + math.log1p(cnt) * 4.0
        if best is None or score > best[0]:
            best = (score, ng)

    return best[1] if best else None


def _disambiguate_token_by_context(
    tok_norm: str,
    tok_raw_low: str,
    left_norm: List[str],
    right_norm: List[str],
    couplet_words: set[str],
) -> Optional[Dict[str, Any]]:
    """
    Resolves ambiguous or confusable Hinglish tokens using left/right 3-word window,
    syntactic POS heuristics, and `data/confusable_pairs.json`.
    """
    window = set(left_norm) | set(right_norm)
    prev1 = left_norm[-1] if left_norm else ""
    prev2 = left_norm[-2] if len(left_norm) >= 2 else ""
    next1 = right_norm[0] if right_norm else ""

    # 1. Explicit high-precision syntactic rules (zero ambiguity failures)
    if tok_norm in ("jitna", "jitni", "jitne"):
        hi_map = {"jitna": "जितना", "jitni": "जितनी", "jitne": "जितने"}
        ur_map = {"jitna": "جتنا", "jitni": "جتنی", "jitne": "جتنے"}
        if any(c in window for c in _VICTORY_CUES) and not any(c in couplet_words for c in _QUANTITY_CUES) and not tok_raw_low.endswith("aa"):
            return {
                "hindi": "जीतना", "urdu": "جیتنا", "confidence": 0.78, "rule": "victory_object_cue",
                "alt_hindi": hi_map[tok_norm], "alt_urdu": ur_map[tok_norm], "show_alt": True,
            }
        return {
            "hindi": hi_map[tok_norm], "urdu": ur_map[tok_norm], "confidence": 0.98,
            "rule": "quantifier_disambig", "alt_hindi": "जीतना", "alt_urdu": "جیتنا", "show_alt": False,
        }

    if tok_norm in ("jeetna", "jeeta", "jeeti", "jeete"):
        hi_map = {"jeetna": "जीतना", "jeeta": "जीता", "jeeti": "जीती", "jeete": "जीते"}
        ur_map = {"jeetna": "جیتنا", "jeeta": "جیتا", "jeeti": "جیتی", "jeete": "جیتے"}
        return {
            "hindi": hi_map[tok_norm], "urdu": ur_map[tok_norm], "confidence": 0.97,
            "rule": "victory_verb", "alt_hindi": "जितना", "alt_urdu": "جتنا", "show_alt": False,
        }

    if tok_norm == "diya":
        lamp_score = sum(1 for c in _LAMP_DIYA_CUES if c in window) * 2.0
        if tok_raw_low in ("deeya", "diyaa"):
            lamp_score += 4.0
        if prev1 in ("ek", "ye", "yeh", "wo", "woh", "mitti") or next1 in ("jalaya", "jalaaya", "jal", "bujh"):
            lamp_score += 3.0
        gave_score = sum(1 for c in _GAVE_DIYA_LEFT_CUES if c in left_norm) * 2.0
        if prev1 == "de":
            gave_score += 6.0
        if lamp_score > gave_score:
            return {
                "hindi": "दीया", "urdu": "دیا", "confidence": 0.93, "rule": "diya_lamp_context",
                "alt_hindi": "दिया", "alt_urdu": "دیا", "show_alt": True,
            }
        return {
            "hindi": "दिया", "urdu": "دیا", "confidence": 0.90 if gave_score >= 2 else 0.78,
            "rule": "diya_gave_context", "alt_hindi": "दीया", "alt_urdu": "دیا",
            "show_alt": (lamp_score > 0 or prev1 != "de"),
        }

    if tok_norm == "ki":
        if tok_raw_low == "kee":
            return {"hindi": "की", "urdu": "کی", "confidence": 0.96, "rule": "explicit_kee", "alt_hindi": "कि", "alt_urdu": "کہ", "show_alt": False}
        is_conj = False
        if prev1 in _CONJ_KI_LEFT_VERBS:
            is_conj = True
        elif prev1 in _CONJ_KI_BRIDGE_AUX and prev2 in _CONJ_KI_LEFT_VERBS:
            is_conj = True
        elif prev1 in ("nahi", "nahin") and (
            (set(left_norm) | couplet_words) & {"afsos", "maloom", "khabar", "shukr", "pata", "yaqeen", "yakeen", "matlab", "ehsaas"}
        ) and next1 not in _POSS_KI_RIGHT_NOUNS:
            is_conj = True
        elif prev1 in ("socha", "kaha", "bola", "suna", "bataya", "likha") or (
            prev1 in ("kiya", "diya", "liya") and prev2 in ("wada", "faisla", "ehsaas", "ishara")
        ):
            is_conj = True
        if is_conj and prev1 not in _POSS_KI_LEFT_FEM_PRON:
            return {
                "hindi": "कि", "urdu": "کہ", "confidence": 0.95, "rule": "conjunction_ki",
                "alt_hindi": "की", "alt_urdu": "کی", "show_alt": True,
            }
        if next1 in _POSS_KI_RIGHT_NOUNS or prev1 in _POSS_KI_LEFT_FEM_PRON:
            return {
                "hindi": "की", "urdu": "کی", "confidence": 0.95, "rule": "possessive_ki",
                "alt_hindi": "कि", "alt_urdu": "کہ", "show_alt": False,
            }
        return {
            "hindi": "की", "urdu": "کی", "confidence": 0.80, "rule": "default_ki",
            "alt_hindi": "कि", "alt_urdu": "کہ", "show_alt": True,
        }

    if tok_norm in ("mein", "main"):
        if tok_raw_low == "mein":
            if next1 in ("hoon", "hun", "hu") and not left_norm:
                return {"hindi": "मैं", "urdu": "میں", "confidence": 0.90, "rule": "pronoun_main_verb", "alt_hindi": "में", "alt_urdu": "میں", "show_alt": True}
            return {"hindi": "में", "urdu": "میں", "confidence": 0.97, "rule": "locative_mein", "alt_hindi": "मैं", "alt_urdu": "میں", "show_alt": False}
        if next1 in ("hoon", "hun", "hu", "ne", "khud", "apne") or not left_norm:
            return {"hindi": "मैं", "urdu": "میں", "confidence": 0.96, "rule": "pronoun_main", "alt_hindi": "में", "alt_urdu": "میں", "show_alt": False}
        if prev1 in ("dil", "andhere", "haath", "shehar", "raat", "mehfil", "zindagi") and next1 not in ("hoon", "hun", "ne", "kaha"):
            return {"hindi": "में", "urdu": "میں", "confidence": 0.84, "rule": "locative_noun_before_main", "alt_hindi": "मैं", "alt_urdu": "میں", "show_alt": True}
        return {"hindi": "मैं", "urdu": "میں", "confidence": 0.88, "rule": "pronoun_default", "alt_hindi": "में", "alt_urdu": "میں", "show_alt": True}

    if tok_norm == "or":
        if prev1 in ("meri", "teri", "uski", "iski", "us", "is", "charon", "har", "doosri", "ek") or next1 in ("dekh", "dekha", "chala", "mud", "bhi", "se"):
            return {"hindi": "ओर", "urdu": "اور", "confidence": 0.93, "rule": "directional_or", "alt_hindi": "और", "alt_urdu": "اور", "show_alt": True}
        return {"hindi": "और", "urdu": "اور", "confidence": 0.82, "rule": "conj_or_fallback", "alt_hindi": "ओर", "alt_urdu": "اور", "show_alt": True}

    if tok_norm in ("din", "deen"):
        if tok_raw_low.startswith("deen"):
            return {"hindi": "दीन", "urdu": "دین", "confidence": 0.97, "rule": "deen_faith", "alt_hindi": "दिन", "alt_urdu": "دن", "show_alt": False}
        if any(c in window for c in ("imaan", "iman", "duniya", "mazhab")) and not any(c in window for c in ("har", "raat", "subah")):
            return {"hindi": "दीन", "urdu": "دین", "confidence": 0.86, "rule": "deen_context", "alt_hindi": "दिन", "alt_urdu": "دن", "show_alt": True}
        return {"hindi": "दिन", "urdu": "دن", "confidence": 0.97, "rule": "din_day", "alt_hindi": "दीन", "alt_urdu": "دین", "show_alt": False}

    if tok_norm in ("suna", "soona"):
        if tok_raw_low.startswith("soon"):
            return {"hindi": "सूना", "urdu": "سونا", "confidence": 0.97, "rule": "soona_empty", "alt_hindi": "सुना", "alt_urdu": "سنا", "show_alt": False}
        if any(c in window for c in ("aangan", "shehar", "ghar")) and "maine" not in left_norm and prev1 != "ne":
            return {"hindi": "सूना", "urdu": "سونا", "confidence": 0.84, "rule": "soona_place_context", "alt_hindi": "सुना", "alt_urdu": "سنا", "show_alt": True}
        return {"hindi": "सुना", "urdu": "سنا", "confidence": 0.97, "rule": "suna_heard", "alt_hindi": "सूना", "alt_urdu": "سونا", "show_alt": False}

    if tok_norm in ("imaan", "iman"):
        return {"hindi": "ईमान", "urdu": "ایمان", "confidence": 0.98, "rule": "imaan_exact", "alt_hindi": "इमाम", "alt_urdu": "امام", "show_alt": False}

    if tok_norm == "andhere":
        return {"hindi": "अँधेरे", "urdu": "اندھیرے", "confidence": 0.98, "rule": "andhere_exact", "alt_hindi": "अंधेरे", "alt_urdu": "اندھیرے", "show_alt": False}

    if tok_norm in ("shok", "shauq", "shauk"):
        if tok_raw_low in ("shauq", "shauk"):
            return {"hindi": "शौक़", "urdu": "شوق", "confidence": 0.97, "rule": "shauq_passion", "alt_hindi": "शोक", "alt_urdu": "شوک", "show_alt": False}
        return {"hindi": "शोक", "urdu": "شوک", "confidence": 0.93, "rule": "shok_grief", "alt_hindi": "शौक़", "alt_urdu": "شوق", "show_alt": True}

    if tok_raw_low in ("hain", "haiin"):
        return {"hindi": "हैं", "urdu": "ہیں", "confidence": 0.96, "rule": "hain_plural_exact", "alt_hindi": "है", "alt_urdu": "ہے", "show_alt": False}

    if tok_norm == "hai":
        if any(c in left_norm for c in ("hum", "sab", "log", "aankhein", "yaadein", "baatein", "raatein", "khade", "hain")):
            if prev1 in ("sab", "log", "khade", "baithay", "aankhein", "baatein", "yaadein", "raatein", "hum"):
                return {"hindi": "हैं", "urdu": "ہیں", "confidence": 0.84, "rule": "plural_hai_sync", "alt_hindi": "है", "alt_urdu": "ہے", "show_alt": True}

    # 2. General lookup in confusable_pairs.json (`triggers` + `options` clue scoring + orthographic vowel/nuqta fit)
    conf_db = _load_confusable_data()
    candidates = (conf_db.get("_by_form") or {}).get(tok_norm) or (conf_db.get("_by_form") or {}).get(tok_raw_low) or []
    for pair in candidates:
        # Avoid letting Pair #7 (hai/hain/he) hijack explicit Hindi emphatic "he" ("ही")
        if pair.get("id") == 7 and tok_raw_low not in ("hai", "haiin", "hain"):
            continue
        opts = pair.get("_normalized_opts") or []
        if len(opts) < 2:
            continue

        def _ortho_fit(raw_lat: str, hi_str: str) -> float:
            fit = 0.0
            has_hi_aa = ("ा" in hi_str) or ("आ" in hi_str)
            has_hi_ee = ("ी" in hi_str) or ("ई" in hi_str)
            has_hi_oo = ("ू" in hi_str) or ("ऊ" in hi_str)
            has_hi_ai = ("ै" in hi_str) or ("ऐ" in hi_str)
            has_hi_au = ("ौ" in hi_str) or ("औ" in hi_str)
            has_hi_u = ("ु" in hi_str) or ("उ" in hi_str)
            has_hi_chandra = ("ँ" in hi_str) or ("ं" in hi_str)
            has_hi_z = ("ज़" in hi_str) or ("\u095b" in hi_str)
            has_hi_f = ("फ़" in hi_str) or ("\u095e" in hi_str)
            has_hi_q = ("क़" in hi_str) or ("\u0958" in hi_str)

            # Explicit medial aa (excluding trailing -a/-aa stretch on short words) vs no aa
            medial_lat = raw_lat[:-1] if raw_lat.endswith("aa") and len(raw_lat) >= 4 else raw_lat
            if "aa" in medial_lat:
                fit += 4.0 if has_hi_aa else -2.0
            elif len(raw_lat) <= 4 and re.fullmatch(r"[^aeiou]+[a][^aeiou]+", raw_lat):
                # Short CVC word like kam, jam, nam, dam, kal, tar, bhar
                fit += 4.0 if (not has_hi_aa and not has_hi_ee and not has_hi_oo) else -2.0

            if any(x in raw_lat for x in ("ee", "ii")):
                fit += 4.0 if has_hi_ee else -1.5
            if "oo" in raw_lat:
                fit += 4.0 if has_hi_oo else -1.5
            if any(x in raw_lat for x in ("ai", "ae")):
                fit += 3.5 if has_hi_ai else -1.0
            if "au" in raw_lat:
                fit += 3.5 if has_hi_au else -1.0
            if raw_lat.startswith("hu") and has_hi_u:
                fit += 4.0
            if raw_lat.startswith("ha") and not has_hi_u:
                fit += 3.0
            if "z" in raw_lat:
                fit += 3.0 if has_hi_z else -2.0
            if raw_lat.startswith("f"):
                fit += 3.0 if has_hi_f else -1.5
            if "q" in raw_lat:
                fit += 3.0 if has_hi_q else -1.0
            if any(x in raw_lat for x in ("an", "am")) and has_hi_chandra:
                fit += 1.5
            return fit

        scored_opts: List[Tuple[float, int, Dict[str, Any]]] = []
        for opt in opts:
            c_exp = opt.get("_clues_expanded") or set()
            win_hits = len(window & c_exp)
            coup_hits = len(couplet_words & c_exp)
            cue_score = win_hits * 3.0 + coup_hits * 1.0
            hi_cand = opt.get("hindi") or ""
            own_rom = opt.get("_own_rom") or set()
            ortho = _ortho_fit(tok_raw_low, hi_cand)
            if tok_raw_low in own_rom or tok_norm in own_rom:
                ortho += 1.5
            scored_opts.append((cue_score + ortho, win_hits, opt))

        scored_opts.sort(key=lambda x: (x[0], x[1]), reverse=True)
        top_score, top_hits, chosen = scored_opts[0]
        second_score, _, other = scored_opts[1]

        triggers_list = [str(t).lower() for t in (pair.get("triggers") or [])]
        is_surface_ambiguous = len(triggers_list) <= 2 or tok_raw_low in ("khuda", "khudaa", "zara", "zaraa", "nazar", "sher", "naam", "jaam", "bhar", "par", "haal", "hal", "kaam", "kam")
        if top_hits >= 1 or (is_surface_ambiguous and top_score > second_score):
            conf = round(min(0.96, 0.72 + (0.08 * top_hits)), 3)
            show_alt = (abs(top_score - second_score) <= 3.0) or (top_hits == 0 and len(triggers_list) <= 2)
            return {
                "hindi": _nfc(chosen.get("hindi") or ""),
                "urdu": _nfc(chosen.get("urdu") or ""),
                "confidence": conf,
                "rule": f"confusable_pair:{pair.get('id')}",
                "alt_hindi": _nfc(other.get("hindi") or ""),
                "alt_urdu": _nfc(other.get("urdu") or ""),
                "show_alt": show_alt,
            }

    return None


def _token_to_urdu(hi_word: str) -> str:
    w = _nfc(hi_word).strip()
    if not w:
        return ""
    if w in _HINDI_TO_URDU_EXACT:
        return _HINDI_TO_URDU_EXACT[w]
    from backend.processor import devanagari_to_urdu_script
    return _nfc(devanagari_to_urdu_script(w))


# ---------------------------------------------------------------------------
# 3. Pass 2: Semantic & Vowel-Length Auditor (`auditMatraAndContext`)
# ---------------------------------------------------------------------------

def audit_matra_and_context(
    source_hinglish: str,
    hindi_text: str,
    urdu_text: str = "",
) -> Dict[str, Any]:
    """
    Pass 2 Contextual Sanity Auditor:
    Scans already-transliterated Hindi & Urdu lines against surrounding 3-word
    semantic/grammatical neighbors and heals vowel-length / confusable slips
    (`जीतना` -> `जितना`, `इमाँ` -> `ईमान`, `कहा की` -> `कहा कि`, `अंधेरे` -> `अँधेरे`).
    Returns healed scripts, confidence score, and alternate suggestion pills.
    """
    hi_lines = _nfc(hindi_text).splitlines()
    ur_lines = _nfc(urdu_text).splitlines() if urdu_text else [""] * len(hi_lines)
    while len(ur_lines) < len(hi_lines):
        ur_lines.append("")
    hg_lines = _nfc(source_hinglish or "").splitlines()

    audits: List[Dict[str, Any]] = []
    alternates: List[Dict[str, Any]] = []
    confidences: List[float] = []

    norm_hg_full = normalize_hinglish_tokens(source_hinglish or "")
    all_src_words = {t["norm"] for t in _extract_latin_tokens(norm_hg_full)}
    all_hi_words = set(re.findall(r"[\u0900-\u097F]+", _nfc(hindi_text)))

    fixed_hi_lines: List[str] = []
    fixed_ur_lines: List[str] = []

    for l_idx, hi_ln in enumerate(hi_lines):
        ur_ln = ur_lines[l_idx] if l_idx < len(ur_lines) else ""
        src_ln = hg_lines[l_idx] if l_idx < len(hg_lines) else ""
        src_tokens = _extract_latin_tokens(src_ln)

        parts = re.split(r"(\s+|[,\.।?!…،؛:—–\-]+)", hi_ln)
        hi_word_positions = [i for i, p in enumerate(parts) if p and re.search(r"[\u0900-\u097F]", p)]
        hi_words = [parts[i] for i in hi_word_positions]

        for w_pos, p_idx in enumerate(hi_word_positions):
            cur_hi = _nfc(parts[p_idx])
            left3_hi = [_nfc(hi_words[j]) for j in range(max(0, w_pos - 3), w_pos)]
            right3_hi = [_nfc(hi_words[j]) for j in range(w_pos + 1, min(len(hi_words), w_pos + 4))]
            win_hi = set(left3_hi) | set(right3_hi)
            prev_hi = left3_hi[-1] if left3_hi else ""
            next_hi = right3_hi[0] if right3_hi else ""

            src_tok = src_tokens[w_pos] if w_pos < len(src_tokens) else None
            src_norm = src_tok["norm"] if src_tok else ""

            # Fix 1: जीतना near quantity cues without victory objects -> जितना
            if cur_hi == "जीतना" and (
                (win_hi & {"उतना", "चाहा", "कम", "ज़्यादा", "प्यार", "वक़्त", "दर्द", "किसी", "नहीं"})
                and not (win_hi & {"दिल", "जंग", "बाज़ी", "हार", "मैदान", "जीत"})
            ):
                parts[p_idx] = "जितना"
                audits.append({"line_index": l_idx, "original": "जीतना", "healed": "जितना", "reason": "Quantity/correlative neighbor detected"})
                confidences.append(0.95)
                continue

            # Fix 2: इमाँ / इमान when source was imaan/iman -> ईमान
            if cur_hi in ("इमाँ", "इमान") and (src_norm in ("imaan", "iman") or "ईमान" in all_hi_words or "दीन" in win_hi):
                parts[p_idx] = "ईमान"
                audits.append({"line_index": l_idx, "original": cur_hi, "healed": "ईमान", "reason": "Restored long vowel ईमान"})
                confidences.append(0.97)
                continue

            # Fix 3: अंधेरे -> अँधेरे (standard poetic chandrabindu)
            if cur_hi == "अंधेरे":
                parts[p_idx] = "अँधेरे"
                audits.append({"line_index": l_idx, "original": "अंधेरे", "healed": "अँधेरे", "reason": "Restored chandrabindu अँधेरे"})
                confidences.append(0.97)

            # Fix 4: कहा की / सोचा की / बोला की / सुना की -> ... कि
            if cur_hi == "की" and (
                prev_hi in _CONJ_KI_LEFT_VERBS
                or (prev_hi in _CONJ_KI_BRIDGE_AUX and len(left3_hi) >= 2 and left3_hi[-2] in _CONJ_KI_LEFT_VERBS)
            ) and prev_hi not in _POSS_KI_LEFT_FEM_PRON:
                parts[p_idx] = "कि"
                audits.append({"line_index": l_idx, "original": "की", "healed": "कि", "reason": "Subordinate clause conjunction after verb"})
                confidences.append(0.95)

            # Fix 5: एक दिया जलाया vs दे दीया
            if cur_hi == "दिया" and (win_hi & {"एक", "जलाया", "जलाना", "रोशनी", "बुझ", "मिट्टी", "लौ", "अँधेरे"}) and prev_hi != "दे":
                parts[p_idx] = "दीया"
                audits.append({"line_index": l_idx, "original": "दिया", "healed": "दीया", "reason": "Lamp/flame context cue matched"})
            elif cur_hi == "दीया" and (prev_hi == "दे" or prev_hi in {"उसने", "तुमने", "मैंने", "हमने", "कर"}):
                parts[p_idx] = "दिया"
                audits.append({"line_index": l_idx, "original": "दीया", "healed": "दिया", "reason": "Auxiliary/dative verb दे दिया matched"})

            # Collect clickable alternate pills for genuinely confusable surface words
            final_hi = _nfc(parts[p_idx])
            if final_hi in ("दीया", "दिया"):
                alt_hi = "दिया" if final_hi == "दीया" else "दीया"
                alternates.append({
                    "line_index": l_idx,
                    "word_index": w_pos,
                    "hinglish_source": (src_tok or {}).get("raw", "diya"),
                    "normalized_hinglish": src_norm or "diya",
                    "left_context": left3_hi,
                    "right_context": right3_hi,
                    "current_hindi": final_hi,
                    "current_urdu": "دیا",
                    "alternate_hindi": alt_hi,
                    "alternate_urdu": "دیا",
                    "reason": "दीया (lamp) ↔ दिया (gave)",
                    "confidence": 0.90,
                })
            elif final_hi in ("कि", "की") and prev_hi in _CONJ_KI_LEFT_VERBS:
                alt_hi = "की" if final_hi == "कि" else "कि"
                alternates.append({
                    "line_index": l_idx,
                    "word_index": w_pos,
                    "hinglish_source": (src_tok or {}).get("raw", "ki"),
                    "normalized_hinglish": src_norm or "ki",
                    "left_context": left3_hi,
                    "right_context": right3_hi,
                    "current_hindi": final_hi,
                    "current_urdu": "کہ" if final_hi == "कि" else "کی",
                    "alternate_hindi": alt_hi,
                    "alternate_urdu": "کی" if alt_hi == "की" else "کہ",
                    "reason": "कि (that) ↔ की (of)",
                    "confidence": 0.94,
                })
            elif final_hi in ("ओर", "और") and src_norm == "or":
                alt_hi = "और" if final_hi == "ओर" else "ओर"
                alternates.append({
                    "line_index": l_idx,
                    "word_index": w_pos,
                    "hinglish_source": (src_tok or {}).get("raw", "or"),
                    "normalized_hinglish": "or",
                    "left_context": left3_hi,
                    "right_context": right3_hi,
                    "current_hindi": final_hi,
                    "current_urdu": "اور",
                    "alternate_hindi": alt_hi,
                    "alternate_urdu": "اور",
                    "reason": "ओर (direction) ↔ और (and)",
                    "confidence": 0.88,
                })

        rebuilt_hi = _nfc("".join(parts))
        fixed_hi_lines.append(rebuilt_hi)

        # Keep Urdu line synchronized with audited Hindi changes when Urdu was supplied or needs rebuild
        if ur_ln or any(a["line_index"] == l_idx for a in audits):
            fixed_ur = _sync_urdu_with_audits(rebuilt_hi, ur_ln, audits_for_line=[a for a in audits if a["line_index"] == l_idx])
            fixed_ur_lines.append(fixed_ur)
        else:
            fixed_ur_lines.append(ur_ln)

    avg_conf = round(sum(confidences) / len(confidences), 3) if confidences else 0.96
    return {
        "hindi": "\n".join(fixed_hi_lines),
        "urdu": "\n".join(fixed_ur_lines),
        "hinglish_normalized": norm_hg_full,
        "confidence": avg_conf,
        "audits": audits,
        "alternates": alternates[:8],
    }


auditMatraAndContext = audit_matra_and_context


def _sync_urdu_with_audits(healed_hi_line: str, cur_ur_line: str, audits_for_line: List[Dict[str, Any]]) -> str:
    """Re-maps audited Hindi fixes cleanly into Urdu Nastaliq without corrupting existing Urdu spacing."""
    ur_out = _nfc(cur_ur_line)
    if not ur_out.strip():
        return _rebuild_urdu_from_hindi_line(healed_hi_line)

    # Apply direct paired token heals when present in Urdu
    for au in audits_for_line:
        orig_h = au.get("original") or ""
        new_h = au.get("healed") or ""
        if orig_h == "जीतना" and new_h == "जितना" and "جیتنا" in ur_out:
            ur_out = ur_out.replace("جیتنا", "جتنا")
        elif orig_h in ("इमाँ", "इमान") and new_h == "ईमान":
            ur_out = ur_out.replace("اماں", "ایمان").replace("ایماں", "ایمان").replace("امان", "ایمان")
        elif orig_h == "की" and new_h == "कि":
            # Fix verb + کی -> verb + کہ
            ur_out = re.sub(r"(کہا|بولا|سوچا|سنا|لگا|پوچھا|لکھا|بتایا|معلوم(?:\s+تھا)?)\s+کی\b", r"\1 کہ", ur_out)
    return _nfc(ur_out)


def _rebuild_urdu_from_hindi_line(hi_line: str) -> str:
    s = _nfc(hi_line)
    if not s.strip():
        return ""
    tokens = re.split(r"(\s+|[,\.।?!…،؛:—–\-]+)", s)
    out: List[str] = []
    for tok in tokens:
        if not tok:
            continue
        if tok == ",":
            out.append("،")
        elif tok == "।":
            out.append("۔")
        elif tok == "?":
            out.append("؟")
        elif re.search(r"[\u0900-\u097F]", tok):
            out.append(_token_to_urdu(tok))
        else:
            out.append(tok)
    return _nfc("".join(out))


# ---------------------------------------------------------------------------
# Full 2-Pass Couplet Transliteration Entry Point
# ---------------------------------------------------------------------------

def transliterate_couplet_contextual(
    text: str,
    *,
    poetic_pauses: bool = False,
    force_hinglish: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Two-Pass Context-Aware Hinglish -> Hindi (NFC Devanagari) & Urdu (Nastaliq) Engine.
    Processes entire stanzas/couplets together so contextual disambiguation has full visibility.
    """
    raw = _nfc(text or "")
    if not raw.strip():
        return {
            "hindi": raw,
            "urdu": raw,
            "hinglish_normalized": "",
            "confidence": 1.0,
            "audits": [],
            "alternates": [],
            "context_hits": [],
        }

    from backend.cross_learning import apply_cross_learned_hinglish_to_hindi
    from backend.hinglish_engine import (
        _ENGLISH_GRAMMAR_ANCHORS,
        TRUE_ENGLISH_LOANWORDS,
        score_clause_hinglish,
        transliterate_hinglish_line,
    )
    from backend.phonetic_memory import apply_pronunciation_memory
    from backend.reader_accent import NUQTA_CANONICAL_PATTERNS, canonicalize_poetic_devanagari

    store = load_learned_context_ngrams()
    norm_full = normalize_hinglish_tokens(raw)
    couplet_words = {t["norm"] for t in _extract_latin_tokens(norm_full)}

    raw_lines = raw.splitlines()
    poem_has_hinglish = any(score_clause_hinglish(ln)["is_hinglish"] for ln in raw_lines if ln.strip())
    if force_hinglish is False:
        poem_has_hinglish = False

    hindi_lines: List[str] = []
    urdu_lines: List[str] = []
    context_hits: List[Dict[str, Any]] = []
    alternates_p1: List[Dict[str, Any]] = []

    for l_idx, raw_ln in enumerate(raw_lines):
        stripped = raw_ln.strip()
        if not stripped:
            hindi_lines.append("")
            urdu_lines.append("")
            continue

        # Pre-apply explicit pronunciation memory + cross-learned phrases cleanly
        mem_ln, mem_hits = apply_pronunciation_memory(stripped, increment_usage=False)
        work_ln = mem_ln if mem_hits else stripped
        cl_ln, cl_hits = apply_cross_learned_hinglish_to_hindi(work_ln)
        if cl_hits:
            work_ln = cl_ln

        # Preserve any user-memory replacements cleanly via placeholders
        mem_shield: Dict[str, str] = {}
        if mem_hits:
            for idx, mhit in enumerate(mem_hits):
                pval = _nfc(mhit.get("pronunciation") or "")
                if pval and pval in work_ln:
                    tag = f"MVSUMEM{idx}X"
                    mem_shield[tag] = pval
                    work_ln = work_ln.replace(pval, tag)

        clause_info = score_clause_hinglish(work_ln)
        line_has_latin = bool(_LATIN_WORD_RE.search(work_ln))
        line_has_indic = bool(re.search(r"[\u0900-\u097F\u0600-\u06FF]", work_ln))
        is_hg_line = (
            True if force_hinglish is True
            else (
                False if force_hinglish is False
                else (
                    clause_info["is_hinglish"]
                    or (line_has_latin and not line_has_indic and poem_has_hinglish and clause_info.get("english_score", 0) == 0)
                    or (line_has_latin and not line_has_indic and clause_info.get("english_score", 0) == 0)
                )
            )
        )

        if not is_hg_line or not line_has_latin:
            # Pure English or pure Indic line -> delegate safely without mangling English
            hi_out = work_ln if not line_has_indic else canonicalize_poetic_devanagari(work_ln)
            ur_out = work_ln if not line_has_indic else _rebuild_urdu_from_hindi_line(hi_out)
            for tag, pval in mem_shield.items():
                hi_out = hi_out.replace(tag, pval)
                ur_out = ur_out.replace(tag, _token_to_urdu(pval))
            hindi_lines.append(_nfc(hi_out))
            urdu_lines.append(_nfc(ur_out))
            continue

        # Normalize expressive vowel stretches before Pass 1 lookup
        norm_ln = normalize_hinglish_tokens(work_ln)
        tokens_meta = _extract_latin_tokens(norm_ln)
        # Keep raw surface tokens aligned when possible for capture telemetry
        raw_tokens_meta = _extract_latin_tokens(work_ln)

        # Build shielded clause for base translator + track Urdu override per shielded tag
        hi_shields: Dict[str, str] = {}
        ur_shields: Dict[str, str] = {}

        # Split raw line cleanly preserving exact punctuation & spaces
        pieces = re.split(r"([A-Za-z']+)", norm_ln)
        tok_cursor = 0
        rebuilt_for_hi: List[str] = []

        for piece in pieces:
            if not piece:
                continue
            if re.fullmatch(r"[A-Za-z']+", piece):
                if piece.startswith("MVSUMEM") and piece.endswith("X"):
                    rebuilt_for_hi.append(piece)
                    continue

                if tok_cursor < len(tokens_meta):
                    tmeta = tokens_meta[tok_cursor]
                    raw_tok = raw_tokens_meta[tok_cursor]["raw"] if tok_cursor < len(raw_tokens_meta) else piece
                    tok_cursor += 1
                else:
                    raw_tok = piece
                    tmeta = {"norm": _normalize_single_hinglish_word(piece).lower(), "raw_lower": piece.lower()}

                tok_norm = tmeta["norm"]
                tok_raw_low = raw_tok.lower()
                # Gather +/- 3 neighbors (normalized Latin + Urdu/Hindi neighbors on adjacent lines if edge)
                t_idx = tok_cursor - 1
                left_norm = [tokens_meta[j]["norm"] for j in range(max(0, t_idx - 3), t_idx)]
                right_norm = [tokens_meta[j]["norm"] for j in range(t_idx + 1, min(len(tokens_meta), t_idx + 4))]

                resolved: Optional[Dict[str, Any]] = None

                # Tier 1 Priority: User-verified real-time contextual overrides
                u_rule = _match_user_correction(tok_norm, tok_raw_low, left_norm, right_norm, store)
                if u_rule:
                    resolved = {
                        "hindi": _nfc(u_rule.get("accepted_hindi") or ""),
                        "urdu": _nfc(u_rule.get("accepted_urdu") or _token_to_urdu(u_rule.get("accepted_hindi") or "")),
                        "confidence": 0.99,
                        "rule": "user_verified_context",
                        "show_alt": False,
                    }

                # Tier 2 Priority: Contextual web-learned n-grams (>= consensus)
                if resolved is None:
                    w_rule = _match_web_ngram(tok_norm, left_norm, right_norm, store)
                    if w_rule:
                        resolved = {
                            "hindi": _nfc(w_rule.get("hindi") or ""),
                            "urdu": _nfc(w_rule.get("urdu") or _token_to_urdu(w_rule.get("hindi") or "")),
                            "confidence": 0.96,
                            "rule": f"web_ngram:{w_rule.get('id')}",
                            "show_alt": False,
                        }

                # Tier 3 Priority: Syntactic POS + 240+ confusable-pairs disambiguator
                if resolved is None:
                    resolved = _disambiguate_token_by_context(tok_norm, tok_raw_low, left_norm, right_norm, couplet_words)

                if resolved and resolved.get("hindi"):
                    tag = f"MVSCTX{l_idx}X{tok_cursor}Q"
                    hi_shields[tag] = resolved["hindi"]
                    ur_shields[tag] = resolved.get("urdu") or _token_to_urdu(resolved["hindi"])
                    rebuilt_for_hi.append(tag)
                    context_hits.append({
                        "line_index": l_idx,
                        "token": raw_tok,
                        "normalized": tok_norm,
                        "hindi": resolved["hindi"],
                        "urdu": ur_shields[tag],
                        "rule": resolved["rule"],
                        "confidence": resolved.get("confidence", 0.9),
                    })
                    if resolved.get("show_alt") and resolved.get("alt_hindi"):
                        alternates_p1.append({
                            "line_index": l_idx,
                            "word_index": t_idx,
                            "hinglish_source": raw_tok,
                            "normalized_hinglish": tok_norm,
                            "left_context": left_norm,
                            "right_context": right_norm,
                            "current_hindi": resolved["hindi"],
                            "current_urdu": ur_shields[tag],
                            "alternate_hindi": resolved["alt_hindi"],
                            "alternate_urdu": resolved.get("alt_urdu") or _token_to_urdu(resolved["alt_hindi"]),
                            "reason": f"{resolved['hindi']} ↔ {resolved['alt_hindi']}",
                            "confidence": resolved.get("confidence", 0.8),
                        })
                else:
                    rebuilt_for_hi.append(piece)
            else:
                rebuilt_for_hi.append(piece)

        shielded_clause = "".join(rebuilt_for_hi)

        # Transliterate remainder tokens safely through existing 4-tier engine
        # Prevent shield tokens MVSCTX...Q from being transliterated: swap with pure numeric/token sentinel not matched by [a-zA-Z]
        num_hi_map: Dict[str, str] = {}
        num_ur_map: Dict[str, str] = {}
        num_clause = shielded_clause
        for s_idx, (tag, val_hi) in enumerate(hi_shields.items()):
            ntok = f"⟨{s_idx}⟩"
            num_hi_map[ntok] = val_hi
            num_ur_map[ntok] = ur_shields[tag]
            num_clause = num_clause.replace(tag, ntok)
        for m_idx, (tag, pval) in enumerate(mem_shield.items()):
            ntok = f"⟪{m_idx}⟫"
            num_hi_map[ntok] = pval
            num_ur_map[ntok] = _token_to_urdu(pval)
            num_clause = num_clause.replace(tag, ntok)

        base_hi = transliterate_hinglish_line(
            num_clause,
            target_script="hindi",
            use_cache=False,
            poetic_pauses=False,
            force_hinglish=True,
            use_contextual=False,
        )
        # Swap sentinels back to exact context-disambiguated Hindi words BEFORE pause placement
        for ntok, val_hi in num_hi_map.items():
            base_hi = base_hi.replace(ntok, val_hi)
        base_hi = canonicalize_poetic_devanagari(base_hi)

        # Build Urdu from exact context-aware tokens + processor
        base_ur = transliterate_hinglish_line(
            num_clause,
            target_script="urdu",
            use_cache=False,
            poetic_pauses=False,
            force_hinglish=True,
            use_contextual=False,
        )
        for ntok, val_ur in num_ur_map.items():
            base_ur = base_ur.replace(ntok, val_ur)
        base_ur = base_ur.replace("، ،", "،").replace(",,", ",")

        if poetic_pauses:
            from backend.reader_accent import apply_poetic_pauses
            base_hi = apply_poetic_pauses(base_hi, script_type="hindi", insert_pauses=True)
            base_ur = apply_poetic_pauses(base_ur, script_type="urdu", insert_pauses=True)

        hindi_lines.append(_nfc(base_hi))
        urdu_lines.append(_nfc(base_ur))

    # Pass 2: Semantic & Vowel-Length Verification Audit
    pass1_hi = "\n".join(hindi_lines)
    pass1_ur = "\n".join(urdu_lines)
    audited = audit_matra_and_context(raw, pass1_hi, pass1_ur)

    # Merge alternate candidates deduplicating by (line_index, current_hindi, alternate_hindi)
    merged_alts: List[Dict[str, Any]] = []
    seen_alt_keys = set()
    for alt in alternates_p1 + (audited.get("alternates") or []):
        k = (alt.get("line_index"), alt.get("current_hindi"), alt.get("alternate_hindi"))
        if k not in seen_alt_keys and alt.get("current_hindi") != alt.get("alternate_hindi"):
            seen_alt_keys.add(k)
            merged_alts.append(alt)

    return {
        "hindi": _nfc(audited["hindi"]),
        "urdu": _nfc(audited["urdu"]),
        "hinglish_normalized": audited["hinglish_normalized"],
        "confidence": audited["confidence"],
        "audits": audited["audits"],
        "alternates": merged_alts[:8],
        "context_hits": context_hits,
    }


# ---------------------------------------------------------------------------
# 4. Real-Time Correction Capture & Supabase Sync
# ---------------------------------------------------------------------------

def _pull_supabase_training_memory_into(store: Dict[str, Any]) -> None:
    """Fetches shared verified corrections from Supabase `transliteration_training_memory` when configured."""
    try:
        from backend.services.supabase_service import is_supabase_configured, _supabase_base_url, _service_headers
        import requests
        if not is_supabase_configured():
            return
        url = f"{_supabase_base_url()}/rest/v1/transliteration_training_memory"
        resp = requests.get(
            url,
            headers=_service_headers(),
            params={"select": "*", "order": "frequency.desc,updated_at.desc", "limit": "500"},
            timeout=5,
        )
        if resp.status_code != 200 or not resp.content:
            return
        rows = resp.json() or []
        existing = {
            (
                str(r.get("normalized_hinglish") or "").lower(),
                tuple(r.get("left_context") or []),
                tuple(r.get("right_context") or []),
                _nfc(r.get("accepted_hindi") or ""),
            )
            for r in store.get("user_corrections") or []
        }
        for row in rows:
            key = (
                str(row.get("normalized_hinglish") or "").lower(),
                tuple(row.get("left_context") or []),
                tuple(row.get("right_context") or []),
                _nfc(row.get("accepted_hindi") or ""),
            )
            if key[0] and key[3] and key not in existing:
                store["user_corrections"].append(row)
                existing.add(key)
    except Exception:
        pass


def _push_supabase_training_correction(record: Dict[str, Any]) -> bool:
    """Best-effort async-safe write of a captured correction to Supabase."""
    try:
        from backend.services.supabase_service import is_supabase_configured, _supabase_base_url, _service_headers
        import requests
        if not is_supabase_configured():
            return False
        url = f"{_supabase_base_url()}/rest/v1/transliteration_training_memory"
        payload = {
            "id": record["id"],
            "hinglish_source": record["hinglish_source"],
            "normalized_hinglish": record["normalized_hinglish"],
            "left_context": record["left_context"],
            "right_context": record["right_context"],
            "rejected_output": record.get("rejected_output") or "",
            "accepted_hindi": record["accepted_hindi"],
            "accepted_urdu": record["accepted_urdu"],
            "frequency": record["frequency"],
            "source": record.get("source") or "user_verified",
            "updated_at": record["updated_at"],
        }
        resp = requests.post(
            url,
            headers=_service_headers({"Prefer": "resolution=merge-duplicates,return=minimal"}),
            json=payload,
            timeout=5,
        )
        return resp.status_code in (200, 201, 204)
    except Exception:
        return False


def capture_training_correction(
    *,
    hinglish_source: str,
    accepted_hindi: str,
    accepted_urdu: str = "",
    rejected_output: str = "",
    left_context: Optional[List[str]] = None,
    right_context: Optional[List[str]] = None,
    source: str = "user_verified",
) -> Dict[str, Any]:
    """
    Captures a user edit or alternate-pill selection immediately into
    `data/learned_context_ngrams.json` and Supabase (`transliteration_training_memory`).
    Normalized + NFC-protected so user-verified context rules immediately win on future runs.
    """
    hg_raw = str(hinglish_source or "").strip()
    hi_acc = _nfc(accepted_hindi).strip()
    if not hg_raw or not hi_acc:
        raise ValueError("Both hinglish_source and accepted_hindi are required.")

    # Normalize left/right context tokens into normalized Hinglish words if Latin, or keep NFC Indic
    def _norm_ctx(ctx: Optional[List[str]]) -> List[str]:
        out: List[str] = []
        for item in (ctx or []):
            s = _nfc(item).strip()
            if not s:
                continue
            if _LATIN_WORD_RE.fullmatch(s):
                out.append(_normalize_single_hinglish_word(s).lower())
            else:
                out.append(s)
        return out[-3:]

    norm_hg = _normalize_single_hinglish_word(hg_raw).lower() if _LATIN_WORD_RE.fullmatch(hg_raw) else hg_raw.lower()
    l_ctx = _norm_ctx(left_context)
    r_ctx = _norm_ctx(right_context)
    ur_acc = _nfc(accepted_urdu).strip() or _token_to_urdu(hi_acc)
    now_iso = datetime.now(timezone.utc).isoformat()

    with _LOCK:
        store = load_learned_context_ngrams(force_reload=True)
        corrections: List[Dict[str, Any]] = store.setdefault("user_corrections", [])

        matched_rec = None
        # Also supersede older conflicting correction for the exact same context window
        filtered: List[Dict[str, Any]] = []
        for rec in corrections:
            same_key = (
                str(rec.get("normalized_hinglish") or "").lower() == norm_hg
                and list(rec.get("left_context") or []) == l_ctx
                and list(rec.get("right_context") or []) == r_ctx
            )
            if same_key:
                if _nfc(rec.get("accepted_hindi") or "") == hi_acc:
                    rec["frequency"] = int(rec.get("frequency") or 1) + 1
                    rec["hinglish_source"] = hg_raw
                    rec["accepted_urdu"] = ur_acc
                    if rejected_output:
                        rec["rejected_output"] = _nfc(rejected_output)
                    rec["updated_at"] = now_iso
                    matched_rec = rec
                    filtered.append(rec)
                # else drop older conflicting target for the same context window
            else:
                filtered.append(rec)

        if matched_rec is None:
            matched_rec = {
                "id": str(uuid.uuid4()),
                "hinglish_source": hg_raw,
                "normalized_hinglish": norm_hg,
                "left_context": l_ctx,
                "right_context": r_ctx,
                "rejected_output": _nfc(rejected_output).strip(),
                "accepted_hindi": hi_acc,
                "accepted_urdu": ur_acc,
                "frequency": 1,
                "source": source or "user_verified",
                "updated_at": now_iso,
            }
            filtered.insert(0, matched_rec)

        store["user_corrections"] = filtered
        save_learned_context_ngrams(store)

    synced_supabase = _push_supabase_training_correction(matched_rec)
    return {
        "success": True,
        "record": matched_rec,
        "synced_supabase": synced_supabase,
        "stats": store.get("stats") or {},
    }


def get_training_status() -> Dict[str, Any]:
    """Returns summary counts, logs, and pending review queue for UI & API inspection."""
    store = load_learned_context_ngrams()
    conf = _load_confusable_data()
    stats = dict(store.get("stats") or {})
    stats["user_taught_count"] = len(store.get("user_corrections") or [])
    stats["web_ngrams_count"] = len(store.get("web_ngrams") or [])
    stats["pending_count"] = len(store.get("pending_review") or [])
    stats["confusable_pairs_count"] = len(conf.get("pairs") or [])
    return {
        "success": True,
        "stats": stats,
        "recent_user_corrections": (store.get("user_corrections") or [])[:15],
        "recent_web_ngrams": (store.get("web_ngrams") or [])[:15],
        "pending_review": (store.get("pending_review") or [])[:40],
        "daily_logs": (store.get("daily_logs") or [])[:10],
    }
